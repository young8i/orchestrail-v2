"""Data-only demo. Never execute a checkout or interpolate user input into a command."""

import hashlib
import json
import os
import re
import subprocess
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..ai.redaction import SENSITIVE as SENSITIVE
from ..browser.playwright_runner import probe as probe
from ..diagnostics import child_call, PrivateDict
from ..workspace import git as mirrors, platform

FILES = {"order-api": "order.json", "shop-web": "index.html"}
TEMPLATE_BRANCH = "main"
TEMPLATE = Path(__file__).resolve().parents[3] / "sandbox_demo"


def root():
    p = Path(os.getenv("ORCHESTRAIL_LAB", Path.home() / ".orchestrail-lab"))
    if platform.indirect(p):
        raise ValueError("indirect lab root")
    p.mkdir(mode=0o700, parents=True, exist_ok=True)
    return p.resolve()


def git(path, *args):
    # Real checkouts live in a separate namespace and use the hardened Git runner.
    if path.parent.parent == root() / "runs":
        return mirrors.command(root(), path, *args)
    return child_call(
        subprocess.check_output,
        [
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "core.fsmonitor=false",
            "-c",
            "user.name=Lab",
            "-c",
            "user.email=lab@localhost",
            *args,
        ],
        cwd=path,
        env=PrivateDict({
            "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "",
            "GIT_OPTIONAL_LOCKS": "0",
        }),
        text=True,
        stderr=subprocess.PIPE,
    ).strip()


def tree(run, key):
    if mirrors.location(root(), run, key).exists():
        return mirrors.linked(root(), run, key)
    if key not in FILES or not re.fullmatch("[a-f0-9]{32}", run):
        raise ValueError("invalid workspace")
    p = root() / run / key
    base = p.with_name(key + ".base")
    if any(
        platform.indirect(part)
        for part in (
            p,
            p.parent,
            p / FILES[key],
            p / ".git",
            base,
            base / ".git",
            base / FILES[key],
        )
    ):
        raise ValueError("invalid workspace")
    if p.exists():
        marker = p / ".git"
        dest = base / ".git" / "worktrees" / key
        if (
            not marker.is_file()
            or marker.read_text().strip() != "gitdir: " + str(dest)
            or dest.resolve() != dest
        ):
            raise ValueError("unexpected worktree path")
    return p


def prepare(run, key, already_paid=False):
    p = tree(run, key)
    base = p.with_name(key + ".base")
    if not p.exists():
        base.mkdir(parents=True, exist_ok=True)
        git(base, "init", "-b", TEMPLATE_BRANCH)
        template = (TEMPLATE / key / FILES[key]).read_bytes()
        (base / FILES[key]).write_bytes(
            template.replace(b"pending", b"paid") if already_paid else template
        )
        git(base, "add", ".")
        git(base, "commit", "--allow-empty", "-m", "template")
        git(base, "worktree", "add", "--detach", str(p), TEMPLATE_BRANCH)
    if git(p, "remote"):
        raise ValueError("remote forbidden")
    return p


def write_proposal(path, key, data):
    # Never truncate through a symlink or a hard link to an unrelated file.
    if os.name == "nt":
        from ..workspace.changes import replace_file

        return replace_file(path, platform.child(path, FILES[key]), data, lambda: None)
    directory = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        descriptor = os.open(FILES[key], os.O_WRONLY | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(descriptor, "wb") as f:
            if os.fstat(descriptor).st_nlink != 1:
                raise ValueError("unexpected link")
            f.truncate()
            f.write(data)
    finally:
        os.close(directory)


def commit(p):
    git(p, "add", "-A")
    if git(p, "status", "--porcelain"):
        git(p, "commit", "-m", "sandbox change")
    return git(p, "rev-parse", "HEAD")


def dirty(path):
    if path.parent.parent != root() / "runs":
        return bool(git(path, "status", "--porcelain", "--ignored"))
    # Only untracked build outputs may persist between TEST checkpoints.
    # Never exclude a tracked change, including changes within an output tree.
    if git(path, "diff", "--no-ext-diff", "--name-only", "HEAD"):
        return True
    untracked = git(path, "ls-files", "--others", "--directory", "-z")
    return any(
        not set(item.split("/")[:-1]).intersection(
            {"dist", "target", "build", "node_modules", "__pycache__", ".pytest_cache"}
        )
        for item in untracked.split("\0") if item
    )


def snapshot(run, keys):
    result = {}
    for key in keys:
        p = tree(run, key)
        if (
            git(p, "branch", "--show-current")
            or (p.with_name(key + ".base") / ".git" / "worktrees" / key / "index.lock").exists()
            or git(p, "remote")
            or dirty(p)
        ):
            raise ValueError("workspace drift")
        result[key] = git(p, "rev-parse", "HEAD")
    return result


def workspace_hash(run, keys):
    values = []
    for key in sorted(keys):
        p = tree(run, key)
        values.append((key, git(p, "rev-parse", "HEAD"), git(p, "status", "--porcelain")))
        for f in sorted(p.rglob("*")):
            if f.name != ".git" and f.is_file() and not f.is_symlink():
                values.append((str(f.relative_to(p)), digest(f.read_bytes())))
    return digest(json.dumps(values).encode())


def matches(run, commits):
    try:
        return snapshot(run, commits) == commits
    except (OSError, ValueError, subprocess.CalledProcessError):
        return False


def blob(bucket, key, data=None, *, delete=False):
    if not re.fullmatch("[a-f0-9]{32}", key) or bucket not in (
        "evidence-clean",
        "evidence-quarantine",
    ):
        raise ValueError("invalid object")
    if os.getenv("ORCHESTRAIL_MINIO"):
        from ..infra.storage import transfer

        return transfer(bucket, key, data, delete)
    folder = root() / bucket
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink() or (folder / key).is_symlink():
        raise ValueError("invalid bucket")
    if delete:
        return (folder / key).unlink(missing_ok=True)
    if data is None:
        return (folder / key).read_bytes()
    with (folder / key).open("xb") as f:
        f.write(data)


SERVERS = {}
_HELD = {}


def release(lease):
    server = _HELD.pop(lease, None)
    if server:
        SERVERS.pop(lease, None)
        server.shutdown()
        server.server_close()



@contextmanager
def serve(lease, files, *, run=None, keep=False, existing=False, image=None):
    if image := image or os.getenv("ORCHESTRAIL_DOCKER_IMAGE"):
        from ..infra.runtime import DockerRuntimeAdapter

        with DockerRuntimeAdapter(run, lease, image).serve(
            files, keep=keep, existing=existing
        ) as url:
            yield url
        return

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in files:
                return self.send_error(404)
            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/json" if self.path.startswith("/api/order") else "text/html",
            )
            self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
            self.end_headers()
            self.wfile.write(files[self.path])

        def log_message(self, *args):
            pass

    if existing and lease in _HELD:
        server = _HELD[lease]
        if server.run_id != run or server.files != files:
            raise ValueError("unexpected handoff binding")
        try:
            yield SERVERS[lease]
        finally:
            if not callable(keep) or not keep():
                release(lease)
        return
    if existing and callable(keep):
        raise ValueError("original handoff service unavailable")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.run_id, server.files = run, files
    url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    SERVERS[lease] = url
    try:
        yield url
    finally:
        if callable(keep) and keep():
            _HELD[lease] = server
        else:
            SERVERS.pop(lease, None)
            server.shutdown()
            server.server_close()


def digest(data):
    return hashlib.sha256(data).hexdigest()

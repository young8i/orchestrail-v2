"""No push, clone configuration or persistent remote. Fetch one registered ref."""

import hashlib
import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

from ..api.errors import fail
from ..diagnostics import PrivateDict, run_child
from .platform import check_private, child, exclusive, private_dir, remove_tree
from .registry import REAL, branch, identifier, registry


def _env():
    return PrivateDict(
        PATH=os.environ["PATH"],
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL="",
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_REPLACE_OBJECTS="1",
        LC_ALL="C",
        **({"SystemRoot": os.environ["SystemRoot"]} if os.name == "nt" else {}),
    )


@contextmanager
def askpass(root, credentials=None):
    """Optional node-only injection point. Neither argv nor the helper contains credentials."""
    env = _env()
    if credentials is None:
        yield env
        return
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        path = Path(tmp)
        check_private(path, directory=True)
        helper = path / ("read.cmd" if os.name == "nt" else "read")
        reader = path / "read.py"
        reader.write_text(
            "import os,sys,stat\n"
            "fd=sys.stdout.fileno()\n"
            "if not stat.S_ISFIFO(os.fstat(fd).st_mode): sys.exit(1)\n"
            "key='OT_LOGIN' if sys.argv[1].lower().startswith('username') else 'OT_PASS'\n"
            "os.write(fd,(os.environ[key]+'\\n').encode())\n",
            encoding="utf-8",
        )
        reader.chmod(0o600)
        # Git supplies one prompt argument. Never expand prompt text in a shell.
        if os.name == "nt":
            helper.write_text('@echo off\n"%OT_PYTHON%" -I "%~dp0read.py" "%~1"\n')
        else:
            helper.write_text('#!/bin/sh\nexec "$OT_PYTHON" -I "$OT_READER" "$1"\n')
        helper.chmod(0o700)
        env.update(
            GIT_ASKPASS=str(helper),
            OT_LOGIN=credentials["username"],
            OT_PASS=credentials["password"],
            OT_READER=str(reader),
            OT_PYTHON=sys.executable,
        )
        try:
            yield env
        finally:
            env.clear()


def command(root, cwd, *args, env=None, binary=False):
    hooks = private_dir(child(root, "hooks-empty"))
    if any(hooks.iterdir()):
        raise ValueError("unexpected hooks")
    proc = run_child(
        [
            "git",
            "-c",
            f"core.hooksPath={hooks}",
            "-c",
            "core.fsmonitor=false",
            "-c",
            "protocol.file.allow=never",
            "-c",
            "protocol.ext.allow=never",
            "-c",
            "http.followRedirects=false",
            "-c",
            "http.proxy=",
            "-c",
            "credential.helper=",
            "-c",
            "gc.auto=0",
            "-c",
            "maintenance.auto=false",
            "-c",
            "user.name=Orchestrail",
            "-c",
            "user.email=node@localhost",
            *args,
        ],
        env=_env() if env is None else env,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        shell=False,
        capture_output=True,
        timeout=90,
    )
    if proc.returncode:
        if args[0] == "fetch" and b"couldn't find remote ref" in proc.stderr:
            fail(422, "REPO_TARGET_BRANCH_INVALID", reason="MISSING_REF")
        if args[0] == "fetch" and re.search(rb"\b30[12378]\b", proc.stderr):
            fail(422, "GITLAB_HTTP_POLICY_VIOLATION", policy_reason="REDIRECT")
        raise subprocess.CalledProcessError(proc.returncode, "child process")
    if binary:
        return proc.stdout
    return proc.stdout.decode() if "-z" in args else proc.stdout.decode().strip()


def location(root, run, key):
    if not re.fullmatch("[0-9a-f]{32}", run):
        raise ValueError("invalid run")
    return child(root, f"runs/{run}/{identifier(key)}")


def linked(root, run, key, project_id=None):
    """Require the Git backlink as well as containment in the correct mirror."""
    path = location(root, run, key)
    marker = child(path, ".git", internal=True)
    if not marker.is_file() or marker.stat().st_nlink != 1 or marker.stat().st_size > 4096:
        raise ValueError("missing link")
    prefix, _, dest = marker.read_text().strip().partition(": ")
    mirror = Path(dest).parent.parent
    project = project_id or mirror.parent.name
    base = child(root, f"mirrors/{identifier(project)}/{key}.git")
    if prefix != "gitdir" or mirror != base or Path(dest).parent != base / "worktrees":
        raise ValueError("unexpected link")
    admin = child(base, "worktrees/" + Path(dest).name)
    if (
        Path(child(admin, "gitdir").read_text().strip()) != marker
        or child(admin, "commondir").read_text().strip() != "../.."
    ):
        raise ValueError("unexpected backlink")
    return path


def mirror_paths(root, project, key):
    check_private(root, directory=True)
    mirrors = private_dir(child(root, "mirrors"))
    directory = private_dir(child(mirrors, identifier(project)))
    return child(directory, identifier(key) + ".git"), child(directory, key + ".lock")


def clean_checkout(root, project_id, run, key, expected):
    """A detached Git worktree with no local commits, hidden changes or extra files."""
    path = linked(root, run, key, project_id)
    marker = path / ".git"
    admin = Path(marker.read_text().strip().removeprefix("gitdir: "))
    for item in (path, marker, admin, *(child(admin, name) for name in (
            "HEAD", "index", "commondir", "gitdir"))):
        if (hasattr(os, "getuid") and item.stat().st_uid != os.getuid()
                or item not in (path, admin) and (not item.is_file() or item.stat().st_nlink != 1)):
            raise ValueError("unexpected checkout owner")
    if any((admin / name).exists() for name in (
            "index.lock", "HEAD.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD",
            "rebase-merge", "rebase-apply", "sequencer", "BISECT_LOG", "locked")):
        raise ValueError("unfinished operation")
    if (command(root, path, "rev-parse", "HEAD") != expected
            or command(root, path, "branch", "--show-current")
            or command(root, path, "remote")
            or command(root, path, "status", "--porcelain", "--ignored", "--untracked-files=all")):
        raise ValueError("checkout changed")
    entries = command(root, path, "ls-files", "-v", "-z")
    for row in entries.split("\0"):
        if row:
            # Lower-case marks assume-unchanged. S marks skip-worktree.
            if not row.startswith("H "):
                raise ValueError("hidden checkout state")
            item = child(path, row[2:])
            if (not item.is_file() or item.stat().st_nlink != 1
                    or hasattr(os, "getuid") and item.stat().st_uid != os.getuid()):
                raise ValueError("indirect checkout")
    return path


def prepare(root, project, run, key, *, credentials=None, timeout=5, fetch_branch=None,
            refresh=False, pending_head=None, expected_head=None):
    repo = registry(project)[key]
    if repo.workspace_kind != REAL or repo.status not in ("READY", "INTEGRATION_ONLY"):
        fail(422, missing_items=["project_repositories"])
    ref = "refs/heads/" + branch(repo.default_target_branch)
    remote = repo.remote_origin + "/" + repo.project_path + ".git"
    digest = hashlib.sha256(remote.encode()).hexdigest()
    try:
        mirror, lock = mirror_paths(root, project.id, key)
        with exclusive(lock, timeout):
            private_dir(child(root, "runs"))
            path = location(root, run, key)
            private_dir(path.parent)
            if not mirror.exists():
                private_dir(mirror)
                try:
                    command(root, mirror, "init", "--bare", "--template=")
                    command(root, mirror, "config", "orchestrail.source", digest)
                except BaseException:
                    remove_tree(mirror)
                    raise
            check_private(mirror, directory=True)
            if command(root, mirror, "config", "orchestrail.source") != digest or command(
                root, mirror, "remote"
            ):
                raise ValueError("unexpected mirror")
            if refresh:
                if fetch_branch is None or not expected_head:
                    raise ValueError("authenticated refresh required")
                if path.exists() != bool(pending_head):
                    raise ValueError("unknown checkout")
                if pending_head:
                    clean_checkout(root, project.id, run, key, pending_head)
            if not path.exists() or refresh:
                if fetch_branch is not None:
                    fetch_branch(mirror, key, target=repo.default_target_branch)
                else:
                    with askpass(root, credentials) as env:
                        env["GIT_ALLOW_PROTOCOL"] = repo.remote_origin.split(":")[0]
                        env["HOME"] = str(mirror)
                        command(
                            root,
                            mirror,
                            "fetch",
                            "--no-tags",
                            "--no-recurse-submodules",
                            "--no-write-fetch-head",
                            remote,
                            "+" + ref + ":" + ref,
                            env=env,
                        )
                head = command(root, mirror, "rev-parse", "--verify", ref)
                if repo.baseline and head != repo.baseline:
                    fail(422, "REPO_TARGET_BRANCH_INVALID", reason="BASELINE_MISMATCH")
                if refresh:
                    if head != expected_head:
                        raise ValueError("target changed")
                    objects = command(root, mirror, "ls-tree", "-rz", head, binary=True)
                    if any(row.startswith((b"120000 ", b"160000 ")) for row in objects.split(b"\0")):
                        raise ValueError("indirect tree")
                if pending_head:
                    clean_checkout(root, project.id, run, key, pending_head)
                    if head != pending_head:
                        # No reset, force, clean, or replacement of an ignored file.
                        command(root, path, "checkout", "--detach", "--no-overwrite-ignore", head)
                else:
                    command(root, mirror, "worktree", "add", "--detach", str(path), head)
            path = linked(root, run, key, project.id)
            if command(root, path, "branch", "--show-current") or command(root, path, "remote"):
                raise ValueError("unexpected checkout")
            # Symlinks and gitlinks are never valid execution inputs, even when
            # a platform checks them out as an ordinary text file.
            entries = command(root, path, "ls-files", "-s", "-z", binary=True).split(b"\0")
            if any(item.startswith((b"120000 ", b"160000 ")) for item in entries):
                raise ValueError("indirect checkout")
            return path
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        fail(
            503,
            "REAL_REPO_MIRROR_UNAVAILABLE",
            project_id=project.id,
            repo_key=key,
            node_id=repo.node_selector,
            reason="CHECKOUT",
        )


def remove(root, project_id, run, key):
    mirror, lock = mirror_paths(root, project_id, key)
    with exclusive(lock):
        path = location(root, run, key)
        if path.exists():
            remove_tree(linked(root, run, key, project_id))
        command(root, mirror, "worktree", "prune", "--expire", "now")
        command(root, mirror, "gc", "--auto")

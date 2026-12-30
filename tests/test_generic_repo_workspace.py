"""Disposable synthetic repositories served by dumb HTTP on loopback only."""

import hashlib
import json
import os
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException

from orchestrail_v2.ai import port
from orchestrail_v2.api import lab
from orchestrail_v2.persistence import models as m
from orchestrail_v2.workspace import changes, git, platform, registry

SCRIPTS = {
    "check.py": "print('check passed')\n",
    "delayed.py": "import time;time.sleep(5)",
    "gate.py": "raise SystemExit(1 if open('value.py').read().strip() == 'value = 1' else 0)",
    "restricted.py": "print('password=' + 'x'*12)",
    "serve.py": """
import os
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/redirect':
            self.send_response(302)
            self.send_header('Location','https://invalid.invalid')
            self.end_headers()
            return
        files = {
            '/': b'<html><script src="asset.js"></script><body>Sample</body></html>',
            '/asset.js': b'fetch("/api/sample").then(r=>r.json()).then(v=>document.body.innerText=v.text)',
            '/style.css': b'body{color:navy}',
            '/api/sample': b'{"text":"Verified"}',
            '/private': b'password=blocked',
        }
        if self.path not in files or 'Cookie' in self.headers or 'Authorization' in self.headers:
            return self.send_error(404)
        self.send_response(200)
        self.send_header('Set-Cookie','discard=yes')
        self.end_headers()
        self.wfile.write(files[self.path])
    def log_message(self,*a): pass
ThreadingHTTPServer((os.environ['HOST'],int(os.environ['PORT'])),Handler).serve_forever()
""",
    "health.py": """
import http.client, os
c=http.client.HTTPConnection('127.0.0.1',int(os.environ['PORT']))
c.request('GET','/')
assert c.getresponse().status==200
""",
}


class Fixture(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def seed(folder, *args):
    return subprocess.check_output(
        [
            "git",
            "-c",
            "user.name=fixture",
            "-c",
            "user.email=fixture@localhost",
            "-c",
            "core.hooksPath=" + os.devnull,
            *args,
        ],
        cwd=folder,
        text=True,
        stderr=subprocess.PIPE,
        env={"PATH": os.defpath, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
    ).strip()


@pytest.fixture
def origin(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path / "private"))
    public = tmp_path / "http"
    for key, branch in (("engine", "stable/v3"), ("portal", "release"), ("schema", "snapshot")):
        path = public / "team" / (key + ".git")
        path.mkdir(parents=True)
        seed(path, "init", "-b", branch)
        for file, value in {
            **SCRIPTS,
            "value.py": "value = 1\n",
            "notes.md": "fixture",
            "ignored.bin": "binary",
            ".env.local": "omit",
            "extra.py": "keep",
            "wide.md": "q" * 66000,
        }.items():
            (path / file).write_text(value)
        seed(path, "add", ".")
        seed(path, "commit", "-m", "fixture")
        seed(path, "branch", "unregistered")
        seed(path, "tag", "excluded")
        seed(path, "update-server-info")
        # Expose only the Git directory. No repository-local server commands.
        path.rename(path.with_suffix(".source"))
        (path.with_suffix(".source") / ".git").rename(path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Fixture, directory=public))
    thread = threading.Thread(target=server.serve_forever, args=(0.03,), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def step(key, slot, script="check.py", code=None):
    value = code if code is not None else SCRIPTS[script]
    return dict(
        repo_key=key,
        slot=slot,
        argv=[sys.executable, "-I", script],
        reviewed_files={script: hashlib.sha256(value.encode()).hexdigest()},
    )


def project(origin, count=1, managed=False):
    keys = ["engine", "portal", "schema"][:count]
    steps = [step(k, slot) for k in keys if k != "schema" for slot in ("build", "unit_test")]
    if managed:
        steps.extend(
            [
                step("engine", "preview_start", "serve.py"),
                step("engine", "preview_healthcheck", "health.py"),
            ]
        )
    data = dict(
        transport_policy=registry.HTTP,
        controlled_http_origin=origin,
        command_profile=dict(
            profile_version="v1", steps=steps, cases={"A1": {"expected": "Verified"}}
        ),
        preview_mode=registry.MANAGED if managed else registry.HEADLESS,
        **{scope: {"wang": keys} for scope in ("write", "accept", "deliver")},
    )
    result = m.ProjectRow(
        id="sample",
        org_id="org-1",
        name="Sample",
        policy_version="sample-v1",
        readiness_status="READY",
        admission=data,
        checks_json="[]",
    )
    result.register_repositories(
        [
            dict(
                repo_key=k,
                display_name=k.title(),
                remote_origin=origin,
                project_path="team/" + k,
                gitlab_project_id=i + 1,
                default_target_branch=("stable/v3", "release", "snapshot")[i],
                node_selector="runner-sh-02",
                workspace_kind="REAL_GIT",
                repo_role="INTEGRATION_ONLY" if k == "schema" else "MODIFIABLE",
            )
            for i, k in enumerate(keys)
        ]
    )
    return result


def test_mirrors_and_worktrees(origin):
    p = project(origin)
    root = lab.root()
    a, b = uuid4().hex, uuid4().hex
    path = git.prepare(root, p, a, "engine")
    other = git.prepare(root, p, b, "engine")
    mirror = root / "mirrors/sample/engine.git"
    assert path == root / "runs" / a / "engine"
    assert seed(mirror, "rev-parse", "--is-bare-repository") == "true"
    assert seed(mirror, "for-each-ref", "--format=%(refname)") == "refs/heads/stable/v3"
    assert not seed(path, "branch", "--show-current") and not seed(mirror, "remote")
    assert seed(path, "rev-parse", "HEAD") == seed(other, "rev-parse", "stable/v3")
    assert "value.py" in {r["path"] for r in changes.sample(path)}
    assert not {r["path"] for r in changes.sample(path)} & {".env.local", "ignored.bin", "wide.md"}
    (path / "value.py").write_text("local")
    assert (other / "value.py").read_text() == "value = 1\n"
    with platform.exclusive(mirror.with_name("engine.lock")):
        with pytest.raises(HTTPException) as exc:
            git.prepare(root, p, uuid4().hex, "engine", timeout=0.01)
        assert exc.value.status_code == 503
        assert exc.value.detail["code"] == "REAL_REPO_MIRROR_UNAVAILABLE"
    git.remove(root, p.id, a, "engine")
    assert not path.exists() and other.is_dir()
    assert str(path) not in seed(mirror, "worktree", "list", "--porcelain")
    assert git.linked(root, b, "engine") == other


def test_missing_branch(origin):
    p = project(origin)
    rows = json.loads(p.repos_json)
    rows[0].update(target_branch="absent", default_target_branch="absent")
    p.register_repositories(rows)
    with pytest.raises(HTTPException) as exc:
        git.prepare(lab.root(), p, uuid4().hex, "engine")
    assert exc.value.detail["code"] == "REPO_TARGET_BRANCH_INVALID"


def patches(key):
    return [
        dict(repo_key=key, path="new/file.ts", operation="CREATE", content="export const a = 1;"),
        dict(repo_key=key, path="value.py", operation="MODIFY", content="value = 2\n"),
        dict(repo_key=key, path="notes.md", operation="DELETE", content=None),
    ]


def test_rollback_both_repos(origin):
    p = project(origin, 2)
    run = uuid4().hex
    roots = {k: git.prepare(lab.root(), p, run, k) for k in p.repositories}
    before = lab.snapshot(run, roots)
    data = patches("engine") + patches("portal")
    touched = []

    def guard(key):
        if key == "portal" and len(touched) >= 5:
            raise PermissionError()

    with pytest.raises(PermissionError), changes.rollback(run, roots):
        changes.apply(run, roots, data, guard, touched.append)
    assert len(touched) == 5 and lab.matches(run, before)
    assert all(not (path / "new").exists() for path in roots.values())
    with changes.rollback(run, roots):
        commits = changes.apply(run, roots, data, lambda k: None, touched.append)
    assert all(before[k] != sha for k, sha in commits.items())
    for path in roots.values():
        assert not (path / "notes.md").exists()
        assert (path / "new/file.ts").exists() and (path / "value.py").read_text() == "value = 2\n"
    assert lab.matches(run, commits)


@pytest.mark.parametrize(
    "bad",
    [
        "../x.py",
        "/root.py",
        "C:/bad.py",
        "file.ts:other",
        "x\\y.py",
        "NUL.py",
        "a./file.py",
        "a/.GiT/config.py",
        ".env.test",
        "x/../y.py",
        "//host/share.py",
        "test~1.py",
        "a//b.py",
    ],
)
def test_paths(bad):
    with pytest.raises(ValueError):
        changes.name(bad)


def test_links_and_private_state(tmp_path, monkeypatch):
    (tmp_path / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        platform.child(tmp_path, "link/a.py")
    target = tmp_path / "value.py"
    target.write_text("unchanged")
    os.link(target, tmp_path / "alias")
    with pytest.raises(ValueError):
        changes.inspect_change(tmp_path, patches("engine")[1])
    target.chmod(0o644)
    with pytest.raises(ValueError):
        platform.check_private(target)
    monkeypatch.setattr(Path, "is_junction", lambda p: p.name == "junction")
    with pytest.raises(ValueError):
        platform.child(tmp_path, "junction/file")


def test_platform_controls(tmp_path, monkeypatch):
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    for name in ("linux", "darwin", "windows"):
        monkeypatch.setattr(platform, "family", lambda: name)
        expected = "npipe:" if name == "windows" else "unix:"
        assert platform.docker_endpoint().startswith(expected)
    monkeypatch.setenv("DOCKER_HOST", "tcp://invalid:1")
    with pytest.raises(ValueError):
        platform.docker_endpoint()
    with git.askpass(tmp_path, dict(username="fixture", password=uuid4().hex)) as env:
        helper = Path(env["GIT_ASKPASS"])
        assert helper.exists() and env["OT_PASS"] not in helper.read_text()
        assert env["OT_PASS"] not in repr(env)
    assert not helper.exists()


@pytest.mark.parametrize(
    "origin",
    [
        "http://example.test:8080",
        "http://8.8.8.8:8080",
        "http://169.254.1.1:8080",
        "http://[::ffff:127.0.0.1]:8080",
        "http://10.1.2.3",
        "https://x@invalid.test",
        "https://invalid.test/path",
        "https://invalid.test?data",
        "https://invalid.test#ref",
    ],
)
def test_origins(origin):
    assert not registry.origin_allowed(origin, origin)


def test_ai_only_typed_text_patches():
    context = dict(files={"engine": {}}, workspace_kind="REAL_GIT")
    change = patches("engine")
    assert port.validate(port.CoderProfile, context, dict(files=change))["files"] == change
    for extra in (
        change[0],
        dict(change[0], path=".env.local"),
        dict(change[0], path="new/other.py", content="\x01"),
        dict(change[0], repo_key="schema"),
        dict(change[0], command="forbidden"),
    ):
        with pytest.raises(ValueError):
            port.validate(port.CoderProfile, context, dict(files=[*change, extra]))

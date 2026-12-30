import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from orchestrail_v2.node import state
from orchestrail_v2.runner import process, profile, preview
from orchestrail_v2.runner.output import LIMIT
from test_generic_repo_workspace import project, step

ORIGIN = "http://127.0.0.1:39101"


def configure(tmp_path, code, slot="unit_test", limit=3):
    root = tmp_path / "engine"
    root.mkdir(exist_ok=True)
    (root / "check.py").write_text(code)
    p = project(ORIGIN)
    steps = p.admission["command_profile"]["steps"]
    steps[:] = [s for s in steps if s["slot"] != slot]
    steps.append(dict(step("engine", slot, code=code), timeout_seconds=limit))
    command = next(s for s in profile.profile(p).steps if s.slot == slot)
    return p, root, command


@pytest.mark.parametrize(
    "slot,expected",
    [
        ("build", "BUILD_COMPILE_FAILURE"),
        ("unit_test", "TEST_ASSERTION_FAILURE"),
        ("lint", "LINT_FAILURE"),
        ("install", "ENV_COMMAND_ERROR"),
    ],
)
def test_failure_attribution(tmp_path, slot, expected):
    result = process.execute(*configure(tmp_path, "raise SystemExit(2)", slot))
    assert result.status == expected
    assert result.category == ("ENV_INTERRUPTED" if slot == "install" else "FUNCTIONAL_FAILURE")


def test_environment_and_exact_argv(tmp_path, monkeypatch):
    for name in (
        "ORCHESTRAIL_API_KEY",
        "CLEAN_SECRET_KEY",
        "GITLAB_USER",
        "QUARANTINE_KEY",
        "HTTP_PROXY",
        "https_proxy",
        "SSH_AUTH_SOCK",
        "PYTHONPATH",
        "CI_SECRET",
    ):
        monkeypatch.setenv(name, uuid4().hex)
    code = """
import os
assert set(os.environ) <= {'PATH','HOME','LC_CTYPE','LC_ALL','LANG','TMPDIR','__CF_USER_TEXT_ENCODING','SYSTEMROOT','USERPROFILE','TEMP','TMP'}
print("approved")
"""
    p, path, command = configure(tmp_path, code)
    result = process.execute(p, path, command)
    assert result.status == "PASS" and result.data.strip() == b"approved"
    for argv in ([*command.argv, "extra"], ["sh", "-c", "exit"], []):
        result = process.execute(p, path, command, argv=argv)
        assert result.status == "COMMAND_NOT_ALLOWED" and result.category == "ENV_INTERRUPTED"
    (path / "check.py").write_text("raise SystemExit(42)")
    assert process.execute(p, path, command).status == "COMMAND_NOT_ALLOWED"
    assert sys.executable not in str(profile.summary(p))


@pytest.mark.parametrize(
    "bad",
    [
        dict(argv=["bash", "-c", "exit"]),
        dict(argv=["node", "unapproved.js"]),
        dict(argv=["npm", "run", "build"]),
        dict(argv=["git", "status"]),
        dict(cwd="../"),
        dict(timeout_seconds=301),
        dict(slot="release"),
        dict(shell=True),
        dict(argv=["./build"]),
        dict(argv=["echo", "$(pwd)"]),
    ],
)
def test_policy_rejects(bad):
    p = project(ORIGIN)
    p.admission["command_profile"]["steps"][0].update(bad)
    with pytest.raises(HTTPException) as exc:
        profile.profile(p)
    assert exc.value.status_code == 422 and exc.value.detail["code"] == "COMMAND_NOT_ALLOWED"


def test_compiler_dependency_and_tool_outage(tmp_path):
    p, path, command = configure(tmp_path, "print('network is unreachable');raise SystemExit(1)")
    assert process.execute(p, path, command).status == "ENV_COMMAND_ERROR"
    p.admission["command_profile"]["steps"][0].update(
        argv=["missing-build-tool"], reviewed_files={}
    )
    command = profile.profile(p).steps[0]
    assert process.execute(p, path, command).status == "ENV_COMMAND_ERROR"


def test_child_resource_caps(tmp_path):
    code = """
import sys
if sys.platform == "win32":
    import ctypes
    status = ctypes.c_int()
    assert ctypes.windll.kernel32.IsProcessInJob(-1, None, ctypes.byref(status)) and status.value
else:
    import resource
    assert resource.getrlimit(resource.RLIMIT_CORE) == (0, 0)
    lower, upper = resource.getrlimit(resource.RLIMIT_FSIZE)
    assert 0 < lower <= upper <= 1024**3
"""
    assert process.execute(*configure(tmp_path, code)).status == "PASS"


def test_group_memory_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(process.sys, "platform", "darwin")
    monkeypatch.setattr(process, "darwin_memory", lambda group: 2 * 1024**3 + 1)
    result = process.execute(*configure(tmp_path, "import time;time.sleep(3)", limit=2))
    assert result.status == "ENV_COMMAND_ERROR" and result.duration_ms < 2000


def test_timeout_kills_descendant(tmp_path):
    code = """
import sys, subprocess, time
subprocess.Popen([sys.executable,'-I','-c',"import time;time.sleep(1.35);open('late','w').close()"])
time.sleep(10)
"""
    p, path, command = configure(tmp_path, code, limit=1)
    result = process.execute(p, path, command)
    assert result.status == "COMMAND_TIMEOUT" and result.duration_ms < 4000
    time.sleep(0.6)
    assert not (path / "late").exists()


@pytest.mark.parametrize("offset", [0, 65534, LIMIT - 4, LIMIT + 30])
def test_full_stream_quarantine(tmp_path, monkeypatch, offset):
    marker = uuid4().hex
    monkeypatch.setenv("CLEAN_SECRET_KEY", marker)
    code = f"import sys;sys.stdout.write('x'*{offset}+{marker!r}+'y'*{LIMIT + 1})"
    result = process.execute(*configure(tmp_path, code, limit=10))
    assert result.category == "EVIDENCE_INCOMPLETE" and result.status == "QUARANTINED"
    assert marker.encode() not in result.data and result.truncated
    assert len(result.data) < 128 and marker not in repr(result)


def test_tail_is_bounded(tmp_path):
    result = process.execute(
        *configure(tmp_path, f"print('z'*{LIMIT + 32});print('complete')", limit=10)
    )
    assert result.status == "PASS" and result.truncated and len(result.data) <= LIMIT
    assert result.data.endswith(b"complete\n")


@pytest.mark.parametrize(
    "path",
    ["//example.test", "abc/../x", "http://x", "x%2fy", ".git/config", "x\\y", "x?u=y", "x#f"],
)
def test_proxy_denies_url_injection(path):
    assert not preview.valid(path)


def test_proxy_host_and_origin_boundaries():
    url = "http://127.0.0.1:18999"
    assert preview.same_origin(url, url + "/assets/index.css")
    assert preview.same_origin(url, url + "/api/sample")
    for value in (
        url + "@example.test/x",
        url + "0/b",
        "http://localhost:18999/",
        "https://127.0.0.1:18999/",
        url + "/../test",
        url + "/%2f%2f",
        "ws://localhost/",
    ):
        assert not preview.same_origin(url, value)


def test_nonrecoverable_browser_block():
    code = "EGO_LITE_USER_TAKEOVER"
    lost = state.error(code, retryable=False)
    assert not lost["retryable"] and not lost["counts_against_fix_limit"]
    assert (
        state.error(code)["retryable"] and not state.error(code, reason="HANDLE_LOST")["retryable"]
    )
    with pytest.raises(HTTPException) as exc:
        state.raise_block(lost)
    assert not exc.value.detail["retryable"]


def test_managed_ego_reuses_only_the_enrolled_round(tmp_path, monkeypatch):
    import json
    from pathlib import Path

    from orchestrail_v2.browser import ego_lite, port
    from orchestrail_v2.browser.stub import fixture_png

    calls = []

    def invoke(action, script):
        assert action == "nodejs"
        params = json.loads(script.splitlines()[0].removeprefix("const p = ").removesuffix(";"))
        if "path" not in params:
            calls.append("finish")
            return "OT:FINISHED"
        assert (
            params["managed"]
            and "ctx.routeWebSocket" in script
            and "url.origin !== origin" in script
        )
        assert "route.abort()" in script and "req.method() !== 'GET'" in script
        calls.append(params["continuation"])
        Path(params["path"]).write_bytes(fixture_png(True))
        return "OT:RESULT:pass"

    inst = SimpleNamespace(directory=tmp_path, profile="one-test", invoke=invoke)
    monkeypatch.setattr(ego_lite, "verified", lambda: inst)
    run = uuid4().hex
    steps = [port.Step(ORIGIN, run, 1, ac, managed=True) for ac in ["A1", "A2"]]
    driver = ego_lite.EgoLiteRunner()
    result = driver.managed_results(steps)
    assert list(result) == ["A1", "A2"] and all(r.passed for r in result.values())
    assert calls == [False, True, "finish"]
    lost = driver.managed_results(
        [port.Step(ORIGIN, run, 1, "A1", dict(handback=True), managed=True)]
    )
    assert lost["A1"].code == ego_lite.TAKEOVER and lost["A1"].retryable is False


def test_native_lock_and_windows_cleanup_simulation(tmp_path, monkeypatch):
    import types
    from orchestrail_v2.workspace import platform

    calls = []
    real = platform.os
    fake = types.SimpleNamespace(name="nt", lseek=real.lseek, SEEK_SET=real.SEEK_SET)
    win = SimpleNamespace(LK_NBLCK=2, LK_UNLCK=0, locking=lambda *args: calls.append(args))
    with (tmp_path / "lock").open("w") as file:
        with monkeypatch.context() as mp:
            mp.setitem(sys.modules, "msvcrt", win)
            mp.setattr(platform, "os", fake)
            platform._lock(file.fileno())
            platform._lock(file.fileno(), True)
    assert [r[1:] for r in calls] == [(2, 1), (0, 1)]
    folder = tmp_path / "busy"
    folder.mkdir()
    original = platform.shutil.rmtree
    attempts = []

    def delayed(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise PermissionError()
        original(path)

    monkeypatch.setattr(platform.shutil, "rmtree", delayed)
    monkeypatch.setattr(platform, "os", fake)
    platform.remove_tree(folder)
    assert len(attempts) == 2 and not folder.exists()


def test_windows_acl_fail_closed_simulated(tmp_path, monkeypatch):
    from orchestrail_v2.workspace import platform

    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setattr(platform, "run_child", lambda *args, **kw: SimpleNamespace(returncode=1))
    with pytest.raises(ValueError):
        platform._windows_acl(tmp_path)
    monkeypatch.setattr(platform, "run_child", lambda *args, **kw: SimpleNamespace(returncode=0))
    platform._windows_acl(tmp_path)

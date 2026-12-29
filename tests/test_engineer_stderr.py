"""Synthetic errors and disposable control files only. Never run the installed provider."""

from contextlib import nullcontext
import importlib
import json
from pathlib import Path
import sys
import time

import pytest

from orchestrail_v2.ai.drivers import engineer as eng, engineer_trace as trace, live
from orchestrail_v2.ai.drivers.engineer_stderr import Classifier


@pytest.mark.parametrize(
    ("sample", "label"),
    [
        ("EACCES: permission denied", "DENIED"),
        ("EPERM: operation not permitted", "DENIED"),
        ("ENOENT: no such file or directory", "NOT_FOUND"),
        ("SQLITE_CANTOPEN", "STORAGE"),
        ("ConfigInvalidError", "CONFIG"),
        ("Error: configuration is invalid", "CONFIG"),
        ("message or pipe data to stdin", "INPUT"),
        ("Unknown argument: fixture", "USAGE"),
        ("AgentNotFoundError", "AGENT"),
        ("Agent fixture not found", "AGENT"),
        ("ProviderModelNotFoundError", "MODEL"),
        ("ProviderInitError", "PROVIDER"),
        ("Please log in", "AUTH"),
        ("请先登录", "AUTH"),
        ("failed to refresh", "AUTH"),
        ("Proxy connection error", "PROXY"),
        ("fetch failed", "NETWORK"),
        ("ECONNREFUSED", "NETWORK"),
        ("failed to create session", "SESSION"),
        ("TypeError: test", "RUNTIME"),
        ("TypeError: test\nEACCES", "MIXED"),
        ("unclassified", "UNKNOWN"),
        ("session cache token", "UNKNOWN"),
        ("", "UNKNOWN"),
    ],
)
def test_classification_whole_and_bytewise(sample, label):
    data = sample.encode()
    for length in (1, 3, 4096):
        c = Classifier()
        for start in range(0, len(data), length):
            c.feed(data[start : start + length])
        result = c.finish()
        assert result["reason"] == label
        assert result["stderr_seen"] == bool(sample)
        assert not c._pending


def test_signals_and_place_are_static_only():
    c = Classifier()
    c.feed(b"\x1b[31mEP")
    c.feed(b"ERM:\x1b[0m mkdir /data/engineer/log/UNTRUSTED1\n")
    c.feed(b"ERR EACCES: open /data/engineer/UNTRUSTED2.db\n")
    c.feed(b"Bearer UNTRUSTED3\n")
    c.feed(b"raw-text-UNTRUSTED4")
    result = c.finish()
    assert result["locations"] == ["DATABASE", "LOG"]
    assert result["operations"] == ["MKDIR", "OPEN"]
    assert result["signals"] == ["DENIED"]
    assert "UNTRUSTED" not in json.dumps(result)
    assert "UNTRUSTED" not in repr(vars(c))


def test_skip_oversized_lines_and_drain_past_budget():
    c = Classifier()
    c.feed(b"EACCES" + b"x" * Classifier.MAX_LINE + b"\n")
    c.feed(b"ECONNREFUSED\n" + b"z" * Classifier.LIMIT + b"\n")
    c.feed(b"SQLITE_CANTOPEN")
    r = c.finish()
    assert r["stderr_cut"] == 1 and r["signals"] == ["NETWORK"]
    assert not c._pending


def child(root, source, valid=lambda: True, timeout=5):
    return eng._exchange(
        [sys.executable, "-IBc", source],
        root,
        {},
        b"x" * 196608,
        time.monotonic() + timeout,
        valid,
    )


def test_pipe_pressure_failure_and_no_transcript(tmp_path, capfd):
    source = """
import os,sys
os.write(2,b'EA')
os.write(2,b'CCES: open /state/engineer/DO_NOT_PERSIST\\n')
for _ in range(256): os.write(2,b'Y'*4096)
sys.stdin.buffer.read()
os.write(1,b'DO_NOT_PERSIST')
sys.exit(1)
"""
    with (
        trace.capture(diagnose=True) as d,
        pytest.raises(live.Failure) as exc,
        trace.stage("RUN"),
    ):
        child(tmp_path, source)
    row = d.rows[0]
    assert row["exit"] == row["stdin_done"] == row["stderr_cut"] == 1
    assert row["reason"] == "DENIED" and row["locations"] == ["STATE"]
    assert "DO_NOT_PERSIST" not in json.dumps(vars(d)) + repr(exc.value)
    assert not list(tmp_path.iterdir())
    assert capfd.readouterr() == ("", "")
    assert not trace.diagnosing()


@pytest.mark.parametrize(
    "diagnose,stage", [(False, "RUN"), (True, "WORK_LOGIN"), (True, "INPUT")]
)
def test_off_by_default_and_run_only(diagnose, stage):
    with trace.capture(diagnose=diagnose), trace.stage(stage):
        assert trace.stderr_classifier() is None


@pytest.mark.parametrize("timeout,reason", [(0.35, "TIMEOUT"), (5, "FENCE")])
def test_drain_does_not_mask_timeout_or_cancellation(tmp_path, timeout, reason):
    source = """
import os
os.write(2,b'unknown synthetic input\\n')
while True: os.write(2,b'z'*8192)
"""
    with (
        trace.capture(diagnose=True) as d,
        pytest.raises(live.Failure),
        trace.stage("RUN"),
    ):
        child(
            tmp_path,
            source,
            lambda: timeout < 1 or not d.rows[0].get("started"),
            timeout,
        )
    row = d.rows[0]
    assert row["result"] == reason and row["signal"] == 9
    assert row["reason"] == "UNKNOWN" and row["stdin_done"] == 0


def test_contract_is_independent_of_host_write_bits(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    n = importlib.import_module("native197")
    e = n.launcher
    root = tmp_path.resolve()
    base = root / "temp"
    base.mkdir(mode=0o700)
    ident = root / "blank"
    monkeypatch.setattr(e, "APP", root)
    monkeypatch.setattr(e, "INSTANCE", ident)
    monkeypatch.setattr(e, "tunnel", lambda: nullcontext(18901))
    with e.isolated(base) as (cmd, opts):
        cwd, env = opts["cwd"], opts["env"]
        policy = cwd / "engineer.json"
        role = "ot-plan"
        path = cwd / ".engineer/agents/ot-plan.md"
        path.parent.mkdir(mode=0o700, parents=True)
        path.write_text(n.role_file(base, role))
        path.chmod(0o600)
        policy.chmod(0o600)
        cmd[-2] += (
            f'(deny network-bind network-inbound)(allow file-read* (literal "{ident}/data/engineer/auth.json"))(deny file-write* (subpath "{ident}"))'
        )
        n.trial.restrict(cmd, env, 18080)
        args = eng.invocation({"model": eng.MODEL}, "PLANNER")[0]

        def verify(key=None):
            with trace.capture(diagnose=True) as d:
                with (
                    pytest.raises(ValueError) if key else nullcontext(),
                    trace.stage("CONTRACT"),
                ):
                    n.verify_launch(cmd, cwd, env, 18080, role, args)
                row = d.rows[0]
                zeros = [
                    k
                    for k in ("rules", "config", "role", "environment", "arguments")
                    if not row[k]
                ]
                assert zeros == ([key] if key else [])
                assert str(base) not in json.dumps(row)

        verify()
        cmd[-2] += "(deny network*)"
        verify("rules")
        cmd[-2] = cmd[-2].removesuffix("(deny network*)")
        env["UNTRUSTED"] = "DO_NOT_PERSIST"
        verify("environment")
        del env["UNTRUSTED"]
        args += ("--dir", "/")
        verify("arguments")
        args = args[:-2]
        path.write_text("x")
        verify("role")
        path.write_text(n.role_file(base, role))
        policy.write_text("x")
        verify("config")
        policy.unlink()
        policy.symlink_to(path)
        verify("config")


def test_pinned_public_metadata_is_the_only_permitted_rewrite(tmp_path, monkeypatch):
    import hashlib

    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    n = importlib.import_module("native197")
    p = tmp_path / "generated"
    p.touch(mode=0o600)
    marker = "fixture"
    monkeypatch.setattr(n, "SCHEMA_SHA256", hashlib.sha256(marker.encode()).hexdigest())
    contents = {"$schema": marker, **n.launcher.POLICY}
    expected = json.dumps(n.launcher.POLICY).encode()
    p.write_text(json.dumps(contents, indent=2))
    assert n.generated(p, expected, policy=True)
    assert not n.generated(p, expected)
    for value in (
        json.dumps({**contents, "$schema": "other"}),
        json.dumps({**contents, "tools": {"*": True}}),
        json.dumps({**contents, "autoupdate": 0}),
        json.dumps({**contents, "new": 1}),
        '{"$schema":"fixture",' + json.dumps(contents)[1:],
        '{"bad":',
        "x" * 17000,
    ):
        p.write_text(value)
        assert not n.generated(p, expected, policy=True)


def test_distinguish_background_from_terminal_and_ignore_untrusted_fields():
    c = Classifier()
    c.feed(b"ERROR 2026-01-01 service=models.dev fetch failed\n")
    c.feed(b"ERROR 2026-01-01 service=DO_NOT_PERSIST fetch failed\n")
    c.feed(b"Error: EPERM open /data/engineer/DO_NOT_PERSIST\n")
    r = c.finish()
    assert r["reason"] == "MIXED"
    assert r["terminal"] == ["DENIED"]
    assert r["counts"] == {
        "NETWORK": 2,
        "DENIED": 1,
        "SRC_CATALOG": 1,
        "SRC_LOG": 1,
        "SRC_TERMINAL": 1,
    }
    assert r["locations"] == ["DATA"] and r["operations"] == ["OPEN"]
    assert "DO_NOT_PERSIST" not in json.dumps(r)

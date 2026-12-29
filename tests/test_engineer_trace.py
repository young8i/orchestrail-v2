"""Only empty files, synthetic child processes and local counters. No credentials."""

import importlib
import json
from pathlib import Path
import sys
import time

import pytest

from orchestrail_v2.ai import port
from orchestrail_v2.ai.drivers import engineer as eng, engineer_trace as trace, live


def invoke(tmp_path, code, *, data=b"dummy", valid=lambda: True, timeout=5):
    return eng._exchange(
        [sys.executable, "-IBc", code],
        tmp_path,
        {},
        data,
        time.monotonic() + timeout,
        valid,
    )


def test_child_exit_order_counters_and_redaction(tmp_path):
    with trace.capture() as diag:
        with trace.stage("WORK_LOGIN"):
            invoke(tmp_path, "import sys;sys.stdin.read()", data=b"")
        with pytest.raises(live.Failure), trace.stage("RUN"):
            invoke(
                tmp_path,
                """
import sys
sys.stdin.read()
sys.stderr.write('DO_NOT_PERSIST')
print('{"type":"text","part":{"text":"DO_NOT_PERSIST"}}')
print('{"type":"DO_NOT_PERSIST"}')
print("DO_NOT_PERSIST")
raise SystemExit(17)
""",
            )
        with pytest.raises(ValueError), trace.stage("PARSE"):
            raise ValueError("DO_NOT_PERSIST")
        with pytest.raises(ValueError), trace.stage("DO_NOT_PERSIST"):
            pytest.fail()
        diag.count("DO_NOT_PERSIST")
        diag.count("ALLOW")
    assert trace.active() is None
    assert "DO_NOT_PERSIST" not in json.dumps(vars(diag))
    assert diag.gate == {"ALLOW": 1}
    assert diag.events == {"text": 1, "other": 2}
    assert [(r["seq"], r["stage"], r["result"]) for r in diag.rows] == [
        (1, "WORK_LOGIN", "OK"),
        (2, "RUN", "EXIT"),
        (3, "PARSE", "INVALID"),
    ]
    assert all(r["ms"] >= 0 for r in diag.rows)
    assert [r["stdin_present"] for r in diag.rows[:2]] == [0, 1]
    for row, code in zip(diag.rows, [0, 17]):
        assert row["stdin_done"] == row["started"] == row["ended"] == 1
        assert row["exit"] == code


def test_child_timeout_cancel_signal_and_incomplete_input(tmp_path):
    with trace.capture() as diag:
        for opts, error in [
            ({"timeout": 0}, "TIMEOUT"),
            ({"valid": lambda: False}, "FENCE"),
            ({"timeout": 0.15}, "TIMEOUT"),
        ]:
            with pytest.raises(live.Failure), trace.stage("RUN"):
                invoke(tmp_path, "import time; time.sleep(10)", **opts)
            assert diag.rows[-1]["result"] == error
        ok = iter([True, False])
        with pytest.raises(live.Failure), trace.stage("RUN"):
            invoke(tmp_path, "import time; time.sleep(10)", valid=lambda: next(ok))
        with pytest.raises(live.Failure), trace.stage("RUN"):
            invoke(tmp_path, "import os,signal;os.kill(os.getpid(), signal.SIGTERM)")
        with pytest.raises(BrokenPipeError), trace.stage("RUN"):
            invoke(tmp_path, "import os;os.close(0)", data=b"x" * eng.MAX_BYTES)
    assert all("started" not in r for r in diag.rows[:2])
    for r in diag.rows[2:4]:
        assert r["started"] == r["ended"] == 1 and r["signal"] == 9
    assert diag.rows[3]["result"] == "FENCE"
    assert diag.rows[4]["signal"] == 15 and diag.rows[4]["result"] == "EXIT"
    assert diag.rows[5]["stdin_done"] == 0 and diag.rows[5]["result"] == "PIPE"


@pytest.mark.parametrize("probe", [True, False])
@pytest.mark.parametrize("stop", ["LOGIN", "CONFIG", "ROLE", "CATALOG"])
def test_repeated_metadata_failures_have_distinct_phases(
    tmp_path, monkeypatch, probe, stop
):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    native = importlib.import_module("native197")
    root = tmp_path.resolve()
    identity = root / "empty"
    for path in (identity, identity / "data", identity / "data/engineer"):
        path.mkdir(mode=0o700)
    (identity / "data/engineer/auth.json").touch(mode=0o600)
    monkeypatch.setattr(native.launcher, "APP", root)
    monkeypatch.setattr(native.launcher, "INSTANCE", identity)
    monkeypatch.setattr(native.launcher, "check_install", lambda: None)
    monkeypatch.setattr(native, "effective", lambda *a: None)
    parts = ["HOME", "LOGIN", "CONFIG", "ROLE", "CATALOG"]
    calls = iter(parts[1:])

    def offline(command, cwd, env, data, deadline, valid):
        assert not data and "run" not in command
        if next(calls) == stop:
            raise live.Failure(port.UNAVAILABLE, reason="CLI_EXIT_ERROR")
        return b'{"loggedIn":true}'

    monkeypatch.setattr(eng, "_exchange", offline)
    with trace.capture() as diag, pytest.raises(live.Failure):
        with native.fresh("ot-plan", 1, lambda: True, probe=probe):
            pytest.fail()
    prefix = "PROBE_" if probe else "WORK_"
    assert [r["stage"] for r in diag.rows] == [
        prefix + p for p in parts[: parts.index(stop) + 1]
    ]
    assert diag.rows[-1]["result"] == "EXIT"
    assert trace.active() is None
    assert len(list(root.iterdir())) == 1


def test_trace_only_accepts_known_event_and_proxy_categories(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    h = importlib.import_module("model_http197")
    assert "access_log off;" in h.config("192.0.2.1", 18080, tmp_path)
    with trace.capture() as diag, trace.stage("RUN"):
        conf = h.config("192.0.2.1", 18080, tmp_path)
        assert "log_format fixed '$edge_class'; access_log events.count fixed;" in conf
        trace.count_events(b'{"type":"error"}\n' * 140)
        trace.count_events(b'{"type":"reasoning"}\n{"type":"tool_use"}')
    assert diag.events == {"error": 128, "overflow": 1, "reasoning": 1, "tool_use": 1}

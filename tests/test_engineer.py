import json

import pytest
from orchestrail_v2.ai import port, probe
from orchestrail_v2.ai.drivers import engineer as eng, live


def test_reserved(monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "cli_agent")
    monkeypatch.setenv("ORCHESTRAIL_AI_MODEL", eng.MODEL)
    monkeypatch.setattr(live, "cli", lambda *a: pytest.fail())
    monkeypatch.setattr(probe, "cli", lambda *a: pytest.fail())
    for profile in (port.PlannerProfile, port.CoderProfile, port.ReviewerProfile):
        assert port.config(profile) == ("cli_agent", eng.MODEL)
        with pytest.raises(live.Failure) as error:
            live.CliAgentExecutor(
                profile, eng.MODEL, 1, lambda: True, "", False
            ).execute({"diffs": {}})
        assert error.value.code == port.UNAVAILABLE
    assert not probe.probe()
    monkeypatch.setenv("ORCHESTRAIL_AI_MODEL", eng.MODEL + "/other")
    assert not port.config(port.PlannerProfile)[1]


def test_offline():
    payload = {"model": eng.MODEL, "messages": ["--continue"]}
    argv, stdin = eng.invocation(payload)
    assert argv[1:] == ("run", "-m", eng.MODEL, "--format", "json")
    assert json.loads(stdin) == payload
    rows = [
        dict(type="step_start"),
        dict(type="text", part=dict(type="text", text='{"files":[]}')),
        dict(
            type="step_finish", part=dict(reason="stop", tokens=dict(input=5, output=3))
        ),
    ]

    def wire(*events):
        return b"\n".join(
            json.dumps({"sessionID": "fixture", **e}).encode() for e in events
        )

    assert eng.decode(wire(*rows))["usage"]["total_tokens"] == 8
    for event in [
        dict(type="tool_use"),
        dict(type="error"),
        dict(rows[1], sessionID="other"),
    ]:
        with pytest.raises(ValueError):
            eng.decode(wire(rows[0], event, *rows[1:]))
    for data in (
        wire(*rows[:-1]),
        wire(*rows, rows[-1]),
        wire(*rows).replace(b"stop", b"length"),
        wire(*rows).replace(b"5", b"true"),
    ):
        with pytest.raises(ValueError):
            eng.decode(data)

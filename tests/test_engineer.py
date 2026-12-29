import json

import pytest
from orchestrail_v2.ai import port, probe
from orchestrail_v2.ai.drivers import engineer as eng, live


def test_reserved(monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_AI_EXECUTOR", "cli_agent")
    monkeypatch.setenv("ORCHESTRAIL_AI_MODEL", eng.MODEL)
    monkeypatch.setattr(live, "cli", lambda *a: pytest.fail())
    monkeypatch.setattr(probe, "cli", lambda *a: pytest.fail())
    monkeypatch.setattr(
        eng,
        "capabilities",
        lambda *_: ("1.9.6", True, {"login", "logout", "info", "set"}),
    )
    monkeypatch.setattr(eng, "binary", lambda: __import__("pathlib").Path(__file__))
    for profile in (port.PlannerProfile, port.CoderProfile, port.ReviewerProfile):
        assert port.config(profile) == ("cli_agent", eng.MODEL)
        with pytest.raises(live.Failure) as error:
            live.CliAgentExecutor(
                profile, eng.MODEL, 1, lambda: True, "", False
            ).execute({"diffs": {}})
        assert error.value.code == port.UNAVAILABLE
    with pytest.raises(KeyError):
        probe.probe()
    monkeypatch.setenv("ORCHESTRAIL_AI_MODEL", eng.MODEL + "/other")
    assert not port.config(port.PlannerProfile)[1]


def test_offline():
    payload = {"model": eng.MODEL, "messages": ["--continue"]}
    argv, stdin = eng.invocation(payload, port.REVIEW)
    assert argv == (
        "run",
        "-m",
        eng.MODEL,
        "--agent",
        "ot-review",
        "--title",
        "ot196",
        "--no-chrome",
        "--format",
        "json",
    )
    assert json.loads(stdin) == payload
    rows = [
        dict(type="step_start", part=dict(type="step-start")),
        dict(type="text", part=dict(type="text", text='{"files":[]}')),
        dict(
            type="step_finish",
            part=dict(
                type="step-finish",
                reason="stop",
                tokens=dict(
                    input=5, output=3, cache=dict(read=0, write=0), reasoning=0
                ),
            ),
        ),
    ]

    def wire(*events):
        return b"\n".join(
            json.dumps(
                {
                    "sessionID": "fixture",
                    **e,
                    "part": {
                        "sessionID": "fixture",
                        "messageID": "one",
                        **e.get("part", {}),
                    },
                }
            ).encode()
            for e in events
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
    for field in ("reasoning", "read", "write"):
        with pytest.raises(ValueError):
            eng.decode(
                wire(*rows).replace(f'"{field}": 0'.encode(), f'"{field}": 1'.encode())
            )
    with pytest.raises(ValueError):
        eng.decode(wire(*rows).replace(b'"one"', b'"two"', 1))


def test_no_argv_extension(tmp_path):
    for args in [
        ("auth", "info"),
        ("run", "--attach"),
        ("run", "--command", "bad"),
        ("--help", "--file"),
    ]:
        with pytest.raises(ValueError):
            eng.process(tmp_path, args, b"", 0, lambda: True)


def test_roles_through_port(monkeypatch):
    calls = []

    def respond(argv, data, deadline, valid):
        doc = json.loads(data)
        calls.append(argv[4])
        assert (
            doc["model"] == eng.MODEL
            and doc["response_format"]["json_schema"]["strict"]
        )
        assert valid()

        def event(kind, **kw):
            return json.dumps(
                dict(
                    type=kind,
                    sessionID="fixture",
                    part=dict(
                        type=kind.replace("_", "-"),
                        sessionID="fixture",
                        messageID="one",
                        **kw,
                    ),
                )
            )

        return "\n".join(
            [
                event("step_start"),
                event("text", text='{"files":[]}'),
                event(
                    "step_finish",
                    reason="stop",
                    tokens=dict(
                        input=8, output=2, cache=dict(read=0, write=0), reasoning=0
                    ),
                ),
            ]
        ).encode()

    monkeypatch.setattr(eng, "provider", lambda *_: respond)
    for profile in (port.PlannerProfile, port.CoderProfile, port.ReviewerProfile):
        driver = live.CliAgentExecutor(profile, eng.MODEL, 1, lambda: True, "", False)
        result = driver.execute({"diffs": {}})
        assert driver.usage["total_tokens"] == 10 and result == {"files": []}
        if profile != port.CoderProfile:
            with pytest.raises(ValueError):
                port.validate(profile, {}, result)
    assert calls == ["ot-plan", "ot-code", "ot-review"]

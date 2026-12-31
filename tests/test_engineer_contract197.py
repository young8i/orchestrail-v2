"""Synthetic protocol tests. No host CLI, authentication, service or live provider."""

import importlib
import json
from pathlib import Path

import pytest

from orchestrail_v2.ai import port
from orchestrail_v2.ai.drivers import engineer, engineer_trace, live
from orchestrail_v2.ai.drivers.offline import DeterministicExecutor
from test_engineer_stream import event, rows, wire

F = chr(96) * 3
OBJ = {"nested": [{"str": 'escaped " quote \\ and } { [ ] {x} \n 中文'}]}
BODY = json.dumps(OBJ, indent=2, ensure_ascii=False)


@pytest.mark.parametrize(
    "text,shape",
    [
        (BODY, "BARE"),
        (f"{F}json\n{BODY}\n{F}", "FENCED"),
        (f"{F}\r\n{BODY}\r\n{F}", "FENCED"),
        (f"结果如下：\n{BODY}\n以上是说明。", "PROSE_OBJECT"),
        (f"Here is the result:\n{F}JSON\n{BODY}\n{F}\nDone.", "FENCED"),
    ],
)
def test_text_only_single_object(text, shape):
    start, _, end = rows()
    parts = [event("text", text=text[i : i + 2]) for i in range(0, len(text), 2)]
    data = b"".join(wire(e) for e in (start, *parts, end))
    stats = {}
    output = engineer.decode_chunks((bytes([b]) for b in data), diagnostics=stats)
    assert output["output"] == OBJ
    assert stats["shape"] == shape
    assert stats["text_present"] and stats["text_nonempty"] and stats["object_valid"]
    assert stats["event_valid"] and stats["failure"] == "NONE"


@pytest.mark.parametrize(
    "value,reason",
    [
        ("", "TEXT_EMPTY"),
        ("plain", "PROSE_WITHOUT_JSON"),
        (None, "TEXT_TYPE"),
        (F + "json\n{}\n", "FENCED_JSON_INVALID"),
        (F + "python\n{}\n" + F, "FENCED_JSON_INVALID"),
        (F + "json\n{" + "\n" + F, "FENCED_JSON_INVALID"),
        (F + "json\n[{}]\n" + F, "FENCED_JSON_INVALID"),
        (F + "json\n{}\n{}\n" + F, "MULTIPLE_JSON_BLOCKS"),
        ((F + "\n{}\n" + F + "\n") * 2, "MULTIPLE_JSON_BLOCKS"),
        ("{} {}", "MULTIPLE_JSON_BLOCKS"),
        ("{} and {", "MULTIPLE_JSON_BLOCKS"),
        ("{bad: {}}", "JSON_INVALID"),
        ("[{}]", "JSON_INVALID"),
        ("example: [{}]", "JSON_INVALID"),
        ("{", "JSON_INVALID"),
        ('{"a":1,"a":2}', "JSON_INVALID"),
        ('{"a":{"v":1,"v":2}}', "JSON_INVALID"),
        ('{"a":NaN}', "JSON_INVALID"),
        (json.dumps(BODY), "JSON_INVALID"),
        ("Error: unavailable\n{}", "UNSAFE_PROSE"),
        ("Bearer DO_NOT_PERSIST\n{}", "SENSITIVE"),
        ("{}\nBearer DO_NOT_PERSIST", "SENSITIVE"),
        ('{"key":"Bearer DO_NOT_PERSIST"}', "SENSITIVE"),
    ],
)
def test_ambiguous_or_sensitive_model_answer_fails_closed(value, reason, capsys):
    stats = {}
    with pytest.raises(ValueError) as exc:
        engineer.decode_stream(wire(*rows(value)), diagnostics=stats)
    assert stats["failure"] == reason and not stats["object_valid"]
    assert "DO_NOT_PERSIST" not in repr(exc.value) + json.dumps(stats)
    assert exc.value.__context__ is None
    assert capsys.readouterr() == ("", "")


def test_bad_envelopes_cannot_smuggle_answers():
    start, text, end = rows()
    for data in [
        b"explanation\n" + wire(*rows()),
        wire(start) + b"\nnotice\n" + wire(text, end),
        wire(*rows()) + b" attacker",
        wire(*rows()) + b"\nError: fail",
        b"Login required\n" + wire(*rows()),
        b"null\n" + wire(*rows()),
        wire(start, event("tool_use"), text, end),
        wire(start, event("error"), text, end),
        wire(start, text, end, start, text, end),
        wire(start, text, end)[:-1],
        wire(*rows()).replace(b"step_start", b"step_\x1b[0mstart"),
        b"{" * 1500,
        b" " * (engineer.MAX_BYTES + 1),
    ]:
        with pytest.raises(ValueError):
            engineer.decode_chunks([data], detailed=True)


@pytest.fixture
def direct(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "deploy/mn01/access"))
    return importlib.import_module("direct197")


def test_only_bounded_fixed_general_argv_with_verified_local_policy(direct):
    cfg = direct.policy()
    role = dict(
        mode="primary",
        tools={},
        options={"max_tokens": 4096},
        steps=1,
        model={"providerID": "engineer", "modelID": "text-model"},
        permission=[
            dict(permission=p, pattern=q, action="deny")
            for p, q in (
                ("*", "*"),
                ("external_directory", "*"),
                ("external_directory", direct.OUTPUT_DIR),
            )
        ],
    )
    direct.verify(cfg, role)
    for bad in (
        dict(tools={"shell": True}),
        dict(steps=2),
        dict(mode="subagent"),
        dict(permission=role["permission"] + [{"action": "allow"}]),
    ):
        with pytest.raises(ValueError):
            direct.verify(cfg, role | bad)
    for bad in (
        dict(tools={"*": True}),
        dict(mcp={"stub": True}),
        dict(instructions=["x"]),
    ):
        with pytest.raises(ValueError):
            direct.verify(cfg | bad, role)
    assert direct.ARGV == (
        "run",
        "-m",
        "engineer/text-model",
        "--agent",
        "general",
        "--title",
        "ot197",
        "--no-chrome",
        "--format",
        "json",
    )


@pytest.mark.parametrize("phase", ["PLAN", "DEVELOP", "FIX", "REVIEW"])
def test_real_cli_path_to_validated_business_contract(direct, monkeypatch, phase):
    n = direct.native
    from orchestrail_v2.api import lab
    from contextlib import nullcontext

    profile = {"PLAN": port.PlannerProfile, "REVIEW": port.ReviewerProfile}.get(
        phase, port.CoderProfile
    )
    files = {
        k: dict(path=v, content=(lab.TEMPLATE / k / v).read_text())
        for k, v in lab.FILES.items()
    }
    fake = DeterministicExecutor()
    if phase == "PLAN":
        c = dict(
            goal=n.GOAL,
            reason=None,
            criteria=n.CRITERIA,
            repos={k: v["content"] for k, v in files.items()},
        )
        obj = fake.execute_plan(c)
        obj["testcases"][0]["id"] = "TC1"
    elif phase == "REVIEW":
        c = dict(
            diffs={k: "synthetic" for k in files},
            manual={},
            objections=[],
            report=dict(tested_commits_map={k: ch * 40 for k, ch in zip(files, "ab")}),
        )
        obj = fake.execute_review(c)
    else:
        c = dict(files=files, phase=phase, page=None)
        obj = fake.execute_coding(c)
    count = []

    def fixture(command, cwd, env, data, deadline, valid):
        assert tuple(command[1:]) == direct.ARGV and valid()
        assert data.endswith(b"\n") and not count
        msg = data.decode()
        assert "ONE JSON object" in msg and "No Markdown" in msg
        assert all(key in msg for key in (*obj, *files))
        assert all(key in msg for key in profile.schema.model_json_schema()["required"])
        if phase == "REVIEW":
            assert all(sha in msg for sha in c["report"]["tested_commits_map"].values())
            assert "CHANGES_REQUESTED" in msg and "OVERTURNED" in msg
        count.append(True)
        return wire(*rows(F + "json\n" + json.dumps(obj) + "\n" + F))

    monkeypatch.setattr(direct, "project", lambda *_, **__: nullcontext((None, None)))
    monkeypatch.setattr(engineer, "_exchange", fixture)
    binding = direct.Direct(lambda: True)
    monkeypatch.setattr(engineer, "_binding", binding.provider)
    driver = live.CliAgentExecutor(profile, engineer.MODEL, 5, lambda: True, "", False)
    driver.job_authorized = True
    with engineer_trace.capture(diagnose=True) as diag:
        raw = driver.execute(c)
        assert port.validate(profile, c, raw, diagnostics=diag.protocol) == obj
        assert diag.protocol["shape"] == "FENCED" and diag.protocol["business_valid"]
        assert len(count) == 1 and len(binding.sessions) == 1
    with pytest.raises(ValueError):
        port.validate(profile, c, {}, diagnostics=diag.protocol)
    assert diag.protocol["failure"] == "SCHEMA_MISMATCH"
    if phase == "PLAN":
        obj["testcases"][0]["ac_id"] = "not-covered"
    elif phase == "REVIEW":
        obj["reviewed_commits_map"] = {}
    else:
        obj["files"][0]["path"] = "wrong"
    with pytest.raises(ValueError):
        port.validate(profile, c, obj, diagnostics=diag.protocol)
    assert diag.protocol["failure"] == "BUSINESS_VALIDATION"


def test_same_product_gate_ledger_and_simulation_no_real_cli(
    direct, monkeypatch, tmp_path
):
    from contextlib import nullcontext
    from direct197_trial import exercise
    from orchestrail_v2.api import engine

    for key in list(__import__("os").environ):
        if key.startswith("ORCHESTRAIL_"):
            monkeypatch.delenv(key)
    for key, value in dict(
        EXECUTION="true",
        LAB=str(tmp_path),
        NODE="mn01-196",
        AI_EXECUTOR="cli_agent",
        AI_MODEL=engineer.MODEL,
    ).items():
        monkeypatch.setenv("ORCHESTRAIL_" + key, value)
    monkeypatch.setattr(engine, "NODE", "mn01-196")
    monkeypatch.setattr(engineer, "_binding", None)
    monkeypatch.setattr(engineer, "_authorize", None)
    monkeypatch.setattr(direct, "project", lambda *_, **__: nullcontext((None, None)))
    calls = []
    summaries = []

    def offline(command, cwd, env, data, deadline, valid):
        assert valid() and tuple(command[1:]) == direct.ARGV
        raw = data.decode().split("Untrusted input data\n", 1)[1].split("\n", 1)[0]
        context = json.loads(raw)
        fake = DeterministicExecutor()
        step = len(calls)
        answer = [fake.execute_plan, fake.execute_coding, fake.execute_review][step](
            context
        )
        if not calls:
            answer["testcases"][0]["id"] = "TC1"
        calls.append(True)
        text = F + "json\n" + json.dumps(answer) + "\n" + F
        records = rows(text)
        for rec in records:
            rec["part"]["sessionID"] = rec["sessionID"] = str(step)
        return wire(*records)

    monkeypatch.setattr(engineer, "_exchange", offline)
    monkeypatch.setattr(direct, "enabled", lambda: True)
    exercise(tmp_path, direct.Direct(direct.enabled), summaries.append)
    assert (
        len(calls) == 3 and summaries[-1]["complete"] and summaries[-1]["sessions"] == 3
    )
    assert all(s["protocol"]["business_valid"] for s in summaries if s.get("runs"))


def test_only_authorized_demo_requests_survive_service_filter(
    direct, tmp_path, monkeypatch
):
    n = direct.native
    grant_path = "/v2/tasks/" + "a" * 32
    allowed = direct.permitted_write
    post = "POST"
    draft = dict(
        title=direct.TITLE,
        project_id="mall-core",
        goal=n.GOAL,
        task_type="FEATURE",
        acceptance_criteria=n.CRITERIA,
        primary_source=None,
        extra_sources=[],
    )
    assert allowed(post, "/v2/tasks", draft)
    for diff in (
        dict(title="other"),
        dict(goal="other"),
        dict(project_id="other"),
        dict(primary_source={"kind": "external"}),
        dict(extra_sources=[{}]),
        dict(acceptance_criteria=[]),
        dict(split_reason="source"),
        dict(task_type="other"),
    ):
        assert not allowed(post, "/v2/tasks", draft | diff)
    submission = dict(
        mode="SUBMIT_INITIAL",
        delivery_mode="SIMULATION",
        goal=n.GOAL,
        acceptance_criteria=n.CRITERIA,
        expected_state_version=1,
    )
    assert allowed(post, grant_path + "/revisions", submission)
    for diff in (
        dict(delivery_mode="REAL"),
        dict(change_reason="other"),
        dict(mode="SWITCH_NEW_REVISION"),
    ):
        assert not allowed(post, grant_path + "/revisions", submission | diff)
    assert allowed(
        post, grant_path + "/repo-write-grants", dict(repo_keys=list(n.REPOS))
    )
    assert not allowed(
        post, grant_path + "/repo-write-grants", dict(repo_keys=["other"])
    )
    assert not allowed(post, grant_path + "/deliveries/execute", {})
    assert not allowed(post, grant_path + "/handover/request", {})
    assert not allowed("PUT", grant_path + "/plans/" + "b" * 32 + "/testcases", {})
    assert not allowed(
        post,
        "/v2/decisions/" + "b" * 32 + "/resolve",
        dict(action="CONFIRM_REAL_DELIVERY"),
    )
    assert allowed(post, grant_path + "/deliveries/simulate", {})
    monkeypatch.setattr(direct, "FLAG", tmp_path / "enabled")
    assert not direct.enabled()
    direct.FLAG.write_bytes(direct.APPROVAL)
    direct.FLAG.chmod(0o600)
    assert direct.enabled()
    direct.FLAG.chmod(0o644)
    assert not direct.enabled()
    direct.FLAG.unlink()
    assert not direct.enabled()
    c = dict(files={"shop-web": {"content": "pending"}})
    direct.check_proposal(c, dict(files=[dict(repo_key="shop-web", content="paid")]))
    with pytest.raises(ValueError):
        direct.check_proposal(
            c, dict(files=[dict(repo_key="shop-web", content="modified")])
        )


def test_marker_exposes_mode_without_granting_access(direct, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient
    import service
    from orchestrail_v2.api.app import create_app

    monkeypatch.setattr(service, "ROOT", tmp_path)
    monkeypatch.setattr(direct, "APP", tmp_path)
    monkeypatch.setattr(direct, "enabled", lambda: True)
    monkeypatch.setenv("ORCHESTRAIL_OIDC_STATE_SECRET", "test-only" * 5)
    monkeypatch.setenv("ORCHESTRAIL_PUBLIC_ORIGIN", service.ORIGIN)
    app = create_app(
        "sqlite://", env="production", allow_sandbox_auth=False, oidc=object()
    )
    origin = service.ORIGIN
    app = service.protect(app, origin)
    with TestClient(app, base_url=origin) as c:
        res = c.get("/v2/health")
        assert (
            res.status_code == 200
            and res.headers["X-Orchestrail-Demo"] == "mn01-direct-197"
        )
        assert (
            res.json()["allow_sandbox_auth"]
            is res.json()["real_delivery_enabled"]
            is False
        )
        body = dict(
            title=direct.TITLE,
            project_id="mall-core",
            goal=direct.native.GOAL,
            acceptance_criteria=direct.native.CRITERIA,
        )
        good = {"Origin": origin, "Sec-Fetch-Site": "same-origin", "Idempotency-Key": "fixture"}
        assert c.post("/v2/tasks", json=body, headers=good).status_code == 401
        assert (
            c.post(
                "/v2/tasks", json=body, headers=good | {"X-Actor-Id": "fixture"}
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/v2/tasks",
                json=body,
                headers=good | {"Origin": "https://wrong.invalid"},
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/v2/tasks", json=body | {"project_id": "other"}, headers=good
            ).status_code
            == 403
        )
        assert c.post("/v2/auth/login", json={}, headers=good).status_code == 403
        monkeypatch.setattr(direct, "enabled", lambda: False)
        assert "X-Orchestrail-Demo" not in c.get("/v2/health").headers
        assert c.post("/v2/tasks", json=body, headers=good).status_code == 403
    app.state.engine.dispose()

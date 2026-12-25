from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, func, text

from orchestrail_v2.api.app import create_app
from orchestrail_v2.api.outbox import drain
from orchestrail_v2.persistence import models as m

AC = [dict(id=k, title="输入" + k, expected="显示" + k) for k in ["A1", "A2"]]
CREATE = dict(project_id="mall-core", title="测试任务", goal="验证")
SUBMIT = dict(
    mode="SUBMIT_INITIAL",
    expected_state_version=1,
    goal="验证",
    delivery_mode="SIMULATION",
    acceptance_criteria=AC,
)
SOURCE = dict(system="jira", space="shop", kind="issue", external_id="T-1")


@pytest.fixture(params=["sqlite", "postgres"])
def api(tmp_path, request):
    url = "sqlite:///" + str(tmp_path / "wave1.db")
    if request.param == "postgres":
        engine, env = request.getfixturevalue("cluster")
        url = env["ORCHESTRAIL_DATABASE_URL"]
        with engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE projects,users,idempotency_operations,control_audit,emergency_halts CASCADE"
                )
            )
    app = create_app(url, env="test", allow_sandbox_auth=True)
    with TestClient(app, base_url="http://testserver/v2/") as client:
        yield client


def send(c, path, data, user="wang", method="POST", key=None, status=200):
    res = c.request(
        method, path, json=data, headers={"X-Actor-Id": user, "Idempotency-Key": key or uuid4().hex}
    )
    assert res.status_code == status, res.text
    return res.json()


def detail(c, path):
    res = c.get(path, headers={"X-Actor-Id": "wang"})
    assert res.is_success, res.text
    return res.json()


def create(c, **kw):
    return "tasks/" + send(c, "tasks", dict(CREATE, **kw), status=201)["task_id"]


def waiting(c, factory):
    path = create(c)
    start = send(c, path + "/revisions", SUBMIT, status=202)
    assert start["state_version"] == 2
    assert detail(c, path)["open_decisions"] == []
    drain(factory)
    return path, detail(c, path)


def binding(view):
    d = view["open_decisions"][0]
    plan = view["plan_versions"][-1]
    payload = {
        key: plan[key]
        for key in ["confirmed_repos", "repo_baselines", "testcase_digest", "plan_version_id"]
    }
    return "decisions/" + d["id"] + "/resolve", dict(
        expected_state_version=view["task"]["state_version"],
        expected_todo_version=d["todo_version"],
        action="CONFIRM",
        payload=payload,
    )


def test_sources_admission_and_replay(api):
    assert api.get("/").status_code == 404
    assert send(api, "tasks", dict(CREATE, owner_user_id="li"), status=422)["error"]["details"][
        "missing_items"
    ]
    assert send(api, "tasks", CREATE, "ops", status=403)["error"]["code"] == "ROLE_FORBIDDEN"
    original = send(api, "tasks", dict(CREATE, primary_source=SOURCE), key="first", status=201)
    assert original == send(api, "tasks", dict(CREATE, primary_source=SOURCE), key="first", status=201)
    assert (
        send(api, "tasks", CREATE, key="first", status=409)["error"]["code"]
        == "IDEMPOTENCY_PAYLOAD_MISMATCH"
    )
    send(api, "tasks", dict(CREATE, primary_source=SOURCE), "li", status=201)
    path = create(api, extra_sources=[SOURCE])
    duplicates = send(api, path + "/sources/check-duplicates", SOURCE, key="dup")
    assert [d["task_id"] for d in duplicates] == [original["task_id"]]
    blocked = send(
        api, path + "/revisions", dict(SUBMIT, acceptance_criteria=[]), status=422, key="blocked"
    )
    assert blocked == send(
        api, path + "/revisions", dict(SUBMIT, acceptance_criteria=[]), status=422, key="blocked"
    )
    assert blocked["error"]["details"]["missing_items"] == ["acceptance_criteria", "explicit_split"]
    patch = dict(
        expected_state_version=2,
        split_from_task_id=original["task_id"],
        split_reason="拆分",
        acceptance_criteria=AC,
    )
    assert send(api, path, patch, method="PATCH")["missing_admission_items"] == []
    assert detail(api, path)["current_revision"]["extra_sources"] == [SOURCE]
    send(api, path + "/admission/resume", dict(expected_state_version=3), status=202)
    send(api, path, dict(patch, expected_state_version=4), method="PATCH", status=409)
    send(
        api,
        "_sandbox/access",
        dict(task_id=original["task_id"], user_id="wang", revoked=True, can_read_material=False),
        "ops",
    )
    for uri, body, key in [
        ("tasks", dict(CREATE, primary_source=SOURCE), "first"),
        (path + "/sources/check-duplicates", SOURCE, "dup"),
    ]:
        assert send(api, uri, body, key=key, status=403)["error"]["code"] == "PERMISSION_REVOKED"


def test_edit_replan_confirm_steps(api):
    factory = api.app.state.session_factory
    path, v = waiting(api, factory)
    url, confirm = binding(v)
    assert "mall-gateway" not in confirm["payload"]["confirmed_repos"]
    assert (
        send(
            api, url, dict(confirm, payload=dict(confirm["payload"], testcase_digest="bad")), status=409
        )["error"]["code"]
        == "APPROVAL_BINDING_INVALIDATED"
    )
    for actor in ("li", "admin", "manager", "audit", "security", "ops"):
        assert send(api, url, confirm, actor, status=403)["error"]["code"] == "OWNER_ONLY_FORBIDDEN"
    p = v["plan_versions"][0]
    plan_path = path + "/plans/" + p["plan_version_id"]
    edited = send(
        api,
        plan_path + "/testcases",
        dict(expected_state_version=3, expected_todo_version=1, plan="新方案", testcases=p["testcases"]),
        method="PUT",
    )
    assert edited["todo_version"] == 2
    assert send(api, url, confirm, status=409)["error"]["code"] == "STALE_TODO_VERSION"
    reject = dict(action="REJECT_REPLAN", expected_state_version=4, expected_todo_version=2)
    send(api, url, reject, status=422)
    send(api, url, dict(reject, reason="重拟"), status=202)
    drain(factory)
    v = detail(api, path)
    assert len(v["runs"]) == 1 and [p["plan_no"] for p in v["plan_versions"]] == [1, 2, 3]
    assert v["plan_versions"][1]["rejection_reason"] == "重拟"
    url, confirm = binding(v)
    with factory() as db:
        assert not db.scalar(select(m.OutboxRow).filter_by(command_type="DEVELOP"))
        assert not db.scalar(select(m.DeliveryAttemptRow))
    result = send(api, url, confirm, key="accept", status=202)
    assert result == send(api, url, confirm, key="accept", status=202)
    assert (
        send(api, url, dict(confirm, reason="x"), key="accept", status=409)["error"]["code"]
        == "IDEMPOTENCY_PAYLOAD_MISMATCH"
    )
    plan_path = path + "/plans/" + confirm["payload"]["plan_version_id"]
    supplement = dict(
        expected_state_version=result["state_version"],
        changed_testcases=[dict(id="A1", steps=["新步骤"])],
        reason="完善",
    )
    send(api, plan_path + "/steps-supplement", dict(supplement, goal="篡改"), status=422)
    for action in ("CANCEL", "CONFIRM"):
        partial = send(api, plan_path + "/steps-supplement", supplement)
        new = detail(api, path)["plan_versions"][-1]
        assert new["changed_ids"] == ["A1"] and new["testcases"][1] == p["testcases"][1]
        resolved = send(
            api,
            "decisions/" + partial["decision_id"] + "/resolve",
            dict(
                action=action, expected_state_version=partial["state_version"], expected_todo_version=1
            ),
            status=202,
        )
        supplement["expected_state_version"] = resolved["state_version"]
    with factory.begin() as db:
        run = db.get(m.TaskRunRow, p["run_id"])
        assert run.approved_plan_id == partial["plan_version_id"]
        run.testing_started_at = m.utcnow()
        assert (
            db.scalar(select(func.count()).select_from(m.OutboxRow).filter_by(command_type="DEVELOP"))
            == 1
        )
    send(
        api, path + "/plans/" + partial["plan_version_id"] + "/steps-supplement", supplement, status=409
    )
    send(
        api,
        "_sandbox/access",
        dict(task_id=v["task"]["id"], user_id="wang", revoked=True, can_read_material=False),
        "ops",
    )
    assert send(api, url, confirm, key="accept", status=403)["error"]["code"] == "PERMISSION_REVOKED"


def test_revision_and_halt(api):
    factory = api.app.state.session_factory
    path, v = waiting(api, factory)
    url, confirm = binding(v)
    send(api, path + "/next-revision-draft", dict(goal="下一版", acceptance_criteria=AC), method="PUT")
    current = detail(api, path)
    assert (
        current["next_revision_draft"]["goal"] == "下一版"
        and current["task"] == v["task"]
        and current["open_decisions"] == v["open_decisions"]
    )
    policy = "projects/mall-core/policy-packs"
    for k in ["automated_test", "independent_review", "owner_delivery_confirm", "owner_acceptance"]:
        body = dict(optional_checks=[dict(key=k, enabled=False)], change_reason="变更")
        assert (
            send(api, policy, body, "manager", status=422)["error"]["code"] == "MANDATORY_CHECK_LOCKED"
        )
    send(api, policy, body, "admin", status=403)
    body["optional_checks"][0]["key"] = "contract_check"
    release = send(api, policy, body, "manager")
    assert detail(api, path)["current_revision"] == v["current_revision"]
    halt = dict(scope_type="GLOBAL", scope_id="global", active=True, reason="暂停")
    send(api, "admin/emergency-halts", halt, "manager", status=403)
    send(api, "admin/emergency-halts", halt, "admin")
    assert (
        send(api, url, dict(confirm, expected_state_version=4), status=422)["error"]["code"]
        == "EMERGENCY_HALT_ACTIVE"
    )
    send(api, "admin/emergency-halts", dict(halt, active=False), "admin")
    assert detail(api, path)["available_actions"] == ["RESUME"]
    send(api, path + "/admission/resume", dict(expected_state_version=5), status=202)
    switched = send(
        api,
        path + "/revisions",
        dict(SUBMIT, expected_state_version=6, mode="SWITCH_NEW_REVISION"),
        status=202,
    )
    assert switched["pinned_policy_release_id"] == release["policy_version"]
    assert detail(api, path)["current_revision"]["revision_no"] == 2
    old = detail(api, path + "?revision_id=" + v["current_revision"]["id"])
    assert (
        not old["available_actions"]
        and not old["open_decisions"]
        and old["runs"][0]["status"] == "CANCELLED"
    )
    assert send(api, url, confirm, status=409)["error"]["code"] == "STALE_STATE_VERSION"
    with factory.begin() as db:
        db.get(m.TaskRunRow, switched["run_id"]).status = "STOP_UNKNOWN"
    assert (
        send(
            api,
            path + "/revisions",
            dict(SUBMIT, expected_state_version=7, mode="SWITCH_NEW_REVISION"),
            status=409,
        )["error"]["code"]
        == "ACTIVE_RUN_CONFLICT"
    )


def test_budget_and_expiry(api):
    factory = api.app.state.session_factory

    def configure(**config):
        with factory.begin() as db:
            db.get(m.ProjectRow, "mall-core").admission = config

    configure(estimated_cost=120, soft_limit=100, hard_limit=110, read_allowed=False)
    path = create(api)
    error = send(api, path + "/revisions", SUBMIT, status=422)["error"]
    assert error["details"]["missing_items"] == ["read_permission", "hard_budget"]
    grant = dict(
        task_id=path.split("/")[1],
        revision_id=error["details"]["revision_id"],
        extra_amount_limit=20,
        expires_at=(m.utcnow() + timedelta(hours=1)).isoformat(),
        reason="单次",
    )
    send(api, "admin/budget-overrides", grant, "manager", status=422)
    configure(estimated_cost=120, soft_limit=100, hard_limit=200)
    assert (
        send(api, path + "/admission/resume", dict(expected_state_version=2), status=428)["error"][
            "code"
        ]
        == "SOFT_BUDGET_APPROVAL_REQUIRED"
    )
    send(api, "admin/budget-overrides", grant, "wang", status=403)
    send(api, "admin/budget-overrides", grant, "manager")
    assert not detail(api, path)["runs"]
    send(api, path + "/admission/resume", dict(expected_state_version=4), status=202)
    drain(factory)
    view = detail(api, path)
    with factory.begin() as db:
        assert db.get(m.BudgetOverrideRow, grant["revision_id"]).consumed_at
        db.get(m.DecisionRow, view["open_decisions"][0]["id"]).expires_at = m.utcnow() - timedelta(
            hours=1
        )
    assert not detail(api, path)["open_decisions"]
    assert send(api, *binding(view), status=409)["error"]["code"] == "APPROVAL_BINDING_INVALIDATED"


def test_local_only_real_mode_and_project_gate(api, monkeypatch):
    import subprocess
    import socket
    from orchestrail_v2.api.outbox import dispatch
    from sqlalchemy.exc import DBAPIError

    factory = api.app.state.session_factory

    def denied(*args, **kwargs):
        pytest.fail("unexpected network or process launch")

    with monkeypatch.context() as guard:
        guard.setattr(subprocess, "Popen", denied)
        original = socket.socket.connect

        def unix_only(sock, address):
            if sock.family != socket.AF_UNIX:
                denied()
            return original(sock, address)

        guard.setattr(socket.socket, "connect", unix_only)
        path = create(api)
        send(api, path + "/revisions", dict(SUBMIT, delivery_mode="REAL"), status=202)
        drain(factory)
        view = detail(api, path)
        assert view["current_revision"]["delivery_mode"] == "REAL"
        url, body = binding(view)
        bad = dict(body["payload"], confirmed_repos=["mall-gateway"])
        send(api, url, dict(body, payload=bad), status=409)
        with factory() as db:
            assert not db.scalar(select(m.OutboxRow).filter_by(command_type="DEVELOP"))
            assert not db.scalar(select(m.DeliveryAttemptRow))
            assert not db.scalar(select(m.RepoWriteGrantRow))
        send(api, url, body, status=202, key="real")
        with factory() as db:
            command = db.scalar(select(m.OutboxRow.id).filter_by(command_type="DEVELOP"))
        halt = dict(scope_type="PROJECT", scope_id="mall-core", active=True, reason="停用")
        send(api, "admin/emergency-halts", halt, "manager")
        assert dispatch(factory, command) is None
        send(api, "admin/emergency-halts", dict(halt, active=False), "manager")
        assert dispatch(factory, command) is None
        send(api, path + "/admission/resume", dict(expected_state_version=6), status=202)
        receipt = dispatch(factory, command)
        assert receipt == dispatch(factory, command)
        assert receipt["business_code_writes"] == receipt["real_remote_writes"] == 0
        with factory() as db:
            assert not db.scalar(select(m.DeliveryAttemptRow))
            assert not db.scalar(select(m.DeliveryRow).filter_by(run_id=view["runs"][0]["id"]))
        if api.app.state.engine.dialect.name == "postgresql":
            for sql in [
                "UPDATE task_revisions SET workflow_release_id='bad' WHERE workflow_release_id IS NOT NULL",
                "UPDATE task_revisions SET goal='bad' WHERE pinned_policy_release_id<>''",
                "UPDATE policy_packs SET change_reason='bad'",
                "DELETE FROM plan_versions",
                "DELETE FROM control_audit",
            ]:
                with pytest.raises(DBAPIError, match="immutable record"), factory.begin() as db:
                    db.execute(text(sql))
    assert api.get("admin/nodes", headers={"X-Actor-Id": "ops"}).json() == []
    assert api.get("admin/nodes", headers={"X-Actor-Id": "wang"}).status_code == 403
    logs = api.get(
        "admin/audit-logs?repo_key=shop-web&operation_id=real", headers={"X-Actor-Id": "audit"}
    ).json()
    assert len(logs) == 1 and logs[0]["action"] == "resolve" and "reason" not in logs[0]
    assert api.get("admin/audit-logs", headers={"X-Actor-Id": "manager"}).status_code == 403


def test_schema_controls_and_legacy_routes(api):
    paths = api.app.openapi()["paths"]
    assert api.get("health").json()["milestone"] == "V2-2"
    assert api.get("me", headers={"X-Actor-Id": "wang"}).json()["milestone"] == "V2-2"
    for path, methods in paths.items():
        for method, operation in methods.items():
            if method != "get":
                assert any(
                    x["name"] == "Idempotency-Key" and x["required"] for x in operation["parameters"]
                )
        assert not any(
            k in path for k in ("refresh", "carry-over", "operations", "simulate", "handover")
        )
    assert api.post("tasks", json=CREATE).status_code == 401
    assert api.post("tasks", headers={"X-Actor-Id": "wang"}, json=CREATE).status_code == 422
    legacy = dict(action="CONFIRM", expected_state_version=8, expected_todo_version=2)
    assert (
        send(api, "decisions/DEC-1024-DELIVER/resolve", legacy, status=409)["error"]["code"]
        == "APPROVAL_BINDING_INVALIDATED"
    )

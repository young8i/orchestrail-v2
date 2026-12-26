from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlalchemy import select, func
from test_wave1 import api as wave_fixture, binding, send, detail, create, SUBMIT
from orchestrail_v2.persistence import models as m
from orchestrail_v2.api import lab, engine as e
from orchestrail_v2.delivery.builtin_gitlab import BuiltinGitLabDeliveryService


api = wave_fixture


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path / "lab"))
    monkeypatch.delenv("ORCHESTRAIL_MINIO", raising=False)
    monkeypatch.delenv("ORCHESTRAIL_DOCKER_IMAGE", raising=False)
    monkeypatch.setattr(
        BuiltinGitLabDeliveryService, "__init__", lambda *a, **kw: pytest.fail("remote")
    )
    original = lab.git

    def local(path, *args):
        assert args[0] not in ("push", "pull", "fetch", "clone")
        return original(path, *args)

    monkeypatch.setattr(lab, "git", local)


class Run:
    def __init__(self, c, mode="SIMULATION"):
        self.c = c
        self.factory = c.app.state.session_factory
        self.path = create(c)
        start = send(c, self.path + "/revisions", dict(SUBMIT, delivery_mode=mode), status=202)
        self.id = start["run_id"]
        self.tick()
        assert not (lab.root() / self.id).exists()
        send(c, *binding(detail(c, self.path)), status=202)
        self.tick(2)
        assert self.view()["phase"] == "WRITE_GRANT_MISSING"
        assert not (lab.root() / self.id).exists()
        self.post("repo-write-grants", repo_keys=["mall-gateway"], reason="bad", status=422)
        self.post("repo-write-grants", repo_keys=list(lab.FILES), reason="grant")
        self.tick()
        assert self.view()["phase"] == "TEST"

    def view(self):
        return detail(self.c, self.path + "/execution")

    def post(self, path, status=200, **kw):
        return send(
            self.c,
            self.path + "/" + path,
            dict(expected_state_version=self.view()["state_version"], **kw),
            status=status,
        )

    def tick(self, n=1):
        for _ in range(n):
            e.tick(self.factory)

    def handover(self):
        self.post("handover/request", repo_keys=list(lab.FILES), reason="manual", status=202)
        assert "workspaces" not in self.view()
        waiting = detail(self.c, self.path)["handover"]
        assert waiting["status"] == "WAITING_AGENT_STOP" and not waiting.get("workspace_path")
        assert len(waiting["stop_barriers"]) == 2 and not any(
            b["stopped"] for b in waiting["stop_barriers"]
        )
        assert (
            self.post("handover/return", change_summary="early", status=409)["error"]["code"]
            == "AGENT_STOP_PENDING"
        )
        self.tick()
        received = detail(self.c, self.path)["handover"]
        assert received["status"] == "IN_HANDOVER" and received["workspace_path"]
        assert all(b["stopped"] and b["acked_at"] for b in received["stop_barriers"])
        return {k: Path(p) / lab.FILES[k] for k, p in self.view()["workspaces"].items()}

    def confirm(self):
        data = self.post("delivery-preflight")
        assert data["ready"]
        return {k: data[k] for k in ("binding_hash", "preflight_id", "decision_id")}


def test_simulation(api):
    a = Run(api)
    a.tick(2)
    reports = detail(api, a.path + "/test-reports")
    last = reports["rounds"][-1]
    assert last["outcome_category"] == "PASS", reports
    url = "http://testserver/preview/" + last["lease_id"] + "/"
    assert detail(api, url + "api/order") == {"status": "paid"}
    assert api.get(url, headers={"X-Actor-Id": "li"}).status_code == 403
    assert api.get(url + "bad", headers={"X-Actor-Id": "wang"}).status_code == 404
    assert not lab.SERVERS
    body = a.confirm()
    with a.factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        old = p.admission
        p.admission = dict(old, deliver={})
    assert (
        a.post("deliveries/simulate", status=409, **body)["error"]["code"]
        == "APPROVAL_BINDING_INVALIDATED"
    )
    with a.factory.begin() as db:
        db.get(m.ProjectRow, "mall-core").admission = old
    result = a.post("deliveries/simulate", **body)
    assert (
        result["mode"] == "SIMULATION"
        and result["real_remote_writes"] == 0
        and not result["can_enter_acceptance"]
    )
    with a.factory() as db:
        delivery = db.get(m.DeliveryRow, result["delivery_id"])
        assert not delivery.real_remote_writes and not delivery.can_enter_acceptance
        for row in db.scalars(select(m.DeliveryRepoRow).filter_by(delivery_id=delivery.id)):
            assert not row.mr_url and not row.mr_ref
            tree = lab.tree(a.id, row.repo_key)
            assert not lab.git(tree, "remote")
            assert lab.git(tree, "rev-parse", "main") == row.target_head
            assert lab.git(tree, "rev-parse", "HEAD") == row.tested_commit
            assert not lab.git(tree, "branch", "--list", "simulation")
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(m.DeliveryObservationRow)
                    .join(m.DeliveryAttemptRow)
                    .filter_by(delivery_repo_id=row.id)
                )
                == 2
            )
        assert not db.scalar(
            select(m.DecisionRow.id).filter_by(run_id=a.id, decision_type="OWNER_ACCEPTANCE")
        )


def test_real_and_drift(api):
    a = Run(api, "REAL")
    a.tick(2)
    error=a.post("delivery-preflight",status=422)["error"]
    assert error["code"]=="REAL_DELIVERY_NOT_ENABLED"
    with a.factory() as db:
        assert not db.scalar(select(m.DecisionRow.id).filter_by(run_id=a.id,status="OPEN"))
    data=dict(preflight_id="disabled",binding_hash="disabled")
    a.post(
        "deliveries/simulate",
        decision_id="bad",
        preflight_id=data["preflight_id"],
        binding_hash=data["binding_hash"],
        status=409,
    )
    with a.factory() as db:
        assert not db.scalar(select(m.DeliveryRow.id).filter_by(run_id=a.id))
    p = lab.tree(a.id, "shop-web")
    lab.git(p, "update-ref", "refs/heads/main", "HEAD")
    a.post("delivery-preflight", status=409)


def test_handover(api):
    a = Run(api)
    a.post("operations", action="PAUSE")
    a.tick()
    a.post("operations", action="RESUME")
    with a.factory() as db:
        token = db.get(m.TaskRunRow, a.id).attempt_fence_token
    paths = a.handover()
    with a.factory.begin() as db, pytest.raises(HTTPException):
        r = db.get(m.TaskRunRow, a.id)
        e.guard(
            db,
            db.get(m.TaskRow, r.task_id),
            db.get(m.ProjectRow, "mall-core"),
            r,
            db.get(m.Execution, r.id),
            token,
            "shop-web",
        )
    f = paths["shop-web"]
    html = f.read_text()
    f.write_text(html + "<<<<<<<")
    conflict = a.post("handover/return", change_summary="conflict")
    assert conflict["conflict_files"][0]["file_path"] == "index.html"
    assert conflict["handover_status"] == "RETURN_CONFLICT"
    assert detail(api, a.path)["handover"]["status"] == "RETURN_CONFLICT"
    f.write_text(html + "<!-- TODO -->")
    a.post("handover/return", change_summary="manual")
    a.tick(3)
    review = detail(api, a.path + "/reviews")[-1]
    assert review["covers_manual_changes"] and review["verdict"] == "CHANGES_REQUESTED"
    path = "reviews/" + review["review_id"] + "/objections"
    item = dict(issue_id="shop-web", facts="comment", testcase_ref="A1", rationale="ok")
    a.post(path, items=[item], verdict="PASS", status=422)
    a.post(path, items=[item])
    a.tick()
    assert len(detail(api, a.path + "/reviews")) == 2
    assert detail(api, a.path + "/reviews")[0]["objections"][0]["status"] == "UPHELD"
    assert a.view()["phase"] == "CHANGES_REQUESTED"


def test_offline(api):
    a = Run(api)
    a.post("operations", action="CANCEL", redo_notes="bad", status=422)
    with a.factory.begin() as db:
        db.get(m.Node, e.NODE).heartbeat -= timedelta(hours=1)
    a.post("operations", action="CANCEL")
    assert a.view()["phase"] == "STOP_UNKNOWN"
    state = detail(api, a.path)["execution_control"]
    assert (
        state["run_status"] == "STOP_VERIFICATION_PENDING"
        and state["node_lost_info"]["run_id"] == a.id
    )
    assert state["cancel_stages"][0]["status"] == "DONE"
    nodes = api.get("admin/nodes", headers={"X-Actor-Id": "ops"}).json()
    assert nodes[0]["lost_runs"][0]["run_id"] == a.id
    a.post("operations", action="REDO", status=409)
    path = a.path + "/runs/" + a.id + "/safe-stop-verify"
    assert send(api, path, {}, "ops", status=422)["error"]["code"] == "SAFE_STOP_EVIDENCE_REQUIRED"
    body = dict(
        no_external_write_verified=True,
        termination_evidence_ref="receipt",
        verification_note="verified",
    )
    send(api, path, body, "wang", status=403)
    assert send(api, path, body, "ops")["run_slot_released"]
    assert not a.view()["run_id"]
    assert a.post("operations", action="REDO")["run_id"] != a.id


def test_evidence(api, monkeypatch):
    a = Run(api)
    secret = "13800138000"
    monkeypatch.setattr(lab, "probe", lambda url: (True, secret.encode(), b"clean"))
    a.tick(2)
    assert a.view()["phase"] == "EVIDENCE_INCOMPLETE"
    assert secret not in str(detail(api, a.path))
    with a.factory() as db:
        raw = db.scalar(
            select(m.ArtifactRow).filter_by(run_id=a.id, sanitization_status="QUARANTINED")
        )
        copy = db.scalar(
            select(m.ArtifactRow).filter_by(
                run_id=a.id, sanitization_status="CLEAN", step_id=raw.step_id
            )
        )
        assert raw.storage_bucket != copy.storage_bucket
    path = "quarantine/" + raw.id
    security = {"X-Actor-Id": "security"}
    assert raw.id in {i["artifact_id"] for i in api.get("quarantine", headers=security).json()}
    assert api.get(path + "?copy=true", headers=security).content == b"clean"
    assert api.get("quarantine", headers={"X-Actor-Id": "wang"}).status_code == 403
    assert api.get(path, headers={"X-Actor-Id": "wang"}).status_code == 403
    res = api.get(path, headers={"X-Actor-Id": "security"})
    assert (
        res.json()["restricted_preview_text"] == secret
        and res.json()["replacement_artifact_id"] == copy.id
        and "default-src 'none'" in res.headers["content-security-policy"]
        and res.headers["cache-control"] == "no-store"
        and res.headers["X-Download-Options"] == "noopen"
    )
    logs = api.get("admin/audit-logs", headers={"X-Actor-Id": "audit"})
    assert "quarantine-read" in logs.text and secret not in logs.text
    send(
        api,
        path + "/verify-copy",
        dict(
            replacement_artifact_id=copy.id,
            step_id=raw.step_id,
            tested_commits_hash=raw.tested_commits_hash,
            passed=True,
            review_note="ok",
        ),
        "security",
    )


def test_env_fix(api, monkeypatch):
    a = Run(api)

    def interrupted(url):
        raise TimeoutError

    monkeypatch.setattr(lab, "probe", interrupted)
    a.tick(3)
    assert a.view()["phase"] == "ENV_INTERRUPTED"
    assert len(detail(api, a.path + "/test-reports")["rounds"]) == 2
    monkeypatch.setattr(lab, "probe", lambda url: (False, b"bad", b"clean"))
    for n in range(3):
        paths = a.handover()
        for f in paths.values():
            f.write_text(f.read_text().replace("paid", "broken"))
        a.post("handover/return", change_summary="manual")
        a.tick(3)
        assert detail(api, a.path + "/test-reports")["fix_rounds_used"] == n + 1
    a.tick()
    assert a.view()["phase"] == "FIX_ROUNDS_EXHAUSTED"
    with a.factory() as db:
        assert all(
            len(row.repos_touched_json) == 2
            for row in db.scalars(select(m.FixRoundRow).filter_by(run_id=a.id))
        )
    a.post("operations", action="CANCEL")
    a.tick()
    a.post("operations", action="REDO")
    assert detail(api, a.path + "/test-reports")["fix_rounds_used"] == 3


def test_binding_denials(api, monkeypatch):
    a = Run(api)
    monkeypatch.setattr(lab, "probe", lambda url: (True, b"paid", b"clean"))
    a.tick()
    assert (
        a.post("delivery-preflight", status=422)["error"]["code"] == "INDEPENDENT_REVIEW_INCOMPLETE"
    )
    a.tick()
    assert (
        detail(api, a.path)["open_decisions"][0]["decision_type"] == "DELIVERY_CONFIRM_SIMULATION"
    )
    confirmation = a.confirm()
    with a.factory.begin() as db:
        x = db.get(m.Execution, a.id)
        old = x.data
        x.data = dict(old, reviews=[dict(old["reviews"][-1], covers_manual_changes=False)])
    assert (
        a.post("delivery-preflight", status=422)["error"]["code"] == "INDEPENDENT_REVIEW_INCOMPLETE"
    )
    with a.factory.begin() as db:
        db.get(m.Execution, a.id).data = dict(old, optional_checks={})
    a.post("delivery-preflight", status=409)
    with a.factory.begin() as db:
        db.get(m.Execution, a.id).data = old
    lab.git(lab.tree(a.id, "order-api"), "update-ref", "refs/heads/main", "HEAD")
    assert (
        a.post("deliveries/simulate", **confirmation, status=409)["error"]["code"]
        == "APPROVAL_BINDING_INVALIDATED"
    )


def test_impact_revocation_and_replay(api):
    a = Run(api)
    a.post("operations", action="PAUSE")
    with a.factory.begin() as db:
        project = db.get(m.ProjectRow, "mall-core")
        project.repos_json = project.repos_json.replace("sandbox-shop-web-1", "advanced")
    a.post("operations", action="RESUME")
    pending = a.view()["impact"]
    assert pending["kind"] == "BASELINE_CHANGED"
    path = "impacts/" + pending["id"] + "/resolve"
    a.post(path, expected_todo_version=2, choice="ACCEPT", status=409)
    a.post(path, expected_todo_version=1, choice="ACCEPT")
    for kind in ("APPROACH", "BUSINESS_IMPACT"):
        item = a.post("impacts", kind=kind, assessment="unknown")["impact"]
        a.tick()
        assert a.view()["phase"] == "IMPACT_PENDING"
        a.post("impacts/" + item["id"] + "/resolve", choice="ISOLATE", expected_todo_version=1)
    job = next(job for job in e.pending(a.factory) if job.get("run_id") == a.id)
    before = lab.snapshot(a.id, lab.FILES)
    with a.factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission, write={})
    e.advance(a.factory, job)
    e.advance(a.factory, job)
    assert a.view()["phase"] == "WRITE_GRANT_MISSING"
    assert lab.snapshot(a.id, lab.FILES) == before
    assert a.view()["writable_repos"] == []
    assert not (lab.root() / a.id / "mall-gateway").exists()
    a.post("operations", action="CANCEL")
    a.tick()
    a.post("operations", action="CLOSE_CANCELLED")


def test_concurrent_handover(api):
    from concurrent.futures import ThreadPoolExecutor
    from uuid import uuid4

    a = Run(api)
    version = a.view()["state_version"]

    def race(path, data):
        with api.app.state.session_factory() as db:
            assert db.get(m.TaskRunRow, a.id)
        return api.post(
            a.path + "/" + path,
            json=dict(expected_state_version=version, **data),
            headers={"X-Actor-Id": "wang", "Idempotency-Key": uuid4().hex},
        )

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(race, "handover/request", dict(repo_keys=["shop-web"], reason="manual"))
        second = pool.submit(race, "operations", dict(action="PAUSE"))
    results = [first.result(), second.result()]
    assert sum(r.is_success for r in results) == 1
    assert [r.json()["error"]["code"] for r in results if r.status_code == 409] == [
        "STALE_STATE_VERSION"
    ]


def test_noop(api, monkeypatch):
    with api.app.state.session_factory.begin() as db:
        project = db.get(m.ProjectRow, "mall-core")
        project.admission = dict(project.admission, already_paid=list(lab.FILES))
    a = Run(api)
    monkeypatch.setattr(lab, "probe", lambda url: (True, b"paid", b"clean"))
    a.tick(2)
    info = a.post("delivery-preflight")
    assert detail(api, a.path)["open_decisions"][0]["decision_type"] == "NOOP_CLOSE_CONFIRM"
    assert not info["ready"] and all(
        repo["action_kind"] == "PLANNED_NOOP" for repo in info["repositories"]
    )
    a.post("operations", action="CLOSE_NOOP")
    assert a.view()["stage"] == "PLANNED_NOOP"


def test_temporal_sandbox():
    import asyncio
    from temporalio import workflow
    from temporalio.worker.workflow_sandbox import SandboxedWorkflowRunner
    from orchestrail_v2.api.worker import ExecutionWorkflow

    async def validate():
        SandboxedWorkflowRunner().prepare_workflow(
            workflow._Definition.must_from_class(ExecutionWorkflow)
        )

    asyncio.run(validate())


def test_add_repository(api):
    import json

    factory = api.app.state.session_factory
    with factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        original = p.repos_json
        p.repos_json = json.dumps(
            [row for row in json.loads(original) if row["repo_key"] != "shop-web"]
        )
    path = create(api)
    run = send(api, path + "/revisions", SUBMIT, status=202)["run_id"]
    e.tick(factory)
    send(api, *binding(detail(api, path)), status=202)
    e.tick(factory)

    def post(endpoint, **data):
        return send(
            api,
            path + "/" + endpoint,
            dict(expected_state_version=detail(api, path + "/execution")["state_version"], **data),
        )

    with factory.begin() as db:
        db.get(m.ProjectRow, "mall-core").repos_json = original
    post("repo-write-grants", repo_keys=["order-api"], reason="initial")
    item = post("impacts", kind="ADD_REPO", repo_key="shop-web", assessment="changed UI")["impact"]
    e.tick(factory)
    assert not (lab.root() / run).exists()
    before = detail(api, path)
    todo = before["open_decisions"][0]
    assert todo["id"] == item["id"] and todo["context"]["add_repo"]["repo_key"] == "shop-web"
    send(
        api,
        "decisions/" + todo["id"] + "/resolve",
        dict(
            expected_state_version=before["task"]["state_version"],
            expected_todo_version=1,
            action="CONFIRM",
            payload=dict(repo_key="shop-web", recheck_permission=False),
        ),
        status=202,
    )
    e.tick(factory)
    assert detail(api, path + "/execution")["phase"] == "WRITE_GRANT_MISSING"
    assert not (lab.root() / run).exists()
    post("repo-write-grants", repo_keys=["shop-web"], reason="addition")
    e.tick(factory)
    assert lab.snapshot(run, lab.FILES).keys() == lab.FILES.keys()


def test_missing_evidence_and_revision(api, monkeypatch):
    a = Run(api)
    probes = iter([(True, b"paid", None), (True, b"paid", b"clean")])
    monkeypatch.setattr(lab, "probe", lambda url: next(probes))
    a.tick(3)
    rounds = detail(api, a.path + "/test-reports")["rounds"]
    assert [r["outcome_category"] for r in rounds] == ["EVIDENCE_INCOMPLETE", "PASS"]
    assert rounds[0]["tested_commits_hash"] == rounds[1]["tested_commits_hash"]
    a.post("operations", action="CANCEL")
    a.tick()
    switch = dict(
        SUBMIT,
        expected_state_version=a.view()["state_version"],
        mode="SWITCH_NEW_REVISION",
        change_reason="new",
    )
    new = send(api, a.path + "/revisions", switch, status=202)
    a.tick()
    send(api, *binding(detail(api, a.path)), status=202)
    a.tick(2)
    assert a.view()["phase"] == "WRITE_GRANT_MISSING"
    assert not (lab.root() / new["run_id"]).exists()


def test_lease_cleanup_and_audit(api, monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.exc import DBAPIError

    a = Run(api)
    monkeypatch.setattr(lab, "probe", lambda url: (True, b"paid", b"clean"))
    a.tick()
    with a.factory.begin() as db:
        lease = db.scalar(select(m.TestServiceLeaseRow).filter_by(run_id=a.id))
        lease.ready_at -= timedelta(days=2)
        lease.expires_at -= timedelta(days=2)
        lease_id = lease.id
    a.tick()
    with a.factory() as db:
        lease = db.get(m.TestServiceLeaseRow, lease_id)
        assert lease.status == "STOPPED_EXPIRED" and lease.snapshot_manifest_ref
    # Wave 3A permits REAL ledger writes. Exercise both original hard constraints
    # against a real SIMULATION row instead of only the two legacy REAL seeds.
    a.post("deliveries/simulate", **a.confirm())
    with a.factory() as db:
        assert db.scalar(select(m.DeliveryRow.id).filter_by(run_id=a.id, mode="SIMULATION"))
    with pytest.raises(DBAPIError), a.factory.begin() as db:
        db.execute(text("DELETE FROM control_audit"))
    with pytest.raises(DBAPIError), a.factory.begin() as db:
        db.execute(text("UPDATE deliveries SET real_remote_writes=1"))
    with pytest.raises(DBAPIError), a.factory.begin() as db:
        db.execute(text("UPDATE deliveries SET can_enter_acceptance=true"))


def test_bf28437_client_contract(api, monkeypatch):
    a = Run(api)
    monkeypatch.setattr(lab, "probe", lambda url: (True, b"paid", b"clean"))

    def decision():
        view = detail(api, a.path)
        return view["task"]["state_version"], view["open_decisions"][0]

    def resolve(action, payload=None):
        version, d = decision()
        return send(
            api,
            "decisions/" + d["id"] + "/resolve",
            dict(
                expected_state_version=version,
                expected_todo_version=d["todo_version"],
                action=action,
                payload=payload,
                reason="check",
            ),
            status=202,
        )

    info = detail(api, a.path)
    assert (
        info["handover"]["status"] == "AVAILABLE"
        and info["execution_control"]["pause_prechecks"][0]["passed"]
    )
    a.post("impacts", kind="BUSINESS_IMPACT", assessment="needs check")
    option = decision()[1]["context"]["biz_impact"]["options"][0]
    resolve(
        "SELECT_OPTION",
        dict(selected_option_id=option["id"], confirmed_extra_tests=option["extra_tests"]),
    )
    a.post("impacts", kind="BASELINE_CHANGED", assessment="unknown")
    baseline = decision()[1]["context"]["baseline_impact"]
    assert baseline["impact_level"] == "UNKNOWN_IMPACT"
    resolve(
        "CONFIRM_ADJUSTMENT",
        dict(
            sync_strategy="CONFIRM_ADJUSTMENT", confirmed_extra_tests=baseline["affected_testcases"]
        ),
    )
    a.tick(2)
    version, d = decision()
    pre = send(api, a.path + "/delivery-preflight", {})
    assert pre["ready"] and pre["state_version"] == version and pre["decision_id"] == d["id"]
    assert pre["binding_hash"] == d["binding_hash"]
    report = detail(api, a.path + "/test-reports")
    assert report["preview_lease"]["preview_path"].startswith("/preview/")
    assert report["rounds"][0]["ac_results"][0]["sanitized_screenshots"][0]["id"]
    assert resolve("CONFIRM_SIMULATION")["status"] == "APPLIED"
    closure = detail(api, a.path)["execution_control"]["terminal_closure"]
    assert closure["kind"] == "SIMULATED" and not closure["counts_as_success"]
    audit = api.get(
        "admin/audit-logs",
        params=dict(
            action="resolve",
            page=2,
            page_size=1,
            actor_id="wang",
            from_time="2020-01-01T00:00:00Z",
            to_time="2099-01-01T00:00:00Z",
        ),
        headers={"X-Actor-Id": "audit"},
    ).json()
    assert audit["pagination"] == dict(page=2, page_size=1, total=4)
    assert len(audit["items"]) == 1 and "record" not in audit["items"][0]
    assert api.get("admin/audit-logs", headers={"X-Actor-Id": "wang"}).status_code == 403
    schema = api.app.openapi()
    assert schema["x-wave2"]["enable"] == "ORCHESTRAIL_EXECUTION=true"
    response = schema["paths"]["/v2/quarantine/{artifact_id}"]["get"]["responses"]["200"]
    assert "application/json" in response["content"] and "Cache-Control" in response["headers"]

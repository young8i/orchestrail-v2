from sqlalchemy import select
from concurrent.futures import ThreadPoolExecutor
from orchestrail_v2.api.local_gitlab import LocalGitLab, SCOPES
import json
import pytest
from test_wave1 import api as fixture, send, detail
from test_wave2 import Run
from orchestrail_v2.api import lab
from orchestrail_v2.persistence import models as m

api = fixture


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for k in ("ORCHESTRAIL_EXECUTION", "ORCHESTRAIL_LOCAL_PILOT"):
        monkeypatch.setenv(k, "true")
    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path / "lab"))
    for k in ("ORCHESTRAIL_MINIO", "ORCHESTRAIL_DOCKER_IMAGE"):
        monkeypatch.delenv(k, raising=False)


class Pilot(Run):
    def __init__(self, c):
        super().__init__(c, "REAL")
        self.git = c.app.state.pilot
        self.tick(2)
        self.plan = self.post("delivery-preflight")

    def version(self):
        with self.factory() as db:
            return db.get(m.TaskRow, self.path.split("/")[-1]).state_version

    def decide(self, key, action, status=202, **kwargs):
        return send(
            self.c,
            "decisions/" + key + "/resolve",
            dict(
                expected_state_version=self.version(),
                expected_todo_version=1,
                action=action,
                **kwargs,
            ),
            status=status,
        )

    def approve(self):
        data = self.plan
        self.binding = {k: data[k] for k in ("preflight_id", "binding_hash")}
        self.decision = data["decision_id"]
        result = self.decide(self.decision, "CONFIRM_REAL_DELIVERY", payload=self.binding)
        self.prefix = "deliveries/" + result["delivery_id"] + "/"
        return result

    def execute(self, status=200, **kw):
        return self.post(
            "deliveries/execute",
            status=status,
            decision_id=self.decision,
            **self.binding,
            **kw,
        )

    def workspace(self):
        return detail(self.c, self.path + "/acceptance-workspace")


def test_roundtrip(api):
    a = Pilot(api)
    a.approve()
    result = a.execute()
    assert result["real_remote_writes"] == 4
    for row in result["repositories"]:
        p = a.git.bare(a.id, row["repo_key"])
        assert lab.git(p, "rev-parse", row["source_branch"]) == row["tested_commit"]
        assert len(json.loads((p / "mrs.json").read_text())) == 1
    work = a.workspace()
    assert work["can_submit_acceptance"]
    a.decide(work["acceptance_decision_id"], "ACCEPT_PASS")
    assert detail(api, a.path + "/retention")["closure_state"] == "COMPLETED"
    assert detail(api, a.path)["execution_control"]["terminal_closure"]["counts_as_success"]
    body = dict(
        expected_state_version=a.version(),
        reopen_mode="FIX_ORIGINAL_REVISION",
        reason="second page",
    )
    assert (
        send(api, a.path + "/reopen", body, status=422)["error"]["code"]
        == "UNMERGED_MR_DEPENDENCY_REQUIRED"
    )
    ack = dict(acknowledged=True, strategy="REBASE_ON_VERIFIED_BASE", note="review")
    assert (
        send(api, a.path + "/reopen", dict(body, unmerged_mr_dependency_ack=ack))["active_revision_id"]
        == work["revision_id"]
    )
    assert a.view()["phase"] == "FIX"


def writes(a):
    return [(k, v) for k, v, _ in a.git.requests if v != "GET"]


def refs(a):
    return [lab.git(a.git.bare(a.id, k), "show-ref") for k in lab.FILES]


def test_lost_receipt_and_recovery(api):
    a = Pilot(api)
    a.approve()
    a.git.faults["shop-web", "MR"] = "after"
    assert a.execute(422)["error"]["code"] == "DELIVERY_RESULT_UNKNOWN"
    original = refs(a)
    assert writes(a) == [(k, "POST") for k in lab.FILES]
    assert a.execute(409)["error"]["code"] == "PARTIAL_DELIVERY_UNRECONCILED"
    legacy = [dict(repo_key="order-api", mr_ref="!1")]
    assert (
        a.post(
            a.prefix + "terminate-partial",
            reason="stop",
            followup_plan="review",
            acknowledged_legacy_mrs=legacy,
            status=409,
        )["error"]["code"]
        == "PARTIAL_DELIVERY_UNRECONCILED"
    )
    assert (
        a.post(a.prefix + "stop", reason="stop", status=409)["error"]["code"]
        == "STOP_REQUIRES_RECONCILIATION"
    )
    api.app.state.pilot = a.git = LocalGitLab()
    a.git.offline = True
    path = a.prefix + "repos/shop-web/reconcile"
    assert a.post(path)["reconcile_outcome"] == "UNKNOWN_BLOCKED"
    a.git.offline = False
    res = a.post(path)
    assert res["can_enter_acceptance"] and not res["real_remote_writes"]
    assert refs(a) == original and not writes(a)
    assert len(json.loads((a.git.bare(a.id, "shop-web") / "mrs.json").read_text())) == 1


@pytest.mark.parametrize("terminate", [True, False])
def test_absent_and_partial(api, terminate):
    a = Pilot(api)
    a.approve()
    original = refs(a)
    a.git.faults["shop-web", "PUSH"] = "before"
    a.execute(422)
    assert refs(a)[1] == original[1]
    assert a.post(a.prefix + "repos/shop-web/reconcile")["reconcile_outcome"] == "CONFIRMED_NOT_APPLIED"
    before = refs(a)
    if terminate:
        result = a.post(
            a.prefix + "terminate-partial",
            reason="blocked",
            followup_plan="manual",
            acknowledged_legacy_mrs=[dict(repo_key="order-api", mr_ref="!1")],
        )
        assert not result["counts_as_success"] and refs(a) == before
    else:
        assert a.execute(resume_missing_only=True, repo_keys=["shop-web"])["real_remote_writes"] == 2
        assert refs(a)[0] == before[0]
    assert writes(a).count(("order-api", "POST")) == 1


def test_stop_expiry_drift(api):
    a = Pilot(api)
    original = refs(a)
    a.approve()
    a.decide(a.decision, "CANCEL_DELIVERY", 409, reason="late")
    assert a.post(a.prefix + "stop", reason="wait")["real_remote_writes"] == 0
    a.execute(409)
    a.plan = a.post("delivery-preflight")
    assert a.plan["reused_checks_from_stop_or_expiry"]
    a.approve()
    with a.factory.begin() as db:
        d = db.get(m.DecisionRow, a.decision)
        old = d.expires_at
        d.expires_at = m.utcnow()
    assert a.execute(409)["error"]["code"] == "APPROVAL_EXPIRED_24H"
    with a.factory.begin() as db:
        db.get(m.DecisionRow, a.decision).expires_at = old
    a.git.denied.add(("wang", "shop-web", "write"))
    assert a.execute(422)["error"]["code"] == "WRITE_GRANT_MISSING"
    a.git.denied.clear()
    a.git.scopes = SCOPES | {"Admin", "Merge"}
    assert a.execute(422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
    a.git.scopes = SCOPES
    assert not writes(a) and refs(a) == original
    body = dict(expected_state_version=a.version(), decision_id=a.decision, **a.binding)
    assert (
        send(api, a.path + "/deliveries/execute", body, user="li", status=403)["error"]["code"]
        == "OWNER_ONLY_FORBIDDEN"
    )
    a.git.protection += 1
    assert a.execute(409)["error"]["code"] == "APPROVAL_BINDING_INVALIDATED"
    a.git.protection -= 1
    p = a.git.bare(a.id, "order-api")
    advance(p, "main")
    before = refs(a)
    assert a.execute(409)["error"]["code"] == "TARGET_BRANCH_ADVANCED"
    assert not writes(a) and refs(a) == before
    assert not a.git.pushes
    a.post(a.prefix + "stop", reason="drift")
    blocked = a.post("delivery-preflight")
    assert "TARGET_BRANCH_ADVANCED" in blocked["blocking_items"] and not blocked["decision_id"]


def advance(p, branch):
    lab.git(
        p,
        "update-ref",
        "refs/heads/" + branch,
        lab.git(p, "commit-tree", branch + "^{tree}", "-p", branch, "-m", "other"),
    )


def concurrent_calls(api):
    a = Pilot(api)
    a.approve()
    body = dict(expected_state_version=a.version(), decision_id=a.decision, **a.binding)

    def call(key):
        return api.post(
            a.path + "/deliveries/execute",
            json=body,
            headers={"X-Actor-Id": "wang", "Idempotency-Key": key},
        )

    return a, call


def test_concurrent(api):
    a, call = concurrent_calls(api)
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(call, ["execute1", "execute2"]))
    assert_concurrent_result(a, call, responses)


@pytest.mark.parametrize("api", ["sqlite"], indirect=True)
def test_execute_busy_before_authorization(api, monkeypatch):
    from threading import Event
    from sqlalchemy import event
    from orchestrail_v2.api.delivery_real import execute_locks

    a, call = concurrent_calls(api)
    holding, release = Event(), Event()
    perform = a.git.perform
    engine = a.factory.kw["bind"]
    errors = []

    def pause(*args):
        if not holding.is_set():
            holding.set()
            assert release.wait(30)
        return perform(*args)

    @event.listens_for(engine, "checkout")
    def timeout(connection, *_):
        if holding.is_set() and not release.is_set():
            connection.execute("PRAGMA busy_timeout=0")

    @event.listens_for(engine, "handle_error")
    def record(context):
        errors.append((context.statement, context.original_exception.sqlite_errorname))

    monkeypatch.setattr(a.git, "perform", pause)
    # Distinct lock stripes let the contender reach SQLite even with randomized hashes.
    stripes = len(execute_locks)
    contender = next(
        key for i in range(256)
        if hash(key := f"contender-{i}") % stripes != hash("winner") % stripes
    )
    with ThreadPoolExecutor(1) as pool:
        winner = pool.submit(call, "winner")
        try:
            assert holding.wait(30)
            loser = call(contender)
        finally:
            release.set()
        response = winner.result()
    assert errors == [("BEGIN IMMEDIATE", "SQLITE_BUSY")]
    assert loser.json()["error"]["code"] == "ACTIVE_RUN_CONFLICT"
    assert loser.status_code == 409
    assert_concurrent_result(a, call, [response, loser])


def assert_concurrent_result(a, call, responses):
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r for r in responses if r.status_code == 200)
    key = winner.request.headers["Idempotency-Key"]
    assert call(key).json() == winner.json()
    assert len(set(a.git.pushes)) == len(a.git.pushes) == 2
    with a.factory() as db:
        assert (
            len(
                db.scalars(
                    select(m.DeliveryAttemptRow)
                    .join(m.DeliveryRepoRow)
                    .filter_by(delivery_id=winner.json()["delivery_id"])
                ).all()
            )
            == 4
        )
        assert (
            len(
                db.scalars(
                    select(m.OutboxRow)
                    .filter_by(run_id=a.id, dispatch_status="ACKED")
                    .where(m.OutboxRow.command_type.like("PILOT_%"))
                ).all()
            )
            == 4
        )
    assert len(writes(a)) == 2 and all(len(x.splitlines()) == 2 for x in refs(a))


def test_cancel_and_noop(api):
    a = Pilot(api)
    before = refs(a)
    a.decide(a.plan["decision_id"], "CANCEL_DELIVERY", reason="review")
    a.decide(
        a.plan["decision_id"],
        "CONFIRM_REAL_DELIVERY",
        409,
        payload={k: a.plan[k] for k in ("preflight_id", "binding_hash")},
    )
    assert before == refs(a) and not writes(a)
    with a.factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission, already_paid=list(lab.FILES))
    b = Pilot(api)
    assert b.plan["blocking_items"] == ["PLANNED_NOOP"]
    b.decide(b.plan["decision_id"], "CONFIRM_NOOP_CLOSE")
    assert detail(api, b.path)["execution_control"]["terminal_closure"]["kind"] == "PLANNED_NOOP"
    assert not writes(b)


def test_noop_abandon_and_new_revision(api):
    with api.app.state.session_factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission, already_paid=["shop-web"])
    a = Pilot(api)
    a.approve()
    result = a.execute()
    assert result["real_remote_writes"] == 2 and len(refs(a)[1].splitlines()) == 1
    w = a.workspace()
    draft = dict(
        goal="version2",
        acceptance_criteria=[dict(id="A1", title="query", expected="paid")],
    )
    send(api, a.path + "/next-revision-draft", draft, method="PUT")
    assert a.workspace()["next_revision_draft"]["exists"]
    a.decide(
        w["acceptance_decision_id"],
        "ABANDON_ACCEPTANCE",
        reason="stop",
        payload=dict(
            acknowledged_legacy_mrs=[dict(repo_key="order-api", mr_ref="!1")],
            followup_plan="review",
        ),
    )
    assert detail(api, a.path + "/retention")["closure_state"] == "ACCEPTANCE_ABANDONED"
    before = refs(a)
    res = send(
        api,
        a.path + "/reopen",
        dict(
            expected_state_version=a.version(),
            reopen_mode="NEW_REVISION",
            reason="new",
            new_revision_goal=draft["goal"],
            new_acceptance_criteria=draft["acceptance_criteria"],
            unmerged_mr_dependency_ack=dict(
                acknowledged=True, strategy="REBASE_ON_VERIFIED_BASE", note="review"
            ),
        ),
    )
    assert res["revision_no"] == 2 and refs(a) == before
    with a.factory() as db:
        assert not db.scalar(
            select(m.RepoWriteGrantRow).filter_by(revision_id=res["active_revision_id"])
        )


def test_push_timeout_and_expired_partial(api):
    a = Pilot(api)
    a.approve()
    a.git.faults["order-api", "PUSH"] = "after"
    a.execute(422)
    before = refs(a)
    assert len(before[1].splitlines()) == 1 and len(before[0].splitlines()) == 2 and not writes(a)
    assert a.post(a.prefix + "repos/order-api/reconcile")["repo_status"] == "PUSHED"
    with a.factory.begin() as db:
        db.get(m.DecisionRow, a.decision).expires_at = m.utcnow()
    a.plan = a.post("delivery-preflight")
    a.approve()
    assert a.execute(resume_missing_only=True)["real_remote_writes"] == 3
    assert refs(a)[0] == before[0]


def test_stop_race(api, monkeypatch):
    from threading import Event
    from orchestrail_v2.api import control

    a = Pilot(api)
    a.approve()
    first = Event()
    resume = Event()
    original = control.Write.authorize
    count = 0

    def pause(w, action, *args):
        nonlocal count
        if action == "execute":
            count += 1
            if count == 2:
                first.set()
                assert resume.wait(20)
        return original(w, action, *args)

    monkeypatch.setattr(control.Write, "authorize", pause)
    before = refs(a)
    with ThreadPoolExecutor(1) as pool:
        response = pool.submit(a.execute, 409)
        try:
            assert first.wait(20)
            assert (
                a.post(a.prefix + "stop", status=409, reason="freeze")["error"]["code"]
                == "STOP_REQUIRES_RECONCILIATION"
            )
        finally:
            resume.set()
        response.result()
    assert not writes(a) and refs(a) == before


def test_process_crash_after_mr(api):
    """Kill only a private API subprocess after its MR has persisted, before the receipt."""
    import os
    import subprocess
    import sys

    a = Pilot(api)
    a.approve()
    body = dict(expected_state_version=a.version(), decision_id=a.decision, **a.binding)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCHESTRAIL_", "PG"))}
    env.update(
        ORCHESTRAIL_DATABASE_URL=str(api.app.state.engine.url),
        ORCHESTRAIL_LAB=str(lab.root()),
        ORCHESTRAIL_ENV="test",
        ORCHESTRAIL_ALLOW_SANDBOX_AUTH="true",
        ORCHESTRAIL_EXECUTION="true",
        ORCHESTRAIL_LOCAL_PILOT="true",
    )
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os,json,sys
from fastapi.testclient import TestClient
from orchestrail_v2.api.app import app
git=app.state.pilot
perform=git.perform
def interrupt(req,kind,previous):
    result=perform(req,kind,previous)
    if kind=="MR":
        os._exit(23)
    return result
git.perform=interrupt
with TestClient(app) as c:
    c.post("/v2/"+sys.argv[1]+"/deliveries/execute",headers={"X-Actor-Id":"wang","Idempotency-Key":"crash"},json=json.loads(sys.argv[2]))
""",
            a.path,
            json.dumps(body),
        ],
        env=env,
        timeout=60,
    )
    assert child.returncode == 23
    before = refs(a)
    assert a.execute(409)["error"]["code"] == "PARTIAL_DELIVERY_UNRECONCILED"
    assert a.post(a.prefix + "repos/order-api/reconcile")["reconcile_outcome"] == "MR_VERIFIED"
    assert refs(a) == before and not writes(a)
    assert a.execute(resume_missing_only=True)["real_remote_writes"] == 2
    assert writes(a) == [("shop-web", "POST")]
    assert len(json.loads((a.git.bare(a.id, "order-api") / "mrs.json").read_text())) == 1

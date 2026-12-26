from datetime import datetime, timedelta
import json
import pytest
from sqlalchemy import select
from test_wave3_delivery import Pilot, advance, refs, writes, isolated as isolated, api as fixture
from test_wave1 import send
from orchestrail_v2.api import lab
from orchestrail_v2.persistence import models as m

api = fixture


def test_access_clock_evidence(api, caplog):
    a = Pilot(api)
    a.approve()
    result = a.execute()
    w = a.workspace()
    aid = w["acceptance_decision_id"]
    mr = "http://testserver" + w["repositories"][1]["mr_url"]
    assert (
        api.get(mr, headers={"X-Actor-Id": "wang"}).json()["sha"]
        == w["repositories"][1]["tested_commit"]
    )
    assert api.get(mr, headers={"X-Actor-Id": "li"}).status_code == 403
    a.git.denied.add(("wang", "shop-web", "read"))
    assert a.workspace()["repositories"][1]["mr_url"] is None
    assert a.decide(aid, "ACCEPT_PASS", 403)["error"]["code"] == "ACCEPTANCE_ACCESS_MISSING"
    assert api.get(mr, headers={"X-Actor-Id": "wang"}).status_code == 403
    assert w["repositories"][1]["mr_url"] not in api.get(a.path, headers={"X-Actor-Id": "wang"}).text
    a.git.denied.clear()
    assert api.get(a.path + "/acceptance-workspace", headers={"X-Actor-Id": "li"}).status_code == 403
    old = w["preview_service"]

    def data(preview):
        return api.get(
            "http://testserver" + preview["preview_path"] + "api/order",
            headers={"X-Actor-Id": "wang"},
        )

    assert data(old).json() == {"status": "paid"}
    with a.factory.begin() as db:
        lease = db.get(m.TestServiceLeaseRow, old["lease_id"])
        lease.ready_at -= timedelta(days=2)
        lease.expires_at -= timedelta(days=2)
        d = db.get(m.DeliveryRow, w["delivery_id"])
        d.context = dict(d.context, waiting_since=(m.utcnow() - timedelta(days=11)).isoformat())
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission, shared_external_db=True)
    a.tick()
    assert data(old).status_code == 404 and a.workspace()["overdue_status"]["is_overdue"]
    assert (
        a.post("acceptance-service/restart", previous_lease_id=old["lease_id"], status=422)["error"][
            "code"
        ]
        == "SNAPSHOT_RESTORE_UNAVAILABLE"
    )
    with a.factory.begin() as db:
        p = db.get(m.ProjectRow, "mall-core")
        p.admission = dict(p.admission, shared_external_db=False)
        assert [
            r.data["day"]
            for r in db.scalars(
                select(m.PilotRecord).filter_by(kind="REMINDER").order_by(m.PilotRecord.created)
            )
        ] == [2, 5, 10]
    snapshot_id = old["snapshot_manifest_ref"].removeprefix("snap://")
    with a.factory.begin() as db:
        snapshot = db.get(m.PilotRecord, snapshot_id)
        intact = snapshot.data
        snapshot.data = dict(intact, manifest=dict(intact["manifest"], commits={}))
    failure = a.post("acceptance-service/restart", previous_lease_id=old["lease_id"], status=422)
    assert failure["error"]["code"] == "SNAPSHOT_RESTORE_UNAVAILABLE"
    assert data(old).status_code == 404
    with a.factory.begin() as db:
        db.get(m.PilotRecord, snapshot_id).data = intact
    advance(a.git.bare(a.id, "order-api"), "main")
    new = a.post("acceptance-service/restart", previous_lease_id=old["lease_id"])
    assert new["tested_commits_hash"] == old["tested_commits_hash"] and data(new).json() == {
        "status": "paid"
    }
    assert a.workspace()["overdue_status"]["is_overdue"] and new["remaining_seconds"] > 86390
    stream = api.get(a.path + "/events?follow=false", headers={"X-Actor-Id": "wang"}).text
    assert (
        "delivery_repo_updated" in stream
        and "acceptance_lease_updated" in stream
        and "https://" not in stream
    )
    frames = stream.strip().split("\n\n")
    for index, frame in enumerate(frames):
        identifier, name, payload = frame.splitlines()
        if name == "event: timeline_event":
            assert identifier[4:].isdigit()
            continue
        assert not identifier[4:].isdigit()
        assert set(json.loads(payload[6:])) in (
            {"task_id", "delivery_id", "repo_key", "repo_status", "delivery_status", "state_version"},
            {"task_id", "lease_id", "status", "ready_at", "expires_at"},
        )
        cursor = frames[index - 1].splitlines()[0][4:]
        replay = api.get(
            a.path + "/events?follow=false", headers={"X-Actor-Id": "wang", "Last-Event-ID": cursor}
        ).text
        assert replay.startswith(frame + "\n\n")
        assert frames[index + 1].startswith("id: " + str(int(cursor) + 1) + "\n")
    last = stream.strip().split("id: ")[-1].splitlines()[0]
    assert not api.get(
        a.path + "/events?follow=false",
        headers={"X-Actor-Id": "wang", "Last-Event-ID": last},
    ).text
    a.decide(aid, "ACCEPT_PASS")
    retention = api.get(a.path + "/retention", headers={"X-Actor-Id": "wang"}).json()
    closed = datetime.fromisoformat(retention["closed_at"])
    assert datetime.fromisoformat(retention["user_access_until"]) == closed + timedelta(days=90)
    assert datetime.fromisoformat(retention["audit_retain_until"]) == closed + timedelta(days=365)
    with a.factory.begin() as db:
        art = db.scalar(select(m.ArtifactRow).filter_by(run_id=a.id))
        art.user_access_until = m.utcnow() - timedelta(days=1)
        path = "evidence/" + art.id
        audit = str([r.record for r in db.scalars(select(m.AuditRow))])
    assert (
        api.get(path, headers={"X-Actor-Id": "wang"}).json()["error"]["code"]
        == "EVIDENCE_RETENTION_EXPIRED"
    )
    assert api.get(path, headers={"X-Actor-Id": "audit"}).status_code == 200
    assert a.git.secret not in str(result) + stream + caplog.text + audit
    assert all(
        a.git.secret.encode() not in f.read_bytes() for f in lab.root().rglob("*") if f.is_file()
    )
    assert len(writes(a)) == 2
    with a.factory.begin() as db:
        expired = db.get(m.ArtifactRow, art.id)
        expired.audit_retain_until = m.utcnow() - timedelta(days=1)
        project = db.get(m.ProjectRow, "mall-core")
        project.admission = dict(project.admission, audit_hold=True)
    a.tick()
    assert api.get(path, headers={"X-Actor-Id": "audit"}).status_code == 200
    with a.factory.begin() as db:
        project = db.get(m.ProjectRow, "mall-core")
        project.admission = dict(project.admission, audit_hold=False)
    a.tick()
    assert api.get(path, headers={"X-Actor-Id": "audit"}).status_code == 404
    assert not (lab.root() / "evidence-clean" / art.id).exists()


def set_state(a, k, state):
    path = a.git.bare(a.id, k) / "mrs.json"
    items = json.loads(path.read_text())
    items[0]["state"] = state
    path.write_text(json.dumps(items))
    if state == "merged":
        lab.git(path.parent, "update-ref", "refs/heads/main", items[0]["sha"])


@pytest.mark.parametrize("status", ["merged", "closed", "external"])
def test_redelivery(api, status):
    a = Pilot(api)
    a.approve()
    result = a.execute()
    external = status == "external"
    if external:
        status = "closed"
    set_state(a, "shop-web", status)
    refresh = a.prefix + "refresh-merge-status"
    assert send(api, a.path + "/" + refresh, {})["repositories"][1]["merge_state"] == status.upper()
    a.git.offline = True
    assert send(api, a.path + "/" + refresh, {})["repositories"][1]["last_verified_at"]
    a.git.offline = False
    w = a.workspace()
    assert (
        api.get(
            "http://testserver" + w["preview_service"]["preview_path"] + "api/order/2",
            headers={"X-Actor-Id": "wang"},
        ).status_code
        == 404
    )
    a.decide(
        w["acceptance_decision_id"],
        "REJECT_RETURN",
        payload=dict(
            failed_ac_ids=["A1"],
            repro_steps="second page",
            actual_behavior="missing",
            expected_behavior="paid",
            updated_testcases=[
                dict(
                    id="extra",
                    ac_id="A1",
                    title="page",
                    steps=["search"],
                    expected_result="paid",
                )
            ],
        ),
    )
    a.tick(3)
    a.plan = a.post("delivery-preflight")
    assert a.plan["repositories"][1]["re_delivery_branch"] == "CREATE_AFTER_" + status.upper()
    assert a.plan["repositories"][0]["re_delivery_branch"] == "UPDATE_OPEN_MR"
    if external:
        advance(a.git.bare(a.id, "order-api"), result["repositories"][0]["source_branch"])
        before = refs(a)
        blocked = a.post("delivery-preflight")
        assert not blocked["decision_id"] and blocked["blocking_items"] == [
            "PREVIOUS_MR_EXTERNAL_COMMITS"
        ]
        assert before == refs(a) and len(writes(a)) == 2
        return
    a.approve()
    assert a.execute()["repositories"][1]["mr_ref"] == "!2"
    assert writes(a)[-2:] == [("order-api", "PUT"), ("shop-web", "POST")]
    assert a.workspace()["test_report_summary"]["fix_rounds_used"] == 1
    new = a.workspace()
    assert api.get(
        "http://testserver" + new["preview_service"]["preview_path"] + "api/order/2",
        headers={"X-Actor-Id": "wang"},
    ).json() == {"status": "paid"}
    assert new["revision_id"] == w["revision_id"] and new["test_report_summary"]["latest_round_no"] == 2
    with a.factory() as db:
        reviews = db.get(m.Execution, a.id).data["reviews"]
        assert len({item["reviewer_identity"] for item in reviews}) == 2


def test_cross_task_and_halt(api):
    a = Pilot(api)
    result = a.approve()
    old = refs(a)
    for endpoint, data in [
        ("stop", dict(expected_state_version=1, reason="test")),
        ("refresh-merge-status", {}),
        (
            "terminate-partial",
            dict(
                expected_state_version=1,
                reason="test",
                followup_plan="manual",
                acknowledged_legacy_mrs=[],
            ),
        ),
        ("repos/shop-web/reconcile", dict(expected_state_version=1)),
    ]:
        send(api, "tasks/TASK-1024/" + a.prefix + endpoint, data, status=404)
    send(
        api,
        a.path + "/" + a.prefix + "refresh-merge-status",
        dict(repo_keys=["mall-gateway"]),
        status=404,
    )
    a.post(a.prefix + "repos/mall-gateway/reconcile", status=404)
    task = api.get(a.path, headers={"X-Actor-Id": "wang"}).json()["task"]
    assert task["active_delivery_id"] == result["delivery_id"]
    assert task["delivery_binding_hash"] == a.binding["binding_hash"]
    assert task["delivery_status"] == "APPROVED_PENDING_EXEC"
    assert (
        send(
            api,
            a.path + "/deliveries/execute",
            dict(expected_state_version=a.plan["state_version"], decision_id=a.decision, **a.binding),
            status=409,
        )["error"]["code"]
        == "STALE_STATE_VERSION"
    )
    send(
        api,
        "admin/emergency-halts",
        dict(scope_type="PROJECT", scope_id="mall-core", active=True, reason="stop"),
        "manager",
    )
    assert a.execute(422)["error"]["code"] == "EMERGENCY_HALT_ACTIVE"
    assert not a.git.pushes and not writes(a) and refs(a) == old
    assert not (a.git.root / a.id / "mall-gateway").exists()


def test_late_service_ready(api, monkeypatch):
    """S62. Simulate an hour between MR verification and successful service checks."""
    from contextlib import contextmanager

    a = Pilot(api)
    a.approve()
    serve = lab.serve
    start = m.utcnow()
    monkeypatch.setattr(m, "utcnow", lambda: start)

    @contextmanager
    def delayed(*args, **kwargs):
        with serve(*args, **kwargs) as url:
            yield url
        monkeypatch.setattr(m, "utcnow", lambda: start + timedelta(hours=1))

    monkeypatch.setattr(lab, "serve", delayed)
    a.execute()
    w = a.workspace()
    service = w["preview_service"]
    assert datetime.fromisoformat(w["overdue_status"]["waiting_since"]) == start
    assert datetime.fromisoformat(service["ready_at"]) == start + timedelta(hours=1)
    assert datetime.fromisoformat(service["expires_at"]) == start + timedelta(hours=25)

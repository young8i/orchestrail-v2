import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import secrets

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

from orchestrail_v2.api import engine, lab, outbox
from orchestrail_v2.node import auth, registry as reg, temporal
from orchestrail_v2.persistence import models as m
from test_wave1 import api as wave, SUBMIT, binding, create, detail, send
from test_wave2 import isolated as isolated

api = wave
NODE = "runner-sh-02"
LIST = "admin/execution-nodes"
DRAIN = LIST + "/" + NODE + "/drain"
BASE = "http://127.0.0.1:45190"
REG = dict(
    node_id=NODE,
    deployment_mode="LOCAL_ISOLATED",
    max_concurrency=1,
    docker_ready=True,
    capabilities=[
        "order-api",
        "shop-web",
        "snapshot",
        "docker",
        "browser:ego_lite",
        "browser:playwright_chromium",
    ],
    browser_runners=[reg.PLAY, reg.EGO],
    temporal_task_queue=reg.queue(NODE),
    preview_proxy_endpoint=BASE,
)
BEAT = dict(
    active_runs=0,
    docker_ready=True,
    browser_runners=[reg.PLAY, reg.EGO],
    active_lease_ids=[],
)
OPS = {"X-Actor-Id": "ops"}
USER = {"X-Actor-Id": "wang"}


@pytest.fixture
def registered(api, monkeypatch, tmp_path):
    monkeypatch.setenv("ORCHESTRAIL_DISPATCH_MODE", "TEMPORAL")
    key = tmp_path / "trust"
    key.write_text(
        json.dumps(
            {NODE: dict(key=secrets.token_hex(32), endpoint=BASE, org_id="org-1")}
        )
    )
    key.chmod(0o600)
    monkeypatch.setenv("ORCHESTRAIL_NODE_TRUST_FILE", str(key))
    factory = api.app.state.session_factory
    with factory.begin() as db:
        db.execute(delete(m.Node))
    assert signed(api, "register", REG).json() == dict(
        node_id=NODE,
        status="ONLINE",
        heartbeat_interval_seconds=15,
        lease_ttl_seconds=90,
    )
    return factory


def signed(client, part, payload, replay=False):
    body = json.dumps(payload).encode()
    path = "internal/nodes/" + part
    headers = auth.signed(NODE, "/v2/" + path, body)
    response = client.post(path, headers=headers, content=body)
    if replay:
        assert client.post(path, headers=headers, content=body).status_code == 403
    return response


def operation(api, path, action, status=200):
    version = detail(api, path + "/execution")["state_version"]
    return send(
        api,
        path + "/operations",
        dict(expected_state_version=version, action=action),
        status=status,
    )


def block(body, code):
    assert body["error"]["code"] == code and body["error"]["retryable"] is True
    assert body["error"]["details"]["counts_against_fix_limit"] is False


def test_control(api, registered):
    body = dict(action="DRAIN", reason="维护窗口")
    assert api.get(LIST, headers=USER).json()["error"]["code"] == "ROLE_FORBIDDEN"
    assert send(api, DRAIN, body, status=403)["error"]["code"] == "ROLE_FORBIDDEN"
    for name in ("ops", "audit", "manager", "admin"):
        result = api.get(LIST, headers={"X-Actor-Id": name})
        assert result.status_code == 200 and BASE not in result.text
        assert result.json()["summary"] == dict(
            online=1, offline=0, draining=0, used_slots=0, total_slots=1
        )
    for name in ("manager", "audit"):
        send(api, DRAIN, body, name, status=403)
    assert (
        api.post("internal/nodes/register", json=REG, headers=USER).status_code == 403
    )
    assert (
        signed(
            api, "register", dict(REG, preview_proxy_endpoint="http://127.0.0.1:1234")
        ).status_code
        == 403
    )
    assert (
        signed(
            api, "register", dict(REG, capabilities=["glpat-" + "test-opaque"])
        ).status_code
        == 403
    )
    assert signed(api, "register", REG, True).is_success
    first = send(api, DRAIN, body, "ops", key="drain")
    assert first == send(api, DRAIN, body, "ops", key="drain")
    assert first == dict(
        node_id=NODE, operation_id="drain", status="DRAINING", active_runs=0
    )
    assert signed(api, "register", REG).json()["status"] == "DRAINING"
    assert signed(api, NODE + "/heartbeat", BEAT).json()["desired_status"] == "DRAINING"
    path = create(api)
    block(send(api, path + "/revisions", SUBMIT, status=409), "EXECUTION_NODE_DRAINING")
    with registered() as db:
        assert db.get(m.AuditRow, ("org-1", "drain")).record["node_id"] == NODE
        assert not db.get(
            m.TaskRevisionRow, detail(api, path)["revision"]["id"]
        ).fix_rounds_used
    assert send(api, DRAIN, dict(body, action="RESUME"), "admin")["status"] == "ONLINE"
    assert (
        signed(api, "heartbeat", dict(BEAT, node_id=NODE)).json()["desired_status"]
        == "ONLINE"
    )
    assert detail(api, "health")["available_browser_runners"] == [reg.EGO, reg.PLAY]
    assert (
        detail(api, "projects/mall-core/readiness")["execution_nodes"][0]["node_id"]
        == NODE
    )
    components = api.get("admin/infra-readiness", headers=OPS).json()["components"]
    assert components["execution_node"]["status"] == "DEGRADED"
    assert components["browser_runner"]["mode"] == "EGO_LITE_ENABLED"


def test_slots(api, registered):
    paths = [create(api), create(api)]

    def start(path):
        return api.post(
            path + "/revisions",
            json=SUBMIT,
            headers={**USER, "Idempotency-Key": path.split("/")[-1]},
        )

    with ThreadPoolExecutor(2) as workers:
        responses = list(workers.map(start, paths))
    assert sorted(r.status_code for r in responses) == [202, 409]
    assert signed(api, "heartbeat", dict(BEAT, node_id=NODE)).status_code == 200
    assert api.get(LIST, headers=OPS).json()["summary"]["used_slots"] == 1
    with registered() as db:
        assert all(
            not db.get(
                m.TaskRevisionRow, detail(api, path)["revision"]["id"]
            ).fix_rounds_used
            for path in paths
        )


def test_offline_no_migration(api, registered):
    path = create(api)
    result = send(api, path + "/revisions", SUBMIT, status=202)
    with registered.begin() as db:
        db.get(m.Node, NODE).heartbeat -= timedelta(seconds=91)
        reg.reconcile(db)
    assert api.get(LIST, headers=OPS).json()["summary"]["offline"] == 1
    block(operation(api, path, "RETRY", 503), "EXECUTION_NODE_OFFLINE")
    assert api.get(LIST, headers=OPS).json()["summary"]["used_slots"] == 1
    view = detail(api, path + "/execution")
    assert (
        view["node_id"] == NODE
        and view["last_node_error"]["code"] == "EXECUTION_NODE_OFFLINE"
    )
    assert not view["last_node_error"]["counts_against_fix_limit"]
    assert signed(api, "heartbeat", dict(BEAT, node_id=NODE)).is_success
    operation(api, path, "RETRY")
    with registered() as db:
        run = db.get(m.TaskRunRow, result["run_id"])
        assert run.node_id == NODE and not run.last_node_error
        assert db.get(m.TaskRevisionRow, run.revision_id).fix_rounds_used == 0


class Receiver:
    temporal = True

    def __init__(self):
        self.calls = []

    def accept(self, key, kind, payload):
        assert set(payload) == {"node_id", "run_id", "namespace"}
        self.calls.append(key)
        if len(self.calls) == 1:
            raise TimeoutError("glpat-" + "test-dispatch")
        return dict(command_key=key, workflow_exec_id="workflow-run")


def test_replay_outbox_fences(api, registered, monkeypatch):
    factory, receiver = registered, Receiver()
    path = create(api)
    run = send(api, path + "/revisions", SUBMIT, status=202)["run_id"]
    with factory() as db:
        cmd = db.scalar(select(m.OutboxRow).filter_by(run_id=run))
    with pytest.raises(HTTPException) as exc:
        outbox.dispatch(factory, cmd.id, receiver)
    assert exc.value.status_code == 503
    block({"error": exc.value.detail}, "TEMPORAL_DISPATCH_FAILED")
    engine.tick(factory)
    outbox.drain(factory)
    view = detail(api, path + "/execution")
    assert view["temporal_dispatch"]["outbox_status"] == "DISPATCHING"
    assert view["stage"] == "PLANNING" and "test-dispatch" not in str(view)
    assert not detail(api, path)["revision"]["fix_rounds_used"]
    block(
        api.get(path + "/execution?raise_on_block=true", headers=USER).json(),
        "TEMPORAL_DISPATCH_FAILED",
    )
    operation(api, path, "RETRY")
    temporal.relay_once(factory, receiver)
    assert outbox.dispatch(factory, cmd.id, receiver)["command_key"] == cmd.command_key
    assert receiver.calls == [cmd.command_key] * 2

    def replay():
        item = temporal.checkpoint(factory, run)
        assert item and not item.get("done")
        temporal.apply(factory, item)
        temporal.apply(factory, item)
        return item

    plan = replay()
    assert len(detail(api, path)["plan_versions"]) == 1
    send(api, *binding(detail(api, path)), status=202)
    temporal.relay_once(factory, receiver)
    replay()
    temporal.apply(factory, plan)
    replay()
    view = detail(api, path + "/execution")
    assert view["phase"] == "WRITE_GRANT_MISSING" and not (lab.root() / run).exists()
    send(api, DRAIN, dict(action="DRAIN", reason="维护"), "ops")
    send(
        api,
        path + "/repo-write-grants",
        dict(
            expected_state_version=view["state_version"],
            repo_keys=list(lab.FILES),
            reason="批准",
        ),
    )
    writes = []
    write = lab.write_proposal

    def counted(tree, key, data):
        writes.append(key)
        write(tree, key, data)

    monkeypatch.setattr(lab, "write_proposal", counted)
    dev = replay()
    serve = lab.serve
    from contextlib import contextmanager

    @contextmanager
    def sandbox(*args, **kwargs):
        with monkeypatch.context() as mp:
            mp.delenv("ORCHESTRAIL_DOCKER_IMAGE")
            with serve(*args, **kwargs) as url:
                yield url

    monkeypatch.setattr(lab, "serve", sandbox)
    monkeypatch.setenv("ORCHESTRAIL_DOCKER_IMAGE", "sha256:" + "a" * 64)
    monkeypatch.setattr(lab, "probe", lambda url: (True, b"paid", b"clean"))
    replay()
    temporal.apply(factory, dev)
    replay()
    view = detail(api, path + "/execution")
    assert view["phase"] == "PREFLIGHT" and view["node_status"] == "DRAINING"
    assert view["temporal_dispatch"]["workflow_id"] == "run-" + run
    assert sorted(writes) == sorted(lab.FILES)
    assert detail(api, path + "/test-reports")["fix_rounds_used"] == 0
    with factory() as db:
        rows = db.scalars(select(m.OutboxRow).filter_by(run_id=run)).all()
        assert len(rows) == 2 and all(
            r.dispatch_status == "ACKED" and r.consumed_at for r in rows
        )
        assert db.get(m.TaskRunRow, run).workflow_exec_id == "workflow-run"


def test_cursor_and_revocation(api, registered):
    path = create(api)
    send(api, path + "/revisions", SUBMIT, status=202)
    replay = (
        api.get(path + "/events?follow=false", headers=USER).text.strip().split("\n\n")
    )
    node = replay[-1]
    assert node.startswith("id: node-") and "event: execution_node_updated" in node
    assert set(json.loads(node.split("data: ")[1])) == {
        "task_id",
        "run_id",
        "node_id",
        "node_status",
        "dispatch_mode",
        "browser_runner_mode",
        "phase",
        "state_version",
    }
    cursor = replay[-2].splitlines()[0].split(": ")[1]
    assert cursor.isdigit() and BASE not in node
    after = api.get(
        path + "/events?follow=false", headers={**USER, "Last-Event-ID": cursor}
    )
    assert after.text.strip() == node

    async def revoke():
        broker = api.app.state.broker
        stream = broker.stream(
            registered,
            path.split("/")[-1],
            "wang",
            None,
            "wang",
            int(cursor),
            True,
            True,
        )
        assert "connected" in await anext(stream)
        broker.publish(user="wang", revoke=True)
        await asyncio.sleep(0)
        assert "permission_invalidated" in await anext(stream)
        with pytest.raises(StopAsyncIteration):
            await anext(stream)

    asyncio.run(revoke())


def test_managed_preview(api, registered, monkeypatch):
    from fastapi.testclient import TestClient
    from orchestrail_v2.node import preview
    from orchestrail_v2.infra import runtime
    from orchestrail_v2.api.control import fingerprint, uid

    path = create(api)
    run = send(api, path + "/revisions", SUBMIT, status=202)["run_id"]
    key, commits = uid(), {"order-api": "c" * 40}
    now = m.utcnow()
    with registered.begin() as db:
        row = db.get(m.TaskRunRow, run)
        db.add(
            m.Execution(
                run_id=run,
                phase="REVIEW",
                data=dict(reports=[dict(lease_id=key, tested_commits_map=commits)]),
            )
        )
        db.add(
            m.TestServiceLeaseRow(
                id=key,
                task_id=row.task_id,
                run_id=run,
                revision_id=row.revision_id,
                tested_commits_hash=fingerprint(commits),
                node_id=NODE,
                endpoint_token_hash=uid(),
                snapshot_manifest_ref="git:" + fingerprint(commits),
                status="READY",
                ready_at=now,
                expires_at=now + timedelta(hours=24),
            )
        )
    calls = []
    monkeypatch.setattr(
        runtime, "docker", lambda *a: pytest.fail("control touched Docker")
    )
    monkeypatch.setattr(engine, "files", lambda *a: {"/": b"verified"})
    with TestClient(preview.application(registered)) as service:

        def route(url, **kw):
            assert url == BASE + preview.RPC
            assert kw["follow_redirects"] is False and kw["trust_env"] is False
            assert set(kw["headers"]) == {
                "X-Node-Id",
                "X-Node-Signature",
                "X-Node-Nonce",
                "X-Node-Time",
                "Content-Type",
            }
            calls.append(url)
            return service.post(
                preview.RPC, content=kw["content"], headers=kw["headers"]
            )

        monkeypatch.setattr(auth.httpx, "post", route)
        url = "http://testserver/preview/" + key + "/"
        assert api.get(url, headers={"X-Actor-Id": "li"}).status_code == 403
        assert api.get(url + "other", headers=USER).status_code == 404 and not calls
        res = api.get(url, headers={**USER, "Authorization": "opaque"})
        assert res.content == b"verified" and res.headers["cache-control"] == "no-store"
        assert len(calls) == 1
        with registered.begin() as db:
            db.get(m.Node, NODE).preview_proxy_endpoint = "http://127.0.0.1:45678"
        assert api.get(url, headers=USER).status_code == 422 and len(calls) == 1
        with registered.begin() as db:
            lease = db.get(m.TestServiceLeaseRow, key)
            lease.ready_at -= timedelta(hours=25)
            lease.expires_at -= timedelta(hours=25)
        assert api.get(url, headers=USER).status_code == 404
        beat = signed(
            api, "heartbeat", dict(BEAT, node_id=NODE, active_lease_ids=[key])
        )
        assert beat.json()["expired_lease_ids"] == [key]


def test_offline_planning_stop_requires_independent_proof(api, registered):
    path = create(api)
    run = send(api, path + "/revisions", SUBMIT, status=202)["run_id"]
    with registered.begin() as db:
        db.get(m.Node, NODE).heartbeat -= timedelta(seconds=91)
    assert operation(api, path, "CANCEL")["status"] == "PENDING"
    control = detail(api, path)["execution_control"]
    assert control["run_status"] == "STOP_VERIFICATION_PENDING"
    assert control["node_lost_info"]["run_id"] == run
    assert (
        api.get("admin/nodes", headers=OPS).json()[0]["lost_runs"][0]["run_id"] == run
    )
    assert signed(api, "heartbeat", dict(BEAT, node_id=NODE)).is_success
    assert api.get(LIST, headers=OPS).json()["summary"]["used_slots"] == 1
    assert detail(api, path + "/execution")["phase"] == "STOP_UNKNOWN"
    verify = path + "/runs/" + run + "/safe-stop-verify"
    proof = dict(
        no_external_write_verified=True,
        termination_evidence_ref="stop-1",
        verification_note="verified",
    )
    send(api, verify, proof, "wang", status=403)
    send(api, verify, {}, "ops", status=422)
    assert send(api, verify, proof, "ops")["run_slot_released"]
    assert api.get(LIST, headers=OPS).json()["summary"]["used_slots"] == 0


def test_reopen_bound_worker(api, registered):
    path = create(api)
    run = send(api, path + "/revisions", SUBMIT, status=202)["run_id"]
    with registered.begin() as db:
        r = db.get(m.TaskRunRow, run)
        t = db.get(m.TaskRow, r.task_id)
        t.active_run_id = None
        t.stage_label = t.closure_state = r.status = "COMPLETED"
        r.workflow_id, r.workflow_exec_id = "run-" + run, "last-workflow"
        cmd = db.scalar(select(m.OutboxRow).filter_by(run_id=run))
        cmd.dispatch_status, cmd.consumed_at = "ACKED", m.utcnow()
        db.add(
            m.Execution(
                run_id=run,
                phase="COMPLETED",
                data=dict(
                    keys=["order-api"],
                    heads={"order-api": "c" * 40},
                    commits={"order-api": "c" * 40},
                ),
            )
        )
    assert temporal.checkpoint(registered, run)["done"]
    body = dict(
        expected_state_version=2, reopen_mode="FIX_ORIGINAL_REVISION", reason="修订复测"
    )
    send(api, DRAIN, dict(action="DRAIN", reason="维护"), "ops")
    block(send(api, path + "/reopen", body, status=409), "EXECUTION_NODE_DRAINING")
    send(api, DRAIN, dict(action="RESUME", reason="恢复"), "ops")
    send(api, path + "/reopen", body)
    assert not temporal.checkpoint(registered, run)
    receiver = Receiver()
    receiver.calls.append("previous")
    for _ in range(2):
        temporal.relay_once(registered, receiver)
    assert len(receiver.calls) == 2 and receiver.calls[-1].startswith("NODE_REOPEN:")
    assert temporal.checkpoint(registered, run)["run_id"] == run
    assert (
        detail(api, path + "/execution")["temporal_dispatch"]["workflow_run_id"]
        == "workflow-run"
    )

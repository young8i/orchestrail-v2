from datetime import datetime, timedelta
from pathlib import Path
import socket

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from orchestrail_v2.api import lab
from orchestrail_v2.api.app import create_app
from orchestrail_v2.api.engine import tick
from orchestrail_v2.persistence import models as m
from test_wave1 import send

LI = "tasks/TASK-1025"
WANG = "tasks/TASK-1024"


@pytest.mark.parametrize("action", ["ACCEPT_PASS", "REJECT_RETURN"])
def test_interactive_pilot(tmp_path, monkeypatch, action):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from sandbox_demo.__main__ import initialize, serve

    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path))
    monkeypatch.setenv("ORCHESTRAIL_LOCAL_PILOT", "true")
    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    for key in ("ORCHESTRAIL_MINIO", "ORCHESTRAIL_DOCKER_IMAGE"):
        monkeypatch.delenv(key, raising=False)

    connect = socket.socket.connect
    external = []

    def local_only(sock, address):
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1"):
            external.append(address)
            raise AssertionError(address)
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", local_only)
    app = create_app(
        "sqlite:///" + str(tmp_path / "demo.db"), env="test", allow_sandbox_auth=True
    )
    git = app.state.pilot
    assert isinstance(git.service._http._transport, httpx.MockTransport)

    def ready(app, host, port):
        assert host == "127.0.0.1"
        assert len(git.pushes) == 2
        assert not list(tmp_path.rglob("mall-gateway"))

    monkeypatch.setattr(uvicorn, "run", ready)
    serve(app, pilot=True, port=0)
    # Reopen the same private database after the background worker stops.
    # Advance the clock and worker explicitly so FIX cannot race the next tick.
    initialize(app)
    with TestClient(app, base_url="http://testserver/v2/") as c:
        exercise(c, action)
    initialize(app)
    assert len(git.pushes) == 4
    assert [method for _, method, _ in git.requests if method != "GET"] == ["POST"] * 4
    assert not list(tmp_path.rglob("mall-gateway"))
    app.state.engine.dispose()
    assert not external


def exercise(c, action):
    factory = c.app.state.session_factory
    git = c.app.state.pilot

    def get(path, user="li", status=200):
        response = c.get(path, headers={"X-Actor-Id": user})
        assert response.status_code == status, response.text
        return response

    def workspace(path, user):
        w = get(path + "/acceptance-workspace", user).json()
        assert w["can_submit_acceptance"]
        detail = get(path, user).json()
        assert detail["task"]["active_delivery_id"] == w["delivery_id"]
        assert detail["task"]["delivery_status"] == "ALL_VERIFIED"
        (decision,) = detail["open_decisions"]
        assert decision["decision_type"] == "ACCEPTANCE_DECIDE"
        assert decision["id"] == w["acceptance_decision_id"]
        rows = {r["repo_key"]: r for r in detail["delivery_repositories"]}
        assert {r["repo_key"] for r in w["repositories"]} == set(lab.FILES)
        for row in w["repositories"]:
            key = row["repo_key"]
            mr = get("http://testserver" + row["mr_url"], user).json()
            bare = git.bare(w["run_id"], key)
            assert (
                mr["sha"]
                == row["tested_commit"]
                == lab.git(bare, "rev-parse", rows[key]["source_branch"])
            )
        return w

    get(LI, "wang", 403)
    get(WANG, "li", 403)
    get(LI + "/acceptance-workspace", "wang", 403)
    wang = get(WANG, "wang").json()
    rows = {r["repo_key"]: r for r in wang["delivery_repositories"]}
    gateway = rows.pop("mall-gateway")
    assert (
        gateway["repo_key"] == "mall-gateway"
        and gateway["action_kind"] == "PLANNED_NOOP"
    )
    (decision,) = wang["open_decisions"]
    assert decision["decision_type"] == "DELIVERY_CONFIRM_REAL"
    pre = send(c, WANG + "/delivery-preflight", {})
    assert set(rows) == set(lab.FILES)
    assert all(r["repo_status"] == "PENDING" and not r["delivery_id"] for r in rows.values())
    assert {k: r["tested_commit"] for k, r in rows.items()} == {
        r["repo_key"]: r["tested_commit"] for r in pre["repositories"]
    }
    assert pre["ready"] and pre["binding_hash"] == decision["binding_hash"]
    assert (
        pre["decision_id"] == decision["id"]
        and pre["preflight_id"] == decision["target_ref"]
    )
    assert (
        pre["checks_summary"]["automated_test"]
        == pre["checks_summary"]["independent_review"]
        == "PASS"
    )
    w = workspace(LI, "li")
    old = w["preview_service"]
    assert old["status"] == "READY"
    assert datetime.fromisoformat(old["expires_at"]) - datetime.fromisoformat(
        old["ready_at"]
    ) == timedelta(days=1)
    url = "http://testserver" + old["preview_path"]
    html = get(url).content
    assert get(url + "api/order").json() == {"status": "paid"}
    writes = len(git.requests)
    result = send(
        c, LI + "/deliveries/" + w["delivery_id"] + "/refresh-merge-status", {}, "li"
    )
    assert all(r["merge_state"] == "OPENED" for r in result["repositories"])
    assert all(method == "GET" for _, method, _ in git.requests[writes:])
    if action == "ACCEPT_PASS":
        with factory.begin() as db:
            lease = db.get(m.TestServiceLeaseRow, old["lease_id"])
            lease.ready_at -= timedelta(days=2)
            lease.expires_at -= timedelta(days=2)
        tick(factory)
        get(url, status=404)
        expired = get(LI + "/acceptance-workspace").json()
        assert not expired["can_submit_acceptance"]
        new = send(
            c,
            LI + "/acceptance-service/restart",
            dict(
                previous_lease_id=old["lease_id"],
                expected_state_version=expired["state_version"],
            ),
            "li",
        )
        assert new["lease_id"] != old["lease_id"] and new["remaining_seconds"] > 86390
        for key in ("tested_commits_hash", "snapshot_manifest_ref"):
            assert new[key] == old[key]
        url = "http://testserver" + new["preview_path"]
        assert get(url).content == html and get(url + "api/order").json() == {
            "status": "paid"
        }
    w = workspace(LI, "li")
    binding = {key: pre[key] for key in ("preflight_id", "binding_hash")}
    approved = send(
        c,
        "decisions/" + decision["id"] + "/resolve",
        dict(
            action="CONFIRM_REAL_DELIVERY",
            expected_state_version=pre["state_version"],
            expected_todo_version=decision["todo_version"],
            payload=binding,
        ),
        status=202,
    )
    result = send(
        c,
        WANG + "/deliveries/execute",
        dict(
            expected_state_version=approved["state_version"],
            decision_id=decision["id"],
            **binding,
        ),
    )
    assert result["delivery_id"] == approved["delivery_id"]
    assert result["real_remote_writes"] == 4
    other = workspace(WANG, "wang")
    assert other["run_id"] != w["run_id"]
    get(WANG + "/acceptance-workspace", "li", 403)
    body = dict(
        action=action,
        expected_state_version=w["state_version"],
        expected_todo_version=w["acceptance_todo_version"],
    )
    if action == "REJECT_RETURN":
        body["payload"] = dict(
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
        )
    send(
        c,
        "decisions/" + w["acceptance_decision_id"] + "/resolve",
        body,
        "li",
        status=202,
    )
    task = get(LI).json()["task"]
    assert (
        task["closure_state"] == "COMPLETED"
        if action == "ACCEPT_PASS"
        else task["stage_label"] == "FIX"
    )
    assert (
        workspace(WANG, "wang")["acceptance_decision_id"]
        == other["acceptance_decision_id"]
    )

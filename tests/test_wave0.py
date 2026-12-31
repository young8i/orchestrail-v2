import json
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from orchestrail_v2.api.app import create_app
from orchestrail_v2.api.auth import COOKIE, digest
from orchestrail_v2.api.errors import CODES, fail
from orchestrail_v2.api.export import render
from orchestrail_v2.persistence.models import (
    ArtifactRow,
    ProjectRoleRow,
    SessionRow,
    UserRow,
    utcnow,
)
from sqlalchemy import delete


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(f"sqlite:///{tmp_path}/test.db", env="test", allow_sandbox_auth=True)
    ) as c:
        yield c


def login(client, user="wang", key="login"):
    return client.post("/v2/auth/login", headers={"Idempotency-Key": key}, json={"user_id": user})


def error(response, status, code, *, retryable=False):
    assert response.status_code == status
    body = response.json()["error"]
    assert body["code"] == code
    assert isinstance(body["message"], str) and body["operation_id"]
    assert body["retryable"] is retryable and isinstance(body["details"], dict)
    assert set(body) == {"code", "message", "retryable", "operation_id", "details"}
    return body


def test_cookie_expiry_switch_logout(client):
    error(client.get("/v2/me"), 401, "UNAUTHENTICATED")
    res = login(client)
    assert res.json() == {"user_id": "wang"}
    assert "HttpOnly" in res.headers["set-cookie"] and "SameSite=lax" in res.headers["set-cookie"]
    old = client.cookies[COOKIE]
    assert login(client).json() == res.json()
    assert client.cookies[COOKIE] == old
    error(login(client, "li"), 409, "IDEMPOTENCY_PAYLOAD_MISMATCH")
    login(client, "li", "second")
    assert client.get("/v2/me").json()["user"]["id"] == "li"
    with client.app.state.session_factory() as db:
        assert db.get(SessionRow, digest(old)).revoked_at
        session = db.get(SessionRow, digest(client.cookies[COOKIE]))
        session.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    error(client.get("/v2/me"), 401, "UNAUTHENTICATED")
    login(client, key="third")
    token = client.cookies[COOKIE]
    assert client.post("/v2/auth/logout", headers={"Idempotency-Key": "end"}).json() == {
        "logged_out": True
    }
    assert COOKIE not in client.cookies
    error(client.get("/v2/me", headers={"Cookie": f"{COOKIE}={token}"}), 401, "UNAUTHENTICATED")


@pytest.mark.parametrize(
    "env,flag", [("production", True), ("staging", True), ("dev", False), ("test", False)]
)
def test_production_hard_gate(client, env, flag):
    login(client)
    with TestClient(
        create_app(str(client.app.state.engine.url), env=env, allow_sandbox_auth=flag)
    ) as prod:
        prod.cookies.update(client.cookies)
        prod.headers["X-Actor-Id"] = "wang"
        error(prod.get("/v2/me"), 401, "UNAUTHENTICATED")
        error(login(prod), 404, "RESOURCE_NOT_FOUND")
        error(prod.post("/v2/_sandbox/access"), 404, "RESOURCE_NOT_FOUND")
        assert prod.get("/v2/health").is_success
        assert "/v2/auth/login" not in prod.app.openapi()["paths"]


def test_oidc_adapter_and_secure_cookie(monkeypatch):
    class Provider:
        issuer = "https://provider.invalid"

        async def authorize_access_token(self, request):
            return {"id_token": "fixture", "userinfo": {"iss": self.issuer, "sub": "subject"}}

    provider = Provider()
    monkeypatch.setenv("ORCHESTRAIL_OIDC_ISSUER", provider.issuer)
    monkeypatch.setenv("ORCHESTRAIL_OIDC_STATE_SECRET", "test-only")
    app = create_app("sqlite://", env="production", oidc=provider)
    with app.state.session_factory() as db:
        db.add(
            UserRow(
                id="account",
                org_id="org",
                name="例",
                email="test@example.invalid",
                dept="研发",
                oidc_issuer=provider.issuer,
                oidc_subject="subject",
            )
        )
        db.commit()
    with TestClient(app, base_url="https://testserver") as c:
        res = c.get("/v2/auth/oidc/callback")
        assert "Secure" in res.headers["set-cookie"]
        assert c.get("/v2/me", headers={"X-Actor-Id": "wang"}).json()["user"]["id"] == "account"
        provider.issuer = "https://other.invalid"
        error(c.get("/v2/auth/oidc/callback"), 401, "UNAUTHENTICATED")


@pytest.mark.parametrize(
    "user,expected",
    [
        ("wang", ["create_task"]),
        ("manager", ["manage_project_policy", "trigger_emergency_halt"]),
        ("ops", ["verify_ops_safe_stop"]),
        ("audit", ["view_audit_logs"]),
        ("security", ["review_quarantine"]),
        ("admin", ["trigger_emergency_halt", "view_audit_logs", "manage_project_onboarding"]),
    ],
)
def test_capabilities_are_not_proxy_authority(client, user, expected):
    login(client, user)
    me = client.get("/v2/me").json()
    assert len(me["capabilities"]) == 8 and me["capabilities"]["real_delivery_pilot_projects"]==[]
    assert {k for k, v in me["capabilities"].items() if v} == {"can_" + name for name in expected}
    assert set(me["user"]) == {"id", "email", "name", "dept", "org_id"}
    assert me["milestone"] == "V2-3" and me["server_time"].endswith("Z")
    assert client.get("/v2/projects/mall-core/readiness").is_success
    if user != "wang":
        assert not client.get("/v2/inbox").json()["items"]
        error(client.get("/v2/tasks/TASK-1024"), 403, "OWNER_ONLY_FORBIDDEN")
    with client.app.state.session_factory() as db:
        db.execute(delete(ProjectRoleRow).where(ProjectRoleRow.user_id == user))
        db.commit()
    error(client.get("/v2/projects/mall-core/readiness"), 403, "ROLE_FORBIDDEN")


def test_authorization_queries_and_idempotency(client):
    login(client)
    task = "/v2/tasks/TASK-1024"
    response = client.get(task)
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.json()["available_actions"] == []
    assert client.get(task + "/timeline?limit=2").json()["has_more"]
    assert client.get("/v2/tasks?page=2").json()["pagination"]["total"] == 1
    assert not client.get("/v2/inbox?project_id=x").json()["items"]
    assert not client.get("/v2/deliveries?status=x").json()["repositories"]
    error(client.get(task + "?revision_id=REV-1025-1"), 404, "RESOURCE_NOT_FOUND")
    with client.app.state.session_factory() as db:
        db.get(ArtifactRow, "ART-1024-FAIL-1").user_access_until = utcnow() - timedelta(seconds=1)
        db.commit()
    assert "summary" not in client.get(task).json()["artifacts"][0]
    access = "/v2/_sandbox/access"
    body = dict(task_id="TASK-1024", user_id="wang", revoked=False, can_read_material=False)
    headers = {"Idempotency-Key": "revoke"}
    error(client.post(access, json=body, headers=headers), 403, "ROLE_FORBIDDEN")
    headers["X-Actor-Id"] = "ops"
    original = client.post(access, json=body, headers=headers)
    assert original.is_success
    assert not client.get("/v2/tasks?q=订单").json()["tasks"]
    assert not client.get("/v2/deliveries").json()["repositories"]
    error(client.get(task), 403, "PERMISSION_REVOKED")
    restore = dict(body, can_read_material=True)
    error(client.post(access, json=restore, headers=headers), 409, "IDEMPOTENCY_PAYLOAD_MISMATCH")
    assert client.post(
        access, json=restore, headers={**headers, "Idempotency-Key": "restore"}
    ).is_success
    assert client.post(access, json=body, headers=headers).json() == original.json()
    assert client.get(task).is_success


def test_errors_and_reserved_codes(client):
    login(client)
    error(client.post("/v2/decisions/d/resolve"), 422, "ADMISSION_BLOCKED")
    for key in ("", "x" * 129):
        assert error(login(client, key=key), 422, "ADMISSION_BLOCKED")["details"]["missing_items"]
    error(
        client.get("/v2/tasks/TASK-1024/events?follow=false", headers={"Last-Event-ID": "invalid"}),
        422,
        "ADMISSION_BLOCKED",
    )

    @client.app.get("/fixture/{status}/{code}")
    def fixture(status: int, code: str):
        fail(status, code, current_state_version=9, expected_state_version=8, missing_items=[])

    for status in (409, 422, 428, 429, 503):
        for code in CODES[status]:
            err = error(
                client.get(f"/fixture/{status}/{code}"), status, code,
                retryable=status in (429, 503) or code in {
                    "AI_OUTPUT_SCHEMA_INVALID", "EGO_LITE_USER_TAKEOVER",
                    "EGO_LITE_PROFILE_LOCKED", "EXECUTION_NODE_DRAINING",
                },
            )
            assert err["details"]["current_state_version"] == 9


def test_export():
    schema = render()
    assert schema == Path("contracts/openapi.json").read_text() == render()
    doc = json.loads(schema)
    paths = doc["paths"]
    assert "202" in paths["/v2/decisions/{decision_id}/resolve"]["post"]["responses"]
    assert "405" not in paths["/v2/decisions/{decision_id}/resolve"]["post"]["responses"]
    stream = paths["/v2/tasks/{task_id}/events"]["get"]
    assert set(stream["x-sse-events"]) == {"timeline_event", "todo_updated", "permission_invalidated","delivery_repo_updated","acceptance_lease_updated","ai_execution_updated","execution_node_updated"}
    assert set(stream["responses"]["200"]["content"]) == {"text/event-stream"}
    assert len(doc["components"]["schemas"]["Capabilities"]["required"]) == 6
    assert doc["components"]["securitySchemes"]["APIKeyCookie"]["in"] == "cookie"
    assert doc["x-error-codes"]["428"] == ["SOFT_BUDGET_APPROVAL_REQUIRED"]


def test_history_and_missing_grants(client):
    from orchestrail_v2.persistence.models import TaskRevisionRow, UserAccessRow

    login(client)
    with client.app.state.session_factory() as db:
        db.add(
            TaskRevisionRow(
                id="history",
                task_id="TASK-1024",
                revision_no=0,
                goal="previous",
                pinned_policy_release_id="v1",
            )
        )
        db.commit()
    result = client.get("/v2/tasks/TASK-1024?revision_id=history").json()
    assert result["is_viewing_history"] and result["viewing_revision"]["goal"] == "previous"
    assert result["current_revision"]["id"] == "REV-1024-1"
    assert not result["task"]["can_decide"] and not result["open_decisions"]
    assert not result["runs"] and not result["artifacts"] and not result["delivery_repositories"]
    with client.app.state.session_factory() as db:
        db.delete(db.get(UserAccessRow, ("wang", "TASK-1024")))
        db.commit()
    assert client.get("/v2/tasks").json()["tasks"][0]["access_revoked"]
    error(client.get("/v2/tasks/TASK-1024/events?follow=false"), 403, "PERMISSION_REVOKED")


def test_production_authlib_requires_valid_state(monkeypatch):
    for key, value in {
        "ISSUER": "https://provider.invalid",
        "CLIENT_ID": "local-test",
        "CLIENT_SECRET": "fixture",
        "STATE_SECRET": "x" * 32,
        "CALLBACK_URL": "https://testserver/v2/auth/oidc/callback",
    }.items():
        monkeypatch.setenv("ORCHESTRAIL_OIDC_" + key, value)
    # No database connection or identity-provider request for an unsolicited callback.
    app = create_app("postgresql+psycopg://local@/unused?host=/nonexistent", env="production")
    c = TestClient(app, base_url="https://testserver")
    error(c.get("/v2/auth/oidc/callback?code=unused&state=unbound"), 401, "UNAUTHENTICATED")
    assert COOKIE not in c.cookies
    error(c.post("/v2/auth/logout", headers={"Origin": "https://testserver",
                                              "Sec-Fetch-Site": "same-origin"}), 401, "UNAUTHENTICATED")


def test_sandbox_session_headers(client):
    error(client.post("/v2/auth/login", json={"user_id": "wang"}), 422, "ADMISSION_BLOCKED")
    assert login(client).is_success
    me = client.get("/v2/me").json()
    assert "csrf_token" not in me
    assert client.get("/v2/me", headers={"X-CSRF-Token": "optional"}).json()["user"] == me["user"]
    error(client.post("/v2/auth/logout"), 422, "ADMISSION_BLOCKED")
    error(
        client.post(
            "/v2/_sandbox/access",
            headers={"X-Actor-Id": "ops"},
            json={
                "user_id": "wang",
                "task_id": "TASK-1024",
                "can_read_material": False,
                "revoked": True,
            },
        ),
        422,
        "ADMISSION_BLOCKED",
    )
    assert (
        client.get("/v2/tasks/TASK-1024/events?follow=false", headers={"Last-Event-ID": "4"}).content
        == b""
    )

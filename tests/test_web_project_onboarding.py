"""HTTP through the actual application and local vault. All upstream facts are synthetic."""

import hashlib
import json
import os
import secrets
from contextlib import contextmanager
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from orchestrail_v2.api.app import create_app
from orchestrail_v2.diagnostics import PrivateDict
from orchestrail_v2.infra.gitlab_transition import load_projects
from orchestrail_v2.persistence import models as m
from orchestrail_v2.workspace import registry
from test_mn01_policy import facts

BASE = "/v2/admin/projects"
PROJECT = "clinic-tools"
PATH = BASE + "/" + PROJECT
PERSON = "staff-qa"
ORIGIN = "http://10.12.1.1:8123"
MANIFEST = b"synthetic reviewed manifest"
CHECKSUM = hashlib.sha256(MANIFEST).hexdigest()


def bots(index=1):
    return PrivateDict(
        bot_user_id=10 + index, delivery_token_id=50 + index,
        observer_bot_id=30 + index, observer_token_id=20 + index,
        delivery_token=secrets.token_urlsafe(27), observer_token=secrets.token_urlsafe(27),
    )


def project(count=1, name=PROJECT, start=1):
    repos, steps, keys = [], [], []
    for index in range(start, start + count):
        key = f"lib-{index}"
        keys.append(key)
        repos.append(PrivateDict(
            repo_key=key, display_name="资料", project_path="lab/" + key, gitlab_project_id=index,
            target_branch="main", node_selector="local-test", repo_role="MODIFIABLE",
            baseline=None, **bots(index),
        ))
        for slot in ("build", "unit_test"):
            steps.append(dict(
                repo_key=key, slot=slot, argv=["mvn", "-B", "test"], cwd=".",
                timeout_seconds=30, reviewed_files={"pom.xml": CHECKSUM},
            ))
    return PrivateDict(
        project_id=name, name="合成业务", policy_version="p1",
        origin=ORIGIN, transport_policy=registry.HTTP, ca_bundle_pem=None,
        confirm_intranet_http_risk=True, preview_mode=registry.HEADLESS, repos=repos,
        admission_flags=dict(preview=False, report=True, read_allowed=True),
        member_bindings=[dict(actor_id=PERSON, gitlab_user_id=7, project_role="DEVELOPER",
                              rights={action + "_repos": keys for action in ("write", "accept", "deliver")})],
        command_profile=dict(steps=steps, profile_version="r1", config_source="CONTROL_PLANE_ALLOWLIST"),
        change_reason="本地验收",
    )


def inspection(data, draft=True):
    repo = data["repos"][0]
    value = PrivateDict(repo_key=repo["repo_key"], target_branch="main", file_paths=["pom.xml"])
    if draft:
        value["draft_connection"] = PrivateDict({
            **{k: data[k] for k in ("origin", "transport_policy", "confirm_intranet_http_risk", "ca_bundle_pem")},
            **{k: repo[k] for k in ("project_path", "gitlab_project_id", "observer_token", "delivery_token")},
        })
    return value


def rotation(index=5, version=1):
    return PrivateDict(expected_config_version=version, reason="合成轮换",
                       rotations=[PrivateDict(repo_key="lib-1", **bots(index))])


def lifecycle(action, version, **kw):
    return dict(action=action, expected_config_version=version, reason="合成验收", **kw)


def send(w, path, body, status=200, code=None, *, method="POST", key=None, actor="admin"):
    headers = {"X-Actor-Id": actor, "Idempotency-Key": key or uuid4().hex}
    res = w.client.request(method, path, headers=headers, json=body)
    assert res.status_code == status, (res.status_code, res.json().get("error", {}).get("code"))
    if code:
        assert res.json()["error"]["code"] == code
    return res.json()


def get(w, path=BASE, actor="admin", status=200):
    response = w.client.get(path, headers={"X-Actor-Id": actor})
    assert response.status_code == status
    return response.json()


class Upstream:
    def __init__(self):
        self.routes = PrivateDict()
        self.calls = []
        self.failure = None

    def add(self, data):
        for row in data["repos"]:
            index = row["gitlab_project_id"]
            root = f"projects/{index}"
            bot = row["observer_bot_id"]
            entry = facts(dict(id=index, path=row["project_path"], bot=row["bot_user_id"],
                               token_id=row["delivery_token_id"]))
            entry[True, "user"] = dict(id=bot, bot=True, state="active", is_admin=False)
            entry[True, root + f"/members/all/{bot}"] = dict(id=bot, state="active", access_level=40)
            entry[False, root + "/repository/branches/main"].update(name="main", commit={"id": "a"*40})
            entry[False, root + "/repository/files/pom.xml/raw"] = MANIFEST
            for (observer, path), record in entry.items():
                if "access_tokens" in path:
                    record.update(expires_at="2099-12-31")
                role = "observer_token" if observer else "delivery_token"
                self.routes[row[role], path] = record

    def handle(self, request):
        path = request.url.path.removeprefix("/api/v4/")
        if path.endswith("/protected_branches"):
            path += "?per_page=100"
        self.calls.append((request.method, path, "cookie" in request.headers))
        if self.failure:
            return self.failure(request)
        item = self.routes.get((request.headers["private-token"], path))
        if isinstance(item, bytes):
            return httpx.Response(200, content=item)
        if item is None:
            return httpx.Response(404)
        return httpx.Response(200, json=item, headers={"Set-Cookie": "synthetic=session"})


@contextmanager
def installation(tmp, patch, url=None):
    for name in list(os.environ):
        if name.startswith("ORCHESTRAIL_") or name.lower().endswith("_proxy"):
            patch.delenv(name)
    root = tmp.resolve() / "private/infra/projects"
    patch.setenv("ORCHESTRAIL_GITLAB_PROJECTS_DIR", str(root))
    patch.setenv("ORCHESTRAIL_EXECUTION", "true")
    upstream = Upstream()
    patch.setattr(httpx.HTTPTransport, "handle_request", lambda self, req: upstream.handle(req))
    url = url or "sqlite:///" + str(tmp / "web.db")
    app = create_app(url, env="test", allow_sandbox_auth=True)
    factory = app.state.session_factory
    with factory.begin() as db:
        for actor, org in ((PERSON, "org-1"), ("staff-review", "org-1"), ("staff-other", "org-2")):
            if not db.get(m.UserRow, actor):
                db.add(m.UserRow(id=actor, name="合成", dept="QA", email="test@example.invalid",
                                 oidc_issuer="https://issuer.invalid", oidc_subject=actor, org_id=org))
    with TestClient(app) as client:
        try:
            yield SimpleNamespace(app=app, factory=factory, client=client, root=root, url=url,
                                  upstream=upstream, pilot=app.state.pilot)
        finally:
            if app.state.pilot:
                app.state.pilot.close()


@pytest.fixture
def web(tmp_path, monkeypatch):
    with installation(tmp_path, monkeypatch) as w:
        yield w


def test_create_edit_verify_enable_disable_withdraw(web):
    w = web
    before = get(w)
    assert before["allowed_intranet_http_origins"] == []
    assert before["can_manage"] and {v["actor_id"] for v in before["available_members"]} == {
        PERSON, "staff-review"}
    assert before["items"][0]["source_kind"] == "BUILTIN_DEMO"
    assert get(w, BASE + "/mall-core")["read_only"]
    assert get(w, "/v2/me")["capabilities"]["can_manage_project_onboarding"]
    data = project(2)
    w.upstream.add(data)
    assert not load_projects(w.root)
    created = send(w, BASE, data, 201, key="new-project")
    assert created == send(w, BASE, data, 201, key="new-project")
    assert created["config_version"] == 1 and created["repo_topology"] == "MULTI_REPO"
    assert created["bots_configured"] and not created["real_delivery_allowed"]
    assert created["readiness_status"] == "PENDING_VERIFY" and created["onboarding_status"] == "DRAFT"
    assert get(w, PATH)["repos"] == created["repos"] and not w.upstream.calls
    send(w, BASE, dict(data, name="不同"), 409, "IDEMPOTENCY_PAYLOAD_MISMATCH", key="new-project")
    send(w, BASE, data, 409, "PROJECT_ID_ALREADY_EXISTS")
    assert not get(w, "/v2/projects", PERSON)["items"]
    task = dict(project_id=PROJECT, title="合成", goal="验证")
    send(w, "/v2/tasks", task, 422, "ADMISSION_BLOCKED", actor=PERSON)
    send(w, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 1), 422, "PROJECT_VERIFY_REQUIRED")
    partial = send(w, PATH+"/verify", {"repo_keys": ["lib-1"]})
    assert not partial["can_enable_simulation"]
    send(w, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 1), 422, "PROJECT_VERIFY_REQUIRED")
    report = send(w, PATH+"/verify", {})
    assert report["overall_status"] == "PASS" and report["can_enable_simulation"]
    assert report["remote_writes"] == 0 and len(report["repositories"]) == 2
    for result in report["repositories"]:
        assert len(result["checks"]) == 6 and {x["status"] for x in result["checks"]} == {"PASS"}
    assert get(w, PATH)["last_step1_report"] == report
    changed = send(w, PATH, dict(name="更名", expected_config_version=1), method="PATCH")
    assert changed["last_verify_status"] == "PASS" and changed["config_version"] == 2
    active = send(w, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 2))
    assert active["onboarding_status"] == "ACTIVE_SIMULATION" and not active["real_delivery_allowed"]
    assert get(w, "/v2/projects", PERSON)["items"][0]["project_id"] == PROJECT
    ready = get(w, "/v2/projects/"+PROJECT+"/readiness", PERSON)
    assert ready["readiness_status"] == "READY" and ready["command_profile_summary"]["steps"]
    task_id = send(w, "/v2/tasks", task, 201, actor=PERSON)["task_id"]
    disabled = send(w, PATH+"/lifecycle", lifecycle("DISABLE", 3))
    assert disabled["readiness_status"] == "DISABLED"
    assert not get(w, "/v2/projects", PERSON)["items"]
    send(w, "/v2/tasks", task, 422, "ADMISSION_BLOCKED", actor=PERSON)
    send(w, PATH+"/lifecycle", lifecycle("WITHDRAW", 4), 422)
    gone = send(w, PATH+"/lifecycle", lifecycle("WITHDRAW", 4, confirm_project_id=PROJECT))
    assert not gone["bots_configured"] and gone["onboarding_status"] == "REVOKED"
    assert not load_projects(w.root) and not w.pilot.adapters
    assert not any(p.name.startswith((".staging", ".backup")) for p in w.root.parent.iterdir())
    with w.factory() as db:
        assert db.get(m.UserAccessRow, (PERSON, task_id)).revoked
        assert not db.scalar(select(m.ProjectRoleRow).filter_by(project_id=PROJECT))
    send(w, "/v2/tasks", task, 422, "ADMISSION_BLOCKED", actor=PERSON)
    assert w.upstream.calls and all(m == "GET" and not cookie for m, _, cookie in w.upstream.calls)


def test_draft_and_stored_inspection(web):
    data = project()
    web.upstream.add(data)
    for draft in (True, False):
        if not draft:
            send(web, BASE, data, 201)
        route = (BASE + "/_draft" if draft else PATH) + "/remote-inspect"
        res = send(web, route, inspection(data, draft))
        assert res["protected_branches"] == [
            dict(name="main", allow_force_push=False, bot_can_push=False, compliant=True)]
        assert res["reviewed_files"] == [
            dict(path="pom.xml", found=True, sha256=CHECKSUM, size_bytes=len(MANIFEST), ref_commit="a"*40)]
        assert res["remote_writes"] == 0
        if draft:
            assert not list(web.root.iterdir())
    assert all(MANIFEST not in p.read_bytes() for p in web.root.parent.rglob("*") if p.is_file())


def test_rotate_replay_and_stale(web):
    data = project()
    send(web, BASE, data, 201, key="create")
    repo = data["repos"][0]
    prior = get(web, PATH)["repos"][0]["bot_binding_state"]
    bad = rotation()
    bad["rotations"][0]["delivery_token"] = repo["observer_token"]
    send(web, PATH+"/credentials/rotate", bad, 422, "CREDENTIAL_REUSE_FORBIDDEN")
    fresh = rotation()
    receipt = send(web, PATH+"/credentials/rotate", fresh, key="rotate")
    assert receipt == send(web, PATH+"/credentials/rotate", fresh, key="rotate")
    assert receipt["last_verify_status"] == "UNVERIFIED" and receipt["config_version"] == 2
    assert receipt["repos"][0]["bot_binding_state"]["last_rotated_at"] != prior["last_rotated_at"]
    stale = send(web, PATH, dict(name="过期", expected_config_version=1), 409,
                 "STALE_PROJECT_CONFIG_VERSION", method="PATCH")["error"]
    assert stale["retryable"] and stale["details"]["current_config_version"] == 2
    assert stale["details"]["expected_config_version"] == 1
    send(web, BASE, dict(project(), project_id=PROJECT.upper()), 409, "PROJECT_ID_ALREADY_EXISTS")
    with web.factory() as db:
        payload = db.get(m.OperationRow, ("org-1", "create")).payload_hash
        record = db.get(m.AuditRow, ("org-1", "create")).record
        assert record["payload_hash"] == payload and "delivery_token" not in record["parameters"]["repos"][0]
    assert set(load_projects(web.root)) == {PROJECT}
    assert all(p.stat().st_mode & 0o777 == (0o700 if p.is_dir() else 0o600)
               for p in web.root.parent.rglob("*"))


def test_rate_and_expiry(web):
    data = project()
    web.upstream.add(data)
    send(web, BASE, data, 201)
    for i in range(10):
        if i % 2:
            send(web, PATH+"/verify", {})
        else:
            send(web, BASE+"/_draft/remote-inspect", inspection(data))
    limited = send(web, PATH+"/remote-inspect", inspection(data, False), 429, "ADMIN_PROBE_RATE_LIMITED")
    assert limited["error"]["retryable"] and 0 < limited["error"]["details"]["retry_after_seconds"] <= 60
    with web.factory.begin() as db:
        row = db.get(m.ProjectRow, PROJECT)
        row.onboarding = dict(row.onboarding, last_verify_at=(m.utcnow()-timedelta(days=2)).isoformat())
    send(web, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 1), 422, "PROJECT_VERIFY_REQUIRED")


def test_projection_and_policy(web):
    send(web, BASE, project(), 201)
    for actor in ("manager", "audit", "ops"):
        result = get(web, BASE, actor)
        assert not result["can_manage"] and "available_members" not in result
        assert "allowed_intranet_http_origins" not in result and result["available_nodes"] == []
        assert [x["project_id"] for x in result["items"]] == ["mall-core"]
        assert get(web, PATH, actor, 403)["error"]["code"] == "ROLE_FORBIDDEN"
    for actor in ("wang", "security", PERSON):
        assert get(web, BASE, actor, 403)["error"]["code"] == "ROLE_FORBIDDEN"
    for actor in ("manager", "wang", "security", "audit", "ops"):
        assert not get(web, "/v2/me", actor)["capabilities"]["can_manage_project_onboarding"]
        for path, verb in (("", "POST"), ("/x", "PATCH"), ("/x/lifecycle", "POST"),
                           ("/x/verify", "POST"), ("/x/credentials/rotate", "POST"),
                           ("/x/remote-inspect", "POST"), ("/_draft/remote-inspect", "POST")):
            send(web, BASE+path, {}, 403, "ROLE_FORBIDDEN", actor=actor, method=verb)
    for suffix in ("", "/lifecycle", "/credentials/rotate", "/verify", "/remote-inspect"):
        send(web, BASE+"/MaLl-CORE"+suffix, {}, 403, "PROTECTED_PROJECT_IMMUTABLE",
             method="POST" if suffix else "PATCH")
    send(web, BASE, dict(project(), project_id="MALL-CORE"), 403, "PROTECTED_PROJECT_IMMUTABLE")


def test_edit_defaults_and_invalidation(web):
    data = project()
    web.upstream.add(data)
    send(web, BASE, data, 201)
    assert send(web, PATH+"/verify", {})["overall_status"] == "PASS"
    repo = {k: v for k, v in data["repos"][0].items()
            if k not in {"delivery_token", "observer_token", "repo_role", "baseline"}}
    body = dict(repos=[repo], name="更名", expected_config_version=1)
    result = send(web, PATH, body, method="PATCH")
    assert result["last_verify_status"] == "PASS"
    repo["target_branch"] = "release"
    body["expected_config_version"] = 2
    result = send(web, PATH, body, method="PATCH")
    assert result["last_verify_status"] == "UNVERIFIED" and result["last_step1_report"] is None
    assert result["repos"][0]["target_branch"] == "release"
    assert result["onboarding_status"] == "DRAFT" and result["readiness_status"] == "PENDING_VERIFY"


@pytest.mark.parametrize("alias", ["id", "path"])
def test_remote_identity_is_unique_within_origin(web, alias):
    send(web, BASE, project(), 201)
    data = project(name="ordinary", start=2)
    if alias == "id":
        data["repos"][0]["gitlab_project_id"] = 1
    else:
        data["repos"][0]["project_path"] = "LAB/Lib-1"
    send(web, BASE, data, 409, "PROJECT_ID_ALREADY_EXISTS")
    data["origin"] = "http://192.168.9.9:8888"
    assert send(web, BASE, data, 201)["config_version"] == 1


@pytest.mark.parametrize("reason", [
    "UPSTREAM_UNREACHABLE_OR_401", "R1_REVIEWED_FILE_MISMATCH", "HUMAN_NOT_PROJECT_MEMBER",
    "OBSERVER_SCOPE_TOO_WIDE", "TARGET_BRANCH_UNPROTECTED", "DELIVERY_BOT_POLICY_INVALID",
])
def test_d2_failure_is_static_and_durable(web, reason):
    data = project()
    web.upstream.add(data)
    send(web, BASE, data, 201)
    repo = data["repos"][0]
    observer, delivery = repo["observer_token"], repo["delivery_token"]
    routes = web.upstream.routes
    if reason == "UPSTREAM_UNREACHABLE_OR_401":
        web.upstream.failure = lambda req: httpx.Response(401)
    elif reason == "R1_REVIEWED_FILE_MISMATCH":
        routes[delivery, "projects/1/repository/files/pom.xml/raw"] = b"changed"
    elif reason == "HUMAN_NOT_PROJECT_MEMBER":
        routes[observer, "projects/1/members/all/7"]["state"] = "blocked"
    elif reason == "OBSERVER_SCOPE_TOO_WIDE":
        routes[observer, "personal_access_tokens/self"]["scopes"] = ["api"]
    elif reason == "TARGET_BRANCH_UNPROTECTED":
        routes[delivery, "projects/1/repository/branches/main"]["protected"] = False
    else:
        routes[delivery, "personal_access_tokens/self"]["revoked"] = True
    result = send(web, PATH+"/verify", {})
    assert result["overall_status"] == "FAIL" and not result["can_enable_simulation"]
    failed = [c for c in result["repositories"][0]["checks"] if c["status"] == "FAIL"]
    assert len(failed) == 1 and failed[0]["reason_code"] == reason and failed[0]["remediation"]
    saved = get(web, PATH)
    assert saved["last_verify_status"] == "FAIL" and saved["last_step1_report"] == result
    send(web, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 1), 422, "PROJECT_VERIFY_REQUIRED")


def test_write_only_schema():
    from pathlib import Path
    schema = json.loads(Path("contracts/openapi.json").read_text())
    for name in ("CreateRepo", "DraftConnection", "Rotation"):
        props = schema["components"]["schemas"][name]["properties"]
        for side in ("delivery", "observer"):
            field = props[side+"_token"]
            assert field["writeOnly"] and field["format"] == "password" and "example" not in field
    for path in ("/_draft", "/{project_id}"):
        route = schema["paths"][BASE+path+"/remote-inspect"]["post"]
        assert route["parameters"][-1]["name"] == "Idempotency-Key"
        assert route["security"] and "429" in route["responses"]

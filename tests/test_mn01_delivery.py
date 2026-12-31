"""Exercise the real application transaction boundaries without any remote transport."""

from datetime import timedelta
import json
import os
from pathlib import Path
import secrets
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from orchestrail_v2.api import auth, engine, lab
from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra.gitlab import LiveGitLab
from orchestrail_v2.persistence import models as m
from test_wave1 import binding

ACCESS = Path(__file__).resolve().parents[1] / "deploy/mn01/access"
OWNER = "developer196"
PROJECT = "mall-core"
DENIED = "REAL_DELIVERY_NOT_ENABLED"


class Synthetic(LiveGitLab):
    """GitLab facts and receipts live only in memory. No push or HTTP client."""

    def __init__(self):
        self.base = "https://git.invalid"
        self.projects = {k: {"path": PROJECT + "/" + k} for k in lab.FILES}
        self.users = {OWNER: 42}
        self.protection = [self.base, self.projects, self.users]
        self.service = self
        self.heads = {}
        self.mrs = {}
        self.effects = []
        self.verified = []
        self.fault = None
        self.marker = secrets.token_hex()

    def verify(self, key, user):
        assert key in self.projects and user == OWNER
        self.verified.append((key, user))
        if self.fault == "exception":
            raise RuntimeError(self.marker)
        if self.fault == "after_push" and self.effects:
            return False
        return self.fault != "reject" and self.users.get(user) == 42

    def readable(self, key, user):
        return user in self.users

    def prepare(self, run, key, user):
        self.credentials(key, user)
        path = lab.prepare(run, key)
        self.heads[key, "main"] = lab.git(path, "rev-parse", "main")
        return path

    def head(self, run, key, branch):
        return self.heads.get((key, branch))

    def inspect_previous_mr(self, path, branch, *, repo_key):
        return self.mrs.get((repo_key, branch), [])

    def perform(self, req, kind, previous):
        assert previous is None and req.target_branch == "main"
        assert req.source_branch.startswith("orchestrail/")
        assert (req.repo_key, OWNER) in self.verified
        self.verified.clear()
        self.effects.append((req.repo_key, kind))
        branch = (req.repo_key, req.source_branch)
        if kind == "PUSH":
            self.heads[branch] = req.tested_commit_sha
        else:
            assert kind == "MR" and self.heads[branch] == req.tested_commit_sha
            self.mrs[branch] = [
                dict(iid=27, sha=req.tested_commit_sha, state="opened", target_branch="main")
            ]
        return SimpleNamespace(
            remote_head_sha=req.tested_commit_sha, mr_ref="!27", real_remote_writes=1
        )


def session(factory, user):
    token = secrets.token_urlsafe()
    with factory.begin() as db:
        db.add(
            m.SessionRow(
                token_hash=auth.digest(token),
                sandbox=False,
                user_id=user,
                expires_at=m.utcnow() + timedelta(hours=1),
            )
        )
    return auth.COOKIE + "=" + token


@pytest.fixture
def wired(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS))
    import service
    import direct197

    for name in list(os.environ):
        if name.startswith(("ORCHESTRAIL_", "CLEAN_", "QUARANTINE_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("ORCHESTRAIL_EXECUTION", "true")
    monkeypatch.setenv("ORCHESTRAIL_LAB", str(tmp_path / "lab"))
    monkeypatch.setenv("ORCHESTRAIL_OIDC_STATE_SECRET", secrets.token_hex())
    monkeypatch.setattr(engine, "NODE", service.NODE)
    monkeypatch.setattr(service, "ROOT", tmp_path)
    monkeypatch.setattr(direct197, "APP", tmp_path)
    monkeypatch.setattr(direct197, "FLAG", tmp_path / "disabled")
    monkeypatch.setattr(lab, "probe", lambda url: (True, b"paid", b"clean"))
    monkeypatch.setenv("ORCHESTRAIL_PUBLIC_ORIGIN", service.ORIGIN)
    app = create_app("sqlite:///" + str(tmp_path / "test.db"), env="production", oidc=object())
    git = app.state.pilot = Synthetic()
    factory = app.state.session_factory
    factory.configure(info={"pilot": git, "stage_gitlab": True})
    worker = sessionmaker(
        app.state.engine, expire_on_commit=False, info={"pilot": None, "stage_gitlab": True}
    )
    with factory.begin() as db:
        service.project(db, OWNER, "synthetic", "https://issuer.invalid")
    headers = {"origin": service.ORIGIN, "Sec-Fetch-Site": "same-origin", "cookie": session(factory, OWNER)}
    with TestClient(
        service.protect(app, service.ORIGIN), base_url=service.ORIGIN, headers=headers
    ) as c:
        yield SimpleNamespace(c=c, factory=factory, worker=worker, git=git, origin=service.ORIGIN)


def switch(wired, value):
    with wired.factory.begin() as db:
        p = db.get(m.ProjectRow, PROJECT)
        p.admission = dict(p.admission, real_delivery_allowed=value)


def post(w, path, body, status=200, key=None):
    res = w.c.post("/v2/" + path, json=body, headers={"Idempotency-Key": key or uuid4().hex})
    assert res.status_code == status, res.text
    assert w.git.marker not in res.text
    return res.json()


def draft(w):
    w.path = (
        "tasks/"
        + post(w, "tasks", dict(title="另一个双仓任务", goal="检查状态", project_id=PROJECT), 201)[
            "task_id"
        ]
    )


def submit(w, mode="REAL", status=202):
    body = dict(
        mode="SUBMIT_INITIAL",
        expected_state_version=1,
        goal="检查两个列表状态",
        acceptance_criteria=[dict(id="case-2", title="第二个条件", expected="paid")],
    )
    if mode is not None:
        body["delivery_mode"] = mode
    return post(w, w.path + "/revisions", body, status)


def view(w):
    return w.c.get("/v2/" + w.path).json()


def step(w, suffix, status=200, **kw):
    return post(
        w,
        w.path + "/" + suffix,
        dict(expected_state_version=view(w)["task"]["state_version"], **kw),
        status,
    )


def ready(w, mode):
    draft(w)
    result = submit(w, mode)
    w.run = result["run_id"]
    engine.tick(w.worker)
    post(w, *binding(view(w)), 202)
    for _ in range(2):
        engine.tick(w.worker)
    assert view(w)["task"]["stage_label"] == "WRITE_GRANT_MISSING"
    step(w, "repo-write-grants", repo_keys=list(lab.FILES), reason="本人逐仓授权")
    for _ in range(3):
        engine.tick(w.worker)
    assert view(w)["task"]["stage_label"] == "PREFLIGHT"
    plan = step(w, "delivery-preflight")
    assert plan["ready"] and plan["delivery_mode"] == (mode or "SIMULATION")
    return {key: plan[key] for key in ("preflight_id", "decision_id", "binding_hash")}


def approve(w):
    switch(w, True)
    data = ready(w, "REAL")
    obj = dict(
        expected_todo_version=1,
        expected_state_version=view(w)["task"]["state_version"],
        action="CONFIRM_REAL_DELIVERY",
        payload={k: v for k, v in data.items() if k != "decision_id"},
    )
    post(w, "decisions/" + data["decision_id"] + "/resolve", obj, 202)
    assert not w.git.effects
    w.git.verified.clear()
    return data


@pytest.mark.parametrize("value", [False, 0, 1, "true", "false", None, {}, [True]])
def test_strict_project_admission(wired, value):
    w = wired
    switch(w, value)
    info = w.c.get("/v2/projects/mall-core/readiness").json()
    assert info["default_delivery_mode"] == "SIMULATION" and info["real_delivery_allowed"] is False
    assert info["execution_nodes"] == [] and info["allowed_browser_runners"] == [
        "playwright_chromium"
    ]
    assert w.c.get("/v2/me").json()["capabilities"]["real_delivery_pilot_projects"] == []
    draft(w)
    assert submit(w, status=422)["error"]["code"] == DENIED
    assert view(w)["current_revision"]["delivery_mode"] == "SIMULATION"
    err = step(
        w,
        "deliveries/execute",
        422,
        decision_id="missing",
        preflight_id="missing",
        binding_hash="missing",
    )
    assert err["error"]["code"] == DENIED
    assert not w.git.verified and not w.git.effects


@pytest.mark.parametrize("fault", ["exception", "reject", "unmapped", "unavailable"])
def test_fail_closed_before_plan(wired, fault):
    w = wired
    switch(w, True)
    draft(w)
    w.git.fault = fault
    if fault == "unmapped":
        w.git.users.clear()
    if fault == "unavailable":
        w.c.app.state.pilot = None
    assert submit(w, status=422)["error"]["code"] == DENIED
    assert view(w)["task"]["stage_label"] == "DRAFT"
    events = w.c.get("/v2/" + w.path + "/events?follow=false")
    assert events.status_code == 200 and w.git.marker not in events.text
    with w.factory() as db:
        assert not db.scalar(select(m.OutboxRow))
        assert w.git.marker not in str(
            [row.response_json for row in db.scalars(select(m.OperationRow))]
        )


def test_dry_run_default_never_uses_live_adapter(wired):
    w = wired
    switch(w, True)
    w.git.fault = "exception"
    data = ready(w, None)
    result = step(w, "deliveries/simulate", **data)
    assert result["mode"] == "SIMULATION" and result["real_remote_writes"] == 0
    assert not result["can_enter_acceptance"] and not result["counts_as_success"]
    assert not w.git.verified and not w.git.effects and not w.git.heads
    with w.factory() as db:
        d = db.get(m.DeliveryRow, result["delivery_id"])
        assert d.mode == "SIMULATION" and d.real_remote_writes == 0 and not d.can_enter_acceptance


@pytest.mark.parametrize("fault", ["disabled", "expired", "target", "revoked", "after_push", "ok"])
def test_per_effect_d2_and_approval_guards(wired, fault):
    w = wired
    data = approve(w)
    if fault == "disabled":
        switch(w, False)
    if fault == "expired":
        with w.factory.begin() as db:
            db.get(m.DecisionRow, data["decision_id"]).expires_at = m.utcnow() - timedelta(
                seconds=10
            )
    if fault == "target":
        w.git.heads["order-api", "main"] = "d" * 40
    if fault == "revoked":
        with w.factory.begin() as db:
            for grant in db.scalars(select(m.RepoWriteGrantRow)):
                grant.revoked_at = m.utcnow()
    if fault == "after_push":
        w.git.fault = fault
    if fault == "ok":
        result = step(w, "deliveries/execute", **data)
        assert result["mode"] == "REAL" and result["can_enter_acceptance"]
        assert w.git.effects == [(k, kind) for k in lab.FILES for kind in ("PUSH", "MR")]
        assert result["real_remote_writes"] == 4
        return
    status, code = {
        "expired": (409, "APPROVAL_EXPIRED_24H"),
        "target": (409, "TARGET_BRANCH_ADVANCED"),
        "revoked": (422, "WRITE_GRANT_MISSING"),
    }.get(fault, (422, DENIED))
    assert step(w, "deliveries/execute", status, **data)["error"]["code"] == code
    assert w.git.effects == ([("order-api", "PUSH")] if fault == "after_push" else [])


def test_revoked_policy_blocks_preflight_and_new_revisions(wired):
    w = wired
    switch(w, True)
    ready(w, "REAL")
    switch(w, False)
    assert step(w, "delivery-preflight", 422)["error"]["code"] == DENIED
    with w.factory() as db:
        assert not db.scalar(select(m.DeliveryRow))


def test_boundary_headers_and_real_sessions(wired):
    w = wired
    assert w.c.get("/v2/quarantine").json()["error"]["code"] == "ROLE_FORBIDDEN"
    assert w.c.get("/v2/admin/infra-readiness").json()["error"]["code"] == "ROLE_FORBIDDEN"
    assert w.c.get("/v2/quarantine", headers={"cookie": ""}).status_code == 401
    for headers in (
        {"host": "untrusted.invalid"},
        {"origin": "https://untrusted.invalid"},
        {"x-actor-id": ""},
        {"x-actor-id": "security196"},
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
    ):
        assert w.c.get("/v2/health", headers=headers).status_code == 403
    assert w.c.get("http://" + w.origin.split("//")[1] + "/v2/health").status_code == 403
    assert w.c.post("/v2/tasks", headers={"origin": ""}, json={}).status_code == 403
    assert w.c.post("/v2/auth/login", json={}).status_code == 403
    marker = secrets.token_hex()
    with patch_env(marker):
        err = post(w, "tasks", dict(title=marker, goal="x", project_id=PROJECT), 422)
        assert marker not in json.dumps(err)
    with w.factory() as db:
        assert not db.scalar(select(m.TaskRow))
        assert marker not in str([row.record for row in db.scalars(select(m.AuditRow))])


def patch_env(marker):
    from unittest.mock import patch

    return patch.dict(os.environ, {"ORCHESTRAIL_GITLAB_TOKEN_ORDER_API": marker})

"""Run the real API, planner, handover, command runner, review, delivery and acceptance."""

import secrets
from contextlib import contextmanager
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from orchestrail_v2.api import engine, lab
from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra import preflight
from orchestrail_v2.persistence import models as m
from orchestrail_v2.runner import preview
from orchestrail_v2.workspace import registry
from test_generic_gitlab_server import PROJECT, OWNER, REPO, ISSUER, TARGETS, server as loopback
from test_generic_repo_workspace import seed
from test_wave1 import binding


server = loopback


class Provider:
    async def authorize_access_token(self, request):
        return dict(
            id_token=secrets.token_urlsafe(), userinfo=dict(iss=ISSUER, sub="fixture-claim")
        )


class Flow:
    def __init__(self, client, server):
        self.client = client
        self.server = server
        self.factory = client.app.state.session_factory
        self.keys = [k for k in server.keys if k != "schema"]

    def setting(self, **kwargs):
        with self.factory.begin() as db:
            p = db.get(m.ProjectRow, PROJECT)
            p.admission = dict(p.admission, **kwargs)

    def post(self, path, body, status=200, key=None):
        response = self.client.post(
            path, json=body, headers={"Idempotency-Key": key or uuid4().hex}
        )
        assert response.status_code == status, response.json().get("error", {}).get("code")
        return response.json()

    def get(self, path="", status=200):
        res = self.client.get(self.path + path)
        assert res.status_code == status
        return res.json()

    def version(self):
        return self.get()["task"]["state_version"]

    def step(self, suffix, status=200, **kwargs):
        return self.post(
            self.path + "/" + suffix, dict(expected_state_version=self.version(), **kwargs), status
        )

    def decision(self, key, action, status=202, **kwargs):
        return self.post(
            "decisions/" + key + "/resolve",
            dict(
                expected_todo_version=1,
                expected_state_version=self.version(),
                action=action,
                **kwargs,
            ),
            status,
        )

    def submit(self, real, status=202):
        self.path = (
            "tasks/"
            + self.post(
                "tasks", dict(project_id=PROJECT, title="Synthetic", goal="Review the change"), 201
            )["task_id"]
        )
        body = dict(
            mode="SUBMIT_INITIAL",
            expected_state_version=1,
            goal="Review the change",
            acceptance_criteria=[dict(id="A1", title="Check", expected="Verified")],
        )
        if real:
            body["delivery_mode"] = "REAL"
        return self.post(self.path + "/revisions", body, status)

    def tick(self, n=1):
        for _ in range(n):
            engine.tick(self.factory)

    def start(self, real):
        if real:
            self.setting(real_delivery_allowed=True)
        self.run = self.submit(real)["run_id"]
        self.tick()
        assert self.server.authenticated == set(self.server.keys)
        self.post(*binding(self.get()), 202)
        self.tick(2)
        assert self.get("/execution")["phase"] == "WRITE_GRANT_MISSING"
        if "schema" in self.server.keys:
            self.step("repo-write-grants", 422, reason="integration", repo_keys=["schema"])
        for key in self.keys:
            self.step("repo-write-grants", reason="owner", repo_keys=[key])
        self.tick()
        assert self.get("/execution")["phase"] == "TEST"
        self.modify()

    def modify(self, again=False):
        self.step("handover/request", 202, repo_keys=self.keys, reason="owner edit")
        self.tick()
        assert self.get("/execution")["phase"] == "OWNER_HANDOVER"
        for key in self.keys:
            path = lab.tree(self.run, key)
            (path / "a.txt").write_text("updated twice" if again else "updated")
            if not again:
                (path / "after.txt").write_text((path / "before.txt").read_text())
                (path / "before.txt").unlink()
        self.step("handover/return", change_summary="Reviewed local changes")
        for _ in range(12):
            self.tick()
            if self.get("/execution")["phase"] == "PREFLIGHT":
                break
        assert self.get("/execution")["phase"] == "PREFLIGHT"
        report = self.get("/test-reports")["rounds"][-1]
        assert report["outcome_category"] == "PASS"
        assert set(report["tested_commits_map"]) == set(self.keys)
        self.log = report["command_steps"][0]["log_artifact_id"]
        assert self.get("/command-logs/" + self.log)["content"].strip() == "check passed"
        self.tested = report["tested_commits_map"]
        assert not self.server.cookies
        self.plan = self.step("delivery-preflight")
        assert self.plan["ready"]
        assert {r["repo_key"]: r["target_branch"] for r in self.plan["repositories"]} == {
            k: self.server.targets[k] for k in self.keys
        }
        self.fields = {k: self.plan[k] for k in ("binding_hash", "preflight_id", "decision_id")}

    def approve(self):
        outcome = self.decision(
            self.fields["decision_id"],
            "CONFIRM_REAL_DELIVERY",
            payload={k: v for k, v in self.fields.items() if k != "decision_id"},
        )
        self.delivery = outcome["delivery_id"]

    def execute(self, status=200, **kwargs):
        return self.step("deliveries/execute", status, **self.fields, **kwargs)

    def pilots(self):
        return self.client.get("me").json()["capabilities"]["real_delivery_pilot_projects"]


@contextmanager
def flow(server, monkeypatch, count=1, *, enabled=True, managed=False, pg=None):
    import service

    server.setup(count, enabled=enabled, managed=managed)
    for k, v in service.business_project_settings(server.root).items():
        monkeypatch.setenv(k, v)
    url = "sqlite:///" + str(server.root / "control.db")
    if pg:
        url = pg[1]["ORCHESTRAIL_DATABASE_URL"]
    monkeypatch.setenv("ORCHESTRAIL_PUBLIC_ORIGIN", "https://testserver")
    app = create_app(url, env="production", oidc=Provider())
    with app.state.session_factory.begin() as db:
        db.add(
            m.UserRow(
                id=OWNER,
                org_id="org-1",
                name="Fixture",
                dept="Test",
                email="fixture@example.invalid",
                oidc_issuer=ISSUER,
                oidc_subject="fixture-claim",
            )
        )
        db.flush()
        service.load_business_projects(db, server.root)
    try:
        with TestClient(app, base_url="https://testserver/v2/", headers={
            "Origin": "https://testserver", "Sec-Fetch-Site": "same-origin",
        }) as client:
            assert client.get("auth/oidc/callback").is_success
            yield Flow(client, server)
    finally:
        for key in tuple(preview.SERVICES):
            preview.release(key)
        app.state.pilot.close()
        app.state.engine.dispose()


@pytest.mark.parametrize("count", [1, 3])
def test_real_checkout_default_simulation(server, monkeypatch, count):
    with flow(server, monkeypatch, count, enabled=None) as w:
        item = w.client.get("projects").json()["items"][0]
        assert item["repo_count"] == count and item["default_delivery_mode"] == "SIMULATION"
        assert not item["real_delivery_allowed"] and w.pilots() == []
        assert w.submit(True, 422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        assert not server.calls
        w.start(False)
        assert {
            p.name for p in (lab.root() / "runs" / w.run).iterdir() if (p / ".git").is_file()
        } == set(server.keys)
        assert w.plan["delivery_mode"] == "SIMULATION"
        assert w.execute(422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        receipt = w.step("deliveries/simulate", **w.fields)
        assert receipt["real_remote_writes"] == 0 and not receipt["counts_as_success"]
        assert not receipt["can_enter_acceptance"] and not server.writes
        assert w.get("/acceptance-workspace", 422)["error"]["code"] == "ACCEPTANCE_MR_NOT_VERIFIED"
        assert server.authenticated == set(server.keys)
        with w.factory() as db:
            rows = db.scalars(
                select(m.DeliveryRepoRow).filter_by(delivery_id=receipt["delivery_id"])
            )
            assert {a.repo_key: a.target_branch for a in rows} == {k: TARGETS[k] for k in w.keys}


@pytest.mark.parametrize("count", [1, 3])
def test_approved_headless_delivery_and_acceptance(server, monkeypatch, count, request):
    pg = request.getfixturevalue("cluster") if count == 3 else None
    with flow(server, monkeypatch, count, pg=pg) as w:
        probe = preflight.check("gitlab")
        assert probe.status == "READY" and "受控内网 HTTP" in probe.summary
        assert w.pilots() == []
        w.start(True)
        assert w.pilots() == [PROJECT]
        assert not server.writes
        w.approve()
        key = uuid4().hex
        body = dict(expected_state_version=w.version(), **w.fields)
        receipt = w.post(w.path + "/deliveries/execute", body, key=key)
        assert receipt == w.post(w.path + "/deliveries/execute", body, key=key)
        assert receipt["can_enter_acceptance"] and receipt["real_remote_writes"] == 2 * len(w.keys)
        assert server.writes == [(k, action) for k in w.keys for action in ("PUSH", "POST")]
        work = w.get("/acceptance-workspace")
        assert work["can_submit_acceptance"] and work["preview_mode"] == registry.HEADLESS
        assert work["access_checks"]["missing_access_items"] == []
        view = work["preview_service"]
        assert view["status"] == "NOT_APPLICABLE" and not view["preview_path"]
        assert view["remaining_seconds"] == 0 and not view["can_restart"]
        assert w.client.get("/preview/" + view["lease_id"] + "/").status_code == 404
        w.step("acceptance-service/restart", 409, previous_lease_id=view["lease_id"])
        assert len(work["repositories"]) == len(w.keys)
        for row in work["repositories"]:
            k = row["repo_key"]
            assert row["target_branch"] == TARGETS[k]
            assert row["mr_url"].startswith(server.origin + "/crb/" + k + "/")
            assert row["tested_commit"] == w.tested[k] == server.mrs[k][0]["sha"]
            assert server.head(k, TARGETS[k]) == server.initial[k]
            diff = seed(
                server.paths[k],
                "diff",
                "--no-renames",
                "--name-status",
                server.initial[k],
                w.tested[k],
            )
            assert set(diff.splitlines()) == {"M\ta.txt", "A\tafter.txt", "D\tbefore.txt"}
        if count == 3:
            assert len(TARGETS["web"]) == 82
            assert not server.mrs["schema"]
            assert server.head("schema", "snapshot") == server.initial["schema"]
        assert not server.cookies and server.authenticated == set(server.keys)
        w.setting(report=False)
        assert not w.get("/acceptance-workspace")["can_submit_acceptance"]
        w.decision(work["acceptance_decision_id"], "ACCEPT_PASS", 403)
        w.setting(report=True)
        w.decision(work["acceptance_decision_id"], "ACCEPT_PASS")
        assert w.get("/retention")["closure_state"] == "COMPLETED"


def test_reject_and_update_open_mr(server, monkeypatch):
    with flow(server, monkeypatch) as w:
        w.start(True)
        w.approve()
        w.execute()
        work = w.get("/acceptance-workspace")
        w.decision(
            work["acceptance_decision_id"],
            "REJECT_RETURN",
            payload=dict(
                failed_ac_ids=["A1"],
                repro_steps="Check",
                expected_behavior="ok",
                actual_behavior="retry",
                updated_testcases=[
                    dict(id="A1", ac_id="A1", title="Again", steps=["Check"], expected_result="ok")
                ],
            ),
        )
        w.modify(again=True)
        assert w.plan["repositories"][0]["action_kind"] == "UPDATE_MR"
        w.approve()
        assert w.execute()["can_enter_acceptance"]
        assert server.writes == [(REPO, kind) for kind in ("PUSH", "POST", "PUSH", "PUT")]
        assert len(server.mrs[REPO]) == 1
        w.decision(w.get("/acceptance-workspace")["acceptance_decision_id"], "ACCEPT_PASS")


def test_reconcile_lost_response_no_repost(server, monkeypatch):
    with flow(server, monkeypatch) as w:
        w.start(True)
        w.approve()
        server.lose_reply = True
        assert w.execute(422)["error"]["code"] == "DELIVERY_RESULT_UNKNOWN"
        result = w.step("deliveries/" + w.delivery + "/repos/" + REPO + "/reconcile")
        assert result["reconcile_outcome"] == "MR_VERIFIED" and result["can_enter_acceptance"]
        assert server.writes == [(REPO, "PUSH"), (REPO, "POST")]


def test_no_mr_when_observer_revoked_after_push(server, monkeypatch):
    with flow(server, monkeypatch) as w:
        w.start(True)
        w.approve()
        server.revoke_after_push = True
        assert w.execute(422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        assert server.writes == [(REPO, "PUSH")]


def test_preflight_and_approval_recheck(server, monkeypatch):
    with flow(server, monkeypatch) as w:
        w.start(True)
        w.approve()
        w.setting(real_delivery_allowed=False)
        assert w.pilots() == []
        assert w.execute(422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        w.setting(real_delivery_allowed=True)
        with w.factory.begin() as db:
            a = db.get(m.ArtifactRow, w.log)
            original = a.tested_commits_hash
            a.tested_commits_hash = "wrong"
        assert w.execute(422)["error"]["code"] == "QUARANTINE_EVIDENCE_BLOCKED"
        with w.factory.begin() as db:
            a = db.get(m.ArtifactRow, w.log)
            a.tested_commits_hash = original
            a.user_access_until = m.utcnow() - timedelta(days=1)
        assert w.execute(422)["error"]["code"] == "QUARANTINE_EVIDENCE_BLOCKED"
        assert not server.writes


def test_control_plane_stages_and_temporal_grant_checks_frozen_checkout(server, monkeypatch):
    import json
    from sqlalchemy.orm import sessionmaker
    from orchestrail_v2.node import temporal
    from test_execution_node_contract import REG, BASE, NODE, signed
    from test_generic_gitlab_server import private

    monkeypatch.setenv("ORCHESTRAIL_DISPATCH_MODE", "TEMPORAL")
    path = server.root / "trust"
    private(
        path, json.dumps({NODE: dict(key=secrets.token_hex(32), endpoint=BASE, org_id="org-1")})
    )
    monkeypatch.setenv("ORCHESTRAIL_NODE_TRUST_FILE", str(path))

    class Receiver:
        temporal = True

        def accept(self, key, kind, payload):
            assert set(payload) == {"node_id", "run_id", "namespace"}
            if kind == "PLAN":
                assert server.authenticated == set(server.keys)
                assert lab.snapshot(w.run, server.keys) == server.initial
            return dict(command_key=key, workflow_exec_id="synthetic-workflow")

    def advance():
        item = temporal.checkpoint(node, w.run)
        assert item and not item.get("done")
        temporal.apply(node, item)

    with flow(server, monkeypatch, 3) as w:
        client = w.client
        with TestClient(client.app, base_url="https://testserver/v2/") as registration:
            result = signed(
                registration,
                "register",
                dict(
                    REG,
                    supported_projects=[PROJECT],
                    capabilities=[*server.keys, *REG["capabilities"][2:]],
                ),
            )
            assert result.status_code == 200
        w.setting(real_delivery_allowed=True)
        w.run = w.submit(True)["run_id"]
        node = sessionmaker(
            bind=client.app.state.engine, info={"pilot": None, "stage_gitlab": True}
        )
        receiver = Receiver()
        assert not server.authenticated
        temporal.relay_once(w.factory, receiver)
        fetches = server.calls.count(("POST", "Git"))
        assert fetches and server.authenticated == set(server.keys)
        advance()
        w.post(*binding(w.get()), 202)
        temporal.relay_once(w.factory, receiver)
        advance()
        advance()
        assert w.get("/execution")["phase"] == "WRITE_GRANT_MISSING"
        file = lab.tree(w.run, "schema") / "a.txt"
        original = file.read_bytes()
        file.write_bytes(b"drift")
        outcome = w.step("repo-write-grants", 422, repo_keys=w.keys, reason="drift")
        assert outcome["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        file.write_bytes(original)
        w.step("repo-write-grants", repo_keys=w.keys, reason="owner")
        with node() as db:
            d = db.get(m.Execution, w.run).data
            assert db.info["pilot"] is None
            assert d["gitlab_heads"] == {k: server.initial[k] for k in w.keys}
            assert d["target_branches"][REPO] == TARGETS[REPO]
        assert fetches == server.calls.count(("POST", "Git"))
        assert not server.writes


def test_all_repo_permission_and_http_failure_before_real_submit(server, monkeypatch):
    with flow(server, monkeypatch, 3) as w:
        w.setting(real_delivery_allowed=True)
        server.redirect = 307
        error = w.submit(True, 422)["error"]
        assert error["code"] == "GITLAB_HTTP_POLICY_VIOLATION"
        assert len(server.calls) == 1
        server.redirect = None
        server.routes["schema"][True, "user"]["is_admin"] = True
        assert w.submit(True, 422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        server.routes["schema"][True, "user"]["is_admin"] = False
        server.routes["web"][True, "projects/2/protected_branches?per_page=100"][0][
            "allow_force_push"
        ] = True
        assert w.submit(True, 422)["error"]["code"] == "REPO_TARGET_BRANCH_INVALID"
        assert not server.writes and not server.authenticated


def test_private_write_authority_not_implied_by_project_flag(server, monkeypatch):
    with flow(server, monkeypatch, enabled=False) as w:
        w.setting(real_delivery_allowed=True)
        assert not w.pilots()
        assert w.submit(True, 422)["error"]["code"] == "REAL_DELIVERY_NOT_ENABLED"
        assert not server.calls


def test_managed_preview_still_requires_access(server, monkeypatch):
    with flow(server, monkeypatch, managed=True) as w:
        w.start(True)
        report = w.get("/test-reports")["rounds"][-1]
        assert all(a["sanitized_screenshots"] for a in report["ac_results"])
        w.approve()
        w.setting(preview=False)
        assert w.execute(403)["error"]["code"] == "ACCEPTANCE_ACCESS_MISSING"
        assert not server.writes
        w.setting(preview=True)
        assert w.execute()["can_enter_acceptance"]
        work = w.get("/acceptance-workspace")
        assert work["preview_mode"] == registry.MANAGED
        assert work["preview_service"]["preview_path"] and work["can_submit_acceptance"]
        w.decision(work["acceptance_decision_id"], "ACCEPT_PASS")


def test_plan_rejects_redirect_before_checkout_or_dispatch(server, monkeypatch):
    with flow(server, monkeypatch, enabled=False) as w:
        w.run = w.submit(False)["run_id"]
        server.redirect = 301
        w.tick(2)
        assert server.calls == [("GET", "REST")]
        assert not server.writes and not server.authenticated
        assert not (lab.root() / "runs" / w.run / REPO).exists()
        error = w.get("/execution?raise_on_block=true", 422)["error"]
        assert error["code"] == "GITLAB_HTTP_POLICY_VIOLATION" and not error["retryable"]
        with w.factory() as db:
            cmd = db.scalar(select(m.OutboxRow).filter_by(run_id=w.run, command_type="PLAN"))
            assert cmd.dispatch_status == "PENDING" and cmd.ack_receipt_json is None


def test_approval_cannot_outlive_target_and_ledger_bindings(server, monkeypatch):
    with flow(server, monkeypatch) as w:
        w.start(True)
        w.approve()
        with w.factory.begin() as db:
            a = db.scalar(select(m.DeliveryRepoRow).filter_by(delivery_id=w.delivery))
            a.target_branch = "wrong"
        assert w.execute(409)["error"]["code"] == "APPROVAL_BINDING_INVALIDATED"
        with w.factory.begin() as db:
            a = db.scalar(select(m.DeliveryRepoRow).filter_by(delivery_id=w.delivery))
            a.target_branch = TARGETS[REPO]
        bare = server.paths[REPO]
        head = server.initial[REPO]
        next_head = seed(
            bare, "commit-tree", head + "^{tree}", "-p", head, "-m", "Synthetic advance"
        )
        seed(bare, "update-ref", "refs/heads/" + TARGETS[REPO], next_head)
        assert w.execute(409)["error"]["code"] == "TARGET_BRANCH_ADVANCED"
        assert not server.writes and not server.mrs[REPO]


def test_headless_acceptance_rechecks_clean_current_evidence(server, monkeypatch):
    with flow(server, monkeypatch) as w:
        w.start(True)
        w.approve()
        assert w.execute()["can_enter_acceptance"]
        work = w.get("/acceptance-workspace")
        assert work["can_submit_acceptance"]
        with w.factory.begin() as db:
            db.get(m.ArtifactRow, w.log).tested_commits_hash = "stale"
        work = w.get("/acceptance-workspace")
        assert (
            not work["can_submit_acceptance"]
            and "report" in work["access_checks"]["missing_access_items"]
        )
        outcome = w.decision(work["acceptance_decision_id"], "ACCEPT_PASS", 422)
        assert outcome["error"]["code"] == "QUARANTINE_EVIDENCE_BLOCKED"
        assert server.writes == [(REPO, "PUSH"), (REPO, "POST")]

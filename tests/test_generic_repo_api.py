"""Exercise the existing Outbox, owner confirmations, AI proposal gate and TEST activity."""

from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from orchestrail_v2.ai.drivers.offline import DeterministicExecutor
from orchestrail_v2.api import engine, lab
from orchestrail_v2.persistence import models as m
from orchestrail_v2.runner import preview
from orchestrail_v2.workspace import registry
from test_execution_node_contract import REG, BEAT, signed, registered as node_fixture
from test_generic_repo_workspace import project, origin as http_fixture, step
from test_wave1 import SUBMIT, binding, create, detail, send
from test_wave2 import api as wave, isolated as offline

api = wave
origin = http_fixture
isolated = offline
registered = node_fixture
OWNER = {"X-Actor-Id": "wang"}


@pytest.fixture(autouse=True)
def setup(isolated):
    yield
    for key in list(preview.SERVICES):
        preview.release(key)


def install(api, p):
    factory = api.app.state.session_factory
    with factory.begin() as db:
        db.add(p)
        db.flush()
        for user, role in (
            ("wang", "DEVELOPER"),
            ("audit", "AUDITOR"),
            ("security", "INDEPENDENT_SECURITY"),
        ):
            db.add(m.ProjectRoleRow(user_id=user, role=role, project_id=p.id))
    return factory


def start(api, p):
    factory = install(api, p)
    path = create(api, project_id=p.id, target_repo_keys=["engine"])
    revision = detail(api, path)["current_revision"]
    assert revision["target_repo_keys"] == ["engine"]
    receipt = send(api, path + "/revisions", SUBMIT, status=202)
    assert receipt["target_repo_keys"] == ["engine"]
    engine.tick(factory)
    doc = detail(api, path)
    assert doc["plan_versions"][-1]["confirmed_repos"] == sorted(
        k for k, r in p.repositories.items() if r.modifiable
    )
    send(api, *binding(doc), status=202)
    engine.tick(factory)
    engine.tick(factory)
    assert detail(api, path + "/execution")["phase"] == "WRITE_GRANT_MISSING"
    return path, receipt["run_id"], factory


def grant(api, path, keys, status=200):
    return send(
        api,
        path + "/repo-write-grants",
        dict(
            expected_state_version=detail(api, path + "/execution")["state_version"],
            repo_keys=keys,
            reason="fixture",
        ),
        status=status,
    )


def finish_checks(factory, run):
    for _ in range(10):
        engine.tick(factory)
        with factory() as db:
            x = db.get(m.Execution, run)
            if x.data["reports"] and x.phase not in ("TEST", "REVIEW", "FIX"):
                return x.phase
    raise AssertionError("checks failed to settle")


def test_project_contract(api, origin):
    p = project(origin, count=3)
    factory = install(api, p)
    with factory.begin() as db:
        other = project(origin)
        other.id, other.org_id = "another", "org-2"
        db.add(other)
        db.flush()
        db.add(m.ProjectRoleRow(user_id="wang", role="DEVELOPER", project_id=other.id))
    assert api.get("projects").status_code == 401
    res = api.get("projects", headers=OWNER)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    doc = res.json()
    assert doc["actor"]["id"] == "wang"
    assert doc["default_project_id"] in {"mall-core", "sample"}
    assert {q["project_id"] for q in doc["items"]} == {"mall-core", "sample"}
    row = next(q for q in doc["items"] if q["project_id"] == "sample")
    assert row["repo_topology"] == "MULTI_REPO" and row["repo_count"] == 3
    assert row["default_delivery_mode"] == "SIMULATION" and not row["real_delivery_allowed"]
    hidden = api.get("projects", headers={"X-Actor-Id": "li"}).json()
    assert "sample" not in {q["project_id"] for q in hidden["items"]}
    insight = detail(api, "projects/sample/readiness")
    assert [r["target_branch"] for r in insight["repositories"]] == [
        "stable/v3",
        "release",
        "snapshot",
    ]
    assert insight["repositories"][-1]["repo_role"] == "INTEGRATION_ONLY"
    assert insight["repositories"][0]["remote_origin_redacted"] == origin
    assert insight["preview_mode"] == registry.HEADLESS
    assert insight["command_profile_summary"]["config_source"] == "CONTROL_PLANE_ALLOWLIST"
    assert len(insight["command_profile_summary"]["steps"]) == 4
    assert "reviewed_files" not in str(insight)
    assert detail(api, "health")["workspace_scope_summary"]
    path = create(api, project_id="sample")
    for keys in ([], ["schema"], ["unknown"], ["engine", "engine"]):
        body = dict(expected_state_version=1, target_repo_keys=keys)
        send(api, path, body, method="PATCH", status=422)
        send(api, path + "/revisions", dict(SUBMIT, target_repo_keys=keys), status=422)
    updated = send(
        api, path, dict(expected_state_version=1, target_repo_keys=["portal"]), method="PATCH"
    )
    assert updated["target_repo_keys"] == ["portal"]
    assert detail(api, path)["current_revision"]["target_repo_keys"] == ["portal"]
    assert (
        send(
            api,
            path + "/revisions",
            dict(SUBMIT, expected_state_version=2, delivery_mode="REAL"),
            status=422,
        )["error"]["code"]
        == "REAL_DELIVERY_NOT_ENABLED"
    )


def test_no_profile(api, origin):
    p = project(origin)
    del p.admission["command_profile"]
    install(api, p)
    path = create(api, project_id=p.id)
    denied = send(api, path + "/revisions", SUBMIT, status=422)
    assert denied["error"]["code"] == "COMMAND_PROFILE_MISSING"


def test_single_repo_headless_and_log_access(api, origin):
    path, run, factory = start(api, project(origin))
    assert len(list((lab.root() / "runs" / run).iterdir())) == 1
    assert detail(api, "projects/sample/readiness")["repo_topology"] == "SINGLE_REPO"
    grant(api, path, ["engine"])
    assert finish_checks(factory, run) == "PREFLIGHT"
    reports = detail(api, path + "/test-reports")
    assert not reports["preview_lease"]
    row = reports["rounds"][0]
    assert not row["browser_run"] and row["preview_mode"] == registry.HEADLESS
    assert all(not ac["sanitized_screenshots"] for ac in row["ac_results"])
    assert set(row["tested_commits_map"]) == {"engine"}
    assert [s["slot"] for s in row["command_steps"]] == ["build", "unit_test"]
    key = row["command_steps"][0]["log_artifact_id"]
    url = path + "/command-logs/" + key
    assert api.get(url).status_code == 401
    res = api.get(url, headers=OWNER)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert (
        res.headers["content-security-policy"]
        == "default-src 'none'; frame-ancestors 'none'; sandbox"
    )
    body = res.json()
    assert body["run_id"] == run and body["tested_commits_hash"] == row["tested_commits_hash"]
    assert body["slot"] == "build" and body["content"].strip() == "check passed"
    assert api.get("evidence/" + key, headers=OWNER).status_code == 404
    assert api.get("tasks/wrong/command-logs/" + key, headers=OWNER).status_code == 404
    assert api.get(url, headers={"X-Actor-Id": "li"}).status_code == 403
    with factory.begin() as db:
        project_row = db.get(m.ProjectRow, "sample")
        project_row.admission = dict(project_row.admission, report=False)
    assert api.get(url, headers=OWNER).status_code == 403
    with factory.begin() as db:
        project_row = db.get(m.ProjectRow, "sample")
        project_row.admission = dict(project_row.admission, report=True)
        a = db.get(m.ArtifactRow, key)
        a.round_no = 3
    assert api.get(url, headers=OWNER).status_code == 404
    with factory.begin() as db:
        a = db.get(m.ArtifactRow, key)
        a.round_no = 1
        a.user_access_until = m.utcnow() - timedelta(seconds=1)
    assert api.get(url, headers=OWNER).status_code == 404
    auditor = {"X-Actor-Id": "audit"}
    assert api.get(url, headers=auditor).is_success
    with factory.begin() as db:
        db.get(m.ArtifactRow, key).audit_retain_until = m.utcnow() - timedelta(seconds=1)
    assert api.get(url, headers=auditor).status_code == 404


def test_multi_repo_guard_and_fix_ledger(api, origin, monkeypatch):
    p = project(origin, 3)
    # The unit test is a reviewed fixture in the synthetic repository.
    code = "raise SystemExit(1 if open('value.py').read().strip() == 'value = 1' else 0)"
    p.admission["command_profile"]["steps"][0] = step("engine", "build", "gate.py", code)
    path, run, factory = start(api, p)
    grant(api, path, ["schema"], status=422)
    grant(api, path, ["portal"])
    engine.tick(factory)
    assert detail(api, path + "/execution")["phase"] == "WRITE_GRANT_MISSING"
    grant(api, path, ["engine"])

    def propose(self, context):
        assert set(context["files"]) == {"engine", "portal"}
        result = []
        for k in context["files"]:
            if context["phase"] == "FIX":
                result.append(
                    dict(repo_key=k, operation="MODIFY", path="value.py", content="value = 2\n")
                )
                result.append(
                    dict(repo_key=k, operation="MODIFY", path="notes.md", content="checked")
                )
            else:
                result.append(
                    dict(repo_key=k, operation="MODIFY", path="extra.py", content="updated")
                )
        return dict(files=result)

    monkeypatch.setattr(DeterministicExecutor, "execute_coding", propose)
    assert finish_checks(factory, run) == "PREFLIGHT"
    reports = detail(api, path + "/test-reports")
    assert [r["outcome_category"] for r in reports["rounds"]] == ["FUNCTIONAL_FAILURE", "PASS"]
    assert reports["fix_rounds_used"] == 1
    assert reports["rounds"][1]["counts_against_fix_limit"]
    with factory() as db:
        x = db.get(m.Execution, run)
        assert x.data["target_branches"] == {"engine": "stable/v3", "portal": "release"}
        assert set(x.data["commits"]) == {"engine", "portal"}
        assert lab.matches(run, x.data["integration_heads"])
        assert set(
            db.scalars(select(m.FixRoundRow).filter_by(run_id=run)).one().repos_touched_json
        ) == {"engine", "portal"}


@pytest.mark.parametrize(
    "failure,status",
    [
        ("ENV_COMMAND_ERROR", 503),
        ("COMMAND_NOT_ALLOWED", 422),
        ("COMMAND_TIMEOUT", 503),
    ],
)
def test_interrupted_step_never_charged(api, origin, failure, status):
    p = project(origin)
    checks = p.admission["command_profile"]["steps"]
    if failure == "COMMAND_TIMEOUT":
        checks[0] = dict(step("engine", "build", "delayed.py"), timeout_seconds=1)
    elif failure == "COMMAND_NOT_ALLOWED":
        checks[0]["reviewed_files"]["check.py"] = "0" * 64
    else:
        checks[0].update(argv=["missing-build-tool"], reviewed_files={})
    path, run, factory = start(api, p)
    grant(api, path, ["engine"])
    assert finish_checks(factory, run) == "ENV_INTERRUPTED"
    res = api.get(path + "/execution?raise_on_block=true", headers=OWNER)
    assert res.status_code == status
    error = res.json()["error"]
    assert error["code"] == failure and error["retryable"] is (status == 503)
    assert error["details"]["counts_against_fix_limit"] is False
    if failure == "COMMAND_TIMEOUT":
        assert error["details"]["timeout_seconds"] == 1
    doc = detail(api, path + "/test-reports")
    assert doc["fix_rounds_used"] == 0
    assert [r["env_retry_count"] for r in doc["rounds"]] == [0, 1]
    for row in doc["rounds"]:
        assert not row["counts_against_fix_limit"] and row["outcome_category"] == "ENV_INTERRUPTED"
        assert row["command_steps"][-1]["status"] == failure
    with factory() as db:
        assert not db.scalar(select(m.FixRoundRow).filter_by(run_id=run))


def test_real_attempt_fence_rolls_back_mid_write(api, origin):
    from fastapi import HTTPException
    from orchestrail_v2.workspace import changes

    path, run_id, factory = start(api, project(origin))
    grant(api, path, ["engine"])
    with factory.begin() as db:
        run = db.get(m.TaskRunRow, run_id)
        task = db.get(m.TaskRow, run.task_id)
        project_row = db.get(m.ProjectRow, task.project_id)
        x = db.get(m.Execution, run_id)
        expected = run.attempt_fence_token
        x.phase = "DEVELOP"
        original = lab.snapshot(run_id, x.data["keys"])

        def check(key):
            engine.guard(db, task, project_row, run, x, expected, key)

        def revoke(key):
            run.attempt_fence_token += 1
            db.flush()

        with pytest.raises(HTTPException) as exc, changes.rollback(run_id, x.data["keys"]):
            changes.apply(
                run_id,
                x.data["keys"],
                [
                    dict(
                        operation="MODIFY", repo_key="engine", path="value.py", content="value = 3"
                    ),
                    dict(operation="DELETE", repo_key="engine", path="notes.md", content=None),
                ],
                check,
                revoke,
            )
        assert exc.value.detail["code"] == "AGENT_STOP_PENDING"
        assert run.attempt_fence_token == expected + 1
        assert lab.matches(run_id, original)


def test_command_quarantine(api, origin):
    p = project(origin)
    code = "print('password=' + 'x'*12)"
    p.admission["command_profile"]["steps"][0] = step("engine", "build", "restricted.py", code)
    path, run, factory = start(api, p)
    grant(api, path, ["engine"])
    assert finish_checks(factory, run) == "EVIDENCE_INCOMPLETE"
    with factory() as db:
        a = db.scalars(select(m.ArtifactRow).filter_by(run_id=run, kind="COMMAND_LOG")).one()
        key = a.id
        assert a.storage_bucket == "evidence-quarantine"
        assert lab.blob(a.storage_bucket, key).startswith(b"Restricted capture")
    report = detail(api, path + "/test-reports")
    assert key not in str(report) and key not in str(detail(api, path))
    assert report["rounds"][0]["command_steps"][0]["log_artifact_id"] is None
    for actor in ("wang", "audit", "security"):
        result = api.get(path + "/command-logs/" + key, headers={"X-Actor-Id": actor})
        assert result.status_code == 404 and result.headers["cache-control"] == "no-store"


def test_managed_preview(api, origin):
    path, run, factory = start(api, project(origin, managed=True))
    grant(api, path, ["engine"])
    assert finish_checks(factory, run) == "PREFLIGHT"
    reports = detail(api, path + "/test-reports")
    row = reports["rounds"][-1]
    assert row["preview_mode"] == registry.MANAGED
    assert row["browser_run"]["sanitized_screenshot_count"] == 2
    assert [s["slot"] for s in row["command_steps"]] == [
        "build",
        "unit_test",
        "preview_start",
        "preview_healthcheck",
    ]
    url = "http://testserver" + reports["preview_lease"]["preview_path"]
    for asset in ("asset.js", "style.css", "api/sample"):
        res = api.get(url + asset, headers={**OWNER, "Authorization": "ignored"})
        assert res.status_code == 200 and "set-cookie" not in res.headers
        assert res.headers["cache-control"] == "no-store"
    assert api.get(url + "private", headers=OWNER).status_code == 422
    assert api.get(url + "redirect", headers=OWNER).status_code == 404
    assert api.get(url + "api/sample?url=x", headers=OWNER).status_code == 404


def test_node_support(api, registered):
    extra = dict(os_family="darwin", supported_projects=["mall-core"])
    assert signed(api, "register", dict(REG, **extra)).is_success
    assert signed(api, "heartbeat", dict(BEAT, node_id=REG["node_id"], **extra)).is_success
    row = api.get("admin/execution-nodes", headers={"X-Actor-Id": "ops"}).json()["items"][0]
    assert row["os_family"] == "darwin" and row["supported_projects"] == ["mall-core"]
    assert signed(api, "register", dict(REG, supported_projects=[uuid4().hex])).status_code == 403

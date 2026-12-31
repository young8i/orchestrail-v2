"""Database and filesystem fault boundaries. Child processes use only temporary fixtures."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import signal
import subprocess
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.orm import sessionmaker

from orchestrail_v2.api.app import create_app
from orchestrail_v2.infra import gitlab, preflight, vault
from orchestrail_v2.infra.gitlab_transition import load_projects
from orchestrail_v2.node import temporal
from orchestrail_v2.persistence import models as m
from test_secret_redaction_onboarding import dump, scan
from test_web_project_onboarding import (
    BASE, PATH, PERSON, PROJECT, get, installation, lifecycle, project, rotation, send, web as site,
)

web = site


def pg_fixture(request):
    engine, env = request.getfixturevalue("cluster")
    with engine.begin() as conn:
        assert conn.dialect.server_version_info[:2] == (16, 16)
        assert conn.scalar(text("select version_num from alembic_version")) == "0009"
        conn.exec_driver_sql("TRUNCATE users, projects, control_audit, idempotency_operations CASCADE")
    return engine, env


def test_pg_create_verify_approval_and_material_boundary(tmp_path, monkeypatch, request):
    engine, env = pg_fixture(request)
    with installation(tmp_path, monkeypatch, env["ORCHESTRAIL_DATABASE_URL"]) as w:
        data = project(2)
        w.upstream.add(data)
        receipt = send(w, BASE, data, 201)
        assert receipt["config_version"] == 1
        report = send(w, PATH+"/verify", {})
        assert report["can_enable_simulation"]
        send(w, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 1))
        assert get(w, "/v2/projects", PERSON)["default_project_id"] == PROJECT
        task = send(w, "/v2/tasks", dict(project_id=PROJECT, title="Local", goal="test"), 201, actor=PERSON)
        with w.factory.begin() as db:
            db.add(m.TaskRunRow(
                id=uuid4().hex, task_id=task["task_id"], revision_id=task["revision_id"],
                status="RUNNING", node_id="local-test", run_no=1, summary="in flight",
            ))
        denied = send(w, PATH+"/lifecycle", lifecycle("WITHDRAW", 2, confirm_project_id=PROJECT),
                      409, "PROJECT_HAS_ACTIVE_RUNS")
        assert denied["error"]["details"]["active_runs"] == 1 and (w.root / PROJECT).is_dir()
        with w.factory.begin() as db:
            db.scalar(select(m.TaskRunRow).filter_by(task_id=task["task_id"])).status = "COMPLETED"
        send(w, PATH+"/lifecycle", lifecycle("WITHDRAW", 2, confirm_project_id=PROJECT))
        with w.factory() as db:
            assert db.get(m.UserAccessRow, (PERSON, task["task_id"])).revoked
            assert not db.scalar(select(m.ProjectRoleRow).filter_by(project_id=PROJECT))
            values = [r[k] for r in data["repos"] for k in ("delivery_token", "observer_token")]
            scan(values, dump(db))
        assert not list(w.root.iterdir()) and not w.pilot.adapters
        assert engine.dialect.name == "postgresql"


@pytest.mark.parametrize("postgres", [False, True])
def test_metadata_0009_roundtrip(tmp_path, request, postgres):
    if postgres:
        engine, env = pg_fixture(request)
    else:
        env = dict(os.environ, ORCHESTRAIL_DATABASE_URL="sqlite:///"+str(tmp_path / "roundtrip.db"))
        engine = create_engine(env["ORCHESTRAIL_DATABASE_URL"])

    def migrate(action, num=None):
        subprocess.run([sys.executable, "-m", "alembic", action] + ([num] if num else []),
                       capture_output=True, check=True, env=env)
        if num:
            with engine.connect() as conn:
                assert conn.scalar(text("SELECT version_num FROM alembic_version")) == num

    def columns():
        return {c["name"] for c in inspect(engine).get_columns("projects")}

    if postgres:
        migrate("downgrade", "0008")
    else:
        migrate("upgrade", "0008")
    before = columns()
    legacy = dict(read_allowed=True, report=True, preview=False)
    with engine.begin() as db:
        db.execute(text("INSERT INTO projects(id, org_id, name, policy_version, policy_updated_at, "
                        "readiness_status, repos_json, checks_json, admission) VALUES "
                        "('ordinary','org-1','fixture','p1',CURRENT_TIMESTAMP,'READY','[]','[]',:cfg)"),
                   {"cfg": json.dumps(legacy)})
    migrate("upgrade", "0009")
    assert columns() == before | {"onboarding"}
    metadata = dict(onboarding_status="VERIFIED", config_version=17, last_verify_status="PASS")
    factory = sessionmaker(engine)
    with factory.begin() as db:
        row = db.get(m.ProjectRow, "ordinary")
        assert row.onboarding is None and row.admission == legacy
        row.onboarding = metadata
    migrate("downgrade", "0008")
    assert columns() == before
    migrate("upgrade", "0009")
    with factory() as db:
        row = db.get(m.ProjectRow, "ordinary")
        assert row.admission == legacy and row.onboarding == metadata and row.config_version == 17
    migrate("check")
    if not postgres:
        engine.dispose()


CHILD = """
import os, signal, sys
sys.path.insert(0, "tests")
from test_web_project_onboarding import BASE, PATH, PROJECT, lifecycle, project, rotation
from orchestrail_v2.api.app import app
from orchestrail_v2.infra import vault
from sqlalchemy import event
from fastapi.testclient import TestClient

action, point = sys.argv[1:]
def stop(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGKILL)

if point == "complete":
    pass
elif point == "swap":
    original = vault.rename
    def rename(*args, **kwargs):
        original(*args, **kwargs)
        stop()
    vault.rename = rename
elif point == "stage":
    original = vault.LocalBackend.stage
    def stage(*args, **kwargs):
        original(*args, **kwargs)
        stop()
    vault.LocalBackend.stage = stage
else:
    event.listen(app.state.session_factory, point, stop)
with TestClient(app) as client:
    path, body = {
        "create": (BASE, project()),
        "rotate": (PATH+"/credentials/rotate", rotation()),
        "remove": (PATH+"/lifecycle", lifecycle("WITHDRAW", 1, confirm_project_id=PROJECT)),
    }[action]
    res = client.post(path, headers={"X-Actor-Id":"admin", "Idempotency-Key":"killed"}, json=body)
    assert res.status_code in {200, 201}
"""


@pytest.mark.parametrize("action,point", [
    ("create", "before_commit"), ("create", "after_commit"),
    ("rotate", "stage"), ("rotate", "swap"), ("rotate", "before_commit"),
    ("rotate", "after_commit"), ("remove", "before_commit"), ("remove", "after_commit"),
])
def test_sigkill_recovery_real_pg(tmp_path, monkeypatch, request, action, point):
    engine, env = pg_fixture(request)
    url = env["ORCHESTRAIL_DATABASE_URL"]
    with installation(tmp_path, monkeypatch, url) as w:
        if action != "create":
            send(w, BASE, project(), 201)
        old = load_projects(w.root)
        prior = vault.generation(w.root)
        child = subprocess.run(
            [sys.executable, "-c", CHILD, action, point], capture_output=True, timeout=30,
            env=dict(os.environ, ORCHESTRAIL_DATABASE_URL=url, ORCHESTRAIL_ENV="test",
                     ORCHESTRAIL_ALLOW_SANDBOX_AUTH="true", ORCHESTRAIL_GITLAB_PROJECTS_DIR=str(w.root)),
        )
        assert child.returncode == -signal.SIGKILL
        assert (w.root.parent / "projects.pending").exists()
        committed = point == "after_commit"
        restarted = create_app(url, env="test", allow_sandbox_auth=True)
        try:
            assert restarted.state.pilot is not None
            with restarted.state.session_factory() as db:
                vault.reconcile_on_startup(db)
                vault.reconcile_on_startup(db)
                record = db.get(m.ProjectRow, PROJECT)
                assert bool(db.get(m.OperationRow, ("org-1", "killed"))) == committed
                assert bool(db.get(m.AuditRow, ("org-1", "killed"))) == committed
                disk = load_projects(w.root)
                assert set(disk) == set(restarted.state.pilot.adapters)
                if committed:
                    assert record.config_version == (1 if action == "create" else 2)
                    assert bool(disk) == (action != "remove")
                    assert bool(db.get(m.ProjectRoleRow, (PERSON, PROJECT, "DEVELOPER"))) == bool(disk)
                    if disk:
                        assert disk[PROJECT]["repos"][0]["bot_user_id"] == (15 if action == "rotate" else 11)
                else:
                    assert bool(record) == (action != "create")
                    assert disk == old
                    if record:
                        assert record.config_version == 1
                assert vault.generation(w.root) == prior + int(committed)
                assert {p.name for p in w.root.parent.iterdir()} <= {"projects", "projects.generation"}
        finally:
            restarted.state.pilot.close()
            restarted.state.engine.dispose()
    assert engine.dialect.name == "postgresql"


def test_committed_child_refreshes_other_process_without_restart(tmp_path, monkeypatch, request):
    _, env = pg_fixture(request)
    url = env["ORCHESTRAIL_DATABASE_URL"]
    with installation(tmp_path, monkeypatch, url) as w:
        scope = SimpleNamespace(role="relay", running=lambda: False, configs={})
        w.factory.configure(info=dict(pilot=w.pilot, scope=scope))
        assert not w.pilot.adapters and not scope.configs
        child = subprocess.run(
            [sys.executable, "-c", CHILD, "create", "complete"], capture_output=True, timeout=30,
            env=dict(os.environ, ORCHESTRAIL_DATABASE_URL=url, ORCHESTRAIL_ENV="test",
                     ORCHESTRAIL_ALLOW_SANDBOX_AUTH="true", ORCHESTRAIL_GITLAB_PROJECTS_DIR=str(w.root)),
        )
        assert child.returncode == 0
        assert not w.pilot.adapters and vault.generation(w.root) == 1
        temporal.relay_once(w.factory, None)
        assert set(scope.configs) == set(w.pilot.adapters) == {PROJECT}
        assert w.pilot.generation == 1 and get(w, PATH)["bots_configured"]
        assert not w.upstream.calls


@pytest.mark.parametrize("action", ["create", "rotate", "withdraw"])
def test_failed_db_commit_rolls_back(web, action):
    if action != "create":
        send(web, BASE, project(), 201)
    old = load_projects(web.root)
    stamp = vault.generation(web.root)
    seen = []

    def interrupted(db):
        seen.append((web.root.parent / "projects.pending").exists())
        raise RuntimeError()

    event.listen(web.factory, "before_commit", interrupted)
    path, data = {"create": (BASE, project()), "rotate": (PATH+"/credentials/rotate", rotation()),
                  "withdraw": (PATH+"/lifecycle", lifecycle("WITHDRAW", 1, confirm_project_id=PROJECT))}[action]
    result = send(web, path, data, 503, "CREDENTIAL_VAULT_UNAVAILABLE", key="rollback")
    assert result["error"]["retryable"] and seen == [True]
    assert load_projects(web.root) == old and vault.generation(web.root) == stamp
    with web.factory() as db:
        assert not db.get(m.OperationRow, ("org-1", "rollback"))
        assert not db.get(m.AuditRow, ("org-1", "rollback"))
        row = db.get(m.ProjectRow, PROJECT)
        assert (row.config_version if row else None) == (None if action == "create" else 1)
    assert {p.name for p in web.root.parent.iterdir()} <= {"projects", "projects.generation"}


def test_pg_version_race_and_failed_commit(tmp_path, monkeypatch, request):
    _, env = pg_fixture(request)
    with installation(tmp_path, monkeypatch, env["ORCHESTRAIL_DATABASE_URL"]) as w:
        send(w, BASE, project(), 201)
        together = threading.Barrier(2)

        def edit(index):
            together.wait(timeout=5)
            return w.client.patch(PATH, json=dict(name=f"name-{index}", expected_config_version=1),
                                  headers={"X-Actor-Id": "admin", "Idempotency-Key": f"edit-{index}"})

        with ThreadPoolExecutor(2) as pool:
            responses = list(pool.map(edit, [1, 2]))
        assert sorted(r.status_code for r in responses) == [200, 409]
        error = next(r.json()["error"] for r in responses if r.status_code == 409)
        assert error["code"] == "STALE_PROJECT_CONFIG_VERSION" and error["retryable"]
        assert error["details"]["current_config_version"] == 2
        old = load_projects(w.root)
        assert old[PROJECT]["name"] == get(w, PATH)["name"]

        @event.listens_for(w.factory, "before_commit")
        def broken(db):
            assert (w.root.parent / "projects.pending").exists()
            # Intentional SQL failure in the isolated PG transaction after activation.
            db.execute(text("select 1/0"))

        send(w, PATH+"/credentials/rotate", rotation(version=2), 503,
             "CREDENTIAL_VAULT_UNAVAILABLE", key="failed-pg")
        assert vault.generation(w.root) == 2 and load_projects(w.root) == old
        with w.factory() as db:
            assert db.get(m.ProjectRow, PROJECT).config_version == 2
            assert not db.get(m.OperationRow, ("org-1", "failed-pg"))
            assert not db.get(m.AuditRow, ("org-1", "failed-pg"))


@pytest.mark.parametrize("fault", ["duplicates", "cross-repo", "cross-project", "old", "ids", "bot"])
def test_exclusive_reuse_check(web, fault):
    data = project(2)
    a, b = data["repos"]
    side = "delivery_token"
    path = BASE
    if fault == "duplicates":
        a["observer_token"] = a[side]
    elif fault == "cross-repo":
        b["observer_token"] = a[side]
    elif fault == "ids":
        b["observer_token_id"] = a["delivery_token_id"]
    elif fault == "bot":
        b["bot_user_id"] = a["observer_bot_id"]
    else:
        send(web, BASE, data, 201)
        if fault == "old":
            data = rotation()
            data["rotations"][0]["delivery_token"] = a["observer_token"]
            path = PATH+"/credentials/rotate"
        else:
            data = project(1, "other", start=3)
            data["repos"][0][side] = b["observer_token"]
    old = load_projects(web.root)
    send(web, path, data, 422, "CREDENTIAL_REUSE_FORBIDDEN")
    assert load_projects(web.root) == old


def test_concurrent_global_uniqueness_and_versions(web):
    first, second = project(), project(name="another", start=2)
    second["repos"][0]["observer_token"] = first["repos"][0]["delivery_token"]
    barrier = threading.Barrier(2)

    def create(item):
        barrier.wait(5)
        return web.client.post(BASE, headers={"X-Actor-Id": "admin", "Idempotency-Key": uuid4().hex}, json=item)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(create, [first, second]))
    assert sorted(r.status_code for r in results) == [201, 422]
    assert next(r for r in results if r.status_code == 422).json()["error"]["code"] == "CREDENTIAL_REUSE_FORBIDDEN"
    assert len(load_projects(web.root)) == 1 and vault.generation(web.root) == 1


def test_lease_verify_and_rotate_in_flight(web, monkeypatch):
    data = project()
    web.upstream.add(data)
    send(web, BASE, data, 201)
    inside, proceed = threading.Event(), threading.Event()
    real = gitlab.GenericGitLabAdapter.diagnose

    def slow(self, *args):
        inside.set()
        assert proceed.wait(10)
        assert not self.http.is_closed
        return real(self, *args)

    monkeypatch.setattr(gitlab.GenericGitLabAdapter, "diagnose", slow)
    with ThreadPoolExecutor(1) as pool:
        request = pool.submit(send, web, PATH+"/verify", {}, 409, "STALE_PROJECT_CONFIG_VERSION")
        assert inside.wait(5)
        with web.pilot.lease(PROJECT) as before:
            with web.pilot.lease(PROJECT) as also:
                assert before is also
                send(web, PATH+"/credentials/rotate", rotation())
                assert web.pilot.adapters[PROJECT] is not before and not before.http.is_closed
                proceed.set()
                assert request.result(10)["error"]["retryable"]
            assert not before.http.is_closed
        assert before.http.is_closed
        assert get(web, PATH)["last_verify_status"] == "UNVERIFIED"


def test_relay_and_api_reload_and_preflight(web):
    scope = SimpleNamespace(role="relay", running=lambda: False, configs={})
    other = create_app(web.url, env="test", allow_sandbox_auth=True)
    other.state.session_factory.configure(info=dict(pilot=other.state.pilot, scope=scope))
    assert preflight.check("gitlab").status == "NOT_CONFIGURED"
    try:
        data = project()
        web.upstream.add(data)
        send(web, BASE, data, 201)
        temporal.relay_once(other.state.session_factory, None)
        assert PROJECT in scope.configs and PROJECT in other.state.pilot.adapters
        assert preflight.check("gitlab", active=set()).status == "NOT_CONFIGURED"
        assert not web.upstream.calls
        send(web, PATH+"/verify", {})
        send(web, PATH+"/lifecycle", lifecycle("ENABLE_SIMULATION", 1))
        with web.factory() as db:
            assert preflight.gitlab(preflight.active_projects(db)) == "CONTROLLED_INTRANET_HTTP"
        from fastapi.testclient import TestClient
        with TestClient(other) as client:
            response = client.get(PATH, headers={"X-Actor-Id": "admin"})
            assert response.json()["bots_configured"]
            assert other.state.pilot.generation == vault.generation(web.root)
            send(web, PATH+"/lifecycle", lifecycle("WITHDRAW", 2, confirm_project_id=PROJECT))
            temporal.relay_once(other.state.session_factory, None)
            assert not scope.configs and not other.state.pilot.adapters
    finally:
        other.state.pilot.close()
        other.state.engine.dispose()


@pytest.mark.parametrize("fault", ["root", "file", "link", "lock", "generation", "reload"])
def test_vault_rejects_unsafe_installations(web, monkeypatch, fault):
    if fault == "root":
        web.root.chmod(0o755)
    elif fault == "file":
        (web.root / "projects.generation").touch()
    elif fault == "link":
        (web.root / "misplaced").symlink_to(web.root.parent, target_is_directory=True)
    elif fault == "generation":
        (web.root.parent / "projects.generation").write_text("0")
    elif fault == "reload":
        monkeypatch.setattr(web.pilot, "prepare_reload", lambda *_: (_ for _ in ()).throw(RuntimeError()))
    elif fault == "lock":
        with vault.exclusive(web.root.parent):
            with pytest.raises(TimeoutError):
                with vault.exclusive(web.root.parent, timeout=0.01):
                    pytest.fail("unlocked")
        return
    response = send(web, BASE, project(), 503, "CREDENTIAL_VAULT_UNAVAILABLE")
    assert response["error"]["retryable"] and not (web.root / PROJECT).exists()
    assert not list(web.root.parent.glob(".staging-*")) and not list(web.root.parent.glob(".backup-*"))

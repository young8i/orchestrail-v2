"""Native isolated 16.16 clusters only. No real deployment, services or dump files."""

from contextlib import contextmanager
from dataclasses import replace
import io
import plistlib
import secrets
import tarfile
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

ACCESS = Path(__file__).resolve().parents[1] / "deploy/mn01/access"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.syspath_prepend(str(ACCESS))
    for name in list(os.environ):
        if name not in {"PATH", "HOME", "LC_CTYPE", "LANG", "TMPDIR"}:
            monkeypatch.delenv(name)


def migrate(target, action, version):
    url = (
        f"postgresql+psycopg://ot196_owner@/ot196?host={target.run}&port={target.port}"
    )
    return subprocess.run(
        [sys.executable, "-m", "alembic", action, version],
        capture_output=True,
        env=dict(os.environ, ORCHESTRAIL_DATABASE_URL=url),
        timeout=45,
    )


@contextmanager
def instance(folder, restore):
    from m1_pg import Target

    bin_path = Path(shutil.which("initdb")).resolve().parent
    root = folder / ("restore" if restore else "source")
    root.mkdir(mode=0o700)
    run, data = root / "run", root / "data"
    run.mkdir(mode=0o700)
    port = 59622 if restore else 59621

    def pg(name, *args):
        result = subprocess.run(
            [bin_path / name, *args],
            capture_output=True,
            timeout=45,
            env=dict(os.environ, LC_ALL="C", PGPASSFILE=os.devnull),
        )
        assert result.returncode == 0
        return result.stdout

    assert b" 16.16 " in pg("initdb", "--version") + b" "
    pg(
        "initdb",
        "-D",
        data,
        "-U",
        "ot196_owner",
        "-A",
        "trust",
        "--locale=C",
        "-E",
        "UTF8",
    )
    system = re.search(
        rb"Database system identifier:\s+(\d+)", pg("pg_controldata", data)
    )
    target = Target(
        root, system[1].decode(), port, drill=True, tools=bin_path, restore=restore
    )
    pg(
        "pg_ctl",
        "-D",
        data,
        "-l",
        root / "server.log",
        "-w",
        "-o",
        f"-h '' -k {run} -p {port} -c unix_socket_permissions=0700",
        "start",
    )
    try:
        pg("createdb", "-U", "ot196_owner", "-h", run, "-p", str(port), "ot196")
        yield target
    finally:
        pg("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")


def seed(db):
    db.exec_driver_sql("""
    CREATE ROLE ot196_worker LOGIN;
    CREATE ROLE ot196_api LOGIN;
    REVOKE ALL ON DATABASE ot196 FROM PUBLIC;
    GRANT CONNECT ON DATABASE ot196 TO ot196_worker,ot196_api;
    CREATE SEQUENCE checkpoint_no;
    SELECT nextval('checkpoint_no');
    GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA public TO ot196_worker,ot196_api;
    GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA public TO ot196_worker,ot196_api;
    REVOKE INSERT,UPDATE,DELETE ON users,project_roles,alembic_version FROM ot196_worker,ot196_api;
    GRANT UPDATE(user_id) ON project_roles TO ot196_worker,ot196_api;
    CREATE FUNCTION freeze_membership() RETURNS trigger LANGUAGE plpgsql AS
    $$ BEGIN RAISE EXCEPTION 'immutable'; END; $$;
    CREATE TRIGGER readonly_roles BEFORE UPDATE ON project_roles FOR EACH ROW
        EXECUTE FUNCTION freeze_membership();
    REVOKE DELETE,UPDATE ON control_audit FROM ot196_worker,ot196_api;
    REVOKE ALL ON sessions FROM ot196_worker;
    INSERT INTO projects(policy_updated_at,id,org_id,name,policy_version,readiness_status,
        repos_json,checks_json,admission) VALUES (now(),'mall-core','org','fixture','p1','READY',
        '[{"repo_key":"order-api","node":"runner","target_branch":"main","status":"READY"},
          {"repo_key":"shop-web","node":"runner","target_branch":"main","status":"READY"}]',
        '[]','{"real_delivery_allowed":false}');
    INSERT INTO users(id,name,email,dept,org_id) VALUES ('u','Test','test@example.invalid','dept','org');
    INSERT INTO project_roles VALUES ('u','mall-core','DEVELOPER');
    INSERT INTO tasks(id,org_id,project_id,owner_user_id,owner_name,title,external_source,
        current_revision_id,active_run_id,state_version,stage_label,closure_state,updated_at)
        VALUES ('t','org','mall-core','u','fixture','task','fixture','v','r',1,'planning','open',now());
    INSERT INTO task_revisions(id,task_id,revision_no,goal,pinned_policy_release_id,
        fix_rounds_used,fix_rounds_limit,acceptance_criteria_json)
        VALUES ('v','t',1,'synthetic','p1',0,3,'[]');
    INSERT INTO task_runs(id,task_id,revision_id,run_no,node_id,status,attempt_fence_token,
        summary,created_at) VALUES ('r','t','v',1,'runner','WAITING_PLAN',1,'fixture',now());
    INSERT INTO decisions(id,task_id,revision_id,run_id,owner_user_id,org_id,decision_type,
        title,todo_version,status,binding_hash,created_at)
        VALUES ('d','t','v','r','u','org','PLAN','test',1,'OPEN','value',now());
    INSERT INTO deliveries(id,run_id,decision_id,mode,binding_hash)
        VALUES ('dl','r','d','SIMULATION','fixture');
    INSERT INTO delivery_repositories(id,delivery_id,task_id,revision_id,mode,repo_key,
        action_kind,tested_commit,target_branch,repo_status,merge_state,summary)
        VALUES ('dr','dl','t','v','SIMULATION','order-api','PLANNED_NOOP','c','main',
                'NOOP','UNKNOWN','synthetic');
    INSERT INTO control_audit(org_id,operation_id,actor_id,action,record,created_at)
        VALUES ('org','a','u','test','{}',now());
    """)


@pytest.fixture
def pair():
    with tempfile.TemporaryDirectory(prefix="m1-", dir=Path("/tmp").resolve()) as base:
        folder = Path(base)
        with instance(folder, False) as source, instance(folder, True) as restore:
            assert migrate(source, "upgrade", "0005").returncode == 0
            with source.connection() as db:
                seed(db)
            yield source, restore


def test_clone(pair):
    from m1_audit import audit
    from m1_migrate import restore, upgrade
    from m1_pg import separate

    source, copy = pair
    separate(source, copy)
    with source.connection() as db:
        before = audit(db, "0005")
        archive = source.dump(db)
    with copy.connection() as db:
        restore(db, copy, archive, before)
    with source.connection() as db:
        upgrade(db, before)
    with source.connection() as db:
        restore(db, source, archive, before)


def release(root, rev, *, candidate=False):
    from m1_release import CODE, LABELS
    from m1_window import peer
    from m1_files import write

    tree = subprocess.run(
        ["git", "archive", rev, "--", *CODE], timeout=15, capture_output=True
    )
    assert tree.returncode == 0
    with tarfile.open(fileobj=io.BytesIO(tree.stdout)) as archive:
        archive.extractall(root, filter="data")
    for item in root.rglob("*"):
        if item.parts[len(root.parts)] not in ("run", "data", "server.log"):
            item.chmod(0o700 if item.is_dir() or os.access(item, os.X_OK) else 0o600)
    (root / "frontend").mkdir(mode=0o700)
    (root / "frontend/dist").mkdir(mode=0o700)
    write(root / "frontend/dist/index.html", b"new" if candidate else b"fixture")
    if candidate:
        return
    for label in LABELS:
        write(
            root / (label + ".plist"),
            plistlib.dumps(
                dict(Label="local.orchestrail.196." + label, KeepAlive=True)
            ),
        )
    write(root / "edge.conf", b"offline")
    (root / "lab").mkdir(mode=0o700)
    (root / "private").mkdir(mode=0o700)
    for name, value in peer(False).items():
        (root / "data" / name).write_bytes(value)


def window(pair):
    from m1_window import Window

    source, copy = pair
    from m1_release import OLD, NEW

    release(source.root, OLD)
    work = Window(source, copy, "synthetic-window", secrets.token_urlsafe(48))
    work.bundle.parent.mkdir(mode=0o700)
    work.bundle.mkdir(mode=0o700)
    release(work.bundle, NEW, candidate=True)
    return work


def assets():
    import hashlib

    return hashlib.sha256(
        b"frontend/dist/index.html\0" + hashlib.sha256(b"new").digest()
    ).hexdigest()


def test_candidate_pins_clean_release_without_tool_override(tmp_path):
    from m1_release import NEW, candidate

    assert NEW == "51bc545102ebb2fc57a3aed6320efa90511393b6"
    bundle = tmp_path.resolve() / "candidate"
    bundle.mkdir(mode=0o700)
    release(bundle, NEW, candidate=True)
    candidate(bundle, assets())
    (bundle / "deploy/mn01/access/m1_release.py").write_bytes(
        (ACCESS / "m1_release.py").read_bytes()
    )
    with pytest.raises(ValueError):
        candidate(bundle, assets())


def test_upgrade_and_rollback(pair):
    from m1_audit import audit
    from m1_pg import blank
    from m1_release import capture

    work = window(pair)
    source, copy = pair
    initial = capture(source, legacy=True)
    with source.connection() as db:
        before = audit(db, "0005")
    assert work.apply(assets())
    assert work.fence.blocked()
    assert (source.root / "frontend/dist/index.html").read_bytes() == b"new"
    with pytest.raises(ValueError):
        work.apply(assets())
    with copy.connection() as db:
        assert audit(db, "0005") == before
        with pytest.raises(ValueError):
            blank(db)
    with source.connection() as db:
        assert audit(db, "0008")["counts"]["node_nonces"] == 0
        db.exec_driver_sql(
            "UPDATE delivery_repositories SET target_branch='release/'||repeat('x',74)"
        )
        db.exec_driver_sql("SELECT nextval('checkpoint_no')")
    result = migrate(source, "downgrade", "0007")
    assert (
        result.returncode
        and b"delivery target branch exceeds 64 characters" in result.stderr
    )
    (source.root / "lab/after").write_bytes(b"private-new-object")
    (source.root / "frontend/dist/index.html").write_bytes(b"trial")
    with source.connection() as db:
        assert (
            db.exec_driver_sql(
                "SELECT length(target_branch) FROM delivery_repositories"
            ).scalar_one()
            == 82
        )
        after = audit(db, "0008")
    with pytest.raises(ValueError):
        work.rollback(None)
    assert work.fence.blocked() and not work.delta.exists()
    with source.connection() as db:
        assert audit(db, "0008") == after
    assert work.rollback("PRESERVE-AND-RECONCILE")
    assert work.fence.blocked() and not work.mark.exists()
    assert capture(source, legacy=True) == initial
    with source.connection() as db:
        assert audit(db, "0005") == before
    assert work.vault.open(work.delta)["report"] == after
    assert "lab/after" in work.vault.open(work.delta)["files"]
    assert all(
        b"private-new-object" not in path.read_bytes()
        for path in work.vault.root.iterdir()
    )


def test_no_connection_on_unapproved_target(pair, monkeypatch):
    import m1_pg

    source, copy = pair
    calls = []

    def reject(**kwargs):
        calls.append(True)
        raise AssertionError

    monkeypatch.setattr(m1_pg.psycopg, "connect", reject)
    for bad in (
        replace(source, port=15432),
        replace(source, database="orchestrail"),
        replace(source, host="127.0.0.1"),
        replace(source, host=copy.run),
        replace(source, port=source.port + 1),
        replace(source, system=copy.system),
        replace(source, drill=False, tools=None),
        replace(source, root=source.root / "../source"),
        replace(source, host=source.run / ".s.PGSQL.28446"),
    ):
        with pytest.raises(ValueError), bad.connection():
            pytest.fail("unexpected connection")
    with pytest.raises(ValueError):
        m1_pg.separate(source, source)
    with pytest.raises(ValueError):
        m1_pg.separate(source, replace(copy, system=source.system))
    link = source.root.parent / "linked"
    link.symlink_to(source.run)
    with pytest.raises(ValueError):
        replace(source, host=link).check()
    for name in ("PGHOST", "PGSERVICE", "ORCHESTRAIL_DATABASE_URL", "PGOPTIONS"):
        with monkeypatch.context() as change:
            change.setenv(name, "forbidden")
            with pytest.raises(ValueError), source.connection():
                pytest.fail("redirect")
    assert not calls


def test_reject_nonempty_copy_and_wrong_revision_or_privileges(pair):
    from m1_audit import audit
    from m1_pg import quiet

    work = window(pair)
    source, copy = pair
    with copy.connection() as db:
        db.exec_driver_sql("CREATE TABLE not_empty (id integer)")
    with pytest.raises(ValueError):
        work.apply(assets())
    assert not work.base.exists() and not work.fence.flag.exists()
    with source.connection() as db:
        with pytest.raises(ValueError):
            copy.identity(db)
        with pytest.raises(ValueError):
            replace(source, system=copy.system).identity(db)
        with source.connection() as other:
            with pytest.raises(ValueError):
                quiet(other)
        for statement in (
            "UPDATE alembic_version SET version_num='0007'",
            "GRANT UPDATE ON control_audit TO ot196_api",
            "GRANT SELECT ON sessions TO ot196_worker",
            "ALTER ROLE ot196_api CREATEDB",
            "DROP TRIGGER readonly_roles ON project_roles",
            "UPDATE tasks SET active_run_id=NULL",
            "UPDATE tasks SET current_revision_id='missing'",
            "ALTER TABLE task_runs DISABLE TRIGGER ALL",
        ):
            with db.begin_nested() as part:
                db.exec_driver_sql(statement)
                with pytest.raises((KeyError, ValueError)):
                    audit(db, "0005")
                part.rollback()
        db.exec_driver_sql("SET LOCAL session_replication_role=replica")
        db.exec_driver_sql("UPDATE delivery_repositories SET delivery_id='orphan'")
        db.exec_driver_sql("SET LOCAL session_replication_role=origin")
        with pytest.raises(ValueError):
            audit(db, "0005")
        db.rollback()


@pytest.mark.parametrize("fault", ["before", "mid", "health", "access", "copy"])
def test_failure_keeps_fence_and_increment(pair, monkeypatch, fault):
    from m1_audit import audit, version
    import m1_window

    work = window(pair)
    source, copy = pair
    assert work.apply(assets())
    with source.connection() as db:
        db.exec_driver_sql("INSERT INTO node_nonces VALUES ('new',now())")
        if fault == "access":
            db.exec_driver_sql(
                "INSERT INTO sessions(token_hash,user_id,expires_at,revoked_at,sandbox) VALUES ('hash','u',now(),NULL,false)"
            )
        after = audit(db, "0008")

    def fail(*_):
        raise RuntimeError

    if fault == "before":
        raw = work.base.read_bytes()
        work.base.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    elif fault == "mid":
        monkeypatch.setattr(m1_window, "recover_release", fail)
    elif fault == "health":
        monkeypatch.setattr(m1_window, "check_health", fail)
    elif fault == "copy":
        with copy.connection() as db:
            db.exec_driver_sql("SELECT nextval('checkpoint_no')")
    with pytest.raises((ValueError, RuntimeError)):
        work.rollback("PRESERVE-AND-RECONCILE")
    assert work.fence.blocked() and work.mark.exists()
    assert work.vault.open(work.delta)["report"] == after
    with source.connection() as db:
        if fault == "health":
            assert version(db) == "0005"
        else:
            assert audit(db, "0008") == after


def test_clone_diff_aborts_before_migration(pair, monkeypatch):
    import m1_window
    from m1_audit import audit

    work = window(pair)
    source, copy = pair
    with source.connection() as db:
        before = audit(db, "0005")
    replay = m1_window.restore

    def altered(db, *args):
        replay(db, *args)
        db.exec_driver_sql("REVOKE SELECT ON tasks FROM ot196_worker")

    monkeypatch.setattr(m1_window, "restore", altered)
    with pytest.raises(ValueError):
        work.apply(assets())
    assert work.fence.blocked() and work.base.exists() and not work.mark.exists()
    with source.connection() as db:
        assert audit(db, "0005") == before


def test_wrong_version_and_unknown_writes_stop_before_mutation(pair, monkeypatch):
    import m1_pg
    from m1_audit import audit
    from m1_window import settled

    source, _ = pair
    work = window(pair)
    with monkeypatch.context() as patch:
        patch.setattr(
            m1_pg, "binary", lambda *a, **k: b"pg_controldata (PostgreSQL) 16.15\n"
        )
        with pytest.raises(ValueError):
            work.apply(assets())
    with source.connection() as db:
        before = audit(db, "0005")
        real = db.exec_driver_sql

        def wrong_version(statement, *a, **kw):
            return real(
                statement.replace("current_setting('server_version_num')", "'160015'"),
                *a,
                **kw,
            )

        with monkeypatch.context() as patch:
            patch.setattr(db, "exec_driver_sql", wrong_version)
            with pytest.raises(ValueError):
                source.identity(db)
        with db.begin_nested() as part:
            db.exec_driver_sql("UPDATE task_runs SET status='STOP_UNKNOWN'")
            with pytest.raises(ValueError):
                settled(db)
            part.rollback()
    for path in (
        source.root / "src/orchestrail_v2/api/app.py",
        work.bundle / "uv.lock",
    ):
        prior = path.read_bytes()
        path.write_bytes(b"tamper")
        if path.parent == work.bundle:
            with pytest.raises(ValueError):
                work.apply(assets())
        else:
            from m1_release import capture

            with pytest.raises(ValueError):
                capture(source, legacy=True)
        path.write_bytes(prior)
    with pytest.raises(ValueError):
        work.apply("0" * 64)
    assert not work.fence.flag.exists() and not work.base.exists()
    with source.connection() as db:
        assert audit(db, "0005") == before


def test_launch_fence_order_is_persistent_and_label_scoped(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import m1_window

    calls = []
    disabled, live = set(), set(m1_window.WRITERS)
    target = SimpleNamespace(drill=False, run=tmp_path.resolve())
    target.run.chmod(0o700)
    fence = m1_window.Fence(target)

    def dispatch(action, label):
        calls.append((action, label))
        if action == "print-disabled":
            assert label == fence.domain
            status = "\n".join(
                f'"{m1_window.PREFIX}{name}" => disabled' for name in disabled
            )
            return SimpleNamespace(returncode=0, stdout=status.encode())
        name = label.removeprefix(fence.domain + "/" + m1_window.PREFIX)
        assert name in (*m1_window.WRITERS, "db")
        if name == "db":
            assert action == "print"
            return SimpleNamespace(returncode=0, stdout=b"state = running")
        if action == "disable":
            disabled.add(name)
        elif action == "bootout":
            assert name in disabled
            live.remove(name)
        elif action == "print":
            return SimpleNamespace(returncode=0 if name in live else 113)
        else:
            pytest.fail("unexpected launch action")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(m1_window, "launch", dispatch)
    fence.freeze()
    assert not live and fence.blocked()
    assert [
        label.rsplit(".", 1)[1] for action, label in calls if action == "bootout"
    ] == ["web", "worker", "api", "review", "issuer"]
    live.add("worker")
    with pytest.raises(ValueError):
        fence.blocked()

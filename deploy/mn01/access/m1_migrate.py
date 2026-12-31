"""Run only the three approved Alembic revisions on an already verified transaction."""

import hashlib
import json
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from injection import require
from m1_audit import audit, version, width

MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"


def increment(db, target):
    scripts = ScriptDirectory(str(MIGRATIONS))
    script = scripts.get_revision(target)
    require(target in ("0006", "0007", "0008") and script.down_revision == version(db))
    context = MigrationContext.configure(db)
    with Operations.context(context):
        script.module.upgrade()
    context.stamp(scripts, target)
    require(version(db) == target)
    width(db, 240 if target == "0008" else 64)


def original(db, columns):
    digest = hashlib.sha256()
    for name, fields in sorted(columns.items()):
        if name == "alembic_version":
            continue
        for value in db.exec_driver_sql(
            f'SELECT row_to_json(x)::text AS r FROM (SELECT {fields} FROM "{name}") x ORDER BY r'
        ).scalars():
            digest.update(value.encode() + b"\x00")
    return digest.digest()


def demo(db):
    return json.loads(
        db.exec_driver_sql(
            "SELECT repos_json FROM projects WHERE id='mall-core'"
        ).scalar_one()
    )


def upgrade(db, before):
    require(audit(db, "0005") == before)
    columns = dict(
        db.exec_driver_sql("""SELECT table_name,string_agg(quote_ident(column_name),
        ',' ORDER BY ordinal_position) FROM information_schema.columns
        WHERE table_schema='public' AND (table_name,column_name)<>('projects','repos_json')
        GROUP BY table_name""").all()
    )
    data = original(db, columns)
    rows = demo(db)
    require(
        rows
        and not db.exec_driver_sql("""SELECT EXISTS (
        SELECT FROM projects WHERE id<>'mall-core'
        OR admission->>'real_delivery_allowed'='true')""").scalar_one()
    )
    increment(db, "0006")
    require(
        not db.exec_driver_sql("""SELECT EXISTS (
        SELECT FROM task_runs WHERE dispatch_mode<>'LOCAL_TICK'
        UNION ALL SELECT FROM tasks t WHERE execution_node_id IS DISTINCT FROM
            (SELECT node_id FROM task_runs WHERE id=t.active_run_id AND node_id<>'CONTROL_ONLY')
        UNION ALL SELECT FROM task_revisions v WHERE execution_node_id IS DISTINCT FROM
            (SELECT node_id FROM task_runs WHERE revision_id=v.id AND node_id<>'CONTROL_ONLY'
             ORDER BY run_no DESC LIMIT 1))""").scalar_one()
    )
    db.exec_driver_sql(
        "GRANT SELECT,INSERT,DELETE ON node_nonces TO ot196_api,ot196_worker"
    )
    increment(db, "0007")
    for old, new in zip(rows, demo(db), strict=True):
        require(
            old.items() <= new.items()
            and new["workspace_kind"] == "SANDBOX_TEMPLATE"
            and new["default_target_branch"] == old["target_branch"]
            and new["node_selector"] == old["node"]
        )
    increment(db, "0008")
    for statement in (
        "CREATE ROLE ot196_review LOGIN",
        "GRANT CONNECT ON DATABASE ot196 TO ot196_review",
        "CREATE UNIQUE INDEX one_role_196 ON project_roles (user_id,project_id)",
        "GRANT SELECT ON sessions,users,projects,project_roles,tasks,artifacts TO ot196_review",
        "GRANT INSERT ON control_audit TO ot196_review",
        "GRANT UPDATE(id) ON artifacts TO ot196_review",
        """CREATE TRIGGER readonly_review BEFORE UPDATE ON artifacts FOR EACH ROW
           WHEN (current_user='ot196_review') EXECUTE FUNCTION freeze_membership()""",
    ):
        db.exec_driver_sql(statement)
    require(original(db, columns) == data)
    require(audit(db, "0008")["counts"] == dict(before["counts"], node_nonces=0))


def restore(db, target, archive, before):
    if target.restore:
        from m1_pg import blank

        blank(db)
        db.exec_driver_sql("CREATE ROLE ot196_api LOGIN")
        db.exec_driver_sql("CREATE ROLE ot196_worker LOGIN")
        db.exec_driver_sql("REVOKE ALL ON DATABASE ot196 FROM PUBLIC")
        db.exec_driver_sql("GRANT CONNECT ON DATABASE ot196 TO ot196_api,ot196_worker")
    else:
        # No intermediate empty database is ever committed. A rollback failure
        # anywhere through the final audit aborts this entire transaction.
        require(version(db) == "0008")
        db.exec_driver_sql("DROP SCHEMA public CASCADE")
        db.exec_driver_sql("CREATE SCHEMA public AUTHORIZATION pg_database_owner")
        db.exec_driver_sql("GRANT USAGE ON SCHEMA public TO PUBLIC")
        db.exec_driver_sql("REVOKE CONNECT ON DATABASE ot196 FROM ot196_review")
        db.exec_driver_sql("DROP ROLE ot196_review")
    target.replay(db, archive)
    require(audit(db, "0005") == before)

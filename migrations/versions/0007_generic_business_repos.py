"""Extend the existing repository registry without introducing a second writer."""

import json

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"


def columns():
    yield "execution_nodes", sa.Column("os_family", sa.String(12))
    yield "execution_nodes", sa.Column("supported_projects", sa.JSON)
    yield "task_runs", sa.Column("workspace_snapshot", sa.JSON)
    yield "test_service_leases", sa.Column("workspace_metadata", sa.JSON)


def backfill(undo=False):
    projects = sa.table("projects", sa.column("id"), sa.column("repos_json"))
    db = op.get_bind()
    where = projects.c.id == "mall-core"
    raw = db.scalar(sa.select(projects.c.repos_json).where(where))
    if not raw:
        return
    rows = json.loads(raw)
    for row in rows:
        if undo:
            if row.get("workspace_kind") == "SANDBOX_TEMPLATE":
                for field in (
                    "display_name",
                    "remote_origin",
                    "project_path",
                    "gitlab_project_id",
                    "repo_role",
                    "node_selector",
                    "default_target_branch",
                    "workspace_kind",
                ):
                    row.pop(field, None)
        elif "workspace_kind" not in row:
            row.update(
                display_name=row["repo_key"],
                remote_origin=None,
                project_path=None,
                gitlab_project_id=None,
                default_target_branch=row["target_branch"],
                repo_role="INTEGRATION_ONLY"
                if row["status"] == "INTEGRATION_ONLY"
                else "MODIFIABLE",
                node_selector=row["node"],
                workspace_kind="SANDBOX_TEMPLATE",
            )
    db.execute(
        projects.update().where(where).values(repos_json=json.dumps(rows, ensure_ascii=False))
    )


def upgrade():
    for table, column in columns():
        op.add_column(table, column)
    backfill()


def downgrade():
    backfill(undo=True)
    for table, column in reversed(list(columns())):
        op.drop_column(table, column.name)

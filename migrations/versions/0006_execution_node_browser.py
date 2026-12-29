"""Add independent nodes without replacing tables referenced by live revisions."""

from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"


def columns():
    node = "execution_nodes"
    for field, size, default in (
        ("org_id", 64, None),
        ("deployment_mode", 24, "LOCAL_ISOLATED"),
        ("status", 16, "ONLINE"),
        ("temporal_task_queue", 96, None),
        ("preview_proxy_endpoint", 256, None),
    ):
        yield (
            node,
            sa.Column(
                field, sa.String(size), nullable=default is None, server_default=default
            ),
        )
    for field in ("draining", "docker_ready"):
        yield (
            node,
            sa.Column(field, sa.Boolean, nullable=False, server_default=sa.false()),
        )
    for field in ("browser_runners", "active_lease_ids"):
        yield node, sa.Column(field, sa.JSON, nullable=False, server_default="[]")
    for field, default in (("max_concurrency", "1"), ("active_runs", "0")):
        yield node, sa.Column(field, sa.Integer, nullable=False, server_default=default)
    for table in ("tasks", "task_revisions", "task_runs"):
        yield (
            table,
            sa.Column(
                "browser_runner",
                sa.String(32),
                nullable=False,
                server_default="playwright_chromium",
            ),
        )
        yield table, sa.Column("browser_profile_policy", sa.String(32))
        if table != "task_runs":
            yield table, sa.Column("execution_node_id", sa.String(64))
    yield (
        "task_runs",
        sa.Column(
            "dispatch_mode", sa.String(16), nullable=False, server_default="LOCAL_TICK"
        ),
    )
    yield "task_runs", sa.Column("workflow_id", sa.String(128))
    yield "task_runs", sa.Column("temporal_namespace", sa.String(64))
    yield "task_runs", sa.Column("last_dispatched_at", sa.DateTime(timezone=True))
    yield "task_runs", sa.Column("last_node_error", sa.JSON)
    yield "task_runs", sa.Column("last_browser_error", sa.JSON)
    yield "outbox_commands", sa.Column("consumed_at", sa.DateTime(timezone=True))


def freeze(undo=False):
    if op.get_bind().dialect.name != "postgresql":
        return
    name = "freeze_browser_selection"
    if undo:
        op.execute(f"DROP TRIGGER {name} ON task_revisions")
    else:
        op.execute(f"""CREATE TRIGGER {name} BEFORE UPDATE ON task_revisions FOR EACH ROW
          WHEN (OLD.pinned_policy_release_id <> '' AND (
          OLD.browser_runner IS DISTINCT FROM NEW.browser_runner OR
          OLD.browser_profile_policy IS DISTINCT FROM NEW.browser_profile_policy))
          EXECUTE FUNCTION wave0_immutable()""")


def upgrade():
    for table, column in columns():
        op.add_column(table, column)
    op.create_table(
        "node_nonces",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )
    for table, key in (("tasks", "active_run_id"), ("task_revisions", "id")):
        where = (
            "id = tasks.active_run_id"
            if key == "active_run_id"
            else "revision_id = task_revisions.id"
        )
        op.execute(f"""UPDATE {table} SET execution_node_id = (
            SELECT node_id FROM task_runs WHERE {where} AND node_id <> 'CONTROL_ONLY'
            ORDER BY run_no DESC LIMIT 1)""")
    freeze()


def downgrade():
    freeze(undo=True)
    op.drop_table("node_nonces")
    for table, column in reversed(list(columns())):
        op.drop_column(table, column.name)

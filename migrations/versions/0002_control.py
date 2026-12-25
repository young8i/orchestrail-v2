"""Draft lifecycle, approvals and append-only snapshots."""

from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"

columns = {
    "projects": {"admission": sa.JSON()},
    "tasks": {"next_draft": sa.JSON(), "review_required": sa.Boolean()},
    "task_revisions": {
        "workflow_release_id": sa.String(64),
        "delivery_mode": sa.String(16),
    },
    "task_runs": {
        "approved_plan_id": sa.String(64),
        "testing_started_at": sa.DateTime(timezone=True),
    },
    "decisions": {"resolution": sa.JSON()},
    "plan_versions": {"snapshot": sa.JSON()},
}


def upgrade():
    for table, fields in columns.items():
        for name, kind in fields.items():
            op.add_column(table, sa.Column(name, kind))
    op.create_table(
        "budget_overrides",
        sa.Column("revision_id", sa.String(64), sa.ForeignKey("task_revisions.id"), primary_key=True),
        sa.Column("amount", sa.Numeric(16, 2), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
    )
    op.create_table(
        "control_audit",
        sa.Column("org_id", sa.String(128), primary_key=True),
        sa.Column("operation_id", sa.String(128), primary_key=True),
        sa.Column("actor_id", sa.String(64), nullable=False),
        sa.Column("project_id", sa.String(64)),
        sa.Column("task_id", sa.String(64)),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("record", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER freeze_revision ON task_revisions")
        op.execute("""CREATE TRIGGER freeze_revision BEFORE UPDATE ON task_revisions FOR EACH ROW
            WHEN (OLD.pinned_policy_release_id <> '' AND (
            OLD.goal IS DISTINCT FROM NEW.goal OR
            OLD.acceptance_criteria_json IS DISTINCT FROM NEW.acceptance_criteria_json OR
            OLD.source_refs_json::text IS DISTINCT FROM NEW.source_refs_json::text OR
            OLD.delivery_mode IS DISTINCT FROM NEW.delivery_mode OR
            OLD.workflow_release_id IS DISTINCT FROM NEW.workflow_release_id OR
            OLD.pinned_policy_release_id IS DISTINCT FROM NEW.pinned_policy_release_id))
            EXECUTE FUNCTION wave0_immutable()""")
        for table in ("policy_packs", "plan_versions", "control_audit"):
            op.execute(
                f"CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION wave0_immutable()"
            )


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        for table in ("policy_packs", "plan_versions", "control_audit"):
            op.execute(f"DROP TRIGGER append_only ON {table}")
        op.execute("DROP TRIGGER freeze_revision ON task_revisions")
        op.execute("""CREATE TRIGGER freeze_revision BEFORE UPDATE ON task_revisions FOR EACH ROW WHEN
        (OLD.goal IS DISTINCT FROM NEW.goal OR OLD.pinned_policy_release_id IS DISTINCT FROM NEW.pinned_policy_release_id)
        EXECUTE FUNCTION wave0_immutable()""")
    op.drop_table("budget_overrides")
    op.drop_table("control_audit")
    for table, fields in columns.items():
        for name in fields:
            op.drop_column(table, name)

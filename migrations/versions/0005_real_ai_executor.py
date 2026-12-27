"""Durable AI reservations and redacted usage."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table(
        "ai_usage_ledger",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("org_id", sa.String(128), nullable=False),
        *[
            sa.Column(
                k + "_id", sa.String(64), sa.ForeignKey(table + ".id"), nullable=False
            )
            for k, table in (
                ("task", "tasks"),
                ("revision", "task_revisions"),
                ("run", "task_runs"),
            )
        ],
        *[
            sa.Column(k, sa.Integer, nullable=False)
            for k in ("step_no", "input_tokens", "output_tokens")
        ],
        *[
            sa.Column(k, sa.String(32), nullable=False)
            for k in ("executor_mode", "role_profile", "isolation_mode", "status")
        ],
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False),
        sa.Column("cost_estimated", sa.Boolean, nullable=False),
        sa.Column("error_code", sa.String(64)),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("sanitized_trace_steps", sa.JSON, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "step_no"),
    )
    op.create_index("ix_ai_usage_ledger_task_id", "ai_usage_ledger", ["task_id"])


def downgrade():
    op.drop_table("ai_usage_ledger")

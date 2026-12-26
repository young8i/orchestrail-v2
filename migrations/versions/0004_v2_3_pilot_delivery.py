"""Local pilot ledger, lifecycle and durable notifications."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"


def upgrade():
    with op.batch_alter_table("delivery_attempts") as b:
        b.alter_column("effect_key", existing_type=sa.String(128), type_=sa.String(512))
    with op.batch_alter_table("deliveries") as b:
        b.drop_constraint("zero_remote", type_="check")
        b.create_check_constraint(
            "ck_delivery_mode_guard",
            "mode='REAL' OR (mode='SIMULATION' AND real_remote_writes=0 AND NOT can_enter_acceptance)",
        )
        b.add_column(sa.Column("status", sa.String(48)))
        b.add_column(sa.Column("context", sa.JSON()))
    op.add_column("task_timeline_events", sa.Column("notice", sa.JSON()))
    op.create_table(
        "pilot_records",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("task_id", sa.String(64), sa.ForeignKey("tasks.id"), nullable=False),
        sa.Column("kind", sa.String(48), nullable=False),
        sa.Column("created", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )


def downgrade():
    with op.batch_alter_table("delivery_attempts") as b:
        b.alter_column("effect_key", existing_type=sa.String(512), type_=sa.String(128))
    # Fail closed if a live REAL ledger cannot satisfy the legacy invariant.
    with op.batch_alter_table("deliveries") as b:
        b.drop_constraint("ck_delivery_mode_guard", type_="check")
        b.create_check_constraint(
            "zero_remote", "real_remote_writes=0 AND NOT can_enter_acceptance"
        )
        b.drop_column("status")
        b.drop_column("context")
    op.drop_table("pilot_records")
    op.drop_column("task_timeline_events", "notice")

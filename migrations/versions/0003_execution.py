"""Durable activity checkpoints and isolated delivery invariants."""

from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    op.create_table(
        "executions",
        sa.Column("run_id", sa.String(64), sa.ForeignKey("task_runs.id"), primary_key=True),
        sa.Column("phase", sa.String(64), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
    )
    op.create_table(
        "execution_nodes",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("capabilities", sa.JSON(), nullable=False),
        sa.Column("heartbeat", sa.DateTime(timezone=True), nullable=False),
    )
    for field in ("round_no", "ac_id"):
        op.add_column(
            "artifacts", sa.Column(field, sa.Integer() if field == "round_no" else sa.String(64))
        )
    with op.batch_alter_table("deliveries") as batch:
        batch.add_column(
            sa.Column("real_remote_writes", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column(
                "can_enter_acceptance", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch.create_check_constraint(
            "zero_remote", "real_remote_writes=0 AND NOT can_enter_acceptance"
        )


def downgrade():
    with op.batch_alter_table("deliveries") as batch:
        batch.drop_constraint("zero_remote", type_="check")
        batch.drop_column("can_enter_acceptance")
        batch.drop_column("real_remote_writes")
    op.drop_column("artifacts", "ac_id")
    op.drop_column("artifacts", "round_no")
    op.drop_table("execution_nodes")
    op.drop_table("executions")

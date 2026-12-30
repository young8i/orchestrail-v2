"""Keep the complete target branch accepted by the repository registry."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
TABLE = "delivery_repositories"


def resize(before, after):
    # SQLite requires a table copy. Batch reflection omits unnamed CHECKs.
    constraints = ()
    if op.get_bind().dialect.name == "sqlite":
        constraints = (
            sa.CheckConstraint("action_kind IN ('CREATE_MR','UPDATE_MR','PLANNED_NOOP')"),
        )
    with op.batch_alter_table(TABLE, table_args=constraints) as batch:
        batch.alter_column(
            "target_branch",
            existing_type=sa.String(before),
            type_=sa.String(after),
            existing_nullable=False,
        )


def upgrade():
    resize(64, 240)


def downgrade():
    db = op.get_bind()
    # No concurrent insert may slip in between checking the data and narrowing it.
    if db.dialect.name == "postgresql":
        db.execute(sa.text("LOCK TABLE delivery_repositories IN ACCESS EXCLUSIVE MODE"))
    elif db.dialect.name == "sqlite" and not db.connection.driver_connection.in_transaction:
        db.exec_driver_sql("BEGIN IMMEDIATE")
    if db.scalar(
        sa.text("SELECT 1 FROM delivery_repositories WHERE length(target_branch) > 64 LIMIT 1")
    ):
        raise RuntimeError("Cannot downgrade: delivery target branch exceeds 64 characters")
    resize(240, 64)

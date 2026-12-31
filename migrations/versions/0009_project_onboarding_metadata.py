"""Non-sensitive project governance metadata. Keep older installations reversible."""

from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"
SLOT = "_orchestrail_onboarding_0009"
projects = sa.table(
    "projects", sa.column("id", sa.String()), sa.column("admission", sa.JSON()),
    sa.column("onboarding", sa.JSON(none_as_null=True)),
)


def upgrade():
    op.add_column("projects", sa.Column("onboarding", sa.JSON(), nullable=True))
    db = op.get_bind()
    for row in db.execute(sa.select(projects.c.id, projects.c.admission)).all():
        if isinstance(row.admission, dict) and SLOT in row.admission:
            data = dict(row.admission)
            backup = data.pop(SLOT)
            if not isinstance(backup, dict) or set(backup) != {"metadata", "was_null"}:
                raise RuntimeError("reserved admission key in use")
            db.execute(projects.update().where(projects.c.id == row.id).values(
                onboarding=backup["metadata"],
                admission=sa.null() if backup["was_null"] and not data else data,
            ))


def downgrade():
    db = op.get_bind()
    if db.dialect.name == "postgresql":
        db.execute(sa.text("LOCK TABLE projects IN ACCESS EXCLUSIVE MODE"))
    elif db.dialect.name == "sqlite" and not db.connection.driver_connection.in_transaction:
        db.exec_driver_sql("BEGIN IMMEDIATE")
    # Save the same redacted metadata in the existing JSON extension point.
    # No table copy (SQLite table copies can damage foreign keys and triggers).
    for row in db.execute(sa.select(projects).where(projects.c.onboarding.is_not(None))).all():
        data = dict(row.admission or {})
        if SLOT in data:
            raise RuntimeError("reserved admission key in use")
        data[SLOT] = dict(metadata=row.onboarding, was_null=row.admission is None)
        db.execute(projects.update().where(projects.c.id == row.id).values(admission=data))
    op.drop_column("projects", "onboarding")

"""Atomic compare-and-swap primitives. The caller owns the transaction."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from .models import TaskRow, utcnow


class StaleStateVersion(Exception):
    def __init__(self, expected, current):
        self.details = {"expected_state_version": expected, "current_state_version": current}
        super().__init__("STALE_STATE_VERSION")


def advance_state(db: Session, task_id: str, expected: int) -> int:
    version = db.scalar(
        update(TaskRow)
        .where(TaskRow.id == task_id, TaskRow.state_version == expected)
        .values(state_version=TaskRow.state_version + 1, updated_at=utcnow())
        .returning(TaskRow.state_version)
    )
    if version is None:
        raise StaleStateVersion(
            expected, db.scalar(select(TaskRow.state_version).where(TaskRow.id == task_id))
        )
    return version

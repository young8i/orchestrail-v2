from sqlalchemy import select

from ..api.control import check_halt, event
from ..api.errors import fail
from ..persistence import models as m
from . import registry
from .state import COMMANDS


def recover(w, run, x):
    db, t = w.db, w.task
    if run.node_id != "CONTROL_ONLY" and not registry.live(db, run):
        fail(
            503,
            "EXECUTION_NODE_OFFLINE",
            **registry.offline(run.node_id, db.get(m.Node, run.node_id), run.id),
        )
    if not run.last_node_error and not run.last_browser_error:
        return False
    check_halt(db, w.project)
    if t.review_required or run.status not in (
        "PLANNING",
        "WAITING_PLAN",
        "RUNNING",
        "PAUSED",
    ):
        fail(409, "ACTIVE_RUN_CONFLICT")
    if run.last_node_error:
        if run.last_node_error["code"] == "TEMPORAL_DISPATCH_FAILED":
            cmd = db.scalar(
                select(m.OutboxRow)
                .where(
                    m.OutboxRow.run_id == run.id,
                    m.OutboxRow.command_key == run.last_node_error["command_key"],
                    m.OutboxRow.command_type.in_(COMMANDS),
                    m.OutboxRow.dispatch_status == "DISPATCHING",
                )
                .with_for_update()
            )
            if not cmd:
                fail(409, "ACTIVE_RUN_CONFLICT")
            # Keep the external hand-off fence. The relay reuses the existing key.
        run.last_node_error = None
        event(db, t, "原节点恢复执行")
        return True
    if not x or x.phase != "ENV_INTERRUPTED":
        fail(409, "ACTIVE_RUN_CONFLICT")
    from ..api.engine import transition

    run.attempt_fence_token += 1
    block = run.last_browser_error
    run.last_browser_error = None
    transition(db, t, x, "TEST", browser_resume=block)
    return True

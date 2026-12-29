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


def reserve_reopen(w, revision, run):
    """Wake a completed workflow only for an authorized original-revision reopen."""
    if run.dispatch_mode != "TEMPORAL":
        return
    if (
        registry.mode() != "TEMPORAL"
        or registry.project_node(w.project) != run.node_id
        or run.last_browser_error
        or run.browser_runner != revision.browser_runner
    ):
        fail(409, "ACTIVE_RUN_CONFLICT")
    binding = registry.reserve(w, revision)
    if binding["temporal_namespace"] != run.temporal_namespace:
        fail(409, "ACTIVE_RUN_CONFLICT")


def reopen(w, run, record):
    if run.dispatch_mode != "TEMPORAL":
        return
    from ..api.control import enqueue

    # The previous workflow may have already observed terminal state. The
    # reopened attempt may not advance before a new SignalWithStart receipt.
    run.workflow_id = run.workflow_exec_id = run.last_dispatched_at = None
    run.last_node_error = None
    enqueue(
        w.db, w.task, "NODE_REOPEN", reopen_id=record, fence=run.attempt_fence_token
    )


def authorized_wake(db, task, run, cmd):
    record = db.get(m.PilotRecord, cmd.payload_json["reopen_id"])
    return (
        run.dispatch_mode == "TEMPORAL"
        and run.workflow_id is None
        and run.attempt_fence_token == cmd.payload_json.get("fence")
        and record
        and record.task_id == task.id
        and record.kind == "REOPEN"
        and record.data["old_revision"] == run.revision_id
        and record.data["details"]["reopen_mode"] == "FIX_ORIGINAL_REVISION"
    )

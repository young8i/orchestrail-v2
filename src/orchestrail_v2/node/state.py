"""Safe async error snapshots. HTTP clients may also request the blocking status."""

from sqlalchemy import select
from ..api.control import as_utc
from ..api.errors import fail, MESSAGES, BLOCKS
from ..persistence import models as m
from . import registry as reg

COMMANDS = ("NODE_REOPEN", "PLAN", "DEVELOP", "STEPS_CONFIRM", "STEPS_CANCEL")


def error(code, *, retryable=None, **details):
    lost = code == "EGO_LITE_USER_TAKEOVER" and (
        retryable is False or details.get("reason") in ("HANDLE_LOST", "HANDLE_EXPIRED")
    )
    return dict(
        code=code,
        message="请保留现场并联系维护者" if lost else MESSAGES[code],
        retryable=not lost and BLOCKS[code] != 422,
        counts_against_fix_limit=False,
        occurred_at=m.utcnow().isoformat(),
        **details,
    )


def raise_block(block):
    code = block["code"]
    fields = {
        "EXECUTION_NODE_OFFLINE": (
            "node_id",
            "run_id",
            "last_heartbeat_at",
            "safe_stop_available",
        ),
        "REAL_REPO_MIRROR_UNAVAILABLE": ("node_id", "project_id", "repo_key", "reason"),
        "REPO_TARGET_BRANCH_INVALID": ("project_id", "repo_key", "reason"),
        "TEMPORAL_DISPATCH_FAILED": ("command_key", "task_queue", "outbox_status"),
        "EGO_LITE_UNAVAILABLE": ("runner_mode", "reason", "mcp_fallback_hint"),
        "EGO_LITE_PROFILE_LOCKED": ("profile_policy", "locked_by_hint"),
        "EGO_LITE_USER_TAKEOVER": (
            "task_space_name",
            "profile_policy",
            "interrupted_ac_id",
            "auto_retry_suppressed",
        ),
    }
    fail(
        BLOCKS[code],
        code,
        message=block["message"],
        retryable=block["retryable"],
        **{key: block[key] for key in fields.get(code, ()) if key in block},
    )


def notification(db, t):
    if not t.active_run_id:
        return None
    run = db.get(m.TaskRunRow, t.active_run_id)
    if not run or run.node_id == "CONTROL_ONLY":
        return None
    if run.dispatch_mode == "LOCAL_TICK" and run.browser_runner == reg.PLAY:
        # Existing offline timelines have no independent registration events.
        return None
    n = db.get(m.Node, run.node_id)
    if not n or n.org_id not in (None, t.org_id):
        return None
    return dict(
        run_id=run.id,
        node_id=n.id,
        node_status=reg.status(n),
        dispatch_mode=run.dispatch_mode,
        browser_runner_mode=run.browser_runner,
        phase=t.stage_label,
        state_version=t.state_version,
        # Private version for dispatch changes that don't advance business state.
        _version=[(run.last_node_error or {}).get("code"), str(run.last_dispatched_at)],
    )


def projection(db, t, run, result, owner, raise_on_block):
    n = db.get(m.Node, run.node_id) if run.node_id != "CONTROL_ONLY" else None
    if n and n.org_id not in (None, t.org_id):
        n = None
    if run.workspace_snapshot:
        result.pop("workspaces", None)
    node_error = run.last_node_error
    if run.node_id != "CONTROL_ONLY" and reg.status(n) == "OFFLINE":
        node_error = error(
            "EXECUTION_NODE_OFFLINE", **reg.offline(run.node_id, n, run.id)
        )
    if owner and raise_on_block and (node_error or run.last_browser_error):
        raise_block(node_error or run.last_browser_error)
    if owner and raise_on_block and t.stage_label == "ENV_INTERRUPTED":
        execution = db.get(m.Execution, run.id)
        reports = execution.data["reports"] if execution else []
        steps = reports[-1].get("command_steps") if reports else None
        if steps and steps[-1]["status"] in {"ENV_COMMAND_ERROR", "COMMAND_TIMEOUT", "COMMAND_NOT_ALLOWED"}:
            step = steps[-1]
            code = step["status"]
            details = dict(repo_key=step["repo_key"], slot=step["slot"], reason=code,
                           exit_code=step["exit_code"], log_artifact_id=step["log_artifact_id"])
            if code == "COMMAND_TIMEOUT":
                details["timeout_seconds"] = execution.data["last_timeout"]
            fail(BLOCKS[code], code, **details)
    cmd = m.OutboxRow
    outstanding = db.scalar(
        select(cmd).where(
            cmd.run_id == run.id,
            cmd.command_type.in_(COMMANDS),
            cmd.dispatch_status.in_(("PENDING", "DISPATCHING")),
        )
    )
    temporal = dict(
        dispatch_mode=run.dispatch_mode,
        namespace=run.temporal_namespace,
        task_queue=n.temporal_task_queue if n else None,
        workflow_id=run.workflow_id,
        workflow_run_id=run.workflow_exec_id if run.workflow_id else None,
        outbox_status=outstanding.dispatch_status if outstanding else "ACKED",
        last_dispatched_at=as_utc(run.last_dispatched_at)
        if run.last_dispatched_at
        else None,
    )
    result.update(
        node_id=run.node_id if run.node_id != "CONTROL_ONLY" else None,
        node_status=reg.status(n) if run.node_id != "CONTROL_ONLY" else None,
        temporal_dispatch=temporal,
        browser_runner_mode=run.browser_runner,
        browser_profile_policy=run.browser_profile_policy,
        last_node_error=node_error,
        last_browser_error=run.last_browser_error,
    )
    if run.last_browser_error and not run.last_browser_error.get("retryable", True):
        result["available_actions"] = ["CANCEL"] if owner else []
    if run.status == "STOP_UNKNOWN":
        result.update(phase=run.status, available_actions=[])
    if n:
        result["node_online"] = reg.live(db, run)
    if (
        owner
        and node_error
        and not t.review_required
        and run.status in ("RUNNING", "PLANNING", "WAITING_PLAN", "PAUSED")
    ):
        result["available_actions"] = ["RETRY", "CANCEL"]

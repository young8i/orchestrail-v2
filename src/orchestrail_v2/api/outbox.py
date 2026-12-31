"""Local receipts are atomic. Persist a fence before any external hand-off. Wave 2 consumers must deduplicate by command_key."""

from typing import Protocol

from fastapi import HTTPException
from sqlalchemy import select, text

from orchestrail_v2.persistence import models as m

from .control import expired, gate, halts, owner_access
from .governance import WORKFLOWS
from ..ai.runtime import claim, execute
from ..ai.port import PlannerProfile
import json
import time
from ..workspace import planning
from .tasks import repos


class Receiver(Protocol):
    def accept(self, command_key: str, kind: str, payload: dict) -> dict:
        """Durably accept an intent, never a grant to write. Return the same receipt on retries."""


_PREPARED = object()
LOCAL = object()
NODE_ACTIVITY = object()
_WAIT_FOR_RECEIPT = object()


def dispatch(factory, command_id, receiver: Receiver | None = None):
    result = _dispatch(
        factory,
        command_id,
        receiver,
        prepare=receiver not in (None, LOCAL, NODE_ACTIVITY),
    )
    if result is _PREPARED:
        # Re-read live permissions, halt and bindings after committing the fence.
        result = _dispatch(factory, command_id, receiver, prepare=False)
        if isinstance(result, dict) and result.get("code") == "TEMPORAL_DISPATCH_FAILED":
            from ..node.state import raise_block
            raise_block(result)
        return result
    if result is _WAIT_FOR_RECEIPT:
        # Preserve the synchronous offline receipt contract without holding a lock.
        for _ in range(100):
            time.sleep(0.01)
            with factory() as db:
                row = db.get(m.OutboxRow, command_id)
                if row.dispatch_status != "PENDING":
                    return row.ack_receipt_json
        return
    return execute(factory, result)


def _dispatch(factory, command_id, receiver, *, prepare):
    with factory.begin() as db:
        if db.bind.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        c = m.OutboxRow
        task = m.TaskRow
        row = db.execute(
            select(task.org_id, task.project_id, task.id)
            .join(c, c.task_id == task.id)
            .where(c.id == command_id)
        ).one()
        gate(db, row.org_id)
        p = db.get(m.ProjectRow, row.project_id, with_for_update={"read": True})
        t = db.get(task, row.id, with_for_update=True)
        cmd = db.get(c, command_id, with_for_update=True)
        consuming = receiver is NODE_ACTIVITY
        local = receiver is LOCAL or consuming
        if consuming:
            if cmd.consumed_at or cmd.dispatch_status != "ACKED":
                return
        elif cmd.dispatch_status == "DISPATCHING" and (receiver is None or local):
            return
        elif cmd.dispatch_status not in ("PENDING", "DISPATCHING"):
            return cmd.ack_receipt_json
        if (
            cmd.run_id != t.active_run_id
            or cmd.payload_json["revision_id"] != t.current_revision_id
        ):
            cmd.dispatch_status = "CANCELLED"
            return
        if (
            halts(db, p)
            or t.review_required
            or p.readiness_status != "READY"
            or (p.admission or {}).get("read_allowed", True) is not True
        ):
            return
        try:
            owner_access(db, dict(id=t.owner_user_id, org_id=t.org_id), t)
        except HTTPException as exc:
            if exc.status_code == 403:
                return
            raise
        revision = db.get(m.TaskRevisionRow, t.current_revision_id)
        workflow = WORKFLOWS.get(revision.workflow_release_id)
        # A wake only resumes the bound worker. It is never a release command
        # and grants no authority to modify a repository or consume an activity.
        wake = cmd.command_type == "NODE_REOPEN" and getattr(receiver, "temporal", False)
        pack = db.get(m.PolicyPackRow, revision.pinned_policy_release_id)
        if (
            not workflow
            or (not wake and cmd.command_type not in workflow.commands)
            or not pack
            or pack.project_id != p.id
        ):
            return
        run = db.get(m.TaskRunRow, cmd.run_id, with_for_update=True)
        if (
            run.status not in ("PLANNING", "RUNNING")
            or run.task_id != t.id
            or run.revision_id != t.current_revision_id
        ):
            return
        from ..node import registry
        from . import engine
        temporal = run.dispatch_mode == "TEMPORAL"
        scope = db.info.get("scope")
        if scope and (
            not scope.matches(t, p, run, revision)
            or not temporal or (consuming and scope.role != "node")
            or (not consuming and (scope.role != "relay" or not scope.allowed(
                db, dict(id=t.owner_user_id, org_id=t.org_id), p, "DEVELOPER")))
        ):
            return
        if wake:
            from ..node.recovery import authorized_wake
            if not authorized_wake(db, t, run, cmd):
                cmd.dispatch_status = "CANCELLED"
                return
        if consuming:
            if not (temporal and run.node_id == engine.NODE and engine.online(db, run)
                    and run.workflow_id == "run-" + run.id and not run.last_node_error):
                return
        elif temporal != bool(getattr(receiver, "temporal", False)):
            return
        elif temporal and not registry.live(db, run):
            return
        if cmd.payload_json.get("repo_baselines", repos(p)) != repos(p) and not (
            local and cmd.command_type == "DEVELOP"
        ):
            return
        if (cmd.command_type == "PLAN") != (run.status == "PLANNING"):
            return
        if cmd.command_type == "DEVELOP":
            decision = db.get(m.DecisionRow, cmd.payload_json["decision_id"])
            if (
                not decision
                or expired(decision.expires_at)
                or decision.owner_user_id != t.owner_user_id
                or decision.decision_type != "PLAN_CONFIRM"
                or decision.status != "RESOLVED"
                or decision.run_id != run.id
                or not decision.resolution
                or decision.resolution["action"] != "CONFIRM"
                or decision.target_ref != cmd.payload_json["plan_version_id"]
            ):
                return
        if local and cmd.command_type == "DEVELOP":
            plan = db.get(m.PlanVersionRow, decision.target_ref)
            if (
                not plan
                or plan.run_id != run.id
                or any(
                    cmd.payload_json.get(k) != plan.snapshot[k]
                    for k in ("confirmed_repos", "repo_baselines", "testcase_digest")
                )
            ):
                return
        if (
            cmd.command_type == "PLAN"
            and db.scalar(select(m.Usage.id).filter_by(run_id=run.id, status="RUNNING"))
            and receiver is not None
            and not local
        ):
            return
        if scope and not consuming and not scope.can_dispatch(
            db, t, p, run, revision, cmd.command_type
        ):
            return
        if prepare:
            cmd.dispatch_status = "DISPATCHING"
            return _PREPARED
        if scope and not run.workspace_snapshot:
            from ..node.state import error as blocked
            run.last_node_error = blocked("REAL_REPO_MIRROR_UNAVAILABLE",
                                          reason="INVALID_HANDOFF", node_id=run.node_id)
            return
        if temporal and run.workspace_snapshot and (
            consuming or cmd.command_type != "PLAN" or "staged" in run.workspace_snapshot
        ):
            from ..workspace.staging import renew, verify
            from ..node.state import error as blocked

            try:
                execution = db.get(m.Execution, run.id)
                if (scope and not consuming and cmd.command_type in ("PLAN", "DEVELOP")
                        and not execution):
                    renew(db, t, p, run, revision, cmd.command_type)
                verify(t, p, run, execution.data.get("commits") if execution else None,
                       db=db, execution=execution)
            except HTTPException:
                run.last_node_error = blocked("REAL_REPO_MIRROR_UNAVAILABLE",
                                              reason="INVALID_HANDOFF", node_id=run.node_id)
                return
        if cmd.command_type == "PLAN" and not consuming and run.workspace_snapshot:
            from ..infra.gitlab import stage_plan
            from ..node.state import error as snapshot
            from .errors import BLOCKS

            if run.last_node_error and run.last_node_error.get("code") != "TEMPORAL_DISPATCH_FAILED":
                return
            try:
                stage_plan(db, t, p, run, revision)
            except HTTPException as exc:
                code = exc.detail["code"]
                if code not in BLOCKS:
                    raise
                info = exc.detail["details"]
                run.last_node_error = snapshot(
                    code, project_id=p.id, node_id=run.node_id, repo_key=info.get("repo_key"),
                    reason=info.get("reason", info.get("policy_reason")),
                )
                return
        if local:
            from .engine import bind

            if cmd.command_type == "DEVELOP" and not bind(db, t, run, cmd, p):
                return
            receipt = cmd.ack_receipt_json if consuming else dict(
                command_key=cmd.command_key,
                workflow_exec_id=run.workflow_exec_id,
                real_remote_writes=0,
            )
        elif receiver is None:
            receipt = dict(
                command_key=cmd.command_key,
                mode="CONTROL_ONLY",
                business_code_writes=0,
                real_remote_writes=0,
            )
        elif temporal:
            from ..node.state import error

            try:
                receipt = receiver.accept(cmd.command_key, cmd.command_type, dict(
                    node_id=run.node_id, run_id=run.id, namespace=run.temporal_namespace,
                ))
                if receipt["command_key"] != cmd.command_key or not receipt["workflow_exec_id"]:
                    raise ValueError()
            except Exception:
                run.last_node_error = error("TEMPORAL_DISPATCH_FAILED", node_id=run.node_id,
                    command_key=cmd.command_key, task_queue=registry.queue(run.node_id),
                    outbox_status="DISPATCHING")
                return run.last_node_error
            run.workflow_id = "run-" + run.id
            run.workflow_exec_id = receipt["workflow_exec_id"]
            run.last_dispatched_at = m.utcnow()
            run.last_node_error = None
        else:
            receipt = receiver.accept(
                cmd.command_key,
                cmd.command_type,
                dict(
                    cmd.payload_json,
                    task_id=t.id,
                    run_id=run.id,
                    workflow_release_id=workflow.id,
                    pinned_policy_release_id=pack.id,
                    mandatory_checks=list(workflow.mandatory_checks),
                    optional_checks=pack.optional_checks_json,
                ),
            )
            if receipt.get("command_key") != cmd.command_key or not receipt.get("workflow_exec_id"):
                raise ValueError("Incorrect command receipt")
            run.workflow_exec_id = receipt["workflow_exec_id"]
        if cmd.command_type == "PLAN" and (local or receiver is None):
            if run.last_node_error:
                return
            keys = cmd.payload_json["repo_baselines"]
            pending = db.scalar(
                select(m.Usage.id).filter_by(
                    run_id=run.id, status="RUNNING", executor_mode="deterministic"
                )
            )
            if pending and receiver is None:
                from ..ai.ledger import stale

                if not stale(db.get(m.Usage, pending), 60):
                    return _WAIT_FOR_RECEIPT
            try:
                context = planning.context(p, run, keys, task=t)
            except HTTPException as error:
                from ..node.state import error as snapshot
                from .errors import BLOCKS

                code = error.detail["code"]
                if code not in BLOCKS:
                    raise
                info = error.detail["details"]
                run.last_node_error = snapshot(code, node_id=info.get("node_id", engine.NODE),
                                               project_id=p.id, repo_key=info.get("repo_key"),
                                               reason=info.get("reason"))
                return
            return claim(
                db,
                t,
                p,
                run,
                None,
                PlannerProfile,
                dict(
                    goal=revision.goal,
                    criteria=json.loads(revision.acceptance_criteria_json),
                    reason=cmd.payload_json.get("reason"),
                    **context,
                    target_repo_keys=(revision.source_refs_json or {}).get("target_repo_keys"),
                ),
                cmd,
                receipt,
            )
        if local or wake:
            cmd.consumed_at = m.utcnow()
        cmd.dispatch_status = "ACKED"
        cmd.ack_receipt_json = receipt
        return receipt


def drain(factory):
    with factory() as db:
        ids = db.scalars(
            select(m.OutboxRow.id).filter_by(dispatch_status="PENDING", command_type="PLAN")
        ).all()
    for identifier in ids:
        try:
            dispatch(factory, identifier)
        except HTTPException as exc:
            from ..ai.errors import STATUS
            from ..ai.port import FENCE

            if (
                not isinstance(exc.detail, dict)
                or exc.detail.get("code") not in STATUS
                or exc.detail.get("code") == FENCE
            ):
                raise


if __name__ == "__main__":
    from .app import app

    if not app.state.sandbox:
        raise SystemExit("Local planner requires sandbox mode")
    drain(app.state.session_factory)

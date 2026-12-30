from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import update

from orchestrail_v2.persistence import models as m

from . import engine as e
from . import inputs as i
from . import lab, wave2_types as wire
from .auth import get_current_actor
from .control import WRITE, Tx, check_halt, event, fingerprint, state, uid
from .errors import fail, responses
from .plans import active, invalid
from .tasks import repos, start

router = APIRouter(prefix="/v2", responses=WRITE)
Actor = Annotated[dict, Depends(get_current_actor)]


class Scope(i.Expected):
    repo_keys: list[i.Id] = Field(min_length=1)
    reason: i.Text


class Return(i.Expected):
    change_summary: i.Text
    remaining_notes: i.Text | None = None


class Operation(i.Expected):
    action: Literal[
        "PAUSE",
        "RESUME",
        "CANCEL",
        "REDO",
        "CLOSE_CANCELLED",
        "CLOSE_FAILED",
        "CLOSE_NOOP",
        "RETRY",
    ]
    reason: i.Text | None = None
    redo_notes: i.Text | None = None


class Verify(i.Input):
    no_external_write_verified: i.StrictBool = False
    termination_evidence_ref: str = Field("", max_length=128)
    verification_note: str = ""


class Item(i.Input):
    issue_id: i.Id
    facts: i.Text
    testcase_ref: i.Id
    rationale: i.Text


class Objection(i.Expected):
    items: list[Item] = Field(min_length=1)


def current(w, body, *phases):
    state(w.task, body.expected_state_version)
    r = active(w)
    x = w.db.get(m.Execution, r.id)
    if not x or r.status != "RUNNING" or (phases and x.phase not in phases):
        fail(
            409,
            "AGENT_STOP_PENDING"
            if x and x.phase == "STOPPING_AGENT_FOR_HANDOVER"
            else "ACTIVE_RUN_CONFLICT",
        )
    return r, x


def response(w, **fields):
    return dict(
        operation_id=w.key,
        state_version=w.task.state_version,
        stage=w.task.stage_label,
        **fields,
    )


@router.post("/tasks/{task_id}/repo-write-grants")
def grant(task_id: i.Id, body: Scope, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(
            w,
            body,
            "DEVELOP",
            "WRITE_GRANT_MISSING",
            "DELIVERING",
            "TEST",
            "FIX",
            "PREFLIGHT",
            "CHANGES_REQUESTED",
            "FIX_ROUNDS_EXHAUSTED",
        )
        if not set(body.repo_keys) <= set(x.data["keys"]) & repos(
            w.project
        ).keys() & e.rights(w.project, w.task, "write"):
            fail(422, "WRITE_GRANT_MISSING")
        for k in set(body.repo_keys):
            w.db.add(
                m.RepoWriteGrantRow(
                    id=uid(),
                    task_id=task_id,
                    revision_id=r.revision_id,
                    repo_key=k,
                    grant_scope="WRITE",
                    source_ref=w.key,
                    granted_at=m.utcnow(),
                    expires_at=m.utcnow() + timedelta(hours=24),
                )
            )
        w.db.flush()
        staged = {}
        if (
            w.db.info.get("stage_gitlab")
            and w.db.get(m.TaskRevisionRow, r.revision_id).delivery_mode == "REAL"
        ):
            from ..infra.gitlab import for_project, require_delivery

            check_halt(w.db, w.project)
            require_delivery(w, x.data["keys"])
            if not x.data.get("gitlab_heads") and e.writable(
                w.db, w.task, w.project, x, x.data["keys"]
            ):
                # Generic checkouts were already staged and frozen at PLAN.
                git = for_project(w.project, w.db.info["pilot"])
                try:
                    if x.data.get("real_git"):
                        git.check_checkout(w.project, r, x.data)
                    else:
                        for key in x.data["keys"]:
                            git.prepare(r.id, key, w.actor["id"])
                    staged["gitlab_heads"] = lab.snapshot(r.id, x.data["keys"])
                except Exception:
                    fail(422, "REAL_DELIVERY_NOT_ENABLED", missing_items=["gitlab_baseline"])
        phase = (
            x.data["resume"]
            if x.phase == "WRITE_GRANT_MISSING"
            and e.writable(w.db, w.task, w.project, x, x.data["keys"])
            else x.phase
        )
        e.transition(w.db, w.task, x, phase, **staged)
        return response(w)

    return w.run("grant", body, apply, task_id=task_id)


@router.post("/tasks/{task_id}/handover/request", status_code=202, responses=responses(503))
def request_handover(task_id: i.Id, body: Scope, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(
            w,
            body,
            "TEST",
            "FIX",
            "REVIEW",
            "PREFLIGHT",
            "CHANGES_REQUESTED",
            "FIX_ROUNDS_EXHAUSTED",
            "ENV_INTERRUPTED",
            "EVIDENCE_INCOMPLETE",
            "CHECKS_BLOCKED",
            "UNRESOLVED_FAILURE",
            "AI_RETRYABLE_BLOCKED",
            "AI_BUDGET_HARD_LIMIT_BLOCKED",
        )
        if r.last_browser_error:
            from ..node.state import raise_block

            raise_block(r.last_browser_error)
        if x.phase.startswith("AI_") and x.data["ai_resume"] not in ("DEVELOP", "FIX"):
            invalid()
        if not x.data["commits"] and x.phase.startswith("AI_"):
            heads = lab.snapshot(r.id, x.data["keys"])
            x.data = {**x.data, "heads": heads, "commits": heads}
        if not e.writable(w.db, w.task, w.project, x, body.repo_keys):
            fail(422, "WRITE_GRANT_MISSING")
        r.attempt_fence_token += 1
        w.db.execute(
            update(m.DecisionRow)
            .filter_by(run_id=r.id, status="OPEN")
            .where(
                m.DecisionRow.decision_type.in_(
                    [
                        "DELIVERY_CONFIRM_SIMULATION",
                        "DELIVERY_CONFIRM_REAL",
                        "NOOP_CLOSE_CONFIRM",
                    ]
                )
            )
            .values(status="SUPERSEDED")
        )
        e.transition(
            w.db,
            w.task,
            x,
            "STOPPING_AGENT_FOR_HANDOVER",
            requested=body.repo_keys,
            operation=w.key,
        )
        return response(w, handover_status="WAITING_AGENT_STOP")

    return w.run("handover", body, apply, task_id=task_id, status=202)


@router.post("/tasks/{task_id}/handover/return")
def return_handover(task_id: i.Id, body: Return, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(w, body, "OWNER_HANDOVER", "HANDOVER_CONFLICT")
        if not e.online(w.db, r) or not e.writable(w.db, w.task, w.project, x, x.data["requested"]):
            fail(422, "WRITE_GRANT_MISSING")
        conflicts = []
        manual = dict(x.data["manual"])
        for k, sha in x.data["commits"].items():
            p = lab.tree(r.id, k)
            status = lab.git(p, "status", "--porcelain")
            diff = lab.git(p, "diff", "--no-ext-diff", "--binary", sha)
            if status or diff:
                manual[k] = fingerprint([status, diff])
                if (
                    k not in x.data["requested"]
                    or "<<<<<<<" in diff
                    or lab.git(p, "ls-files", "-u")
                    or any(f.is_symlink() for f in p.rglob("*"))
                ):
                    files = lab.git(p, "diff", "--name-only", sha).splitlines()
                    files += lab.git(p, "ls-files", "--others", "--exclude-standard").splitlines()
                    conflicts.extend(k + "/" + name for name in files or ["."])
        r.attempt_fence_token += 1
        e.transition(
            w.db,
            w.task,
            x,
            "HANDOVER_CONFLICT" if conflicts else "RETURNING",
            manual=manual,
            conflict_files=conflicts,
            summary_hash=fingerprint(body.model_dump()),
            returned_hash=lab.workspace_hash(r.id, x.data["keys"]),
        )
        from .projections import conflicts as structured

        return response(
            w,
            handover_status="RETURN_CONFLICT" if conflicts else "AVAILABLE",
            diff_summary="核对人工改动仓库数 " + str(len(manual)),
            conflict_files=structured(conflicts, x.data["requested"]),
            manual_changes=list(manual),
        )

    return w.run("return", body, apply, task_id=task_id)


@router.post("/tasks/{task_id}/operations", responses=responses(503))
def operations(task_id: i.Id, body: Operation, w: Tx) -> wire.StepResult | i.Started:
    def apply():
        db, t, a = w.db, w.task, body.action
        state(t, body.expected_state_version)
        if a != "REDO" and "redo_notes" in body.model_fields_set:
            fail(422)
        if t.closure_state != "OPEN":
            invalid()
        if not t.active_run_id:
            if t.stage_label not in ("CANCELLED", "FAILED"):
                fail(409, "ACTIVE_RUN_CONFLICT")
            if a == "REDO":
                from .tasks import missing

                v = db.get(m.TaskRevisionRow, t.current_revision_id)
                check_halt(db, w.project)
                items = missing(db, w.actor, t, v, w.project)
                if items:
                    fail(428 if items == ["soft_budget"] else 422, missing_items=items)
                t.review_required = False
                return dict(start(w, v), action=a, status="SUCCEEDED")
            if a != "CLOSE_" + t.stage_label:
                invalid()
            from .lifecycle import deadlines

            deadlines(db, t)
            t.closure_state = a
            event(db, t, a)
            return response(w)
        r = db.get(m.TaskRunRow, t.active_run_id, with_for_update=True)
        x = db.get(m.Execution, r.id)
        from ..ai import ledger

        if a == "RETRY":
            if r.last_browser_error and not r.last_browser_error.get("retryable", True):
                from ..node.state import raise_block

                raise_block(r.last_browser_error)
            from ..node.recovery import recover
            if recover(w, r, x):
                return response(w)
        if t.stage_label in (*ledger.BLOCKS.values(), ledger.RETRY) and (
            a == "RETRY" or (not x and a == "CLOSE_FAILED")
        ):
            ledger.recover(w, r, x, a)
            return response(w)
        if not x and a == "CANCEL" and (
            (r.node_id == "CONTROL_ONLY" and not r.workflow_exec_id) or r.dispatch_mode == "TEMPORAL"
        ):
            from .tasks import stop_local

            if r.dispatch_mode == "TEMPORAL" and not e.online(db, r):
                if r.status not in ("PLANNING", "WAITING_PLAN", "RUNNING"):
                    fail(409, "ACTIVE_RUN_CONFLICT")
                r.attempt_fence_token += 1
                r.status = t.stage_label = "STOP_UNKNOWN"
                event(db, t, "停止待核实")
                return response(w)
            stop_local(db, t)
            t.stage_label = "CANCELLED"
            event(db, t, "取消完成")
            return response(w)
        if (
            not x
            or x.phase in ("DELIVERING", "WAITING_ACCEPTANCE")
            or r.status in ("CANCELLING", "STOP_UNKNOWN")
        ):
            fail(409, "ACTIVE_RUN_CONFLICT")
        if a != "CANCEL":
            check_halt(db, w.project)
            if t.review_required:
                invalid()
        r.attempt_fence_token += 1
        if a == "CANCEL":
            if x.phase in ("OWNER_HANDOVER", "HANDOVER_CONFLICT"):
                fail(409, "AGENT_STOP_PENDING")
            r.status = "CANCELLING" if e.online(db, r) else "STOP_UNKNOWN"
            e.transition(db, t, x, r.status, operation=w.key)
        elif (
            a == "PAUSE"
            and r.status == "RUNNING"
            and x.phase in ("TEST", "FIX", "REVIEW", "DEVELOP", "PREFLIGHT")
        ):
            db.execute(
                update(m.DecisionRow)
                .filter_by(run_id=r.id, status="OPEN")
                .where(
                    m.DecisionRow.decision_type.in_(
                        [
                            "DELIVERY_CONFIRM_SIMULATION",
                            "DELIVERY_CONFIRM_REAL",
                            "NOOP_CLOSE_CONFIRM",
                        ]
                    )
                )
                .values(status="SUPERSEDED")
            )
            r.status = "PAUSED"
            e.transition(db, t, x, "PAUSED", previous=x.phase)
        elif a == "RESUME" and r.status == "PAUSED":
            if (
                not e.online(db, r)
                or not e.writable(db, t, w.project, x, x.data["keys"])
                or not lab.matches(r.id, x.data["commits"])
            ):
                invalid()
            r.status = "RUNNING"
            if e.drift(r, x.data, w.project):
                e.baseline_block(db, t, r, x, w.project, x.data["previous"])
            else:
                e.transition(db, t, x, x.data["previous"])
        elif a == "RETRY" and x.phase in ("ENV_INTERRUPTED", "EVIDENCE_INCOMPLETE"):
            e.transition(db, t, x, "TEST")
        elif (
            a == "CLOSE_FAILED"
            and x.phase
            in (
                "FIX_ROUNDS_EXHAUSTED",
                "ENV_INTERRUPTED",
                "CHANGES_REQUESTED",
                "AI_BUDGET_HARD_LIMIT_BLOCKED",
            )
            and e.online(db, r)
        ):
            e.release_run(db, t, r, x, "failed:" + r.node_id)
            from .lifecycle import deadlines

            deadlines(db, t)
            r.status = x.phase = t.stage_label = t.closure_state = "FAILED"
        elif a == "CLOSE_NOOP" and x.phase == "PREFLIGHT" and x.data["commits"] == x.data["heads"]:
            from .simulation import inspect

            if inspect(w, r, x)["delivery_mode"] == "REAL":
                invalid()
            db.execute(
                update(m.DecisionRow)
                .filter_by(run_id=r.id, status="OPEN", decision_type="NOOP_CLOSE_CONFIRM")
                .values(status="SUPERSEDED")
            )
            r.status = "COMPLETED"
            t.active_run_id = None
            from .lifecycle import deadlines

            deadlines(db, t)
            t.closure_state = "PLANNED_NOOP"
            e.transition(db, t, x, "PLANNED_NOOP")
        else:
            fail(409, "ACTIVE_RUN_CONFLICT")
        return response(w)

    def receipt():
        data = apply()
        return dict(
            data,
            action=body.action,
            status="PENDING"
            if w.task.stage_label in ("STOP_UNKNOWN", "CANCELLING")
            else "SUCCEEDED",
            retryable=False,
        )

    return w.run(body.action, body, receipt, task_id=task_id)


@router.post("/tasks/{task_id}/runs/{run_id}/safe-stop-verify")
def verify(task_id: i.Id, run_id: i.Id, body: Verify, w: Tx) -> wire.StepResult:
    def apply():
        r = w.db.get(m.TaskRunRow, run_id)
        if (
            not r
            or w.task.active_run_id != run_id
            or r.status not in ("CANCELLING", "STOP_UNKNOWN")
            or (r.status == "CANCELLING" and e.online(w.db, r))
        ):
            invalid()
        if (
            not body.no_external_write_verified
            or not body.termination_evidence_ref.strip()
            or not body.verification_note.strip()
        ):
            fail(422, "SAFE_STOP_EVIDENCE_REQUIRED")
        e.release_run(w.db, w.task, r, w.db.get(m.Execution, r.id), body.termination_evidence_ref)
        return response(
            w,
            task_id=task_id,
            run_id=run_id,
            safe_stop_evidence_ref=r.safe_stop_evidence_ref,
            run_slot_released=True,
        )

    return w.run("safe-stop", body, apply, task_id=task_id)


@router.post("/tasks/{task_id}/reviews/{review_id}/objections")
def objections(task_id: i.Id, review_id: i.Id, body: Objection, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(w, body, "CHANGES_REQUESTED")
        last = x.data["reviews"][-1]
        if review_id != last["review_id"] or not {a.issue_id for a in body.items} <= {
            a["issue_id"] for a in last["blocking_issues"]
        }:
            invalid()
        e.transition(
            w.db,
            w.task,
            x,
            "REVIEW",
            objections=[
                dict(a.model_dump(), id=uid(), submitted_at=m.utcnow().isoformat())
                for a in body.items
            ],
        )
        return response(w, review_id=review_id, status="PENDING_RE_REVIEW")

    return w.run("object", body, apply, task_id=task_id)

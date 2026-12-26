from datetime import UTC, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import Field
from sqlalchemy import select, update

from orchestrail_v2.persistence import models as m

from . import engine as e
from . import inputs as i
from . import lab, wave2_types as wire
from .auth import assert_task_read_access, get_current_actor, roles
from .control import WRITE, Tx, check_halt, event, fingerprint, state, uid
from .errors import fail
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


class Impact(i.Expected):
    kind: Literal["ADD_REPO", "BASELINE_CHANGED", "BUSINESS_IMPACT", "APPROACH"]
    assessment: i.Text
    repo_key: i.Id | None = None


class Choice(i.Expected):
    expected_todo_version: i.Version
    choice: Literal["ACCEPT", "REPLAN", "ISOLATE"]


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
        operation_id=w.key, state_version=w.task.state_version, stage=w.task.stage_label, **fields
    )


@router.post("/tasks/{task_id}/repo-write-grants")
def grant(task_id: i.Id, body: Scope, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(
            w,
            body,
            "DEVELOP",
            "WRITE_GRANT_MISSING",
            "TEST",
            "FIX",
            "PREFLIGHT",
            "CHANGES_REQUESTED",
            "FIX_ROUNDS_EXHAUSTED",
        )
        if not set(body.repo_keys) <= set(x.data["keys"]) & repos(
            w.project
        ).keys() & lab.FILES.keys() & e.rights(w.project, w.task, "write"):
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
        phase = (
            x.data["resume"]
            if x.phase == "WRITE_GRANT_MISSING"
            and e.writable(w.db, w.task, w.project, x, x.data["keys"])
            else x.phase
        )
        e.transition(w.db, w.task, x, phase)
        return response(w)

    return w.run("grant", body, apply, task_id=task_id)


@router.post("/tasks/{task_id}/handover/request", status_code=202)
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
        )
        if not e.writable(w.db, w.task, w.project, x, body.repo_keys):
            fail(422, "WRITE_GRANT_MISSING")
        r.attempt_fence_token += 1
        w.db.execute(
            update(m.DecisionRow)
            .filter_by(run_id=r.id, status="OPEN")
            .where(
                m.DecisionRow.decision_type.in_(
                    ["DELIVERY_CONFIRM_SIMULATION", "NOOP_CLOSE_CONFIRM"]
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
                    conflicts.append(k + "/" + lab.FILES[k])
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


@router.post("/tasks/{task_id}/operations")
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
            t.closure_state = a
            event(db, t, a)
            return response(w)
        r = db.get(m.TaskRunRow, t.active_run_id, with_for_update=True)
        x = db.get(m.Execution, r.id)
        if not x and a == "CANCEL" and r.node_id == "CONTROL_ONLY" and not r.workflow_exec_id:
            from .tasks import stop_local

            stop_local(db, t)
            t.stage_label = "CANCELLED"
            event(db, t, "取消完成")
            return response(w)
        if not x or r.status in ("CANCELLING", "STOP_UNKNOWN"):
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
                        ["DELIVERY_CONFIRM_SIMULATION", "NOOP_CLOSE_CONFIRM"]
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
            and x.phase in ("FIX_ROUNDS_EXHAUSTED", "ENV_INTERRUPTED", "CHANGES_REQUESTED")
            and e.online(db, r)
        ):
            e.release_run(db, t, r, x, "failed:" + r.node_id)
            r.status = x.phase = t.stage_label = t.closure_state = "FAILED"
        elif a == "CLOSE_NOOP" and x.phase == "PREFLIGHT" and x.data["commits"] == x.data["heads"]:
            from .simulation import inspect

            inspect(w, r, x)
            db.execute(
                update(m.DecisionRow)
                .filter_by(run_id=r.id, status="OPEN", decision_type="NOOP_CLOSE_CONFIRM")
                .values(status="SUPERSEDED")
            )
            r.status = "COMPLETED"
            t.active_run_id = None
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


@router.post("/tasks/{task_id}/impacts")
def impact(task_id: i.Id, body: Impact, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(w, body, "DEVELOP", "TEST", "FIX", "REVIEW", "PREFLIGHT", "BASELINE_CHANGED")
        if body.kind == "ADD_REPO" and (
            body.repo_key not in repos(w.project)
            or body.repo_key not in lab.FILES
            or body.repo_key in x.data["keys"]
        ):
            fail(422, "WRITE_GRANT_MISSING")
        w.db.execute(
            update(m.DecisionRow)
            .filter_by(run_id=r.id, status="OPEN")
            .where(
                m.DecisionRow.decision_type.in_(
                    ["DELIVERY_CONFIRM_SIMULATION", "NOOP_CLOSE_CONFIRM"]
                )
            )
            .values(status="SUPERSEDED")
        )
        item = dict(**body.model_dump(), todo_version=1, id=uid())
        e.transition(
            w.db,
            w.task,
            x,
            "IMPACT_PENDING",
            impact=item,
            resume=x.data["resume"] if x.phase == "BASELINE_CHANGED" else x.phase,
        )
        return response(w, impact=item)

    return w.run("impact", body, apply, task_id=task_id)


@router.post("/tasks/{task_id}/impacts/{impact_id}/resolve")
def resolve_impact(task_id: i.Id, impact_id: i.Id, body: Choice, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(w, body, "IMPACT_PENDING")
        item = x.data["impact"]
        if item["id"] != impact_id or item["todo_version"] != body.expected_todo_version:
            fail(409, "STALE_TODO_VERSION")
        d = w.db.get(m.DecisionRow, impact_id, with_for_update=True)
        apply_choice(w, r, x, d, body.choice)
        return response(w)

    return w.run("resolve-impact", body, apply, task_id=task_id)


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


@router.get("/tasks/{task_id}/execution", response_model_exclude_unset=True)
def execution(task_id: i.Id, request: Request, actor: Actor) -> wire.ExecutionView:
    with request.app.state.session_factory() as db:
        t, owner = assert_task_read_access(db, actor, task_id)
        owner = owner and "DEVELOPER" in roles(db, actor, t.project_id)
        r = db.get(m.TaskRunRow, t.active_run_id) if t.active_run_id else None
        x = db.get(m.Execution, r.id) if r else None
        result = dict(stage=t.stage_label, state_version=t.state_version, run_id=t.active_run_id)
        if x:
            result["optional_checks"] = x.data.get("optional_checks", {})
            project = db.get(m.ProjectRow, t.project_id)
            permitted = (
                owner
                and not t.review_required
                and not e.halts(db, project)
                and project.readiness_status == "READY"
                and (project.admission or {}).get("read_allowed", True) is True
            )
            if permitted:
                result["writable_repos"] = [
                    k for k in x.data["keys"] if e.writable(db, t, project, x, [k])
                ]
                result["available_actions"] = e.actions(x)
            result.update(
                phase=x.phase,
                node_online=bool(e.online(db, r)),
                confirmed_repos=x.data["keys"],
                impact=x.data.get("impact"),
                conflict_files=x.data.get("conflict_files", []),
            )
            if (
                permitted
                and x.phase in ("OWNER_HANDOVER", "HANDOVER_CONFLICT")
                and e.online(db, r)
                and e.writable(db, t, db.get(m.ProjectRow, t.project_id), x, x.data["requested"])
            ):
                result["workspaces"] = {k: str(lab.tree(r.id, k)) for k in x.data["requested"]}
        elif owner and t.stage_label in ("CANCELLED", "FAILED") and t.closure_state == "OPEN":
            result["available_actions"] = ["REDO", "CLOSE_" + t.stage_label]
        return result


def history(db, t):
    return db.scalars(
        select(m.Execution)
        .join(m.TaskRunRow)
        .where(m.TaskRunRow.revision_id == t.current_revision_id)
        .order_by(m.TaskRunRow.run_no)
    ).all()


@router.get("/tasks/{task_id}/test-reports")
def reports(task_id: i.Id, request: Request, actor: Actor) -> wire.Reports:
    with request.app.state.session_factory() as db:
        t, _ = assert_task_read_access(db, actor, task_id)
        v = db.get(m.TaskRevisionRow, t.current_revision_id)
        rows = [report for x in history(db, t) for report in x.data["reports"]]
        preview = None
        if rows and t.owner_user_id == actor["id"]:
            lease = db.get(m.TestServiceLeaseRow, rows[-1]["lease_id"])
            if lease and lease.expires_at:
                preview = dict(
                    lease_id=lease.id,
                    preview_path="/preview/" + lease.id + "/",
                    expires_at=lease.expires_at.replace(tzinfo=UTC),
                    status="ACTIVE"
                    if lease.status == "READY" and not e.expired(lease.expires_at)
                    else "EXPIRED",
                    tested_commits_hash=lease.tested_commits_hash,
                )
        return dict(
            preview_lease=preview,
            fix_rounds_used=v.fix_rounds_used,
            fix_rounds_limit=3,
            rounds=[
                dict(
                    report,
                    ac_results=[
                        dict(
                            ac,
                            sanitized_screenshots=[
                                dict(id=key, title="脱敏测试截图")
                                for key in ac["sanitized_screenshots"]
                            ],
                        )
                        for ac in report["ac_results"]
                    ],
                )
                for report in rows
            ],
        )


@router.get("/tasks/{task_id}/reviews")
def reviews(task_id: i.Id, request: Request, actor: Actor) -> list[wire.Review]:
    with request.app.state.session_factory() as db:
        t, _ = assert_task_read_access(db, actor, task_id)
        return [review for x in reversed(history(db, t)) for review in reversed(x.data["reviews"])]


@router.get("/operations/{operation_id}")
def operation(operation_id: str, request: Request, actor: Actor) -> wire.OperationView:
    with request.app.state.session_factory() as db:
        key = (actor["org_id"], operation_id)
        op = db.get(m.OperationRow, key)
        audit = db.get(m.AuditRow, key)
        if not op or not audit:
            fail(404)
        if op.actor_user_id != actor["id"]:
            if not audit.project_id or not set(roles(db, actor, audit.project_id)) & {
                "AUDITOR",
                "PLATFORM_ADMIN",
            }:
                fail(403, "ROLE_FORBIDDEN")
        elif audit.task_id and op.action not in ("safe-stop", "verify-copy"):
            assert_task_read_access(db, actor, audit.task_id)
        status = "FAILED" if op.http_status >= 400 else "SUCCEEDED"
        t = db.get(m.TaskRow, audit.task_id) if audit.task_id else None
        if t and t.active_run_id:
            x = db.get(m.Execution, t.active_run_id)
            if (
                x
                and x.data.get("operation") == operation_id
                and x.phase in ("CANCELLING", "STOP_UNKNOWN", "STOPPING_AGENT_FOR_HANDOVER")
            ):
                status = "PENDING"
        return dict(operation_id=operation_id, action=op.action, status=status, retryable=False)


def apply_choice(w, r, x, d, choice):
    item = x.data["impact"]
    if (
        not d
        or d.status != "OPEN"
        or d.id != item["id"]
        or d.run_id != r.id
        or d.binding_hash != fingerprint(item)
    ):
        invalid()
    if item.get("new_heads") and any(
        lab.git(lab.tree(r.id, k), "rev-parse", "main") != sha
        for k, sha in item["new_heads"].items()
    ):
        invalid()
    d.status = "RESOLVED"
    d.resolution = dict(
        action=choice, resolution_id=uid(), actor_id=w.actor["id"], operation_id=w.key
    )
    phase = x.data["resume"]
    if phase == "PREFLIGHT":
        phase = "REVIEW"
    changes = {}
    if choice == "REPLAN":
        phase = "REPLAN_REQUIRED"
    elif item["kind"] == "ADD_REPO" and choice == "ACCEPT":
        if item["repo_key"] not in repos(w.project) or any(
            repos(w.project).get(k) != v for k, v in x.data["baselines"].items()
        ):
            invalid()
        changes.update(keys=[*x.data["keys"], item["repo_key"]], baselines=repos(w.project))
        phase = "DEVELOP"
    elif item["kind"] == "BASELINE_CHANGED":
        if choice != "ACCEPT" or item.get("new", repos(w.project)) != repos(w.project):
            invalid()
        changes.update(
            baselines=repos(w.project),
            heads={k: lab.git(lab.tree(r.id, k), "rev-parse", "main") for k in x.data["heads"]},
        )
        phase = "TEST" if x.data["commits"] else "DEVELOP"
    e.transition(
        w.db,
        w.task,
        x,
        phase,
        impact=None,
        impact_history=[*x.data.get("impact_history", []), dict(item, choice=choice)],
        choice=choice,
        **changes,
    )


def resolve_blocked(w, r, d, body):
    from .projections import impact_context

    x = w.db.get(m.Execution, r.id)
    if (
        not x
        or x.phase != "IMPACT_PENDING"
        or r.status != "RUNNING"
        or not isinstance(body.payload, i.ImpactBinding)
    ):
        invalid()
    item = x.data["impact"]
    payload = body.payload
    ctx = impact_context(w.db, w.task, r, x, w.project)
    if item["kind"] == "ADD_REPO":
        if (
            payload.repo_key != item["repo_key"]
            or body.action not in ("CONFIRM", "REJECT")
            or (body.action == "REJECT" and not body.reason)
        ):
            invalid()
        choice = "ACCEPT" if body.action == "CONFIRM" else "ISOLATE"
    elif item["kind"] == "BASELINE_CHANGED":
        if (
            payload.sync_strategy != body.action
            or payload.confirmed_extra_tests != ctx["baseline_impact"]["affected_testcases"]
        ):
            invalid()
        choice = "ACCEPT" if body.action == "CONFIRM_ADJUSTMENT" else "REPLAN"
    else:
        choice = payload.selected_option_id
        if (
            not body.reason
            or body.action not in ("SELECT_OPTION", "PAUSE_TASK")
            or not any(
                o["id"] == choice and o["extra_tests"] == payload.confirmed_extra_tests
                for o in ctx["biz_impact"]["options"]
            )
        ):
            invalid()
    apply_choice(w, r, x, d, choice)
    if body.action == "PAUSE_TASK":
        r.status = "PAUSED"
        r.attempt_fence_token += 1
        e.transition(w.db, w.task, x, "PAUSED", previous=x.phase)
    return dict(
        decision_id=d.id,
        resolution_id=d.resolution["resolution_id"],
        operation_id=w.key,
        status="ACCEPTED",
        state_version=w.task.state_version,
    )

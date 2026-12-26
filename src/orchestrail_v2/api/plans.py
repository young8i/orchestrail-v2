import json
from datetime import timedelta
from fastapi import APIRouter
from sqlalchemy import select, func
from orchestrail_v2.persistence import models as m
from . import inputs as i
from .control import (
    WRITE,
    Tx,
    uid,
    event,
    check_halt,
    state,
    todo,
    enqueue,
    fingerprint,
)
from .errors import fail
from .tasks import repos, saved

router = APIRouter(prefix="/v2", responses=WRITE)
PLAN = "PLAN_CONFIRM"
STEPS = "STEPS_SUPPLEMENT_CONFIRM"


def invalid():
    fail(409, "APPROVAL_BINDING_INVALIDATED")


def append(db, run, plan, cases, baselines, kind, reason=None, changed=None):
    n = (db.scalar(select(func.max(m.PlanVersionRow.plan_no)).filter_by(run_id=run.id)) or 0) + 1
    data = dict(
        plan=plan,
        testcases=cases,
        testcase_digest=fingerprint(cases),
        confirmed_repos=sorted(baselines),
        repo_baselines=baselines,
        changed_ids=changed or [],
        reason=reason,
    )
    row = m.PlanVersionRow(
        id=uid(),
        run_id=run.id,
        plan_no=n,
        plan_artifact_ref=fingerprint(plan),
        testcase_artifact_ref=data["testcase_digest"],
        repo_scope_json={"repos": sorted(baselines)},
        repo_baselines_json=baselines,
        content_hash=fingerprint(data),
        status=kind,
        snapshot=data,
    )
    db.add(row)
    return row


def open_todo(db, t, plan, kind):
    d = m.DecisionRow(
        id=uid(),
        org_id=t.org_id,
        task_id=t.id,
        revision_id=t.current_revision_id,
        run_id=t.active_run_id,
        owner_user_id=t.owner_user_id,
        decision_type=kind,
        target_ref=plan.id,
        binding_hash=plan.content_hash,
        title="确认方案与用例" if kind == PLAN else "重确认补充步骤",
        expires_at=m.utcnow() + timedelta(hours=24),
        todo_version=1,
    )
    db.add(d)
    return d


def local_plan(db, t, run, cmd):
    """Deterministic, read-only planning for isolated integration. No repo connection."""
    if run.status != "PLANNING":
        invalid()
    r = db.get(m.TaskRevisionRow, t.current_revision_id)
    cases = [
        dict(
            id=a["id"],
            ac_id=a["id"],
            title=a["title"],
            steps=[a["title"]],
            expected_result=a["expected"],
        )
        for a in json.loads(r.acceptance_criteria_json)
    ]
    reason = cmd.payload_json.get("reason")
    text = r.goal
    if reason:
        text += f"\n重拟依据：{reason}"
    plan = append(db, run, text, cases, cmd.payload_json["repo_baselines"], "PROPOSED", reason)
    open_todo(db, t, plan, PLAN)
    t.stage_label = run.status = "WAITING_PLAN"
    event(db, t, "只读方案待确认")


def active(w):
    t = w.task
    check_halt(w.db, w.project)
    if (w.project.admission or {}).get(
        "read_allowed", True
    ) is not True or w.project.readiness_status != "READY":
        invalid()
    if t.review_required or not t.active_run_id:
        invalid()
    run = w.db.get(m.TaskRunRow, t.active_run_id, with_for_update=True)
    if not run or run.task_id != t.id or run.revision_id != t.current_revision_id:
        invalid()
    return run


def bound(w, run, d):
    if (
        not d
        or d.org_id != w.org
        or d.owner_user_id != w.actor["id"]
        or d.task_id != w.task.id
        or d.revision_id != run.revision_id
        or d.run_id != run.id
        or d.status != "OPEN"
        or not d.target_ref
    ):
        invalid()
    plan = w.db.get(m.PlanVersionRow, d.target_ref)
    if (
        not plan
        or plan.run_id != run.id
        or not plan.snapshot
        or d.binding_hash != fingerprint(plan.snapshot)
        or plan.content_hash != d.binding_hash
    ):
        invalid()
    if (
        plan.repo_baselines_json != repos(w.project)
        or w.project.readiness_status != "READY"
        or (w.project.admission or {}).get("read_allowed", True) is not True
    ):
        invalid()
    return plan


def edited(w, d, p):
    return dict(
        **saved(w),
        decision_id=d.id,
        plan_version_id=p.id,
        todo_version=d.todo_version,
        testcase_digest=p.testcase_artifact_ref,
    )


@router.put("/tasks/{task_id}/plans/{plan_id}/testcases")
def edit(task_id: i.Id, plan_id: i.Id, body: i.Edit, w: Tx) -> i.Edited:
    def apply():
        run = active(w)
        d = w.db.scalar(
            select(m.DecisionRow)
            .filter_by(run_id=run.id, status="OPEN", decision_type=PLAN)
            .with_for_update()
        )
        if not d or run.status != "WAITING_PLAN" or run.approved_plan_id:
            invalid()
        todo(d, body)
        state(w.task, body.expected_state_version)
        old = bound(w, run, d)
        if plan_id != old.id:
            invalid()
        ac = json.loads(w.db.get(m.TaskRevisionRow, run.revision_id).acceptance_criteria_json)
        if {a["id"] for a in ac} != {c.ac_id for c in body.testcases} or len(
            {c.id for c in body.testcases}
        ) != len(body.testcases):
            fail(422, missing_items=["testcases"])
        p = append(
            w.db,
            run,
            body.plan or old.snapshot["plan"],
            [c.model_dump() for c in body.testcases],
            old.repo_baselines_json,
            "EDITED",
        )
        d.target_ref, d.binding_hash = p.id, p.content_hash
        d.todo_version += 1
        event(w.db, w.task, "方案用例已更新")
        return edited(w, d, p)

    return w.run("edit", body, apply, task_id=task_id)


def before_test(run):
    if run.status != "RUNNING" or not run.approved_plan_id or run.testing_started_at:
        invalid()


@router.post("/tasks/{task_id}/plans/{plan_id}/steps-supplement")
def supplement(task_id: i.Id, plan_id: i.Id, body: i.Supplement, w: Tx) -> i.Edited:
    def apply():
        state(w.task, body.expected_state_version)
        run = active(w)
        before_test(run)
        if plan_id != run.approved_plan_id or w.db.scalar(
            select(m.DecisionRow.id).filter_by(run_id=run.id, status="OPEN")
        ):
            invalid()
        old = w.db.get(m.PlanVersionRow, plan_id)
        if not old or old.run_id != run.id or old.repo_baselines_json != repos(w.project):
            invalid()
        changes = {c.id: c.steps for c in body.changed_testcases}
        cases = old.snapshot["testcases"]
        valid = {c["id"] for c in cases if c["id"] in changes and c["steps"] != changes[c["id"]]}
        if len(valid) != len(body.changed_testcases):
            fail(422, missing_items=["changed_testcases"])
        updated = [dict(c, steps=changes.get(c["id"], c["steps"])) for c in cases]
        p = append(
            w.db,
            run,
            old.snapshot["plan"],
            updated,
            old.repo_baselines_json,
            "SUPPLEMENT",
            body.reason,
            sorted(valid),
        )
        d = open_todo(w.db, w.task, p, STEPS)
        event(w.db, w.task, "补充步骤待局部确认")
        return edited(w, d, p)

    return w.run("supplement", body, apply, task_id=task_id)


@router.post("/decisions/{decision_id}/resolve", status_code=202)
def resolve(decision_id: i.Id, body: i.Resolve, w: Tx) -> i.Resolved:
    def apply():
        d, t = w.decision, w.task
        if d.decision_type in ("DELIVERY_CONFIRM_REAL", "ACCEPTANCE_DECIDE"):
            from .pilot import resolve_pilot

            return resolve_pilot(w, active(w), d, body)
        if isinstance(body.payload, (i.Rejection, i.AcceptanceNote, i.LegacyPlan)):
            invalid()
        todo(d, body)
        state(t, body.expected_state_version)
        run = active(w)
        if w.request.app.state.execution and d.decision_type in (
            "ADD_REPO_CONFIRM",
            "BASELINE_IMPACT_CONFIRM",
            "BIZ_IMPACT_CONFIRM",
        ):
            from .impacts import resolve_blocked

            return resolve_blocked(w, run, d, body)
        if w.request.app.state.execution and d.decision_type in (
            "DELIVERY_CONFIRM_SIMULATION",
            "NOOP_CLOSE_CONFIRM",
        ):
            from .simulation import resolve_delivery

            return resolve_delivery(w, run, d, body)
        if isinstance(body.payload, (i.ImpactBinding, i.DeliveryBinding)):
            invalid()
        p = bound(w, run, d)
        if d.decision_type == PLAN and run.status == "WAITING_PLAN" and not run.approved_plan_id:
            if body.action == "REJECT_REPLAN":
                if not body.reason or body.payload:
                    fail(422, missing_items=["reason"])
                t.stage_label = run.status = "PLANNING"
                enqueue(
                    w.db,
                    t,
                    "PLAN",
                    reason=body.reason,
                    repo_baselines=p.repo_baselines_json,
                )
            elif body.action == "CONFIRM":
                expected = dict(
                    plan_version_id=p.id,
                    testcase_digest=p.testcase_artifact_ref,
                    confirmed_repos=p.snapshot["confirmed_repos"],
                    repo_baselines=p.repo_baselines_json,
                )
                if (
                    not body.payload
                    or dict(
                        body.payload.model_dump(),
                        confirmed_repos=sorted(body.payload.confirmed_repos),
                    )
                    != expected
                ):
                    invalid()
                t.stage_label = run.status = "RUNNING"
                run.approved_plan_id = p.id
                enqueue(w.db, t, "DEVELOP", decision_id=d.id, **expected)
            else:
                invalid()
        elif d.decision_type == STEPS:
            before_test(run)
            if (
                body.payload
                or body.action not in ("CONFIRM", "CANCEL")
                or not p.snapshot["changed_ids"]
            ):
                invalid()
            if body.action == "CONFIRM":
                run.approved_plan_id = p.id
            enqueue(
                w.db,
                t,
                "STEPS_" + body.action,
                decision_id=d.id,
                plan_version_id=p.id,
                changed_ids=p.snapshot["changed_ids"],
            )
        else:
            invalid()
        resolution = uid()
        d.resolution = dict(
            **body.model_dump(),
            resolution_id=resolution,
            operation_id=w.key,
            actor_id=w.actor["id"],
        )
        d.status = "RESOLVED"
        event(w.db, t, "本人裁决已记录")
        return dict(
            decision_id=d.id,
            resolution_id=resolution,
            status="ACCEPTED",
            operation_id=w.key,
            state_version=t.state_version,
        )

    return w.run("resolve", body, apply, decision_id=decision_id, status=202)

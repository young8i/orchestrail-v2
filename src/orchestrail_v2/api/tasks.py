import json

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, update

from orchestrail_v2.domain.models import ACTIVE_RUN_STATUSES
from orchestrail_v2.persistence import models as m

from . import inputs as i
from ..node.registry import reserve, selected
from ..workspace import registry as projects
from ..runner.profile import profile
from .control import WRITE, Tx, check_halt, enqueue, event, expired, halts, state, uid
from .errors import fail, responses
from .governance import CURRENT, limits, release

router = APIRouter(prefix="/v2/tasks", responses=WRITE)
DRAFT = {"DRAFT", "ADMISSION_BLOCKED"}


def sources(refs):
    return [s for s in [refs.get("primary_source"), *refs.get("extra_sources", [])] if s]


def matches(db, actor, task_id, refs):
    if not sources(refs):
        return []
    t, r, a = m.TaskRow, m.TaskRevisionRow, m.UserAccessRow
    stmt = (
        select(t, r.source_refs_json)
        .join(r, r.id == t.current_revision_id)
        .join(a, a.task_id == t.id)
        .where(
            t.org_id == actor["org_id"],
            t.id != task_id,
            a.user_id == actor["id"],
            a.can_read_material,
            ~a.revoked,
        )
        .order_by(t.id)
        .with_for_update(read=True, of=a)
    )
    return [
        dict(
            task_id=row.id,
            project_id=row.project_id,
            title=row.title,
            owner_name=row.owner_name,
            stage_label=row.stage_label,
        )
        for row, other in db.execute(stmt)
        if any(s in sources(other or {}) for s in sources(refs))
    ]


def repos(p):
    return {
        k: r.revision for k, r in projects.registry(p).items() if r.modifiable and r.revision
    }


def check_targets(project, targets):
    if targets is not None and (
        not targets or len(set(targets)) != len(targets) or not set(targets) <= repos(project).keys()
    ):
        fail(422, missing_items=["target_repo_keys"])


def missing(db, actor, t, r, p):
    ac = json.loads(r.acceptance_criteria_json)
    items = []
    if not r.goal.strip():
        items.append("goal")
    if not ac or len({a["id"] for a in ac}) != len(ac):
        items.append("acceptance_criteria")
    if (
        p.readiness_status != "READY"
        or not repos(p)
        or any(
            row.status not in ("READY", "INTEGRATION_ONLY")
            or (row.modifiable and not row.revision)
            for row in projects.registry(p).values()
        )
    ):
        items.append("project_environment")
    if projects.real(p) and not profile(p, required=False):
        items.append("command_profile")
    if (p.admission or {}).get("read_allowed", True) is not True:
        items.append("read_permission")
    if halts(db, p):
        items.append("emergency_halt")
    refs = r.source_refs_json or {}
    if not r.parent_revision_id:
        others = matches(db, actor, t.id, refs)
        split = refs.get("split_from_task_id")
        if others or split or refs.get("split_reason"):
            if not refs.get("split_reason") or split not in {o["task_id"] for o in others}:
                items.append("explicit_split")
    cost, soft, hard = limits(p)
    if cost > hard:
        items.append("hard_budget")
    elif cost > soft:
        grant = db.get(m.BudgetOverrideRow, r.id)
        if (
            not grant
            or grant.consumed_at
            or expired(grant.expires_at)
            or grant.amount < cost - soft
        ):
            items.append("soft_budget")
    return items


def saved(w):
    return dict(task_id=w.task.id, state_version=w.task.state_version)


def draft_result(w, r):
    return dict(
        **saved(w),
        revision_id=r.id,
        target_repo_keys=(r.source_refs_json or {}).get("target_repo_keys"),
        status=w.task.stage_label,
        missing_admission_items=missing(w.db, w.actor, w.task, r, w.project),
    )


@router.post("", status_code=201)
def create(body: i.Create, w: Tx) -> i.DraftResult:
    def apply():
        refs = body.model_dump(include=set(i.DraftFields.model_fields))
        t = w.task = m.TaskRow(
            id=uid(),
            project_id=w.project.id,
            org_id=w.org,
            owner_user_id=w.actor["id"],
            owner_name=w.actor["name"][:64],
            title=body.title,
            external_source=body.primary_source.external_id if body.primary_source else "",
            current_revision_id=uid(),
            stage_label="DRAFT",
        )
        w.db.add(t)
        w.db.flush()
        r = m.TaskRevisionRow(
            task_id=t.id,
            id=t.current_revision_id,
            revision_no=1,
            delivery_mode="SIMULATION",
            goal=body.goal,
            acceptance_criteria_json=json.dumps(refs_ac(body)),
            source_refs_json=refs,
            pinned_policy_release_id="",
        )
        check_targets(w.project, body.target_repo_keys)
        selected(w, r, body)
        w.db.add_all(
            [
                r,
                m.UserAccessRow(user_id=w.actor["id"], task_id=t.id, can_read_material=True),
            ]
        )
        event(w.db, t, "创建草稿", False)
        return draft_result(w, r)

    return w.run("create", body, apply, project_id=body.project_id, status=201)


def refs_ac(body):
    return [a.model_dump() for a in body.acceptance_criteria]


@router.patch("/{task_id}")
def patch(task_id: i.Id, body: i.Patch, w: Tx) -> i.DraftResult:
    def apply():
        t = w.task
        state(t, body.expected_state_version)
        r = w.db.get(m.TaskRevisionRow, t.current_revision_id)
        if t.stage_label not in DRAFT or r.pinned_policy_release_id or t.active_run_id:
            fail(409, "APPROVAL_BINDING_INVALIDATED")
        check_targets(w.project, body.target_repo_keys)
        selected(w, r, body)
        t.title = body.title or t.title
        r.goal = body.goal or r.goal
        if body.acceptance_criteria is not None:
            r.acceptance_criteria_json = json.dumps(refs_ac(body))
        r.source_refs_json = {
            **(r.source_refs_json or {}),
            **body.model_dump(include=set(i.DraftFields.model_fields), exclude_unset=True),
        }
        t.external_source = (r.source_refs_json.get("primary_source") or {}).get("external_id", "")
        event(w.db, t, "保存草稿")
        return draft_result(w, r)

    return w.run("patch", body, apply, task_id=task_id)


@router.post("/{task_id}/sources/check-duplicates")
def duplicates(task_id: i.Id, body: i.Source, w: Tx) -> list[i.Duplicate]:
    return w.run(
        "duplicates",
        body,
        lambda: matches(w.db, w.actor, task_id, dict(primary_source=body.model_dump())),
        task_id=task_id,
    )


@router.put("/{task_id}/next-revision-draft")
def next_draft(task_id: i.Id, body: i.NextDraft, w: Tx) -> i.Saved:
    def apply():
        t = w.task
        if body.expected_state_version is not None:
            state(t, body.expected_state_version)
        if not w.db.scalar(
            select(m.DecisionRow.id)
            .filter_by(
                task_id=t.id,
                org_id=w.org,
                owner_user_id=w.actor["id"],
                run_id=t.active_run_id,
                revision_id=t.current_revision_id,
                status="OPEN",
            )
            .where(
                m.DecisionRow.decision_type.in_(
                    ["PLAN_CONFIRM", "OWNER_ACCEPTANCE", "ACCEPTANCE_DECIDE"]
                ),
                (m.DecisionRow.expires_at.is_(None)) | (m.DecisionRow.expires_at > m.utcnow()),
            )
        ):
            fail(409, "APPROVAL_BINDING_INVALIDATED")
        t.next_draft = body.model_dump(exclude={"expected_state_version"})
        return saved(w)

    return w.run("next_draft", body, apply, task_id=task_id)


def in_flight(db, t):
    return (
        db.scalar(select(m.OutboxRow.id).filter_by(task_id=t.id, dispatch_status="DISPATCHING"))
        is not None
    )


def stop_local(db, t):
    if t.stage_label in ("DELIVERING", "WAITING_ACCEPTANCE"):
        fail(409, "ACTIVE_RUN_CONFLICT")
    if in_flight(db, t):
        fail(409, "ACTIVE_RUN_CONFLICT")
    if not t.active_run_id:
        if db.scalar(
            select(m.TaskRunRow.id)
            .filter_by(task_id=t.id)
            .where(m.TaskRunRow.status.in_(ACTIVE_RUN_STATUSES))
        ):
            fail(409, "ACTIVE_RUN_CONFLICT")
        db.execute(
            update(m.DecisionRow).filter_by(task_id=t.id, status="OPEN").values(status="SUPERSEDED")
        )
        return
    run = db.get(m.TaskRunRow, t.active_run_id, with_for_update=True)
    if not run or run.task_id != t.id or run.revision_id != t.current_revision_id:
        fail(409, "ACTIVE_RUN_CONFLICT")
    if run.status not in ACTIVE_RUN_STATUSES | {"COMPLETED", "CANCELLED", "FAILED"}:
        fail(409, "ACTIVE_RUN_CONFLICT")
    if run.status in ACTIVE_RUN_STATUSES:
        if run.dispatch_mode == "TEMPORAL":
            from ..node.registry import live, offline
            if not live(db, run):
                fail(503, "EXECUTION_NODE_OFFLINE", **offline(run.node_id, db.get(m.Node, run.node_id), run.id))
        if (
            run.status not in ("PLANNING", "WAITING_PLAN", "RUNNING")
            or (run.dispatch_mode == "TEMPORAL" and (
                run.status == "RUNNING" or db.get(m.Execution, run.id)
                or db.scalar(select(m.Usage.id).filter_by(run_id=run.id, status="RUNNING"))
            ))
            or (run.dispatch_mode != "TEMPORAL" and (run.workflow_exec_id or run.node_id != "CONTROL_ONLY"))
        ):
            fail(409, "ACTIVE_RUN_CONFLICT")
        run.status = "CANCELLED"
        run.attempt_fence_token += 1
        run.safe_stop_evidence_ref = "CONTROL_ONLY:no-executor"
    db.execute(
        update(m.DecisionRow).filter_by(task_id=t.id, status="OPEN").values(status="SUPERSEDED")
    )
    db.execute(
        update(m.OutboxRow)
        .filter_by(task_id=t.id, dispatch_status="PENDING")
        .values(dispatch_status="CANCELLED")
    )
    t.active_run_id = None
    t.review_required = False
    db.flush()


def start(w, r):
    db, t, p = w.db, w.task, w.project
    check_targets(p, (r.source_refs_json or {}).get("target_repo_keys"))
    generic = projects.real(p)
    if generic:
        profile(p)
        if r.delivery_mode == "REAL" and (p.admission or {}).get("real_delivery_allowed") is not True:
            fail(422, "REAL_DELIVERY_NOT_ENABLED")
    if r.delivery_mode == "REAL":
        from ..infra.gitlab import require_delivery

        require_delivery(w, repos(p), submitting=True)
    items = missing(db, w.actor, t, r, p)
    if items:
        t.stage_label = "ADMISSION_BLOCKED"
        event(db, t, "准入受阻")
        soft = items == ["soft_budget"]
        code = "SOFT_BUDGET_APPROVAL_REQUIRED" if soft else "ADMISSION_BLOCKED"
        cost, limit, hard = limits(p)
        return JSONResponse(
            {
                "error": dict(
                    code=code,
                    message="请核对准入缺项",
                    operation_id=w.key,
                    retryable=False,
                    details=dict(
                        missing_items=items,
                        revision_id=r.id,
                        current_state_version=t.state_version,
                        estimated_cost=str(cost),
                        soft_limit=str(limit),
                        hard_limit=str(hard),
                    ),
                )
            },
            428 if soft else 422,
        )
    if db.scalar(
        select(m.TaskRunRow.id)
        .filter_by(task_id=t.id)
        .where(m.TaskRunRow.status.in_(ACTIVE_RUN_STATUSES))
    ):
        fail(409, "ACTIVE_RUN_CONFLICT")
    grant = db.get(m.BudgetOverrideRow, r.id)
    if grant:
        grant.consumed_at = m.utcnow()
    if not r.pinned_policy_release_id:
        r.pinned_policy_release_id = release(db, p).id
        r.workflow_release_id = CURRENT.id
    n = (db.scalar(select(func.max(m.TaskRunRow.run_no)).filter_by(task_id=t.id)) or 0) + 1
    binding = reserve(w, r)
    t.active_run_id = uid()
    t.stage_label = "PLANNING"
    db.add(
        m.TaskRunRow(
            id=t.active_run_id,
            task_id=t.id,
            revision_id=r.id,
            run_no=n,
            **binding,
            browser_runner=r.browser_runner,
            browser_profile_policy=r.browser_profile_policy,
            status="PLANNING",
            summary="只读规划",
            workspace_snapshot=dict(binding=projects.binding(p)) if generic else None,
        )
    )
    db.flush()
    enqueue(db, t, "PLAN", repo_baselines=repos(p))
    event(db, t, "进入只读规划")
    return started(w, r)


def started(w, r):
    return dict(
        **saved(w),
        revision_id=r.id,
        run_id=w.task.active_run_id,
        target_repo_keys=(r.source_refs_json or {}).get("target_repo_keys"),
        pinned_policy_release_id=r.pinned_policy_release_id,
        workflow_release_id=r.workflow_release_id,
        operation_id=w.key,
    )


@router.post("/{task_id}/revisions", status_code=202, responses=responses(503))
def submit(task_id: i.Id, body: i.Submit, w: Tx) -> i.Started:
    def apply():
        t = w.task
        state(t, body.expected_state_version)
        r = w.db.get(m.TaskRevisionRow, t.current_revision_id)
        if body.mode == "SWITCH_NEW_REVISION":
            if not r.pinned_policy_release_id or t.closure_state != "OPEN":
                fail(409, "APPROVAL_BINDING_INVALIDATED")
            check_halt(w.db, w.project)
            stop_local(w.db, t)
            r = m.TaskRevisionRow(
                task_id=t.id,
                id=uid(),
                revision_no=r.revision_no + 1,
                parent_revision_id=r.id,
                source_refs_json=r.source_refs_json,
                pinned_policy_release_id="",
            )
            w.db.add(r)
            t.current_revision_id = r.id
            t.next_draft = None
        elif t.stage_label == "ADMISSION_BLOCKED":
            fail(422, missing_items=["explicit_resume"])
        elif t.stage_label != "DRAFT" or r.pinned_policy_release_id or t.active_run_id:
            fail(409, "ACTIVE_RUN_CONFLICT")
        r.goal = body.goal
        r.delivery_mode = body.delivery_mode
        check_targets(w.project, body.target_repo_keys)
        selected(w, r, body)
        r.acceptance_criteria_json = json.dumps(refs_ac(body))
        r.source_refs_json = {
            **(r.source_refs_json or {}),
            **body.model_dump(include={"target_repo_keys"}, exclude_unset=True),
            "change_reason": body.change_reason,
        }
        return start(w, r)

    return w.run("submit", body, apply, task_id=task_id, status=202)


@router.post("/{task_id}/admission/resume", status_code=202)
def resume(task_id: i.Id, body: i.Expected, w: Tx) -> i.Started:
    def apply():
        t = w.task
        state(t, body.expected_state_version)
        r = w.db.get(m.TaskRevisionRow, t.current_revision_id)
        if t.review_required and t.active_run_id and r.workflow_release_id:
            check_halt(w.db, w.project)
            t.review_required = False
            event(w.db, t, "本人复核继续")
            return started(w, r)
        if t.stage_label != "ADMISSION_BLOCKED" or r.pinned_policy_release_id or t.active_run_id:
            fail(409, "APPROVAL_BINDING_INVALIDATED")
        return start(w, r)

    return w.run("resume", body, apply, task_id=task_id, status=202)

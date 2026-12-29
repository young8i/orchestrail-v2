import json
from dataclasses import dataclass
from types import MappingProxyType
from decimal import Decimal
from datetime import UTC
from fastapi import APIRouter, Depends, Request, Query
from sqlalchemy import select
from orchestrail_v2.persistence import models as m
from . import inputs as i
from .control import WRITE, Tx, uid, event, expired, check_halt
from .auth import roles, get_current_actor
from .errors import fail
from .schemas import Timestamp, Pagination
from pydantic import BaseModel

router = APIRouter(prefix="/v2", responses=WRITE)
MANDATORY = {
    "automated_test": "自动化测试",
    "independent_review": "独立审查",
    "owner_delivery_confirm": "本人确认交付",
    "owner_acceptance": "本人验收",
}
OPTIONAL = {
    "contract_check": "跨仓接口契约静态校验",
    "lint": "静态检查",
    "unit_test": "单元测试",
}


@dataclass(frozen=True)
class WorkflowRelease:
    id: str
    mandatory_checks: tuple[str, ...]
    commands: frozenset[str]


CURRENT = WorkflowRelease(
    "wave1-control-v1",
    tuple(MANDATORY),
    frozenset({"PLAN", "DEVELOP", "STEPS_CONFIRM", "STEPS_CANCEL"}),
)
WORKFLOWS = MappingProxyType({CURRENT.id: CURRENT})


def checks(p):
    configured = {
        c.get("key", c["name"]): c["enabled"]
        for c in json.loads(p.checks_json)
        if c["kind"] == "PROJECT_OPTIONAL"
    }
    return [dict(key=k, name=v, kind="MANDATORY", enabled=True) for k, v in MANDATORY.items()] + [
        dict(
            key=k,
            name=v,
            kind="PROJECT_OPTIONAL",
            enabled=configured.get(k, configured.get(v, False)),
        )
        for k, v in OPTIONAL.items()
    ]


def release(db, p):
    pack = db.scalar(
        select(m.PolicyPackRow)
        .where(m.PolicyPackRow.project_id == p.id)
        .order_by(m.PolicyPackRow.version.desc())
    )
    if not pack:
        pack = m.PolicyPackRow(
            id=p.policy_version if not db.get(m.PolicyPackRow, p.policy_version) else uid(),
            project_id=p.id,
            version=1,
            optional_checks_json={
                c["key"]: c["enabled"] for c in checks(p) if c["kind"] == "PROJECT_OPTIONAL"
            },
            change_reason="初始版本",
            updated_by=p.policy_updated_by or "system",
        )
        p.policy_version = pack.id
        db.add(pack)
        db.flush()
    return pack


@router.post("/projects/{project_id}/policy-packs")
def policy(project_id: i.Id, body: i.Policy, w: Tx) -> i.Governed:
    def apply():
        p = w.project
        flags = {}
        for c in body.optional_checks:
            if c.key in MANDATORY:
                if not c.enabled:
                    fail(422, "MANDATORY_CHECK_LOCKED", missing_items=[c.key])
                continue
            if c.key not in OPTIONAL or c.key in flags:
                fail(422, missing_items=["optional_checks"])
            flags[c.key] = c.enabled
        old = release(w.db, p)
        settings = {**old.optional_checks_json, **flags}
        p.policy_version = uid()
        p.policy_updated_by = w.actor["id"]
        p.policy_updated_at = m.utcnow()
        p.checks_json = json.dumps(
            [{**c, "enabled": settings.get(c["key"], True)} for c in checks(p)]
        )
        w.db.add(
            m.PolicyPackRow(
                id=p.policy_version,
                project_id=p.id,
                version=old.version + 1,
                optional_checks_json=settings,
                change_reason=body.change_reason,
                updated_by=p.policy_updated_by,
            )
        )
        return dict(operation_id=w.key, updated=True, policy_version=p.policy_version)

    return w.run("policy", body, apply, project_id=project_id)


@router.post("/admin/emergency-halts")
def halt(body: i.Halt, w: Tx) -> i.Governed:
    project = body.scope_id if body.scope_type == "PROJECT" else None

    def apply():
        scope = project or w.org
        h = w.db.scalar(
            select(m.EmergencyHaltRow).filter_by(scope_type=body.scope_type, scope_id=scope)
        )
        if not h:
            h = m.EmergencyHaltRow(id=uid(), scope_type=body.scope_type, scope_id=scope)
            w.db.add(h)
        changed = bool(h.active) != body.active or (body.active and h.reason != body.reason)
        h.active, h.reason, h.actor_id, h.updated_at = (
            body.active,
            body.reason,
            w.actor["id"],
            m.utcnow(),
        )
        stmt = select(m.TaskRow).filter_by(org_id=w.org, closure_state="OPEN")
        if project:
            stmt = stmt.filter_by(project_id=project)
        if changed:
            for t in w.db.scalars(stmt.order_by(m.TaskRow.id).with_for_update()):
                if t.active_run_id:
                    t.review_required = True
                event(w.db, t, "紧急停用" if h.active else "停用已解除，请本人复核继续")
        return dict(operation_id=w.key, updated=changed)

    return w.run("halt", body, apply, project_id=project)


def limits(p):
    config = p.admission or {}
    from ..ai.port import mode

    cost = Decimal(str(config.get("estimated_cost", 0 if mode() == "deterministic" else "0.50")))
    return (
        cost,
        Decimal(str(config.get("soft_limit", 1))),
        Decimal(str(config.get("hard_limit", 3))),
    )


@router.post("/admin/budget-overrides")
def budget(body: i.Budget, w: Tx) -> i.Governed:
    def apply():
        check_halt(w.db, w.project)
        t = w.task
        cost, soft, hard = limits(w.project)
        from ..ai import ledger

        if (
            t.active_run_id
            and t.stage_label in ledger.BLOCKS.values()
            and body.revision_id == t.current_revision_id
        ):
            b = ledger.snapshot(w.db, t, w.db.get(m.TaskRunRow, t.active_run_id))["ai_budget"]
            cost = Decimal(b["spent_usd"]) + Decimal(b["projected_next_usd"])
            if cost > hard or t.stage_label == ledger.BLOCKS[ledger.HARD]:
                fail(
                    422,
                    ledger.HARD,
                    revision_id=t.current_revision_id,
                    spent_usd=b["spent_usd"],
                    projected_next_usd=b["projected_next_usd"],
                    hard_limit_usd=str(hard),
                    counts_against_fix_limit=False,
                )
        elif (
            body.revision_id != t.current_revision_id
            or t.stage_label != "ADMISSION_BLOCKED"
            or t.active_run_id
        ):
            fail(409, "APPROVAL_BINDING_INVALIDATED")
        if (
            cost > hard
            or cost <= soft
            or body.extra_amount_limit < cost - soft
            or expired(body.expires_at.astimezone(UTC))
        ):
            fail(422, missing_items=["budget"])
        w.db.merge(
            m.BudgetOverrideRow(
                revision_id=body.revision_id,
                amount=body.extra_amount_limit,
                expires_at=body.expires_at.astimezone(UTC),
                actor_id=w.actor["id"],
                reason=body.reason,
                consumed_at=None,
            )
        )
        event(w.db, t, "软预算已放行，请本人复核继续")
        return dict(operation_id=w.key, updated=True)

    return w.run("budget", body, apply, task_id=body.task_id)


class Audit(BaseModel):
    operation_id: str
    task_id: str | None
    project_id: str | None
    actor_id: str
    action: str
    created_at: Timestamp


class AuditPage(BaseModel):
    items: list[Audit]
    pagination: Pagination


class LostRun(BaseModel):
    task_id: str
    run_id: str
    reason: str
    last_heartbeat: Timestamp


class Node(BaseModel):
    lost_runs: list[LostRun] = []
    node_id: str
    heartbeat: Timestamp
    capabilities: list[str]
    task_ids: list[str]
    queued: int
    status: str


@router.get("/admin/nodes")
def nodes(request: Request, actor=Depends(get_current_actor)) -> list[Node]:
    with request.app.state.session_factory() as db:
        if not {"OPS", "PLATFORM_ADMIN"}.intersection(roles(db, actor)):
            fail(403, "ROLE_FORBIDDEN")
        from .engine import online

        tasks = m.TaskRow
        runs = m.TaskRunRow
        query = (
            select(tasks.id, runs)
            .join(runs, runs.id == tasks.active_run_id)
            .outerjoin(m.Execution, m.Execution.run_id == runs.id)
            .where(tasks.org_id == actor["org_id"],
                   m.Execution.run_id.is_not(None) | (runs.dispatch_mode == "TEMPORAL"))
        )
        if "PLATFORM_ADMIN" not in roles(db, actor):
            query = query.where(
                tasks.project_id.in_(
                    select(m.ProjectRoleRow.project_id).filter_by(user_id=actor["id"], role="OPS")
                )
            )
        grouped = {}
        for task, r in db.execute(query):
            node = db.get(m.Node, r.node_id)
            if node:
                grouped.setdefault(
                    node.id,
                    dict(
                        node_id=node.id,
                        heartbeat=node.heartbeat,
                        capabilities=node.capabilities,
                        status="ONLINE" if online(db, r) else "OFFLINE",
                        task_ids=[],
                        lost_runs=[],
                        queued=0,
                    ),
                )["task_ids"].append(task)
                if not online(db, r) or r.status == "STOP_UNKNOWN":
                    grouped[node.id]["lost_runs"].append(
                        dict(
                            task_id=task,
                            run_id=r.id,
                            reason="停止待核实"
                            if r.status in ("STOP_UNKNOWN", "CANCELLING")
                            else "节点心跳超时",
                            last_heartbeat=node.heartbeat,
                        )
                    )
        return list(grouped.values())


@router.get("/admin/audit-logs")
def audit(
    request: Request,
    task_id: str | None = None,
    repo_key: str | None = None,
    operation_id: str | None = None,
    actor_id: str | None = None,
    action: str | None = None,
    from_time: i.AwareDatetime | None = None,
    to_time: i.AwareDatetime | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    actor=Depends(get_current_actor),
) -> list[Audit] | AuditPage:
    with request.app.state.session_factory() as db:
        assigned = roles(db, actor)
        if not {"AUDITOR", "PLATFORM_ADMIN"}.intersection(assigned):
            fail(403, "ROLE_FORBIDDEN")
        a = m.AuditRow
        stmt = select(a).where(a.org_id == actor["org_id"])
        if "PLATFORM_ADMIN" not in assigned:
            stmt = stmt.where(
                a.project_id.in_(
                    select(m.ProjectRoleRow.project_id).filter_by(
                        user_id=actor["id"], role="AUDITOR"
                    )
                )
            )
        for column, value in [
            (a.task_id, task_id),
            (a.actor_id, actor_id),
            (a.action, action),
            (a.operation_id, operation_id),
        ]:
            if value is not None:
                stmt = stmt.where(column == value)
        if from_time and to_time and from_time > to_time:
            fail(422, missing_items=["from_time", "to_time"])
        if from_time:
            stmt = stmt.where(a.created_at >= from_time.astimezone(UTC))
        if to_time:
            stmt = stmt.where(a.created_at <= to_time.astimezone(UTC))
        rows = [
            row
            for row in db.scalars(stmt.order_by(a.created_at.desc(), a.operation_id))
            if repo_key is None or repo_key in row.record.get("repos", [])
        ]

        if not request.app.state.execution and not any(
            key in request.query_params
            for key in ("page", "page_size", "action", "from_time", "to_time")
        ):
            return rows
        return dict(
            items=rows[(page - 1) * page_size : page * page_size],
            pagination=dict(page=page, page_size=page_size, total=len(rows)),
        )

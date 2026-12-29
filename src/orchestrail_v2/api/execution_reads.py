from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from orchestrail_v2.persistence import models as m

from . import engine as e
from . import inputs as i
from . import lab, wave2_types as wire
from .auth import assert_task_read_access, get_current_actor, roles
from .control import as_utc, WRITE
from .errors import fail, responses

router = APIRouter(prefix="/v2", responses=WRITE)
Actor = Annotated[dict, Depends(get_current_actor)]


@router.get("/tasks/{task_id}/execution", response_model_exclude_unset=True, responses=responses(503))
def execution(task_id: i.Id, request: Request, actor: Actor, raise_on_block: bool = False) -> wire.ExecutionView:
    with request.app.state.session_factory() as db:
        t, owner = assert_task_read_access(db, actor, task_id)
        owner = owner and "DEVELOPER" in roles(db, actor, t.project_id)
        r = db.get(m.TaskRunRow, t.active_run_id) if t.active_run_id else None
        x = db.get(m.Execution, r.id) if r else None
        result = dict(stage=t.stage_label, state_version=t.state_version, run_id=t.active_run_id)
        from ..ai import ledger

        if r and owner:
            result.update(ledger.snapshot(db, t, r))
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
                and r.dispatch_mode == "LOCAL_TICK"
                and x.phase in ("OWNER_HANDOVER", "HANDOVER_CONFLICT")
                and e.online(db, r)
                and e.writable(db, t, db.get(m.ProjectRow, t.project_id), x, x.data["requested"])
            ):
                result["workspaces"] = {k: str(lab.tree(r.id, k)) for k in x.data["requested"]}
        elif owner and t.stage_label in ("CANCELLED", "FAILED") and t.closure_state == "OPEN":
            result["available_actions"] = ["REDO", "CLOSE_" + t.stage_label]
        if r and t.stage_label in (*ledger.BLOCKS.values(), ledger.RETRY):
            result["phase"] = t.stage_label
            project = db.get(m.ProjectRow, t.project_id)
            if (
                owner
                and not t.review_required
                and not e.halts(db, project)
                and project.readiness_status == "READY"
                and (project.admission or {}).get("read_allowed", True) is True
            ):
                result["available_actions"] = ledger.actions(
                    t.stage_label,
                    result["ai_budget"],
                    bool(
                        x
                        and result.get("writable_repos")
                        and x.data["ai_resume"] in ("FIX", "DEVELOP")
                    ),
                )
        if r:
            from ..node.state import projection

            projection(db, t, r, result, owner, raise_on_block)
        return result


def history(db, t):
    return db.scalars(
        select(m.Execution)
        .join(m.TaskRunRow)
        .where(m.TaskRunRow.revision_id == t.current_revision_id)
        .order_by(m.TaskRunRow.run_no)
    ).all()


def report_access(db, t):
    from .lifecycle import retention

    history = retention(db, t)
    if t.closure_state != "OPEN" and history["user_access_expired"]:
        fail(403, "EVIDENCE_RETENTION_EXPIRED", **history)
    if not (db.get(m.ProjectRow, t.project_id).admission or {}).get("report", True):
        fail(403, "ACCEPTANCE_ACCESS_MISSING", missing_access_items=["report"])


@router.get("/tasks/{task_id}/test-reports")
def reports(task_id: i.Id, request: Request, actor: Actor) -> wire.Reports:
    with request.app.state.session_factory() as db:
        t, _ = assert_task_read_access(db, actor, task_id)
        v = db.get(m.TaskRevisionRow, t.current_revision_id)
        report_access(db, t)
        rows = [report for x in history(db, t) for report in x.data["reports"]]
        preview = None
        if rows and t.owner_user_id == actor["id"]:
            lease = db.get(m.TestServiceLeaseRow, rows[-1]["lease_id"])
            if lease and lease.expires_at:
                preview = dict(
                    lease_id=lease.id,
                    preview_path="/preview/" + lease.id + "/",
                    expires_at=as_utc(lease.expires_at),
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
        report_access(db, t)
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

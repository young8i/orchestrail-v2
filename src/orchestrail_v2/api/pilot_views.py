"""Project only authorized ledger fields. Never forward GitLab response bodies."""

from fastapi import APIRouter, Request
from sqlalchemy import select
from orchestrail_v2.persistence import models as m
from . import inputs as i
from .auth import roles
from .control import owner_access
from .errors import fail, responses
from .execution import Actor
from .ledger import url, observed
from .lifecycle import overdue
from .pilot import missing, iso

router = APIRouter(prefix="/v2/_sandbox", responses=responses(401, 403, 404, 409, 422))


def task_fields(db, t, selected, editable):
    if not editable or t.current_revision_id != selected or not t.active_run_id:
        return {}
    x = db.get(m.Execution, t.active_run_id)
    if not x or x.phase not in ("DELIVERING", "WAITING_ACCEPTANCE") or not x.data.get("delivery"):
        return {}
    d = db.get(m.DeliveryRow, x.data["delivery"])
    dec = db.get(m.DecisionRow, d.decision_id)
    result = dict(
        active_delivery_id=d.id,
        delivery_status=d.status,
        approval_expires_at=iso(dec.expires_at),
        delivery_decision_id=dec.id,
        delivery_preflight_id=dec.target_ref,
        delivery_binding_hash=d.binding_hash,
    )
    if x.phase == "WAITING_ACCEPTANCE":
        info = overdue(d)
        result.update(is_overdue=info["is_overdue"], overdue_days=info["days_elapsed"])
    return result


def sandbox_plan(db, task, selected, decisions):
    """Show the planned scope without creating a delivery before approval."""
    refs = db.get(m.TaskRevisionRow, selected).source_refs_json or {}
    dependencies = refs.get("sandbox_dependencies")
    if not dependencies:
        return
    base = dict(task_id=task.id, delivery_id="", mode="REAL", mr_ref=None, mr_url=None)
    if any(d.decision_type == "DELIVERY_CONFIRM_REAL" for d in decisions):
        execution = db.get(m.Execution, task.active_run_id)
        if execution and execution.phase == "PREFLIGHT" and not execution.data.get("delivery"):
            for key, sha in sorted(execution.data["commits"].items()):
                if sha != execution.data["heads"][key]:
                    yield dict(
                        **base, repo_key=key, tested_commit=sha, target_branch="main",
                        action_kind="CREATE_MR", repo_status="PENDING", merge_state="UNKNOWN",
                        summary="受测提交待确认整单交付",
                    )
    for dependency in dependencies:
        yield dict(
            **base, **dependency, action_kind="PLANNED_NOOP", tested_commit="",
            repo_status="PLANNED_NOOP", merge_state="NOOP",
        )


def ledger_rows(db, actor, git, rows):
    for a in rows:
        d = db.get(m.DeliveryRow, a.delivery_id)
        if not d or not d.context or d.mode != "REAL":
            yield dict(vars(a), mr_url=None) if git and a.mode == "REAL" else a
            continue
        t = db.get(m.TaskRow, a.task_id)
        p = db.get(m.ProjectRow, t.project_id)
        allowed = bool(
            git
            and actor["id"] == t.owner_user_id
            and "DEVELOPER" in roles(db, actor, p.id)
            and not missing(p, t, [a.repo_key], git)
        )
        plan = d.context["plan"][a.repo_key]
        yield dict(
            vars(a),
            mr_url=url(d, a, git) if allowed else None,
            owner_can_access_mr=allowed,
            observed_at=observed(db, a),
            last_verified_at=observed(db, a, True),
            delivery_status=d.status,
            **{
                k: plan.get(k)
                for k in (
                    "source_branch",
                    "frozen_target_head",
                    "re_delivery_branch",
                    "previous_mr_state",
                    "expected_source_head_sha",
                    "remote_source_head_sha",
                )
            },
        )


@router.get("/mrs/{delivery_id}/{repo_key}")
def local_mr(delivery_id: i.Id, repo_key: i.Id, request: Request, actor: Actor) -> dict[str, str]:
    """Read-only local MR summary, available only in the isolated pilot."""
    git = request.app.state.pilot
    if not git:
        fail(404)
    with request.app.state.session_factory() as db:
        a = db.scalar(
            select(m.DeliveryRepoRow).filter_by(
                delivery_id=delivery_id, repo_key=repo_key, mode="REAL"
            )
        )
        if not a or not a.mr_ref:
            fail(404)
        t = db.get(m.TaskRow, a.task_id)
        owner_access(db, actor, t)
        if missing(db.get(m.ProjectRow, t.project_id), t, [repo_key], git):
            fail(403, "ACCEPTANCE_ACCESS_MISSING", missing_access_items=[repo_key])
        d = db.get(m.DeliveryRow, delivery_id)
        if not d or not d.context:
            fail(404)
        plan = d.context["plan"][repo_key]
        try:
            item = git.service.fetch_mr_observation(
                d.run_id + "/" + repo_key, int(a.mr_ref[1:]), repo_key=repo_key
            )
        except Exception:
            fail(
                409,
                "PREVIOUS_MR_STATE_UNKNOWN",
                repo_key=repo_key,
                previous_mr_ref=a.mr_ref,
                candidate_mrs=[],
            )
        return dict(
            repo_key=repo_key,
            source_branch=plan["source_branch"],
            target_branch=a.target_branch,
            tested_commit=a.tested_commit,
            **item,
        )

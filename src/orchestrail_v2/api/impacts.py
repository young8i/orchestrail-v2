from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from sqlalchemy import update

from orchestrail_v2.persistence import models as m

from . import engine as e
from . import inputs as i
from . import lab, wave2_types as wire
from .auth import get_current_actor
from .control import WRITE, Tx, fingerprint, uid
from .errors import fail
from .plans import invalid
from .execution import current, response
from .tasks import repos

router = APIRouter(prefix="/v2", responses=WRITE)
Actor = Annotated[dict, Depends(get_current_actor)]


class Impact(i.Expected):
    kind: Literal["ADD_REPO", "BASELINE_CHANGED", "BUSINESS_IMPACT", "APPROACH"]
    assessment: i.Text
    repo_key: i.Id | None = None


class Choice(i.Expected):
    expected_todo_version: i.Version
    choice: Literal["ACCEPT", "REPLAN", "ISOLATE"]


@router.post("/tasks/{task_id}/impacts")
def impact(task_id: i.Id, body: Impact, w: Tx) -> wire.StepResult:
    def apply():
        r, x = current(
            w, body, "DEVELOP", "TEST", "FIX", "REVIEW", "PREFLIGHT", "BASELINE_CHANGED"
        )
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
                    [
                        "DELIVERY_CONFIRM_SIMULATION",
                        "DELIVERY_CONFIRM_REAL",
                        "NOOP_CLOSE_CONFIRM",
                    ]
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
def resolve_impact(
    task_id: i.Id, impact_id: i.Id, body: Choice, w: Tx
) -> wire.StepResult:
    def apply():
        r, x = current(w, body, "IMPACT_PENDING")
        item = x.data["impact"]
        if (
            item["id"] != impact_id
            or item["todo_version"] != body.expected_todo_version
        ):
            fail(409, "STALE_TODO_VERSION")
        d = w.db.get(m.DecisionRow, impact_id, with_for_update=True)
        apply_choice(w, r, x, d, body.choice)
        return response(w)

    return w.run("resolve-impact", body, apply, task_id=task_id)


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
        changes.update(
            keys=[*x.data["keys"], item["repo_key"]], baselines=repos(w.project)
        )
        phase = "DEVELOP"
    elif item["kind"] == "BASELINE_CHANGED":
        if choice != "ACCEPT" or item.get("new", repos(w.project)) != repos(w.project):
            invalid()
        changes.update(
            baselines=repos(w.project),
            heads={
                k: lab.git(lab.tree(r.id, k), "rev-parse", "main")
                for k in x.data["heads"]
            },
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
            or payload.confirmed_extra_tests
            != ctx["baseline_impact"]["affected_testcases"]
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

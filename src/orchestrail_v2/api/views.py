from sqlalchemy import select
from orchestrail_v2.persistence import models as m
from .control import halts
from .tasks import DRAFT, missing, in_flight


def detail_fields(db, t, actor, selected, editable, decisions):
    p = db.get(m.ProjectRow, t.project_id)
    r = db.get(m.TaskRevisionRow, selected)
    run = db.get(m.TaskRunRow, t.active_run_id) if t.active_run_id else None
    stops = halts(db, p)
    actions = []
    items = []
    if editable:
        if not r.pinned_policy_release_id and t.stage_label in DRAFT:
            items = missing(db, actor, t, r, p)
            actions = ["PATCH"]
            if t.stage_label == "DRAFT" and not stops:
                actions.append("SUBMIT_INITIAL")
            if t.stage_label == "ADMISSION_BLOCKED" and not stops:
                actions.append("RESUME")
        elif not run and r.pinned_policy_release_id and t.closure_state == "OPEN" and not stops:
            actions = ["SWITCH_NEW_REVISION"]
        elif run and not stops:
            if t.review_required and r.workflow_release_id:
                actions = ["RESUME"]
            elif (run.node_id == "CONTROL_ONLY" and not run.workflow_exec_id) or (
                run.dispatch_mode == "TEMPORAL" and run.status in ("PLANNING", "WAITING_PLAN")
            ):
                actions = ["SWITCH_NEW_REVISION"]
                if run.approved_plan_id and not run.testing_started_at and not decisions:
                    actions.append("STEPS_SUPPLEMENT")
                for d in decisions:
                    if d.decision_type == "PLAN_CONFIRM":
                        actions += [
                            "NEXT_REVISION_DRAFT",
                            "EDIT_TESTCASES",
                            "CONFIRM",
                            "REJECT_REPLAN",
                        ]
                    if d.decision_type == "STEPS_SUPPLEMENT_CONFIRM":
                        actions += ["CONFIRM", "CANCEL"]
            elif any(d.decision_type == "OWNER_ACCEPTANCE" for d in decisions):
                actions = ["NEXT_REVISION_DRAFT"]
    if editable and run and run.workflow_exec_id and not stops and not t.review_required:
        x = db.get(m.Execution, run.id)
        if x:
            from .engine import actions as execution_actions

            actions = execution_actions(x)
            if not run.testing_started_at and not decisions and run.status == "RUNNING":
                actions.append("STEPS_SUPPLEMENT")
            if any(d.decision_type == "STEPS_SUPPLEMENT_CONFIRM" for d in decisions):
                actions += ["CONFIRM", "CANCEL"]
    from ..ai import ledger

    if (
        run
        and editable
        and not stops
        and not t.review_required
        and t.stage_label in (*ledger.BLOCKS.values(), ledger.RETRY)
    ):
        from .engine import writable

        x = db.get(m.Execution, run.id)
        can_write = (
            x
            and x.data["ai_resume"] in ("FIX", "DEVELOP")
            and any(writable(db, t, p, x, [k]) for k in x.data["keys"])
        )
        actions = ledger.actions(t.stage_label, ledger.snapshot(db, t, run)["ai_budget"], can_write)
    if "SWITCH_NEW_REVISION" in actions and in_flight(db, t):
        actions.remove("SWITCH_NEW_REVISION")
    versions = m.PlanVersionRow
    runs = m.TaskRunRow
    rejected = {
        d.target_ref: d.resolution["reason"]
        for d in db.scalars(
            select(m.DecisionRow).filter_by(task_id=t.id, revision_id=selected, status="RESOLVED")
        )
        if d.resolution and d.resolution["action"] == "REJECT_REPLAN"
    }
    plans = [
        dict(
            **v.snapshot,
            plan_version_id=v.id,
            plan_no=v.plan_no,
            run_id=v.run_id,
            status=v.status,
            rejection_reason=rejected.get(v.id),
        )
        for v in db.scalars(
            select(versions)
            .join(runs)
            .where(runs.task_id == t.id, runs.revision_id == selected)
            .order_by(runs.run_no, versions.plan_no)
        )
        if v.snapshot
    ]
    return dict(
        available_actions=actions,
        missing_admission_items=items,
        plan_versions=plans,
        next_revision_draft=t.next_draft if editable else None,
        emergency_halts=stops,
    )

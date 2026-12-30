"""Owner-only acceptance and revision lifecycle."""

import json
from fastapi import APIRouter, Request
from sqlalchemy import select, update
from orchestrail_v2.persistence import models as m
from . import (
    engine as e,
    inputs as i,
    pilot_types as types,
    ledger as l,
    lifecycle as life,
)
from .control import WRITE, Tx, owner_access, expired, event, state, uid, check_halt, fingerprint
from .execution import Actor
from .errors import fail, responses
from .pilot import missing, require_access, remote, iso
from .plans import invalid, append
from .auth import roles
from ..workspace import registry
from .simulation import command_evidence

router = APIRouter(prefix="/v2/tasks/{task_id}", responses=WRITE)


def evidence_ok(db, t, p, d, x):
    if not registry.real(p):
        return True
    run = db.get(m.TaskRunRow, d.run_id)
    return (
        x.data.get("real_git") is True
        and x.data["commits"] == {k: v["tested_commit"] for k, v in d.context["plan"].items()}
        and bool(command_evidence(db, t, p, run, x.data))
    )


def activate(w, d):
    db, t = w.db, w.task
    if d.mode != "REAL" or not evidence_ok(db, t, w.project, d, db.get(m.Execution, d.run_id)):
        fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
    require_access(w, d.context["plan"])
    bad = l.verify_all(db, remote(w), d)
    if bad:
        fail(422, "ACCEPTANCE_MR_NOT_VERIFIED", delivery_id=d.id, unverified_repos=bad)
    key = uid()
    db.execute(
        update(m.TestServiceLeaseRow)
        .filter_by(run_id=d.run_id, status="READY")
        .values(status="STOPPED")
    )
    d.context = dict(
        d.context,
        waiting_since=iso(m.utcnow()),
        acceptance=key,
        plan={
            a.repo_key: dict(d.context["plan"][a.repo_key], mr_ref=a.mr_ref) for a in l.rows(db, d)
        },
    )
    life.provision(db, t, d)
    d.status = "ALL_VERIFIED"
    d.can_enter_acceptance = True
    db.add(
        m.DecisionRow(
            id=key,
            org_id=t.org_id,
            task_id=t.id,
            revision_id=t.current_revision_id,
            run_id=d.run_id,
            owner_user_id=t.owner_user_id,
            decision_type="ACCEPTANCE_DECIDE",
            target_ref=d.id,
            binding_hash=d.binding_hash,
            title="请验收整单交付",
        )
    )
    e.transition(db, t, db.get(m.Execution, d.run_id), "WAITING_ACCEPTANCE")


def current(db, t):
    if t.stage_label != "WAITING_ACCEPTANCE" or not t.active_run_id:
        fail(422, "ACCEPTANCE_MR_NOT_VERIFIED", unverified_repos=[])
    x = db.get(m.Execution, t.active_run_id)
    d = db.get(m.DeliveryRow, x.data["delivery"])
    if not d.can_enter_acceptance or d.mode != "REAL":
        invalid()
    lease = db.get(m.TestServiceLeaseRow, d.context["lease"])
    if (
        not lease
        or lease.task_id != t.id
        or lease.revision_id != t.current_revision_id
        or lease.run_id != d.run_id
        or d.run_id != t.active_run_id
        or (lease.workspace_metadata or {}).get("preview_mode", registry.MANAGED)
        != x.data.get("preview_mode", registry.MANAGED)
    ):
        invalid()
    if x.data.get("real_git"):
        ref = lease.snapshot_manifest_ref
        snap = db.get(m.PilotRecord, ref.removeprefix("snap://"))
        if (
            lease.tested_commits_hash != fingerprint(x.data["commits"])
            or lease.workspace_metadata["target_branches"] != x.data["target_branches"]
            or not snap
            or snap.kind != "SNAPSHOT"
            or snap.task_id != t.id
            or snap.data.get("run") != d.run_id
            or lease.endpoint_token_hash != fingerprint([lease.id, ref, snap.data])
            or snap.data["manifest"]["commits"] != x.data["commits"]
            or snap.data["manifest"]["config"] != x.data["registry_binding"]
        ):
            invalid()
    return d, x, lease


@router.get("/acceptance-workspace")
def workspace(task_id: i.Id, request: Request, actor: Actor) -> types.Workspace:
    with request.app.state.session_factory() as db:
        t = db.get(m.TaskRow, task_id)
        owner_access(db, actor, t)
        d, x, lease = current(db, t)
        from ..infra.gitlab import for_project

        p = db.get(m.ProjectRow, t.project_id)
        git = for_project(p, request.app.state.pilot)
        if not git:
            fail(422, "REAL_DELIVERY_NOT_ENABLED")
        miss = missing(p, t, d.context["plan"], git)
        bad = l.verify_all(db, git, d)
        if not evidence_ok(db, t, p, d, x) and "report" not in miss:
            miss.append("report")
        if not (p.admission or {}).get("read_allowed", True):
            fail(403, "PERMISSION_REVOKED")
        v = db.get(m.TaskRevisionRow, t.current_revision_id)
        report = x.data["reports"][-1]
        count = len(report["ac_results"])
        repos = [
            dict(
                repo_key=a.repo_key,
                action_kind=a.action_kind,
                tested_commit=a.tested_commit,
                target_branch=a.target_branch,
                mr_ref=a.mr_ref,
                mr_url=l.url(d, a, git) if a.repo_key not in miss else None,
                owner_can_access_mr=a.repo_key not in miss,
                merge_state=a.merge_state,
                observed_at=l.observed(db, a),
            )
            for a in l.rows(db, d)
        ]
        return dict(
            task_id=t.id,
            revision_id=v.id,
            run_id=d.run_id,
            delivery_id=d.id,
            state_version=t.state_version,
            acceptance_decision_id=d.context["acceptance"],
            acceptance_todo_version=db.get(m.DecisionRow, d.context["acceptance"]).todo_version,
            can_submit_acceptance=not miss
            and not bad
            and not t.review_required
            and lease.status == "READY"
            and not expired(lease.expires_at),
            access_checks=dict(
                preview_service_accessible="preview" not in miss,
                test_report_accessible="report" not in miss,
                all_required_mrs_accessible=not set(miss).intersection(d.context["plan"]),
                missing_access_items=miss,
            ),
            preview_service=dict(life.preview(lease), preview_path=None)
            if "preview" in miss
            else life.preview(lease),
            test_report_summary={}
            if "report" in miss
            else dict(
                latest_round_no=report["round_no"],
                fix_rounds_used=v.fix_rounds_used,
                fix_rounds_limit=v.fix_rounds_limit,
                outcome_category=report["outcome_category"],
                ac_total=count,
                ac_passed=count,
                sanitized_all_clean=True,
            ),
            review_summary={}
            if "report" in miss
            else dict(verdict=x.data["reviews"][-1]["verdict"]),
            repositories=repos,
            overdue_status=life.overdue(d),
            next_revision_draft=dict(
                exists=bool(t.next_draft),
                updated_at=iso(t.updated_at) if t.next_draft else None,
            ),
        )


@router.post("/acceptance-service/restart")
def restart(task_id: i.Id, body: types.Restart, w: Tx) -> types.Restarted:
    def apply():
        state(w.task, body.expected_state_version)
        check_halt(w.db, w.project)
        d, x, lease = current(w.db, w.task)
        require_access(w, d.context["plan"])
        if w.task.review_required:
            invalid()
        if (
            x.data.get("preview_mode") == registry.HEADLESS
            or body.previous_lease_id != lease.id
            or not expired(lease.expires_at)
        ):
            invalid()
        if lease.status == "READY":
            lease.status = "STOPPED_EXPIRED"
            life.signal(w.db, w.task, lease)
        new = life.provision(w.db, w.task, d, lease)
        event(w.db, w.task, "原版验收服务已重启")
        return dict(**life.preview(new), operation_id=w.key, state_version=w.task.state_version)

    return w.run("restart", body, apply, task_id=task_id)


def repair(db, t, r, x, d, git):
    heads = dict(x.data["heads"])
    if d:
        l.check_scope(db, git, d)
        for a in l.rows(db, d):
            if not a.mr_ref:
                continue
            try:
                observed = git.service.fetch_mr_observation(
                    r.id + "/" + a.repo_key, int(a.mr_ref[1:]), repo_key=a.repo_key
                )
                if "drill_target" in x.data:
                    from .pilot import candidates

                    items = candidates(
                        git, r.id, a.repo_key, d.context["plan"][a.repo_key]["source_branch"]
                    )
                    if (
                        len(items) != 1
                        or f"!{items[0]['iid']}" != a.mr_ref
                        or items[0]["state"].upper() != observed["merge_state"]
                    ):
                        raise ValueError("MR drift")
                head = git.head(r.id, a.repo_key, a.target_branch)
            except Exception:
                fail(
                    409,
                    "PREVIOUS_MR_STATE_UNKNOWN",
                    repo_key=a.repo_key,
                    candidate_mrs=[],
                )
            if observed["merge_state"] == "MERGED" and head == a.tested_commit:
                heads[a.repo_key] = head
            elif head != a.target_head:
                fail(
                    409,
                    "TARGET_BRANCH_ADVANCED",
                    repo_key=a.repo_key,
                    current_target_head=head,
                    frozen_target_head=a.target_head,
                )
    if d and x.data.get("real_git"):
        life.record(db, t, "REPRODUCTION", delivery=d.id, preview_mode=x.data["preview_mode"])
    elif d and x.data["commits"]:
        next_page = x.data.get("generation", 1) + 1
        original = e.files(r.id, x.data["commits"])
        life.record(
            db,
            t,
            "REPRODUCTION",
            delivery=d.id,
            page=next_page,
            missing_page=f"/api/order/{next_page}" not in original,
        )
    t.active_run_id = r.id
    r.status = "RUNNING"
    r.attempt_fence_token += 1
    e.transition(
        db,
        t,
        x,
        "FIX"
        if db.get(m.TaskRevisionRow, r.revision_id).fix_rounds_used < 3
        else "FIX_ROUNDS_EXHAUSTED",
        prior_delivery=d.id if d else None,
        generation=x.data.get("generation", 1) + 1,
        repair_heads=heads,
        reused=False,
    )


def decide(w, r, x, dec, b):
    db, t = w.db, w.task
    d, x, lease = current(db, t)
    if dec.id != d.context["acceptance"] or dec.target_ref != d.id:
        invalid()
    l.unlocked(db, d)
    payload = b.payload
    if b.action == "ABANDON_ACCEPTANCE" and b.reason and isinstance(payload, i.LegacyPlan):
        l.legacy(db, d, payload)
        life.close(db, t, d, "ACCEPTANCE_ABANDONED")
    else:
        require_access(w, d.context["plan"])
        bad = l.verify_all(db, remote(w), d)
        if bad and b.action == "ACCEPT_PASS":
            fail(
                422,
                "ACCEPTANCE_MR_NOT_VERIFIED",
                delivery_id=d.id,
                unverified_repos=bad,
            )
        if b.action == "ACCEPT_PASS" and (payload is None or isinstance(payload, i.AcceptanceNote)):
            if not evidence_ok(db, t, w.project, d, x):
                fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
            if lease.status != "READY" or expired(lease.expires_at):
                fail(403, "ACCEPTANCE_ACCESS_MISSING", missing_access_items=["preview"])
            life.close(db, t, d, "COMPLETED")
        elif b.action == "REJECT_RETURN" and isinstance(payload, i.Rejection):
            old = db.get(m.PlanVersionRow, r.approved_plan_id).snapshot
            cases = {c["id"]: c for c in old["testcases"]}
            known = {c["ac_id"] for c in cases.values()}
            if (
                not set(payload.failed_ac_ids) <= known
                or not {c.ac_id for c in payload.updated_testcases} <= set(payload.failed_ac_ids)
                or len({c.id for c in payload.updated_testcases}) != len(payload.updated_testcases)
                or any(
                    c.id in cases and cases[c.id]["ac_id"] != c.ac_id
                    for c in payload.updated_testcases
                )
            ):
                fail(422, missing_items=["failed_ac_ids"])
            cases.update({c.id: c.model_dump() for c in payload.updated_testcases})
            r.approved_plan_id = append(
                db,
                r,
                old["plan"],
                list(cases.values()),
                old["repo_baselines"],
                "APPROVED",
                changed=payload.failed_ac_ids,
            ).id
            repair(db, t, r, x, d, remote(w))
        else:
            invalid()
    life.record(db, t, "ACCEPTANCE", delivery=d.id, action=b.action, details=b.model_dump())
    life.stop(db, lease)
    lease.status = "STOPPED"
    life.signal(db, t, lease)


@router.get("/retention")
def retention(task_id: i.Id, request: Request, actor: Actor) -> types.Retention:
    with request.app.state.session_factory() as db:
        t = db.get(m.TaskRow, task_id)
        if not t or actor["org_id"] != t.org_id:
            fail(404)
        if "AUDITOR" not in roles(db, actor, t.project_id):
            owner_access(db, actor, t)
        return life.retention(db, t)


@router.post("/reopen", responses=responses(503))
def reopen(task_id: i.Id, body: types.Reopen, w: Tx) -> types.Reopened:
    def apply():
        t, db = w.task, w.db
        state(t, body.expected_state_version)
        check_halt(db, w.project)
        if t.active_run_id or (t.closure_state == "OPEN" and t.stage_label != "CANCELLED"):
            invalid()
        v = db.get(m.TaskRevisionRow, t.current_revision_id)
        r = db.scalar(
            select(m.TaskRunRow)
            .filter_by(revision_id=v.id)
            .order_by(m.TaskRunRow.created_at.desc())
        )
        x = db.get(m.Execution, r.id) if r else None
        d = db.get(m.DeliveryRow, x.data["delivery"]) if x and x.data.get("delivery") else None
        if d:
            unmerged = []
            for a in l.rows(db, d):
                if a.mr_ref:
                    try:
                        obs = remote(w).service.fetch_mr_observation(
                            r.id + "/" + a.repo_key,
                            int(a.mr_ref[1:]),
                            repo_key=a.repo_key,
                        )
                        if obs["merge_state"] == "MERGED" and obs["sha"] == a.tested_commit:
                            continue
                    except Exception:
                        pass
                    unmerged.append(dict(repo_key=a.repo_key, mr_ref=a.mr_ref))
            if unmerged and not (
                body.unmerged_mr_dependency_ack and body.unmerged_mr_dependency_ack.acknowledged
            ):
                fail(422, "UNMERGED_MR_DEPENDENCY_REQUIRED", unmerged_mrs=unmerged)
        key = life.record(
            db,
            t,
            "REOPEN",
            old_revision=v.id,
            closure=t.closure_state,
            details=body.model_dump(),
        )
        t.closure_state = "OPEN"
        if body.reopen_mode == "NEW_REVISION":
            if not body.new_revision_goal or not body.new_acceptance_criteria:
                fail(422, missing_items=["new_revision_goal", "new_acceptance_criteria"])
            v = m.TaskRevisionRow(
                id=uid(),
                task_id=t.id,
                parent_revision_id=v.id,
                revision_no=v.revision_no + 1,
                goal=body.new_revision_goal,
                pinned_policy_release_id="",
                delivery_mode=v.delivery_mode,
                acceptance_criteria_json=json.dumps(
                    [c.model_dump() for c in body.new_acceptance_criteria]
                ),
            )
            t.current_revision_id = v.id
            db.add(v)
            from .tasks import start

            response = start(w, v)
            if not isinstance(response, dict):
                fail(response.status_code, missing_items=["admission"])
        elif x and x.data["commits"]:
            from ..node.recovery import reserve_reopen, reopen as wake

            reserve_reopen(w, v, r)
            repair(db, t, r, x, d, remote(w) if d else None)
            wake(w, r, key)
        else:
            from .tasks import start

            response = start(w, v)
            if not isinstance(response, dict):
                fail(response.status_code, missing_items=["admission"])
        return dict(
            task_id=t.id,
            reopen_id=key,
            reopen_mode=body.reopen_mode,
            active_revision_id=v.id,
            revision_no=v.revision_no,
            state_version=t.state_version,
            operation_id=w.key,
        )

    return w.run("reopen", body, apply, task_id=task_id)

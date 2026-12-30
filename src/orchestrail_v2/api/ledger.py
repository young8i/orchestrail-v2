"""Per-effect ledger and fresh GitLab checks."""

from fastapi import HTTPException
from sqlalchemy import select
from ..workspace import registry
from orchestrail_v2.persistence import models as m
from .control import event, fingerprint
from .errors import fail
from .pilot import base, candidates, check_time, iso, remote
from .plans import active, invalid

DONE = {"PLANNED_NOOP", "MR_VERIFIED", "REUSED_MR"}
UNKNOWN = {"WRITE_UNKNOWN", "IN_FLIGHT"}


def rows(db, d):
    return db.scalars(
        select(m.DeliveryRepoRow).filter_by(delivery_id=d.id).order_by(m.DeliveryRepoRow.repo_key)
    ).all()


def delivery(w, key, live=True):
    git = remote(w)
    d = w.db.get(m.DeliveryRow, key)
    if not d or d.mode != "REAL" or not d.context:
        fail(404)
    run = w.db.get(m.TaskRunRow, d.run_id)
    if run.task_id != w.task.id:
        fail(404)
    if live and (
        w.task.active_run_id != run.id
        or w.task.stage_label != "DELIVERING"
        or w.db.get(m.Execution, run.id).data.get("delivery") != d.id
    ):
        invalid()
    check_scope(w.db, git, d)
    return d


def check_scope(db, git, d):
    from .drill190 import scope, REPOS

    drill = scope(git)
    plan = (d.context or {}).get("plan")
    if not isinstance(plan, dict) or not all(isinstance(item, dict) for item in plan.values()):
        invalid()
    r = db.get(m.TaskRunRow, d.run_id)
    if not drill:
        from . import lab
        from ..infra.gitlab import GenericGitLabAdapter, for_project

        if not isinstance(git, GenericGitLabAdapter):
            if any(p.get("target_branch") != lab.TEMPLATE_BRANCH for p in plan.values()):
                invalid()
            return
        task = db.get(m.TaskRow, r.task_id)
        project = db.get(m.ProjectRow, task.project_id)
        data = db.get(m.Execution, d.run_id).data
        bound = rows(db, d)
        decision = db.get(m.DecisionRow, d.decision_id)
        if (
            git is not for_project(project, db.info.get("pilot"))
            or d.context.get("project_id") != project.id
            or not data.get("real_git")
            or registry.binding(project) != data["registry_binding"]
            or not plan
            or set(plan) != set(data["keys"])
            or set(plan) != {a.repo_key for a in bound}
            or not decision
            or decision.status != "RESOLVED"
            or decision.decision_type != "DELIVERY_CONFIRM_REAL"
            or decision.task_id != task.id
            or decision.run_id != r.id
            or decision.revision_id != r.revision_id
            or decision.binding_hash != d.binding_hash
            or decision.owner_user_id != task.owner_user_id
            or (decision.resolution or {}).get("delivery_id") != d.id
            or decision.resolution.get("action") != "CONFIRM_REAL_DELIVERY"
            or decision.resolution.get("actor_id") != task.owner_user_id
        ):
            invalid()
        for a in bound:
            k = a.repo_key
            p = plan[k]
            if (
                a.task_id != task.id
                or a.revision_id != r.revision_id
                or a.mode != "REAL"
                or p["repo_key"] != k
                or a.action_kind != p["action_kind"]
                or a.target_branch != p["target_branch"]
                or a.target_branch != data["target_branches"].get(k)
                or a.target_branch != git.projects[k]["target_branch"]
                or git.projects[k]["role"] != "MODIFIABLE"
                or a.tested_commit != p["tested_commit"]
                or a.target_head != p["frozen_target_head"]
                or a.previous_mr_ref != p["previous_mr_ref"]
                or ("mr_ref" in p and a.mr_ref != p["mr_ref"])
            ):
                invalid()
        check_plan_hash(d, plan)
        return
    if (
        not r
        or not d.context.get("base")
        or not db.get(m.Execution, r.id)
        or git is not db.info.get("pilot")
    ):
        invalid()
    drill.check(db.get(m.TaskRow, r.task_id), r, plan)
    bound = rows(db, d)
    decision = db.get(m.DecisionRow, d.decision_id)
    if (
        db.get(m.Execution, r.id).data.get("drill_target") != drill.target
        or len(bound) != 2
        or {a.repo_key for a in bound} != REPOS
        or not decision
        or decision.task_id != drill.task
        or decision.run_id != drill.run
        or decision.revision_id != drill.revision
        or decision.binding_hash != d.binding_hash
        or decision.owner_user_id != "wang"
        or decision.decision_type != "DELIVERY_CONFIRM_REAL"
        or decision.status != "RESOLVED"
        or not decision.resolution
        or decision.resolution.get("delivery_id") != d.id
        or decision.resolution.get("action") != "CONFIRM_REAL_DELIVERY"
        or decision.resolution.get("actor_id") != "wang"
    ):
        invalid()
    for a in bound:
        drill.pair(d.run_id, a, plan.get(a.repo_key))
        if "mr_ref" in plan[a.repo_key] and a.mr_ref != plan[a.repo_key]["mr_ref"]:
            invalid()
    check_plan_hash(d, plan)


def check_plan_hash(d, plan):
    frozen = [{k: v for k, v in plan[key].items() if k != "mr_ref"} for key in sorted(plan)]
    if "sha256:" + fingerprint([d.context["base"], frozen]) != d.binding_hash:
        invalid()


def unlocked(db, d):
    unknown = [a.repo_key for a in rows(db, d) if a.repo_status in UNKNOWN]
    if unknown:
        fail(
            409,
            "PARTIAL_DELIVERY_UNRECONCILED",
            delivery_id=d.id,
            unknown_repos=unknown,
        )


def notify(db, t, d, a):
    event(
        db,
        t,
        "仓库交付状态更新",
        False,
        notice=dict(
            event="delivery_repo_updated",
            data=dict(
                delivery_id=d.id,
                repo_key=a.repo_key,
                repo_status=a.repo_status,
                delivery_status=d.status,
                state_version=t.state_version,
            ),
        ),
    )


def request(git, d, a):
    from .drill190 import scope

    drill = scope(git)
    plan = d.context["plan"][a.repo_key]
    if drill:
        drill.pair(d.run_id, a, plan)
    req = git.request(d.run_id, a, plan["source_branch"])
    if drill and (
        req.target_branch != drill.target
        or req.task_id != drill.task
        or req.delivery_id != d.id
        or req.revision_id != drill.revision
        or req.source_branch != plan["source_branch"]
        or req.repo_key != a.repo_key
        or req.tested_commit_sha != a.tested_commit
        or req.frozen_target_head != a.target_head
    ):
        invalid()
    return req


def attempt(db, a, kind):
    return db.scalar(
        select(m.DeliveryAttemptRow).filter_by(delivery_repo_id=a.id, effect_type=kind)
    )


def observed(db, a, success=False):
    o = m.DeliveryObservationRow
    q = (
        select(o.observed_at)
        .join(m.DeliveryAttemptRow)
        .filter(m.DeliveryAttemptRow.delivery_repo_id == a.id)
    )
    if success:
        q = q.where(o.merge_state.in_(["OPENED", "CLOSED", "MERGED"]))
    return iso(db.scalar(q.order_by(o.observed_at.desc())))


def observe(db, at, ref, status):
    from .control import uid

    db.add(
        m.DeliveryObservationRow(
            id=uid(),
            attempt_id=at.id,
            remote_ref=ref or "NONE",
            observed_at=m.utcnow(),
            merge_state=status,
        )
    )


def verified(db, a, at, mr):
    a.mr_ref = a.verified_mr_ref = at.remote_ref = f"!{mr['iid']}"
    a.merge_state = mr["state"].upper()
    a.repo_status = at.attempt_status = "MR_VERIFIED"
    observe(db, at, a.mr_ref, a.merge_state)


def url(d, a, git=None):
    from ..infra.gitlab import ProjectGitLab

    if isinstance(git, ProjectGitLab):
        project_id = d.context.get("project_id", "mall-core")
        git = git.demo if project_id == "mall-core" else git.adapters.get(project_id)
        if not git:
            return None
    if a.mr_ref and getattr(git, "live", False):
        return (
            git.base + "/" + git.projects[a.repo_key]["path"] + "/-/merge_requests/" + a.mr_ref[1:]
        )
    if a.mr_ref:
        return f"/v2/_sandbox/mrs/{d.id}/{a.repo_key}"


def verify_all(db, git, d):
    check_scope(db, git, d)
    repos = rows(db, d)
    bad = list(set(d.context["plan"]) - {a.repo_key for a in repos})
    for a in repos:
        plan = d.context["plan"].get(a.repo_key)
        if (
            not plan
            or a.tested_commit != plan["tested_commit"]
            or a.action_kind != plan["action_kind"]
            or (a.repo_status == "PLANNED_NOOP") != (plan["action_kind"] == "PLANNED_NOOP")
        ):
            bad.append(a.repo_key)
            continue
        if a.repo_status == "PLANNED_NOOP":
            continue
        try:
            items = candidates(git, d.run_id, a.repo_key, request(git, d, a).source_branch)
            if (
                a.repo_status in DONE
                and len(items) == 1
                and exact(items[0], a)
                and f"!{items[0]['iid']}" == a.mr_ref
            ):
                continue
        except HTTPException:
            raise
        except Exception:
            pass
        bad.append(a.repo_key)
    return bad


def exact(item, a):
    return (
        item["sha"] == a.tested_commit
        and item["target_branch"] == a.target_branch
        and item["state"] in ("opened", "merged")
    )


def guard(w, d, b, a, kind):
    git = remote(w)
    r = active(w)
    x = w.db.get(m.Execution, r.id)
    dec = w.db.get(m.DecisionRow, b.decision_id)
    if (
        not dec
        or dec.id != d.decision_id
        or dec.owner_user_id != w.actor["id"]
        or dec.task_id != w.task.id
        or dec.revision_id != r.revision_id
        or dec.run_id != r.id
        or dec.decision_type != "DELIVERY_CONFIRM_REAL"
        or dec.status != "RESOLVED"
        or (dec.resolution or {}).get("action") != "CONFIRM_REAL_DELIVERY"
        or dec.resolution.get("actor_id") != w.actor["id"]
        or dec.resolution.get("delivery_id") != d.id
        or a.task_id != w.task.id
        or a.revision_id != r.revision_id
        or a.delivery_id != d.id
        or a.mode != "REAL"
        or dec.target_ref != b.preflight_id
        or dec.binding_hash != d.binding_hash
        or b.binding_hash != d.binding_hash
        or d.context.get("frozen")
    ):
        invalid()
    check_time(dec)
    data = base(w, r, x)
    plan = d.context["plan"]
    if {a.repo_key for a in rows(w.db, d)} != set(plan):
        invalid()
    if (
        "sha256:" + fingerprint([data["binding_hash"], [plan[k] for k in sorted(plan)]])
        != d.binding_hash
    ):
        invalid()
    check_scope(w.db, git, d)
    for k, p in plan.items():
        head = git.head(r.id, k, p["target_branch"])
        if head != p["frozen_target_head"]:
            fail(
                409,
                "TARGET_BRANCH_ADVANCED",
                repo_key=k,
                target_branch=p["target_branch"],
                frozen_target_head=p["frozen_target_head"],
                current_target_head=head,
            )
    k = a.repo_key
    p = plan[k]
    if (
        a.tested_commit != p["tested_commit"]
        or a.target_branch != p["target_branch"]
        or a.action_kind != p["action_kind"]
    ):
        invalid()
    head = git.head(r.id, k, p["source_branch"])
    expected = p["expected_source_head_sha"] if kind == "PUSH" else a.tested_commit
    if head != expected:
        fail(
            409,
            "PREVIOUS_MR_EXTERNAL_COMMITS",
            repo_key=k,
            previous_mr_ref=a.previous_mr_ref,
            expected_head_sha=expected,
            remote_head_sha=head,
            external_commit_count=git.history_count(r.id, k, expected, head) if expected else 1,
        )
    if p["previous_mr_state"] in ("MERGED", "CLOSED"):
        obs = git.service.fetch_mr_observation(
            r.id + "/" + k, int(a.previous_mr_ref[1:]), repo_key=k
        )
        if obs["merge_state"] != p["previous_mr_state"]:
            fail(
                409,
                "PREVIOUS_MR_STATE_UNKNOWN",
                repo_key=k,
                previous_mr_ref=a.previous_mr_ref,
                candidate_mrs=[a.previous_mr_ref],
            )
    found = candidates(git, r.id, k, p["source_branch"])
    update = a.action_kind == "UPDATE_MR"
    if (not update and found) or (
        update
        and (
            len(found) != 1
            or f"!{found[0]['iid']}" != a.previous_mr_ref
            or found[0]["state"] != "opened"
            or found[0]["target_branch"] != a.target_branch
        )
    ):
        fail(
            409,
            "PREVIOUS_MR_STATE_UNKNOWN",
            repo_key=k,
            previous_mr_ref=a.previous_mr_ref,
            candidate_mrs=[f"!{item['iid']}" for item in found],
        )
    check_time(dec)


def legacy(db, d, b):
    refs = [dict(repo_key=a.repo_key, mr_ref=a.mr_ref) for a in rows(db, d) if a.mr_ref]
    if (
        sorted(
            [item.model_dump() for item in b.acknowledged_legacy_mrs],
            key=lambda a: a["repo_key"],
        )
        != refs
    ):
        fail(422, missing_items=["acknowledged_legacy_mrs"])
    return refs

"""Freeze a real delivery only after inspecting local evidence and remote facts."""

from datetime import datetime, timedelta
import httpx
from sqlalchemy import select
from orchestrail_v2.persistence import models as m
from ..workspace import registry
from . import engine as e, inputs as i
from .control import as_utc, expired, fingerprint, state, todo, uid
from .errors import fail
from .plans import invalid
from .simulation import inspect, ensure_decision


def iso(stamp):
    return as_utc(stamp).isoformat() if stamp else None


def remote(w):
    from ..infra.gitlab import for_project

    backend = w.request.app.state.pilot if hasattr(w, "request") else w.db.info.get("pilot")
    git = for_project(w.project, backend)
    if not git:
        fail(
            422,
            "REAL_DELIVERY_NOT_ENABLED",
            project_id=w.project.id,
            missing_items=["local_pilot"],
        )
    from .drill190 import scope, isolated

    if scope(git) and hasattr(w, "request"):
        if (
            isolated(w.request.app.state.session_factory) != scope(git)
            or w.task.id != git.drill190.task
        ):
            invalid()
    return git


def missing(p, t, keys, git):
    from ..infra.gitlab import for_project

    git = for_project(p, git)
    admission = p.admission or {}
    items = [
        k
        for k in keys
        if not git
        or k not in e.rights(p, t, "accept")
        or (t.owner_user_id, k, "read") in git.denied
        or (getattr(git, "live", False) and not git.readable(k, t.owner_user_id))
    ]
    required = (
        ("report",)
        if registry.real(p) and registry.preview_mode(p) == registry.HEADLESS
        else ("preview", "report")
    )
    return items + [k for k in required if admission.get(k, True) is not True]


def require_access(w, keys):
    if (w.project.admission or {}).get("read_allowed", True) is not True:
        fail(403, "PERMISSION_REVOKED")
    items = missing(w.project, w.task, keys, remote(w))
    if w.task.owner_user_id != w.actor["id"]:
        items.extend(
            k
            for k in keys
            if k not in (w.project.admission or {}).get("accept", {}).get(w.actor["id"], [])
        )
    if items:
        fail(403, "ACCEPTANCE_ACCESS_MISSING", missing_access_items=items)


def base(w, r, x):
    git = remote(w)
    if w.task.owner_user_id != w.actor["id"]:
        fail(403, "OWNER_ONLY_FORBIDDEN")
    if getattr(git, "live", False):
        from ..infra.gitlab import require_delivery

        require_delivery(w, x.data["keys"])
    require_access(w, x.data["keys"])
    for k, sha in x.data["commits"].items():
        if getattr(git, "live", False):
            continue
        git.credentials(k)
        try:
            granted = git.service.member_can_push(r.id + "/" + k, w.actor["id"], repo_key=k)
        except httpx.HTTPError:
            granted = False
        if sha != x.data["heads"][k] and not granted:
            fail(422, "WRITE_GRANT_MISSING", repo_key=k)
    if git is not w.db.info.get("pilot") and (hasattr(git, "drill190") or "drill_target" in x.data):
        invalid()
    data = inspect(w, r, x)
    if data["delivery_mode"] != "REAL":
        invalid()
    data["binding_hash"] = fingerprint([data["binding_hash"], git.protection, r.id])
    return data


def candidates(git, run, k, branch):
    from .drill190 import scope
    import re

    drill = scope(git)
    if drill and (
        run != drill.run or not re.fullmatch("orchestrail/" + run + "-[1-9][0-9]*", branch)
    ):
        invalid()
    items = git.service.inspect_previous_mr(run + "/" + k, branch, repo_key=k)
    if drill and any(
        type(item.get("iid")) is not int
        or item["iid"] <= 1
        or item.get("source_branch") != branch
        or item.get("target_branch") != drill.target
        or (getattr(git, "live", False) and item.get("target_project_id") != git.projects[k]["id"])
        for item in items
    ):
        raise ValueError("foreign drill MR")
    return items


def prepare(w, r, x, issue):
    git = remote(w)
    data = base(w, r, x)
    previous = (
        w.db.get(m.DeliveryRow, x.data["prior_delivery"]) if x.data.get("prior_delivery") else None
    )
    if previous and ("drill_target" in x.data or x.data.get("real_git")):
        from .ledger import check_scope

        check_scope(w.db, git, previous)
    blocks = []
    for a in data["repositories"]:
        k = a["repo_key"]
        if not getattr(git, "live", False) and not git.bare(r.id, k).is_dir():
            fail(
                422,
                "REAL_DELIVERY_NOT_ENABLED",
                project_id=w.project.id,
                missing_items=["bare_repository"],
            )
        old = previous.context["plan"].get(k) if previous else None
        ref = old.get("mr_ref") if old else None
        a.update(
            source_branch=f"orchestrail/{r.id}-{x.data.get('generation', 1)}",
            re_delivery_branch="INITIAL_CREATE",
            previous_mr_ref=ref,
            previous_mr_url=(
                git.base + "/" + git.projects[k]["path"] + "/-/merge_requests/" + ref[1:]
                if getattr(git, "live", False)
                else f"/v2/_sandbox/mrs/{previous.id}/{k}"
            )
            if ref
            else None,
            previous_mr_state=None,
            expected_source_head_sha=None,
            remote_source_head_sha=None,
            has_acceptance_access=True,
            blocking_code=None,
        )
        try:
            a["current_target_head"] = git.head(r.id, k, a["target_branch"])
            if ref:
                items = candidates(git, r.id, k, old["source_branch"])
                if (
                    len(items) != 1
                    or f"!{items[0]['iid']}" != ref
                    or items[0]["target_branch"] != a["target_branch"]
                ):
                    raise ValueError()
                status = a["previous_mr_state"] = items[0]["state"].upper()
                if status == "OPENED":
                    head = git.head(r.id, k, old["source_branch"])
                    a.update(
                        source_branch=old["source_branch"],
                        action_kind="UPDATE_MR",
                        re_delivery_branch="UPDATE_OPEN_MR",
                        expected_source_head_sha=old["tested_commit"],
                        remote_source_head_sha=head,
                    )
                    if head != old["tested_commit"]:
                        a.update(
                            external_commit_count=git.history_count(
                                r.id, k, old["tested_commit"], head
                            ),
                            blocking_code="PREVIOUS_MR_EXTERNAL_COMMITS",
                            re_delivery_branch="BLOCKED_EXTERNAL_COMMITS",
                        )
                    elif head == a["tested_commit"]:
                        a["re_delivery_branch"] = "REUSE_UNCHANGED_MR"
                elif status in ("MERGED", "CLOSED"):
                    a["re_delivery_branch"] = "CREATE_AFTER_" + status
                else:
                    raise ValueError()
            if a["current_target_head"] != a["frozen_target_head"]:
                a["blocking_code"] = "TARGET_BRANCH_ADVANCED"
        except (ValueError, httpx.HTTPError, OSError, KeyError):
            a.update(
                blocking_code="PREVIOUS_MR_STATE_UNKNOWN",
                re_delivery_branch="BLOCKED_UNKNOWN_OR_CONFLICT",
            )
        if a["blocking_code"]:
            blocks.append(a["blocking_code"])
    data.update(
        approval_ttl_seconds=86400,
        no_auto_merge_notice="仅推送分支并创建或更新 MR，不执行合并或生产发布。",
        reused_checks_from_stop_or_expiry=bool(x.data.get("reused")) or x.phase == "DELIVERING",
        previous_delivery_context=dict(
            previous_delivery_id=previous.id, reason="ACCEPTANCE_REJECTED_RE_DELIVERY"
        )
        if previous
        else None,
        decision_id=None,
        preflight_id=uid(),
    )
    data["checks_summary"].update(owner_acceptance_access_ok=True, previous_mr_check_ok=not blocks)
    data["base"] = data["binding_hash"]
    data["binding_hash"] = "sha256:" + fingerprint([data["base"], data["repositories"]])
    changed = any(a["action_kind"] != "PLANNED_NOOP" for a in data["repositories"])
    data.update(
        ready=changed and not blocks,
        blocking_items=blocks or ([] if changed else ["PLANNED_NOOP"]),
    )
    if not changed and not blocks:
        data["binding_hash"] = inspect(w, r, x)["binding_hash"]
    if issue:
        if not blocks:
            ensure_decision(w.db, w.task, r, data)
        else:
            for d in w.db.scalars(select(m.DecisionRow).filter_by(run_id=r.id, status="OPEN")):
                d.status = "SUPERSEDED"
    else:
        d = w.db.scalar(
            select(m.DecisionRow).filter_by(
                run_id=r.id, status="OPEN", binding_hash=data["binding_hash"]
            )
        )
        if d and not expired(d.expires_at):
            data.update(
                decision_id=d.id,
                preflight_id=d.target_ref,
                expires_at=iso(d.expires_at),
            )
        elif data["ready"]:
            data.update(ready=False, blocking_items=["APPROVAL_BINDING_INVALIDATED"])
    return data


def check_time(d):
    approved = (d.resolution or {}).get("approved_at")
    if (
        expired(d.expires_at)
        or not d.expires_at
        or (approved and expired(datetime.fromisoformat(approved) + timedelta(days=1)))
    ):
        fail(
            409,
            "APPROVAL_EXPIRED_24H",
            decision_id=d.id,
            approved_at=approved,
            expired_at=iso(d.expires_at),
        )


def resolve_pilot(w, r, d, b):
    db, t = w.db, w.task
    x = db.get(m.Execution, r.id)
    if (
        d.status != "OPEN"
        or r.status != "RUNNING"
        or d.run_id != r.id
        or d.revision_id != r.revision_id
    ):
        invalid()
    if d.decision_type == "DELIVERY_CONFIRM_REAL":
        check_time(d)
    todo(d, b)
    state(t, b.expected_state_version)
    result = dict(decision_id=d.id, resolution_id=uid(), status="APPLIED", operation_id=w.key)
    if d.decision_type == "ACCEPTANCE_DECIDE":
        from .acceptance import decide

        decide(w, r, x, d, b)
    elif x.phase not in ("PREFLIGHT", "DELIVERING"):
        invalid()
    elif (
        x.phase == "PREFLIGHT"
        and b.action in ("RETURN_TO_FIX", "CANCEL_DELIVERY")
        and b.reason
        and not b.payload
    ):
        r.attempt_fence_token += 1
        e.transition(
            db,
            t,
            x,
            "UNRESOLVED_FAILURE" if b.action == "RETURN_TO_FIX" else "DELIVERY_CANCELLED",
        )
    elif b.action == "CONFIRM_REAL_DELIVERY" and isinstance(b.payload, i.DeliveryBinding):
        data = prepare(w, r, x, False)
        if (
            not data["ready"]
            or data["decision_id"] != d.id
            or b.payload.binding_hash != d.binding_hash
            or b.payload.preflight_id != d.target_ref
        ):
            invalid()
        now = m.utcnow()
        d.expires_at = min(
            now + timedelta(days=1), datetime.fromisoformat(base(w, r, x)["expires_at"])
        )
        plan = {a["repo_key"]: a for a in data["repositories"]}
        delivery = m.DeliveryRow(
            id=uid(),
            run_id=r.id,
            decision_id=d.id,
            mode="REAL",
            binding_hash=d.binding_hash,
            status="APPROVED_PENDING_EXEC",
            context=dict(plan=plan, base=data["base"], project_id=w.project.id),
        )
        if x.phase == "DELIVERING":
            from .ledger import unlocked

            delivery = db.get(m.DeliveryRow, x.data["delivery"])
            unlocked(db, delivery)
            old = db.get(m.DecisionRow, delivery.decision_id)
            if not expired(old.expires_at) or delivery.binding_hash != d.binding_hash:
                invalid()
            delivery.context = dict(
                delivery.context,
                prior_approvals=[*delivery.context.get("prior_approvals", []), old.id],
            )
            delivery.decision_id = d.id
            old.status = "EXPIRED"
        else:
            db.add(delivery)
            db.flush()
        for k, a in plan.items() if x.phase == "PREFLIGHT" else []:
            status = "PENDING"
            if a["action_kind"] == "PLANNED_NOOP":
                status = "PLANNED_NOOP"
            if a["re_delivery_branch"] == "REUSE_UNCHANGED_MR":
                status = "REUSED_MR"

            db.add(
                m.DeliveryRepoRow(
                    id=uid(),
                    task_id=t.id,
                    revision_id=r.revision_id,
                    delivery_id=delivery.id,
                    mode="REAL",
                    repo_key=k,
                    action_kind=a["action_kind"],
                    tested_commit=a["tested_commit"],
                    target_branch=a["target_branch"],
                    target_head=a["frozen_target_head"],
                    previous_mr_ref=a["previous_mr_ref"],
                    mr_ref=a["previous_mr_ref"] if status == "REUSED_MR" else None,
                    verified_mr_ref=a["previous_mr_ref"] if status == "REUSED_MR" else None,
                    repo_status=status,
                    summary=a["re_delivery_branch"],
                )
            )
        result.update(delivery_id=delivery.id, approved_at=iso(now), expires_at=iso(d.expires_at))
        e.transition(db, t, x, "DELIVERING", delivery=delivery.id)
    else:
        invalid()
    d.status = "RESOLVED"
    result["state_version"] = t.state_version
    d.resolution = dict(result, actor_id=w.actor["id"], action=b.action, reason=b.reason)
    return result

"""Local-only delivery. No remote transport or credential factory."""

from datetime import timedelta
from subprocess import CalledProcessError
from typing import Literal

from types import SimpleNamespace
from fastapi import APIRouter, HTTPException
from .wave2_types import Preflight, SimulatedRepo
from pydantic import BaseModel
from sqlalchemy import select

from orchestrail_v2.delivery.dry_run import DryRunDeliveryAdapter
from orchestrail_v2.delivery.port import DeliveryMode, RepoDeliveryRequest
from orchestrail_v2.persistence import models as m

from ..runner.output import LIMIT, sensitive
from ..runner.profile import profile
from ..workspace import registry
from . import engine as e
from . import inputs as i
from . import lab
from .control import as_utc, WRITE, Tx, event, expired, fingerprint, uid
from .errors import fail
from .execution import current
from .plans import invalid
from .tasks import repos

router = APIRouter(prefix="/v2", responses=WRITE)


class PreflightRequest(i.Input):
    expected_state_version: i.Version | None = None


class Confirm(i.Expected):
    decision_id: i.Id
    preflight_id: i.Id
    binding_hash: i.Text


class Simulation(BaseModel):
    delivery_id: str
    mode: Literal["SIMULATION"]
    real_remote_writes: Literal[0]
    can_enter_acceptance: Literal[False]
    counts_as_success: Literal[False]
    notice: str
    repositories: list[SimulatedRepo]


def reviewed(data):
    if not data.get("reports") or not data.get("reviews"):
        return False
    review, report = data["reviews"][-1], data["reports"][-1]
    return (
        review["reviewer_profile"] == "INDEPENDENT_REVIEWER"
        and review["verdict"] == "PASS"
        and not review["blocking_issues"]
        and review["covers_manual_changes"]
        and review["reviewed_commits_map"] == report["tested_commits_map"] == data["commits"]
        and report["outcome_category"] == "PASS"
        and review["refs"][-2:] == [fingerprint(report), fingerprint(data["manual"])]
    )


def command_evidence(db, t, p, r, data):
    """Bind every required command and its clean log to the reviewed version."""
    if not reviewed(data):
        return None
    return tested_evidence(db, t, p, r, data)


def tested_evidence(db, t, p, r, data):
    """Verify the successful command run even before the independent review exists."""
    report = data["reports"][-1]
    commits = data["commits"]
    digest = fingerprint(commits)
    plan = db.get(m.PlanVersionRow, r.approved_plan_id)
    steps = report.get("command_steps") or []
    expected = profile(p).steps
    mode = registry.preview_mode(p)
    if (
        not plan
        or report["outcome_category"] != "PASS"
        or report["tested_commits_map"] != commits
        or data.get("registry_binding") != registry.binding(p)
        or report.get("preview_mode") != mode
        or data.get("preview_mode") != mode
        or report.get("run_id") != r.id
        or report.get("round_no") != len(data["reports"])
        or report.get("testcase_digest") != plan.testcase_artifact_ref
        or report.get("tested_commits_hash") != digest
        or not report.get("ac_results")
        or sorted(ac["ac_id"] for ac in report["ac_results"])
        != sorted(case["ac_id"] for case in plan.snapshot["testcases"])
        or any(ac["status"] != "PASS" or ac["quarantined_count"] for ac in report["ac_results"])
        or len(steps) != len(expected)
        or not steps
        or len({s.get("step_id") for s in steps}) != len(steps)
        or db.scalar(
            select(m.ArtifactRow.id).filter_by(run_id=r.id, sanitization_status="QUARANTINED")
        )
    ):
        return None
    deadlines = []
    for step, command in zip(steps, expected, strict=True):
        key = step.get("log_artifact_id")
        a = db.get(m.ArtifactRow, key) if key else None
        if (
            step.get("status") != "PASS"
            or step.get("exit_code") != (None if command.slot == "preview_start" else 0)
            or step.get("failure_category") is not None
            or step.get("sanitization_status") != "CLEAN"
            or not a
            or a.kind != "COMMAND_LOG"
            or a.org_id != t.org_id
            or a.task_id != t.id
            or a.revision_id != r.revision_id
            or a.run_id != r.id
            or a.round_no != report["round_no"]
            or a.tested_commits_hash != digest
            or not a.step_id
            or a.step_id != step.get("step_id")
            or not (a.ac_id == command.repo_key == step.get("repo_key") and a.ac_id in commits)
            or not a.summary == command.slot == step.get("slot")
            or a.storage_bucket != "evidence-clean"
            or a.sanitization_status != "CLEAN"
            or a.object_key != key
            or not a.user_access_until
            or expired(a.user_access_until)
        ):
            return None
        try:
            raw = lab.blob(a.storage_bucket, key)
            if len(raw) > LIMIT or lab.digest(raw) != a.sha256 or sensitive(raw.decode()):
                return None
        except (OSError, ValueError, TypeError):
            return None
        deadlines.append(a.user_access_until)
    return deadlines


def screenshot_evidence(db, r, report, commits, headless, block):
    deadlines = []
    for ac in report["ac_results"]:
        if headless:
            if ac["sanitized_screenshots"] or report.get("browser_run"):
                block("QUARANTINE_EVIDENCE_BLOCKED")
            continue
        if not ac["sanitized_screenshots"]:
            block("QUARANTINE_EVIDENCE_BLOCKED")
        for key in ac["sanitized_screenshots"]:
            a = db.get(m.ArtifactRow, key)
            if (
                not a
                or a.run_id != r.id
                or a.sanitization_status != "CLEAN"
                or expired(a.user_access_until)
                or a.tested_commits_hash != fingerprint(commits)
            ):
                block("QUARANTINE_EVIDENCE_BLOCKED")
            if a.storage_bucket != "evidence-clean" or a.ac_id != ac["ac_id"]:
                block("QUARANTINE_EVIDENCE_BLOCKED")
            try:
                if lab.digest(lab.blob(a.storage_bucket, a.object_key)) != a.sha256:
                    block("QUARANTINE_EVIDENCE_BLOCKED")
            except OSError:
                block("QUARANTINE_EVIDENCE_BLOCKED")
            deadlines.append(a.user_access_until)
    return deadlines


def inspect(w, r, x, confirm=False):
    db, t, p, d = w.db, w.task, w.project, x.data
    v = db.get(m.TaskRevisionRow, r.revision_id)
    pack = db.get(m.PolicyPackRow, v.pinned_policy_release_id)
    if not d["reviews"] or not d["reports"]:
        fail(422, "INDEPENDENT_REVIEW_INCOMPLETE")
    review = d["reviews"][-1]
    report = d["reports"][-1]
    commits = d["commits"]
    if not e.online(db, r) or repos(p) != d["baselines"] or not pack or pack.project_id != p.id:
        invalid()
    try:
        if (
            not commits
            or set(commits) != set(d["keys"])
            or set(commits) != set(d["heads"])
            or lab.snapshot(r.id, d["keys"]) != commits
            or e.drift(r, d, p)
        ):
            invalid()
    except (CalledProcessError, OSError, ValueError):
        invalid()

    def block(code):
        if confirm:
            invalid()
        fail(422, code)

    if not reviewed(d):
        block("INDEPENDENT_REVIEW_INCOMPLETE")
    if db.scalar(
        select(m.ArtifactRow.id).filter_by(run_id=r.id, sanitization_status="QUARANTINED")
    ):
        block("QUARANTINE_EVIDENCE_BLOCKED")
    deadlines = [m.utcnow() + timedelta(hours=24)]
    generic = registry.real(p)
    if generic != bool(d.get("real_git")):
        invalid()
    if generic:
        valid = command_evidence(db, t, p, r, d)
        if not valid:
            block("QUARANTINE_EVIDENCE_BLOCKED")
        deadlines.extend(valid)
    deadlines.extend(screenshot_evidence(db, r, report, commits,
                                         generic and d["preview_mode"] == registry.HEADLESS, block))
    if db.info.get("scope"):
        from ..workspace.staging import verify
        from .ai_steps import review_diffs

        verify(t, p, r, commits, db=db, execution=x)
        if (review["refs"][2] != fingerprint(review_diffs(r, d))
                or review["executor_mode"] != "cli_agent"):
            invalid()
    changed = {k for k, sha in commits.items() if sha != d["heads"][k]}
    if (
        not e.writable(db, t, p, x, changed)
        or not changed <= e.rights(p, t, "deliver")
        or not set(commits) <= e.rights(p, t, "accept")
    ):
        block("WRITE_GRANT_MISSING")
    for g in db.scalars(select(m.RepoWriteGrantRow).filter_by(revision_id=v.id, revoked_at=None)):
        if g.repo_key in changed and not expired(g.expires_at):
            deadlines.append(g.expires_at)
    from .drill190 import scope

    drill = scope(db.info.get("pilot"))
    if drill:
        drill.check(t, r, commits)
        if v.delivery_mode != "REAL" or d.get("drill_target") != drill.target:
            invalid()
    elif "drill_target" in d:
        invalid()
    configured = registry.registry(p)
    targets = {k: e.tracking(d, k) for k in commits}
    if any(
        k not in configured
        or not configured[k].modifiable
        or configured[k].default_target_branch != target
        or (generic and d.get("target_branches", {}).get(k) != target)
        or (not generic and not drill and target != lab.TEMPLATE_BRANCH)
        for k, target in targets.items()
    ):
        invalid()
    rows = [
        dict(
            repo_key=k,
            action_kind="CREATE_MR" if k in changed else "PLANNED_NOOP",
            tested_commit=sha,
            target_branch=targets[k],
            frozen_target_head=d["heads"][k],
            has_delivery_permission=True,
        )
        for k, sha in sorted(commits.items())
    ]
    checks = d.get("optional_checks", {})
    expected = (
        {
            k: "PASS" if any(s["slot"] == k for s in report["command_steps"]) else "FAILED"
            for k, on in pack.optional_checks_json.items()
            if on
        }
        if generic
        else e.optional_checks(pack, e.files(r.id, commits))
    )
    if checks != expected or any(value != "PASS" for value in checks.values()):
        invalid()
    binding = "sha256:" + fingerprint(
        [
            v.id,
            v.pinned_policy_release_id,
            rows,
            fingerprint(report),
            fingerprint(review),
            checks,
            d["baselines"],
            *([d["registry_binding"], d["integration_heads"]] if generic else []),
            r.attempt_fence_token,
        ]
    )
    return dict(
        task_id=t.id,
        revision_id=v.id,
        run_id=r.id,
        delivery_mode=v.delivery_mode,
        ready=v.delivery_mode == "SIMULATION" and bool(changed),
        binding_hash=binding,
        expires_at=min(as_utc(x) for x in deadlines).isoformat(),
        repositories=rows,
        checks_summary=dict(
            automated_test="PASS",
            independent_review="PASS",
            optional_checks="PASS",
            quarantine_blocked=False,
            owner_permissions_ok=True,
        ),
        blocking_items=["正式交付能力待 V2-3 启用"]
        if v.delivery_mode != "SIMULATION"
        else []
        if changed
        else ["PLANNED_NOOP"],
    )


def ensure_decision(db, t, r, data):
    from datetime import datetime

    data.update(preflight_id=uid(), decision_id=None)
    noop = all(row["action_kind"] == "PLANNED_NOOP" for row in data["repositories"])
    if not data["ready"] and not noop:
        return
    kind = "NOOP_CLOSE_CONFIRM" if noop else "DELIVERY_CONFIRM_" + data["delivery_mode"]
    existing = db.scalar(
        select(m.DecisionRow).filter_by(run_id=r.id, decision_type=kind, status="OPEN")
    )
    if (
        existing
        and existing.binding_hash == data["binding_hash"]
        and not expired(existing.expires_at)
    ):
        data.update(
            preflight_id=existing.target_ref,
            decision_id=existing.id,
            expires_at=as_utc(existing.expires_at).isoformat(),
        )
        return
    if existing:
        existing.status = "SUPERSEDED"
    data["decision_id"] = uid()
    db.add(
        m.DecisionRow(
            id=data["decision_id"],
            org_id=t.org_id,
            task_id=t.id,
            revision_id=r.revision_id,
            run_id=r.id,
            owner_user_id=t.owner_user_id,
            decision_type=kind,
            target_ref=data["preflight_id"],
            binding_hash=data["binding_hash"],
            title="确认无需改动结案"
            if noop
            else ("确认整单真实交付" if kind.endswith("REAL") else "确认整单模拟交付"),
            expires_at=datetime.fromisoformat(data["expires_at"]),
        )
    )
    event(db, t, "整单交付待确认" if data["delivery_mode"] == "REAL" else "模拟交付待确认")


def approve_ready(db, t, p, r, x):
    try:
        worker = SimpleNamespace(db=db, task=t, project=p, actor={"id": t.owner_user_id})
        if (
            db.info.get("pilot")
            and db.get(m.TaskRevisionRow, r.revision_id).delivery_mode == "REAL"
        ):
            from .pilot import prepare, remote

            git = remote(worker)
            for key, head in x.data["heads"].items():
                git.seed(r.id, key, head)
            prepare(worker, r, x, True)
            return
        data = inspect(worker, r, x)
    except HTTPException as exc:
        if exc.status_code not in (403, 409, 422):
            raise
        return
    if data["delivery_mode"] == "SIMULATION":
        ensure_decision(db, t, r, data)


@router.post("/tasks/{task_id}/delivery-preflight")
def preflight(task_id: i.Id, body: PreflightRequest, w: Tx) -> Preflight:
    def apply():
        r, x = current(
            w,
            i.Expected(expected_state_version=body.expected_state_version or w.task.state_version),
        )
        if x.phase == "EVIDENCE_INCOMPLETE":
            fail(422, "QUARANTINE_EVIDENCE_BLOCKED")
        if x.phase in ("REVIEW", "CHANGES_REQUESTED"):
            fail(422, "INDEPENDENT_REVIEW_INCOMPLETE")
        if x.phase == "DELIVERING":
            from .ledger import unlocked

            delivery = w.db.get(m.DeliveryRow, x.data["delivery"])
            unlocked(w.db, delivery)
            if not expired(w.db.get(m.DecisionRow, delivery.decision_id).expires_at):
                invalid()
        elif x.phase != "PREFLIGHT":
            invalid()
        if w.db.get(m.TaskRevisionRow, r.revision_id).delivery_mode == "REAL":
            if not w.request.app.state.pilot:
                inspect(w, r, x)
            from .pilot import prepare

            data = prepare(w, r, x, body.expected_state_version is not None)
            data.pop("base")
            return dict(**data, state_version=w.task.state_version)
        data = inspect(w, r, x)
        if body.expected_state_version is None:
            existing = w.db.scalar(
                select(m.DecisionRow).filter_by(
                    run_id=r.id,
                    decision_type="DELIVERY_CONFIRM_SIMULATION"
                    if data["ready"]
                    else "NOOP_CLOSE_CONFIRM",
                    status="OPEN",
                    binding_hash=data["binding_hash"],
                )
            )
            if existing and not expired(existing.expires_at):
                data.update(
                    preflight_id=existing.target_ref,
                    decision_id=existing.id,
                    expires_at=as_utc(existing.expires_at).isoformat(),
                )
            else:
                data.update(preflight_id=uid(), decision_id=None)
                if data["ready"]:
                    data.update(ready=False, blocking_items=["APPROVAL_BINDING_INVALIDATED"])
        else:
            ensure_decision(w.db, w.task, r, data)
        return dict(**data, state_version=w.task.state_version)

    return w.run("preflight", body, apply, task_id=task_id)


@router.post("/tasks/{task_id}/deliveries/simulate")
def simulate(task_id: i.Id, body: Confirm, w: Tx) -> Simulation:
    return w.run("simulate", body, lambda: perform(w, body), task_id=task_id)


def perform(w, body):
    db, t = w.db, w.task
    r, x = current(w, body, "PREFLIGHT")
    d = db.get(m.DecisionRow, body.decision_id, with_for_update=True)
    data = inspect(w, r, x, True)
    if (
        not data["ready"]
        or not d
        or d.run_id != r.id
        or d.owner_user_id != t.owner_user_id
        or d.status != "OPEN"
        or d.decision_type != "DELIVERY_CONFIRM_SIMULATION"
        or expired(d.expires_at)
        or d.binding_hash != body.binding_hash
        or data["binding_hash"] != d.binding_hash
        or d.target_ref != body.preflight_id
    ):
        invalid()
    d.status = "RESOLVED"
    d.resolution = dict(
        action="CONFIRM_SIMULATION", operation_id=w.key, resolution_id=uid(), actor_id=w.actor["id"]
    )
    delivery = uid()
    db.add(
        m.DeliveryRow(
            id=delivery,
            run_id=r.id,
            decision_id=d.id,
            mode="SIMULATION",
            binding_hash=d.binding_hash,
            real_remote_writes=0,
            can_enter_acceptance=False,
        )
    )
    db.flush()
    adapter = DryRunDeliveryAdapter()
    rows = []
    for repo in data["repositories"]:
        key = repo["repo_key"]
        sha = repo["tested_commit"]
        noop = repo["action_kind"] == "PLANNED_NOOP"
        status = "PLANNED_NOOP" if noop else "SIMULATED"
        row = m.DeliveryRepoRow(
            id=uid(),
            delivery_id=delivery,
            task_id=t.id,
            revision_id=r.revision_id,
            mode="SIMULATION",
            repo_key=key,
            action_kind=repo["action_kind"],
            tested_commit=sha,
            target_branch=repo["target_branch"],
            target_head=repo["frozen_target_head"],
            repo_status=status,
            merge_state="SIMULATED_NO_MR",
            summary="模拟，无远端写入",
        )
        db.add(row)
        db.flush()
        if not noop:
            req = RepoDeliveryRequest(
                delivery,
                t.id,
                r.revision_id,
                key,
                "",
                "",
                "",
                "simulation",
                repo["target_branch"],
                sha,
                "",
                "",
                DeliveryMode.SIMULATION,
            )
            for kind, result in [
                ("PUSH", adapter.push_branch(req)),
                ("MR", adapter.upsert_mr(req)),
            ]:
                if (
                    result.real_remote_writes != 0
                    or result.mr_ref
                    or result.mr_url
                    or result.mode != DeliveryMode.SIMULATION
                    or result.remote_head_sha
                ):
                    raise RuntimeError("simulation invariant")
                attempt = uid()
                db.add(
                    m.DeliveryAttemptRow(
                        id=attempt,
                        delivery_repo_id=row.id,
                        effect_type=kind,
                        effect_key=result.effect_key,
                        attempt_status=status,
                    )
                )
                db.flush()
                db.add(
                    m.DeliveryObservationRow(
                        id=uid(),
                        attempt_id=attempt,
                        remote_ref="SIMULATION",
                        observed_at=m.utcnow(),
                        merge_state="SIMULATED_NO_MR",
                    )
                )
        rows.append(dict(**repo, status=status, mr_ref=None, mr_url=None, real_remote_writes=0))
    r.status = "COMPLETED"
    t.active_run_id = None
    e.transition(db, t, x, "SIMULATED")
    return Simulation(
        delivery_id=delivery,
        mode="SIMULATION",
        real_remote_writes=0,
        can_enter_acceptance=False,
        counts_as_success=False,
        notice="模拟交付完成，未写远端、未建 MR，不进入正式验收。",
        repositories=rows,
    ).model_dump(exclude_unset=True)


def resolve_delivery(w, r, d, body):
    db, t = w.db, w.task
    x = db.get(m.Execution, r.id)
    if (
        not x
        or x.phase != "PREFLIGHT"
        or r.status != "RUNNING"
        or d.run_id != r.id
        or d.status != "OPEN"
        or d.revision_id != r.revision_id
    ):
        invalid()
    if d.decision_type == "DELIVERY_CONFIRM_SIMULATION" and body.action == "CONFIRM_SIMULATION":
        if body.payload is not None and (
            not isinstance(body.payload, i.DeliveryBinding)
            or body.payload.preflight_id != d.target_ref
            or body.payload.binding_hash != d.binding_hash
        ):
            invalid()
        perform(
            w,
            Confirm(
                expected_state_version=body.expected_state_version,
                decision_id=d.id,
                preflight_id=d.target_ref,
                binding_hash=d.binding_hash,
            ),
        )
    else:
        if body.payload is not None:
            invalid()
        d.status = "RESOLVED"
        d.resolution = dict(
            action=body.action, operation_id=w.key, resolution_id=uid(), actor_id=w.actor["id"]
        )
        if d.decision_type == "NOOP_CLOSE_CONFIRM" and body.action == "CONFIRM_NOOP_CLOSE":
            if (
                x.data["commits"] != x.data["heads"]
                or inspect(w, r, x, True)["binding_hash"] != d.binding_hash
            ):
                invalid()
            if db.get(m.TaskRevisionRow, r.revision_id).delivery_mode == "REAL":
                from .pilot import prepare

                if prepare(w, r, x, False)["blocking_items"] != ["PLANNED_NOOP"]:
                    invalid()
            r.status = "COMPLETED"
            t.active_run_id = None
            from .lifecycle import deadlines

            deadlines(db, t)
            t.closure_state = "PLANNED_NOOP"
            e.transition(db, t, x, "PLANNED_NOOP")
        elif d.decision_type == "NOOP_CLOSE_CONFIRM" and body.action == "RETURN_CLARIFY":
            e.transition(db, t, x, "REPLAN_REQUIRED")
        elif d.decision_type == "DELIVERY_CONFIRM_SIMULATION" and body.action in (
            "RETURN_TO_FIX",
            "CANCEL_DELIVERY",
        ):
            r.attempt_fence_token += 1
            e.transition(
                db,
                t,
                x,
                "UNRESOLVED_FAILURE" if body.action == "RETURN_TO_FIX" else "DELIVERY_CANCELLED",
            )
        else:
            invalid()
    return dict(
        decision_id=d.id,
        resolution_id=d.resolution["resolution_id"],
        status="APPLIED",
        state_version=t.state_version,
        operation_id=w.key,
    )

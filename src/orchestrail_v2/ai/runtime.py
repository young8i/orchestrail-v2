"""Task row serializes reservations. The worker carries only detached values across I/O."""

import httpx
import json
from .errors import failure
import time
from dataclasses import dataclass
from decimal import Decimal
from sqlalchemy import text, select
from fastapi import HTTPException
from ..persistence import models as m
from ..api.control import uid, owner_access, gate, halts, fingerprint
from . import ledger as l
from .drivers.live import OpenAICompatExecutor, CliAgentExecutor, Failure
from .drivers.engineer import MODEL as ENGINEER_MODEL, permitted
from .drivers import engineer_trace
from .drivers.offline import DeterministicExecutor
from .port import AIExecutorPort
from .port import (
    PLANNER,
    CODER,
    REVIEW,
    UNAVAILABLE,
    RATE,
    INVALID,
    FENCE,
    MODES,
    config,
    validate,
)
from .redaction import clean


@dataclass
class Job:
    profile: type
    context: dict
    phase: str
    task: str
    run: str
    org: str
    project: str
    version: int
    token: int
    binding: str
    driver: str
    model: str
    rates: tuple
    reserve: Decimal
    key: str = ""
    command: str | None = None
    receipt: dict | None = None


def binding(db, t, p, r, x, cmd):
    v = db.get(m.TaskRevisionRow, r.revision_id)
    plan = db.get(m.PlanVersionRow, r.approved_plan_id) if r.approved_plan_id else None
    return fingerprint(
        [
            t.owner_user_id,
            t.stage_label,
            t.closure_state,
            v.delivery_mode, r.browser_runner, r.browser_profile_policy, r.dispatch_mode, r.node_id,
            v.goal,
            v.acceptance_criteria_json,
            v.workflow_release_id,
            v.pinned_policy_release_id,
            v.fix_rounds_used,
            plan.snapshot if plan else None,
            p.policy_version,
            p.repos_json,
            p.admission,
            r.approved_plan_id,
            {k: v for k, v in x.data.items() if k != "ai_execution"} if x else None,
            [cmd.command_type, cmd.command_key, cmd.payload_json] if cmd else None,
        ]
    )


def claim(db, t, p, r, x, profile, context, cmd=None, receipt=None):
    if t.stage_label in (*l.BLOCKS.values(), l.RETRY):
        return
    phase = x.phase if x else "PLANNING"
    data = l.rows(db, t)
    for a in data:
        if a.status == "RUNNING":
            if not l.stale(a, {PLANNER: 60, CODER: 120, REVIEW: 90}[a.role_profile]):
                return
            # Unknown provider outcome. Retain reservation and require explicit recovery.
            a.status = "FAILED"
            if a.run_id == r.id:
                l.pause(db, t, x, phase, UNAVAILABLE)
            l.record(db, t, a, phase, UNAVAILABLE)
            return
    driver, model = config(profile)
    if db.info.get("scope") and (
        driver != "cli_agent" or model != ENGINEER_MODEL or clean(context) != context
    ):
        l.pause(db, t, x, phase, FENCE)
        return
    context = clean(context)
    try:
        rates = l.price(model)
    except Exception:
        rates = l.price("deterministic-v1")
        model = ""
    reserve = l.amount(rates, len(json.dumps(context).encode()) + 4096, 4096)
    job = Job(
        profile,
        context,
        phase,
        t.id,
        r.id,
        t.org_id,
        p.id,
        t.state_version,
        r.attempt_fence_token,
        binding(db, t, p, r, x, cmd),
        driver,
        model,
        rates,
        reserve,
        command=cmd.id if cmd else None,
        receipt=receipt,
    )
    if reserve_call(db, t, p, r, x, job):
        return job


def reserve_call(db, t, p, r, x, j):
    b = l.budget(db, t, p, j.reserve)
    code = l.limit(b)
    j.key = uid()
    a = m.Usage(
        id=j.key,
        org_id=t.org_id,
        task_id=t.id,
        revision_id=r.revision_id,
        run_id=r.id,
        step_no=1 + len([z for z in l.rows(db, t) if z.run_id == r.id]),
        executor_mode=j.driver if j.driver in MODES else "hybrid",
        role_profile=j.profile.role,
        model_id=j.model or "unconfigured",
        isolation_mode="PROPOSAL_ONLY" if j.profile.role == CODER else "READ_ONLY",
        cost_usd=0 if code else j.reserve,
        cost_estimated=bool(j.reserve),
        status="PAUSED" if code else "RUNNING",
    )
    if code:
        l.pause(db, t, x, j.phase, code)
    db.add(a)
    l.record(db, t, a, t.stage_label, code, projected=j.reserve)
    return not code


def lock(db, j):
    if db.bind.dialect.name == "sqlite":
        db.execute(text("BEGIN IMMEDIATE"))
    gate(db, j.org)
    p = db.get(m.ProjectRow, j.project, with_for_update={"read": True})
    t = db.get(m.TaskRow, j.task, with_for_update=True)
    r = db.get(m.TaskRunRow, j.run, with_for_update=True)
    x = db.get(m.Execution, j.run)
    cmd = db.get(m.OutboxRow, j.command, with_for_update=True) if j.command else None
    return t, p, r, x, cmd


def valid(db, j, t, p, r, x, cmd):
    from ..api import engine as e

    if (
        t.active_run_id != r.id
        or r.task_id != t.id
        or t.current_revision_id != r.revision_id
        or t.state_version != j.version
        or t.review_required
        or r.attempt_fence_token != j.token
        or halts(db, p)
        or p.readiness_status != "READY"
        or (p.admission or {}).get("read_allowed", True) is not True
        or binding(db, t, p, r, x, cmd) != j.binding
    ):
        return False
    try:
        owner_access(db, dict(id=t.owner_user_id, org_id=t.org_id), t)
        if j.command:
            from ..api.governance import WORKFLOWS

            v = db.get(m.TaskRevisionRow, r.revision_id)
            pack = db.get(m.PolicyPackRow, v.pinned_policy_release_id)
            return (
                cmd
                and cmd.run_id == r.id
                and cmd.task_id == t.id
                and (cmd.dispatch_status == "PENDING" if r.dispatch_mode == "LOCAL_TICK" else (
                    cmd.dispatch_status == "ACKED" and not cmd.consumed_at
                    and r.node_id == e.NODE and e.online(db, r)
                ))
                and r.status == "PLANNING"
                and pack
                and pack.project_id == p.id
                and v.workflow_release_id in WORKFLOWS
                and "PLAN" in WORKFLOWS[v.workflow_release_id].commands
            )
        return (
            x
            and x.phase == j.phase
            and r.status == "RUNNING"
            and r.node_id == e.NODE
            and e.online(db, r)
            and e.writable(db, t, p, x, x.data["keys"])
            and not db.scalar(select(m.DecisionRow.id).filter_by(run_id=r.id, status="OPEN"))
        )
    except HTTPException:
        return False


def execute(factory, j):
    if not isinstance(j, Job):
        return j
    end = time.monotonic() + j.profile.timeout

    def live():
        with factory.begin() as db:
            args = lock(db, j)
            if not valid(db, j, *args) or db.get(m.Usage, j.key).status != "RUNNING":
                return False
            if j.model == ENGINEER_MODEL and not permitted(
                db, j, args[0], args[1], db.get(m.TaskRevisionRow, args[2].revision_id), args[3]
            ):
                raise Failure(UNAVAILABLE, reason="ENGINEER_ISOLATION_UNVERIFIED")
            if j.profile.role != PLANNER and args[2].dispatch_mode == "LOCAL_TICK":
                from ..api import engine as e

                db.get(m.Node, e.NODE).heartbeat = m.utcnow()
            code = l.limit(l.budget(db, args[0], args[1]))
            if code:
                raise Failure(code)
            return True

    provider_key = j.key
    invalid_feedback = False
    for n in range(3):
        start = time.monotonic()
        called = False
        error = None
        driver: AIExecutorPort | None = None
        output = None
        try:
            with engineer_trace.stage("SCOPE"):
                if not live():
                    raise Failure(FENCE)
            if not j.model or j.driver not in MODES or start >= end:
                raise Failure(UNAVAILABLE)
            if j.driver == "deterministic":
                driver = DeterministicExecutor()
            else:
                cls = CliAgentExecutor if j.driver == "cli_agent" else OpenAICompatExecutor
                driver = cls(j.profile, j.model, end - start, live, provider_key, invalid_feedback)
                if j.model == ENGINEER_MODEL:
                    driver.job_authorized = True
                    driver.job = j
            method = {
                PLANNER: driver.execute_plan,
                CODER: driver.execute_coding,
                REVIEW: driver.execute_review,
            }[j.profile.role]
            called = True
            raw = method(j.context)
            try:
                with engineer_trace.stage("SCHEMA"):
                    diagnostics = getattr(driver, "diagnostics", None)
                    output = validate(j.profile, j.context, raw, diagnostics=diagnostics)
                    if hasattr(driver, "check_proposal"):
                        if diagnostics is not None:
                            diagnostics.update(business_valid=False, failure="BUSINESS_VALIDATION")
                        driver.check_proposal(j.context, output)
                        if diagnostics is not None:
                            diagnostics.update(business_valid=True, failure="NONE")
            except Exception:
                raise Failure(INVALID) from None
            if time.monotonic() > end:
                raise Failure(UNAVAILABLE)
        except Failure as exc:
            error = exc
        except (TimeoutError, httpx.TimeoutException):
            error = Failure(UNAVAILABLE, reason="TIMEOUT")
        except Exception:
            error = Failure(UNAVAILABLE)
        if j.model == ENGINEER_MODEL:
            called = bool(getattr(driver, "sent", False))
        code = error.code if error else None
        delay = max(error.delay, 0.1 * 2**n) if error else 0
        retry = (
            j.model != ENGINEER_MODEL
            and code in (RATE, INVALID, UNAVAILABLE)
            and n < (2 if code == RATE else 1)
            and time.monotonic() + delay < end
        )
        with factory.begin() as db:
            t, p, r, x, cmd = lock(db, j)
            a = db.get(m.Usage, j.key)
            if a.status != "RUNNING":
                return
            a.duration_ms = int((time.monotonic() - start) * 1000)
            usage = getattr(driver, "usage", None) or {}
            if isinstance(usage, dict) and all(
                type(usage.get(k)) is int and 0 <= usage[k] <= 100000000
                for k in ("prompt_tokens", "completion_tokens")
            ):
                a.input_tokens, a.output_tokens = (
                    usage["prompt_tokens"],
                    usage["completion_tokens"],
                )
                a.cost_usd = l.amount(j.rates, a.input_tokens, a.output_tokens)
                a.cost_estimated = j.rates[2]
                cache = usage.get("prompt_tokens_details")
                if (
                    isinstance(cache, dict)
                    and type(cache.get("cached_tokens")) is int
                    and 0 <= cache["cached_tokens"] <= a.input_tokens
                ):
                    a.sanitized_trace_steps = {
                        **a.sanitized_trace_steps,
                        "cached": cache["cached_tokens"],
                    }
            elif j.driver != "deterministic" and j.rates == (0, 0, False) and called:
                # Explicitly unbilled work still needs actual usage before applying output.
                code = code or INVALID
            elif (
                not called
                or code == RATE
                or j.driver == "deterministic"
                or (
                    j.model != ENGINEER_MODEL
                    and code == UNAVAILABLE
                    and (not error.reason or error.reason in ("UPSTREAM_5XX", "CLI_EXIT_ERROR"))
                )
            ):
                a.cost_usd = Decimal(0)
                a.cost_estimated = False
            elif j.model != ENGINEER_MODEL:
                a.input_tokens = len(json.dumps(j.context)) + 4096
                a.output_tokens = 4096
            a.status = "SUCCEEDED"
            db.flush()
            current_token = r.attempt_fence_token
            reason = (
                "EMERGENCY_HALT"
                if halts(db, p)
                else "CANCELLED"
                if r.status in ("CANCELLED", "CANCELLING")
                else "PAUSED"
                if r.status == "PAUSED"
                else "HANDOVER"
                if x and "HANDOVER" in x.phase
                else "PERMISSION_REVOKED"
            )
            if not valid(db, j, t, p, r, x, cmd) or (
                db.info.get("scope") and not code and (
                    not called or not getattr(driver, "fresh_session", False)
                    or not permitted(db, j, t, p, db.get(m.TaskRevisionRow, r.revision_id), x)
                )
            ):
                code = FENCE
            else:
                code = l.limit(l.budget(db, t, p)) or code
            grant = db.get(m.BudgetOverrideRow, r.revision_id)
            if called and grant and not grant.consumed_at and not l.expired(grant.expires_at):
                grant.consumed_at = m.utcnow()
            retry = retry and code in (RATE, INVALID, UNAVAILABLE)
            if not code:
                try:
                    with db.begin_nested():
                        if cmd:
                            from ..api.plans import local_plan

                            local_plan(db, t, r, cmd, output, l.metadata(a))
                            cmd.consumed_at = m.utcnow()
                            cmd.dispatch_status = "ACKED"
                            cmd.ack_receipt_json = j.receipt
                        else:
                            from ..api.ai_steps import apply

                            apply(db, t, p, r, x, j, output, a)
                        db.flush()
                except (HTTPException, ValueError, OSError, RuntimeError):
                    code = FENCE
            if code:
                a.status = (
                    "REJECTED_BY_FENCE" if code == FENCE else "RETRYING" if retry else "PAUSED"
                )
                if (
                    not retry
                    and t.active_run_id == r.id
                    and t.state_version == j.version
                    and (not x or x.phase == j.phase)
                    and r.attempt_fence_token == j.token
                    and not t.review_required
                    and not halts(db, p)
                ):
                    l.pause(db, t, x, j.phase, code)
            l.record(
                db,
                t,
                a,
                t.stage_label,
                code,
                n,
                error.delay if error else None,
                j.reserve,
            )
            if retry:
                retry = reserve_call(db, t, p, r, x, j)
                if not retry:
                    code = db.get(m.Usage, j.key).error_code
            if code and not retry:
                problem = failure(
                    j,
                    code,
                    n,
                    error.delay if error else None,
                    reason if code == FENCE else error.reason if error else None,
                    current_token,
                    l.budget(db, t, p),
                    r.revision_id,
                    t.state_version,
                )
        if not retry:
            if code:
                raise problem
            return j.receipt
        if code == INVALID:
            invalid_feedback = True
            provider_key = j.key
        until = time.monotonic() + delay
        while time.monotonic() < until:
            time.sleep(min(0.25, max(0, until - time.monotonic())))
            try:
                if not live():
                    break
            except Failure:
                break

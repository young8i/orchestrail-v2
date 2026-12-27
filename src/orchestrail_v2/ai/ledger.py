from decimal import Decimal as D, ROUND_CEILING
import json
from sqlalchemy import select
from ..persistence import models as m
from ..api.control import event, expired, as_utc
from .errors import MESSAGES, VALIDATION
from .port import env, SOFT, HARD, RATE, INVALID, UNAVAILABLE, PLANNER, CODER

BLOCKS = {SOFT: "AI_SOFT_BUDGET_PAUSED", HARD: "AI_BUDGET_HARD_LIMIT_BLOCKED"}
RETRY = "AI_RETRYABLE_BLOCKED"


def price(model):
    if model == "deterministic-v1":
        return D(0), D(0), False
    rates = json.loads(env("PRICES", "{}"), parse_float=D)
    a, b = map(D, map(str, rates.get(model, [10, 30])))
    if not (0 <= a <= 1000 and 0 <= b <= 1000):
        raise ValueError
    return a, b, model not in rates


def amount(rates, i, o):
    return ((rates[0] * i + rates[1] * o) / 1000000).quantize(D(".000001"), rounding=ROUND_CEILING)


def rows(db, t):
    return db.scalars(select(m.Usage).filter_by(task_id=t.id).order_by(m.Usage.step_no)).all()


def budget(db, t, p, projected=0):
    data = rows(db, t)
    spent = sum((a.cost_usd for a in data if a.status != "RUNNING"), D(0))
    projected += sum(a.cost_usd for a in data if a.status == "RUNNING")
    limits = p.admission or {}
    soft = D(str(limits.get("soft_limit", 1)))
    hard = D(str(limits.get("hard_limit", 3)))
    grant = db.get(m.BudgetOverrideRow, t.current_revision_id)
    extra = (
        grant.amount if grant and not grant.consumed_at and not expired(grant.expires_at) else D(0)
    )
    status = "OK"
    if spent + projected > hard:
        status = "HARD_LIMIT_EXCEEDED"
    elif spent + projected > soft + extra:
        status = "SOFT_LIMIT_PAUSED"
    elif spent >= (soft + extra) * D(".8"):
        status = "SOFT_WARN"
    return dict(
        spent_usd=str(spent),
        soft_limit_usd=str(soft),
        hard_limit_usd=str(hard),
        override_extra_usd=str(extra),
        projected_next_usd=str(projected),
        cost_estimated=any(a.cost_estimated for a in data),
        status=status,
    )


def limit(b):
    return {"HARD_LIMIT_EXCEEDED": HARD, "SOFT_LIMIT_PAUSED": SOFT}.get(b["status"])


def tokens(i, o, cached=None):
    return dict(prompt_tokens=i, completion_tokens=o, total_tokens=i + o, cached_tokens=cached)


def metadata(a):
    return dict(
        role_profile=a.role_profile,
        executor_mode=a.executor_mode,
        model_id=a.model_id,
        token_usage=tokens(a.input_tokens, a.output_tokens, a.sanitized_trace_steps.get("cached")),
        cost_usd=str(a.cost_usd),
        cost_estimated=a.cost_estimated,
    )


def snapshot(db, t, r):
    data = [a for a in rows(db, t) if a.run_id == r.id]
    if not data:
        return {}
    a = data[-1]
    b = budget(
        db,
        t,
        db.get(m.ProjectRow, t.project_id),
        D(a.sanitized_trace_steps.get("next", "0")) if a.error_code in BLOCKS else D(0),
    )
    result = metadata(a)
    result.update(
        executor_mode="hybrid" if len({z.executor_mode for z in data}) > 1 else a.executor_mode,
        token_usage=tokens(
            sum(z.input_tokens for z in data),
            sum(z.output_tokens for z in data),
            sum(z.sanitized_trace_steps.get("cached") or 0 for z in data)
            if any(z.sanitized_trace_steps.get("cached") is not None for z in data)
            else None,
        ),
        cost_usd=str(sum(z.cost_usd for z in data if z.status != "RUNNING") or "0"),
        cost_estimated=any(z.cost_estimated for z in data),
        sanitized_trace_steps=[z.sanitized_trace_steps["trace"] for z in data[-50:]],
        ai_budget=b,
        last_ai_error=a.sanitized_trace_steps.get("error"),
    )
    return result


def runs(db, t, query):
    result = db.scalars(query).all()
    for r in result:
        s = snapshot(db, t, r)
        if s:
            r.executor_mode, r.model_id, r.total_tokens, r.cost_usd = (
                s["executor_mode"],
                s["model_id"],
                s["token_usage"]["total_tokens"],
                s["cost_usd"],
            )
    return result


def record(db, t, a, phase, code=None, retries=0, delay=None, projected=0):
    a.error_code = code
    now = m.utcnow().isoformat()
    trace = dict(
        step_no=a.step_no,
        role_profile=a.role_profile,
        executor_mode=a.executor_mode,
        model_id=a.model_id,
        action={PLANNER: "GENERATE_PLAN", CODER: "GENERATE_PATCH"}.get(
            a.role_profile, "RUN_REVIEW"
        ),
        status=a.status,
        summary=MESSAGES[code]
        if code
        else {"RUNNING": "已认领，正在执行", "SUCCEEDED": "输出已校验并应用"}.get(
            a.status, "执行状态已更新"
        ),
        duration_ms=a.duration_ms,
        occurred_at=now,
    )
    info = dict(
        trace=trace,
        next=str(projected),
        cached=(a.sanitized_trace_steps or {}).get("cached"),
    )
    if code:
        info["error"] = dict(
            code=code,
            message=MESSAGES[code],
            validation_errors=VALIDATION if code == INVALID else [],
            retryable=code in (RATE, INVALID, UNAVAILABLE),
            counts_against_fix_limit=False,
            retry_after_seconds=delay,
            auto_retries_attempted=retries,
            role_profile=a.role_profile,
            occurred_at=now,
        )
    a.sanitized_trace_steps = info
    db.flush()
    if t.active_run_id == a.run_id:
        if a.executor_mode != "deterministic" or code:
            event(
                db,
                t,
                "AI 执行状态更新",
                bump=False,
                notice=dict(
                    event="ai_execution_updated",
                    data=dict(
                        run_id=a.run_id,
                        phase=phase,
                        executor_mode=a.executor_mode,
                        role_profile=a.role_profile,
                        status=a.status,
                        step_no=a.step_no,
                        state_version=t.state_version,
                    ),
                ),
            )
            db.flush()
        x = db.get(m.Execution, a.run_id)
        if x:
            x.data = {
                **x.data,
                "ai_execution": snapshot(db, t, db.get(m.TaskRunRow, a.run_id)),
            }


def pause(db, t, x, phase, code):
    t.stage_label = BLOCKS.get(code, RETRY)
    if x:
        x.phase = t.stage_label
        x.data = {**x.data, "ai_resume": phase}
    event(db, t, t.stage_label)


def stale(a, timeout):
    return (m.utcnow() - as_utc(a.created_at)).total_seconds() > timeout + 15


def actions(phase, b, can_write):
    choices = ["CANCEL"]
    if phase == BLOCKS[HARD]:
        choices.append("CLOSE_FAILED")
    elif phase == RETRY or (not limit(b) and D(b["override_extra_usd"]) > 0):
        choices.append("RETRY")
    if can_write and phase != BLOCKS[SOFT]:
        choices.append("HANDOVER_REQUEST")
    return choices


def recover(w, r, x, action):
    from ..api.errors import fail
    from ..api.control import check_halt

    db, t = w.db, w.task
    check_halt(db, w.project)
    if t.review_required:
        fail(409, "APPROVAL_BINDING_INVALIDATED")
    b = snapshot(db, t, r)["ai_budget"]
    details = dict(
        revision_id=r.revision_id,
        spent_usd=b["spent_usd"],
        projected_next_usd=b["projected_next_usd"],
        hard_limit_usd=b["hard_limit_usd"],
        counts_against_fix_limit=False,
    )
    if t.stage_label == BLOCKS[HARD] or limit(b) == HARD:
        if action == "CLOSE_FAILED" and not x:
            from ..api.tasks import stop_local
            from ..api.lifecycle import deadlines

            stop_local(db, t)
            deadlines(db, t)
            r.status = t.stage_label = t.closure_state = "FAILED"
            event(db, t, "FAILED")
            return
        fail(422, HARD, **details)
    if action != "RETRY":
        fail(409, "ACTIVE_RUN_CONFLICT")
    if t.stage_label == BLOCKS[SOFT] and "RETRY" not in actions(t.stage_label, b, False):
        fail(
            428,
            SOFT,
            trigger_stage="RUNTIME",
            current_state_version=t.state_version,
            missing_items=["soft_budget"],
            soft_limit=b["soft_limit_usd"],
            hard_limit=b["hard_limit_usd"],
            estimated_cost=b["projected_next_usd"],
            **details,
        )
    r.attempt_fence_token += 1
    if x:
        x.phase = x.data["ai_resume"]
    t.stage_label = x.phase if x else "PLANNING"
    event(db, t, t.stage_label)

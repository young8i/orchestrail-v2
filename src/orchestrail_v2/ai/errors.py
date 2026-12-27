"""The asynchronous boundary persists the same safe diagnostic as the worker returns."""

from fastapi import HTTPException
from .port import FENCE, RATE, SOFT, HARD, INVALID, UNAVAILABLE

STATUS = {FENCE: 409, RATE: 429, SOFT: 428, HARD: 422, INVALID: 422, UNAVAILABLE: 503}
MESSAGES = {
    FENCE: "执行许可已变化，已丢弃本次提案",
    RATE: "模型接口限流，请稍后重试",
    SOFT: "请申请单次预算放行并显式继续",
    HARD: "本次调用超出硬预算，已停止自动推进",
    INVALID: "输出未通过结构或覆盖校验",
    UNAVAILABLE: "模型服务或本地执行器暂不可用",
}
VALIDATION = ["请检查必填字段、授权路径、验收条件及提交覆盖范围"]


def failure(j, code, n, delay, reason, current, b, revision, version):
    details = dict(
        counts_against_fix_limit=False,
        role_profile=j.profile.role,
        executor_mode=j.driver
        if j.driver in ("deterministic", "openai_compat", "cli_agent")
        else "hybrid",
        model_id=j.model or "unconfigured",
    )
    if code == FENCE:
        details.update(
            run_id=j.run,
            expected_fence_token=j.token,
            current_fence_token=current,
            reason=reason,
            business_code_writes=0,
        )
    elif code == INVALID:
        details.update(validation_errors=VALIDATION)
    elif code in (HARD, SOFT):
        details.update(
            revision_id=revision,
            spent_usd=b["spent_usd"],
            projected_next_usd=str(j.reserve),
            hard_limit_usd=b["hard_limit_usd"],
        )
        if code == SOFT:
            details.update(
                trigger_stage="RUNTIME",
                missing_items=["soft_budget"],
                current_state_version=version,
                estimated_cost=str(j.reserve),
                soft_limit=b["soft_limit_usd"],
                hard_limit=b["hard_limit_usd"],
            )
    elif code == RATE:
        details.update(retry_after_seconds=delay, auto_retries_attempted=n)
    else:
        details.update(reason=reason or "UNREACHABLE", auto_retries_attempted=n)
    return HTTPException(
        STATUS[code],
        dict(
            code=code,
            message=MESSAGES[code],
            retryable=code in (RATE, INVALID, UNAVAILABLE),
            details=details,
        ),
    )

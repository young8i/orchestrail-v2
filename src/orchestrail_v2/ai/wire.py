from typing import Literal
from pydantic import BaseModel, Field

ExecutorMode = Literal["deterministic", "openai_compat", "cli_agent", "hybrid"]
RoleProfile = Literal["PLANNER", "CODER", "INDEPENDENT_REVIEWER"]


class TokenUsage(BaseModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cached_tokens: int | None = None


class SanitizedTraceStep(BaseModel):
    step_no: int = Field(ge=1)
    role_profile: RoleProfile
    executor_mode: ExecutorMode
    model_id: str = Field(max_length=128)
    action: Literal[
        "LOAD_CONTEXT",
        "GENERATE_PLAN",
        "VALIDATE_SCHEMA",
        "GENERATE_PATCH",
        "VERIFY_FENCE",
        "APPLY_COMMIT",
        "RUN_REVIEW",
        "BUDGET_CHECK",
        "RETRY_BACKOFF",
    ]
    status: Literal["RUNNING", "SUCCEEDED", "RETRYING", "PAUSED", "FAILED", "REJECTED_BY_FENCE"]
    summary: str = Field(max_length=240)
    duration_ms: int | None = None
    occurred_at: str


class AIBudgetSnapshot(BaseModel):
    spent_usd: str
    soft_limit_usd: str
    hard_limit_usd: str
    override_extra_usd: str
    projected_next_usd: str
    cost_estimated: bool
    status: Literal["OK", "SOFT_WARN", "SOFT_LIMIT_PAUSED", "HARD_LIMIT_EXCEEDED"]


class AIExecutionError(BaseModel):
    validation_errors: list[str] = Field(default_factory=list, max_length=5)
    code: str
    message: str
    retryable: bool
    counts_against_fix_limit: Literal[False]
    retry_after_seconds: int | None = None
    auto_retries_attempted: int
    role_profile: RoleProfile
    occurred_at: str


class UsageView(BaseModel):
    cost_estimated: bool = False
    executor_mode: ExecutorMode | None = None
    model_id: str | None = None
    token_usage: TokenUsage | None = None
    cost_usd: str | None = None


class AIExecutionNotification(BaseModel):
    task_id: str
    run_id: str
    phase: str
    executor_mode: ExecutorMode
    role_profile: RoleProfile
    status: str
    step_no: int
    state_version: int

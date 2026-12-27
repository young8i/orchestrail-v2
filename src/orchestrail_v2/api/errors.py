from sqlalchemy.exc import SQLAlchemyError
from uuid import uuid4

from fastapi import HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.exceptions import HTTPException as StarletteError

CODES = {
    401: ["UNAUTHENTICATED"],
    403: [
        "OWNER_ONLY_FORBIDDEN",
        "PERMISSION_REVOKED",
        "ROLE_FORBIDDEN",
        "QUARANTINE_OWNER_FORBIDDEN",
        "ACCEPTANCE_ACCESS_MISSING",
        "REOPEN_PERMISSION_DENIED",
        "EVIDENCE_RETENTION_EXPIRED",
    ],
    404: ["RESOURCE_NOT_FOUND"],
    405: ["READ_ONLY_MILESTONE_V2_1"],
    429: ["AI_PROVIDER_RATE_LIMITED"],
    503: ["AI_PROVIDER_UNAVAILABLE"],
    409: [
        "STALE_STATE_VERSION",
        "STALE_TODO_VERSION",
        "IDEMPOTENCY_PAYLOAD_MISMATCH",
        "ACTIVE_RUN_CONFLICT",
        "APPROVAL_BINDING_INVALIDATED",
        "AGENT_STOP_PENDING",
        "APPROVAL_EXPIRED_24H",
        "TARGET_BRANCH_ADVANCED",
        "STOP_REQUIRES_RECONCILIATION",
        "PARTIAL_DELIVERY_UNRECONCILED",
        "PREVIOUS_MR_EXTERNAL_COMMITS",
        "PREVIOUS_MR_STATE_UNKNOWN",
        "AI_FENCE_REJECTED",
    ],
    422: [
        "ADMISSION_BLOCKED",
        "MANDATORY_CHECK_LOCKED",
        "WRITE_GRANT_MISSING",
        "FIX_ROUNDS_EXHAUSTED",
        "INDEPENDENT_REVIEW_INCOMPLETE",
        "QUARANTINE_EVIDENCE_BLOCKED",
        "SAFE_STOP_EVIDENCE_REQUIRED",
        "EMERGENCY_HALT_ACTIVE",
        "REAL_DELIVERY_NOT_ENABLED",
        "DELIVERY_RESULT_UNKNOWN",
        "ACCEPTANCE_MR_NOT_VERIFIED",
        "SNAPSHOT_RESTORE_UNAVAILABLE",
        "UNMERGED_MR_DEPENDENCY_REQUIRED",
        "AI_OUTPUT_SCHEMA_INVALID",
        "AI_BUDGET_HARD_LIMIT_EXCEEDED",
    ],
    428: ["SOFT_BUDGET_APPROVAL_REQUIRED"],
    500: ["INTERNAL_ERROR"],
}


class Details(BaseModel):
    executor_mode: str | None = None
    role_profile: str | None = None
    model_id: str | None = None
    retry_after_seconds: int | None = None
    auto_retries_attempted: int | None = None
    validation_errors: list[str] | None = Field(default=None, max_length=5)
    counts_against_fix_limit: bool | None = None
    trigger_stage: str | None = None
    spent_usd: str | None = None
    projected_next_usd: str | None = None
    hard_limit_usd: str | None = None
    run_id: str | None = None
    expected_fence_token: int | None = None
    current_fence_token: int | None = None
    business_code_writes: int | None = None
    allow_sandbox_auth: bool | None = None
    auth_mode: str | None = None
    oidc_login_url: str | None = None
    login_url: str | None = None
    revision_id: str | None = None
    estimated_cost: str | None = None
    soft_limit: str | None = None
    hard_limit: str | None = None
    scope_type: str | None = None
    scope_id: str | None = None
    actor_id: str | None = None
    reason: str | None = None
    updated_at: str | None = None
    model_config = ConfigDict(extra="allow")
    current_state_version: int | None = None
    expected_state_version: int | None = None
    current_todo_version: int | None = None
    expected_todo_version: int | None = None
    missing_items: list[str] = Field(default_factory=list)


class Error(BaseModel):
    code: str
    message: str
    retryable: bool
    operation_id: str
    details: Details


class Envelope(BaseModel):
    error: Error


MESSAGES = {
    "UNAUTHENTICATED": "请登录或重新验证会话",
    "RESOURCE_NOT_FOUND": "资源不存在",
    "ROLE_FORBIDDEN": "缺少该项目的专项角色",
    "IDEMPOTENCY_PAYLOAD_MISMATCH": "操作标识已用于不同的请求",
    "INTERNAL_ERROR": "服务暂时不可用",
}


def fail(status, code=None, message=None, **details):
    code = code or CODES[status][0]
    raise HTTPException(
        status,
        dict(
            code=code,
            message=message or MESSAGES.get(code, code),
            retryable=code in ("AI_PROVIDER_RATE_LIMITED", "AI_OUTPUT_SCHEMA_INVALID")
            or status >= 500,
            details=details,
        ),
    )


def responses(*statuses):
    return {s: dict(model=Envelope, description=" / ".join(CODES[s])) for s in statuses}


def install_errors(app):
    @app.middleware("http")
    async def protect(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/v2/quarantine"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'; sandbox"
            )
            response.headers["X-Download-Options"] = "noopen"
            response.headers["Content-Disposition"] = "inline"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(Exception)
    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(StarletteError)
    @app.exception_handler(RequestValidationError)
    async def handle(request, exc):
        status = getattr(exc, "status_code", 500)
        detail = getattr(exc, "detail", None)
        if isinstance(exc, RequestValidationError):
            status = 422
            detail = dict(
                message="请求参数缺失或格式错误",
                details={"missing_items": [".".join(map(str, e["loc"])) for e in exc.errors()]},
            )
        if not isinstance(detail, dict):
            detail = {}
        code = detail.get("code", CODES.get(status, ["REQUEST_ERROR"])[0])
        if status == 401 and request.url.path == "/v2/me":
            policy = request.app.state.auth_policy
            detail = {"details": dict(policy, login_url=policy["oidc_login_url"])}
        from ..ai.redaction import contains_credentials

        key = request.headers.get("Idempotency-Key", "")
        if contains_credentials(key):
            key = ""
        return JSONResponse(
            {
                "error": dict(
                    code=code,
                    message=detail.get("message", MESSAGES.get(code, code)),
                    retryable=detail.get("retryable", status >= 500),
                    operation_id=key if 0 < len(key) <= 128 else str(uuid4()),
                    details=detail.get("details", {}),
                )
            },
            status_code=status,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

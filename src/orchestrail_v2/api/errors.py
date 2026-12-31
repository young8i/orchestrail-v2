import logging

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


BLOCKS = {
    "EXECUTION_NODE_OFFLINE": 503,
    "EXECUTION_NODE_DRAINING": 409,
    "TEMPORAL_DISPATCH_FAILED": 503,
    "BROWSER_RUNNER_NOT_ALLOWED": 422,
    "EGO_LITE_UNAVAILABLE": 503,
    "EGO_LITE_USER_TAKEOVER": 409,
    "EGO_LITE_PROFILE_LOCKED": 409,
    "COMMAND_NOT_ALLOWED": 422,
    "COMMAND_TIMEOUT": 503,
    "ENV_COMMAND_ERROR": 503,
    "COMMAND_PROFILE_MISSING": 422,
    "GITLAB_HTTP_POLICY_VIOLATION": 422,
    "REAL_REPO_MIRROR_UNAVAILABLE": 503,
    "REPO_TARGET_BRANCH_INVALID": 422,
}
for code, status in BLOCKS.items():
    CODES[status].append(code)


ONBOARDING = {
    "PROTECTED_PROJECT_IMMUTABLE": 403,
    "PROJECT_ID_ALREADY_EXISTS": 409,
    "STALE_PROJECT_CONFIG_VERSION": 409,
    "PROJECT_HAS_ACTIVE_RUNS": 409,
    "INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED": 422,
    "CREDENTIAL_REUSE_FORBIDDEN": 422,
    "PROJECT_VERIFY_REQUIRED": 422,
    "ADMIN_PROBE_RATE_LIMITED": 429,
    "CREDENTIAL_VAULT_UNAVAILABLE": 503,
}
for code, status in ONBOARDING.items():
    CODES[status].append(code)


class Details(BaseModel):
    conflict_kind: str | None = None
    expected_config_version: int | None = None
    current_config_version: int | None = None
    config_version: int | None = None
    last_verify_status: str | None = None
    project_id: str | None = None
    repo_key: str | None = None
    slot: str | None = None
    target_branch: str | None = None
    policy_reason: str | None = None
    exit_code: int | None = None
    timeout_seconds: int | None = None
    log_artifact_id: str | None = None
    node_id: str | None = None
    last_heartbeat_at: str | None = None
    safe_stop_available: bool | None = None
    active_runs: int | None = None
    command_key: str | None = None
    task_queue: str | None = None
    outbox_status: str | None = None
    runner_mode: str | None = None
    mcp_fallback_hint: bool | None = None
    task_space_name: str | None = None
    profile_policy: str | None = None
    interrupted_ac_id: str | None = None
    auto_retry_suppressed: bool | None = None
    locked_by_hint: str | None = None
    requested_runner: str | None = None
    allowed_runners: list[str] | None = None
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
    "PROTECTED_PROJECT_IMMUTABLE": "内置演示项目只读",
    "PROJECT_ID_ALREADY_EXISTS": "项目标识或远端仓库已登记",
    "STALE_PROJECT_CONFIG_VERSION": "项目配置已更新，请刷新后核对",
    "PROJECT_HAS_ACTIVE_RUNS": "请先结束活动任务再撤出项目",
    "INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED": "仓库原点或传输配置不符合安全策略",
    "CREDENTIAL_REUSE_FORBIDDEN": "请检查机器人绑定与令牌是否独立",
    "PROJECT_VERIFY_REQUIRED": "请重新完成全仓只读核验",
    "ADMIN_PROBE_RATE_LIMITED": "只读核验过于频繁，请稍后再试",
    "CREDENTIAL_VAULT_UNAVAILABLE": "私有托管暂不可用",
    "COMMAND_NOT_ALLOWED": "该命令未通过项目白名单校验",
    "COMMAND_TIMEOUT": "受控命令超时，已停止进程",
    "ENV_COMMAND_ERROR": "执行环境不可用",
    "COMMAND_PROFILE_MISSING": "项目尚未配置必需的受控检查",
    "GITLAB_HTTP_POLICY_VIOLATION": "仓库原点不符合传输策略",
    "REAL_REPO_MIRROR_UNAVAILABLE": "仓库镜像或工作区暂不可用",
    "REPO_TARGET_BRANCH_INVALID": "请核对目标分支及核定基线",
    "EXECUTION_NODE_OFFLINE": "原执行节点离线，已保留绑定",
    "EXECUTION_NODE_DRAINING": "节点正在优雅下线，暂停接单",
    "TEMPORAL_DISPATCH_FAILED": "调度派发未确认，请核对节点与待发命令",
    "BROWSER_RUNNER_NOT_ALLOWED": "该驱动或隔离策略不在项目与节点的允许范围内",
    "EGO_LITE_UNAVAILABLE": "独立测试浏览器不可用，已暂停自测",
    "EGO_LITE_USER_TAKEOVER": "请在独立测试窗口完成操作，再由本人交回续测",
    "EGO_LITE_PROFILE_LOCKED": "独立测试 Profile 已被占用",
    "UNAUTHENTICATED": "请登录或重新验证会话",
    "RESOURCE_NOT_FOUND": "资源不存在",
    "ROLE_FORBIDDEN": "缺少该项目的专项角色",
    "IDEMPOTENCY_PAYLOAD_MISMATCH": "操作标识已用于不同的请求",
    "INTERNAL_ERROR": "服务暂时不可用",
}


def fail(status, code=None, message=None, *, retryable=None, **details):
    code = code or CODES[status][0]
    if code in BLOCKS:
        details["counts_against_fix_limit"] = False
    raise HTTPException(
        status,
        dict(
            code=code,
            message=message or MESSAGES.get(code, code),
            retryable=retryable if retryable is not None
            else code in ("AI_PROVIDER_RATE_LIMITED", "AI_OUTPUT_SCHEMA_INVALID",
                          "ADMIN_PROBE_RATE_LIMITED")
            or status >= 500 or (code in BLOCKS and status == 409),
            details=details,
        ),
    )


def responses(*statuses, onboarding=False):
    return {s: dict(model=Envelope, description=" / ".join(
        code for code in CODES[s] if onboarding or code not in ONBOARDING
    )) for s in statuses}


def install_errors(app):
    @app.middleware("http")
    async def protect(request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            # Starlette's server-error handler re-raises to the ASGI logger after
            # sending a response. Terminate unexpected failures at this boundary.
            logging.error("API request failed: INTERNAL_ERROR")
            response = await handle(request, None)
        if request.url.path.startswith("/v2/quarantine") or "/command-logs/" in request.url.path:
            response.headers["Content-Security-Policy"] = (
                "default-src 'none'; frame-ancestors 'none'; sandbox"
            )
            response.headers["X-Download-Options"] = "noopen"
            response.headers["Content-Disposition"] = "inline"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(Exception)
    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(StarletteError)
    @app.exception_handler(RequestValidationError)
    async def handle(request, exc):
        status = exc.status_code if isinstance(exc, StarletteError) else 500
        detail = exc.detail if isinstance(exc, StarletteError) else None
        onboarding = request.url.path.startswith("/v2/admin/projects")
        if onboarding and isinstance(exc, RequestValidationError):
            status = 422
            # Only static schema locations. Map keys and extra field names are caller input.
            known = {"repos", "rotations", "member_bindings", "draft_connection", "steps",
                     "origin", "transport_policy",
                     "ca_bundle_pem", "reason", "expected_config_version", "Idempotency-Key"}
            locations = []
            for item in exc.errors()[:5]:
                path = [str(item["loc"][0])] if item["loc"] else ["body"]
                if item["type"] != "extra_forbidden":
                    for part in item["loc"][1:]:
                        if not isinstance(part, int) and part not in known:
                            break
                        path.append(str(part))
                locations.append(".".join(path))
            detail = dict(message="请求参数缺失或格式错误", details=dict(missing_items=locations))
            if any(loc.endswith((".origin", ".transport_policy", ".ca_bundle_pem"))
                   for loc in locations):
                detail = dict(code="INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED",
                              details=dict(policy_reason="TRANSPORT"))
        elif isinstance(exc, RequestValidationError):
            status = 422
            detail = dict(
                message="请求参数缺失或格式错误",
                details={"missing_items": [".".join(map(str, e["loc"])) for e in exc.errors()]},
            )
        if isinstance(exc, RequestValidationError) and any(
            e["loc"][:2] in (("body", "browser_runner"), ("body", "browser_profile_policy"))
            for e in exc.errors()
        ) and request.url.path.startswith("/v2/tasks"):
            code = "BROWSER_RUNNER_NOT_ALLOWED"
            detail = dict(code=code, message=MESSAGES[code],
                          details=dict(missing_items=["browser_runner_or_profile"], counts_against_fix_limit=False))
        if isinstance(exc, RequestValidationError) and request.url.path.startswith("/v2/internal/"):
            detail = dict(details={"missing_items": ["node_payload"]})
        if not isinstance(detail, dict):
            detail = {}
        code = detail.get("code", CODES.get(status, ["REQUEST_ERROR"])[0])
        if status == 401 and request.url.path == "/v2/me":
            policy = request.app.state.auth_policy
            detail = {"details": dict(policy, login_url=policy["oidc_login_url"])}
        from ..ai.redaction import contains_credentials

        key = request.headers.get("Idempotency-Key", "")
        if onboarding or contains_credentials(key) or key in request.cookies.values():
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

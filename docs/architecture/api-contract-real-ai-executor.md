# Orchestrail V2 真实 AI 执行器 API 与错误码契约

**版本**　v1.0（增量向后兼容契约，衔接 `contracts/openapi.json` v2.3 / 基线 `79171c8`） · 更新于 2026-12-27  
**关联文档**　[V2-1/V2-2 API 契约](api-contract-v2-1-to-v2-2.md) · [V2-3 API 契约](api-contract-v2-3-pilot.md) · [核心架构 RFC](rfc-core-design.md) · [真实 AI 执行器实施计划](../plans/v2-real-ai-executor-plan.md) · [真实 AI 体验与增量界面规范](../design/v2-real-ai-ux-ui-spec.md)

> **单一来源与向后兼容声明（SSOT）**：本文在已验收的 `contracts/openapi.json`（`info.version = "2.3"`，基线 `79171c8`，含 56 条路径、144 个 Schema）基础上，增量定义真实 AI 执行器接入所需的**可选响应扩展字段、管理中心脱敏探针扩展、无正文增量 SSE 事件帧与新增语义错误码**。
> - **100% 向后兼容约束**：所有既有 V2-1 ~ V2-3 端点路径、请求体必填字段、响应必填字段及 `deterministic` 默认模式行为**零破坏性改动**；所有新增响应字段均为可选字段（`nullable` 或有安全默认值），旧客户端可直接忽略未知字段，新客户端可平滑降级兼容旧后端。
> - **安全红线**：任何 HTTP 响应、错误 `details`、SSE 帧与 OpenAPI 示例**严禁包含** API Key、Auth Header、未脱敏原始提示词、未脱敏模型原始长输出、源码 Diff 正文或 `evidence-quarantine` 原件地址。

---

## 1. 通用公共 Schema 定义（新增复用类型）

以下 5 个标准结构在执行视图、审查记录、任务详情与预检探针间统一复用，避免字段命名漂移：

### 1.1 `ExecutorMode` 与 `RoleProfile` 枚举

```json
{
  "ExecutorMode": ["deterministic", "openai_compat", "cli_agent", "hybrid"],
  "RoleProfile": ["PLANNER", "CODER", "INDEPENDENT_REVIEWER"]
}
```

### 1.2 `TokenUsage`

```json
{
  "prompt_tokens": 8420,
  "completion_tokens": 4060,
  "total_tokens": 12480,
  "cached_tokens": 1200
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `prompt_tokens` | `integer (≥ 0)` | 是 | 累计输入 Token 数（`deterministic` 模式下为 `0`） |
| `completion_tokens` | `integer (≥ 0)` | 是 | 累计输出 Token 数（`deterministic` 模式下为 `0`） |
| `total_tokens` | `integer (≥ 0)` | 是 | 累计总 Token 数（`prompt_tokens + completion_tokens`） |
| `cached_tokens` | `integer (≥ 0) \| null` | 否 | 命中上游提示词缓存的 Token 数（网关未返回时为 `null`） |

### 1.3 `SanitizedTraceStep`（白名单脱敏步骤摘要）

```json
{
  "step_no": 2,
  "role_profile": "CODER",
  "executor_mode": "openai_compat",
  "model_id": "gpt-4.1",
  "action": "GENERATE_PATCH",
  "status": "SUCCEEDED",
  "summary": "已生成授权交集仓（order-api, shop-web）结构化补丁，待复核停写栅栏后落盘",
  "duration_ms": 4820,
  "occurred_at": "2026-12-27T06:21:14Z"
}
```

| 字段 | 类型 | 约束与脱敏规则 |
| --- | --- | --- |
| `step_no` | `integer (≥ 1)` | 同一 Run 内单调递增序号（最多保留最近 50 步，防止 JSON 膨胀） |
| `role_profile` | `RoleProfile` | `PLANNER` / `CODER` / `INDEPENDENT_REVIEWER` |
| `executor_mode` | `ExecutorMode` | 本步实际执行的驱动类型 |
| `model_id` | `string (≤ 128)` | 脱敏模型标识（如 `deterministic-v1`、`gpt-4.1`、`claude-sonnet-4-5`），禁止含 URL/密钥 |
| `action` | `string` | 枚举：`LOAD_CONTEXT` \| `GENERATE_PLAN` \| `VALIDATE_SCHEMA` \| `GENERATE_PATCH` \| `VERIFY_FENCE` \| `APPLY_COMMIT` \| `RUN_REVIEW` \| `BUDGET_CHECK` \| `RETRY_BACKOFF` |
| `status` | `string` | `RUNNING` \| `SUCCEEDED` \| `RETRYING` \| `PAUSED` \| `FAILED` \| `REJECTED_BY_FENCE` |
| `summary` | `string (≤ 240)` | 强制经过 `ai/redaction.py` 清洗的单行脱敏摘要，严禁含源码正文、提示词原文或凭据 |
| `duration_ms` | `integer (≥ 0) \| null` | 单步耗时毫秒数（`RUNNING` 时可为 `null`） |
| `occurred_at` | `Timestamp (UTC ISO-8601)` | 步骤记录时间 |

### 1.4 `AIBudgetSnapshot` 与 `AIExecutionError`

```json
{
  "budget": {
    "spent_usd": "0.4250",
    "soft_limit_usd": "1.0000",
    "hard_limit_usd": "3.0000",
    "override_extra_usd": "0.0000",
    "projected_next_usd": "0.0800",
    "cost_estimated": false,
    "status": "OK"
  },
  "last_error": {
    "code": "AI_PROVIDER_RATE_LIMITED",
    "message": "模型接口触发限流（429），已自动暂停当前步骤",
    "retryable": true,
    "counts_against_fix_limit": false,
    "retry_after_seconds": 30,
    "auto_retries_attempted": 2,
    "role_profile": "CODER",
    "occurred_at": "2026-12-27T06:22:00Z"
  }
}
```

- **金额精度约定**：`cost_usd` 及所有 `*_usd` 字段一律采用**十进制字符串**（如 `"0.0425"`，对应数据库 `NUMERIC(12,6)`），避免 IEEE-754 浮点误差。
- `budget.status` 枚举：`OK` \| `SOFT_WARN`（`≥80%` 软限）\| `SOFT_LIMIT_PAUSED` \| `HARD_LIMIT_EXCEEDED`。
- `last_error.counts_against_fix_limit`：对上述 5 类 AI 基础设施/格式/预算/栅栏异常**恒为 `false`**，前端据此直接渲染“未扣除 3 轮自动修复次数”。

---

## 2. 现有接口向后兼容扩展契约

### 2.1 执行状态查询：`GET /v2/tasks/{task_id}/execution`

衔接 `src/orchestrail_v2/api/wave2_types.py` (`ExecutionView`) 与 `execution_reads.py`。在保留全部既有字段（`stage`, `state_version`, `run_id`, `phase`, `node_online`, `confirmed_repos`, `writable_repos`, `impact`, `workspaces`, `conflict_files`, `optional_checks`, `available_actions`）的基础上，新增可选顶层字段：

- `executor_mode?: ExecutorMode`（如 `"deterministic"` / `"openai_compat"` / `"cli_agent"` / `"hybrid"`）
- `role_profile?: RoleProfile | null`（当前活跃或最近执行的 AI 角色 Profile）
- `model_id?: string | null`（当前角色对应脱敏模型标识）
- `token_usage?: TokenUsage | null`（本 Run 累计 Token 消耗）
- `cost_usd?: string | null`（本 Run 累计预估费用 USD 十进制字符串）
- `cost_estimated?: boolean`（是否含估算单价或 CLI 字符估算，默认 `false`）
- `sanitized_trace_steps?: SanitizedTraceStep[]`（默认 `[]`，按 `step_no` 升序，仅含白名单脱敏步骤摘要）
- `ai_budget?: AIBudgetSnapshot | null`（本需求版本累计费用与软/硬限额状态）
- `last_ai_error?: AIExecutionError | null`（最近一次未恢复的 AI 异常摘要，恢复成功后置 `null`）

**扩展响应示例（向后兼容 `ExecutionView`）**：

```json
{
  "stage": "DEVELOP",
  "state_version": 11,
  "run_id": "RUN-1024-3",
  "phase": "DEVELOP",
  "node_online": true,
  "confirmed_repos": ["order-api", "shop-web"],
  "writable_repos": ["order-api", "shop-web"],
  "conflict_files": [],
  "optional_checks": {},
  "available_actions": ["CANCEL", "PAUSE"],
  "executor_mode": "openai_compat",
  "role_profile": "CODER",
  "model_id": "gpt-4.1",
  "token_usage": {
    "prompt_tokens": 8420,
    "completion_tokens": 4060,
    "total_tokens": 12480,
    "cached_tokens": 1200
  },
  "cost_usd": "0.0425",
  "cost_estimated": false,
  "sanitized_trace_steps": [
    {
      "step_no": 1,
      "role_profile": "PLANNER",
      "executor_mode": "openai_compat",
      "model_id": "gpt-4.1",
      "action": "GENERATE_PLAN",
      "status": "SUCCEEDED",
      "summary": "只读规划完成：覆盖 A1/A2，确认目标仓 order-api, shop-web",
      "duration_ms": 3210,
      "occurred_at": "2026-12-27T06:20:02Z"
    },
    {
      "step_no": 2,
      "role_profile": "CODER",
      "executor_mode": "openai_compat",
      "model_id": "gpt-4.1",
      "action": "GENERATE_PATCH",
      "status": "RUNNING",
      "summary": "正在按已确认方案生成授权交集仓代码补丁",
      "duration_ms": null,
      "occurred_at": "2026-12-27T06:21:14Z"
    }
  ],
  "ai_budget": {
    "spent_usd": "0.0425",
    "soft_limit_usd": "1.0000",
    "hard_limit_usd": "3.0000",
    "override_extra_usd": "0.0000",
    "projected_next_usd": "0.0300",
    "cost_estimated": false,
    "status": "OK"
  },
  "last_ai_error": null
}
```

> **新增可恢复阶段说明**：为保持既有阶段名称语义稳定，AI 可恢复暂停态扩展以下 `phase` 值，同时通过 `available_actions` 精准驱动前端按钮（严禁前端硬编码猜测）：
> - `AI_RETRYABLE_BLOCKED`（限流 / 超时 / 上游不可用 / Schema 校验失败）：`available_actions` 包含 `"RETRY"`、`"HANDOVER_REQUEST"`（改码阶段且有写权时）、`"CANCEL"`；
> - `AI_SOFT_BUDGET_PAUSED`（运行期超软预算）：待管理员调用既有 `POST /v2/admin/budget-overrides` 放行后，`available_actions` 开放 `"RETRY"`（确认额度继续）与 `"CANCEL"`；
> - `AI_BUDGET_HARD_LIMIT_BLOCKED`（触发硬预算上限）：`available_actions` **绝不包含 `"RETRY"`**，仅包含 `"HANDOVER_REQUEST"`（有写权时）、`"CLOSE_FAILED"` 与 `"CANCEL"`。

### 2.2 独立审查记录查询：`GET /v2/tasks/{task_id}/reviews`

衔接 `wave2_types.py` (`Review`)，在既有字段（`review_id`, `reviewer_profile`, `reviewer_identity`, `reviewed_commits_map`, `covers_manual_changes`, `verdict`, `blocking_issues`, `advisory_notes`, `objections`, `refs`）基础上，新增可选字段：

- `executor_mode?: ExecutorMode`
- `role_profile?: Literal["INDEPENDENT_REVIEWER"]`
- `model_id?: string | null`
- `heterogeneous_model?: boolean | null`（当且仅当后端确认审查模型 `model_id` 与该 Run 改码模型不同时为 `true`，同模型为 `false`，`deterministic` 为 `null`）
- `isolated_session_id?: string | null`（脱敏独立会话哈希，证明不等于 Coder 会话）
- `token_usage?: TokenUsage | null`
- `cost_usd?: string | null`

### 2.3 任务详情与方案版本轻量投影：`GET /v2/tasks/{task_id}`

衔接 `schemas.py` (`Run` / `Detail`) 与 `inputs.py` (`Plan`)：
- `Plan` 新增可选字段：`executor_mode?: ExecutorMode`、`role_profile?: Literal["PLANNER"]`、`model_id?: string | null`、`token_usage?: TokenUsage | null`、`cost_usd?: string | null`；
- `Run` 新增可选字段：`executor_mode?: ExecutorMode`、`model_id?: string | null`、`total_tokens?: int`、`cost_usd?: string | null`；
- 权限拦截与既有逻辑完全不变（他人 `403 OWNER_ONLY_FORBIDDEN`，撤权 `403 PERMISSION_REVOKED`）。

### 2.4 操作重试与预算放行（零新增路径，复用既有控制接口）

1. **`POST /v2/tasks/{task_id}/operations`**（衔接 `api/execution.py`）：
   - 既有 `action = "RETRY"` 除支持 `ENV_INTERRUPTED`、`EVIDENCE_INCOMPLETE` 外，增量支持在 `phase == "AI_RETRYABLE_BLOCKED"`（限流/超时/Schema 失败）及软预算放行后的 `AI_SOFT_BUDGET_PAUSED` 下原地恢复到被中断的 `PLANNING` / `DEVELOP` / `FIX` / `REVIEW` 阶段；
   - 在 `AI_BUDGET_HARD_LIMIT_BLOCKED` 下调用 `RETRY` 强制返回 **`422 AI_BUDGET_HARD_LIMIT_EXCEEDED`**；
   - 若限流冷却未结束（`retry_after_seconds > 0`），可选返回 `429 AI_PROVIDER_RATE_LIMITED` 并附剩余秒数。
2. **`POST /v2/admin/budget-overrides`**（衔接 `api/governance.py`）：
   - 除既有的 `ADMISSION_BLOCKED` 准入阶段外，增量放开在任务处于 `AI_SOFT_BUDGET_PAUSED` 运行期暂停态时受理单次追加额度审批（校验 `spent_usd + projected_next_usd <= hard_limit`，超出硬限仍拒绝 `422 AI_BUDGET_HARD_LIMIT_EXCEEDED`），获批后写入时间线“软预算已放行，请本人复核继续”，不静默自动重启执行。

### 2.5 管理中心基础设施就绪探针：`GET /v2/admin/infra-readiness` 与 `GET /v2/health`

1. **`GET /v2/admin/infra-readiness`**（衔接 `src/orchestrail_v2/infra/preflight.py` 与 `api/auth.py`）：
   - 权限边界不变（仅 `AUDITOR` / `PLATFORM_ADMIN` / `OPS` / `PROJECT_MANAGER` 可读，普通研发 `403 ROLE_FORBIDDEN`）；
   - `components` 新增第 6 个标准 `InfraCheck` 成员 **`ai_executor`**（既有 `gitlab`/`docker`/`minio`/`temporal`/`oidc` 保持原样）：

```json
{
  "overall_status": "DEGRADED",
  "mode": "SANDBOX",
  "checked_at": "2026-12-27T06:30:00Z",
  "summary": "策略或配置未通过",
  "components": {
    "gitlab": { "status": "NOT_CONFIGURED", "mode": "SANDBOX", "checked_at": "2026-12-27T06:30:00Z", "summary": "缺少必要配置" },
    "docker": { "status": "NOT_CONFIGURED", "mode": "LOOPBACK", "checked_at": "2026-12-27T06:30:00Z", "summary": "缺少必要配置" },
    "minio": { "status": "NOT_CONFIGURED", "mode": "DIRECTORY", "checked_at": "2026-12-27T06:30:00Z", "summary": "缺少必要配置" },
    "temporal": { "status": "NOT_CONFIGURED", "mode": "LOCAL", "checked_at": "2026-12-27T06:30:00Z", "summary": "缺少必要配置" },
    "oidc": { "status": "NOT_CONFIGURED", "mode": "SANDBOX", "checked_at": "2026-12-27T06:30:00Z", "summary": "缺少必要配置" },
    "ai_executor": {
      "status": "READY",
      "mode": "OPENAI_COMPAT",
      "checked_at": "2026-12-27T06:30:00Z",
      "summary": "只读核验通过 · planner=gpt-4.1 / coder=gpt-4.1 / reviewer=claude-sonnet-4-5"
    }
  }
}
```

   - `components.ai_executor.mode` 合法白名单：`DETERMINISTIC` | `OPENAI_COMPAT` | `CLI_AGENT` | `HYBRID`；
   - **严禁输出**：`api_key`、`authorization`、带用户密码的 `base_url`、本地密钥文件路径或上游原始报错堆栈；
   - **兼容说明**：`overall_status` 仍按既有规则聚合；在默认离线 `deterministic` 模式下 `ai_executor.status == "READY"`，不会拉低既有沙箱或试点整体就绪状态。
2. **`GET /v2/health`**（衔接 `schemas.py` `Health`）：
   - 新增可选只读发现字段 `ai_executor_mode?: ExecutorMode`（默认 `"deterministic"`），仅用于前端展示模式标识，不携带任何模型或密钥配置。

---

## 3. 无正文增量 SSE 事件帧（`GET /v2/tasks/{task_id}/events`）

衔接 `src/orchestrail_v2/api/events.py` 与 `schemas.py` (`SSE_DATA`)，保持既有 5 类事件帧（`timeline_event`、`todo_updated`、`permission_invalidated`、`delivery_repo_updated`、`acceptance_lease_updated`）不变，新增 1 类**无正文轻量状态通知帧** `ai_execution_updated`：

```text
id: ai-1024-3-2
event: ai_execution_updated
data: {"task_id":"TASK-1024","run_id":"RUN-1024-3","phase":"DEVELOP","executor_mode":"openai_compat","role_profile":"CODER","status":"RUNNING","step_no":2,"state_version":11}
```

**强约束（与 `del-*` / `lease-*` 完全一致）**：
1. **零敏感正文**：帧载荷仅含结构化状态元字段（`task_id`, `run_id`, `phase`, `executor_mode`, `role_profile`, `status`, `step_no`, `state_version`），**严禁携带** `summary` 自由文本、提示词、模型输出、代码 Diff、错误堆栈或费用详情；前端收到该帧后按需调用鉴权接口 `GET /v2/tasks/{task_id}/execution` 拉取脱敏快照；
2. **游标兼容性**：事件 `id` 采用 `ai-<row_id>` 字符串前缀，**不推进数字 `Last-Event-ID`（`task_sequence`）游标**，仅 `timeline_event` 推进数字游标，确保断线重连补读与既有 SSE 客户端 100% 兼容；
3. **撤权最高优先级**：若订阅期间用户被撤权，仍立即推送 `permission_invalidated` 并关流，绝不再下发任何 `ai_execution_updated` 帧。

---

## 4. 新增语义错误码与恢复语义（增量扩展 `src/orchestrail_v2/api/errors.py`）

沿用统一错误信封 `{"error": {"code", "message", "retryable", "operation_id", "details"}}`；同步增强 `errors.py` 异常处理函数支持从 `detail.get("retryable")` 读取显式可重试标记（此前仅默认 `status >= 500` 为 `true`），使 `429` / `422` 可恢复 AI 异常能精确返回 `retryable: true`。

| HTTP | `error.code` | `retryable` | 扣减 3 轮修复次数 | 触发场景 | 关键白名单 `details` 字段（严禁含凭据/原始响应体） |
| ---: | --- | :---: | :---: | --- | --- |
| `503` | `AI_PROVIDER_UNAVAILABLE` | `true` | **否** | 模型网关不可达、连接/读取超时、上游 5xx 或受控 CLI 进程异常退出 | `executor_mode`, `role_profile`, `model_id`, `reason`（`TIMEOUT` \| `UNREACHABLE` \| `UPSTREAM_5XX` \| `CLI_EXIT_ERROR`）, `auto_retries_attempted`, `counts_against_fix_limit: false` |
| `429` | `AI_PROVIDER_RATE_LIMITED` | `true` | **否** | 模型网关返回 429 速率/并发限流且超过自动退避次数 | `executor_mode`, `role_profile`, `model_id`, `retry_after_seconds`, `auto_retries_attempted`, `counts_against_fix_limit: false` |
| `422` | `AI_OUTPUT_SCHEMA_INVALID` | `true` | **否** | AI 输出不满足 `PlanOutput` / `CodeChangeOutput` / `ReviewOutput` JSON Schema 或程序安全硬核验（如补丁路径越界、漏覆盖 AC 或漏审提交） | `executor_mode`, `role_profile`, `model_id`, `validation_errors[]`（最多 5 条脱敏字段错误）, `counts_against_fix_limit: false` |
| `422` | `AI_BUDGET_HARD_LIMIT_EXCEEDED` | `false` | **否** | 累计花费或单次预估超出项目硬预算上限（`hard_limit`），触发不可绕过熔断（[V2-097](../decisions/architecture-decisions.md#v2-097)） | `revision_id`, `spent_usd`, `projected_next_usd`, `hard_limit_usd`, `counts_against_fix_limit: false` |
| `409` | `AI_FENCE_REJECTED` | `false` | **否** | 事务外 AI 调用返回后复核 `guard(token)` 失败（期间发生本人接手、取消、暂停、撤权或紧急停用），已丢弃未落盘补丁 | `run_id`, `role_profile`, `expected_fence_token`, `current_fence_token`, `reason`（`HANDOVER` \| `CANCELLED` \| `PAUSED` \| `EMERGENCY_HALT` \| `PERMISSION_REVOKED`）, `business_code_writes: 0`, `counts_against_fix_limit: false` |
| `428` | `SOFT_BUDGET_APPROVAL_REQUIRED` *(既有扩展)* | `false` | **否** | 准入预估（既有）或运行期实时花费超出软预算（`soft_limit + valid_override`），暂停后续 AI 调用等待单次额度放行 | 保留既有 `missing_items`, `revision_id`, `current_state_version`, `estimated_cost`, `soft_limit`, `hard_limit`；可选新增 `trigger_stage`（`"ADMISSION"` \| `"RUNTIME"`）, `spent_usd`, `projected_next_usd`, `counts_against_fix_limit: false` |

---

## 5. 向后兼容性与 OpenAPI 导出核验清单

后端完成实现并重新导出 `contracts/openapi.json` 后，门禁脚本须自动校验以下 5 条硬约束：

1. **零路径删除与零必填收紧**：`79171c8` 基线 `contracts/openapi.json` 中既有的全部 **56 条路径**与请求/响应必填字段集合保持 100% 不变（仅允许追加可选属性与新增错误码枚举值）；
2. **错误码枚举同步**：`contracts/openapi.json` 的 `x-error-codes` 与 `Error.properties.code.enum` 自动包含上述 5 个新错误码，前端 `frontend/src/api/errorCatalog.ts` 与之逐项对齐；
3. **SSE 扩展声明同步**：`src/orchestrail_v2/api/contract.py` 自动将 `AIExecutionNotification` 注册进 `/v2/tasks/{task_id}/events` 的 `x-sse-events["ai_execution_updated"]`；
4. **`deterministic` 离线兼容回归**：在未设置任何 `ORCHESTRAIL_AI_*` 环境变量时，全部既有 **135 项后端测试 + 92 项前端测试** 无需修改断言即可全绿通过；
5. **契约脱敏断言**：所有新增接口与探针的自动化测试均注入特征假密钥（如 `sk-test-secret-99887766`、`glpat-test-secret-112233`），断言响应 JSON、SSE 帧、`control_audit` 与 `task_timeline_events` 中均 **0 次出现**明文密钥。

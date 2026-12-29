# Orchestrail V2 全栈 Node 与 Ego Lite API 与错误码契约

**版本**　v1.0（增量向后兼容契约 · 待 F1–F4 拍板 · 衔接 `contracts/openapi.json` v2.3 / 基线 `17c7993`） · 更新于 2026-12-29  
**关联文档**　[V2-1/V2-2 API 契约](api-contract-v2-1-to-v2-2.md) · [V2-3 API 契约](api-contract-v2-3-pilot.md) · [真实 AI API 契约](api-contract-real-ai-executor.md) · [核心架构 RFC](rfc-core-design.md) · [产品决策](../decisions/architecture-decisions.md) · [全栈 Node 与 Ego Lite 实施计划](../plans/v2-fullstack-node-egolite-plan.md) · [全栈 Node 与 Ego Lite 交互流程](../design/v2-fullstack-node-egolite-ux-flows.md) · [全栈 Node 与 Ego Lite 增量界面规范](../design/v2-fullstack-node-egolite-ui-spec.md)

> **单一来源与向后兼容声明（SSOT）**：本文在基线 `17c7993` 已冻结的 `contracts/openapi.json`（`info.version = "2.3"`，含 **56 条路径、149 个 Schema、6 类 SSE 帧、42 个语义错误码**）基础上，增量定义全栈 Node 运行时、多步可执行测试用例、Ego Lite 浏览器自动化测试、独立预览源短效交换鉴权及 8 项管理中心探针所需的**可选字段、1 个短效交换端点、1 类无正文 SSE 帧与 7 个新增语义错误码**。
> - **100% 向后兼容约束**：既有 56 条路径、请求/响应必填字段、`data_only_static` + `deterministic` 默认行为与既有 42 个错误码语义**零破坏性改动**；所有新增响应字段均为可选或具安全默认值。
> - **安全红线**：任何 HTTP 响应、错误 `details`、SSE 帧与 OpenAPI 示例**严禁包含** API Key、GitLab Token、控制面 Session Cookie、原始构建/浏览器 stderr 全文、未脱敏 DOM/页面正文、宿主机敏感目录绝对路径或 `evidence-quarantine` 原件地址。

---

## 1. 新增公共 Schema 定义（统一复用，零命名漂移）

### 1.1 运行时画像与浏览器引擎枚举

```json
{
  "RuntimeProfile": ["data_only_static", "fullstack_node"],
  "BrowserRunnerMode": ["deterministic_stub", "playwright_ci", "ego_lite"],
  "PreviewIsolationMode": ["SAME_ORIGIN_SANDBOX_CSP", "DEDICATED_PREVIEW_ORIGIN"]
}
```

### 1.2 `ExecutableTestStep`（可选人机双视图可执行步骤）

```json
{
  "step_index": 1,
  "action": "NAVIGATE",
  "target": "/orders?page=2",
  "value": null,
  "expected": null,
  "timeout_ms": 10000,
  "capture_screenshot": true
}
```

| 字段 | 类型 | 必填 | 约束说明 |
| --- | --- | :---: | --- |
| `step_index` | `integer (≥ 1)` | 是 | 用例内单调递增序号（单条用例默认 `≤ 25` 步） |
| `action` | `string` | 是 | 白名单枚举：`NAVIGATE` \| `CLICK` \| `FILL` \| `SELECT` \| `WAIT_FOR` \| `ASSERT_TEXT` \| `ASSERT_API` \| `SCREENSHOT` |
| `target` | `string (≤ 256)` | 是 | 相对路径（`NAVIGATE`/`ASSERT_API`，禁止绝对外网域名）或符合 `ego-browser` 受限语法的选择器（`css=` / `role:` / `text=` / `href:` / `xpath=`，禁止 `locator()`/`getByRole()` 等非支持语法） |
| `value` | `string (≤ 512) \| null` | 否 | `FILL`/`SELECT` 输入值或 `ASSERT_API` 脱敏请求体摘要（强制脱敏，禁止凭据） |
| `expected` | `string (≤ 512) \| null` | 否 | `ASSERT_TEXT`/`ASSERT_API` 预期匹配文本或状态码 |
| `timeout_ms` | `integer (500..30000)` | 否 | 单步等待超时毫秒数（默认 `10000`） |
| `capture_screenshot` | `boolean` | 否 | 本步完成后是否采集关键步骤脱敏截图（默认 `false`） |

### 1.3 `FullstackBuildSummary`（构建与启服脱敏摘要）

```json
{
  "runtime_profile": "fullstack_node",
  "node_version": "v20.18.0",
  "build_digest": "sha256:9c8a1f3e7b2d...",
  "seed_data_digest": "sha256:41f0e2a8c5d9...",
  "services": [
    {
      "service_key": "order-api",
      "repo_key": "order-api",
      "build_status": "PASS",
      "boot_status": "READY",
      "health_path": "/health",
      "duration_ms": 4180,
      "sanitized_error_summary": null
    },
    {
      "service_key": "shop-web",
      "repo_key": "shop-web",
      "build_status": "PASS",
      "boot_status": "READY",
      "health_path": "/",
      "duration_ms": 5320,
      "sanitized_error_summary": null
    }
  ]
}
```

- `build_status` 枚举：`PENDING` \| `RUNNING` \| `PASS` \| `FAILED` \| `SKIPPED`；
- `boot_status` 枚举：`PENDING` \| `STARTING` \| `READY` \| `FAILED` \| `STOPPED`；
- `sanitized_error_summary`：单行脱敏文本（`≤ 240` 字符），严禁返回原始多行堆栈、环境变量或绝对宿主机路径。

### 1.4 `BrowserRunMetadata` 与 `BrowserStepResult`

```json
{
  "browser_run": {
    "runner_mode": "ego_lite",
    "runner_version": "2.3.1",
    "task_space_name": "orchestrail-run1024-r1",
    "profile_isolation": "DEDICATED_PROFILE",
    "user_takeover_detected": false,
    "finished_cleanly": true,
    "step_count": 8
  },
  "step_results": [
    {
      "step_index": 1,
      "action": "NAVIGATE",
      "status": "PASS",
      "expected": "/orders?page=2",
      "actual": "/orders?page=2",
      "screenshot_artifact_id": "art-clean-901",
      "quarantined": false,
      "duration_ms": 620
    }
  ]
}
```

- `profile_isolation` 枚举：`DEDICATED_PROFILE` \| `ISOLATED_TASKSPACE` \| `HEADLESS_CI` \| `STUB`；
- `step_results[].status` 枚举：`PASS` \| `FAIL` \| `INTERRUPTED` \| `SKIPPED`；
- 当 `quarantined == true` 时，`screenshot_artifact_id` 必须为 `null`（严禁在普通报告中暴露隔离原件 ID 或路径）。

### 1.5 `PreviewOriginInfo`（独立预览源元数据）

```json
{
  "isolation_mode": "DEDICATED_PREVIEW_ORIGIN",
  "preview_origin": "https://preview-1024.local:29443",
  "preview_path": "/",
  "auth_exchange_required": true,
  "services_ready": true
}
```

---

## 2. 接口向后兼容扩展与新增短效交换端点

### 2.1 项目就绪度扩展：`GET /v2/projects/{project_id}/readiness`

衔接 `src/orchestrail_v2/api/schemas.py` (`Readiness`)，在保留全部既有字段基础上新增可选字段：
- `runtime_profile?: RuntimeProfile`（项目默认运行时画像，旧项目默认 `"data_only_static"`）；
- `supported_runtime_profiles?: RuntimeProfile[]`；
- `repositories[].repo_role?: "BACKEND_NODE" | "FRONTEND_NODE" | "STATIC_DEMO" | "INTEGRATION_ONLY"`。

### 2.2 用例编辑与开测前补步骤扩展

衔接 `src/orchestrail_v2/api/inputs.py`（`Case`、`Edit`、`Supplement`、`CreateTask`）：
- `Case` 新增可选字段 `executable_steps?: list[ExecutableTestStep] | null = None`；
  - `PUT /v2/tasks/{task_id}/plans/{plan_id}/testcases` 与 `POST /v2/tasks/{task_id}/plans/{plan_id}/steps-supplement` 继续 100% 接收纯文本 `steps: list[str]`；当携带 `executable_steps` 时服务端执行白名单动作与选择器语法核验，不合法返回 `422 EXECUTABLE_STEPS_INVALID`；
- `CreateTask`（`POST /v2/tasks`）新增可选字段 `runtime_profile?: RuntimeProfile | null = None`（缺省继承项目默认值；请求未启用的画像返回 `422 ADMISSION_BLOCKED`）。

### 2.3 执行状态扩展：`GET /v2/tasks/{task_id}/execution`

衔接 `src/orchestrail_v2/api/wave2_types.py` (`ExecutionView`) 与 `execution_reads.py`，增量新增可选顶层字段：
- `runtime_profile?: RuntimeProfile`
- `browser_runner_mode?: BrowserRunnerMode`
- `fullstack_build?: FullstackBuildSummary | null`
- `active_test_progress?: { current_phase: "BUILD" | "BOOT" | "EGO_LITE_RUN" | "SANITIZE", current_ac_id: string | null, completed_steps: int, total_steps: int, runner_mode: BrowserRunnerMode } | null`
- `last_runtime_error?: { code: string, message: string, retryable: boolean, counts_against_fix_limit: boolean, service_key?: string | null, step_index?: int | null, occurred_at: string } | null`

> **可恢复阶段与 `available_actions` 契约**：
> - 当发生 `EGO_LITE_USER_TAKEOVER` 或 `EGO_LITE_UNAVAILABLE` / `SERVICE_BOOT_FAILED` 时，执行阶段进入 `ENV_INTERRUPTED`（或专用细分 `last_runtime_error.code`），`available_actions` 包含 `"RETRY"`、`"HANDOVER_REQUEST"`（有写权时）与 `"CANCEL"`；
> - `EGO_LITE_USER_TAKEOVER` 下系统**严禁自动重试**，仅在本人显式调用 `POST /v2/tasks/{task_id}/operations`（`action = "RETRY"`）后以 `takeOverTaskSpace` 续测。

### 2.4 多轮测试报告扩展：`GET /v2/tasks/{task_id}/test-reports`

衔接 `wave2_types.py`（`Reports`、`Round`、`ACResult`、`PreviewLease`）：
- `Round` 新增可选字段：`runtime_profile?: RuntimeProfile`、`fullstack_build?: FullstackBuildSummary | null`、`browser_run?: BrowserRunMetadata | null`；
- `ACResult` 新增可选字段：`step_results?: BrowserStepResult[]`（默认省略或 `[]`）；
- `PreviewLease` 新增可选字段：`preview_origin_info?: PreviewOriginInfo | null`。

### 2.5 三合一验收工作区扩展与独立预览源短效交换端点

1. **`GET /v2/tasks/{task_id}/acceptance-workspace`** 与 **`POST /v2/tasks/{task_id}/acceptance-service/restart`**（衔接 `pilot_types.py` `Preview`）：
   - `Preview` 新增可选字段：
     - `runtime_profile?: RuntimeProfile`
     - `preview_origin_info?: PreviewOriginInfo | null`
     - `build_digest?: string | null`
     - `seed_data_digest?: string | null`
     - `services?: Array<{ service_key: string, health_status: "READY" | "STOPPED" | "UNHEALTHY" }>`
   - 重启接口继续严格执行 D4 / [V2-089](../decisions/architecture-decisions.md#v2-089)：若原构建产物、运行时镜像或种子数据快照不可还原（含 `shared_external_db` 场景），返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE`。
2. **新增端点：`POST /v2/preview-leases/{lease_id}/exchange-token`**（当 F2 采纳独立预览源隔离方案时启用）：
   - **认证与鉴权**：必须为已登录的任务创建人本人（`OWNER_ONLY_FORBIDDEN` 拒他人，`PERMISSION_REVOKED` 拒撤权，`ACCEPTANCE_ACCESS_MISSING` 拒缺 `preview` 权），校验租约处于 `READY` 且未过期；
   - **响应（`200 OK`，强制 `Cache-Control: no-store`）**：

```json
{
  "lease_id": "lease-9a8b7c6d...",
  "isolation_mode": "DEDICATED_PREVIEW_ORIGIN",
  "exchange_url": "https://preview-1024.local:29443/_preview_auth/exchange?code=otpx_...",
  "expires_in_seconds": 60
}
```

   - **安全约束**：`code` 为高熵一次性短码（60 秒过期、单次核销即作废、绑定 `lease_id` + `owner_user_id` + `tested_commits_hash`），**绝不承载控制面 Session Token**；独立预览源网关核销后仅下发独立源 `HttpOnly; Secure; SameSite=Strict` 预览 Cookie，且撤权后立即拒绝后续请求并返回 `403`。

### 2.6 管理中心基础设施探针扩展：`GET /v2/admin/infra-readiness` 与 `GET /v2/health`

1. **`GET /v2/admin/infra-readiness`**（衔接 `infra/preflight.py` `InfraComponents`）：
   - 权限边界不变（仅治理角色可读，普通研发 `403 ROLE_FORBIDDEN`）；
   - `components` 在既有 6 项（`gitlab`、`docker`、`minio`、`temporal`、`oidc`、`ai_executor`）外新增 2 项可选标准 `InfraCheck`：
     - `node_runtime?: InfraCheck | null`（`mode`: `"DOCKER_NODE" | "SANDBOX_NODE" | "DATA_ONLY"`）；
     - `ego_lite?: InfraCheck | null`（`mode`: `"EGO_LITE_CLI" | "EGO_LITE_MCP" | "PLAYWRIGHT_CI" | "STUB"`）。
   - **向后兼容聚合规则**：默认离线模式下 `node_runtime`（`DATA_ONLY`）与 `ego_lite`（`STUB`）返回 `READY` 或不拉低既有 `overall_status`；**严禁在 `summary` 中输出宿主机用户名目录、私有 npm Token 或浏览器 Profile 路径**。
2. **`GET /v2/health`**（衔接 `schemas.py` `Health`）：
   - 新增可选字段：`runtime_profiles_enabled?: RuntimeProfile[]`（默认 `["data_only_static"]`）、`browser_runner_mode?: BrowserRunnerMode`（默认 `"deterministic_stub"`）。

---

## 3. 无正文增量 SSE 事件帧（`GET /v2/tasks/{task_id}/events`）

衔接 `src/orchestrail_v2/api/events.py` 与 `schemas.py` (`SSE_DATA`)，保持既有 6 类 SSE 帧不变，新增第 7 类**无正文状态通知帧** `test_runtime_updated`：

```text
id: rt-1024-3-12
event: test_runtime_updated
data: {"task_id":"TASK-1024","run_id":"RUN-1024-3","phase":"TEST","runtime_phase":"EGO_LITE_RUN","runner_mode":"ego_lite","ac_id":"A2","status":"RUNNING","state_version":14}
```

**强约束（与 `ai-*` / `del-*` / `lease-*` 完全一致）**：
1. **零敏感正文**：仅含白名单状态元字段（`task_id`, `run_id`, `phase`, `runtime_phase`, `runner_mode`, `ac_id`, `status`, `state_version`），**严禁携带**构建 stdout/stderr、页面文本、API 响应、截图路径或错误堆栈；前端收到后按需调用鉴权只读接口刷新脱敏状态；
2. **游标兼容**：事件 ID 前缀 `rt-<row_id>`，**不推进数字 `Last-Event-ID`（`task_sequence`）游标**；
3. **撤权最高优先级**：撤权立即发送 `permission_invalidated` 并关流，停止推送后续 `test_runtime_updated`。

---

## 4. 新增语义错误码与恢复语义（增量扩展 `src/orchestrail_v2/api/errors.py`）

沿用统一错误信封 `{"error": {"code", "message", "retryable", "operation_id", "details"}}`；与既有 42 个错误码无冲突，增量新增 7 个语义错误码：

| HTTP | `error.code` | `retryable` | 扣减 3 轮修复次数 | 触发场景 | 关键白名单 `details` 字段（严禁含凭据/原始堆栈） |
| ---: | --- | :---: | :---: | --- | --- |
| `422` | `NODE_BUILD_FAILED` | `false` | **进入 `FIX` 首次改码才扣** | 全栈 Node 依赖校验、TS 编译、前端构建或受控单测未通过（归类 `FUNCTIONAL_FAILURE`） | `repo_key`, `service_key`, `stage`（`INSTALL` \| `BUILD` \| `UNIT_TEST`）, `sanitized_summary`, `counts_against_fix_limit: false`（注：仅记录构建失败本身不扣次，后续 `FIX` 首次写盘扣 1 次） |
| `503` | `SERVICE_BOOT_FAILED` | `true` | **否（0 次）** | 全栈前后端服务启动崩溃、端口绑定异常或健康探活超时（归类 `ENV_INTERRUPTED`） | `service_key`, `health_path`, `timeout_seconds`, `env_retry_count`, `counts_against_fix_limit: false` |
| `503` | `EGO_LITE_UNAVAILABLE` | `true` | **否（0 次）** | 任务要求 `ego_lite` 模式，但 `ego-browser nodejs` 启动失败、断连或受沙箱阻断（严禁静默切 Playwright） | `runner_mode: "ego_lite"`, `reason`（`CLI_NOT_FOUND` \| `CONNECT_FAILED` \| `SANDBOX_BLOCKED` \| `TIMEOUT`）, `mcp_fallback_hint: true`, `counts_against_fix_limit: false` |
| `409` | `EGO_LITE_USER_TAKEOVER` | `true` | **否（0 次）** | Ego Lite 任务空间转入 `user_control`（用户手动接管），自动化立即停手不自动重试 | `task_space_name`, `interrupted_ac_id`, `interrupted_step_index`, `auto_retry_suppressed: true`, `counts_against_fix_limit: false` |
| `422` | `PATCH_PATH_FORBIDDEN` | `true` | **否（0 次）** | 多文件 AI 补丁命中非白名单路径、包含 `..`/符号链接/禁用钩子或超出文件数/字节数配额，已整单回滚零写盘 | `repo_key`, `rejected_paths[]`（脱敏相对路径，最多 5 条）, `reason`（`OUT_OF_ALLOWLIST` \| `SYMLINK_FORBIDDEN` \| `QUOTA_EXCEEDED`）, `business_code_writes: 0`, `counts_against_fix_limit: false` |
| `422` | `EXECUTABLE_STEPS_INVALID` | `false` | **否（0 次）** | `executable_steps[]` 包含未允许动作、外网绝对 URL 或超出 `ego-browser` 支持子集的非法选择器语法 | `testcase_id`, `invalid_step_indices[]`, `validation_errors[]`（最多 5 条） |
| `403` | `PREVIEW_ORIGIN_TOKEN_INVALID` | `false` | **否（0 次）** | 独立预览源一次性交换码过期、已核销、绑定租约不匹配或对应用户已撤权 | `lease_id`, `reason`（`EXPIRED` \| `REPLAYED` \| `OWNER_MISMATCH` \| `PERMISSION_REVOKED`） |

---

## 5. 向后兼容性与 OpenAPI 导出核验清单

Wave F-2 后端完成实现并重新导出 `contracts/openapi.json` 后，门禁脚本必须自动校验以下 5 条硬约束：

1. **既有契约零破坏**：基线 `17c7993` 的全部 **56 条既有路径**、既有请求/响应必填字段、既有 **6 类 SSE 帧**与既有 **42 个语义错误码** 100% 保留；
2. **增量元数据同步**：`contracts/openapi.json` 自动同步新增 1 条路径（`POST /v2/preview-leases/{lease_id}/exchange-token`，当 F2 采纳推荐方案时）、第 7 类 SSE 帧 `test_runtime_updated`（注册至 `x-sse-events`）、7 个新增错误码（同步至 `x-error-codes` 与前端 `frontend/src/api/errorCatalog.ts`）以及 `x-fullstack-egolite` 联调说明；
3. **默认离线模式零回归**：未开启全栈 Node 与 Ego Lite 开关时，默认 `data_only_static` + `deterministic_stub` + `deterministic` 模式下既有 **321 后端 + 112 前端测试 0 跳过全绿**；
4. **独立预览源安全断言**：契约测试证明受测预览请求无法读取控制面会话 Cookie，交换码单次核销后重放必返 `403 PREVIEW_ORIGIN_TOKEN_INVALID`，撤权后独立预览源立即拒绝；
5. **全链路脱敏断言**：向构建输出、受测页面响应、Ego Lite 步骤摘要与 `infra-readiness` 探针注入特征假密钥与敏感手机号/订单号，断言响应 JSON、SSE 帧、`control_audit`、`task_timeline_events` 均 **0 次泄露**，敏感测试产物 100% 入 `evidence-quarantine`。

# Orchestrail V2 全栈基础设施接线、独立执行节点解耦与 Ego Lite 浏览器自测 API 与错误码契约

**版本**　v2.0（增量向后兼容契约 · 待 F1–F4 拍板 · 衔接 `contracts/openapi.json` v2.3 / 基线 `17c7993`） · 更新于 2026-12-29  
**关联文档**　[V2-1/V2-2 API 契约](api-contract-v2-1-to-v2-2.md) · [V2-3 API 契约](api-contract-v2-3-pilot.md) · [真实 AI API 契约](api-contract-real-ai-executor.md) · [核心架构 RFC](rfc-core-design.md) · [产品决策](../decisions/architecture-decisions.md) · [实施计划](../plans/v2-fullstack-node-egolite-plan.md) · [交互流程规范](../design/v2-fullstack-node-egolite-ux-flows.md) · [增量界面规范](../design/v2-fullstack-node-egolite-ui-spec.md)

> **单一来源与向后兼容声明（SSOT）**：本文在基线 `17c7993` 已冻结的 `contracts/openapi.json`（`info.version = "2.3"`，含 **56 条路径、149 个 Schema、6 类 SSE 帧、42 个语义错误码**）基础上，增量定义 **Track A（28443 全栈 `7/7` 接线与 `7+1` 探针）**、**Track B（控制面与独立执行节点解耦 + Temporal 调度协议）** 与 **Track C（Ego Lite 浏览器自测驱动与接管恢复）** 所需的**节点控制端点、可选扩展字段、1 类无正文 SSE 帧与 7 个新增语义错误码**。
> - **100% 向后兼容约束**：既有 56 条路径、请求/响应必填字段、默认离线模式（`LOCAL_TICK` + `deterministic` + `playwright_chromium`/`deterministic_stub`）与既有 42 个错误码语义**零破坏性改动**；所有新增响应字段均为可选或具安全默认值。
> - **安全红线**：任何 HTTP 响应、错误 `details`、SSE 帧与 OpenAPI 示例**严禁包含** GitLab Token、RustFS/S3 Secret Key、OIDC Client Secret、AI API Key、主人日常浏览器 Cookie、宿主机私密目录绝对路径、浏览器原始日志或 `evidence-quarantine` 原件地址。

---

## 1. 新增公共 Schema 定义（统一复用，零命名漂移）

### 1.1 核心枚举

```json
{
  "ExecutionNodeStatus": ["ONLINE", "DRAINING", "OFFLINE"],
  "NodeDeploymentMode": ["LOCAL_ISOLATED", "REMOTE_NODE"],
  "DispatchMode": ["LOCAL_TICK", "TEMPORAL"],
  "BrowserRunnerMode": ["playwright_chromium", "ego_lite", "deterministic_stub"],
  "BrowserProfilePolicy": ["ISOLATED_EPHEMERAL", "NAMED_TEST_PROFILE"]
}
```

### 1.2 `ExecutionNodeSummary`（执行节点注册、心跳与运维只读投影）

```json
{
  "node_id": "mn01-node-01",
  "status": "ONLINE",
  "deployment_mode": "LOCAL_ISOLATED",
  "temporal_task_queue": "orchestrail-node-mn01-node-01",
  "capabilities": ["order-api", "shop-web", "docker", "snapshot", "cli_agent:engineer", "browser:playwright_chromium", "browser:ego_lite"],
  "browser_runners": ["playwright_chromium", "ego_lite"],
  "max_concurrency": 4,
  "active_runs": 1,
  "docker_ready": true,
  "last_heartbeat_at": "2026-12-29T09:30:00Z"
}
```

- **脱敏要求**：`ExecutionNodeSummary` 面向治理角色返回，**严禁暴露**节点内网反代密钥、宿主机私钥路径、SSH 地址或进程环境变量。

### 1.3 `TemporalDispatchRef`（Temporal 调度与 PG Outbox 对账投影）

```json
{
  "dispatch_mode": "TEMPORAL",
  "namespace": "default",
  "task_queue": "orchestrail-node-mn01-node-01",
  "workflow_id": "run-44c01e5cfa91435f8825ea5e3a1f9abb",
  "workflow_run_id": "9f8e7d6c-5b4a-4321-9876-abcdef012345",
  "outbox_status": "ACKED",
  "last_dispatched_at": "2026-12-29T09:29:41Z"
}
```

- `outbox_status` 枚举：`PENDING` \| `DISPATCHING` \| `ACKED` \| `RECONCILING` \| `FAILED`。

### 1.4 `BrowserRunEvidence` 与 `BrowserExecutionError`

```json
{
  "browser_run": {
    "runner_mode": "ego_lite",
    "runner_version": "2.3.1",
    "profile_policy": "ISOLATED_EPHEMERAL",
    "task_space_name": "orchestrail-run1024-r1",
    "user_takeover_detected": false,
    "finished_cleanly": true,
    "sanitized_screenshot_count": 2,
    "quarantined_count": 0
  },
  "last_browser_error": {
    "code": "EGO_LITE_USER_TAKEOVER",
    "message": "检测到任务空间已转由本人接管，自动化测试已暂停",
    "runner_mode": "ego_lite",
    "retryable": true,
    "auto_retry_suppressed": true,
    "counts_against_fix_limit": false,
    "interrupted_ac_id": "A1",
    "occurred_at": "2026-12-29T09:31:12Z"
  }
}
```

- `last_browser_error.counts_against_fix_limit` 恒为 `false`（浏览器/环境/接管异常绝不扣减 3 轮自动修复额度）。

---

## 2. 执行节点内部/运维契约与既有接口向后兼容扩展

### 2.1 新增执行节点注册、心跳与运维端点（Track B）

| 方法与路径 | 鉴权与角色边界 | 请求 / 响应契约 | 说明 |
| --- | --- | --- | --- |
| `POST /v2/internal/nodes/register` | 独立执行节点专用 mTLS / 预置节点签名凭据（**严禁用户会话或前端调用**） | 请求：`{ node_id, deployment_mode, temporal_task_queue, capabilities[], browser_runners[], max_concurrency, docker_ready, preview_proxy_endpoint? }`；响应 `200`：`{ node_id, status, heartbeat_interval_seconds, lease_ttl_seconds }` | 节点启动注册或重启重连；`preview_proxy_endpoint` 仅限内网回环/私有段受控地址，绝不透出前端 |
| `POST /v2/internal/nodes/{node_id}/heartbeat` | 同上（节点专用凭据） | 请求：`{ active_runs, docker_ready, browser_runners[], active_lease_ids[] }`；响应 `200`：`{ node_id, desired_status: "ONLINE" | "DRAINING", expired_lease_ids[] }` | 续租节点心跳（90s 超时判离线），下发优雅下线指令与已到期需回收容器的 `expired_lease_ids` |
| `GET /v2/admin/execution-nodes` | 仅治理角色（`PLATFORM_ADMIN` / `OPS` / `AUDITOR` / `PROJECT_MANAGER`，普通研发 `403 ROLE_FORBIDDEN`） | 响应 `200`：`{ items: ExecutionNodeSummary[], summary: { online, draining, offline, total_slots, used_slots } }` | 管理中心执行节点集群只读台账 |
| `POST /v2/admin/execution-nodes/{node_id}/drain` | 仅 `PLATFORM_ADMIN` / `OPS`（带 `Idempotency-Key` + `reason`，写入 `control_audit`） | 请求：`{ action: "DRAIN" | "RESUME", reason }`；响应 `200`：`{ node_id, status: "DRAINING" | "ONLINE", active_runs, operation_id }` | 发起优雅下线（拒新 Run、等在途 Run 完成）或取消下线恢复接单，**不授予任何任务代办权** |

### 2.2 控制面健康与项目就绪度扩展

1. **`GET /v2/health`**（衔接 `src/orchestrail_v2/api/schemas.py` `Health`）：
   - 新增可选只读发现字段：
     - `dispatch_mode?: DispatchMode`（默认 `"LOCAL_TICK"`，接入 Temporal 独立节点后为 `"TEMPORAL"`）；
     - `default_browser_runner?: BrowserRunnerMode`（默认 `"playwright_chromium"` 或离线 `"deterministic_stub"`）；
     - `available_browser_runners?: BrowserRunnerMode[]`；
     - `default_delivery_mode?: "SIMULATION" | "REAL"`（依 F1 拍板，推荐 `"SIMULATION"`）。
2. **`GET /v2/projects/{project_id}/readiness`**（衔接 `schemas.py` `Readiness`）：
   - 新增可选字段：
     - `real_delivery_allowed?: boolean`（项目级真实交付开关，对应 F1）；
     - `default_delivery_mode?: "SIMULATION" | "REAL"`；
     - `default_browser_runner?: BrowserRunnerMode`；
     - `allowed_browser_runners?: BrowserRunnerMode[]`；
     - `execution_nodes?: ExecutionNodeSummary[]`（仅脱敏展示该项目绑定的可用节点状态与槽位）。

### 2.3 任务提单与需求修订扩展（浏览器驱动显式选择）

衔接 `src/orchestrail_v2/api/inputs.py`（`CreateTask`、`Revise`）与 `schemas.py`（`Revision`）：
- `POST /v2/tasks` 与 `POST /v2/tasks/{task_id}/revisions` 新增可选请求字段：
  - `browser_runner?: BrowserRunnerMode | null = None`（缺省继承项目默认 `playwright_chromium`；若请求未在项目白名单或节点能力中的驱动返回 `422 BROWSER_RUNNER_NOT_ALLOWED`）；
  - `browser_profile_policy?: BrowserProfilePolicy | null = None`（仅当 `browser_runner == "ego_lite"` 时生效，默认 `"ISOLATED_EPHEMERAL"`，依 F4 拍板校验）；
- `Revision` 响应同步回显可选字段 `browser_runner` 与 `browser_profile_policy`。

### 2.4 执行状态与多轮测试报告扩展

1. **`GET /v2/tasks/{task_id}/execution`**（衔接 `wave2_types.py` `ExecutionView`）：
   - 新增可选顶层字段：
     - `node_id?: string | null`（当前绑定执行节点 ID，向后兼容既有 `node_online: bool`）；
     - `node_status?: ExecutionNodeStatus | null`；
     - `temporal_dispatch?: TemporalDispatchRef | null`；
     - `browser_runner_mode?: BrowserRunnerMode | null`；
     - `browser_profile_policy?: BrowserProfilePolicy | null`；
     - `last_node_error?: { code: string, message: string, retryable: boolean, counts_against_fix_limit: false, occurred_at: string } | null`；
     - `last_browser_error?: BrowserExecutionError | null`。
2. **`GET /v2/tasks/{task_id}/test-reports`**（衔接 `wave2_types.py` `Round`）：
   - `Round` 新增可选字段：
     - `executed_node_id?: string | null`；
     - `browser_run?: BrowserRunEvidence | null`。
3. **`POST /v2/tasks/{task_id}/operations`**（衔接 `api/execution.py`）：
   - 既有 `action = "RETRY"` 增量支持在以下异常恢复场景下原地续跑（均不扣减 3 轮自动修复次数）：
     - `EGO_LITE_USER_TAKEOVER`（本人完成浏览器接管操作后显式交回，调用 `takeOverTaskSpace` 从中断用例续测）；
     - `EGO_LITE_UNAVAILABLE` / `EGO_LITE_PROFILE_LOCKED`（驱动/Profile 就绪后重新运行自测）；
     - `TEMPORAL_DISPATCH_FAILED`（对账并重新投递 Outbox 命令至 Temporal）；
     - `EXECUTION_NODE_OFFLINE`（原绑定节点心跳恢复 `ONLINE` 后原地恢复执行；若仍 `OFFLINE` 则返回 `503 EXECUTION_NODE_OFFLINE`，不静默漂移）。

### 2.5 管理中心 `7+1` 基础设施就绪探针扩展：`GET /v2/admin/infra-readiness`

衔接 `src/orchestrail_v2/infra/preflight.py`（`InfraComponents`）与 `api/auth.py`：
- 权限边界不变（仅 `AUDITOR` / `PLATFORM_ADMIN` / `OPS` / `PROJECT_MANAGER` 可读，普通研发 `403 ROLE_FORBIDDEN`）；
- `components` 在既有 6 项（`gitlab`、`docker`、`minio`、`temporal`、`oidc`、`ai_executor`）外新增 2 项可选标准 `InfraCheck`：
  - `execution_node?: InfraCheck | null`（`mode`: `"TEMPORAL_NODE" | "LOCAL_TICK"`，摘要仅含在线/下线节点数与槽位汇总）；
  - `browser_runner?: InfraCheck | null`（`mode`: `"PLAYWRIGHT_DEFAULT" | "EGO_LITE_ENABLED" | "STUB"`，轻量核验 Playwright 与 `ego-browser --version`，**零触碰用户窗口与 Cookie**）。

```json
{
  "overall_status": "READY",
  "mode": "PILOT",
  "checked_at": "2026-12-29T09:30:00Z",
  "summary": "只读核验通过",
  "components": {
    "gitlab": { "status": "READY", "mode": "GITLAB_V4", "checked_at": "2026-12-29T09:30:00Z", "summary": "只读核验通过" },
    "docker": { "status": "READY", "mode": "DOCKER", "checked_at": "2026-12-29T09:30:00Z", "summary": "只读核验通过" },
    "minio": { "status": "READY", "mode": "S3", "checked_at": "2026-12-29T09:30:00Z", "summary": "只读核验通过" },
    "temporal": { "status": "READY", "mode": "TEMPORAL", "checked_at": "2026-12-29T09:30:00Z", "summary": "只读核验通过" },
    "oidc": { "status": "READY", "mode": "OIDC", "checked_at": "2026-12-29T09:30:00Z", "summary": "只读核验通过" },
    "ai_executor": { "status": "READY", "mode": "CLI_AGENT", "checked_at": "2026-12-29T09:30:00Z", "summary": "只读核验通过" },
    "execution_node": { "status": "READY", "mode": "TEMPORAL_NODE", "checked_at": "2026-12-29T09:30:00Z", "summary": "在线 1 台 · 槽位 1/4" },
    "browser_runner": { "status": "READY", "mode": "EGO_LITE_ENABLED", "checked_at": "2026-12-29T09:30:00Z", "summary": "Playwright 就绪 · Ego Lite v2.3.1 核验通过" }
  }
}
```

> **CLI 与管理面口径对照**：CLI `python -m orchestrail_v2.infra.preflight --json` 继续包含 `postgres` 与上述 6 项核心基础设施，实现 **`7/7 READY`**（并可附带 `execution_node` / `browser_runner` 扩展段）；管理中心 HTTP 接口按既有设计不暴露 DB 连接信息，呈现 **`7+1`（共 8 行）脱敏矩阵**。

---

## 3. 无正文增量 SSE 事件帧（`GET /v2/tasks/{task_id}/events`）

衔接 `src/orchestrail_v2/api/events.py` 与 `schemas.py` (`SSE_DATA`)，保持既有 6 类 SSE 帧不变，新增第 7 类**无正文状态通知帧** `execution_node_updated`：

```text
id: node-1024-3-8
event: execution_node_updated
data: {"task_id":"TASK-1024","run_id":"RUN-1024-3","node_id":"mn01-node-01","node_status":"ONLINE","dispatch_mode":"TEMPORAL","browser_runner_mode":"ego_lite","phase":"TEST","state_version":15}
```

**强约束（与 `ai-*` / `del-*` / `lease-*` 完全一致）**：
1. **零敏感正文**：仅含结构化状态元字段，严禁携带日志、页面正文、截图路径、内网端点地址或凭据；前端收到后按需调用鉴权接口刷新执行快照；
2. **游标兼容**：事件 ID 前缀 `node-<row_id>`，**不推进数字 `Last-Event-ID`（`task_sequence`）游标**；
3. **撤权最高优先级**：撤权立即推送 `permission_invalidated` 并关流，停止推送后续 `execution_node_updated`。

---

## 4. 新增语义错误码与恢复语义（增量扩展 `src/orchestrail_v2/api/errors.py`）

沿用统一错误信封 `{"error": {"code", "message", "retryable", "operation_id", "details"}}`；在既有 42 个语义错误码基础上增量新增 7 个错误码，同步支持 `retryable` 显式标记：

| HTTP | `error.code` | `retryable` | 扣减 3 轮修复次数 | 触发场景 | 关键白名单 `details` 字段（严禁含凭据/原始日志） |
| ---: | --- | :---: | :---: | --- | --- |
| `503` | `EXECUTION_NODE_OFFLINE` | `true` | **否（0 次）** | 活动 Run 绑定的独立执行节点心跳超时离线（按 `V2-005` 严禁静默迁移至其他节点） | `node_id`, `run_id`, `last_heartbeat_at`, `safe_stop_available: true`, `counts_against_fix_limit: false` |
| `409` | `EXECUTION_NODE_DRAINING` | `true` | **否（0 次）** | 目标执行节点处于运维优雅下线态，拒绝接纳新 Run | `node_id`, `active_runs`, `reason`, `counts_against_fix_limit: false` |
| `503` | `TEMPORAL_DISPATCH_FAILED` | `true` | **否（0 次）** | 控制面 Outbox 命令投递至 Temporal 失败或超时（命令安全保留于 PG Outbox 待幂等对账补发） | `command_key`, `task_queue`, `outbox_status`, `counts_against_fix_limit: false` |
| `503` | `EGO_LITE_UNAVAILABLE` | `true` | **否（0 次）** | 任务显式选用 `ego_lite`，但 `ego-browser nodejs` 不可达、断连或被沙箱阻断（严禁静默切回 Playwright） | `runner_mode: "ego_lite"`, `reason`（`CLI_NOT_FOUND` \| `CONNECT_FAILED` \| `SANDBOX_BLOCKED` \| `TIMEOUT`）, `mcp_fallback_hint: true`, `counts_against_fix_limit: false` |
| `409` | `EGO_LITE_USER_TAKEOVER` | `true` | **否（0 次）** | Ego Lite 任务空间进入 `user_control`（用户主动接管或受测系统需本人手工登录），自动化立即停手且不自动重试 | `task_space_name`, `profile_policy`, `interrupted_ac_id`, `auto_retry_suppressed: true`, `counts_against_fix_limit: false` |
| `409` | `EGO_LITE_PROFILE_LOCKED` | `true` | **否（0 次）** | 指定的 Ego Lite 独立测试 Profile 已被并发任务或残留进程加锁占用 | `profile_policy`, `locked_by_hint`, `counts_against_fix_limit: false` |
| `422` | `BROWSER_RUNNER_NOT_ALLOWED` | `false` | **否（0 次）** | 提单或修订请求的 `browser_runner` / `browser_profile_policy` 未在项目允许列表或在线节点能力集中 | `requested_runner`, `allowed_runners[]`, `missing_items[]` |

---

## 5. 向后兼容性与 OpenAPI 导出核验清单

Wave N-2 / N-3 完成实现并重新导出 `contracts/openapi.json` 后，门禁脚本必须自动核验以下 5 条硬约束：

1. **既有契约零破坏**：基线 `17c7993` 的全部 **56 条既有路径**、请求/响应必填字段、既有 **6 类 SSE 帧**与既有 **42 个语义错误码** 100% 保留不变；
2. **增量契约自动同步**：`contracts/openapi.json` 同步包含新增节点运维端点（`/v2/admin/execution-nodes`、`/v2/admin/execution-nodes/{node_id}/drain`；`/v2/internal/nodes/*` 可独立挂内部运维网关或标注独立节点鉴权）、第 7 类 SSE 帧 `execution_node_updated`、7 个新错误码（同步 `x-error-codes` 与前端 `errorCatalog.ts`）及 `x-execution-node-egolite` 联调元数据；
3. **默认离线模式零回归**：未开启 Temporal 与 Ego Lite 时，默认 `LOCAL_TICK` + `deterministic` + 离线测试桩模式下既有 **321 后端 + 112 前端测试 0 跳过全绿**；
4. **越权与防降级硬断言**：自动化测试证明普通研发调用 `/v2/admin/execution-nodes*` 返回 `403 ROLE_FORBIDDEN`、调用 `/v2/internal/nodes/*` 被拒；显式选用 `ego_lite` 注入 CLI 失败必返 `503 EGO_LITE_UNAVAILABLE` 且绝不调用 Playwright；`EGO_LITE_USER_TAKEOVER` 触发 0 次自动重试且 `fix_rounds_used` 增量严格为 `0`；
5. **脱敏与零泄露断言**：向节点注册、Temporal 异常、Ego Lite 截图与 `infra-readiness` 探针注入特征假凭据（如 `glpat-test-*`、`sk-test-*`、测试手机号/订单号），断言响应 JSON、SSE 帧、`control_audit` 与时间线均 **0 次泄露**，敏感测试产物 100% 入 `evidence-quarantine`。

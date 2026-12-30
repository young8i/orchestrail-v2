# Orchestrail V2 通用单仓/多仓真实业务项目 API 与错误码契约

**版本**　v1.0（100% 向后兼容增量契约 · 待 R1–R4 拍板 · 衔接 `contracts/openapi.json` v2.3 / 基线 `8f80041`） · 更新于 2026-12-30  
**关联文档**　[V2-1/V2-2 API 契约](api-contract-v2-1-to-v2-2.md) · [V2-3 API 契约](api-contract-v2-3-pilot.md) · [真实 AI API 契约](api-contract-real-ai-executor.md) · [全栈/执行节点/Ego Lite API 契约](api-contract-v2-fullstack-egolite.md) · [产品决策](../decisions/architecture-decisions.md) · [实施计划](../plans/v2-generic-business-repo-plan.md) · [交互流程规范](../design/v2-generic-business-repo-ux-flows.md) · [增量界面规范](../design/v2-generic-business-repo-ui-spec.md)

> **单一来源与 100% 向后兼容声明（SSOT）**：
> - 本契约在 `main`（`8f80041`）已冻结的 `contracts/openapi.json`（`info.version = "2.3"`，含 **61 条路径、169 个 Schema、7 类无正文 SSE 帧、49 个语义错误码**）基础上，增量定义通用 `1..N` 真实业务项目（首批单仓靶标 `http://10.67.76.72:8888/crb/hospital_case_management`，无缝兼容 `2..N` 多仓项目）所需的 **2 条新增只读端点、若干可选扩展字段与 7 个新增语义错误码**。
> - **零破坏性兼容承诺**：既有 **61 条路径**、全部请求/响应必填字段、既有 **169 个 Schema** 语义、既有 **7 类无正文 SSE 帧**、既有 **49 个语义错误码** 以及离线 `mall-core` 双仓回归模式**零破坏性改动**；所有新增请求与响应字段均为可选或具安全默认值。
> - **安全与零子串脱敏红线**：任何 HTTP 响应、错误 `details`、命令配置摘要、脱敏命令日志与 OpenAPI 示例**严禁包含** GitLab Token、观察 Token、S3 密钥、OIDC Client Secret、AI API Key、主人日常浏览器 Cookie、宿主机私密目录绝对路径、`evidence-quarantine` 原件正文或任何真实凭据子串；必须全量通过既有 `92+` 防再犯测试集。
> - **明确排除**：不提供任何 MR Merge 或生产部署端点（[V2-019](../decisions/architecture-decisions.md#v2-019)），不引入 V2-4 后移 3 项（`V2-096`/`V2-056`/`V2-058`）。

---

## 1. 新增公共 Schema 与枚举定义（SSOT）

### 1.1 核心枚举

```json
{
  "RepoTopology": ["SINGLE_REPO", "MULTI_REPO"],
  "WorkspaceKind": ["REAL_GIT", "SANDBOX_TEMPLATE"],
  "RepoRole": ["MODIFIABLE", "INTEGRATION_ONLY"],
  "PreviewMode": ["MANAGED_PREVIEW", "HEADLESS_CHECKS_ONLY"],
  "GitTransportPolicy": ["HTTPS_STRICT", "CONTROLLED_INTRANET_HTTP"],
  "NodeOsFamily": ["darwin", "linux", "windows"],
  "CommandSlot": ["install", "build", "lint", "unit_test", "preview_start", "preview_healthcheck"],
  "CommandStepStatus": [
    "PASS",
    "ENV_COMMAND_ERROR",
    "COMMAND_TIMEOUT",
    "COMMAND_NOT_ALLOWED",
    "BUILD_COMPILE_FAILURE",
    "TEST_ASSERTION_FAILURE",
    "LINT_FAILURE",
    "QUARANTINED"
  ]
}
```

### 1.2 `ProjectSummary`（项目清单项 · 支持动态 `1..N` 项目切换）

```json
{
  "project_id": "hospital-case-management",
  "name": "医院病历管理系统",
  "readiness_status": "READY",
  "repo_topology": "SINGLE_REPO",
  "repo_count": 1,
  "default_delivery_mode": "SIMULATION",
  "real_delivery_allowed": false,
  "preview_mode": "HEADLESS_CHECKS_ONLY",
  "transport_policy": "CONTROLLED_INTRANET_HTTP",
  "policy_version": "policy-v1.0"
}
```

### 1.3 `ProjectRepoSpec`（向后兼容扩展既有 `ProjectRepo`）

保留既有必填字段 `repo_key`、`target_branch`、`node`、`status` 与可选 `baseline`，新增以下可选只读元数据：

```json
{
  "repo_key": "hospital_case_management",
  "display_name": "病历管理主仓",
  "target_branch": "main",
  "node": "mn01-node-01",
  "status": "READY",
  "baseline": "9c2e41b8a0f3...",
  "repo_role": "MODIFIABLE",
  "workspace_kind": "REAL_GIT",
  "remote_origin_redacted": "http://10.67.76.72:8888",
  "project_path": "crb/hospital_case_management",
  "transport_policy": "CONTROLLED_INTRANET_HTTP"
}
```

- **脱敏约束**：`remote_origin_redacted` 仅允许输出已核验的 `scheme://host[:port]`，严禁包含 `userinfo@`、query 参数、Token 或内部私密凭据路径。

### 1.4 `CommandProfileSummary`（项目白名单构建/自测命令只读摘要）

```json
{
  "profile_version": "cmd-v1",
  "config_source": "CONTROL_PLANE_ALLOWLIST",
  "preview_mode": "HEADLESS_CHECKS_ONLY",
  "steps": [
    {
      "repo_key": "hospital_case_management",
      "slot": "build",
      "display_command": "mvn -B -DskipTests compile",
      "timeout_seconds": 300,
      "required": true
    },
    {
      "repo_key": "hospital_case_management",
      "slot": "unit_test",
      "display_command": "mvn -B test",
      "timeout_seconds": 300,
      "required": true
    }
  ]
}
```

- `config_source` 枚举：`"CONTROL_PLANE_ALLOWLIST"`（默认推荐，见 [R1](../plans/v2-generic-business-repo-plan.md#决策-r1真实业务项目构建与自测命令的配置来源与白名单边界)）或 `"HASH_PINNED_REPO_DECLARATION"`。
- `display_command` 仅由预审白名单 `argv` 模板格式化生成，绝不包含密钥、环境值或用户输入。

### 1.5 `CommandStepResult` 与 `CommandLogView`（执行结果与脱敏日志）

```json
{
  "step_id": "step-01",
  "repo_key": "hospital_case_management",
  "slot": "unit_test",
  "status": "PASS",
  "exit_code": 0,
  "duration_ms": 14230,
  "failure_category": null,
  "counts_against_fix_limit": false,
  "sanitization_status": "CLEAN",
  "log_artifact_id": "a1b2c3d4e5f67890a1b2c3d4e5f67890",
  "truncated": false,
  "summary": "unit_test 通过（exit 0 · 14.2s）"
}
```

- `failure_category`：当 `status == "PASS"` 时为 `null`；环境类失败（`ENV_COMMAND_ERROR` / `COMMAND_TIMEOUT` / `COMMAND_NOT_ALLOWED`）映射为 `"ENV_INTERRUPTED"` 且 `counts_against_fix_limit: false`；代码/断言类失败（`BUILD_COMPILE_FAILURE` / `TEST_ASSERTION_FAILURE` / `LINT_FAILURE`）映射为 `"FUNCTIONAL_FAILURE"`（仅做单步归因，实际修复额度由 `Round.counts_against_fix_limit` 与 `fix_round_ledger` 按轮次核算——仅进入 `FIX` 且 Agent 首次写盘时全轮共扣 1 次，同轮多步骤/多仓失败至多扣 1 次）；敏感命中（`QUARANTINED`）映射为 `"EVIDENCE_INCOMPLETE"` 且 `log_artifact_id` 置 `null`（普通入口禁止暴露隔离对象 ID）。

```json
{
  "artifact_id": "a1b2c3d4e5f67890a1b2c3d4e5f67890",
  "task_id": "t-1001",
  "run_id": "r-2001",
  "round_no": 1,
  "repo_key": "hospital_case_management",
  "slot": "unit_test",
  "tested_commits_hash": "sha256:...",
  "exit_code": 0,
  "duration_ms": 14230,
  "sanitization_status": "CLEAN",
  "truncated": true,
  "content": "...[已截断前部，保留脱敏关键尾部日志]..."
}
```

---

## 2. 新增只读端点与既有端点向后兼容扩展

### 2.1 新增只读端点（`61 → 63` 路径，零破坏性变更）

| 方法与路径 | 鉴权与权限边界 | 响应契约与安全头 | 用途说明 |
| --- | --- | --- | --- |
| `GET /v2/projects` | 已登录用户（按 `project_roles` 与 `org_id` 过滤，仅返回本人有至少一个角色的项目） | `200`: `{ actor: User, items: ProjectSummary[], default_project_id: string | null }`；`Cache-Control: no-store` | 供工作台、提单页、项目空间与管理中心动态拉取可见项目，消除前端 `'mall-core'` 硬编码 |
| `GET /v2/tasks/{task_id}/command-logs/{artifact_id}` | 复用 `GET /v2/evidence/{artifact_id}` 同等鉴权、任务读取权、`report` 访问资格与 90d/365d 留存校验；`QUARANTINED` 对象严格返回 `404` | `200`: `CommandLogView`；响应头强制 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; sandbox` | 供前端懒加载 `CommandLogDrawer` 读取已脱敏截断的构建/自测命令日志 |

### 2.2 既有端点向后兼容扩展（全部新增字段均为可选）

1. **`GET /v2/health`**（衔接 `schemas.py:Health`）：
   - 新增可选字段：
     - `default_project_id?: string | null`（默认推荐项目 ID，未配置时为 `null`）；
     - `workspace_scope_summary?: string | null`（脱敏范围说明，供登录页替代硬编码“仅用于 mall-core 双仓演示”文案）。
2. **`GET /v2/projects/{project_id}/readiness`**（衔接 `schemas.py:Readiness`）：
   - 新增可选顶层字段：
     - `repo_topology?: RepoTopology`（`SINGLE_REPO` | `MULTI_REPO`）；
     - `preview_mode?: PreviewMode`（`MANAGED_PREVIEW` | `HEADLESS_CHECKS_ONLY`）；
     - `transport_policy?: GitTransportPolicy`（`HTTPS_STRICT` | `CONTROLLED_INTRANET_HTTP`）；
     - `command_profile_summary?: CommandProfileSummary | null`；
   - `repositories[]` 每项按 `ProjectRepoSpec` 增量附带可选字段（既有 `repo_key`/`target_branch`/`node`/`status`/`baseline` 不变）。
3. **`POST /v2/tasks`、`PATCH /v2/tasks/{task_id}` 与 `POST /v2/tasks/{task_id}/revisions`**（衔接 `inputs.py` & `schemas.py:Revision`）：
   - 新增可选请求与回显字段：
     - `target_repo_keys?: list[Id] | null = None`（单仓项目可省略或仅传 `[唯一仓]`；多仓项目可声明初始关注子仓，服务端严格校验其为项目 `MODIFIABLE` 仓库子集，最终写权仍由方案确认 + 本版本逐仓写授权交集裁决）。
4. **`GET /v2/tasks/{task_id}/test-reports`**（衔接 `wave2_types.py:Round`）：
   - `Round` 新增可选字段：
     - `preview_mode?: PreviewMode | null`；
     - `command_steps?: list[CommandStepResult] | null`（按执行顺序返回本轮白名单构建/检查/单测步骤结果）。
5. **`GET /v2/tasks/{task_id}/acceptance-workspace`**（衔接 `pilot_types.py:Workspace`）：
   - 顶层新增可选字段：`preview_mode?: PreviewMode`（默认 `"MANAGED_PREVIEW"`）；为 100% 保持 `Workspace.preview_service: Preview` 既有非空必填契约（零破坏性变更），当 `preview_mode == "HEADLESS_CHECKS_ONLY"` 时**仍返回非空 `preview_service` 对象**，但将其状态显式设为 `status: "NOT_APPLICABLE"`、`preview_path: null`、`can_restart: false`、`remaining_seconds: 0`，且 `access_checks.preview_service_accessible` 不阻断无预览项目验收；
   - `repositories[]` 每项新增可选字段：`target_branch?: string`（回传真实冻结目标分支，修复前端硬编码 `'main'` 的接缝）。
6. **`POST /v2/internal/nodes/register`、`POST /v2/internal/nodes/{node_id}/heartbeat` 与 `GET /v2/admin/execution-nodes`**：
   - 新增可选字段：
     - `os_family?: NodeOsFamily`（`darwin` | `linux` | `windows`）；
     - `supported_projects?: list[Id]`（声明该节点已就绪可服务的项目标识清单，替代硬编码 `["order-api", "shop-web"]`）。
7. **`GET /v2/tasks/{task_id}/execution`（`BrowserExecutionError.retryable` 语义强化）**：
   - 既有 `last_browser_error.retryable`（boolean）保持不变，同时在后端 `src/orchestrail_v2/node/state.py` 扩展显式支持按失败可恢复性覆写 `retryable: false`（例如 `EGO_LITE_USER_TAKEOVER` 隔离句柄失联/已失效不可安全 `takeOverTaskSpace` 时）；前端收到 `retryable: false` 时**严禁展示“交回续测”主按钮或重试引导**，必须切换为「保留现场并联系维护者」静态提示（详见 [UI Spec §4](../design/v2-generic-business-repo-ui-spec.md#4-ego-lite-不可重试文案修正规格精确代码修复清单)）。

---

## 3. SSE 事件契约（严格保持 7 类无正文帧，零破坏）

沿用基线 `8f80041` 既有的 **7 类无正文 SSE 帧**（`timeline_event`、`todo_updated`、`permission_invalidated`、`delivery_repo_updated`、`acceptance_lease_updated`、`ai_execution_updated`、`execution_node_updated`），**不新增事件类型、绝不在 SSE 帧中携带命令日志正文、Diff 正文或任何远端 URL/凭据**。构建与自测步骤状态跃迁通过既有 `timeline_event`（固定安全标题）与 `execution_node_updated` 通知前端触发权威详情与测试报告拉取。

---

## 4. 新增语义错误码表（`49 → 56` 个，既有 49 码语义零变动）

沿用统一错误包络 `{ error: { code, message, retryable, operation_id, details } }` 与既有 49 个错误码不变，增量新增以下 7 个业务与安全语义错误码（在 `src/orchestrail_v2/api/errors.py` 中集中登记自动注入 `details["counts_against_fix_limit"] = False`，并按 422 码 `retryable: false` / 503 码 `retryable: true` 精确映射，绝不扣减 3 轮自动修复次数）：

| HTTP | 错误码 `code` | `retryable` | `counts_against_fix_limit` | `details` 脱敏结构 | 触发场景与合规处理 |
| ---: | --- | :---: | :---: | --- | --- |
| `422` | **`COMMAND_NOT_ALLOWED`** | `false` | `false` | `{ project_id, repo_key, slot, reason }` | 请求或配置命中未登记白名单的命令、尝试 `shell=True` 或非法工作目录穿越，服务端硬拒绝 |
| `503` | **`COMMAND_TIMEOUT`** | `true` | `false` | `{ repo_key, slot, timeout_seconds, log_artifact_id? }` | 白名单构建/自测命令超过项目设定超时上限，已被进程组/JobObject 强杀；归类环境中断，不扣修复次数 |
| `503` | **`ENV_COMMAND_ERROR`** | `true` | `false` | `{ repo_key, slot, exit_code, reason, log_artifact_id? }` | 依赖源不可达、构建工具缺失、磁盘/内存受限或预览端口拉起失败；归类环境中断，不扣修复次数 |
| `422` | **`COMMAND_PROFILE_MISSING`** | `false` | `false` | `{ project_id, missing_items: ["command_profile"] }` | 真实业务项目尚未登记受控构建/自测白名单配置，提单准入或开测阶段阻断 |
| `422` | **`GITLAB_HTTP_POLICY_VIOLATION`** | `false` | `false` | `{ project_id, repo_key?, policy_reason }` | 远端违反默认强 HTTPS 或受控内网 HTTP 精确 `host:port`（非私有段、链路本地 `169.254.0.0/16`/IPv4 映射 IPv6 绕过、发生 `301/302/303/307/308` 跳转、检测到代理环境变量或非法降级） |
| `503` | **`REAL_REPO_MIRROR_UNAVAILABLE`** | `true` | `false` | `{ project_id, repo_key, node_id, reason }` | 执行节点无法拉取只读裸镜像或创建隔离 Worktree（网络抖动、远端暂不可达或镜像锁超时），保留现场不扣修复次数 |
| `422` | **`REPO_TARGET_BRANCH_INVALID`** | `false` | `false` | `{ project_id, repo_key, target_branch, reason }` | 项目登记的目标分支在远端不存在、被归档或未满足 D2 保护分支策略（允许强推、Bot 可直推或含非法通配规则） |

---

## 5. 向后兼容与契约回归验证清单

Wave R-1 / R-2 修改 `contracts/openapi.json` 时必须全部满足以下静态与集成断言：

1. **路径只增不删**：基线 `8f80041` 的全部 **61 条路径**及 HTTP 方法完整保留，仅新增 `GET /v2/projects` 与 `GET /v2/tasks/{task_id}/command-logs/{artifact_id}`（总计 63 条）。
2. **Schema 与字段零破坏**：既有 **169 个 Schema** 名称与必填字段集合不得删除或收窄；所有新增字段均有默认值或 `nullable`；旧版前端/旧版测试客户端忽略新增字段即可 100% 正常工作。
3. **错误码只增不改**：既有 **49 个错误码**的 HTTP 状态码、名称与语义不变；新增 7 码统一登记于 `src/orchestrail_v2/api/errors.py` 与 `frontend/src/api/errorCatalog.ts` 单一目录。
4. **全量脱敏与离线零回归**：OpenAPI 生成脚本、新增响应模型与错误 `details` 全量通过 `tests/test_secret_redaction*.py`（`92+` 项）及 `619+` 后端 / `133+` 前端全量零回归验收。

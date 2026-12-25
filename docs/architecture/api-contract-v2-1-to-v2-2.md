# Orchestrail V2-1 / V2-2 前后端 API 与错误码契约

**版本**　v1.0（Wave 0 + Wave 1~2 唯一联调契约） · 更新于 2026-12-25  
**关联文档**　[实施计划](../plans/v2-1-exit-and-v2-2-plan.md) · [核心架构 RFC](rfc-core-design.md) · [V2-2 UX 流程](../design/v2-2-ux-flows.md) · [V2-2 增量 UI 规范](../design/v2-2-ui-spec.md) · [技术架构评审](../decisions/open-decisions.md)

> **单一来源声明（SSOT）**：本文是后端（FastAPI + PostgreSQL 16）与前端（React + TypeScript + Vite）在 **Wave 0（V2-1 生产化短收口）** 与 **Wave 1~2（V2-2 受控开发验证版）** 阶段的唯一联调契约。前端 TypeScript 客户端须由后端导出的 OpenAPI Schema 自动生成，并严格遵循本文定义的路径、请求头、错误码与 SSE 帧格式。已后移至 V2-4 的能力（`V2-096` 外部单据摘要刷新、`V2-056` 取消中重做草稿、`V2-058` 改版沿用旧改动）**不在本契约中定义接口**。

---

## 1. 通用协议与安全约定

### 1.1 基础约定

- **Base Path**：`/v2`（JSON 编码 `application/json; charset=utf-8`，时间统一 ISO-8601 UTC 字符串如 `2026-12-25T10:30:00Z`）。
- **认证机制（Wave 0 起生效）**：
  - 生产/预发/联调默认使用 **HttpOnly + SameSite=Lax + Secure 会话 Cookie**（由内部 OAuth/OIDC 登录回调签发）；
  - 任何请求未携带有效会话默认拒绝（`401 UNAUTHENTICATED`），禁止匿名访问除 `/v2/health` 外的任何接口；
  - 既有演示头 `X-Actor-Id` 与 `/v2/_sandbox/access` **仅允许在 `ORCHESTRAIL_ENV=dev|test` 且显式开启 `ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true` 时生效**，生产配置硬性禁用。
- **幂等与并发控制（所有写接口必守）**：
  - 所有 `POST`/`PUT`/`PATCH`/`DELETE` 写接口**必须**携带请求头 `Idempotency-Key: <uuid-or-stable-op-id>`（最长 128 字符）；
  - 同组织 + 同 `Idempotency-Key` + 同请求载荷哈希：返回原已记录状态码与响应体（不重复执行副作用）；同键异载荷返回 `409 IDEMPOTENCY_PAYLOAD_MISMATCH`；
  - 修改既有任务/待办状态时，请求体**必须**携带 `expected_state_version`（处理待办还须携带 `expected_todo_version`），版本不匹配一律返回 `409`。
- **强制安全响应头**：
  - 所有任务正文、待办、SSE 流与证据接口默认返回 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`；
  - 隔离原件受限查看接口额外附加 `Content-Security-Policy: default-src 'none'; img-src 'self' data:; style-src 'none'; script-src 'none'` 与 `Content-Disposition: inline`。

### 1.2 统一错误响应结构与全量错误码

所有 `4xx` / `5xx` 业务错误统一返回如下 JSON Envelope（前端严格按 `error.code` 渲染精确阻塞态与引导，严禁匹配中文文案）：

```json
{
  "error": {
    "code": "STALE_STATE_VERSION",
    "message": "任务状态已更新，当前页面内容已过期，请刷新后核对最新依据。",
    "retryable": false,
    "operation_id": "op-20261225-001",
    "details": {
      "current_state_version": 9,
      "expected_state_version": 8,
      "missing_items": []
    }
  }
}
```

| HTTP | `error.code` | 含义与触发场景 | 前端固定处理动作 |
| ---: | --- | --- | --- |
| `401` | `UNAUTHENTICATED` | 未登录或会话过期 | 保留表单未提交输入于内存（严禁写入 URL 或 `localStorage` 敏感正文），弹出重新登录引导 |
| `403` | `OWNER_ONLY_FORBIDDEN` | 他人直达任务或尝试代办（`S02`） | 展示深红隔离横幅，不渲染任务正文与待办，仅提供“返回本人工作台” |
| `403` | `PERMISSION_REVOKED` | 本人权限已被撤销（`S04`/`S11`） | 立即清空受限材料展示、禁用全部操作按钮，显示撤权原因与“权限恢复后重读” |
| `403` | `ROLE_FORBIDDEN` | 缺少项目配置/运维/独立安全/审计专项角色 | 提示无该治理模块权限，不暴露内部配置与地址 |
| `403` | `QUARANTINE_OWNER_FORBIDDEN` | 本人或本轮开发者尝试访问隔离原件（`V2-034`） | 显式提示隔离原件禁止任务本人与开发者查看，引导查看补采脱敏副本 |
| `404` | `RESOURCE_NOT_FOUND` | 任务/项目/待办/操作不存在 | 展示资源不存在空态与返回入口 |
| `405` | `READ_ONLY_MILESTONE_V2_1` | Wave 0 只读阶段调用写决议接口 | 提示当前处于 V2-1 只读阶段，不执行写入 |
| `409` | `STALE_STATE_VERSION` | 乐观锁冲突（如双窗口确认与切版竞争 `S08`） | 禁用当前提交，提示冲突并触发重新拉取权威快照 |
| `409` | `STALE_TODO_VERSION` | 待办内容已更新（如用例刚被编辑） | 重新拉取最新待办与差异，需本人核对后再确认 |
| `409` | `IDEMPOTENCY_PAYLOAD_MISMATCH` | 同一 `Idempotency-Key` 提交了不同载荷 | 提示操作标识冲突，阻止盲目重发并引导刷新原操作状态 |
| `409` | `ACTIVE_RUN_CONFLICT` | 同任务跨版本已有活动执行（`S06`/`S38`） | 展示当前活动 Run 所属版本与入口，阻止新建执行 |
| `409` | `APPROVAL_BINDING_INVALIDATED` | 受测提交/目标 Head/权限变化或批准过期（`S25`） | 标明失效原因，提示按变化重验或重新预检确认 |
| `409` | `AGENT_STOP_PENDING` | 接手请求尚未收到节点停写回执（`S12`） | 保持“等待 Agent 停写”态，禁止提示可改码 |
| `422` | `ADMISSION_BLOCKED` | 缺验收条件/环境未就绪/无读取权/紧急停用（`S33`/`S34`） | 在 `details.missing_items` 逐条列出缺项，保留草稿/任务号 |
| `422` | `MANDATORY_CHECK_LOCKED` | 项目尝试关闭平台 4 项必做门禁（`S14`） | 高亮必做项锁定说明，拒绝保存 |
| `422` | `WRITE_GRANT_MISSING` | 范围已确认但缺一仓或多仓写权限（`S10`/`S22`） | 逐仓列出缺失权限项并保持进度阻塞 |
| `422` | `FIX_ROUNDS_EXHAUSTED` | 自动修复已用 3/3 轮（`S16`） | 锁止自动修复按钮，按开发权展示“本人接手修复”或缺权阻塞 |
| `422` | `INDEPENDENT_REVIEW_INCOMPLETE` | 仅开发自查或独立审查未覆盖全部变更/人工改动（`S17`/`S18`） | 阻止生成交付确认，列出待补审查范围 |
| `422` | `QUARANTINE_EVIDENCE_BLOCKED` | 脱敏存疑原件未补齐合格副本（`S20`） | 阻止交付确认，展示补采进度或安全复查状态 |
| `422` | `SAFE_STOP_EVIDENCE_REQUIRED` | 失联取消缺少独立停机证据（`S43`） | 拒绝释放 Run 名额，提示须由运维提交独立停机证明 |
| `422` | `EMERGENCY_HALT_ACTIVE` | 项目级或跨项目紧急停用生效中（`V2-098`） | 展示停用范围、原因、操作人与时间，阻止受影响写操作 |
| `428` | `SOFT_BUDGET_APPROVAL_REQUIRED` | 触发项目软预算限额（`S33`） | 展示估算用途与当前限额，引导经既有预算机制申请单次额度 |

---

## 2. Wave 0 契约（V2-1 生产化短收口）

### 2.1 身份与多角色权限：`GET /v2/me`

用于前端初始化导航可见性与个人身份显示（严禁将任何治理角色等价于任务代办权）：

```json
{
  "user": {
    "id": "wang",
    "name": "王工",
    "email": "wang@corp.internal",
    "dept": "订单交易组",
    "org_id": "org-1"
  },
  "roles": ["DEVELOPER"],
  "capabilities": {
    "can_create_task": true,
    "can_manage_project_policy": false,
    "can_trigger_emergency_halt": false,
    "can_verify_ops_safe_stop": false,
    "can_review_quarantine": false,
    "can_view_audit_logs": false
  },
  "milestone": "V2-1",
  "server_time": "2026-12-25T10:30:00Z"
}
```

### 2.2 V2-1 只读查询接口汇总

| 方法与路径 | 查询参数 | 权限校验 | 核心返回要点 |
| --- | --- | --- | --- |
| `GET /v2/health` | 无 | 公开 | `{status, milestone, mode, git_delivery_integration, external_mcp_required: false}` |
| `GET /v2/inbox` | `project_id?` | 仅登录人本人且未撤权 | `{actor, items: [{decision_id, task_id, task_title, project_id, revision_id, revision_no, run_id, decision_type, title, todo_version, state_version, binding_hash, created_at, expires_at}]}` |
| `GET /v2/tasks` | `project_id?`, `stage?`, `q?`, `page=1`, `page_size=20` | 严格限定 `owner_user_id == me.id` | `{actor, pagination: {page, page_size, total}, tasks: [{id, project_id, title, external_source, current_revision_id, revision_no, active_run_id, stage_label, state_version, runs_count, fix_rounds_used, fix_rounds_limit, access_revoked, blocked_reason?, updated_at}]}`；撤权时 `title` 与 `external_source` 在服务端已脱敏隐藏 |
| `GET /v2/tasks/{task_id}` | `revision_id?` | 实时核验归属/只读权/未撤权 | 返回 `{task, current_revision, viewing_revision, is_viewing_history, revisions[], runs[], open_decisions[], artifacts[], delivery_repositories[], available_actions[]}`；**非本人时 `task.can_decide=false` 且 `open_decisions=[]`**；**`sanitization_status=="QUARANTINED"` 的材料严禁返回正文/下载链接，仅返回 `visible_in_normal_view: false` 与 `evidence_missing_reason`** |
| `GET /v2/tasks/{task_id}/timeline` | `after_sequence=0`, `limit=50` | 同任务详情 | `{task_id, last_sequence, has_more, events: [{id, run_id, task_sequence, tag, title, detail, occurred_at}]}` |
| `GET /v2/deliveries` | `status?`, `project_id?` | 仅本人未撤权任务 | `{actor, summary: {pending_confirm, unknown_reconcile, partial, verified_mr, simulated}, repositories: [...]}` |
| `GET /v2/projects/{project_id}/readiness` | 无 | 项目成员只读 | `{project_id, name, policy_version, policy_updated_by, policy_updated_at, readiness_status, blocking_reasons[], repositories[], checks[]}` |

### 2.3 跨进程 SSE 续传与无正文失效通知：`GET /v2/tasks/{task_id}/events`

- **请求头**：支持 `Last-Event-ID: <task_sequence>`（数字）；查询参数 `follow=true|false`（默认 `true`）。
- **准入检查**：建立连接前执行完整 `assert_task_read_access`；撤权或无权立即返回 `403`，不建立流。
- **事件帧协议（严格无敏感正文）**：

```text
id: 4
event: timeline_event
data: {"task_id":"TASK-1024","run_id":"RUN-1024-2","task_sequence":4,"tag":"审查","title":"独立 Agent 代码审查通过"}

id: todo-9
event: todo_updated
data: {"task_id":"TASK-1024","decision_id":"DEC-1024-DELIVER","state_version":9,"todo_version":3,"action":"REFRESH_REQUIRED"}

id: inv-1735122600
event: permission_invalidated
data: {"type":"PERMISSION_INVALIDATED","task_id":"TASK-1024","reason_code":"PERMISSION_REVOKED","occurred_at":"2026-12-25T10:30:00Z"}

: heartbeat
```

- **硬约束**：
  1. `permission_invalidated` 与 `todo_updated` **严禁携带**任务正文、源码 Diff、截图链接、外部单据摘要或凭据；
  2. 服务端推送 `permission_invalidated` 后主动关闭该 SSE 连接；
  3. 前端收到 `permission_invalidated` 时**立即**将受限材料区域清空为隔离态、禁用全部提交按钮，并重新请求权威接口核对当前权限；
  4. 前端检测到 `EventSource` 断线时，立即显示“连接中断 · 待同步”横幅并**禁用所有写操作按钮**；重连成功后携带 `Last-Event-ID` 补读，若检测到序号缺口则直接全量重读 `GET /v2/tasks/{task_id}`。

---

## 3. Wave 1 契约（V2-2 提单准入、需求版本、独立预确认与治理）

### 3.1 提单、草稿与准入

| 方法与路径 | 请求核心字段（均需 `Idempotency-Key`） | 响应与约束 |
| --- | --- | --- |
| `POST /v2/tasks` | `{project_id, title, goal, task_type?, acceptance_criteria?: [{id, title, expected}], primary_source?: {system, space, kind, external_id}, extra_sources?: [...], split_from_task_id?, split_reason?}` | 创建草稿任务，服务端自动绑定 `owner_user_id = me.id`（**拒绝请求体传入 `owner_user_id`**）；返回 `201 {task_id, revision_id, state_version: 1, status: "DRAFT", missing_admission_items[]}` |
| `PATCH /v2/tasks/{task_id}` | `{expected_state_version, title?, goal?, task_type?, acceptance_criteria?, primary_source?, extra_sources?, split_reason?}` | 仅草稿或首次准入受阻态可改；返回 `{task_id, state_version, missing_admission_items[]}` |
| `POST /v2/tasks/{task_id}/sources/check-duplicates` | `{system, space, kind, external_id}` | 仅返回当前用户**有权查看**的同源任务摘要（`[{task_id, project_id, title, owner_name, stage_label}]`），用于显式拆单提示（`S05`）；**不拉取外部单据正文（`V2-096` 已后移 V2-4）** |
| `POST /v2/tasks/{task_id}/revisions` | `{expected_state_version, mode: "SUBMIT_INITIAL" \| "SWITCH_NEW_REVISION", goal, acceptance_criteria[], change_reason?, delivery_mode: "SIMULATION" \| "REAL"}` | - `SUBMIT_INITIAL`：执行准入检查（验收条件/读权限/项目环境/预算/紧急停用）；若缺项返回 `422 ADMISSION_BLOCKED`（保留稳定任务号与缺项）；通过则**冻结 `pinned_policy_release_id`**，创建 Run 并写入 `outbox_commands` 触发只读规划（返回 `202 {task_id, revision_id, run_id, state_version, pinned_policy_release_id, operation_id}`）。<br>- `SWITCH_NEW_REVISION`：若存在待确认方案则撤销旧待办；若原 Run 仍在运行则安全停止后再新建版本并重新准入；**不做旧改动逐项迁移（`V2-058` 已后移 V2-4）**，旧改动仅留作历史只读查阅 |
| `PUT /v2/tasks/{task_id}/next-revision-draft` | `{goal, acceptance_criteria[], change_reason?}` | 待方案确认或待验收期间保存下一版需求草稿，**不改变 `state_version`、不撤销原待办、不启动执行**（`V2-050`） |
| `POST /v2/tasks/{task_id}/admission/resume` | `{expected_state_version}` | 准入阻塞全部解除后由本人显式确认继续进入规划（`V2-040`），绝不自动开工 |

### 3.2 方案、用例编辑与统一业务裁决（控制面独立预确认 + Outbox）

| 方法与路径 | 请求核心字段 | 响应与约束 |
| --- | --- | --- |
| `PUT /v2/tasks/{task_id}/plans/{plan_id}/testcases` | `{expected_state_version, expected_todo_version, testcases: [{id, ac_id, title, steps[], expected_result}]}` | 首次确认前编辑/补充用例（`S07`），持久化新版本用例并**递增 `todo_version`**（使未刷新窗口的旧确认报 `409 STALE_TODO_VERSION`） |
| `POST /v2/tasks/{task_id}/plans/{plan_id}/steps-supplement` | `{expected_state_version, changed_testcases: [{id, steps[]}], reason}` | 仅限方案已确认、首次开测前且目标/预期/仓库范围不变时补充步骤（`S68`）；生成仅针对变化用例的局部确认待办，沿用未变用例与方案 |
| `POST /v2/decisions/{decision_id}/resolve` | `{expected_state_version, expected_todo_version, action, reason?, payload?}` | Wave 1 起替换 V2-1 的 `405` 桩；所有入口共用同一 `decision_id`。在同一 PG 事务内校验本人归属、实时权限、状态版本、待办版本与前置门禁，写入 `decisions` + 审计 + `outbox_commands` 并返回 `200`/`202 {decision_id, resolution_id, status: "ACCEPTED" \| "APPLIED", state_version, operation_id}` |

**V2-2 支持的 `decision_type` 与 `action` 枚举**：

| `decision_type` | 允许 `action` | 关键 `payload` 与服务端门禁校验 |
| --- | --- | --- |
| `PLAN_CONFIRM` | `CONFIRM` / `REJECT_REPLAN` | `CONFIRM` 绑定 `plan_version_id`、`testcase_digest`、`confirmed_repos[]`、`repo_baselines{}`，投递开发命令（生效前写码为 0）；`REJECT_REPLAN` 必填 `reason`，同 Run 重拟生成 `plan_no + 1`（`S66`） |
| `STEPS_SUPPLEMENT_CONFIRM` | `CONFIRM` / `CANCEL` | 仅重确认变化的完整用例（`S68`） |
| `ADD_REPO_CONFIRM` | `CONFIRM` / `REJECT` | 展示新增仓库理由/影响/补测，确认后写入前仍须复核 `repo_write_grants`（`S09`/`S10`） |
| `BASELINE_IMPACT_CONFIRM` | `CONFIRM_ADJUSTMENT` / `REPLAN` | 针对开发前或开发中基线有影响/未知场景确认方案差异与补测（`S35`/`S36`） |
| `BIZ_IMPACT_CONFIRM` | `SELECT_OPTION` / `PAUSE_TASK` | 必填 `selected_option_id` 及对应补测用例确认（`S37`） |
| `DELIVERY_CONFIRM_SIMULATION` | `CONFIRM_SIMULATION` / `RETURN_TO_FIX` / `CANCEL_DELIVERY` | 仅当自动化测试全通过、独立审查 `PASS`、可选检查全通过、无未解决隔离原件、且预检 `binding_hash` 一致时放行 `DryRunDeliveryAdapter`（`S23`） |
| `NOOP_CLOSE_CONFIRM` | `CONFIRM_NOOP_CLOSE` / `RETURN_CLARIFY` | 仅当全部仓库基线干净且验证已满足目标时允许无需改动结案（`S32`） |

### 3.3 项目可选检查配置与管理中心治理接口

| 方法与路径 | 角色要求 | 请求与核心约束 |
| --- | --- | --- |
| `POST /v2/projects/{project_id}/policy-packs` | `PROJECT_POLICY_ADMIN` | `{optional_checks: [{key, enabled}], change_reason}`；编译期强校验禁止关闭 4 项必做门禁（否则 `422 MANDATORY_CHECK_LOCKED`）；新版本仅对尚未首次进入规划的任务生效 |
| `POST /v2/admin/emergency-halts` | `PROJECT_MANAGER`（本项目）或 `PLATFORM_ADMIN`（跨项目） | `{scope_type: "PROJECT" \| "GLOBAL", scope_id, active: true \| false, reason}`；实时生效，不改写任务已冻结的 `pinned_policy_release_id`；解除时留据并通知受影响任务本人复核继续 |
| `POST /v2/admin/budget-overrides` | `PROJECT_MANAGER` / `PLATFORM_ADMIN` | `{task_id, revision_id, extra_amount_limit, expires_at, reason}`；仅放行**软限额**单次启动，严禁绕过硬限额或紧急停用 |
| `GET /v2/admin/nodes` | `OPS` / `PLATFORM_ADMIN` | 返回执行节点心跳、能力标签、绑定任务、排队与失联状态 |
| `GET /v2/admin/audit-logs` | `AUDITOR` / `PLATFORM_ADMIN` | 按 `task_id`/`repo_key`/`operation_id`/`actor_id` 检索脱敏审计记录（只读，不含隔离原件） |

---

## 4. Wave 2 契约（接手停写、执行控制、测修审查、脱敏与模拟交付）

### 4.1 本人代码接手、交还与执行控制

| 方法与路径 | 权限主体 | 请求核心字段 | 响应与不变量 |
| --- | --- | --- | --- |
| `POST /v2/tasks/{task_id}/handover/request` | 任务本人（须具写权） | `{expected_state_version, repo_keys[], reason}` | 将 Run 置为 `STOPPING_AGENT_FOR_HANDOVER` 并撤销当前 `attempt_fence_token`；返回 `202 {handover_status: "WAITING_AGENT_STOP", operation_id}`；**收到节点停写回执前前端禁止提示可改码（`S12`）** |
| `POST /v2/tasks/{task_id}/handover/return` | 任务本人 | `{expected_state_version, change_summary, remaining_notes?}` | 节点校验本人停写并计算人工 Diff 与冲突清单；无冲突继续剩余开发或自动开测，有冲突返回 `conflict_files[]` 保持阻塞（`S13`/`S47`） |
| `POST /v2/tasks/{task_id}/operations` | 任务本人 | `{expected_state_version, action: "PAUSE" \| "RESUME" \| "CANCEL" \| "REDO" \| "CLOSE_CANCELLED" \| "CLOSE_FAILED", reason?, redo_notes?}` | - `PAUSE`/`RESUME`：沿用原 Run（`S39`）；<br>- `CANCEL`：仅当未发外部写入时进入 `CANCELLING`，**不接收重做草稿参数（`V2-056` 已后移 V2-4）**；<br>- `REDO`：仅在原 Run 已安全结束且释放名额后生效，新建 Run 且**不重置 `fix_rounds_used`**（`S38`/`S40`）；<br>- `CLOSE_CANCELLED` / `CLOSE_FAILED`：须无未决外部操作，与成功交付分开统计 |
| `GET /v2/operations/{operation_id}` | 发起人或授权审计 | 无 | `{operation_id, action, status: "PENDING" \| "SUCCEEDED" \| "FAILED" \| "UNKNOWN", retryable, error?, result?}` |
| `POST /v2/tasks/{task_id}/runs/{run_id}/safe-stop-verify` | `OPS`（获授权运维） | `{no_external_write_verified: true, termination_evidence_ref, verification_note}` | 必须提供独立终止证据（缺证据 `422 SAFE_STOP_EVIDENCE_REQUIRED`）；仅写入 `safe_stop_evidence_ref` 并释放活动 Run 名额，**不自动启动重做（`S43`/`S44`）** |

### 4.2 多轮测试报告、独立审查异议与隔离原件复查

| 方法与路径 | 权限主体 | 核心请求 / 响应字段 |
| --- | --- | --- |
| `GET /v2/tasks/{task_id}/test-reports` | 任务本人 / 授权只读 | 返回 `{fix_rounds_used, fix_rounds_limit: 3, rounds: [{round_no, run_id, tested_commits_map, outcome_category: "PASS" \| "FUNCTIONAL_FAILURE" \| "ENV_INTERRUPTED" \| "EVIDENCE_INCOMPLETE", env_retry_count, counts_against_fix_limit, ac_results: [{ac_id, status, expected, actual, failure_reason?, sanitized_screenshots[], quarantined_count}]}]}` |
| `GET /v2/tasks/{task_id}/reviews` | 任务本人 / 授权只读 | 返回独立审查记录列表：`[{review_id, reviewer_profile, reviewed_commits_map, covers_manual_changes, verdict: "PASS" \| "CHANGES_REQUESTED" \| "INCOMPLETE", blocking_issues[], advisory_notes[], objections[]}]` |
| `POST /v2/tasks/{task_id}/reviews/{review_id}/objections` | 任务本人 | `{expected_state_version, items: [{issue_id, facts, testcase_ref, rationale}]}`；触发独立审查 Agent 复审，保留历次意见，**严禁提供人工改判 `PASS` 参数（`S50`）** |
| `GET /v2/quarantine/{artifact_id}` | 仅 `INDEPENDENT_SECURITY`（另行授权） | 强制校验非本人且非本轮开发者（否则 `403 QUARANTINE_OWNER_FORBIDDEN`）；强制响应头 `Cache-Control: no-store` 与禁止脚本 CSP；记录查阅审计日志 |
| `POST /v2/quarantine/{artifact_id}/verify-copy` | 仅 `INDEPENDENT_SECURITY` | `{replacement_artifact_id, step_id, tested_commits_hash, passed: true \| false, review_note}`；通过后标记原件已替换并按策略清理，允许交付继续（`S20`） |

### 4.3 交付只读预检与 V2-2 模拟交付

1. **`POST /v2/tasks/{task_id}/delivery-preflight`**（任务本人，只读预检不写入远端）：
   - 核验全部变更仓库交付权、本人验收访问资格、必做与适用可选检查通过、目标分支 Head 冻结值、无阻塞隔离原件；
   - 返回示例：

```json
{
  "preflight_id": "PRE-1024-01",
  "task_id": "TASK-1024",
  "revision_id": "REV-1024-1",
  "run_id": "RUN-1024-2",
  "delivery_mode": "SIMULATION",
  "ready": true,
  "binding_hash": "sha256:8f9c2a1b...policy-v2.4",
  "expires_at": "2026-12-26T10:30:00Z",
  "checks_summary": {
    "automated_test": "PASS",
    "independent_review": "PASS",
    "optional_checks": "PASS",
    "quarantine_blocked": false,
    "owner_permissions_ok": true
  },
  "repositories": [
    {
      "repo_key": "shop-web",
      "action_kind": "CREATE_MR",
      "tested_commit": "a31f02c",
      "target_branch": "main",
      "frozen_target_head": "91de044",
      "has_delivery_permission": true
    },
    {
      "repo_key": "mall-gateway",
      "action_kind": "PLANNED_NOOP",
      "tested_commit": "2c11f90",
      "target_branch": "main",
      "frozen_target_head": "2c11f90",
      "has_delivery_permission": true
    }
  ],
  "blocking_items": []
}
```

2. **`POST /v2/tasks/{task_id}/deliveries/simulate`**（V2-2 模拟交付执行，路由至 `DryRunDeliveryAdapter`）：
   - 请求体：`{expected_state_version, decision_id, preflight_id, binding_hash}`；
   - 服务端复核 `binding_hash`、批准未过期、无紧急停用后执行 `DryRunDeliveryAdapter`；
   - 响应强不变量示例：

```json
{
  "delivery_id": "DEL-SIM-1024-1",
  "mode": "SIMULATION",
  "real_remote_writes": 0,
  "can_enter_acceptance": false,
  "counts_as_success": false,
  "notice": "模拟交付完成：未向远端代码托管平台执行任何写入，未创建真实 MR，不可进入正式验收。",
  "repositories": [
    {
      "repo_key": "shop-web",
      "action_kind": "CREATE_MR",
      "tested_commit": "a31f02c",
      "status": "SIMULATED",
      "mr_ref": null,
      "mr_url": null,
      "real_remote_writes": 0
    }
  ]
}
```

---

## 5. 前后端联调同步要点

1. **Wave 0 优先冻结**：后端须先落齐 `GET /v2/me`、统一 `{"error": {...}}` 错误结构与跨进程 SSE 帧格式并导出 `openapi.json`，前端立即基于该文件生成 TypeScript 类型，避免手写接口模型漂移。
2. **Wave 1 开关切换**：`POST /v2/decisions/{id}/resolve` 在 Wave 0 维持 `405 READ_ONLY_MILESTONE_V2_1`，在 Wave 1 合并后正式启用裁决逻辑；前端通过 `GET /v2/me` 返回的 `milestone` 字段及 `available_actions[]` 控制写按钮显隐，禁止硬编码阶段判断。
3. **真实远端写入隔离红线**：V2-2 全阶段服务端禁止开放真实 GitLab 写入口（若任务声明 `delivery_mode="REAL"` 且真实交付未启用，预检返回 `ready: false` 并标明“正式交付能力待 V2-3 启用”，绝不降级成模拟成功 `S24`）。

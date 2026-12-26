# Orchestrail V2-3 首版完整交付试点版 API 与错误码契约

**版本**　v1.0（V2-3 前后端唯一联调契约，衔接 `contracts/openapi.json` v2.2 / 提交 `083b131`） · 更新于 2026-12-26  
**关联文档**　[V2-1/V2-2 API 契约](api-contract-v2-1-to-v2-2.md) · [核心架构 RFC](rfc-core-design.md) · [V2-3 实施计划](../plans/v2-3-pilot-delivery-plan.md) · [V2-3 UX 流程](../design/v2-3-ux-flows.md) · [V2-3 增量 UI 规范](../design/v2-3-ui-spec.md)

> **单一来源声明（SSOT）**：本文在已验收的 `contracts/openapi.json`（v2.2，后端提交 `083b131`）与 [V2-1/V2-2 API 契约](api-contract-v2-1-to-v2-2.md) 基础上，增量定义 **V2-3（首版完整交付试点版）** 全部新增与扩展接口、请求/响应 Schema、SSE 事件帧及统一语义错误码。后端实现后须同步导出 `contracts/openapi.json`（version `2.3`）供前端生成 TypeScript 类型；**严禁在任何接口中暴露代码合并（Merge）或生产部署能力（`V2-019`）**，亦不定义已后移至 V2-4 的 3 项边界接口（`V2-096`/`V2-056`/`V2-058`）。

---

## 1. 通用协议继承与 V2-3 增量错误码

### 1.1 继承与兼容约定（与 `083b131` 100% 连续）

1. **认证、幂等与乐观锁**：完全沿用 V2-1/V2-2 协议——生产默认 HttpOnly Secure SameSite=Lax Cookie（企业 OIDC）；所有写请求必填 `Idempotency-Key`（≤128 字符，同键同载荷回放原响应、异载荷 `409 IDEMPOTENCY_PAYLOAD_MISMATCH`）；状态变更必填 `expected_state_version`（处理待办必填 `expected_todo_version`）。
2. **安全响应头**：全部响应保持 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`；`/v2/quarantine/*` 保持既有 CSP 与 `X-Download-Options: noopen`；任何响应、日志与错误 `details` **严禁包含** Git 凭据、未脱敏隔离原件 URL 或他人无权访问的 MR 内部地址。
3. **里程碑与能力发现扩展**：
   - `GET /v2/health`：`milestone` 升级为 `"V2-3"`，`git_delivery_integration: "builtin-git-cli+internal-gitlab-rest"`，`external_mcp_required: false`，新增布尔字段 `real_delivery_enabled`；
   - `GET /v2/me`：`milestone` 升级为 `"V2-3"`，`capabilities` 新增 `real_delivery_pilot_projects: string[]`（当前用户有权参与真实交付试点的项目 ID 列表，仅用于界面就绪提示，不代替实时接口鉴权）。

### 1.2 V2-3 新增语义错误码（增量扩展 `src/orchestrail_v2/api/errors.py`）

沿用统一错误信封 `{"error": {"code", "message", "retryable", "operation_id", "details"}}`：

| HTTP | `error.code` | 含义与触发场景（关联规则/场景） | 关键 `details` 字段 |
| ---: | --- | --- | --- |
| `403` | `ACCEPTANCE_ACCESS_MISSING` | 本人缺少受测系统、脱敏报告或任一必要 MR 访问资格（`S30`/`V2-030`/`V2-073`） | `missing_access_items[]`（不泄露受限 URL） |
| `403` | `REOPEN_PERMISSION_DENIED` | 非本人或已失去该项目提单权尝试重开任务（`V2-095`） | `project_id`, `reason` |
| `403` | `EVIDENCE_RETENTION_EXPIRED` | 本人结案已超 90 天普通访问期（`S86`/`V2-090`） | `closed_at`, `user_access_until`, `audit_retain_until` |
| `409` | `APPROVAL_EXPIRED_24H` | 交付批准已超 24 小时或早于权限/证据有效期到期（`S25`/`V2-084`） | `decision_id`, `approved_at`, `expired_at` |
| `409` | `TARGET_BRANCH_ADVANCED` | 获批后或再次交付前，远端目标分支 Head 已前进（`S56`/`S57`/`V2-085`） | `repo_key`, `target_branch`, `frozen_target_head`, `current_target_head` |
| `409` | `STOP_REQUIRES_RECONCILIATION` | 确认交付后请求停止，但已有仓库发出写入或状态不明（`S53`/`V2-053`） | `delivery_id`, `in_flight_or_written_repos[]` |
| `409` | `PARTIAL_DELIVERY_UNRECONCILED` | 存在 `WRITE_UNKNOWN` 仓库未完成只读对账，禁止补缺、终止或验收（`S26`/`S27`/`V2-087`） | `delivery_id`, `unknown_repos[]` |
| `409` | `PREVIOUS_MR_EXTERNAL_COMMITS` | 再交付前原开放 MR 源分支检测到他人新提交，已阻塞防覆盖（`S60`/`V2-012`/`V2-092`） | `repo_key`, `previous_mr_ref`, `expected_head_sha`, `remote_head_sha`, `external_commit_count` |
| `409` | `PREVIOUS_MR_STATE_UNKNOWN` | 再交付前原 MR 状态不可核实或命中多个候选（`V2-012`/`V2-092`） | `repo_key`, `previous_mr_ref`, `candidate_mrs[]` |
| `422` | `REAL_DELIVERY_NOT_ENABLED` | 项目未获准开启真实交付或缺少受控内部 GitLab 配置（`S24`/`V2-086`） | `project_id`, `missing_items[]` |
| `422` | `DELIVERY_RESULT_UNKNOWN` | 远端推送或建 MR 超时/响应丢失，整单已暂停，须先只读对账（`S26`/`S27`/`V2-087`） | `delivery_id`, `repo_key`, `effect_key` |
| `422` | `ACCEPTANCE_MR_NOT_VERIFIED` | 尚未全部必要 MR 核实一致，禁止进入或提交用户验收（`V2-018`/`S27`） | `delivery_id`, `unverified_repos[]` |
| `422` | `SNAPSHOT_RESTORE_UNAVAILABLE` | 原节点离线或 `snapshot_manifest_ref` 镜像/配置/数据快照不可还原（`V2-010`/`V2-089`） | `lease_id`, `snapshot_manifest_ref`, `missing_items[]` |
| `422` | `UNMERGED_MR_DEPENDENCY_REQUIRED` | 重开任务但旧版 MR 尚未合并，未确认依赖处理方式（`S75`/`V2-095`） | `unmerged_mrs[]` |

---

## 2. 真实交付预检、整单确认与首次写入前停止（`F-28`、`F-29`）

### 2.1 扩展只读预检：`POST /v2/tasks/{task_id}/delivery-preflight`

衔接 `contracts/openapi.json` 既有端点；当任务 `delivery_mode == "REAL"` 时：
- 校验项目已获准真实交付（否则 `422 REAL_DELIVERY_NOT_ENABLED`，绝不降级成模拟成功 `S24`）；
- 校验 4 项必做检查 + 适用可选检查全通过、无阻塞隔离原件、本人具备全部变更仓交付权限与三项验收访问资格；
- 逐仓只读查询内部 GitLab 目标分支实时 `current_target_head`（若与基线冻结值偏离且影响不明，标明阻塞 `TARGET_BRANCH_ADVANCED`）；
- 若为验收退回后的再交付，逐仓只读探测原 MR 状态并填充 `re_delivery_branch` 四分支预判；若任一仓命中 `BLOCKED_EXTERNAL_COMMITS` 或 `BLOCKED_UNKNOWN_OR_CONFLICT`，设置 `ready: false` 并填入 `blocking_items` 与对应阻塞详情，**不生成可放行的 `DELIVERY_CONFIRM_REAL` 待办**；
- 全部就绪时生成或复用同 `binding_hash` 的 `DELIVERY_CONFIRM_REAL` 待办（`approval_ttl_seconds: 86400`，`expires_at = min(now + 24h, earliest_grant_or_evidence_expiry)`）。

**`REAL` 模式预检响应增量结构**：

```json
{
  "preflight_id": "PRE-1024-R2",
  "decision_id": "DEC-1024-REAL-2",
  "task_id": "TASK-1024",
  "revision_id": "REV-1024-1",
  "run_id": "RUN-1024-3",
  "state_version": 18,
  "delivery_mode": "REAL",
  "ready": true,
  "binding_hash": "sha256:9c1e74f2...policy-v2.4",
  "approval_ttl_seconds": 86400,
  "expires_at": "2026-12-27T12:00:00Z",
  "no_auto_merge_notice": "平台仅推送分支并创建或更新 MR，不执行代码合并与生产发布。",
  "reused_checks_from_stop_or_expiry": false,
  "previous_delivery_context": {
    "previous_delivery_id": "DEL-1024-1",
    "reason": "ACCEPTANCE_REJECTED_RE_DELIVERY"
  },
  "checks_summary": {
    "automated_test": "PASS",
    "independent_review": "PASS",
    "optional_checks": "PASS",
    "quarantine_blocked": false,
    "owner_permissions_ok": true,
    "owner_acceptance_access_ok": true,
    "previous_mr_check_ok": true
  },
  "repositories": [
    {
      "repo_key": "shop-web",
      "action_kind": "UPDATE_MR",
      "re_delivery_branch": "UPDATE_OPEN_MR",
      "tested_commit": "b72e901",
      "source_branch": "orchestrail/task-1024-v1",
      "target_branch": "main",
      "frozen_target_head": "91de044",
      "previous_mr_ref": "!83",
      "previous_mr_state": "OPENED",
      "expected_source_head_sha": "a31f02c",
      "remote_source_head_sha": "a31f02c",
      "has_delivery_permission": true,
      "has_acceptance_access": true,
      "blocking_code": null
    },
    {
      "repo_key": "order-api",
      "action_kind": "CREATE_MR",
      "re_delivery_branch": "CREATE_AFTER_MERGED",
      "tested_commit": "e51d209",
      "source_branch": "orchestrail/task-1024-v1-r2",
      "target_branch": "main",
      "frozen_target_head": "7f3c812",
      "previous_mr_ref": "!42",
      "previous_mr_state": "MERGED",
      "expected_source_head_sha": null,
      "remote_source_head_sha": null,
      "has_delivery_permission": true,
      "has_acceptance_access": true,
      "blocking_code": null
    }
  ],
  "blocking_items": []
}
```

> **`re_delivery_branch` 完整枚举**：`INITIAL_CREATE` | `UPDATE_OPEN_MR` | `CREATE_AFTER_MERGED` | `CREATE_AFTER_CLOSED` | `BLOCKED_EXTERNAL_COMMITS` | `BLOCKED_UNKNOWN_OR_CONFLICT` | `REUSE_UNCHANGED_MR`。

### 2.2 本人一次确认整单真实交付：`POST /v2/decisions/{decision_id}/resolve`

复用统一待办裁决接口，新增 `decision_type = "DELIVERY_CONFIRM_REAL"`：

- **允许 `action`**：
  - `CONFIRM_REAL_DELIVERY`（必填 `payload: {"preflight_id": "...", "binding_hash": "..."}`）：在 PG 事务内校验本人归属、实时权限、`expected_state_version`、`expected_todo_version`、无紧急停用、`binding_hash` 与未超 24h 有效期；写入 `decisions.status = "RESOLVED"`，签发批准时间 `approved_at` 与 `expires_at`（≤24h），创建 `deliveries(mode="REAL", status="APPROVED_PENDING_EXEC")` 并返回 `{decision_id, resolution_id, delivery_id, status: "APPLIED", state_version, approved_at, expires_at, operation_id}`；
  - `RETURN_TO_FIX`（必填 `reason`）：结束本轮待办并回到修改修复流程（`V2-083`）；
  - `CANCEL_DELIVERY`（必填 `reason`）：取消本轮交付，撤销全入口旧待办并保留证据（`V2-052`/`S52`）。

### 2.3 确认后首次写入前停止：`POST /v2/tasks/{task_id}/deliveries/{delivery_id}/stop`

- **权限主体**：任务本人（必填 `Idempotency-Key`）。
- **请求体**：`{"expected_state_version": 19, "reason": "发现订单服务配置项需复核"}`。
- **服务端原子判定（`V2-053`、`S53`/`S54`）**：
  - 锁行核查该 `delivery_id` 下全部 `delivery_attempts`：
    - 若 **0 个仓库**发出过外部写入请求：标记 `deliveries.status = "STOPPED_BEFORE_WRITE"`、原批准作废并保留批准与停止记录，返回 `200 {"delivery_id", "status": "STOPPED_BEFORE_WRITE", "real_remote_writes": 0, "state_version", "operation_id"}`；后续条件未变可重新调用 `delivery-preflight` 沿用有效检查重新确认（`S55`）；
    - 若 **任一仓库**处于 `IN_FLIGHT`、`PUSHED`、`MR_VERIFIED` 或 `WRITE_UNKNOWN`：立即冻结全部未开始仓库，返回 **`409 STOP_REQUIRES_RECONCILIATION`**（附 `in_flight_or_written_repos[]`），绝不返回“首次写入前已停止”。

---

## 3. 逐仓受控真实交付、只读对账、部分交付与合并状态刷新（`F-30`~`F-33`）

### 3.1 执行逐仓真实交付 / 补交明确缺项：`POST /v2/tasks/{task_id}/deliveries/execute`

- **权限主体**：任务本人（必填 `Idempotency-Key`）。
- **请求体**：
```json
{
  "expected_state_version": 19,
  "decision_id": "DEC-1024-REAL-2",
  "preflight_id": "PRE-1024-R2",
  "binding_hash": "sha256:9c1e74f2...policy-v2.4",
  "resume_missing_only": false,
  "repo_keys": null
}
```
- **服务端逐仓硬不变量（每次远端写入前执行）**：
  1. 校验 `mode == "REAL"` 且存在有效 `DELIVERY_CONFIRM_REAL`；若存在任一未核实的 `WRITE_UNKNOWN` 仓库，立即拒绝并返回 `409 PARTIAL_DELIVERY_UNRECONCILED`；
  2. 每次对单仓发起 `push_branch` 或 `upsert_mr` 前，重核：**① `binding_hash` 精确一致**、**② 当前时间 `< decision.expires_at`（否则 `409 APPROVAL_EXPIRED_24H`）**、**③ 实时交付权有效（否则 `422 WRITE_GRANT_MISSING`）**、**④ 无紧急停用（否则 `422 EMERGENCY_HALT_ACTIVE`）**、**⑤ 远端目标分支 Head == `frozen_target_head`（否则 `409 TARGET_BRANCH_ADVANCED`）**、**⑥ 再交付场景下原开放 MR 源分支未出现他人提交（否则 `409 PREVIOUS_MR_EXTERNAL_COMMITS`）**；
  3. 写入前先落盘 `delivery_attempts(effect_type, effect_key, attempt_status="IN_FLIGHT")`；同一 `effect_key` 若已 `MR_VERIFIED` 直接幂等跳过（`real_remote_writes += 0`）；
  4. 调用内置 `BuiltinGitLabDeliveryService`（非强推 `git push --porcelain` + 临时 0700 `GIT_ASKPASS` + 内部 GitLab REST API，**零 Merge**）；
  5. 若推送或建 MR 超时/网络中断：标记该仓 `repo_status = "WRITE_UNKNOWN"`、立即 `break` 停止其余仓库写入、提交事务并返回 `202`/`422 DELIVERY_RESULT_UNKNOWN`（响应附已核实与未知仓库清单，绝不自动重试）；
  6. 当全部变更仓库均为 `MR_VERIFIED` / `REUSED_MR` / `PLANNED_NOOP` 且复核本人可访问全部 MR 后，自动置 `deliveries.can_enter_acceptance = true`，生成本人唯一待办 `ACCEPTANCE_DECIDE` 并启动/确认验收服务租约。

- **响应结构（`200` 全部核实，或 `202` 含部分完成/阻塞汇总）**：
```json
{
  "delivery_id": "DEL-1024-2",
  "mode": "REAL",
  "delivery_status": "ALL_VERIFIED",
  "real_remote_writes": 4,
  "can_enter_acceptance": true,
  "acceptance_decision_id": "DEC-1024-ACC-2",
  "state_version": 20,
  "repositories": [
    {
      "repo_key": "shop-web",
      "action_kind": "UPDATE_MR",
      "re_delivery_branch": "UPDATE_OPEN_MR",
      "tested_commit": "b72e901",
      "source_branch": "orchestrail/task-1024-v1",
      "target_branch": "main",
      "repo_status": "MR_VERIFIED",
      "mr_ref": "!83",
      "mr_url": "https://gitlab.internal/mall/shop-web/-/merge_requests/83",
      "previous_mr_ref": "!83",
      "merge_state": "OPENED",
      "observed_at": "2026-12-26T12:05:10Z",
      "real_remote_writes": 2
    }
  ],
  "operation_id": "op-20261226-exec-01"
}
```
> **`delivery_status` 枚举**：`APPROVED_PENDING_EXEC` | `IN_PROGRESS` | `ALL_VERIFIED` | `PAUSED_WRITE_UNKNOWN` | `PARTIAL_READY_FOR_DECISION` | `STOPPED_BEFORE_WRITE` | `PARTIAL_TERMINATED`。

### 3.2 逐仓只读远端对账：`POST /v2/tasks/{task_id}/deliveries/{delivery_id}/repos/{repo_key}/reconcile`

- **权限主体**：任务本人（必填 `Idempotency-Key`）。
- **请求体**：`{"expected_state_version": 20}`。
- **硬不变量**：**零远端写入（`real_remote_writes: 0`）**；只读查询内部 GitLab 分支与 MR 列表，按 `(project, repo, source_branch, target_branch, tested_commit_sha)` 精确比对：
  - `reconcile_outcome = "MR_VERIFIED"`：唯一匹配远端 MR，自动补记 `mr_ref`/`mr_url` 与观察记录；若全单已齐自动激活待用户验收；
  - `reconcile_outcome = "CONFIRMED_NOT_APPLIED"`：权威确认远端分支提交与 MR 均不存在且无在途锁，标记该仓可由本人发起仅补缺项；
  - `reconcile_outcome = "UNKNOWN_BLOCKED"`：多候选、提交哈希不匹配、缺权限或远端不可达，保持锁止并返回候选/错误摘要。
- **响应**：`{delivery_id, repo_key, reconcile_outcome, repo_status, mr_ref, mr_url, remote_head_sha, observed_at, real_remote_writes: 0, can_enter_acceptance, state_version, operation_id}`。

### 3.3 确认终止部分交付：`POST /v2/tasks/{task_id}/deliveries/{delivery_id}/terminate-partial`

- **权限主体**：任务本人（必填 `Idempotency-Key`）。
- **前置门禁**：必须先核清全部 `WRITE_UNKNOWN`（否则 `409 PARTIAL_DELIVERY_UNRECONCILED`）；**严禁自动关闭已建 MR 或删除远端分支**。
- **请求体**：
```json
{
  "expected_state_version": 21,
  "reason": "后端接口依赖外部表结构变更，需先线下协调",
  "acknowledged_legacy_mrs": [
    {"repo_key": "shop-web", "mr_ref": "!83"}
  ],
  "followup_plan": "人工在 GitLab 标记 shop-web !83 为 Draft，待表结构发布后另行交付"
}
```
- **响应**：`{delivery_id, delivery_status: "PARTIAL_TERMINATED", counts_as_success: false, can_enter_acceptance: false, legacy_mrs_preserved: [...], state_version, operation_id}`。

### 3.4 只读合并状态刷新：`POST /v2/tasks/{task_id}/deliveries/{delivery_id}/refresh-merge-status`

- **权限主体**：任务本人或授权只读（必填 `Idempotency-Key`）。
- **请求体**：`{"repo_keys": null}`（为空则刷新该交付下所有已核实 MR）。
- **响应**：追加写入 `delivery_observations`，返回逐仓 `{repo_key, mr_ref, merge_state: "OPENED"|"MERGED"|"CLOSED"|"UNKNOWN", observed_at, last_verified_at, refresh_succeeded, error_reason?}`；**远端请求失败时不返回 500 覆盖旧事实，而是保留 `last_verified_at` 并置 `refresh_succeeded: false`、`merge_state: "UNKNOWN"`**；合并状态变更绝不自动修改任务验收状态（`V2-019`/`S84`）。

---

## 4. 三合一验收工作区、24h 原版本重启、验收决定、重开与证据留存（`F-34`~`F-39`、`F-45`）

### 4.1 三合一验收工作区查询：`GET /v2/tasks/{task_id}/acceptance-workspace`

- **权限主体**：任务本人（实时核验归属与未撤权；他人访问 `403 OWNER_ONLY_FORBIDDEN`；撤权 `403 PERMISSION_REVOKED`）。
- **响应结构**：

```json
{
  "task_id": "TASK-1024",
  "revision_id": "REV-1024-1",
  "run_id": "RUN-1024-3",
  "delivery_id": "DEL-1024-2",
  "state_version": 20,
  "acceptance_decision_id": "DEC-1024-ACC-2",
  "acceptance_todo_version": 1,
  "can_submit_acceptance": true,
  "access_checks": {
    "preview_service_accessible": true,
    "test_report_accessible": true,
    "all_required_mrs_accessible": true,
    "missing_access_items": []
  },
  "preview_service": {
    "lease_id": "LEASE-1024-2",
    "status": "READY",
    "preview_path": "/preview/LEASE-1024-2/",
    "tested_commits_hash": "sha256:6b2e...",
    "snapshot_manifest_ref": "snap://run-1024-3/commits-6b2e",
    "ready_at": "2026-12-26T12:10:00Z",
    "expires_at": "2026-12-27T12:10:00Z",
    "remaining_seconds": 86100,
    "can_restart": false,
    "restore_unavailable_reason": null
  },
  "test_report_summary": {
    "latest_round_no": 2,
    "fix_rounds_used": 1,
    "fix_rounds_limit": 3,
    "outcome_category": "PASS",
    "ac_total": 3,
    "ac_passed": 3,
    "sanitized_all_clean": true
  },
  "repositories": [
    {
      "repo_key": "shop-web",
      "action_kind": "UPDATE_MR",
      "tested_commit": "b72e901",
      "mr_ref": "!83",
      "mr_url": "https://gitlab.internal/mall/shop-web/-/merge_requests/83",
      "merge_state": "OPENED",
      "observed_at": "2026-12-26T12:05:10Z",
      "owner_can_access_mr": true
    }
  ],
  "overdue_status": {
    "waiting_since": "2026-12-26T12:05:10Z",
    "days_elapsed": 0,
    "reminder_stage": "NONE",
    "is_overdue": false
  },
  "next_revision_draft": {
    "exists": false,
    "updated_at": null
  }
}
```
> 若任一 `owner_can_access_mr == false`，该仓库响应中 `mr_url` **强制置 `null`**（防泄露内部地址 `S30`），且 `can_submit_acceptance = false`。

### 4.2 验收服务按原受测版本重启：`POST /v2/tasks/{task_id}/acceptance-service/restart`

- **权限主体**：任务本人（实时校验访问权，必填 `Idempotency-Key`）。
- **请求体**：`{"expected_state_version": 20, "previous_lease_id": "LEASE-1024-2"}`。
- **服务端不变量（`V2-010`/`V2-089`、`S61`/`S62`）**：
  - 严格加载 `previous_lease.snapshot_manifest_ref` 与 `tested_commits_hash`，校验原执行节点在线、镜像/配置/测试数据快照完整可还原；任一缺失立即返回 **`422 SNAPSHOT_RESTORE_UNAVAILABLE`**，**绝不拉取目标分支最新提交替代，绝不重建 MR**；
  - 还原容器健康检查就绪后新建 `TestServiceLeaseRow`（写入新 `ready_at` 与 `expires_at = ready_at + 24h`），**保持 `waiting_since` 与 2/5/10 日逾期计数不变**；
  - 返回 `202`/`200 {lease_id, status: "PROVISIONING"|"READY", preview_path, tested_commits_hash, snapshot_manifest_ref, ready_at, expires_at, operation_id}`。

### 4.3 验收决定（通过 / 退回原版 / 放弃）：`POST /v2/decisions/{decision_id}/resolve`

复用统一待办裁决接口，新增 `decision_type = "ACCEPTANCE_DECIDE"`（确保多入口单待办与并发幂等 `V2-037`）：

| `action` | 必填 `payload` 与前置校验 | 服务端状态迁移与副作用 |
| --- | --- | --- |
| **`ACCEPT_PASS`** | `payload: {"acceptance_note"?: string}`；实时校验全部必要 MR 已核实（否则 `422 ACCEPTANCE_MR_NOT_VERIFIED`）且本人三项访问权全绿（否则 `403 ACCEPTANCE_ACCESS_MISSING`） | 记录验收通过结论，置 `tasks.closure_state = "COMPLETED"`，停用本轮验收服务释放容器，写入 `user_access_until = closed_at + 90d` 与 `audit_retain_until = closed_at + 365d`；**保留下一版草稿但不自动启动（`S74`）**，保留 MR 只读跟踪 |
| **`REJECT_RETURN`** | `payload: {"failed_ac_ids": ["A1"], "repro_steps": "...", "expected_behavior": "...", "actual_behavior": "...", "updated_testcases": [{"id", "ac_id", "title", "steps[]", "expected_result"}]}` | 停止本轮验收服务；**留在原需求版本（`revision_id` 不变，修复轮次继续累计 `V2-070`，保留下一版草稿）**，关联失败场景与变化用例，新建/续接修复执行，修复完成后须完整复测、重审与重新确认整单交付（`S31`） |
| **`ABANDON_ACCEPTANCE`** | `reason` 必填；`payload: {"acknowledged_legacy_mrs": [...], "followup_plan": "..."}`；校验无在途写入 | 停止本轮验收服务，标记 `closure_state = "ACCEPTANCE_ABANDONED"`，`counts_as_success = false`，保留已交付 MR 事实且不自动关闭外部 MR（`V2-094`） |

### 4.4 已完成 / 已取消任务重开：`POST /v2/tasks/{task_id}/reopen`

- **权限主体**：仅原任务创建人本人且**当前仍具该项目提单权**（否则 `403 REOPEN_PERMISSION_DENIED`），必填 `Idempotency-Key`。
- **请求体**：
```json
{
  "expected_state_version": 24,
  "reopen_mode": "FIX_ORIGINAL_REVISION",
  "reason": "线上复查发现从列表第二页精确查订单号漏单（属于 A1）",
  "unmerged_mr_dependency_ack": {
    "acknowledged": true,
    "strategy": "REBASE_ON_VERIFIED_BASE",
    "note": "已核实原 !83 尚未合并，本次修复沿用原任务分支核对基线"
  },
  "new_revision_goal": null,
  "new_acceptance_criteria": null
}
```
- **服务端不变量（`V2-095`、`S63`/`S75`）**：
  - 若原版存在尚未合并的 MR 且 `unmerged_mr_dependency_ack.acknowledged != true`，拒绝并返回 **`422 UNMERGED_MR_DEPENDENCY_REQUIRED`**；
  - 分别记录 `reopen_record`（保留原验收结论、证据与旧 MR 历史），不自动跳过权限复核——原版失效授权须重新申请；
  - `FIX_ORIGINAL_REVISION`（`S63`）：回到原 `revision_id` 补失败场景，**`fix_rounds_used` 继续累计不重置**；
  - `NEW_REVISION`（`S75`）：创建新 `TaskRevisionRow`（`revision_no + 1`），重新准入、冻结规则与申请授权，**不沿用旧版 `repo_write_grants`**。
- **响应**：`200 {task_id, reopen_id, reopen_mode, active_revision_id, revision_no, state_version, operation_id}`。

### 4.5 证据留存周期查询：`GET /v2/tasks/{task_id}/retention`

- **权限主体**：任务本人 / 授权审计人员。
- **响应**：`{task_id, closure_state, closed_at, user_access_until, user_access_expired, audit_retain_until, audit_hold, policy_source: "DEFAULT_90D_365D"|"PROJECT_OVERRIDE"}`。
- 当本人访问 `/v2/evidence/{artifact_id}` 且 `now > user_access_until` 时，返回 `403 EVIDENCE_RETENTION_EXPIRED`（审计人员在 `audit_retain_until` 内或 `audit_hold == true` 时仍可按审计只读接口查阅 `S86`）。

---

## 5. V2-3 增量 SSE 事件帧（无敏感正文硬约束）

延续 `GET /v2/tasks/{task_id}/events`（支持 `Last-Event-ID` 补读），新增两类轻量状态通知帧（**严禁携带**源码 Diff、凭据、未脱敏截图或无权 MR 地址）：

```text
id: del-1024-2-shop-web
event: delivery_repo_updated
data: {"task_id":"TASK-1024","delivery_id":"DEL-1024-2","repo_key":"shop-web","repo_status":"MR_VERIFIED","delivery_status":"IN_PROGRESS","state_version":20}

id: lease-1024-2
event: acceptance_lease_updated
data: {"task_id":"TASK-1024","lease_id":"LEASE-1024-2","status":"STOPPED_EXPIRED","ready_at":"2026-12-26T12:10:00Z","expires_at":"2026-12-27T12:10:00Z"}
```

收到上述帧后，前端按需刷新 `GET /v2/tasks/{task_id}` 或 `GET /v2/tasks/{task_id}/acceptance-workspace`；若同时收到 `permission_invalidated`（撤权）或 SSE 断线，安全保护优先级最高——立即遮蔽受限正文与隐藏 MR/预览地址并禁用全部提交按钮。

---

## 6. 前后端联调与兼容性检查表

1. **OpenAPI 2.3 单一来源**：后端完成 Wave 3A 后更新 `contracts/openapi.json`（`info.version = "2.3"`），前端据此重新生成 `frontend/src/api/` 类型；保留 V2-2 全部既有端点向后兼容。
2. **模拟与真实强分流回归**：`POST /v2/tasks/{task_id}/deliveries/simulate` 行为与响应常量（`mode: "SIMULATION"`, `real_remote_writes: 0`, `can_enter_acceptance: false`, `counts_as_success: false`）在 V2-3 **零改变**，数据库 `ck_delivery_mode_guard` 继续对 `mode='SIMULATION'` 强制锁死零写入。
3. **无 Merge / 无部署硬约束**：全量 `contracts/openapi.json` 路径与操作中严禁出现 `merge` 执行动作或 `deploy` 执行动作，仅允许 `refresh-merge-status` 只读观测。

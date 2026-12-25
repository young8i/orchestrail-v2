# Orchestrail V2 核心技术架构设计文档（RFC / Design Doc）

**状态**　Draft（二轮设计走查草案 · 待隔离实测与需求提出人签核） · 更新于 2026-12-25  
**关联文档**　[技术架构评审](../decisions/open-decisions.md) · [候选技术架构](technical-proposal.md) · [验证与试点计划](verification-plan.md) · [产品决策](../decisions/architecture-decisions.md) · [整合版 PRD](../product/orchestrail-v2-prd.md)

> **边界声明**：本 RFC 在[候选技术架构](technical-proposal.md)与首轮走查（`V2-002`、`V2-007`、`V2-013`）基础上，补齐其余 9 项技术议题（`V2-003` ~ `V2-012`）的工程设计、核心物理 Schema 草案、安全隔离机制、远端对账状态机与接口契约。**文中所有组件选型、DDL 与协议均为待验证草案，不替代已确认的产品规则，也不构成“已实测通过”的结论。**

---

## 1. 设计目标与工程不变量

无论最终选用哪套基础组件，V2 架构必须从数据结构与执行边界上强制保证以下 6 条工程不变量（对应 [V2-038](../decisions/architecture-decisions.md#v2-038) 试点止损红线）：

1. **单人归属与实时鉴权**：任务创建人即唯一负责人（[V2-102](../decisions/architecture-decisions.md#v2-102)）；任何读取、决定、恢复与远端写入都在服务端重查当前身份、归属与逐项材料权限，绝不信任客户端缓存状态。
2. **单任务单活动执行**：同一 `task_id` 跨全部需求版本同时最多存在 1 个活动 `Run`（可恢复的暂停、取消中、失联待核实均占名额）。
3. **范围确认与写授权双闸门**：确认方案/增补仓库前业务代码写入为 0；实际写入前必须同时满足“本人已确认该仓库”且“本需求版本持有有效写授权”。
4. **交付绑定强一致**：本人确认交付绑定精确的逐仓受测提交、目标分支与目标 Head、测试报告、独立审查结论与规则版本；任何一项变更或超时立即失效，绝不放行。
5. **外部写入先账本后执行、未知先对账**：推分支与建/改 MR 前先落盘幂等副作用键；超时或响应丢失时立即冻结后续写入，仅凭远端权威核对结果推进，绝不盲目重试或破坏性回滚。
6. **测试服务与证据物理分离、敏感原件物理隔离**：验收服务时钟独立于交付批准时钟；脱敏存疑原件落入独立隔离桶，普通入口不可见、不可下载、不可用作交付依据。

---

## 2. 核心物理数据模型草案（候选 PostgreSQL）

基于[关系与身份](technical-proposal.md#关系与身份)与首轮并发推演，以下给出控制面核心表结构与数据库级约束草案（确保关键不变量不依赖应用层自觉）：

| 表名 | 核心字段（精简） | 强约束与并发/安全保障 | 覆盖议题 |
| --- | --- | --- | --- |
| `tasks` | `id`, `org_id`, `project_id`, `owner_user_id`, `current_revision_id`, `active_run_id`, `state_version`, `closure_state` | `owner_user_id` 创建后只读；并发写统一 `WHERE id=$1 AND state_version=$expected` 原子递增；仅允许 1 个非终态 `active_run_id` | `V2-002`, `V2-013` |
| `task_revisions` | `id`, `task_id`, `revision_no`, `parent_revision_id`, `goal`, `acceptance_criteria_json`, `source_refs_json`, `pinned_policy_release_id`, `fix_rounds_used`, `fix_rounds_limit` | 需求目标提交后不可变；`pinned_policy_release_id` 在首次进入规划时一次性写入并锁定；`CHECK (fix_rounds_used <= fix_rounds_limit)` | `V2-003`, `V2-009`, `V2-013` |
| `task_runs` | `id`, `task_id`, `revision_id`, `run_no`, `node_id`, `workflow_exec_id`, `status`, `attempt_fence_token`, `last_event_seq`, `safe_stop_evidence_ref` | 部分唯一索引 `UNIQUE(task_id) WHERE status IN ('PLANNING','WAITING_PLAN','RUNNING','PAUSED','CANCELLING','STOP_UNKNOWN')` 强制单任务单活动 Run；`attempt_fence_token` 单调递增防旧执行续写 | `V2-005`, `V2-007`, `V2-013` |
| `plan_versions` | `id`, `run_id`, `plan_no`, `plan_artifact_ref`, `testcase_artifact_ref`, `repo_scope_json`, `repo_baselines_json`, `content_hash`, `status` | 同一 `run_id` 可追加多份 `plan_no`（支持首次确认前退回重拟 `S66` 与开测前仅补步骤 `S68`），保留完整历史 | `V2-007` |
| `decisions` | `id`, `org_id`, `task_id`, `revision_id`, `run_id`, `decision_type`, `owner_user_id`, `todo_version`, `target_ref`, `binding_hash`, `expires_at`, `status` | 所有入口共用同一 `decision.id`；更新待办内容递增 `todo_version`，旧窗口提交因 `todo_version` 或 `state_version` 不匹配返回 `409` | `V2-002`, `V2-007`, `V2-008` |
| `idempotency_operations` | `org_id`, `operation_id`, `actor_user_id`, `action`, `target_id`, `payload_hash`, `http_status`, `response_json` | `PRIMARY KEY (org_id, operation_id)`；同键同载荷返回既有回执，同键异载荷拒绝（`409`） | `V2-002`, `V2-013` |
| `outbox_commands` | `id`, `task_id`, `run_id`, `command_type`, `command_key`, `payload_json`, `dispatch_status`, `ack_receipt_json` | 与业务状态变更、审计日志在**同一本地事务**提交；投递器按 `command_key` 幂等投递给编排/执行端 | `V2-007`, `V2-013` |
| `repo_write_grants` | `id`, `task_id`, `revision_id`, `repo_key`, `grant_scope`, `source_ref`, `granted_at`, `expires_at`, `revoked_at` | 物理绑定 `revision_id`（结构上禁止跨需求版本沿用补充授权 `V2-045`）；写入前核对 `revoked_at IS NULL AND expires_at > now()` | `V2-004` |
| `fix_round_ledger` | `id`, `revision_id`, `run_id`, `round_no`, `trigger_source`, `first_write_at`, `repos_touched_json`, `outcome` | `UNIQUE(revision_id, round_no)`；仅在 Agent 首次实际改码前落账，同轮跨仓共享同一 `round_no` | `V2-009` |
| `test_service_leases` | `id`, `task_id`, `revision_id`, `run_id`, `tested_commits_hash`, `node_id`, `endpoint_token_hash`, `snapshot_manifest_ref`, `status`, `ready_at`, `expires_at` | 服务保留时钟（`ready_at + 24h`）与交付批准时钟完全分离；重启新建 lease 记录并强制引用同一 `tested_commits_hash` 与 `snapshot_manifest_ref` | `V2-010` |
| `artifacts` | `id`, `org_id`, `task_id`, `revision_id`, `run_id`, `kind`, `step_id`, `tested_commits_hash`, `storage_bucket`, `object_key`, `sha256`, `sanitization_status`, `user_access_until`, `audit_retain_until` | `sanitization_status IN ('CLEAN','QUARANTINED','REPLACED')`；普通查询强制拼接 `WHERE sanitization_status = 'CLEAN' AND user_access_until > now()` | `V2-011` |
| `deliveries` & `delivery_repositories` | `delivery_id`, `run_id`, `decision_id`, `mode`, `binding_hash`, `repo_key`, `action_kind`, `tested_commit`, `target_branch`, `target_head`, `previous_mr_ref`, `verified_mr_ref`, `repo_status` | `mode IN ('SIMULATION','REAL')` 强隔离；`action_kind IN ('CREATE_MR','UPDATE_MR','PLANNED_NOOP')`；每次变更绑定必须新建 `delivery_id` | `V2-006`, `V2-008`, `V2-012` |
| `delivery_attempts` & `delivery_observations` | `attempt_id`, `delivery_repo_id`, `effect_type`, `effect_key`, `attempt_status`, `remote_ref`, `observed_at`, `merge_state` | `UNIQUE(delivery_repo_id, effect_type, effect_key)`；远端观察仅追加写入，不覆写历史交付事实 | `V2-006`, `V2-012` |

---

## 3. 九项待评审议题详细工程设计（`V2-003` ~ `V2-012`）

> 首轮已走查的 `V2-002`、`V2-007`、`V2-013` 维持[首轮评审结论](../decisions/open-decisions.md#首轮技术架构评审结论)与上述物理约束；以下重点补全其余 9 项议题的候选对比与详细设计。

### 3.1 `V2-003` 流程发布与执行策略

- **核心问题**：如何在不中断在途任务的前提下发布流程与检查策略，并防止任何配置削弱平台必做项，同时明确是否需要引入独立编排工具（如 Julep）。
- **候选对比**：
  | 方案 | 机制 | 优势 | 风险 / 代价 |
  | --- | --- | --- | --- |
  | **A. 内嵌不可变 `WorkflowRelease` + `PolicyPack`（推荐优先）** | 在 V2 控制面内维护版本化注册表与静态编译校验器，由编排引擎（候选 Temporal）按冻结 `release_id` 确定性执行 | 与 V2 权限/审计/单人负责模型天然一致；零额外外置系统运维；编译期即可硬性拦截“关闭必做项” | 流程拓扑调整需发版注册新 Release，首版不支持可视化拖拽编排（符合 Non-goals） |
  | **B. 独立 Julep / 外部编排描述引擎（备选）** | 引入 Julep 定义多 Agent 任务流与策略 | 声明式 YAML 表达能力较强 | 需维护两套状态投影、版本冻结与权限边界；难以在外部引擎中强约束单人负责与实时撤权 |
- **详细机制**：
  1. **静态校验门禁**：发布新 `PolicyPack` 前由编译器校验：`automated_test`、`independent_review`、`owner_delivery_confirm`、`owner_acceptance` 四项必做门禁不可被移除或降级（覆盖 `S14`）；可选检查只允许从平台已注册目录中勾选。
  2. **规则版本冻结时机（`S64`/`S65`）**：任务在草稿和首次准入受阻期间动态展示项目最新 `PolicyPack`；一旦通过首次准入进入只读规划，将 `pinned_policy_release_id` 冻结写入 `task_revisions`，后续开发、复测、交付及验收退回均沿用该版本。
  3. **实时紧急停用旁路（`V2-098`）**：紧急停用记录在独立表 `emergency_halts(scope_type, scope_id, active, reason, actor_id)`，在每个可写阶段与远端写入前实时拦截；停用不修改任务的 `pinned_policy_release_id`。

### 3.2 `V2-004` 仓库授权与逐仓写入拦截

- **核心问题**：如何保证确认方案不等于获得写权限、补充授权不跨需求版本沿用、且仅联调仓库绝对不可写入（`S09` ~ `S11`、`S76` ~ `S80`）。
- **双层交集拦截模型**：
  ```text
  有效可写仓库集合 = 已确认仓库集合(confirmed_repos)
                  ∩ 本需求版本有效授权(repo_write_grants WHERE revision_id=当前版 AND 有效)
                  ∩ 实时外部仓库写权限(owner_user_id)
  ```
- **分层执行防线**：
  1. **控制面预检**：方案确认允许“先确认业务范围、后补足仓库权限”（`V2-044`），但下发开发/修复命令前必须逐仓计算上述交集；任一拟修改仓库不在交集内则暂停该仓写入并标明缺权原因。
  2. **工作区物理隔离**：执行节点准备 Worktree 时，仅对交集内仓库生成可写 Worktree；`仅联调` 仓库要么仅挂载只读镜像，要么仅暴露服务只读端点，不挂载本地可写源码目录。
  3. **运行期写入钩子与复核**：Agent 工具层（文件写入 / `git apply`）每次写入前核对目标路径归属仓库是否在当前 `attempt_manifest.writable_repos` 内；修复阶段涉及同仓新文件直接放行（`V2-067`、`S76`），涉及未确认仓库立刻拦截并转为“增补仓库待办”（`V2-043`、`S09`）。
  4. **撤权与跨版失效**：监听或写入前重查授权状态，授权撤销/过期即刻阻断该仓后续写入（`S11`）；新建 `TaskRevision` 时不复制旧版的 `repo_write_grants`（`S71`）。

### 3.3 `V2-005` 执行节点、工作区恢复与停写栅栏

- **核心问题**：如何在节点离线、暂停恢复、取消失联与本人接手代码时，杜绝双写冲突、静默换节点或丢失人工改动（`S12`、`S13`、`S43` ~ `S47`）。
- **候选对比**：
  | 方案 | 机制 | 优势 | 风险 / 代价 |
  | --- | --- | --- | --- |
  | **A. 能力匹配 + 原节点粘性绑定（推荐首版）** | 启动 Run 时按仓库路径/镜像/Ego 浏览器能力匹配在线节点并绑定 `node_id`；恢复优先原地核对原节点与工作区 | 零隐式文件丢失；工作区与本地服务状态可精确追溯；工程复杂度可控 | 原节点长期宕机时无法自动迁移，需安全结束原 Run 后重做（符合 V2-4 再评估节点池切换的里程碑规划） |
  | **B. 集中动态调度 + 跨节点热切换（延期至 V2-4）** | 每次步骤任意派发不同节点，通过远端对象存储同步工作区快照 | 节点弹性利用率高 | 需保证脏工作区、未提交改动、测试服务数据与旧节点停写栅栏 100% 原子一致，首版风险过高 |
- **双写互斥与停写栅栏（`S12`/`S13`/`S47`）**：
  1. 每次进入可写阶段由控制面签发递增的 `attempt_fence_token`；节点执行器在每个文件写入或命令启动前校验本地租约令牌与控制面最新令牌一致。
  2. **本人接手协议**：本人发起接手 → 控制面将 Run 状态置为 `STOPPING_AGENT_FOR_HANDOVER` 并撤销当前 `attempt_fence_token` → 节点确认所有 Agent 子进程退出、工作区无写锁并回传 `agent_stopped_checkpoint(base_diff_hash)` → 控制面切换为 `OWNER_HANDOVER` 允许本人修改。**未收到节点停写回执前禁止本人改码；本人未明确交还前 Agent 全单停写。**
  3. **交还核对**：本人交还后，节点计算 `git status` + `git diff` 摘要与基线冲突清单，连同人工改动一并纳入后续自动测试与独立审查。
  4. **失联取消安全结束（`S43`/`S44`）**：节点心跳丢失时，绝不因超时自动释放活动 Run 名额；必须满足“未发出外部写入请求”且采集到独立停机证明（容器销毁回执、宿主进程终止信号或获授权运维人工核实留据写入 `safe_stop_evidence_ref`），方可释放名额等待本人决定是否重做。

### 3.4 `V2-009` 测试故障三分类与跨仓自动修复精确计次

- **核心问题**：如何把“功能失败 / 环境中断 / 缺证据”精确分流，并确保默认 3 轮自动修复额度跨仓、跨执行、跨环节精确计数（`S15`、`S16`、`S48`、`S79`）。
- **三类结果判定规则**：
  | 判定结果 | 严格触发条件 | 自动处理 | 是否扣修复次数 |
  | --- | --- | --- | --- |
  | `FUNCTIONAL_FAILURE` | 测试服务健康检查通过 + Ego 浏览器会话正常完成步骤 + 可信断言/操作记录证明实际结果不符预期 | 保留失败场景与证据；查 `fix_rounds_used < 3` 时进入自动修复，修完对**完整提交组合**全量复测 | **是**（仅 Agent 开始实际改码时扣 1 次） |
  | `ENV_INTERRUPTED` | 服务未就绪、端口/依赖不可达、浏览器崩溃或结果无法判定 | 标为未完成；核实受测版本、数据状态与上次操作副作用后，**每轮同一中断最多自动重试 1 次**；仍失败则阻塞提示本人与运维 | **否** |
  | `EVIDENCE_INCOMPLETE` | 断言完成但缺必要截图/日志，或截图脱敏存疑被隔离 | 保持受测提交不变，自动补采合格材料；未补齐前禁止进入审查与交付确认 | **否** |
- **精确计次两阶段机制（防多扣/漏扣）**：
  1. **不扣场景**：首次开发实现、仅分析诊断、等待授权、环境恢复重试、复测、补采证据、本人人工改码、同一操作幂等重试均不写入 `fix_round_ledger`。
  2. **扣减原子点**：进入修复阶段后，仅当开发 Agent 通过写闸门发出**本轮首次实际代码文件写入**前，控制面在事务内插入 `fix_round_ledger(revision_id, round_no = fix_rounds_used + 1)` 并递增 `task_revisions.fix_rounds_used`；本轮内随后对前端、后端等多个仓库的多次修改全部绑定同一 `round_no`，只扣 1 次。
  3. **中止与耗尽**：已写入 `fix_round_ledger` 的轮次即使中途取消也不退回；重做、恢复、换节点不重置额度；第 3 轮修复后仍须完整复测，若仍失败则锁定自动改码通道，向有开发权限的本人开放接手修复，无权限则标明阻塞。

### 3.5 `V2-008` 独立审查隔离与交付确认强绑定

- **核心问题**：如何防止开发 Agent 自查冒充独立审查，并将本人的交付批准严密绑定到整单受测提交与检查依据（`S17`、`S18`、`S22`、`S25`、`S50`）。
- **审查隔离实现**：
  1. 注册独立的 `AgentProfile(role='INDEPENDENT_REVIEWER', mode='READ_ONLY')`，禁用全部写文件、写 Git 与执行业务变更命令的工具，使用独立上下文会话（不继承开发 Agent 对话历史）。
  2. 审查输入契约固定为类型化引用：`plan_artifact_ref` + `testcase_artifact_ref` + `full_multi_repo_diff_ref`（必须覆盖人工接手改动）+ `latest_test_report_ref`。
  3. 审查输出必须包含：`reviewer_identity`、`reviewed_commits_map`（逐仓精确 SHA）、`blocking_issues[]`、`advisory_notes[]`、`verdict IN ('PASS','CHANGES_REQUESTED','INCOMPLETE')`。任何 `blocking_issues` 非空或任一变更仓缺失提交核对（`S18`）均阻止生成交付待办。
  4. **异议复审（`S50`）**：本人对阻断项有异议时，提交结构化异议（附事实、用例、理由）触发独立审查 Agent 新一轮复审并保留历次意见，禁止人工强行改判 `PASS`。
- **交付批准强绑定（`binding_hash`）**：
  - 生成“待确认交付”待办前，服务端执行只读预检（核对全部变更仓交付权限 + 本人验收访问资格 + 必做/可选检查全通过 + 目标分支 Head 未漂移），计算整单 `binding_hash`：
    ```text
    binding_hash = SHA256(
      revision_id | pinned_policy_release_id |
      sorted[(repo_key, action_kind, tested_commit_sha, target_branch, frozen_target_head_sha)] |
      latest_test_report_sha256 | independent_review_pass_sha256 | optional_checks_digest
    )
    ```
  - 本人确认后默认有效期 `24h`（且不超过最先到期的仓库授权或证据有效期）；**每次远端写入前重算并比对 `binding_hash` 与当前时间**，任一提交、目标分支 Head（`V2-085`）或权限变化均立即判定批准失效并暂停写入。

### 3.6 `V2-010` 测试服务隔离与原版本重启

- **核心问题**：如何实现多任务并行测试服务隔离、仅本人可访问、服务到期仅停服不删证据，以及按原受测提交准确重启（`S01`、`S61`、`S62`）。
- **架构设计**：
  1. **沙箱与网络隔离**：每个活动测试服务以独立容器网络（`net-run-<run_id>`）运行在绑定的执行节点上，随机绑定本地回环端口，严禁直接暴露节点 IP/端口给外部网络。
  2. **本人鉴权代理入口**：受测业务系统统一通过平台验收网关 `/preview/{lease_id}/*` 访问；网关每次请求核验用户 Session == `task.owner_user_id` + 有效访问权限，撤权或他人访问立即返回 `403`（`S02`/`S04`）。
  3. **独立时钟与版本快照（`S61`/`S62`）**：
     - 全部必要 MR 核实且服务健康检查就绪时写入 `test_service_leases.ready_at`，设置 `expires_at = ready_at + 24h`（可配置）。
     - 到期定时任务只停止/回收计算容器并更新 `lease.status = 'STOPPED_EXPIRED'`，**保留 `snapshot_manifest_ref`（精确逐仓提交 SHA、镜像摘要、脱敏配置哈希、测试数据初始化脚本/快照引用）且不删除任何报告与截图证据**。
     - 本人发起重启时，核验访问权限后严格按 `snapshot_manifest_ref` 重建容器，就绪后写入新 `ready_at` 重新计 24h，**不重建 MR、不拉取目标分支最新代码**；若原节点离线或镜像/数据快照不可还原，直接返回阻塞并说明缺项。

### 3.7 `V2-011` 跨轮证据链、自动脱敏与隔离原件复查

- **核心问题**：如何关联首测、退回与复测证据，并在允许真实业务数据的前提下保证敏感信息零泄露（`S19`、`S20`、`S31`、`S86`）。
- **脱敏流水线与双桶物理隔离**：
  ```mermaid
  flowchart LR
    RAW["测试节点原始产物\n报告 / 截图 / 日志"] --> SCAN["自动脱敏与置信度扫描\n默认规则 + 项目补充规则"]
    SCAN -->|脱敏确认合格| CLEAN[("evidence-clean 合格桶\n本人 90d / 审计 365d")]
    SCAN -->|存疑 / 未脱敏| QUAR[("evidence-quarantine 隔离桶\n普通入口永久不可见")]
    QUAR --> RECAP["优先按原受测版本\n自动补采脱敏副本"]
    QUAR -->|确需人工排查| SEC["独立安全人员受限视图\n无下载/转发/no-store"]
    RECAP --> VERIFY["平台复查副本\n绑定 step_id + commits_hash"]
    SEC --> VERIFY
    VERIFY -->|合格| CLEAN
    VERIFY -->|仍不合格| BLOCK["阻塞交付"]
  ```
- **关键安全约束**：
  1. **默认脱敏规则集**：内置订单号、手机号、身份证/银行卡/支付标识、地址、Token/Cookie/Authorization 头与账号凭据正则+OCR 遮罩；项目可在配置层只增不减地追加敏感字段规则。
  2. **跨轮关联主键**：每份 `Artifact` 强制记录 `(task_id, revision_id, run_id, round_no, ac_id, step_id, tested_commits_hash)`，使得用户与审计员可沿同一 `ac_id` 完整回溯首次失败 → 修复复测 → 验收退回 → 再次复测的逐轮证据链。
  3. **访问头与清理策略（`S86`）**：脱敏材料经控制面短期签名或鉴权流式转发，响应头强制 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`、`Content-Security-Policy: default-src 'none'; img-src 'self'`；结案满 90 天关闭本人普通访问，满 365 天（且无未决审计标记 `audit_hold = false`）执行归档清理并保留清理审计日志；隔离原件在副本核验通过或任务正式终止后按期销毁。

### 3.8 `V2-006` 内置受控 Git 推送、内部 GitLab 适配与远端对账（2026-12-25 方向已签核）

- **核心决定（2026-12-25 需求提出人确认）**：**不再依赖外部 `internal_gitlab` MCP 进程**，直接在 Orchestrail V2 后端交付服务中内置受控 Git 推送（受控 Git CLI）与内部 GitLab REST API 集成（创建、更新与核实 MR），严格维持本人一次确认整单交付、逐仓幂等副作用账本、未知先对账以及不执行代码合并与生产发布（[V2-019](../decisions/architecture-decisions.md#v2-019)）。
- **端口抽象与模拟硬隔离**：
  - 定义统一交付端口 `GitDeliveryPort`（`preflight_repo`, `push_branch`, `upsert_mr`, `reconcile_repo`, `fetch_mr_observation`）。
  - 模拟模式路由至内置 `DryRunDeliveryAdapter`：类实现上不注入任何 HTTP 客户端、Git 远端凭据或网络出口，输出带 `mode='SIMULATION'` 的模拟报告，确保真实远端写入物理上为 0，且状态机禁止 `mode='SIMULATION'` 的记录转换至 `WAITING_ACCEPTANCE` 或计入成功指标。
  - 真实模式路由至内置 `InternalGitLabDeliveryService`：由 V2 交付服务直接调用本地受控 Git CLI 执行非强推 `git push`（通过临时进程级 `GIT_ASKPASS` / `http.extraHeader` 注入受控凭据，**严禁将凭据写入 `.git/config`、环境变量快照、工作区文件、日志或暴露给 Agent**），并通过内部 GitLab REST API 完成 MR 创建/更新、只读对账与合并状态刷新。
- **逐仓幂等写入与对账协议**：
  1. **稳定副作用键**：
     - Push 键：`push:{delivery_id}:{repo_key}:{tested_commit_sha}`
     - MR 键：`mr:{delivery_id}:{repo_key}:{source_branch}:{target_branch}:{tested_commit_sha}`
  2. **执行前复核**：每次调用内置推送或 GitLab API 前，重查 `binding_hash`、批准未过期、本人交付权有效、无紧急停用、且远端目标分支 Head 与冻结值一致（若目标分支前进按 `V2-085` 立即中止写入）。
  3. **超时/未知状态机（`S26`/`S27`）**：
     - 调用发出前将 `delivery_attempts` 记为 `IN_FLIGHT`；若响应丢失或超时，记为 `UNKNOWN` 并**立即暂停整单其余仓库写入**。
     - 对账调用 `reconcile_repo` 直接通过内置 GitLab REST API 按 `(project, repo, source_branch, target_branch, tested_commit_sha)` 只读查询远端：
       - **唯一精确匹配**：直接补记 `VERIFIED` 与远端 MR 标识，无需本人重新确认；
       - **权威证明远端不存在（分支与 MR 均无记录且无在途锁）**：标记 `CONFIRMED_NOT_APPLIED`，待故障排除、批准仍有效且由本人确认后仅补该缺项（`S58`）；
       - **多候选 / 提交不匹配 / 缺权限 / 远端不可达**：保持 `UNKNOWN_BLOCKED`，严禁自动重发、删分支或关闭已成功的其他仓库 MR（`S59`）。
  4. **只读合并跟踪（`S83`/`S84`）**：经平台内置 Webhook 验签入口或用户打开/刷新页面时触发只读 GitLab API 查询，追加写入 `delivery_observations`（记录 `observed_at` 与 `merge_state`）；刷新失败保留上次核实时间并标明当前未知；远端合并绝不自动将任务置为“已验收”。

### 3.9 `V2-012` 验收退回再交付与原 MR 关联状态机

- **核心问题**：验收退回（`S31`/`S60`/`S63`）后重新交付时，多仓原 MR 可能分别处于开放、已合并、关闭未合并或已被他人提交污染等不同状态，如何逐仓安全处理且不覆盖他人改动？
- **逐仓再交付决策表**：

| 原 MR 远端实时状态 | 分支归属与他人提交核对 | 新批准后的交付动作 | 关联记录要求 |
| --- | --- | --- | --- |
| **开放（`opened`）** | 目标分支未变 + 源分支归属本任务 + `remote_head == last_delivered_sha`（无他人新提交） | 推送本轮受测提交并**更新原 MR**（`UPDATE_MR`） | 保留原 MR 链接，追加新提交与新批准绑定记录 |
| **已合并（`merged`）** | 已合入目标分支 | 基于实际合入结果构建修复基线；使用新源分支**另建关联 MR**（`CREATE_MR`） | 新 MR 关联 `previous_mr_ref`，描述注明承接原 MR |
| **关闭未合并（`closed`）** | 原变更未进入目标分支 | 核对缺失变更后使用新源分支**另建关联 MR**（`CREATE_MR`），**严禁自动重开原 MR** | 保留旧 MR 关闭状态，记录新旧 MR 关联关系 |
| **开放但含他人提交 / 目标变更 / 状态未知** | `remote_head != last_delivered_sha` 或冲突或无法核实 | **立即暂停并阻塞**，提示本人核对差异与选择处理方案，绝不强推或覆盖他人提交 | 留存远端差异快照与阻塞原因 |
| **本轮该仓无新增改动** | 原 MR 已满足要求且基线有效 | 不重复推送，保留原 MR 依据 | 展示沿用说明，与有新改动的仓库一并整体验收 |

---

## 4. 增补控制面 API 与统一错误码草案

在[候选接口](technical-proposal.md#面向产品的候选接口)基础上，补齐上述 9 项议题所需的控制面接口草案（所有写接口必带 `Idempotency-Key` / `operation_id`，修改状态必带 `expected_state_version`）：

| 接口（候选路径） | 权限主体 | 用途 | 关键约束 |
| --- | --- | --- | --- |
| `POST /v2/tasks/{id}/handover/request` | 任务本人（需写权限） | 请求本人接手代码 | 触发节点撤销 `attempt_fence_token`；收到停写回执前不解锁 |
| `POST /v2/tasks/{id}/handover/return` | 任务本人 | 交还代码并触发差异核对 | 节点回报人工 Diff 与冲突清单，强制纳入后续测试与审查 |
| `POST /v2/tasks/{id}/runs/{run_id}/safe-stop-verify` | 获授权运维人员 | 提交失联执行安全结束证明（`V2-057`） | 必须附独立终止证据与“无外部写入”核验；仅解除阻塞，不自动重做 |
| `POST /v2/tasks/{id}/acceptance-service/restart` | 任务本人（需访问权） | 按原受测提交重启已停验收服务（`V2-010`） | 严格读取 `snapshot_manifest_ref`，禁止替换为最新分支，不重建 MR |
| `GET /v2/quarantine/{artifact_id}` / `POST .../verify-copy` | 独立安全人员（另行授权） | 受限查看隔离原件 / 提交复查合格副本（`V2-011`） | 拒绝本人与本轮开发者；响应强制 `no-store`；合格副本须绑定 `step_id` 与提交 |
| `POST /v2/projects/{id}/policy-packs` | 项目检查配置人员 | 发布项目可选自动检查规则（`V2-003`） | 编译器拦截削弱必做项；仅对尚未首次进入规划的任务生效 |
| `POST /v2/admin/emergency-halts` | 项目/平台授权管理人员 | 触发或解除紧急停用（`V2-098`） | 即时阻断受影响写入；不改写已冻结的 `pinned_policy_release_id` |

**统一语义错误码（前端据此渲染精确阻塞态，不依赖自由文本匹配）**：
- `403 OWNER_ONLY_FORBIDDEN`（他人直达/尝试代办 `S02`）
- `403 PERMISSION_REVOKED`（撤权即刻阻断 `S04`/`S11`）
- `409 STALE_STATE_VERSION` / `409 STALE_TODO_VERSION`（双窗口并发或旧页面提交 `S08`/`S52`）
- `409 IDEMPOTENCY_PAYLOAD_MISMATCH`（同操作键不同载荷）
- `409 ACTIVE_RUN_CONFLICT`（同任务已有活动 Run `S06`/`S69`）
- `409 APPROVAL_BINDING_INVALIDATED`（提交/目标分支变更或批准超 24h `S25`/`S57`）
- `422 QUARANTINE_EVIDENCE_BLOCKED`（脱敏未通过阻塞交付 `S20`）
- `422 DELIVERY_RESULT_UNKNOWN`（远端写入未知，需先对账禁止重试 `S26`/`S27`）
- `428 SOFT_BUDGET_APPROVAL_REQUIRED`（触发软预算限额 `S33`）

---

## 5. 候选基础组件选型推荐矩阵（待 V2-0 / V2-2 实测签核）

| 技术域 | 首选候选（推荐优先验证） | 备选方案 | 关键验证门槛 | 挂靠里程碑 |
| --- | --- | --- | --- | --- |
| 业务数据库与事务账本 | **PostgreSQL 16+**（部分唯一索引 + 乐观锁 + Outbox） | MySQL 8 | 验证并发条件更新、部分唯一索引与 Outbox 原子性 | `V2-1` 前 |
| 持久化编排引擎 | **Temporal**（确定性 Workflow + Activity + 租约） | 自研状态机 + 任务队列 | 对照独立预确认与 Run 内持久等待的重启恢复成本 | `V2-0` / `V2-2` 前 |
| 不可变证据与隔离存储 | **MinIO / S3 兼容对象存储**（物理双桶 `clean` / `quarantine`） | 本地加密存储卷 | 验证双桶权限硬隔离、短期签名与按期清理策略 | `V2-2` 前 |
| 失效通知与时间线续传 | **SSE（Server-Sent Events）+ 权威快照重读** | WebSocket | 验证撤权后失效通知延迟、断线禁用提交与 `Last-Event-ID` 补读 | `V2-1` 前 |
| 代码托管与交付引擎 | **V2 内置受控 Git CLI 推送 + 内部 GitLab REST API**（已确认取消外部 MCP 依赖，凭据由交付服务受控注入） | 通用 Git Remote + 可插拔 MR 适配器（远期扩展） | 验证内置推送凭据隔离、幂等对账、响应丢失核实与 Webhook 只读刷新 | `V2-3` 前（架构已签核） |
| 沙箱与验收测试服务 | **Docker 容器隔离网络 + 平台鉴权反代** | 独立虚拟机 / K8s Namespace | 验证双任务并发端口隔离、本人独占访问与按原提交重启 | `V2-2` / `V2-3` 前 |

---

## 6. 风险与未决项

1. **所有选型均尚未取得真实环境实测证据**：本 RFC 为二轮书面设计方案，必须按[技术验证与试点计划](verification-plan.md#分阶段取得证据)依次在隔离环境跑通实测用例并写入[评审记录](../decisions/open-decisions.md#评审记录)，经需求提出人确认后方可冻结。
2. **Ego 浏览器与受测数据初始化快照的还原度（`V2-010`）**：当验收服务停服 48 小时后本人请求重启，若被测系统依赖共享外部测试库状态，如何保证“必要数据可还原”需要在首轮真实项目接入前明确边界（不可还原时按规则直接阻塞，不静默使用脏环境）。
3. **脱敏误报/漏报平衡（`V2-011`）**：首版对图片截图的敏感文字识别（OCR + 规则）存在一定算力延迟与漏检风险，建议在 `V2-2` 隔离环境用含真实格式脱敏样本实测漏检率与补采耗时。

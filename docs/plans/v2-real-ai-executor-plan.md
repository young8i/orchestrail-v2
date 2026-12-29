# Orchestrail V2 真实 AI 执行器接入实施计划

**版本**　v1.3（2026-12-29 已合入 `mn01` 真实 Engineer 试点收口 · 基线 `b2504ac`） · 更新于 2026-12-29  
**关联文档**　[实施状态](../../IMPLEMENTATION_STATE.md) · [文档目录](../README.md) · [产品决策](../decisions/architecture-decisions.md) · [技术架构评审](../decisions/open-decisions.md) · [核心架构 RFC](../architecture/rfc-core-design.md) · [V1 复用参考图](../references/v1-reuse-map.md) · [真实 AI 体验与增量界面规范](../design/v2-real-ai-ux-ui-spec.md) · [真实 AI API 与错误码契约](../architecture/api-contract-real-ai-executor.md)

> **定位与基线声明**：本计划承接最新本地 `main`（后端/契约基线 `79171c8`，含 R3-03 前端工作台升级 `ed8ef44`），在不依赖公司内网凭据（内网 GitLab / OIDC / Docker 宿主）的前提下，将当前确定性演示脚本升级为**可插拔的真实 AI 执行层**，在内置双仓演示应用（`sandbox_demo/order-api` + `sandbox_demo/shop-web`）中跑通**真 AI 规划 → 本人确认 → 真 AI 受控改码 → 自动测试/复测 → 真 AI 独立只读审查 → 预检交付**端到端受控研发闭环。**默认执行器保持 `deterministic`**，确保离线 CI 与既有测试 **0 跳过、零外部密钥依赖**。
>
> **2026-12-27 合入基线声明**：前后端已按序完成开发并通过隔离集成验收，于 2026-12-27 经 `--ff-only` 全量合入本地 `main`（完整保留 `539c04b -> e1efc69 (Backend eff7daa) -> bf5f2c5 (Frontend 29ce54c)` 合并历史）。全量复验通过：**后端 173/173（含 PG16 迁移 `0005_real_ai_executor`）+ 前端 109/109 Vitest + 18/18 契约 E2E + 6/6 合并态真实后端 E2E、0 条 >500 kB 构建告警、`openai_compat` 与 `cli_agent` 双驱动演练通过，零外部写入、零密钥泄露**（详见[第 7 节](#7-2026-12-27-全量合入基线与验收记录)）。
>
> **2026-12-29 `mn01` 真实 Engineer 试点收口声明**：经主人授权，已先后合入 `young8i/mn01-engineer-access`（`51fdd8d` → `094bf36`）与 `young8i/mn01-engineer-197`（`0aa0c0e` → `b2504ac`），后端 **321/321**（含 PG 16.16）、前端 **112/112**、生产构建与 OpenAPI 0 diff 全通过；`mn01` 内网工作台 `https://10.68.30.30:28443/` 已上线并跑通一次真实 Engineer CLI 双仓模拟交付闭环（详见[第 8 节](#8-2026-12-29-mn01-真实-engineer-试点收口与诚实边界)，含严格诚实边界声明）。

---

## 1. 阶段定位、代码接缝核实结论与外部可见变化

### 1.1 代码与架构接缝只读摸底结论

基于当前仓库源码的只读核实，现有执行链路与安全护栏已具备清晰的模块边界，接入真实 AI 执行器的精确接缝如下：

| 链路环节 / 护栏 | 仓库精确锚点（已核实存在） | 现有实现机制与状态落库结构 | 接入真实 AI 后的改造要点 |
| --- | --- | --- | --- |
| **只读规划（PLAN）** | `src/orchestrail_v2/api/outbox.py` (`_dispatch`) → `src/orchestrail_v2/api/plans.py` (`local_plan`) | `_dispatch` 在数据库事务内直接调用 `local_plan(db, t, run, cmd)`，机械映射 `TaskRevisionRow.acceptance_criteria_json` 生成 `PlanVersionRow(snapshot)` 并创建 `DecisionRow(PLAN_CONFIRM)`，推进 `run.status = "WAITING_PLAN"` | **严禁在 DB 长事务内执行 AI 网络/进程调用**；改为「读快照释放事务 → 事务外调用 `PlannerProfile` → 原子复核 `run.status == "PLANNING"` / 无紧急停用 / 权限未撤后落盘 `PlanVersionRow` 与费用账本」 |
| **受控改码（DEV / FIX / RETURNING）** | `src/orchestrail_v2/api/worker.py` (`ExecutionWorkflow` / `Activities`) → `src/orchestrail_v2/api/engine.py` (`pending`, `advance`, `step`, `implement`) + `src/orchestrail_v2/api/lab.py` (`prepare`, `tree`, `commit`, `workspace_hash`) | `step()` 锁行校验后进入 `implement()`，当前按硬编码正则把 `sandbox_demo` 中的 `pending` 改为 `paid`，并写入 `Execution.data`（`commits`, `heads`, `manual`, `charged`） | 将硬编码替换抽离为 `AIExecutorPort.execute_coding()`；AI 在事务外针对授权交集仓生成受控补丁或在隔离 staging 工作区改码，**写入目标 Worktree 前强制复核 `guard(token)`、路径白名单与无符号链接逃逸** |
| **自动测试（TEST）** | `src/orchestrail_v2/api/test_activity.py` (`test_step`) + `src/orchestrail_v2/api/lab.py` (`serve`, `probe`, `ego_probe`, `FILES`) | 通过 `engine.files(r.id, d["commits"])` 仅读取已提交文件，由 `lab.serve` 启动回环/Docker 服务并由 Playwright/Ego 浏览器验证；当前 `lab.FILES` 固定为 `{"order-api": "order.json", "shop-web": "index.html"}` | 保留确定性测试与脱敏截图验证不变，增强 `test_step` 将结构化失败详情（AC ID、预期/实际值、受测提交 SHA、脱敏摘要）传给真 AI `CoderProfile` 的 `FIX` 轮次作为精确诊断输入 |
| **独立只读审查（REVIEW）** | `src/orchestrail_v2/api/engine.py` (`step` → `independent_review` → `optional_checks`) | `independent_review(plan, cases, diffs, report, manual, objections)` 为纯函数，无工作区句柄；当前仅按 `"TODO"/"FIXME"/"new file mode"` 关键字判阻断，结果写入 `Execution.data["reviews"]` | 接入 `AIExecutorPort.execute_review()`；独立只读会话输入完整方案文本、测试用例、含人工改动在内的逐仓 `git diff`、最新脱敏测试报告与异议列表，输出严格 JSON Schema，**并用程序硬核验 `reviewed_commits_map == tested_commits_map` 与 `manual ⊆ diffs`**，防止模型漏审或幻觉放行 |
| **停写栅栏（`attempt_fence_token`）** | `src/orchestrail_v2/persistence/models.py` (`TaskRunRow.attempt_fence_token`) + `api/execution.py` (`request_handover`, `return_handover`, `operations`) + `api/engine.py` (`guard`) | 本人接手、交还、暂停、取消均原子递增 `r.attempt_fence_token += 1`；`guard()` 用 `db.refresh(r, with_for_update=True)` 校验令牌一致、`RUNNING`、节点在线与无紧急停用 | 每次 AI 改码调用前快照 `fence_token`；AI 返回补丁后、写入磁盘前、以及 `lab.commit()` 前三次复核 `guard()`；若期间发生接手/取消/紧急停用，立即丢弃未落盘补丁并返回 `409 AI_FENCE_REJECTED`（零磁盘写入、零修复扣次） |
| **逐仓写授权交集（`repo_write_grants`）** | `models.py` (`RepoWriteGrantRow`) + `api/engine.py` (`writable`, `rights`) + `api/execution.py` (`grant`) | `writable()` 计算 `有效 RepoWriteGrantRow(绑定 revision_id) ∩ x.data["keys"] ∩ project.admission["write"] ∩ repos(p) ∩ lab.FILES` 五重交集 | `CoderProfile` 的上下文与写入路径白名单严格限定于 `writable()` 交集；`mall-gateway` 等 `INTEGRATION_ONLY` 仓库仅提供只读接口摘要，物理禁止挂载可写目录 |
| **三轮修复计次（`fix_round_ledger`）** | `models.py` (`FixRoundRow`, `TaskRevisionRow.fix_rounds_used`, `CHECK round_no BETWEEN 1 AND 3`) + `api/engine.py` (`implement`) | 在 `FIX` 阶段首次实际改码前原子插入 `FixRoundRow` 并递增 `fix_rounds_used`，同轮跨仓共享同一 `ledger` 只扣 1 次 | **严格维持“先通过 Schema/安全/栅栏校验、即将首次写盘前才落账 `FixRoundRow`”**；模型超时、限流（429）、服务不可达、输出 Schema 校验失败或栅栏拒绝一律在写盘前拦截，**绝对不扣减 3 轮自动修复次数**（符合 [V2-071](../decisions/architecture-decisions.md#v2-071)） |
| **软/硬预算拦截** | `api/governance.py` (`limits`, `POST /v2/admin/budget-overrides`) + `api/tasks.py` (`missing`, `start`) + `models.py` (`BudgetOverrideRow`) | 当前仅在准入时静态比较 `project.admission` 的 `estimated_cost` 与 `soft_limit`/`hard_limit`，超软限返回 `428 SOFT_BUDGET_APPROVAL_REQUIRED`，超硬限返回 `422 ADMISSION_BLOCKED(hard_budget)` | 新增真实 AI 费用流水表/运行期累计统计（`ai_usage_ledger` 或 `Execution.data["ai_usage"]` + 独立账本表），在每次 AI 调用前执行实时预算检查：超软限暂停并复走 `428`/单次额度审批，超硬限触发 `422 AI_BUDGET_HARD_LIMIT_EXCEEDED` 硬熔断且不可绕过（[V2-097](../decisions/architecture-decisions.md#v2-097)） |
| **脱敏双桶隔离（`V2-011`）** | `api/lab.py` (`SENSITIVE`, `blob`) + `api/evidence.py` + `infra/review.py` + `infra/storage.py` | 测试原始产物经 `lab.SENSITIVE` 扫描分流至 `evidence-clean` / `evidence-quarantine`，响应强制 `no-store` 与 CSP 沙箱 | 扩展统一脱敏器 `ai/redaction.py`：复用 `lab.SENSITIVE` 并叠加 API Key（`sk-*`/`Bearer`/`x-api-key`/`glpat-*`）、DSN 与环境变量密钥正则，在提示词构造、脱敏步骤摘要落库、错误详情与日志输出四处强制清洗，严禁凭据进入 DB、SSE 或审计日志 |
| **基础设施就绪探针** | `src/orchestrail_v2/infra/preflight.py` (`InfraCheck`, `InfraComponents`, `PROBES`, `dashboard`) + `api/auth.py` (`GET /v2/admin/infra-readiness`) + `frontend/src/api/infraReadiness.ts` + `AdminInfraReadinessPanel.tsx` | 当前检查 `gitlab`/`docker`/`minio`/`temporal`/`oidc` 5 项，仅返回白名单字段（`status`, `mode`, `checked_at`, `summary`） | 补齐第 6 项只读脱敏探针 `components.ai_executor`：报告当前驱动形态、模型配置就绪度与轻量连通性，**零返回 API Key、Auth Header 或带凭据网关地址** |

> **V1 复用参考核对（按 [v1-reuse-map.md](../references/v1-reuse-map.md) 规则）**：参考 V1 固定提交 `e450d1ce9235c5ecd7eb1efe1c78c3a41a8de0ef` 中 `packages/coding-agent-executor`（`ports.py` / `executor.py`）的“统一执行端口 + 只读 Review 独立会话隔离”设计思路；**V2 改造与删除部分**：删除 V1 与特定 SDK 耦合的单层 Run 模型假设，重新基于 V2 的 `Task → TaskRevision → Run` 三层模型、`attempt_fence_token`、`repo_write_grants(revision_id)` 与 `fix_round_ledger` 重建纯 V2 `AIExecutorPort`。

### 1.2 外部可见变化（前后对比）

| 能力维度 | 当前现状（基线 `79171c8` / `ed8ef44`） | 接入真实 AI 执行器后用户可见变化 |
| --- | --- | --- |
| **执行器切换与离线兼容** | 全部任务固定运行硬编码脚本（`local_plan` / `pending→paid` / 关键字审查），无驱动概念 | 默认仍为 `deterministic`（离线测试 0 密钥、0 变更）；配置环境启用真实驱动后，规划/改码/审查实时调用真实 LLM 或受控本地 CLI Agent，界面清晰标明当前驱动类型与模型名 |
| **规划与改码过程透明** | 仅显示粗粒度阶段名（`PLANNING`/`DEVELOP`/`FIX`/`REVIEW`），无步骤摘要与成本反馈 | 任务详情展示「AI 执行进度卡」：实时可见驱动形态、角色 Profile（只读规划 / 受控改码 / 独立审查）、模型名、脱敏步骤摘要与累计 Token / 预估费用（USD） |
| **预算与异常可恢复性** | 预算仅在准入时静态拦截；执行层无模型限流、超时或输出校验失败恢复态 | 实时消耗条对接软预算审批与硬预算熔断；遇限流（429）、超时、上游不可用或输出 Schema 校验失败时展示明确可恢复引导，**明确告知“未扣除 3 轮自动修复次数”**并支持安全重试 |
| **独立审查可信度** | 审查仅检查 `TODO`/`FIXME`/`new file mode`，无法理解业务逻辑与验收条件 | 独立只读审查员在新会话中对照方案、AC、完整多仓 diff（含人工改动）与测试证据输出结构化审查意见，支持按角色配置异构模型并继续支持结构化异议复审 |
| **管理中心运维可见性** | `GET /v2/admin/infra-readiness` 仅含 5 项基础设施探针 | 管理中心基础设施就绪度表格新增 `ai_executor` 脱敏行，管理员可一键确认当前 AI 执行器模式与连通状态且零密钥暴露 |

---

## 2. 可插拔真实 AI 执行器架构设计

### 2.1 分层端口与严格三 Profile 隔离

新增独立模块目录 `src/orchestrail_v2/ai/`（严禁将驱动实现堆叠进 `api/engine.py` 或 `api/plans.py`，严格遵守单文件 ≤ 500 行红线）：

```mermaid
flowchart TB
  subgraph ControlPlane["V2 控制面与执行引擎（api/plans.py · api/engine.py）"]
    OUTBOX["PLAN 调度\n事务外调用 + CAS 落库"]
    STEP["DEVELOP / FIX / RETURNING 调度\nguard(fence_token) + writable 交集"]
    REV["REVIEW 调度\n全量 diff + 报告 + 人工改动"]
    BUDGET["实时预算守卫\n软限暂停 / 硬限熔断"]
    REDACT["统一脱敏扫描器\nai/redaction.py"]
  end

  subgraph Port["统一执行端口（ai/port.py）"]
    P_PLAN["PlannerProfile\n严格只读 · 结构化方案与用例 JSON"]
    P_CODE["CoderProfile\n受控 Worktree 改码 · 禁 push / 禁越权"]
    P_REV["ReviewerProfile\n严格只读 · 独立全新会话 · 结构化审查 JSON"]
  end

  subgraph Drivers["可插拔驱动实现（ai/drivers/）"]
    D0["DeterministicDriver\n默认离线基线（0 外部依赖）"]
    D1["OpenAICompatDriver\nOpenAI 兼容 HTTP API（支持按角色配模型）"]
    D2["CliAgentDriver\n受控本地 CLI Agent（Codex / Claude Code）"]
  end

  OUTBOX --> BUDGET --> P_PLAN
  STEP --> BUDGET --> P_CODE
  REV --> BUDGET --> P_REV

  P_PLAN --> REDACT
  P_CODE --> REDACT
  P_REV --> REDACT

  REDACT --> D0
  REDACT --> D1
  REDACT --> D2
```

#### 三类 Role Profile 硬隔离矩阵

| 属性 | `PLANNER`（只读规划） | `CODER`（受控改码） | `INDEPENDENT_REVIEWER`（独立审查） |
| --- | --- | --- | --- |
| **允许触发阶段** | `PLANNING`（含首次确认前 `REJECT_REPLAN` 重拟） | `DEVELOP`、`FIX`、`RETURNING` | `REVIEW`（含 `CHANGES_REQUESTED` 异议复审） |
| **文件系统权限** | **严格只读**（仅接收核定基线仓库文件摘要与任务目标/AC；业务代码写入硬断言 `== 0`） | **受控可写**：仅限 `writable()` 计算出的授权交集仓库路径；`INTEGRATION_ONLY` 仓库（如 `mall-gateway`）物理不可写 | **严格只读**：零工作区句柄、零写入工具、零命令执行权；仅接收脱敏文本上下文与全量 `git diff` |
| **上下文与会话隔离** | 独立规划会话（不读写其他任务上下文） | 读取已批准 `PlanVersion`、目标文件及测试失败摘要；**不继承审查员内部私有提示** | **强独立全新会话**：严禁复用 `CODER` 的 `session_id` / `conversation_id` / 历史消息；强制注入完整 `diffs`（含 `manual` 人工改动） |
| **Git / 网络护栏** | 禁止任何 Git 写命令与业务外网调用 | **严禁 `git push` / `git remote add` / 修改 `.git` / 创建符号链接 / 越出目标 Worktree**；写入前复核 `attempt_fence_token` 与紧急停用 | 禁止任何 Git 写操作或代码修改；严禁自行调用交付或验收接口 |
| **结构化输出契约** | `PlanOutput` JSON（`plan_summary`, `repo_changes[]`, `testcases[]` 覆盖全部 AC ID，校验失败拒绝落库） | `CodeChangeOutput` JSON（OpenAI 驱动返回受控文件补丁/全量内容；CLI 驱动产出隔离工作区变更并经路径/符号链接/无 remote 审计后提交） | `ReviewOutput` JSON（`verdict`, `reviewed_commits_map`, `covers_manual_changes`, `blocking_issues[]`, `advisory_notes[]`, `objection_resolutions[]`） |
| **程序级二次硬校验** | 校验 `testcases` 覆盖 `TaskRevision` 全部 `ac_id` 且 ID 唯一；无敏感凭据 | 校验改动路径 `⊆ writable_repos`、无 `..` 与符号链接、无 `git remote`、写入前后 `guard(fence_token)` 全通过；`FIX` 阶段有实际改动才写入 `fix_round_ledger` | 程序硬核验 `set(reviewed_commits_map) == set(tested_commits_map)` 且 `manual ⊆ diffs`；若 `blocking_issues` 非空则强制 `verdict != "PASS"` |

### 2.2 两类真实驱动形态对比与工程规划

| 对比维度 | 形态一：OpenAI 兼容 HTTP API 驱动（`openai_compat`） | 形态二：受控本地 CLI Agent 驱动（`cli_agent`，如 Codex / Claude Code） |
| --- | --- | --- |
| **适配场景** | 主流云端或企业内网 OpenAI-compatible 网关（支持 `/v1/chat/completions` + JSON Schema `response_format`） | 开发者本机或受控执行节点已安装的本地 CLI Agent（无直接 API 网关但有受控 CLI 运行环境） |
| **角色模型隔离** | 天然支持按角色独立配置 `ORCHESTRAIL_AI_PLANNER_MODEL` / `CODER_MODEL` / `REVIEWER_MODEL`（甚至不同网关端点） | 可通过不同 CLI 命令/参数（如 `--model`、`--profile`）配置独立模型与只读参数（如禁止写入工具标志） |
| **沙箱与写入安全** | **确定性最高**：模型仅输出结构化 JSON 补丁，由 Orchestrail 引擎校验路径、栅栏与授权后再落盘，**模型自身零 shell 权限** | **须叠加进程级强隔离**：仅传白名单环境变量（剥离 `ORCHESTRAIL_*` 平台密钥、GitLab Token、DB URL），在独立临时 staging worktree 运行（`GIT_ALLOW_PROTOCOL=""`、`core.hooksPath=/dev/null`、禁 remote），运行结束由引擎审计 diff 后在 `guard(fence_token)` 保护下应用回主 Worktree |
| **Token 与成本统计** | 直接解析响应体 `usage.prompt_tokens` / `completion_tokens` + 可配置单价表精确计算 `cost_usd` | 优先解析 CLI 结构化 JSON 输出（如 `--output-format json`）中的 `usage` 字段；无法获取时标记 `cost_estimated: true` 并按字符数保守估算后受同样硬预算护栏约束 |
| **超时与取消控制** | 使用 `httpx` 连接/读取超时 + 定期轮询 `attempt_fence_token` / 取消信号中止请求 | 使用独立进程组 `subprocess.Popen(start_new_session=True)`，超时或收到停写栅栏变更立即 `SIGKILL` 整组进程并清理 staging 目录 |
| **凭据安全** | API Key 仅通过运行时环境变量注入（`ORCHESTRAIL_AI_API_KEY` 或分角色 Key），**零落盘、零进 DB、零进日志、零进 API 响应** | 凭据仅在子进程最小所需环境中传递且不写入工作区文件或命令行参数（禁止把 Key 拼进 argv，防止 `ps` 泄露） |
| **推荐定位** | **已拍板（A1 · 2026-12-27）· 主驱动**：轻量、跨平台、易做离线 Wiremock 契约测试、确定性补丁审计最彻底、Token/费用精确 | **已拍板（A1 · 2026-12-27）· 受控本地适配驱动**：与 `openai_compat` 组成双驱动可切换架构，默认保留 `deterministic` 离线确定性桩，运行时可按配置与角色自由切换 |

> **混合配置支持（`hybrid` 模式）**：若启用双驱动，支持按角色分别指定驱动（例如 `PLANNER`/`REVIEWER` 走轻快精确的 `openai_compat`，`CODER` 走 `cli_agent` 或同样走 `openai_compat`），对外统一由 `AIExecutorPort` 屏蔽差异。

### 2.3 事务外执行、预算守卫、重试降级与自动脱敏策略

#### 1. 事务外执行与停写栅栏三步协议（解决长耗时锁表问题）

现有 `local_plan()` 和 `implement()` 均在 `with factory.begin() as db:` 事务内同步完成。真实 AI 调用耗时 `5s~120s`，必须改为三阶段非阻塞锁协议：

1. **Stage A（短事务认领）**：读取任务/方案/工作区只读快照、当前 `attempt_fence_token`、冻结策略与累计预算，确认无紧急停用/未撤权/未超预算，记录“调用开始”脱敏步骤摘要（`status: "RUNNING"`），**提交并释放 DB 锁**。
2. **Stage B（事务外受控调用）**：执行 `AIExecutorPort` 调用（带硬超时、取消/栅栏心跳检查、输出脱敏与 Schema 校验）；若超时、限流、上游不可用或 Schema 校验失败，按 §2.3.3 分类处理，**绝不写入业务代码**。
3. **Stage C（短事务 CAS 落盘）**：重新开启事务锁行，先落账本次调用的真实 Token 与 `cost_usd`（即使后续栅栏拒绝，已发生的真实推理成本仍须记账）；再强制复核 `guard(token)`（`attempt_fence_token` 未变、未取消/接手、未紧急停用、授权仍有效）；全部通过后方可将 `PlanVersion` / 经过校验的补丁（`FIX` 首次写盘前原子写入 `FixRoundRow`）/ `Review` 写入 DB 与 Worktree；若复核失败则丢弃结果并记为 `AI_FENCE_REJECTED`。

#### 2. 真实 Token / 费用统计对接软预算审批与硬预算熔断

- **费用账本（SSOT）**：新增持久化表 `ai_usage_ledger`（字段：`id`, `org_id`, `task_id`, `revision_id`, `run_id`, `role_profile`, `driver_mode`, `model_id`, `prompt_tokens`, `completion_tokens`, `total_tokens`, `cost_usd NUMERIC(12,6)`, `cost_estimated BOOLEAN`, `status`, `error_code`, `duration_ms`, `created_at`），并汇总投影至 `Execution.data["ai_execution"]`。
- **单价配置**：支持通过 JSON 配置文件或环境变量配置模型每百万 Token 输入/输出单价（未配置单价的自定义模型按保守默认单价估算并标记 `cost_estimated: true`）。
- **双闸门拦截**：
  1. **准入前静态估算（兼容既有 `428`）**：沿用 `tasks.missing()` 逻辑；真实 AI 模式下若未手工设定 `project.admission.estimated_cost`，按默认单次任务保守估算值参与准入检查。
  2. **运行中动态守卫（每次 AI 调用前执行）**：计算 `spent_usd = SUM(ai_usage_ledger.cost_usd WHERE revision_id = 当前版)` 与单次调用预估增量 `next_est_usd`：
     - 若 `spent_usd + next_est_usd > hard_limit` → **立即硬熔断**，置执行阶段为 `AI_BUDGET_BLOCKED`（或 `UNRESOLVED_FAILURE` + `last_ai_error.code = "AI_BUDGET_HARD_LIMIT_EXCEEDED"`），不可通过单次审批绕过（[V2-097](../decisions/architecture-decisions.md#v2-097)），本人仅可接手人工改码或失败结案；
     - 若 `spent_usd + next_est_usd > soft_limit + valid_override_amount` → **暂停自动推进**（不扣修复轮次），记录 `AI_SOFT_BUDGET_PAUSED`，前端展示软预算消耗条与 `428 SOFT_BUDGET_APPROVAL_REQUIRED` 引导，复用既有 `POST /v2/admin/budget-overrides` 审批单次追加额度，获批后由本人显式确认继续（不静默恢复）。

#### 3. 错误分类、重试退避与“是否扣减 3 轮修复次数”硬边界

| 异常类别 | 语义错误码 | 自动重试策略 | 是否扣减 3 轮修复次数 | 恢复路径 |
| --- | --- | --- | --- | --- |
| **上游限流（HTTP 429）** | `AI_PROVIDER_RATE_LIMITED` | 遵循 `Retry-After` 指数退避，单步最多自动重试 **2 次**（受单步总超时封顶）；仍失败则暂停等待本人重试 | **否（0 次）** | 保留全部已有进度与工作区，本人点击 `[重试当前 AI 步骤]` 原地继续 |
| **服务不可达 / 网络超时 / 5xx** | `AI_PROVIDER_UNAVAILABLE` | 退避自动重试 **1 次**；仍不可达则进入可恢复阻塞态 | **否（0 次）** | 提示检查模型网关或切换备用模型/等待恢复后点击重试，或转本人接手 |
| **结构化输出 Schema 校验失败** | `AI_OUTPUT_SCHEMA_INVALID` | 自动附带脱敏校验错误反馈重问 **1 次**；仍不合法则拒绝落盘并进入可恢复阻塞态 | **否（0 次）** | 绝不把非法文本写入代码或方案；允许本人重试、退回调整提示目标或人工接手 |
| **停写栅栏 / 取消 / 接手冲突** | `AI_FENCE_REJECTED` | **不重试**；立即丢弃未落盘补丁 | **否（0 次）** | 正常响应本人接手/取消/停用指令，保证零双写 |
| **硬预算上限熔断** | `AI_BUDGET_HARD_LIMIT_EXCEEDED` | **不重试、不可绕过** | **否（0 次）** | 锁止后续 AI 调用；保留已有工作区，允许有开发权的本人接手完成或失败结案 |
| **真实功能改码后测试失败** | `FUNCTIONAL_FAILURE`（既有） | 进入下一轮 `FIX`（上限 3 轮） | **是（首次实际改码写盘前原子扣 1 次）** | 严格沿用 [V2-070](../decisions/architecture-decisions.md#v2-070)/[V2-071](../decisions/architecture-decisions.md#v2-071) 既有规则，3/3 耗尽转本人接手 |

#### 4. 日志、提示词与追踪步骤自动脱敏（防密钥泄露）

- 新建 `src/orchestrail_v2/ai/redaction.py`：
  - 合并既有 `lab.SENSITIVE` 业务敏感模式（手机号/订单号/身份证/银行卡/地址/Cookie/Authorization/Password）与凭据专项模式（`sk-[A-Za-z0-9_-]{12,}`、`sk-ant-[A-Za-z0-9_-]{12,}`、`glpat-[A-Za-z0-9_-]{6,}`、`Bearer\s+...`、`x-api-key`、含密码的 `http(s)://user:pass@` 与 `postgresql://` DSN）；
  - **四重脱敏关卡**：① 出站提示词预检（剥离所有系统环境变量与凭据，仅传任务目标、AC 与授权仓代码片段）；② 落库 `sanitized_trace_steps` 强制清洗并限长（单步摘要 ≤ 240 字符，每 Run 仅保留最近 50 条白名单结构化步骤）；③ 异常错误 `details` 仅允许白名单脱敏字段，严禁透传上游 HTTP 原始响应体或 CLI 原始 stderr；④ 独立 `evidence-quarantine` 规则继续兜底测试截图与日志。

#### 5. `infra.preflight` 与 `GET /v2/admin/infra-readiness` 补齐 `ai_executor` 脱敏探针

- 在 `src/orchestrail_v2/infra/preflight.py` 中：
  - `InfraComponents` 新增向后兼容字段 `ai_executor: InfraCheck`；
  - `PROBES` 新增 `"ai_executor"` 探针：
    - 当 `ORCHESTRAIL_AI_EXECUTOR` 未设置或为 `deterministic`：`status = "READY"`、`mode = "DETERMINISTIC"`、`summary = "确定性离线执行器就绪（零外部密钥依赖）"`；
    - 当配置为 `openai_compat`：校验 `ORCHESTRAIL_AI_BASE_URL` 与 API Key 环境变量存在（缺失报 `NOT_CONFIGURED`），发起轻量只读 `/models` 或鉴权探测（超时 ≤ 5s），通则报 `READY`（`summary` 仅展示脱敏模型列表如 `planner=gpt-4.1 / coder=gpt-4.1 / reviewer=claude-sonnet-4-5`），鉴权/策略失败报 `DEGRADED`，超时/不可达报 `UNREACHABLE`；
    - 当配置为 `cli_agent`：校验受控白名单可执行文件存在、版本探测通过与沙箱参数合法（缺失报 `NOT_CONFIGURED`，异常报 `DEGRADED`）；
    - **硬断言**：探针返回值与日志永不包含任何 API Key、Token、Header 原文或完整带凭据 URL。

---

## 3. 内置双仓演示应用真 AI 端到端闭环适配说明

当前内置演示应用（`sandbox_demo/`）包含两个独立仓库：
- `order-api/order.json`：初始内容 `{"status":"pending"}`
- `shop-web/index.html`：初始内容 `<!doctype html><meta charset="utf-8"><title>Shop</title><h1>Order</h1><output>pending</output>`

为确保真 AI 执行器既能在内置双仓应用中**零外部内网依赖**跑通全闭环，又不破坏既有确定性测试：
1. **默认兼容 `sandbox_demo` 验收断言**：当任务目标要求把订单状态从 `pending` 更新为 `paid`（或扩展页面渲染/接口字段）时，真 AI `Planner` 基于两仓真实模板内容生成结构化方案与覆盖全部 AC 的测试用例；本人确认方案并授予两仓写权后，真 AI `Coder` 生成真实有效的双仓补丁写入 Worktree 并提交；`test_step` 启动 `lab.serve` + Playwright 真实浏览器验证 `/api/order` 与 `/` 的 `<output>` 文本并产出脱敏截图；真 AI `Independent Reviewer` 在独立只读会话审查两仓完整 `git diff`（含可选人工接手改动）与测试证据后输出 `PASS`；最终进入预检与本地模拟/本地 bare-Git 真实交付闭环。
2. **负向闭环实测覆盖**：在实测脚本中同步验证「故意给出触发测试失败的初始约束 → 触发真 AI 第 1/3 轮自动修复并复测通过」「在 Worktree 留 `TODO` 或未覆盖人工改动触发真 AI 独立审查 `CHANGES_REQUESTED` → 异议复审或修复重审」「触发限流/超时故障注入断言 `fix_rounds_used` 未增加」「超硬预算熔断停止调用」。

---

## 4. 前后端分工、目录防冲突边界与合并顺序

### 4.1 目录隔离与契约单一来源（SSOT）

| 角色 | 允许修改与新建路径 | 严禁触碰路径 | 契约同步约定 |
| --- | --- | --- | --- |
| **产品与架构（PM，本分支）** | `docs/plans/v2-real-ai-executor-plan.md`、`docs/design/v2-real-ai-ux-ui-spec.md`、`docs/architecture/api-contract-real-ai-executor.md`、`docs/README.md` | `src/**`、`tests/**`、`frontend/**`、`deploy/**`、`contracts/**`、`migrations/**` | 以上 3 份文档为本主线开工前唯一规格基准 |
| **后端开发（Wave AI-BE）** | `src/orchestrail_v2/ai/**`（新建）、`src/orchestrail_v2/api/`（`plans.py`, `engine.py`, `outbox.py`, `execution.py`, `execution_reads.py`, `errors.py`, `events.py`, `schemas.py`, `wave2_types.py`, `auth.py`, `contract.py`）、`src/orchestrail_v2/infra/preflight.py`、`src/orchestrail_v2/persistence/models.py`、`migrations/versions/0005_real_ai_executor.py`、`contracts/openapi.json`、`tests/test_ai_executor*.py`、`scripts/verify_real_ai_e2e.py`、`deploy/.env.pilot.example` | `frontend/**`、`docs/decisions/architecture-decisions.md` | 完成后重新导出 `contracts/openapi.json`（保持 100% 向后兼容）；单文件严格 ≤ 500 行 |
| **前端开发（Wave AI-FE）** | `frontend/src/api/`（`infraReadiness.ts`, `errorCatalog.ts`, `wave2Types.ts`, `types.ts`, `client.ts`）、`frontend/src/components/`（新建 `AIExecutionProgressCard.tsx`、`AIBudgetAndRecoveryBanner.tsx`，增量更新 `AdminInfraReadinessPanel.tsx`、`IndependentReviewPanel.tsx`、`ExecutionControlPanel.tsx`）、`frontend/src/views/TaskDetailView.tsx`、`frontend/src/sse/taskEventStream.ts`、`frontend/src/__tests__/realAiExecutor.test.tsx`、`frontend/e2e/` | `src/**`、`migrations/**`、`tests/**`、`contracts/openapi.json` | 仅消费 `contracts/openapi.json` 与 `api-contract-real-ai-executor.md` 契约，单组件 ≤ 400 行，严格遵循 `DESIGN.md`（v0.1） |

### 4.2 拆包与依赖拓扑

```mermaid
flowchart LR
  SPEC["本批次规格定稿（已合入 main）\n计划 + UX/UI + API 契约"] --> DEC{"主人拍板 A1–A3\n（2026-12-27 已拍板全采推荐方案）"}
  DEC --> BE1["BE-1: ai/ 端口 + 脱敏 + 费用账本迁移 0005\n+ DeterministicDriver 回归兼容"]
  BE1 --> BE2["BE-2: OpenAICompatDriver / CliAgentDriver\n+ 事务外三步协议 + 预算/重试守卫"]
  BE2 --> BE3["BE-3: preflight ai_executor 探针\n+ API/SSE 扩展 + 导出 openapi.json\n+ 离线契约测试 + 真 AI 双仓实测脚本"]
  BE3 --> FE1["FE-1: 同步契约类型与错误码\n+ AI 执行进度卡 + 预算消耗条与异常引导\n+ AdminInfraReadinessPanel 第 6 行"]
  FE1 --> GATE["全量门禁验收\n离线 CI 零跳过 + 真密钥双仓 E2E 闭环 + 双视口 A11y"]
```

### 4.3 本期明确不做（严禁范围蔓延）

1. 不修改公司内网 GitLab / OIDC / Docker / MinIO 实联排期（Wave 3B 第二步继续按需独立推进）；
2. 不向普通用户开放自由聊天窗口或绕过「方案确认 → 授权交集 → 测试 → 独立审查 → 整单交付确认」闸门的快捷模式；
3. 不允许 AI 执行器直接调用 `git push`、创建/合并 MR、操作生产环境或读取 `evidence-quarantine` 隔离原件；
4. 不把任何 API Key 或模型凭据持久化进数据库、Git 仓库、`localStorage` 或前端接口载荷。

---

## 5. 分层验证策略与门禁验收清单

### 5.1 四层验证矩阵与控频红线

| 层级 | 触发时机 | 后端验证命令 | 前端验证命令 | 控频红线 |
| --- | --- | --- | --- | --- |
| **L0 静态检查** | 每次代码改动后 | `uv run ruff check src tests` + OpenAPI 兼容 diff 校验 + 相对链接校验 | `npm --prefix frontend run typecheck` | 秒级检查，可高频运行 |
| **L1 局部快测（离线）** | 单模块完成后 | `uv run pytest tests/test_ai_executor_unit.py -q`（使用进程内 Mock HTTP / Fake CLI，0 外网依赖） | `npm --prefix frontend test -- realAiExecutor` | 开发期严禁反复跑全量或消耗真实模型额度 |
| **L2 离线契约与故障注入集成** | BE / FE 收口前 | `uv run pytest tests/test_ai_executor_contract.py -q`（验证 429 限流不扣修复次、超时不扣次、非法 JSON 拒落盘、停写栅栏 `AI_FENCE_REJECTED` 零写盘、软预算 428 / 硬预算熔断、密钥脱敏扫描、`infra-readiness` 6 组件） | Playwright 契约 E2E（覆盖进度卡、预算条、限流/硬预算/Schema 异常引导、管理员 `ai_executor` 行 + `1440×900` / `390×844` 截图） | 每波收口集中运行一次 |
| **L3 合并全量门禁 + 真密钥双仓实测** | 合入主干前 | ① 默认 `deterministic` 模式下全量 `uv run pytest -v`（**确保既有 135+ 后端测试 0 跳过全绿**）；② 配置真实密钥运行实测脚本 `uv run python scripts/verify_real_ai_e2e.py` 在内置 `order-api` + `shop-web` 跑通真 AI 规划→改码→自动测试→独立审查→预检闭环并输出脱敏证据 JSON | `npm --prefix frontend run build`（维持 0 条 >500 kB 告警）+ 全量 `92+` Vitest + 全量 Playwright E2E + 双视口键盘 A11y 检查 | 真密钥 E2E 脚本仅在 L3 验收或显式手动触发运行，受内置硬预算上限保护（如单次验证上限 `$1.00`） |

### 5.2 门禁退出核验清单（2026-12-27 全部核验通过 · 已合入本地 `main` `bf5f2c5`）

- [x] **离线零回归**：未配置任何 AI 密钥时，默认 `ORCHESTRAIL_AI_EXECUTOR=deterministic`，全量 **173/173 后端测试（含本地 PG16 与 Alembic `0001_wave0`~`0005_real_ai_executor` 迁移升级/降级/回升复验）+ 109/109 前端 Vitest + 18/18 契约 E2E + 6/6 合并态真实后端 E2E** 100% 通过且 **0 跳过**、**0 条 >500 kB 构建告警**；既有 `contracts/openapi.json` V2-1 ~ V2-3 契约 100% 向后兼容。
- [x] **三 Profile 物理隔离**：自动化测试证明 `PLANNER` 与 `INDEPENDENT_REVIEWER` 业务代码写入为 `0`；`INDEPENDENT_REVIEWER` 会话上下文不含 `CODER` 历史且强制校验覆盖含人工改动在内的全量 `tested_commits_map`；`CODER` 无法写入 `mall-gateway`（仅联调仓）或未授权仓，无法创建符号链接或 `git remote`。
- [x] **停写栅栏与计次红线**：故障注入证明 AI 改码返回瞬间若 `attempt_fence_token` 已递增（接手/取消/紧急停用），引擎立即丢弃补丁返回 `AI_FENCE_REJECTED` 且工作区零改动；429 限流、超时、服务不可用与非法 JSON 输出全部验证 `fix_rounds_used` 增量严格为 `0`。
- [x] **预算与脱敏红线**：运行期超软预算触发可恢复暂停并可通过 `POST /v2/admin/budget-overrides` 单次放行；超硬预算触发 `AI_BUDGET_HARD_LIMIT_EXCEEDED` 且不可绕过；全量扫描 DB、API 响应、SSE 帧、`GET /v2/admin/infra-readiness` 与测试日志确认 **0 外部写入、0 条明文 API Key / Token / 敏感隐私泄露**。
- [x] **真 AI 双驱动闭环实测通过**：`openai_compat` 与 `cli_agent` 双驱动演练全部通过（覆盖规划 → 确认 → 受控改码 → 自动测试 → 独立只读审查 → 预检闭环与异常恢复路径），且零外部写入、零密钥泄露。

---

<a id="6-开工前待主人拍板的-3-个核心决策a1a3"></a>

## 6. 真实 AI 执行器前置核心决策（A1–A3 · 2026-12-27 主人已拍板）

> **2026-12-27 主人已正式拍板真实 AI 执行器全部 3 项前置决策（A1–A3 均采用推荐方案 A）**，授权合入规格文档并立即按第 4 节拆包与 `BE → FE` 顺序派发前后端开发。

| 编号 | 决策议题 | 状态 | 拍板结论（锁定推荐方案 A） | 备选方案与取舍对比 |
| --- | --- | --- | --- | --- |
| **A1** | **首批接入的真实执行器驱动形态** | **2026-12-27 主人已拍板** | **选项 A（已锁定）：双驱动可切换架构**，同时支持 `openai_compat`（标准 OpenAI 兼容 HTTP API 主驱动）与 `cli_agent`（受控本地命令行代理驱动），默认保留 `deterministic` 离线确定性桩，运行时可按配置与角色自由切换（含按角色混配） | **选项 B**：仅接入 `openai_compat` HTTP API 驱动（最快交付、补丁审计最纯粹，暂不支持本地 CLI Agent）。<br>**选项 C**：仅接入本地 `cli_agent`（如 Codex / Claude Code，免单独配 API 网关，但隔离/Token 统计与 CI 仿真复杂度更高）。 |
| **A2** | **独立审查模型隔离策略（`V2-025`）** | **2026-12-27 主人已拍板** | **选项 A（已锁定）：强制全新独立只读会话（硬门槛）**，并默认支持按角色配置独立审查模型 `ORCHESTRAIL_AI_REVIEWER_MODEL`（未单独配置异构模型时显式标注“同模型独立会话”） | **选项 B**：硬性强制异构模型（要求 `REVIEWER_MODEL != CODER_MODEL`，否则阻断审查）——异构审查质量最高，但在只持有单一模型 Key 的环境下无法开箱即用。<br>**选项 C**：仅要求同模型独立会话，暂不暴露分角色模型配置。 |
| **A3** | **单任务默认超时与软/硬预算护栏参数，及是否立即派发开发** | **2026-12-27 主人已拍板** | **选项 A（已锁定）：单步默认超时规划 `60s` / 改码 `120s` / 审查 `90s`，单任务默认软预算 `$1.00` / 硬预算 `$3.00`（可项目级 `admission` 覆盖）**；拍板后立即合入规格文档并按 `BE → FE` 顺序派发前后端开发 | **选项 B**：采用更保守试点护栏（软预算 `$0.50` / 硬预算 `$1.50`，单步 `90s`），同样立即派发开发。<br>**选项 C**：先合入本批次规划与契约文档，暂缓派发前后端开发等待另行指令。 |

---

## 7. 2026-12-27 全量合入基线与验收记录

| 维度 | 合入提交 / 验证项 | 结果 |
| --- | --- | --- |
| **有序合并历史** | `539c04b -> e1efc69 (Backend eff7daa) -> bf5f2c5 (Frontend 29ce54c)` 经 `git merge --ff-only bf5f2c5` 合入本地 `main` | 已合入（未 push 远端） |
| **后端全量回归** | `uv sync --locked && uv lock --check && uv run ruff check src tests && uv run pytest -qs`（含本地 PG16 与 Alembic 迁移 `0001_wave0`~`0005_real_ai_executor`） | **173/173 全绿（0 跳过）** |
| **前端全量与 E2E** | `npm ci && npm run typecheck && npm run build && npm test` + 契约 E2E + 合并态真实后端 E2E | **109/109 Vitest + 18/18 契约 E2E + 6/6 合并态真实后端 E2E，0 条 >500 kB 构建告警** |
| **双驱动演练与安全红线** | `openai_compat` + `cli_agent` 双驱动闭环演练；默认 `deterministic` 零密钥回归；脱敏与写入审计 | **双驱动演练全部通过，零外部写入、零密钥泄露** |

---

## 8. 2026-12-29 `mn01` 真实 Engineer 试点收口与诚实边界

| 维度 | 收口事实与实测证据 | 结果 |
| --- | --- | --- |
| **主线合入基线** | 经主人授权依次 `--no-ff` 合入 `young8i/mn01-engineer-access`（`51fdd8d` → `094bf36`）与 `young8i/mn01-engineer-197`（`0aa0c0e` → `b2504ac`） | 已合入本地 `main` 并推送至 `github/main` |
| **全量回归验收** | 后端 `uv sync --locked` / `uv lock --check` / `ruff` / OpenAPI 比对 / 全量 `pytest`（含 PG 16.16）；前端 `npm ci` / `typecheck` / `build` / `vitest` | **后端 321/321（含 PG 16.16）、前端 112/112、生产构建（0 条 >500 kB chunk 告警）与 OpenAPI 0 diff 全通过** |
| **`mn01` 内网工作台上线** | `https://10.68.30.30:28443/`（`Orchestrail196.app` + `Confirm.command` 本人确认登录，五服务健康 `200`，`CLI_AGENT` / PG16 / OIDC 就绪） | 已上线就绪 |
| **真实 Engineer CLI 双仓模拟交付闭环** | `PLAN 4.798s` → `DEV 11.817s` → 浏览器首次自测通过 → 全新独立 `REVIEW 16.181s` → `DryRun` 模拟交付 | **一次完整闭环跑通**：3 次独立会话、0 工具/错误事件、单一裸 JSON 通过业务校验、SSE 续传与交付前后预览均 `200`、外部远端写入 `0` |
| **费用统计口径** | 同一闭环 3 次独立会话费用记录 | CLI 原报费用数值合计 **`0.0262483558`**（币种与实扣未知）；应用保守估算 **`0.201360` 美元** |

### 诚实边界与未启项说明（严格禁止夸大）

1. **适用范围仅限内置演示双仓模板与模拟交付**：GitLab、Docker、对象存储（RustFS/MinIO）与 Temporal **均未在该 `28443` 试点启用**，严禁在该工作台输入真实业务资料。
2. **安全与传输边界如实声明**：按主人 2026-12-29 授权，本试点**未启用旧沙箱与出站代理**；工作台网页 HTTPS 仅覆盖浏览器到内网入口的传输，**不代表模型传输加密**；`glm5.3-flash` 下游路由**未实证**。
3. **与门禁 G3 及后续接入的边界**：门禁 G3 剩余 4 项人工现场核验已按主人决定**暂缓关闭（G3 暂不放行）**；真实业务仓接入与 GitLab 本人映射留待主人后续主动发起。

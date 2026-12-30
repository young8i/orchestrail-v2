# Orchestrail V2 全栈基础设施接线、独立执行节点解耦与 Ego Lite 浏览器自测驱动实施计划

**版本**　v2.3（2026-12-30 已在 `b7dc19a` 基础上合入安全防再犯修复 `young8i/fix-diag-secret-redaction` `971da46` → `81067e4` 至 `main` · `mn01` `28443` 保持回滚后 `0aa0c0e` / 数据库 `0005` / `SIMULATION` 稳定体验态，待主人确认正式主机、全新凭据与实名 GitLab 映射后再发起下一轮切换） · 更新于 2026-12-30  
**关联文档**　[实施状态](../../IMPLEMENTATION_STATE.md) · [文档目录](../README.md) · [产品决策](../decisions/architecture-decisions.md) · [自动化测试与验收需求](../product/orchestrail-v2-automated-testing.md) · [首版功能清单](../product/orchestrail-v2-feature-list.md) · [技术架构评审](../decisions/open-decisions.md) · [真实 AI 执行器实施计划](v2-real-ai-executor-plan.md) · [V2-3 试点实施计划](v2-3-pilot-delivery-plan.md) · [交互流程规范](../design/v2-fullstack-node-egolite-ux-flows.md) · [增量界面规范](../design/v2-fullstack-node-egolite-ui-spec.md) · [API 与错误码契约](../architecture/api-contract-v2-fullstack-egolite.md)

> **术语与范围声明**：
> - 本系列文档中的 **`fullstack`** 指 **`mn01` `28443` 常驻入口的全栈基础设施 7/7 接线**（PostgreSQL 16 + OIDC + AI 执行器 `CLI_AGENT` + GitLab CE 19443 + Docker 受控运行时 + RustFS 物理双桶 + Temporal 1.27.2）；**`node`** 指 **独立执行节点（Execution Node）**（控制面 API 与独立受控执行节点解耦），**并非 Node.js 应用模板**。
> - **已确认产品要求**：[V2-102](../decisions/architecture-decisions.md#v2-102)（单人负责到验收）、[V2-017](../decisions/architecture-decisions.md#v2-017)（本人三次决定）、[V2-019](../decisions/architecture-decisions.md#v2-019)（不自动合并与发布）、[F-21](../product/orchestrail-v2-feature-list.md)（隔离服务启动与 Ego Lite 浏览器自动测试）、[V2-004](../decisions/open-decisions.md#v2-004)（逐仓写授权交集）、[V2-005](../decisions/open-decisions.md#v2-005)（执行节点粘性绑定与 `attempt_fence_token` 停写栅栏）、[V2-009](../decisions/open-decisions.md#v2-009)（故障三分类与 3 轮跨仓自动修复精确计次）、[V2-010](../decisions/open-decisions.md#v2-010)（24h 独立时钟与原版重启）、[V2-011](../decisions/open-decisions.md#v2-011)（脱敏双桶隔离）及 [V2-038](../decisions/architecture-decisions.md#v2-038)（四条止损红线）。
> - **已签核边界与最新合入基线声明（2026-12-30）**：本文针对 Track A / Track B / Track C 的 4 项核心前置决策（F1–F4）已于 **2026-12-29 获主人正式签核**（全部采纳推荐方案 A，详见[第 6 节 F1–F4 签核结论](#6-开工前待主人拍板的-4-项核心决策f1f4)）。**2026-12-30**，Wave N-1 ~ N-4 全部工程代码已按主人授权合入本地 `main`（`b7dc19a`，保留 `b579aee -> 70ba2ad (61a860b) -> b7dc19a (15d3ee9)` 拓扑），并随后无冲突合入安全防再犯修复 `young8i/fix-diag-secret-redaction`（`971da46` → 合并基线 **`81067e4`**），将全仓诊断/预检/部署脚本统一收口为零字符泄露脱敏（仅输出存在态/固定状态/`[REDACTED]` 及脱敏映射汇总，隔离子进程参数/输出/异常链），新增 **92 项**防再犯测试（**31 项**行为 + **61 项**覆盖 **152 文件**的静态防退化测试），本地/离线与 PG 16.16 集成验收全绿：**后端 pytest 541/541（含 PG 16.16 集群与 Alembic `0006` 升降级，0 跳过）、OpenAPI 逐字节 0 diff（61 路径 / 169 Schema / 7 类 SSE / 49 语义错误码，100% 向后兼容）、前端 Vitest 133/133、契约 E2E 21/21、合并真后端 Live E2E 6/6（0 `console.error` / 0 `pageerror`）、生产构建 0 条 >500 kB 告警（最大 142.79 kB）**（详见[第 7 节合入与诚实边界记录](#7-2026-12-30-wave-n-1--n-4-合入基线与诚实未实测边界)）。**诚实未实测边界**：以上均为本地/离线与 PG 16.16 集成验证，且**仓库门禁不覆盖仓外临时手工命令**；`mn01` `28443` 当前保持回滚后的 **`0aa0c0e` / 数据库 `0005` / `SIMULATION` 稳定体验态**（Temporal 试切轮询已精准单条终止，受影响凭据已由主人按内部流程处置），待主人确认正式主机、全新凭据与实名 GitLab 映射后再发起下一轮 7/7 全栈、真实 Temporal 1.27.2 服务、真实 Docker 容器、物理 RustFS 双桶 `review.sock` 与真机 `ego-browser` 隔离 Profile 自测切换；既有门禁 G3 剩余 4 项人工现场核验仍诚实保留暂不放行，独立由主人另行补证。

---

## 1. 三条主线的只读代码接缝审计结论（基于 `main` `17c7993`）

### 1.1 Track A：28443 全栈基础设施运行时接线（从 `3/7` 到 `7/7 READY`）

当前 `https://10.68.30.30:28443/` 已完成五进程常驻（`db` / `issuer` / `api` / `worker` / `web`）并跑通一次真实 Engineer CLI 模拟交付闭环，但**仅启用了 PG16 + 本地 OIDC + `CLI_AGENT`（3/7）**；而同机 `mn01` 早已运行 GitLab CE 19.7.0（`https://127.0.0.1:19443`）、Docker 引擎与受控预览镜像、RustFS 1.1.0（`127.0.0.1:19000` + `review.sock`）和 Temporal 1.27.2（`127.0.0.1:17233`）（见 `deploy/docker-compose.mn01.yml` 与 `deploy/mn01/access/check197.py`）。对 `deploy/mn01/access/` 与 `src/orchestrail_v2/infra/` 的逐文件只读审计定位到以下 **6 处精确未接线/硬阻断接缝**：

| 序号 | 仓库精确锚点（`17c7993` 已核实） | 现行阻塞与 3/7 根因 | 升级至常驻 7/7 READY 的改造要点 |
| --- | --- | --- | --- |
| **A-1** | `deploy/mn01/access/service.py` (`configure` L131–L179, L338) & `setup.py` (`services` L87–L151) | `configure()` 仅写入 `ORCHESTRAIL_DATABASE_URL`（PG16 `28446`）、`ORCHESTRAIL_AI_*` 与 `api` 专用的 `ORCHESTRAIL_OIDC_*`；完全未注入 GitLab、Docker、RustFS/MinIO、Temporal 环境变量；`setup.py` 以 `env -i PATH=/usr/bin:/bin` 拉起 5 个 launchd 服务，**缺失 `/usr/local/bin`**（导致找不到 `docker` CLI，对比 `check197.py:48` 显式补了 `/usr/local/bin`） | 在 `28443` 专用配置目录通过 `0600` 私有文件受控注入 4 项运行时配置（保持 `service.py` 拒绝外部环境污染的防线），并将独立执行节点/API 的 `PATH` 补齐受控 `docker` 可执行路径；将 28443 专用凭证目录与旧 `pilot-9e8760afe0c2` 解耦归位 |
| **A-2** | `deploy/mn01/access/service.py` (`protect` L193–L249, `main` L279) | `protect()` 与 `main()` 存在 `if app.state.pilot: raise RuntimeError`，一旦注入 `ORCHESTRAIL_GITLAB_BASE_URL` 激活 `LiveGitLab` 服务即拒绝启动；`protect()` 中间件对 `/v2/quarantine*` 与所有非 `/deliveries/simulate` 的 `/deliveries/*` 硬返回 `403` | 取消硬拒绝 `app.state.pilot` 的临时锁；按受控策略放开真实交付与独立安全员隔离复查路由，同时保留严格的 `Host` / `Origin` / `Sec-Fetch-Site` / 禁 `X-Actor-Id` 与按角色鉴权拦截（普通开发者仍由服务端返回 `403 ROLE_FORBIDDEN` / `QUARANTINE_OWNER_FORBIDDEN`） |
| **A-3** | `deploy/mn01/access/direct197.py` (`permitted_write` L275–L328) & `native197.py` (`permitted` L239–L277) | `direct197.permitted_write()` 硬锁仅允许 `delivery_mode == "SIMULATION"`、固定标题/目标/A1 及 `/deliveries/simulate`；`native197.permitted()` 硬断言 `db.info.get("pilot") is None`、且环境变量不得含 `ORCHESTRAIL_GITLAB_BASE_URL` / `ORCHESTRAIL_TEMPORAL` | 将 `direct197` 演示模板门控与 7/7 全栈运行时配置解耦：保留 DryRun/演示开关可撤销（`disable-direct`），同时支持按项目配置显式放开 `REAL` 交付、多任务目标与真实基础设施环境（详见 [F1](#6-开工前待主人拍板的-4-项核心决策f1f4)） |
| **A-4** | `deploy/mn01/access/check197.py` (L68–L92) & `src/orchestrail_v2/infra/gitlab.py` (`LiveGitLab.verify`, `observer`) | `check197.py:85` 暴露出 `developer196` 尚未注册进 `ORCHESTRAIL_GITLAB_USERS`；`LiveGitLab.verify()` 强校验：① 两仓项目级 Bot 令牌精确 scope `["api","write_repository"]`、`access_level=30`、403 非管理员核验；② `ORCHESTRAIL_GITLAB_USERS` 中本人账户为 `active`/`non-bot`/Developer+；③ 支持单组级或收窄后的项目级双观察令牌（`ORCHESTRAIL_GITLAB_OBSERVER_ORDER_API`/`SHOP_WEB`） | 完成 28443 本人身份到内部 GitLab 账号的实名映射（`ORCHESTRAIL_GITLAB_USERS`），接入可信自签 CA（`ORCHESTRAIL_GITLAB_CA_BUNDLE`）与项目级受控令牌，并复用 `LiveGitLab.verify()` 在预检和每次写入前执行 D2 权限复核 |
| **A-5** | `src/orchestrail_v2/infra/storage.py` & `infra/review.py` & `deploy/mn01/access/manage` | `storage.py` 严格执行“单进程单一 S3 身份”：普通 API/Worker 仅持 `CLEAN_*` 读写 `evidence-clean`，隔离桶入库与清理必须经 `ORCHESTRAIL_REVIEW_SOCKET` 桥接独立 `review.py`（`ORCHESTRAIL_STORAGE_ROLE=review` + `QUARANTINE_*`）；当前 28443 仅管理 5 个 launchd 服务，**缺失独立的 `review` 受限复查常驻服务** | 为 28443 补齐第 6 个独立常驻服务 `review`（专用 Unix Socket `0600` + 仅持 `QUARANTINE_*`，绝不混入 `CLEAN_*`），接通 RustFS 1.1.0（`127.0.0.1:19000`）双桶权限隔离与跨桶 `AccessDenied` 核验；在 28443 PG 角色初始化中按需支持独立安全员与治理/运维只读角色（与 `DEVELOPER` 物理互斥） |
| **A-6** | `src/orchestrail_v2/infra/runtime.py` (`DockerRuntimeAdapter`) & `infra/preflight.py` (`PROBES`, `dashboard`) & `deploy/mn01/access/edge.conf` | 未注入 `ORCHESTRAIL_DOCKER_IMAGE` 导致 `lab.serve()` 退回 Python 回环服务而非真 Docker 非 Root 独立网络容器；`preflight.dashboard()` 仅返回 6 项管理面组件（不含独立 `execution_node` / `browser_runner` 状态），`edge.conf` 仅托管单机自签 30 天证书 | 注入锁定摘要的 `ORCHESTRAIL_DOCKER_IMAGE` 启用真 Docker 非 Root 独立网络容器预览与 24h 原版重启；补齐可信 TLS 证书轮换与 CA 分发清单；在 `infra.preflight` 实现 CLI 7/7 全绿 + 管理面 `7+1` 脱敏探针 |

### 1.2 Track B：控制面 API 与独立执行节点（Execution Node）解耦

当前 `28443` 常驻链路为 **`控制面 API → PG Outbox → 同机 mn01 Worker 本地 engine.tick() 死循环 → 本地 Worktree + Engineer CLI`**，存在 **5 处深层耦合接缝**，阻碍稳定性、安全隔离与跨机扩展：

| 序号 | 仓库精确锚点（`17c7993` 已核实） | 现行紧耦合瓶颈 | 解耦至「控制面 → Temporal → 独立执行节点」要点 |
| --- | --- | --- | --- |
| **B-1** | `deploy/mn01/access/service.py` (L282–L292) | `worker` 进程与 `api` 同目录、直连同一 PG Unix Socket `28446`、共享同一本地目录 `ORCHESTRAIL_LAB`，以 `while True: engine.tick(factory); time.sleep(2)` 本地轮询，明确写死 `# Dedicated local consumer only. No Temporal connection, no shared queue.` | 将 `worker` 升级为独立运行的受控执行节点进程（支持独立进程/独立容器/独立主机），连接 Temporal `127.0.0.1:17233` 消费专属节点队列与调度队列；取消控制面与执行节点对同一本地文件系统的隐式共享假设 |
| **B-2** | `src/orchestrail_v2/api/worker.py` (`ExecutionWorkflow` L11–L94) | `ExecutionWorkflow` 仅做 2 秒一次的全局轮询包装（循环调用 `pending` → 串行 `advance`），实质上仍由单个 Worker 全量扫表执行，未按 `run_id` 建立独立 Workflow 实例，无法做单 Run 超时、心跳、取消信号与并行槽位隔离 | 升级为按 `run_id` 维度的 **`TaskRunWorkflow`** + 节点定向 Task Queue（`orchestrail-node-<node_id>`）：控制面通过 Temporal Client 按 `command_key` 幂等发起/发信号给对应 `TaskRunWorkflow`，Activity 内执行细粒度阶段心跳与取消响应，严格保持 **`V2-005` 原节点粘性绑定**（不静默把脏 Worktree 漂移到另一节点） |
| **B-3** | `src/orchestrail_v2/api/outbox.py` (`Receiver`, `dispatch` L27–L199) | `outbox.py` 已实现 `Receiver.accept(command_key, kind, payload)` 两阶段围栏（`PENDING → DISPATCHING → ACKED`），但 `engine.advance()` 硬编码传 `LOCAL` 绕过了外部 `Receiver`；且 `PLAN` 阶段由控制面/同机直接调用本地 `lab.TEMPLATE` | 落地 `TemporalOutboxReceiver` 实现 `Receiver` 协议：PG Outbox 仍作为业务命令落账与防丢对账真相源，由控制面中继器幂等投递至 Temporal（以 `command_key` 作 `workflow_id` 防重），回填 `workflow_exec_id`；`attempt_fence_token`、`repo_write_grants(revision_id)` 与乐观锁 `state_version` 仍由 PG 事务原子裁决（严守 [V2-007](../decisions/open-decisions.md#v2-007)、[V2-013](../decisions/open-decisions.md#v2-013)） |
| **B-4** | `src/orchestrail_v2/api/engine.py` (`NODE`, `CAPS`, `heartbeat`, `online`, `bind`) & `persistence/models.py` (`Node`) | `NODE` 为静态单常量；`execution_nodes` 仅存 `(id, capabilities, heartbeat)` 三列，缺乏节点状态机（`ONLINE` / `DRAINING` / `OFFLINE`）、并发槽位（`max_concurrency` / `active_runs`）、能力细分（Docker / Engineer CLI / Playwright / Ego Lite）、优雅下线及租约回收 | 扩展 `execution_nodes` 模型与节点控制协议：新增节点启动注册、定时心跳（带实时槽位与驱动健康）、优雅下线 `DRAINING`（拒新 Run、等在途 Run 收尾）、超时离线检测与活动租约回收告警（失联取消仍严格遵循 [V2-057](../decisions/architecture-decisions.md#v2-057) 运维独立留据，绝不凭超时放行） |
| **B-5** | `src/orchestrail_v2/api/evidence.py` (`preview` L34–L87) & `api/lifecycle.py` (`provision`, `stop`) | **隐蔽最大跨机耦合点**：控制面 API 的 `/preview/{lease_id}/*` 直接在 API 进程内调用 `lab.serve(...)` 和 `DockerRuntimeAdapter`（假定 API 进程可直接读 Worktree 磁盘并访问 `/var/run/docker.sock`） | 解耦控制面与预览运行时：独立执行节点维护容器预览端口并上报受控内网代理地址；控制面 API 仅负责本人鉴权、撤权校验、租约状态检查与内网反代转发（mTLS / 短效签名租约头），API 进程本身不再直连 Docker Socket 或共享本地 Worktree 磁盘，为跨机扩展打平协议 |

### 1.3 Track C：Ego Lite（`ego-browser` v2.3.1）浏览器自测驱动接入

对比当前自测代码（`src/orchestrail_v2/api/lab.py:201–304` 与 `api/test_activity.py`）与本机实查的 `ego-browser` SKILL.md（v2.3.1）：

- **现行代码接缝**：
  1. `lab.probe(url)` 默认调用 **Playwright Chromium**（`pw.chromium.launch(channel=os.getenv("ORCHESTRAIL_BROWSER", "chrome"))`，禁用 JS 并仅放行 `url + "/"`）；仅当 `ORCHESTRAIL_BROWSER == "ego"` 时进入受限 `ego_probe()`；
  2. `ego_probe()` 仅允许两段硬编码静态 HTML、固定读 `<output>`、无 `BrowserRunnerPort` 抽象、未暴露项目/任务级驱动选择、未处理 `user_control` 接管与专用 Profile 锁冲突，且 `test_activity.py` 把所有异常笼统归为 `ENV_INTERRUPTED` 且缺乏 `ego_lite` 专属探针与脱敏证据元数据。
- **`ego-browser` v2.3.1 实查硬约束（直接写入 `EgoLiteRunner` 门禁）**：
  1. **非 Playwright API**：仅调用 `ego-browser nodejs` 原生 TaskSpace/Page API（`createTaskSpace`/`useTaskSpace`/`claimTaskSpace`/`takeOverTaskSpace`/`listTaskSpaces`、`task.page(label)`、`task.handOff()`、`task.finish({ keep: [] })`、`page.goto`/`snapshot`/`click`/`fill`/`selectOption`/`waitForSelector`/`waitForURL`/`waitForFunction`/`evaluate`/`fetch`/`screenshot`/`cdp`），**严禁调用** `locator()`/`getByRole()`/`context()`/`expect()`/`route()`/`waitForTimeout()`，且 `task.page(label)` 恒 truthy 不可判存在；
  2. **选择器受限子集**：仅允许 `@ref`、`css=`（`:has-text`/`:text-is` 不可进 `:not()`/`:is()`/逗号列表）、`role:<role>[name="..."]`、`text=`、`href:`、`xpath=` 与 `>> nth=N`；
  3. **无 Shell 环境变量继承 & 绝对路径强制**：脚本以 ES Module 运行且不继承 `process.env`、不在 shell cwd 执行；所有 URL 与临时截图绝对路径须受控序列化传入，严禁写入任何 API Key / GitLab Token / DB 凭据；
  4. **单轮单一空间 + 强制收尾 + 严禁触碰主人日常数据**：使用独立测试 Profile（`profileId` 创建时指定）与隔离 TaskSpace（`orchestrail-<run_id>-r<round_no>`），**严禁读取主人日常 Cookie、严禁操作或关闭 `(user)` 标签页、严禁执行全局清库（遵循 `references/clearing-state.md`）**；正常/失败结束后必发起收尾轮次调用 `task.finish({ keep: [] })`；
  5. **用户接管礼让不重试**：检测到 `user_control` / `agentDelegatedToUser` 立即停手、不销毁现场、**不自动重试**，上报 `409 EGO_LITE_USER_TAKEOVER`（`ENV_INTERRUPTED`，**0 扣 3 轮自动修复次数**），待本人处理后显式点击交回并通过 `takeOverTaskSpace` 续测；
  6. **零静默降级**：当任务显式选用 `ego_lite` 而 `ego-browser nodejs` 返回 `Failed to start ego lite` / `Failed to connect` / 沙箱阻断时，严格上报 `503 EGO_LITE_UNAVAILABLE`（`ENV_INTERRUPTED`，0 扣次，提示核查 Ego Lite 守护进程或 MCP 接入），**严禁静默降级至 Playwright 或 Computer Use 冒充通过**；
  7. **CDP 边界与双桶脱敏**：`page.cdp()` 禁传 `sessionId`；截屏、DOM 与接口摘录全量经 `ai/redaction.py` + `lab.SENSITIVE` 扫描，敏感命中即入 `evidence-quarantine` 并阻塞交付确认（[V2-011](../decisions/open-decisions.md#v2-011)）。

---

## 2. 三主线协同架构设计（候选实现）

```mermaid
flowchart TB
  subgraph Edge["28443 内网可信入口（Nginx TLS + 本人设备确认 OIDC）"]
    WEB["R3 效能工作台前端\nDryRun/REAL 防呆 · 7+1 探针 · 节点与驱动态"]
  end

  subgraph ControlPlane["控制面 API（无 Docker Socket / 无共享 Worktree 磁盘假设）"]
    API["FastAPI Control Plane\n权限/撤权 · 乐观锁 · 交付绑定 · 预览鉴权反代"]
    PG[("PostgreSQL 16\n业务真相 SSOT · Outbox · execution_nodes\nattempt_fence_token · repo_write_grants · fix_round_ledger")]
    RELAY["Outbox → Temporal Relay\ncommand_key 幂等投递 · 对账补发"]
    GIT["内置受控 Git 交付服务\nGitLab CE 19443（D2 项目令牌 + 本人映射）"]
  end

  subgraph Sched["Temporal 1.27.2（127.0.0.1:17233）"]
    WF["TaskRunWorkflow（按 run_id 隔离）\n节点定向队列 orchestrail-node-<node_id>"]
  end

  subgraph ExecNode["独立受控执行节点（首波同机独立进程/容器，预留跨机协议）"]
    WKR["Execution Node Worker\n注册/心跳 · 并发槽位 · DRAINING 优雅下线"]
    SANDBOX["受控 Worktree + Docker 沙箱容器\n非 Root 独立网络 · 24h 原版快照"]
    ENG["真实 AI 执行器\nEngineer CLI（三 Profile 隔离 + 费用账本）"]
    BRW["BrowserRunnerPort\nplaywright_chromium（默认） | ego_lite（隔离 Profile） | deterministic_stub"]
  end

  subgraph Storage["RustFS 1.1.0 物理双桶（127.0.0.1:19000）"]
    CLEAN["evidence-clean（CLEAN_*）"]
    REV["独立 review.sock 服务 → evidence-quarantine（QUARANTINE_*）"]
  end

  WEB --> API
  API <--> PG
  API --> RELAY --> WF --> WKR
  API --> GIT
  WKR <--> PG
  WKR --> SANDBOX
  WKR --> ENG
  WKR --> BRW
  SANDBOX --> CLEAN
  SANDBOX --> REV
  API -. "受控内网预览反代（按 lease.node_id）" .-> SANDBOX
```

### 2.1 Track A 关键工程方案：28443 全栈 7/7 接线与 DryRun / REAL 开关

1. **受控凭据与服务拓扑**：
   - 将 28443 的 launchd 服务从 5 个扩展为 **6 个**：`db`（PG16 `28446`）、`issuer`（OIDC `28003`）、`review`（独立受限复查进程，仅持 `QUARANTINE_*`，绑定 `run/review.sock` `0600`）、`api`（仅持 `CLEAN_*` + OIDC + GitLab 交付/观察令牌 + Temporal Client）、`node-worker`（独立执行节点进程，持 `CLEAN_*` + Docker 路径 + Temporal Worker + Engineer CLI + 浏览器驱动）、`web`（Nginx `28443`）；
   - 全部外部依赖凭据以 `0600` 文件受控挂载于 `~/Orchestrail196/private/infra/`，严禁落入代码库、DB、SSE 或前端响应。
2. **7/7 常驻预检闭环**：
   - CLI `infra.preflight` 核验全部 7 项核心组件（`postgres`、`gitlab`、`docker`、`minio`、`temporal`、`oidc`、`ai_executor`）均达 **`READY`**（退出码 `0`）；
   - 管理中心 `GET /v2/admin/infra-readiness` 在既有 6 项（`gitlab`、`docker`、`minio`、`temporal`、`oidc`、`ai_executor`）基础上增量输出 `execution_node` 与 `browser_runner`（`ego_lite` / `playwright_chromium`），实现 **`7+1` 全栈观测**。
3. **DryRun（`SIMULATION`）与 `REAL` 受控切换开关（对应 F1）**：
   - 保留 `deliveries.ck_delivery_mode_guard` 表级护栏不变（`SIMULATION` 恒满足 `real_remote_writes=0 AND NOT can_enter_acceptance`）；
   - 新增项目级受控开关 `project.admission["real_delivery_allowed"]`（默认 `false` 即 DryRun），仅在项目显式启用且 `LiveGitLab.verify()` 通过本人 GitLab 映射与 D2 权限核验时，才允许创建 `delivery_mode == "REAL"` 的任务修订并放行 `/deliveries/execute`；未启用时真实交付直接返回 `422 REAL_DELIVERY_NOT_ENABLED`，绝不静默降级为模拟完成。

### 2.2 Track B 关键工程方案：独立执行节点协议与 Temporal 调度

1. **节点生命周期与状态机**：
   - 节点启动时调用控制面 `POST /v2/internal/nodes/register` 注册 `node_id`、部署形态（`LOCAL_ISOLATED` / `REMOTE_NODE`）、能力集（`repos`、`docker`、`cli_agent:engineer`、`browser:playwright_chromium`、`browser:ego_lite`、`snapshot`）、最大并发槽位 `max_concurrency`、专属 Temporal 队列名 `orchestrail-node-<node_id>` 及受控内网预览反代端点；
   - 每 15 秒通过 `POST /v2/internal/nodes/{node_id}/heartbeat` 上报 `active_runs` 与驱动健康状态；连续超 90 秒无心跳标记为 `OFFLINE`；
   - 运维/管理员可通过 `POST /v2/admin/execution-nodes/{node_id}/drain` 将节点置为 `DRAINING`（优雅下线）：停止向该节点派发新 Run，已绑定的在途 Run 继续完成或安全暂停，全部归零后可安全停机升级。
2. **Temporal + PG Outbox 双保险调度**：
   - 控制面写事务原子插入 `outbox_commands`（状态 `PENDING`）并推进 `state_version`；
   - Outbox Relay 读取 `PENDING` 命令，先置 `DISPATCHING`，再调用 Temporal Client 以 `workflow_id = "run-" + run_id` 启动或发信号至 `TaskRunWorkflow`（定向投递到绑定节点的 `orchestrail-node-<node_id>` 队列），成功后落账 `ACKED` 与 `workflow_exec_id`；
   - 若 Temporal 派发超时或不可达，标记 `TEMPORAL_DISPATCH_FAILED`（不推进业务阶段、不扣修复次数），由对账重试器按 `command_key` 幂等补发；
   - 所有实质状态迁移、停写栅栏 `attempt_fence_token` 复核、写授权交集 `repo_write_grants(revision_id)` 校验及 `fix_round_ledger` 扣次均保持在 PG 控制面事务中原子执行，杜绝双脑漂移。
3. **跨机预览解耦与租约回收**：
   - API 的 `/preview/{lease_id}/*` 不再直接调用本地 `DockerRuntimeAdapter`，而是按 `lease.node_id` 查找已注册节点的受控内网端点转发（附带短效签名租约头与本人鉴权校验）；
   - 节点心跳超时切为 `OFFLINE` 时，已绑定该节点的活动 Run 显式标记 `EXECUTION_NODE_OFFLINE`（不静默漂移），24h 租约到期由控制面维护任务与节点恢复后的租约清理钩子双向回收孤儿容器。

### 2.3 Track C 关键工程方案：`BrowserRunnerPort` 与 Ego Lite 接入

1. **三引擎显式分层（对应 F3）**：
   - `playwright_chromium`（默认）：保留现有 Playwright Chromium 无头自动测试路径，支持项目与任务无桌面依赖稳定运行；
   - `ego_lite`（显式切换）：经独立 `src/orchestrail_v2/browser/ego_lite.py` 封装 `ego-browser nodejs` v2.3.1，按[§1.3 7 条硬约束](#13-track-cego-liteego-browser-v231浏览器自测驱动接入)执行、采集脱敏关键截图并在结束时 `task.finish({ keep: [] })`；
   - `deterministic_stub`（离线 CI）：保障离线自动化测试与回归套件零外部浏览器依赖 0 跳过。
2. **隔离 Profile / TaskSpace 与用户接管恢复（对应 F4）**：
   - 强制按策略隔离浏览器会话（默认 `ISOLATED_EPHEMERAL`：独立测试 Profile + 唯一 TaskSpace，严禁读写主人日常 Cookie 与 `(user)` 页）；若检测到 Profile 已被占用锁死返回 `409 EGO_LITE_PROFILE_LOCKED`；
   - 当受测系统需要人工登录或用户主动接管 TaskSpace 时，立即停止自动操作并返回 `409 EGO_LITE_USER_TAKEOVER`（`ENV_INTERRUPTED`，不自动重试、**0 扣 3 轮自动修复次数**），待本人处理完毕在页面点击交回后通过 `takeOverTaskSpace` 从中断处续测。
3. **证据脱敏与修复账本兼容**：
   - 所有浏览器截屏、页面文本摘录与接口响应均经 `ai/redaction.py` + `lab.SENSITIVE` 扫描分流至 RustFS `evidence-clean` / `evidence-quarantine`；
   - 仅功能断言失败进入 `FIX` 且 Agent 首次实际写盘改码时扣 1 轮修复次数（上限 3 轮跨仓共享）；`EGO_LITE_UNAVAILABLE`、`EGO_LITE_USER_TAKEOVER`、`EGO_LITE_PROFILE_LOCKED`、`EXECUTION_NODE_OFFLINE`、`TEMPORAL_DISPATCH_FAILED` 与证据补采全部严格 `counts_against_fix_limit: false`。

---

## 3. 分波开发计划、前后端并行派发契约与目录隔离

### 3.1 分波拓扑

```mermaid
flowchart LR
  SPEC["本批次 4 份规格文档\n计划 + UX + UI + API 契约\n（已合入 main 7c5b37f）"] --> DEC{"主人拍板 F1–F4\n（2026-12-29 已正式签核\n授权立即开工首波开发）"}
  DEC --> W1["Wave N-1 · Track A（运维/后端）\n28443 全栈 7/7 接线 + review.sock 独立进程\n+ GitLab 本人映射 + DryRun/REAL 开关"]
  W1 --> W2["Wave N-2 · Track B（后端）\nexecution_nodes 协议 + Temporal TaskRunWorkflow\n+ Outbox Relay + 预览节点反代解耦"]
  W1 --> W3["Wave N-3 · Track C（后端，可与 W2 并行）\nBrowserRunnerPort（Playwright / Ego Lite / Stub）\n+ 隔离 Profile/接管流 + 7+1 探针 + 导出 openapi.json"]
  W2 --> W4["Wave N-4 · 前端工作台（与 W2/W3 契约并行联调）\n7+1 探针矩阵 + 节点/Temporal 状态条\n+ 浏览器驱动徽章/Ego 接管抽屉 + 脱敏截图视图"]
  W3 --> W4
  W4 --> GATE["门禁 G-FSN\n321+112 离线 0 跳过 + 28443 7/7 READY\n+ 独立节点与 Ego Lite 实机闭环"]
```

### 3.2 前后端与运维目录防冲突边界

| 角色 / 波次 | 允许新建与修改路径 | 严禁触碰路径 | 工程红线 |
| --- | --- | --- | --- |
| **规格与契约（本分支）** | `docs/plans/v2-fullstack-node-egolite-plan.md`、`docs/design/v2-fullstack-node-egolite-ux-flows.md`、`docs/design/v2-fullstack-node-egolite-ui-spec.md`、`docs/architecture/api-contract-v2-fullstack-egolite.md`、`docs/README.md` | `src/**`、`frontend/**`、`tests/**`、`deploy/**`、`contracts/**`、`migrations/**`、`IMPLEMENTATION_STATE.md` | 仅修改 `docs/`；全仓 Markdown 相对链接 0 断链；不改 `main`、不推远端 |
| **Wave N-1（Track A 28443 7/7 接线）** | `deploy/mn01/access/`（`service.py`, `setup.py`, `manage`, `edge.conf`, `check197.py`, `direct197.py`, `native197.py`）、`src/orchestrail_v2/infra/`（`preflight.py`, `gitlab.py`, `storage.py`, `review.py`, `runtime.py`）、`tests/test_mn01_*.py` | `frontend/**`、`docs/decisions/architecture-decisions.md` | 严禁将任何私密凭据写入仓库或环境变量默认模板；保持 `review` 与 `api/worker` 的 S3 单身份物理隔离 |
| **Wave N-2（Track B 独立执行节点解耦）** | `src/orchestrail_v2/node/**`（新建节点注册/心跳/槽位/预览代理模块）、`src/orchestrail_v2/api/`（`worker.py`, `outbox.py`, `engine.py`, `evidence.py`, `execution.py`, `execution_reads.py`, `lifecycle.py`, `events.py`, `errors.py`, `schemas.py`, `wave2_types.py`, `contract.py`）、`src/orchestrail_v2/persistence/models.py`、`migrations/versions/0006_execution_node_browser.py`、`tests/test_execution_node*.py` | `frontend/**`、`src/orchestrail_v2/browser/**` | 单文件 `≤ 500` 行；PG 控制面 SSOT 与 `attempt_fence_token` 不得削弱 |
| **Wave N-3（Track C Ego Lite 浏览器驱动）** | `src/orchestrail_v2/browser/**`（新建 `port.py`, `playwright_runner.py`, `ego_lite.py`, `stub.py`）、`src/orchestrail_v2/api/`（`lab.py`, `test_activity.py`, `inputs.py`, `tasks.py`, `views.py`）、`src/orchestrail_v2/infra/preflight.py`、`contracts/openapi.json`、`tests/test_browser_runner*.py` | `frontend/**`、`src/orchestrail_v2/node/**` | 导出 `contracts/openapi.json` 保持既有 56 路径 100% 兼容；单文件 `≤ 500` 行 |
| **Wave N-4（前端效能工作台增量）** | `frontend/src/api/`（`executionNodeTypes.ts` 新建，`infraReadiness.ts`, `errorCatalog.ts`, `wave2Types.ts`, `types.ts`, `client.ts`, `writeClient.ts`）、`frontend/src/components/`（新建 `ExecutionNodeStatusBar.tsx`、`BrowserRunnerStatusStrip.tsx`、`EgoLiteTakeoverDrawer.tsx`、`EvidenceScreenshotDrawer.tsx`，增量更新 `AdminInfraReadinessPanel.tsx`、`TestRoundsSection.tsx`、`ExecutionControlPanel.tsx`、`TaskDetailBanners.tsx`）、`frontend/src/sse/taskEventStream.ts`、`frontend/src/__tests__/fullstackNodeEgoLite.test.tsx`、`frontend/e2e/fullstack-node-egolite.spec.ts` | `src/**`、`migrations/**`、`tests/**`、`deploy/**`、`contracts/openapi.json` | 单组件 `≤ 400` 行；按需懒加载维持 **0 条 >500 kB chunk 告警**；继承 R3 效能工作台规范 |

---

## 4. 严格范围排除清单（严禁范围蔓延）

1. **严格排除 3 项已正式后移至 V2-4 的边界能力（2026-12-25 拍板）**：
   - **[V2-096](../decisions/architecture-decisions.md#v2-096)（`F-08`）**：外部来源只读摘要主动刷新（首版仅保留手工登记与重复拆单提示）；
   - **[V2-056](../decisions/architecture-decisions.md#v2-056)（`F-20`）**：取消过程中保存重做草稿（首版仅允许取消安全结束后再填重做建议）；
   - **[V2-058](../decisions/architecture-decisions.md#v2-058)（`F-10`）**：开发中改版由 Agent 逐项沿用旧改动（首版新版统一基于核定基线重新规划实现）。
2. **不替代门禁 G3 剩余 4 项人工现场核验**：本主线完成后须分别验收门禁 `G-FSN`；门禁 G3 4 项人工现场缺证（观察令牌收窄、独立安全员现场复查隔离样本与只读审计扫描、真实 GitLab `WRITE_UNKNOWN` 现场对账、真实 GitLab 原 MR 四分支真人批准写入）仍按主人安排独立闭环。
3. **不越权自动合并/部署**：严守 [V2-019](../decisions/architecture-decisions.md#v2-019)，不向平台增加自动 Merge MR 或生产发布能力。
4. **不引入 Node.js 全栈业务模板重构**：本阶段聚焦基础设施 7/7 接线、控制面/独立执行节点解耦与 Ego Lite 浏览器自测驱动，业务仓库模板沿用现有受控双仓结构并保持 321/112 零回归。

---

## 5. 分层验证策略与门禁验收清单（门禁 G-FSN）

### 5.1 四层验证矩阵与控频红线

| 层级 | 触发时机 | 后端 / 运维验证命令 | 前端验证命令 | 控频红线 |
| --- | --- | --- | --- | --- |
| **L0 静态检查** | 每次代码改动后 | `uv run ruff check src tests` + OpenAPI 兼容 diff 校验 + 全仓相对链接校验 | `npm --prefix frontend run typecheck` | 秒级检查，可高频运行 |
| **L1 局部快测（离线）** | 单模块完成后 | `uv run pytest tests/test_execution_node_unit.py tests/test_browser_runner_unit.py -q`（Fake Temporal Client + Fake 节点心跳 + Fake `ego-browser` CLI 桩） | `npm --prefix frontend test -- fullstackNodeEgoLite` | 开发期严禁反复重启真实容器或拉起真机桌面浏览器 |
| **L2 离线契约与故障注入** | 每波收口前 | `uv run pytest tests/test_execution_node_contract.py tests/test_browser_runner_faults.py -q`（验证节点离线 `EXECUTION_NODE_OFFLINE` 不漂移、`DRAINING` 拒新 Run、Temporal 派发失败对账补发、`EGO_LITE_UNAVAILABLE` 零静默降级、`EGO_LITE_USER_TAKEOVER` 不自动重试、`EGO_LITE_PROFILE_LOCKED` 锁冲突、0 修复扣次、双桶脱敏与 `7+1` 探针） | Playwright 契约 E2E（覆盖 `7+1` 探针矩阵、节点与 Temporal 状态条、Playwright/Ego Lite 驱动徽章、Ego Lite 接管抽屉、脱敏截图预览、DryRun/REAL 防呆 + `1440×900` / `390×844` 双视口） | 每波收口集中运行一次 |
| **L3 合并全量门禁 + `mn01` 28443 实测** | 合入主干前 | ① 默认离线模式全量 `uv run pytest -v`（**确保既有 321+ 后端测试含 PG 16.16 0 跳过全绿**）；② 在 `mn01` 28443 验证 `manage preflight` 达 **7/7 READY**、独立执行节点经 Temporal 1.27.2 + Docker 跑通闭环、且真机 `ego-browser` v2.3.1 在独立隔离 Profile 跑通 1 次自测并 `task.finish({ keep: [] })` 零残留 | `npm --prefix frontend run build`（**0 条 >500 kB chunk 告警**）+ 全量 `112+` Vitest + 全量 Playwright E2E + 双视口键盘 A11y 检查 | 真机与 `mn01` 演练仅在 L3 验收阶段执行，且演练前核对零影响原 11 容器与 `main` |

### 5.2 门禁 G-FSN 退出核验清单（2026-12-30 离线/PG16 集成与安全防再犯修复全绿 · 现场实测待确认正式主机、全新凭据与实名 GitLab 映射后发起）

- [x] **离线零回归、安全防再犯脱敏与契约兼容（2026-12-30 已在合并基线 `81067e4` / `971da46` 全绿通过）**：默认离线与 PG 16.16 集成模式下全量 **541/541 后端测试（含 PG 16.16 集群、Alembic 迁移 `0006_execution_node_browser` 升降级复验及新增 92 项防再犯脱敏测试：31 项行为 + 61 项覆盖 152 文件的静态防退化测试）+ 133/133 前端 Vitest + 21/21 契约 E2E + 6/6 合并真后端 Live E2E（0 `console.error` / 0 `pageerror`）** 100% 通过且 **0 跳过**、生产构建 **0 条 >500 kB chunk 告警（最大 142.79 kB）**、`contracts/openapi.json` 逐字节 **0 diff**（**61 路径 / 169 Schema / 7 类 SSE / 49 语义错误码**，既有 56 路径 / 42 错误码 / 6 SSE 帧 100% 向后兼容）。
- [ ] **Track A（28443 现场 7/7 READY · 代码已合入 `main`，当前 `mn01` `28443` 维持回滚后 `0aa0c0e` / 数据库 `0005` / `SIMULATION` 稳定体验态，待确认正式主机、全新凭据与实名 GitLab 映射后发起下一轮切换）**：现场受控升级后通过 `infra.preflight` 全部 **7/7 READY**（PG16、OIDC、CLI_AGENT、GitLab CE 19443 + 本人映射、Docker 非 Root 镜像、物理 RustFS 双桶 + 独立 `review.sock` 跨桶 `AccessDenied`、真实 Temporal 1.27.2）；DryRun（`SIMULATION`）与 `REAL` 切换开关生效且 DryRun 保持 `real_remote_writes == 0`。
- [ ] **Track B（独立执行节点真环境解耦 · 本地/PG16 契约全绿，待下一轮受控切换中完成真 Temporal 1.27.2 与真 Docker 现场实测）**：控制面 API 与独立执行节点通过 PG Outbox + 真实 Temporal 1.27.2 `TaskRunWorkflow` + 节点定向队列与真 Docker 容器跑通 `PLAN → DEV → TEST → REVIEW` 闭环；现场复验 `ONLINE / DRAINING / OFFLINE` 状态机、并发槽位、API 无直接 Docker Socket 依赖的签名预览转发、节点离线不静默漂移及 `attempt_fence_token` 零双写。
- [ ] **Track C（真机 Ego Lite 驱动与隔离红线 · 本地/离线故障注入全绿，待下一轮受控切换中完成真机 `ego-browser` 隔离 Profile 实测）**：`playwright_chromium` 默认无头与 `ego_lite` 显式切换双路径已在离线与 Live E2E 验证通过；待真机 `ego-browser` v2.3.1 使用独立测试 Profile / TaskSpace 跑通实机自测并核验 0 残留标签页、0 读取主人日常 Cookie、0 触碰 `(user)` 页；故障注入已离线证明 `EGO_LITE_UNAVAILABLE` 绝不静默切 Playwright、`EGO_LITE_USER_TAKEOVER` 停手不自动重试、全部浏览器/节点异常 `fix_rounds_used` 增量均为 `0`。
- [ ] **真环境安全与脱敏红线（离线/PG16 与全仓 92 项防再犯门禁已全绿；注意仓库门禁不覆盖仓外临时手工命令，待下一轮受控切换后现场复查签核）**：全量扫描现场 DB、API 响应、SSE 帧、`GET /v2/admin/infra-readiness` 与前端 DOM，确认 **0 条凭据/密钥/隔离原件/主人 Cookie 泄露**，且 V2-4 后移 3 项（`V2-096`/`V2-056`/`V2-058`）负向验证保持关闭。

---

<a id="6-开工前待主人拍板的-4-项核心决策f1f4"></a>

## 6. 全栈接线、独立执行节点与 Ego Lite 前置核心决策（F1–F4 · 2026-12-29 主人已正式签核）

> **2026-12-29 主人正式签核结论**：主人已正式签核 F1–F4 全部 4 项核心决策（均锁定推荐方案 A），并授权立即合入规划文档、开工首波开发（Wave N-1 → Wave N-2/N-3 → Wave N-4）。

| 编号 | 决策议题 | 状态 | 正式签核结论（锁定推荐方案 A） | 备选方案（未采纳）与取舍对比 |
| --- | --- | --- | --- | --- |
| **F1** | **28443 接齐 7/7 全栈基础设施后的默认交付模式** | **2026-12-29 主人已签核** | **选项 A（已锁定）：默认保持模拟交付（`SIMULATION` / DryRun），支持按项目或任务显式切换为真实受控合并请求交付（`REAL`）**——接齐七项基础设施后默认零远端写入保障日常体验安全，仅在已配置本人 GitLab 映射且项目显式开启 `real_delivery_allowed` 时允许本人按任务显式切换 `REAL` 走受控 MR 交付与三合一验收（绝不自动合并） | **选项 B**：接齐 7/7 后将演示双仓默认直接切换为 `REAL` 真实交付——省去切换步骤，但日常试跑极易在靶标 GitLab 产生多余测试分支与 MR。<br>**选项 C**：仅开放 7/7 预检与全栈运行态观测，彻底锁定全部 `REAL` 写入直到门禁 G3 剩余 4 项人工现场核验全部关闭。 |
| **F2** | **独立执行节点（Execution Node）落地节奏** | **2026-12-29 主人已签核** | **选项 A（已锁定）：首波先在 `mn01` 同机跑通独立执行节点、Temporal 调度与 Docker 沙箱，同时定型跨机注册、心跳、并发槽位、优雅下线（`DRAINING`）与预览代理协议**——零新增硬件阻塞即可验证真实解耦与 Temporal 调度，后续扩容第二台执行机无需返工协议 | **选项 B**：首波直接跨两台宿主机部署控制面 API 与独立执行节点——一步验证真实跨机网络，但强依赖第二台机器准入、内网防火墙与跨机证书签发，拉长首波闭环周期。<br>**选项 C**：维持现有同机 `engine.tick()` 本地轮询，仅接入 Temporal 而不拆独立执行节点协议——无法消除 API 直连 Docker/Worktree 的跨机耦合。 |
| **F3** | **`ego-lite` 浏览器自测驱动定位与回退策略** | **2026-12-29 主人已签核** | **选项 A（已锁定）：保持 Playwright（`playwright_chromium`）为默认无头自测驱动，按项目或任务显式选用 `ego_lite`；不可用时明确返回 `503 EGO_LITE_UNAVAILABLE` 阻断且零静默回退、不扣修复轮次**——兼顾无头高稳定与桌面真实浏览器诚实口径 | **选项 B**：将 `ego_lite` 设为全部任务默认浏览器自测驱动——覆盖度最高，但无桌面会话或 Ego Lite 维护时会导致常规任务大面积受阻。<br>**选项 C**：`ego_lite` 不可用时自动静默降级至 Playwright Chromium 并标记测试通过——违背 `ego-browser` 规范与事实诚实边界，易掩盖桌面环境差异。 |
| **F4** | **`ego-lite` 会话与安全隔离策略及开工授权** | **2026-12-29 主人已签核** | **选项 A（已锁定）：`ego_lite` 强制使用独立测试 Profile 与独立 TaskSpace（`ISOLATED_EPHEMERAL`，严禁读取主人日常登录 Cookie 与触碰 `(user)` 标签页）；需登录时通过 `409 EGO_LITE_USER_TAKEOVER` 暂停交由本人人工接管且不扣修复轮次**，待本人完成后显式交回续测；**同步授权立即开工首波开发** | **选项 B**：在严格项目白名单下允许受控复用指定专用测试账号 Profile（`NAMED_TEST_PROFILE`，仍与主人日常 Profile 物理隔离）——减少重复登录步骤，但需额外维护测试账号凭据轮换与并发 Profile 锁冲突（`EGO_LITE_PROFILE_LOCKED`）。<br>**选项 C**：允许直接复用主人日常浏览器 Profile 与已有登录态——**安全风险过高（可触及个人业务会话与敏感页面），明确不推荐**。 |

---

## 7. 2026-12-30 Wave N-1 ~ N-4 合入基线与诚实未实测边界

- **合入拓扑与安全防再犯修复收口（2026-12-30 已合入 `main`）**：
  - Wave N-1（Track A 28443 7/7 私有基础设施受控接线、显式 `REAL` 交付门控与前端 `7+1` 探针/运维面板）：`cd388c1`（后端 `d50453e`）→ `b579aee`（前端 `1fb86e1`）；
  - Wave N-2 / N-3 / N-4（Track B 独立执行节点协议与 Temporal 解耦、Track C Ego Lite 隔离 Profile 浏览器自测驱动、Alembic 迁移 `0006_execution_node_browser`、OpenAPI 契约导出与前端浏览器驱动切回全量对齐）：`b579aee -> 70ba2ad`（后端 `61a860b`）`-> b7dc19a`（前端 `15d3ee9`）；
  - **2026-12-30 安全防再犯修复收口**：合入 `young8i/fix-diag-secret-redaction`（`971da46` → `81067e4`），全仓诊断、预检、健康检查与部署脚本统一收口为零字符泄露脱敏（仅输出存在态、固定状态、`[REDACTED]` 及脱敏映射汇总，隔离子进程参数、输出与异常链），新增 **92 项**防再犯测试（**31 项**行为测试 + **61 项**覆盖 **152 文件**的静态防退化测试）。
- **精确验证数据（本地/离线与 PG 16.16 集成验收）**：
  - **后端 pytest**：Wave N-1 ~ N-4 基线 `b7dc19a` 为 **449/449**（含 **16 个临时 PG 16.16 集群**与 Alembic `0006` 升级/降级/回升复验，**0 跳过**）；合入 `81067e4`（`971da46`）新增 92 项防再犯测试后，后端全量含 PG 16.16 达 **541/541** 通过；
  - **OpenAPI 契约**：导出逐字节比对 **0 diff**（**61 路径 / 169 Schema / 7 类 SSE / 49 语义错误码**，100% 向后兼容）；
  - **前端与浏览器 E2E**：Vitest **133/133**、契约 E2E **21/21**、合并真后端 Live E2E **6/6**（**0 `console.error` / 0 `pageerror`**）、生产构建 **0 条 >500 kB 告警（最大 142.79 kB）**。
- **诚实未实测边界与下一轮受控切换前置条件**：
  - 以上全部验证结果均为**本地/离线与 PG 16.16 集成验证**，不替代真实宿主机与外部基础设施现场实测；且**仓库门禁不覆盖仓外临时手工命令**；
  - **`mn01` `28443` 现场状态**：保持回滚后的 **`0aa0c0e` / 数据库 `0005` / `SIMULATION` 稳定体验态**（Temporal 试切轮询已精准单条终止，受影响凭据已由主人按内部流程处置），待主人确认正式主机、全新凭据与实名 GitLab 映射后再发起下一轮 7/7 全栈、真实 Temporal 1.27.2 服务、真实 Docker 容器、物理 RustFS 双桶 `review.sock` 与真机 `ego-browser` 隔离 Profile 自测切换并签核门禁 `G-FSN`；
  - **既有门禁 G3 剩余 4 项人工现场核验仍诚实保留暂不放行**（详见[实施状态](../../IMPLEMENTATION_STATE.md)与[技术架构评审](../decisions/open-decisions.md#2026-12-28-g3-closure)）。

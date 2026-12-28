# Orchestrail V2-3 首版完整交付试点版实施计划

**版本**　v1.2（L3 里程碑规格 · `oil-plan` 交付物） · 更新于 2026-12-28  
**关联文档**　[实施状态](../../IMPLEMENTATION_STATE.md) · [试点部署编排](../../deploy/README.md) · [整合版 PRD](../product/orchestrail-v2-prd.md) · [首版功能清单](../product/orchestrail-v2-feature-list.md) · [技术架构评审](../decisions/open-decisions.md) · [核心架构 RFC](../architecture/rfc-core-design.md) · [V2-3 API 契约](../architecture/api-contract-v2-3-pilot.md) · [V2-3 UX 流程](../design/v2-3-ux-flows.md) · [V2-3 增量 UI 规范](../design/v2-3-ui-spec.md)

---

## 1. 阶段定位、G2 验收基线与外部可见变化

### 1.1 阶段演进起点与当前合入基线（2026-12-28）

- **Wave 3B 第二步 `mn01` 阶段里程碑已合入 `main`（2026-12-28 · 当前基线 `3ab5dc7` / 分支 `young8i/mn01-executor-env` `c16b30e`）**：经主人授权通过 `--no-ff` 无冲突合入 `mn01` 实联适配、`403` 非管理员校核与 SQLite 并发修复。在 `mn01` 真环境中，七项 `infra.preflight` 全部 **`READY`（退出码 `0`）**——PG 16.16（`0001`→`0005`）、真实 GitLab CE 19.7.0（`2.77/4 GiB` 无 OOM + 四组实时 D2 权限通过）、Docker、RustFS 1.1.0 物理双桶（跨桶 `AccessDenied`）、Temporal 1.27.2、同机试点 OIDC、离线 AI（`engineer` 企业推理因共享认证文件已按主人决定暂缓）；首单真实双仓交付 **`order-api !1` / `shop-web !1`** 达 **`ALL_VERIFIED`**（4 次操作 4 个唯一回执、双 `main` 未变、`mall-gateway` 零写入）；全量后端测试 **185/185** 通过（含 SQLite 与 PG 16.16）。**当前暂未签署全范围门禁 G3 通过**，下一步立即基于新 `main` 在 `mn01` 补齐剩余 6 项门禁 G3 真环境演练（见 §3.2 与 §5.2）。
- **Wave 3B 第一步已合入 `main`（2026-12-27 · 历史基线 `61a674f`）**：按序保留后端 `663f48d` → 前端 `fc9bab8` 合并历史快进合入本地 `main`，交付受控 GitLab / Docker / MinIO 双桶 / Temporal / OIDC 代码级适配器、`deploy/` 试点 Compose + Nginx 编排栈、`python -m orchestrail_v2.infra.preflight` 一键预检 CLI 及前端路由级代码分割（消除 >500 kB 构建告警，主入口 20.78 kB / 最大包 142.79 kB）、企业 OIDC 状态页与管理员基础设施就绪面板（后端 135/135 + 前端 92/92 Vitest + 16/16 契约 E2E + 5/5 合并态真实后端 E2E 全绿）。
- **门禁 G3A 已签核合入 `main`（2026-12-26 · 历史基线 `4f7c9d2`）**：Wave 3A 已完成受控真实交付内核、写入未知对账与原 MR 四分支、三合一验收工作区、24h 服务原版重启与重开/留存全量实现，并按序保留后端 `8727f1b` → 前端 `a5b969d` 合并历史快进合入 `main`。门禁 G3A 全量验证通过：**后端 112/112（含真实 PostgreSQL 16.16 与迁移 `0001_wave0`~`0004_v2_3_pilot_delivery`、本地 bare Git + Fake GitLab 协议桩） + 前端 81/81 + 契约 E2E 14/14 + 合并态真实后端 E2E 5/5（含 `REAL` 本地试点全链路）全绿**，`V2-038` 四条止损红线实测均为 **0**。
- **V2-2 历史起点（2026-12-26 门禁 G2 签核基线 `7824821`）**：Wave 0 → Wave 1 → Wave 2 全部合入基线 `7824821`（后端 `083b131` + 前端 `cf99a33`），76/76 后端 + 54/54 前端 + 10/10 契约 E2E + 4/4 合并态真实后端模拟交付 E2E 全绿，零远端写入硬断言通过（`real_remote_writes == 0`）。
- **如实标注的当前真环境实联边界（Wave 3B 第二步剩余演练承接）**：`mn01` 真环境已打通全部 7 项基础设施 `preflight`（PG 16.16、真实 GitLab CE 19.7.0、Docker、RustFS 1.1.0 物理双桶、Temporal 1.27.2、同机试点 OIDC、离线 AI）并跑通首单真实双仓正向交付 `ALL_VERIFIED`；**但尚未完成全范围门禁 G3 终审签核**，仍需立即在 `mn01` 补齐 6 项剩余演练：**真实隔离样本、完整审计/日志与 SSE、故障重试与对账、真实 GitLab 原 MR 四分支（含他人提交阻塞）、观察令牌收窄至项目级只读、`24h` 停服原版重启**，全部留证后方可签署 `V2-006`/`V2-010`/`V2-012` 终审与门禁 G3。
- **V2-3 完整范围**：
  - 功能清单：`F-28`（真实预检与整单确认）、`F-29`（24h 批准风控与目标分支前进校验）、`F-30`（受控真实逐仓 MR 交付）、`F-31`（写入未知对账与部分交付处理）、`F-32`（退回后原 MR 四分支再交付）、`F-33`（只读合并状态刷新）、`F-34`（三合一用户验收工作区）、`F-35`（验收服务 24h 保留与原版本重启）、`F-36`（验收通过与退回原版补场景）、`F-37`（2/5/10 日逾期提醒与主动放弃）、`F-38`（完整非成功结案统计）、`F-39`（已完成/已取消任务重开）、`F-40`（交付中心完整对账）、`F-45`（90d 本人 / 365d 审计证据留存与清理）。
  - 验证场景：`S25`~`S32`、`S52`~`S63`，并覆盖关联验收扩展场景 `S74`、`S75`、`S79`、`S83`~`S86`。
  - 待终审签核技术议题：**`V2-006`**（内置受控 Git CLI 推送 + 内部 GitLab REST API 真实演练实测）、**`V2-010`**（24h 停服后基于 `snapshot_manifest_ref` 的原版本重启闭环）、**`V2-012`**（验收退回原版修复与原 MR 四分支再交付）。

### 1.2 外部可见变化（前后对比）

| 能力域 | V2-2 现状（基线 `7824821`） | V2-3 交付后用户可见变化 |
| --- | --- | --- |
| **整单交付模式** | 仅开放模拟交付（`DryRunDeliveryAdapter`），正式任务停在预检提示“待 V2-3 启用”；`deliveries` 表硬锁 `real_remote_writes=0` | 获准试点项目支持真实交付（`DELIVERY_CONFIRM_REAL`），钴蓝主路径与靛紫模拟态强区隔；展示 24h 批准倒计时、逐仓受测提交、冻结目标 Head 与“不自动合并（`V2-019`）”承诺 |
| **逐仓推送与异常处理** | 无真实推送、无写入未知对账与部分交付恢复 | 逐仓执行内置非强推 Git CLI + 内部 GitLab REST API 建/改 MR；支持首次写入前停止（`S54`）、响应丢失触发 `WRITE_UNKNOWN` 琥珀锁止与只读对账（`S26`/`S27`）、部分交付只补明确缺项（`S58`）或带遗留 MR 计划终止（`S59`） |
| **三合一用户验收** | 无正式验收工作区，模拟任务禁止进入验收 | 全部必要 MR 核实且本人具备三项访问权后自动激活三合一验收工作区：同屏并排打开业务系统预览 `↗`、脱敏自动化测试报告与全部 MR 链接，支持只读刷新合并状态（`S29`/`S30`/`S83`/`S84`） |
| **24h 服务保留与原版重启** | 仅预留 `test_service_leases.snapshot_manifest_ref`，到期后无法还原 | 服务自就绪起独立计时 24h（与批准时钟分离）；到期仅停服不删证据，本人有权时可一键按原受测提交与配置快照重启并重新计 24h，不可还原则直接阻塞绝不替代最新分支（`S61`/`S62`） |
| **退回再交付与重开** | 仅支持交付前返回修改，无验收退回四分支与已完成重开 | 验收不通过留在原版补复现步骤与用例，经完整复测/重审/重新确认后按原 MR 开放更新 / 已合并另建 / 关闭另建 / 含他人提交阻塞四分支安全再交付（`S31`/`S60`）；支持 2/5/10 日逾期提醒（`S85`）、已完成任务重开（`S63`/`S75`）与 90d/365d 证据留存控制（`S86`） |

---

## 2. 改动范围、已核实复用基建与本期不做

### 2.1 仓内已核实的可复用基建锚点（基于 `7824821`）

1. **后端交付内核（`src/orchestrail_v2/delivery/`）**：
   - `port.py`：复用 `RepoDeliveryRequest`、`RepoDeliveryResult`、`GitDeliveryPort` 与 `DeliveryEffectKeys`（已定义 `push:{delivery_id}:{repo_key}:{sha}` 与 `mr:{delivery_id}:{repo_key}:{source}:{target}:{sha}`）；V2-3 增量扩展只读 `fetch_branch_head` 与 `inspect_previous_mr` 方法，**严禁新增任何 Merge 或部署方法**。
   - `builtin_gitlab.py`：直接演进 `BuiltinGitLabDeliveryService`（已具备非强推 `git push --porcelain`、临时 0700 `GIT_ASKPASS`、本地 `HEAD == tested_commit_sha` 硬校验、`upsert_mr`、`reconcile_repo`、`fetch_mr_observation`）；V2-3 补齐 `UPDATE_MR` 文本更新、四分支状态核查、区分 `CONFIRMED_NOT_APPLIED` vs `UNKNOWN_BLOCKED` 权威对账与凭据脱离日志脱敏。
   - `dry_run.py`：原样保留 `DryRunDeliveryAdapter`，确保 `mode='SIMULATION'` 继续物理无网络、无凭据、零写入。
2. **后端数据层与 API（`src/orchestrail_v2/persistence/` & `api/`）**：
   - `persistence/models.py` & `migrations/versions/`：直接复用已有 `DeliveryRow`、`DeliveryRepoRow`（已含 `target_head`/`previous_mr_ref`/`verified_mr_ref`）、`DeliveryAttemptRow`（已含 `UNIQUE(delivery_repo_id, effect_type, effect_key)`）、`DeliveryObservationRow`、`TestServiceLeaseRow`（已含 `snapshot_manifest_ref`/`ready_at`/`expires_at`）；新增迁移 `migrations/versions/0004_v2_3_pilot_delivery.py`，将 `DeliveryRow` 的硬约束 `zero_remote` 演进为分流约束 `(mode='SIMULATION' AND real_remote_writes=0 AND NOT can_enter_acceptance) OR mode='REAL'`，并补齐 `acceptance_records`、`reopen_records`、`retention_jobs` 等表或列。
   - `api/simulation.py`、`api/evidence.py`、`api/errors.py`、`api/worker.py`：拆分复用 `inspect()` 预检绑定逻辑到独立 `api/delivery_real.py` 与 `api/acceptance.py`（遵守单文件 ≤ 500 行红线，不在 `simulation.py` 末尾堆叠）；复用 `evidence.py` 的 `/preview/{lease_id}/*` 鉴权反代并接入真实容器重启与 `snapshot_manifest_ref` 校验。
3. **前端组件与状态层（`frontend/src/`）**：
   - 复用 `styles/tokens.css`（完整 `DESIGN.md` Tokens）、`components/DeliveryLedger.tsx`、`DeliveryPreflightPanel.tsx`、`DecisionCard.tsx`、`GateStepper.tsx`、`GuardBanner.tsx`、`TaskRevisionBar.tsx`、`sse/taskEventStream.ts` 与 `api/errorCatalog.ts`；新增组件严格按单组件 ≤ 400 行拆分，并由后端导出的 `contracts/openapi.json`（v2.3）单一来源生成 TypeScript 类型。

### 2.2 前后端目录隔离边界与契约单一来源（SSOT）

| 角色 / 团队 | 允许修改与新建路径 | 严禁触碰路径 | 热点契约同步约定 |
| --- | --- | --- | --- |
| **产品经理（PM）** | `docs/**`、`IMPLEMENTATION_STATE.md` | `src/**`、`tests/**`、`frontend/**`、`contracts/**`、`migrations/**`、`sandbox_demo/**` | 以 `docs/architecture/api-contract-v2-3-pilot.md` 为 V2-3 唯一契约源 |
| **后端开发** | `src/orchestrail_v2/**`、`migrations/**`、`contracts/openapi.json`、`tests/**`、`pyproject.toml`、`deploy/**` | `frontend/**`、`docs/decisions/architecture-decisions.md` | 实现每批接口后重新导出 `contracts/openapi.json`（v2.3）；若发现契约分歧先同步 PM 修订再改代码 |
| **前端开发** | `frontend/**` | `src/orchestrail_v2/**`、`migrations/**`、`tests/**`、`contracts/openapi.json` | 仅消费 `contracts/openapi.json` 生成的类型与 `api-contract-v2-3-pilot.md` 错误码表，禁止手写漂移枚举 |
| **运维 / 基础设施配合** | `deploy/**`（Docker Compose / Temporal / MinIO / OIDC / 试点 GitLab 沙箱配置模板） | 业务规则代码与数据库迁移脚本 | 仅提供受控隔离试点环境，不直接写入生产代码仓 |

### 2.3 本期明确不做（严禁混入 V2-3 排期）

1. **已停用的 8 项多人旧规则**：`V2-026`、`V2-027`、`V2-076`~`V2-081`。
2. **2026-12-25 拍板后移至 V2-4 的 3 项边界能力**：`F-08`（`V2-096` 外部单据摘要主动刷新）、`F-10`（`V2-058` 开发中改版逐项沿用旧改动）、`F-20`（`V2-056` 取消中保存重做草稿）。
3. **首版全局非目标（[PRD §5.1](../product/orchestrail-v2-prd.md#51-已确认的首版非目标明确不做)）**：MR 代码合并（Merge）、生产环境发布部署、自动关闭遗留 MR / 删除远端分支 / 强推覆盖他人提交、外部单据回写、外部权限代授、站外推送订阅、审计证据批量导出、执行节点跨机热迁移与可视化流程设计器。

---

## 3. 分波次拆包、依赖拓扑与合并顺序

### 3.1 总体依赖拓扑

```mermaid
flowchart TB
  PM["V2-3 前置规划与契约（已合入）\n计划 + UX + UI + API 契约"] --> DEC{"主人拍板 V2-3 前置决策\n（D1–D5 · 2026-12-26 已拍板）"}
  DEC --> W3AB["Wave 3A 后端（8727f1b · 已合入）\nAlembic 0004 + 真实交付内核\n+ 对账/四分支 + 三合一验收/重启/重开"]
  W3AB --> OAS["导出 contracts/openapi.json (v2.3)"]
  OAS --> W3AF["Wave 3A 前端（a5b969d · 已合入）\n真实交付隔离 + 对账与四分支卡\n+ 三合一验收工作区 + 24h 双时钟重启"]
  W3AB --> G3A{"门禁 G3A（2026-12-26 已签核合入 main · 4f7c9d2）\n本地 bare Git + Fake GitLab\n全量功能、契约与 E2E 验收"}
  W3AF --> G3A
  G3A --> W3BS1["Wave 3B 第一步（2026-12-27 已合入 main · 61a674f）\n代码级实联适配 + deploy/ 编排栈与 preflight CLI\n+ 前端路由级代码分割与就绪面板"]
  W3BS1 --> W3B1["Wave 3B 第二步-mn01 阶段里程碑（2026-12-28 已合入 · 3ab5dc7）\n7/7 preflight READY（PG/GitLab/Docker/RustFS/Temporal/OIDC/AI）\n+ 首单真实双仓交付 order-api !1 / shop-web !1 ALL_VERIFIED"]
  W3B1 --> W3B2["Wave 3B 第二步-mn01 剩余门禁 G3 演练（立即执行）\n隔离样本 + 审计/日志/SSE + 故障对账\n+ 真实原 MR 四分支 + 观察令牌收窄 + 24h 原版重启"]
  W3B2 --> G3{"门禁 G3：V2-3 退出签收（暂未签署）\nV2-006/V2-010/V2-012 终审\nV2-038 四红线 0 触发"}
```

### 3.2 Wave 3A：受控真实交付内核、对账/四分支与三合一验收工作区（2026-12-26 已通过门禁 G3A 并合入 `main` · 基线 `4f7c9d2`）

> **Wave 3A 隔离策略**：在未接入真实内网 GitLab 前，使用**本地真实 bare Git 仓库 + 进程内 Fake Internal GitLab REST API 桩**驱动真实 `BuiltinGitLabDeliveryService`（真实执行 `git push --porcelain`、`GIT_ASKPASS`、HTTP REST 调用与超时/丢回执/分支前进/他人提交故障注入），确保零外网副作用且 100% 复现所有异常状态机。

| 角色 | 工作包 | 核心交付物 | 覆盖功能与场景 |
| --- | --- | --- | --- |
| **后端** | `W3A-BE-1` 迁移与真实预检批准 | Alembic `0004_v2_3_pilot_delivery.py`（分流约束 `ck_delivery_mode_guard` + 验收/重开/逾期/留存表结构）；`POST /v2/tasks/{id}/delivery-preflight` 支持 `REAL` 模式（逐仓四分支预判 + 交付权与验收访问权双核验 + 冻结目标 Head）；`DELIVERY_CONFIRM_REAL` 决议（24h 有效期绑定）与首次写入前停止 `POST .../stop` | `F-28`、`F-29`、`S25`、`S28`、`S52`~`S56` |
| **后端** | `W3A-BE-2` 逐仓幂等交付、对账与四分支 | 新建 `src/orchestrail_v2/api/delivery_real.py`；扩展 `BuiltinGitLabDeliveryService` 落地 `POST .../deliveries/execute`（每次写入前重算 `binding_hash`/24h TTL/权限/紧急停用/目标 Head 漂移）、`POST .../reconcile` 只读对账（`MR_VERIFIED` / `CONFIRMED_NOT_APPLIED` / `UNKNOWN_BLOCKED`）、`POST .../terminate-partial` 部分交付终止、原 MR 四分支处理（含他人提交深红阻塞）与 `POST .../refresh-merge-status` 只读刷新 | `F-30`、`F-31`、`F-32`、`F-33`、`F-40`、`V2-006`、`V2-012`、`S26`、`S27`、`S57`~`S60`、`S83`、`S84` |
| **后端** | `W3A-BE-3` 三合一验收、24h 原版重启与重开/留存 | 新建 `src/orchestrail_v2/api/acceptance.py`；落地 `GET .../acceptance-workspace`（三项访问权实时核验）、`POST .../acceptance-service/restart`（严格按 `snapshot_manifest_ref` 还原并重置 24h 时钟，不可还原则报 `422 SNAPSHOT_RESTORE_UNAVAILABLE`）、`ACCEPTANCE_DECIDE` 决议（通过/退回原版补场景/逾期放弃，保留下一版草稿）、2/5/10 日逾期站内提醒与标记、`POST .../reopen` 重开（含旧 MR 未合并依赖确认）及 `GET .../retention` 90d/365d 生命周期与审计清理策略 | `F-34`~`F-39`、`F-45`、`V2-010`、`S29`~`S32`、`S61`~`S63`、`S74`、`S75`、`S79`、`S85`、`S86` |
| **后端** | `W3A-BE-4` OpenAPI v2.3 与故障注入测试 | 更新 `contracts/openapi.json`（v2.3）；补齐 `tests/test_wave3_delivery.py`、`tests/test_wave3_acceptance.py`（故障注入：批准超 24h、目标分支前进、推送超时丢回执、部分交付、原 MR 开放/已合并/关闭/含他人提交、服务到期重启与快照损坏阻塞、90d/365d 边界） | 门禁 G3A 后端全绿 |
| **前端** | `W3A-FE-1` 真实交付确认、对账与四分支界面 | 同步 OpenAPI v2.3 类型与 V2-3 错误码映射；落地真实交付钴蓝主路径与 `--sim` 靛紫强隔离横幅、24h 批准倒计时与首次写入前停止；增强 `DeliveryLedger`（`WRITE_UNKNOWN` 琥珀锁止 + `[只读对账]`、部分交付补缺/终止恢复卡、只读合并状态刷新）；新增原 MR 四分支引导卡与**含他人提交深红停顿卡**；增强 `DeliveryCenterView` 完整对账筛选 | `F-28`~`F-33`、`F-40`、`S25`~`S28`、`S52`~`S60`、`S83`、`S84` |
| **前端** | `W3A-FE-2` 三合一验收工作区、24h 重启与重开界面 | 新建 `AcceptanceWorkspacePanel`（桌面 `1440×900` 与窄屏 `390×844` 证据先于决定）：并排业务系统预览 `↗` + 脱敏报告 + MR 核对与缺权阻塞态；验收服务 24h 独立倒计时与一键按原版本重启交互；验收通过 / 退回原版补复现步骤表单 / 2/5/10 日逾期标识与放弃确认；已完成/已取消任务重开弹窗与 90d 访问到期占位；Playwright 全场景 E2E 与双视口 A11y 走查 | `F-34`~`F-39`、`F-45`、`S29`~`S32`、`S61`~`S63`、`S74`、`S75`、`S85`、`S86` |

<a id="wave-3b试点基础设施实联与获准内部-gitlab-真实演练"></a>

#### Wave 3B：试点基础设施实联与获准内部 GitLab 真实演练（两步推进）

> **两步推进状态（2026-12-28 更新）**：
> 1. **Wave 3B 第一步（2026-12-27 已合入 `main` · 基线 `61a674f`）**：已按序合入后端 `663f48d` 与前端 `fc9bab8`，完成真实内部 GitLab / Docker / MinIO 双桶 / Temporal / OIDC 代码级适配器、`deploy/` 试点 Compose + Nginx 编排栈、`python -m orchestrail_v2.infra.preflight` 一键预检 CLI，以及前端路由级代码分割优化（消除 >500 kB 构建告警，主入口 20.78 kB / 最大包 142.79 kB）、企业 OIDC 登录态与管理员基础设施就绪面板；
> 2. **Wave 3B 第二步阶段进展（2026-12-28 `mn01` 阶段里程碑已合入 `main` · 合并基线 `3ab5dc7` / 分支 `young8i/mn01-executor-env` `c16b30e`，暂未签署全范围 G3）**：
>    - **已完成**：通过 `deploy/docker-compose.mn01.yml`、`deploy/mn01-preflight` 与 `deploy/mn01/*` 在 `mn01` 跑通全部 7 项 `infra.preflight` **`READY`（退出码 `0`）**——PG 16.16（`0001`→`0005`）、真实 GitLab CE 19.7.0（`2.77/4 GiB` 无 OOM + 四组实时 D2 权限通过）、Docker、RustFS 1.1.0 物理双桶（跨桶 `AccessDenied`）、Temporal 1.27.2、同机试点 OIDC、离线 AI（`engineer` 企业推理因共享认证文件已按主人决定暂缓）；跑通首单真实双仓交付 **`order-api !1` / `shop-web !1`** 达 **`ALL_VERIFIED`**（4 次操作 4 个唯一回执、双 `main` 未变、`mall-gateway` 零写入）；全量后端测试 **185/185** 通过（含 SQLite 与 PG 16.16）；
>    - **立即执行（剩余门禁 G3 真环境演练清单）**：基于新 `main`（`3ab5dc7`）立即在 `mn01` 补齐 **① 真实隔离样本、② 完整审计/日志与 SSE、③ 故障重试与对账、④ 真实 GitLab 原 MR 四分支（含他人提交阻塞）、⑤ 观察令牌收窄至项目级只读、⑥ `24h` 停服原版重启**，全部留证并确认 `V2-038` 四红线 `0` 触发后，完成 `V2-006`、`V2-010`、`V2-012` 终审签核与门禁 G3 退出。

| 工作包 | 实联对象 | `mn01` 当前进展与待补退出证据（2026-12-28） | 对应议题 |
| --- | --- | --- | --- |
| **`W3B-INFRA-1` Docker 隔离容器与原版重启** | 真实 **Docker 守护进程**（非 Root 容器 + 独立 `net-run-<run_id>` 网络） | **预检已 `READY`**；**待补**：真实 Docker 下双任务隔离、验收服务 `24h` 停服保留证据、按 `snapshot_manifest_ref` 原版本重启与不可还原 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞演练 | `V2-010`（待终审签核）、`V2-005` 复验 |
| **`W3B-INFRA-2` 独立 Temporal 服务端** | 真实 **Temporal 1.27.2 Server** + 独立 Worker 进程 | **预检已 `READY`**（非 root 启动脚本已修复合入）；**待补**：Worker 强杀重启 Replay 不重复开发/不重复交付及停写栅栏跨重启演练 | `V2-003` 复验、`V2-013` 复验 |
| **`W3B-INFRA-3` 真实对象存储物理双桶** | 真实 **RustFS 1.1.0**（S3 兼容 `evidence-clean` + `evidence-quarantine` 物理双桶与独立访问策略） | **预检已 `READY` 且跨桶实测返回 `AccessDenied`**；**待补**：真实隔离样本自动落隔离桶、普通入口禁显、独立安全员 `no-store`/CSP 复查替换与物理销毁清理演练 | `V2-011` 复验、`F-45` |
| **`W3B-INFRA-4` 同机试点 OIDC 实联** | `mn01` **同机试点 OIDC**（环回 HTTPS 仅限本人签发）+ 角色映射 | **预检已 `READY`**；**待补**：完整审计/日志脱敏核验与跨进程 SSE 撤权 `< 1s` 即时遮蔽演练 | `V2-002` 复验 |
| **`W3B-PILOT-1` 获准内部 GitLab 真实演练** | `mn01` 真实 **GitLab CE 19.7.0**（`2.77/4 GiB` 无 OOM，双改码仓 `order-api`/`shop-web` + 仅联调仓 `mall-gateway`） | **已达成阶段里程碑**：四组实时 D2 权限校核与 `403` 非管理员拦截通过，首单真实双仓交付 `order-api !1` / `shop-web !1` 达 `ALL_VERIFIED`（4 次操作 4 个唯一回执、双 `main` 未变、`mall-gateway` 零写入）；**待补**：故障重试与只读对账、真实原 MR 四分支（含他人提交深红阻塞）、观察令牌收窄至项目级只读及完整三合一验收/结案演练 | `V2-006`、`V2-012`（待终审签核） |

### 3.3 合并顺序

1. **已完成（2026-12-26）**：合入本批次 V2-3 PM 前置文档（计划 + UX + UI + API 契约），并取得主人对 §6 全部 5 项前置决策（**D1–D5 均采用推荐方案，2026-12-26 已拍板**）的正式签核；
2. **已完成（2026-12-26 · 门禁 G3A 已签核合入 `main` · 基线 `4f7c9d2`）**：后端按序完成 `W3A-BE-1` → `W3A-BE-4`（`8727f1b`，固化 `contracts/openapi.json` v2.3），前端基于 v2.3 完成 `W3A-FE-1` → `W3A-FE-2`（`a5b969d`），双分支按序 `--no-ff` 集成并通过 **门禁 G3A**（后端 112/112 + 前端 81/81 + 契约 E2E 14/14 + 合并态真实后端 E2E 5/5，`V2-038` 四红线为 0）后快进合入本地 `main`；
3. **已完成（2026-12-27 已合入 `main` · 当前基线 `61a674f`）**：按序集成后端 `663f48d` 与前端 `fc9bab8`，完成 Wave 3B 第一步“代码级实联适配与本地编排栈准备”（`deploy/` 试点 Compose + Nginx 编排栈、`python -m orchestrail_v2.infra.preflight` 一键预检 CLI、真实 GitLab/Docker/MinIO/Temporal/OIDC 适配器收口及前端路由级代码分割优化），后端 135/135（含 PG16）+ 前端 92/92 Vitest（0 条 >500 kB 告警）+ 16/16 契约 E2E + 5/5 合并态真实后端 E2E 全绿；
4. **进行中（2026-12-28 阶段里程碑已合入 `main` · 合并基线 `3ab5dc7`） · Wave 3B 第二步 `mn01` 真环境实联与剩余门禁 G3 演练**：已获主人授权 `--no-ff` 合入 `young8i/mn01-executor-env`（`c16b30e` → `3ab5dc7`），完成 `mn01` 七项 `infra.preflight` 全绿 `READY` 与首单真实双仓交付 `order-api !1` / `shop-web !1` `ALL_VERIFIED`（全量后端 185/185 通过）；下一步立即基于新 `main` 在 `mn01` 补齐剩余 6 项门禁 G3 演练（真实隔离样本、完整审计/日志与 SSE、故障重试与对账、真实 GitLab 原 MR 四分支含他人提交阻塞、观察令牌收窄至项目级只读、`24h` 停服原版重启），逐项核验 **门禁 G3** 与 `V2-038` 四红线 `0` 触发后，由 PM 将最终实测证据写入 [open-decisions.md](../decisions/open-decisions.md#评审记录)。

---

## 4. 分层验证策略与测试/构建控频红线

### 4.1 四层验证矩阵

| 层级 | 触发时机 | 后端命令 / 检查 | 前端命令 / 检查 | 控频红线 |
| --- | --- | --- | --- | --- |
| **L0 静态检查** | 每次代码改动后 | `uv run ruff check src tests` + OpenAPI Schema 校验 + Markdown 链接校验 | `npm --prefix frontend run typecheck` + `eslint` | 秒级轻量，允许频繁运行 |
| **L1 局部快测** | 单个子模块/接口完成 | `uv run pytest tests/test_wave3_delivery.py -q`（或目标单文件） | `npm --prefix frontend test -- <目标测试>` | 开发中严禁反复跑全量测试或重建 Docker/Temporal/MinIO 容器 |
| **L2 波次集成** | Wave 3A / 3B 单波收口前 | PG16 + 本地 bare Git + Fake GitLab 故障注入集成测试（Wave 3A）；Docker + Temporal + MinIO + 真实 GitLab 集成测试（Wave 3B） | Playwright 真实后端 E2E（覆盖真实交付/对账/四分支/三合一验收/24h 重启 + 双视口截图） | 每波收口集中运行一次；发现批量错误须归类共因一次修齐再复跑 |
| **L3 合并与 G3 门禁** | 合入主干 / G3 签收前 | 全量 `uv run pytest -v` + 试点真实演练日志审计脚本（断言 `V2-038` 四红线计数全为 `0`） | `npm --prefix frontend run build` + 全量单测 + 全量 E2E + `1440×900` & `390×844` A11y 检查 | 仅在合并与门禁签收节点执行；**严禁删除、跳过或放宽任何既有测试断言** |

### 4.2 代码健康与安全防膨胀红线

- 后端单文件 ≤ 500 行：真实交付、对账与四分支独立落盘至 `src/orchestrail_v2/api/delivery_real.py`，验收/重启/重开/留存独立落盘至 `src/orchestrail_v2/api/acceptance.py`，严禁继续向 `api/app.py` 或 `api/simulation.py` 无限堆砌代码；
- 前端单组件 ≤ 400 行：按 `v2-3-ui-spec.md` 拆分为独立业务面板组件；
- 真实交付安全红线：所有 Git 凭据必须通过临时进程级 `GIT_ASKPASS` 注入并在 `finally` 中立即销毁，日志/审计/错误响应与前端 DTO 强制脱敏扫描，严禁泄露任何 Token 或私钥。

---

## 5. 门禁 G3 退出清单（V2-3 首版完整交付试点版验收标准）

### 5.1 `V2-038` 四条止损红线硬核验（一票否决，任一 `> 0` 立即终止放行）

| 止损红线 | 审计校验方式与数据来源 | 门禁要求 |
| --- | --- | --- |
| **1. 越权写入** | 核查 `control_audit`、GitLab 推送记录与 Worktree 变更：非本人代办、缺写权/缺交付权仓库写入、仅联调仓写入、跨版沿用授权写入次数 | **严格为 `0`** |
| **2. 重复外部写入** | 核查 `delivery_attempts`、`delivery_observations` 与 GitLab 分支/MR 历史：因超时、重试、双窗口并发或响应丢失导致的重复分支推送或重复 MR 创建次数 | **严格为 `0`** |
| **3. 过期/失效批准生效** | 核查所有 `mode='REAL'` 写入记录的 `binding_hash`、审批签发时间（`≤ 24h`）、目标分支 Head 与权限状态：超期、提交漂移、目标前进或撤权后仍执行写入的次数 | **严格为 `0`** |
| **4. 关键证据泄露** | 核查 `evidence-quarantine` 访问审计、普通接口响应体、SSE 帧与交付日志：未脱敏原件出现在普通入口/本人视图、隔离桶被非独立安全员读取、或 Git 凭据进入日志/工作区的次数 | **严格为 `0`** |

### 5.2 分维度功能与基础设施实联验收清单

- [ ] **真实整单交付与风控（`S25`、`S28`、`S52`~`S57`）**：单仓与双仓获准任务均可通过本人一次确认生成并核实真实 MR；无需改动仓（`PLANNED_NOOP`）不建空 MR；批准超 24h（`S25`）或获批后目标分支前进（`S57`）立即中止写入并报对应错误码；首次写入前可停止（`S54`），条件未变可沿用有效检查重新确认（`S55`）；模拟交付仍保持 `real_remote_writes == 0` 且与真实态视觉强隔离；全系统无任何 Merge 或部署操作（`V2-019`）。
- [ ] **写入未知对账与部分交付（`S26`、`S27`、`S58`、`S59`）**：模拟推送/建 MR 响应丢失立即暂停后续仓库写入并显示 `WRITE_UNKNOWN` 琥珀锁止；只读对账唯一匹配直接补记 `MR_VERIFIED`（零重复写入），权威未生效允许本人发起只补缺项（`S58`），多候选/不匹配持续阻塞；部分交付终止必填原因、遗留 MR 核对与处理计划，**不自动关闭 MR、不删分支**，不计入成功交付（`S59`）。
- [ ] **三合一验收工作区与只读合并跟踪（`S29`、`S30`、`S83`、`S84`）**：全部必要 MR 核实且三项访问权齐全后激活三合一验收页；缺任一仓只读权阻塞验收（`S30`）；只读刷新合并状态准确更新 `observed_at` 与 `merge_state`（失败保留上次时间并标未知）；外部已合并但本人未验收仍保持待验收（`S84`），验收通过与合并独立判断（`S83`）。
- [ ] **24h 验收服务保留与原版本重启（`S61`、`S62`、`V2-010`）**：服务就绪起独立计时 24h（晚于 MR 核实则从就绪起算）；到期仅停容器不删证据；本人有权时按 `snapshot_manifest_ref` 一键原版本重启并重新计 24h、不重建 MR；快照/节点不可还原时明确阻塞且不替换最新分支。
- [ ] **验收退回与原 MR 四分支再交付（`S31`、`S60`、`S74`、`S79`、`V2-012`）**：退回留在原版补复现步骤与预期/实际差异（保留下一版草稿不启动）；修复后经完整复测、重新独立审查与重新确认交付；真实靶标仓逐项实测四分支——开放无他人改动更新原 MR、已合并基于合入结果另建关联 MR、关闭未合并新分支另建不重开、**开放含他人提交触发深红阻塞且零强推覆盖**。
- [ ] **逾期、重开与证据生命周期（`S32`、`S63`、`S75`、`S85`、`S86`）**：满 2/5/10 日仅提醒本人、满 10 日标记逾期且不自动通过/转交；已完成任务由仍有提单权的本人说明理由重开（原条件未满足回原版累计修复次数，新目标新建版本，旧 MR 未合并需显式确认依赖）；结案 90 天后关闭本人普通访问、审计 365 天保留与到期清理日志可核验。
- [ ] **Wave 3B 基础设施全量实联与 `mn01` 剩余门禁 G3 演练（当前暂未签署全范围 G3）**：
  - [x] **2026-12-28 已达成（基线 `3ab5dc7`）**：`mn01` 七项 `infra.preflight` 全部 `READY`（退出码 `0`：PG 16.16 `0001`→`0005`、真实 GitLab CE 19.7.0 `2.77/4 GiB` 无 OOM + 四组实时 D2 权限通过、Docker、RustFS 1.1.0 物理双桶跨桶 `AccessDenied`、Temporal 1.27.2、同机试点 OIDC、离线 AI；`engineer` 企业推理因共享认证文件已按主人决定暂缓），首单真实双仓交付 `order-api !1` / `shop-web !1` 达 `ALL_VERIFIED`（4 次操作 4 个唯一回执、双 `main` 未变、`mall-gateway` 零写入），全量后端测试 **185/185** 通过；
  - [ ] **待立即补齐（剩余 6 项 `mn01` G3 真环境演练）**：① 真实隔离样本（RustFS 1.1.0 物理双桶落隔离/复查/替换清理）；② 完整审计/日志脱敏与跨进程 SSE 撤权遮蔽；③ 真实故障重试与写入未知只读对账；④ 真实 GitLab CE 19.7.0 原 MR 四分支（含他人提交深红阻塞）；⑤ 观察令牌收窄至项目级只读核验；⑥ 真实 Docker 下 `24h` 停服后按 `snapshot_manifest_ref` 原版本重启（含不可还原阻塞）——全部通过后完成 `V2-006`、`V2-010`、`V2-012` 终审签核入档。

---

<a id="6-开工前待主人拍板的前置决策清单"></a>

## 6. V2-3 开工前置决策清单（D1–D5 · 2026-12-26 已拍板）

**2026-12-26 主人已正式拍板 V2-3 全部 5 项前置决策（D1–D5 均采用推荐方案 A）**，并授权立即合入规划文档、启动 Wave 3A 前后端开发：

| 序号 | 决策议题 | 状态 | 拍板结论（采用推荐方案 A） | 备选方案与取舍说明 |
| --- | --- | --- | --- | --- |
| **D1** | **Wave 3A 与 Wave 3B 是否采用“先本地仿真、后真实实联”两阶段推进？** | **2026-12-26 已拍板** | **按两波推进**：Wave 3A 先基于本地真实 bare Git + 进程内 Fake GitLab REST API 协议桩跑通全链路并通过门禁 G3A，再在 Wave 3B 对接真实内网服务与基础设施；立即合入规划文档并派发 Wave 3A | **备选（B）**：等真实内网 GitLab 与全部基础设施到位后再同步开工 Wave 3A。取舍：方案 A 可立即并行推进研发并在本地做可控故障注入（超时、丢回执、他人提交），不阻塞排期 |
| **D2** | **获准试点项目、内部 GitLab 沙箱靶标仓与凭据注入方式** | **2026-12-26 已拍板** | **项目级受控专用交付令牌 + 实时校核本人权限**：指定 1 个非生产核心试点项目及 2 个真实测试改码仓 + 1 个仅联调仓作为内部 GitLab 沙箱靶标；凭据采用项目级受控专用交付令牌（最小 `write_repository` + `api`，严禁 Merge/Admin 权限，运行时注入不落盘）并实时校核用户本人 GitLab 权限 | **备选（B）**：直接使用用户个人 OAuth 委托 Token 执行推送。取舍：方案 A 凭据权限面最小且可严格禁止 Merge/强推，同时仍通过独立权限查询接口实时核验本人具备该仓交付权（满足 `V2-018`/`V2-019`） |
| **D3** | **Wave 3B 四项待补齐基础设施的实联优先级** | **2026-12-26 已拍板** | **按序推进实联**：`1. 内部 GitLab 靶标仓 → 2. Docker 容器隔离与原版重启 → 3. 真实 MinIO 双桶 → 4. 独立 Temporal 服务与企业 OIDC` | **备选（B）**：先统一搭建完整 Kubernetes/Docker Compose 试点集群，再一次性联调四项基础设施。取舍：方案 A 优先打通 V2-3 核心待签核议题 `V2-006`/`V2-010`/`V2-012`，风险暴露更早 |
| **D4** | **验收服务 24h 停服后“必要测试数据快照”还原边界（`V2-010`）** | **2026-12-26 已拍板** | **严格按 `V2-089` 阻塞，绝不降级**：试点项目优先采用容器化隔离测试库或幂等测试数据初始化脚本（记录于 `snapshot_manifest_ref`）；若依赖不可还原的共享外部测试库，重启接口严格返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞，绝不降级替换最新分支或脏环境 | **备选（B）**：允许用户在共享外部测试库场景下仅还原应用镜像并勾选“接受当前外部测试库数据”。取舍：方案 A 严格坚守 `V2-089`“无法还原则阻塞”的产品红线，零口径妥协 |
| **D5** | **V2-3 试点评估样本量、观察周期与默认值确认** | **2026-12-26 已拍板** | **锁定首期试点范围与 6 项默认时限**：锁定 **1 个项目、2–3 名研发、观察 2 周且至少完成 5 单**（含至少 1 次双仓交付、1 次退回再交付、1 次停服重启）；沿用 [产品决策#试点默认值](../decisions/architecture-decisions.md#试点默认值) 6 项默认试点时限（批准 24h、服务 24h、提醒 2/5/10 日、证据留存 90d/365d） | **备选（B）**：缩短试点评估为 1 周或先仅跑 2 张单仓任务。取舍：方案 A 样本足以同时验证双仓对账、退回四分支与原版重启三类关键风险 |

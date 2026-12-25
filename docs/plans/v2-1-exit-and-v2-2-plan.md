# Orchestrail V2-1 生产化短收口与 V2-2 受控开发验证版实施计划

**版本**　v1.0（L3 里程碑规格） · 更新于 2026-12-25  
**关联文档**　[实施状态](../../IMPLEMENTATION_STATE.md) · [整合版 PRD](../product/orchestrail-v2-prd.md) · [首版功能清单](../product/orchestrail-v2-feature-list.md) · [核心架构 RFC](../architecture/rfc-core-design.md) · [V2-1/V2-2 API 契约](../architecture/api-contract-v2-1-to-v2-2.md) · [V2-2 UX 流程](../design/v2-2-ux-flows.md) · [V2-2 增量 UI 规范](../design/v2-2-ui-spec.md)

---

## 1. 阶段定位、已拍板前提与外部可见变化

### 1.1 主人已拍板基线（2026-12-25）

1. **顺序推进**：先完成 **Wave 0（V2-1 生产化短收口）**，再正式推进 **Wave 1 ~ Wave 3（V2-2 受控开发验证版）**。
2. **范围收口**：`V2-096`（外部单据主动刷新 / `F-08`）、`V2-056`（取消中保存重做草稿 / `F-20`）、`V2-058`（开发中改版逐项沿用旧改动 / `F-10`）**全部后移至 V2-4**，不纳入本计划。
3. **锁定技术栈**：
   - 后端与基础设施：**Python 3.12 + FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16 + Temporal + MinIO + Docker 沙箱**；
   - 前端工程：**React + TypeScript + Vite**（完全遵循 [DESIGN.md](../design/DESIGN.md) 视觉 Token 与组件规范）。
4. **技术议题分工**：`V2-002`/`V2-006`/`V2-007`/`V2-013` 方向已签核；`V2-003`/`V2-004`/`V2-005`/`V2-008`/`V2-009`/`V2-011` 按 [RFC](../architecture/rfc-core-design.md) 推荐草案在 V2-2 落地并取得实测签核证据；`V2-010` 隔离测试服务启动与反代纳入 V2-2，24h 停服后原版本重启闭环留待 V2-3；`V2-012` 留待 V2-3。

### 1.2 外部可见变化（前后对比）

| 阶段 | 交付前现状（提交 `8f722ff`） | 交付后用户可见能力 |
| --- | --- | --- |
| **Wave 0（V2-1 短收口）** | 本地 SQLite、`X-Actor-Id` 演示头、内存态 SSE、263 行单文件演示页（未订阅 SSE 与断线禁提交） | 生产级 PostgreSQL 16 持久化、真实会话登录与多角色识别、正式 React/TS/Vite 工作台（四大只读入口）；浏览器双窗口撤权即刻遮蔽受限正文与待办、断线显式标明“待同步”并禁用提交 |
| **Wave 1~3（V2-2 验证版）** | 只读视图，所有写决议固定返回 `405` | 在隔离沙箱内打通单人任务受控研发闭环：提单草稿与准入、规则版本冻结、只读规划与方案/用例确认、受控多仓开发与本人代码接手/交还、隔离测试服务 + Ego 浏览器自动测试、三类故障分流与 3 轮有限修复计次、独立只读审查与异议复审、MinIO 双桶自动脱敏与隔离复查、项目可选检查配置与紧急停用、**模拟交付（显式靛紫隔离、真实远端写入为 `0`）**及非成功结案 |

---

## 2. 改动范围、基建复用与本期不做

### 2.1 仓库目录边界与并行防冲突约定

各角色严格在约定路径内作业，禁止跨界修改热点文件：

| 角色 / 团队 | 允许修改与新建路径 | 严禁触碰路径 | 热点契约同步方式 |
| --- | --- | --- | --- |
| **产品经理（PM）** | `docs/**`、`IMPLEMENTATION_STATE.md` | `src/**`、`tests/**`、`frontend/**`、`alembic/**` | 以 `docs/architecture/api-contract-v2-1-to-v2-2.md` 作为单一来源（SSOT） |
| **后端开发（`orchestrail后端开发`）** | `pyproject.toml`、`uv.lock`、`src/orchestrail_v2/**`、`alembic/**`、`alembic.ini`、`tests/**`、`deploy/**` | `frontend/**`、`docs/decisions/architecture-decisions.md` | 若发现契约需调整，先更新 OpenAPI 并同步 PM 修订契约文档后再合并 |
| **前端开发（`orchestrail前端开发`）** | `frontend/**`（独立 React + TypeScript + Vite 工程及前端单测/E2E） | `src/orchestrail_v2/**`（除 Wave 0 收尾静态托管入口对接由后端配合）、`tests/**` | 严格消费后端生成的 OpenAPI 类型与 `api-contract-v2-1-to-v2-2.md` 错误码 |

### 2.2 已有基建与 V1 复用锚点

1. **仓内直接演进的既有代码**：
   - `src/orchestrail_v2/domain/models.py`：保留 `RunStatus`、`ACTIVE_RUN_STATUSES`、`DeliveryMode`、`DeliveryEffectKeys` 并补全状态转换与错误码常量；
   - `src/orchestrail_v2/persistence/models.py`：保留 9 张既有表与 `uq_active_run_per_task` 部分唯一索引，按 `RFC §2` 补齐缺失的 11 张控制面表并纳入 Alembic 迁移；
   - `src/orchestrail_v2/delivery/dry_run.py` 与 `port.py`：V2-2 模拟交付直接复用 `DryRunDeliveryAdapter`（物理无网络、无凭据、零写入）；
   - `src/orchestrail_v2/delivery/builtin_gitlab.py`：保留供 V2-3 接入真实内部 GitLab，**V2-2 阶段严禁在任务流程中启用真实写路径**；修正 `pyproject.toml` 将 `httpx` 从 `dev` 组移入运行时 `dependencies`。
2. **V1 固定提交 `e450d1c` 改造复用**（按 [V1 复用参考图](../references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)）：
   - 改造复用：`run-store` 租约/fencing/intent 幂等思路、`observability` 单调序列与 `Last-Event-ID`、`workspace-manager` 防路径逃逸 Worktree、`sandbox-runtime` 非 Root Docker 沙箱、`artifact-store` 短期签名与 `no-store`/CSP 响应头；
   - 明确淘汰：Julep 外部编排运行时、外部 `internal_gitlab` MCP 进程、V1 单层 Run-only 模型与多人审批逻辑。

### 2.3 本期明确不做（严禁混入排期）

1. **已停用 8 项多人旧规则**：`V2-026`、`V2-027`、`V2-076`~`V2-081`。
2. **已后移至 V2-4 的 3 项边界功能**：`F-08`（`V2-096` 外部单据主动刷新）、`F-10`（`V2-058` 开发中改版逐项沿用旧改动）、`F-20`（`V2-056` 取消中保存重做草稿）。
3. **留待 V2-3 真实试点阶段的能力**：真实 GitLab 远端推送与 MR 写入、写入未知远端对账与部分交付补缺、三合一正式用户验收与验收退回原 MR 四分支再交付（`V2-012`）、验收服务 24h 到期后原版本重启闭环（`V2-010` 后半段，V2-2 仅预留 `snapshot_manifest_ref`）。
4. **首版全局非目标**：代码 Merge、生产部署、跨项目改码、代授外部权限、通用可视化工作流设计器、跨节点热迁移。

---

## 3. 分波次拆包、依赖拓扑与合并顺序

### 3.1 依赖拓扑

```mermaid
flowchart TB
  P0["PM P0 基线与契约（已完成）\n计划 + UX + UI + API 契约"] --> W0B["Wave 0 后端\nPG16/Alembic + OAuth/RBAC\n+ 跨进程 SSE + 修正 httpx"]
  P0 --> W0F["Wave 0 前端\nReact+TS+Vite 骨架 + DESIGN.md\n+ SSE 撤权隐藏/断线禁提交"]
  W0B --> G0{"门禁 G0：V2-1 生产化退出\n双窗口浏览器撤权/断线复验通过"}
  W0F --> G0
  G0 --> W1B["Wave 1 后端\n提单准入/规则冻结 + 独立预确认 Outbox\n+ 幂等/乐观锁 + 项目配置/紧急停用"]
  G0 --> W1F["Wave 1 前端\n工作台增强 + 提单草稿/准入\n+ 方案/用例编辑与重拟 Diff"]
  W1B --> W2B["Wave 2 后端\nTemporal 编排 + Worktree 授权交集\n+ 接手停写栅栏 + Ego测试/3轮计次\n+ 独立审查 + MinIO 脱敏双桶 + 模拟交付"]
  W1B --> W2F["Wave 2 前端\n接手停写面板 + 多轮 AC/修复矩阵\n+ 审查异议 + 脱敏隔离/安全复查\n+ 模拟交付态 + 管理中心"]
  W1F --> W2F
  W2B --> W3["Wave 3 联合联调与沙箱验收\nS07~S24 / S33~S50 · 零远端写入断言"]
  W2F --> W3
  W3 --> G2{"门禁 G2：V2-2 退出签收\n更新 open-decisions.md 实测证据"}
```

### 3.2 各波次详细工作包与退出标准

#### Wave 0：V2-1 生产化短收口（进行中）

| 角色 | 工作包 | 核心交付物 | 退出验收标准 |
| --- | --- | --- | --- |
| **后端** | `W0-BE-1` 数据库生产化 | 修正 `pyproject.toml`（`httpx` 移入运行时依赖，加入 `psycopg[binary]`/`alembic`）；接入 PostgreSQL 16 与 Alembic 迁移；落齐 `RFC §2` 全部控制面表结构与索引/约束 | 本地 PG16 空库执行 `alembic upgrade head` 一次成功；`uq_active_run_per_task` 与 `ck_fix_rounds_bound` 在 PG16 实测拦截并发冲突 |
| **后端** | `W0-BE-2` 真实会话与多角色 RBAC | 实现 `GET /v2/me` 与 HttpOnly Session/OAuth 鉴权中间件；支持 6 类角色矩阵（本人/配置员/项目管理员/运维/独立安全员/审计员）；`X-Actor-Id` 与 `/v2/_sandbox/access` 严格限定仅测试/开发环境显式开关启用 | 无登录默认 `401`；他人直达 `403 OWNER_ONLY_FORBIDDEN`；只读/运维/安全/审计账号 `can_decide=false` 且拒绝代办 |
| **后端** | `W0-BE-3` 跨进程 SSE 与 OpenAPI | 将 `InvalidationBroker` 升级为基于 PG `LISTEN/NOTIFY`（或可插拔通道）的跨进程事件分发；导出稳定 OpenAPI JSON 供前端生成 TS 类型 | 跨进程触发撤权能在 `< 1s` 内向订阅端推送无正文 `permission_invalidated`；`Last-Event-ID` 补读准确 |
| **前端** | `W0-FE-1` 工程骨架与 `DESIGN.md` 落地 | 初始化 `frontend/`（React 19/18 + TypeScript + Vite）；完整落地 `DESIGN.md` CSS Tokens、字阶、桌面 `1440×900` & 窄屏 `390×844` 壳层与 6 大基础组件 | `npm run build` 零错误；视觉对比与 `DESIGN.md` 一致；OpenAPI 自动生成 API 类型 |
| **前端** | `W0-FE-2` 只读工作区与 SSE 安全态 | 接入 `/v2/me`、`/v2/inbox`、`/v2/tasks`、`/v2/tasks/{id}`、`/v2/deliveries`、`/v2/projects/{id}/readiness` 及 `/v2/tasks/{id}/events`；实现撤权即时遮蔽受限内容与断线标明“待同步”并禁用提交 | 真实浏览器双窗口（王工 + 李工、王工双窗口）实测通过 `S01`~`S06`、`S30`、`S38`、`S51`，通过 **门禁 G0** |

#### Wave 1：V2-2 控制面、提单准入与独立预确认

| 角色 | 工作包 | 核心交付物 | 对应功能 / 议题 |
| --- | --- | --- | --- |
| **后端** | `W1-BE-1` 提单、草稿与准入 | `POST/PATCH /v2/tasks`、重复来源校验 `sources/check-duplicates`、准入校验与规则版本冻结 `pinned_policy_release_id`、准入恢复 `admission/resume`（不含 `F-08` 摘要刷新） | `F-05`、`F-06`、`F-07`、`V2-003` |
| **后端** | `W1-BE-2` 版本、预确认与 Outbox | `POST /v2/tasks/{id}/revisions`（不含 `F-10` 沿用旧改动）、下一版草稿、用例编辑与 `todo_version` 递增、开测前仅补步骤（`S68`）、统一裁决 `POST /v2/decisions/{id}/resolve` + `idempotency_operations` + `outbox_commands` 投递器 | `F-09`、`F-11`、`F-12`、`F-17`、`V2-007`、`V2-013` |
| **后端** | `W1-BE-3` 治理与规则配置 | 项目可选检查配置 `POST /v2/projects/{id}/policy-packs`（编译期硬拦截削弱 4 项必做门禁）、紧急停用 `POST /v2/admin/emergency-halts`、软预算放行 `POST /v2/admin/budget-overrides` | `F-42`、`F-43`、`F-44`、`V2-003` |
| **前端** | `W1-FE-1` 提单、版本与方案确认界面 | 工作台搜索/筛选/分页；提单与草稿离开拦截、外部来源重复拆单提示、准入阻塞修复与继续；方案与用例编辑器、首次确认前重拟 Diff 对比、开测前补步骤局部重确认、版本切换与历史横幅 | `F-01`、`F-02`、`F-05`~`F-07`、`F-09`、`F-11`、`F-12` |

#### Wave 2：V2-2 编排执行、授权隔离、测修审查、脱敏与模拟交付

| 角色 | 工作包 | 核心交付物 | 对应功能 / 议题 |
| --- | --- | --- | --- |
| **后端** | `W2-BE-1` Temporal 编排与执行节点 | Temporal Workflow/Activity 集成、执行节点心跳注册与能力匹配粘性绑定、`attempt_fence_token` 停写栅栏、本人接手/交还接口与差异核对、暂停/恢复/取消（不含 `F-20` 草稿）与运维失联安全结束核实接口 | `F-16`、`F-18`、`F-19`、`V2-003`、`V2-005` |
| **后端** | `W2-BE-2` 逐仓授权交集与基线拦截 | 确认仓 ∩ `repo_write_grants(revision_id)` ∩ 实时外部写权交集校验；隔离 Worktree 挂载（仅联调只读）；增补仓库、基线变化与跨业务影响阻塞待办 | `F-13`、`F-14`、`F-15`、`V2-004` |
| **后端** | `W2-BE-3` 隔离测试服务、Ego 测试与 3 轮计次 | Docker 隔离网络测试服务启动 + `/preview/{lease_id}/*` 本人鉴权反代（预留 `snapshot_manifest_ref`）；Ego 浏览器自动测试调度；三类故障分流（`FUNCTIONAL_FAILURE`/`ENV_INTERRUPTED`/`EVIDENCE_INCOMPLETE`）、环境中断最多自动重试 1 次、`fix_round_ledger` 首次实际改码原子扣次 | `F-21`~`F-24`、`V2-009`、`V2-010`(前半段) |
| **后端** | `W2-BE-4` 独立审查、MinIO 脱敏双桶与模拟交付 | 只读 `INDEPENDENT_REVIEWER` 会话隔离与异议复审；MinIO `evidence-clean` / `evidence-quarantine` 自动脱敏流水线、原版补采与安全人员 `no-store` 只读复查；交付只读预检 + `binding_hash` 计算 + `DryRunDeliveryAdapter` 模拟交付与非成功结案 | `F-25`~`F-28`、`F-30`(模拟)、`F-38`、`F-45`、`V2-008`、`V2-011` |
| **前端** | `W2-FE-1` 接手、测试审查与模拟交付界面 | 增补仓库/基线/业务影响确认流；本人接手停写等待与交还冲突核对面板；多轮 AC Matrix 与修复计数（`1/3`）；独立审查异议复审；脱敏隔离占位与安全人员 `no-store` 复查页；模拟交付靛紫隔离结果与非成功结案；项目可选检查配置与管理中心（停用/软预算/节点失联核实/脱敏审计） | `F-13`~`F-16`、`F-18`、`F-19`、`F-22`~`F-28`、`F-30`(模拟)、`F-38`、`F-42`~`F-45` |

#### Wave 3：V2-2 联合沙箱联调与退出验收

- **靶标沙箱**：在无生产仓凭据的隔离双仓靶标项目中运行完整端到端演练（单仓与双仓各 1 轮，含 `shop-web`、`order-api` 及仅联调 `mall-gateway`）。
- **合并顺序**：
  1. 先合 PM P0 文档与契约分支；
  2. 合后端 Wave 0（含 Alembic 初始迁移与 OpenAPI 导出）→ 合前端 Wave 0 → 跑通 **门禁 G0**；
  3. 按依赖合后端 Wave 1 → 前端 Wave 1 → 后端 Wave 2（按 `W2-BE-1` → `W2-BE-2` → `W2-BE-3` → `W2-BE-4`）→ 前端 Wave 2；
  4. 合并前复跑全量门禁，完成 **门禁 G2** 后由 PM 将实测证据写入 [open-decisions.md](../decisions/open-decisions.md#评审记录)。

---

## 4. 分层验证策略与测试/构建控频红线

### 4.1 四层验证矩阵

| 层级 | 触发时机 | 后端命令 / 检查 | 前端命令 / 检查 | 控频红线 |
| --- | --- | --- | --- | --- |
| **L0 静态检查** | 每次改动后 | `ruff check` / 类型检查（`mypy` 或 `pyright`）+ 链接/Schema 校验 | `tsc --noEmit` + `eslint` | 轻量秒级，允许频繁执行 |
| **L1 局部快测** | 单个模块/接口开发完成 | `uv run pytest tests/<目标模块>.py -q` | `vitest run <目标组件/store>` | 开发中只跑受影响单测，**严禁每改一行跑全量 E2E 或重启整套 Docker/Temporal** |
| **L2 集成测试** | 单个 Wave 结束前 | 真实 PG16 + MinIO + Temporal 隔离集成测试（含并发竞争、部分唯一索引、幂等键冲突） | Playwright 双窗口撤权/断线/桌面与窄屏双视口测试 | 每个 Wave 收口集中跑一次，失败需修复所有报错后再重跑 |
| **L3 合并与阶段门禁** | 合入主干 / 阶段退出前 | `uv run pytest -v` 全量通过 + 沙箱端到端场景脚本断言 `real_remote_writes == 0` | `npm run build` + 全量单测 + 双视口（`1440×900` / `390×844`）视觉与 A11y 检查 | 仅在合并/签收节点执行；**严禁删除、跳过或放宽既有测试断言** |

### 4.2 代码健康与防膨胀红线

- 单一后端路由或服务文件超过 500 行前须按领域拆分（`tasks` / `plans` / `decisions` / `handover` / `testing` / `reviews` / `deliveries` / `admin`），禁止继续向 `api/app.py` 无限堆砌路由；
- 单一前端页面组件超过 400 行须按 `DESIGN.md` 组件边界拆分为独立模块；
- 任何写接口无 `Idempotency-Key`、无 `state_version` 校验或未做服务端实时鉴权，合并门禁一票否决。

---

## 5. V2-1 退出与 V2-2 退出验收清单

### 5.1 门禁 G0：V2-1 生产化短收口验收清单

- [ ] `alembic upgrade head` 在全新 PostgreSQL 16 数据库无错建表，既有 8 项单测与新增 PG 并发约束测试全绿；
- [ ] 无有效会话访问任一 `/v2/*`（除 `/v2/health`）返回 `401`；`X-Actor-Id` 与 `/v2/_sandbox/access` 在生产配置下彻底关闭；
- [ ] 真实浏览器覆盖 `S01`~`S06`、`S30`、`S38`、`S51`：王工/李工严格隔离、只读权不可代办、多次执行/隔离原件/`PLANNED_NOOP` 如实展示；
- [ ] 真实浏览器双窗口复验撤权：后端撤权后旧窗口通过 SSE 收到无正文 `permission_invalidated` 并立即隐藏受限正文与待办；断网后页面标明“待同步”且所有操作按钮禁用；
- [ ] 全过程零执行启动、零外部写入，`POST /v2/decisions/{id}/resolve` 返回 `405 READ_ONLY_MILESTONE_V2_1`。

### 5.2 门禁 G2：V2-2 受控开发验证版退出验收清单

> **铁律断言**：V2-2 全部验收跑批结束后，全局审计日志与 `delivery_attempts` 必须断言 **`real_remote_writes == 0`**，真实 GitLab 远端分支与 MR 新增数为 `0`，没有任何模拟任务进入 `WAITING_ACCEPTANCE` 或计入成功交付。

| 验证维度 | 必验场景编号 | 硬性通过标准 | 支撑签核议题 |
| --- | --- | --- | --- |
| **提单准入与规则冻结** | `S33`、`S34`、`S14` | 缺项/预算/停用保留稳定单号并阻塞，恢复后须本人显式继续；首次进入规划冻结 `pinned_policy_release_id`；项目配置尝试关闭 4 项必做门禁被硬拦截；紧急停用实时生效且不改冻结规则 | `V2-003` |
| **方案确认与并发控制** | `S07`、`S08`、`S35`、`S36`、`S37`、`S66`~`S68` | 确认生效前业务代码写入为 `0`；退回重拟同 Run 保留历史；开测前补步骤仅重确认变化用例；双窗口竞争确认与切版仅首个生效；`outbox_commands` 回执丢失重启仅启动开发 `1` 次 | `V2-007`、`V2-013` |
| **逐仓写授权与只读隔离** | `S09`、`S10`、`S11` | 未确认仓库、缺写权仓库、仅联调仓（`mall-gateway`）写入均为 `0`；撤权立即停写；新版不沿用旧版 `repo_write_grants` | `V2-004` |
| **本人接手与失联恢复** | `S12`、`S13`、`S39`、`S40`、`S43`~`S47` | 未收节点停写回执前禁止本人改码；本人接手期间 Agent 全单停写；交还后人工改动一并测审；节点失联不凭超时放行，须运维提交独立终止证据后方可重做 | `V2-005` |
| **隔离测试、Ego 自动化与 3 轮修复** | `S15`、`S16`、`S19`、`S48` | 三类故障准确分流；同轮跨仓自动改码仅扣 `1` 次，环境重试（≤1 次）/补证/人工改码不扣，重做不重置；第 3 轮耗尽锁定自动改码通道并引导本人接手 | `V2-009`、`V2-010`(隔离启动) |
| **独立审查与交付绑定** | `S17`、`S18`、`S21`、`S22`、`S50` | 开发自查或缺失人工改动核对均不可放行；异议提交独立复审不可人工改判；缺任一变更仓交付权限整单阻塞；交付预检输出完整 `binding_hash` | `V2-008` |
| **自动脱敏与双桶物理隔离** | `S20`、`S49` | 含明文手机号/订单号原件自动入 `evidence-quarantine` 且普通入口不可见、无正文泄露；优先按原版补采脱敏副本；独立安全人员仅受限只读且强制 `no-store` | `V2-011` |
| **模拟交付与非成功结案** | `S23`、`S24`、`S32` | 模拟交付走 `DryRunDeliveryAdapter`，显式标明 `SIMULATION` 且 `real_remote_writes == 0`、无 MR、不进入验收；正式任务未启用真实交付显示待交付阻塞；全仓无需改动支持无需改动结案 | `V2-006`(模拟隔离) |
| **已后移边界确认（负向验证）** | `V2-096`/`V2-056`/`V2-058` | 界面与 API **不包含**外部摘要刷新按钮、取消中重做草稿输入与开发中改版逐项沿用旧改动流，且对应替代路径（手工登记/取消后重做/新版重规划）完整可用 | 范围收口确认 |

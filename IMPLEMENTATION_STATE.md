# Orchestrail V2 实施状态

更新于 2026-12-27 · [工作区](README.md) · [文档目录](docs/README.md) · [V2-3 试点实施计划](docs/plans/v2-3-pilot-delivery-plan.md) · [试点部署编排](deploy/README.md) · [V2-1/V2-2 历史实施计划](docs/plans/v2-1-exit-and-v2-2-plan.md)

**2026-12-27 主人已授权将通过隔离集成验收的 V2-3 Wave 3B 第一步（基线 `61a674f`，按序保留后端 `663f48d` → 前端 `fc9bab8` 合并历史）合入本地 `main`，当前处于暂停待命状态，待主人备齐内网靶标环境后启动 Wave 3B 第二步真实内网联调与门禁 G3 终审。** Wave 3B 第一步全量复验通过：**后端 135/135（含真实 PostgreSQL 16.16 与 Alembic `0001_wave0`~`0004_v2_3_pilot_delivery`、`deploy/` 试点 Compose + Nginx 编排栈与 `python -m orchestrail_v2.infra.preflight` 一键预检 CLI） + 前端路由级代码分割消除 >500 kB 告警（主入口 20.78 kB / 最大包 142.79 kB）、92/92 Vitest + 16/16 契约 E2E + 5/5 合并态真实后端 E2E 全绿**，`V2-038` 四条止损红线（越权写入、重复外部写入、过期/失效批准生效、关键证据泄露）实测均为 **0**。下一步待主人提供内网靶标环境信息（按 D3 优先级：内部 GitLab 靶标仓 → Docker → MinIO 双桶 → Temporal/OIDC）即可直接启动 Wave 3B 第二步真实内网联调与门禁 G3 终审。

## 目前的依据

| 内容 | 状态 |
| --- | --- |
| 产品范围与流程 | [单人负责规则](docs/decisions/architecture-decisions.md#v2-102)已确认。已沉淀[整合版 PRD](docs/product/orchestrail-v2-prd.md)与[首版功能清单](docs/product/orchestrail-v2-feature-list.md)（首版 V2-1~V2-3 有效范围收敛为 **42 项**；原 63 个流程编号中 54 项留在首版、3 项已后移 V2-4、6 项停用，另停用 2 项架构级旧检查） |
| 正式后移至 V2-4 的边界项 | 2026-12-25 已拍板将[外部摘要刷新](docs/decisions/architecture-decisions.md#v2-096)（`F-08`）、[取消中保存重做草稿](docs/decisions/architecture-decisions.md#v2-056)（`F-20`）、[开发中改版沿用旧改动](docs/decisions/architecture-decisions.md#v2-058)（`F-10`）**全部后移至 V2-4**，V2-2/Wave 3A 负向核验已通过，不纳入 V2-3 |
| 设计规范与交互契约 | [UI 设计规范（DESIGN.md）](docs/design/DESIGN.md)、[V2-0 可交互高保真原型](docs/design/prototype/index.html)、[V2-2 核心交互流程](docs/design/v2-2-ux-flows.md)、[V2-2 增量界面规范](docs/design/v2-2-ui-spec.md)、[V2-3 核心交互流程规范](docs/design/v2-3-ux-flows.md)与[V2-3 增量界面规范](docs/design/v2-3-ui-spec.md)均已按门禁 G2 / G3A 落地验收 |
| 技术方案、栈选型与签核 | **V2-1/V2-2 范围议题均已取得实测留证并经门禁 G2 签核**（`V2-002`/`V2-007`/`V2-013` 已于真实 PG16 + 浏览器复验通过；`V2-003`/`V2-004`/`V2-005`/`V2-008`/`V2-009`/`V2-011` 与 `V2-010` 隔离启动部分已完成本地沙箱逻辑与契约实测留证）；**V2-3 核心议题 `V2-006`、`V2-010`（24h 停服后原版本重启闭环）、`V2-012`（验收退回原 MR 四分支再交付）已在门禁 G3A 完成本地真实 bare Git + Fake GitLab 协议桩与合并态浏览器复验**，待 Wave 3B 真实内网环境与 Docker/MinIO/Temporal/OIDC 实联后完成最终签核。详见[技术架构评审](docs/decisions/open-decisions.md)与 [V2-3 API 契约](docs/architecture/api-contract-v2-3-pilot.md) |
| 实施计划与测试基线 | [V2-3 首版完整交付试点版实施计划](docs/plans/v2-3-pilot-delivery-plan.md)（D1–D5 已拍板，**Wave 3A 门禁 G3A 于 2026-12-26 合入 `main`，Wave 3B 第一步于 2026-12-27 合入 `main` · 基线 `61a674f`**）与 [V2-3 API 与错误码契约](docs/architecture/api-contract-v2-3-pilot.md)为现行依据。既有证据包含 [V1 固定提交 `e450d1c` 底座核对](docs/references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)、[V2-0 增量隔离实验](experiments/v2-0-isolation/evidence-2026-12-25.json)（5/5 通过）、V2-2 门禁 G2 基线 `7824821`、Wave 3A 门禁 G3A 基线 `4f7c9d2` 及 **Wave 3B 第一步合入基线 `61a674f`**（后端 135/135 含 PG16 + 前端 92/92 Vitest 路由分割后主入口 20.78 kB / 最大包 142.79 kB、0 条 >500 kB 告警 + 16/16 契约 E2E + 5/5 合并态真实后端 E2E，`V2-038` 四红线实测均为 0） |
| 工程代码（已验收基线 `61a674f`） | 后端 `663f48d`（`src/orchestrail_v2/` 含 `infra/` 实联适配器与 `preflight` 一键预检 CLI、`migrations/versions/0001_wave0.py`~`0004_v2_3_pilot_delivery.py`、`contracts/openapi.json`、`deploy/` 试点 Compose + Nginx 编排栈、`sandbox_demo/`）与前端 `fc9bab8`（`frontend/` React + TypeScript + Vite 路由级代码分割、企业 OIDC 状态页与基础设施就绪面板）已按序合入 `61a674f` |

## 当前执行路线（详见[V2-3 实施计划](docs/plans/v2-3-pilot-delivery-plan.md)）

1. **已完成（已签核 G2 · 历史基线 `7824821`） · V2-1 生产化短收口 + V2-2 受控开发验证版**：Wave 0 → Wave 1 → Wave 2 全部交付合入，PG16 + Alembic + 真实会话鉴权 + 跨进程 SSE + 提单准入与规则冻结 + 独立预确认 Outbox + Worktree 授权交集 + 接手停写栅栏 + 隔离测试/3 轮计次 + 独立审查 + 脱敏双桶隔离 + 模拟交付（`real_remote_writes == 0`）全绿验收通过。
2. **已完成（2026-12-26 已签核 G3A 合入 `main` · 历史基线 `4f7c9d2`） · V2-3 Wave 3A（受控真实交付内核与三合一验收工作区）**：
   - **已拍板前置决策（D1–D5 · 2026-12-26）**：**D1** 两波推进（Wave 3A 本地协议桩过 G3A → Wave 3B 实联内网服务）；**D2** 项目级受控专用交付令牌（最小 `write_repository` + `api`，严禁 Merge/Admin，运行时注入不落盘）+ 实时校核本人权限；**D3** Wave 3B 实联优先级 `1. 内部 GitLab 靶标仓 → 2. Docker 容器隔离与原版重启 → 3. 真实 MinIO 双桶 → 4. 独立 Temporal 服务与企业 OIDC`；**D4** 共享外部测试库不可还原时严格按 `V2-089` 返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞绝不降级；**D5** 试点锁定 1 个项目、2–3 名研发、观察 2 周且至少完成 5 单，沿用 6 项默认时限（批准 24h、服务 24h、提醒 2/5/10 日、证据留存 90d/365d）。
   - **Wave 3A 已验收交付**：落地 Alembic 迁移 `0004_v2_3_pilot_delivery`、`DELIVERY_CONFIRM_REAL` 与 24h 批准有效期/目标分支漂移校验、逐仓幂等推送与 `reconcile` 写入未知对账/部分交付恢复、原 MR 四分支再交付（含他人提交阻塞）、三合一验收工作区、验收服务 24h 保留与基于 `snapshot_manifest_ref` 的原版本重启、只读合并状态刷新、验收通过/退回/重开/结案及 90d/365d 证据留存；基于本地真实 bare Git + Fake GitLab REST API 协议桩与合并态浏览器复验通过门禁 G3A（112 后端 + 81 前端 + 14 契约 E2E + 5 合并态真实后端 E2E，`V2-038` 四红线实测均为 0）。
3. **当前阶段 · V2-3 Wave 3B（第一步已合入 `main` · 当前基线 `61a674f` · 暂停待命等待内网环境接入）**：
   - **第一步（2026-12-27 已合入 `main` · 基线 `61a674f`）**：完成后端 `663f48d`（受控 GitLab / Docker / MinIO 双桶 / Temporal / OIDC 代码级适配器、`deploy/` 试点 Compose + Nginx 编排栈与 `python -m orchestrail_v2.infra.preflight` 一键预检 CLI，135/135 含 PG16）与前端 `fc9bab8`（路由级代码分割消除 >500 kB 构建告警、主入口 20.78 kB / 最大包 142.79 kB、企业 OIDC 登录态与管理员基础设施就绪面板，92/92 Vitest + 16/16 契约 E2E + 5/5 合并态真实后端 E2E）；
   - **第二步（暂停待命 · 待主人提供内网靶标环境后启动真实内网联调与门禁 G3 终审）**：待主人备齐内网靶标环境信息后，按 D3 拍板优先级（`GitLab 靶标仓 → Docker → MinIO 双桶 → Temporal/OIDC`）经 [试点部署编排](deploy/README.md) 与 `python -m orchestrail_v2.infra.preflight --json` 完成接入预检，启动真实内网联调，最终完成 `V2-006`/`V2-010`/`V2-012` 终审签核与 `V2-038` 四条止损红线 `0` 触发门禁 G3 验收。
4. **后续 · V2-4 策略与资源演进**：依赖 V2-3 试点达标且无止损事件后启动，统筹评估模板自动发布工具、执行节点池与后移 3 项（`F-08`/`F-10`/`F-20`）。

# Orchestrail V2 实施状态

更新于 2026-12-26 · [工作区](README.md) · [文档目录](docs/README.md) · [V2-3 试点实施计划](docs/plans/v2-3-pilot-delivery-plan.md) · [V2-1/V2-2 历史实施计划](docs/plans/v2-1-exit-and-v2-2-plan.md)

**2026-12-26 主人已正式签核通过 V2-3 Wave 3A（门禁 G3A），已将验证通过的集成基线 `4f7c9d2`（按序保留后端 Wave 3A `8727f1b` → 前端 Wave 3A `a5b969d` 合并历史）合入本地 `main`，并授权启动 Wave 3B。** 门禁 G3A 全量复验通过：**后端 112/112（含真实 PostgreSQL 16.16 与 Alembic 迁移 `0001_wave0`~`0004_v2_3_pilot_delivery`、本地真实 bare Git + Fake GitLab 协议桩故障注入） + 前端 81/81 + 契约 E2E 14/14 + 合并态真实后端 E2E 5/5（含 `REAL` 本地试点全链路）全绿**，`V2-038` 四条止损红线（越权写入、重复外部写入、过期/失效批准生效、关键证据泄露）实测均为 **0**。Wave 3B 采用两步推进：**第一步先完成代码级实联适配与本地编排栈准备 + 前端路由级代码分割优化，第二步待主人提供内网靶标环境后即执行真实内网环境联调**，补齐内部 GitLab 靶标仓、Docker 守护进程、真实 MinIO 双桶、独立 Temporal 服务端与企业 OIDC 实联复验。

## 目前的依据

| 内容 | 状态 |
| --- | --- |
| 产品范围与流程 | [单人负责规则](docs/decisions/architecture-decisions.md#v2-102)已确认。已沉淀[整合版 PRD](docs/product/orchestrail-v2-prd.md)与[首版功能清单](docs/product/orchestrail-v2-feature-list.md)（首版 V2-1~V2-3 有效范围收敛为 **42 项**；原 63 个流程编号中 54 项留在首版、3 项已后移 V2-4、6 项停用，另停用 2 项架构级旧检查） |
| 正式后移至 V2-4 的边界项 | 2026-12-25 已拍板将[外部摘要刷新](docs/decisions/architecture-decisions.md#v2-096)（`F-08`）、[取消中保存重做草稿](docs/decisions/architecture-decisions.md#v2-056)（`F-20`）、[开发中改版沿用旧改动](docs/decisions/architecture-decisions.md#v2-058)（`F-10`）**全部后移至 V2-4**，V2-2/Wave 3A 负向核验已通过，不纳入 V2-3 |
| 设计规范与交互契约 | [UI 设计规范（DESIGN.md）](docs/design/DESIGN.md)、[V2-0 可交互高保真原型](docs/design/prototype/index.html)、[V2-2 核心交互流程](docs/design/v2-2-ux-flows.md)、[V2-2 增量界面规范](docs/design/v2-2-ui-spec.md)、[V2-3 核心交互流程规范](docs/design/v2-3-ux-flows.md)与[V2-3 增量界面规范](docs/design/v2-3-ui-spec.md)均已按门禁 G2 / G3A 落地验收 |
| 技术方案、栈选型与签核 | **V2-1/V2-2 范围议题均已取得实测留证并经门禁 G2 签核**（`V2-002`/`V2-007`/`V2-013` 已于真实 PG16 + 浏览器复验通过；`V2-003`/`V2-004`/`V2-005`/`V2-008`/`V2-009`/`V2-011` 与 `V2-010` 隔离启动部分已完成本地沙箱逻辑与契约实测留证）；**V2-3 核心议题 `V2-006`、`V2-010`（24h 停服后原版本重启闭环）、`V2-012`（验收退回原 MR 四分支再交付）已在门禁 G3A 完成本地真实 bare Git + Fake GitLab 协议桩与合并态浏览器复验**，待 Wave 3B 真实内网环境与 Docker/MinIO/Temporal/OIDC 实联后完成最终签核。详见[技术架构评审](docs/decisions/open-decisions.md)与 [V2-3 API 契约](docs/architecture/api-contract-v2-3-pilot.md) |
| 实施计划与测试基线 | [V2-3 首版完整交付试点版实施计划](docs/plans/v2-3-pilot-delivery-plan.md)（D1–D5 已拍板，**门禁 G3A 于 2026-12-26 签核合入 `main`**）与 [V2-3 API 与错误码契约](docs/architecture/api-contract-v2-3-pilot.md)为现行依据。既有证据包含 [V1 固定提交 `e450d1c` 底座核对](docs/references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)、[V2-0 增量隔离实验](experiments/v2-0-isolation/evidence-2026-12-25.json)（5/5 通过）、V2-2 门禁 G2 基线 `7824821` 及 **Wave 3A 门禁 G3A 签核基线 `4f7c9d2`**（112 后端含 PG16 迁移 0004 + 81 前端 + 14 契约 E2E + 5 合并态真实后端 E2E 含 REAL 本地试点全链路，`V2-038` 四红线实测均为 0） |
| 工程代码（已验收基线 `4f7c9d2`） | 后端 `8727f1b`（`src/orchestrail_v2/`、`migrations/versions/0001_wave0.py`~`0004_v2_3_pilot_delivery.py`、`contracts/openapi.json` v2.3、`sandbox_demo/`）与前端 `a5b969d`（`frontend/` React + TypeScript + Vite）已按序合入 `4f7c9d2` 并通过门禁 G3A 签核 |

## 当前执行路线（详见[V2-3 实施计划](docs/plans/v2-3-pilot-delivery-plan.md)）

1. **已完成（已签核 G2 · 历史基线 `7824821`） · V2-1 生产化短收口 + V2-2 受控开发验证版**：Wave 0 → Wave 1 → Wave 2 全部交付合入，PG16 + Alembic + 真实会话鉴权 + 跨进程 SSE + 提单准入与规则冻结 + 独立预确认 Outbox + Worktree 授权交集 + 接手停写栅栏 + 隔离测试/3 轮计次 + 独立审查 + 脱敏双桶隔离 + 模拟交付（`real_remote_writes == 0`）全绿验收通过。
2. **已完成（2026-12-26 已签核 G3A 合入 `main` · 当前基线 `4f7c9d2`） · V2-3 Wave 3A（受控真实交付内核与三合一验收工作区）**：
   - **已拍板前置决策（D1–D5 · 2026-12-26）**：**D1** 两波推进（Wave 3A 本地协议桩过 G3A → Wave 3B 实联内网服务）；**D2** 项目级受控专用交付令牌（最小 `write_repository` + `api`，严禁 Merge/Admin，运行时注入不落盘）+ 实时校核本人权限；**D3** Wave 3B 实联优先级 `1. 内部 GitLab 靶标仓 → 2. Docker 容器隔离与原版重启 → 3. 真实 MinIO 双桶 → 4. 独立 Temporal 服务与企业 OIDC`；**D4** 共享外部测试库不可还原时严格按 `V2-089` 返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞绝不降级；**D5** 试点锁定 1 个项目、2–3 名研发、观察 2 周且至少完成 5 单，沿用 6 项默认时限（批准 24h、服务 24h、提醒 2/5/10 日、证据留存 90d/365d）。
   - **Wave 3A 已验收交付**：落地 Alembic 迁移 `0004_v2_3_pilot_delivery`、`DELIVERY_CONFIRM_REAL` 与 24h 批准有效期/目标分支漂移校验、逐仓幂等推送与 `reconcile` 写入未知对账/部分交付恢复、原 MR 四分支再交付（含他人提交阻塞）、三合一验收工作区、验收服务 24h 保留与基于 `snapshot_manifest_ref` 的原版本重启、只读合并状态刷新、验收通过/退回/重开/结案及 90d/365d 证据留存；基于本地真实 bare Git + Fake GitLab REST API 协议桩与合并态浏览器复验通过门禁 G3A（112 后端 + 81 前端 + 14 契约 E2E + 5 合并态真实后端 E2E，`V2-038` 四红线实测均为 0）。
3. **当前阶段 · V2-3 Wave 3B（两步推进：先代码级实联适配与本地编排栈准备 + 前端路由代码分割，再接内网真环境联调）**：
   - **第一步（立即启动 · 代码级实联适配、本地编排栈准备与前端路由代码分割）**：在不等待内网环境到位的前提下，先完成真实内部 GitLab / Docker / MinIO / Temporal / OIDC 的代码级实联适配与本地编排栈准备（`deploy/`），并同步落地前端路由级代码分割优化；
   - **第二步（待主人提供内网靶标环境后启动 · 真环境联调与门禁 G3 终审）**：按 D3 拍板优先级对接获准试点内部 GitLab 靶标仓、真实 Docker 守护进程容器隔离与原版重启、真实 MinIO 双桶、独立 Temporal 服务端与企业 OIDC，完成 `V2-006`/`V2-010`/`V2-012` 最终技术签核与 `V2-038` 四条止损红线 `0` 触发门禁 G3 验收。
4. **后续 · V2-4 策略与资源演进**：依赖 V2-3 试点达标且无止损事件后启动，统筹评估模板自动发布工具、执行节点池与后移 3 项（`F-08`/`F-10`/`F-20`）。

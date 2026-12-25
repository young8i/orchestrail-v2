# Orchestrail V2 实施状态

更新于 2026-12-25 · [工作区](README.md) · [文档目录](docs/README.md) · [下一阶段实施计划](docs/plans/v2-1-exit-and-v2-2-plan.md)

**已正式拍板进入「V2-1 生产化短收口 → V2-2 受控开发验证版」，Wave 0 前后端开发已派发，PM P0 文档与契约基线已齐备。** 2026-12-25 需求提出人已完成 4 项核心拍板：① 按先短收口 V2-1 生产化底座（PG16 + 真实会话鉴权 + React/TS/Vite 正式前端 + 浏览器 SSE 复验）再推进 V2-2 顺序执行；② 将 `V2-096`、`V2-056`、`V2-058` 全部正式后移至 V2-4；③ V2-2 技术按 [核心 RFC](docs/architecture/rfc-core-design.md) 推荐草案推进（`V2-003`/`V2-004`/`V2-005`/`V2-008`/`V2-009`/`V2-011` 方向确认待 V2-2 实测签核，`V2-010` 隔离启动纳入 V2-2、24h 原版重启留 V2-3，`V2-012` 留 V2-3），锁定后端 **PostgreSQL 16 + Temporal + MinIO + Docker 沙箱** 与前端 **React + TypeScript + Vite**；④ V2-1 脚手架与内置受控 Git 交付内核（[src/orchestrail_v2/](src/orchestrail_v2/)）已通过自动化测试（8/8 passed），当前已向后端与前端派发 Wave 0 收口任务。

## 目前的依据

| 内容 | 状态 |
| --- | --- |
| 产品范围与流程 | [单人负责规则](docs/decisions/architecture-decisions.md#v2-102)已确认。已沉淀[整合版 PRD](docs/product/orchestrail-v2-prd.md)与[首版功能清单](docs/product/orchestrail-v2-feature-list.md)（首版 V2-1~V2-3 有效范围收敛为 **42 项**；原 63 个流程编号中 54 项留在首版、3 项已后移 V2-4、6 项停用，另停用 2 项架构级旧检查） |
| 正式后移至 V2-4 的边界项 | 2026-12-25 已拍板将[外部摘要刷新](docs/decisions/architecture-decisions.md#v2-096)（`F-08`）、[取消中保存重做草稿](docs/decisions/architecture-decisions.md#v2-056)（`F-20`）、[开发中改版沿用旧改动](docs/decisions/architecture-decisions.md#v2-058)（`F-10`）**全部后移至 V2-4**，不纳入 V2-2 |
| 设计规范与交互契约 | [UI 设计规范（DESIGN.md）](docs/design/DESIGN.md)、[V2-0 可交互高保真原型](docs/design/prototype/index.html)、[V2-2 核心交互流程规范](docs/design/v2-2-ux-flows.md)与[V2-2 增量界面规范](docs/design/v2-2-ui-spec.md)已齐备 |
| 技术方案、栈选型与签核 | **4/12 项架构方向已签核**（`V2-002`、`V2-006` 内置 Git 推送 + GitLab API、`V2-007` 独立预确认 + Outbox、`V2-013` 三层并发控制）；**6 项 V2-2 方向已确认待实测签核**（`V2-003`/`V2-004`/`V2-005`/`V2-008`/`V2-009`/`V2-011`），`V2-010` 分阶段（V2-2 隔离启动 / V2-3 原版重启），`V2-012` 留 V2-3。技术栈已锁定：**PostgreSQL 16 + Temporal + MinIO + Docker 沙箱**、前端 **React + TypeScript + Vite**。详见[技术架构评审](docs/decisions/open-decisions.md)与 [V2-1/V2-2 API 契约](docs/architecture/api-contract-v2-1-to-v2-2.md) |
| 实施计划与测试基线 | [V2-1 收口与 V2-2 实施计划](docs/plans/v2-1-exit-and-v2-2-plan.md)已落盘。已核对 [V1 固定提交 `e450d1c` 底座证据](docs/references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)并跑通 [V2-0 增量隔离实验](experiments/v2-0-isolation/evidence-2026-12-25.json)（5/5 通过） |
| 工程代码（V2-1 脚手架） | `pyproject.toml` + `src/orchestrail_v2/` 已通过 `uv run pytest` 8/8（含真实本地 bare Git 仓库受控非强推验证）；Wave 0 生产化收口（PG16 + Alembic + 真实会话鉴权 + 跨进程 SSE + React/TS/Vite 前端工程）已派发实施 |

## 当前执行路线（详见[实施计划](docs/plans/v2-1-exit-and-v2-2-plan.md)）

1. **Wave 0 · V2-1 生产化短收口（进行中）**：后端接入 PostgreSQL 16 + Alembic、补齐核心控制面表、以真实会话与多角色 RBAC 替换 `X-Actor-Id`、升级跨进程 SSE 与修正 `httpx` 运行时依赖；前端基于 React + TypeScript + Vite 落地 `DESIGN.md` 骨架与 SSE 撤权即时隐藏/断线禁提交，完成双窗口浏览器复验。
2. **Wave 1 ~ Wave 3 · V2-2 受控开发验证版**：按 [API 契约](docs/architecture/api-contract-v2-1-to-v2-2.md)、[UX 流程规范](docs/design/v2-2-ux-flows.md)与[增量 UI 规范](docs/design/v2-2-ui-spec.md)，落地提单准入与规则冻结、独立预确认 Outbox、Worktree 授权交集、接手停写栅栏、Temporal 编排、隔离测试服务 + Ego 浏览器自动测试、3 轮有限修复计次、独立 Agent 审查、MinIO 自动脱敏双桶与模拟交付（真实远端写入为 `0`），覆盖 `S07`~`S24` 与 `S33`~`S50` 退出门禁。
3. **后续 · V2-3 首版完整交付**：将内置 `BuiltinGitLabDeliveryService` 接入获准试点项目的真实内部 GitLab，验证逐仓幂等推送/MR、写入未知对账、验收服务 24h 原版本重启与退回再交付四分支（`V2-006`、`V2-010`、`V2-012`）。

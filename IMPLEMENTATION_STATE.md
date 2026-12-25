# Orchestrail V2 实施状态

更新于 2026-12-25 · [工作区](README.md) · [文档目录](docs/README.md)

**[V2-1 只读任务工作区脚手架与内置受控 Git 交付内核](src/orchestrail_v2/)已启动并通过自动化测试（8/8 passed）。** 2026-12-25 需求提出人已签核 `V2-002`、`V2-006`（取消外部 MCP 依赖，在 V2 后端直接内置受控 Git CLI 推送 + 内部 GitLab REST API）、`V2-007`（控制面独立预确认 + Outbox）与 `V2-013` 四项核心架构方向；其余 8 项技术议题保持 RFC 草案待 V2-2/V2-3 实测签核。

## 目前的依据

| 内容 | 状态 |
| --- | --- |
| 产品范围与流程 | [单人负责规则](docs/decisions/architecture-decisions.md#v2-102)已确认。已沉淀[整合版 PRD](docs/product/orchestrail-v2-prd.md)（含 Non-goals 与 V2-0~V2-4 排期框架）及 [45 项功能清单](docs/product/orchestrail-v2-feature-list.md)。原 63 个流程编号中 57 项适用、6 项停用，另停用 2 项架构级旧检查 |
| 未生效的范围建议 | [三项延期建议](docs/history/first-release-workflow-review.md#建议后移的三项能力)仍待拍板。首版继续保留[外部摘要刷新](docs/decisions/architecture-decisions.md#v2-096)、[取消中保存重做草稿](docs/decisions/architecture-decisions.md#v2-056)、[改版时选择沿用旧改动](docs/decisions/architecture-decisions.md#v2-058)（功能清单中标注为“待确认是否后移”） |
| 设计规范与原型 | [UI 设计规范（DESIGN.md）](docs/design/DESIGN.md)与[V2-0 可交互高保真原型](docs/design/prototype/index.html)已完成并通过浏览器自动检查与独立视觉评审迭代 |
| 技术方案与签核 | **4/12 项架构方向已签核**（`V2-002`、`V2-006` 内置 Git 推送 + GitLab API、`V2-007` 独立预确认 + Outbox、`V2-013` 三层并发控制）；已核对 [V1 固定提交 `e450d1c` 底座实测证据](docs/references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)并跑通 [V2-0 增量隔离实验](experiments/v2-0-isolation/evidence-2026-12-25.json)（5/5 通过）。其余 8 项详见[核心 RFC](docs/architecture/rfc-core-design.md) |
| 工程代码（V2-1） | 已初始化 `pyproject.toml` + `src/orchestrail_v2/`（三层数据模型、单人实时鉴权、SSE 断点续传与无敏感正文失效通知、只读任务工作区 Web 页、内置 `BuiltinGitLabDeliveryService` 与 `DryRunDeliveryAdapter`），`uv run pytest` 8/8 通过（含真实本地 bare Git 仓库受控非强推验证） |

## 下一步建议

1. **V2-1 真实联调收口**：接入本地 PostgreSQL 与 OAuth 会话替换演示头 `X-Actor-Id`，在真实浏览器双窗口验证撤权 SSE 即时隐藏与断线禁提交。
2. **启动 V2-2 受控开发验证版**：补齐提单准入、规则版本冻结、方案确认 Outbox 投递、执行节点工作区隔离与逐仓授权交集（`V2-003` ~ `V2-005`）、Ego 浏览器自动测试、3 轮有限修复计次与独立审查（`V2-008` ~ `V2-011`），先跑通模拟交付（零远端写入）。
3. **推进 V2-3 首版完整交付**：将内置 `BuiltinGitLabDeliveryService` 接入获准试点项目的真实内部 GitLab，验证逐仓幂等推送/MR、写入未知对账、验收服务原版本重启与退回再交付四分支（`V2-006`、`V2-012`）。

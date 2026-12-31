# Orchestrail V2 文档目录

[工作区](../README.md) · [实施状态](../IMPLEMENTATION_STATE.md) · [工作区约定](../AGENTS.md)

**了解业务**　从[核心流程](product/core-workflow.md)看一张任务如何交付。

**跟进技术评审**　先看[首轮结论](decisions/open-decisions.md#首轮技术架构评审结论)和[并发模型推演](decisions/open-decisions.md#并发模型推演)，再查[隔离验证用例](architecture/verification-plan.md#首轮隔离验证)或[全部议题](decisions/open-decisions.md#技术评审议题)。

## 现行产品要求

| 查什么 | 主要维护文档 |
| --- | --- |
| 首版完整需求、非目标与里程碑排期框架 | [整合版 PRD](product/orchestrail-v2-prd.md)汇总定位、权限、主流程、Non-goals 与 V2-0 ~ V2-4 排期框架 |
| 研发拆分与验收颗粒度 | [首版功能清单](product/orchestrail-v2-feature-list.md)按 8 大能力域列出 45 项功能编号、规则依据、场景与里程碑（首版有效 42 项，3 项已正式后移 V2-4） |
| 首版处理什么、从哪里进入 | [产品规格](product/orchestrail-v2-product-architecture-proposal.md)概括范围、入口和完成标准 |
| 本人要做什么，何时需要另行处理 | [核心流程](product/core-workflow.md)说明正常路径和异常入口 |
| 哪条规则适用、哪些条目停用 | [产品决策](decisions/architecture-decisions.md)按业务主题维护现行规则、编号和[试点默认值](decisions/architecture-decisions.md#试点默认值) |
| 如何开测、复测、查看证据和验收 | [自动化测试与验收需求](product/orchestrail-v2-automated-testing.md)是正式需求 |
| 当前状态还能做什么 | [任务状态模型](product/task-state-model.md)区分任务、需求版本、执行及各阶段的恢复条件 |

规则以产品决策及正式需求为准。变更规则时从对应条目修改，再同步受影响的状态和场景。保留原有编号以便追溯。

## 技术评审与验证

| 文档 | 用途 |
| --- | --- |
| [技术架构评审](decisions/open-decisions.md) | 统一维护 V2-002 至 V2-013 的签核状态、技术栈锁定、G2 实测留证边界与评审记录 |
| [平台管理台「业务项目与仓库可视化接入」实施计划](plans/v2-web-project-onboarding-plan.md) | 基于最新 `main`（`2dc74027`）全仓后端/`mn01`/前端代码接缝只读审计，定义 Web 管理台可视化接入 1..N 业务项目与双令牌只写托管架构、受控 RFC1918 私网 HTTP 自由录入与可选附加白名单围栏、`ProjectGitLab` 跨进程热刷新、Wave W-1~W-3 分波契约、门禁 `G-WPO` 与已签核 O1–O4 决策（`O1=A, O2=B, O3=A, O4=A` · `oil-plan` L3 交付物，对应事项 237） |
| [平台管理台「业务项目与仓库可视化接入」核心交互流程规范](design/v2-web-project-onboarding-ux-flows.md) | 定义管理员从项目列表（受保护 `mall-core` 只读 vs 业务项目治理）、三步向导、只读辅助拉取受保护分支与 SHA-256、一键只读 Step-1 脱敏诊断与修复闭环、启用 `SIMULATION` 试点到轮换/停用/撤出与并发中断恢复的全流程（`oil-ux` 交付物） |
| [平台管理台「业务项目与仓库可视化接入」增量界面规范](design/v2-web-project-onboarding-ui-spec.md) | 沿用 R3-03 现代效能工作台与 `≤ 400` 行 / `0` 条 `>500 kB` 红线，定义管理中心「项目接入」台账、懒加载三步向导抽屉、只写密码框与已配置/更换切换态、R1 命令白名单行编辑器、Step-1 6 项诊断明细条及 `1440×900` / `390×844` 无障碍与零泄密 DOM 验收标准（`oil-ui` 交付物） |
| [平台管理台「业务项目与仓库可视化接入」API 与错误码契约](architecture/api-contract-v2-web-project-onboarding.md) | 衔接 `contracts/openapi.json`（`2dc74027`，63 路径键 / 65 操作 / 183 Schema / 7 类 SSE / 56 错误码）100% 向后兼容增量契约，新增 6 个路径键 / 9 个管理台项目接入操作（`63 → 69` 路径键、`65 → 74` 操作）、write-only 凭据零回显与脱敏 6 项 Step-1 诊断 Schema、引用计数热同步与 `mn01` M-2 衔接契约及 9 个新增语义错误码（`56 → 65`） |
| [通用单仓/多仓真实业务项目执行与交付实施计划](plans/v2-generic-business-repo-plan.md) | 基于 `8f80041`（兼容 `634c1c6`）全仓双仓硬编码只读审计，定义通用 `1..N` 真实业务项目架构（首靶单仓 `crb/hospital_case_management`，无缝兼容多仓）、Wave R-1~R-3 分波计划、跨平台执行节点与受控精确 `host:port` HTTP 边界、四层验证矩阵与 R1–R4 待拍板决策（`oil-plan` 交付物） |
| [通用单仓/多仓真实业务项目核心交互流程规范](design/v2-generic-business-repo-ux-flows.md) | 定义真实项目准入自诊断、单仓 vs 多仓提单、单仓精简强确认 vs 多仓逐仓写授权、自定义构建/自测失败分类（环境失败不扣次 vs 代码失败）、不可重试保留现场引导与有/无预览双态验收流程（`oil-ux` 交付物） |
| [通用单仓/多仓真实业务项目增量界面规范](design/v2-generic-business-repo-ui-spec.md) | 沿用 R3-03 现代效能工作台与 `≤ 400` 行 / `<500 kB` 红线，定义动态 `1..N` 仓库卡、项目配置只读摘要、懒加载构建自测命令日志抽屉及 `BrowserRunnerStatusStrip.tsx:106` / `EgoLiteTakeoverDrawer.tsx:180-183` 不可重试「保留现场并联系维护者」文案修正规格（`oil-ui` 交付物） |
| [通用单仓/多仓真实业务项目 API 与错误码契约](architecture/api-contract-v2-generic-business-repo.md) | 衔接 `contracts/openapi.json`（`8f80041`，61 路径 / 169 Schema / 7 类 SSE / 49 错误码）100% 向后兼容增量契约，新增项目清单与脱敏命令日志端点、通用仓库/命令配置与执行结果字段及 7 个语义错误码 |
| [全栈基础设施接线、独立执行节点解耦与 Ego Lite 实施计划](plans/v2-fullstack-node-egolite-plan.md) | 基于 `17c7993` 只读代码接缝审计与 `ego-browser` v2.3.1 规范，定义 28443 全栈 `7/7` 基础设施接线（Track A）、控制面与独立执行节点解耦及 Temporal 调度（Track B）、Ego Lite 浏览器自测驱动（Track C）、分波计划与 F1–F4 待拍板决策（`oil-plan` 交付物） |
| [全栈基础设施、独立执行节点与 Ego Lite 交互流程](design/v2-fullstack-node-egolite-ux-flows.md) | 定义 `7/7` 基础设施就绪与缺失自愈流、独立执行节点派发/Temporal 调度与节点离线恢复流、Playwright vs Ego Lite 切换与受阻接管流、以及 DryRun 与 REAL 全链路防呆（`oil-ux` 交付物） |
| [全栈基础设施、独立执行节点与 Ego Lite 增量界面规范](design/v2-fullstack-node-egolite-ui-spec.md) | 继承 `DESIGN.md` 与 R3-03 现代效能工作台规范（单组件 ≤ 400 行、0 条 >500 kB 告警），定义管理中心 `7+1` 探针矩阵与节点表、执行节点/Temporal 状态条、浏览器驱动徽章与 Ego Lite 接管抽屉、脱敏截图视图与双视口 A11y（`oil-ui` 交付物） |
| [全栈基础设施、独立执行节点与 Ego Lite API 契约](architecture/api-contract-v2-fullstack-egolite.md) | 衔接 `contracts/openapi.json`（`17c7993`），定义执行节点注册/心跳/优雅下线、Temporal 调度投影、`browser_runner` 配置与证据字段、`7+1` 探针、无正文 `execution_node_updated` SSE 帧与 7 个新增语义错误码 |
| [真实 AI 执行器实施计划](plans/v2-real-ai-executor-plan.md) | 定义可插拔真实 AI 执行器架构（`AIExecutorPort`、三 Profile 隔离、OpenAI 兼容 API / 受控本地 CLI 驱动、预算与脱敏守卫）、双仓实测验收与 A1–A3 待拍板决策（`oil-plan` 交付物） |
| [真实 AI 体验与增量界面规范](design/v2-real-ai-ux-ui-spec.md) | 继承 `DESIGN.md` 定义规划/改码/审查实时执行进度卡、软硬预算消耗条与不扣修复次数的异常恢复态、管理中心 `ai_executor` 脱敏行与双视口 A11y 检查项（`oil-ux` + `oil-ui` 交付物） |
| [真实 AI API 与错误码契约](architecture/api-contract-real-ai-executor.md) | 衔接 `contracts/openapi.json`（`79171c8`），定义向后兼容的 AI 执行扩展字段、`ai_executor` 脱敏探针、无正文 `ai_execution_updated` SSE 帧与新增语义错误码 |
| [V2-3 首版完整交付试点版实施计划](plans/v2-3-pilot-delivery-plan.md) | 明确 V2-3 范围（`F-28`~`F-39`/`F-40`/`F-45`）、Wave 3A/3B 拆包、控频红线、门禁 G3 与开工前待拍板决策 |
| [V2-3 API 与错误码契约](architecture/api-contract-v2-3-pilot.md) | 衔接 `contracts/openapi.json`（`083b131`），固化 V2-3 真实交付、对账、三合一验收、原版本重启与原 MR 四分支唯一联调契约 |
| [V2-3 核心交互流程规范](design/v2-3-ux-flows.md) | 定义 V2-3 真实整单交付、写入未知对账、三合一验收、24h 原版本重启、退回四分支再交付与重开流程（`oil-ux` 交付物） |
| [V2-3 增量界面规范](design/v2-3-ui-spec.md) | 继承 `DESIGN.md` 定义真实/模拟视觉强区隔、三合一验收布局、对账与四分支停顿卡、24h 双时钟与 A11y 检查项（`oil-ui` 交付物） |
| [V2-1 收口与 V2-2 实施计划](plans/v2-1-exit-and-v2-2-plan.md) | 已验收基线（G2）：Wave 0（V2-1 生产化短收口）与 Wave 1~3（V2-2 受控开发验证版）拆包与门禁留档 |
| [V2-1/V2-2 API 与错误码契约](architecture/api-contract-v2-1-to-v2-2.md) | 已验收基线（G2）：Wave 0 与 Wave 1~2 前后端联调接口、SSE 帧格式、幂等/乐观锁与统一错误码 |
| [核心技术架构 RFC](architecture/rfc-core-design.md) | 详述物理数据模型草案、V2-003 至 V2-012 工程设计、增补 API 与组件矩阵 |
| [候选技术架构](architecture/technical-proposal.md) | 保留总体部署边界、数据所有权与设计推演背景 |
| [技术验证与试点计划](architecture/verification-plan.md) | 安排演练、区分模拟与真实交付，核对阶段退出条件和试点指标 |
| [UI 设计规范（DESIGN.md）](design/DESIGN.md) | 定义视觉北极星、色彩与排版 Token、核心业务组件语法与响应式约束 |
| [V2-2 核心交互流程规范](design/v2-2-ux-flows.md) | 定义 V2-2 写操作与全部异常恢复交互路径（`oil-ux` 交付物） |
| [V2-2 增量界面规范](design/v2-2-ui-spec.md) | 继承 `DESIGN.md` 补充 V2-2 新增页面、高频组件布局与表单/错态/断线态规范（`oil-ui` 交付物） |
| [V2-0 可交互高保真原型](design/prototype/index.html) | 自包含 HTML 原型，覆盖 5 大入口、双示例任务（王工/李工）及 S02/S04/S23/S27/S31 演练 |
| [用户旅程与任务工作区](product/orchestrail-v2-user-journeys.md) | 用双仓订单查询评审页面与操作，数据和布局仅供评审 |
| [业务验证场景](product/review-scenarios.md) | 按[首版必验](product/review-scenarios.md#首版必验)、[异常恢复](product/review-scenarios.md#异常恢复)、[扩展场景](product/review-scenarios.md#扩展场景)查预期行为，S 编号用于定位复现步骤 |

## 历史依据与原始材料

以下资料用于追溯。旧稿中的多人职责已由 [V2-102](decisions/architecture-decisions.md#v2-102) 更新。

- [决策依据与备选方案](history/decision-basis.md)保留原有场景、来源和取舍。[第一、二轮评审](history/decision-review-agenda.md)保留当时的选项和讨论顺序。
- [单人负责精简评审](history/first-release-workflow-review.md)记录已生效的变更与未采纳的延期建议。[调整前原文](history/previous-workflow.md)留存被替代的条文。
- [采访底稿](research/orchestrail-v2-automated-testing-interview.md)与[确认大纲](research/orchestrail-v2-automated-testing-outline.md)保留原话和需求形成过程。
- [V1 复用参考图](references/v1-reuse-map.md)是查阅相邻 V1 的唯一入口。工作区的 `archive/` 仅用于核对迁移前原文。

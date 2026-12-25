# V1 复用参考图

**用途**　这份清单是 Orchestrail V2 查阅 V1 设计和源码的唯一入口。V2 的产品目标、需求和技术决策仍以本工作区文档为准。V1 只提供可以重新评估的实现经验。

**V1 参考快照**　orchestrail-platform 分支 codex/execution-node-routing，提交 e450d1ce9235c5ecd7eb1efe1c78c3a41a8de0ef。下面的本地链接指向当前 V1 工作树。需要复核历史实现时，使用这个提交读取文件。

## 使用规则

1. 先从 V2 的产品需求和开放决策出发，再打开本清单中的 V1 链接。
2. 看到“设计参考”时，只借鉴问题拆分和约束思路。看到“代码候选”时，再评估模块边界、测试覆盖和改造成本。
3. 任何采用 V1 设计或代码的决定，都要写入 V2 的产品决策或技术决策，并说明 V2 需要保留、改变和删除的部分。
4. V1 的 ADR、阶段编号、发布版本、历史数据和运行状态不自动成为 V2 的要求。
5. V1 工作树发生变化时，记录新的提交号。不要把未固定提交的源码复制到 V2。

## 总览设计

| V2 关注点 | V1 设计参考 | 参考级别 | V2 重新判断 |
| --- | --- | --- | --- |
| 产品边界、领域模型和所有权 | [V1 架构说明](../../../orchestrail-platform/docs/architecture.md) | 设计参考 | V2 以任务、需求版本和 Run 组织产品。重新定义业务对象，不直接移植 V1 的领域模型 |
| 已接受的工程决策 | [V1 架构决策](../../../orchestrail-platform/docs/architecture-decisions.md) | 设计参考 | 只阅读决策背景。V1 ADR 不改变 V2 的产品决策 |
| 执行节点和工作区部署 | [V1 执行节点部署手册](../../../orchestrail-platform/docs/execution-node-deployment.md) | 设计参考 | V2 需要单独设计测试服务、浏览器访问、服务保留期和节点故障恢复 |
| V1 阶段状态与验收记录 | [V1 实施状态](../../../orchestrail-platform/IMPLEMENTATION_STATE.md) | 背景资料 | 用于识别已验证的工程经验。V1 的阶段完成度不能当作 V2 的交付进度 |

## 能力复用清单

### 工作流、任务和执行

| V2 能力 | V1 代码或测试 | 参考级别 | 需要回答的问题 |
| --- | --- | --- | --- |
| 工作流定义与校验 | [Workflow Compiler](../../../orchestrail-platform/packages/workflow-compiler/src/orchestrail_workflow_compiler/compiler.py)、[Compiler Validation](../../../orchestrail-platform/packages/workflow-compiler/src/orchestrail_workflow_compiler/validation.py) | 代码候选 | V2 的方案确认、用例确认、自动化测试和用户验收怎样形成独立的流程定义 |
| 注册能力与发布物 | [Registry Core](../../../orchestrail-platform/packages/registry/src/orchestrail_registry/core.py)、[Registry Validation](../../../orchestrail-platform/packages/registry/src/orchestrail_registry/validation.py) | 代码候选 | V2 是否需要能力注册表。项目、Agent、测试环境和发布版本由谁维护 |
| 持久执行与阶段尝试 | [Run Store Service](../../../orchestrail-platform/packages/run-store/src/orchestrail_run_store/service.py)、[Run Store SQLAlchemy](../../../orchestrail-platform/packages/run-store/src/orchestrail_run_store/sqlalchemy.py)、[Attempt Fence](../../../orchestrail-platform/packages/run-store/src/orchestrail_run_store/attempt_fence.py)、[Run Projection](../../../orchestrail-platform/packages/run-store/src/orchestrail_run_store/run_projection.py) | 代码候选 | V2 的 Task、TaskRevision 和 Run 怎样关联。自动修复、复测、暂停和恢复如何保留同一条证据链 |
| 运行控制 API | [Durable Runs API](../../../orchestrail-platform/apps/api/src/orchestrail_api/durable_runs.py)、[Phase 03 API](../../../orchestrail-platform/apps/api/src/orchestrail_api/phase03.py)、[Phase 04 API](../../../orchestrail-platform/apps/api/src/orchestrail_api/phase04.py) | 代码候选 | V2 的任务命令、人工决定、服务重启和用户验收是否需要新的控制端口 |
| Worker 编排 | [Run Workflow](../../../orchestrail-platform/apps/workflow-worker/src/orchestrail_workflow_worker/run_workflow.py)、[Production Worker](../../../orchestrail-platform/apps/workflow-worker/src/orchestrail_workflow_worker/production.py) | 设计和代码参考 | 哪些逻辑属于确定性编排，哪些逻辑属于 Agent 测试执行。V2 不直接复制 V1 的阶段顺序 |

### Agent、上下文和权限

| V2 能力 | V1 代码或测试 | 参考级别 | 需要回答的问题 |
| --- | --- | --- | --- |
| Agent 执行抽象 | [Executor](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/executor.py)、[Ports](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/ports.py)、[Pipeline](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/pipeline.py) | 设计和代码参考 | V2 的开发 Agent、测试 Agent 和审查 Agent 是否共享执行端口。共享哪些状态，隔离哪些会话 |
| Provider 适配 | [Engineer Adapter](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/engineer_sdk.py)、[Codex Adapter](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/codex_sdk.py) | 代码候选 | V2 是否继续使用这些 Provider。Ego Lite 和 Ego 浏览器需要什么新的 Adapter 边界 |
| 计划、范围和验证 | [Planning](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/planning.py)、[Scope](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/scope.py)、[Validation](../../../orchestrail-platform/packages/coding-agent-executor/src/orchestrail_coding_agent_executor/validation.py) | 设计参考 | V2 的测试用例和用户补充场景怎样绑定到提交、复测和报告 |
| 上下文投影 | [Context Projector](../../../orchestrail-platform/packages/context-projector/src/orchestrail_context_projector/projector.py)、[Repository Projection](../../../orchestrail-platform/packages/context-projector/src/orchestrail_context_projector/repository_projection.py) | 代码候选 | V2 怎样向开发 Agent、浏览器测试 Agent 和审查 Agent 提供最小且可追溯的上下文 |
| 权限计算 | [Security Policy Compiler](../../../orchestrail-platform/packages/security-policy/src/orchestrail_security_policy/compiler.py) | 设计和代码参考 | 业务系统访问、测试数据、截图、代码和 MR 是否需要不同的权限集合 |

### 工作区、沙箱和测试环境

| V2 能力 | V1 代码或测试 | 参考级别 | 需要回答的问题 |
| --- | --- | --- | --- |
| Git 工作区 | [Workspace Manager](../../../orchestrail-platform/packages/workspace-manager/src/orchestrail_workspace_manager/manager.py)、[Workspace Models](../../../orchestrail-platform/packages/workspace-manager/src/orchestrail_workspace_manager/models.py) | 代码候选 | 前后端仓库如何进入同一测试工作区。测试完成、服务到期和任务结束时怎样清理 |
| 命令沙箱 | [Sandbox Runtime](../../../orchestrail-platform/packages/sandbox-runtime/src/orchestrail_sandbox_runtime/runtime.py)、[Command Policy](../../../orchestrail-platform/packages/sandbox-runtime/src/orchestrail_sandbox_runtime/command_policy.py)、[Sandbox Models](../../../orchestrail-platform/packages/sandbox-runtime/src/orchestrail_sandbox_runtime/models.py) | 设计和代码参考 | 后端服务、前端服务和浏览器测试需要的网络边界是什么。测试访问范围如何收紧 |
| Docker 隔离验证 | [Sandbox Runtime Test](../../../orchestrail-platform/tests/unit/test_sandbox_runtime.py)、[Docker Sandbox Test](../../../orchestrail-platform/tests/integration/test_docker_sandbox_phase02.py) | 测试证据 | V2 需要补充哪些服务启动、端口隔离、停服和按版本重启测试 |
| 节点部署 | [Compose Dockerfile](../../../orchestrail-platform/deploy/compose/Dockerfile.api)、[Web Dockerfile](../../../orchestrail-platform/deploy/compose/Dockerfile.web)、[Compose 配置](../../../orchestrail-platform/docker-compose.yml) | 设计参考 | V2 的测试节点是否沿用容器部署。镜像、缓存、日志和用户访问入口如何重新设计 |

### 证据、可观测性和交付

| V2 能力 | V1 代码或测试 | 参考级别 | 需要回答的问题 |
| --- | --- | --- | --- |
| Artifact 证据存储 | [Artifact Store Service](../../../orchestrail-platform/packages/artifact-store/src/orchestrail_artifact_store/service.py)、[Artifact Ports](../../../orchestrail-platform/packages/artifact-store/src/orchestrail_artifact_store/ports.py)、[Artifact Access](../../../orchestrail-platform/packages/artifact-store/src/orchestrail_artifact_store/access.py) | 代码候选 | 测试报告、预期和实际结果、截图、失败原因与复测结果怎样不可变保存和授权访问 |
| 事件与审计 | [Observability Events](../../../orchestrail-platform/packages/observability/src/orchestrail_observability/events.py)、[Observability SQLAlchemy](../../../orchestrail-platform/packages/observability/src/orchestrail_observability/sqlalchemy.py) | 代码候选 | 用户验收、服务重启和复测结果需要哪些事件。时间线怎样支持断线后继续查看 |
| Git 交付 | [Delivery Policy](../../../orchestrail-platform/packages/git-provider/src/orchestrail_git_provider/delivery.py)、[Git Models](../../../orchestrail-platform/packages/git-provider/src/orchestrail_git_provider/models.py)、[Git Provider Ports](../../../orchestrail-platform/packages/git-provider/src/orchestrail_git_provider/ports.py) | 设计和代码参考 | 交付审批、Push、MR 创建、远端对账和用户验收如何分别记录 |
| GitLab 对接 | [Internal GitLab Adapter](../../../orchestrail-platform/packages/git-provider/src/orchestrail_git_provider/internal_gitlab.py)、[Webhook](../../../orchestrail-platform/packages/git-provider/src/orchestrail_git_provider/webhook.py)、[GitLab Worker Delivery](../../../orchestrail-platform/apps/workflow-worker/src/orchestrail_workflow_worker/gitlab_delivery.py) | 代码候选 | V2 是否使用 GitLab。若使用，如何保留幂等、对账和权限边界 |
| 交付测试 | [Git Provider Phase 03 Test](../../../orchestrail-platform/tests/unit/test_git_provider_phase03.py)、[Phase 03 API Test](../../../orchestrail-platform/tests/contract/test_phase03_api.py) | 测试证据 | V2 需要增加哪些从测试报告到 MR 再到用户验收的端到端测试 |

### 控制台交互

| V2 能力 | V1 代码或测试 | 参考级别 | 需要回答的问题 |
| --- | --- | --- | --- |
| 任务详情和操作入口 | [V1 Web Page](../../../orchestrail-platform/apps/web/src/app/page.tsx)、[API Types](../../../orchestrail-platform/apps/web/src/lib/api-types.ts) | 交互参考 | V2 的任务工作区怎样呈现方案、用例、测试报告、业务系统、MR 和验收操作 |
| 事件订阅 | [SSE Client](../../../orchestrail-platform/apps/web/src/lib/sse.ts)、[SSE Test](../../../orchestrail-platform/apps/web/src/lib/sse.test.ts) | 代码候选 | V2 需要哪种实时更新和断线续传。用户验收页如何避免读到过期状态 |
| 运行详情投影 | [Run Detail Projection](../../../orchestrail-platform/tests/unit/test_phase03_run_detail_projection.py) | 测试证据 | V2 任务详情如何聚合多个需求版本和多次 Run，而不隐藏失败历史 |

## V1 设计不自动进入 V2 的内容

以下内容需要在 V2 中重新决定。

- V1 的技术栈、目录结构、Temporal、Julep、Provider、GitLab 集成和部署拓扑。
- V1 的阶段编号、Workflow Release、ADR、数据库表、API 路由和历史数据迁移。
- V1 的 Agent 角色划分、文件范围规则、修复次数、审批类型和节点选择规则。
- V1 的本地 Compose 配置、镜像版本、运行参数和凭据管理方式。

## 复用评审记录模板

每次评估一项 V1 资产时，在 V2 的决策或评审记录中补充以下信息。

| 项目 | 记录内容 |
| --- | --- |
| V1 资产 | 文件路径和参考快照提交 |
| V2 问题 | 它要解决的具体产品问题 |
| 采用范围 | 设计、接口、代码、测试或部署经验 |
| V2 改动 | 保留、修改和删除的部分 |
| 验证方式 | V2 的测试或评审证据 |
| 结论 | 采用、改造、暂不采用或淘汰 |

## 2026-12-25 V1 底座验证核对与 V2 复用评估记录

经需求提出人授权，于 2026-12-25 核对 V1 固定提交 `e450d1ce9235c5ecd7eb1efe1c78c3a41a8de0ef`（分支 `codex/execution-node-routing`）。下表记录已验证的底座经验及 V2 需改造或新增的边界。

| V1 资产（固定提交 `e450d1c`） | 解决的 V2 问题 | V2 保留 / 修改 / 删除 | V1 实测状态与 V2 补充验证 | 建议结论 |
| --- | --- | --- | --- | --- |
| `packages/run-store`（`attempt_fence.py`、`run_projection.py`）与 `apps/api/durable_runs.py` | 持久执行租约、fencing 防迟到覆盖、命令 intent 幂等与 Temporal 稳定启动（`V2-005`/`V2-013`） | **保留**短租约 `owner_token`、`execution_generation` 与 `OperationCommandRow` 幂等模式；**修改**为 V2 的 `Task → TaskRevision → Run` 三层模型，新增跨版本单活动 Run 部分唯一索引与 `state_version` 乐观锁；**删除** V1 单层 Run-only 并发假设 | V1 已通过真实 PostgreSQL + Temporal 重启/Replay 实测；V2 增量已通过 [V2-0 隔离实验](../../experiments/v2-0-isolation/evidence-2026-12-25.json) | **改造复用** |
| `apps/web/src/lib/sse.ts` 与 `packages/observability` | 实时事件推送、按单调序列 `Last-Event-ID` 断点续传与事件去重（`V2-002`/`V2-013`） | **保留**单调序列与 `Last-Event-ID` 机制；**新增**面向单人归属（`owner_user_id`）的无敏感正文失效通知与撤权即时遮蔽、断线禁止提交 | V1 已通过真实 SSE 续传 E2E；V2 单人归属与撤权拦截已通过增量实验，待 V2-1 浏览器联调实测 | **改造复用** |
| `packages/workspace-manager`、`packages/sandbox-runtime` 与执行节点路由 | 多仓 Worktree 隔离、Docker 无网络沙箱与原节点粘性冻结绑定（`V2-004`/`V2-005`） | **保留**防路径/Symlink 逃逸 Worktree、非 Root 无网络 Sandbox 及执行节点队列粘性冻结；**新增**交集授权只读挂载、本人接手停写栅栏，以及 V2 独立的验收测试服务网络/24h 原版重启机制（`V2-010`） | V1 已通过 Docker Sandbox 与多机节点冻结绑定实测；V2 验收服务重启与接手停写待 V2-2 实测 | **改造复用** |
| `packages/git-provider`（`internal_gitlab.py`、`webhook.py`、`delivery.py`） | 多仓幂等 Push/MR、远端前后对账、Webhook 去重与不执行 Merge（`V2-006`/`V2-012`） | **保留**副作用账本、远端 Head 对账与只读 Webhook 验签；**删除**对外部 `internal_gitlab` MCP 进程的依赖，改为 V2 后端直接内置受控 Git CLI 推送 + 内部 GitLab REST API（凭据由交付服务受控注入、不暴露给 Agent/工作区）；**新增**模拟/真实适配器物理隔离与验收退回后原 MR 四分支再交付状态机 | V1 已验证幂等对账与不自动 Merge 语义；2026-12-25 需求提出人已签核 V2 内置集成方向，真实 GitLab 集成在 V2-3 实测 | **借鉴账本与对账设计，淘汰外部 MCP 进程依赖** |
| `packages/artifact-store` 与 `packages/coding-agent-executor` | 不可变 Artifact 存储、短期签名 `no-store`/CSP、独立只读 Review Session（`V2-008`/`V2-011`） | **保留**内容寻址、安全响应头与只读独立 Review Session 隔离；**新增**真实数据自动脱敏流水线、`evidence-clean` / `evidence-quarantine` 双桶物理隔离、独立安全人员受限复查与 Ego 浏览器测试适配 | V1 已通过 MinIO 签名分页与只读 Review 实测；V2 脱敏隔离与 Ego 测试待 V2-2 实测 | **改造复用** |
| `packages/workflow-compiler` 与 Julep Adapter | 流程编译校验与策略版本冻结（`V2-003`） | **保留**不可变 Release、编译期门禁校验与策略冻结思路；**删除**首版 Julep `FlowWorkflow` 外部编排依赖（沿用 V1 实证经验，采用控制面静态校验 + 自定义 Temporal 执行） | V1 已验证 Julep 3 仍为 RC 且自定义 Temporal 路径更可控；V2-2 实测规则冻结与紧急停用 | **设计借鉴，淘汰 Julep 运行时依赖** |

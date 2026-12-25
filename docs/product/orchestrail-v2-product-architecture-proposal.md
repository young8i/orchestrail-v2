# Orchestrail V2 产品规格说明书

[工作区](../../README.md) · [核心流程](core-workflow.md) · [产品决策](../decisions/architecture-decisions.md) · [候选技术架构](../architecture/technical-proposal.md)

研发人员用一张任务单完成一个可独立验收的业务目标。创建人从提单负责到验收，同项目的其他人各自推进自己的任务。单人负责的依据见 [V2-102](../decisions/architecture-decisions.md#v2-102)。

本文说明首版支持的业务范围和功能入口。具体处理条件查[产品决策](../decisions/architecture-decisions.md)，自动化测试与验收以[正式需求](orchestrail-v2-automated-testing.md)为准。

## 1. 产品定位与取舍

| 场景 | 首版支持的范围 | 依据 |
| --- | --- | --- |
| 发起任务 | 研发人员带着明确目标提单。可以修复缺陷或实现可独立验收的小需求。复杂需求先拆开，由团队协调依赖 | [任务发起](../decisions/architecture-decisions.md#v2-014) · [范围](../decisions/architecture-decisions.md#v2-015) |
| 关联项目 | 每项任务属于一个项目，可以修改项目内多个仓库。其他项目已有服务可供联调，跨项目改码另行协调 | [项目边界](../decisions/architecture-decisions.md#v2-016) |
| 关联外部单据 | 同一单据可有意拆成多项任务，仅提示有权查看的重复记录，由本人说明拆分原因。各任务独立验收。首版只读核对来源，不自动回写 | [拆单](../decisions/architecture-decisions.md#v2-039) · [来源](../decisions/architecture-decisions.md#v2-096) |
| 交付到 MR | 本人确认整单交付，平台只为实际变更的仓库交付并核实 MR。团队在现有系统合并和发布，V2 只读跟踪合并进度 | [逐仓交付](../decisions/architecture-decisions.md#v2-018) · [职责边界](../decisions/architecture-decisions.md#v2-019) |

## 2. 产品功能地图

| 从哪里进入 | 使用者关心的问题 |
| --- | --- |
| 工作台 | 有哪些待我决定的事项？哪些任务在等我解除阻塞？ |
| 研发任务 | 当前目标是什么？本轮改了什么、测试结果如何？上一次失败后发生了什么？ |
| 项目空间 | 项目和仓库是否就绪？哪些检查必须做、哪些自动检查由项目加选？谁能修改配置？ |
| 交付中心 | 我的哪些任务待确认交付？每个仓库交付到哪里了？还有哪些结果待核对？ |
| 管理中心 | 哪个执行中断了？谁可以恢复、处理预算或核对审计记录？ |

[各入口](../decisions/architecture-decisions.md#v2-035)共用同一条待办和处理结果。工作台、研发任务和交付中心按本人任务显示。项目管理、诊断或审计权限不能代替业务决定权。查看任务和查看材料分别核验。页面示例见[任务工作区](orchestrail-v2-user-journeys.md#页面设计参考)。

## 3. 一项任务从提交到用户验收

[核心流程](core-workflow.md#正常交付)说明提交后由本人作出哪三次决定。方案确认界定业务和仓库范围，写入前仍须核实权限。交付批准仅覆盖本轮核定的整单变更。本人亲自试用且验收通过，任务才完成。

### 平台必做与项目加选

平台保留[必做检查](../decisions/architecture-decisions.md#v2-023)，项目只能加选平台提供的自动检查。首次进入规划时固定规则版本。自动化测试和独立 Agent 审查覆盖所有实际变更，包括本人接手的改动。缺权、缺证据或必要检查未通过时，界面应明确说明原因并保留进度。

## 4. 业务对象与状态

[任务、需求版本与执行实例](task-state-model.md)分别记录交付目标、这一版的验收条件和某次执行的历史。补充原目标的失败场景留在原版本。改变目标或验收条件才新增需求版本。

| 需要区分的情况 | 详细规则 |
| --- | --- |
| 同一任务下改需求、重做或恢复 | [版本与执行](task-state-model.md#版本与执行) |
| 修改超出原方案、本人接手代码或交还 Agent | [变更与接手](task-state-model.md#变更与接手) |
| 模拟、已确认交付、部分成功和远端结果未知 | [确认与逐仓交付](task-state-model.md#确认与逐仓交付) |
| 试用后退回、无需改动或重开 | [验收需求](orchestrail-v2-automated-testing.md#5-用户验收后任务怎么走) · [结案规则](task-state-model.md#验收与结案) |

## 如何评估首版

**首版完整交付**要求必要的真实 MR 均已核实且本人能实际验收。模拟交付仅验证受控开发流程，不进入正式验收。每张有改动的任务须经本人验收通过才计成功。扩大试点的条件见 [V2-038](../decisions/architecture-decisions.md#v2-038)，建议阶段及退出条件见[里程碑](../architecture/verification-plan.md#建议里程碑)。

<a id="原提案的技术章节"></a>
<a id="5-技术架构与部署边界"></a>
<a id="6-数据所有权与命令契约"></a>
<a id="7-人工决定权限与受控交付"></a>
<a id="8-可复用的设计与验证方式"></a>
<a id="9-产品演进排序与退出条件"></a>
<a id="10-需要评审的取舍"></a>

[技术架构评审](../decisions/open-decisions.md) · [候选实现](../architecture/technical-proposal.md) · [验证计划](../architecture/verification-plan.md)

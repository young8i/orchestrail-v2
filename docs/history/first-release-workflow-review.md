# 首版业务流程精简评审记录

2026-12-24 · [精简后的流程](../product/core-workflow.md) · [现行决策](../decisions/architecture-decisions.md) · [技术架构评审](../decisions/open-decisions.md)

> 本页记录单人负责方案的评审过程。三项延期建议尚未采纳，核对范围时以[现行规则](../decisions/architecture-decisions.md#业务流程索引)为准。

**已确认的精简**　按 [V2-102](../decisions/architecture-decisions.md#v2-102)，一张任务单从创建到验收只由一个人负责。多人可以并行做各自的任务。旧方案至少需要两个人，现在一个人就能走完。以下为书面评审，未实测节省的时间。

## 评审结论

| 以前要等谁 | 现在怎样做 |
| --- | --- |
| 等指定人员接收、审批或验收 | 创建人自动负责，直接在原任务确认交付并验收。不设指派、代办、转交或替补 |
| 项目加选人工代码复核或逐项核实 | 移除这两条人工流程。平台自动测试，未参与开发的 Agent 独立审查。需人判断的验收条件由本人最终试用 |
| 开发中找同事接手 | Agent 全单停写后，由有权限的本人接手。交还后核对改动并复测 |
| 部分交付后两人决定是否终止 | 先核清所有远端结果，本人决定补缺或终止，记录遗留 MR 和后续处理计划 |
| 验收逾期提醒多人，再找替补 | 只提醒本人。缺席期间保留原待办，其他人的任务继续 |

**取舍**　省去等待他人审批的时间，同时失去第二个人对业务结果的独立判断。本人要能核对完整证据、亲自试用。项目权限、预算、自动检查、独立 Agent 审查和远端结果核实都保留。本人无法处理时任务会等候，不能靠改派或自动放行结束。

## 一张任务需要几次人工决定

正常有代码变更、权限齐全、检查一次通过时，**提交任务后由本人作三次决定，无需交给他人处理**。双仓与单仓相同。

| 时点 | 本人的动作 | 为什么单独保留 |
| --- | --- | --- |
| 开发前 | 确认方案、用例和仓库 | 确定改什么、怎样证明改对了 |
| 写入远端前 | 一次确认整单交付 | 核对实际改动及受测提交，决定是否允许外部写入 |
| 全部必要 MR 核实后 | 试用系统，验收通过或退回 | 判断原业务问题是否真正解决 |

不再为同一批变更先申请再批准。退回、改版、权限失效或交付异常只在发生时处理。

### 同一张任务单怎样显示停止操作

| 当前事实 | 本人可以做什么 |
| --- | --- |
| 待确认交付 | 取消本轮交付，或返回修改并说明原因 |
| 已确认，所有仓库均未发出写入请求 | 说明原因后停止，原批准失效。重启交付须重新预检并确认 |
| 请求已发出或结果不明 | 先暂停后续写入并核实。全部未生效且无在途请求时才可按未写入停止 |
| 部分交付已核清 | 原批准、授权和对象仍有效且故障解除才补缺项，否则重新核对并确认。终止时保留已交付事实，不自动关 MR |

## 怎样判断精简有效

用[王工修查询、李工做导出](../product/orchestrail-v2-user-journeys.md)并行演练。检查每人能否独立找到自己的待办、完成三次决定、核对自己任务的逐仓结果。让王工的任务停在权限不足，验证李工仍能继续自己的任务，也不能替王工操作。记录重复确认次数、他人代办是否被阻止、等待原因和退回后的额外操作。

## 逐项归类

原流程的 63 个编号中，6 项停用，57 项仍适用。这 57 项包括 6 项常规规则、30 项按需处理、18 项平台自动处理，以及 3 项曾建议延期、目前仍按原决定执行的能力。每项只归一类。[历史对照](previous-workflow.md)保留原方案。

### 已停用

| 对应决策 | 原用途 | 现在怎样处理 |
| --- | --- | --- |
| [V2-076](../decisions/architecture-decisions.md#v2-076) [V2-077](../decisions/architecture-decisions.md#v2-077) [V2-078](../decisions/architecture-decisions.md#v2-078) | 人工代码复核 | 取消独立的人选、分歧和重审步骤。保留独立 Agent 审查与补证复审 |
| [V2-079](../decisions/architecture-decisions.md#v2-079) [V2-080](../decisions/architecture-decisions.md#v2-080) [V2-081](../decisions/architecture-decisions.md#v2-081) | 交付前人工核实 | 取消指定项、人选和重核待办。本人确认用例并在最终试用时核对 |

### 首版必需

| 对应决策 | 在哪里呈现 | 怎样减少操作 |
| --- | --- | --- |
| [V2-097](../decisions/architecture-decisions.md#v2-097) | 提单 | 有提单权时填写项目和简要目标即可保存。创建人负责到底，进入规划前补齐缺项 |
| [V2-042](../decisions/architecture-decisions.md#v2-042) | 方案确认 | 方案、用例、修改仓库和仅联调依赖放在一起。一次确认范围，不逐文件审批 |
| [V2-073](../decisions/architecture-decisions.md#v2-073) | 本人访问 | 确认交付前核对本人访问资格，MR 生成后逐仓复核实际访问 |
| [V2-082](../decisions/architecture-decisions.md#v2-082) | 审查结果 | 先列会阻止交付的问题。纯建议不增加确认步骤，分歧与影响不明的事项须核实 |
| [V2-086](../decisions/architecture-decisions.md#v2-086) | 逐仓结果 | 同页区分模拟、待交付、真实 MR 和合并状态。模拟无真实写入，不进入正式验收 |
| [V2-089](../decisions/architecture-decisions.md#v2-089) | 用户验收 | 业务系统、测试报告和各仓 MR 放在一起。服务到期可按原版本重启，无法还原则阻塞 |

### 按需启用

| 对应决策 | 触发条件 | 首版处理 |
| --- | --- | --- |
| [V2-039](../decisions/architecture-decisions.md#v2-039) [V2-040](../decisions/architecture-decisions.md#v2-040) | 单号重复或准入受阻 | 提醒有权查看的关联任务。只在拆分时说明原因。阻塞解除后由负责人确认继续 |
| [V2-043](../decisions/architecture-decisions.md#v2-043) [V2-044](../decisions/architecture-decisions.md#v2-044) [V2-068](../decisions/architecture-decisions.md#v2-068) [V2-099](../decisions/architecture-decisions.md#v2-099) | 增补仓库或缺权 | 一次列出理由、影响与补测。本人确认范围，核对既有权限，缺权暂停。保留进度和修复次数 |
| [V2-046](../decisions/architecture-decisions.md#v2-046) [V2-047](../decisions/architecture-decisions.md#v2-047) | 补步骤或退回方案 | 仅补步骤时确认变化的完整用例。首次确认前退回且条件未变，直接重拟并对照差异，无需重新提单 |
| [V2-050](../decisions/architecture-decisions.md#v2-050) [V2-051](../decisions/architecture-decisions.md#v2-051) | 准备新版 | 保存不启动、不撤销现有待办。待首次确认时正式切换才撤销旧待办。待验收时保留草稿，优先处理本版 |
| [V2-052](../decisions/architecture-decisions.md#v2-052) [V2-053](../decisions/architecture-decisions.md#v2-053) [V2-054](../decisions/architecture-decisions.md#v2-054) | 取消、停止或重新交付 | 按[当前交付状态](#同一张任务单怎样显示停止操作)提供有效操作，保留历史 |
| [V2-057](../decisions/architecture-decisions.md#v2-057) [V2-059](../decisions/architecture-decisions.md#v2-059) | 取消时失联或暂停后恢复 | 仅在未发出外部写入请求且有证据证明已终止、不能再写、无未决操作时，平台或获授权的运维人员才可确认失联执行安全结束。恢复原执行须负责人明确选择，核对进度与权限 |
| [V2-061](../decisions/architecture-decisions.md#v2-061) [V2-062](../decisions/architecture-decisions.md#v2-062) [V2-063](../decisions/architecture-decisions.md#v2-063) | 开发中换基线或可能影响其他业务 | 保留改动，明确无影响时留据继续。有影响时一起确认做法、差异和完整补测用例。影响不明时暂停 |
| [V2-064](../decisions/architecture-decisions.md#v2-064) [V2-065](../decisions/architecture-decisions.md#v2-065) [V2-066](../decisions/architecture-decisions.md#v2-066) [V2-072](../decisions/architecture-decisions.md#v2-072) | 本人接手或自动修复用尽 | 确认一方停写后另一方才能写。交还时核实改动，保留冲突，完整复测。额度用尽后只能由本人改码 |
| [V2-074](../decisions/architecture-decisions.md#v2-074) [V2-098](../decisions/architecture-decisions.md#v2-098) [V2-100](../decisions/architecture-decisions.md#v2-100) | 缺席、紧急风险或脱敏失败 | 本人缺席保留待办。紧急暂停不改固定规则。隔离原件仅限另获授权的安全人员处理，合格副本复查后才可用 |
| [V2-083](../decisions/architecture-decisions.md#v2-083) [V2-088](../decisions/architecture-decisions.md#v2-088) | 审查中断、返回修改或部分交付 | 中断补齐检查，修改后由本人重新确认，部分交付先核实再决定是否补缺 |
| [V2-091](../decisions/architecture-decisions.md#v2-091) [V2-093](../decisions/architecture-decisions.md#v2-093) [V2-095](../decisions/architecture-decisions.md#v2-095) | 验收退回、特殊结案或重开 | 补场景，完整复测、审查及重新确认后再交付验收。无需改动、取消和失败分开结案，不计成功。仅本人有权重开，保留旧结论 |

### 平台自动处理

| 对应决策 | 平台先做什么 | 何时仍需人处理 |
| --- | --- | --- |
| [V2-041](../decisions/architecture-decisions.md#v2-041) [V2-045](../decisions/architecture-decisions.md#v2-045) | 进入规划时固定项目检查规则。每次沿用补充授权前核对版本、范围和有效性 | 新版仍需补充权限、权限过期或撤销时停止相应写入，按需重新申请 |
| [V2-048](../decisions/architecture-decisions.md#v2-048) [V2-060](../decisions/architecture-decisions.md#v2-060) | 逐仓记录起点，在首次改码、开测和确认交付前核对基线 | 变化影响方案或用例时确认受影响部分。影响不明时暂停 |
| [V2-049](../decisions/architecture-decisions.md#v2-049) [V2-055](../decisions/architecture-decisions.md#v2-055) | 同一任务跨版本同时最多一次活动执行，可恢复的暂停仍占名额 | 负责人决定恢复或安全结束。重做须明确发起 |
| [V2-067](../decisions/architecture-decisions.md#v2-067) [V2-069](../decisions/architecture-decisions.md#v2-069) [V2-070](../decisions/architecture-decisions.md#v2-070) [V2-071](../decisions/architecture-decisions.md#v2-071) | 先分清功能失败、环境中断和缺证。实际自动改码才计次，同轮跨仓只计一次 | 超范围由本人确认，次数用尽由本人修复。环境或材料问题未解决时保持阻塞 |
| [V2-075](../decisions/architecture-decisions.md#v2-075) [V2-101](../decisions/architecture-decisions.md#v2-101) | 多入口共享本人待办。每次核对归属和当前权限，保留历史 | 权限恢复后只重办失效事项，旧页面不能绕过权限 |
| [V2-084](../decisions/architecture-decisions.md#v2-084) [V2-085](../decisions/architecture-decisions.md#v2-085) | 写入前复核批准对象、期限、证据与目标分支 | 失效后停止写入，按变化重新验证或补证，重新预检并由本人确认 |
| [V2-087](../decisions/architecture-decisions.md#v2-087) [V2-092](../decisions/architecture-decisions.md#v2-092) | 超时先核实。再交付逐仓核对原 MR、分支控制权和提交 | 不明或涉及他人改动时暂停核对。新交付须获新批准，不能自动覆盖他人改动 |
| [V2-090](../decisions/architecture-decisions.md#v2-090) [V2-094](../decisions/architecture-decisions.md#v2-094) | 分别管理证据保留、访问期限和验收提醒 | 逾期只提醒本人，不自动通过。放弃须本人确认，未决审计继续保留 |

## 建议后移的三项能力

**以下仍是建议，未随单人负责规则生效。** 外部单据摘要刷新、取消期间保存重做草稿、改版时选择沿用旧改动三项仍按现有决定执行。

选择依据是能否保留完整交付与异常退出路径、能否省去一部分独立开发工作、替代办法会给人增加多少负担。三项都不减少正常交付的三次关键决定。**若只后移一项，优先选外部单据摘要刷新**，手工登记仍可追溯来源，且无需首版就对接来源系统。

| 原决策与建议 | 若采纳，首版怎样处理 | 少做什么，代价是什么 | 何时值得恢复 |
| --- | --- | --- | --- |
| [V2-096](../decisions/architecture-decisions.md#v2-096) 外部单据摘要刷新 | 保留主来源、补充来源、手工登记、重复提醒和显式拆单。需要时回来源系统核实，目标变更由负责人决定，不自动回写 | 省去读取外部摘要、校验其访问权限和处理刷新失败的工作。研发人员需要跨系统核对来源 | 试点中频繁重复录入，或因来源变化遗漏需求 |
| [V2-056](../decisions/architecture-decisions.md#v2-056) 取消期间保存重做草稿 | 取消中只看进度。失联或停止结果不明时继续等待核实。确认安全结束后，负责人填写调整建议并确认重做，通过准入后重新规划。历史和已用修复次数保留 | 省去取消中编辑、失败或失联后保留与恢复草稿的分支。长时间等待时可能忘记调整意图 | 取消经常耗时较长，负责人确实需要在等待时记录建议 |
| [V2-058](../decisions/architecture-decisions.md#v2-058) 开发中改版时逐项带入旧代码 | 已有外部写入先核实。原执行安全结束后保留改动及来源供查阅。新版从核定的基线重新规划，确认方案、用例、仓库及授权后再实现。完整重测、审查和本人交付确认 | 省去跨版本挑选、迁移和处理冲突的工作。仍适用的改动也要重新实现，有返工成本 | 开发中改版较多，或重复实现的成本已超过逐项核对的成本 |

取消期间保存草稿此前由需求提出人逐项确认，另两项来自授权决策。可分别取舍。若保留现行方案，仍按[取消期间预存草稿](decision-review-agenda.md#取消执行期间能否提前安排重做)、[改版时逐项确认](decision-review-agenda.md#开发中切换需求版本能否沿用已有改动)和本人在有权限时主动刷新来源摘要办理。

**边界**　保留待方案确认和待验收期间的下一版需求草稿。它们记录业务目标，可能跨越多日。取消期间的重做草稿记录同一目标下的实现建议。验收退回修复仍在原需求版本完成，保留已有改动和失败证据，不适用跨版重做建议。

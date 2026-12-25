# Orchestrail V2 首版功能清单

**基线日期**　2026-12-25 · [整合版 PRD](orchestrail-v2-prd.md) · [产品决策](../decisions/architecture-decisions.md) · [验证场景](review-scenarios.md) · [里程碑](../architecture/verification-plan.md#建议里程碑)

> **使用说明**：本清单面向产品评审、研发任务拆分与测试排期。所有业务规则以[产品决策](../decisions/architecture-decisions.md)和[自动化测试与用户验收正式需求](orchestrail-v2-automated-testing.md)为准。
>
> **分类标签定义**：
> - **首版必需**：正常交付主路径必须具备的核心能力；
> - **按需触发**：仅在异常、变更或特定分支出现时触发的首版能力；
> - **平台自动**：由平台自动校验与执行、不新增正常路径人工步骤的约束能力；
> - **已后移 V2-4**：2026-12-25 需求提出人已正式拍板后移至 V2-4 的 3 项能力（`F-08` / `F-10` / `F-20`），**不纳入 V2-2 及首版试点研发排期**，保留编号仅作追溯。

---

## 汇总概览

| 功能域 | 总编号数 | 首版必需 | 按需触发 | 平台自动 | 已后移 V2-4 | 首版有效归属里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| 1. 工作台与本人待办 | 4 | 2 | 0 | 2 | 0 | V2-1 |
| 2. 提单、准入与需求版本 | 6 | 2 | 2 | 0 | 2 | V2-1 ~ V2-2 |
| 3. 规划、开发与人工接手 | 6 | 2 | 3 | 1 | 0 | V2-2 |
| 4. 执行控制、暂停与恢复 | 4 | 0 | 2 | 1 | 1 | V2-1 ~ V2-2 |
| 5. 自动化测试、有限修复与独立审查 | 7 | 4 | 1 | 2 | 0 | V2-2 |
| 6. 整单确认交付、逐仓 MR 与再交付 | 6 | 3 | 2 | 1 | 0 | V2-2 ~ V2-3 |
| 7. 用户验收与任务结案 | 6 | 3 | 3 | 0 | 0 | V2-3 |
| 8. 交付中心、项目空间与管理中心 | 6 | 2 | 3 | 1 | 0 | V2-1 ~ V2-3 |
| **合计（首版有效 42 项 + 后移 3 项）** | **45** | **18** | **16** | **8** | **3** | **V2-1 ~ V2-3（+3 项 V2-4）** |

---

## 1. 工作台与本人待办

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-01** | 工作台 | **本人任务与待办聚合视图**：默认按“待我决定 → 我负责的任务 → 已阻塞 → 最近交付”展示本人任务，每任务一行，支持按项目/状态/更新时间筛选与按单号/标题搜索，点击直达对应需求版本与证据 | 首版必需 | [V2-035](../decisions/architecture-decisions.md#v2-035)、[V2-102](../decisions/architecture-decisions.md#v2-102) | [S01](review-scenarios.md#s01) | V2-1 |
| **F-02** | 跨入口待办 | **多入口共享待办与幂等裁决**：工作台、任务详情、交付中心共用同一服务端待办标识、版本与处理记录；重复点击返回已有结果，双窗口并发仅首个有效操作生效 | 首版必需 | [V2-037](../decisions/architecture-decisions.md#v2-037) | [S03](review-scenarios.md#s03)、[S08](review-scenarios.md#s08) | V2-1 |
| **F-03** | 权限与鉴权 | **实时权限核验、撤权阻断与断线保护**：每次读取、跳转、决定和恢复均校验身份、任务归属及逐项材料权限；无权时不返回正文/证据/内部地址；撤权后及时隐藏旧页面受限内容，断线标明“待同步”并禁止提交 | 平台自动 | [V2-036](../decisions/architecture-decisions.md#v2-036)、[V2-075](../decisions/architecture-decisions.md#v2-075) | [S02](review-scenarios.md#s02)、[S04](review-scenarios.md#s04)、[S51](review-scenarios.md#s51) | V2-1 |
| **F-04** | 站内提醒 | **本人站内提醒（无代办）**：仅向任务创建人发送待确认、退回、阻塞解除和失效的站内提醒，内容不含敏感正文；本人缺席时保留原待办，不转交、不提醒他人 | 平台自动 | [V2-074](../decisions/architecture-decisions.md#v2-074)、[V2-101](../decisions/architecture-decisions.md#v2-101) | [S04](review-scenarios.md#s04) | V2-1 |

---

## 2. 提单、准入与需求版本

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-05** | 研发任务 · 提单 | **任务创建、草稿保存与准入校验**：创建人自动绑定为唯一负责人（无选人步骤）；填项目与简要目标即可存草稿；进入规划前补齐类型、目标边界、可验证验收条件与必要来源，校验项目/读权限/环境/预算（硬限额与停用不可绕过）；首次进入规划时固定项目可选检查规则版本 | 首版必需 | [V2-014](../decisions/architecture-decisions.md#v2-014)、[V2-041](../decisions/architecture-decisions.md#v2-041)、[V2-097](../decisions/architecture-decisions.md#v2-097) | [S01](review-scenarios.md#s01)、[S33](review-scenarios.md#s33) | V2-2 |
| **F-06** | 研发任务 · 准入 | **准入受阻保留与显式恢复**：缺少验收条件、环境未就绪、权限或预算不足时，先生成稳定任务编号并列明缺项；补齐并恢复后须由本人明确确认继续，不自动开工 | 按需触发 | [V2-040](../decisions/architecture-decisions.md#v2-040) | [S33](review-scenarios.md#s33)、[S34](review-scenarios.md#s34) | V2-2 |
| **F-07** | 研发任务 · 来源 | **外部来源手工登记与有意拆单**：支持登记 1 个主来源及多个补充来源（系统/空间/类型/编号）；同来源重复提单时仅提示有权查看的记录，由本人确认拆分并记录原因及父任务关系；不回写或关闭外部单据 | 首版必需 | [V2-039](../decisions/architecture-decisions.md#v2-039)、[V2-096](../decisions/architecture-decisions.md#v2-096) | [S05](review-scenarios.md#s05) | V2-1 ~ V2-2 |
| **F-08** | 研发任务 · 来源 | **外部来源只读摘要主动刷新**：有权时主动拉取并展示外部单据最新只读摘要、核对时间或不可用状态（2026-12-25 拍板后移；首版仅保留 F-07 手工登记与重复拆单提示） | **已后移 V2-4** | [V2-096](../decisions/architecture-decisions.md#v2-096) | [S05](review-scenarios.md#s05) | V2-4（不纳入 V2-2） |
| **F-09** | 研发任务 · 版本 | **需求版本管理与下一版草稿**：区分任务、需求版本与执行实例；待方案确认或待用户验收期间可保存下一版需求草稿但不启动执行；待确认时正式切版撤销旧待办并安全结束原执行后重新准入 | 按需触发 | [V2-001](../decisions/architecture-decisions.md#v2-001)、[V2-050](../decisions/architecture-decisions.md#v2-050)、[V2-051](../decisions/architecture-decisions.md#v2-051) | [S06](review-scenarios.md#s06)、[S08](review-scenarios.md#s08) | V2-2 |
| **F-10** | 研发任务 · 改版 | **开发中改版并逐项选择沿用旧改动**：核实外部操作并安全结束原执行后新建版本，由 Agent 逐项建议保留/调整/舍弃旧改动（2026-12-25 拍板后移；首版保留旧改动只读查阅，新版基于核定基线重新规划） | **已后移 V2-4** | [V2-058](../decisions/architecture-decisions.md#v2-058) | [S64~S86 扩展](review-scenarios.md#扩展场景) | V2-4（不纳入 V2-2） |

---

## 3. 规划、开发与人工接手

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-11** | 研发任务 · 规划 | **只读规划与方案/用例/仓库一次确认**：Agent 在读权限内分析依赖、列出拟改仓库与只联调服务、生成方案和测试用例；支持用户编辑/补充用例；本人一次确认方案、用例与首轮可修改仓库，生效前业务代码零写入 | 首版必需 | [V2-016](../decisions/architecture-decisions.md#v2-016)、[V2-020](../decisions/architecture-decisions.md#v2-020)、[V2-042](../decisions/architecture-decisions.md#v2-042) | [S07](review-scenarios.md#s07) | V2-2 |
| **F-12** | 研发任务 · 规划 | **首次确认前退回重拟与开测前仅补步骤**：目标/验收条件/仓库/基线未变时，支持在原版直接退回重拟并保留历次差异；确认后、首次开测前仅补充步骤时，展示完整差异并只重新确认有变化的完整用例 | 按需触发 | [V2-046](../decisions/architecture-decisions.md#v2-046)、[V2-047](../decisions/architecture-decisions.md#v2-047) | [S34](review-scenarios.md#s34)、[S66~S68](review-scenarios.md#扩展场景) | V2-2 |
| **F-13** | 编排与执行 · 授权 | **逐仓写入授权校验与开发期增补仓库**：写入前逐仓复核本人权限与本次任务有效授权（补充授权不跨需求版本沿用）；开发/修复需新增仓库时暂停该仓写入，展示理由/影响/补测，本人仅确认变化部分且权限齐备后方可写入 | 首版必需 | [V2-043](../decisions/architecture-decisions.md#v2-043) ~ [V2-045](../decisions/architecture-decisions.md#v2-045)、[V2-068](../decisions/architecture-decisions.md#v2-068)、[V2-099](../decisions/architecture-decisions.md#v2-099) | [S09](review-scenarios.md#s09)、[S10](review-scenarios.md#s10)、[S11](review-scenarios.md#s11) | V2-2 |
| **F-14** | 编排与执行 · 基线 | **目标分支基线复核与变更处理**：规划时记录逐仓起始提交，并在首次改码、正式开测、确认交付前复核基线；明确无影响留据继续，有影响确认变化与补测，影响不明或冲突时暂停等待本人决定 | 平台自动 | [V2-048](../decisions/architecture-decisions.md#v2-048)、[V2-060](../decisions/architecture-decisions.md#v2-060)、[V2-061](../decisions/architecture-decisions.md#v2-061) | [S35](review-scenarios.md#s35)、[S36](review-scenarios.md#s36)、[S46](review-scenarios.md#s46) | V2-2 |
| **F-15** | 研发任务 · 变更 | **跨业务影响评估与做法确认**：改动可能波及其他业务或影响不明时，动手前暂停相关修改，结构化展示受影响业务、差异、选项、补测与风险，由本人确认具体做法 | 按需触发 | [V2-021](../decisions/architecture-decisions.md#v2-021)、[V2-062](../decisions/architecture-decisions.md#v2-062)、[V2-063](../decisions/architecture-decisions.md#v2-063) | [S37](review-scenarios.md#s37) | V2-2 |
| **F-16** | 研发任务 · 接手 | **本人代码接手与交还核对**：本人有对应仓库写权限时可请求接手，确认 Agent 全单停写后才允许人工改码；交还后逐仓核对差异、授权与冲突，人工改动一并纳入自动测试、独立审查与交付确认 | 按需触发 | [V2-022](../decisions/architecture-decisions.md#v2-022)、[V2-064](../decisions/architecture-decisions.md#v2-064) ~ [V2-066](../decisions/architecture-decisions.md#v2-066) | [S12](review-scenarios.md#s12)、[S13](review-scenarios.md#s13)、[S46](review-scenarios.md#s46)、[S47](review-scenarios.md#s47) | V2-2 |

---

## 4. 执行控制、暂停与恢复

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-17** | 编排与执行 · 并发 | **单任务活动执行上限与事件保序**：同一任务跨所有版本最多 1 次活动执行（可恢复的暂停、取消中仍占名额）；不同任务互不阻塞；按执行归档历史，旧执行迟到事件不覆盖当前进度 | 平台自动 | [V2-001](../decisions/architecture-decisions.md#v2-001)、[V2-049](../decisions/architecture-decisions.md#v2-049) | [S06](review-scenarios.md#s06)、[S38](review-scenarios.md#s38) | V2-1 ~ V2-2 |
| **F-18** | 研发任务 · 控制 | **执行暂停、安全恢复与重做新建**：未发出外部写入时支持暂停；恢复前核对版本、基线、改动、权限、节点与未决操作，无冲突沿用原 Run；重做须先安全结束原 Run 并经本人确认及重新准入 | 按需触发 | [V2-055](../decisions/architecture-decisions.md#v2-055)、[V2-059](../decisions/architecture-decisions.md#v2-059) | [S39](review-scenarios.md#s39)、[S40](review-scenarios.md#s40)、[S45](review-scenarios.md#s45) | V2-2 |
| **F-19** | 运维与控制 · 失联 | **取消失联安全结束核实**：取消时节点失联或取消失败不得仅凭超时判定结束；须有独立证据证明未发外部写入且原执行已终止、不可再写，必要时由获授权运维核实留据后解除阻塞 | 按需触发 | [V2-057](../decisions/architecture-decisions.md#v2-057) | [S42](review-scenarios.md#s42)、[S43](review-scenarios.md#s43)、[S44](review-scenarios.md#s44) | V2-2 |
| **F-20** | 研发任务 · 取消 | **取消期间保存重做草稿**：取消中在原需求版本下预存重做建议草稿（2026-12-25 拍板后移；首版取消中仅展示进度与停止状态，确认安全结束后再填写调整建议重做） | **已后移 V2-4** | [V2-056](../decisions/architecture-decisions.md#v2-056) | [S41](review-scenarios.md#s41)、[S42](review-scenarios.md#s42) | V2-4（不纳入 V2-2） |

---

## 5. 自动化测试、有限修复与独立审查

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-21** | 执行节点 · 测试 | **受控前后端服务启动与 Ego 浏览器自动测试**：开测前复核基线，在隔离工作空间启动前后端测试服务，由 Agent 通过 Ego Lite 技能驱动 Ego 浏览器逐条执行最新确认用例（含本人接手改动） | 首版必需 | [自动化测试需求](orchestrail-v2-automated-testing.md#2-开发完成后怎么开测)、[V2-060](../decisions/architecture-decisions.md#v2-060) | [S07](review-scenarios.md#s07)、[S13](review-scenarios.md#s13) | V2-2 |
| **F-22** | 研发任务 · 报告 | **结构化测试与复测报告**：按验收条件和用例展示每轮受测提交、预期/实际结果、关键步骤截图、失败原因及复测对照；保留历次记录，旧报告不可替代当前提交验证 | 首版必需 | [自动化测试需求](orchestrail-v2-automated-testing.md#2-开发完成后怎么开测)、[V2-031](../decisions/architecture-decisions.md#v2-031) | [S15](review-scenarios.md#s15)、[S19](review-scenarios.md#s19) | V2-2 |
| **F-23** | 编排与执行 · 修复 | **三类测试结果分流与环境自动重试**：严格区分功能失败、环境/浏览器中断、缺证据三类结果；中断标记未完成且核实后每轮最多自动重试 1 次（不扣修复次数）；缺证据自动补采，未齐前禁止交付 | 平台自动 | [V2-069](../decisions/architecture-decisions.md#v2-069) | [S19](review-scenarios.md#s19)、[S48](review-scenarios.md#s48) | V2-2 |
| **F-24** | 编排与执行 · 修复 | **有限自动修复（默认 3 轮）与耗尽转本人接手**：同需求版本跨仓、跨执行、跨环节共享 3 轮额度；仅 Agent 首次实际自动改码计 1 次（同轮多仓只扣 1 次），重做/恢复不重置；每轮修复后完整复测；额度耗尽仍失败时转由有权限的本人接手 | 首版必需 | [V2-067](../decisions/architecture-decisions.md#v2-067)、[V2-070](../decisions/architecture-decisions.md#v2-070) ~ [V2-072](../decisions/architecture-decisions.md#v2-072) | [S15](review-scenarios.md#s15)、[S16](review-scenarios.md#s16) | V2-2 |
| **F-25** | 编排与执行 · 审查 | **独立 Agent 代码审查与异议复审**：全部必测用例通过后，由未参与开发的只读 Agent 审查全部变更仓库、跨仓接口、人工改动与证据；开发自查不可替代；区分阻断项与纯建议；本人有异议可附事实提交独立复审，不得手动改判；审查中断后须对同组提交补齐完整结论 | 首版必需 | [V2-023](../decisions/architecture-decisions.md#v2-023) ~ [V2-025](../decisions/architecture-decisions.md#v2-025)、[V2-082](../decisions/architecture-decisions.md#v2-082)、[V2-083](../decisions/architecture-decisions.md#v2-083) | [S14](review-scenarios.md#s14)、[S17](review-scenarios.md#s17)、[S18](review-scenarios.md#s18)、[S50](review-scenarios.md#s50) | V2-2 |
| **F-26** | 编排与执行 · 检查 | **项目可选自动检查执行与门禁校验**：按任务固定规则版本自动执行项目加选检查，所有适用项通过后才进入交付预检，禁止绕过或人工标记通过 | 平台自动 | [V2-023](../decisions/architecture-decisions.md#v2-023)、[V2-041](../decisions/architecture-decisions.md#v2-041) | [S14](review-scenarios.md#s14)、[S49](review-scenarios.md#s49) | V2-2 |
| **F-27** | 安全与证据 · 脱敏 | **真实数据自动脱敏、存疑隔离与受限复查**：保存/展示前自动遮盖敏感字段（订单号/手机号/凭据等，项目可扩展）；脱敏存疑立即隔离原件并优先按原版补采；确需排查由另获授权的独立安全人员在受限环境处理，合格副本经复查并绑定同一步骤和提交后方可用 | 按需触发 | [V2-032](../decisions/architecture-decisions.md#v2-032) ~ [V2-034](../decisions/architecture-decisions.md#v2-034)、[V2-100](../decisions/architecture-decisions.md#v2-100) | [S20](review-scenarios.md#s20) | V2-2 |

---

## 6. 整单确认交付、逐仓 MR 与再交付

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-28** | 交付 · 预检与确认 | **交付预检、访问资格核验与整单一次确认**：核验全部变更仓库交付权限、本人验收访问资格与只读预检（缺一仓权限即整单阻塞）；生成单条“待确认交付”待办，支持本人一次确认整单、说明原因取消本轮交付或返回修改 | 首版必需 | [V2-017](../decisions/architecture-decisions.md#v2-017)、[V2-018](../decisions/architecture-decisions.md#v2-018)、[V2-052](../decisions/architecture-decisions.md#v2-052)、[V2-073](../decisions/architecture-decisions.md#v2-073) | [S21](review-scenarios.md#s21)、[S22](review-scenarios.md#s22)、[S28](review-scenarios.md#s28) | V2-2 ~ V2-3 |
| **F-29** | 交付 · 批准风控 | **批准有效期、目标分支前进与确认后停止**：交付批准默认有效 24 小时且每次远端写入前复核；提交/仓库/目标分支改变（含同名分支前进影响代码）使批准失效并按需重验；未发出任何写入请求时支持说明原因停止并在条件未变时沿用有效检查重新预检确认 | 平台自动 | [V2-053](../decisions/architecture-decisions.md#v2-053)、[V2-054](../decisions/architecture-decisions.md#v2-054)、[V2-084](../decisions/architecture-decisions.md#v2-084)、[V2-085](../decisions/architecture-decisions.md#v2-085) | [S25](review-scenarios.md#s25)、[S52~S56](review-scenarios.md#取消与停止) | V2-3 |
| **F-30** | 交付 · 模拟与真实 | **模拟交付与受控真实逐仓 MR 交付**：模拟模式显式标注且保证真实远端写入为 0（不建 MR、不进验收）；真实模式仅对实际变更仓库通过受控适配器推送并创建/更新 MR，核实 MR 提交与受测提交一致，且逐条复核本人实际访问权限；无需改动仓库不建空 MR | 首版必需 | [V2-018](../decisions/architecture-decisions.md#v2-018)、[V2-073](../decisions/architecture-decisions.md#v2-073)、[V2-086](../decisions/architecture-decisions.md#v2-086) | [S23](review-scenarios.md#s23)、[S24](review-scenarios.md#s24)、[S28](review-scenarios.md#s28)、[S29](review-scenarios.md#s29) | V2-2（模拟）<br>V2-3（真实） |
| **F-31** | 交付 · 对账与异常 | **写入结果未知对账与部分交付处理**：任一仓库响应丢失或状态未知时立即暂停后续写入，按项目/仓库/分支/提交对账核实；唯一匹配补记，明确未生效且条件有效时才允许本人发起补缺；支持本人确认终止部分交付并记录遗留 MR 与处理计划，不自动关 MR 或删分支 | 按需触发 | [V2-087](../decisions/architecture-decisions.md#v2-087)、[V2-088](../decisions/architecture-decisions.md#v2-088) | [S26](review-scenarios.md#s26)、[S27](review-scenarios.md#s27)、[S58](review-scenarios.md#交付与验收恢复) | V2-3 |
| **F-32** | 交付 · 再交付 | **验收退回后逐仓核对原 MR 再交付**：重新获批后逐仓检查原 MR：开放且同目标且分支归属本任务无他人改动则更新原 MR；已合并则基于实际合入结果修复并另建关联 MR；关闭未合并则新分支另建不自动重开；遇冲突或未知先暂停，保留新旧关联 | 按需触发 | [V2-092](../decisions/architecture-decisions.md#v2-092) | [S31](review-scenarios.md#s31)、[S57~S60](review-scenarios.md#交付与验收恢复) | V2-3 |
| **F-33** | 交付 · 外部追踪 | **MR 只读合并状态刷新与展示**：保留已核实 MR 链接、精确提交、源/目标分支与核实时间；打开或刷新时只读同步远端合并状态，核实失败显示上次时间与当前未知 | 首版必需 | [V2-019](../decisions/architecture-decisions.md#v2-019)、[V2-086](../decisions/architecture-decisions.md#v2-086) | [S29](review-scenarios.md#s29) | V2-3 |

---

## 7. 用户验收与任务结案

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-34** | 研发任务 · 验收 | **三合一用户验收工作区**：全部必要 MR 核实且本人具备全部访问权限后进入待用户验收；同页提供业务系统入口、脱敏测试报告与各变更仓库 MR 链接；本人缺任一访问权时阻塞验收决定 | 首版必需 | [V2-017](../decisions/architecture-decisions.md#v2-017)、[V2-030](../decisions/architecture-decisions.md#v2-030)、[V2-073](../decisions/architecture-decisions.md#v2-073) | [S29](review-scenarios.md#s29)、[S30](review-scenarios.md#s30) | V2-3 |
| **F-35** | 执行节点 · 服务 | **验收服务保留（24h）与按原受测版本重启**：待用户验收且服务就绪起算 24 小时，到期仅停服务不删证据；本人有权时可按原受测提交、配置和必要数据重启并重新计时（禁止替换为最新分支，无法还原则阻塞）；验收通过或退回即停服 | 首版必需 | [V2-089](../decisions/architecture-decisions.md#v2-089)、[V2-090](../decisions/architecture-decisions.md#v2-090) | [S61](review-scenarios.md#交付与验收恢复)、[S62](review-scenarios.md#交付与验收恢复) | V2-3 |
| **F-36** | 研发任务 · 验收 | **验收通过与退回原版补场景**：验收通过记录结论并将任务置为完成（与合并/发布解耦）；验收不通过时在原需求版本补充复现步骤与预期/实际差异，确认新增或变化用例后驱动修复、完整复测、独立审查、重新确认交付与再验收 | 首版必需 | [V2-019](../decisions/architecture-decisions.md#v2-019)、[V2-091](../decisions/architecture-decisions.md#v2-091) | [S29](review-scenarios.md#s29)、[S31](review-scenarios.md#s31) | V2-3 |
| **F-37** | 研发任务 · 逾期 | **验收逾期提醒与主动放弃**：待验收满 2、5、10 个自然日仅提醒本人，满 10 日标记逾期（不转交、不自动通过或关闭）；本人主动放弃须核清外部操作、确认原因与遗留 MR 处理计划，不计成功 | 按需触发 | [V2-094](../decisions/architecture-decisions.md#v2-094) | [扩展场景](review-scenarios.md#扩展场景) | V2-3 |
| **F-38** | 研发任务 · 结案 | **非成功类结案（无需改动 / 取消 / 失败）**：全仓无需改动时核对基线与验证依据后由本人确认“无需改动结案”（无空 MR）；安全结束且无未决外部操作后可由本人选择“已取消”或“失败结案”，均与成功交付分开统计 | 按需触发 | [V2-093](../decisions/architecture-decisions.md#v2-093) | [S32](review-scenarios.md#s32) | V2-2 ~ V2-3 |
| **F-39** | 研发任务 · 重开 | **已完成任务重开**：仅仍有项目提单权的本人说明理由后可重开原任务，分别记录重开、提交与启动并保留旧验收结论和 MR；原要求未满足走原版修复，目标变化新建需求版本并重新准入授权 | 按需触发 | [V2-095](../decisions/architecture-decisions.md#v2-095) | [扩展场景](review-scenarios.md#扩展场景) | V2-3 |

---

## 8. 交付中心、项目空间与管理中心

| 编号 | 入口 / 模块 | 功能项与核心要求 | 分类 | 规则依据 | 验证场景 | 建议里程碑 |
| --- | --- | --- | --- | --- | --- | --- |
| **F-40** | 交付中心 | **本人交付结果索引与对账入口**：按“待确认交付 / 待核对 / 部分交付 / 已交付到 MR”展示本人任务交付摘要、逐仓状态、未交付原因、MR 链接与只读合并进度，提供“核对未完成仓库”入口 | 首版必需 | [V2-035](../decisions/architecture-decisions.md#v2-035)、[V2-086](../decisions/architecture-decisions.md#v2-086) ~ [V2-088](../decisions/architecture-decisions.md#v2-088) | [S23](review-scenarios.md#s23)、[S27](review-scenarios.md#s27)、[S29](review-scenarios.md#s29) | V2-1（只读）<br>V2-3（完整） |
| **F-41** | 项目空间 | **项目与仓库就绪状态查看（只读）**：展示已接入项目、候选仓库与目标分支、运行环境与验证规则就绪状态、当前生效的必做与可选检查及失败原因 | 首版必需 | [V2-035](../decisions/architecture-decisions.md#v2-035)、[V2-097](../decisions/architecture-decisions.md#v2-097) | [S33](review-scenarios.md#s33)、[S49](review-scenarios.md#s49) | V2-1 |
| **F-42** | 项目空间 · 配置 | **项目可选自动检查配置维护**：仅项目检查配置权限人员可启用/停用平台提供的可选自动检查，记录操作人、时间、差异与原因；新规则仅对尚未首次进入规划的任务生效，不能削弱必做项 | 按需触发 | [V2-023](../decisions/architecture-decisions.md#v2-023)、[V2-028](../decisions/architecture-decisions.md#v2-028)、[V2-029](../decisions/architecture-decisions.md#v2-029)、[V2-041](../decisions/architecture-decisions.md#v2-041) | [S14](review-scenarios.md#s14)、[S49](review-scenarios.md#s49) | V2-2 |
| **F-43** | 管理中心 · 风险 | **项目级 / 跨项目级紧急停用与解除**：经授权人员暂停受影响操作，立即生效并记录范围、理由、执行人与时间并通知本人；继续核对未决结果与隔离不安全材料；解除须留据并由本人复核确认继续 | 按需触发 | [V2-029](../decisions/architecture-decisions.md#v2-029)、[V2-098](../decisions/architecture-decisions.md#v2-098) | [S34](review-scenarios.md#s34) | V2-2 |
| **F-44** | 管理中心 · 运维与预算 | **节点状态运维、软预算放行与执行诊断**：查看执行节点心跳/能力/排队与中断检查点，支持失联安全结束核实（关联 F-19）及软预算单次额度放行（不可绕过硬限额） | 按需触发 | [V2-057](../decisions/architecture-decisions.md#v2-057)、[V2-097](../decisions/architecture-decisions.md#v2-097) | [S33](review-scenarios.md#s33)、[S44](review-scenarios.md#s44)、[S45](review-scenarios.md#s45) | V2-2 |
| **F-45** | 管理中心 · 审计 | **证据生命周期管理与脱敏审计检索**：按结案后 90 天（本人）/ 365 天（审计）策略管理证据访问与到期清理（未决审计保留）；支持按任务/仓库/操作 ID/主体检索脱敏决定与证据索引 | 平台自动 | [V2-031](../decisions/architecture-decisions.md#v2-031)、[V2-090](../decisions/architecture-decisions.md#v2-090) | [扩展场景](review-scenarios.md#扩展场景) | V2-2 ~ V2-3 |

---

## 9. 明确不纳入首版（V2-1 ~ V2-3）的停用项与 V2-4 后移项对照

以下三类事项**严禁纳入 V2-1 ~ V2-3 研发排期**：

1. **已停用的 8 项旧流程规则**（随 [V2-102](../decisions/architecture-decisions.md#v2-102) 撤销）：`V2-026` 人工代码复核、`V2-027` 交付前人工核实、`V2-076`~`V2-078` 人工复核人选/分歧/重审、`V2-079`~`V2-081` 交付前人工核实指定/分派/重核。
2. **2026-12-25 正式拍板后移至 V2-4 的 3 项边界功能**：`F-08`（`V2-096` 外部单据主动刷新）、`F-10`（`V2-058` 开发中改版逐项沿用旧改动）、`F-20`（`V2-056` 取消中保存重做草稿），首版统一按 [PRD §5.4](orchestrail-v2-prd.md#54-已正式后移至-v2-4-的-3-项边界能力2026-12-25-拍板) 的替代方案实现。
3. **明确后置至 V2-4 或更远期的建议项**（见 [PRD 第 5.3 节](orchestrail-v2-prd.md#53-建议暂缓的能力非首版目标)）：通用工作流设计器、多供应商与多租户扩展、执行节点跨机热迁移、站外消息与个人订阅、批量导入与跨项目依赖编排、新项目分步接入向导、策略差异预览与试算、审计证据导出、执行池自动调度与容量分析。

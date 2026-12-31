# 技术架构评审

[实施状态](../../IMPLEMENTATION_STATE.md) · [产品决策](architecture-decisions.md) · [核心架构 RFC](../architecture/rfc-core-design.md) · [V2-3 API 契约](../architecture/api-contract-v2-3-pilot.md) · [V2-3 实施计划](../plans/v2-3-pilot-delivery-plan.md) · [演练与里程碑](../architecture/verification-plan.md)

**2026-12-28 门禁 G3 阶段性收口结论（已合入 `young8i/mn01-g3-drills` 终提交 `02b8f2d` 至本地 `main` 合并基线 `795dd29`，后端全量 212/212 回归含 SQLite 与 PG 16.16 通过 · 门禁 G3 暂不放行，暂停推进待人工现场补证）：** 本轮在 `mn01` 完成 **2 项真环境实测通过**（独立 PG 16.16 双进程跨进程 SSE 撤权实测 `45.663 ms`；真 Docker 非 Root 独立网络 24h 应用时钟原版重启与不可还原阻塞，`V2-010` 在上述范围通过，未等待自然 24h）并确认现场零影响（原 11 个容器、首单 `3b6fe38d4721446c9ca52461bca26929`、两仓 `main` 与两个 `!1` 完全一致，`18:38` 内存约 `3.29 GiB`、磁盘余 `49 GiB`、无 OOM，复查与建单入口维持锁定、新库停用）；同时仍有 **4 项人工现场操作缺证挂起**（观察令牌收窄与撤旧 `401`、独立安全员复查 RustFS 新合成隔离样本与 `control_audit` 只读扫描、真实 GitLab `WRITE_UNKNOWN` 锁止与只读对账、真实 GitLab 原 MR 四分支及 24h 到期/目标分支漂移拦截）。**`V2-006`、`V2-011`、`V2-012` 仍缺真环境实证；`V2-038` 四条止损红线（越权写入、重复外写、失效批准生效、关键证据泄露）均记「未验证」，不能记零。** 主人决定本轮阶段收口后暂停推进，待抽空按后端分角色现场清单（Orca 事项 190 附件）完成 `mn01` 手工操作补齐 4 项缺证、放行 G3 后再进入 D5 业务试点观察。[议题清单](#技术评审议题)与[2026-12-28 阶段性收口记录](#2026-12-28-g3-closure)列出各项依据与缺证边界。

## 首轮技术架构评审结论

2026-12-25 · 根据[产品决策](architecture-decisions.md)、[测试与验收需求](../product/orchestrail-v2-automated-testing.md)和[两个示例任务](../product/orchestrail-v2-user-journeys.md)走查候选设计，并用简化模型推演并发顺序。工作区尚无应用或运行环境。本轮没有用户实测、真实写入或组件选型。

**建议先验证一张任务如何从规划进入开发。** 正常路径保留创建人的[三次决定](architecture-decisions.md#v2-017)，分别为确认方案与用例、确认整单交付、亲自验收。切换窗口、重试和服务重启都不增加业务决定。

| 议题 | 走查发现 | 建议优先验证 |
| --- | --- | --- |
| [V2-002 本人待办](#v2-002) | 只在用户操作后刷新，已打开的页面可能在撤权后继续显示材料 | 服务端维护同一待办。各入口按当前权限重新读取，收到失效通知立即隐藏受限内容，断线时禁止提交 |
| [V2-013 并发与历史](#v2-013) | 不同请求编号可同时通过旧状态检查。事件去重也挡不住未见过的迟到结果 | 在同一事务中核对状态并更新版本。按执行归档事件，只用当前执行的连续事件更新进度 |
| [V2-007 确认位置](#v2-007) | 原模型每次执行至多一份方案，无法表示同次执行内退回重拟 | 进入规划即占用本单执行名额。控制面独立保存确认，生效后在同一次执行中启动开发。保留编排内等待作对照 |

下一步按[隔离验证用例](../architecture/verification-plan.md#首轮隔离验证)核实撤权、并发和重启。选用何种数据库、工作流引擎、对象存储与代码托管平台仍待评审。

### 并发模型推演

用本地 Python 脚本枚举下列顺序。每次从同一初始状态开始，不接数据库、浏览器、编排服务或仓库。计数反映模型中的错误顺序数，不能推算线上发生率。

| 输入与判错条件 | 对照模型 | 建议模型 |
| --- | --- | --- |
| 两次启动、两次确认、确认与改版、确认与退回重拟。每组两个不同的操作标识，都针对同一初始状态，均先读后写。每组 6 种交错，共 24 种。两项都被接受即出错 | 只在读取时检查，16/24 种同时接受两项 | 写入时原子核对预期版本和状态并推进版本，0/24 种重复接受，每种仅首个有效操作生效 |
| 当前执行 R2 收到开发事件 1、测试事件 2 及事件 2 的副本，混入旧执行 R1 的迟到事件。共 12 种不同排列。收齐后当前进度应为 R2 的测试阶段 | 去重后按到达顺序覆盖，10/12 种显示错误进度 | 按执行归档、去重，当前执行补齐缺口后按序推进，0/12 种显示错误进度 |
| 首次命令未生效或已生效但回执丢失，分别查询原操作，再模拟同一命令被重复投递 | 假设接收方持久保存已生效的操作标识，重收时不再启动 | 两种输入各产生一次启动。标识与实际启动能否一起持久保存仍待验证 |

**复算**　每组只有甲读写完再由乙读写，以及相反顺序这两种完全串行。其余 4 种都可能读到同一个旧版本，四组共 16 种。事件模型保留每个事件首次出现的位置，按到达顺序覆盖时，只有两个测试事件排在末尾的 2 种排列能显示正确进度。

以 [S08](../product/review-scenarios.md#s08) 为例，王工的两个窗口都读到流程状态版本 7。窗口甲确认方案并把流程状态版本推进到 8 后，窗口乙按版本 7 切换需求的请求就失效了。若窗口乙先切换，窗口甲的旧确认也会失效。这里的 7 和 8 仅供并发检查，确认方案不会创建新需求版本。

## 二轮技术架构走查结论（V2-003 ~ V2-012 · 2026-12-25 已拍板推进方向）

2026-12-25 · 针对其余 9 项议题补齐详细工程设计并沉淀至[核心技术架构 RFC](../architecture/rfc-core-design.md)。同日需求提出人正式拍板：**按 RFC 推荐方案推进 V2-2 开发实现，锁定后端 PostgreSQL 16 + Temporal + MinIO + Docker 沙箱与前端 React + TypeScript + Vite**；其中 `V2-003`/`V2-004`/`V2-005`/`V2-008`/`V2-009`/`V2-011` 方向已确认、在 V2-2 取得真实沙箱实测证据后正式签核；`V2-010` 隔离启动纳入 V2-2、24h 原版本重启闭环留 V2-3 实测签核；`V2-012` 留 V2-3 实测签核。

| 议题 | 推荐优先验证方案（草案） | 核心取舍与否决门槛 | RFC 详设 |
| --- | --- | --- | --- |
| [V2-003 流程与策略](#v2-003) | 内嵌不可变 `WorkflowRelease` + `PolicyPack`，首次规划冻结版本；紧急停用走独立实时拦截表 | 放弃首版引入 Julep 独立编排服务以降低双状态投影风险；编译期硬拦截任何削弱平台必做 4 项的配置 | [RFC §3.1](../architecture/rfc-core-design.md#31-v2-003-流程发布与执行策略) |
| [V2-004 仓库授权](#v2-004) | 业务确认仓库 ∩ 本版有效授权 ∩ 实时外部权限交集；节点层仅对交集仓库挂载可写 Worktree | `repo_write_grants` 物理绑定 `revision_id`，从数据结构杜绝跨版本沿用；仅联调仓库保持只读 | [RFC §3.2](../architecture/rfc-core-design.md#32-v2-004-仓库授权与逐仓写入拦截) |
| [V2-005 节点与恢复](#v2-005) | 首版能力匹配 + 原节点粘性绑定；以递增 `attempt_fence_token` 实现接手停写栅栏 | 放弃首版跨机热迁移（留 V2-4）；失联取消严禁凭超时放行，须有独立停机/运维核实留据 | [RFC §3.3](../architecture/rfc-core-design.md#33-v2-005-执行节点工作区恢复与停写栅栏) |
| [V2-009 故障与修复计数](#v2-009) | 三类结果严格分流；以 `fix_round_ledger` 在首次实际自动改码前原子落账 | 同轮跨仓共享 `round_no` 只扣 1 次；环境重试（每轮同中断最多 1 次）、补证与人工改码不扣额度 | [RFC §3.4](../architecture/rfc-core-design.md#34-v2-009-测试故障三分类与跨仓自动修复精确计次) |
| [V2-008 审查与交付绑定](#v2-008) | 独立只读 `AgentProfile` 审查完整变更；整单交付确认绑定 `binding_hash` 并在每次写入前重算 | 开发自查或缺失人工改动核对不可放行；提交/目标分支 Head 变更或批准超 24h 立即失效 | [RFC §3.5](../architecture/rfc-core-design.md#35-v2-008-独立审查隔离与交付确认强绑定) |
| [V2-010 测试服务与重启](#v2-010) | 执行节点独立容器网络 + 平台本人鉴权反代；服务 24h 时钟独立于批准时钟 | 到期仅停容器并保留 `snapshot_manifest_ref`；重启严格按原受测提交与配置还原，不可还原则阻塞 | [RFC §3.6](../architecture/rfc-core-design.md#36-v2-010-测试服务隔离与原版本重启) |
| [V2-011 证据与脱敏隔离](#v2-011) | 合格脱敏桶与受限隔离桶物理分离；存疑自动隔离并优先按原版补采 | 隔离原件禁止本人与开发者查看；安全人员仅受限只读且 `no-store`；本人 90d / 审计 365d 分离留存 | [RFC §3.7](../architecture/rfc-core-design.md#37-v2-011-跨轮证据链自动脱敏与隔离原件复查) |
| [V2-006 托管与远端核对](#v2-006) | **已签核内置集成**：取消外部 MCP，在 V2 后端直接内置受控 Git CLI 推送 + 内部 GitLab REST API；`GitDeliveryPort` 物理隔离模拟与真实写入 | 凭据由交付服务受控注入，严禁暴露给 Agent 或写入工作区；超时/未知冻结后续仓库写入，严禁盲目重试或关 MR 回滚 | [RFC §3.8](../architecture/rfc-core-design.md#38-v2-006-内置受控-git-推送内部-gitlab-适配与远端对账2026-12-25-方向已签核) |
| [V2-012 再交付与原 MR](#v2-012) | 再交付前逐仓读取原 MR 状态与远端 Head，执行开放更新 / 已合并另建 / 关闭另建 / 冲突阻塞四分支 | 严禁自动重开已关闭 MR 或覆盖他人提交；保留新旧 MR 关联与完整批准链 | [RFC §3.9](../architecture/rfc-core-design.md#39-v2-012-验收退回再交付与原-mr-关联状态机) |

<a id="第三轮技术架构"></a>

## 技术评审议题

技术架构是继产品架构和业务流程后的第三个评审阶段。本阶段分批评审下列六组问题。技术评审分工不授予业务代办权。V2-002 等三位编号表示议题，V2-2 等一位编号表示[里程碑](../architecture/verification-plan.md#建议里程碑)。

| 议题组 | 需要评审的问题 | 候选设计 | 状态 |
| --- | --- | --- | --- |
| 本人任务与并发 | [V2-002 多入口权限与待办](#v2-002) | [多入口共享待办](../architecture/technical-proposal.md#多入口共享待办) · [API 契约](../architecture/api-contract-v2-1-to-v2-2.md) | **已实测签核（G2）+ `mn01` 真环境跨进程 SSE 撤权复验通过**：2026-12-28 在 `mn01` 独立 PG 16.16 双进程复验通过（任务 `44c01e5cfa91435f8825ea5e3a1f9abb`：撤权至关流 `45.663 ms`、续传失效帧无业务正文、详情/材料/重新订阅 `403`、对照 `200`） |
| 本人任务与并发 | [V2-013 执行历史与并发控制](#v2-013) | [执行记录与并发](../architecture/technical-proposal.md#执行记录与并发) · [RFC §2](../architecture/rfc-core-design.md#2-核心物理数据模型草案候选-postgresql) | **已实测签核（G2）**：真实 PostgreSQL 16 部分唯一索引、乐观锁与幂等键实测通过 |
| 服务划分与方案确认 | [V2-007 方案确认与执行边界](#v2-007) | [方案确认放在哪里](../architecture/technical-proposal.md#方案确认放在哪里) · [RFC §2](../architecture/rfc-core-design.md#2-核心物理数据模型草案候选-postgresql) | **已实测签核（G2）**：控制面独立预确认 + 事务 Outbox 实测通过（确认前业务代码写入为 0） |
| 服务划分与方案确认 | [V2-003 流程发布与执行策略](#v2-003) | [流程与策略版本](../architecture/technical-proposal.md#流程与策略版本) · [RFC §3.1](../architecture/rfc-core-design.md#31-v2-003-流程发布与执行策略) | **V2-2 逻辑/契约实测留证（G2 签核）**：策略冻结、4 项必做硬拦截与紧急停用实测通过；**边界**：Temporal 当前以 SDK 契约 + 本地回退验证，独立 Temporal 服务端留待 V2-3 Wave 3B 实联 |
| 仓库与执行节点 | [V2-004 仓库授权与写入](#v2-004) | [逐仓写入](../architecture/technical-proposal.md#逐仓写入) · [RFC §3.2](../architecture/rfc-core-design.md#32-v2-004-仓库授权与逐仓写入拦截) | **V2-2 逻辑/契约实测留证（G2 签核）**：三方权限交集、物理防逃逸 Worktree、仅联调仓零写入与跨版授权隔离实测通过；生产真实仓库权限源在 Wave 3B 联调 |
| 仓库与执行节点 | [V2-005 执行节点、工作区与恢复](#v2-005) | [执行节点与恢复](../architecture/technical-proposal.md#执行节点与恢复) · [RFC §3.3](../architecture/rfc-core-design.md#33-v2-005-执行节点工作区恢复与停写栅栏) | **V2-2 逻辑/契约实测留证（G2 签核）**：原节点粘性绑定、`attempt_fence_token` 停写栅栏、本人接手/交还与运维安全结束留据实测通过；Docker 节点容器隔离在 Wave 3B 实联 |
| 测试修复与独立审查 | [V2-009 测试中断与修复计数](#v2-009) | [自动修复计数](../architecture/technical-proposal.md#修复计数与独立审查) · [RFC §3.4](../architecture/rfc-core-design.md#34-v2-009-测试故障三分类与跨仓自动修复精确计次) | **V2-2 逻辑/契约实测留证（G2 签核）**：三类结果分流、环境最多重试 1 次与 `fix_round_ledger` 跨仓精确计次（3/3 锁止）实测通过 |
| 测试修复与独立审查 | [V2-008 独立审查与交付确认的有效性](#v2-008) | [独立审查与交付依据](../architecture/technical-proposal.md#修复计数与独立审查) · [RFC §3.5](../architecture/rfc-core-design.md#35-v2-008-独立审查隔离与交付确认强绑定) | **V2-2/Wave 3A 逻辑/契约实测留证（G2/G3A 签核）**：只读独立审查、人工改动覆盖核验、异议复审、`binding_hash` 强绑定及真实交付 24h 批准过期/目标分支漂移复核均已本地协议桩复验通过；真实内网 GitLab 复验随 Wave 3B 闭环 |
| 测试服务与证据 | [V2-010 测试服务与原版本重启](#v2-010) | [测试服务与证据](../architecture/technical-proposal.md#测试服务与证据) · [RFC §3.6](../architecture/rfc-core-design.md#36-v2-010-测试服务隔离与原版本重启) | **`mn01` 真 Docker + 24h 应用时钟范围通过（门禁 G3 整体暂不放行）**：2026-12-28 在 `mn01` 真 Docker 非 Root 独立网络完成 24h 应用时钟原版重启与不可还原阻塞实测（任务 `45b54187f90f4b319e23ce0d8585d550`：旧预览到期 `404`、两类不可还原阻塞均 `422`、原版数据重启 `200` 且数据逐字节一致、临时容器与网络全部回收）；**边界**：采用应用时钟推进至 24h，未等待自然 24h |
| 测试服务与证据 | [V2-011 跨轮证据与脱敏](#v2-011) | [证据访问与隔离](../architecture/technical-proposal.md#证据访问与隔离) · [RFC §3.7](../architecture/rfc-core-design.md#37-v2-011-跨轮证据链自动脱敏与隔离原件复查) | **仍缺 `mn01` 真环境实证（挂起待补）**：离线双库各 `200`/`no-store`/审计留痕及 `mn01` `19448` 关闭态五项 `403` 已验；**待补**：独立设备登记、新库项目与角色登记、独立安全员现场复查 RustFS 新合成隔离样本及授权范围 `control_audit` 只读全量扫描 |
| 真实交付与再交付 | [V2-006 代码托管与远端核对](#v2-006) | [多仓交付如何避免重复写入](../architecture/technical-proposal.md#多仓交付如何避免重复写入) · [RFC §3.8](../architecture/rfc-core-design.md#38-v2-006-内置受控-git-推送内部-gitlab-适配与远端对账2026-12-25-方向已签核) | **仍缺真环境实证（挂起待补）**：`mn01` 首单 `3b6fe38d4721446c9ca52461bca26929`（`order-api !1`/`shop-web !1`）`ALL_VERIFIED` 与离线丢回执 `422`/重复锁止 `409`/5 次 GET 恢复已验；**待补**：① 观察令牌由组级收窄至 `order-api`/`shop-web` 两项目只读并完成新配置验证与撤旧 `401`（当前保持 `7/7 READY`、不撤旧令牌）；② 真实 GitLab `WRITE_UNKNOWN` 锁止与只读对账（待维护人在两仓先建精确保护再建 `g3-190-2471-receipt` 分支） |
| 真实交付与再交付 | [V2-012 再交付与 MR 关联](#v2-012) | [再交付与原 MR](../architecture/technical-proposal.md#再交付与原-mr) · [RFC §3.9](../architecture/rfc-core-design.md#39-v2-012-验收退回再交付与原-mr-关联状态机) | **仍缺真环境实证（挂起待补）**：Wave 3A 协议桩及离线验证（含原 MR 四分支及 24h 到期/目标分支漂移拦截）通过；**待补**：`mn01` 真实 GitLab 原 MR 四分支及 24h 到期/目标分支漂移拦截的真人批准与真实写入证据 |

S 编号指向[业务场景](../product/review-scenarios.md)，用于选择输入和预期。重启、丢失回执、乱序、模板发布等技术实验需另记实际观察。试点初值见[产品决策](architecture-decisions.md#试点默认值)。

<a id="v2-产品提案待决策"></a>

## 本人任务与并发

### V2-002

**多入口权限与待办**　比较主动刷新与事件通知后重读。怎样让任务、材料、待办和提醒只向有权用户展示，并拒绝他人代办？

**核对证据**　同项目两张单只能由各自创建人决定。验证同一外部单号、直达链接、双窗口、撤权和离线重读。对照两个账号的任务列表、可见材料、通知和操作记录，确认只读、运维及审计权限不产生代办权。

参考场景　[S01](../product/review-scenarios.md#s01)、[S02](../product/review-scenarios.md#s02)、[S04](../product/review-scenarios.md#s04)、[S05](../product/review-scenarios.md#s05)、[S30](../product/review-scenarios.md#s30)、[S51](../product/review-scenarios.md#s51)　·　产品依据　[V2-035](architecture-decisions.md#v2-035) 至 [V2-037](architecture-decisions.md#v2-037)、[V2-075](architecture-decisions.md#v2-075)、[V2-101](architecture-decisions.md#v2-101)、[V2-102](architecture-decisions.md#v2-102)

**首轮取舍**　王工的 TASK-1024 待确认方案，李工的 TASK-1025 待验收。即使同源，李工拿到查询单链接也不能替王工确认，王工缺席不阻塞导出单的验收。主动重读便于断线恢复，单用它无法及时处理一直打开的窗口。建议另传失效提示。若撤权后旧页面仍可读受限材料或提交决定，本项不能通过。通知协议待验证。

### V2-013

**执行历史与并发控制**　如何关联来源、任务、版本和执行，保证并发启动、恢复、重做和重开互不混淆？

**核对证据**　保留任务、需求版本、执行和操作标识。对照同一人多单、同来源多人各一单、暂停与重做。重放重复启动、并发确认、回执丢失和旧事件，核对启动次数、已生效结果及当前状态。可恢复的暂停仍占本单名额。

参考场景　[S03](../product/review-scenarios.md#s03)、[S06](../product/review-scenarios.md#s06)、[S38](../product/review-scenarios.md#s38)、[S39](../product/review-scenarios.md#s39)、[S40](../product/review-scenarios.md#s40)、[S43](../product/review-scenarios.md#s43)、[S73](../product/review-scenarios.md#s73)　·　产品依据　[V2-001](architecture-decisions.md#v2-001)、[V2-039](architecture-decisions.md#v2-039)、[V2-049](architecture-decisions.md#v2-049) 至 [V2-059](architecture-decisions.md#v2-059)、[V2-095](architecture-decisions.md#v2-095) 至 [V2-097](architecture-decisions.md#v2-097)、[V2-102](architecture-decisions.md#v2-102)

**首轮取舍**　按项目或负责人互斥会挡住其他任务，按需求版本互斥又会让同单两版并行。建议按任务限制活动执行，暂停、取消未核实均保留名额。恢复沿用原执行，安全结束且本人确认重做后才另建。同一操作重试由操作标识去重，不同操作竞争由流程状态版本裁决，见[并发模型推演](#并发模型推演)。

## 服务划分与方案确认

### V2-007

**方案确认与执行边界**　比较编排内持久等待和控制面独立预确认两种方式。退回重拟、基线变化和恢复时，如何关联方案与执行？

**核对证据**　用同一任务和相同用例分别走两种候选路径。记录重拟前后版本及等待时重启的恢复点，核对方案、用例、仓库与基线。确认前业务代码写入为零，过期或重复决定不能启动实现。

参考场景　[S07](../product/review-scenarios.md#s07)、[S08](../product/review-scenarios.md#s08)、[S35](../product/review-scenarios.md#s35)、[S36](../product/review-scenarios.md#s36)、[S66](../product/review-scenarios.md#s66)、[S67](../product/review-scenarios.md#s67)、[S68](../product/review-scenarios.md#s68)　·　产品依据　[V2-041](architecture-decisions.md#v2-041)、[V2-042](architecture-decisions.md#v2-042)、[V2-044](architecture-decisions.md#v2-044)、[V2-046](architecture-decisions.md#v2-046) 至 [V2-048](architecture-decisions.md#v2-048)、[V2-058](architecture-decisions.md#v2-058) 至 [V2-063](architecture-decisions.md#v2-063)

**首轮取舍**　优先验证控制面独立预确认，便于在业务库追溯退回、改版和重启前后的待办。代价是必须核对已确认记录与开发命令，防止漏发或错用新版。编排内持久等待可以沿用同一等待点，需核实编排恢复后与业务待办一致。若任一路径丢失退回记录、重复开工或确认前改码，就排除该实现。

### V2-003

**流程发布与执行策略**　如何划分服务、编排与执行职责，分离流程模板和执行策略，校验发布与恢复？是否需要独立工具？Julep 仅为候选。

**核对证据**　用相同样例回放发布前后任务，保存流程、策略和权限版本及恢复记录。新模板不改变在途执行，紧急停用即时生效。对照服务与编排的职责边界，说明确认前无写入如何保证。

参考场景　[S14](../product/review-scenarios.md#s14)、[S64](../product/review-scenarios.md#s64)、[S65](../product/review-scenarios.md#s65)　·　产品依据　[V2-029](architecture-decisions.md#v2-029)、[V2-041](architecture-decisions.md#v2-041)、[V2-098](architecture-decisions.md#v2-098)

**二轮走查取舍（草案）**　建议采用控制面内嵌的不可变 `WorkflowRelease` 与 `PolicyPack`（不引入 Julep 独立编排服务），通过编译期校验禁止关闭平台必做 4 项，在首次进入规划时冻结 `pinned_policy_release_id`；紧急停用通过独立实时拦截表 `emergency_halts` 旁路阻断而不改写固定版本。详见 [RFC §3.1](../architecture/rfc-core-design.md#31-v2-003-流程发布与执行策略)。

## 仓库与执行节点

### V2-004

**仓库授权与写入**　如何在实际写入时按仓库、需求版本和操作范围校验授权？

**核对证据**　分别验证已授权但未确认、已确认但未授权、授权过期或撤销、修复时涉及其他必要文件。保存各仓实际写入范围、拒绝原因和已有改动，核对补充授权不能跨需求版本沿用。

参考场景　[S09](../product/review-scenarios.md#s09)、[S10](../product/review-scenarios.md#s10)、[S11](../product/review-scenarios.md#s11)、[S76](../product/review-scenarios.md#s76)、[S80](../product/review-scenarios.md#s80)　·　产品依据　[V2-020](architecture-decisions.md#v2-020)、[V2-042](architecture-decisions.md#v2-042)、[V2-044](architecture-decisions.md#v2-044)、[V2-045](architecture-decisions.md#v2-045)、[V2-067](architecture-decisions.md#v2-067)、[V2-068](architecture-decisions.md#v2-068)、[V2-099](architecture-decisions.md#v2-099)

**二轮走查取舍（草案）**　建议以“已确认仓库 ∩ 本需求版本有效授权 ∩ 实时外部写权限”三者交集作为有效可写集合，`repo_write_grants` 物理绑定 `revision_id` 防止跨版沿用；执行节点只为交集内仓库挂载可写 Worktree，仅联调仓库保持只读并在工具写入钩子层二次拦截。详见 [RFC §3.2](../architecture/rfc-core-design.md#32-v2-004-仓库授权与逐仓写入拦截)。

### V2-005

**执行节点、工作区与恢复**　比较绑定能力匹配的节点与集中调度。如何恢复工作区和会话，证明旧执行不能再写？

**核对证据**　保存节点、工作区、检查点与停写证据。节点离线不静默改投，旧执行不能再写。本人接手期间 Agent 全单停写，交还后逐仓核对差异和冲突，不丢人工改动。

参考场景　[S12](../product/review-scenarios.md#s12)、[S13](../product/review-scenarios.md#s13)、[S43](../product/review-scenarios.md#s43)、[S44](../product/review-scenarios.md#s44)、[S45](../product/review-scenarios.md#s45)、[S46](../product/review-scenarios.md#s46)　·　产品依据　[V2-022](architecture-decisions.md#v2-022)、[V2-055](architecture-decisions.md#v2-055) 至 [V2-059](architecture-decisions.md#v2-059)、[V2-064](architecture-decisions.md#v2-064) 至 [V2-066](architecture-decisions.md#v2-066)

**二轮走查取舍（草案）**　首版建议采用能力匹配 + 原节点粘性绑定（跨节点切换延期至 V2-4）；通过单调递增的 `attempt_fence_token` 与停写回执保证本人接手与 Agent 严格互斥；取消失联必须取得“未发外部写入 + 独立停机/运维核实留据”方释放名额。详见 [RFC §3.3](../architecture/rfc-core-design.md#33-v2-005-执行节点工作区恢复与停写栅栏)。

<a id="v2-自动化测试待决策"></a>

## 测试修复与独立审查

### V2-009

**测试中断与修复计数**　如何分类故障并在跨仓、跨执行和恢复时准确计数？

**核对证据**　对照功能失败、环境中断与缺证据三类记录。跨仓同一轮自动改码只扣一次，重试、补证与环境恢复不扣，重做不重置。次数耗尽后仅本人有权时接手，交还后仍完整复测。

参考场景　[S15](../product/review-scenarios.md#s15)、[S16](../product/review-scenarios.md#s16)、[S48](../product/review-scenarios.md#s48)、[S79](../product/review-scenarios.md#s79)　·　产品依据　[V2-069](architecture-decisions.md#v2-069) 至 [V2-072](architecture-decisions.md#v2-072)、[V2-091](architecture-decisions.md#v2-091)

**二轮走查取舍（草案）**　建议按 `FUNCTIONAL_FAILURE`、`ENV_INTERRUPTED`、`EVIDENCE_INCOMPLETE` 三态严格分流；以 `fix_round_ledger(UNIQUE(revision_id, round_no))` 在 Agent 本轮首次实际写码前原子落账，同轮跨仓共享 `round_no` 只扣 1 次，环境重试（最多 1 次）、补证与人工改码不入账，耗尽 3 轮后锁止自动写码通道。详见 [RFC §3.4](../architecture/rfc-core-design.md#34-v2-009-测试故障三分类与跨仓自动修复精确计次)。

### V2-008

**独立审查与交付确认的有效性**　如何隔离开发与审查 Agent，将本人确认交付绑定到整单受测提交、目标、权限和检查依据？

**核对证据**　核对开发和审查 Agent 的身份、访问范围、两仓受测提交、人工改动和检查证据。验证自查、缺权、他人操作、争议未解、提交变化和批准过期不能放行。本人三次决定分别留据。

参考场景　[S17](../product/review-scenarios.md#s17)、[S18](../product/review-scenarios.md#s18)、[S22](../product/review-scenarios.md#s22)、[S25](../product/review-scenarios.md#s25)、[S50](../product/review-scenarios.md#s50)　·　产品依据　[V2-017](architecture-decisions.md#v2-017)、[V2-018](architecture-decisions.md#v2-018)、[V2-023](architecture-decisions.md#v2-023) 至 [V2-025](architecture-decisions.md#v2-025)、[V2-030](architecture-decisions.md#v2-030)、[V2-073](architecture-decisions.md#v2-073)、[V2-075](architecture-decisions.md#v2-075)、[V2-082](architecture-decisions.md#v2-082) 至 [V2-085](architecture-decisions.md#v2-085)、[V2-102](architecture-decisions.md#v2-102)

**二轮走查取舍（草案）**　建议为独立审查注册只读 `AgentProfile` 与隔离会话，强制核对包含人工改动的全量逐仓提交，异议须走独立复审不可人工改判；本人整单交付确认生成强绑定的 `binding_hash`（含各仓受测提交、目标 Head、测试/审查摘要与规则版本），每次远端写入前重算比对，失效即阻断。详见 [RFC §3.5](../architecture/rfc-core-design.md#35-v2-008-独立审查隔离与交付确认强绑定)。

## 测试服务与证据

### V2-010

**测试服务与原版本重启**　如何隔离各任务的端口、数据和访问权限，分别管理服务与证据？

**核对证据**　并行运行两项任务，核对各自的端口、数据与访问范围。停服后报告仍可查。记录重启前后提交、配置、数据和就绪时间。权限变化、节点离线或材料缺失时不得以其他版本替代。

参考场景　[S01](../product/review-scenarios.md#s01)、[S61](../product/review-scenarios.md#s61)、[S62](../product/review-scenarios.md#s62)　·　产品依据　[V2-030](architecture-decisions.md#v2-030)、[V2-031](architecture-decisions.md#v2-031)、[V2-089](architecture-decisions.md#v2-089)、[V2-090](architecture-decisions.md#v2-090)

**二轮走查取舍（草案）**　建议按 Run 隔离容器网络并经平台鉴权反代仅向任务本人暴露验收入口；`test_service_leases` 独立维护自 `ready_at` 起算的 24h 时钟，到期仅停容器并保留 `snapshot_manifest_ref`；重启强制按原提交、配置与数据快照还原，无法还原则标明阻塞不替代最新分支。详见 [RFC §3.6](../architecture/rfc-core-design.md#36-v2-010-测试服务隔离与原版本重启)。

### V2-011

**跨轮证据与脱敏**　如何关联首次测试、退回和复测，核验敏感字段识别、隔离存储与副本复查？

**核对证据**　从原验收条件追到用例、失败提交和复测证据。验证原件在普通入口不可见，合格副本对应原步骤和提交。保留复查、访问变化和清理依据，技术评审记录不附隔离原件。

参考场景　[S19](../product/review-scenarios.md#s19)、[S20](../product/review-scenarios.md#s20)、[S31](../product/review-scenarios.md#s31)、[S86](../product/review-scenarios.md#s86)　·　产品依据　[V2-032](architecture-decisions.md#v2-032) 至 [V2-034](architecture-decisions.md#v2-034)、[V2-091](architecture-decisions.md#v2-091)、[V2-100](architecture-decisions.md#v2-100)

**二轮走查取舍（草案）**　建议采用 `evidence-clean`（合格脱敏桶）与 `evidence-quarantine`（隔离原件桶）物理双桶架构，产物绑定 `(revision_id, run_id, round_no, ac_id, step_id, tested_commits_hash)` 实现跨轮回溯；脱敏存疑自动入隔离桶并优先原版补采，独立安全人员仅受限只读且强制 `no-store`，本人 90d 与审计 365d 分别控制。详见 [RFC §3.7](../architecture/rfc-core-design.md#37-v2-011-跨轮证据链自动脱敏与隔离原件复查)。

## 真实交付与再交付

### V2-006

**代码托管与远端核对**　比较托管平台、状态同步和故障恢复方式。内部 GitLab 仅为候选。

**核对证据**　区分模拟和获准的真实交付。核对模拟写入数为零，真实写入前逐仓复核批准和远端策略。保留响应丢失、部分成功及刷新合并状态时的远端记录，证明未重复写入或误判结果。

参考场景　[S23](../product/review-scenarios.md#s23)、[S26](../product/review-scenarios.md#s26)、[S27](../product/review-scenarios.md#s27)、[S58](../product/review-scenarios.md#s58)、[S84](../product/review-scenarios.md#s84)　·　产品依据　[V2-018](architecture-decisions.md#v2-018)、[V2-019](architecture-decisions.md#v2-019)、[V2-086](architecture-decisions.md#v2-086) 至 [V2-088](architecture-decisions.md#v2-088)

**签核结论（2026-12-25 需求提出人确认）**　取消外部 `internal_gitlab` MCP 进程依赖，在 V2 后端直接内置受控 Git CLI 推送 + 内部 GitLab REST API（创建/更新/核实 MR），凭据由 V2 交付服务受控注入且不暴露给 Agent 或工作区；维持 `GitDeliveryPort` 模拟与真实物理隔离、逐仓幂等副作用账本、未知先对账与不执行 Merge（[V2-019](architecture-decisions.md#v2-019)）。详见 [RFC §3.8](../architecture/rfc-core-design.md#38-v2-006-内置受控-git-推送内部-gitlab-适配与远端对账2026-12-25-方向已签核)。真实 GitLab 集成压测在 `V2-3` 补齐。

### V2-012

**再交付与 MR 关联**　如何识别分支归属、他人提交和原 MR 状态，避免中断或重复请求产生重复操作？

**核对证据**　覆盖开放、已合并、关闭未合并和结果未知的 MR。逐轮对照报告、本人确认、实际提交及新旧 MR 关系，证明旧批准不能放行新提交，不覆盖他人改动。

参考场景　[S31](../product/review-scenarios.md#s31)、[S57](../product/review-scenarios.md#s57)、[S60](../product/review-scenarios.md#s60)、[S63](../product/review-scenarios.md#s63)　·　产品依据　[V2-084](architecture-decisions.md#v2-084)、[V2-085](architecture-decisions.md#v2-085)、[V2-087](architecture-decisions.md#v2-087)、[V2-088](architecture-decisions.md#v2-088)、[V2-092](architecture-decisions.md#v2-092)

**二轮走查取舍（草案）**　建议再交付前逐仓读取原 MR 实时状态与源分支 Head，严格按“开放且无他人改动则更新 / 已合并则基于合入结果另建 / 关闭未合并则新分支另建不重开 / 含他人改动或未知则阻塞”四分支处理，保留新旧 MR 关联与独立批准记录。详见 [RFC §3.9](../architecture/rfc-core-design.md#39-v2-012-验收退回再交付与原-mr-关联状态机)。

## 评审记录

按[分阶段验证计划](../architecture/verification-plan.md#分阶段取得证据)准备材料。在对应议题下追加记录，保留前次结果。只有证据支持且经需求提出人确认，才把对应议题标为已确认。未验证的候选继续保留，模拟结果单列。

| 记录项 | 填写内容 |
| --- | --- |
| 评审对象 | 日期、V2 编号、S 编号、候选方案和比较范围 |
| 验证过程 | 环境、输入、是否模拟、预期、实际结果和可复查的脱敏证据链接 |
| 结论 | 适用范围、局限、未解决问题、建议、确认人及确认日期 |

### 2026-12-25 · V2-0 首轮隔离验证记录（V1 底座证据核对 + V2 增量实测）

- **评审对象**：2026-12-25 · `V2-002`、`V2-013`、`V2-007` · 场景 `S02`、`S03`、`S04`、`S06`、`S07`、`S08`、`S10`、`S35`、`S36`、`S39`、`S43`、`S44`、`S51`、`S66`、`S67`、`S68`、`S73`；对照 V1 固定提交 `e450d1ce9235c5ecd7eb1efe1c78c3a41a8de0ef` 与 V2 新增增量（独立预确认 vs 编排内持久等待）。
- **验证过程**：
  1. **V1 已跑通底座证据（真实 PostgreSQL 16.13 + Temporal 1.31.2 + MinIO + 内部 GitLab）**：经授权查阅[V1 复用参考图](../references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)，确认 V1 已实测通过 Temporal 恢复/Replay、Stage Attempt Fencing、Operation Intent 幂等、SSE 断点续传、Docker Sandbox、执行节点粘性冻结及真实 GitLab Push/MR 对账。
  2. **V2 独有增量隔离实验（本地 SQLite WAL 事务 + 多线程并发 + 磁盘重启 + 模拟执行端，真实远端写入为 0）**：执行 [run_verification.py](../../experiments/v2-0-isolation/run_verification.py)，全部 5 组增量实验通过（`all_passed: true`），脱敏结果留存于 [evidence-2026-12-25.json](../../experiments/v2-0-isolation/evidence-2026-12-25.json)：
     - `V2-002`：李工无权及只读权访问王工 `TASK-1024` 均无法代办（代办生效数 `0`）；王工撤权后推送无敏感正文失效信号（`1` 条），随后读取与旧窗口提交均返回 `403`，恢复权限后重读返回 `200`。
     - `V2-013`：同操作键 8 线程并发仅建 `1` 个 Run，同键异载荷返回 `409`；额外 10 线程争抢启动全部被部分唯一索引拦截（`10/10` 返回 `409`），同时李工 `TASK-1025` 并行启动成功；20 轮双窗口竞争“确认方案 vs 正式切版”双接受数为 `0`；暂停与失联均保持占位，缺独立证据被拒（`422`），运维留据后重做新建 `RUN-TASK-1024-2` 且 `fix_rounds_used=1` 未重置；12 种乱序与旧执行迟到事件排列错判数为 `0`。
     - `V2-007`：方案 A（控制面独立预确认 + Outbox）与方案 B（编排内持久等待）在确认前写入数均为 `0`、退回重拟与回执丢失重启后开发启动均为 `1` 次；但方案 A 无需跨端维护等待令牌与业务待办双向对账，综合复杂度更低。首次写入门禁拦截过期待办（`409`）、单仓缺写权（写入 `0`）、仅联调仓 `mall-gateway`（写入 `0`）、基线有影响/未知均暂停；`S68` 仅重确认完整 `A3` 并沿用 `A1/A2` 与方案。
- **结论与边界**：
  - **建议采纳方向**：① `V2-002` 采用服务端单一待办 + 无敏感正文失效通知 + 每次读写实时鉴权；② `V2-013` 采用 `Task → TaskRevision → Run` 三层结构 + 部分唯一索引单活动 Run + 乐观锁 `state_version` + 连续序列归档；③ `V2-007` 优先采用**控制面独立预确认 + 事务 Outbox 幂等投递**，并按[复用评估](../references/v1-reuse-map.md#2026-12-25-v1-底座验证核对与-v2-复用评估记录)改造复用 V1 已验证的 PostgreSQL/Temporal/MinIO/SSE 底座。
  - **局限与签核状态**：2026-12-25 需求提出人已签核 `V2-002`、`V2-006`（内置受控 Git 推送 + 内部 GitLab REST API，取消外部 MCP）、`V2-007`（控制面独立预确认 + Outbox）与 `V2-013` 的架构方向并批准启动 `V2-1` 工程脚手架；真实 PostgreSQL + 浏览器 SSE 联调在 `V2-1` Wave 0 复验，真实 GitLab 交付在 `V2-3` 复验。

### 2026-12-25 · 下一阶段推进策略、范围边界与技术栈拍板记录

- **决策主体与日期**：2026-12-25 · 需求提出人正式拍板。
- **阶段推进策略**：确认按「先短收口 V2-1 生产化底座（PostgreSQL 16 + 真实会话鉴权 + React/TS/Vite 正式前端工程 + 浏览器双窗口 SSE 复验），再正式推进 V2-2（受控开发验证版）」顺序执行，同步启动 Wave 0 前后端开发。
- **产品范围收口**：正式将 `V2-096`（外部单据主动刷新 / `F-08`）、`V2-056`（取消中保存重做草稿 / `F-20`）、`V2-058`（开发中改版逐项沿用旧改动 / `F-10`）全部后移至 `V2-4`，不纳入 `V2-2`。
- **技术方向与基础栈锁定**：
  - 后端底座锁定：**PostgreSQL 16 + Temporal + MinIO + Docker 沙箱**；
  - 前端技术栈锁定：**React + TypeScript + Vite**；
  - 议题推进安排：`V2-003`、`V2-004`、`V2-005`、`V2-008`、`V2-009`、`V2-011` 确认按 [核心架构 RFC](../architecture/rfc-core-design.md) 推荐草案进入 V2-2 实现并在 V2-2 实测签核；`V2-010` 的隔离测试服务启动与反代纳入 V2-2、24h 原版本重启闭环留待 V2-3 实测签核；`V2-012` 留待 V2-3 实测签核。
- **实施与契约基线**：详见[V2-1 收口与 V2-2 实施计划](../plans/v2-1-exit-and-v2-2-plan.md)与 [V2-1/V2-2 API 契约](../architecture/api-contract-v2-1-to-v2-2.md)。

### 2026-12-26 · V2-2 门禁 G2 实测签核与本地沙箱边界留证记录

- **评审对象**：2026-12-26 · `V2-002`、`V2-013`、`V2-007`（复验闭环）、`V2-003`、`V2-004`、`V2-005`、`V2-008`、`V2-009`、`V2-011` 及 `V2-010`（隔离启动与反代部分） · 合并基线 `7824821`（后端 `083b131` + 前端 `cf99a33`） · 场景覆盖 `S01`~`S24`、`S30`、`S32`~`S51`、`S64`~`S68` 及后移项负向验证。
- **验证过程与实测证据**：
  1. **自动化测试与集成验证全绿**：
     - 后端 **76/76 passed**（`tests/test_wave0.py`、`test_wave0_postgres.py`、`test_wave1.py`、`test_wave2.py`、`test_v2_1_readonly_api.py`、`test_builtin_git_delivery.py`），包含真实 **PostgreSQL 16** 下 Alembic `0001_wave0`~`0003_execution` 建表、部分唯一索引 `uq_active_run_per_task`、乐观锁 `state_version`、幂等键冲突拦截与 PG `LISTEN/NOTIFY` 跨进程 SSE 失效推送；
     - 前端 **54/54 passed**（React + TypeScript + Vite 组件与状态单测，严格对齐 `contracts/openapi.json` v2.2）；
     - 浏览器 E2E **10/10 契约 E2E + 4/4 合并态真实后端模拟交付 E2E 全绿**（覆盖双窗口撤权即刻遮蔽、断线禁提交、提单准入冻结、方案确认与接手停写、测试修复计次、独立审查异议、隔离原件复查及靛紫模拟交付闭环）；
     - **零远端写入硬断言通过**：`deliveries` 表级约束 `zero_remote`（`real_remote_writes=0 AND NOT can_enter_acceptance`）与 `DryRunDeliveryAdapter` 物理无网络隔离双重生效，全程 `real_remote_writes == 0`。
  2. **逐项议题实测留证**：
     - `V2-003`：首次进入规划冻结 `pinned_policy_release_id`，`POST /v2/projects/{id}/policy-packs` 编译期硬拦截关闭 4 项必做门禁（`422 MANDATORY_CHECK_LOCKED`），`emergency_halts` 实时阻断写入且不改写冻结规则；
     - `V2-004`：确认仓 ∩ `repo_write_grants(revision_id)` ∩ 实时外部写权交集校验生效，防符号链接逃逸 Worktree 隔离仅联调仓零写入，新版不沿用旧版授权；
     - `V2-005`：原节点粘性绑定、`attempt_fence_token` 递增停写栅栏、本人接手需等待停写回执（`409 AGENT_STOP_PENDING`）、交还差异冲突检测及失联取消强制运维提交独立停机证据（`422 SAFE_STOP_EVIDENCE_REQUIRED`）；
     - `V2-009`：功能失败 / 环境中断（每轮同中断最多自动重试 1 次、不扣次）/ 缺证据三分类生效，`fix_round_ledger` 仅在首次实际改码原子扣次且同轮跨仓只扣 1 次，`3/3` 耗尽返回 `422 FIX_ROUNDS_EXHAUSTED` 并转本人接手；
     - `V2-008`：独立只读审查员校验覆盖全部变更仓与人工改动，开发自查或漏审返回 `422 INDEPENDENT_REVIEW_INCOMPLETE`，异议仅能提交独立复审不可人工改判，预检计算并强比对 `binding_hash`；
     - `V2-011`：敏感字段自动扫描命中即入 `evidence-quarantine`，普通入口不返回原件 URL 与正文，仅另行授权且非本人/开发者的独立安全员可通过 `/v2/quarantine/{id}` 受限只读查看（强制 `Cache-Control: no-store`、`CSP: default-src 'none'; frame-ancestors 'none'; sandbox`、`X-Download-Options: noopen`）并复查替换清理；
     - `V2-010`（前半段）：测试服务按 Run 隔离启动并通过 `/preview/{lease_id}/*` 网关强制本人鉴权反代（他人/撤权返回 `403`），租约预留 `snapshot_manifest_ref`。
- **如实标注的本地沙箱验证边界（重要）**：
  - **已实联生产级组件**：PostgreSQL 16 + Alembic 迁移、真实浏览器（Playwright）前后端联调、本地真实 bare Git 非强推测试。
  - **尚未实联的真实基础设施（V2-2 仅完成本地沙箱逻辑与契约验收）**：
    1. **Docker 守护进程**：当前以本地隔离进程回环服务（`lab.serve`）+ 平台本人鉴权反代验证逻辑与隔离契约，尚未接入真实 Docker 容器网络隔离；
    2. **独立 Temporal 服务端**：当前已在 `src/orchestrail_v2/api/worker.py` 定义 Temporal Python SDK `ExecutionWorkflow`/`Activities`，但门禁测试运行于本地 `tick` 轮询回退路径，尚未接入独立 Temporal Server 做跨进程持久化 Replay 实测；
    3. **真实 MinIO 服务端**：当前以本地受控双目录（`evidence-clean` / `evidence-quarantine`）+ MinIO SDK 适配代码验证隔离与 `no-store` 策略，尚未实联独立 MinIO 对象存储服务与桶策略；
    4. **企业 OIDC 与获准内部 GitLab 靶标仓**：当前通过沙箱登录/OIDC 协议桩与本地 bare Git 测试覆盖，真实企业 OIDC 与内部 GitLab 实例留在 V2-3 试点基础设施波次实联。
  - **补齐归属**：上述未实联基础设施全部显式挂靠 **[V2-3 实施计划 Wave 3B](../plans/v2-3-pilot-delivery-plan.md#wave-3b试点基础设施实联与获准内部-gitlab-真实演练)** 完成真实实联复验，方可作为门禁 G3 试点放行依据。
- **签核结论与 V2-3 待最终签核项**：
  - **确认人及日期**：2026-12-26 · 需求提出人（主人）正式签核通过 **门禁 G2**，批准同步更新 V2-2 基线并启动 V2-3 前置规划、UX/UI 增量规范与 API 契约。
  - **V2-3 待最终签核三项核心议题**：① **`V2-006`**（内置受控 Git CLI 推送 + 内部 GitLab REST API 真实演练实测、写入未知只读对账与部分交付闭环）；② **`V2-010`**（验收服务 24h 到期停服后基于 `snapshot_manifest_ref` 的原版本重启闭环 + Docker 真实容器隔离）；③ **`V2-012`**（验收退回原版修复与原 MR 开放更新/已合并另建/关闭另建/含他人提交阻塞四分支再交付）。

### 2026-12-26 · V2-3 开工前置决策（D1–D5）主人拍板签核记录

- **决策主体与日期**：2026-12-26 · 需求提出人（主人）正式拍板 V2-3 全部 5 项前置决策（详见[V2-3 实施计划 §6](../plans/v2-3-pilot-delivery-plan.md#6-开工前待主人拍板的前置决策清单)），全部采用推荐方案并授权立即合入规划文档、启动 Wave 3A 前后端开发：
  - **D1（2026-12-26 已拍板）**：按两波推进——Wave 3A 使用本地真实 bare Git + Fake GitLab REST API 协议桩跑通全链路过门禁 G3A，Wave 3B 对接真实内网服务与基础设施；立即合入规划文档并派发 Wave 3A。
  - **D2（2026-12-26 已拍板）**：内部 GitLab 凭据采用「项目级受控专用交付令牌（最小 `write_repository` + `api`，严禁 Merge/Admin 权限，运行时注入不落盘）+ 实时校核本人权限」。
  - **D3（2026-12-26 已拍板）**：Wave 3B 基础设施实联优先级锁定为 `1. 内部 GitLab 靶标仓 → 2. Docker 容器隔离与原版重启 → 3. 真实 MinIO 双桶 → 4. 独立 Temporal 服务与企业 OIDC`。
  - **D4（2026-12-26 已拍板）**：验收服务 24h 停服后原版本重启，若依赖不可还原的共享外部测试库，严格按 [V2-089](architecture-decisions.md#v2-089) 返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞，绝不降级替换最新分支或脏环境。
  - **D5（2026-12-26 已拍板）**：首期试点锁定 1 个项目、2–3 名研发、观察 2 周且至少完成 5 单，沿用 6 项默认试点时限（批准 24h、服务 24h、提醒 2/5/10 日、证据留存 90d/365d）。
- **对技术议题的影响**：上述拍板明确了 `V2-006` 凭据最小权限边界与 `V2-010` 不可还原数据快照的阻塞红线；`V2-006`、`V2-010`、`V2-012` 的最终技术签核仍须在 Wave 3A/3B 取得实测留证并通过门禁 G3 后入档。

### 2026-12-26 · V2-3 Wave 3A 门禁 G3A 本地协议桩与四条红线留证记录

- **评审对象**：2026-12-26 · `V2-006`（内置受控 Git CLI 推送 + 内部 GitLab REST API 与对账）、`V2-010`（24h 停服保留证据与按 `snapshot_manifest_ref` 原版本重启闭环）、`V2-012`（验收退回原版修复与原 MR 四分支再交付）及 `V2-008`（真实交付 24h 批准有效期与目标分支漂移复核） · 合并基线 `4f7c9d2`（后端 `8727f1b` + 前端 `a5b969d`） · 场景覆盖 `S25`~`S32`、`S52`~`S63`、`S74`、`S75`、`S79`、`S83`~`S86`。
- **验证过程与实测证据**：
  1. **自动化测试与合并态集成复验全绿**：
     - 后端 **112/112 passed**（含 `tests/test_wave3_delivery.py`、`test_wave3_acceptance.py`、`test_wave3_contract.py` 及既有 Wave 0–2 全部套件），包含真实 **PostgreSQL 16.16** 下 Alembic `0001_wave0`~`0004_v2_3_pilot_delivery` 往返迁移与分流约束（`SIMULATION` 硬锁 `real_remote_writes=0 AND NOT can_enter_acceptance`，`REAL` 走受控真实交付链路）验证；
     - 前端 **81/81 passed**（含 `wave3DeliveryAndSse.test.tsx`、`wave3AcceptanceAndReopen.test.tsx`、`wave3Alignment8727f1b.test.tsx` 及既有组件/状态单测，严格对齐 `contracts/openapi.json` v2.3）；
     - 浏览器 E2E **14/14 契约 E2E + 5/5 合并态真实后端 E2E 全绿**（含 `frontend/e2e/wave3a-live-pilot.spec.ts` `REAL` 本地试点全链路：受控真实交付预检、24h 批准、本地 bare Git 非强推、Fake GitLab MR 创建/核实、三合一验收工作区、24h 停服按 `snapshot_manifest_ref` 原版重启及退回四分支再交付）。
  2. **逐项议题本地协议桩实测留证**：
     - `V2-006`：以本地真实 bare Git 仓库 + 进程内 Fake GitLab REST API 协议桩驱动真实 `BuiltinGitLabDeliveryService`（临时 0700 `GIT_ASKPASS` 注入凭据并在退出即销毁、脱离日志脱敏）；实测通过逐仓非强推与 MR 核实、无需改动仓跳过建空 MR、首次写入前停止、超时丢回执 `WRITE_UNKNOWN` 琥珀锁止与只读对账（`MR_VERIFIED` / `CONFIRMED_NOT_APPLIED` / `UNKNOWN_BLOCKED`）、部分交付只补明确缺项或带遗留 MR 核对计划终止（不自动关 MR、不删分支）及只读合并状态刷新；全链路无任何 Merge 或部署动作，模拟交付仍维持 `real_remote_writes == 0`；
     - `V2-010`：验收服务自就绪起独立计时 24h（与批准时钟分离）；到期仅停服并保留测试报告与 `snapshot_manifest_ref`；本人有权时可一键按原受测提交与配置快照重启并重新计 24h、不重建 MR；当快照/外部测试库不可还原时严格按 D4 与 [V2-089](architecture-decisions.md#v2-089) 返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞，绝不降级替换最新分支；
     - `V2-012`：验收不通过留在原版补复现步骤与预期/实际差异，经完整复测、重新独立审查与重新确认后，按原 MR 四分支安全再交付——开放无他人改动更新原 MR、已合并基于合入结果另建关联 MR、关闭未合并新分支另建不重开、开放含他人提交触发深红停顿卡阻塞且零强推覆盖；
     - `V2-008`（真实交付风控闭环）：批准超 24h、提交变化或目标分支 Head 前进在每次写入前重算 `binding_hash` 均立即阻断。
  3. **`V2-038` 四条止损红线本地协议桩与合并态实测结果（全为 `0`）**：
     - 越权写入：`0`；
     - 重复外部写入：`0`；
     - 过期/失效批准生效：`0`；
     - 关键证据泄露：`0`。
- **如实标注的本地验证边界与待最终签核说明（重要）**：
  - **本轮门禁 G3A 已实测组件**：真实 PostgreSQL 16.16 + Alembic `0004` 迁移、本地真实 bare Git 仓库 + 进程内 Fake GitLab REST API 协议桩、合并态真实后端 + Playwright 浏览器全链路。
  - **尚未实联的真实内网环境**：获准试点**真实内部 GitLab 靶标仓**、真实 **Docker 守护进程**（非 Root 容器网络隔离与原版重启）、真实 **MinIO 物理双桶**、独立 **Temporal 服务端**与**企业 OIDC**。
  - **议题状态边界**：`V2-006`、`V2-010`、`V2-012` 已完成本地真实 bare Git + Fake GitLab 与合并态浏览器复验，**不作为最终技术签核结论**，须待 **Wave 3B 真实内网环境实联复验通过并满足门禁 G3 后完成最终签核**。
- **签核结论与 Wave 3B 推进安排**：
  - **确认人及日期**：2026-12-26 · 需求提出人（主人）正式签核通过 **V2-3 Wave 3A 门禁 G3A**，授权快进合入本地 `main`（基线 `4f7c9d2`）并启动 **Wave 3B 两步推进**：第一步先完成代码级实联适配与本地编排栈准备（含前端路由级代码分割优化），第二步待主人提供内网靶标环境后即执行真环境联调与门禁 G3 终审。

### 2026-12-27 · V2-3 Wave 3B 第一步合入 `main` 与内网联调就绪记录

- **评审对象与基线**：2026-12-27 · Wave 3B 第一步代码级实联适配器、`deploy/` 试点 Compose + Nginx 编排栈、`python -m orchestrail_v2.infra.preflight` 一键预检 CLI 与前端路由级代码分割优化，合并基线 `61a674f`（按序保留后端 `663f48d` → 前端 `fc9bab8` 合并历史），已按主人授权快进合入本地 `main`。
- **隔离集成复验结果**：后端 **135/135 passed**（含真实 PostgreSQL 16.16、`deploy/` 静态展开与预检/适配器测试）；前端 **92/92 Vitest passed**（路由级代码分割消除 >500 kB 构建告警，主入口 20.78 kB / 最大包 142.79 kB）、**16/16 契约 E2E + 5/5 合并态真实后端 E2E 全绿**，`V2-038` 四条止损红线维持 `0`。
- **签核边界与下一步**：本次合入仅代表代码级实联适配器、编排栈与预检入口就绪；**`V2-006`、`V2-010`、`V2-012` 的最终技术签核及真实基础设施（内部 GitLab 靶标仓、Docker 守护进程、真实 MinIO 双桶、独立 Temporal 服务端、企业 OIDC）实联复验均尚未签核**，当前暂停待命，待主人提供内网靶标环境接入后在 **Wave 3B 第二步**完成终审与门禁 G3 入档。

### 2026-12-28 · mn01 七项基础设施实联与首单真实双仓交付留证记录

- **评审对象与基线**：2026-12-28 · Wave 3B 第二步 `mn01` 真环境阶段里程碑，涉及 `V2-002`、`V2-003`、`V2-004`、`V2-005`、`V2-006`、`V2-010`、`V2-011`、`V2-012` 的基础设施实联预检与首单真实双仓交付验证；分支 `young8i/mn01-executor-env`（终提交 `c16b30e5fb84b06bf5e1d7da6df5561158cddc59`）已获主人授权 `--no-ff` 合入本地 `main`（合并基线 `3ab5dc7`）。
- **验证过程与实测证据**：
  1. **七项 `infra.preflight` 全部 `READY`（退出码 `0`）**：
     - **PostgreSQL 16.16**：Alembic 迁移 `0001` → `0005` 全链就绪；
     - **真实 GitLab CE 19.7.0**：容器稳定运行于 `2.77/4 GiB`（无 OOM），`403` 非管理员能力校核收口生效，四组实时 D2 权限校核全部通过；
     - **Docker**：真实 Docker 守护进程隔离运行就绪；
     - **RustFS 1.1.0 物理双桶**（S3 兼容）：合格桶与隔离桶物理分离，实测跨桶读取返回 `AccessDenied`；
     - **Temporal 1.27.2**：独立 Temporal 服务端与非 root 启动脚本就绪；
     - **同机试点 OIDC**：`mn01` 环回 HTTPS 仅限本人试点 OIDC 签发服务就绪；
     - **离线 AI**：默认离线确定性执行器探针 `READY`（`engineer` 企业推理因共享认证文件已按主人决定暂缓）。
  2. **首单真实双仓交付达 `ALL_VERIFIED`**：
     - 在 `mn01` 真实 GitLab CE 19.7.0 靶标仓跑通首单双仓交付，成功生成并核实 **`order-api !1`** 与 **`shop-web !1`**，状态达 **`ALL_VERIFIED`**；
     - 全程共执行 **4 次操作、落账 4 个唯一回执**（逐仓推送与 MR 建/核无重复写入）；
     - 核对远端分支：**双仓 `main` 均未发生任何变更**（严格遵守 `V2-019` 禁自动合并），仅联调仓 **`mall-gateway` 保持零写入**。
  3. **全量后端测试全绿**：
     - 合并基线 `3ab5dc7`（对应分支终提交 `c16b30e`）全量后端测试 **185/185 passed**（覆盖 SQLite 与 PostgreSQL 16.16，含 SQLite 并发初始准入冲突修复及 `mn01` 实联单测）。
- **如实标注的签核边界（重要 · 暂未签署全范围 G3 通过）**：
  - 本次留证标志着 `mn01` 七项基础设施实联预检与首单真实双仓正向交付闭环达成阶段里程碑，但**明确暂未签署全范围门禁 G3 通过，亦未对 `V2-006`、`V2-010`、`V2-012` 作出最终技术签核**。
  - **待立即在 `mn01` 补齐的剩余门禁 G3 真环境演练清单**：
    1. **真实隔离样本**：在 RustFS 1.1.0 物理双桶上实测敏感样本自动入隔离桶、普通入口禁显、独立安全员 `no-store` 复查替换与物理清理；
    2. **完整审计/日志与 SSE**：核验全链路 `control_audit`、凭据零泄露脱敏日志及跨进程 SSE 撤权实时遮蔽；
    3. **故障重试与对账**：在真实靶标仓注入推送/建 MR 响应丢失与中断，实测 `WRITE_UNKNOWN` 琥珀锁止、只读对账与部分交付补缺/终止；
    4. **真实 GitLab 原 MR 四分支（含他人提交阻塞）**：在真实 GitLab CE 19.7.0 靶标仓逐一演练开放更新、已合并另建、关闭另建不重开及**开放含他人提交深红阻塞且零强推覆盖**；
    5. **观察令牌收窄至项目级只读**：将只读观察/合并状态刷新所用令牌权限进一步收窄至项目级最小只读权限并复验；
    6. **`24h` 停服原版重启**：在真实 Docker 守护进程下完成验收服务 `24h` 停服保留证据、按 `snapshot_manifest_ref` 原版本重启与不可还原 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 阻塞演练。
- **结论与下一步**：2026-12-28 主人已授权将 `c16b30e` 合入本地 `main`（`3ab5dc7`）作为新基线，并继续在 `mn01` 推进 G3 阶段演练（最新收口见下文记录）。

<a id="2026-12-28-g3-closure"></a>

### 2026-12-28 · 门禁 G3 阶段性收口留证记录（合入 `795dd29` · 暂不放行，暂停待补 4 项人工现场证据）

- **评审对象与合入基线**：2026-12-28 · `V2-002`、`V2-006`、`V2-008`、`V2-010`、`V2-011`、`V2-012` 及 `V2-038` 门禁 G3 阶段收口；分支 `young8i/mn01-g3-drills`（终提交 `02b8f2dcf39030df1ed17a49462f24c9ece61798`）经主人授权通过 `--no-ff` 无冲突合入本地 `main`（合并基线 `795dd29`），后端全量 **212/212** 回归（SQLite + PG 16.16）通过，OpenAPI 契约 0 diff，前端未受影响（`typecheck` + 109/109 Vitest 通过）。
- **门禁结论**：**门禁 G3 暂不放行**（2 项 `mn01` 真环境实测通过 + 4 项人工现场操作缺证挂起）。
- **已实测通过的 2 项 `mn01` 真环境证据**：
  1. **`mn01` 独立 PG 16.16 双进程跨进程 SSE 撤权（任务 `44c01e5cfa91435f8825ea5e3a1f9abb` · 覆盖 `V2-002`）**：撤权至关流实测 **`45.663 ms`**，续传失效帧无业务正文，任务详情、材料与重新订阅均返回 **`403`**，对照请求返回 **`200`**；
  2. **`mn01` 真 Docker 非 Root 独立网络 24h 应用时钟原版重启与不可还原阻塞（任务 `45b54187f90f4b319e23ce0d8585d550` · 覆盖 `V2-010`）**：旧预览到期返回 **`404`**，两类不可还原阻塞均返回 **`422`**，原版数据重启返回 **`200`** 且数据逐字节一致，临时容器与网络全部回收（**适用边界**：采用应用时钟推进至 24h，未等待自然 24h；**`V2-010` 在上述范围通过**）。
- **挂起待补的 4 项人工现场缺证（明确标注：`V2-006`、`V2-011`、`V2-012` 仍缺真环境实证）**：
  1. **观察令牌权限收窄**：由组级收窄至 `order-api` / `shop-web` 两项目只读并完成新配置验证与撤旧 `401`（当前保持原配置预检 `7/7 READY`、不撤旧令牌）；
  2. **独立安全员现场复查隔离样本与只读审计扫描**：现场复查 RustFS 新合成隔离样本及授权范围 `control_audit` 只读扫描（离线双库各 `200`/`no-store`/审计留痕及 `mn01` `19448` 关闭态五项 `403` 已验；现场待独立设备登记、新库项目与角色登记、新合成样本及全量扫描）；
  3. **真实 GitLab `WRITE_UNKNOWN` 锁止与只读对账**：离线丢回执 `422` / 重复执行锁止 `409` / 5 次 GET 恢复已验；现场待维护人在两仓先建精确保护再建 `g3-190-2471-receipt` 分支；
  4. **真实 GitLab 原 MR 四分支及 24h 到期/目标分支漂移拦截**：离线验证通过；现场待真人批准与真实写入证据。
- **`V2-038` 四条止损红线核验口径（重要 · 均记「未验证」，不能记零）**：
  - 越权写入：**未验证**；
  - 重复外写：**未验证**；
  - 失效批准生效：**未验证**；
  - 关键证据泄露：**未验证**。
- **现场零影响核验**：
  - `mn01` 原 11 个容器状态摘要、首单 `3b6fe38d4721446c9ca52461bca26929`、两仓 `main` 与两个 `!1` 完全一致；
  - `18:38` 实测容器内存约 **`3.29 GiB`**、磁盘余 **`49 GiB`**、无 OOM；
  - 复查与建单入口维持锁定、新库停用。
- **主人下一步决策（2026-12-28）**：本轮阶段收口后**暂停推进**，等待主人抽空按后端分角色现场清单（Orca 事项 190 附件）完成 `mn01` 手工操作补齐上述 4 项缺证，待 G3 放行后再进入 D5 业务试点观察（1 项目、2–3 名研发、2 周、`≥ 5` 单，覆盖双仓、验收退回再交付与原版重启）。

### 2026-12-29 · 全栈 7/7 接线、独立执行节点解耦与 Ego Lite 驱动前置决策（F1–F4）主人签核记录

- **决策主体与日期**：2026-12-29 · 需求提出人（主人）正式签核新主线全部 4 项前置决策（详见[全栈接线、独立执行节点与 Ego Lite 实施计划 §6](../plans/v2-fullstack-node-egolite-plan.md#6-开工前待主人拍板的-4-项核心决策f1f4)与 [API 契约](../architecture/api-contract-v2-fullstack-egolite.md)），规划文档分支 `young8i/v2-fullstack-egolite-plan`（`c8a4fb8`）已通过 `--no-ff` 无冲突合入本地 `main`（合并基线 `7c5b37f`），授权立即开工首波开发（Wave N-1）：
  - **F1（2026-12-29 已签核）**：`28443` 接齐七项基础设施后默认保持模拟交付（`SIMULATION` / DryRun），支持按项目或任务显式切换为真实受控合并请求交付（`REAL`）。
  - **F2（2026-12-29 已签核）**：首波先在 `mn01` 同机跑通独立执行节点、Temporal 调度与 Docker 沙箱，同时定型跨机注册、心跳、并发槽位、优雅下线（`DRAINING`）与预览代理协议。
  - **F3（2026-12-29 已签核）**：保持 Playwright（`playwright_chromium`）为默认无头自测驱动，按项目或任务显式选用 `ego_lite`，不可用时明确返回 `503 EGO_LITE_UNAVAILABLE` 阻断且零静默回退、不扣修复轮次。
  - **F4（2026-12-29 已签核）**：`ego_lite` 强制独立测试 Profile 与 TaskSpace（严禁读取主人日常登录 Cookie），需登录时通过 `409 EGO_LITE_USER_TAKEOVER` 暂停交由本人人工接管且不扣修复轮次；授权立即开工首波开发。
- **对既有技术议题与门禁边界的影响**：上述签核锁定了 `V2-005`（执行节点解耦与粘性不漂移）、`V2-009`（浏览器/节点异常不扣 3 轮自动修复次数）、`V2-010`（预览代理与 Docker 隔离）及 `V2-011`（双桶脱敏与隔离原件复查）在新主线中的工程边界；门禁 `G-FSN` 验收独立于既有门禁 G3，门禁 G3 剩余 4 项人工现场核验仍保持暂不放行，待主人另行补证。

### 2026-12-30 · Wave N-1 ~ N-4 全栈接线、独立执行节点与 Ego Lite 驱动合入 `main` 及推送远端留证记录

- **合入对象与基线**：2026-12-30 · 经主人授权，Wave N-1 ~ N-4（Track A `28443` 7/7 全栈接线、Track B 独立执行节点与 Temporal 解耦、Track C Ego Lite 浏览器自测驱动与前端全量对齐）全部工程代码已无冲突合入本地 `main`（保留 `b579aee -> 70ba2ad (61a860b) -> b7dc19a (15d3ee9)` 拓扑，代码合入基线 `b7dc19a`）并同步推送远端 `github`。
- **精确验证数据（本地/离线与 PG 16.16 集成验证）**：
  - 后端 pytest **449/449**（含 **16 个临时 PG 16.16 集群**与 Alembic `0006_execution_node_browser` 升降级复验，**0 跳过**）；
  - OpenAPI 导出比对 **0 diff**（**61 路径 / 169 Schema / 7 类 SSE / 49 语义错误码**，100% 向后兼容）；
  - 前端 Vitest **133/133**、契约 E2E **21/21**、合并真后端 Live E2E **6/6**（**0 `console.error` / 0 `pageerror`**）、生产构建 **0 条 >500 kB 告警（最大 142.79 kB）**。
- **诚实未实测边界与门禁状态**：
  - 上述结果均为**本地/离线与 PG 16.16 集成验证**，尚不包含真机/宿主机现场实测；
  - **`mn01` `28443` 现场受控升级至 7/7 全栈、真实 Temporal 1.27.2 服务、真实 Docker 容器、物理 RustFS 双桶 `review.sock` 与真机 `ego-browser` 隔离 Profile 自测**即刻进入下一项受控上线，完成现场实测后再行签核门禁 `G-FSN`；
  - **既有门禁 G3 仍诚实保留暂不放行**（`V2-006`、`V2-011`、`V2-012` 缺真环境实证与 `V2-038` 四条红线记「未验证」均维持不变）。

### 2026-12-30 · 通用单仓/多仓真实业务项目执行与交付前置决策（R1–R4）主人正式签核记录

- **决策主体与日期**：2026-12-30 · 需求提出人（主人）正式签核通用单仓/多仓真实业务项目主线全部 4 项前置决策（详见[通用单仓/多仓真实业务项目实施计划 §6](../plans/v2-generic-business-repo-plan.md#6-开工前待主人拍板的-4-项核心决策r1r4)与 [API 契约](../architecture/api-contract-v2-generic-business-repo.md)），规划文档分支 `young8i/v2-generic-repo-project-plan`（`1070d33`）已通过 `--no-ff` 无冲突合入本地 `main`（合并基线 `9a3251f`），授权立即并行开工 Wave R-1 后端与 Wave R-3 前端首波开发：
  - **R1（2026-12-30 已签核）**：以控制面项目白名单配置为构建/测试/预览命令唯一来源（SSOT），严格限定允许命令、超时与资源上限，拒绝执行仓库内未经审核的任意脚本；
  - **R2（2026-12-30 已签核）**：支持双模式按项目切换——托管预览服务（`MANAGED_PREVIEW`）与纯无头构建自测模式（`HEADLESS_CHECKS_ONLY`）；
  - **R3（2026-12-30 已签核）**：各执行节点本地维护只读裸镜像仓库（Bare Mirror），每次任务派生独立隔离工作树（Linked Worktree）并统一跨 macOS/Linux/Windows 路径协议；
  - **R4（2026-12-30 已签核）**：首批单仓 `crb/hospital_case_management` 采用三步走（只读核验通过 → 默认模拟交付跑通单仓全流程 → 确认稳定后再显式切真实合并请求），授权立即合入规划文档并并行开工 Wave R-1 后端与 Wave R-3 前端首波开发。
- **对既有技术议题与门禁边界的影响**：上述签核锁定了 `V2-004`（通用 `1..N` 逐仓写授权交集，单仓绝不伪造第二仓）、`V2-005`（跨 macOS/Linux/Windows 执行节点本地 Bare Mirror + Linked Worktree 隔离及 `attempt_fence_token` 停写栅栏）、`V2-006`（默认强 HTTPS + 精确私有 `host:port` 受控内网 HTTP 禁跳转/禁代理 + 默认 `SIMULATION` / 显式 `REAL` 零自动合并）、`V2-009`（环境/超时/越权命令失败归类 `ENV_INTERRUPTED` 且不扣 3 轮自动修复次数）、`V2-010`（`MANAGED_PREVIEW` 与 `HEADLESS_CHECKS_ONLY` 双模式诚实态）及 `V2-011`（脱敏命令日志与截图 `92+` 零子串防线及双桶隔离）在新主线中的工程边界；门禁 `G-GBR` 独立于既有门禁 G3 与 `G-FSN`，既有门禁 G3 剩余 4 项人工现场核验仍保持暂不放行，待主人另行补证。

### 2026-12-31 · 通用单仓/多仓真实业务项目（Wave R-1 ~ R-3）门禁 `G-GBR` 全绿合入留证记录

- **合入对象与精确拓扑**：2026-12-31 · 经主人于事项 221 正式签核授权，已将门禁 `G-GBR` 全绿的隔离集成分支 `young8i/wave-r2-ggbr-integration`（`3e24d6d460548aad88109c300a419cb2cdfcf1e7`）快进合入本地 `main`，保留完整合并拓扑：**Wave R-1 后端**（`2f7ee2e` / 合并 `aea3168`）→ **Wave R-3 前端**（`a10c6dd` / 合并 `797cfcf`）→ **Wave R-2 后端交付与防泄密**（`0fd76c1` / 合并 `01c9f88`）→ **Wave R-3 前端微调**（`b4ffad6` / 合并 `3e24d6d`）。
- **门禁 `G-GBR` 全绿验收事实（本地/离线与 PG 16.16 集成验证）**：
  - **后端**：含临时 PG 16.16 集群、Alembic 迁移 `0007_generic_business_repos` 与 `0008_delivery_target_branch` 及 `106/106` 防泄密检查共 **`837/837`** 通过（0 跳过）；
  - **契约**：OpenAPI 导出比对逐字节 **`0 diff`**（**63 路径 / 183 Schema / 56 语义错误码 / 7 类 SSE**，100% 向后兼容）；
  - **前端与浏览器 E2E**：生产构建 **0 条 >500 kB chunk 告警**、Vitest **23 文件 / 156 用例**、契约 E2E **23/23**、合并真后端 Live E2E **6/6** 且 **0 `console.error`**。
- **诚实未实测边界与下一步（2026-12-31 主人拍板）**：
  - 上述验收均属本地/离线与 PG 16.16 集成范围；**`mn01` `28443` 现阶段尚未切换**（仍稳定运行 `0aa0c0e` / 数据库 `0005` / `SIMULATION`，未录入真实业务凭据、外部实际写入 `0`）；
  - 按主人 2026-12-31 拍板，下一步为筹备 `mn01` 升级与首个业务仓 `crb/hospital_case_management` 只读及模拟试点清单，待本机 `0600` 凭据录入与专用前台浏览器会话就绪后再执行受控切换；
  - 既有门禁 G3 剩余 4 项人工现场核验（`V2-006`/`V2-011`/`V2-012` 缺真环境实证与 `V2-038` 四条红线记「未验证」）及门禁 `G-FSN` 真环境终审均继续诚实保留暂不放行。

### 2026-12-31 · `mn01` 存量升级、单仓只读 Step-1 与隔离模拟运行 Step-2（Wave M-1 ~ M-2）门禁 `G-MN01` R2 `GO` 合入留证记录

- **合入对象与精确拓扑**：2026-12-31 · 经主人于事项 214 正式签核授权，已将门禁 `G-MN01` R2 `GO` 的隔离集成分支 `young8i/gate-g-mn01-integration`（`84eb315ee0939748c6ed4981deeb25b78c4f4f9f`）快进合入本地 `main`，保留完整合并拓扑：`de8d909` → **Wave M-1**（`8c2dd6f`）→ **Wave M-2**（`ababc4c`）→ **G-MN01 R2 返修**（`e71b373`、`280bfac`）→ **`84eb315`**。
- **门禁 `G-MN01` R2 `GO` 全绿验收事实（标准 `umask 0022` · 本地/离线与原生 PG 16.16 集成验证）**：
  - **后端与防泄密**：原生 **PG 16.16** 全量 **`1,187/1,187`** 通过（含 **`274/274`** 零子串防泄密检查，0 跳过）；
  - **契约**：OpenAPI 导出比对逐字节 **`0 diff`**（**63 路径 / 183 Schema / 56 语义错误码 / 7 类 SSE**，100% 向后兼容）；
  - **前端与浏览器 E2E**：生产构建 **0 条 >500 kB chunk 告警**、Vitest **23 文件 / 156 用例**、契约 E2E **23/23**、合并真后端 Live E2E **6/6** 且 **0 `console.error`**。
- **诚实未实测边界与下一步**：
  - 上述验收均属本地/离线与原生 PG 16.16 集成范围；**`mn01` `28443` 现阶段仍维持 `0aa0c0e / DB 0005 / SIMULATION` 未切换**（未录入真实业务凭据、外部实际写入 `0`）；
  - [m1_release.py](../../deploy/mn01/access/m1_release.py) 发布目标锚点暂保持 `de8d909`，待正式升级窗口获准时对齐最新 `main` 打包并独立核准前端清单；
  - Ego 真机绑定独立留在事项 215 并行推进；既有门禁 G3 剩余 4 项人工现场核验（`V2-006`/`V2-011`/`V2-012` 缺真环境实证与 `V2-038` 四条红线记「未验证」）及门禁 `G-FSN` 真环境终审均继续诚实保留暂不放行。

### 2026-12-31 · 平台管理台「业务项目与仓库可视化接入」前置决策（O1–O4）主人正式签核与 M-2 哨兵修复合入记录

- **决策主体与合入基线**：2026-12-31 · 需求提出人（主人）于事项 237 正式签核平台管理台可视化接入全部 4 项前置决策（详见[实施计划 §6](../plans/v2-web-project-onboarding-plan.md#o1-o4)与 [API 契约](../architecture/api-contract-v2-web-project-onboarding.md)），并授权按序无冲突 `--no-ff` 合入 M-2 设备核对码偶发哨兵修复（`881a1bb` → 合并 `6635e42`）与 5 份规划文档（`0972823` → 合并 `444a9e7`）至本地 `main`，随后并行启动 Wave W-1（后端）与 Wave W-2（前端）开发：
  - **O1（2026-12-31 已签核：方案 A）**：仅限 `PLATFORM_ADMIN` 专项角色执行业务项目接入、编辑、轮换、核验与撤出，其他治理角色仅只读查看本人有角色的项目，与 `DEVELOPER` 角色严格隔离；
  - **O2（2026-12-31 已签核：方案 B）**：**允许 `PLATFORM_ADMIN` 在网页中自由填写任意合法 RFC1918 私网 IPv4 地址和显式端口**（`10.x.x.x:<port>`、`172.16-31.x.x:<port>`、`192.168.x.x:<port>`），不再强制要求服务端预先配置 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST` 白名单才能保存；严格保留全部安全硬边界——硬拒公网 IP、链路本地（`169.254.0.0/16`）、回环地址（生产态禁止 `127.0.0.0/8` / `::1`）、组播/未指定地址与域名，强制四把硬锁（`origin == pin`、`follow_redirects=False`、`trust_env=False`、禁代理环境变量）+ 网页端强制勾选明文风险二次确认（`confirm_intranet_http_risk === true`）+ `10 次/分` 限流 + `1 MiB` 流式体积上限 + 不可变审计；若运维额外设置了 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`，则作为**可选附加收紧围栏**生效（`GET /v2/admin/projects` 的 `allowed_intranet_http_origins` 空数组表示放行全部合法 RFC1918 私网 IPv4:port，非空时仅放行白名单内精确原点；违规或命中附加围栏约束均返回 `422 INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED`）；`HTTPS_STRICT` 同步硬拒回环、链路本地（`169.254.0.0/16`、`fe80::/10`）、组播与 DNS Rebinding，放行合法 RFC1918 私网 HTTPS（严格 TLS 校验证书）；
  - **O3（2026-12-31 已签核：方案 A）**：本机受控 `0700`/`0600` 私有目录托管（`private/infra/projects/<project_id>/` + `private/infra/projects.generation` + 启动期崩溃对账，与现有离线运维工具互通，PostgreSQL 零明文令牌、零令牌指纹）+ 预留 `VaultBackend` AES-256-GCM 信封加密升级扩展位；
  - **O4（2026-12-31 已签核：方案 A）**：双轨制（支持网页一键只读拉取受保护分支列表并内存流式计算受审文件 SHA-256 辅助填表 + 保留手工粘贴兜底）。
- **对既有技术议题与门禁边界的影响**：上述签核锁定了 Web 管理台接入链路中的 `V2-006`（受控私网 HTTP/HTTPS SSRF 防线、零自动合并与默认 `SIMULATION`）、`V2-011`（PostgreSQL 零明文凭据、只写不回显与 `297+` 零子串防泄密扩展）及 `V2-102`（`PLATFORM_ADMIN` 单角色隔离）工程边界；本次合入不含 Web 项目接入业务代码变更，**`mn01` `28443` 维持 `0aa0c0e / DB 0005 / SIMULATION` 未切换**，既有门禁 G3 剩余 4 项人工现场核验与门禁 `G-FSN` 真环境终审仍诚实保留暂不放行。

### 建议评审安排

下表沿用已有分工建议。其余议题按验证阶段准备材料。

| 议题 | 建议牵头与时点 |
| --- | --- |
| [V2-002](#v2-002) | 产品与运维负责人，V2-0 |
| [V2-003](#v2-003) | 编排负责人，新模板发布前，V2-4 前复评 |
| [V2-004](#v2-004) | 项目与安全负责人，V2-2 前 |
| [V2-005](#v2-005) | 基础设施负责人，V2-2 前核对节点要求，V2-4 前评估切换 |
| [V2-006](#v2-006) | 交付与安全负责人，V2-3 前 |
| [V2-007](#v2-007) | 产品与编排负责人，V2-0 核对体验，V2-2 前评审契约 |
| [V2-008](#v2-008) | 产品、安全与架构负责人，V2-2 前 |
| [V2-013](#v2-013) | 架构与编排负责人，V2-1 前核对历史映射，V2-2 前验证并发控制 |

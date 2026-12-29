# Orchestrail V2 全栈基础设施接线、独立执行节点解耦与 Ego Lite 浏览器自测核心交互流程规范（UX Flows）

**版本**　v2.0（`oil-ux` 流程定稿 · 待 F1–F4 拍板） · 更新于 2026-12-29  
**关联文档**　[文档目录](../README.md) · [核心流程](../product/core-workflow.md) · [自动化测试与验收需求](../product/orchestrail-v2-automated-testing.md) · [任务状态模型](../product/task-state-model.md) · [产品决策](../decisions/architecture-decisions.md) · [V2-3 核心交互流程](v2-3-ux-flows.md) · [真实 AI 体验与增量界面规范](v2-real-ai-ux-ui-spec.md) · [实施计划](../plans/v2-fullstack-node-egolite-plan.md) · [增量界面规范](v2-fullstack-node-egolite-ui-spec.md) · [API 与错误码契约](../architecture/api-contract-v2-fullstack-egolite.md)

> **方法与边界声明**：本文遵循 `oil-ux` 方法论——**先定义终点、只留必要决定、确认放在后果之前、从中断处安全接着办**。本文衔接 [V2-3 核心交互流程](v2-3-ux-flows.md) 与 [真实 AI 体验与增量界面规范](v2-real-ai-ux-ui-spec.md)，聚焦三大主线带来的增量交互路径：**① 28443 全栈 `7/7` 基础设施就绪与缺失自愈流**、**② 独立执行节点派发、Temporal 调度态与节点离线恢复流**、**③ Playwright vs Ego Lite 浏览器自测驱动切换与受阻接管流**、**④ 接齐 7/7 后的 DryRun（`SIMULATION`）与受控真实交付（`REAL`）防呆流**。本文严格遵守 [V2-102](../decisions/architecture-decisions.md#v2-102)（单人负责到验收）与 [V2-017](../decisions/architecture-decisions.md#v2-017)（仅保留本人三次核心决定），不纳入已后移至 V2-4 的 3 项边界能力（`V2-096`/`V2-056`/`V2-058`）。具体默认行为受[实施计划 F1–F4](../plans/v2-fullstack-node-egolite-plan.md#6-开工前待主人拍板的-4-项核心决策f1f4)拍板约束。

---

## 1. 终点定义与五条核心体验防呆原则

### 1.1 什么才算“办成”

在全栈 7/7 基础设施接线、独立执行节点解耦与 Ego Lite 浏览器驱动上线后：
- **对研发本人**：依然只做既有的三次明确决定（① 确认方案、用例与仓库范围 → ② 核对受测提交、自测脱敏证据与独立审查后一次确认整单交付 → ③ 真实交付模式下在三合一验收区亲自试用并确认通过）；当任务经由 Temporal 派发至独立执行节点、或显式选用 `ego_lite` 浏览器驱动时，过程透明可观测，遇到节点离线、Temporal 派发异常、Ego Lite 不可用或需本人接管登录时，在原地看懂原因、确认 **未扣减 3 轮自动修复次数**，并安全从中断处继续。
- **对运维/治理人员**：在管理中心一屏确认 `7+1` 基础设施探针全绿与独立执行节点在线槽位，可按需触发节点优雅下线（`DRAINING`）或核实失联安全结束，**绝不获得他人任务代办权**。

### 1.2 五条核心体验与防误操作原则

1. **架构解耦对研发无感，不新增第 4 次决定（[V2-017](../decisions/architecture-decisions.md#v2-017)）**：PG Outbox 对账、Temporal 派发、独立执行节点抢占槽位、容器启动与双桶脱敏全部自动流转；正常路径零打断。
2. **基础能力缺项前置可读、就地自愈，不把“缺配置”甩成红屏报错**：无论是 28443 某项基础设施降级，还是目标节点未启用 `ego_lite`，都在准入或测试入口提前给出结构化缺项说明与恢复动作，保留草稿与进度。
3. **节点粘性不静默漂移，离线先保现场再恢复（[V2-005](../decisions/open-decisions.md#v2-005)）**：独立执行节点离线时，绝不把带有未提交/已提交 Worktree 状态的活动 Run 静默切到另一节点重跑；明确展示 `EXECUTION_NODE_OFFLINE`，允许“等待原节点恢复后原地继续”或按 [V2-057](../decisions/architecture-decisions.md#v2-057) 经运维独立留据安全结束后重做。
4. **浏览器驱动诚实可见，Ego Lite 受阻绝不静默降级、接管绝不抢控**：默认 `playwright_chromium` 与显式切换的 `ego_lite` 视觉强区隔；显式选用 `ego_lite` 遇不可达只报 `EGO_LITE_UNAVAILABLE`、绝不偷偷切回 Playwright；遇用户接管（`EGO_LITE_USER_TAKEOVER`）立刻停手不自动重试，待本人完成后一键交回续测。
5. **28443 接齐 7/7 后 DryRun 与 REAL 依然五重防呆隔离**：接齐 GitLab/Docker/RustFS/Temporal 不意味着把所有任务悄悄变成真实写入；DryRun（`SIMULATION`）与受控真实交付（`REAL`）在提单、预检、决策卡、台账与终态全链路物理+视觉双隔离，绝不误推靶标仓或自动合并（[V2-019](../decisions/architecture-decisions.md#v2-019)）。

---

## 2. 四大核心交互流程与异常恢复路径

### 2.1 `7/7` 基础设施就绪与缺失自愈流（Track A · 管理中心与提单前准入）

- **起点与终点**：运维/平台管理员进入「管理中心 → 试点基础设施就绪度」，核查 28443 全栈 `7+1` 脱敏探针；**本步终点**是确认全部核心依赖 `READY`（含 GitLab 本人映射、Docker 非 Root 镜像、RustFS 双桶 + `review.sock`、Temporal 1.27.2、OIDC、AI 执行器 + 独立执行节点与浏览器驱动），或在缺项时精准定位并自愈恢复。
- **正常流**：
  1. 页面调用只读接口 `GET /v2/admin/infra-readiness`，首屏呈现总态徽章（`READY` / `DEGRADED` / `UNREACHABLE` / `NOT_CONFIGURED`）与 `7+1` 组件脱敏台账（既有 6 项 + `execution_node` + `browser_runner`），全部 `READY` 时总态切为翠绿 `✓ 全栈就绪`。
  2. 点击右上角 `[重新探测]` 实时刷新各组件状态与最近探测时间；普通研发无治理角色时不展示该页签，杜绝内部配置越权暴露。
- **缺失 / 降级自愈分支**：

| 探测异常组件 | 界面展示的脱敏事实与影响范围 | 自愈指引与系统防损保护 |
| --- | --- | --- |
| `gitlab` 为 `DEGRADED` / `NOT_CONFIGURED` | 标明“真实交付不可用（DryRun 不受影响）”，列明脱敏原因（如“缺少本人 GitLab 成员映射或策略校验未通过”） | 自动锁止 `REAL` 模式交付预检与执行（返回 `422 REAL_DELIVERY_NOT_ENABLED`），绝不降级成模拟完成；运维补齐配置后点击 `[重新探测]` 恢复 |
| `docker` 为 `UNREACHABLE` / `NOT_CONFIGURED` | 标明“受控容器预览与 24h 原版重启不可用” | 禁止宣称 Docker 隔离就绪；24h 原版重启若依赖原 Docker 镜像则严格按 D4 阻塞（`422 SNAPSHOT_RESTORE_UNAVAILABLE`） |
| `minio`（RustFS 双桶 + `review.sock`）异常 | 标明“双桶脱敏存储或受限复查通道未就绪” | 阻断隔离原件复查与依赖双桶的正式交付确认，严禁把隔离原件写入普通目录或回落给普通用户查看 |
| `temporal` 为 `UNREACHABLE` | 标明“独立执行节点调度通道中断” | 新命令保留在 PG Outbox `PENDING` 队列等待对账补发，不丢指令、不重复启动 Run |
| `execution_node` 无在线节点或全量 `DRAINING` | 标明“当前无可用执行节点槽位（在线 0 / 下线中 N）” | 阻止新建执行或提示排队等待，已绑定在途 Run 保持原位不漂移 |
| `browser_runner` 中 `ego_lite` 异常 | 标明“Ego Lite 驱动暂不可用（Playwright 默认路径仍就绪）” | 仅阻塞显式选用 `ego_lite` 的任务自测，不影响默认 `playwright_chromium` 任务 |

### 2.2 独立执行节点派发、Temporal 调度态与节点离线/下线恢复流（Track B）

- **起点与终点**：本人提交规划或确认方案后，控制面将命令写入 PG Outbox 并经 Temporal `TaskRunWorkflow` 派发至绑定执行节点；**本步终点**是独立节点在受控 Worktree / Docker 沙箱内完成阶段执行并回报控制面推进下一闸门。
- **正常流**：
  1. 任务详情顶部折叠条紧凑展示：`节点: mn01-node-01（✓ 在线 · 槽位 1/4）· 调度: Temporal（run-1024-3）· Outbox: 已确认`。
  2. 节点按步骤更新进度并推送无正文 `execution_node_updated` SSE 帧，前端刷新权威执行视图，期间若本人触发接手、暂停或取消，控制面原子递增 `attempt_fence_token`，节点在写入前复核栅栏立即停写。
- **三类节点与调度异常恢复路径**：

| 异常场景 | 系统防损保护 | 用户 / 运维原地看到的明确信息与下一步操作 | 是否扣减 3 轮修复次数 |
| --- | --- | --- | --- |
| **A. 节点心跳超时离线（`503 EXECUTION_NODE_OFFLINE`）** | 保持原 `node_id` 粘性绑定，**严禁静默迁移到其他节点**；保留 Worktree 进度与活动 Run 占位 | 琥珀/深红状态条：`! 绑定执行节点 mn01-node-01 离线（最后心跳 HH:MM:SS）· 未扣除修复次数`；提供两条合规路径：① 等待原节点恢复在线后由本人点击 `[节点已恢复，原地继续]`；② 若确认原节点不可恢复，发起取消进入 `STOP_UNKNOWN` 并由获授权运维提交独立停机证据（[V2-057](../decisions/architecture-decisions.md#v2-057)）释放名额后再重做 | **否（0 次）** |
| **B. 节点处于优雅下线（`409 EXECUTION_NODE_DRAINING`）** | 运维在管理中心点击 `[优雅下线]` 后，节点拒收新任务但允许已绑定在途 Run 正常收尾 | 管理中心节点行标为琥珀 `优雅下线中（剩余 N 个在途 Run）`；新任务自动路由至其他在线节点，若无其他节点则明确提示“所有可用节点正在维护下线，请稍候” | **否（0 次）** |
| **C. Temporal 派发失败（`503 TEMPORAL_DISPATCH_FAILED`）** | PG Outbox 保留命令与幂等 `command_key`，自动按退避策略对账补发，不产生重复 Run | 琥珀提示条：`! 调度通道（Temporal）暂不可达，命令已安全保留在控制面 Outbox 待对账补发 · 未扣除修复次数`；提供 `[刷新调度状态]` 与 `[手动触发重试]`（若持续失败可由本人取消） | **否（0 次）** |

### 2.3 Playwright vs Ego Lite 浏览器自测切换与受阻接管流（Track C）

- **起点与终点**：研发在提单/修订（或沿用项目默认配置）时明确本单使用的浏览器自测引擎（默认 `playwright_chromium`，或显式切换 `ego_lite`）；开发提交后进入 `TEST`，**本步终点**是所选驱动完成全部已确认用例并产出脱敏截图，全部通过后进入独立只读审查。
- **正常流**：
  1. **提单与方案期透明可见**：提单表单与方案确认卡清晰标出本单浏览器自测驱动（默认：`Playwright Chromium（无头自动）`；显式切换时：`Ego Lite v2.3.1（独立测试 Profile · 零触碰日常会话）`），若项目未启用 `ego_lite` 则置灰说明原因（`422 BROWSER_RUNNER_NOT_ALLOWED`）。
  2. **自测执行与脱敏入库**：执行节点按所选驱动访问隔离测试预览并运行用例；选用 `ego_lite` 时创建独立 TaskSpace，完成后自动执行 `task.finish({ keep: [] })` 关闭自动化标签页，脱敏截图存入 `evidence-clean`（命中敏感词则入 `evidence-quarantine` 并阻塞交付确认）。
- **三类 Ego Lite 专属异常与接管恢复流**：

| 异常场景 | 系统先做什么（防损与隔离保护） | 本人原地看到的信息与下一步操作 | 是否扣减 3 轮修复次数 |
| --- | --- | --- | --- |
| **A. Ego Lite 不可达 / CLI 被阻断（`503 EGO_LITE_UNAVAILABLE`）** | 立即暂停自测，归类 `ENV_INTERRUPTED`；**严禁静默切回 Playwright 或 Computer Use**；保留受测提交与测试服务 | 琥珀引导条：`! Ego Lite 浏览器驱动暂不可达（未降级为 Playwright）· 本次未扣除自动修复次数（X/3）`，附脱敏原因（CLI 未就绪 / 连接失败 / 沙箱阻断）与核查 Ego Lite / MCP 提示；就绪后点击 `[重新运行 Ego Lite 自测]`，或由本人显式确认改回方案/取消 | **否（0 次）** |
| **B. 用户接管 / 需本人登录受测系统（`409 EGO_LITE_USER_TAKEOVER`）** | 检测到 `user_control`（或遇受测页面需人工登录/二次校验触发 `handOff`）后**立即停手、不自动重试、不关闭当前 TaskSpace、不读取主人日常 Cookie** | 弹出受控引导抽屉：`○ Ego Lite 任务空间已交由您接管（已暂停自动化 · 未扣除修复次数）`，列明中断用例、独立测试 Profile 名称及安全提示“仅在当前隔离测试窗口完成操作，绝不影响个人日常标签页”；本人处理完后点击主按钮 **`[已完成操作，交回并从中断用例续测]`** | **否（0 次）** |
| **C. 专用测试 Profile 锁冲突（`409 EGO_LITE_PROFILE_LOCKED`）** | 检测到指定测试 Profile 正被另一自动化任务或残留进程占用时拒绝强抢，防串写会话 | 琥珀提示条：`! 指定 Ego Lite 测试 Profile 正被占用 · 未扣除修复次数（X/3）`；提供 `[稍后重试]`（等前序任务 `finish` 释放）或切换为一次性临时隔离 Profile 后重试 | **否（0 次）** |

### 2.4 28443 接齐 `7/7` 后的 DryRun（`SIMULATION`）与受控真实交付（`REAL`）防呆流

1. **提单期防误选**：新建任务时交付模式默认锁定或预选为 `模拟交付（DryRun · 零远端写入）`（依 [F1](../plans/v2-fullstack-node-egolite-plan.md#6-开工前待主人拍板的-4-项核心决策f1f4) 拍板）；当项目获准开启 `real_delivery_allowed` 且本人主动切换至 `真实受控交付（REAL）` 时，行内即时显示蓝色合规提示：“将推送分支至内部 GitLab 靶标仓并创建/更新 MR，平台绝不自动合并或发布（[V2-019](../decisions/architecture-decisions.md#v2-019)）”。
2. **预检与确认期强区隔**：
   - `SIMULATION`：靛紫虚线横幅 + `确认执行模拟交付（不写入远端）` 按钮 + `real_remote_writes = 0` 硬声明，完成后止步第 3 步“模拟完成 · 不计成功”，第 4 步“三合一验收”锁定不可进；
   - `REAL`：工程钴蓝实线提示条 + 逐仓受测提交 SHA / 目标分支 / 冻结目标 Head / 24h 批准有效期 + `确认真实交付 N 个仓库并生成 MR` 具名主按钮，核实全部必要 MR 后激活三合一验收与 Docker 非 Root 隔离预览（含 24h 原版重启与 D4 不可还原阻塞）。
3. **跨模式严禁偷换**：任务在 `REAL` 模式下若 GitLab 策略失效或项目关闭真实交付，仅显示深红阻塞（`422 REAL_DELIVERY_NOT_ENABLED`），**绝不提供“一键改走模拟交付结案”的捷径**。

---

## 3. 界面“说出口的结果”事实边界核对表

| 界面展示的结论文案 | 必须具备的后端事实证据 | 不满足时的合规展示 |
| --- | --- | --- |
| “28443 全栈基础设施 7/7 就绪” | `infra.preflight` / `GET /v2/admin/infra-readiness` 全部必选组件状态均为 `READY` | 任一组件非 `READY` 时总态必须标为 `DEGRADED` 或 `UNREACHABLE` 并点名未就绪项 |
| “已由独立执行节点 `mn01-node-01` 经 Temporal 调度执行” | `execution.temporal_dispatch.dispatch_mode == "TEMPORAL"` 且非空 `workflow_id` 与在线 `node_id` | 若走本地回退必须诚实标为 `本地轮询模式（LOCAL_TICK）`，禁止宣称 Temporal 调度 |
| “已由 Ego Lite（`v2.3.1` · 独立测试 Profile）完成自测” | `test_reports.rounds[].browser_run.runner_mode == "ego_lite"`、`finished_cleanly == true` 且非空 `runner_version` | 实际为 `playwright_chromium` 或 `deterministic_stub` 时必须如实标注，严禁冒充 `Ego Lite` |
| “本次异常未扣除 3 轮自动修复次数（已用 `X/3`）” | 异常响应或轮次满足 `counts_against_fix_limit == false` 且 `fix_rounds_used` 未递增 | 仅当进入 `FIX` 且首次实际写盘改码时提示“已计入第 `X/3` 轮自动修复” |
| “隔离预览运行于受控 Docker 非 Root 容器” | `infra-readiness.components.docker.status == "READY"` 且租约 `snapshot_manifest_ref` 绑定锁定镜像摘要 | 若退回回环进程必须标注 `本地回环预览（非 Docker 隔离）` |
| “脱敏截图已核验（双桶隔离）” | `ArtifactRow.storage_bucket == "evidence-clean"` 且 `sanitization_status == "CLEAN"` | 敏感隔离件必须标红计数且普通入口不展示正文与原件地址 |

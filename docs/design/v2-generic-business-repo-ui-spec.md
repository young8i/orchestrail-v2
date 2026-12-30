# Orchestrail V2 通用单仓/多仓真实业务项目增量界面规范（UI Spec）

**版本**　v1.0（`oil-ui` 增量设计规格 · 继承 R3-03 现代效能工作台 · 待 R1–R4 拍板 · 基于 `main` `8f80041`） · 更新于 2026-12-30  
**继承基线**　[DESIGN.md（v0.1）](DESIGN.md) · [V2-3 增量界面规范](v2-3-ui-spec.md) · [全栈/执行节点/Ego Lite 增量界面规范](v2-fullstack-node-egolite-ui-spec.md) · [交互流程规范](v2-generic-business-repo-ux-flows.md) · [实施计划](../plans/v2-generic-business-repo-plan.md) · [API 与错误码契约](../architecture/api-contract-v2-generic-business-repo.md)

> **继承与工程红线声明**：本文严格沿用 [DESIGN.md（v0.1）](DESIGN.md) 与 R3-03 现代效能工作台变量体系 `frontend/src/styles/tokens.css`（`--bg-canvas: #f5f6f8`、`--bg-white: #ffffff`、`--bg-subtle: #f2f4f7`、`--border-hairline: #e5e7eb`、`--text-primary: #1d2129`、`--text-secondary: #4e5969`、`--text-muted: #57606e`、`--accent: #1452db`、`--ok: #0b7a4b`、`--warn: #a15408`、`--danger: #b91c1c`、`--sim: #4338ca`、`≥ 12px` 字阶底线、`--font-mono` + `tabular-nums`、绝不单靠颜色传达状态、严禁使用彩色 Emoji 充当导航或状态图标）。前端工程落地严守 **单组件文件源码 ≤ 400 行** 与 **生产构建 0 条 >500 kB chunk 告警**（重型抽屉一律 `React.lazy` 按需懒加载）。**能力边界声明**：本文为增量设计规格定稿，**尚未经真实浏览器实机截图验收**，须在 Wave R-3 实现完成后于 `1440×900` 与 `390×844` 双视口执行真实截图与键盘 A11y 走查。

---

## 1. 动态 `1..N` 仓库卡与项目切换器（新建 `ProjectReposSummaryCard.tsx`）

### 1.1 多项目切换与动态范围标头

- **挂载位置**：`TaskBasicFieldsSection.tsx`（提单页项目选择下方）与 `ProjectSpaceView.tsx`（项目空间主区顶部）；同步将 `AppTopbar.tsx:69` 顶栏项目空间面包屑由硬编码 `/ 核心商城项目` 改为动态显示当前选定项目名。
- **项目选择器**：取消硬编码 `<option value="mall-core">`，由 `GET /v2/projects` 渲染当前用户有权访问的项目选项（等宽 `project_id` + 项目中文名 + 紧凑拓扑标签，如 `hospital-case-management · 单仓`、`mall-core · 2 仓`；其中首批单仓项目示例 `project_id` 为 `hospital-case-management`，仓库键 `repo_key` 为 `hospital_case_management`，路径 `crb/hospital_case_management`）。
- **单仓 vs 多仓自适应卡片语法**：

| 项目拓扑 | 视觉骨架 | 展示字段（全量脱敏，零凭据/零私密绝对路径） |
| --- | --- | --- |
| **单仓（`SINGLE_REPO`，`N = 1`）** | 单张紧凑聚焦卡（`--bg-white` + `1px solid --border-hairline` + 左 `3px --accent`），顶部徽章 `单仓项目 · 1 个仓库` | 仓库键名（`--font-mono` 粗体）、脱敏项目路径（如 `crb/hospital_case_management`）、默认目标分支芯片（如 `分支: main`）、执行节点与平台芯片（如 `mn01-node-01 · macOS` / `linux-node-02 · Linux`）、验证形态芯片（`受控预览` 或 `无预览·仅构建单测`）、传输安全芯片（`HTTPS` 或琥珀描边 `受控内网 HTTP · 10.67.76.72:8888`） |
| **多仓（`MULTI_REPO`，`N ≥ 2`）** | 桌面端自适应 2 列网格（`grid-template-columns: repeat(auto-fit, minmax(280px, 1fr))`，`N > 4` 自动切为紧凑表格），顶部徽章 `多仓项目 · N 个仓库` | 每仓卡片展示仓库键名、角色徽章（`可修改` 钴蓝 / `仅联调只读` 中性灰）、默认目标分支、绑定节点与就绪态（`✓ 就绪` / `! 受阻`） |

### 1.2 单仓精简强确认写授权卡（增强 `RepoWriteGrantsPanel.tsx`）

- 当 `confirmedRepos.length === 1` 时，隐藏冗余多行复选框表格，改为单张聚焦确认卡（`focus-panel bar-warn` 待授 / `bar-ok` 已授）：
  - 单行锁显：`目标仓库: <repo_key>` + `目标分支: <target_branch>` + 交付模式徽章（`SIMULATION` / `REAL`）+ 实时写权态（`✕ 缺少本版本写授权` / `✓ 已授写权`）；
  - 保留必填的「本版本写授权原因」输入框与具名主按钮 **`[确认授予 <repo_key> 本版本隔离写权]`**；
- 当 `confirmedRepos.length >= 2` 时，保持既有逐仓勾选表与批量/分批授权交互。

---

## 2. 项目配置只读摘要卡（集成于 `ProjectReposSummaryCard.tsx` / `ProjectSpaceView.tsx`）

位于仓库卡下方（默认展开精简一行，多于 3 条步骤时支持原地折叠展开），让研发在提单与排障前一眼看清本项目受控白名单命令与安全边界：

| 摘要行项 | 视觉控件与等宽语法 | 合规与脱敏约束 |
| --- | --- | --- |
| **命令配置来源** | 中性芯片 `控制面受控白名单（SSOT）` + 版本号 `policy-vX.Y` | 明确声明“绝不执行仓库内未受审脚本或 AI 动态拼接命令” |
| **白名单执行步骤** | 有序步骤芯片流：`[1. build · 300s]` → `[2. lint · 120s]` → `[3. unit_test · 300s]` → `[4. preview_start（可选）]` | 仅显示步骤名、命令可读摘要（如 `mvn test -B`、`npm run build`）与超时上限，**严禁展示任何环境变量值、Token、私钥路径或代理地址** |
| **传输与交付默认态** | 双芯片：`默认模式: SIMULATION（零远端写入）` + `真实交付: 未开启 / 已开启（绝不自动合并）`；若启用受控内网 HTTP，附加琥珀芯片 `! 受控内网 HTTP · 禁跳转/禁代理` | 与提单页、预检页五重视觉区隔保持一致 |
| **预览运行形态** | `MANAGED_PREVIEW`（钴蓝芯片：`受控预览 · 真实 URL`）或 `HEADLESS_CHECKS_ONLY`（中性芯片：`无可视化预览 · 构建与单测验收`） | 同步驱动验收区 ① 号槽位渲染形态 |

---

## 3. 构建与自测步骤日志抽屉（新建懒加载 `CommandLogDrawer.tsx`）

### 3.1 测试轮次卡内嵌命令步骤条（拆分 `CommandStepsStrip.tsx` 挂入 `TestRoundsSection.tsx`）

鉴于 `TestRoundsSection.tsx` 当前已达 **384 行**，为严守单组件 `≤ 400` 行红线，将构建/自测步骤表拆为独立子组件 **`CommandStepsStrip.tsx`（≤ 250 行）** 挂入每轮测试卡片（`test-round-{n}`）的浏览器 AC 表格上方；当 `round.command_steps?.length > 0` 时渲染紧凑步骤列表（每行高 `36px`，不挤占 AC 证据）：

| 列 | 内容与视觉语法（绝不单靠颜色） |
| --- | --- |
| **步骤与仓库** | 等宽步骤槽位 + 仓库键名（如 `build · hospital_case_management`、`unit_test · order-api`） |
| **执行结果与归因** | `✓ 通过`（`--ok`）；`! 环境失败 · 不扣次`（`--warn`，对应 `ENV_COMMAND_ERROR` / `COMMAND_TIMEOUT` / `COMMAND_NOT_ALLOWED`）；`✕ 代码失败 · 进修复`（`--danger`，对应 `BUILD_COMPILE_FAILURE` / `TEST_ASSERTION_FAILURE` / `LINT_FAILURE`） |
| **退出码与耗时** | 等宽 `tabular-nums`：`exit 0 · 14.2s` / `exit 124 (超时) · 300.0s` |
| **日志操作** | 日志已脱敏：`[查看脱敏日志]` 次按钮；命中敏感词隔离：深红徽章 `日志已隔离（普通入口禁看）`（禁用按钮） |

### 3.2 懒加载脱敏命令日志侧滑抽屉（`CommandLogDrawer.tsx`，严格 ≤ 400 行）

- **加载方式**：在 `TestRoundsSection.tsx` 通过 `React.lazy(() => import('./CommandLogDrawer'))` 按需加载，零主包增量。
- **抽屉尺寸**：桌面端右侧滑出 `min(680px, 52vw)`，移动端（`390×844`）全宽底抽屉。
- **固定结构（由上到下）**：
  1. **顶栏元数据**：步骤名、仓库键名、受测提交短 SHA、`exit_code`、耗时、`✓ 脱敏合格副本`（翠绿徽章）或 `! 失败未扣自动修复次数` 徽章、右上角 `[关闭 (Esc)]`；
  2. **失败归因条（失败时呈现）**：明确说明属于 `环境/命令失败（0 扣次）` 还是 `业务代码/单测失败（进入修复轮次）`，展示后端脱敏原因码（如 `COMMAND_TIMEOUT`）；
  3. **只读等宽日志视口**：浅中性底（`--bg-subtle` + `1px solid --border-hairline` + `--font-mono` `12px/1.6`），展示经后端截断（默认尾部/关键段 ≤ 64 KiB）并经 `92+` 零子串脱敏扫描的纯文本（绝不使用 `dangerouslySetInnerHTML`），顶部标明“已按零子串脱敏策略过滤敏感凭据；超长输出已截断保留关键尾部”；
  4. **底栏操作**：`[复制脱敏摘要]`、`[刷新状态]` 与 `[关闭]`。

---

## 4. Ego Lite 不可重试文案修正规格（精确代码修复清单）

针对后端登记的非阻塞前端文案差异，Wave R-3 必须按以下精确规格修改两处组件并补齐回归单测（先写失败测试复现，再修复转绿）：

| 文件与精确行号 | 现行缺陷行为 | 修正后规格（按 `retryable` 显式分流） |
| --- | --- | --- |
| **`frontend/src/components/BrowserRunnerStatusStrip.tsx:106`** | `isTakeover` 为真时固定渲染 `'展开接管引导并交回续测'`，未检查 `lastBrowserError.retryable === false` | 提取 `const isNonRetryable = lastBrowserError.retryable === false;`：<br>• `isNonRetryable === true` 时：按钮文案改示 **`'保留现场并联系维护者（查看详情）'`**，按钮样式改用中性次按钮 `btn btn-secondary btn-sm`；横幅标题同步标明 **`（不可自动交回 · 请保留现场）`**；<br>• `isTakeover && !isNonRetryable` 时：维持 `'展开接管引导并交回续测'` |
| **`frontend/src/components/EgoLiteTakeoverDrawer.tsx:103` 与 `L180–183`** | ① `:103` `canRetry` 仅判断 `availableActions`，未检查 `browserError.retryable !== false`；<br>② `:180–183` 在 `isTakeover` 为真时固定渲染“完成后点击下方主按钮交回任务空间并从中断用例续测” | ① `:103` 修正为 `const canRetry = browserError.retryable !== false && (availableActions.length === 0 || availableActions.includes('RETRY'));`；<br>② `:180–183` 按 `browserError.retryable === false` 分流：<br>&nbsp;&nbsp;— **`retryable === false`**：正文渲染 **`自动化已立即停手且不自动重试，绝未触碰您的个人日常标签页与日常 Cookie。当前状态不可自动交回续测，请保留现场并联系维护者处理（保留下方 TaskSpace 与错误码信息，切勿手动关闭隔离窗口）。`**，且底部隐藏/不渲染「已完成操作，交回并续测」按钮（仅保留 `[刷新状态]` 与 `[取消本轮执行]`）；<br>&nbsp;&nbsp;— **`retryable !== false`**：维持既有交回续测正文与主按钮 |

---

## 5. 验收区无预览态与单/多仓文案对齐

1. **真实 `target_branch` 透传（修复 `AcceptanceWorkspacePanel.tsx:86`）**：取消 `target_branch: 'main'` 硬编码，改取 `r.target_branch ?? 'main'`，确保非 `main` 默认分支的真实业务仓全链路如实显示。
2. **无预览模式诚实态（`preview_mode === 'HEADLESS_CHECKS_ONLY'`）**：
   - `AcceptanceWorkspacePanel.tsx` 三合一概览条 ① 号单元格改为中性卡：`① 验证运行形态 · 无可视化预览（仅构建与单测）`，主提示文案为 `本项目配置为无预览纯构建/单测验收，不拉起业务 Web 服务；请核对 ② 脱敏命令日志/审查报告 与 ③ 全部必要 MR`，隐藏「打开业务系统 ↗」按钮，不渲染 24h 预览倒计时伪状态；
   - `MANAGED_PREVIEW` 项目保持既有同源反代预览链接与 24h 独立时钟（及 D4 `SNAPSHOT_RESTORE_UNAVAILABLE` 硬阻塞面板）不变。
3. **单仓交付确认具名化（`RealDeliveryConfirmPanel.tsx:308–310`）**：
   - 鉴于 `RealDeliveryConfirmPanel.tsx` 当前已达 **399 行**，改造时须同步抽出纯格式化工具函数或合并冗余 JSX，确保修改后仍严格 **`≤ 400` 行**；
   - 单仓变更（`activeChangeCount === 1`）时，主按钮文案升级为 `确认真实交付 ${singleRepoKey} 并生成 MR`；多仓维持 `确认真实交付 ${activeChangeCount} 个仓库并生成 MR`；全程保留钴蓝实线与“绝不自动合并（`V2-019`）”硬声明。

---

## 6. 双视口（`1440×900` & `390×844`）、体量红线与 A11y 检查清单

| 检查维度 | 验收标准（Wave R-3 合并前逐项核验） |
| --- | --- |
| **工程体量红线** | 全部新增与修改组件单文件源码严格 **`≤ 400` 行**（新建 `ProjectReposSummaryCard.tsx`、`CommandStepsStrip.tsx`、`CommandLogDrawer.tsx` 及修改后的 `BrowserRunnerStatusStrip.tsx`、`EgoLiteTakeoverDrawer.tsx`、`RepoWriteGrantsPanel.tsx`、`RealDeliveryConfirmPanel.tsx`、`TestRoundsSection.tsx`、`BlockedBaselineBizPanels.tsx`、`AppTopbar.tsx` 等）；`CommandLogDrawer.tsx` 采用 `React.lazy` 懒加载，生产构建维持 **`0` 条 `>500 kB` chunk 告警** |
| **桌面端（`1440×900`）** | 提单页动态 `1..N` 仓库卡与项目配置摘要完整呈现不挤占右侧 `AdmissionPreviewCard`；项目空间仓库表与命令摘要零横向滚动；`CommandLogDrawer` 右侧滑出 `min(680px, 52vw)` 可清晰阅读长命令行与堆栈 |
| **窄屏端（`390×844`）** | 多仓网格自动折叠为单列卡片，表格局部滚动且整页零横向溢出；单仓写授权强确认卡与不可重试引导抽屉主操作按钮通栏高度 `≥ 44px`；验收区维持「证据先于决定」顺序 |
| **键盘可达与焦点管理** | 项目下拉、仓库卡展开、单仓授权提交、`[查看脱敏日志]`、`[保留现场并联系维护者（查看详情）]` 全部支持 `Tab` / `Shift+Tab` / `Enter` / `Space` 与 `2px solid var(--accent)` `:focus-visible` 焦点环；`CommandLogDrawer` 与 `EgoLiteTakeoverDrawer` 启用完整 Focus Trap、`Esc` 关闭并归还焦点至触发按钮 |
| **语义角色与去色可读性** | 不可重试告警、隔离日志阻断与 `GITLAB_HTTP_POLICY_VIOLATION` 使用 `role="alert"`；环境失败不扣次与命令完成跃迁使用 `aria-live="polite"`；灰度下仅凭前缀符号（`✓` / `!` / `✕` / `○` / `▸`）与固定文字可准确区分全部状态，满足 WCAG AA `≥ 4.5:1` 对比度 |
| **零敏感 DOM 审计** | 自动化单测与 E2E 断言仓库卡、命令配置摘要、命令日志抽屉与不可重试抽屉的 DOM 文本及 `data-*` 属性中均不含 GitLab Token、S3 密钥、Session Cookie、宿主机私密绝对路径或隔离原件正文 |

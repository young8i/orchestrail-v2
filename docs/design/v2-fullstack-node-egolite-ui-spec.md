# Orchestrail V2 全栈 Node 与 Ego Lite 增量界面规范（UI Spec）

**版本**　v1.0（`oil-ui` 增量设计规格 · 待 F1–F4 拍板） · 更新于 2026-12-29  
**继承基线**　[DESIGN.md（v0.1）](DESIGN.md) · [V2-2 增量界面规范](v2-2-ui-spec.md) · [V2-3 增量界面规范](v2-3-ui-spec.md) · [真实 AI 体验与增量界面规范](v2-real-ai-ux-ui-spec.md) · [全栈 Node 与 Ego Lite 交互流程](v2-fullstack-node-egolite-ux-flows.md) · [全栈 Node 与 Ego Lite 实施计划](../plans/v2-fullstack-node-egolite-plan.md) · [全栈 Node 与 Ego Lite API 契约](../architecture/api-contract-v2-fullstack-egolite.md)

> **继承与视觉验证边界声明**：本文严格继承 [DESIGN.md（v0.1）](DESIGN.md)（北极星：**精密工程台账与受控闸门**、Achromatic First 中性冷白基底、用块不用框、`≥12px` 字阶底线、`--font-mono` + `tabular-nums`、绝不单靠颜色传达状态、严禁使用彩色 Emoji 充当导航或状态图标）并与 `frontend/src/styles/tokens.css` 完全对齐，不引入第二套色板或装饰性大卡。本文为界面与组件规格定稿，**尚未经真实浏览器画面实机截图验收**；前端 Wave F-3 落地首个代表性页面后，必须在 `1440×900` 与 `390×844` 双视口执行真实截图走查与键盘 A11y 验收。

---

## 1. 全栈运行时画像与浏览器测试引擎视觉强区隔

为杜绝研发人员把离线确定性桩或静态数据模板误认为真机 Ego Lite 全栈测试，以下视觉锚点必须**符号 + 文案 + 色阶同步生效**：

| 维度 | 真实全栈 Node + Ego Lite（`fullstack_node` + `ego_lite`） | 无头 CI 契约模式（`playwright_ci`） | 静态演示 / 离线确定性桩（`data_only_static` / `deterministic_stub`） |
| --- | --- | --- | --- |
| **运行时画像标签** | 工程钴蓝轻描边徽章（`--accent-soft` / `--accent-border` / `--accent`）：`全栈 Node 运行时` | 中性灰徽章（`--bg-subtle` / `--text-secondary`）：`全栈 Node · CI 模式` | 中性灰徽章（`--bg-subtle` / `--text-muted`）：`静态数据模板（data_only_static）` |
| **测试引擎徽章** | 翠绿/钴蓝等宽芯片（`--font-mono`）：`✓ Ego Lite v2.3.1（真机浏览器）` | 中性等宽芯片：`Playwright CI（无头契约）` | 靛紫/中性等宽芯片：`离线确定性桩（无真机浏览器）` |
| **预览入口隔离标注** | `独立预览源 · 会话隔离 ↗`（展示脱敏独立源 host:port） | `CI 临时回环（仅自动化）` | `同源只读沙箱（脚本禁用） ↗` |
| **故障横幅语义** | `EGO_LITE_UNAVAILABLE` / `EGO_LITE_USER_TAKEOVER` 使用专属结构化恢复条，绝不伪装为通过 | 仅在 CI 报告页展示，不误标为 Ego Lite 失败 | 不触发真机浏览器中断态 |

---

## 2. 核心增量组件规范

> 全部新增与增量扩展组件严格复用既有 CSS 类语法（`.flat-section`、`.focus-panel`、`.callout-strip`、`.metrics-strip`、`.code-chip`、`.badge-*`、`.branch-card`、`.table-wrap`），单组件源码不超过 `400` 行。

### 2.1 用例卡片可执行步骤折叠区（扩展 `TestcaseCardItem.tsx`）

- **挂载位置**：位于现有 `TestcaseCardItem` 的「预期结果」区块下方，仅当用例存在 `executable_steps` 且长度 `> 0` 时渲染（无数据时完全隐藏，100% 兼容旧数据）。
- **视觉语法（用块不用框）**：
  - 默认折叠为单行文字展开触发器（高度 `32px`，`12px` `--text-secondary` + 右侧折叠箭头）：`Ego Lite 可执行步骤锚点（共 N 步 · M 处关键截图） [展开]`；
  - 展开后使用紧凑只读等宽清单（`--bg-subtle` 浅底条，无嵌套白卡），每行 4 列：
    1. 步骤序号（`#1`、`--font-mono` `tabular-nums`）；
    2. 动作芯片（`NAVIGATE` / `CLICK` / `FILL` / `SELECT` / `WAIT_FOR` / `ASSERT_TEXT` / `ASSERT_API` / `SCREENSHOT`，`12px` 等宽）；
    3. 目标与值摘要（自动单行截断，长值悬浮/换行展示，脱敏处理）；
    4. 关键截图标记（若 `capture_screenshot === true`，右侧标注极简文字 `○ 截屏存证`）。
- **开测前补步骤态（[V2-046](../decisions/architecture-decisions.md#v2-046)）**：保持现有 `LockIcon` + `目标与预期锁定` 徽章，步骤编辑器改写保存后若后端重新编译 `executable_steps`，以极简 `12px` 提示条标注 `步骤已更新，待局部重确认后生效`。

### 2.2 全栈构建启服与 Ego Lite 测试进度条（新建 `FullstackTestProgressPanel.tsx`）

- **挂载位置**：位于「变更与验证」页签 `TestRoundsSection` 顶部（指标条上方）；仅在 `runtime_profile === "fullstack_node"` 或存在 `fullstack_build` / `active_test_progress` 元数据时渲染；阶段结束后自动折叠为紧凑单行摘要条（高度 `36px~40px`），不抢占下方轮次台账首屏。
- **结构（4 段工业进度条 + 服务健康行）**：
  1. **顶行 4 段紧凑阶段条**（`1px solid var(--border-hairline)` 底分割，左侧 `3px` 语义色条）：
     - `1. 工作区构建` → `2. 前后端启服探活` → `3. Ego Lite 逐条执行` → `4. 脱敏证据入库`；
     - 状态符号统一用 `✓`（`--ok`）、`◌`（`--accent` 进行中，遵守 `prefers-reduced-motion`）、`!`（`--warn` 中断/暂停）、`✕`（`--danger` 失败）、`○`（`--text-muted` 待执行）。
  2. **服务健康明细紧凑行**（仅在全栈模式下展示，每个服务一行 `13px`）：
     - 格式：`[repo_key / service_key]`（等宽） · `构建: ✓ 4.2s` · `启服探活: ✓ /health 200`；失败服务以 `--danger` 文字附单行脱敏错误摘要（`≤ 120` 字，绝不倾倒原始堆栈）。
  3. **当前浏览器执行摘要行**（测试进行中展示）：
     - 格式：`引擎: Ego Lite v2.3.1` · `空间: <task_space_name>`（截断等宽） · `进度: 正在执行 A2（第 3/5 步）`。

### 2.3 测试轮次增强与步骤级脱敏截图抽屉（扩展 `TestRoundsSection.tsx` + 新建 `EvidenceScreenshotDrawer.tsx`）

1. **`TestRoundsSection.tsx` 增量字段（向后兼容）**：
   - 每轮标题条在既有 `第 N 轮`、`run_id`、`outcome_category` 与计次徽章旁，新增 1 枚执行引擎芯片（如 `Ego Lite v2.3.1` / `Playwright CI` / `离线桩`）与 `构建耗时` 轻标签；
   - AC 表格每行末尾若存在 `step_results[]`，增加可展开子行 `[展开 N 步明细]`，紧凑列出每步的 `action`、状态（`✓ 通过` / `✕ 失败` / `! 中断`）、预期 vs 实际值与单步耗时；
   - **脱敏截图交互**：把原先纯文字 `✓ N 份已脱敏核验` 升级为可点击文字按钮 `[查看 N 份脱敏截图]`（保留 `✓` 前缀），点击后打开 `EvidenceScreenshotDrawer`；若 `quarantined_count > 0`，保持深红徽章 `N 份原件已隔离（普通入口不展示正文）` 且**禁用查看原件按钮**。
2. **`EvidenceScreenshotDrawer.tsx`（安全脱敏截图抽屉/弹窗）**：
   - 仅通过鉴权接口 `GET /v2/evidence/{artifact_id}` 加载脱敏 `image/png`（后端强制 `Cache-Control: no-store`、`nosniff`），**绝不加载任何 `evidence-quarantine` URL**；
   - 顶部固定元数据条（等宽 `12px`）：`轮次 R{round_no}` · `AC: {ac_id}` · `步骤: {step_id}` · `受测提交: {tested_commits_hash}` · 翠绿文字 `✓ 已脱敏核验`；
   - 多张截图支持键盘 `←` / `→` 切换与 `Esc` 关闭，图片外框使用 `1px solid var(--border-hairline)`，无花哨阴影。

### 2.4 全栈与 Ego Lite 专属中断恢复横幅（新建 `EgoLiteRecoveryBanner.tsx`）

复用 `GuardBanner` / `.branch-card` 视觉规范，所有横幅固定呈现三要素：**① 语义图标 + 标题 + 等宽错误码**；**② 计次状态徽章**；**③ 精确原地恢复按钮**。

| 错误码 | 表面与边框 Token | 固定标题与计次徽章 | 允许按钮（由后端 `available_actions` 驱动） |
| --- | --- | --- | --- |
| `NODE_BUILD_FAILED` | `--danger-soft` / `--danger-border` / 左 `3px --danger` | `✕ 全栈项目构建或单测未通过（已归类功能失败）` + 额度提示（进入自动修复首次改码才扣次 / 3/3 耗尽） | 有额度时提示自动进 `FIX`；额度耗尽亮起 `[本人接手修复]`（有写权时）与 `[以失败结案]` |
| `SERVICE_BOOT_FAILED` | `--warn-soft` / `--warn-border` / 左 `3px --warn` | `! 全栈测试服务启动或健康探活失败` + `✓ 未扣修复次数（X/3）` | `[原地重试测试]`、`[刷新状态]`、`[取消]` |
| `EGO_LITE_UNAVAILABLE` | `--warn-soft` / `--warn-border` / 左 `3px --warn` | `! Ego Lite 执行器不可达或被阻断（未静默降级为其他浏览器）` + `✓ 未扣修复次数（X/3）` | `[重新运行 Ego Lite 测试]`、`[查看排查说明]`、`[取消]` |
| `EGO_LITE_USER_TAKEOVER` | `--accent-soft` / `--accent-border` / 左 `3px --accent` | `○ 检测到您已接管 Ego Lite 浏览器任务空间（已停手等待）` + `✓ 未扣修复次数（X/3）` | 主按钮 `[已处理完成，交回并续测]`；次按钮 `[取消本轮执行]` |
| `PATCH_PATH_FORBIDDEN` | `--warn-soft` / `--warn-border` / 左 `3px --warn` | `! 多文件补丁未通过路径白名单校验（工作区零写入）` + `✓ 未扣修复次数（X/3）` | `[重新生成补丁]`、`[本人接手]` |

### 2.5 三合一验收工作区与独立预览源增强（扩展 `AcceptanceWorkspacePanel.tsx` & `AcceptanceLeaseCard.tsx`）

1. **独立预览源安全打开流程**：
   - 在 `AcceptanceWorkspacePanel` 三合一概览条 ① 号格与 `AcceptanceLeaseCard` 的 `READY` 态中：
     - 当 `preview_origin_info.isolation_mode === "DEDICATED_PREVIEW_ORIGIN"` 时，主链接按钮改为受控动作按钮 `[打开独立隔离预览系统 ↗]`，点击先调用 `POST /v2/preview-leases/{lease_id}/exchange-token` 获取一次性交换码后再打开新标签页，按钮下方附 `12px` 等宽安全标注：`独立预览源（{preview_origin}）· 与控制面会话物理隔离`；
     - 保持 `SAME_ORIGIN_SANDBOX_CSP` 兼容旧模式静态预览链接不变。
2. **`AcceptanceLeaseCard.tsx` 原版快照元数据扩展**：
   - 在既有 `tested_commits_hash` 与 `snapshot_manifest_ref` 键值行下，若后端返回全栈字段，紧凑追加两行等宽元数据：
     - `构建产物摘要`（`build_digest`，截断前 12 位 + 完整 tooltip）；
     - `种子数据快照`（`seed_data_digest`，截断前 12 位）与各服务就绪状态（`order-api ✓ · shop-web ✓`）。
   - **五态互斥与 D4 硬红线不变**：`PROVISIONING` / `READY` / `STOPPED_EXPIRED` / `RESTARTING` / `RESTORE_BLOCKED` 严格互斥；遇 `422 SNAPSHOT_RESTORE_UNAVAILABLE` 严禁渲染任何“降级启动最新分支”按钮。

### 2.6 管理中心「基础设施就绪度」扩展至 8 项脱敏行（扩展 `infraReadiness.ts` & `AdminInfraReadinessPanel.tsx`）

在 `CANONICAL_INFRA_PROBES` 既有 6 项（`gitlab`、`docker`、`minio`、`temporal`、`oidc`、`ai_executor`）后顺序追加 2 项：

| 行序 | `key` | 组件显示名称 | 合法 `mode` 枚举 | 脱敏摘要示例（严禁含本机敏感路径或 Token） |
| --- | --- | --- | --- | --- |
| 7 | `node_runtime` | `Node 全栈构建与运行时（隔离构建 / 预览）` | `DOCKER_NODE` / `SANDBOX_NODE` / `DATA_ONLY` | `Node v20.x · 离线缓存就绪 · 隔离容器配额已启用` |
| 8 | `ego_lite` | `Ego Lite 浏览器执行器（ego-browser）` | `EGO_LITE_CLI` / `EGO_LITE_MCP` / `PLAYWRIGHT_CI` / `STUB` | `ego-browser v2.3.1 只读核验通过（未触碰用户页面）` |

- **向后兼容**：旧后端仅返回 6 项时，第 7、8 行自动渲染中性 `未配置 (NOT_CONFIGURED)`（摘要：`当前控制面未上报该运行时探针`），绝不触发报错或阻塞既有 6 项；前端 `redactSensitiveText()` 继续兜底清洗所有潜在凭据与本机绝对用户路径片段。

---

## 3. 双视口适配（`1440×900` & `390×844`）与键盘 A11y 检查清单

### 3.1 双视口布局约束

| 视口 | 全栈测试过程与步骤截图抽屉 | 验收独立预览源与管理中心 8 项台账 |
| --- | --- | --- |
| **桌面端（`1440×900`）** | `FullstackTestProgressPanel` 与 `TestRoundsSection` 位于左侧主证据流（`1fr`），不挤压右侧 `360px` Sticky 决策卡；4 段阶段条单行等宽排布；`EvidenceScreenshotDrawer` 宽度 `min(920px, 86vw)` 居中打开，完整呈现脱敏截图与顶部提交锚点 | 三合一概览条保持三等分；管理中心 8 项基础设施表保持单屏高密度等宽台账，无需横向滚动 |
| **窄屏移动端（`390×844`）** | 严格遵循「证据先于决定」：全栈阶段条折为 `2×2` 紧凑网格，服务健康行逐行堆叠不裁切错误原因；截图抽屉全屏弹出，左右切换按钮与关闭按钮触控高度 `≥ 44px`；恢复横幅主操作按钮通栏 `≥ 44px`，整页零横向溢出 | 三合一概览条折为 3 行紧凑列表，独立预览源按钮通栏可达；管理中心表格保留 `.table-wrap` 内部横向滚动，页面整体零横向溢出 |

### 3.2 键盘可访问性（A11y）与视觉防回归清单

- [ ] **完整键盘操作与焦点管理**：用例折叠按钮、`[展开 N 步明细]`、`[查看 N 份脱敏截图]`、恢复横幅按钮、独立预览源跳转按钮全部支持 `Tab` / `Shift+Tab` / `Enter` / `Space` 与 `2px solid var(--accent)` `:focus-visible` 焦点环；`EvidenceScreenshotDrawer` 打开时启用焦点陷阱（Focus Trap），支持 `←`/`→` 切换截图与 `Esc` 关闭，关闭后焦点自动归还触发按钮。
- [ ] **语义角色与克制播报**：`NODE_BUILD_FAILED`、`RESTORE_BLOCKED` 等阻断态使用 `role="alert"`；全栈阶段切换与 `EGO_LITE_USER_TAKEOVER` 使用 `aria-live="polite"`，仅在阶段或用例切换时播报一次，严禁随轮询重复打扰读屏器。
- [ ] **去色可读性与对比度**：所有徽章与正文对比度 `≥ 4.5:1`；灰度模式下仅靠固定符号前缀（`✓` / `◌` / `!` / `✕` / `○`）与文字标签即可清晰辨别全栈模式 vs 静态模板、Ego Lite 真机 vs 离线桩、扣次失败 vs 不扣次中断。
- [ ] **动效降级与零敏感 DOM**：`prefers-reduced-motion: reduce` 下关闭阶段图标动画与抽屉位移动效；自动化 E2E 断言页面文本、`data-*` 属性与截图抽屉均不出现测试密钥、控制面 Session Token、隔离原件正文或宿主机敏感绝对路径。

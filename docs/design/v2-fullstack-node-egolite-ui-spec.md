# Orchestrail V2 全栈基础设施接线、独立执行节点解耦与 Ego Lite 浏览器自测增量界面规范（UI Spec）

**版本**　v2.0（`oil-ui` 增量设计规格 · 继承 R3-03 现代效能工作台 · 待 F1–F4 拍板） · 更新于 2026-12-29  
**继承基线**　[DESIGN.md（v0.1）](DESIGN.md) · [V2-2 增量界面规范](v2-2-ui-spec.md) · [V2-3 增量界面规范](v2-3-ui-spec.md) · [真实 AI 体验与增量界面规范](v2-real-ai-ux-ui-spec.md) · [交互流程规范](v2-fullstack-node-egolite-ux-flows.md) · [实施计划](../plans/v2-fullstack-node-egolite-plan.md) · [API 与错误码契约](../architecture/api-contract-v2-fullstack-egolite.md)

> **继承与工程红线声明**：本文严格继承 [DESIGN.md（v0.1）](DESIGN.md) 与当前 R3-03 现代效能工作台变量体系 `frontend/src/styles/tokens.css`（`--bg-canvas: #f5f6f8`、`--bg-white: #ffffff`、`--bg-subtle: #f2f4f7`、`--border-hairline: #e5e7eb`、`--text-primary: #1d2129`、`--text-secondary: #4e5969`、`--text-muted: #57606e`、`--accent: #1452db`、`--ok: #0b7a4b`、`--warn: #a15408`、`--danger: #b91c1c`、`--sim: #4338ca`、`≥ 12px` 字阶底线、`--font-mono` + `tabular-nums`、绝不单靠颜色传达状态、严禁使用彩色 Emoji 充当导航或状态图标）。前端工程落地须严格满足 **单组件文件 ≤ 400 行** 与 **路由/抽屉按需懒加载维持 0 条 >500 kB chunk 告警**。本文为设计规格定稿，**尚未经真实浏览器实机截图验收**，Wave N-4 实现后须在 `1440×900` 与 `390×844` 双视口执行真实截图走查与键盘 A11y 验收。

---

## 1. 管理中心 `7+1` 基础设施探针矩阵卡与执行节点表

扩展现有 `frontend/src/api/infraReadiness.ts` 与 `frontend/src/components/AdminInfraReadinessPanel.tsx`（保持治理能力门禁 `canViewInfraReadiness` 不变，普通研发完全不可见、绝不渲染任何他人任务代办按钮）：

### 1.1 `7+1` 脱敏探针矩阵（向后兼容旧 6 项后端）

在既有 6 项组件后顺延新增 `execution_node` 与 `browser_runner`，组成清晰一屏可读的 `7+1` 矩阵（与 CLI `postgres` 共同构成 28443 全栈 `7/7` + 节点/浏览器扩展观测）：

| 序 | `key` | 显示名称 | 合法 `mode` 芯片值（等宽） | 脱敏摘要示例（零凭据/零敏感路径） |
| ---: | --- | --- | --- | --- |
| 1 | `gitlab` | 内部 GitLab（受控推送与 MR） | `GITLAB_V4` / `SANDBOX` | `只读核验通过 · D2 令牌与本人映射已就绪` |
| 2 | `docker` | Docker 守护进程（容器隔离与重启） | `DOCKER` / `LOOPBACK` | `非 Root 镜像摘要核验通过` |
| 3 | `minio` | RustFS / MinIO 双桶存储（clean / quarantine） | `S3` / `DIRECTORY` | `双桶分离 + review.sock 跨桶隔离核验通过` |
| 4 | `temporal` | Temporal 工作流调度引擎 | `TEMPORAL` / `LOCAL` | `命名空间 default 连通 · 队列就绪` |
| 5 | `oidc` | 企业 / 设备确认 OIDC 身份提供方 | `OIDC` / `SANDBOX` | `发现文档与回调白名单核验通过` |
| 6 | `ai_executor` | AI 执行器（规划 / 改码 / 独立审查） | `CLI_AGENT` / `OPENAI_COMPAT` / `DETERMINISTIC` / `HYBRID` | `只读核验通过 · 三角色独立会话就绪` |
| 7 | `execution_node` | 独立执行节点集群（注册 / 心跳 / 槽位） | `TEMPORAL_NODE` / `LOCAL_TICK` | `在线 1 台 · 槽位 1/4 · 优雅下线 0` |
| 8 | `browser_runner` | 浏览器自测驱动（Playwright / Ego Lite） | `PLAYWRIGHT_DEFAULT` / `EGO_LITE_ENABLED` / `STUB` | `Playwright 就绪 · Ego Lite v2.3.1 独立 Profile 就绪` |

- **顶栏总态卡片**：采用紧凑单行聚焦面（`--bg-white` + `1px solid --border-hairline` + 左侧 `3px` 语义色条），展示总态徽章、已就绪计数（如等宽 `8/8 READY` 或 `3/8 DEGRADED`）、`checked_at` 与 `[重新探测]` 按钮。
- **旧后端兼容**：若控制面仅返回旧 6 项，第 7、8 行降级渲染中性 `未配置 (NOT_CONFIGURED)`（摘要：`当前控制面未上报该项探针`），不报错、不拉低既有组件展示。
- **管理中心执行节点子表（挂于「软预算放行与节点运维」或「基础设施就绪度」下方，按需懒加载）**：
  - 展示 `GET /v2/admin/execution-nodes` 返回的紧凑 5 列表格：`节点 ID / 部署形态`、`在线态（✓ 在线 / ! 优雅下线中 / ✕ 离线）`、`并发槽位（active/max）`、`能力与驱动芯片（Docker / Engineer / Playwright / Ego Lite）`、`操作`（仅获授权运维/管理员可见次级按钮 `[优雅下线]`，需二次确认对话框）。

---

## 2. 执行节点与 Temporal 调度状态条（新建 `ExecutionNodeStatusBar.tsx`）

- **挂载位置**：位于 `TaskDetailView` 左侧主证据流顶部（`TaskDetailBanners` 与 `AIExecutionProgressCard` 之间）；采用极简单行工业状态条（高度 `36px~40px`，`--bg-white` + `1px solid --border-hairline`），不抢占方案/Diff/验收首屏。
- **正常态单行骨架（自适应折行）**：
  - 节点状态前缀 + 等宽节点标识：`✓ 执行节点 mn01-node-01`（`ONLINE` 用 `--ok`；`DRAINING` 用 `--warn`；`OFFLINE` 用 `--danger`）；
  - 调度引擎芯片：`Temporal · run-1024-3`（本地回退时诚实标为中性灰 `LOCAL_TICK`）；
  - Outbox 对账芯片：`Outbox: ACKED`（`PENDING`/`RECONCILING` 用琥珀 `! 待对账`）；
  - 右侧紧凑元数据（`tabular-nums`）：`槽位 1/4 · 心跳 4s 前`。
- **异常展开态（当 `node_status == "OFFLINE"` 或 `last_dispatch_error` 存在时自动展开）**：
  - **`EXECUTION_NODE_OFFLINE`**（左侧 `3px --danger`，`--danger-soft` 底）：标题 `✕ 绑定执行节点 mn01-node-01 已离线（保持原节点绑定，未静默迁移）` + 徽章 `✓ 未扣修复次数（X/3）` + 次按钮 `[刷新节点心跳]` 与 `[取消任务（须运维核实停机）]`；
  - **`TEMPORAL_DISPATCH_FAILED`**（左侧 `3px --warn`，`--warn-soft` 底）：标题 `! Temporal 调度派发失败（命令已留存控制面 Outbox）` + 徽章 `✓ 未扣修复次数（X/3）` + 次按钮 `[原地重试派发]` 与 `[刷新状态]`。

---

## 3. 浏览器自测驱动徽章与 `ego-lite` 受阻/接管抽屉

### 3.1 浏览器驱动视觉强区隔（新建 `BrowserRunnerStatusStrip.tsx`）

| 驱动形态 | 徽章视觉（绝不单靠颜色） | 固定文案与隔离说明 |
| --- | --- | --- |
| `playwright_chromium`（默认） | 中性/钴蓝轻底芯片（`--bg-subtle` / `--text-primary`） | `Playwright Chromium · 无头默认自动测试` |
| `ego_lite`（显式切换） | 钴蓝/翠绿描边芯片（`--accent-soft` / `--accent-border` / `--accent`） | `Ego Lite v2.3.1 · 独立测试 Profile（零触碰日常会话）` |
| `deterministic_stub`（离线 CI） | 靛紫轻底芯片（`--sim-soft` / `--sim-border` / `--sim`） | `离线确定性测试桩（无真实浏览器）` |

- **挂载位置**：① 提单表单（`TaskComposerView`）作为轻量单选/只读策略行（项目未放开 `ego_lite` 时显式灰显原因）；② `TestRoundsSection` 顶部指标条与每一轮测试卡片标题行，如实标注该轮实际执行的浏览器引擎与版本。

### 3.2 `ego-lite` 受阻与用户接管抽屉（新建 `EgoLiteTakeoverDrawer.tsx`，按需懒加载）

当测试阶段遇到 `EGO_LITE_UNAVAILABLE`、`EGO_LITE_USER_TAKEOVER` 或 `EGO_LITE_PROFILE_LOCKED` 时，在任务详情主证据流顶部呈现结构化引导条，并支持展开侧滑抽屉（桌面宽 `440px`，移动端全宽底抽屉），固定包含三要素：**① 语义图标 + 等宽错误码**、**② `✓ 未扣除 3 轮自动修复次数（当前已用 X/3）` 醒目徽章**、**③ 明确原地操作按钮**：

| 错误码 | 表面与边框 Token | 抽屉核心信息与安全提示 | 操作按钮（由 `available_actions` 驱动） |
| --- | --- | --- | --- |
| **`EGO_LITE_USER_TAKEOVER`** | `--accent-soft` / `--accent-border` / 左 `3px --accent` | 展示中断用例（如 `A1`）、独立 TaskSpace 名称、独立测试 Profile 标识，强调 **`自动化已立即停手且不自动重试，未触碰个人日常标签页`**；指引本人在隔离测试窗口完成登录或核查 | 主按钮（钴蓝）：**`[已完成操作，交回并续测]`**；次按钮：`[取消本轮执行]` |
| **`EGO_LITE_UNAVAILABLE`** | `--warn-soft` / `--warn-border` / 左 `3px --warn` | 展示脱敏失败原因（如 `ego-browser 守护进程未启动或 CLI 被阻断`），显式声明 **`未静默降级为 Playwright，测试保持未完成`**；列出核查 Ego Lite 与 MCP 配置的精简步骤 | 次按钮：**`[重新运行 Ego Lite 自测]`**、`[刷新状态]`、`[取消本轮执行]` |
| **`EGO_LITE_PROFILE_LOCKED`** | `--warn-soft` / `--warn-border` / 左 `3px --warn` | 展示被占用的测试 Profile 标识与锁冲突说明（防两任务串写会话） | 次按钮：**`[稍后重试]`**、`[刷新状态]` |

---

## 4. 脱敏自测证据视图与 DryRun / REAL 防呆强化

### 4.1 脱敏自测证据视图（扩展 `TestRoundsSection.tsx` + 新建懒加载 `EvidenceScreenshotDrawer.tsx`）

- **轮次卡片元数据增强**：在既有 `第 N 轮`、`run_id`、`outcome_category` 与修复计次徽章旁，紧凑追加两枚等宽芯片：`节点: {executed_node_id}` 与 `引擎: {runner_mode} {runner_version}`；若 `user_takeover_detected === true`，附加中性说明 `含本人接管协同（不扣次）`。
- **脱敏截图安全查看器（`EvidenceScreenshotDrawer.tsx`）**：
  - 将原先 AC 表格的纯文字 `✓ N 份已脱敏核验` 升级为可点击按钮 `[查看 N 份脱敏截图]`；
  - 弹窗仅通过鉴权只读端点 `GET /v2/evidence/{artifact_id}` 加载 `image/png`（`Cache-Control: no-store`），顶部固定展示等宽 `轮次`、`AC ID`、`受测提交 SHA` 与翠绿 `✓ 脱敏合格副本（evidence-clean）`；
  - 若存在 `quarantined_count > 0`，维持深红徽章 `N 份原件已隔离（普通入口不展示正文）`，**禁用原件查看入口**，仅引导独立安全员前往管理中心受限复查。

### 4.2 28443 接齐 `7/7` 后的 DryRun（`SIMULATION`）与 `REAL` 防呆核对

完整继承 [V2-3 增量界面规范 §1](v2-3-ui-spec.md#1-真实交付态与---sim-模拟态防误操作视觉强区隔) 五重防呆锚点，确保 28443 接齐 7/7 后零混淆：
- **`SIMULATION`（DryRun）**：顶部靛紫虚线横幅（`--sim-soft` / `--sim-border`）+ 靛紫实心主按钮 `确认执行模拟交付（不写入远端）` + 逐仓 `SIMULATED · 零写入` + 锁定第 4 步“三合一验收”；
- **`REAL`（受控真实交付）**：顶部钴蓝实线提示条（`--accent-soft` / `--accent-border`）+ 钴蓝实心主按钮 `确认真实交付 N 个仓库并生成 MR` + 24h 批准时钟 + 显式声明“绝不自动合并（`V2-019`）”，全 MR 核实后点亮三合一验收与 Docker 非 Root 预览入口。

---

## 5. 双视口布局（`1440×900` & `390×844`）、包体积与键盘 A11y 检查清单

### 5.1 双视口布局规则

| 视口 | 管理中心 `7+1` 探针与节点表 | 任务详情节点条、Ego Lite 抽屉与脱敏截图弹窗 |
| --- | --- | --- |
| **桌面端（`1440×900`）** | `7+1` 探针矩阵一屏完整可读、零横向滚动；下方执行节点表与 `[优雅下线]` 操作同列对齐 | `ExecutionNodeStatusBar` 单行紧凑不挤占右侧 `360px` Sticky 决策卡；`EgoLiteTakeoverDrawer` 右侧滑出 `440px`；`EvidenceScreenshotDrawer` 居中 `min(920px, 86vw)` |
| **窄屏移动端（`390×844`）** | 表格在 `.table-wrap` 内局部横向滚动，整页零横向溢出；`[重新探测]` 触控高度 `≥ 40px` | 坚持「证据先于决定」；节点状态条折为 2 行紧凑元数据；接管抽屉与截图查看器全屏弹出，主恢复与关闭按钮通栏 `≥ 44px`，整页零横向溢出 |

### 5.2 代码体积、键盘 A11y 与脱敏检查清单

- [ ] **工程体量红线**：全部新建/修改组件单文件源码严格 **`≤ 400` 行**；`EgoLiteTakeoverDrawer`、`EvidenceScreenshotDrawer` 与节点运维子表全部采用 `React.lazy` 按需懒加载，生产构建维持 **0 条 >500 kB chunk 告警**。
- [ ] **完整键盘可达与焦点陷阱**：`[重新探测]`、`[优雅下线]`、`[查看 N 份脱敏截图]`、`[已完成操作，交回并续测]` 全部支持 `Tab` / `Shift+Tab` / `Enter` / `Space` 与 `2px solid var(--accent)` `:focus-visible` 焦点环；抽屉/弹窗打开时启用 Focus Trap、`←`/`→` 切换截图、`Esc` 关闭并归还焦点。
- [ ] **语义角色与克制播报**：`EXECUTION_NODE_OFFLINE` 与隔离原件阻断使用 `role="alert"`；节点心跳恢复、Temporal 状态变更与 `EGO_LITE_USER_TAKEOVER` 使用 `aria-live="polite"` 且仅在状态跃迁时播报一次。
- [ ] **去色可读性与动效降级**：所有语义徽章满足 WCAG AA `≥ 4.5:1` 对比度，灰度下仅靠符号前缀（`✓` / `◌` / `!` / `✕` / `○`）与固定文字可辨别状态；`prefers-reduced-motion: reduce` 下关闭抽屉位移动效与加载旋转动画。
- [ ] **零敏感 DOM 审计**：自动化 E2E 断言页面文本、`data-*` 属性与截图预览中均不含 GitLab 令牌、S3 密钥、控制面 Session Cookie、宿主机私有路径或隔离原件正文。

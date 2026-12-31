# Orchestrail V2 平台管理台「业务项目与仓库可视化接入」增量界面规范（UI Spec）

**版本**　v1.1（`oil-ui` 增量设计规格 · 继承 R3-03 现代效能工作台 · 基于 `main` `2dc74027` · 对应产品事项 237 · **2026-12-31 已签核：O1=A, O2=B, O3=A, O4=A**） · 更新于 2026-12-31  
**继承与关联基线**　[DESIGN.md（v0.1）](DESIGN.md) · [通用单仓/多仓 UI 规范](v2-generic-business-repo-ui-spec.md) · [交互流程规范](v2-web-project-onboarding-ux-flows.md) · [API 与错误码契约](../architecture/api-contract-v2-web-project-onboarding.md) · [实施计划](../plans/v2-web-project-onboarding-plan.md)

> **视觉系统对齐与规范冲突显式说明（`oil-ui` 规范核对）**：
> - **视觉北极星**：延续 **R3-03 现代效能工作台（精密工程台账与受控闸门）**——首屏即工作区，页头压成一行，零营销口号，用面块与极淡结构线区分层级，高敏凭据与风险策略通过清晰的语义徽章、符号前缀与固定说明显式隔离。
> - **Design Token 实码冲突核对**：实查 `frontend/src/styles/tokens.css:1-70` 与 `frontend/src/styles/global.css:73-120`，仓库当前生产样式为：**`56px` 极窄左侧图标轨**（`grid-template-columns: 56px minmax(0, 1fr)`）、云灰画布 **`--bg-canvas: #f5f6f8`**、纯白面块 **`--bg-white: #ffffff`**、主强调色 **`--accent: #1452db`**（hover `#1044b8`；相比常规亮海蓝 `#1677FF`，`#1452db` 在纯白与 `#eef4ff` 上均满足 WCAG AA `≥ 4.5:1` 对比度）。**本期严格复用 `tokens.css` 现有变量，严禁私自硬编码 `#1677FF` 或引入第二套色板**。
> - **工程红线与能力边界**：所有新增/修改组件严格 **`≤ 400` 行/文件**；重型面板与三步向导抽屉全部 `React.lazy` 按需懒加载，维持生产构建 **`0` 条 `>500 kB` chunk 告警**。**诚实声明**：本文为规格设计阶段定稿，**尚未经过真实浏览器截图验收**，须在 Wave W-2 实现完成后于 `1440×900` 与 `390×844` 双视口执行真实截图与键盘 A11y 走查。

---

## 1. 信息层级与页面挂载骨架

### 1.1 挂载入口（零破坏复用 `AdminCenterView.tsx`）

- 维持左侧 `56px` 图标轨 5 大导航不变，不新增顶级侧栏图标，避免导航膨胀；
- 在 `frontend/src/views/AdminCenterView.tsx` 的 `.sub-tabs` 中新增 **`项目接入`** Tab（`data-capability-tab="projects"`，紧邻「控制面与会话诊断」之后、「试点基础设施就绪度」之前，便于管理员一进管理中心即可直达）；
- 具备 `can_manage_project_onboarding` 时显示纯标题 **`项目接入`**；仅具治理只读权限时显示 **`项目接入（只读）`**；普通开发身份显示 **`项目接入（无权限）`**。

### 1.2 列表主工作区骨架（`AdminProjectOnboardingPanel.tsx`，懒加载，≤ 360 行）

首屏从上到下仅保留 3 个清晰层级（零营销导语、零无增量 KPI 大卡）：

1. **单行工作区操作栏（`.section-bar`）**：
   - 左侧：标题「业务项目与仓库接入台账」+ 紧凑脱敏状态芯片（如 `已接入 1 个业务项目`、`默认锁定 SIMULATION · 0 远端写入`）；若后端返回非空 `allowed_intranet_http_origins`（可选运维附加收紧围栏生效），附加中性芯片 `运维附加内网 HTTP 收紧：N 个精确原点`（默认未配置时按 O2=B 放行全部合法 RFC1918 私网 `IPv4:port`，无需展示受限提示）；
   - 右侧：次按钮 `[刷新台账]` + **唯一海蓝主按钮 `[+ 接入业务项目]`**（仅 `can_manage_project_onboarding === true` 时渲染）。
2. **受保护演示项目与业务项目统一台账表（`.table-wrap` + `.responsive-table`）**：

| 列 | 展示语法（`--font-mono` + `tabular-nums`，绝不单靠颜色） |
| --- | --- |
| **项目与标识** | 项目中文名（粗体 `14px`）+ 下行等宽 `project_id` + 来源徽章（`mall-core` 标中性灰 `内置演示 · 只读不可删`；业务项目标 `Web 托管` 或 `CLI 托管`） |
| **仓库与传输安全** | 拓扑芯片（`单仓 · 1 仓` / `多仓 · N 仓`）+ 脱敏原点（`http://10.67.76.72:8888`）+ 传输徽章（`HTTPS` 中性灰，或琥珀描边 `! 受控内网 HTTP · 禁跳转/禁代理`） |
| **凭据托管态** | 仅展示存在态与轮换时间：`✓ 双令牌已托管`（`--ok`）或 `○ 待配置`（`--text-muted`）+ 次行 `零 DB 明文 · 永不回显`（**严禁显示掩码字符、长度或指纹**） |
| **最近 Step-1 核验** | `✓ 6/6 通过`（`--ok`） / `✕ 存在失败项`（`--danger`） / `○ 待核验`（`--text-muted`）+ 时间戳（`12px` 等宽） |
| **运行状态** | `SIMULATION 试点中`（`badge-sim` 靛紫 `#4338ca` 强隔离） / `草稿` / `已核验待启用` / `已停用` / `已撤出` |
| **操作列** | `mall-core`：仅 `[查看只读摘要]`；<br>业务项目（`PLATFORM_ADMIN`）：主快捷动作按状态切换——`草稿/未通过` 显示 **`[执行只读测试]`**，`6/6 通过` 显示 **`[启用 SIMULATION]`**，`试点中` 显示 `[查看与诊断]`；其余次动作收进紧凑菜单/按钮组：`[编辑]`、`[轮换令牌]`、`[停用]`、`[撤出]` |

3. **选中项目的展开诊断与详情区（原地展开或右侧抽屉）**：
   - 点击任意业务项目行，在列表下方（或抽屉内）呈现 **`ProjectReposSummaryCard`**（直接复用既有组件展示 `1..N` 仓库拓扑与 R1 命令只读摘要）+ **`AdminProjectVerifyCard`**（Step-1 6 项诊断明细条与修复指引）。

---

## 2. 组件拆分清单与体积预算（严守 `≤ 400` 行 & `0` 条 `>500 kB` 告警）

> **分包边界说明**：实查 `frontend/vite.config.ts:15–21`，所有位于 `frontend/src/api/` 下的运行时代码均会被打包进首屏 `app-core` chunk。因此 `frontend/src/api/projectOnboardingTypes.ts` **仅保留编译期擦除的 TypeScript 类型定义**，全部管理台运行时校验、错误映射扩展与脱敏辅助函数统一置于 `frontend/src/components/onboarding/onboardingHelpers.ts` 随懒加载面板按需加载；同时从当前已 366 行的 `AdminCenterView.tsx` 拆出 `AdminOverviewTab.tsx`，保证所有文件均严守 `≤ 400` 行红线。

| 新建 / 修改文件 | 职责 | 行数预算 | 分包策略 |
| --- | --- | :---: | --- |
| `frontend/src/api/projectOnboardingTypes.ts` | 仅导出编译期 TypeScript 接口与枚举（零运行时代码） | ≤ 220 行 | 编译期擦除（0 字节进 `app-core`） |
| `frontend/src/components/AdminOverviewTab.tsx` | 从 `AdminCenterView.tsx` 拆出总览与 7 项能力声明表（含 `can_manage_project_onboarding`） | ≤ 160 行 | 随 `AdminCenterView` 路由 chunk |
| `frontend/src/components/onboarding/onboardingHelpers.ts` | 管理台表单即时校验、9 个新增错误码中文指引与脱敏辅助函数 | ≤ 220 行 | 随 `AdminProjectOnboardingPanel` 懒加载 |
| `frontend/src/components/onboarding/AdminProjectOnboardingPanel.tsx` | 项目列表台账、状态过滤、选中项详情与操作分发 | ≤ 360 行 | `AdminCenterView` 内 `React.lazy` |
| `frontend/src/components/onboarding/AdminProjectWizardDrawer.tsx` | 三步向导/编辑右侧抽屉骨架、步骤条、脏离开保护与提交事务 | ≤ 340 行 | `AdminProjectOnboardingPanel` 内 `React.lazy` |
| `frontend/src/components/onboarding/AdminProjectRepoStep.tsx` | 步骤 1：基本信息、1..N 仓库行编辑器与 HTTPS / 受控 RFC1918 私网 HTTP 策略（含实时格式校验、可选运维白名单快捷芯片与明文风险二次确认） | ≤ 360 行 | 随 Wizard 懒加载 chunk |
| `frontend/src/components/onboarding/AdminProjectCredentialStep.tsx` | 步骤 2：只写双机器人密码框（已配置/更换切换）与实名成员映射 | ≤ 340 行 | 随 Wizard 懒加载 chunk |
| `frontend/src/components/onboarding/AdminProjectCommandStep.tsx` | 步骤 3：R1 命令白名单行编辑器、`reviewed_files` SHA-256 与只读辅助拉取 | ≤ 380 行 | 随 Wizard 懒加载 chunk |
| `frontend/src/components/onboarding/AdminProjectVerifyCard.tsx` | 一键 Step-1 进度态、分仓 6 项诊断明细条、修复指引与启用 SIMULATION 闸门 | ≤ 320 行 | 随 OnboardingPanel chunk |
| `frontend/src/components/onboarding/AdminProjectRotateModal.tsx` | 独立令牌轮换弹窗 + 高风险撤出（手输 `project_id` 二次确认）弹窗 | ≤ 320 行 | `AdminProjectOnboardingPanel` 内 `React.lazy` |
| `frontend/src/views/AdminCenterView.tsx`（重构精简） | 注册第 6 个 Tab `项目接入` 与 `React.lazy` 挂载 | ≤ 320 行 | 现有懒加载路由 chunk |
| `frontend/src/components/UnsavedLeaveDialog.tsx`（微改） | 新增可选 `hideSaveAction?: boolean`，支持未完成向导仅展示「继续编辑 / 放弃并离开」 | ≤ 110 行 | 现有 `app-core` |

---

## 3. 核心交互控件视觉与状态规范

### 3.1 懒加载三步向导抽屉（`AdminProjectWizardDrawer.tsx`）

- **抽屉布局**：
  - 桌面端（`1440×900`）：右侧滑出 `min(780px, 60vw)`，半透明冷灰遮罩；顶部固定（`position: sticky`）抽屉标题 + 三步指示器（`1. 仓库与传输 → 2. 凭据与成员 → 3. R1 命令白名单`）+ `[关闭 (Esc)]`；中部独立滚动；底部固定（`position: sticky`）安全声明与操作条（`[上一步]` / `[下一步]` / 最后一步主按钮 **`[保存项目并去核验]`**）。
  - 移动端（`390×844`）：全屏 `100vw × 100dvh` 底滑工作区，步骤条压缩为紧凑数字态 `1/3 · 仓库与传输`，底部操作按钮通栏高度 `≥ 44px`。
- **防误操作与未保存保护**：任意步骤有未提交改动时接入 `registerDirtyGuard`，关闭抽屉或切换视图触发既有 `UnsavedLeaveDialog`；编辑既有项目时步骤条支持自由跳转，新建项目支持前序步骤通过即时校验后步进。
- **步骤 1 受控内网 HTTP 表单控件（`AdminProjectRepoStep.tsx` · 对齐 O2 = 方案 B）**：
  - 选中 `CONTROLLED_INTRANET_HTTP` 时，渲染等宽文本输入框允许平台管理员自由输入任意合法 **RFC1918 私网 IPv4 + 显式端口**（占位符 `http://10.67.76.72:8888`），行内实时格式校验 `10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16` 与 `1..65535` 显式端口，即时红框拦阻公网 IP、域名、链路本地（`169.254.0.0/16`）、回环地址（`127.0.0.0/8` / `::1`）及组播/未指定地址；
  - 若后端返回的 `allowed_intranet_http_origins` 非空（可选运维附加收紧围栏生效），在输入框下方渲染**运维限定快捷芯片与提示条**（点击芯片一键回填原点；输入不在清单内的原点时行内即时提示受附加围栏约束）；默认空数组时不展示限制提示；
  - 固定渲染琥珀描边风险提示卡 + 强制勾选框（`confirm_intranet_http_risk === true`），未勾选前禁用「下一步」与保存动作。

### 3.2 只写密码框与「已配置 / 更换令牌」切换态（`AdminProjectCredentialStep.tsx` & `AdminProjectRotateModal.tsx`）

| 场景 | 控件视觉形态 | 严格防泄密要求 |
| --- | --- | --- |
| **新建项目（首次录入）** | 标准 `<input type="password" autoComplete="new-password" spellCheck={false} />` + 局部临时明文核对眼睛按钮（默认隐藏，失焦或切步自动切回掩码） | 仅保存在组件瞬时内存 state；严禁写 `localStorage`/`sessionStorage`/URL/`data-*` 属性；前端行内实时校验长度 ≥ 16、无空白、交付与观察互异 |
| **编辑项目（非轮换模式）** | **不渲染可编辑密码框**，改显示中性只读状态胶囊：**`✓ 已安全托管（零回显）`** + 次级按钮 **`[去轮换令牌]`**（点击引导至专用轮换弹窗并要求填写审计原因） | 从界面交互根除“编辑名称时误把空字符串覆盖旧令牌”或“要求回填旧令牌”的隐患 |
| **轮换令牌弹窗（切换态）** | 按仓库展示开关 **`[ ] 更换本仓双机器人令牌`**；勾选后才展开新 `bot_user_id`/`delivery_token_id`/`observer_bot_id`/`observer_token_id` 与一对空只写密码框（占位符：`粘贴全新令牌（须与旧令牌不同）`） | 绝不预填或回显任何旧令牌内容；提交成功后立即 `setState('')` 清空内存并提示“请重新执行 Step-1 只读核验” |

### 3.3 R1 命令白名单可视化行编辑器（`AdminProjectCommandStep.tsx`）

- **顶部辅助条（决策 O4）**：提供次按钮 **`[只读读取受保护分支与文件摘要]`**，点击后在行内弹出紧凑预览区：
  - 左半展示目标仓受保护分支列表（带 `✓ 符合禁强推/禁直推` 或 `! 规则不合规` 徽章，点击 `[选用]` 同步回填 `target_branch`）；
  - 右半展示已拉取的常见清单文件 SHA-256（如 `pom.xml`、`package.json`、`build.gradle`，支持输入额外相对路径追加读取），点击 `[填入受审摘要]` 写入对应步骤的 `reviewed_files`。
- **按槽位卡片列表（每仓默认展开 `build` 与 `unit_test` 两个必填槽，底部提供 `[+ 添加可选槽位：install / lint / preview_*]`）**：
  - 每张槽位卡（`--bg-white` + `1px solid --border-hairline` + `12px` 内边距）包含：
    1. **首行**：等宽槽位徽章（`build · 必选`）+ **工具名下拉选择框**（仅枚举 16 个预审 `TOOLS`，杜绝输入 `sh`/`bash`/`curl`/`docker`）+ **参数组（`argv[1..]`）芯片式输入框**（支持按空格/回车拆分独立参数芯片并可逐个删除，行内即时红框标出非法元字符 `; & | $ < > # \`` 或 `-c`/`--eval`/`..`）；
    2. **次行**：相对工作目录 `cwd`（默认 `.`）+ 超时秒数数字框（旁注 `上限 300s`）+ 实时拼装只读预览条（`--bg-subtle` 等宽预览：`mvn -B -DskipTests compile`，带 `shell=False` 安全锁图标）；
    3. **受审文件（`reviewed_files`）子表**：每行 `相对路径` + `64 位小写 SHA-256`（等宽截断显示并支持悬浮/编辑完整值）+ `[删除]`，底部 `[+ 添加受审文件]`。

### 3.4 一键只读 Step-1 诊断结果明细条（`AdminProjectVerifyCard.tsx`）

- **顶栏摘要面块（`.focus-panel`）**：
  - 通过态：`bar-ok` 翠绿左竖线 + `✓ 6/6 项只读核验通过` + `0 远端写入` + 核验时间与耗时（`tabular-nums`）+ 右侧高亮主按钮 **`[启用 SIMULATION 试点]`**；
  - 失败态：`bar-danger` 深红左竖线 + `✕ 4/6 通过 · 2 项阻断` + `0 远端写入` + 右侧次按钮 `[重新核验]`；
  - 过期/变更态：`bar-warn` 琥珀左竖线 + `! 配置已更新（v3），原核验（v2）已失效` + 主按钮 `[重新执行 Step-1 核验]`。
- **6 项诊断明细条（紧凑手风琴 / 结构化列表，每行高 ≥ 44px）**：
  - 每行左侧固定语义图标与文字：`✓ 通过`（`--ok`）/ `✕ 未通过`（`--danger`）/ `○ 跳过`（`--text-muted`）+ 检查项中文名；
  - 失败行**默认自动展开**下方浅红修复指引条（`--danger-soft` + `1px solid --danger-border`）：展示固定 `reason_code` 代码芯片 + 中文原因摘要 + **下一步可执行修复指引** + 原地快捷按钮（如 `[去修改目标分支]`、`[去轮换令牌]`）。

---

## 4. 双视口（`1440×900` & `390×844`）、无障碍与零泄密 DOM 验收清单

| 检查维度 | 验收标准（Wave W-2/W-3 合并前逐项核验） |
| --- | --- |
| **视觉 Token 一致性** | 100% 复用 `frontend/src/styles/tokens.css`（`--bg-canvas: #f5f6f8`、`--bg-white: #ffffff`、`--accent: #1452db`、`--ok`/`--warn`/`--danger`/`--sim`、`≥ 12px` 字阶底线、`--font-mono` + `tabular-nums`、直角线性 SVG 图标，零彩色 Emoji） |
| **工程体量与分包** | 全部新增/修改组件单文件源码 **`≤ 400` 行**；`AdminProjectOnboardingPanel`、`AdminProjectWizardDrawer`、`AdminProjectRotateModal` 全部 `React.lazy` 懒加载，生产构建 **`0` 条 `>500 kB` chunk 告警** |
| **桌面视口（`1440×900`）** | 管理中心「项目接入」表头与首屏数据完整呈现零横向滚动；三步向导右侧抽屉宽度 `min(780px, 60vw)`，R1 命令参数芯片与 64 位 SHA-256 清晰可读不撑破容器；诊断卡 6 项明细与修复指引一目了然 |
| **移动视口（`390×844`）** | 表格自动折为卡片式键值行（复用 `.responsive-table`），整页 `scrollWidth <= clientWidth` 零横向溢出；向导切为全屏工作区，输入框字号 `16px` 防 iOS 自动缩放，所有触控热区高度 `≥ 44px` |
| **WCAG AA 与键盘可达** | 文字/浅底对比度全部 `≥ 4.5:1`；灰度下仅凭前缀符号（`✓` / `!` / `✕` / `○`）与固定中文标签区分全部状态；抽屉与弹窗完整支持 Focus Trap、`Esc` 关闭并归还焦点至触发按钮；所有按钮、Tab、参数芯片、错误提示（`role="alert"`）与诊断完成态（`aria-live="polite"`）全键盘可达且保留 `2px solid var(--accent)` 焦点环 |
| **零凭据 DOM 与存储审计** | Vitest 与 Playwright E2E 断言：列表、详情、诊断卡、错误横幅、`data-*` 属性、`localStorage`、`sessionStorage` 与 `console` 中 **0 次出现** 合成令牌原值、子串、长度或指纹；提交/关闭抽屉后密码输入节点值立即归空 |

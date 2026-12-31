# Orchestrail V2 通用单仓/多仓真实业务项目执行与交付实施计划

**版本**　v1.3（`oil-plan` L3 实施规格 · **2026-12-31 门禁 `G-MN01` R2 `GO` 合入本地 `main` `84eb315e`** · Wave M-1 `8c2dd6f`、Wave M-2 `ababc4c`、R2 返修 `e71b373`/`280bfac` 及前序 Wave R-1 ~ R-3 门禁 `G-GBR` `3e24d6d` 均已合入 · 初始基线 `main` `28dc1f7` 含 `8f80041` 与 `634c1c6`） · 更新于 2026-12-31  
**关联文档**　[实施状态](../../IMPLEMENTATION_STATE.md) · [文档目录](../README.md) · [产品决策](../decisions/architecture-decisions.md) · [自动化测试与验收需求](../product/orchestrail-v2-automated-testing.md) · [首版功能清单](../product/orchestrail-v2-feature-list.md) · [技术架构评审](../decisions/open-decisions.md) · [全栈 7/7、独立执行节点与 Ego Lite 实施计划](v2-fullstack-node-egolite-plan.md) · [交互流程规范](../design/v2-generic-business-repo-ux-flows.md) · [增量界面规范](../design/v2-generic-business-repo-ui-spec.md) · [API 与错误码契约](../architecture/api-contract-v2-generic-business-repo.md)

> **范围、基线与合规声明**：
> - **目标定位**：将 Orchestrail V2 从当前内置的 `mall-core`（`order-api` + `shop-web`）双仓合成模板，升级为**通用 `1..N` 真实业务项目执行与交付平台**——**首批真实靶标为单仓 `http://10.67.76.72:8888/crb/hospital_case_management`（绝不伪造第二仓）**，同时无缝兼容 `2..N` 多仓业务项目及既有 `mall-core` 演示双仓回归基线。
> - **已确认产品要求（不可削弱）**：[V2-102](../decisions/architecture-decisions.md#v2-102)（单人负责到验收）、[V2-016](../decisions/architecture-decisions.md#v2-016)（单项目下 `1..N` 授权仓库统一修改与验证）、[V2-017](../decisions/architecture-decisions.md#v2-017)（本人三次核心决定）、[V2-018](../decisions/architecture-decisions.md#v2-018)（缺一仓权限整单阻塞、逐仓写前复核）、[V2-019](../decisions/architecture-decisions.md#v2-019)（严禁自动合并与生产发布）、[V2-004](../decisions/open-decisions.md#v2-004)（逐仓写授权交集）、[V2-005](../decisions/open-decisions.md#v2-005)（原节点粘性绑定与 `attempt_fence_token` 停写栅栏）、[V2-009](../decisions/open-decisions.md#v2-009)（故障分类与 3 轮跨仓共享自动修复精确计次）、[V2-011](../decisions/open-decisions.md#v2-011)（脱敏双桶隔离）及 [V2-038](../decisions/architecture-decisions.md#v2-038)（四条止损红线）。
> - **已签核合入与安全红线（2026-12-31 门禁 `G-GBR` 全绿合入 `3e24d6d`）**：主人于 2026-12-30 正式签核 [R1–R4](#6-开工前待主人拍板的-4-项核心决策r1r4)（全部锁定推荐方案 A）后，Wave R-1（`2f7ee2e`/`aea3168`）、Wave R-3（`a10c6dd`/`797cfcf` 与微调 `b4ffad6`/`3e24d6d`）与 Wave R-2（`0fd76c1`/`01c9f88`）已全部实现并通过门禁 `G-GBR` 全绿验收，于 2026-12-31 经主人签核快进合入本地 `main`（`3e24d6d`）；全过程**严禁引入 V2-4 后移 3 项（[V2-096](../decisions/architecture-decisions.md#v2-096) / [V2-056](../decisions/architecture-decisions.md#v2-056) / [V2-058](../decisions/architecture-decisions.md#v2-058)）与自动 Merge（[V2-019](../decisions/architecture-decisions.md#v2-019)）**，**严禁写入任何真实凭据或弱化既有零子串脱敏防线**（现已扩展至 **`106/106`** 防泄密测试）。
> - **门禁 `G-GBR` 与 `G-MN01` R2 `GO` 验收基线及 `mn01` 诚实边界**：在门禁 `G-GBR` 全绿合入（`3e24d6d` / 文档基线 `de8d909`，后端 `837/837` 含 `106/106` 防泄密）基础上，经主人于事项 214 正式签核，已将门禁 `G-MN01` R2 `GO` 的隔离集成分支 `young8i/gate-g-mn01-integration`（`84eb315e`，拓扑 `de8d909 -> 8c2dd6f (M-1) -> ababc4c (M-2) -> e71b373 -> 280bfac -> 84eb315`）快进合入本地 `main`。标准 `umask 0022` 下本地/离线与原生 PG 16.16 验收全绿：原生 PG 16.16 后端 **1,187/1,187**（含 **274/274** 防泄密检查，0 跳过）；OpenAPI 逐字节 **0 diff**（**63 路径 / 183 Schema / 56 语义错误码 / 7 类 SSE**）；前端生产构建 **0 条 >500 kB 告警**、Vitest **23 文件 / 156 用例**、契约 E2E **23/23**、合并真后端 Live E2E **6/6** 且 **0 `console.error`**。**`mn01` `28443` 现阶段仍维持 `0aa0c0e / DB 0005 / SIMULATION` 未切换**；[m1_release.py](../../deploy/mn01/access/m1_release.py) 发布目标锚点暂保持 `de8d909`，待正式升级窗口获准时对齐最新 `main` 打包；Ego 真机绑定独立留在事项 215 并行推进。

---

## 1. 全仓双仓/模板硬编码与真实业务项目接缝只读审计

以下全部路径、函数与行号均已在当前仓库工作区（`main` `8f80041` 与 `git show 634c1c6`）逐文件只读核实，零推测路径。

### 1.1 后端、交付与部署层接缝审计表

| 编号 | 仓库精确锚点（已核实） | 现行硬编码 / 阻断接缝 | 通用 `1..N` 真实业务项目改造要点 |
| --- | --- | --- | --- |
| **B-01** | `src/orchestrail_v2/api/lab.py`：`FILES` (L17)、`TEMPLATE` (L18)、`git` (L27–52)、`tree` (L55–82)、`prepare` (L85–100)、`write_proposal` (L103–115)、`serve` (L192–247) | 全局写死 `FILES = {"order-api": "order.json", "shop-web": "index.html"}` 与 `sandbox_demo`；`tree()`/`prepare()` 仅支持单文件本地 `git init` 且硬禁 `remote`；`write_proposal()` 仅能覆写单文件且用 POSIX 专有 `O_DIRECTORY\|O_NOFOLLOW`/`dir_fd`；`git()` 写死 `/dev/null`；`serve()` 仅服务静态字典且写死 `/api/order` MIME 判断 | 拆出通用 `workspace/` 模块：保留 `sandbox_demo` 兼容适配器供离线单测回归，新增按 `project_id + repo_key` 管理的真实 Bare Mirror + 隔离 Linked Worktree、多文件安全补丁写入与跨平台 `WorkspacePathOps`（兼容 macOS/Linux/Windows） |
| **B-02** | `src/orchestrail_v2/api/engine.py`：`CAPS` (L29)、`bind` (L43–80)、`tracking` (L137)、`writable` (L174)、`implement` (L233)、`files` (L311)、`optional_checks` (L330)；`api/lifecycle.py`：`manifest` (L59) | `bind()` 与 `writable()` 硬交 `lab.FILES.keys()`，导致任何非演示仓直接拒绑/缺写权；`implement()` 仅能写单仓单文件；`tracking()` 写死 `"main"`；`files()` 强写 `/api/order` 与 `/` 且单仓时强行拼入另一仓模板；`optional_checks()` 写死检测 `status == "paid"` 与 `<output>paid</output>`；`lifecycle.manifest()` 硬编码 `lab.FILES`、`files["/"]` 与 `"/api/"` 过滤 | 全部改由项目注册表 `project_repositories` 驱动仓库集合与各仓 `target_branch`；`implement()` 升级为多文件变更集原子提交；`optional_checks()` 交由项目白名单命令执行器运行真实 lint/unit/build 检查；`lifecycle.manifest()` 泛化支持真实多文件与无预览模式快照；单仓项目绝不伪造或拼入第二仓 |
| **B-03** | `src/orchestrail_v2/api/pilot.py`：`remote` (L18–35)；`api/auth.py`：`me` (L184–201) & OIDC 校核 (L387)；`api/ledger.py`：`check_scope` (L38–47)；`api/simulation.py`：`inspect` (L50, L125) & `perform` (L373, L391)；`api/acceptance.py`：`repair` (L169–225) | `pilot.remote()` 硬断言 `w.project.id != "mall-core"` 返回 `422 REAL_DELIVERY_NOT_ENABLED`；**`auth.py:me()` 硬编码只查 `"mall-core"` 的 `DEVELOPER` 角色与 `enabled(mall-core)`，并将 `real_delivery_pilot_projects` 写死为 `["mall-core"]`**；`ledger.check_scope()` 与 `simulation.py` 多处写死目标分支 `"main"`；`acceptance.repair()` 写死演示翻页路径 `/api/order/{next_page}` | `pilot.remote()` 与 `auth.py:me()` 改为遍历当前组织下本人拥有 `DEVELOPER` 角色且满足 `real_delivery_allowed` 与实名映射的项目动态生成 `real_delivery_pilot_projects`（取消 `mall-core` 硬拦截）；目标分支统一读取各仓冻结的 `target_branch`；将演示复现逻辑隔离在 `sandbox_demo` 适配层 |
| **B-04** | `src/orchestrail_v2/api/outbox.py`：`_dispatch` (L253)；`api/ai_steps.py`：`prepare` (L90)；`ai/port.py`：`validate` (L164–185)；`api/execution.py`：`grant` (L105) & `return_handover` (L232)；`api/impacts.py` (L39, L98, L124)；`api/projections.py` (L24, L97)；`api/local_gitlab.py` (L34, L49) | 规划/改码上下文仅读 `lab.FILES[k]` 单文件；`ai/port.py:validate()` 硬禁止同仓多文件（`k in seen`），且对 `order-api` 强要求 JSON、对其他仓用禁用 `<script>`/`src=`/`href=` 的静态 HTML 正则（会拒杀一切真实业务源码）；`grant()`/`impacts.py` 硬交 `lab.FILES` 或硬查 `main`；`projections.py` 冲突默认路径写死 `lab.FILES[key]` 且跨业务影响写死“订单 `/api/order`” | 规划/改码上下文改为从真实只读 Worktree 采样目录树与受控文件切片；`CodeChangeOutput` 支持单仓多文件增改删及项目级安全策略校验（保留凭据/零字节/二进制注入拦截，解除 `order-api` 与 HTML 模板正则限制）；`grant()`/`impacts.py`/`projections.py` 统一改读项目仓库注册表与真实 Git diff 路径 |
| **B-05** | `src/orchestrail_v2/infra/gitlab.py`：`_LiveGitLabTransport.__init__` (L60–95)、`observer` (L111–114)、`GitLabPolicy.verify` (L227, L253, L256)、`LiveGitLab.prepare` (L318, L334)、`enabled` (L392)；`infra/gitlab_transition.py`（`634c1c6` 已合入） | `LiveGitLab` 硬锁 `https://`、`projects.keys() <= lab.FILES.keys()`、`project.id == "mall-core"`、`default_branch == "main"`，且 `prepare()` L334 硬断言远端仓库仅含 1 个文件名等于 `lab.FILES[key]`！`634c1c6` 合入的 `gitlab_transition.py` 已抽出可复用的 `GitLabPolicy` 与精确原点 `http://10.67.76.72:8888/crb/hospital_case_management` 只读核验（禁跳转/禁代理/禁演示账号/双独立机器人校验），但尚未接入通用项目注册表与写路径 | 将 `GitLabPolicy` + `gitlab_transition.py` 的受控单仓核验泛化为通用 `GenericGitLabAdapter`：支持任意 `1..N` 仓项目注册、任意合法 `target_branch`、真实多文件仓库克隆/拉取；默认强 HTTPS，仅对后端受控配置中显式登记精确 `host:port` 的内网项目放行受控 HTTP（禁跳转/禁代理/禁降级）；取消 `mall-core` 硬锁但保留 `DEMO` 禁用清单与 D2 写前实名/双 Bot 复核 |
| **B-06** | `src/orchestrail_v2/delivery/builtin_gitlab.py`：`__init__` (L38–49)、`fetch_main` (L84)、`_run_controlled_git_push` (L99–206) | 硬拒非 `https://` origin；`GIT_ALLOW_PROTOCOL` 仅允许 `"https"` 或 `"file"`；硬写 POSIX `#!/bin/sh` + `os.fchmod` 生成临时 `GIT_ASKPASS` 及 `GIT_CONFIG_GLOBAL=/dev/null`（Windows 无法运行）；`fetch_main()` 仅放行 `"main"` 或 `drill190.TARGETS` | 新增显式受控 HTTP 原点白名单参数（默认 `None` 即强 HTTPS，仅精确匹配 `http://<private-ip>:<port>` 且 `follow_redirects=False`、`trust_env=False`、`http.followRedirects=false`）；将 `GIT_ASKPASS` 升级为跨平台受控 Python/原生脚本封装并用 `os.devnull` 替代 `/dev/null`；`fetch_branch()` 泛化支持任意已核验目标分支 |
| **B-07** | `deploy/mn01/access/service.py` (L39–90, L115–135)、`injection.py` (L105–141)、`direct197.py` (L240–328)、`native197.py` (L218–296, L386) | `service.py` 初始化仅建 `mall-core` 与 `developer196`；`injection.py:gitlab()` 硬锁 `127.0.0.1:19443`、`{"order-api", "shop-web"}` 与 `developer196`；`direct197`/`native197` 硬锁双仓模板、`pending→paid` 校验与 macOS 专有 `/usr/bin/sandbox-exec` (L386) | 新增通用受控项目配置目录加载（`private/infra/projects/<project_id>/`），保持 `0700`/`0600` 权限检查与 `PrivateDict` 零子串脱敏；将 `direct197`/`native197` 退回为仅用于演示项目的可选模式，不再阻断通用真实业务项目运行 |
| **B-08** | `src/orchestrail_v2/node/registry.py` (L20–28)、`node/service.py` (L65)、`node/preview.py` (L19, L60–116)、`node/auth.py` (L29–42)、`node/state.py` (L16)、`api/errors.py` (L157, L163)、`api/evidence.py` (L49)、`infra/runtime.py` (L38–150) | `node/registry.py` 与 `node/service.py` 硬编码能力 `"order-api", "shop-web"`；`node/preview.py` 与 `api/evidence.py` 硬锁白名单路径 `PATHS = ("", "api/order", ...)` 仅服务静态字节；`node/auth.py` 依赖 Unix `os.getuid()`/`st_mode`；`node/state.py:16` 与 `api/errors.py:163` 对 `EGO_LITE_USER_TAKEOVER` 硬写 `retryable=True`，且 `errors.py:157` 仅对 `BLOCKS` 自动注入 `counts_against_fix_limit=False`；`infra/runtime.py` 硬编码 `unix:///var/run/docker.sock` 与静态 Python HTTP 容器 | 节点注册上报 `os_family`（`darwin`/`linux`/`windows`）、`supported_projects` 与动态能力；预览反代升级为受控同源反代；`node/state.py` 支持在隔离空间句柄失联/不可恢复时将 `EGO_LITE_USER_TAKEOVER` 显式标为 `retryable=False`；扩展 `api/errors.py` 使新增 7 码统一自动注入 `counts_against_fix_limit=False`（422 码 `retryable=False`、503 码 `retryable=True`）；`node/auth.py` 与 `runtime.py` 抽离跨平台权限与容器宿主抽象 |
| **B-09** | `src/orchestrail_v2/browser/playwright_runner.py` (L25, L39–71)、`browser/ego_lite.py` (L5, L10, L186–231)、`browser/scripts.py` (L1–86)、`api/test_activity.py` (L117–125, L226) | `playwright_runner.py` 写死 macOS Chrome 路径、禁 JS、拦全部子资源、硬查 `/api/order` 与 `<output>paid</output>`；`ego_lite.py` 强依赖 Unix `fcntl`/`pwd`（Windows 不可导入）、走极窄 `safe_page()` 静态标签白名单、写死 `OT:RESULT:(paid\|mismatch)`；`test_activity.py` L226 写死 `expected="paid"` 与演示双仓翻页检查 | 保留 `sandbox_demo` 校验策略作为演示兼容分支；为真实业务项目新增 `ProjectCheckPipeline`（白名单构建/单测/静态检查命令执行器）与可配置真实预览校验策略（允许同源 JS/CSS/API 资产加载，严禁跨外网出站；按用例配置校验真实预览 URL 与脱敏截图）；`ego_lite.py` 抽离跨平台文件锁与隔离账户校验 |

### 1.2 前端硬编码接缝与纳入修复的非阻塞文案缺陷审计表

| 编号 | 前端精确锚点（`frontend/src/` 已核实） | 现行硬编码 / 缺陷 | Wave R-3 改造要点 |
| --- | --- | --- | --- |
| **F-01** | `state/useWorkspaceData.ts`：`loadWorkspaceLists` (L69) | 硬编码调用 `apiClient.getProjectReadiness('mall-core')`，无法感知其他真实项目 | 优先调用增量端点 `GET /v2/projects` 获取当前用户有权访问的项目清单（兼容旧后端自动回退至 `'mall-core'`），支持项目切换并按选定 `project_id` 刷新就绪度与项目配置摘要 |
| **F-02** | `components/TaskBasicFieldsSection.tsx` (L59)、`views/useTaskComposerForm.ts` (L46, L108–114)、`views/TaskComposerView.tsx` (L89–97) | 项目下拉写死单一 `<option value="mall-core">`；默认 `projectId` 兜底 `'mall-core'`；演示模板硬写双仓合成验证文案；缺少展示所选项目 `1..N` 仓库结构（单仓只读锁定 vs 多仓展示拟改/联调仓） | 改为动态渲染项目下拉；选中项目后行内呈现「项目仓库拓扑与验证模式只读摘要」（单仓明确标注 `单仓项目 · 1 个仓库`，多仓列示 `N 个仓库`）；仅在显式演示标志开启时保留兼容模板 |
| **F-03** | `views/ProjectSpaceView.tsx` (L26, L67–104)、`components/AppTopbar.tsx` (L69) | `ProjectSpaceView` 兜底标题与 `AppTopbar.tsx:69` 面包屑均写死 `'核心商城项目'`；仓库表仅展示 `repo_key/target_branch/node/status`，无仓库远端脱敏地址、单/多仓拓扑、白名单构建/自测/预览命令摘要与平台标签 | 升级为通用项目空间与动态顶栏面包屑：支持多项目切换器、展示 `1..N` 仓库卡（脱敏 `origin/path`、默认分支、验证模式 `MANAGED_PREVIEW` / `HEADLESS_CHECKS_ONLY`）与新增「项目构建/自测白名单配置只读摘要」区 |
| **F-04** | `components/RepoWriteGrantsPanel.tsx` (L120–249) | 按多仓表格逐行勾选组织，单仓场景仍显得冗长，且缺少单仓与多仓的差异化文案提示 | 保留强确认（原因必填 + 显式提交按钮 + 绝不随确认方案自动授权），单仓时切换为紧凑单仓确认卡（预选唯一仓库并突出脱敏远端与目标分支防误触），多仓时保持逐仓勾选表格 |
| **F-05** | `components/AcceptanceWorkspacePanel.tsx` (L86, L149–203)、`components/RealDeliveryConfirmPanel.tsx` (L308–310；当前已 399 行)、`components/DeliveryPreflightPanel.tsx` | `AcceptanceWorkspacePanel.tsx:86` 映射 `ledgerRepos` 时硬编码 `target_branch: 'main'`（未读取仓库真实目标分支！）；无预览模式项目缺显式诚实态说明；`RealDeliveryConfirmPanel.tsx:308–310` 单仓交付按钮统称 `1 个仓库` | 改用服务端返回的真实 `target_branch`；当项目为 `HEADLESS_CHECKS_ONLY`（无预览模式）时，验收区 ① 号槽位诚实展示「无可视化预览 · 以构建/单测与脱敏日志为验收依据」（绝不伪造预览入口）；单仓确认按钮具名为真实仓名（并同步精简 `RealDeliveryConfirmPanel.tsx` 严守 `≤ 400` 行） |
| **F-06** | `components/BlockedDecisionPanel.tsx` (L118–130)、`components/BlockedBaselineBizPanels.tsx` (L39, L213–240；当前已 390 行)、`components/TaskImpactTriggerPanel.tsx` (L55, L135) | 兜底示例与 placeholder 硬写 `order-api`/`shop-web`/订单业务；单仓项目下仍展示 `ADD_REPO` 增补仓库入口 | 全部改为中性通用占位文案与服务端真实上下文驱动；当所选项目为单仓（无其他候选仓）时，在 `TaskImpactTriggerPanel` 禁用 `ADD_REPO` 并行内注明“当前项目为单仓结构”（同步控制 `BlockedBaselineBizPanels.tsx` `≤ 400` 行） |
| **F-07** | `components/AdminEmergencyTab.tsx` (L25, L56, L213)、`components/UnauthenticatedView.tsx` (L102) | 紧急停用 `scopeId` 三处写死 `'mall-core'`；`mn01` 登录页文案写死“仅用于 mall-core 双仓演示……真实交付已关闭” | 紧急停用默认选取动态项目列表首项；登录页范围提示改为由 `GET /v2/health` 脱敏范围摘要动态驱动，无硬编码双仓文案 |
| **F-08** | `components/TestRoundsSection.tsx` (L204–350；当前已 384 行) | 仅展示浏览器 AC 表格与截图抽屉，无项目自定义构建/自测命令步骤状态条与脱敏日志查看入口 | **拆分独立子组件 `CommandStepsStrip.tsx`（≤ 250 行）**挂入轮次卡片（防 `TestRoundsSection.tsx` 突破 400 行红线），展示命令步骤状态并按需懒加载 `CommandLogDrawer.tsx`（≤ 400 行）查看脱敏截断日志 |
| **F-09（缺陷修复）** | **`components/BrowserRunnerStatusStrip.tsx:106`** 与 **`components/EgoLiteTakeoverDrawer.tsx:180–183`（及 `:103`）** | **后端登记的非阻塞文案差异**：当 `lastBrowserError.code === 'EGO_LITE_USER_TAKEOVER'` 且 **`retryable === false`** 时，`BrowserRunnerStatusStrip.tsx:106` 按钮仍硬写 `'展开接管引导并交回续测'`，`EgoLiteTakeoverDrawer.tsx:180–183` 正文仍指引“完成后点击下方主按钮交回任务空间并从中断用例续测”，且 `:103` `canRetry` 未校验 `browserError.retryable !== false` | **一并纳入 Wave R-3 修复**：当 `retryable === false` 时，`BrowserRunnerStatusStrip` 按钮改示 **「保留现场并联系维护者（查看详情）」**，`EgoLiteTakeoverDrawer` 隐藏/禁用交回续测按钮并将正文切为 **「当前接管状态不可自动交回续测，请保留现场并联系维护者处理（本次未扣除 3 轮自动修复次数）」**，补齐专项 Vitest 单测防回归 |

---

## 2. 通用 `1..N` 真实业务项目架构设计（候选实现）

```mermaid
flowchart TB
  subgraph UI["前端 R3 效能工作台（Wave R-3 · <=400 行 / <500 kB）"]
    COMP["动态项目与 1..N 仓库提单\n单仓精简确认 / 多仓逐仓授权"]
    LOGS["构建/自测步骤日志抽屉\nEgo 不可重试保留现场引导"]
    ACC["单/多仓预检、交付台账与三合一验收\n（支持有预览 / 无预览双诚实态）"]
  end

  subgraph CP["控制面 API（Wave R-1 / R-2）"]
    REG["通用项目与 1..N 仓库注册表\nprojects + project_repositories\n（默认 SIMULATION · 显式 REAL）"]
    GGL["GenericGitLabAdapter\n默认强 HTTPS · 显式精确 host:port 内网 HTTP 白名单\n（禁跳转/禁代理/禁降级 + D2 双 Bot 实名写前复核）"]
    PG[("PostgreSQL 16\nSSOT · Outbox · 授权交集 · 3 轮修复账本")]
  end

  subgraph NODE["跨平台独立执行节点（macOS / Linux / Windows · Wave R-1）"]
    PATH["WorkspacePathOps & GitProcessRunner\nBare Mirror 缓存池 + 逐 Run 隔离 Worktree\n跨平台 GIT_ASKPASS + 路径穿越防线"]
    CMD["白名单构建/自测/预览命令执行器\nargv 白名单（禁 shell=True）· 环境净化\n超时/内存/日志截断 + 失败三分类"]
    PREV["受控预览代理（可选）\nMANAGED_PREVIEW | HEADLESS_CHECKS_ONLY"]
    BRW["BrowserRunnerPort\nPlaywright / Ego Lite（访问真实预览 URL）"]
  end

  subgraph REDACT["92+ 零子串脱敏与物理双桶防线"]
    BUCKETS["evidence-clean / evidence-quarantine\n脱敏命令日志 + 脱敏截图"]
  end

  UI --> CP
  CP <--> PG
  CP -->|"Temporal 定向队列"| NODE
  CP -->|"受控推送/MR/对账（无 Merge）"| GGL
  NODE --> PATH --> CMD
  CMD --> PREV --> BRW
  CMD --> BUCKETS
  BRW --> BUCKETS
```

### 2.1 Wave R-1：通用 `1..N` 项目注册、真实 Git 生命周期、命令执行器与跨平台节点抽象

1. **通用 `1..N` 项目与仓库注册表（SSOT，兼容单仓与多仓）**：
   - 在保持 `projects.repos_json` 既有读契约 100% 向后兼容的前提下，扩展结构化仓库元数据（支持独立关联表 `project_repositories` 或经严格 Pydantic 校验的扩展列，Alembic 迁移 `0007_generic_business_repos` 负责平滑回填既有 `mall-core` 数据）：
     - `repo_key`（项目内唯一标识，如 `hospital_case_management` 或 `order-api`）、`display_name`、`remote_origin`（脱敏原点，严禁含凭据）、`project_path`（如 `crb/hospital_case_management`）、`gitlab_project_id`、`default_target_branch`（不再硬编码 `"main"`）、`repo_role`（`MODIFIABLE` | `INTEGRATION_ONLY`）、`node_selector`（绑定执行节点或能力标签）、`workspace_kind`（`REAL_GIT` | `SANDBOX_TEMPLATE`）；
     - 项目级衍生只读属性：`repo_topology`（`SINGLE_REPO` 当可改仓=1 且总仓=1，否则 `MULTI_REPO`）、`preview_mode`（`MANAGED_PREVIEW` | `HEADLESS_CHECKS_ONLY`）、`command_profile_summary`（只读脱敏命令摘要）。
   - **首批真实单仓靶标不造假**：接入 `crb/hospital_case_management` 时（示例项目 ID `hospital-case-management`，仓库键 `hospital_case_management`）仅登记 1 条仓库记录（`repo_topology = "SINGLE_REPO"`），控制面、规划、写授权交集、审查、预检、交付与验收全程按 `1..N` 集合运算，**绝不伪造第二仓、绝不拼入 `sandbox_demo` 模板文件**。
   - **向后兼容 `mall-core`**：既有演示项目保留 `workspace_kind = "SANDBOX_TEMPLATE"`，离线单测、PG16 集成测试与前端 E2E 零破坏。

2. **真实 Git Clone / Bare Mirror / Worktree 生命周期与跨平台路径抽象（macOS / Linux / Windows）**：
   - **跨平台抽象模块 `src/orchestrail_v2/workspace/platform.py`**：
     - 统一封装路径规范化（`Path.resolve(strict=False)` + `is_relative_to()` 阻断 `..` 与符号链接/NTFS Junction 穿越）、跨平台空设备（`os.devnull` 替代 `/dev/null`）、跨平台私有目录/文件权限核验（POSIX 核验 `0700`/`0600` + `uid`；Windows 核验当前用户 SID ACL 禁 `Everyone`/`Users` 写入）、跨平台文件排他锁（POSIX `fcntl.flock` / Windows `msvcrt.locking` 带短退避重试，锁竞争超时统一映射为 `503 REAL_REPO_MIRROR_UNAVAILABLE`）、Windows 句柄占用时的 Worktree 延迟重试清理策略，以及跨平台容器宿主机端点（Linux/macOS `DOCKER_HOST` 受控白名单或 `/var/run/docker.sock`；Windows `npipe:////./pipe/docker_engine`）。
   - **Bare Mirror + 逐 Run 隔离 Linked Worktree（对应 [R3](#6-开工前待主人拍板的-4-项核心决策r1r4)）**：
     - 每个执行节点在其私有工作目录下按 `<root>/mirrors/<project_id>/<repo_key>.git` 维护受控只读裸镜像（只拉取登记目标分支，`--no-tags`、`core.hooksPath=<empty>`、`core.fsmonitor=false`、`protocol.file.allow=never` 阻断子模块本地文件窃取）；
     - 每次 `TaskRun` 在 `<root>/runs/<run_id>/<repo_key>` 从镜像创建独立 detached Worktree（`git worktree add --detach`），绝不在裸镜像直接改码，也绝不跨任务共享脏工作区；
     - 临时 `GIT_ASKPASS` 改为跨平台最小 Python 启动器（或 Windows `.cmd` + 受控内存环境变量），用完即删，零落盘 `.git/config` 凭据。
   - **多文件真实仓库改码与安全边界**：
     - 规划阶段按只读白名单索引真实仓库目录树与受控文件切片（忽略 `.git/`、`node_modules/`、`dist/`、二进制大文件与 `.env*` 凭据文件，遵守 Token 预算上限）；
     - 改码阶段支持同仓多文件变更（`CREATE` / `MODIFY` / `DELETE`），逐文件核验相对路径安全、禁止触碰 `.git/` 与符号链接、每次写盘前复核 `attempt_fence_token` 与逐仓写授权交集，失败时通过 `git reset --hard` + `git clean -fdx`（或独立快照回滚）原子回滚。

3. **项目白名单构建 / 自测 / 预览命令执行器与超时/资源护栏（对应 [R1](#6-开工前待主人拍板的-4-项核心决策r1r4)、[R2](#6-开工前待主人拍板的-4-项核心决策r1r4)）**：
   - **严格 `argv` 白名单与零 Shell 拼接**：每个项目在受控注册配置中声明固定步骤槽位：`install`（可选）、`build`、`unit_test`、`lint`（可选）、`preview_start`（仅 `MANAGED_PREVIEW`）与 `preview_healthcheck`；每条命令以固定 `argv` 数组定义，强制 `shell=False`、工作目录锁定在受控 Worktree 相对子路径、禁止注入任何用户输入或 AI 生成命令。
   - **环境净化与资源护栏**：
     - 子进程环境仅放行显式白名单变量（如 `PATH`、`LANG`、`NODE_ENV`、`JAVA_HOME`、`TMPDIR` 等），物理剥离 `ORCHESTRAIL_*`、`CLEAN_*`、`QUARANTINE_*`、`GITLAB_*`、`*_PROXY` 与全部密钥；
     - 单步默认超时与上限护栏（如 `build` 300s、`unit_test` 300s、`lint` 120s，可项目级收紧）、进程组强杀（POSIX `setsid` + `killpg` / Windows `JOB_OBJECT`）、输出字节截断（单步原始输出上限 2 MiB，落库前全量经 `ai/redaction.py` + 92+ 零子串脱敏扫描，命中敏感词即隔离并阻塞交付）。
   - **命令失败精确归因（严守 [V2-009](../decisions/open-decisions.md#v2-009) 3 轮自动修复计次）**：
     - `ENV_COMMAND_ERROR`（依赖源不可达、可执行工具缺失、磁盘不足、容器拉起失败、命令超时 `COMMAND_TIMEOUT`、越权拦截 `COMMAND_NOT_ALLOWED`）：归类 `ENV_INTERRUPTED`，**`counts_against_fix_limit = false`（绝不扣 3 轮修复次数）**；
     - `BUILD_COMPILE_FAILURE` / `TEST_ASSERTION_FAILURE` / `LINT_FAILURE`（真实编译报错、单测断言失败、静态检查违例）：归类 `FUNCTIONAL_FAILURE`，仅在进入 `FIX` 且 Agent 首次实际写盘改码时扣减 1 轮自动修复次数（同轮跨多仓仍仅扣 1 次）。
   - **真实预览 URL 与浏览器自测双形态**：
     - **`MANAGED_PREVIEW`**：执行节点通过白名单 `preview_start`（容器或受控本地非 Root 进程）在回环随机端口拉起预览并探测 `preview_healthcheck`，通过既有签名预览反代暴露同源 `/preview/{lease_id}/*`（取消固定 5 路径限制，改以同源剥离敏感头与防 SSRF 护栏转发静态资源与 API）；Playwright / Ego Lite 放开**同源** JS/CSS/API 请求（仍物理阻断非同源外网请求与跨站导航），按项目/用例验证真实页面并采脱敏截图；
     - **`HEADLESS_CHECKS_ONLY`**：项目显式声明无 Web 预览（或首阶段先跑构建 + 单测 + 静态检查），测试轮次基于白名单命令全部通过 + 脱敏日志核验推进独立审查与交付；前端在测试区与验收区诚实标注「无可视化预览模式」，绝不伪造假预览链接。

### 2.2 Wave R-2：通用真实 GitLab 交付适配器、内网受控 HTTP 与 92+ 防泄密红线

1. **吸收 `634c1c6` 并泛化为通用多项目 GitLab 适配器**：
   - 将 `src/orchestrail_v2/infra/gitlab_transition.py`（`634c1c6`）的严格核验模型与 `infra/gitlab.py` 的 `GitLabPolicy` 统一整合为 `GenericGitLabAdapter`（支持 `1..N` 仓项目，不限于 `mall-core` 或双仓）；
   - 每个真实项目独立配置：原点 `origin`、仓库列表 `repos[{repo_key, project_path, gitlab_project_id, target_branch, bot_user_id, delivery_token_id, observer_bot_id, observer_token_id}]`、实名人员映射 `users`（物理禁止 `DEMO` 清单账号与别名套用）；
   - 保留每次交付前与预检时的完整 D2 核验：
     - 交付机器人标准 Developer（30）、精确 scope `["api", "write_repository"]`、无 `granular_scopes`/自定义角色、未到期未撤销、非管理员；
     - 独立观察机器人 Maintainer（40）、仅 `["read_api"]`、与交付机器人和本人三者 ID 互不相同；
     - 目标分支受保护（`allow_force_push == false`、交付 Bot `can_push == false`、无通配或覆盖 `orchestrail/*` 的规则）；
     - 本人活跃、未锁定、非机器人、项目权限 ∈ `{30, 40, 50}` 且未过期。

2. **仅限显式配置精确 `host:port` 的内网受控 HTTP 选项**：
   - **默认安全基线不变**：`BuiltinGitLabDeliveryService` 与 `GenericGitLabAdapter` 默认强制 **`https://`**（校验证书链与企业 CA Bundle）；
   - **受控内网 HTTP 准入四把硬锁**（面向如 `http://10.67.76.72:8888/crb/hospital_case_management` 这类内网暂未配置 TLS 的真实 GitLab 实例）：
     1. 必须由管理员在后端受控配置文件中显式开启 `transport_policy = "CONTROLLED_INTRANET_HTTP"` 并绑定**精确 `http://<ip>:<port>`**（禁止域名通配、禁止公网 IP、禁止 `169.254.0.0/16` 链路本地与 IPv4 映射 IPv6 绕过，仅允许 RFC1918 私有段或回环地址，且 `port` 必填）；
     2. **严禁自动跳转**：HTTP 客户端强制 `follow_redirects=False`，Git CLI 强制 `-c http.followRedirects=false`，收到 `301/302/303/307/308` 直接阻断失败；
     3. **严禁环境代理与 Cookie 复用**：强制 `trust_env=False`，子进程物理清除 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/`NO_PROXY`，每个请求显式构造 `httpx.Request` 不跨请求共享 Cookie；
     4. **严禁静默协议降级**：配置为 HTTPS 的项目遇 TLS 错误只能失败，绝不降级到 HTTP；配置为受控 HTTP 的项目仅允许访问精确绑定的单个 `origin` 与 `project_path`，并在管理中心探针与项目摘要中显式标注 `受控内网 HTTP（已锁精确 host:port · 禁跳转/禁代理）`。

3. **默认 `SIMULATION` + 显式 `REAL` 准入与 `92+` 零子串脱敏红线**：
   - 任何新接入真实业务项目创建时默认 **`real_delivery_allowed = false`**、默认交付模式 **`SIMULATION`**（物理零远端写入，仅只读克隆与本地测试/审查）；
   - 仅当管理员显式启用 `real_delivery_allowed = true`、完成本人实名 GitLab 映射与双 Bot 凭据配置、且 `GenericGitLabAdapter.verify()` 全仓通过后，方允许提交与执行 `REAL` 交付；
   - 全部新增适配器、命令执行器、Git 进程封装、预检探针与诊断输出**必须经 `diagnostics.run_child` / `child_call` / `PrivateDict` / `private_requests` 包装**，纳入 `tests/test_secret_redaction*.py` 静态与行为防退化全仓扫描，确保 **0 字符凭据子串泄露**。

### 2.3 Wave R-3：前端动态 `1..N` 仓库体验、命令日志抽屉与 Ego 不可重试文案修复

- 完整按 [交互流程规范](../design/v2-generic-business-repo-ux-flows.md) 与 [增量界面规范](../design/v2-generic-business-repo-ui-spec.md) 实现：
  - 工作台/项目空间/提单页动态加载用户有权访问的项目清单与 `1..N` 仓库卡；
  - 单仓授权精简防呆卡 vs 多仓逐仓授权表；
  - 真实目标分支回显与无预览模式诚实态；
  - 懒加载「构建/自测命令步骤与脱敏日志抽屉」（`CommandLogDrawer.tsx`）；
  - **专项修复 `BrowserRunnerStatusStrip.tsx:106` 与 `EgoLiteTakeoverDrawer.tsx:180–183`（及 `:103`）**：`retryable === false` 时统一引导 **「保留现场并联系维护者」** 并隐藏/禁用交回续测按钮；
  - 严格维持 **单组件源码 ≤ 400 行** 与 **生产构建 0 条 >500 kB chunk 告警**。

---

## 3. 分波开发计划、目录边界与严格派发契约

### 3.1 分波拓扑

```mermaid
flowchart LR
  PLAN["规划文档已合入 main\n（9a3251f · 2026-12-30 R1–R4 已签核）"] --> WR1["Wave R-1（后端基建 · 首波并行）\n1..N 项目仓库注册表\n真实 Git Mirror/Worktree\n白名单命令执行器\n跨平台节点抽象"]
  PLAN --> WR3["Wave R-3（前端对齐 · 首波并行）\n动态 1..N 仓库提单/授权/验收\n命令日志抽屉\nEgo 不可重试文案修复"]
  WR1 --> WR2["Wave R-2（后端交付与安全 · 续接）\nGenericGitLabAdapter\n受控精确 host:port HTTP\n默认 SIMULATION / 显式 REAL\n92+ 脱敏红线扩展"]
  WR2 --> GATE["门禁 G-GBR\n619+ 后端 / 133+ 前端零回归\nOpenAPI 100% 兼容"]
  WR3 --> GATE
  GATE --> TARGET["三步走实测靶标（另行授权窗口）\nhttp://10.67.76.72:8888/crb/hospital_case_management"]
```

### 3.2 各波允许修改目录、复用基建与控频红线

| 波次 | 允许新增 / 修改路径 | 必须直接复用的现有基建 | 严禁触碰 / 拆包红线 |
| --- | --- | --- | --- |
| **Wave R-1** | `src/orchestrail_v2/workspace/**`（新建）、`src/orchestrail_v2/runner/**`（新建命令执行器）、`src/orchestrail_v2/persistence/models.py`、`migrations/versions/0007_generic_business_repos.py`、`src/orchestrail_v2/api/{lab,engine,lifecycle,tasks,outbox,ai_steps,execution,impacts,projections,test_activity,evidence,app,inputs,schemas,wave2_types,pilot_types,errors}.py`、`src/orchestrail_v2/ai/port.py`、`src/orchestrail_v2/node/{registry,service,preview,auth,routes,wire,state}.py`、`src/orchestrail_v2/browser/{playwright_runner,ego_lite,scripts,port}.py`、`src/orchestrail_v2/infra/runtime.py`、`tests/test_generic_repo_*.py`、`contracts/openapi.json` | `diagnostics.py`（`run_child`/`child_call`/`PrivateDict`）、`ai/redaction.py`（四重脱敏）、`api/control.py`（`Tx`/`fingerprint`/幂等与乐观锁）、`node/workflow.py`（`TaskRunWorkflow`） | 新建文件均 ≤ 500 行；不修改 `deploy/mn01/` 既有 G3 演练脚本；不破坏 `mall-core` 离线回归 |
| **Wave R-2** | `src/orchestrail_v2/infra/{gitlab,gitlab_transition,preflight}.py`、`src/orchestrail_v2/delivery/builtin_gitlab.py`、`src/orchestrail_v2/api/{auth,pilot,ledger,delivery_real,simulation,acceptance,local_gitlab}.py`、`deploy/mn01/access/{service,injection}.py`（仅新增通用项目受控加载入口，不改旧演示路径）、`tests/test_generic_gitlab_*.py`、`tests/test_secret_redaction*.py` | `infra/gitlab.py`（`GitLabPolicy`）、`infra/gitlab_transition.py`（`634c1c6` 受控 HTTP 核验规则）、`delivery/dry_run.py`（零写入适配器）、`tests/test_secret_redaction*.py`（92 项防泄露套件） | 严禁放宽默认 HTTPS 校验；严禁引入 Merge/Deploy 接口；严禁绕过 `private_requests()` 与 `PrivateDict` |
| **Wave R-3** | `frontend/src/api/{types,client,wave2Types,wave3Types,executionNodeTypes,errorCatalog}.ts`、`frontend/src/state/useWorkspaceData.ts`、`frontend/src/views/{TaskComposerView,useTaskComposerForm,ProjectSpaceView}.ts*`、`frontend/src/components/{AppTopbar,TaskBasicFieldsSection,RepoWriteGrantsPanel,AcceptanceWorkspacePanel,RealDeliveryConfirmPanel,BlockedDecisionPanel,BlockedBaselineBizPanels,TaskImpactTriggerPanel,AdminEmergencyTab,UnauthenticatedView,TestRoundsSection,BrowserRunnerStatusStrip,EgoLiteTakeoverDrawer}.tsx`、`frontend/src/components/{ProjectReposSummaryCard,CommandStepsStrip,CommandLogDrawer}.tsx`（新建）、`frontend/src/__tests__/genericBusinessRepo*.test.tsx` | `frontend/src/styles/tokens.css`（R3-03 视觉变量）、`GuardBanner.tsx`、`DeliveryLedger.tsx`、`EvidenceScreenshotDrawer.tsx`（抽屉焦点陷阱与 Esc 归还焦点范式）、`executionNodeTypes.ts`（白名单脱敏） | 单组件严格 **≤ 400 行**（`RealDeliveryConfirmPanel.tsx` 与 `BlockedBaselineBizPanels.tsx` 同步精简，`TestRoundsSection.tsx` 通过拆出 `CommandStepsStrip.tsx` 防超行）；`CommandLogDrawer` 必须 `React.lazy` 懒加载维持 **0 条 >500 kB chunk 告警**；不改动后端业务代码 |

**执行快规则（遵循 `oil-plan` 控频纪律）**：
1. 编码过程中仅跑目标文件级 lint/typecheck（如 `ruff check <file>` / `npx tsc --noEmit`），严禁每改数行空跑全量测试或反复冷构建；
2. 每波编码完成后先跑本波缩圈快测（失败最多修 3 轮并按根因归类批量修）；
3. 修复 `BrowserRunnerStatusStrip.tsx:106` 与 `EgoLiteTakeoverDrawer.tsx:180–183` 时，**先写失败单测复现 `retryable === false` 仍渲染“交回续测”文案，再修复并验证同一用例转绿**；
4. 全量后端 PG16 回归、前端 Vitest/E2E 与生产构建统一在合并门禁 `G-GBR` 运行一次并原样核验真实退出码。

---

## 4. 严格范围排除清单（本期不做）

1. **严禁引入 V2-4 后移 3 项**：不实现外部来源摘要主动刷新（[V2-096](../decisions/architecture-decisions.md#v2-096)）、不实现取消中保存重做草稿（[V2-056](../decisions/architecture-decisions.md#v2-056)）、不实现开发中改版逐项沿用旧改动（[V2-058](../decisions/architecture-decisions.md#v2-058)）。
2. **严禁自动合并与生产发布（[V2-019](../decisions/architecture-decisions.md#v2-019)）**：真实业务仓仅推送受测分支并创建/更新 MR，全栈不提供任何 Merge/Deploy API 或按钮。
3. **严禁伪造第二仓**：接入单仓 `hospital_case_management` 时，绝不构造虚构前端/后端伴生仓凑双仓。
4. **严禁放开无限制任意 Shell 执行**：不允许在提单表单、AI 响应或被改仓库未受审脚本中直接执行任意命令。
5. **严禁写入任何真实凭据或弱化脱敏防线**：规划、测试与示例数据全部使用合成占位值；严禁削减 `92+` 项零子串脱敏防再犯检查。
6. **不替旧 G3 人工现场核验放行**：`mn01` 既有门禁 G3 剩余 4 项人工现场缺证继续独立保留状态，不由本主线覆盖。

---

## 5. 四层验证矩阵与门禁验收标准（门禁 `G-GBR`）

| 验证层级 | 覆盖范围与核心不变量 | 建议验收命令（待实现阶段执行） | 退出标准（硬门禁） |
| --- | --- | --- | --- |
| **L0 静态、契约与安全红线** | Ruff 静态检查；TypeScript 严格类型检查；前端单组件 `≤ 400` 行与生产构建 `0` 条 `>500 kB` chunk 告警；OpenAPI 增量向后兼容核验（保留既有 `61` 路径 / `169` Schema / `7` 类 SSE / `49` 错误码零破坏性变更）；**`92+` 防泄密静态与行为防退化测试全覆盖新增模块** | `uv run ruff check src tests`；`uv run pytest tests/test_secret_redaction*.py`；`cd frontend && npx tsc --noEmit && npm run build` | 退出码均为 `0`；0 凭据子串泄露；0 条 >500 kB 告警；新增组件均 ≤ 400 行 |
| **L1 单元与跨平台隔离测试** | 单仓（`1` 仓）与多仓（`2..3` 仓）全流程状态机；真实 Bare Mirror + Linked Worktree 隔离、路径穿越/符号链接拦截与原子回滚；白名单命令执行器超时/进程组强杀/输出截断/脱敏隔离与 `ENV_COMMAND_ERROR`（0 扣次）vs `TEST_ASSERTION_FAILURE`（进 FIX 扣 1 次）精确分类；`GenericGitLabAdapter` 受控精确 `host:port` HTTP 正向与 8 类负向测试（禁 `301/302/303/307/308` 跳转/禁代理/禁公网 IP/禁 `169.254.0.0/16` 链路本地与 IPv4 映射 IPv6/禁通配/禁降级/禁 `DEMO` 账号/禁非白名单端口）；macOS/Linux/Windows 路径、锁重试与 `GIT_ASKPASS` 平台单测；前端 `retryable === false` 不可重试文案先失败后转绿单测 | `uv run pytest tests/test_generic_repo_*.py tests/test_generic_gitlab_*.py`；`cd frontend && npx vitest run src/__tests__/genericBusinessRepo*.test.tsx` | 100% 通过、0 跳过；所有负向安全用例精确拦截 |
| **L2 全量离线与 PG 16.16 集成回归** | 兼容 `8f80041`（`541`）+ `634c1c6`（`78`）并叠加 Wave R-1 / R-2 / R-3 与 Wave M-1 / M-2 及 R2 返修全量用例（含原生 PG 16.16 集群、Alembic `0001`~`0008_delivery_target_branch` 升/降/回升复验及 `274/274` 防泄密检查）；前端 Vitest + 契约 E2E + 合并真后端 Live E2E（含 `1440×900` 与 `390×844` 双视口与键盘 A11y） | 后端全量 `pytest`（标准 `umask 0022` 含原生 PG 16.16）；前端 `npm test` + Playwright E2E | **2026-12-31 门禁 `G-GBR`（`3e24d6d`）与门禁 `G-MN01` R2 `GO`（`84eb315e`）均已全绿合入**：最新基线标准 `umask 0022` 原生 PG 16.16 后端 **1,187/1,187**（0 跳过，含 **274/274** 防泄密）；OpenAPI **0 diff**（**63 路径 / 183 Schema / 56 错误码 / 7 类 SSE**）；前端构建 **0 条 >500 kB 告警**、Vitest **23 文件 / 156 用例**、契约 E2E **23/23**、合并真后端 Live E2E **6/6** 且 **0 `console.error`** |
| **L3 首批真实单仓受控实测（另行获准窗口）** | 按 2026-12-30 已签核的 [R4](#6-开工前待主人拍板的-4-项核心决策r1r4) 三步走节奏与 2026-12-31 事项 214 签核，通过 [M1.md](../../deploy/mn01/access/M1.md) 与 [M2.md](../../deploy/mn01/access/M2.md) 受控工具筹备 `mn01` 升级与首个业务仓 `http://10.67.76.72:8888/crb/hospital_case_management` 只读及模拟试点：待主人本机备齐凭据与维护窗口后依次实测：① 只读核验 `step1` 通过；② 对齐最新 `main` 打包并执行 `mn01` 停写升级/独立 PG 16.16 实还原演练，默认 `SIMULATION` 模拟交付跑通单仓全流程（真实克隆 + 白名单构建/自测 + 独立审查，外部写入 = 0）；③ 确认稳定后再经主人显式切换 `REAL` 执行单仓受控推送与 MR 核实（零自动合并） | 独立受控工具 `m1.py` / `m2.py`（凭据仅本机控制台 `0700`/`0600` 私有文件隐秘录入） | **当前尚未切换 `mn01` `28443`（仍维持 `0aa0c0e / DB 0005 / SIMULATION`）**，[m1_release.py](../../deploy/mn01/access/m1_release.py) 发布目标锚点暂保持 `de8d909` 待正式升级窗口对齐最新 `main` 打包，Ego 真机绑定独立留在事项 215 并行推进；实测未执行前诚实标注「未验证」；严守 `V2-038` 四条红线（越权写入、重复外写、失效批准生效、关键证据泄露均为 0） |

---

<a id="6-开工前待主人拍板的-4-项核心决策r1r4"></a>

## 6. 通用单仓/多仓真实业务项目前置核心决策（R1–R4 · 2026-12-30 主人已正式签核）

> **2026-12-30 主人正式签核结论（R1–R4 全部锁定推荐方案 A，授权立即合入规划文档并行开工 Wave R-1 后端与 Wave R-3 前端首波开发）**：
> - **R1（2026-12-30 已签核 · 方案 A）**：以控制面项目白名单配置为构建/测试/预览命令唯一来源（SSOT），严格限定允许命令、超时与资源上限，拒绝执行仓库内未经审核的任意脚本；
> - **R2（2026-12-30 已签核 · 方案 A）**：支持双模式按项目切换——托管预览服务（`MANAGED_PREVIEW`）与纯无头构建自测模式（`HEADLESS_CHECKS_ONLY`）；
> - **R3（2026-12-30 已签核 · 方案 A）**：各执行节点本地维护只读裸镜像仓库（Bare Mirror），每次任务派生独立隔离工作树（Linked Worktree）并统一跨 macOS/Linux/Windows 路径协议；
> - **R4（2026-12-30 已签核 · 方案 A）**：首批单仓 `crb/hospital_case_management` 采用三步走（只读核验通过 → 默认模拟交付跑通单仓全流程 → 确认稳定后再显式切真实合并请求），授权立即合入规划文档（本地 `main` 合并基线 `9a3251f`）并**并行开工 Wave R-1 后端与 Wave R-3 前端首波开发**（Wave R-2 续接 Wave R-1 后汇合门禁 `G-GBR`）。

以下保留 R1–R4 原方案对比明细并标注最终签核状态：

### 决策 R1：真实业务项目构建与自测命令的配置来源与白名单边界

| 选项 | 做法说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-30 主人已签核锁定）** | **控制面受控项目注册配置作为唯一来源（SSOT）**：仅允许具备项目配置权限的管理员在控制面登记预审 `argv` 白名单模板（如 `["mvn", "test", "-B"]`、`["npm", "run", "build"]`），严格限定允许命令、超时与资源上限，拒绝执行仓库内未经审核的任意脚本或 AI 动态生成的命令 | 彻底阻断“AI/恶意 PR 改写仓库内构建脚本即实现任意代码执行”的供应链风险；命令模板可审计、可按项目版本冻结 | 业务项目新增构建步骤时需由管理员在项目配置中更新白名单 |
| **方案 B（未采纳）** | 允许读取仓库内 `.orchestrail.yml` 声明命令，但要求绑定目标分支基线哈希且每次变更须人工二次签批 | 研发可在仓库内随代码维护构建脚本 | 增加审批链路与解析攻击面，首次接入复杂度更高 |

### 决策 R2：真实业务仓预览服务的运行形态

| 选项 | 做法说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-30 主人已签核锁定）** | **按项目显式声明双模式切换**：支持托管预览服务（`MANAGED_PREVIEW`，由项目白名单 `preview_start` 拉起受控容器/本地预览，并通过同源签名反代供 Playwright/Ego Lite 与本人验收访问真实 URL），同时支持纯无头构建自测模式（`HEADLESS_CHECKS_ONLY`，仅跑构建 + 单测 + 静态检查先过交付，界面诚实标明「无可视化预览」） | 既不卡死首批单仓（如 `hospital_case_management` 若首期缺完整联调数据库依赖可先以无预览构建/单测闭环），又为具备前端/完整容器预览的项目原生提供真 URL 浏览器自测与三合一验收 | 需在验收界面清晰区分有预览与无预览两态，防止误判“已人工试用页面” |
| **方案 B（未采纳）** | 强制所有真实业务仓必须配置可运行预览环境方可进入测试与交付 | 所有交付均具备统一可视化预览 | 首批真实业务仓若依赖复杂内网数据库/中间件，接入周期会显著拉长 |

### 决策 R3：跨平台执行节点（`mn01` 过渡 → Linux / Windows）的 Git 克隆镜像与工作树存储策略

| 选项 | 做法说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-30 主人已签核锁定）** | **节点本地共享只读 Bare Mirror + 逐任务隔离 Linked Worktree**：各执行节点本地私有目录按 `project_id/repo_key` 维护只读裸镜像（带跨平台文件锁互斥 `fetch`），每次任务派生独立隔离工作树（`git worktree add --detach`）并在 24h 租约或结案后自动清理；统一经 `WorkspacePathOps` 屏蔽 macOS/Linux/Windows 路径与权限协议差异 | 大中型真实业务仓克隆极快、省磁盘、支持同节点多任务并发隔离，且一套逻辑平滑覆盖 `mn01`（macOS）→ 正式 Linux / Windows 执行节点 | 需实现裸镜像并发拉取锁与定期 `git worktree prune` / `gc` 清理 |
| **方案 B（未采纳）** | 每次 Run 从远端独立浅克隆（`git clone --depth=1`）至临时目录，结束即删 | 实现更简单，无共享镜像锁 | 多轮任务/大仓重复拉取耗时长、带宽占用高，且浅克隆在历史对比/三方合并时易受限 |

### 决策 R4：首批 `hospital_case_management` 单仓接入时的默认交付与验证节奏

| 选项 | 做法说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-30 主人已签核锁定）** | **三步走渐进受控放行 + 授权首波并行开工**：① 首批单仓 `crb/hospital_case_management` 先完成只读核验通过（含 `634c1c6` 双 Bot、实名映射与精确 `http://10.67.76.72:8888` 只读预检）；② 默认模拟交付（`SIMULATION`，`real_delivery_allowed = false`）跑通单仓全流程（真实只读克隆 + 白名单构建/自测 + 独立审查 + 零远端写入）；③ 确认稳定后再由主人显式切换真实合并请求交付（`REAL`，严禁自动合并）；同步授权立即合入规划文档并**并行开工 Wave R-1 后端与 Wave R-3 前端首波开发** | 最大限度守住 `V2-038` 四条止损红线，先验执行链再开真实远端写入，零误推风险；前后端按冻结契约并行提速 | 需一次显式切换开关动作才能从模拟验证进入首单真实 MR |
| **方案 B（未采纳）** | 接入即同步开启 `REAL` 交付，首单直接推送真实业务分支并建 MR | 少一次模式切换 | 若构建/自测/AI 改码尚在磨合期，易在真实业务仓产生无效试验 MR |

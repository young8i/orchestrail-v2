# Orchestrail V2 全栈 Node 项目与 Ego Lite 自动化测试实施计划

**版本**　v1.0（`oil-plan` 规格定稿 · 待 F1–F4 拍板 · 基于本地 `main` 基线 `17c7993`） · 更新于 2026-12-29  
**关联文档**　[实施状态](../../IMPLEMENTATION_STATE.md) · [文档目录](../README.md) · [产品决策](../decisions/architecture-decisions.md) · [自动化测试与验收需求](../product/orchestrail-v2-automated-testing.md) · [首版功能清单](../product/orchestrail-v2-feature-list.md) · [技术架构评审](../decisions/open-decisions.md) · [真实 AI 执行器实施计划](v2-real-ai-executor-plan.md) · [V2-3 试点实施计划](v2-3-pilot-delivery-plan.md) · [全栈 Node 与 Ego Lite 交互流程](../design/v2-fullstack-node-egolite-ux-flows.md) · [全栈 Node 与 Ego Lite 增量界面规范](../design/v2-fullstack-node-egolite-ui-spec.md) · [全栈 Node 与 Ego Lite API 契约](../architecture/api-contract-v2-fullstack-egolite.md)

> **要求边界与基线声明**：
> 1. **已确认产品要求**：[V2-102](../decisions/architecture-decisions.md#v2-102)（单人负责到验收）、[F-21](../product/orchestrail-v2-feature-list.md)（执行节点隔离工作空间启动前后端服务 + Agent 通过 Ego Lite 技能驱动 Ego 浏览器逐条执行已确认用例）、[V2-004](../decisions/open-decisions.md#v2-004)（逐仓写授权交集）、[V2-005](../decisions/open-decisions.md#v2-005)（`attempt_fence_token` 停写栅栏）、[V2-069](../decisions/architecture-decisions.md#v2-069)–[V2-072](../decisions/architecture-decisions.md#v2-072)（测试结果三分类与 3 轮跨仓自动修复精确计次）、[V2-089](../decisions/architecture-decisions.md#v2-089) 与 D4（24h 验收服务独立时钟与按原受测版本重启，不可还原则阻塞）、[V2-032](../decisions/architecture-decisions.md#v2-032)–[V2-034](../decisions/architecture-decisions.md#v2-034) / [V2-100](../decisions/architecture-decisions.md#v2-100)（自动脱敏与双桶隔离）及 [V2-038](../decisions/architecture-decisions.md#v2-038)（四条止损红线）。
> 2. **候选工程实现与待拍板项**：本文提出的 `WorkspaceAdapter`、`FullstackRuntimePort`、独立预览源网关、`BrowserRunnerPort`（`ego_lite` / `playwright_ci` / `deterministic_stub`）及人机双视图 `executable_steps` 均属**候选技术方案**，须经[第 5 节 F1–F4 决策](#5-开工前待主人拍板的-4-项核心决策f1f4)拍板后方可开工。
> 3. **与既有基线及门禁 G3 的边界**：截至本地 `main`（`17c7993`），既有回归为后端 **321/321**（含 PG 16.16）与前端 **112/112**，且默认 `deterministic` + `data-only` 模式必须保持 **100% 向后兼容、离线 CI 0 跳过**；本计划**不修改** `mn01` 门禁 G3 剩余 4 项人工现场核验状态（G3 仍维持暂不放行，待主人另行补证）。

---

## 1. 阶段定位、只读代码接缝审计结论与外部可见变化

### 1.1 基于 `main`（`17c7993`）的只读代码接缝审计结论

截至 `17c7993`，Orchestrail V2 已跑通控制面、PG 16、真实 AI 执行器（含 `mn01` 真实 Engineer CLI 模拟交付闭环）与 V2-3 交付验收状态机，但**底层代码工作区、测试服务启动、受测预览与浏览器自动化仍停留在“双文件静态数据演示模板”**。对当前仓库源码逐文件只读审计发现以下 10 处精确代码接缝与阻塞瓶颈：

| 链路环节 | 仓库精确锚点（`17c7993` 已核实） | 现有实现瓶颈（静态双文件假设） | 升级为全栈 Node + Ego Lite 的改造要点 |
| --- | --- | --- | --- |
| **1. 仓库与文件白名单** | `src/orchestrail_v2/api/lab.py` (`FILES = {"order-api": "order.json", "shop-web": "index.html"}`, `tree`, `prepare`, `write_proposal`) | 硬编码 2 仓、每仓仅 1 个静态文件；`write_proposal` 仅截断覆盖单个固定文件，不支持多文件、子目录或新增/删除文件 | 引入 `WorkspaceAdapter` + `ProjectRuntimeManifest`（`data_only_static` 与 `fullstack_node` 双画像共存），支持受控多文件白名单目录（如 `src/**`, `package.json`, `tests/**`），逐文件坚持 `O_NOFOLLOW`、`st_nlink == 1` 与防路径穿越校验 |
| **2. 节点能力与写授权交集** | `src/orchestrail_v2/api/engine.py` (`CAPS`, `bind`, `writable`)、`api/execution.py` (`grant`, `return_handover`)、`infra/gitlab.py` (`LiveGitLab.__init__`, `prepare`) | `CAPS`、`bind`、`writable`、`grant` 均硬编码交集 `lab.FILES.keys()`；`return_handover` 冲突路径拼接 `lab.FILES[k]`；`LiveGitLab.prepare` 断言 `ls-tree` 只有单文件 | 将 `lab.FILES.keys()` 解耦为项目注册仓库集合 + 节点声明能力（`node_runtime`、`fullstack_build`、`ego_lite`、`preview_isolation`）；保留 `RepoWriteGrantRow(revision_id)` ∩ 确认仓 ∩ 外部写权交集不变；人工交还冲突按真实 `git diff --name-only` 逐文件列示 |
| **3. AI 规划/改码上下文与输出校验** | `src/orchestrail_v2/api/outbox.py` (`_dispatch`)、`api/ai_steps.py` (`prepare`, `apply`)、`ai/port.py` (`Patch`, `validate`)、`ai/drivers/live.py`、`ai/drivers/engineer.py` | `outbox.py` 与 `ai_steps.py` 仅读取单文件文本；`ai_steps.py:117` 按 `{f["repo_key"]: f["content"]}` 折叠导致同仓多文件相互覆盖；`ai/port.py:165` 禁止 `<script>`/`src=`/`href=`/`style`/`svg`；`max_tokens=4096` 与单文件 64KB 限制多文件输出 | 保留 `data_only_static` 既有严格正则不变；对 `fullstack_node` 画像改用多文件清单 `dict[repo_key, dict[rel_path, content]]` 与 `op: upsert|delete` 受控补丁（单仓文件数与字节数受配额保护），支持受控源码语法，同时禁止修改锁文件之外的逃逸路径、`.git/`、符号链接与构建钩子脚本；按角色支持有界扩大 `max_tokens` 与分仓受控改码 |
| **4. 静态交付文件投影与可选检查** | `src/orchestrail_v2/api/engine.py` (`files`, `optional_checks`) | `files()` 仅 `git show` 两个文件并拼装 `{"/api/order", "/"}`；`optional_checks()` 用正则查 `order.json == {"status":"paid"}` 与 `"<output>paid</output>"` | 在 `fullstack_node` 画像下，可选检查（`lint`、`unit_test`、`contract_check`）映射为隔离工作区内的受控命令白名单（如 `npm run lint`、`npm test`、`npm run typecheck`，离线无外网、超时封顶、零凭据环境），与既有 `data_only_static` 分流 |
| **5. 测试服务启动与容器运行态** | `src/orchestrail_v2/api/lab.py` (`serve`)、`src/orchestrail_v2/infra/runtime.py` (`DockerRuntimeAdapter`, `SERVER`) | `serve()` 仅提供静态双路由 Python HTTP 服务；`DockerRuntimeAdapter` 硬编码 `--memory 96m`、`--pids-limit 32`、`/data:noexec,size=8m`，仅回显 base64 静态文件 | 新增 `FullstackRuntimePort`（容器隔离主实现 + 受控本地沙箱回退）：按 `ProjectRuntimeManifest` 隔离构建前后端（`npm ci --ignore-scripts` 离线缓存 + `npm run build`），在独立容器网络启动 Node 后端 API + 前端服务与隔离测试数据，配合理资源上限（如内存 `512m`、PIDs `128`、只读根文件系统 + 受控 `/tmp`）并执行健康检查探活 |
| **6. 验收预览反代与同源 XSS 风险** | `src/orchestrail_v2/api/evidence.py` (`preview`, `HEADERS`) | `/preview/{lease_id}/{path:path}` 硬编码只允许 5 个静态 `GET` 路径，且与控制面**同源**并强制 `CSP: default-src 'none'; sandbox` 禁用全部 JS | **关键安全接缝**：真实全栈 Node 前端必须执行 JS 并发起 `GET/POST/PUT/PATCH/DELETE` API 调用；若在控制面同源放开 CSP，受测应用 JS 可窃取控制面会话 Cookie 或调用 `/v2/*`。方案设计采用**独立预览源（Dedicated Preview Origin）+ 短效本人交换码换独立源 `HttpOnly; SameSite=Strict` 预览 Cookie**，实现与控制面 Cookie/Origin 物理隔离（见 [F2](#5-开工前待主人拍板的-4-项核心决策f1f4)） |
| **7. 24h 原版本快照与重启还原** | `src/orchestrail_v2/api/lifecycle.py` (`manifest`, `restore`, `provision`) | `manifest()` 仅哈希两文件字节与 Python `SERVER` 字符串；重启仅重新挂载静态字节 | `snapshot_manifest_ref` 扩展记录 `commits` + `lockfile_digests` + `build_artifact_digests` + `runtime_image_digest` + `env_config_digest` + `seed_data_digest`；24h 停服后严格按原快照还原容器与种子数据，任何一项缺失或依赖共享外部测试库则仍按 D4 / [V2-089](../decisions/architecture-decisions.md#v2-089) 返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE` |
| **8. Ego Lite 浏览器自动化测试** | `src/orchestrail_v2/api/lab.py` (`probe`, `ego_probe`)、`api/test_activity.py` (`test_step`) | 默认跑 Playwright 且 `java_script_enabled=False`；`ego_probe()` 拒收一切非静态模板 HTML，硬编码只读 `<output>`；`test_activity.py` 完全忽略 `plan.snapshot["testcases"]`，全捕获异常统记 `ENV_INTERRUPTED` | 新增 `BrowserRunnerPort`（`ego_lite` / `playwright_ci` / `deterministic_stub`）：按 `plan.snapshot["testcases"]`（及可选 `executable_steps`）逐条在 Ego Lite 执行多步导航、点击、填写、等待、DOM/API 断言与关键步骤截图；精准区分构建/单测/功能失败、环境/浏览器/用户接管中断与缺证/隔离 |
| **9. 基础设施就绪度探针** | `src/orchestrail_v2/infra/preflight.py` (`PROBES`, `InfraComponents`)、`frontend/src/api/infraReadiness.ts`、`AdminInfraReadinessPanel.tsx` | 当前仅 6 项管理面探针（`gitlab`/`docker`/`minio`/`temporal`/`oidc`/`ai_executor`），无法反映 Node 运行时工具链与 Ego Lite 可用状态 | 增量扩展 `node_runtime`（Node/npm 版本与离线缓存就绪度）与 `ego_lite`（`ego-browser` CLI/版本与可执行探针，零接触用户标签页）两项只读脱敏探针，旧 6 项客户端 100% 兼容 |
| **10. 前端测试证据与用例编辑器** | `frontend/src/components/TestRoundsSection.tsx`、`PlanAndTestcaseEditor.tsx`、`TestcaseCardItem.tsx`、`AcceptanceLeaseCard.tsx`、`views/TaskComposerView.tsx` | 仅展示文本 `expected`/`actual` 与截图份数，无构建/启服/Ego Lite 实时阶段、无步骤级脱敏截图查看器、无用户接管恢复态、`TaskComposerView` 含 `mn01Demo` 硬编码演示锁 | 保持既有组件骨架与 `DESIGN.md`（v0.1）视觉语法，增量补齐全栈构建与 Ego Lite 过程条、步骤级脱敏截图抽屉、6 类全栈/Ego Lite 恢复横幅、独立预览源安全入口及管理中心 8 项探针行 |

### 1.2 `ego-browser`（Ego Lite v2.3.1）实查规范与工程接入硬约束

经只读查阅本机 `ego-browser` 技能规范（`SKILL.md` v2.3.1 与 `ego-browser skill` 输出指南），将以下 **8 条平台原生约束**直接编码为 `EgoLiteBrowserRunner` 的硬门禁，严禁违背：

1. **绝非 Playwright API**：`ego-browser nodejs` 仅支持其自有小而精的 API（`createTaskSpace` / `useTaskSpace` / `claimTaskSpace` / `takeOverTaskSpace` / `listTaskSpaces`、`task.page(label)` / `task.pages()` / `task.tabs()` / `task.handOff()` / `task.finish({ keep })`、`page.goto` / `page.snapshot` / `page.click` / `page.fill` / `page.selectOption` / `page.waitForSelector` / `page.waitForURL` / `page.waitForFunction` / `page.evaluate` / `page.fetch` / `page.screenshot` / `page.cdp`）。**严禁生成或调用** `locator()`、`getByRole()`、`context()`、`expect()`、`route()` 或 `waitForTimeout()`；且注意 `task.page(label)` 返回句柄恒为 truthy，不得用于存在性判断。
2. **选择器受限子集**：仅允许使用快照引用（`@ref`）、`css=...`（支持 `:has-text("...")` / `:text-is("...")`，不可放入 `:not()` / `:is()` / 逗号列表）、`role:<role>[name="..."]`、`text=...`、`href:`、`xpath=...` 与尾部 `>> nth=N`。编译 `executable_steps` 时须做白名单语法校验，非法选择器在执行前以 `422 EXECUTABLE_STEPS_INVALID` 拦截。
3. **无 Shell 环境变量继承 & 绝对路径强制**：`ego-browser nodejs` 脚本以 ES Module 运行，**不继承父进程环境变量**且不在 shell 当前工作目录执行。所有受测预览 URL、脱敏步骤输入与截图落盘路径均须以受控 JSON 字面量或专用只读临时文件绝对路径注入脚本（严禁注入 API Key、GitLab Token、DB 密码或控制面 Cookie）。
4. **单轮单一空间与强制收尾**：每轮测试使用唯一隔离 TaskSpace 名称（如 `orchestrail-<run_id>-r<round_no>`），复用 `p1` 标签页跳转，最多不超过 5 个标签页；无论测试通过或功能失败，结束后必须发起独立收尾轮次调用 `await task.finish({ keep: [] })` 关闭自动化创建的标签页（**例外**：发生用户接管 `user_control` 或未预期运行时中断时不得强行 `finish` 销毁现场）。
5. **严禁触碰用户个人标签页与全局存储**：若尾行状态输出中某页带 `(user)` 标记（`openedBy: "unknown"`），**严禁关闭或干扰**；严禁自动执行全局清理 Cookie / Cache / Storage（遵守 `references/clearing-state.md` 边界），测试数据隔离优先依赖独立预览源 + 专用自动化 Profile（或独立端口源 `origin`）。
6. **用户接管（`user_control`）即刻停手不盲重试**：当尾行状态或空间归属报告 `user_control` / `agentDelegatedToUser` 时，Runner 立即停止脚本执行，上报 `EGO_LITE_USER_TAKEOVER`（归类 `ENV_INTERRUPTED`，**不自动重试、不扣 3 轮自动修复次数**），待用户处理完毕并在界面显式点击“交回并续测”后通过 `takeOverTaskSpace` 恢复。
7. **CLI 阻断不静默回退**：若 `ego-browser nodejs` 返回 `Failed to start ego lite`、`Failed to connect` 或沙箱/权限错误，严格按 `SKILL.md` 与诚实边界上报 `503 EGO_LITE_UNAVAILABLE`（归类 `ENV_INTERRUPTED`，引导核查 Ego Lite 守护进程或 MCP 接入），**严禁静默切换为 Playwright、内置浏览器或 Computer Use 冒充 Ego Lite 通过**。
8. **CDP 调试与防泄漏边界**：调用 `page.cdp()` 时严禁传 `sessionId` 参数；仅在显式开启脱敏控制台采集时先调 `egoAutomated.disable` 再启 `Runtime.enable`，且所有采集到的 DOM 文本、网络响应与控制台消息均须先经脱敏扫描后再入库，绝不把原始页面载荷写入时间线或审计表。

### 1.3 外部可见变化（前后对比）

| 维度 | 当前现状（基线 `17c7993`） | 接入全栈 Node + Ego Lite 后用户可见变化 |
| --- | --- | --- |
| **可改代码与运行应用** | 仅支持 `order.json` + `index.html` 两个静态文件，禁用全部 JS/CSS | 支持真实全栈 Node 双仓/多文件项目（后端 API + 前端 SPA/交互页面），在隔离环境中真实编译、启服、跑单测与联调 |
| **浏览器自动化测试** | 默认无 JS Playwright 读单个 `<output>`，忽略用户确认的多条测试步骤 | 按本人确认的测试用例通过真实 Ego Lite（`ego-browser` v2.3.1）逐条操作页面与接口，产出每步实际结果与脱敏关键步骤截图 |
| **测试过程与故障分流** | 仅显示粗粒度 `TEST` 与整轮状态；异常笼统归为 `ENV_INTERRUPTED` | 清晰展示 `构建 → 启服探活 → Ego Lite 执行 → 脱敏入库` 进度；精准区分构建/功能失败（进入修复）、服务/浏览器/用户接管中断（不扣次）与缺证隔离（不扣次） |
| **本人三合一验收预览** | 同源静态只读页面，无法交互点击或提交表单 | 在与控制面 Cookie/Origin 物理隔离的独立预览源中亲自交互试用完整前后端功能，并保持 24h 独立时钟与原版本快照重启 |
| **管理中心运维探针** | 6 项基础设施探针 | 扩展至 8 项脱敏探针（新增 `node_runtime` 与 `ego_lite`），管理员一眼确认节点构建链与 Ego Lite 就绪度 |

> **V1 复用参考核对（按 [v1-reuse-map.md](../references/v1-reuse-map.md) 规则）**：参考 V1 固定提交 `e450d1ce9235c5ecd7eb1efe1c78c3a41a8de0ef` 中容器化执行沙箱与只读检查隔离思路；因 V1 未落地 Ego Lite 驱动与独立预览源短效交换鉴权，本阶段所有 `FullstackRuntimePort`、`BrowserRunnerPort` 与 `PreviewOriginGateway` 均在 V2 架构下全新抽象并受 V2 的 `Task → TaskRevision → Run`、停写栅栏与双桶脱敏约束。

---

## 2. 全栈 Node 执行与 Ego Lite 自动化测试架构设计（候选实现）

```mermaid
flowchart TB
  subgraph CP["V2 控制面与受控闸门（PostgreSQL 16 + Temporal / Local Worker）"]
    PLAN["只读规划 PLANNER\n生成方案 + 人类步骤 + 可选 executable_steps"]
    CONF["本人确认（V2-042 / V2-046）\n方案 + 用例 + 仓库写授权交集"]
    CODE["受控改码 CODER\n多文件补丁 + attempt_fence_token 三次复核"]
    REV["独立只读审查 REVIEWER\n全量多文件 diff + 人工改动 + 脱敏测试报告"]
    ACC["三合一验收（V2-010 / V2-089）\n独立预览源 + 脱敏报告 + 必要 MR"]
  end

  subgraph NODE["执行节点受控运行时（src/orchestrail_v2/runtime/ & browser/）"]
    WS["WorkspaceAdapter\n多文件防逃逸 Worktree（O_NOFOLLOW / 无 remote）"]
    RT["FullstackRuntimePort\n隔离构建 npm ci --ignore-scripts + 启动前后端 + 种子快照"]
    PGW["独立预览源反代网关\nDedicated Preview Origin + 短效交换码 + 本人鉴权"]
    EGO["BrowserRunnerPort\nEgoLiteRunner（ego-browser v2.3.1）\nPlaywrightCIRunner / DeterministicStub"]
    RED["双桶脱敏门禁（V2-011 / V2-100）\n文本 / DOM / API / 截图元数据扫描"]
  end

  PLAN --> CONF --> CODE --> WS --> RT
  RT --> PGW
  RT --> EGO
  EGO --> RED --> REV --> ACC
  PGW --> ACC
```

### 2.1 多文件全栈仓库工作区与受控改码升级（`src/orchestrail_v2/runtime/workspace.py`）

1. **双画像共存（100% 兼容既有基线）**：
   - `data_only_static`（默认）：完全沿用现有 `lab.FILES`、`sandbox_demo/` 与全部 321/112 既有回归，零改动现有断言；
   - `fullstack_node`（按项目或试点开关启用）：由项目级只读清单 `ProjectRuntimeManifest`（控制面托管配置，**严禁由 Agent 从仓库代码修改自身运行权限**）声明：
     - 各仓角色（`BACKEND_NODE` / `FRONTEND_NODE` / `INTEGRATION_ONLY`）；
     - 可写路径白名单（glob，例如 `order-api`: `["src/**/*.ts", "src/**/*.js", "test/**/*.ts", "package.json"]`、`shop-web`: `["src/**/*.tsx", "src/**/*.ts", "src/**/*.css", "index.html"]`），显式排除 `.git/**`、`node_modules/**`、`.env*`、`scripts/**`、锁文件防篡改规则及所有符号链接；
     - 改码配额护栏：单次提交最多变更文件数（默认 `≤ 20`）、单文件最大字节数（默认 `≤ 128 KiB`）、总补丁大小上限（默认 `≤ 512 KiB`）。
2. **内置标准全栈 Node 双仓演示模板（F1 推荐方案）**：
   - 新增 `sandbox_fullstack_demo/`（与现有 `sandbox_demo/` 物理分离）：
     - `order-api/`：零外部重量依赖的 Node.js HTTP/Express API 服务（提供 `/health`、`/api/orders` 列表/分页/筛选与状态更新接口，使用隔离内存或每 Run 独立临时 SQLite 文件并支持确定性种子快照）；
     - `shop-web/`：Vite + React + TypeScript 前端应用（真实订单查询、分页、状态筛选、空态与表单交互，构建为静态产物或由隔离前端服务代理至同网络 `order-api`）；
     - `mall-gateway` 继续保留为 `INTEGRATION_ONLY` 只读联调仓，供验证逐仓写授权交集与零越权写入。
3. **多文件受控落盘与停写栅栏**：
   - `CodeChangeOutput.files[]` 支持同一 `repo_key` 下多条 `{repo_key, path, op: "upsert"|"delete", content?}`（兼容旧格式省略 `op` 默认 `upsert`）；
   - `ai_steps.apply()` 不再折叠为 `{repo_key: content}`，而是按 `(repo_key, rel_path)` 逐文件校验白名单、无 `..`、无符号链接、无 `git remote`、无硬编码密钥/恶意构建钩子；任何一条不合规即整体回滚 `rollback_tree()` 并返回 `422 PATCH_PATH_FORBIDDEN`（**零写盘、不扣 3 轮自动修复次数**）；
   - `guard(fence_token)` 保持写入前/落盘中/提交前三次复核，确保接手/取消/紧急停用零双写。

### 2.2 全栈 Node 隔离构建、启服与独立预览源安全隔离（`src/orchestrail_v2/runtime/`）

1. **受控构建与资源隔离（`FullstackRuntimePort`）**：
   - 依赖安装：在隔离构建容器内使用节点预置只读离线依赖缓存（`npm_config_offline=true`、`npm ci --ignore-scripts --prefer-offline`），严禁构建期执行不可信 `postinstall` 脚本或访问未批准公网源；
   - 运行容器：继承 `DockerRuntimeAdapter` 非 Root（`65534:65534`）、`--cap-drop ALL`、`--security-opt no-new-privileges`、每 Run 独立 bridge 网络 `net-run-<run_id>`，针对 Node 运行时将配额升级为可配置白名单（默认 `--memory 512m`、`--cpus 1.0`、`--pids-limit 128`、只读根文件系统 + 受控 tmpfs `/tmp` 与隔离数据卷）；
   - 服务拓扑与探活：按清单启动 `order-api`（先探活 `/health` `200`，超时默认 `30s`）与 `shop-web`（反向代理 `/api/*` 至同网络 `order-api` 并探活 `/` `200`，超时默认 `30s`）；服务日志经脱敏截断（严禁进入时间线/审计原样落库）。
2. **独立预览源安全隔离（解决同源 XSS 接缝，对应 F2）**：
   - 为避免受测全栈应用的真实 JS 接触控制面 Session Cookie 或调用 `/v2/*` API，采用 **Dedicated Preview Origin**（例如独立本地/内网预览端口 `https://<host>:<preview_port>` 或子域 `preview-<lease>.<domain>`）：
     1. 本人在控制面点击 `[打开受测业务系统 ↗]` 时，前端调用 `POST /v2/preview-leases/{lease_id}/exchange-token`（强校验任务本人 + 租约 `READY` + 未撤权 + 具备 `preview` 访问权），控制面签发 60 秒一次性不透明短码 `exchange_code`；
     2. 浏览器在新标签页打开独立预览源交换入口，预览网关回查控制面核销 `exchange_code` 后种下仅绑定该 `lease_id` 与独立预览源的 `HttpOnly; Secure; SameSite=Strict` 预览 Cookie（且限制 `Path=/` 仅面向该租约上游，绝不携带控制面凭证）；
     3. 预览网关仅放行该租约对应的前端静态资源与白名单业务 API 方法（`GET/POST/PUT/PATCH/DELETE`），并在每次请求前复核租约仍为 `READY`、未到期且本人未被撤权（撤权后 50ms 级即时失效返回 `403`）；
     4. 既有 `data_only_static` 模式下的同源 `/preview/{lease_id}/` + `CSP: default-src 'none'; sandbox` 保持 100% 不变。
3. **24h 原版本重启快照增强（`V2-010` / `V2-089` / D4）**：
   - `snapshot_manifest_ref` 升级记录 `commits`、`lockfile_digests`、`build_digests`、`runtime_image`、`env_config_digest`、`seed_data_digest`；
   - 24h 到期停服仅销毁运行容器与网络，保留不可变构建产物与种子数据快照；重启时按原快照重建同版本前后端服务与初始种子数据，任何校验失配、节点离线或声明依赖共享外部测试库（`shared_external_db: true`）均硬阻塞返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE`。

### 2.3 Ego Lite 多步浏览器执行器与三类结果分流（`src/orchestrail_v2/browser/`）

1. **统一端口 `BrowserRunnerPort` 三引擎显式分层**：
   - `ego_lite`（真实执行模式）：通过受控子进程调用 `ego-browser nodejs`，严格落实 §1.2 全部 8 条规则（专用自动化 Profile / 隔离 TaskSpace、受限选择器白名单、无环境变量继承、绝对路径截图、尾行状态解析、`user_control` 即刻停手、结束必调 `task.finish({ keep: [] })`）；
   - `playwright_ci`（离线 CI 契约测试模式）：仅在显式配置 `ORCHESTRAIL_BROWSER=playwright_ci` 时运行于无头 CI，**测试报告中显式标明 `runner_mode: "playwright_ci"`，绝不冒充 `ego_lite`**；
   - `deterministic_stub`（默认离线确定性模式）：保证既有 321/112 测试零依赖秒级全绿。
2. **人机双视图测试用例与执行编译（对应 F4）**：
   - 保留现有 `steps: string[]` 人类可读步骤（100% 兼容现有前端与 `V2-042`/`V2-046`）；
   - 可选附带 `executable_steps[]`（由 `PLANNER` 生成、允许在首次确认与开测前补步骤时同步校核），覆盖 `NAVIGATE`、`CLICK`、`FILL`、`SELECT`、`WAIT_FOR`、`ASSERT_TEXT`、`ASSERT_API`、`SCREENSHOT` 8 种受控原子动作，确保每轮复测与验收退回复现完全确定性、可追溯。
3. **精确三类故障分流与计次护栏（`V2-069`–`V2-071`）**：

| 故障情景 | 语义错误码 | 归类 | 自动重试 | 是否扣减 3 轮自动修复次数 |
| --- | --- | --- | --- | --- |
| Node 编译/TS/打包或单测失败 | `NODE_BUILD_FAILED` | `FUNCTIONAL_FAILURE` | 否（进 `FIX`） | **仅当 Agent 进入 `FIX` 并实际写盘改码时扣 1 次** |
| Ego Lite 页面断言或业务接口断言不符预期 | `FUNCTIONAL_FAILURE` | `FUNCTIONAL_FAILURE` | 否（进 `FIX`） | **仅当 Agent 进入 `FIX` 并实际写盘改码时扣 1 次** |
| 前后端服务启动崩溃 / 健康探活超时 | `SERVICE_BOOT_FAILED` | `ENV_INTERRUPTED` | 同中断最多 1 次 | **否（0 次）** |
| `ego-browser` 启动失败 / 断连 / CLI 被阻断 | `EGO_LITE_UNAVAILABLE` | `ENV_INTERRUPTED` | 同中断最多 1 次（**严禁切 Playwright**） | **否（0 次）** |
| 用户接管 Ego Lite 任务空间（`user_control`） | `EGO_LITE_USER_TAKEOVER` | `ENV_INTERRUPTED` | **否（0 次，立即停手礼让）** | **否（0 次）** |
| 关键步骤未产出截图 / 截图或响应命中敏感隐私入隔离桶 | `EVIDENCE_INCOMPLETE` / `QUARANTINE_EVIDENCE_BLOCKED` | `EVIDENCE_INCOMPLETE` | 原版本补采 1 次 | **否（0 次）** |
| 多文件补丁路径越界 / 违反白名单 | `PATCH_PATH_FORBIDDEN` | 改码前拒绝 | 否（进可恢复阻塞或重问） | **否（0 次）** |

### 2.4 双桶脱敏证据链增强与 `infra.preflight` 扩展

- **证据脱敏覆盖升级**：每条用例的关键步骤截图、步骤实际值（DOM 文本摘要）、受测 API 响应摘要均关联 `(revision_id, run_id, round_no, ac_id, step_id, tested_commits_hash)`；复用 `ai/redaction.py` + `lab.SENSITIVE` 扫描文本、DOM 摘录、API 响应与截图 OCR/元数据（存在敏感命中则原件入 `evidence-quarantine`、阻塞交付确认并按 `V2-100` 走原版补采或独立安全员只读复查）。
- **`infra.preflight` 新增 2 项脱敏探针**：
  - `node_runtime`：检查受控 Node/npm 可执行版本（如 Node `>= 20`）、离线依赖缓存目录只读可用性与容器镜像（或受控沙箱）就绪度，**不暴露宿主目录敏感路径或私有 npm token**；
  - `ego_lite`：检查 `ego-browser --version` / 轻量健康探测与版本匹配（如 `v2.3.1`），**绝不打开窗口、绝不读取用户书签/历史/Cookie、绝不触碰用户标签页**。

---

## 3. 三波拆包、目录防冲突边界与合并顺序

### 3.1 拆包与依赖拓扑

```mermaid
flowchart LR
  SPEC["本批次 4 份规格文档\n计划 + UX + UI + API 契约"] --> DEC{"主人拍板 F1–F4"}
  DEC --> WF1["Wave F-1（后端）\nWorkspaceAdapter + 全栈 Node 模板\n+ FullstackRuntimePort + 独立预览源 + 快照升级"]
  WF1 --> WF2["Wave F-2（后端）\nBrowserRunnerPort（Ego Lite v2.3.1）\n+ 多步测试与三分类 + 脱敏证据 + preflight + openapi.json"]
  WF2 --> WF3["Wave F-3（前端 + 联调）\n用例步骤视图 + 全栈/Ego 进度与截图抽屉\n+ 独立预览源入口 + 管理中心 8 项探针 + 真机双视口验收"]
  WF3 --> GATE["门禁 G-FS\n离线全绿 0 跳过 + 真机 Node+Ego Lite 闭环 + 红线全 0"]
```

### 3.2 目录隔离与单文件规模红线

| 角色 / 波次 | 允许新建与修改路径 | 严禁触碰路径 | 工程红线 |
| --- | --- | --- | --- |
| **规划与契约（本分支）** | `docs/plans/v2-fullstack-node-egolite-plan.md`、`docs/design/v2-fullstack-node-egolite-ux-flows.md`、`docs/design/v2-fullstack-node-egolite-ui-spec.md`、`docs/architecture/api-contract-v2-fullstack-egolite.md`、`docs/README.md` | `src/**`、`frontend/**`、`tests/**`、`contracts/**`、`migrations/**`、`deploy/**`、`IMPLEMENTATION_STATE.md` | 全仓 Markdown 相对链接 0 断链；不改 `main`、不推远端 |
| **Wave F-1（BE 全栈运行时）** | `src/orchestrail_v2/runtime/**`（新建）、`sandbox_fullstack_demo/**`（新建）、`src/orchestrail_v2/api/`（`lab.py`, `engine.py`, `ai_steps.py`, `lifecycle.py`, `evidence.py`, `outbox.py`, `execution.py`）、`src/orchestrail_v2/ai/port.py`、`src/orchestrail_v2/infra/runtime.py`、`tests/test_fullstack_*.py` | `frontend/**`、`docs/decisions/architecture-decisions.md`、`deploy/mn01/**` | 单文件 `≤ 500` 行；`data_only_static` 默认路径零破坏 |
| **Wave F-2（BE Ego Lite 与契约）** | `src/orchestrail_v2/browser/**`（新建）、`src/orchestrail_v2/api/`（`test_activity.py`, `execution_reads.py`, `acceptance.py`, `errors.py`, `events.py`, `schemas.py`, `wave2_types.py`, `pilot_types.py`, `inputs.py`, `contract.py`）、`src/orchestrail_v2/infra/preflight.py`、`contracts/openapi.json`、`tests/test_egolite_*.py` | `frontend/**`、`deploy/mn01/**` | 重新导出 `contracts/openapi.json` 保持 56 既有路径 100% 向后兼容；单文件 `≤ 500` 行 |
| **Wave F-3（FE 工作台与验收）** | `frontend/src/api/`（`fullstackTypes.ts` 新建，`wave2Types.ts`, `wave3Types.ts`, `writeTypes.ts`, `infraReadiness.ts`, `errorCatalog.ts`, `client.ts`, `writeClient.ts`）、`frontend/src/components/`（新建 `FullstackTestProgressPanel.tsx`、`EvidenceScreenshotDrawer.tsx`、`EgoLiteRecoveryBanner.tsx`，增量更新 `TestRoundsSection.tsx`、`TestcaseCardItem.tsx`、`AcceptanceLeaseCard.tsx`、`AcceptanceWorkspacePanel.tsx`、`AdminInfraReadinessPanel.tsx`）、`frontend/src/sse/taskEventStream.ts`、`frontend/src/__tests__/fullstackEgoLite.test.tsx`、`frontend/e2e/fullstack-egolite.spec.ts` | `src/**`、`migrations/**`、`tests/**`、`contracts/openapi.json` | 仅消费 `contracts/openapi.json` 与本批次契约；单组件 `≤ 400` 行；严格继承 `DESIGN.md`（v0.1） |

### 3.3 本期明确不做（严禁范围蔓延）

1. 不替代或篡改 `mn01` 门禁 G3 剩余 4 项人工现场核验，不改动现有 `deploy/mn01/` 现场运行配置；
2. 不支持 Python/Java/Go 等非 Node 运行时栈（留待后续运行时插件扩展）；
3. 不允许 AI 执行器直接运行不受控 `npm install` 外网拉包、任意 shell 命令或直接访问外部生产数据库；
4. 不在 `ego_lite` 模式下静默降级至 Playwright 或 Computer Use，不操作用户个人 `(user)` 标签页或清理浏览器全局 Profile；
5. 不开放平台自动合并 MR 或生产部署（严守 [V2-019](../decisions/architecture-decisions.md#v2-019)）。

---

## 4. 分层验证策略、控频红线与门禁退出清单（门禁 G-FS）

### 4.1 四层验证矩阵与控频红线

| 层级 | 触发时机 | 后端验证命令 | 前端验证命令 | 控频红线 |
| --- | --- | --- | --- | --- |
| **L0 静态检查** | 每次代码改动后 | `uv run ruff check src tests` + OpenAPI 兼容 diff 校验 + 全仓相对链接校验 | `npm --prefix frontend run typecheck` | 秒级检查，可高频运行 |
| **L1 局部快测（离线）** | 单模块完成后 | `uv run pytest tests/test_fullstack_workspace.py tests/test_egolite_runner_unit.py -q`（Fake Node 运行时 + Fake `ego-browser` CLI 桩） | `npm --prefix frontend test -- fullstackEgoLite` | 开发期严禁频繁触发真实容器构建或真实桌面浏览器弹窗 |
| **L2 离线契约与故障注入** | 每波收口前 | `uv run pytest tests/test_fullstack_runtime_contract.py tests/test_egolite_fault_injection.py -q`（验证路径越界 `PATCH_PATH_FORBIDDEN`、构建失败归功能失败、启服失败与 `EGO_LITE_UNAVAILABLE` 0 扣次、`EGO_LITE_USER_TAKEOVER` 不自动重试、独立预览源 Cookie 隔离、24h 快照不可还原 `422`、8 项 `infra-readiness` 脱敏） | Playwright 契约 E2E（覆盖用例步骤视图、全栈阶段条、脱敏截图抽屉、Ego Lite 中断/接管横幅、管理中心 8 项探针 + `1440×900` / `390×844` 截图与键盘 A11y） | 每波收口集中运行一次 |
| **L3 合并全量门禁 + 真机全栈实测** | 合入主干前 | ① 默认离线模式全量 `uv run pytest -v`（**确保既有 321+ 后端测试 0 跳过全绿**）；② 在具备 Node 20+ 与真实 `ego-browser` v2.3.1 的执行节点跑通 1 次完整端到端演练（全栈 Node 双仓多文件规划→确认→改码→真实构建启服→真 Ego Lite 多步测试与截图脱敏→独立审查→独立预览源 24h 重启演练） | `npm --prefix frontend run build`（维持 0 条 >500 kB chunk 告警）+ 全量 `112+` Vitest + 全量 Playwright E2E | 真机 Ego Lite 演练仅在 L3 验收或显式手动触发运行，结束必须断言 0 残留自动化标签页与 0 残留容器 |

### 4.2 门禁 G-FS 退出核验清单（待实现后逐项验收）

- [ ] **离线零回归**：默认 `data_only_static` + `deterministic` 模式下，全量既有 **321+ 后端测试（含 PG 16.16）+ 112+ 前端 Vitest + 全部契约/合并态 E2E** 100% 通过且 **0 跳过**、**0 条 >500 kB chunk 告警**、`contracts/openapi.json` 既有 56 路径 100% 向后兼容。
- [ ] **多文件受控改码安全红线**：`CODER` 多文件补丁严格受白名单目录、文件数/字节数上限、`O_NOFOLLOW`、`guard(fence_token)` 与 `repo_write_grants(revision_id)` 约束；仅联调仓 `mall-gateway` 零写入；越界路径或符号链接 100% 返回 `PATCH_PATH_FORBIDDEN` 且零写盘、零扣次。
- [ ] **独立预览源安全隔离**：自动化测试证明受测全栈应用运行真实 JS 且完成 API 写操作时，无法读取控制面 Session Cookie，也无法直接调用控制面 `/v2/*`；本人撤权后独立预览源立即失效返回 `403`；24h 停服后按原构建与种子快照重启数据逐字节一致，不可还原返回 `422 SNAPSHOT_RESTORE_UNAVAILABLE`。
- [ ] **Ego Lite 真实运行与故障分流红线**：真实 `ego-browser` v2.3.1 跑通全栈多步测试并产出脱敏步骤截图，结束 `task.finish({ keep: [] })` 零残留标签页、零触碰 `(user)` 页、零清理用户 Profile；故障注入证明 `EGO_LITE_UNAVAILABLE` 绝不静默降级 Playwright，`EGO_LITE_USER_TAKEOVER` 立即停手不自动重试，两者与 `SERVICE_BOOT_FAILED`/`EVIDENCE_INCOMPLETE` 的 `fix_rounds_used` 增量均为 `0`。
- [ ] **双桶脱敏与探针零泄露**：全量扫描 DB、API 响应、SSE 帧、`GET /v2/admin/infra-readiness`（8 项）与前端 DOM，确认敏感数据命中即入 `evidence-quarantine` 且 **0 条凭据/密钥/隔离原件泄露**。

---

<a id="5-开工前待主人拍板的-4-项核心决策f1f4"></a>

## 5. 开工前待主人拍板的 4 项核心决策（F1–F4）

> 以下 4 项决策直接决定全栈 Node 靶标形态、预览安全边界、Ego Lite 执行红线与排期启动节奏，均标记为**待拍板**；建议主人逐项拍板后即按 `Wave F-1 → F-2 → F-3` 启动实施。

| 编号 | 决策议题 | 状态 | 推荐方案（选项 A） | 备选方案（选项 B / C）与取舍对比 |
| --- | --- | --- | --- | --- |
| **F1** | **全栈 Node 靶标项目形态与多文件改码边界** | **待拍板** | **选项 A（推荐）：先落地内置标准全栈 Node 双仓演示模板（`order-api` Node HTTP/Express + 隔离数据 + `shop-web` Vite/React/TS）+ 通用 `WorkspaceAdapter` / `ProjectRuntimeManifest`**，在白名单目录与文件配额下跑通多文件受控改码，同时完整保留既有 `data_only_static` 双文件模式保障 321+112 离线 CI 零回归；架构平滑扩展至真实业务 Node 仓 | **选项 B**：跳过内置全栈模板，直接接入指定真实业务 Node 仓库——贴近生产，但强依赖内网仓库/私有依赖源/测试库，离线与沙箱 CI 难以复验。<br>**选项 C**：仅建单仓 Monorepo 全栈 Node 模板——实现略简，但无法验证双仓跨仓联调、`repo_write_grants` 逐仓授权与仅联调仓零写入红线。 |
| **F2** | **全栈 Node 构建运行隔离与受测业务系统预览安全隔离模型** | **待拍板** | **选项 A（推荐）：按 Run 隔离容器/受控沙箱构建与启服（`npm ci --ignore-scripts` 离线缓存、非 Root、资源配额）+ 独立预览源（Dedicated Preview Origin，独立端口或子域）+ 短效交换码换独立源 `HttpOnly; SameSite=Strict` 预览 Cookie**，彻底杜绝受测应用 JS 窃取控制面会话；`data_only_static` 仍保留原同源 `/preview/{lease_id}/` 静态路由兼容 | **选项 B**：沿用控制面同源 `/preview/{lease_id}/*` 并放宽 CSP 允许受测应用执行 JS——改动最小，但存在严重同源 XSS / 会话劫持风险，违背隔离红线。<br>**选项 C**：仅允许在真 Docker 守护进程下运行全栈预览、禁止本地受控沙箱回退——安全面最收紧，但无 Docker 环境的开发机无法本地单步联调。 |
| **F3** | **Ego Lite（`ego-browser` v2.3.1）驱动策略、Profile 隔离与异常分流红线** | **待拍板** | **选项 A（推荐）：`BrowserRunnerPort` 显式分层（`ego_lite` 真机模式 / `playwright_ci` 仅无头 CI / `deterministic_stub` 离线默认）+ 专用自动化 Profile 或隔离 TaskSpace + 严禁静默降级**；当任务要求 `ego_lite` 而服务不可达或 CLI 被阻断时报 `503 EGO_LITE_UNAVAILABLE`（`ENV_INTERRUPTED`、0 扣次），遇用户接管时报 `409 EGO_LITE_USER_TAKEOVER`（立即停手不重试、0 扣次），报告如实标注引擎与版本 | **选项 B**：`ego_lite` 失败时自动静默降级至 Headless Playwright 并标为通过——提高自动通过率，但违背 `ego-browser` 规范与诚实口径，掩盖桌面浏览器问题。<br>**选项 C**：移除 Playwright/离线桩，强制全部 CI 节点安装桌面 Ego Lite——无法在标准无头 CI 容器稳定回归。 |
| **F4** | **多步可执行测试用例结构、脱敏门禁及三波派发节奏** | **待拍板** | **选项 A（推荐）：人机双视图用例（保留人类可读 `steps: string[]` 100% 兼容 + 新增可选结构化 `executable_steps[]` 供 Ego Lite 确定性执行与关键步骤截图锚点）+ 文本/DOM/API/截图元数据双桶脱敏门禁**；拍板后立即按 **`Wave F-1 → Wave F-2 → Wave F-3`** 顺序启动开发并独立过门禁 G-FS（与门禁 G3 剩余 4 项人工补证解耦并行） | **选项 B**：不定义 `executable_steps`，测试阶段完全由 LLM 自由探索操控 Ego Lite——规划期更简，但复测与退回不可确定性复现、无法精准绑定 `V2-046` 步骤补充且成本与波动高。<br>**选项 C**：本轮仅合入 4 份规划与契约文档，暂缓派发开发波次，待 `mn01` 门禁 G3 剩余 4 项人工现场补证全部关闭后再统一启动。 |

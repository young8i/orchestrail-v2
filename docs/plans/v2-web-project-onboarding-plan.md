# Orchestrail V2 平台管理台「业务项目与仓库可视化接入」实施计划

**版本**　v1.3（规划审计基线 `2dc74027` · G-WPO 本地验收基线 `5897c7cb` · 事项 237 · 2026-12-31 已签核 O1=A、O2=B、O3=A、O4=A） · 更新于 2027-01-01

**关联文档**　[API 与错误码契约](../architecture/api-contract-v2-web-project-onboarding.md) · [交互流程规范](../design/v2-web-project-onboarding-ux-flows.md) · [增量界面规范](../design/v2-web-project-onboarding-ui-spec.md) · [通用单仓/多仓实施计划](v2-generic-business-repo-plan.md) · [产品决策](../decisions/architecture-decisions.md) · [技术架构评审](../decisions/open-decisions.md) · [实施状态](../../IMPLEMENTATION_STATE.md) · [文档目录](../README.md)

> **立项背景与核心目标（2026-12-31 主人拍板）**：
> - **痛点与替代关系**：此前在 `mn01` 接入真实业务仓需运维人员登录物理终端手工运行 `deploy/mn01/access/m1.py` / `m1_project.py` / `m1_step.py` / `m2_registry.py` 逐行交互录入配置、粘贴令牌、执行 `step1` 并重启服务，操作繁琐、排错仅见裸 `ok=false` 且不利于团队自助运营。
> - **产品主入口定位**：本计划在 Orchestrail V2 Web 管理中心新增**「业务项目与仓库可视化接入」全栈能力**，使获授权的平台管理员可直接通过 HTTPS 网页完成：项目与 `1..N` 仓库录入 → R1 受控构建/单测白名单配置（支持只读拉取目标仓受保护分支与受审文件 SHA-256 辅助校验）→ 只写不回显双机器人令牌私密托管 → 一键执行全仓只读连通核验（替代命令行 `step1`，分项展示脱敏诊断与修复指引）→ 零重启一键启用 `SIMULATION` 试点。
> - **与现有 M-1/M-2 命令行工具的共存关系**：Web 管理台升级为**正式产品主入口**；既有 `m1.py` / `m1_project.py` / `m1_step.py` / `m2.py` **退居离线应急运维与停写升级/回滚工具**，二者共用同一套 `private/infra/projects/<project_id>/`（`0700`/`0600`）托管格式与 `GenericGitLabAdapter` D2 核验内核，确保平滑共存与应急兜底。
> - **首批现场验证目标**：上线 `mn01` 后，管理员打开 Orchestrail 网页即可零命令行完成 `http://10.67.76.72:8888/crb/hospital_case_management` 的可视化接入、一键只读测试与 `SIMULATION` 试点启用。
> - **不可削弱的安全与产品红线**：PostgreSQL/SQLite **零明文令牌**；API/UI/日志/审计严格 **只写不回显**（全面继承并扩展 **294+ 项零子串防泄密测试**）；默认锁定 **`SIMULATION`（0 远端写入）**；保留 D2 双机器人最小权限、分支保护校验、受控内网 HTTP 四把硬锁与 HTTPS SSRF/DNS 钉扎、R1 命令白名单（`shell=False`）、`V2-019` 禁自动合并，以及 V2-4 延后项（`V2-096`/`V2-056`/`V2-058`）。

---

## 1. 全仓真实代码接缝只读审计（基于 `main` `2dc74027`）

本节保留立项时的代码审计，路径、符号和行号对应 `2dc74027`。实现后的数据见[本地验收记录](#g-wpo-local)。

### 1.1 后端、凭据加载与 `mn01` 部署栈接缝审计表

| 编号 | 精确文件锚点与行号（已核实） | 代码已确认事实（现有接缝 / 阻断点） | 本期改造要点 |
| --- | --- | --- | --- |
| **S-01** | `src/orchestrail_v2/api/control.py`：`Write.authorize` (L169–266)、`Write.run` (L268–395)；`persistence/models.py`：`AuditRow` (L493–504) | ① SQL 审计表实名为 **`control_audit`**（且 `app.py:125–128` 含 SQLite 不可变触发器、`service.py:182` 含 PG `REVOKE DELETE,UPDATE`）；② **`Write.run()` L326–328 对整个 `body.model_dump()` 调用 `contains_credentials()`，直接会拒收含 `glpat-` 的合法写令牌提交！** ③ **`Write.run()` L386 将 `body.model_dump()` 记入 `AuditRow.record["parameters"]` 且 L331 对全量请求体算 `payload_hash`**，若直接复用会泄露令牌或指纹 | 严禁把含令牌请求体送入通用 `Write.run()`；在新建 `api/project_onboarding.py` 中构建专用 `CredentialSafeTx` 事务边界：立即剥离 write-only 令牌至 `PrivateDict`，仅对非敏感字段跑 `contains_credentials()`（同时检查 `Idempotency-Key` 不含本次提交的任意无前缀令牌子串）、计算非敏感 `OperationRow.payload_hash` 与写入脱敏 `control_audit.record["parameters"]` |
| **S-02** | `src/orchestrail_v2/api/auth.py`：`roles` (L68–76)、`me` (L178–221)、`callback` (L397–400)；`api/schemas.py`：`Capabilities` (L24–31)；`api/app.py`：`project_list` (L471–485) | ① 角色统一存在 `project_roles` 表，无独立 org 角色表；② `GET /v2/me` 返回 6 项布尔 `capabilities`，尚无项目管理台接入能力开关；③ **`auth.py:397–400` 在 `app.state.m2` 下校验单角色（`len(assigned) == 1`）**，且 `deploy/mn01/access/m2_registry.py:21` `ROLES` 仅含 `("DEVELOPER", "INDEPENDENT_SECURITY")`，`service.py:provision()` 与 `device.py` 均未预置 `PLATFORM_ADMIN`；④ **`app.py:471–485`（`GET /v2/projects`）当前未过滤 `readiness_status == "READY"`**，会导致 `DRAFT`/`DISABLED` 草稿泄漏给普通研发 | ① `Capabilities` 向后兼容新增可选 `can_manage_project_onboarding: bool`（仅 `PLATFORM_ADMIN` 为 `true`）；② `GET /v2/projects` 同步增加 `ProjectRow.readiness_status == "READY"` 过滤；③ Wave W-3 在 `m2_registry.ROLES` 与 `m2`/`service.py` 身份预置流程中纳入 `PLATFORM_ADMIN`（保持单设备单主体单角色隔离，绝不与 `DEVELOPER` 混用） |
| **S-03** | `src/orchestrail_v2/api/errors.py`：`CODES` (L11–57)、`BLOCKS` (L60–76)、`fail()` (L183–197)、`install_errors` (L201–265)；`api/app.py` | ① 当前精确登记 **56 个语义错误码**（`42` 基础码 + `14` `BLOCKS` 码）；② **`errors.py:189–192` 的 `fail()` 忽略除 `EGO_LITE_USER_TAKEOVER` 外的显式 `retryable` 参数**；③ **标准非 `mn01` FastAPI `app.py` 缺少应用层 `Origin`/`Sec-Fetch-Site` CSRF 校验、`Referrer-Policy: no-referrer` 与 `128 KiB` 请求体限额**（此前仅存在于 `edge.conf` 与 `service.py:protect`） | ① 保持既有 56 码 0 变动，增量注册 9 个语义错误码（总计 **65 码**，含 `429 ADMIN_PROBE_RATE_LIMITED`）；② 修正 `errors.py:fail()` 尊重显式 `retryable is not None`（使 `409 STALE_PROJECT_CONFIG_VERSION` 返回 `retryable: true`）；③ 在 `app.py`（`not sandbox`）新增应用层 `Origin`/`Sec-Fetch-Site`/`Referrer-Policy`/`128 KiB` 中间件 |
| **S-04** | `src/orchestrail_v2/infra/gitlab_transition.py`：`_load_project` (L217–262)、`load_projects` (L265–287)；`infra/gitlab.py`：`GenericGitLabAdapter` (L464–722)、`ProjectGitLab` (L725–765)、`for_project` (L760–765)；`infra/preflight.py` (L61–75)；`node/temporal.py`：`relay_once` (L62–97) | ① **`load_projects()` L283 硬断言 `require(projects)`（目录为空即抛异常）**，且 L272–273 遍历 `private/infra/projects/` 下全部条目（任何 `.generation` 或临时目录放进该子目录都会直接炸掉 `load_projects()`）；② `ProjectGitLab` 无引用计数租约，若直接关闭被替换的 `httpx.Client` 会打断并发在途请求；③ `GenericGitLabAdapter.get()` (L669–677) 路由白名单尚无 `repository/files/...`；④ **`relay_once()` (`temporal.py:62–97`) 从不调用 `Scope.allowed()`**；⑤ `preflight.gitlab()` 对全部目录跑 `verify()` 会被 `DRAFT` 草稿拉成 `DEGRADED` | ① 允许 `private/infra/projects/` 初始为空目录，把版本戳文件 **`private/infra/projects.generation`** 与 `.staging`/`.backup` 放在 `private/infra/` 父目录（与 `m1_project.py:345` 一致）；② 为 `ProjectGitLab` 引入 `RLock` + **引用计数租约** `with pilot.lease(project_id) as adapter:`，旧 `httpx.Client` 在租约归零后安全关闭；③ 在 `GenericGitLabAdapter.get()` 白名单增加只读 `repository/files/...`（流式 1 MiB 上限）并新增 6 项脱敏诊断方法 `diagnose()`；④ 在 `relay_once()` 与 `m2-api` 读入口触发 `projects.generation` 热重载，并收敛 `preflight.gitlab()` 仅探 `ACTIVE_SIMULATION` 项目 |
| **S-05** | `src/orchestrail_v2/workspace/registry.py`：`origin_allowed` (L47–66)、`Repository` (L69–144)；`delivery/builtin_gitlab.py`：`check_origin` (L53–61)、`reject_proxy` (L64–66)、`_send` (L293–305) | ① **`origin_allowed()` L54 对任意 `https://` 直接返回 `True`**，未阻断 `https://127.0.0.1:28003`、`https://169.254.169.254`、组播/未指定地址与 DNS Rebinding SSRF；② 现有校验允许回环 HTTP 且尚无可选运维收紧围栏 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`；③ **`_send()` L293–305 全量缓冲 `response.content`**，存在大响应体 OOM 风险 | ① 按 **O2=B** 签核：默认放行 `PLATFORM_ADMIN` 自由填写任意合法 RFC1918 私网 IPv4 + 显式端口（`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`），硬拒公网 IP、域名、链路本地（`169.254.0.0/16`）、生产态回环（`127.0.0.0/8` / `::1`）与组播/未指定地址；新增可选附加收紧围栏 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`（默认空 = 放行全部合法 RFC1918 私网 IPv4:port，非空 = 仅放行清单内精确原点）；② 为 `HTTPS_STRICT` 增加连接前/连接期 DNS 解析与 IP 钉扎，物理拒绝回环/链路本地/组播/未指定/IPv4-mapped IPv6，放行合法公网与 RFC1918 私网 HTTPS（严格 TLS 校验证书）；③ 为 `verify`/`remote-inspect` 改为流式 `client.stream()` 读取并硬锁 `1 MiB` 上限 |
| **S-06** | `src/orchestrail_v2/runner/profile.py`：`Command` (L25–183)、`Profile` (L214–220)、`profile()` (L223–269)；`deploy/mn01/access/m1_project.py`：`TOOLS` (L28–45) | 已有完备的 `shell=False`、禁用危险二进制列表、禁止 shell 元字符、强制 `reviewed_files` 64 位 SHA-256 及 `build`/`unit_test` 必选槽校验，`m1_project.py` 锁定 16 个受审 `TOOLS` | 将 `TOOLS` 白名单提升至 `src/orchestrail_v2/runner/profile.py` 共享校验，供 Web 表单提交与 `m1_project.py` 单一来源复用 |
| **S-07** | `deploy/mn01/access/service.py` (L171–189, L281–334)、`direct197.py` (L369–443)、`m2_registry.py` (L21, L57, L100–113, L240–243)、`m2_runtime.py` (L43–130, L193–228)、`m1_files.py` (L1–77)、`m1_audit.py` (L203–208)、`m2.py` (L185–189) | ① **`service.py:173–181` 撤销了 `ot196_api` 对 `users`/`project_roles` 的写权并加了 `readonly_roles` 触发器**，且 **`m1_audit.py:203–208` 硬断言 `len(pg_proc) == 3` 与 `NOT prosecdef`**，**`m2.py:185–189` 硬断言 `alembic_version == "0008"`**；② `direct197.scoped_write()` 假定 `ProjectRow` 已存在且调用 `Scope.allowed()`（要求 `READY` 且在 `self.configs`），会阻断 `POST /v2/admin/projects` 与 `_draft/remote-inspect`，且 `service.py:308` 把请求体解析为普通 `dict`；③ `m2_registry.py` 与 `m2_runtime.py` 硬断言单开发者（`len(git.users) == 1`）、必选 `INDEPENDENT_SECURITY`、多仓仅 HTTPS 及 `readiness_status == "READY"` | ① 提炼 `m1_files.py` 原子写入至 `src/orchestrail_v2/infra/vault.py`；② Wave W-3 在 `service.py` 新增窄口径 PG `SECURITY DEFINER` 函数（`SET search_path = pg_catalog, public`，校验 `projects.org_id == users.org_id`、禁演示用户、且硬锁 `NOT EXISTS (SELECT 1 FROM project_roles WHERE user_id = p_user_id AND role <> p_role)` 保单角色隔离，SQLite 走 ORM 回退），同步更新 `m1_audit.py` 白名单与 `m2.py` 迁移锚点 `0009`；③ `direct197.scoped_write()` 新增独立 `/v2/admin/projects*` `PLATFORM_ADMIN` 分支（不要求既有 `ProjectRow`、不把令牌驻留普通 `dict`）；④ 升级 `m2_registry`/`m2_runtime` 支持 `1..N` 开发者、`0..N` 安全员、`DRAFT`/`DISABLED` 态与受控多仓私网 HTTP |
| **S-08** | `tests/test_secret_redaction_guard.py` (L12–27)、`tests/test_generic_repo_migration.py` (L63)、`tests/test_execution_node_unit.py` (L94)、`tests/test_ai_executor_unit.py` (L33–38) | ① AST 静态污点分析匹配 `(?:^|_)credentials?(?:_|$)` 等关键词（仅豁免 `fence_token`/`token_id`/`token_count`/`token_usage`），因此 `credential_state`/`credentials_configured` 会触发静态检查失败；② 3 份既有测试文件对 `56` 错误码与 `63` 路径做了 `==` 精确断言，新增契约时会直接报错 | ① 响应与内部投影统一命名为 `bot_binding_state`、`bots_configured`、`member_bindings`（0 污点命中）；② 将上述 3 份测试文件纳入 Wave W-1 白名单，按向后兼容增量契约更新为子集/新基线校验（`70` 路径键 / `65` 错误码） |

### 1.2 前端与视觉体系接缝审计表

| 编号 | 精确前端锚点（已核实） | 现有基建与视觉约束 | Wave W-2 复用与改造要点 |
| --- | --- | --- | --- |
| **F-01** | `frontend/src/styles/tokens.css` (L1–70)；`frontend/src/styles/global.css` (L73–120)；`frontend/vite.config.ts` (L15–21) | ① 现行生产样式已落地 **R3-03 现代效能工作台**：`56px` 极窄左侧图标轨、云灰画布 `--bg-canvas: #f5f6f8`、纯白卡片 `--bg-white: #ffffff`、主强调色 `--accent: #1452db`（hover `#1044b8`，WCAG AA ≥ 4.5:1）；② **`vite.config.ts:15–21` 将 `/src/api/` 下所有运行时代码强制打入首屏 `app-core` chunk** | ① 100% 复用 `tokens.css`，零新增重复色板；② 仅在 `frontend/src/api/projectOnboardingTypes.ts` 保留编译期擦除的 TypeScript 类型定义，**把全部运行时校验/表单/诊断辅助函数放入 `frontend/src/components/onboarding/` 随面板懒加载**，守住首屏体积与 0 条 `>500 kB` 告警 |
| **F-02** | `frontend/src/views/AdminCenterView.tsx` (L1–366)；`frontend/src/api/authClient.ts` (L89–101)；`frontend/src/state/{workspaceTypes,useWorkspaceWriteActions}.ts` | ① `AdminCenterView.tsx` 当前已 **366 行**，直接叠加第 6 个 Tab 与 `capRows` 会突破 `≤ 400` 行红线；② **`authClient.ts:89–101`（`normalizeCapabilities`）仅白名单保留既有 6 项能力，不改会直接丢弃 `can_manage_project_onboarding`**；③ `AdminCenterView` 通过 `useWorkspace().writeActions` 调写操作 | ① 从 `AdminCenterView.tsx` 抽出 `AdminOverviewTab.tsx`（含 `capRows`），使 `AdminCenterView.tsx` 保持 `≤ 320` 行并懒加载 `AdminProjectOnboardingPanel`；② 同步更新 `authClient.ts`、`workspaceTypes.ts`、`useWorkspaceWriteActions.ts`；③ 新增的 `ControlledWriteClient` 管理台方法全部传 **`bypassRevokedCheck: true`**，避免无关任务撤权态阻塞管理员接入项目 |
| **F-03** | `frontend/src/components/UnsavedLeaveDialog.tsx` (L58–67)；`frontend/src/state/useDirtyNavigationGuard.ts` (L1–54)；`frontend/src/components/ProjectReposSummaryCard.tsx` (L1–305) | `UnsavedLeaveDialog.tsx:58–67` 当前固定渲染 `[保存草稿并离开]` 按钮，但在未填完的三步向导中无法合法保存未通过校验的草稿 | 为 `UnsavedLeaveDialog` 增加可选 `hideSaveAction?: boolean`（默认 `false` 不影响既有提单页），向导未满足保存条件时仅提供「继续编辑」与「放弃更改并离开」（并在离开时清空内存密码框） |

---

## 2. 安全、凭据托管与热同步架构设计（核心工程方案）

```mermaid
flowchart TB
  subgraph WEB["Orchestrail Web 管理台（HTTPS + SameSite=Lax + Origin/Sec-Fetch-Site）"]
    LIST["管理中心 → 项目接入列表\n（mall-core 只读保护 vs 业务项目治理）"]
    WIZ["懒加载三步向导 / 编辑 / 轮换抽屉\n只写密码框（零回显）· R1 白名单编辑器\n只读辅助拉取分支与 SHA-256"]
    DIAG["一键只读 Step-1 诊断卡\n6 项固定脱敏结论 + 可操作修复指引"]
  end

  subgraph EDGE["应用层 app.py CSRF 中间件 + mn01 Edge Nginx / service.py"]
    CSRF["强制 TLS 1.2/1.3 · Origin + Sec-Fetch-Site 强校验\nReferrer-Policy: no-referrer · 128 KiB 限额\ndirect197.scoped_write 专用 PLATFORM_ADMIN 分支"]
  end

  subgraph CP["控制面 API（Wave W-1 · CredentialSafeTx）"]
    API["api/project_onboarding.py\nRBAC: PLATFORM_ADMIN · 10次/分探针限流\nSSRF 围栏: RFC1918 私网 HTTP(可选附加白名单) + HTTPS DNS/IP 钉扎\n非敏感 payload_hash + 脱敏 control_audit"]
    VAULT["infra/vault.py（零 DB 明文）\nexclusive() flock · 0700/0600 O_NOFOLLOW\n.staging/.backup 与 projects.generation 放于 private/infra/\nfsync + renamex_np/renameat2 + 启动期崩溃对账"]
    RELOAD["ManagedProjectGitLab 热路由\nRLock + 引用计数租约 lease()\n旧 httpx.Client 租约归零后关闭\nstep1 diagnose() 流式 1 MiB 6 项诊断"]
    PG[("PostgreSQL 16 / SQLite\n仅存脱敏元信息与 config_version\n0 明文令牌 · 0 令牌指纹\ncontrol_audit 不可变审计")]
  end

  subgraph RELAY["独立进程 relay（mn01 M-2 · temporal.py:relay_once）"]
    SYNC["relay_once() 感知 projects.generation 递增\n按同源校验热重载 ProjectGitLab & Scope"]
  end

  subgraph GITLAB["目标内部 GitLab（如 10.67.76.72:8888）"]
    RO["仅只读 GET 探针（0 远端写入）\nfollow_redirects=False · trust_env=False · 流式 <=1 MiB"]
  end

  WEB --> EDGE --> API
  API -->|"原子写私有 0700/0600"| VAULT
  API -->|"仅写脱敏元数据+审计"| PG
  VAULT --> RELOAD
  VAULT -.->|"projects.generation 递增"| SYNC
  RELOAD -->|"只读 Step-1 / remote-inspect"| RO
```

### 2.1 凭据零 DB 明文、只写不回显与崩溃一致性闭环

1. **全栈传输与 CSRF/Origin 防护（兼顾标准部署与 `mn01`）**：
   - 生产环境（`not sandbox`）在 FastAPI `app.py` 统一安装中间件校验 `Origin == ORCHESTRAIL_PUBLIC_ORIGIN`、`Sec-Fetch-Site ∈ {same-origin, none}`、`Referrer-Policy: no-referrer` 与请求体 `≤ 128 KiB`，不因脱离 `mn01` Nginx 而失去跨源 CSRF 防线；
   - 前端 `fetch` 强制 `cache: 'no-store'` + 同源 `HttpOnly Secure SameSite=Lax` Cookie，不把令牌写入 URL、`localStorage`、`sessionStorage` 或 DOM `data-*` 属性；提交或关闭抽屉后立即清零 React state。
2. **控制面事务边界（`CredentialSafeTx`）**：
   - 写一次令牌在 Pydantic 入口立即转入 `PrivateDict`（`__repr__` 恒返回 `"[REDACTED]"`）；
   - 对全部非敏感字段执行 `contains_credentials()`，并显式校核 `Idempotency-Key` 不含本次提交的任意令牌子串（防无前缀不透明令牌穿透）；
   - `OperationRow.payload_hash` 与 `control_audit.record["parameters"]` 仅记录脱敏业务字段与数字记录 ID（`delivery_token_id`、`observer_token_id`），**PostgreSQL/SQLite 物理零明文、零子串、零长度、零令牌指纹**。
3. **托管落盘原子性、目录卫生与 `SIGKILL` 崩溃自愈（`src/orchestrail_v2/infra/vault.py`）**：
   - **严格保持 `private/infra/projects/` 纯净**：仅存放 `<project_id>/` 合法项目目录，把暂存目录（`.staging-<op>/`）、回滚备份目录（`.backup-<op>/`）、排他锁文件与版本戳 **`private/infra/projects.generation`** 全部置于父目录 **`private/infra/`**（与 `m1_project.py:345` 同源），绝不破坏 `load_projects()` 或 `m1_project.installed()`；
   - **两阶段提交流程 + 启动期崩溃对账**：① 内存全量校验 → ② 持 `exclusive(private/infra)` 锁在 `private/infra/.staging-<op>` 写齐 `0700`/`0600` 文件并 `fsync` → ③ 原子替换至 `private/infra/projects/<project_id>`（旧目录换入 `.backup-<op>`）→ ④ 提交 PG 事务（`ProjectRow` + 授权角色 + `OperationRow` + `control_audit`）→ ⑤ 若 DB 提交失败立即在锁内反向换回 `.backup-<op>` 或删除新建目录；若在步骤 ③ 与 ④ 之间发生极端 `SIGKILL`，服务重启时运行 **`vault.reconcile_on_startup(db)`**：对照 PG `projects` 表自动清理无对应 DB 行的孤儿新建目录，或按 `.backup-<op>` 恢复未提交的半途替换，杜绝永久性磁盘/DB 漂移；
   - **预留信封加密扩展位**：`VaultBackend` 抽象保留 `ORCHESTRAIL_VAULT_KEY_FILE` AES-256-GCM 静态信封加密升级接口。

### 2.2 双协议防 SSRF 硬围栏（RFC1918 受控内网 HTTP + 可选附加收紧围栏 + HTTPS DNS/IP 钉扎）

1. **受控内网 HTTP 围栏（2026-12-31 已签核 O2 = 方案 B，见 [O2](#o2)）**：
   - **默认开放合法 RFC1918 私网 IPv4 + 显式端口自由录入**：允许 `PLATFORM_ADMIN` 在网页中自由填写任意合法 RFC1918 私网 IPv4 地址与显式端口（`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`，如 `http://10.67.76.72:8888`），不再强制要求服务端预先配置 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST` 才能保存；
   - **不可削弱的地址与协议硬边界**：严禁公网 IP、链路本地（`169.254.0.0/16`）、回环地址（生产态禁止 `127.0.0.0/8` / `::1`）、组播/未指定地址与域名（HTTP 模式必须为精确 RFC1918 IPv4 + 显式端口）；强制保留四把硬锁（精确 `origin == pin`、`follow_redirects=False`、`trust_env=False`、禁代理环境变量）+ 网页端强制勾选明文风险二次确认（`confirm_intranet_http_risk === true`）+ `10 次/分` 限流 + `1 MiB` 流式体积上限 + 不可变审计；
   - **可选运维附加收紧围栏**：若运维额外设置服务端只读启动环境变量 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`（逗号分隔的精确 `http://<rfc1918-ipv4>:<port>` 清单），则作为**可选附加收紧围栏**生效（非空时仅放行清单内精确原点；默认未配置或为空时放行全部合法 RFC1918 私网 IPv4:port）。
2. **HTTPS SSRF 与 DNS Rebinding 阻断**：为 `HTTPS_STRICT` 增加连接前/连接期 DNS 解析与 IP 钉扎（自定义 `httpx` transport 或解析后直连校验证书 `sni_hostname`），物理硬拒回环（`127.0.0.0/8`、`::1`）、链路本地（`169.254.0.0/16`、`fe80::/10`）、组播、未指定与 IPv4 映射 IPv6，阻断 DNS Rebinding；放行合法公网与 RFC1918 私网 HTTPS，并强制严格 TLS 校验证书（支持可选企业 CA PEM）。
3. **流式体积与频率双上限**：`verify` 与 `remote-inspect` 均通过 `client.stream()` 读取响应，累计字节超过 `1 MiB` 立即中止连接（防大包 OOM），并按管理员维度限流 `10 次/分钟`（超限返回 `429 ADMIN_PROBE_RATE_LIMITED`）。

### 2.3 引用计数热刷新、`relay_once` 同步与 `mn01` 最小权限兼容

1. **引用计数租约（防在途请求 `RuntimeError`）**：`ProjectGitLab` 暴露 `with pilot.lease(project_id) as adapter:`；热替换或卸载适配器时仅将旧适配器标记 `retired` 并从路由表摘除，待其引用计数归零时自动调用 `old_adapter.http.close()`，彻底杜绝并发 `verify`/`preflight`/`deliver` 报错。
2. **双进程零重启同步（`m2-api` ↔ `relay`）**：写操作提交后递增 `private/infra/projects.generation`；**`relay_once()`（`src/orchestrail_v2/node/temporal.py:62–97`）与 `m2-api` 在每次调度/读取前检查 `projects.generation`**，变更时原子重载 `ProjectGitLab` 与 `Scope.configs`；同时允许 `private/infra/projects/` 初始为空目录启动，`preflight.gitlab()` 仅探 `ACTIVE_SIMULATION` 项目。
3. **`mn01` 数据库与 M-2 单角色兼容**：
   - 升级 `deploy/mn01/access/service.py`、`m2_registry.py`、`m2_runtime.py`、`direct197.py`、`m1_audit.py`、`m2.py`：
     - 预置 `PLATFORM_ADMIN` 独立设备单角色账号；
     - PG 新增窄口径 `SECURITY DEFINER` 函数 `grant_onboarded_project_role` / `revoke_onboarded_project_roles`（显式 `SET search_path = pg_catalog, public`，硬锁 `project_id != 'mall-core'`、关联校验 `projects.org_id == users.org_id`、禁演示账号、并校验 `NOT EXISTS (SELECT 1 FROM project_roles WHERE user_id = p_user_id AND role <> p_role)` 保单角色隔离），在 `m1_audit.py` 精确白名单登记这两个函数签名与 `0009` 迁移版本（SQLite 离线测试自动走 ORM 回退）；
     - `m2_registry` 与 `m2_runtime` 泛化支持 `1..N` 开发者、`0..N` 独立安全员、`DRAFT`/`DISABLED` 状态及受控多仓私网 HTTP；
     - `direct197.scoped_write()` 增设 `/v2/admin/projects*` 独立 `PLATFORM_ADMIN` 分支，不要求既有 `ProjectRow` 或 `Scope.configs`，且不留存明文令牌普通字典。

---

## 3. 分波开发计划、文件白名单与严格派发契约

### 3.1 分波并行拓扑

```mermaid
flowchart LR
  SIGN["2026-12-31 已签核 O1–O4\n（O1=A · O2=B · O3=A · O4=A）"] --> W1["Wave W-1（后端核心 · 首波并行）\nVault 原子托管与启动对账 · CredentialSafeTx\napp.py CSRF 中间件 · 双协议 SSRF 防线\n9 个 API 操作 · 引用计数热刷新 · 320+ 防泄密"]
  SIGN --> W2["Wave W-2（前端管理台 · 首波并行）\n按 SSOT API 契约并行开发\n管理中心「项目接入」Tab（全懒加载）\n三步向导 · 只写密码框 · R1 编辑器 · 诊断卡"]
  W1 --> W3["Wave W-3（mn01 接线与全栈门禁 G-WPO）\nservice / direct197 / m2_registry / m2_runtime / m1_audit / m2\nPG SECURITY DEFINER 窄授权函数\n合并真后端 Live E2E + 原生 PG 16.16 全绿"]
  W2 --> W3
```

> **并行隔离说明**：2026-12-31 主人已正式签核 O1–O4（`O1=A, O2=B, O3=A, O4=A`）并授权并行开工；Wave W-1（`src/` + `migrations/` + `contracts/` + `tests/`）与 Wave W-2（`frontend/`）热点文件 **0 重叠**，可在两个独立 Worktree 并行开发；Wave W-3 负责合入联调、`deploy/mn01/access/` 接线与全栈隔离门禁 `G-WPO`。

### 3.2 各波精确文件白名单、复用基建与控频红线

| 波次 | 允许新增 / 修改路径白名单 | 必须直接复用的现有基建 | 严禁触碰 / 体积与控频红线 |
| --- | --- | --- | --- |
| **Wave W-1（后端）** | `src/orchestrail_v2/infra/vault.py`（新建）、`src/orchestrail_v2/infra/{gitlab,gitlab_transition,preflight}.py`、`src/orchestrail_v2/delivery/builtin_gitlab.py`、`src/orchestrail_v2/runner/profile.py`、`src/orchestrail_v2/workspace/registry.py`、`src/orchestrail_v2/node/temporal.py`、`src/orchestrail_v2/api/project_onboarding.py`（新建）、`src/orchestrail_v2/api/project_onboarding_schemas.py`（新建）、`src/orchestrail_v2/api/{app,auth,schemas,errors,control}.py`、`src/orchestrail_v2/persistence/models.py`、`migrations/versions/0009_project_onboarding_metadata.py`（新建，仅存非敏感元数据列，**0 凭据列**）、`contracts/openapi.json`、`tests/test_web_project_onboarding*.py`、`tests/test_secret_redaction*.py`、`tests/{test_generic_repo_migration,test_execution_node_unit,test_ai_executor_unit}.py`（兼容增量契约断言） | `diagnostics.py`（`PrivateDict`/`private_requests`）、`ai/redaction.py`、`infra/gitlab.py`（`GenericGitLabAdapter`/`GitLabPolicy`）、`delivery/builtin_gitlab.py`、`runner/profile.py`、`api/control.py` | 严禁修改 `frontend/**` 与 `deploy/mn01/**`；新建模块每文件 ≤ 500 行；严禁让令牌进入 `Write.run()` 或任意 DB 列；响应/变量命名避开 AST 污点关键词；编码期仅跑单文件 `ruff check` 与定向 `pytest` |
| **Wave W-2（前端）** | `frontend/src/api/projectOnboardingTypes.ts`（仅编译期 TS 类型，零运行时进 `app-core`）、`frontend/src/api/{types,authClient,client,writeClient,errorCatalog}.ts`、`frontend/src/state/{workspaceTypes,useWorkspaceWriteActions}.ts`、`frontend/src/views/AdminCenterView.tsx`、`frontend/src/components/AdminOverviewTab.tsx`（新建，从 `AdminCenterView` 拆出保 ≤ 400 行）、`frontend/src/components/UnsavedLeaveDialog.tsx`（增 `hideSaveAction`）、`frontend/src/components/onboarding/{onboardingHelpers.ts,AdminProjectOnboardingPanel.tsx,AdminProjectWizardDrawer.tsx,AdminProjectRepoStep.tsx,AdminProjectCredentialStep.tsx,AdminProjectCommandStep.tsx,AdminProjectVerifyCard.tsx,AdminProjectRotateModal.tsx}`（全部新建懒加载）、`frontend/src/__tests__/adminProjectOnboarding*.test.tsx` | `frontend/src/styles/tokens.css`（R3-03 全套 CSS 变量）、`GuardBanner.tsx`、`UnsavedLeaveDialog.tsx`、`useDirtyNavigationGuard.ts`、`ProjectReposSummaryCard.tsx`、`writeTransport.ts`（所有管理台写方法传 `bypassRevokedCheck: true`）、`genericRepoTypes.ts` | 严禁修改后端代码；**每个组件源码严格 ≤ 400 行**；运行时辅助函数严禁放进 `src/api/`（避免被 `vite.config.ts` 打入 `app-core`）；维持生产构建 **`0` 条 `>500 kB` chunk 告警**；编码期仅跑 `npx tsc --noEmit` 与定向 `vitest` |
| **Wave W-3（`mn01` 接线与 Gate `G-WPO`）** | `deploy/mn01/access/{service,direct197,m2_registry,m2_runtime,m1_project,m1_files,m1_audit,m2,injection}.py`、`deploy/mn01/access/M2.md`、`tests/test_m2_web_onboarding.py`、`frontend/e2e/web-project-onboarding.spec.ts` | `deploy/mn01/access/edge.conf`、`m1_files.py`、`service.py:protect` | 严禁连接真实 `mn01` 主机或真实业务 GitLab；严禁放宽 `edge.conf` 与 `m2` 默认 `SIMULATION` 锁；严禁自动触发 `mn01` 现场升级 |

---

## 4. 四层验证矩阵与门禁 `G-WPO` 退出标准

<a id="g-wpo-local"></a>

### 4.1 本地验收记录（2027-01-01）

**GO 仅覆盖 L0–L2。** 后端 `e53538ba` 和前端 `e40aa1f1` 以 `173bc27f` 为共同基线，合成受测提交 `5897c7cbd9901b78d2ba12328ed8c4e333ba324c`，树 `622c481af17286df1985d2c0955e4cb49172349a`。主线按原提交快进。以下为该提交在 `umask 0022` 下的隔离复验结果，文档更新沿用这批证据。

| 层级 | 实测结果 |
| --- | --- |
| L0 | 依赖锁、Ruff、TypeScript、生产构建和分包通过，无超过 500 kB 的告警。导出与[仓内 OpenAPI](../../contracts/openapi.json)逐字节一致。新增 7 个路径、9 个操作，草稿与已登记项目的 `remote-inspect` 分列。共 70 路径、74 操作、220 Schema、65 错误码、7 类 SSE |
| L1 | 接入专项 195/195，防泄密 641/641。覆盖管理员写权限与分项目只读、受限数据库授权、Vault 原子切换与中断恢复、并发编辑、凭据轮换和跨进程热刷新。专项有重叠，已包含在后端全量内 |
| L2 | 后端 1,734/1,734，含 CA 12 例、M-2 运行 13 例，0 跳过。使用原生 PostgreSQL 16.16，保留套件中的 SQLite 参数化和单元测试。Vitest 222/222，Playwright 双视口契约模拟 27/27，既有 Live 6/6（临时 SQLite 和本地模拟设施） |
| L2 新增浏览器验证 | 25/25。Playwright 操作生产构建，连接真实 FastAPI、临时原生 PostgreSQL 16.16（`0009`）和本机文件 Vault。使用合成身份、证书及本机 GitLab 协议桩。共 1,207 次 GET（严格 TLS 1.3 为 1,158 次，另测受控内网 HTTP 49 次），远端写入 0 |

- **仅改显示名**　两种生成器带尾 LF 的 PEM、无尾 LF、CRLF 及多证书样本在改名和硬刷新后均与 API 建项原件逐字节相同，凭据及仓库配置不变。网页主动粘贴新证书会去掉首尾空白，详见[编辑语义](../architecture/api-contract-v2-web-project-onboarding.md#project-rename)。
- **有效核验延续**　在 `1440×900` 和 `390×844` 分别从列表和诊断卡直接启用。四个独立项目均保留 v1 报告及原时间，以 v2 启用获得 `200` 和 v3，无静默重验。另一个项目手动复验，三仓 18/18 通过。过期、部分核验、失败、实质变更及非管理员场景均未放行。
- **闭环与边界**　草稿只读拉取受保护分支与文件摘要，双仓建项、诊断、启用后开发者零重启可见并保存提单草稿、轮换、停用和撤出均已验证。M-2 多进程专项另行验证模拟交付回执。正常路径无 `console.error`，全部场景无 `pageerror`。负例单列 4 条版本冲突 409 和 2 条无演示项目读取权限的 403 网络提示。未连接真实业务上游，未执行 L3 现场切换或首仓验证。

### 4.2 验证矩阵与退出标准

| 验证层级 | 必验不变量与覆盖范围 | 验收命令（实现阶段运行一次） | 硬退出标准 |
| --- | --- | --- | --- |
| **L0 静态、体量与安全红线** | Ruff 检查；TypeScript 严格编译；前端全部新增/修改组件源码 `≤ 400` 行且 `app-core` 无管理台运行时膨胀；生产构建 **`0` 条 `>500 kB` chunk 告警**；OpenAPI 导出比对 0 意外 diff（**`63 → 70` 路径键、`65 → 74` 操作、`183 → 220` Schema、`56 → 65` 错误码、7 类 SSE 不变**）；AST 污点扫描覆盖全部新建模块 | `uv run ruff check src tests deploy/mn01/access`；`uv run pytest tests/test_secret_redaction*.py tests/test_m1_redaction.py tests/test_m2_*redaction.py`；`cd frontend && npx tsc --noEmit && npm run build` | 退出码均为 `0`；**320+ 零子串防泄密测试 100% 通过**；0 条 >500 kB 告警 |
| **L1 后端安全与并发隔离单测** | ① **双协议 SSRF 与限流（对齐 O2=B）**：默认未配 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST` 时放行合法 RFC1918 私网 IPv4:port HTTP，同时硬拒公网 IP、域名、链路本地 `169.254.0.0/16`、生产态回环 `127.0.0.0/8` / `::1`、组播/未指定、缺显式端口或未勾选 `confirm_intranet_http_risk`；当额外配置非空 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST` 时仅放行清单内精确原点；`HTTPS_STRICT` 硬拒回环 `127.0.0.1`/链路本地 `169.254.169.254`/组播/DNS Rebinding，放行合法 RFC1918 私网 HTTPS（严格 TLS 校验）；上游超 `1 MiB` 流式截断拒绝；超 `10 次/分` 返回 `429 ADMIN_PROBE_RATE_LIMITED`；② **非 `mn01` 应用层 CSRF**：缺/错 `Origin` 或非法 `Sec-Fetch-Site` 写请求全 `403`；③ **零明文与只写不回显**：全量扫描 DB 全表、HTTP 响应、422 校验错误、无前缀令牌 `Idempotency-Key` 与日志，断言合成令牌原值及任意 8 字符子串出现次数为 `0`；④ **RBAC 与不可变保护**：非 `PLATFORM_ADMIN` 写全 `403`、读按项目收敛；`mall-core` 修改/撤出全 `403 PROTECTED_PROJECT_IMMUTABLE`；⑤ **原子回滚、租约并发与跨进程同步**：模拟 DB 失败与 `SIGKILL` 启动期对账零孤儿；并发 `verify` + `rotate` 验证引用计数租约零 `RuntimeError`；`409 STALE_PROJECT_CONFIG_VERSION` 确认 `retryable: true`；`relay_once()` 感知 `projects.generation` 热重载 | `uv run pytest tests/test_web_project_onboarding*.py tests/test_m2_web_onboarding.py` | 100% 通过、0 跳过；所有负向安全边界精确命中预期 HTTP 与错误码 |
| **L2 全量 PG 16.16 集成与前端 E2E** | 原生 PostgreSQL 16.16 全量回归（含 Alembic `0001`~`0009` 升/降/回升、PG `SECURITY DEFINER` 窄授权函数跨角色/跨组织/演示账号负向测试、`m1_audit.py` 白名单验证、既有 `1,187+` 后端用例零回归）；前端全量 Vitest + 契约 E2E + 合并真后端 Live E2E（覆盖单仓/多仓创建、只写密码框、只读拉取 SHA-256、Step-1 诊断与修复、启用 `SIMULATION` 后零重启提单、轮换与撤出、未保存离开弹窗、`1440×900` & `390×844` 双视口与键盘 A11y） | 后端全量原生 PG 16.16 `pytest`；前端 `npm test` + Playwright 契约与合并 Live E2E | 后端 **1,260+ / 100% 通过（0 跳过）**；前端 Vitest & E2E 100% 通过、**0 `console.error` / 0 `pageerror`**；DOM 零令牌泄露 |
| **L3 `mn01` 现场受控切换与首仓验证（另行获准窗口）** | 门禁 `G-WPO` 全绿且经主人另行批准升级窗口后：① 按 M-1 停写流程升级 `mn01` 并预绑定 `PLATFORM_ADMIN` 独立设备（按 O2=B 默认放行合法 RFC1918 私网 IPv4:port，无需预配白名单；若运维需额外收紧可按需设置可选 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`）；② 管理员打开 Orchestrail 网页录入 `http://10.67.76.72:8888/crb/hospital_case_management` 与 R1 命令白名单；③ 网页一键执行只读 Step-1 全绿；④ 网页一键启用 `SIMULATION` 试点，零命令行完成真实单仓模拟闭环（外部写入 = 0） | 网页操作 + `deploy/mn01/access/m1.py` 升级/回滚窗 | 现场切换未执行前诚实标为「未验证」；严守 `V2-038` 四红线与 `V2-019` 零自动合并 |

---

## 5. 严格范围排除清单（本期不做）

1. **不开放网页端一键切换 `REAL` 真实远端交付**：本阶段 Web 管理台仅开放到 **`ENABLE_SIMULATION`（零远端写入）**，保持 `real_delivery_allowed = false`；未来启用真实 MR 交付仍须单独审批与高阶开关，防止初次接入误写业务远端。
2. **不提供在管理台创建/删除企业用户账号或提权为 `PLATFORM_ADMIN`**：用户身份与 OIDC 主体绑定继续由既有身份预置机制（`users` / `principals`）受控管理，Web 项目接入仅绑定已预置的实名成员且严守单角色不混用。
3. **不提供在线修改/删除受保护演示项目 `mall-core`**，也不引入自动 Merge（`V2-019`）或 V2-4 延后 3 项（`V2-096`/`V2-056`/`V2-058`）。
4. **不通过浏览器直连业务 GitLab**：所有只读探针（`verify`/`remote-inspect`）严格由后端控制面发起（浏览器零跨域直连、零暴露内网拓扑或凭据给前端）。

---

<a id="o1-o4"></a>

## 6. 已签核的 4 项核心决策（O1–O4 · 2026-12-31 事项 237 正式拍板）

> **签核结论（2026-12-31）**：主人已正式签核 **O1 = 方案 A、O2 = 方案 B、O3 = 方案 A、O4 = 方案 A**，并授权合入规划文档与偶发哨兵修复（`881a1bb`）后并行启动 Wave W-1（后端）与 Wave W-2（前端）。以下保留各选项对照与最终签核口径供研发严格执行。

<a id="o1"></a>

### 决策 O1：管理台业务项目接入与凭据轮换的权限归属（已签核：方案 A）

| 选项 | 方案说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-31 已签核）** | **仅限 `PLATFORM_ADMIN` 专项角色**执行新建、编辑、轮换、核验与撤出；`AUDITOR`/`OPS`/`PROJECT_MANAGER` 仅只读查看本人有角色项目的脱敏摘要；普通 `DEVELOPER` 不可进入；在 `mn01` M-2 模式下同步预置 `PLATFORM_ADMIN` 独立设备单角色登录（不与 `DEVELOPER` 混用） | 最小权限面，严格守住 `V2-102` 职责隔离与高敏凭据写权限收口，避免业务项目经理越权改动节点/传输策略 | 接入新业务项目须由持 `PLATFORM_ADMIN` 角色的管理账号操作；`mn01` 需为管理员预绑定 1 个独立设备身份 |
| 方案 B（未采纳） | 允许 `PLATFORM_ADMIN` 与 `PROJECT_MANAGER` 共同接入和轮换凭据 | 项目经理可自助配置所属项目 | 扩大可写入双机器人令牌与内网传输策略的人员范围，与现有 `m2` 单角色强隔离模型冲突较大 |

<a id="o2"></a>

### 决策 O2：内网明文 HTTP（`CONTROLLED_INTRANET_HTTP`）的防 SSRF 运维围栏（已签核：方案 B）

| 选项 | 方案说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| 方案 A（未采纳，原推荐） | 服务端只读环境变量白名单 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST` 默认空即拒收全部 HTTP，每次新增内网 HTTP GitLab 均须运维修改启动环境变量后才可保存 | 强收敛可访问原点清单 | 每接入一台新内网 HTTP GitLab 均须运维改配置与重启，削弱 Web 管理台自助接入效率 |
| **方案 B（2026-12-31 已签核）** | **允许 `PLATFORM_ADMIN` 在网页端自由填写任意合法 RFC1918 私网 IPv4 地址和显式端口**（`10.x.x.x:<port>`、`172.16-31.x.x:<port>`、`192.168.x.x:<port>`），不再强制预配白名单才能保存；**严格保留全部安全硬边界**：硬拒公网 IP、链路本地（`169.254.0.0/16`）、生产态回环（`127.0.0.0/8` / `::1`）、组播/未指定地址与域名；强制四把硬锁（`origin == pin`、`follow_redirects=False`、`trust_env=False`、禁代理环境变量）+ 网页端明文风险二次确认（`confirm_intranet_http_risk === true`）+ `10 次/分` 限流 + `1 MiB` 流式体积上限 + 不可变审计；若运维额外设置 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`，则作为**可选附加收紧围栏**生效（默认未配时放行全部合法 RFC1918 私网 IPv4:port）；`HTTPS_STRICT` 同步硬拒回环、链路本地、组播与 DNS Rebinding，放行合法 RFC1918 私网 HTTPS（严格 TLS 校验） | 彻底告别为每台内网 GitLab 改环境变量重启的运维负担，同时通过 RFC1918 精确格式校验、四把硬锁、限流、流式截断与审计兜住核心安全边界，并保留运维按需开启附加白名单收紧的能力 | 须严格依赖 `PLATFORM_ADMIN` 专项身份隔离、强审计留痕与 10 次/分限流来防范管理员误填或越权探测其他内网私网端口 |

<a id="o3"></a>

### 决策 O3：双机器人令牌在服务端的落地托管形态（零 DB 明文）（已签核：方案 A）

| 选项 | 方案说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-31 已签核）** | **本机受控 `0700`/`0600` 私有目录托管（`private/infra/projects/<project_id>/` 原子切换 + `private/infra/projects.generation` + 启动期崩溃对账）+ 预留 `VaultBackend` AES-256-GCM 信封加密扩展位**；数据库 0 明文、0 令牌指纹 | 与既有 `load_projects()`、`m1_project.py`/`m2_runtime.py` 应急工具 100% 互通，零额外 KMS 运维依赖，实现最快、故障面最小，且后续可零破坏升级信封加密 | 依赖宿主机文件系统隔离与 `0700`/`0600` 属主保护（与当前 `mn01` `private/` 安全模型一致）；若未来做多机无共享盘高可用需开启信封加密扩展 |
| 方案 B（未采纳） | 首期即强制引入独立主密钥 AES-256-GCM 信封加密托管并弃用原有明文私有目录格式 | 即使宿主机私有目录被离线拷贝仍受主密钥保护 | 需额外设计主密钥保管/注入/轮换流程，且短期内打破与 `m1_project.py` / `m2_runtime.py` 现有校验脚本的直接兼容 |

<a id="o4"></a>

### 决策 O4：R1 受审文件（`reviewed_files`）SHA-256 的录入方式（已签核：方案 A）

| 选项 | 方案说明 | 优点 | 代价 / 风险边界 |
| --- | --- | --- | --- |
| **方案 A（2026-12-31 已签核）** | **双轨制：默认支持「一键只读拉取受保护分支列表 + 内存流式计算受审文件 SHA-256 辅助填表」，同时保留手工粘贴 64 位 SHA-256 兜底**（单文件流式上限 1 MiB、仅允许相对路径、计算完摘要立即丢弃原文、0 落盘、受限流 `10 次/分` 与 SSRF 围栏保护） | 极大降低管理员人工克隆计算 SHA-256 的操作门槛与拷贝出错率，仍由管理员在提交前目视确认摘要并锁定在控制面白名单中 | 后端新增 `remote-inspect` 只读端点与 `GenericGitLabAdapter.get()` 文件只读路由，须严格测试大文件流式拒绝、路径穿越拦截、限流与零原文留存 |
| 方案 B（未采纳） | 仅允许管理员在本机手工计算并逐行粘贴受审文件 SHA-256 | 后端无需拉取远端文件内容，接口更少 | 管理员仍需回到本机命令行 `git show` / `shasum -a 256`，背离“彻底告别命令行手工录入”的体验目标 |

---

## 7. 独立 L3 批判审查与修订闭环记录

本规格定稿前已交独立只读批判 Agent 对照 `main` (`2dc74027`) 源码进行全维度安全与工程挑刺，并将全部成立意见修订闭环（无未决高危缺陷）：
1. **HTTPS SSRF 与大包 OOM**：补齐 `HTTPS_STRICT` 连接前/连接期 DNS/IP 钉扎（禁回环/链路本地/DNS Rebinding）、`client.stream()` 1 MiB 流式限额、`429 ADMIN_PROBE_RATE_LIMITED` 限流码与 `GenericGitLabAdapter.get()` 只读文件路由白名单；
2. **非 `mn01` 应用层 CSRF 缺口**：在 FastAPI `app.py`（`not sandbox`）补齐应用层 `Origin`/`Sec-Fetch-Site`/`Referrer-Policy`/`128 KiB` 中间件，不再仅依赖 `mn01` Nginx；
3. **AST 静态污点命名冲突与 `errors.py:fail()`**：将响应字段由 `credential_state`/`credentials_configured` 全面更名为 `bot_binding_state`/`bots_configured` 以零违规通过 `test_secret_redaction_guard.py`，并修正 `errors.py:fail()` 尊重显式 `retryable` 参数及 `Idempotency-Key` 无前缀令牌拦截；
4. **热加载并发安全与目录卫生**：为 `ProjectGitLab` 引入引用计数租约 `lease()` 防止关闭在途 `httpx.Client`；将 `.generation` 与 `.staging`/`.backup` 迁至 `private/infra/` 防止破坏 `load_projects()`；补齐 `SIGKILL` 启动期崩溃对账、`relay_once()` 热重载触发点及 `preflight.gitlab()` 仅探 `ACTIVE_SIMULATION`；
5. **`mn01` M-2 授权、PG 函数与测试白名单**：补全 `PLATFORM_ADMIN` 身份预置、`direct197.scoped_write()` 独立管理员分支、`SECURITY DEFINER` 函数单角色防混用与 `search_path` 锁定、`GET /v2/projects` 的 `READY` 过滤、以及既有精确计数测试和 `m1_audit.py`/`m2.py` 白名单；
6. **前端分包与完整性**：将管理台运行时辅助代码移出 `src/api/`（避免被 `vite.config.ts` 强打入首屏 `app-core`），拆出 `AdminOverviewTab.tsx` 保持 `AdminCenterView.tsx` `≤ 400` 行，补全 `authClient.ts`、`workspaceTypes.ts`、`useWorkspaceWriteActions.ts`、`UnsavedLeaveDialog.tsx` 与 `bypassRevokedCheck: true`。

# V2-3 管理台项目接入

[当前 OpenAPI](openapi.json) 的版本仍为 `2.3`。相对项目接入前，路径键 `63 → 70`、操作 `65 → 74`、Schema `183 → 220`、语义错误码 `56 → 65`，7 类 SSE 不变。草稿和已登记项目的只读探测各占一个路径。详见[接入 API 与编辑语义](../docs/architecture/api-contract-v2-web-project-onboarding.md)和[G-WPO 本地验收](../docs/plans/v2-web-project-onboarding-plan.md#g-wpo-local)。

# V2-3 可选 AI 执行器

该阶段的 OpenAPI 保持 2.3 和当时的 56 条路径。对照 [增量契约](../docs/architecture/api-contract-real-ai-executor.md) 与前端 `9e91088`，新增字段均可省略。旧版本数据可以没有 AI 元数据。新增迁移 [0005](../migrations/versions/0005_real_ai_executor.py) 在 0004 上创建费用表。升级前备份，降级会删除 AI 流水，禁止用降级重置运行中任务的预算。

## 本机复现

使用无业务凭据的干净终端、Python 3.12、Git、Chrome、macOS Command Line Tools 和非 root 用户。测试启动临时 SQLite 与只监听私有 Unix socket 的 PG16。以下两条演练命令自动清除继承的部署配置，使用合成材料，分别启动回环 HTTP 服务和本机受限 CLI。它们实际调用 `python -m sandbox_demo`，在沙箱用本人身份模拟确认、逐仓授权和交付，不需要模型账户。

```sh
export PATH="/opt/homebrew/opt/postgresql@16/bin:$PATH"
uv sync --locked
uv lock --check
uv run ruff check src tests
uv run pytest -qs
uv run python tests/verify_ai_demo.py openai_compat
uv run python tests/verify_ai_demo.py cli_agent
for i in 1 2; do uv run python -m orchestrail_v2.api.export && shasum -a 256 contracts/openapi.json; done
git show HEAD:contracts/openapi.json | shasum -a 256
```

两种传输均实测到 `PREFLIGHT`，两仓分别是 `order-api/order.json` 和 `shop-web/index.html`，随后模拟交付 `real_remote_writes=0`。每次演练三步合计 450 个合成 Token，按示例计价得到 `0.006300` USD，实际外部费用为零。测试不证明外部模型的效果、可用性、价格或企业 CA 互通性。

## 选择驱动与模型

未设置时使用 `deterministic`。真实配置仅供另行获准后在隔离环境接入，以下命令涉及模型调用时可能产生费用。不要将密钥写入脚本、文件、命令行、URL 或任务材料。分进程时 API 和 Worker 使用一致配置。PG 部署使用原有数据库配置，先执行 `uv run alembic upgrade head`。

HTTP 主驱动要求网关支持 Chat Completions 的严格 JSON Schema，按实际模型和计价替换示例值。通过进程秘密注入器提供 `ORCHESTRAIL_AI_API_KEY`，下例不赋值。网关地址包含版本前缀，禁止用户信息、查询串和跳转，只允许 HTTPS 或回环 HTTP。

```sh
export ORCHESTRAIL_AI_EXECUTOR=openai_compat
export ORCHESTRAIL_AI_BASE_URL=https://gateway.example.invalid/v1
export ORCHESTRAIL_AI_MODEL=approved-model
export ORCHESTRAIL_AI_PLANNER_MODEL=approved-model
export ORCHESTRAIL_AI_CODER_MODEL=approved-model
export ORCHESTRAIL_AI_REVIEWER_MODEL=review-model
export ORCHESTRAIL_AI_PRICES='{"approved-model":[2,8],"review-model":[3,12]}'
# 企业自签 CA 按需设置
# export ORCHESTRAIL_AI_CA_FILE=/opt/approved/enterprise-ca.pem
uv run python -m sandbox_demo --serve --port 8012
```

本地 CLI 使用单独的干净终端。限 macOS `/usr/bin/sandbox-exec`，缺失则拒绝运行。配置管理员审核的独立可执行适配器绝对路径，不能为软链接或允许组、其他人写入。可选单个只读 GGUF 权重通过 `MODEL_FILE` 传给适配器。原生交互式 Agent 命令需要先适配此协议。

```sh
export ORCHESTRAIL_AI_EXECUTOR=cli_agent
export ORCHESTRAIL_AI_MODEL=local-model
export ORCHESTRAIL_AI_CLI=/opt/approved/orchestrail-json-adapter
export ORCHESTRAIL_AI_CLI_WEIGHTS=/opt/approved/local-model.gguf
export ORCHESTRAIL_AI_PRICES='{"local-model":[1,2]}'
uv run python -m sandbox_demo --serve --port 8012
```

适配器支持 `--version`，推理时 stdin 接收一个 JSON 对象，含 `model`、两个全新 `messages`、`max_tokens`、`response_format.json_schema`。stdout 仅输出 `{"output":{…},"usage":{"prompt_tokens":120,"completion_tokens":30}}`，output 必须满足请求内的 [角色 Schema](../src/orchestrail_v2/ai/port.py)。适配器不可联网、写文件或访问业务工作区，临时 HOME 每次重建，不传平台或模型凭据。HTTP 返回 `choices[0].message.content` JSON 文本。两者都只能提案，后端统一验证和应用。改码输出 files 每项只含 repo_key、path 和完整替换内容 content。禁止模型自行执行 Git。未配置异构模型时审查标注“同模型独立会话”。

角色覆盖分别使用 `ORCHESTRAIL_AI_PLANNER_EXECUTOR`、`ORCHESTRAIL_AI_CODER_EXECUTOR`、`ORCHESTRAIL_AI_REVIEWER_EXECUTOR`。每项选上述三种之一，混配时健康接口显示 `hybrid`。角色超时分别为 60、120、90 秒。429 最多退避重试两次，不可用或输出校验失败最多一次。网关应支持 Idempotency-Key，网络错误重试复用同一键。无法确定费用时按预留估算。未知结果的过期认领不会自动重发，人工核对网关账单后再显式恢复。上游不支持幂等时不能保证外部精确一次计费。

## 两种驱动共用的交互步骤

1. 使用所选配置启动上方 `--serve`，只监听回环。以下请求均相对 `http://127.0.0.1:8012/v2`，沙箱本人头 `X-Actor-Id: wang`，每个新写操作使用独立 `Idempotency-Key`，同操作重放沿用原键。首次 `POST /tasks` 提交 `{"project_id":"mall-core","title":"订单状态","goal":"显示 paid"}`。
2. `POST /tasks/{id}/revisions` 提交 `{"mode":"SUBMIT_INITIAL","expected_state_version":1,"delivery_mode":"SIMULATION","goal":"将 order-api 的 status 与 shop-web 的 output 从 pending 改成 paid，保持其余内容不变","acceptance_criteria":[{"id":"A1","title":"查看两仓状态","expected":"paid"}]}`。等待 `GET /tasks/{id}` 出现 PLAN_CONFIRM，核对方案和用例。
3. 本人 `POST /decisions/{decision_id}/resolve`，传 CONFIRM、当前 expected_state_version、expected_todo_version 和 payload，从对应 plan_versions 条目原样复制 plan_version_id、testcase_digest、confirmed_repos、repo_baselines。确认后等待节点绑定，另行 `POST /tasks/{id}/repo-write-grants`，传最新 expected_state_version、`repo_keys=["order-api","shop-web"]` 和 reason。仅联调的 mall-gateway 不挂载。
4. 通过 `GET /tasks/{id}/execution` 跟踪开发、测试、可选 FIX 和复测、独立审查。核对 `/test-reports` 与 `/reviews` 提交映射后，PREFLIGHT 阶段 `POST /tasks/{id}/delivery-preflight` 传最新 expected_state_version，检查 ready。可在沙箱本人确认后按[演练代码](../sandbox_demo/__main__.py)执行 `/deliveries/simulate`，没有真实远端写入。Ctrl+C 清理临时目录。

## 消耗、错误与前端通知

项目 admission 示例为 `{"estimated_cost":"0.50","soft_limit":"1.00","hard_limit":"3.00"}`。运行期按任务跨 Run 与版本累计，费用按百万输入、输出 Token 单价分别计算并向上取整至百万分之一美元。未配置单价按 10、30 估算。无 usage 时按输入长度加结构开销和输出上限估算。费用与有效自动修复轮次独立，只有成功应用的 FIX 扣一次。

- 调用 `GET /v2/health` 后读取 ai_executor_mode 查看配置模式。`GET /v2/admin/infra-readiness` 仅治理角色可读，components.ai_executor 只含 status、mode、checked_at、summary。模式为 DETERMINISTIC、OPENAI_COMPAT、CLI_AGENT、HYBRID。只读 GET models 或 CLI 版本检查不调用推理，摘要不包含模型网关地址、密钥或 stderr。默认 READY 不降低既有五项汇总。
- `GET /v2/tasks/{id}/execution` 的 executor_mode、role_profile、model_id、token_usage、cost_usd、cost_estimated、sanitized_trace_steps、ai_budget、last_ai_error 对齐前端。Token 统计含 prompt_tokens、completion_tokens、total_tokens、可空 cached_tokens。最近 50 步按 step_no 排序。金额均为十进制字符串。ai_budget 含 spent_usd、soft_limit_usd、hard_limit_usd、override_extra_usd、projected_next_usd、cost_estimated、status。last_ai_error 含 code、message、retryable、counts_against_fix_limit、retry_after_seconds、auto_retries_attempted、role_profile、occurred_at、validation_errors。校验提示仅给白名单摘要。
- `GET /v2/tasks/{id}/reviews` 与详情 plan_versions[] 均带 executor_mode、role_profile、model_id、token_usage、cost_usd、cost_estimated。审查另有 heterogeneous_model 和 isolated_session_id。详情 runs[] 提供 executor_mode、model_id、total_tokens、cost_usd。旧数据可缺省或为 null。前端 9e91088 的两个既有类型建议另行校正。ExecutionView.optional_checks 仍为字符串状态映射，前端值类型为 boolean。ExecutionView.conflict_files 仍为字符串数组，前端声明为 HandoverConflictFile[]，结构化冲突请读取详情 handover。规划期间执行视图可能省略尚无值的仓库和操作列表，客户端使用空数组兜底。
- 异步 Worker 异常通过 last_ai_error 读取，成功提交任务的响应不追溯改写。503 AI_PROVIDER_UNAVAILABLE、429 AI_PROVIDER_RATE_LIMITED、422 AI_OUTPUT_SCHEMA_INVALID 对应 AI_RETRYABLE_BLOCKED。409 AI_FENCE_REJECTED 丢弃提案，刷新实际接手、暂停或撤权状态，不自动重试。全部异常均不扣修复次数。
- 运行期 428 SOFT_BUDGET_APPROVAL_REQUIRED 的 details.trigger_stage 为 RUNTIME。AI_SOFT_BUDGET_PAUSED 经 `POST /v2/admin/budget-overrides` 放行，提交 task_id、revision_id、extra_amount_limit、expires_at 和 reason。本人按 available_actions 显式 `POST /v2/tasks/{id}/operations` 传 RETRY 和最新 expected_state_version。422 AI_BUDGET_HARD_LIMIT_EXCEEDED 对应 AI_BUDGET_HARD_LIMIT_BLOCKED，禁止 RETRY，不能用软限审批绕过。

`GET /v2/tasks/{id}/events` 仅新增下列通知。前端按非数字 id 去重后重新鉴权拉取执行快照。只用 timeline_event 的数字 task_sequence 重连。permission_invalidated 立即清空并断流。前端兼容的 ai_step_updated 和 ai_budget_updated 不单独发送。

```text
id: ai-0c41f271c0eb4aa69f91d7b5a47b935e
event: ai_execution_updated
data: {"task_id":"TASK-1024","run_id":"RUN-3","phase":"DEVELOP","executor_mode":"openai_compat","role_profile":"CODER","status":"RUNNING","step_no":2,"state_version":11}
```

# V2-3 Wave 3B 试点接入契约

[OpenAPI 2.3](openapi.json) 通过 `uv run python -m orchestrail_v2.api.export` 生成，连续两次 SHA-256 均为 `b33129ad4db38b4a8f331bda2c98a723414d06941e5ac2582d6b3f1b7c4798b5`。部署、版本限制、权限核验和预检见[试点手册](../deploy/README.md)。下方旧波次的本地演练说明仅适用于离线环境。

## 登录与深链

已只读对照前端 3cdcc8b 的 authClient、oidcAuth、infraReadiness 和 AdminCenterView。未登录或过期时，GET /v2/me 返回 401 UNAUTHENTICATED。先读 error.details，再用公开 GET /v2/health 核对。401 同时给出前端优先解析的 login_url 和健康接口同名的 oidc_login_url。下例为配置 OIDC 的协议桩响应。

```json
{"auth_mode":"oidc","allow_sandbox_auth":false,"oidc_login_url":"/v2/auth/oidc/start","real_delivery_enabled":false,"status":"ok","milestone":"V2-3","mode":"CONTROL_PLANE","git_delivery_integration":"builtin-git-cli+internal-gitlab-rest","external_mcp_required":false}
```

```json
{"error":{"code":"UNAUTHENTICATED","message":"请登录或重新验证会话","retryable":false,"operation_id":"43d97c55-c994-442e-a06c-d1e518904ef3","details":{"auth_mode":"oidc","allow_sandbox_auth":false,"oidc_login_url":"/v2/auth/oidc/start","login_url":"/v2/auth/oidc/start"}}}
```

仅 dev/test 显式开启沙箱时返回 sandbox 和 true，才可显示快捷登录。生产忽略 X-Actor-Id，不注册演示登录。禁止沙箱且未配置 IdP 时为 oidc_only、false 和 null，表示尚无可用登录入口；该前端版本仍会构造默认入口，部署前务必核验 OIDC。健康信息仅指模式选择，启用真实交付仍需授权、逐仓校核与整单确认。

从浏览器访问 `/v2/auth/oidc/start?next=%2F%3Fview%3Dtask%26task%3DTASK-1024`。仅接受 SPA 根路径和唯一的 view、task 参数。view 可为 workbench、create、task、delivery、project、admin，task 允许 1–64 位 ASCII 字母、数字、点、下划线或连字符。支持 `/?task=TASK-1024`。其他路径、外站、重复参数、嵌套编码和控制字符返回 422。签名会话绑定 state 和已校验目的地，600 秒有效，使用 Authlib 验证 state、PKCE、nonce 和 ID Token。回调不读取新的 next。成功 302 回同源地址；有登录上下文但 state 不匹配或交换失败，302 回 `/?oidc_error=OIDC_STATE_MISMATCH` 或 `/?oidc_error=OIDC_CALLBACK_FAILED`。无绑定或已消费回调返回 401 UNAUTHENTICATED。无外部 error_description、原始异常或重复的 error_code。执行面同时为 /v2 和 /preview 签发会话 Cookie。

## 治理只读探针

GET /v2/admin/infra-readiness 需要有效会话并具备 can_view_audit_logs、can_verify_ops_safe_stop、can_trigger_emergency_halt 中任一能力，分别对应 AUDITOR / PLATFORM_ADMIN、OPS、PROJECT_MANAGER / PLATFORM_ADMIN。普通研发返回 403 ROLE_FORBIDDEN。以下为 AI 扩展前的五项示例，当前另有 ai_executor。原五项按键组成对象，前端负责顺序和标签。状态全相同时汇总为该值，混合状态为 DEGRADED。以下为沙箱实测。

```json
{
  "overall_status":"NOT_CONFIGURED","mode":"SANDBOX","checked_at":"2026-12-26T15:42:56.367852Z","summary":"缺少必要配置",
  "components":{
    "gitlab":{"status":"NOT_CONFIGURED","mode":"SANDBOX","checked_at":"2026-12-26T15:42:56.367804Z","summary":"缺少必要配置"},
    "docker":{"status":"NOT_CONFIGURED","mode":"LOOPBACK","checked_at":"2026-12-26T15:42:56.367833Z","summary":"缺少必要配置"},
    "minio":{"status":"NOT_CONFIGURED","mode":"DIRECTORY","checked_at":"2026-12-26T15:42:56.367841Z","summary":"缺少必要配置"},
    "temporal":{"status":"NOT_CONFIGURED","mode":"LOCAL","checked_at":"2026-12-26T15:42:56.367846Z","summary":"缺少必要配置"},
    "oidc":{"status":"NOT_CONFIGURED","mode":"SANDBOX","checked_at":"2026-12-26T15:42:56.367848Z","summary":"缺少必要配置"}
  }
}
```

命令行 `uv run python -m orchestrail_v2.infra.preflight --json` 直接返回组件对象并额外核验 postgres，不附带接口汇总层。无法确认最小权限时拒签 REAL_DELIVERY_NOT_ENABLED。写入超时保留 WRITE_UNKNOWN，禁止自动重发。真实目标仅使用 HTTPS；演练 MockTransport 和本地 bare Git 只在已隔离沙箱路径可用。

# V2-3 Wave 3A 后端联调与本地验收

以 [OpenAPI 2.3](openapi.json) 的 `x-wave3a`、`x-error-codes`、事件接口的 `x-sse-events` 和[试点契约](../docs/architecture/api-contract-v2-3-pilot.md)为准。下方 Wave 2 及更早章节只说明旧模式。

## 隔离演练

在后端根目录使用 Python 3.12、uv、Git、本机 Chrome。两条批处理各自创建全新临时目录、SQLite、模板仓、裸仓和证据，结束自动清理。常驻模式绑定回环地址，自动推进 Worker，Ctrl+C 清理，再运行即重置。

```sh
uv sync --locked
uv run python -m sandbox_demo --pilot
uv run python -m sandbox_demo --pilot --single
uv run python -m sandbox_demo --pilot --serve --port 8012
```

常驻模式连续两次健康检查 200，退出后临时目录已清理。双仓实测 COMPLETED，2 次本地 push 和 2 次 Fake MR 写入。单仓 COMPLETED，各 1 次。去掉 `--pilot` 可跑原 SIMULATION，远端写入为零，不进入验收，不计成功。任务提交时明确选定 delivery_mode，未启用试点的 REAL 请求阻断，不能自动换模式。

启动器设置 `ORCHESTRAIL_ENV=dev`、`ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true`、`ORCHESTRAIL_EXECUTION=true`、`ORCHESTRAIL_LOCAL_PILOT=true`、临时 `ORCHESTRAIL_LAB` 和 `ORCHESTRAIL_DATABASE_URL`，移除 Docker 镜像及 MinIO 开关。只支持隔离 dev/test，数据库限临时 SQLite 或本地 Unix socket PG。检查 GET /v2/health 的 real_delivery_enabled 及 GET /v2/me 的 capabilities.real_delivery_pilot_projects，示例项目 mall-core。POST /v2/auth/login 传 `{"user_id":"wang"}` 和 Idempotency-Key，预览和同源 GET /v2/_sandbox/mrs/{delivery_id}/{repo_key} 需携带本人会话，后者展示只读 JSON。X-Actor-Id 仅用于沙箱测试。

D1、D2 在进程内用 MockTransport 处理 GitLab REST，磁盘保留模拟 MR 状态供重启对账。Git 仅允许 file 协议及隔离裸仓，GIT_ASKPASS 在进程环境取得合成值，项目专用范围仅 write_repository 和 api，仍逐次核实本人、仓权限、策略与目标 Head。文件传输不会触发真实 HTTPS 询密。D3 后续依次验证内网 GitLab、Docker、MinIO、Temporal 与 OIDC，本期均未联通。演练用确定性订单样例、独立规则审查与回环预览，未跑生产数据库、多实例部署、前端浏览器联调或真实项目观察期。

## 联调顺序及版本

下表 T 表示 `/v2/tasks/{task_id}`，D 表示 `T/deliveries/{delivery_id}`，V 代表请求字段 `expected_state_version`。所有 POST 都带 Idempotency-Key，同一请求重放沿用原键，改变内容或版本另起键。resolve 统一 POST `/v2/decisions/{decision_id}/resolve`，带 V、expected_todo_version、action，按动作补顶层 reason 和 payload。用本人当前任务、当前交付和所属仓的服务端 ID。

| 请求或待办 | 输入与处理 |
|---|---|
| POST T/delivery-preflight | {} 回读，带 V 可重新预检。核对 ready、blocking_items、repositories、decision_id、preflight_id、binding_hash。全仓无需改动走 NOOP_CLOSE_CONFIRM 的 CONFIRM_NOOP_CLOSE。 |
| DELIVERY_CONFIRM_REAL | CONFIRM_REAL_DELIVERY 带 payload={preflight_id,binding_hash}。返回 202，记录 delivery_id、state_version、approved_at、expires_at。RETURN_TO_FIX 或 CANCEL_DELIVERY 要填 reason。 |
| POST T/deliveries/execute | V 用确认回执的 state_version，另传 decision_id、preflight_id、binding_hash。批准至多 24h，每次写前复核。200 全部核实进入 WAITING_ACCEPTANCE，202 部分结果按仓处理。补缺仅显式 resume_missing_only=true，可给 repo_keys。 |
| POST D/stop | V、reason。仅首写前可 STOPPED_BEFORE_WRITE，重新预检后重新批准。 |
| POST D/repos/{repo_key}/reconcile | V。只读核实，MR_VERIFIED 已成功，UNKNOWN_BLOCKED 继续锁定，CONFIRMED_NOT_APPLIED 允许本人确认补缺。PUSHED 只补 MR。 |
| POST D/terminate-partial | V、reason、acknowledged_legacy_mrs 数组（每项 repo_key、mr_ref）、followup_plan。保留分支和 MR，不计成功。 |
| POST D/refresh-merge-status | {} 或 repo_keys。只读返回 {delivery_id,repositories,operation_id}，失败展示 UNKNOWN 和 last_verified_at。 |
| GET T/acceptance-workspace | 用 acceptance_decision_id、acceptance_todo_version、state_version，核对 can_submit_acceptance、access_checks、preview_service、test_report_summary、review_summary、repositories、overdue_status。 |
| POST T/acceptance-service/restart | V、previous_lease_id。D4 用原 snapshot_manifest_ref 校验受测提交、配置和数据，健康检查通过后重新计 24h。waiting_since 按上海自然日第 2、5、10 日提醒，第 10 日逾期，重启不重置。 |
| ACCEPTANCE_DECIDE | ACCEPT_PASS 可带 payload.acceptance_note。REJECT_RETURN 的 payload 必填 failed_ac_ids、repro_steps、expected_behavior、actual_behavior、updated_testcases（每项 id、ac_id、title、steps 数组、expected_result），原版全量复测、独立重审再确认。ABANDON_ACCEPTANCE 填 reason，payload 带 acknowledged_legacy_mrs、followup_plan。 |
| POST T/reopen | V、reason、reopen_mode。FIX_ORIGINAL_REVISION 修复原版，NEW_REVISION 还需 new_revision_goal、new_acceptance_criteria（每项 id、title、expected）。有未合并依赖须传 unmerged_mr_dependency_ack={acknowledged:true,strategy,note}。 |
| GET T/retention | D5 默认结案后本人可读 90 天，审计保留 365 天。读取 user_access_until、audit_retain_until、audit_hold 和 policy_source，Worker 在审计期限结束且无保全时清理到期脱敏对象。 |

## 增量通知与错误恢复

GET T/events 仅用数字 timeline_event 的 id 更新 Last-Event-ID。两类无正文通知示例如下，id 后缀为时间线记录 ID。

```text
id: del-a173
event: delivery_repo_updated
data: {"task_id":"t1","delivery_id":"d1","repo_key":"shop-web","repo_status":"MR_VERIFIED","delivery_status":"IN_PROGRESS","state_version":13}

id: lease-b126
event: acceptance_lease_updated
data: {"task_id":"t1","lease_id":"l1","status":"STOPPED_EXPIRED","ready_at":"2026-12-25T02:00:00+00:00","expires_at":"2026-12-26T02:00:00+00:00"}

```

每帧后面才发对应数字时间线帧。中途断线可重放通知，按 ID 去重并重取任务详情、验收区，禁止借刷新自动写入。permission_invalidated 或权限错误立即遮蔽，断线禁提交，恢复后重新鉴权、读取版本。两类帧不带证据、地址、原因或凭据。

解析 error.code、message、operation_id、details、retryable。以下错误不应自动重放写请求。

| HTTP | error.code | 前端操作 |
|---|---|---|
|403|ACCEPTANCE_ACCESS_MISSING|隐藏受限链接并禁用验收，权限恢复后重查|
|403|REOPEN_PERMISSION_DENIED|禁用重开|
|403|EVIDENCE_RETENTION_EXPIRED|移除缓存的证据及入口|
|409|APPROVAL_EXPIRED_24H|先核实已写部分，重新预检、确认|
|409|TARGET_BRANCH_ADVANCED|展示基线变化，重新验证|
|409|STOP_REQUIRES_RECONCILIATION|禁止宣称未写，进入对账|
|409|PARTIAL_DELIVERY_UNRECONCILED|未知仓逐一核对后再补缺或终止|
|409|PREVIOUS_MR_EXTERNAL_COMMITS|保留他人提交，暂停交付|
|409|PREVIOUS_MR_STATE_UNKNOWN|只读复核原 MR|
|422|REAL_DELIVERY_NOT_ENABLED|检查项目能力，保持原模式|
|422|DELIVERY_RESULT_UNKNOWN|锁住后续写，展示 WRITE_UNKNOWN 和对账入口|
|422|ACCEPTANCE_MR_NOT_VERIFIED|阻断验收，核实全部必要 MR|
|422|SNAPSHOT_RESTORE_UNAVAILABLE|展示缺失项，禁止换版本或换用共享库|
|422|UNMERGED_MR_DEPENDENCY_REQUIRED|提示本人明确依赖策略及说明|

## 812d4f8 对照

只读核对前端 812d4f8de5f675c0d14444058651efed629696b8 的请求封装、类型、组件、事件流与 live 脚本。路径一致，四个 D 操作都要 delivery_id。仍需前端处理以下差异。

- RealDeliveryConfirmPanel.tsx 在 resolve 后仍传预检版本，可能触发版本冲突。应使用确认响应版本，缺少待办时先刷新，禁止跳过确认直接 execute。
- DeliveryPreflightPanel.tsx 的 PRE-ACTIVE 占位值无效。刷新后从 task.active_delivery_id、delivery_decision_id、delivery_preflight_id、delivery_binding_hash、approval_expires_at 恢复，按当前交付过滤 delivery_repositories。
- PartialDeliveryRecoveryCard.tsx 需将 IN_FLIGHT 当作待核对，PUSHED 作为只缺 MR 处理。刷新合并状态读取对象中的 repositories。沙箱链接需要同源会话。

在后端根目录执行 `export LIVE_BACKEND_DIR="$PWD"`，同一 shell 转到已有 812d4f8 前端的 frontend 目录，依赖齐备后运行下列命令。此处仅核对脚本，未运行前端。

```sh
env -u ORCHESTRAIL_DOCKER_IMAGE -u ORCHESTRAIL_MINIO ORCHESTRAIL_LOCAL_PILOT=true npm run test:e2e:live
```

脚本自行设置 dev、沙箱认证、执行面、临时库和 LAB，启动回环 API 18123、Vite 14174（VITE_API_TARGET 指向 API）并按需运行 Worker，无需并行启动 8012。现有四条 live 场景含模拟交付、隔离和失效，不能代替 REAL 完整联调。

## G3A 复验索引

[场景原文](../docs/product/review-scenarios.md) 对应 [交付集成](../tests/test_wave3_delivery.py)、[验收集成](../tests/test_wave3_acceptance.py)、[契约与边界](../tests/test_wave3_contract.py)。集成使用 SQLite 和非 root 的临时 PostgreSQL 16.16，旧记录升级、降至 0003、再升 0004 及模型比对见 [PG 夹具](../tests/conftest.py)。降级验证限兼容旧数据，已有真实写入的记录无法满足旧零写入约束。

| 场景 | 测试函数与可观察结果 |
|---|---|
| S25、S54–57 | test_exact_approval_boundary、test_stop_expiry_drift、test_stop_race、test_push_timeout_and_expired_partial，24h 前 1 微秒与到点、停止与首写竞争、复用检查、保护策略和目标漂移 |
| S26–27、S58–59 | test_lost_receipt_and_recovery、test_absent_and_partial、test_process_crash_after_mr、test_concurrent，查裸仓 ref、MR 文件与 REST 次数，独立子进程在 MR 落盘后退出，对账无写入 |
| S28、S32、S52–53 | test_noop_abandon_and_new_revision、test_cancel_and_noop、test_stop_expiry_drift，单仓变更、无改动、旧待办失效与先确认后取消 |
| S29–30、S61 | test_roundtrip、test_access_clock_evidence、test_cross_task_and_halt，逐仓 SHA、本人权限、混合 SSE 续传、停服后同提交同订单数据、共享库及损坏清单阻断、提醒、90/365 天期限和保全清理 |
| S31、S60 | test_redelivery，第二页订单、全量复测及独立重审，开放 MR 用 PUT，已合并或已关闭新建，外部提交阻断并核对引用未变 |
| S62–63 | test_late_service_ready 模拟健康检查晚 1h，就绪后 24h 到期。test_roundtrip 验收后原版重开并核对未合并依赖 |
| 契约与模式 | test_pilot_contract 校验 11 条路径、14 个错误码分组和写入键。原 [Wave 2 测试](../tests/test_wave2.py) 继续验证 SIMULATION |

本地样本中 V2-038 四项触发均为 0。越权写入 0，非本人、撤权、过宽范围、紧急停用时 push 与 Fake 写请求均为空且 ref 不变。重复写入 0，并发双请求仅两次不同 push、每仓一个 MR，丢回执与进程退出后对账写入 0。过期批准生效 0，到点拒绝且无新增引用。关键证据泄露 0，检查合成凭据在响应、SSE、日志、审计和磁盘中的出现次数，核对无权地址遮蔽与证据到期清理。此结论限本地故障注入和样本，未覆盖真实网络、生产凭据或 V2-038 试点观察期。

```sh
uv sync --locked
uv lock --check
uv run ruff check src tests
uv run pytest -qs
for i in 1 2; do
  uv run python -m orchestrail_v2.api.export
  shasum -a 256 contracts/openapi.json
done
git show HEAD:contracts/openapi.json | shasum -a 256
```

本地门禁通过，uv 同步和锁检查、Ruff 均成功，pytest 112 通过（原 76 项与新增 36 项）、零跳过，耗时 455.33 秒，Starlette 和 Authlib 各有一条弃用警告。完整测试收集后追加的损坏快照及留存期断言已单独在 SQLite、PG16 复跑，2 项通过。OpenAPI 两次导出 SHA-256 均为 `28e41d0224f6d7e9672eda29b75d8c970d3c7fbeec4859c9ac0e9bd955802212`。

# V2-2 Wave 2 后端联调

[OpenAPI 契约](openapi.json) 随导出显式启用 Wave 2。默认进程保留 Wave 1 路由集。执行面需要 `ORCHESTRAIL_EXECUTION=true`，建议先用以下临时沙箱。所有联调只使用本机临时库和无 remote 的模板仓。不要配置业务 Git 凭据或共享服务。

## 快速演练

在仓库根目录使用 Python 3.12、uv、Git 及本机 Chrome。命令从 [order-api](../sandbox_demo/order-api/order.json) 和 [shop-web](../sandbox_demo/shop-web/index.html) 建库。每个 Run 有两份独立的本地 main 和 detached Worktree。仅联调的 mall-gateway 不挂载源码。启动器在临时目录生成 SQLite、Git 仓、证据和快照，退出自动清理。服务模式按 Ctrl+C 停止并清理。单仓模式只建 order-api，页面由只读夹具提供。

```sh
uv sync --locked
uv run python -m sandbox_demo
uv run python -m sandbox_demo --single
ORCHESTRAIL_BROWSER=ego uv run python -m sandbox_demo
uv run python -m sandbox_demo --serve --port 8012
```

`--serve` 将 API 与本地执行器一起启动在 `http://127.0.0.1:8012`，供前端同源代理 `/v2` 和 `/preview`。请勿把开发身份头代理到公网。演练程序通过真实 HTTP 路由的 TestClient 调用控制面，服务探测与浏览器使用真实回环端口。固定业务断言是订单接口返回 `{"status":"paid"}` 且页面 output 显示 paid。确认用例以 testcase_digest 绑定并保留 AC 关联。执行器只验证本模板行为，不会解释任意自然语言步骤。只读审查器检查整单二进制差异、人工修改覆盖及 TODO、FIXME、新增文件，异议记录进入新审查会话。审查器是纯规则函数，未调用外部模型。

### 分进程和依赖选项

API 和 Worker 共用下方临时 PG16 的变量以及同一个新建的 `ORCHESTRAIL_LAB` 目录。PG16 已有 0002 的隔离副本运行 `uv run alembic upgrade head` 升至 0004。SQLite 请创建新库。不要并行运行两种执行器。

```sh
export ORCHESTRAIL_ENV=dev ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true ORCHESTRAIL_EXECUTION=true
export ORCHESTRAIL_LAB=$(mktemp -d /tmp/orchestrail-lab.XXXXXXXX)
uv run python -m orchestrail_v2.api.worker --once
# 另开同一环境终端运行常驻 Worker
uv run python -m orchestrail_v2.api.worker
# API 终端
uv run uvicorn orchestrail_v2.api.app:app --host 127.0.0.1 --port 8012
```

- `--once` 处理一批已有命令和活动检查点。常驻进程每两秒扫描一次。可选 `ORCHESTRAIL_TEMPORAL=127.0.0.1:7233` 在隔离 Temporal 中运行相同的 pending / advance 活动，按节点名固定队列。幂等依据是 command_key、活动 Run 和 expected 状态版本。工作区故障后核对当前提交及脏状态，无法证明一致时停止，不会换节点或覆盖未知改动。
- `ORCHESTRAIL_NODE` 默认 runner-sh-02，对应项目仓的 node。90 秒无心跳显示离线。沙箱用 projects.admission 中 write、deliver、accept 三组按用户映射的仓名数组模拟实时权限，每次加锁复核。缺配置默认拒绝。配置 already_paid 仓名数组可模拟基线已满足目标。授权期限 24 小时。既有样例数据不会自动补授权。
- `ORCHESTRAIL_BROWSER` 默认 chrome，经 Playwright 驱动。ego 使用已安装的 ego-browser CLI，仅打开原始或已知 paid 模板。手改 HTML 需要离线 Chrome 路径。默认服务在回环随机端口按租约从受测提交启动，测试或反代结束回收。可选 `ORCHESTRAIL_DOCKER_IMAGE` 只接受本地已加载 Python 镜像的 sha256 ID，使用本机 Unix socket、逐 Run bridge、只读根和 tmpfs和 --pull=never。Docker、Temporal 服务端和 MinIO 未实联验证。
- 本地双目录 evidence-clean 与 evidence-quarantine 分开。分进程可用 `ORCHESTRAIL_MINIO=localhost:9000` 指定可信 TLS 端点，预建同名双桶，按 Wave 3B 手册分别注入 CLEAN_* 和 QUARANTINE_*，勿写入仓库。一次性启动器强制用本地目录。探测记录按敏感文本规则隔离，截图仅采可信模板或重建的白名单结果，未实现通用图像 OCR。清洁材料保存 90 天访问、365 天审计元数据，隔离替代通过后由下次扫描清理原件。长期归档和外部权限同步不在本地演练内。

## 前端交互

所有写接口使用 Idempotency-Key，重放必须同人、同路径、同请求。以下相对路径以 `/v2/tasks/{task_id}` 开始。每次状态变更后重读 GET `/execution` 的 state_version、stage、phase、available_actions、node_online、confirmed_repos 和 writable_repos。本人写请求携带最新 expected_state_version。Run 的 status 仍表示并发占位，细分阶段用 phase。登录会话给 /preview 单独签发同一 HttpOnly Cookie。SSE 沿用下文无正文刷新事件，不能把事件视为写许可。

| 路径 | 请求与结果 |
| --- | --- |
| POST /repo-write-grants | repo_keys、reason。先确认方案，再给当前版逐仓授权。WRITE_GRANT_MISSING 时显示缺项，联调仓永远不授权。 |
| POST /impacts 和 /impacts/{impact_id}/resolve | kind 取 ADD_REPO、BASELINE_CHANGED、BUSINESS_IMPACT、APPROACH，提供 assessment 及可选 repo_key。IMPACT_PENDING 下传 expected_todo_version 和 choice，取 ACCEPT、ISOLATE 或 REPLAN。REPLAN_REQUIRED 后需安全结束再重做。 |
| POST /handover/request 和 /handover/return | repo_keys、reason 返回 202、operation_id、WAITING_AGENT_STOP。STOPPING_AGENT_FOR_HANDOVER 时无路径，提前交还 409 AGENT_STOP_PENDING。仅 OWNER_HANDOVER 或 HANDOVER_CONFLICT 下本人可查 workspaces。交还传 change_summary、可选 remaining_notes，冲突见 conflict_files，RETURNING 核对后复测。 |
| POST /operations | action 可选 PAUSE、RESUME、CANCEL、REDO、RETRY、CLOSE_FAILED、CLOSE_CANCELLED、CLOSE_NOOP。redo_notes 仅允许 REDO。CANCELLING 只有进度，STOP_UNKNOWN 须核实。GET /v2/operations/{operation_id} 查状态。 |
| POST /runs/{run_id}/safe-stop-verify | 仅 can_verify_ops_safe_stop 的独立 OPS 提交 no_external_write_verified=true、termination_evidence_ref、verification_note，缺证据 422 SAFE_STOP_EVIDENCE_REQUIRED。不会自动重做。 |
| GET /test-reports 和 /reviews | 按 Run 展开 rounds，含 tested_commits_map、lease_id、ac_results、env_retry_count、counts_against_fix_limit 和 outcome_category。环境最多自动重试一次，补证不扣次，FIX_ROUNDS_EXHAUSTED 后禁止自动改码。GET /preview/{lease_id}/ 或 /api/order 仅本人可访问原版本。 |
| POST /reviews/{review_id}/objections | items 每项提交 issue_id、facts、testcase_ref、rationale。只接受当前阻断项。独立复审未通过时 422 INDEPENDENT_REVIEW_INCOMPLETE。 |
| POST /delivery-preflight | 整单检查通过后出现 DELIVERY_CONFIRM_SIMULATION，回读 decision_id、preflight_id、binding_hash、state_version、expires_at 和 repositories。绑定版本、冻结策略、逐仓 SHA 与目标 Head、检查、报告、独立审查和栅栏。REAL 见上方试点门禁。 |
| POST /deliveries/simulate | 传 expected_state_version、decision_id、preflight_id、binding_hash。漂移 409 APPROVAL_BINDING_INVALIDATED。成功仅指模拟完成，固定 mode=SIMULATION、real_remote_writes=0、can_enter_acceptance=false、counts_as_success=false，MR 字段为空。 |

普通截图通过 GET `/v2/evidence/{artifact_id}` 获取。独立安全员通过 GET `/v2/quarantine` 查项目内待复查材料，通过 GET `/v2/quarantine/{artifact_id}?copy=true` 核对副本。GET `/v2/quarantine/{artifact_id}` 只允许独立安全员，返回 JSON、no-store、CSP sandbox、X-Download-Options 和 X-Step-Id（URL 编码）、X-Tested-Commits-Hash、X-Replacement-Artifact-Id。禁止渲染为 HTML 或提供下载操作。POST 同路径追加 `/verify-copy`，传 replacement_artifact_id、step_id、tested_commits_hash、passed、review_note。本人或开发者收到 403 QUARANTINE_OWNER_FORBIDDEN。缺证据阻塞 422 QUARANTINE_EVIDENCE_BLOCKED。治理审计接口仅返回元数据。

## 对接前端 bf28437

只读核对该提交的 client、writeClient、wave2Types、wave2VerifyTypes、writeTypes 和对应页面，依据 [API 契约](../docs/architecture/api-contract-v2-1-to-v2-2.md) §3.2、§4。使用默认 Wave 1 模式时没有以下执行路由。请在 API 与 Worker 同时设置 `ORCHESTRAIL_EXECUTION=true`，或直接使用上面的 --serve。OpenAPI 顶层 x-wave2 记录开关和客户端差异。联调依据是服务端返回的真实任务、运行、待办、材料和操作 ID。

### 详情、裁决与执行控制

- GET `/v2/tasks/{task_id}` 的当前版增加 handover、execution_control。读历史版不投影活动工作区，受权只读者无接手路径、待办或操作授权。使用 task.state_version 和 open_decisions[].todo_version，不使用本地推测的版本。新执行进入节点后才有执行信号。节点绑定前无工作区。
- handover.status 取 AVAILABLE、WAITING_AGENT_STOP、IN_HANDOVER、RETURN_CONFLICT，字段包含 can_write_repos、allowed_repos、missing_write_repos、repo_keys、fence_token、baseline_map、last_operation_id、diff_summary 和 stop_barriers[]（repo_key、stream_id、stopped、acked_at）。未收到全单回执无 workspace_path。接手及冲突态按实时权限显示 workspace_path、branch_name、stopped_at，单仓为仓目录，双仓为 Run 目录，只允许编辑 repo_keys 对应 Worktree。交还响应提供 handover_status、diff_summary、conflict_files[]（repo_key、file_path、conflict_type、summary），不返回代码正文。无冲突时返回 AVAILABLE，实际阶段为 RETURNING，须等待重新核对，禁止继续写。
- execution_control.run_status 取 RUNNING、PAUSED、CANCELLING、STOP_VERIFICATION_PENDING、CANCELLED、FAILED、COMPLETED。pause_prechecks 和 resume_prechecks 每项含 key、label、passed。cancel_stages 每项含 key、label、status，按令牌撤销、停写回执、释放名额展示进度。node_lost_info 仅提供 node_id、run_id、last_heartbeat、reason。terminal_closure 含 kind、reason、closed_at、counts_as_success=false。GET /execution 的 STOP_UNKNOWN 映射到详情 STOP_VERIFICATION_PENDING。operations 返回 operation_id、action、status、state_version，可按操作号轮询。安全停机返回 task_id、run_id、safe_stop_evidence_ref、run_slot_released=true、operation_id，证明引用只向有权运维返回。
- 受阻待办在 open_decisions[].context 中按决定类型填充相应对象。统一 POST `/v2/decisions/{decision_id}/resolve` 传 expected_state_version、expected_todo_version、action、可选 reason 和 payload。返回 202，含 resolution_id、decision_id、operation_id、status、state_version。与 /impacts/{impact_id}/resolve 共用一条持久化待办，一处生效后另一处不可重放旧裁决。

| 决定与上下文 | 实际请求及约束 |
| --- | --- |
| ADD_REPO_CONFIRM · add_repo | 展示 repo_key、previous_role、baseline_sha、reason、impact_scope、plan_diff、extra_testcases、repo_grants 与 range_confirmed。CONFIRM 提交 repo_key 和可选 recheck_permission，REJECT 需理由。确认范围不产生写授权。 |
| BASELINE_IMPACT_CONFIRM · baseline_impact | 展示 impact_level、repo_changes、plan_adjustment_summary、affected_testcases。CONFIRM_ADJUSTMENT 或 REPLAN，payload.sync_strategy 同 action，confirmed_extra_tests 原样提交受影响用例 ID。 |
| BIZ_IMPACT_CONFIRM · biz_impact | 展示 affected_modules、evidence_summary、unknown_points 和 options。SELECT_OPTION 或 PAUSE_TASK 要求理由、selected_option_id 和所选项的 confirmed_extra_tests。 |
| DELIVERY_CONFIRM_SIMULATION | 可按卡片 CONFIRM_SIMULATION 使用已绑定待办，或走预检面板和 /deliveries/simulate。两路均重验整单、绑定和有效期并只走 DryRun。RETURN_TO_FIX 退回待修，CANCEL_DELIVERY 撤销本次交付。 |
| NOOP_CLOSE_CONFIRM | CONFIRM_NOOP_CLOSE 再查基线干净且全部检查通过。RETURN_CLARIFY 进入 REPLAN_REQUIRED。无需改动不写虚构的交付行。 |

### 报告、治理和安全

- GET /test-reports 返回 fix_rounds_used、fix_rounds_limit、rounds（由早到晚）、preview_lease（本人可见 lease_id、preview_path、expires_at、status 为 ACTIVE 或 EXPIRED、tested_commits_hash）。ac_results[].sanitized_screenshots 是 id、title 组成的数组。GET /reviews 返回最新在前的数组，blocking_issues 带 id、severity、repo_key、title、detail、status，objections 带 id、issue_id、facts、testcase_ref、rationale、submitted_at、status。POST 异议返回 review_id、operation_id、state_version、status=PENDING_RE_REVIEW，后续从最新记录看复审结论。
- GET `/v2/admin/nodes` 返回项目范围内实际绑定的活动节点数组。lost_runs 每项含 task_id、run_id、reason、last_heartbeat。仅在本人取消后可提交运维安全停止核验。失联本身不释放名额。GET `/v2/admin/audit-logs` 支持 task_id、repo_key、operation_id、actor_id、action、from_time、to_time（ISO 带时区，含边界）、page（默认 1）、page_size（默认 20，上限 100），返回 items 与 pagination（page、page_size、total）。兼容模式无分页和扩展筛选时保留数组。仅返回 operation_id、task_id、project_id、actor_id、action、created_at，避免泄露原始参数或证明。
- GET `/v2/quarantine/{artifact_id}` 默认是独立安全员专属 JSON，含 artifact_id、task_id、run_id、step_id、tested_commits_hash、sanitization_reason、sensitive_categories、restricted_preview_text、replacement_artifact_id、replacement_summary、status=PENDING_REVIEW、cache_control=no-store。核验回执含 artifact_id、passed、verified、operation_id、status=VERIFIED_REPLACED 或 KEPT_QUARANTINED。响应头包含 Cache-Control: no-store、Content-Security-Policy: default-src 'none'; frame-ancestors 'none'; sandbox、X-Content-Type-Options: nosniff、X-Download-Options: noopen、Content-Disposition: inline。受限预览内容只进安全页内存，禁止日志、持久化和下载。浏览器响应头不能阻止有权人员拍屏。

### bf28437 仍需调整的地方

1. 该提交未调用 /repo-write-grants。首次确认或增补后即便已有模拟外部权限，也需要本版本授权。增加本人授权按钮与缺权恢复，不能把 recheck_permission 解释为授予写权限。按 /execution 的 confirmed_repos、writable_repos 计算缺项。/impacts 发起入口、/operations 的 RETRY 及隔离队列与副本预览也需另接。
2. 前端空对象 POST /delivery-preflight 只读现有有效绑定。过期、暂停恢复或补权后需要发送带最新 expected_state_version 的预检以重新建待办，再刷新详情。使用服务端 decision_id、preflight_id、binding_hash 和最新 state_version。禁止构造 DEC-SIM-* 或 CLEAN-*，无副本时等待补采，不可虚构 ID。
3. 无需改动结案按 NOOP_CLOSE_CONFIRM 和预检 repositories 展示，不能要求已有 delivery_repositories 行。卡片通用 CANCEL 不适用于任意决定，PAUSE_TASK 需提交选择与理由。非成功结案仅提供匹配当前状态的动作，终态隐藏暂停、取消和重做。优先看 execution_control.terminal_closure。REPLAN_REQUIRED 需先安全结束再重做。
4. 预览依赖同源代理 /preview，页面不返回节点端口和原始 diff。独立复查的原件与副本分开读取。审计详情抽屉不可假定存在自由文本 summary 或 details。历史版不自动拉取当前版报告。本次为静态核对与后端协议回归，尚未运行 bf28437 浏览器联合验收。

## G2 后端验证索引

```sh
uv lock --check
uv run ruff check src tests
uv run pytest -qs
uv run pytest -qs tests/test_wave2.py
for i in 1 2; do uv run python -m orchestrail_v2.api.export && shasum -a 256 contracts/openapi.json; done
```

PG16 测试要求非 root 且 initdb、pg_ctl 在 PATH。测试只使用自建临时 Unix socket 集群。以下索引为后端行为，联合双窗口验收需另测。

| 场景 | 实测入口 |
| --- | --- |
| S07、S08、S14、S33、S34 | [Wave 1](../tests/test_wave1.py)、[PostgreSQL 并发](../tests/test_wave0_postgres.py)，并由 [Wave 2](../tests/test_wave2.py) 的 Run 断言确认前和未授权没有工作区 |
| S09–S11、S35–S37 | test_add_repository、test_impact_revocation_and_replay、test_missing_evidence_and_revision。覆盖新增范围、撤权、基线、影响未知、跨版本。业务影响由显式提交或基线变化触发 |
| S12、S13、S38–S40、S43–S47 | test_handover、test_concurrent_handover、test_offline、test_env_fix、test_impact_revocation_and_replay。S41、S42 的取消草稿按 V2-056 延后 |
| S15、S16、S19、S20、S48 | test_env_fix、test_evidence、test_missing_evidence_and_revision、test_lease_cleanup_and_audit。故障注入覆盖三类分流、修复账本、隔离复查 |
| S17、S18、S21、S22、S49、S50 | test_binding_denials、test_simulation、test_handover。验证审查缺口、适用检查缺失、权限漂移、异议复审 |
| S23、S24、S32 | test_simulation、test_real_and_drift、test_noop。验证本地无 remote、main 未移动、未建模拟分支、真实适配器不可达、无验收待办和落库约束 |
| bf28437 接口联调 | test_bf28437_client_contract、test_add_repository、test_handover、test_offline、test_evidence 核对详情、统一裁决、空体预检、分页、失联和受限头 |
| Temporal | test_temporal_sandbox 校验工作流在 SDK 沙箱可加载。实际调度使用离线执行器 |

## Wave 1 控制面兼容模式

[openapi.json](openapi.json) 包含通用接口、沙箱专用接口及配置 OIDC 后的登录入口。用 `uv sync --locked` 安装，再从仓库根目录运行 `uv run python -m orchestrail_v2.api.export`。导出使用内存 SQLite，不连接部署数据库。读接口使用 Cookie，前端通过同源代理访问 `/v2`，关闭 SSE 代理缓冲。

生产由反代或静态服务器托管 `frontend/dist`，客户端路由回退到该目录的 index.html。FastAPI 不再提供演示页，所有 `/v2/` 请求均转发到 API，不对 API 做页面回退。导出两次后可用 `shasum -a 256 contracts/openapi.json` 比较。前端从此文件重新生成 TS 类型，按 `GET /v2/me` 的 `milestone=V2-3`、能力、任务详情的动作和待办类型共同判断按钮。

## 从零启动

单进程本地联调可直接运行以下命令。SQLite 仅用于沙箱和测试，默认生成独立的 `orchestrail_wave1.db`。

```sh
ORCHESTRAIL_ENV=dev ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true uv run uvicorn orchestrail_v2.api.app:app --host 127.0.0.1
```

双进程联调需将 PostgreSQL 16 的 bin 目录放入 PATH。在非 root 账户下使用独立临时 Unix 套接字和空数据目录。结束后关闭服务并停止该临时集群。

```sh
root=$(mktemp -d /tmp/orchestrail.XXXXXXXX)
initdb -D "$root/data" -U wave0 -A trust --locale=C -E UTF8
pg_ctl -D "$root/data" -l "$root/log" -o "-h '' -k $root -p 55442" -w start
export ORCHESTRAIL_DATABASE_URL="postgresql+psycopg://wave0@/postgres?host=$root&port=55442"
uv run alembic upgrade head
uv run alembic check
ORCHESTRAIL_ENV=dev ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true uv run uvicorn orchestrail_v2.api.app:app --workers 2 --host 127.0.0.1
pg_ctl -D "$root/data" -m fast -w stop
unset ORCHESTRAIL_DATABASE_URL
```

Wave 0 的 PG16 库从 0001 执行 `uv run alembic upgrade head` 到 0004。旧样例库无核定基线时会报 project_environment，请在全新临时集群联调。生产使用 PG16 库，设置 `ORCHESTRAIL_ENV=production` 和 `ORCHESTRAIL_DATABASE_URL=postgresql+psycopg://…`，先执行相同的迁移命令，再启动应用。直接连接 PG 或使用会话池以支持 LISTEN。迁移 0001 从空库建表，不自动接管旧 SQLite 样例库。生产不会写入样例。未配置登录时仅健康检查公开。

OIDC 需提供同前缀 `ORCHESTRAIL_OIDC_` 下的 `ISSUER`、`CLIENT_ID`、`CLIENT_SECRET`、`STATE_SECRET`（各进程共享的至少 32 字符随机密钥）和 `CALLBACK_URL`（HTTPS，路径 `/v2/auth/oidc/callback`）。预先在 users 绑定 oidc_issuer 与 oidc_subject，在 project_roles 配置项目成员角色，在 user_access 单独配置材料读权。浏览器导航到 `GET /v2/auth/oidc/start`，回调成功签发 8 小时 HttpOnly、SameSite=Lax、Secure Cookie `orchestrail_session`，路径为 `/v2`。服务端检查过期和撤销。生产及预发忽略 X-Actor-Id，沙箱登录、授权路由不注册。

## 双窗口

使用不同浏览器配置文件或普通和隐私窗口，避免共用 Cookie。每次新 POST 使用新的 `Idempotency-Key`（最多 128 字符），重试同一操作保留原键，异载荷冲突返回 409。沙箱 HTTP 登录 Cookie 省略 Secure。也可以在沙箱请求使用 X-Actor-Id，优先级高于 Cookie，登出仅用于 Cookie 会话。

GET（包括 SSE）无需幂等键。登录、登出和沙箱授权 POST 均要求非空且不含空白的 `Idempotency-Key`，缺失时有效请求返回 422。裁决入口现已启用。当前未签发 `csrf_token`，不校验 `X-CSRF-Token`，可省略。会话使用 SameSite=Lax，OIDC 回调校验 state。幂等键用于防重复提交，不作为 CSRF 令牌。前端若只支持 GET，需通过同源登录入口先建立 Cookie 会话，再刷新工作台；未登录的 /v2/me 返回 401，不触发 404/405 的演示回退。

1. A 调用 `POST /v2/auth/login`，JSON 为 `{"user_id":"wang"}`。用 `credentials: "include"` 调用 `GET /v2/me`，预期 user.id 为 wang，roles 为 ["DEVELOPER"]，六项 capabilities 中仅 can_create_task 为 true。按详情 available_actions 和待办 target_ref 判断能否提交。li 是另一位负责人，manager 具有项目管理及策略配置两种角色，ops、security、audit 分别对应运维、独立安全、审计。
2. A 打开 `GET /v2/tasks/TASK-1024/events`。B 登录 ops，向 `POST /v2/_sandbox/access` 提交 `{"task_id":"TASK-1024","user_id":"wang","can_read_material":false,"revoked":true}`。A 收到失效帧后立即关闭 EventSource、清空材料、禁用提交并刷新详情。详情、时间线和重订阅均返回 403。B 换新键将两个布尔值改成 true、false 恢复，再由 A 重读。
3. `POST /v2/auth/logout` 清除 Cookie 并撤销当前会话。没有有效会话时 `GET /v2/me` 返回 401。

`follow=true` 通过鉴权、完成订阅和首次读取后，先发 `: connected\n\n` 注释，即使游标已是最新值。注释没有事件 ID，不推进游标，不计入三类业务事件。随后按序补发历史，空闲时发送 `: heartbeat`。以下示例按帧展示。仅保存最近的数字 timeline_event 序号。断线禁写，使用支持自定义请求头的流式 fetch 携带 `Last-Event-ID: 2` 补读序号 3 起的历史，`?follow=false` 读完即关。todo 和 inv 标识不能作为数字游标，重连重新核对待办及权限，出现缺口时全量重读任务。传输只使用固定安全标题。数据库通知触发即时读取，通知中断时每 2 秒复核。

```text
id: 4
event: timeline_event
data: {"task_id":"TASK-1024","run_id":"RUN-1024-2","task_sequence":4,"tag":"审查","title":"任务时间线已更新"}

id: todo-8
event: todo_updated
data: {"task_id":"TASK-1024","decision_id":"DEC-1024-DELIVER","state_version":8,"todo_version":3,"action":"REFRESH_REQUIRED"}

id: inv-1735122600
event: permission_invalidated
data: {"type":"PERMISSION_INVALIDATED","task_id":"TASK-1024","reason_code":"PERMISSION_REVOKED","occurred_at":"2024-12-25T10:30:00Z"}
```

错误示例为 `{"error":{"code":"PERMISSION_REVOKED","message":"权限已撤销，请联系项目管理员","retryable":false,"operation_id":"op-1","details":{}}}`。按 error.code 渲染，完整映射见 OpenAPI 的 x-error-codes。契约表实际列出 22 个业务码，含 Wave 0 的 405 及后续保留码，另有 500 INTERNAL_ERROR。

`uv run pytest -q` 会自动使用独立临时 PG16 集群，缺少 PG16 或以 root 运行时跳过 PG 测试。只跑非 PG 测试可用 `uv run pytest -q --ignore=tests/test_wave0_postgres.py -k "not postgres"`。

运行 `uv run pytest -q -s tests/test_wave0_postgres.py` 可看到真实 HTTP 响应头、首块及撤权通知耗时和帧内容。计时从发起 GET 开始，使用本机回环地址，不经过前端代理。

## 创建到预确认的本地示例

按上文启动沙箱，在另一个终端从仓库根目录运行。使用 PG 时须将该终端的 ORCHESTRAIL_DATABASE_URL 设为同一临时集群。示例使用沙箱身份头，浏览器应用使用同源 Cookie。无需安装 jq。

```sh
ORCHESTRAIL_ENV=dev ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true uv run python - <<'PY'
from uuid import uuid4
import httpx
from orchestrail_v2.api.app import app
from orchestrail_v2.api.outbox import drain

client = httpx.Client(base_url="http://127.0.0.1:8000/v2/", headers={"X-Actor-Id":"wang"}, trust_env=False)
def post(path, **body):
    response = client.post(path, json=body, headers={"Idempotency-Key":uuid4().hex})
    print(response.status_code, response.json())
    return response.raise_for_status().json()

draft = post("tasks", project_id="mall-core", title="筛选订单", goal="按状态筛选")
path = "tasks/" + draft["task_id"]
post(path + "/revisions", expected_state_version=draft["state_version"], mode="SUBMIT_INITIAL",
     delivery_mode="SIMULATION", goal="按状态筛选",
     acceptance_criteria=[dict(id="A1", title="选择待付款", expected="只展示待付款订单")])
drain(app.state.session_factory)
view = client.get(path).raise_for_status().json()
d = view["open_decisions"][0]
plan = next(p for p in view["plan_versions"] if p["plan_version_id"] == d["target_ref"])
binding = {k: plan[k] for k in ("plan_version_id","testcase_digest","confirmed_repos","repo_baselines")}
post("decisions/"+d["id"]+"/resolve", expected_state_version=view["task"]["state_version"],
     expected_todo_version=d["todo_version"], action="CONFIRM", payload=binding)
PY
```

- 创建返回 201 和稳定 task_id、revision_id、state_version=1。PATCH 同一任务传 expected_state_version 和变更字段。手工来源按 system、space、kind、external_id 四项精确匹配，POST `/v2/tasks/{id}/sources/check-duplicates` 返回有权查看的其他任务数组。存在同源时用 split_from_task_id 和 split_reason 显式拆单，可在 PATCH 补齐。无外部查询。
- 提交返回 202 和 run_id、state_version、pinned_policy_release_id、workflow_release_id、operation_id。首次规划前固定策略 ID 为空字符串。项目 repos_json 中每个 READY 仓需配置已核定 baseline，仅联调仓不进入确认范围。沙箱基线是示例标识。未进入规划的草稿按项目 readiness 查看最新检查项。
- 本地沙箱在提交、重拟和切版后运行一次 `ORCHESTRAIL_ENV=dev ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true uv run python -m orchestrail_v2.api.outbox` 即可处理待投递的 PLAN。它用目标、退回意见和验收条件生成确定性方案与用例，真实规划器未接入。重新 GET 详情获取最新版本和待办，不能直接使用提交回执中的旧版本。POST resolve 返回 202、resolution_id 和 ACCEPTED，仅表示控制面接受。DEVELOP 留在 Outbox，本地 dispatch 只能生成零写入回执。Wave 2 接入 Receiver.accept 时必须按 command_key 持久去重并返回 command_key 与 workflow_exec_id，写仓仍需单独核验授权。仅 Wave 1 模式下 REAL 只记录意向。
- PUT `/v2/tasks/{id}/plans/{plan_id}/testcases` 传两个 expected 版本与完整 testcases，可选 plan 文本用于一并编辑方案。返回新 plan_version_id、testcase_digest 和两个新版本。REJECT_REPLAN 传 reason、省略 payload。按 plan_versions 的 run_id 和 plan_no 比对历史。首确后用 runs 中 approved_plan_id 调用 POST 同前缀的 steps-supplement，传 expected_state_version、reason 和 changed_testcases 数组（仅 id、steps），按 changed_ids 展示变化用例，新的局部待办仅传两个版本和 CONFIRM 或 CANCEL。
- PUT `/v2/tasks/{id}/next-revision-draft` 传 goal、acceptance_criteria、可选 change_reason，建议带 expected_state_version。保存不改任务版本，不撤待办，详情 next_revision_draft 回显。正式切版按提交格式传 SWITCH_NEW_REVISION。新需求从核定基线重新规划，GET 详情加 revision_id 查看历史。仅控制面未绑定执行器的活动 Run 可以当场安全结束，其他活动执行返回 ACTIVE_RUN_CONFLICT。

## 阻塞、治理及重试

每次业务操作使用新键。网络中断后用原身份、相同路径、原键和原 JSON 重放，服务端重新核验权限并返回已落账的状态码和响应。409 IDEMPOTENCY_PAYLOAD_MISMATCH 禁止换载荷重试。STALE_STATE_VERSION、STALE_TODO_VERSION 和 APPROVAL_BINDING_INVALIDATED 要重读详情、核对差异和当前待办后再操作。401 重新登录，403 OWNER_ONLY_FORBIDDEN、PERMISSION_REVOKED 清空敏感内容并禁写，ROLE_FORBIDDEN 禁用治理入口。收到 todo_updated 或 timeline_event 后重读详情、待办及时间线，失效和续传见上文。

| 情形 | 处理 |
| --- | --- |
| 422 ADMISSION_BLOCKED | 保留单号并展示 error.details.missing_items，修复后重读版本。提交受阻仍会保存需求并递增版本。仅本人 POST `/v2/tasks/{id}/admission/resume` 带最新 expected_state_version 继续。 |
| 428 SOFT_BUDGET_APPROVAL_REQUIRED | 项目配置 projects.admission 示例 `{"estimated_cost":120,"soft_limit":100,"hard_limit":200,"read_allowed":true}`。manager 或 admin POST `/v2/admin/budget-overrides` 传 task_id、revision_id、extra_amount_limit、带时区的 expires_at、reason。单次放行后仍须本人 resume。硬限额和紧急停用无法放行。 |
| 422 MANDATORY_CHECK_LOCKED | 仅 PROJECT_POLICY_ADMIN（manager）可 POST `/v2/projects/mall-core/policy-packs`，示例 `{"optional_checks":[{"key":"contract_check","enabled":false}],"change_reason":"调整检查"}`。按 readiness.checks.key 选择可选项，四项必做门禁始终开启。 |
| 422 EMERGENCY_HALT_ACTIVE | PROJECT_MANAGER 可对本项目、PLATFORM_ADMIN 可跨项目 POST `/v2/admin/emergency-halts`，示例 `{"scope_type":"PROJECT","scope_id":"mall-core","active":true,"reason":"检查环境"}`。GLOBAL 作用于当前组织。解除用新键和 active=false。重读 emergency_halts，review_required 为真时须本人 resume。 |
| 治理只读 | OPS 或 PLATFORM_ADMIN 可 GET `/v2/admin/nodes`，仅显示有权限项目的活动执行节点。AUDITOR 或 PLATFORM_ADMIN 可 GET `/v2/admin/audit-logs`，支持 task_id、repo_key、operation_id、actor_id。治理角色没有本人裁决权。 |

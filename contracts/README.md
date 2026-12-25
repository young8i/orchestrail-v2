# V2-2 Wave 1 控制面联调

[openapi.json](openapi.json) 包含通用接口、沙箱专用接口及配置 OIDC 后的登录入口。用 `uv sync --locked` 安装，再从仓库根目录运行 `uv run python -m orchestrail_v2.api.export`。导出使用内存 SQLite，不连接部署数据库。读接口使用 Cookie，前端通过同源代理访问 `/v2`，关闭 SSE 代理缓冲。

生产由反代或静态服务器托管 `frontend/dist`，客户端路由回退到该目录的 index.html。FastAPI 不再提供演示页，所有 `/v2/` 请求均转发到 API，不对 API 做页面回退。导出两次后可用 `shasum -a 256 contracts/openapi.json` 比较。前端从此文件重新生成 TS 类型，按 `GET /v2/me` 的 `milestone=V2-2`、能力、任务详情的动作和待办类型共同判断按钮。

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

Wave 0 的 PG16 库从 0001 执行 `uv run alembic upgrade head` 到 0002。旧样例库无核定基线时会报 project_environment，请在全新临时集群联调。生产使用 PG16 库，设置 `ORCHESTRAIL_ENV=production` 和 `ORCHESTRAIL_DATABASE_URL=postgresql+psycopg://…`，先执行相同的迁移命令，再启动应用。直接连接 PG 或使用会话池以支持 LISTEN。迁移 0001 从空库建表，不自动接管旧 SQLite 样例库。生产不会写入样例。未配置登录时仅健康检查公开。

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
- 本地沙箱在提交、重拟和切版后运行一次 `ORCHESTRAIL_ENV=dev ORCHESTRAIL_ALLOW_SANDBOX_AUTH=true uv run python -m orchestrail_v2.api.outbox` 即可处理待投递的 PLAN。它用目标、退回意见和验收条件生成确定性方案与用例，真实规划器未接入。重新 GET 详情获取最新版本和待办，不能直接使用提交回执中的旧版本。POST resolve 返回 202、resolution_id 和 ACCEPTED，仅表示控制面接受。DEVELOP 留在 Outbox，本地 dispatch 只能生成零写入回执。Wave 2 接入 Receiver.accept 时必须按 command_key 持久去重并返回 command_key 与 workflow_exec_id，写仓仍需单独核验授权。REAL 只记录意向，未开放真实交付。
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
| 治理只读 | OPS 或 PLATFORM_ADMIN 可 GET `/v2/admin/nodes`，本期无执行节点。AUDITOR 或 PLATFORM_ADMIN 可 GET `/v2/admin/audit-logs`，支持 task_id、repo_key、operation_id、actor_id。治理角色没有本人裁决权。 |

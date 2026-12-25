# V2-1 后端联调

[openapi.json](openapi.json) 包含通用接口、沙箱专用接口及配置 OIDC 后的登录入口。用 `uv sync --locked` 安装，再从仓库根目录运行 `uv run python -m orchestrail_v2.api.export`。导出使用内存 SQLite，不连接部署数据库。读接口使用 Cookie，前端通过同源代理访问 `/v2`，关闭 SSE 代理缓冲。

## 从零启动

单进程本地联调可直接运行以下命令。SQLite 仅用于沙箱和测试，默认生成独立的 `orchestrail_wave0.db`。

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

生产使用空 PG16 库，设置 `ORCHESTRAIL_ENV=production` 和 `ORCHESTRAIL_DATABASE_URL=postgresql+psycopg://…`，先执行相同的迁移命令，再启动应用。直接连接 PG 或使用会话池以支持 LISTEN。迁移 0001 从空库建表，不自动接管旧 SQLite 样例库。生产不会写入样例。未配置登录时仅健康检查公开。

OIDC 需提供同前缀 `ORCHESTRAIL_OIDC_` 下的 `ISSUER`、`CLIENT_ID`、`CLIENT_SECRET`、`STATE_SECRET`（各进程共享的至少 32 字符随机密钥）和 `CALLBACK_URL`（HTTPS，路径 `/v2/auth/oidc/callback`）。预先在 users 绑定 oidc_issuer 与 oidc_subject，在 project_roles 配置项目成员角色，在 user_access 单独配置材料读权。浏览器导航到 `GET /v2/auth/oidc/start`，回调成功签发 8 小时 HttpOnly、SameSite=Lax、Secure Cookie `orchestrail_session`，路径为 `/v2`。服务端检查过期和撤销。生产及预发忽略 X-Actor-Id，沙箱登录、授权路由不注册。

## 双窗口

使用不同浏览器配置文件或普通和隐私窗口，避免共用 Cookie。每次新 POST 使用新的 `Idempotency-Key`（最多 128 字符），重试同一操作保留原键，异载荷冲突返回 409。沙箱 HTTP 登录 Cookie 省略 Secure。也可以在沙箱请求使用 X-Actor-Id，优先级高于 Cookie，登出仅用于 Cookie 会话。

GET（包括 SSE）无需幂等键。登录、登出和沙箱授权 POST 均要求非空且不含空白的 `Idempotency-Key`，缺失时有效请求返回 422；只读决议桩在认证后固定返回 405。当前未签发 `csrf_token`，不校验 `X-CSRF-Token`，可省略。会话使用 SameSite=Lax，OIDC 回调校验 state。幂等键用于防重复提交，不作为 CSRF 令牌。前端若只支持 GET，需通过同源登录入口先建立 Cookie 会话，再刷新工作台；未登录的 /v2/me 返回 401，不触发 404/405 的演示回退。

1. A 调用 `POST /v2/auth/login`，JSON 为 `{"user_id":"wang"}`。用 `credentials: "include"` 调用 `GET /v2/me`，预期 user.id 为 wang，roles 为 ["DEVELOPER"]，六项 capabilities 中仅 can_create_task 为 true。V2-1 可用动作仍为空，裁决只返回 405。li 是另一位负责人，manager 具有项目管理及策略配置两种角色，ops、security、audit 分别对应运维、独立安全、审计。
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

错误示例为 `{"error":{"code":"PERMISSION_REVOKED","message":"权限已撤销，请联系项目管理员","retryable":false,"operation_id":"op-1","details":{}}}`。按 error.code 渲染，完整映射见 OpenAPI 的 x-error-codes，版本冲突与预算审批等后续业务码仅预留。

`uv run pytest -q` 会自动使用独立临时 PG16 集群，缺少 PG16 或以 root 运行时跳过 PG 测试。纯单测可用 `uv run pytest -q --ignore=tests/test_wave0_postgres.py`。

运行 `uv run pytest -q -s tests/test_wave0_postgres.py` 可看到真实 HTTP 响应头、首块及撤权通知耗时和帧内容。计时从发起 GET 开始，使用本机回环地址，不经过前端代理。

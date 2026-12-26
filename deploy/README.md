# Wave 3B 单节点隔离试点

本目录供第二步获准后在专用 Linux 试点机执行。在代码准备阶段只执行静态检查和离线测试。不要向未知靶标运行已配置的预检。此栈没有生产发布、合并、自动关 MR 或删除远端分支能力。

## 准备

1. 准备 Docker Engine 28+、Compose、已有的 `frontend/dist/index.html`、获准的 GitLab 沙箱、企业 IdP 注册、内部 CA 和 HTTPS 服务证书。使用隔离主机，阻断其他入站，仅向试点用户开放 18443。API、Worker 和复查服务使用 host 网络访问回环服务。PG 15432、MinIO 19000、Temporal 17233、API 18000 均只监听回环。PG、S3 和 Temporal 栈内使用隔离网络的明文传输，不可直接跨主机使用。
2. 预览必须另用一个受限的专用 rootless daemon，或由运维提供只允许本适配器操作的等效授权代理。不得传入运行本栈的宿主特权 socket。独立运行账户无权读取试点机的注入目录、编排栈和卷。限制预览网络出站，允许同机回环发布。设 `RUNTIME_SOCKET` 和 `RUNTIME_GID`，预载带 python、支持非 root 的受信 Python 3.12 镜像，用完整本地镜像 ID `sha256:<64 hex>` 设置 `PILOT_IMAGE`，保留历史 ID。参见 [Docker 回环发布与 28.0 前的限制](https://docs.docker.com/engine/network/port-publishing/)。
3. 以 [.env.pilot.example](.env.pilot.example) 为模板准备**仅非秘密**的配置文件。替换全部示例值。项目限定 mall-core、默认 main、runner-sh-02。每个获授权试点靶仓仅有对应受信模板文件 `order-api/order.json` 或 `shop-web/index.html`（仓内路径仅文件名），沿用现有订单场景。PILOT_PROJECTS 键为 repo_key，path 为命名空间/仓名，id、bot、token_id 均为数字标识。PILOT_USERS 从平台用户 ID 映射到 GitLab 人员数字 ID。内部 GitLab 可用根 HTTPS origin，企业 CA 通过 PILOT_CA 只读挂载。API / Worker 实际读取 ORCHESTRAIL_GITLAB_BASE_URL、ORCHESTRAIL_GITLAB_CA_BUNDLE、ORCHESTRAIL_GITLAB_PROJECTS、ORCHESTRAIL_GITLAB_USERS。
4. 由凭据管理系统在禁 swap 的内存文件系统 `INJECT` 按下表分目录投递，文件名为变量名，内容只在运行期加载。禁止写入仓库、磁盘、Compose 环境配置、命令参数或日志。禁止 shell 跟踪、代理调试、请求体采集和 core dump。挂载目录只给对应服务 UID 读取，应用 UID 为 10001。数据库连接使用 `postgresql+psycopg`，目标为本机 15432 的 orchestrail，按角色分别提供 URL。PG 首启创建库，运维按既有审批预置独立应用账号和授权，应用不得持有表所有者或超级用户权限。迁移使用独立所有者。PG 与 Temporal 自动初始化共用本栈 PG 引导账号，仅适合专机试点。

| 内存目录 | 文件名和用途 |
| --- | --- |
| pg | password，PG 及 Temporal 引导 |
| db | ORCHESTRAIL_DATABASE_URL，Alembic 迁移 |
| root | MINIO_ROOT_USER、MINIO_ROOT_PASSWORD，仅存储服务 |
| bootstrap | 同 root，加 CLEAN_ACCESS_KEY、CLEAN_SECRET_KEY、QUARANTINE_ACCESS_KEY、QUARANTINE_SECRET_KEY。三套值必须独立。仅一次性初始化容器使用 |
| api | ORCHESTRAIL_DATABASE_URL、CLEAN_ACCESS_KEY、CLEAN_SECRET_KEY、ORCHESTRAIL_GITLAB_OBSERVER、对应的 ORCHESTRAIL_GITLAB_TOKEN_ORDER_API 和/或 ORCHESTRAIL_GITLAB_TOKEN_SHOP_WEB、ORCHESTRAIL_OIDC_CLIENT_SECRET、ORCHESTRAIL_OIDC_STATE_SECRET（随机，至少 32 字符） |
| worker | 同 api 的数据库、普通桶和 GitLab 配置，去掉 OIDC 两项 |
| review | ORCHESTRAIL_DATABASE_URL、QUARANTINE_ACCESS_KEY、QUARANTINE_SECRET_KEY。只授权会话、项目、角色、任务和材料查询、材料共享锁与 control_audit 追加 |
| tls | fullchain.pem、key.pem，仅网关。gitlab-ca.pem 是另行放在 PILOT_CA 的公开 CA 束 |

不要在普通服务挂载上级目录。启动器 [start](start) 读取服务自己的目录。API、Worker 不得收到隔离桶或 S3 管理员身份。首次部署需使用全新的隔离桶、用户和策略，无其他 ACL / 组授权。独立 [init.py](init.py) 使用 Admin SDK 初始化桶、固定探测对象及仅本桶列举、位置、对象读写删除策略，参考 [MinIO 管理路由](https://github.com/minio/minio/blob/RELEASE.2025-09-07T16-13-09Z/cmd/admin-router.go)。普通服务只通过私有 Unix socket 投递隔离材料、核验双向拒绝或清理已替换对象。Nginx 仅把隔离原件 GET 送至 review。review 重新鉴权、核验非本人非开发者和独立安全员、追加不可修改的审计。普通副本仍由 API 提供。禁止开放内部 /ingest、/check、/replaced。不要启用匿名访问或对象版本保留，避免替换后保留可读旧版。探针 HEAD 各自的固定对象，并要求对方固定对象返回 AccessDenied，不能替代全面 IAM 评审。参考 [S3 HeadObject 权限语义](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html)。

## 启动与退出

从仓库根目录执行。第一行可独立静态检查。余下命令只在有授权、模板替换和内存挂载完成后运行。非秘密配置示例位置为 /run/pilot/config.env。

```sh
docker compose --env-file deploy/.env.pilot.example -f deploy/docker-compose.pilot.yml config -q
pilot_compose() { docker compose --env-file /run/pilot/config.env -f deploy/docker-compose.pilot.yml "$@"; }
test -s frontend/dist/index.html
pilot_compose config -q
pilot_compose build api temporal
pilot_compose up -d pg minio temporal
pilot_compose up --exit-code-from migrate --no-deps migrate
pilot_compose up --exit-code-from buckets --no-deps buckets
pilot_compose up -d review api worker nginx
pilot_compose ps -a
pilot_compose exec -T api /app/start python -m orchestrail_v2.infra.preflight
pilot_compose exec -T api /app/start python -m orchestrail_v2.infra.preflight --json
pilot_compose exec -T nginx nginx -t
```

等待 PG healthy 再迁移。使用 Alembic upgrade head，复核 0004。首次迁移后、放行用户前由授权管理员配置组织、用户、项目、仓库节点、已审核策略、项目角色和材料权限，以及 admission 中本人的 write、accept 等授权。生产不会导入演示数据。先检查预检全部 READY、HTTPS 下 /v2/health 与 /v2/me、独立安全复查和 /v2/admin/infra-readiness，再由获准人员运行试点。预检不执行写入、建桶、启动容器或签发审批。停止前先暂停新单、等待在途写入完成并核对所有未知写入，停止预览租约后执行：

```sh
pilot_compose down
```

保留数据库、对象和工作区卷。独立 daemon 的预览由 Worker 到期或结案清理，容器另设自停保护；异常掉电后核对残留 net-run 网络和租约。不得用全局 prune 清理其他作业。

## 接入边界

- **GitLab v4**。使用 [令牌 self](https://docs.gitlab.com/api/personal_access_tokens/)、[项目令牌明细](https://docs.gitlab.com/api/project_access_tokens/)、[账号](https://docs.gitlab.com/api/users/)、[有效成员](https://docs.gitlab.com/api/project_members/)、[分支](https://docs.gitlab.com/api/branches/)与[保护规则](https://docs.gitlab.com/api/protected_branches/)。self 自 GitLab 15.5 起提供，不能假定每个实例均允许项目令牌调用。兼容门槛以实际字段和授权为准。观察身份只允许 read_api，需能读令牌明细及成员；交付身份必须为项目绑定 bot、严格 api + write_repository、Developer 30，不能以 scopes 推断实际合并能力。普通 /user 可能不含 is_admin，此时要求观察接口 /users/:id 明确返回 false。缺字段、观察权不足、自定义角色不明、继承或分页无法判定时阻断，不能为了通过校验提高交付身份权限。19.7 文档新增 role，有值时要求 Developer。main 必须受保护，can_push=false，push 和 merge 规则均只允许禁止或 Maintainer 以上，拒绝额外用户、组、角色、部署密钥、通配规则及覆盖交付源分支的规则。[多条分支规则按较宽松权限生效](https://docs.gitlab.com/user/project/repository/branches/protected/)。校核对象为 main，未保护的普通分支上 Developer 的固有权限不等于全实例无合并能力。仅适用受控沙箱。仅接受快进合入后与已测提交一致的修复基线。推送和 MR 写请求不自动重试，响应不明锁止，远端短暂查无结果继续阻塞。保留 Git 受控非强推、审批 24h、目标漂移及每次写前复核。
- **Docker**。ORCHESTRAIL_DOCKER_IMAGE 有值时才选择适配器。每 Run 独立 bridge、无特权、只读根、受测数据经 stdin 入 tmpfs、回环随机端口。租约经授权 /preview 访问，保存提交、原镜像 ID、服务配置和数据指纹。还原以原始 Git 对象重建相同内容，不接受切换后端、损坏、共享不可恢复外部库或新镜像替代。未配置时为回环模式；显式选择 Docker 后不可用则阻断，不自动降级。
- **Temporal**。ORCHESTRAIL_TEMPORAL、ORCHESTRAIL_TEMPORAL_NAMESPACE 和 ORCHESTRAIL_TEMPORAL_TASK_QUEUE 指定服务、命名空间和单节点固定队列。启动 `uv run python -m orchestrail_v2.api.worker`，与本地 tick 共用 pending/advance。仅显式开发沙箱可离线运行。预检查 DescribeNamespace，不代表曾完成 Replay。[Worker SDK](https://docs.temporal.io/develop/python/core-application) 与 [Server 入口](https://github.com/temporalio/docker-builds/blob/main/docker/entrypoint.sh)。
- **OIDC**。按 [Discovery](https://openid.net/specs/openid-connect-discovery-1_0.html) 核验 HTTPS issuer 和元数据。PILOT_ISSUER、PILOT_CLIENT、PILOT_CALLBACK 对应 ORCHESTRAIL_OIDC_ISSUER、CLIENT_ID、CALLBACK_URL（后两项同前缀），CALLBACK_ALLOWLIST 逗号分隔且精确匹配。按 issuer + subject 预绑定，org_id 必须匹配。ORCHESTRAIL_OIDC_ROLE_CLAIM 默认 roles，数组元素默认采用平台角色名。可提供 ORCHESTRAIL_OIDC_ROLE_MAP 的 JSON 字典，例如 `{"engineer":"DEVELOPER","reviewer":"INDEPENDENT_SECURITY"}`。角色从属以同组织已分配角色为上限，多出的声明不授权，缺少既有角色拒绝登录。六类业务角色为研发、项目管理（PROJECT_MANAGER / PROJECT_POLICY_ADMIN 分开授权）、运维 OPS、安全 INDEPENDENT_SECURITY、审计 AUDITOR 和平台管理 PLATFORM_ADMIN。IdP 角色在登录时校验，进程间实时撤权以平台会话和数据库为准，不包含外部 IdP 主动推送。
- **离线预检**。在没有注入的独立环境运行 `uv run python -m orchestrail_v2.infra.preflight`，机器读取增加 `--json`。PG16、GitLab、Docker、MinIO、Temporal、OIDC 依次检查，每项等待最多 12 秒。全部 READY 返回 0，缺配置、策略异常或不可达返回 1，参数错误返回 2。没有 MinIO 端点时保留双目录。配置不完整绝不回退到共用 S3 身份。
- **验证范围**。本次只做 Compose 展开和语法检查、PG16 隔离集群、裸 Git、回环 HTTP、SDK 与命令桩。未实跑镜像构建、服务启动、内网 GitLab/OIDC、Docker、MinIO 或 Temporal。上述版本、IAM、网络、密钥投递、到期回收及 Replay 均需第二步实联复验。

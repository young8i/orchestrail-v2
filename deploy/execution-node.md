# 独立执行节点运行说明

## 进程和信任边界

默认调度为 `LOCAL_TICK`。启用独立节点时，控制 API、Outbox 中继和执行节点使用同一个已升级至 0006 的 PostgreSQL 数据库。三个进程都设置 `ORCHESTRAIL_EXECUTION=true`、`ORCHESTRAIL_DISPATCH_MODE=TEMPORAL`、`ORCHESTRAIL_TEMPORAL`、`ORCHESTRAIL_TEMPORAL_NAMESPACE` 和各自身份的 `ORCHESTRAIL_DATABASE_URL`。使用受控内网、专属命名空间和可信 TLS 通道。先运行数据库迁移，再启动独立进程。

| 进程 | 入口 | 职责 |
| --- | --- | --- |
| 控制 API | `uvicorn orchestrail_v2.api.app:app` | 沿用 OIDC、项目授权和交付审批。对外网关拒绝 `/v2/internal/`，仅专用内网监听器放行签名请求。无需 Docker 访问权 |
| 中继 | `python -m orchestrail_v2.node relay` | 按 PG 命令键向 `run-<run_id>` 发 SignalWithStart，重投未确认的命令，维护离线状态和到期租约 |
| 节点 | `python -m orchestrail_v2.node worker` | 仅监听 `orchestrail-node-<node_id>`，在本机运行受控工作树、浏览器、Docker 和签名预览服务 |
| 隔离复查 | 既有 `orchestrail_v2.infra.review.serve(origin)` 服务入口 | 单独持有隔离桶身份。其他进程只持有干净桶身份，通过受限复查套接字提交隔离材料 |

节点和中继不得持有个人登录信息。将 S3 凭据按现有单身份配置注入，节点启动后将其移出子进程环境。使用实际物理桶时为节点配置可达的受限复查桥。首批同机 REAL 工作流沿用 API 在逐仓授权后准备 Git 工作树的受控目录与现有逐写检查，API 和节点需指向相同的专用 `ORCHESTRAIL_LAB`。沙箱预览由节点按提交记录读取。跨主机注册、心跳、调度和预览协议不依赖传输 Git 凭据。跨机 REAL 工作树交接须另行配置受控卷，未核验工作树时停止写入。

## 节点参数

在控制 API 和节点上分别用 `ORCHESTRAIL_NODE_TRUST_FILE` 指向当前身份独占、权限 0600 的绝对 JSON 文件。文件以节点 ID 为键，每条记录含 `org_id`、独立随机签名密钥 `key`（至少 32 字符）和精确的预览基址 `endpoint`。每个工作进程只配置自身的记录。预览基址为回环 HTTP 或内网 HTTPS 的 IP 字面量与显式端口，禁止路径、重定向、查询串、代理和嵌入式身份。HTTPS 证书需覆盖该 IP 并由系统信任，私有 CA 可通过 ORCHESTRAIL_NODE_CA_FILE 指定。节点 HTTPS 服务使用 `ORCHESTRAIL_NODE_CERT_FILE` 和 `ORCHESTRAIL_NODE_KEY_FILE`。

执行节点还需要以下参数。

- `ORCHESTRAIL_NODE` 对应项目就绪仓库的同一节点 ID。`ORCHESTRAIL_NODE_DEPLOYMENT` 可为 `LOCAL_ISOLATED` 或 `REMOTE_NODE`。`ORCHESTRAIL_NODE_SLOTS` 为 1 到 256 的并发上限。
- `ORCHESTRAIL_NODE_CONTROL` 指定受控内网 API 基址，校验规则与预览基址一致。所有 POST 使用逐节点 HMAC-SHA256，签名输入依次为 POST、节点 ID、请求路径、Unix 秒、一次性随机值和原始请求体，各项以换行分隔。接收方拒绝用户身份头、过期签名和重放。
- `ORCHESTRAIL_DOCKER_IMAGE` 为预置的 sha256 镜像摘要。镜像需有 Python 解释器。容器使用非 Root 用户、只读根、独立网络和回环端口。未确认 Docker 就绪时停止接单。
- 项目设置 `admission.allowed_browser_runners` 和 `default_browser_runner`。默认使用无头 `playwright_chromium`。`deterministic_stub` 仅供离线沙箱模拟交付。REAL 仍须显式项目开关、本人映射、逐次授权和交付批准。

## Ego Lite 测试环境

仅在专用的测试系统账户下启动桌面实例，账户名为 `orchestrail-ego` 或 `ot-ego`，可带连字符和小写字母数字后缀。为该实例预置全新一次性测试 Profile。禁止复用个人实例或登录态。

`ORCHESTRAIL_EGO_TEST_PROFILE_FILE` 指向该账户家目录下独占的 0700 目录内的 0600 JSON 文件。字段包括 `account`、指向专用可执行文件的绝对路径 `cli`、`profile_id`、`purpose=ISOLATED_EPHEMERAL`、布尔值为真的 `dedicated_instance` 和 `fresh_profile`。执行前校验操作系统身份、文件归属、实例用途和 CLI 版本。每个 Profile 的使用记录、创建时的 TaskSpace ID 与排他锁保存在同一受控目录中，切勿删除记录复用 Profile。一次任务结束后由测试环境提供新的独立 Profile。登录、验证码或其他人工步骤只允许本人在原窗口操作，完成后通过任务操作 RETRY 交回。若实例、Profile 或原租约无法确认，保留阻断状态。

## 恢复

节点每 15 秒上报健康状态。超过 90 秒的节点离线，已有任务保留原绑定。DRAIN 停止接单，RESUME 恢复接单，均须运维或管理员提供原因和幂等键。节点重连后本人可用 RETRY 原地恢复。未确认的 Temporal 命令保持 DISPATCHING，中继按原命令键补发，节点仅执行已确认且尚未消费的命令。原修订重开时校验原节点、槽位和批准记录，再由 Outbox 发送 NODE_REOPEN 唤醒流程。失联取消须由独立运维人员核实停机证据，心跳恢复不释放槽位。预览到期或停止后由节点回收，原版重启校验提交、镜像、配置和测试数据摘要。无法恢复时返回 SNAPSHOT_RESTORE_UNAVAILABLE。

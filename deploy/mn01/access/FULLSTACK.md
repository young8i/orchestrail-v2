# 196 私有安装与轮换清单

仅供另行授权的新部署窗口使用。仓库不放凭据、私钥、设备材料或实际账户映射。现有安装不得重跑初始化或建库。上线前单独评审旧库角色、PG 本地映射、数据备份和回退方案。

## 安装核对

- 在专用安装根目录运行 [setup.py](setup.py) 的 `init`，仅适用于已初始化空 PG 数据目录的新实例。根目录、`private`、`private/infra` 及其子目录、`run` 均由服务属主独占，权限 `0700`。配置文件为同一属主的 `0600` 单链接普通文件。配置目录只放清单内文件，禁止链接和额外备份。由受控渠道落盘，不放入 plist、命令行、终端历史或日志。
- [injection.py](injection.py) 生成 `storage` 和 `runtime` 的固定回环地址、协议、Temporal 命名空间和队列。另在 `runtime/ORCHESTRAIL_DOCKER_IMAGE` 提供已审核本机镜像 ID，格式为 `sha256:` 加 64 位小写十六进制。镜像应含 Python，支持只读根卷及 `65534:65534`。预检只读核对，启动时禁止拉取。
- 在 `private/infra/clean` 仅放 `CLEAN_ACCESS_KEY`、`CLEAN_SECRET_KEY`，在 `review` 仅放 `QUARANTINE_ACCESS_KEY`、`QUARANTINE_SECRET_KEY`。RustFS 分别授权 `evidence-clean` 与 `evidence-quarantine`，各桶预置无敏感内容的 `orchestrail-permission-check`。各身份可查本桶及标记，反向查另一桶标记必须是 `AccessDenied`。拒绝用未找到或网络异常代替权限证据。
- `private/infra/gitlab` 文件均以 `ORCHESTRAIL_GITLAB_` 开头。`USERS` 为单行 JSON，将 `developer196` 映射到本人在 GitLab 的正整数用户 ID。`PROJECTS` 为单行 JSON，键为 `order-api`、`shop-web`，各含完整 `path`、整数 `id`、`bot`、`token_id`。仅允许 `mall-core` 下同名项目。分别提供 `TOKEN_ORDER_API`、`TOKEN_SHOP_WEB`，精确授权 Developer 30 和 `api`、`write_repository`。只读观察身份选用 `OBSERVER_ORDER_API` 与 `OBSERVER_SHOP_WEB` 两份项目凭据，或单份 `OBSERVER`，仅限 `read_api`。将受信 CA 的 PEM 内容直接置于 `CA_BUNDLE`。预检须复核本人、机器人、成员权限、保护分支与 GitLab 返回的可归属的管理员接口 403。
- 本人设备登记 `private/device.pub`。按需在 `private/infra/identities` 分别登记 `security196.pub`、`audit196.pub`、`ops196.pub`。三者对应独立安全员、审计员和运维。每人使用不同设备私钥，文件只含 P-256 非压缩公钥点。登录核对同一次挑战，使用本人设备签署原始请求，提交 DER 签名。角色由公钥、OIDC 主体与库内互斥项目角色绑定。开发者确认工具只对应开发者。
- 在新库首次启动 PG 后，使用 [service.py](service.py) 的 `provision` 一次性建立项目、角色和授权。默认 `admission.real_delivery_allowed` 为布尔 `false`。开启需单独批准项目策略，使用布尔 `true`，任务仍须显式选 `REAL`、逐仓授权、本人批准受测版本并通过每次 D2 复核。默认模拟交付零远端写入，不能进入验收。
- 模型独立授权文件为 `run/engineer-direct-197.enabled`。仅有旧演示授权时保留原模板限制。通用双仓任务须另行授权 [direct197.py](direct197.py) 中的 `FULL_APPROVAL`。更换授权范围后需在批准窗口重启相关服务。`manage disable-direct` 可即时撤销，不能用于变更项目交付开关。
- [manage](manage) 管理 db、issuer、review、api、worker、web 六个服务。`status` 核对服务、`0600` 的 `run/review.sock`、Worker 心跳和 API 健康。`preflight` 包含 PG 的七项只读核验必须全绿。管理面仅返回六项基础服务和两项扩展状态。本阶段沿用单 Worker 轮询，独立节点和浏览器驱动未注册，扩展项显示 `NOT_CONFIGURED`。

## TLS 轮换与 CA 分发

1. 登记各证书责任人、SAN、签发方、公开证书指纹与到期日。初始叶证书有效期 30 天。每日执行 `manage tls-check`，提前准备续签，剩余不超过 7 天或链、SAN、私钥匹配失败时停止发布。
2. 在隔离的私有暂存目录准备新材料。`edge` 需覆盖入口 IP，`issuer` 需覆盖回环 IP 和 `localhost`。各组分别保管 `-ca.pem` 信任链、`.pem` 叶证书及中间链、`.key` 本地私钥。用 [setup.py](setup.py) 的 `checked_tls` 验证暂存根目录，私钥始终留在服务端。
3. 通过独立可信渠道核对新 CA 指纹。受控浏览器仅分发入口 CA，API 和边缘代理仅为 OIDC 上游信任 issuer CA，GitLab CA 仅由 API 的 HTTPS 客户端和 Git 子进程使用。轮换根证书时先部署双信任链，确认覆盖后再切换叶证书。严禁关闭主机名、链或证书校验。
4. 在批准的维护窗口保留受限旧版本，停用相关入口，作为一组替换证书、信任链和密钥。复跑 `tls-check` 和 Nginx 配置校验，重启相关服务并验证入口、OIDC 登录回调、GitLab 只读核验、`status` 和 `preflight`。失败即恢复整组旧材料和信任，重新验证。若旧密钥已泄露，禁止回退该密钥。
5. 确认所有使用方已切换，移除旧信任、销毁过期密钥并按签发策略吊销旧证书。仅记录时间、结果和公开证书指纹。

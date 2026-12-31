# Orchestrail V2 平台管理台「业务项目与仓库可视化接入」API 与错误码契约

**版本**　v1.2（独立 L3 批判审查与签核对齐版 · 100% 向后兼容增量契约 · **2026-12-31 已签核：O1=A, O2=B, O3=A, O4=A** · 衔接 `contracts/openapi.json` v2.3 / 基线 `2dc7402` · 对应产品事项 237） · 更新于 2026-12-31  
**关联文档**　[实施计划](../plans/v2-web-project-onboarding-plan.md) · [交互流程规范](../design/v2-web-project-onboarding-ux-flows.md) · [增量界面规范](../design/v2-web-project-onboarding-ui-spec.md) · [通用单仓/多仓 API 契约](api-contract-v2-generic-business-repo.md) · [V2-3 API 契约](api-contract-v2-3-pilot.md) · [产品决策](../decisions/architecture-decisions.md) · [文档目录](../README.md)

> **单一来源（SSOT）与零破坏兼容声明**：
> - 本契约在 `main`（`2dc7402724543e7890572eae7174337177a7573a`）已冻结的 `contracts/openapi.json`（`info.version = "2.3"`，含 **63 个路径键 / 65 个操作、183 个 Schema、7 类无正文 SSE 帧、56 个语义错误码**）基础上，作为 **Wave W-1（后端）与 Wave W-2（前端）并行开发的唯一真源契约**，增量定义 **6 个新路径键 / 9 个管理台操作（`63 → 69` 路径键、`65 → 74` 操作：2 条只读 GET + 7 条受控写/探测 POST/PATCH）**、1 项向后兼容可选能力字段与 **9 个新增语义错误码（`56 → 65` 码）**。
> - **零破坏兼容承诺**：既有 **63 个路径键**、**183 个 Schema**、**7 类 SSE 帧**、**56 个错误码**及 `mall-core` 离线/演示模式**零破坏性变更**；旧版前端忽略新增可选字段即可继续正常工作。
> - **零泄密与只写不回显硬红线**：
>   1. 所有双机器人令牌字段（`delivery_token`、`observer_token`）严格 **write-only**，**永不**出现在任何 HTTP 响应、错误 `details`、`OperationRow.response_json`、`AuditRow.record`（SQL 表 `control_audit`）、SSE 帧、服务端日志或 OpenAPI 示例中（**不返回原值、不返回前缀/后缀子串、不返回长度、不返回哈希/指纹**）；
>   2. 响应 Schema 与后端投影字段名显式避开 `tests/test_secret_redaction_guard.py:12-27` 的 AST 污点关键词（使用 `bots_configured`、`bot_binding_state`、`member_bindings`，绝不将 `credential*`/`secret*`/`users` 传入输出路径），全面继承并扩展现有 **294+ 项零子串防泄密测试**；
>   3. **严禁**引入任何 MR 自动合并/部署接口（[V2-019](../decisions/architecture-decisions.md#v2-019)），**严禁**引入 V2-4 后移项（[V2-096](../decisions/architecture-decisions.md#v2-096) / [V2-056](../decisions/architecture-decisions.md#v2-056) / [V2-058](../decisions/architecture-decisions.md#v2-058)），新接入项目**始终默认 `SIMULATION`（`real_delivery_allowed = false`，零远端写入）**。

---

## 1. 公共安全头、鉴权、幂等与并发契约

### 1.1 鉴权与能力声明（向后兼容扩展 `GET /v2/me`）

- 延续 `src/orchestrail_v2/api/auth.py:178-221` 的 `GET /v2/me` 响应结构，`capabilities` 新增 1 个可选布尔字段：
  - `can_manage_project_onboarding?: boolean`（当且仅当当前用户在当前组织具备 `PLATFORM_ADMIN` 角色时为 `true`，见决策 [O1](../plans/v2-web-project-onboarding-plan.md#o1)）。
- **角色访问矩阵与最小可见范围**：

| 端点类别 | `PLATFORM_ADMIN` | `AUDITOR` / `OPS` / `PROJECT_MANAGER` | 普通 `DEVELOPER` / `INDEPENDENT_SECURITY` |
| --- | :---: | :---: | :---: |
| `GET /v2/admin/projects`、`GET /v2/admin/projects/{project_id}` | 读写全组织项目（脱敏元数据，无明文令牌）；返回可选运维附加限制列表 `allowed_intranet_http_origins` 与 `available_members` | **仅限本人拥有角色的已授权项目只读**（对齐 `governance.py:258,308` 作用域收敛）；省略 `allowed_intranet_http_origins` 与 `available_members` | `403 ROLE_FORBIDDEN` |
| 7 条写/探测接口（`POST/PATCH /v2/admin/projects*`） | 允许（仍受 `mall-core` 不可变保护） | `403 ROLE_FORBIDDEN` | `403 ROLE_FORBIDDEN` |

- **绝不授予任务代办权**：`PLATFORM_ADMIN` 角色仍受 `V2-102` 单人负责隔离约束，不具备任何他人任务的查看、方案确认、交付确认或验收代办权。

### 1.2 传输、CSRF/Origin、幂等与并发乐观锁

| 机制 | 强制要求 | 对应源码接缝 |
| --- | --- | --- |
| **同源 HTTPS 与应用层 CSRF/Origin 防护** | 生产环境（`not sandbox`）**在应用层 `app.py` 统一安装中间件**（不再仅依赖 `mn01` Nginx）：对所有非 `GET`/`HEAD` 请求强制校验 `Origin == ORCHESTRAIL_PUBLIC_ORIGIN`（或与 OIDC 回调同源）且 `Sec-Fetch-Site ∈ {same-origin, none}`；禁止 `X-Actor-Id`；统一注入 `Cache-Control: no-store`、`X-Content-Type-Options: nosniff`、`Referrer-Policy: no-referrer` | `src/orchestrail_v2/api/app.py`（Wave W-1 新增中间件）、`src/orchestrail_v2/api/errors.py:201-218`、`deploy/mn01/access/edge.conf:25-55`、`deploy/mn01/access/service.py:293-334` |
| **幂等键（7 条写/探测接口必填）** | 请求头 `Idempotency-Key`（1..128 字符、无空白、不含敏感凭据或本次提交的任意令牌子串）。含写一次令牌的接口，其 `idempotency_operations.payload_hash` **严禁**对明文令牌取摘要，仅对规范化非敏感业务字段（含 `delivery_token_id`、`observer_token_id` 等数字 ID）计算指纹，防同键异载荷重放（`409 IDEMPOTENCY_PAYLOAD_MISMATCH`） | `src/orchestrail_v2/api/auth.py:34-36`、`src/orchestrail_v2/api/control.py:268-395` |
| **并发乐观锁** | 更新配置、轮换凭据、切换生命周期时请求体必填 `expected_config_version: integer (>= 1)`；与服务端当前 `ProjectRow` 配置版本不符时返回 `409 STALE_PROJECT_CONFIG_VERSION`（`retryable: true`）并附 `details.current_config_version` | `src/orchestrail_v2/api/errors.py:183-197`（Wave W-1 显式尊重 `retryable` 参数） |
| **请求体大小与探针限流** | 应用层中间件强制单次管理台请求体 ≤ `128 KiB`（兼容 `edge.conf:44` `client_max_body_size 256k`），CA PEM ≤ `32 KiB`，`repos` 数量 `1..16`，每个仓库命令步骤 ≤ `6` 个槽位；`verify` 与 `remote-inspect` 限流 `10 次/分钟/管理员`（超限返回 `429 ADMIN_PROBE_RATE_LIMITED`），上游响应流式读取严格上限 `1 MiB` | `src/orchestrail_v2/delivery/builtin_gitlab.py`（Wave W-1 流式读取限额）、`deploy/mn01/access/edge.conf:44` |

---

## 2. 公共 Schema 与枚举定义（SSOT）

### 2.1 新增枚举

```json
{
  "ProjectSourceKind": ["BUILTIN_DEMO", "WEB_MANAGED", "CLI_MANAGED"],
  "ProjectOnboardingStatus": ["DRAFT", "VERIFIED", "ACTIVE_SIMULATION", "DISABLED", "REVOKED"],
  "LastVerifyStatus": ["UNVERIFIED", "PASS", "FAIL"],
  "Step1CheckCode": [
    "TRANSPORT_SECURITY",
    "OBSERVER_BOT_POLICY",
    "DELIVERY_BOT_POLICY",
    "TARGET_BRANCH_PROTECTION",
    "HUMAN_MEMBER_MAPPING",
    "R1_COMMAND_PROFILE"
  ],
  "Step1CheckStatus": ["PASS", "FAIL", "SKIPPED"],
  "ProjectLifecycleAction": ["ENABLE_SIMULATION", "DISABLE", "WITHDRAW"]
}
```

### 2.2 脱敏项目列表项 `AdminProjectSummary`

```json
{
  "project_id": "hospital-case-management",
  "org_id": "org-clinical",
  "name": "医院病历管理系统",
  "source_kind": "WEB_MANAGED",
  "managed_via_web": true,
  "deletable": true,
  "onboarding_status": "ACTIVE_SIMULATION",
  "readiness_status": "READY",
  "config_version": 3,
  "policy_version": "policy-v1.0",
  "repo_topology": "SINGLE_REPO",
  "repo_count": 1,
  "remote_origin_redacted": "http://10.67.76.72:8888",
  "transport_policy": "CONTROLLED_INTRANET_HTTP",
  "preview_mode": "HEADLESS_CHECKS_ONLY",
  "default_delivery_mode": "SIMULATION",
  "real_delivery_allowed": false,
  "bots_configured": true,
  "last_verify_status": "PASS",
  "last_verify_at": "2026-12-31T13:10:00Z",
  "updated_at": "2026-12-31T13:12:00Z",
  "updated_by": "admin-zhang"
}
```

### 2.3 脱敏仓库配置与绑定状态 `AdminRepoConfigView`

> **只写不回显与 AST 零污点约束**：仅返回数字 ID、布尔存在态与轮换时间，**绝不**返回 `delivery_token`、`observer_token`、长度、掩码片段或任何指纹；字段名采用 `bot_binding_state` 与 `bots_configured`，严格通过 `tests/test_secret_redaction_guard.py:12-27` 静态污点扫描（仅合法业务数字 ID `delivery_token_id`、`observer_token_id` 被显式豁免）。

```json
{
  "repo_key": "hospital_case_management",
  "display_name": "病历管理主仓",
  "project_path": "crb/hospital_case_management",
  "gitlab_project_id": 42,
  "target_branch": "main",
  "node_selector": "mn01-node-01",
  "repo_role": "MODIFIABLE",
  "workspace_kind": "REAL_GIT",
  "baseline": null,
  "bot_user_id": 108,
  "delivery_token_id": 501,
  "observer_bot_id": 109,
  "observer_token_id": 502,
  "bot_binding_state": {
    "delivery_configured": true,
    "observer_configured": true,
    "last_rotated_at": "2026-12-31T13:05:00Z"
  }
}
```

### 2.4 R1 受控命令白名单配置 `AdminCommandStepInput` / `AdminCommandProfileInput`

严格对齐 `src/orchestrail_v2/runner/profile.py:25-115`（`shell=False`、禁用危险解释器/命令、参数禁 shell 元字符、必填 `reviewed_files` 64 位小写 SHA-256）：

```json
{
  "profile_version": "cmd-v1",
  "config_source": "CONTROL_PLANE_ALLOWLIST",
  "steps": [
    {
      "repo_key": "hospital_case_management",
      "slot": "build",
      "argv": ["mvn", "-B", "-DskipTests", "compile"],
      "cwd": ".",
      "timeout_seconds": 300,
      "reviewed_files": {
        "pom.xml": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
      }
    },
    {
      "repo_key": "hospital_case_management",
      "slot": "unit_test",
      "argv": ["mvn", "-B", "test"],
      "cwd": ".",
      "timeout_seconds": 300,
      "reviewed_files": {
        "pom.xml": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
      }
    }
  ]
}
```

### 2.5 成员实名映射 `MemberBindingView` & `MemberBindingInput`

> 遵循 `src/orchestrail_v2/infra/gitlab_transition.py:25-51`（禁止 `DEMO` 清单账号与 `mn01-pilot-`/`demo-` 前缀）与 `m2_registry.py:216-243`（仅绑定当前组织已预置 OIDC 身份的实名账号，且不可跨角色混用）。

```json
{
  "actor_id": "chen-dev",
  "gitlab_user_id": 77,
  "project_role": "DEVELOPER",
  "rights": {
    "write_repos": ["hospital_case_management"],
    "deliver_repos": ["hospital_case_management"],
    "accept_repos": ["hospital_case_management"]
  }
}
```

### 2.6 脱敏 Step-1 只读连通核验报告 `Step1VerifyReport`

> **零泄密诊断契约**：所有 `summary` 与 `remediation` 均从后端固定静态目录映射生成，**严禁**拼接远端 GitLab HTTP 响应正文、原始 HTTP Header、异常 `str(exc)`、重定向 `Location` URL 或凭据子串。

```json
{
  "verify_id": "vrf-9f8e7d6c5b4a",
  "project_id": "hospital-case-management",
  "config_version": 3,
  "overall_status": "PASS",
  "onboarding_status": "VERIFIED",
  "verified_at": "2026-12-31T13:10:00Z",
  "duration_ms": 1480,
  "remote_writes": 0,
  "can_enable_simulation": true,
  "repositories": [
    {
      "repo_key": "hospital_case_management",
      "project_path": "crb/hospital_case_management",
      "target_branch": "main",
      "status": "PASS",
      "checks": [
        {
          "check_code": "TRANSPORT_SECURITY",
          "label": "传输安全与内网私网校验策略",
          "status": "PASS",
          "reason_code": null,
          "summary": "受控内网 HTTP 已通过 RFC1918 私网 IPv4+显式端口校验（未设附加运维白名单或已命中可选收紧围栏），已锁禁跳转与禁代理",
          "remediation": null
        },
        {
          "check_code": "OBSERVER_BOT_POLICY",
          "label": "观察机器人只读权限（Maintainer / read_api）",
          "status": "PASS",
          "reason_code": null,
          "summary": "观察机器人身份活跃、非管理员、仅具项目级 read_api 权限且未过期",
          "remediation": null
        },
        {
          "check_code": "DELIVERY_BOT_POLICY",
          "label": "交付机器人最小权限（Developer / api+write_repository）",
          "status": "PASS",
          "reason_code": null,
          "summary": "交付机器人身份活跃、非管理员、权限精确匹配且与观察/本人身份互斥",
          "remediation": null
        },
        {
          "check_code": "TARGET_BRANCH_PROTECTION",
          "label": "目标分支保护与禁直推策略",
          "status": "PASS",
          "reason_code": null,
          "summary": "受保护分支 main 存在、禁强推、交付机器人不可直推且无非法通配规则",
          "remediation": null
        },
        {
          "check_code": "HUMAN_MEMBER_MAPPING",
          "label": "实名开发者成员与权限核验",
          "status": "PASS",
          "reason_code": null,
          "summary": "已登记 1 位实名开发者均处于活跃状态且具备仓库项目成员资格",
          "remediation": null
        },
        {
          "check_code": "R1_COMMAND_PROFILE",
          "label": "R1 受控命令白名单与受审文件摘要",
          "status": "PASS",
          "reason_code": null,
          "summary": "已校验 build 与 unit_test 必选槽位、argv 白名单及 1 项受审文件 SHA-256 一致",
          "remediation": null
        }
      ]
    }
  ]
}
```

- **状态跃迁规则**：当 `overall_status == "PASS"` 且当前 `onboarding_status == "DRAFT"` 时，服务端原子推进 `onboarding_status` 至 `"VERIFIED"`（若已处于 `"ACTIVE_SIMULATION"` 则保持 `"ACTIVE_SIMULATION"` 不降级）；若 `overall_status == "FAIL"` 则记录 `last_verify_status = "FAIL"`。
- 当任一项为 `FAIL` 时，`reason_code` 仅允许输出固定枚举值（例如 `OBSERVER_SCOPE_TOO_WIDE`、`DELIVERY_TOKEN_EXPIRED`、`TARGET_BRANCH_UNPROTECTED`、`BOT_CAN_PUSH_TARGET`、`WILDCARD_PROTECTED_BRANCH`、`HUMAN_NOT_PROJECT_MEMBER`、`ORIGIN_NOT_ALLOWLISTED`、`HTTPS_LOOPBACK_OR_LINK_LOCAL_BLOCKED`、`UPSTREAM_UNREACHABLE_OR_401`、`R1_REVIEWED_FILE_MISMATCH`），前端按固定指引展示中文修复建议。

---

## 3. 新增管理台端点清单（6 个新路径键 / 9 个操作，`63 → 69` 路径键、`65 → 74` 操作）

| # | 方法与路径 | 鉴权角色 | 幂等 / 并发头 | 成功状态 | 用途与安全边界 |
| --- | --- | --- | --- | :---: | --- |
| 1 | `GET /v2/admin/projects` | `PLATFORM_ADMIN`（全组织）或 `AUDITOR`/`OPS`/`PROJECT_MANAGER`（仅本人有角色的项目） | — | `200` | 返回项目治理清单（区分内置不可删 `mall-core` 与业务项目）、可选执行节点目录；仅 `can_manage == true` 时返回可选附加限制列表 `allowed_intranet_http_origins`（空数组表示放行全部合法 RFC1918 私网 IPv4:port，非空时仅放行白名单内精确原点）与 `available_members` |
| 2 | `GET /v2/admin/projects/{project_id}` | 同上（非 `PLATFORM_ADMIN` 须具该项目角色） | — | `200` | 返回单项目完整脱敏治理详情（含 `config_version`、1..N 仓库与 `bot_binding_state`、`member_bindings`、R1 `command_profile`、`ca_bundle_configured`、`last_step1_report`、只读标志） |
| 3 | `POST /v2/admin/projects` | `PLATFORM_ADMIN` | `Idempotency-Key` | `201` | 新建 1..N 仓真实业务项目；接收写一次不回显的双机器人令牌，原子写入受控私有托管层 + PG `ProjectRow`；强制 `real_delivery_allowed = false`、`onboarding_status = "DRAFT"` |
| 4 | `PATCH /v2/admin/projects/{project_id}` | `PLATFORM_ADMIN` | `Idempotency-Key` + `expected_config_version` | `200` | 修改项目非凭据配置（名称、1..N 仓库、目标分支、节点、R1 命令白名单、预览模式、成员映射、CA PEM）；`mall-core` 返回 `403 PROTECTED_PROJECT_IMMUTABLE`；变更关键远端/分支/成员/R1 命令后自动重置 `last_verify_status = "UNVERIFIED"` |
| 5 | `POST /v2/admin/projects/{project_id}/credentials/rotate` | `PLATFORM_ADMIN` | `Idempotency-Key` + `expected_config_version` | `200` | 只写不回显轮换指定仓库（或全部仓库）双机器人令牌与机器人/令牌 ID，必填 `reason`；严禁与旧令牌或跨项目凭据重复（`422 CREDENTIAL_REUSE_FORBIDDEN`）；原子替换托管文件并热刷新 `ProjectGitLab` |
| 6 | `POST /v2/admin/projects/{project_id}/verify` | `PLATFORM_ADMIN` | `Idempotency-Key` | `200` | 一键执行全仓（或指定 `repo_keys`）只读 Step-1 连通与 D2 策略核验（替代命令行 `m1.py step1`），严格 0 远端写入、60s 总超时上限、限流 10 次/分钟；返回 `Step1VerifyReport` 并落库脱敏核验结论（`DRAFT → VERIFIED`） |
| 7 | `POST /v2/admin/projects/{project_id}/remote-inspect` | `PLATFORM_ADMIN` | `Idempotency-Key` | `200` | 已存项目态只读辅助填表（决策 [O4](../plans/v2-web-project-onboarding-plan.md#o4)）：复用已托管凭据拉取受保护分支列表与指定相对路径清单文件（≤ 10 个、流式上限 1 MiB）SHA-256，不传令牌、0 落盘、限流 10 次/分钟 |
| 8 | `POST /v2/admin/projects/_draft/remote-inspect` | `PLATFORM_ADMIN` | `Idempotency-Key` | `200` | 新建草稿态只读辅助填表（决策 [O4](../plans/v2-web-project-onboarding-plan.md#o4)）：使用当次请求内瞬时 `draft_connection` 凭据执行与 #7 相同的受限只读拉取，受 O2=B 私网/SSRF 硬边界（及可选附加收紧围栏）+ 流式 1 MiB + 限流约束，计算完摘要后于 `finally` 立即销毁瞬时凭据、零落盘零回显 |
| 9 | `POST /v2/admin/projects/{project_id}/lifecycle` | `PLATFORM_ADMIN` | `Idempotency-Key` + `expected_config_version` | `200` | 显式生命周期转换：`ENABLE_SIMULATION`（要求当前 `config_version` 对应的 Step-1 核验 24h 内 `PASS`，启用 `SIMULATION` 试点，保持 `real_delivery_allowed = false`）、`DISABLE`（停用接单）、`WITHDRAW`（须二次输入 `confirm_project_id` + `reason`，无活动 Run 时撤出项目、原子清理托管凭据目录、撤销角色与材料读取权并热卸载适配器） |

---

## 4. 核心端点请求与响应 Schema 详述

### 4.1 `GET /v2/admin/projects`

**响应 `200`**（当 `can_manage == false` 时，`allowed_intranet_http_origins` 与 `available_members` 置为 `[]` 或省略；按 **O2 = 方案 B**，`allowed_intranet_http_origins` 映射服务端可选附加收紧围栏 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`——**空数组 `[]` 表示未配置附加收紧，放行全部合法 RFC1918 私网 IPv4:port；非空数组表示运维启用了附加收紧围栏，仅放行清单内精确原点，前端同时展示为快捷芯片/提示**）：

```json
{
  "actor": { "id": "admin-zhang", "name": "张管理员", "dept": "平台研发", "email": "admin@corp.internal", "org_id": "org-clinical" },
  "can_manage": true,
  "allowed_intranet_http_origins": [],
  "available_nodes": [
    { "node_id": "mn01-node-01", "os_family": "darwin", "status": "ONLINE", "supported_projects": [] }
  ],
  "available_members": [
    { "actor_id": "chen-dev", "name": "陈医生端研发", "dept": "临床系统", "eligible_roles": ["DEVELOPER"] },
    { "actor_id": "lin-sec", "name": "林独立安全", "dept": "信息安全", "eligible_roles": ["INDEPENDENT_SECURITY"] }
  ],
  "items": [
    { "...": "AdminProjectSummary (含受保护只读 mall-core 与已录入业务项目)" }
  ]
}
```

### 4.2 `POST /v2/admin/projects`（创建业务项目 · Write-Only 令牌提交）

**请求体**：

```json
{
  "project_id": "hospital-case-management",
  "name": "医院病历管理系统",
  "policy_version": "policy-v1.0",
  "transport_policy": "CONTROLLED_INTRANET_HTTP",
  "origin": "http://10.67.76.72:8888",
  "confirm_intranet_http_risk": true,
  "ca_bundle_pem": null,
  "preview_mode": "HEADLESS_CHECKS_ONLY",
  "admission_flags": {
    "read_allowed": true,
    "preview": false,
    "report": true
  },
  "repos": [
    {
      "repo_key": "hospital_case_management",
      "display_name": "病历管理主仓",
      "project_path": "crb/hospital_case_management",
      "gitlab_project_id": 42,
      "target_branch": "main",
      "node_selector": "mn01-node-01",
      "repo_role": "MODIFIABLE",
      "baseline": null,
      "bot_user_id": 108,
      "delivery_token_id": 501,
      "observer_bot_id": 109,
      "observer_token_id": 502,
      "delivery_token": "<WRITE_ONLY_NEVER_ECHOED>",
      "observer_token": "<WRITE_ONLY_NEVER_ECHOED>"
    }
  ],
  "member_bindings": [
    {
      "actor_id": "chen-dev",
      "gitlab_user_id": 77,
      "project_role": "DEVELOPER",
      "rights": {
        "write_repos": ["hospital_case_management"],
        "deliver_repos": ["hospital_case_management"],
        "accept_repos": ["hospital_case_management"]
      }
    }
  ],
  "command_profile": {
    "profile_version": "cmd-v1",
    "config_source": "CONTROL_PLANE_ALLOWLIST",
    "steps": [
      {
        "repo_key": "hospital_case_management",
        "slot": "build",
        "argv": ["mvn", "-B", "-DskipTests", "compile"],
        "cwd": ".",
        "timeout_seconds": 300,
        "reviewed_files": {
          "pom.xml": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        }
      },
      {
        "repo_key": "hospital_case_management",
        "slot": "unit_test",
        "argv": ["mvn", "-B", "test"],
        "cwd": ".",
        "timeout_seconds": 300,
        "reviewed_files": {
          "pom.xml": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
        }
      }
    ]
  },
  "change_reason": "首批业务单仓可视化接入（SIMULATION 试点）"
}
```

**服务端硬校验不变量**：
1. `project_id` 严禁为 `mall-core`（大小写不敏感）且必须通过 `named_actor()` 与 `registry.identifier()`；
2. `repos` 至少包含 1 个 `MODIFIABLE` 仓库，`repo_key` 不得与演示仓（`order-api`/`shop-web`/`mall-gateway`）重名；跨项目 `(origin, gitlab_project_id)` 与 `(origin, project_path.casefold())` 全局唯一；
3. **传输与 SSRF 校验（已签核 O2 = 方案 B）**：
   - 当 `transport_policy == "CONTROLLED_INTRANET_HTTP"` 时：`origin` 必须为合法 **RFC1918 私网 IPv4**（`10.0.0.0/8`、`172.16.0.0/12`、`192.168.0.0/16`）加显式端口（`1..65535`），严禁公网 IP、域名、链路本地（`169.254.0.0/16`）、回环地址（生产态禁止 `127.0.0.0/8` / `::1`）与组播/未指定地址；同时必须满足 `confirm_intranet_http_risk === true`、`ca_bundle_pem === null` 与四把硬锁（`origin == pin`、`follow_redirects=False`、`trust_env=False`、禁代理环境变量）。若服务端额外设置了非空 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST`，则作为**可选附加收紧围栏**生效，`origin` 须精确命中该清单；默认未配置（空列表）时放行全部合法 RFC1918 私网 IPv4:port。任一条件不满足均返回 `422 INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED`；
   - 当 `transport_policy == "HTTPS_STRICT"` 时：出站连接期强制执行 DNS 解析与 IP 钉扎，物理硬拒回环（`127.0.0.0/8`、`::1`）、链路本地（`169.254.0.0/16`、`fe80::/10`）、组播、未指定地址与 IPv4 映射 IPv6，杜绝 HTTPS SSRF 与 DNS Rebinding；放行合法公网与 RFC1918 私网 HTTPS，并强制严格 TLS 校验证书（支持可选企业 `ca_bundle_pem`），违规返回 `422 INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED`；
4. 所有 `delivery_token` 与 `observer_token` 满足 ASCII 可打印、无空白、长度 `≥ 16`、仓内/项目内/跨项目全局互异、且不得出现在任何非凭据字段或 `Idempotency-Key` 中；
5. `command_profile` 全量通过 `src/orchestrail_v2/runner/profile.py:profile()` 与 `TOOLS` 白名单校验（`shell=False`、必选 `build` + `unit_test`、`reviewed_files` 非空且 64 位小写 hex）；
6. **强制锁定默认模拟交付**：Pydantic `extra="forbid"` 禁止传入 `real_delivery_allowed`，落库固定 `real_delivery_allowed = false`、`onboarding_status = "DRAFT"`、`readiness_status = "PENDING_VERIFY"`。

**响应 `201`**：返回 `AdminProjectDetail`（**零令牌字段**，含 `operation_id`、`config_version: 1`、`onboarding_status: "DRAFT"`）。

### 4.3 `POST /v2/admin/projects/{project_id}/credentials/rotate`

**请求体**：

```json
{
  "expected_config_version": 3,
  "reason": "按季度安全策略轮换病历仓双机器人令牌",
  "rotations": [
    {
      "repo_key": "hospital_case_management",
      "bot_user_id": 208,
      "delivery_token_id": 601,
      "observer_bot_id": 209,
      "observer_token_id": 602,
      "delivery_token": "<WRITE_ONLY_NEW_DELIVERY_TOKEN>",
      "observer_token": "<WRITE_ONLY_NEW_OBSERVER_TOKEN>"
    }
  ]
}
```

**响应 `200`**：返回更新后的 `AdminProjectDetail`（`config_version` 递增、`last_verify_status: "UNVERIFIED"`、`bot_binding_state.last_rotated_at` 更新，**零令牌回显**）。

### 4.4 `POST /v2/admin/projects/{project_id}/remote-inspect` 与 `POST /v2/admin/projects/_draft/remote-inspect`

用于 O4 辅助填表：只读拉取目标仓受保护分支清单与受审构建清单文件的 SHA-256 摘要（在 `GenericGitLabAdapter.get()` 显式白名单放行只读路由 `repository/files/<urlencoded_path>/raw?ref=<target_branch>`，且强制流式读取上限 `1 MiB`）。

**请求体（已存项目态无需再传令牌；草稿态 `_draft` 需随请求传瞬时内存令牌）**：

```json
{
  "repo_key": "hospital_case_management",
  "target_branch": "main",
  "file_paths": ["pom.xml"],
  "draft_connection": null
}
```

> 当路由为 `POST /v2/admin/projects/_draft/remote-inspect` 时，`draft_connection` 必填 `{ transport_policy, origin, confirm_intranet_http_risk, ca_bundle_pem?, project_path, gitlab_project_id, delivery_token, observer_token }`，仅用于当次只读请求并立即在 `finally` 中释放，**零落盘、零入库、零响应回显**。

**响应 `200`**：

```json
{
  "inspected_at": "2026-12-31T13:08:00Z",
  "remote_writes": 0,
  "protected_branches": [
    {
      "name": "main",
      "allow_force_push": false,
      "bot_can_push": false,
      "compliant": true
    }
  ],
  "reviewed_files": [
    {
      "path": "pom.xml",
      "found": true,
      "sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "size_bytes": 4128,
      "ref_commit": "9c2e41b8a0f31234567890abcdef1234567890ab"
    }
  ]
}
```

### 4.5 `POST /v2/admin/projects/{project_id}/lifecycle`

**请求体**：

```json
{
  "action": "ENABLE_SIMULATION",
  "expected_config_version": 3,
  "reason": "Step-1 只读核验全绿，启用 SIMULATION 试点",
  "confirm_project_id": null
}
```

- `ENABLE_SIMULATION`：核对 `last_verify_status == "PASS"` 且 `last_verify_config_version == current_config_version` 且 `verified_at` 在 24 小时内，否则返回 `422 PROJECT_VERIFY_REQUIRED`；成功后置 `onboarding_status = "ACTIVE_SIMULATION"`、`readiness_status = "READY"`、`real_delivery_allowed = false`，并同步生效至 `GET /v2/projects` 与 `POST /v2/tasks`。
- `DISABLE`：置 `onboarding_status = "DISABLED"`、`readiness_status = "DISABLED"`，阻断新建任务与新 Run，已有历史与审计只读保留。
- `WITHDRAW`：要求 `confirm_project_id === project_id` 且必填 `reason`；存在活动 Run 时返回 `409 PROJECT_HAS_ACTIVE_RUNS`；通过后置 `REVOKED`、原子移除私有托管目录、吊销该项目下 `UserAccessRow` 与角色绑定、热卸载 `ProjectGitLab` 适配器并落不可变审计。

---

## 5. 与既有端点及 `mn01` 运行态的热同步衔接契约

| 既有接口 / 运行组件 | 接入与热同步契约 |
| --- | --- |
| **`GET /v2/projects`**（`src/orchestrail_v2/api/app.py:471-485`） | **Wave W-1 同步新增 `ProjectRow.readiness_status == "READY"` 过滤条件**（当前代码仅按 `ProjectRoleRow` 过滤），确保 `DRAFT` / `DISABLED` / `REVOKED` 业务项目绝不泄漏到普通研发工作台下拉列表 |
| **`GET /v2/projects/{project_id}/readiness`**（`app.py:487-503`） | 启用 `ACTIVE_SIMULATION` 后立即可查，实时反映最新 `repositories`、`command_profile_summary`、`preview_mode`、`transport_policy` 与 `real_delivery_allowed: false` |
| **`POST /v2/tasks`**（`src/orchestrail_v2/api/tasks.py`） | 对 `DRAFT`/`DISABLED`/`REVOKED` 项目创建任务返回 `422 ADMISSION_BLOCKED`；对已启用 `ACTIVE_SIMULATION` 的新项目零重启直接可提单、跑规划/开发/自测/审查与模拟交付 |
| **`ProjectGitLab` 引用计数租约与热刷新**（`src/orchestrail_v2/infra/gitlab.py:725-765`、`src/orchestrail_v2/node/temporal.py:62-97`） | 升级为支持 `threading.RLock` + 引用计数租约（`with pilot.lease(project_id) as adapter:`）+ `private/infra/projects.generation` 单调版本戳（**置于 `private/infra/` 而非 `projects/` 子目录内**，避免破坏 `load_projects()`）：写提交后原子替换路由项，旧 `httpx.Client` 待在途租约归零后安全关闭；`relay_once()`（`temporal.py:62-97`）与 `m2-api` 读前感知 `projects.generation` 递增时按同源锁重读 `load_projects()` 并同步 `Scope.configs` |
| **`preflight.gitlab()`**（`src/orchestrail_v2/infra/preflight.py:61-75`） | 仅对已启用 `ACTIVE_SIMULATION`（`readiness_status == "READY"`）的业务项目执行探针，不因未验证的 `DRAFT` 草稿拉低全局基础设施就绪度；空业务项目目录且无 demo 配置时返回 `NOT_CONFIGURED` |
| **`deploy/mn01/access/direct197.py:scoped_write()`**（L369-443） | 新增独立 `/v2/admin/projects*` 分支放行上述 **7 条写/探测路由**，通过 `principals()` + `roles(db, actor)` 核验 `PLATFORM_ADMIN`（不依赖已有 `ProjectRow` 或 `Scope.configs`），硬拒 `mall-core` 与 `real_delivery_allowed=true`，且不把含令牌请求体驻留为普通明文字典或日志 |

---

## 6. 新增语义错误码表（`56 → 65` 码，既有 56 码零变动）

沿用统一错误包络 `{ error: { code, message, retryable, operation_id, details } }`，既有 56 码（`42` 基础码 + `14` `BLOCKS` 码，见 `src/orchestrail_v2/api/errors.py:11-76`）零修改，增量注册以下 **9 个管理台项目接入错误码**（同步登记于 `src/orchestrail_v2/api/errors.py` 与前端错误目录；Wave W-1 修正 `errors.py:fail()` 尊重显式 `retryable` 参数）：

| HTTP | 错误码 `code` | `retryable` | `details` 脱敏结构（零凭据） | 触发场景与合规指引 |
| ---: | --- | :---: | --- | --- |
| `403` | **`PROTECTED_PROJECT_IMMUTABLE`** | `false` | `{ project_id }` | 尝试编辑、轮换、停用或撤出内置受保护演示项目 `mall-core` |
| `409` | **`PROJECT_ID_ALREADY_EXISTS`** | `false` | `{ project_id, conflict_kind }` | 项目 ID（忽略大小写）或同原点 `(gitlab_project_id / project_path)` 已被其他项目占用 |
| `409` | **`STALE_PROJECT_CONFIG_VERSION`** | `true` | `{ project_id, expected_config_version, current_config_version }` | 并发编辑、轮换或启停冲突；前端保留表单草稿，提示刷新最新配置核对差异后再提交 |
| `409` | **`PROJECT_HAS_ACTIVE_RUNS`** | `false` | `{ project_id, active_runs }` | 尝试撤出（`WITHDRAW`）存在未结束活动 Run 的业务项目；须先安全结束或取消在途任务 |
| `422` | **`INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED`** | `false` | `{ project_id?, policy_reason }` | 选用 `CONTROLLED_INTRANET_HTTP` 时触发非法地址（公网 IP、域名、链路本地 `169.254.0.0/16`、生产态回环 `127.0.0.0/8` / `::1`、组播/未指定或缺少显式端口）、未勾选明文风险二次确认，或命中非空可选运维附加围栏 `ORCHESTRAIL_CONTROLLED_HTTP_ALLOWLIST` 约束；或 `HTTPS_STRICT` 命中被禁的回环/链路本地/组播/DNS Rebinding 地址 |
| `422` | **`CREDENTIAL_REUSE_FORBIDDEN`** | `false` | `{ project_id, repo_key?, conflict_kind }` | 交付/观察令牌互重、与历史旧令牌重复、跨项目复用，或机器人/令牌数字 ID 冲突（**绝不回显令牌本身**） |
| `422` | **`PROJECT_VERIFY_REQUIRED`** | `false` | `{ project_id, config_version, last_verify_status }` | 未通过当前配置版本的 Step-1 只读连通核验（或核验已超 24h 失效）即尝试 `ENABLE_SIMULATION` |
| `429` | **`ADMIN_PROBE_RATE_LIMITED`** | `true` | `{ retry_after_seconds }` | 单管理员调用 `verify` 或 `remote-inspect` 超过每分钟 10 次上限；请等待冷却后重试 |
| `503` | **`CREDENTIAL_VAULT_UNAVAILABLE`** | `true` | `{ project_id?, reason }` | 私有 `0700`/`0600` 托管目录排他锁超时、权限异常、原子替换或热刷新失败（零半成品落盘，可安全重试） |

---

## 7. 向后兼容与零泄密契约验收清单

1. **OpenAPI 路径与 Schema 严格递增**：`contracts/openapi.json` 保留既有 **63 个路径键 / 65 个操作 / 183 Schema / 7 SSE / 56 错误码** 100% 不变，增量新增 6 个路径键 / 9 个操作（总计 **69 路径键 / 74 操作**）与 9 个错误码（总计 **65 错误码**），导出比对零意外 diff。
2. **零明文、零回显、零日志静态与动态验证**：
   - 任意写/轮换/核验/辅助拉取接口响应、错误包络、`idempotency_operations`、`control_audit`、`projects` 表及服务端 stderr/stdout 日志均不得出现合成令牌原值、任意 `≥ 8` 字符子串、令牌长度或哈希指纹；
   - `RequestValidationError`（如令牌长度不足 16 位）严禁回显输入值，仅输出字段位置 `loc`；
   - `Idempotency-Key` 携带任何本次提交的非标准格式/无前缀令牌子串时同样硬拒并零回显；
   - 新增后端模块全量通过 `tests/test_secret_redaction_guard.py` 静态 AST 污点扫描及扩展后的 **320+** 防泄密测试集。

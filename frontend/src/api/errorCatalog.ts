import {
  EXECUTION_NODE_ERROR_CATALOG,
  type ExecutionNodeErrorCode,
} from './executionNodeTypes';
import {
  GENERIC_REPO_ERROR_CATALOG,
  type GenericRepoErrorCode,
} from './genericRepoTypes';
import type { ProjectOnboardingErrorCode } from './projectOnboardingTypes';

export type KnownErrorCode =
  | ExecutionNodeErrorCode
  | GenericRepoErrorCode
  | ProjectOnboardingErrorCode
  | 'UNAUTHENTICATED'
  | 'SESSION_EXPIRED'
  | 'OIDC_CALLBACK_FAILED'
  | 'OIDC_STATE_MISMATCH'
  | 'OIDC_ACCESS_DENIED'
  | 'OWNER_ONLY_FORBIDDEN'
  | 'PERMISSION_REVOKED'
  | 'PERMISSION_INVALIDATED'
  | 'ROLE_FORBIDDEN'
  | 'QUARANTINE_OWNER_FORBIDDEN'
  | 'RESOURCE_NOT_FOUND'
  | 'TASK_NOT_FOUND'
  | 'PROJECT_NOT_FOUND'
  | 'READ_ONLY_MILESTONE_V2_1'
  | 'CLIENT_READ_ONLY_GUARD'
  | 'CLIENT_CONNECTION_LOCKED'
  | 'STALE_STATE_VERSION'
  | 'STATE_VERSION_CONFLICT'
  | 'STALE_TODO_VERSION'
  | 'TODO_VERSION_CONFLICT'
  | 'IDEMPOTENCY_PAYLOAD_MISMATCH'
  | 'ACTIVE_RUN_CONFLICT'
  | 'APPROVAL_BINDING_INVALIDATED'
  | 'AGENT_STOP_PENDING'
  | 'ADMISSION_BLOCKED'
  | 'MANDATORY_CHECK_LOCKED'
  | 'WRITE_GRANT_MISSING'
  | 'FIX_ROUNDS_EXHAUSTED'
  | 'INDEPENDENT_REVIEW_INCOMPLETE'
  | 'QUARANTINE_EVIDENCE_BLOCKED'
  | 'SAFE_STOP_EVIDENCE_REQUIRED'
  | 'EMERGENCY_HALT_ACTIVE'
  | 'SOFT_BUDGET_APPROVAL_REQUIRED'
  | 'ACCEPTANCE_ACCESS_MISSING'
  | 'REOPEN_PERMISSION_DENIED'
  | 'EVIDENCE_RETENTION_EXPIRED'
  | 'APPROVAL_EXPIRED_24H'
  | 'TARGET_BRANCH_ADVANCED'
  | 'STOP_REQUIRES_RECONCILIATION'
  | 'PARTIAL_DELIVERY_UNRECONCILED'
  | 'PREVIOUS_MR_EXTERNAL_COMMITS'
  | 'PREVIOUS_MR_STATE_UNKNOWN'
  | 'REAL_DELIVERY_NOT_ENABLED'
  | 'DELIVERY_RESULT_UNKNOWN'
  | 'ACCEPTANCE_MR_NOT_VERIFIED'
  | 'SNAPSHOT_RESTORE_UNAVAILABLE'
  | 'UNMERGED_MR_DEPENDENCY_REQUIRED'
  | 'AI_PROVIDER_UNAVAILABLE'
  | 'AI_PROVIDER_RATE_LIMITED'
  | 'AI_OUTPUT_SCHEMA_INVALID'
  | 'AI_BUDGET_HARD_LIMIT_EXCEEDED'
  | 'AI_FENCE_REJECTED'
  | 'INTERNAL_ERROR'
  | 'VALIDATION_ERROR'
  | 'NETWORK_ERROR';

export interface CodeMappingSpec {
  title: string;
  guidance: string;
  defaultRetryable: boolean;
  countsAgainstFixLimit?: boolean;
}

export const ERROR_CODE_CATALOG: Record<KnownErrorCode, CodeMappingSpec> = {
  UNAUTHENTICATED: {
    title: '未登录或会话已过期',
    guidance: '请重新登录（Cookie/OAuth 会话）后继续访问；页面未提交输入仅暂存内存，绝不写入 URL 或 localStorage。',
    defaultRetryable: false,
  },
  SESSION_EXPIRED: {
    title: '登录会话已过期',
    guidance: '受控会话已自动失效并清空页面内存，请点击「重新使用企业身份登录」重新认证。',
    defaultRetryable: false,
  },
  OIDC_CALLBACK_FAILED: {
    title: '企业身份认证（OIDC）回调失败',
    guidance: '请点击「重新使用企业身份登录」重新发起认证；若持续失败请携带 operation_id 联系运维排查。',
    defaultRetryable: true,
  },
  OIDC_STATE_MISMATCH: {
    title: '企业身份登录状态校验失败（State 不匹配）',
    guidance: '可能因登录页超时或旧回调链接重复提交所致，请重新发起企业身份登录。',
    defaultRetryable: true,
  },
  OIDC_ACCESS_DENIED: {
    title: '企业身份认证已取消或未获准访问',
    guidance: '请确认当前企业账号具备访问资格后重新使用企业身份登录。',
    defaultRetryable: false,
  },
  OWNER_ONLY_FORBIDDEN: {
    title: '无权访问：他人负责任务禁止查看与代办',
    guidance: 'Orchestrail V2 严格执行单人负责制，已隐藏正文、证据与待办，请返回本人工作台处理名下任务。',
    defaultRetryable: false,
  },
  PERMISSION_REVOKED: {
    title: '访问权限已撤销，受限内容已即时隐藏',
    guidance: '系统已清空受限材料展示并禁用全部操作按钮；请先在既有权限系统恢复访问权，再点击重读核验最新状态。',
    defaultRetryable: false,
  },
  PERMISSION_INVALIDATED: {
    title: '访问权限已失效，受限内容已即时隐藏',
    guidance: '系统已清空受限材料展示并断开事件流；请在权限恢复后重新加载核验最新状态。',
    defaultRetryable: false,
  },
  ROLE_FORBIDDEN: {
    title: '缺少该治理模块专项角色权限',
    guidance: '当前账号未获授项目配置、运维、独立安全或审计专项角色，内部配置与地址已隐藏。',
    defaultRetryable: false,
  },
  QUARANTINE_OWNER_FORBIDDEN: {
    title: '隔离原件禁止任务本人与本轮开发者查看',
    guidance: '依据安全隔离原则，原件仅可由另行授权的独立安全人员复查；请查看按原受测提交补采的脱敏合格副本。',
    defaultRetryable: false,
  },
  RESOURCE_NOT_FOUND: {
    title: '请求的资源不存在或尚未就绪',
    guidance: '请核对任务号、项目标识或待办编号是否正确，或返回本人工作台重新进入。',
    defaultRetryable: false,
  },
  TASK_NOT_FOUND: {
    title: '请求的任务不存在',
    guidance: '请核对任务编号是否正确，或返回本人工作台查看当前负责的任务列表。',
    defaultRetryable: false,
  },
  PROJECT_NOT_FOUND: {
    title: '请求的项目空间不存在',
    guidance: '请核对项目标识是否正确，或联系平台管理员确认项目接入状态。',
    defaultRetryable: false,
  },
  READ_ONLY_MILESTONE_V2_1: {
    title: '当前后端处于 V2-1 只读里程碑阶段，暂不支持写入提交',
    guidance: '当前连接的控制面仅开放只读查询，写接口将在 Wave 1 后端上线后正式启用；页面数据未受损。',
    defaultRetryable: false,
  },
  CLIENT_READ_ONLY_GUARD: {
    title: '前端只读护栏已拦截非 GET 请求',
    guidance: 'ReadOnlyApiClient 仅允许只读查询，写操作须经受控写客户端校验权限与连接态后发起。',
    defaultRetryable: false,
  },
  CLIENT_CONNECTION_LOCKED: {
    title: '连接已断开 · 待同步，前端已硬拦截本次写提交',
    guidance: 'SSE 断线或尚未完成服务端权威同步前严禁提交任何写请求；请等待重连并同步完成后重试。',
    defaultRetryable: true,
  },
  STALE_STATE_VERSION: {
    title: '任务状态版本冲突，当前页面内容已过期',
    guidance: '已保留您刚填写的内容；请先点击「刷新最新状态」核对服务端最新版本号与事实后再决定。',
    defaultRetryable: true,
  },
  STATE_VERSION_CONFLICT: {
    title: '任务状态版本冲突，当前页面内容已过期',
    guidance: '已保留您刚填写的内容；请先点击「刷新最新状态」核对服务端最新版本号与事实后再决定。',
    defaultRetryable: true,
  },
  STALE_TODO_VERSION: {
    title: '待办版本冲突，待办内容已被更新',
    guidance: '用例或待办内容已在另一窗口更新；请先点击「刷新最新状态」核对最新待办后再确认。',
    defaultRetryable: true,
  },
  TODO_VERSION_CONFLICT: {
    title: '待办版本冲突，待办内容已被更新',
    guidance: '用例或待办内容已在另一窗口更新；请先点击「刷新最新状态」核对最新待办后再确认。',
    defaultRetryable: true,
  },
  IDEMPOTENCY_PAYLOAD_MISMATCH: {
    title: '操作幂等键冲突（同键异载荷）',
    guidance: '已阻止盲目重发，请刷新原操作状态核实是否已生效后再决定下一步。',
    defaultRetryable: false,
  },
  ACTIVE_RUN_CONFLICT: {
    title: '该任务已有活动执行，无法新建并行 Run',
    guidance: '同一任务同时最多存在 1 次活动执行；请先进入当前活动 Run 查看进展或安全结束。',
    defaultRetryable: false,
  },
  APPROVAL_BINDING_INVALIDATED: {
    title: '批准绑定已失效（受测提交、目标 Head 或权限已变化）',
    guidance: '请按最新受测提交与目标分支重新执行预检并重新核对确认。',
    defaultRetryable: true,
  },
  AGENT_STOP_PENDING: {
    title: '等待执行节点返回 Agent 全单停写回执',
    guidance: '在节点确认停写并撤销旧防串写代数前，禁止开始人工改码。',
    defaultRetryable: true,
  },
  ADMISSION_BLOCKED: {
    title: '任务准入受阻，缺失必要准入条件',
    guidance: '请按缺失清单逐项补齐验收条件、读取权、环境就绪度或解除紧急停用后，再显式确认继续。',
    defaultRetryable: false,
  },
  MANDATORY_CHECK_LOCKED: {
    title: '平台必做门禁不可关闭',
    guidance: '自动化测试、独立 Agent 审查、本人确认交付与验收等平台必做项已强制锁定，配置变更已拒绝。',
    defaultRetryable: false,
  },
  WRITE_GRANT_MISSING: {
    title: '缺少一个或多个目标仓库的写权限',
    guidance: '请先在既有代码托管与权限系统补齐缺失仓库的写授权，进度将保持阻塞直至权齐。',
    defaultRetryable: false,
  },
  FIX_ROUNDS_EXHAUSTED: {
    title: '自动修复额度已用尽（3/3 轮）',
    guidance: '已锁止自动修复按钮；具备开发权时可由本人接手修复，否则保持缺权阻塞。',
    defaultRetryable: false,
  },
  INDEPENDENT_REVIEW_INCOMPLETE: {
    title: '独立 Agent 代码审查未完整覆盖全部变更',
    guidance: '禁止跳过独立审查生成交付确认；须等待独立只读审查覆盖全部变更与人工改动并输出 PASS。',
    defaultRetryable: false,
  },
  QUARANTINE_EVIDENCE_BLOCKED: {
    title: '存在未补齐合格副本的脱敏隔离原件',
    guidance: '禁止进入交付确认；请等待系统按原受测提交补采合格脱敏副本或由独立安全人员复查放行。',
    defaultRetryable: false,
  },
  SAFE_STOP_EVIDENCE_REQUIRED: {
    title: '失联任务取消缺少独立停机证据',
    guidance: '拒绝直接释放活动 Run 名额；须由获授权运维人员提交独立安全结束证明。',
    defaultRetryable: false,
  },
  EMERGENCY_HALT_ACTIVE: {
    title: '紧急停用生效中，受影响写操作已阻断',
    guidance: '项目级或跨项目紧急停用正在生效（不改写已冻结检查规则）；待解除并经本人复核后方可继续。',
    defaultRetryable: false,
  },
  SOFT_BUDGET_APPROVAL_REQUIRED: {
    title: '触发项目软预算限额，需申请单次额度放行',
    guidance: '已暂停后续 AI 调用且未扣除 3 轮自动修复次数；请经既有预算审批机制获批单次软额度后，由本人显式确认继续。',
    defaultRetryable: false,
    countsAgainstFixLimit: false,
  },
  ACCEPTANCE_ACCESS_MISSING: {
    title: '缺少三合一验收必要访问资格，已阻塞验收通过',
    guidance: '受限地址已隐藏；请先在既有权限系统恢复受测业务系统、脱敏测试报告或缺失 MR 的只读权限后点击重查。',
    defaultRetryable: false,
  },
  REOPEN_PERMISSION_DENIED: {
    title: '无权重开该任务（仅具项目提单权的原任务本人可重开）',
    guidance: '请核对当前账号是否为原任务负责人且仍具备该项目提单权，严禁他人代办重开。',
    defaultRetryable: false,
  },
  EVIDENCE_RETENTION_EXPIRED: {
    title: '普通访问期（结案后 90 天）已到期，已停止普通查看',
    guidance: '受证据留存策略约束普通入口已关闭；脱敏审计材料按策略保留至结案后 365 天（未决审计继续保留）。',
    defaultRetryable: false,
  },
  APPROVAL_EXPIRED_24H: {
    title: '真实交付批准已过期（超过 24 小时或早于授权有效期到期）',
    guidance: '已阻断远端写入；若提交与目标分支未变化，可点击「重新预检并生成交付待办」沿用有效检查重新确认。',
    defaultRetryable: true,
  },
  TARGET_BRANCH_ADVANCED: {
    title: '目标分支 Head 已前进，已暂停本次真实交付写入',
    guidance: '请核对冻结目标 Head 与远端最新 Head 的差异，按业务影响重新预检或回到复测与独立审查。',
    defaultRetryable: true,
  },
  STOP_REQUIRES_RECONCILIATION: {
    title: '已有仓库发出写入或状态不明，无法按「首次写入前停止」处理',
    guidance: '系统已暂停其余未开始仓库；请先对已发出仓库执行只读对账，严禁盲目重试或误判未写入。',
    defaultRetryable: false,
  },
  PARTIAL_DELIVERY_UNRECONCILED: {
    title: '存在写入结果未知（WRITE_UNKNOWN）的仓库未完成只读对账',
    guidance: '在全部未知结果仓库通过只读对账核清前，禁止补缺、终止部分交付或进入用户验收。',
    defaultRetryable: false,
  },
  PREVIOUS_MR_EXTERNAL_COMMITS: {
    title: '原开放 MR 源分支检测到他人新提交，已阻塞交付防止覆盖',
    guidance: '严禁强推覆盖他人代码；请查看远端提交差异，人工合入他人改动并复测重审，或改用新源分支另建 MR。',
    defaultRetryable: false,
  },
  PREVIOUS_MR_STATE_UNKNOWN: {
    title: '原 MR 远端状态不可核实或命中多个候选，已阻塞再交付',
    guidance: '请等待远端平台恢复后重新执行只读核查，确认唯一 MR 事实后再发起再交付。',
    defaultRetryable: true,
  },
  REAL_DELIVERY_NOT_ENABLED: {
    title: '项目尚未获准启用真实交付或缺少本人 GitLab 映射 / 试点配置',
    guidance:
      '真实交付任务将保持待交付阻塞，绝不静默降级为模拟完成；请核实项目已开启 real_delivery_allowed、已配置本人 GitLab 成员映射并通过 D2 权限核验。',
    defaultRetryable: false,
  },
  DELIVERY_RESULT_UNKNOWN: {
    title: '远端推送或建 MR 响应丢失（WRITE_UNKNOWN），已锁止后续写入',
    guidance: '严禁重复推送；请点击该仓库的「只读对账」核实远端权威结果后再决定补缺或终止。',
    defaultRetryable: false,
  },
  ACCEPTANCE_MR_NOT_VERIFIED: {
    title: '尚有必要的交付 MR 未核实一致，禁止进入或提交用户验收',
    guidance: '请先在交付台账完成全部必要仓库的推送与 MR 核实，确保受测提交 SHA 一致。',
    defaultRetryable: false,
  },
  SNAPSHOT_RESTORE_UNAVAILABLE: {
    title: '原受测版本镜像或测试数据快照不可还原，重启已阻塞',
    guidance: '为守住按原受测版本验收的红线，平台绝不降级替换最新分支或脏环境；请核查缺失快照并联系运维处理。',
    defaultRetryable: false,
  },
  UNMERGED_MR_DEPENDENCY_REQUIRED: {
    title: '旧版本存在尚未合并的 MR，须先确认基线依赖策略后方可重开',
    guidance: '请勾选确认默认分支未含旧 MR 变更，并明确本次重开的基线依赖处理方式后重试。',
    defaultRetryable: false,
  },
  AI_PROVIDER_UNAVAILABLE: { title: '模型服务不可达或响应超时，已安全暂停当前步骤', guidance: '本次异常未扣除 3 轮自动修复次数，且未提交任何半成品文件；请等待模型网关恢复后原地重试当前步骤，或转本人接手。', defaultRetryable: true, countsAgainstFixLimit: false },
  AI_PROVIDER_RATE_LIMITED: { title: '模型接口触发限流（429），已自动暂停当前步骤', guidance: '本次异常未扣除 3 轮自动修复次数，已保留全部进度与工作区；请等待冷却结束后点击原地重试当前步骤，或转本人接手。', defaultRetryable: true, countsAgainstFixLimit: false },
  AI_OUTPUT_SCHEMA_INVALID: { title: '模型输出未通过结构化格式校验，已拒绝落盘', guidance: '本次异常未扣除 3 轮自动修复次数，未修改任何业务代码或方案；可重新生成当前步骤、调整目标说明或转本人接手。', defaultRetryable: true, countsAgainstFixLimit: false },
  AI_BUDGET_HARD_LIMIT_EXCEEDED: { title: '触发硬预算上限熔断，本版禁止继续调用 AI', guidance: '本次熔断未扣除 3 轮自动修复次数且不可通过单次审批绕过；已保留现有工作区，具备开发权时可由本人接手完成或以失败结案。', defaultRetryable: false, countsAgainstFixLimit: false },
  AI_FENCE_REJECTED: { title: '停写栅栏已生效，在途 AI 改动已安全丢弃（工作区零写入）', guidance: '期间触发接手、取消、暂停或紧急停用，未扣除 3 轮自动修复次数；请刷新最新状态衔接后续受控流程。', defaultRetryable: false, countsAgainstFixLimit: false },
  INTERNAL_ERROR: { title: '控制面服务内部异常', guidance: '请稍后重试；若持续报错请携带 operation_id 联系平台运维排查。', defaultRetryable: true },
  VALIDATION_ERROR: { title: '请求参数或字段校验未通过', guidance: '请核对标红字段或缺失项并修正后重新提交。', defaultRetryable: false },
  NETWORK_ERROR: { title: '无法连接到控制面服务', guidance: '当前页面可能已失联，请检查网络或本地后端进程，待重连并同步权威状态后再继续。', defaultRetryable: true },
  PROTECTED_PROJECT_IMMUTABLE: {
    title: '内置受保护演示项目（mall-core）不可修改、轮换或撤出',
    guidance: '演示项目仅用于基线回归只读查看，请针对业务项目执行配置变更、令牌轮换或生命周期治理。',
    defaultRetryable: false,
  },
  PROJECT_ID_ALREADY_EXISTS: {
    title: '项目标识或同原点仓库坐标已被其他项目占用',
    guidance: '请更换唯一 project_id，或核对目标原点下的 gitlab_project_id 与 project_path 是否已接入。',
    defaultRetryable: false,
  },
  STALE_PROJECT_CONFIG_VERSION: {
    title: '项目配置版本冲突，其他管理员已更新配置',
    guidance: '已保留您刚填写的表单草稿；请先加载服务端最新配置核对差异与 config_version 后再提交。',
    defaultRetryable: true,
  },
  PROJECT_HAS_ACTIVE_RUNS: {
    title: '该项目仍存在未结束的活动执行，已阻断撤出',
    guidance: '请先安全结束或取消所有在途任务的活动 Run，再重新发起项目撤出与凭据销毁。',
    defaultRetryable: false,
  },
  INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED: {
    title: '远端原点未通过私网 HTTP / HTTPS 安全策略校验',
    guidance: '受控内网 HTTP 仅允许合法 RFC1918 私网 IPv4 加显式端口并勾选风险确认（若运维设置了附加围栏须精确命中清单）；HTTPS 严禁回环、链路本地及组播地址。',
    defaultRetryable: false,
  },
  CREDENTIAL_REUSE_FORBIDDEN: {
    title: '双机器人令牌或数字 ID 存在重复复用，已拒绝写入',
    guidance: '交付与观察令牌须全局互异且不得与旧令牌或跨项目凭据重复；请生成全新最小权限令牌后重试。',
    defaultRetryable: false,
  },
  PROJECT_VERIFY_REQUIRED: {
    title: '尚未通过当前配置版本的 Step-1 只读连通核验',
    guidance: '启用 SIMULATION 试点前须先执行一键只读连通测试并满足 6 项全绿（24 小时内有效）。',
    defaultRetryable: false,
  },
  ADMIN_PROBE_RATE_LIMITED: {
    title: '只读核验或远端拉取请求过于频繁（限流 10 次/分钟）',
    guidance: '请稍等冷却时间（retry_after_seconds）结束后重试，不会影响已保存的项目配置。',
    defaultRetryable: true,
  },
  CREDENTIAL_VAULT_UNAVAILABLE: {
    title: '受控私有凭据托管层暂不可用或原子写入超时',
    guidance: '未产生半成品写入，原有托管凭据保持完整；请稍后重试或携带 operation_id 联系运维排查。',
    defaultRetryable: true,
  },
  ...EXECUTION_NODE_ERROR_CATALOG,
  ...GENERIC_REPO_ERROR_CATALOG,
};

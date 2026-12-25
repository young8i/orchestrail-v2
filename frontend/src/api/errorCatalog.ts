export type KnownErrorCode =
  | 'UNAUTHENTICATED'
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
  | 'INTERNAL_ERROR'
  | 'VALIDATION_ERROR'
  | 'NETWORK_ERROR';

export interface CodeMappingSpec {
  title: string;
  guidance: string;
  defaultRetryable: boolean;
}

export const ERROR_CODE_CATALOG: Record<KnownErrorCode, CodeMappingSpec> = {
  UNAUTHENTICATED: {
    title: '未登录或会话已过期',
    guidance: '请重新登录（Cookie/OAuth 会话）后继续访问；页面未提交输入仅暂存内存，绝不写入 URL 或 localStorage。',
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
    guidance: '请核对估算用途与当前限额，经既有预算审批机制获批单次软额度后由本人确认继续。',
    defaultRetryable: false,
  },
  INTERNAL_ERROR: {
    title: '控制面服务内部异常',
    guidance: '请稍后重试；若持续报错请携带 operation_id 联系平台运维排查。',
    defaultRetryable: true,
  },
  VALIDATION_ERROR: {
    title: '请求参数或字段校验未通过',
    guidance: '请核对标红字段或缺失项并修正后重新提交。',
    defaultRetryable: false,
  },
  NETWORK_ERROR: {
    title: '无法连接到控制面服务',
    guidance: '当前页面可能已失联，请检查网络或本地后端进程，待重连并同步权威状态后再继续。',
    defaultRetryable: true,
  },
};

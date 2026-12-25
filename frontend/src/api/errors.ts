export interface ContractErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    retryable?: boolean;
    operation_id?: string | null;
    details?: Record<string, unknown>;
  };
  /** 兼容当前 V2-1 FastAPI HTTPException detail 格式回退解析 */
  detail?:
    | string
    | {
        code?: string;
        message?: string;
        retryable?: boolean;
        operation_id?: string | null;
        details?: Record<string, unknown>;
        [key: string]: unknown;
      }
    | Array<{ loc?: unknown[]; msg?: string; type?: string }>;
  code?: string;
  message?: string;
}

export interface ApiErrorDetails {
  current_state_version?: number | null;
  current_todo_version?: number | null;
  expected_state_version?: number | null;
  expected_todo_version?: number | null;
  missing_items?: string[];
  [key: string]: unknown;
}

/**
 * 2715c10 契约 §1.2 唯一权威错误码映射表：
 * 前端严格按 error.code 驱动阻塞态与引导，严禁对中文错误文案做字符串匹配。
 */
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
  | 'STALE_STATE_VERSION'
  | 'STALE_TODO_VERSION'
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

interface CodeMappingSpec {
  title: string;
  guidance: string;
  defaultRetryable: boolean;
}

const ERROR_CODE_CATALOG: Record<KnownErrorCode, CodeMappingSpec> = {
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
    title: '当前处于 V2-1 只读阶段，禁止写入或触发执行',
    guidance: 'Wave 0 / V2-1 仅开放只读任务工作区核查，所有写提交与对外推送将在后续阶段受控启用。',
    defaultRetryable: false,
  },
  CLIENT_READ_ONLY_GUARD: {
    title: '前端只读护栏已拦截非 GET 请求',
    guidance: 'V2-1 只读阶段严禁向控制面发起任何 POST/PUT/PATCH/DELETE 业务变更动作。',
    defaultRetryable: false,
  },
  STALE_STATE_VERSION: {
    title: '任务状态已更新，当前页面内容已过期',
    guidance: '已禁用当前提交以防乐观锁冲突；请刷新并重读服务端权威快照后再核对决定。',
    defaultRetryable: true,
  },
  STALE_TODO_VERSION: {
    title: '待办内容已更新，当前待办版本已过期',
    guidance: '请重新拉取最新待办与用例差异，经本人核对无误后再确认。',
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
    guidance: '请核对估算用途与当前限额，经既有预算审批机制获批单次软额度后继续。',
    defaultRetryable: false,
  },
  INTERNAL_ERROR: {
    title: '控制面服务内部异常',
    guidance: '请稍后重试；若持续报错请携带 operation_id 联系平台运维排查。',
    defaultRetryable: true,
  },
  VALIDATION_ERROR: {
    title: '请求参数或字段校验未通过',
    guidance: '请核对请求字段格式或刷新页面后重试。',
    defaultRetryable: false,
  },
  NETWORK_ERROR: {
    title: '无法连接到控制面服务',
    guidance: '当前页面可能已失联，请检查网络或本地后端进程，待重连并同步权威状态后再继续。',
    defaultRetryable: true,
  },
};

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly serverMessage: string;
  readonly userMessage: string;
  readonly guidance: string;
  readonly retryable: boolean;
  readonly operationId: string | null;
  readonly details?: ApiErrorDetails;

  constructor(params: {
    status: number;
    code: string;
    serverMessage: string;
    userMessage: string;
    guidance: string;
    retryable: boolean;
    operationId: string | null;
    details?: ApiErrorDetails;
  }) {
    super(params.userMessage);
    this.name = 'ApiError';
    this.status = params.status;
    this.code = params.code;
    this.serverMessage = params.serverMessage;
    this.userMessage = params.userMessage;
    this.guidance = params.guidance;
    this.retryable = params.retryable;
    this.operationId = params.operationId;
    this.details = params.details;
  }

  get isUnauthorized(): boolean {
    return this.status === 401 || this.code === 'UNAUTHENTICATED';
  }

  get isForbidden(): boolean {
    return this.status === 403;
  }

  /**
   * 仅当任务读权撤权或非本人访问任务时触发任务受限遮蔽页（区分 ROLE_FORBIDDEN / QUARANTINE_OWNER_FORBIDDEN）。
   */
  get triggersTaskIsolation(): boolean {
    return (
      this.code === 'PERMISSION_REVOKED' ||
      this.code === 'PERMISSION_INVALIDATED' ||
      this.code === 'OWNER_ONLY_FORBIDDEN'
    );
  }

  get isPermissionRevoked(): boolean {
    return this.code === 'PERMISSION_REVOKED' || this.code === 'PERMISSION_INVALIDATED';
  }

  get isVersionConflict(): boolean {
    return this.code === 'STALE_STATE_VERSION' || this.code === 'STALE_TODO_VERSION';
  }

  get isReadOnlyBlocked(): boolean {
    return this.status === 405 || this.code === 'READ_ONLY_MILESTONE_V2_1' || this.code === 'CLIENT_READ_ONLY_GUARD';
  }
}

function extractEnvelope(payload: unknown): {
  code?: string;
  message?: string;
  retryable?: boolean;
  operationId?: string | null;
  details?: ApiErrorDetails;
} {
  if (!payload || typeof payload !== 'object') {
    return {};
  }

  const obj = payload as ContractErrorEnvelope;

  // 1. 优先按 2715c10 权威 Envelope: {"error": {"code", "message", "retryable", "operation_id", "details"}}
  if (obj.error && typeof obj.error === 'object') {
    return {
      code: typeof obj.error.code === 'string' ? obj.error.code : undefined,
      message: typeof obj.error.message === 'string' ? obj.error.message : undefined,
      retryable: typeof obj.error.retryable === 'boolean' ? obj.error.retryable : undefined,
      operationId: typeof obj.error.operation_id === 'string' ? obj.error.operation_id : null,
      details:
        obj.error.details && typeof obj.error.details === 'object'
          ? (obj.error.details as ApiErrorDetails)
          : undefined,
    };
  }

  // 2. 回退兼容 V2-1 FastAPI {"detail": {"code", "message"}} 格式
  if (obj.detail && typeof obj.detail === 'object' && !Array.isArray(obj.detail)) {
    return {
      code: typeof obj.detail.code === 'string' ? obj.detail.code : obj.code,
      message: typeof obj.detail.message === 'string' ? obj.detail.message : obj.message,
      retryable: typeof obj.detail.retryable === 'boolean' ? obj.detail.retryable : undefined,
      operationId: typeof obj.detail.operation_id === 'string' ? obj.detail.operation_id : null,
      details:
        obj.detail.details && typeof obj.detail.details === 'object'
          ? (obj.detail.details as ApiErrorDetails)
          : undefined,
    };
  }

  // 3. 回退兼容 FastAPI 422 校验数组格式
  if (Array.isArray(obj.detail)) {
    const joined = obj.detail
      .map((item) => item.msg)
      .filter(Boolean)
      .join('；');
    return {
      code: obj.code ?? 'VALIDATION_ERROR',
      message: joined || obj.message,
    };
  }

  if (typeof obj.detail === 'string') {
    return {
      code: obj.code,
      message: obj.detail,
    };
  }

  return {
    code: obj.code,
    message: obj.message,
  };
}

function defaultCodeForStatus(status: number): string {
  switch (status) {
    case 0:
      return 'NETWORK_ERROR';
    case 401:
      return 'UNAUTHENTICATED';
    case 403:
      return 'OWNER_ONLY_FORBIDDEN';
    case 404:
      return 'RESOURCE_NOT_FOUND';
    case 405:
      return 'READ_ONLY_MILESTONE_V2_1';
    case 409:
      return 'STALE_STATE_VERSION';
    case 422:
      return 'VALIDATION_ERROR';
    case 428:
      return 'SOFT_BUDGET_APPROVAL_REQUIRED';
    case 500:
      return 'INTERNAL_ERROR';
    default:
      return `HTTP_${status}`;
  }
}

/**
 * 统一 API 错误拦截器：严格按 error.code 映射阻塞态、标题、可重试性与引导，禁止匹配中文文案。
 */
export function normalizeApiError(status: number, payload?: unknown): ApiError {
  const env = extractEnvelope(payload);
  const code = env.code ?? defaultCodeForStatus(status);
  const spec = ERROR_CODE_CATALOG[code as KnownErrorCode];

  if (spec) {
    return new ApiError({
      status,
      code,
      serverMessage: env.message ?? spec.title,
      userMessage: env.message || spec.title,
      guidance: spec.guidance,
      retryable: env.retryable ?? spec.defaultRetryable,
      operationId: env.operationId ?? null,
      details: env.details,
    });
  }

  return new ApiError({
    status,
    code,
    serverMessage: env.message ?? `HTTP ${status}`,
    userMessage: env.message || `服务请求失败（HTTP ${status}）`,
    guidance: '请稍后重试或携带 operation_id 联系平台维护人员排查。',
    retryable: env.retryable ?? status >= 500,
    operationId: env.operationId ?? null,
    details: env.details,
  });
}

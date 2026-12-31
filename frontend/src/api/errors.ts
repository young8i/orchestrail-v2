import { redactNodeAndBrowserText } from './executionNodeTypes';
import { ERROR_CODE_CATALOG, type KnownErrorCode } from './errorCatalog';

export type { KnownErrorCode };

export const AI_SEMANTIC_ERROR_CODES: ReadonlySet<string> = new Set([
  'AI_PROVIDER_UNAVAILABLE',
  'AI_PROVIDER_RATE_LIMITED',
  'AI_OUTPUT_SCHEMA_INVALID',
  'AI_BUDGET_HARD_LIMIT_EXCEEDED',
  'AI_FENCE_REJECTED',
]);

export const EXECUTION_NODE_ERROR_CODES: ReadonlySet<string> = new Set([
  'EXECUTION_NODE_OFFLINE',
  'EXECUTION_NODE_DRAINING',
  'TEMPORAL_DISPATCH_FAILED',
]);

export const BROWSER_RUNNER_ERROR_CODES: ReadonlySet<string> = new Set([
  'EGO_LITE_UNAVAILABLE',
  'EGO_LITE_USER_TAKEOVER',
  'EGO_LITE_PROFILE_LOCKED',
  'BROWSER_RUNNER_NOT_ALLOWED',
]);

export interface ContractErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    retryable?: boolean;
    operation_id?: string | null;
    details?: Record<string, unknown>;
  };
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
  missing_access_items?: string[];
  field_errors?: Record<string, string>;
  repo_key?: string;
  target_branch?: string;
  frozen_target_head?: string;
  current_target_head?: string;
  previous_mr_ref?: string;
  expected_head_sha?: string;
  remote_head_sha?: string;
  external_commit_count?: number;
  in_flight_or_written_repos?: string[];
  unknown_repos?: string[];
  unverified_repos?: string[];
  unmerged_mrs?: Array<{ repo_key?: string; mr_ref?: string; mr_url?: string } | string>;
  candidate_mrs?: string[];
  snapshot_manifest_ref?: string;
  lease_id?: string;
  delivery_id?: string;
  effect_key?: string;
  approved_at?: string;
  expired_at?: string;
  closed_at?: string;
  user_access_until?: string;
  audit_retain_until?: string;
  executor_mode?: string;
  role_profile?: string;
  model_id?: string;
  reason?: string;
  retry_after_seconds?: number;
  auto_retries_attempted?: number;
  counts_against_fix_limit?: boolean;
  validation_errors?: string[];
  revision_id?: string;
  spent_usd?: string;
  projected_next_usd?: string;
  hard_limit_usd?: string;
  soft_limit?: string | number;
  hard_limit?: string | number;
  estimated_cost?: string | number;
  trigger_stage?: 'ADMISSION' | 'RUNTIME' | string;
  expected_fence_token?: number;
  current_fence_token?: number;
  business_code_writes?: number;
  node_id?: string;
  run_id?: string;
  last_heartbeat_at?: string;
  safe_stop_available?: boolean;
  active_runs?: number;
  command_key?: string;
  task_queue?: string;
  outbox_status?: string;
  runner_mode?: string;
  mcp_fallback_hint?: boolean;
  task_space_name?: string;
  profile_policy?: string;
  interrupted_ac_id?: string;
  auto_retry_suppressed?: boolean;
  locked_by_hint?: string;
  requested_runner?: string;
  allowed_runners?: string[];
  project_id?: string;
  slot?: string;
  exit_code?: number | null;
  timeout_seconds?: number;
  log_artifact_id?: string | null;
  policy_reason?: string;
  expected_config_version?: number;
  current_config_version?: number;
  config_version?: number;
  conflict_kind?: string;
  last_verify_status?: string;
  [key: string]: unknown;
}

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
    return (
      this.status === 401 ||
      this.code === 'UNAUTHENTICATED' ||
      this.code === 'SESSION_EXPIRED' ||
      this.code === 'OIDC_CALLBACK_FAILED' ||
      this.code === 'OIDC_STATE_MISMATCH'
    );
  }

  get isForbidden(): boolean {
    return this.status === 403;
  }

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
    return (
      this.status === 409 &&
      (this.code === 'STALE_STATE_VERSION' ||
        this.code === 'STATE_VERSION_CONFLICT' ||
        this.code === 'STALE_TODO_VERSION' ||
        this.code === 'TODO_VERSION_CONFLICT' ||
        this.code === 'STALE_PROJECT_CONFIG_VERSION')
    );
  }

  get isReadOnlyBlocked(): boolean {
    return (
      this.status === 405 ||
      this.code === 'READ_ONLY_MILESTONE_V2_1' ||
      this.code === 'CLIENT_READ_ONLY_GUARD'
    );
  }

  get isAiError(): boolean {
    return AI_SEMANTIC_ERROR_CODES.has(this.code);
  }

  get isNodeError(): boolean {
    return EXECUTION_NODE_ERROR_CODES.has(this.code);
  }

  get isBrowserRunnerError(): boolean {
    return BROWSER_RUNNER_ERROR_CODES.has(this.code);
  }

  get isHardBudgetExceeded(): boolean {
    return this.code === 'AI_BUDGET_HARD_LIMIT_EXCEEDED';
  }

  get countsAgainstFixLimit(): boolean | null {
    if (typeof this.details?.counts_against_fix_limit === 'boolean') {
      return this.details.counts_against_fix_limit;
    }
    const spec = ERROR_CODE_CATALOG[this.code as KnownErrorCode];
    if (typeof spec?.countsAgainstFixLimit === 'boolean') {
      return spec.countsAgainstFixLimit;
    }
    return null;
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
  if (Array.isArray(obj.detail)) {
    const fieldErrors: Record<string, string> = {};
    const messages: string[] = [];
    for (const item of obj.detail) {
      if (item.msg) messages.push(item.msg);
      const lastLoc = Array.isArray(item.loc) ? String(item.loc[item.loc.length - 1] ?? '') : '';
      if (lastLoc && item.msg) fieldErrors[lastLoc] = item.msg;
    }
    return {
      code: obj.code ?? 'VALIDATION_ERROR',
      message: messages.join('；') || obj.message,
      details: Object.keys(fieldErrors).length > 0 ? { field_errors: fieldErrors } : undefined,
    };
  }
  if (typeof obj.detail === 'string') {
    return { code: obj.code, message: obj.detail };
  }
  return { code: obj.code, message: obj.message };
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
    case 429:
      return 'AI_PROVIDER_RATE_LIMITED';
    case 500:
      return 'INTERNAL_ERROR';
    case 503:
      return 'AI_PROVIDER_UNAVAILABLE';
    default:
      return `HTTP_${status}`;
  }
}

export function normalizeApiError(status: number, payload?: unknown): ApiError {
  const env = extractEnvelope(payload);
  const code = env.code ?? defaultCodeForStatus(status);
  const spec = ERROR_CODE_CATALOG[code as KnownErrorCode];

  const safeServerMessage = env.message
    ? redactNodeAndBrowserText(env.message, env.message, 280)
    : undefined;

  if (spec) {
    return new ApiError({
      status,
      code,
      serverMessage: safeServerMessage ?? spec.title,
      userMessage: safeServerMessage || spec.title,
      guidance: spec.guidance,
      retryable: env.retryable ?? spec.defaultRetryable,
      operationId: env.operationId ?? null,
      details: env.details,
    });
  }

  return new ApiError({
    status,
    code,
    serverMessage: safeServerMessage ?? `HTTP ${status}`,
    userMessage: safeServerMessage || `服务请求失败（HTTP ${status}）`,
    guidance: '请稍后重试或携带 operation_id 联系平台维护人员排查。',
    retryable: env.retryable ?? status >= 500,
    operationId: env.operationId ?? null,
    details: env.details,
  });
}

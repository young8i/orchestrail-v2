/**
 * 真实 AI 执行器增量契约类型与前端白名单脱敏清洗工具
 * 对齐 docs/architecture/api-contract-real-ai-executor.md (v1.0)
 */

export type ExecutorMode = 'deterministic' | 'openai_compat' | 'cli_agent' | 'hybrid';

export type RoleProfile = 'PLANNER' | 'CODER' | 'INDEPENDENT_REVIEWER';

export interface TokenUsage {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
  cached_tokens?: number | null;
}

export type SanitizedTraceStepAction =
  | 'LOAD_CONTEXT'
  | 'GENERATE_PLAN'
  | 'VALIDATE_SCHEMA'
  | 'GENERATE_PATCH'
  | 'VERIFY_FENCE'
  | 'APPLY_COMMIT'
  | 'RUN_REVIEW'
  | 'BUDGET_CHECK'
  | 'RETRY_BACKOFF'
  | string;

export type SanitizedTraceStepStatus =
  | 'RUNNING'
  | 'SUCCEEDED'
  | 'RETRYING'
  | 'PAUSED'
  | 'FAILED'
  | 'REJECTED_BY_FENCE'
  | string;

export interface SanitizedTraceStep {
  step_no: number;
  role_profile: RoleProfile | string;
  executor_mode: ExecutorMode | string;
  model_id: string;
  action: SanitizedTraceStepAction;
  status: SanitizedTraceStepStatus;
  summary: string;
  duration_ms?: number | null;
  occurred_at: string;
}

export type AIBudgetStatus =
  | 'OK'
  | 'SOFT_WARN'
  | 'SOFT_LIMIT_PAUSED'
  | 'HARD_LIMIT_EXCEEDED'
  | string;

export interface AIBudgetSnapshot {
  spent_usd: string;
  soft_limit_usd: string;
  hard_limit_usd: string;
  override_extra_usd?: string;
  projected_next_usd?: string | null;
  cost_estimated?: boolean;
  status: AIBudgetStatus;
}

export interface AIExecutionError {
  code: string;
  message: string;
  retryable: boolean;
  counts_against_fix_limit: boolean;
  retry_after_seconds?: number | null;
  auto_retries_attempted?: number | null;
  role_profile?: RoleProfile | string | null;
  occurred_at?: string | null;
  validation_errors?: string[];
}

export interface SseAIExecutionUpdatedPayload {
  task_id: string;
  run_id?: string | null;
  phase?: string | null;
  executor_mode?: ExecutorMode | string | null;
  role_profile?: RoleProfile | string | null;
  status?: string | null;
  step_no?: number | null;
  state_version?: number | null;
}

const AI_SECRET_PATTERNS: ReadonlyArray<{ pattern: RegExp; replacement: string }> = [
  { pattern: /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----/gi, replacement: '[已脱敏密钥]' },
  { pattern: /-----BEGIN [A-Z ]*PRIVATE KEY-----/gi, replacement: '[已脱敏密钥]' },
  { pattern: /\bsk-ant-[A-Za-z0-9_-]{8,}/gi, replacement: '[已脱敏]' },
  { pattern: /\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{8,}/gi, replacement: '[已脱敏]' },
  { pattern: /\bglpat-[A-Za-z0-9_-]{6,}/gi, replacement: '[已脱敏]' },
  { pattern: /Bearer\s+[A-Za-z0-9._~+/=-]{6,}/gi, replacement: 'Bearer [已脱敏]' },
  { pattern: /Basic\s+[A-Za-z0-9+/=]{6,}/gi, replacement: 'Basic [已脱敏]' },
  { pattern: /([a-z][a-z0-9+.-]*:\/\/[^/\s:@]+):([^/\s@]+)@/gi, replacement: '$1:[已脱敏]@' },
  {
    pattern: /\b(x-api-key|api[-_]?key|openai[_-]?api[_-]?key|anthropic[_-]?api[_-]?key|password|passwd|pwd|secret|client_secret|secret_key|access_key|token|private_key|dsn)\s*[:=]\s*([^\s,;]+)/gi,
    replacement: '$1=[已脱敏]',
  },
  { pattern: /evidence-quarantine\/[^\s,;"')]+/gi, replacement: '[隔离原件地址已隐藏]' },
];

/**
 * 仅对敏感密钥/凭据/隔离地址做兜底替换，保留正常工程摘要文本。
 */
export function redactAiSecretsOnly(input: unknown, fallback = ''): string {
  if (typeof input !== 'string') return fallback;
  let text = input;
  for (const rule of AI_SECRET_PATTERNS) {
    text = text.replace(rule.pattern, rule.replacement);
  }
  return text;
}

/**
 * 白名单文本脱敏清洗：去换行、替换 API Key / Token / Secret / DSN / 隔离原件路径并限长。
 */
export function sanitizeAiText(input: unknown, fallback = '—', maxLen = 240): string {
  if (typeof input !== 'string') return fallback;
  const compact = input.replace(/[\r\n\t]+/g, ' ').trim();
  if (!compact) return fallback;
  const redacted = redactAiSecretsOnly(compact, fallback);
  return redacted.length > maxLen ? `${redacted.slice(0, maxLen - 1)}…` : redacted;
}

/**
 * 严格白名单提取脱敏步骤，物理丢弃 raw_prompt / raw_output / api_key / diff / quarantine_body 等非白名单字段。
 */
export function sanitizeTraceStep(raw: unknown): SanitizedTraceStep | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  const stepNo = typeof r.step_no === 'number' && Number.isFinite(r.step_no) ? r.step_no : 0;
  return {
    step_no: stepNo > 0 ? Math.floor(stepNo) : 1,
    role_profile: sanitizeAiText(r.role_profile, 'CODER', 40),
    executor_mode: sanitizeAiText(r.executor_mode, 'deterministic', 40),
    model_id: sanitizeAiText(r.model_id, '—', 128),
    action: sanitizeAiText(r.action, 'STEP', 48),
    status: sanitizeAiText(r.status, 'RUNNING', 32),
    summary: sanitizeAiText(r.summary, '—', 240),
    duration_ms:
      typeof r.duration_ms === 'number' && Number.isFinite(r.duration_ms) && r.duration_ms >= 0
        ? Math.round(r.duration_ms)
        : null,
    occurred_at: sanitizeAiText(r.occurred_at, '', 48),
  };
}

export function sanitizeTraceSteps(rawList: unknown): SanitizedTraceStep[] {
  if (!Array.isArray(rawList)) return [];
  const items: SanitizedTraceStep[] = [];
  for (const entry of rawList) {
    const clean = sanitizeTraceStep(entry);
    if (clean) items.push(clean);
  }
  return items.sort((a, b) => a.step_no - b.step_no).slice(-50);
}

export function sanitizeAiError(raw: AIExecutionError | null | undefined): AIExecutionError | null {
  if (!raw || typeof raw !== 'object') return null;
  const validationErrors = Array.isArray(raw.validation_errors)
    ? raw.validation_errors.slice(0, 5).map((item) => sanitizeAiText(item, '', 180)).filter(Boolean)
    : undefined;
  return {
    code: sanitizeAiText(raw.code, 'AI_PROVIDER_UNAVAILABLE', 64),
    message: sanitizeAiText(raw.message, 'AI 执行步骤发生异常，已安全暂停', 240),
    retryable: Boolean(raw.retryable),
    counts_against_fix_limit: Boolean(raw.counts_against_fix_limit),
    retry_after_seconds:
      typeof raw.retry_after_seconds === 'number' && Number.isFinite(raw.retry_after_seconds)
        ? Math.max(0, Math.ceil(raw.retry_after_seconds))
        : null,
    auto_retries_attempted:
      typeof raw.auto_retries_attempted === 'number' && Number.isFinite(raw.auto_retries_attempted)
        ? Math.max(0, Math.floor(raw.auto_retries_attempted))
        : null,
    role_profile: raw.role_profile ? sanitizeAiText(raw.role_profile, '', 40) : null,
    occurred_at: raw.occurred_at ? sanitizeAiText(raw.occurred_at, '', 48) : null,
    ...(validationErrors && validationErrors.length > 0 ? { validation_errors: validationErrors } : {}),
  };
}

export function parseUsdAmount(value: string | number | null | undefined, fallback = 0): number {
  if (typeof value === 'number' && Number.isFinite(value)) return Math.max(0, value);
  if (typeof value === 'string') {
    const n = Number.parseFloat(value.trim());
    if (Number.isFinite(n)) return Math.max(0, n);
  }
  return fallback;
}

export function formatUsdAmount(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—';
  const n = parseUsdAmount(value, Number.NaN);
  if (!Number.isFinite(n)) return '—';
  if (n === 0) return '$0.00';
  if (n < 0.01) return `$${n.toFixed(4)}`;
  return `$${n.toFixed(n >= 1 ? 2 : 4).replace(/(\.\d{2})\d*0+$/, '$1')}`;
}

export function formatTokenCount(count: number | null | undefined): string {
  if (typeof count !== 'number' || !Number.isFinite(count) || count < 0) return '—';
  return Math.round(count).toLocaleString('en-US');
}

export function executorModeMeta(mode: string | null | undefined): {
  mode: string;
  label: string;
  shortLabel: string;
  badgeClass: string;
  isRealAi: boolean;
} {
  const norm = (mode ?? 'deterministic').trim().toLowerCase();
  switch (norm) {
    case 'openai_compat':
      return {
        mode: 'openai_compat',
        label: 'OpenAI 兼容 API（openai_compat）',
        shortLabel: 'OpenAI 兼容 API',
        badgeClass: 'badge-accent',
        isRealAi: true,
      };
    case 'cli_agent':
      return {
        mode: 'cli_agent',
        label: '受控 CLI Agent（cli_agent）',
        shortLabel: '受控 CLI Agent',
        badgeClass: 'badge-sim',
        isRealAi: true,
      };
    case 'hybrid':
      return {
        mode: 'hybrid',
        label: '混合驱动（hybrid）',
        shortLabel: '混合驱动',
        badgeClass: 'badge-accent',
        isRealAi: true,
      };
    case 'deterministic':
    default:
      return {
        mode: 'deterministic',
        label: '确定性离线执行器（deterministic）',
        shortLabel: '确定性脚本',
        badgeClass: 'badge-neutral',
        isRealAi: false,
      };
  }
}

export function roleProfileMeta(role: string | null | undefined): {
  role: string;
  label: string;
  shortTag: string;
  permissionNote: string;
} {
  const norm = (role ?? '').trim().toUpperCase();
  switch (norm) {
    case 'PLANNER':
      return {
        role: 'PLANNER',
        label: 'Planner · 只读规划',
        shortTag: 'PLAN',
        permissionNote: '只读无写入',
      };
    case 'INDEPENDENT_REVIEWER':
      return {
        role: 'INDEPENDENT_REVIEWER',
        label: 'Independent Reviewer · 独立只读审查',
        shortTag: 'REV',
        permissionNote: '独立全新会话 · 零写权',
      };
    case 'CODER':
      return {
        role: 'CODER',
        label: 'Coder · 受控改码',
        shortTag: 'CODE',
        permissionNote: '仅授权交集仓可写',
      };
    default:
      return {
        role: norm || 'EXECUTOR',
        label: '受控执行器',
        shortTag: 'EXEC',
        permissionNote: '受控沙箱',
      };
  }
}

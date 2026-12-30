/**
 * 全栈基础设施接线、独立执行节点解耦与 Ego Lite 浏览器自测契约类型、错误目录与白名单脱敏工具
 * 对齐 docs/architecture/api-contract-v2-fullstack-egolite.md (v2.0)
 */
import { redactAiSecretsOnly, sanitizeAiText } from './aiTypes';
import type { CodeMappingSpec } from './errorCatalog';

export type ExecutionNodeStatus = 'ONLINE' | 'DRAINING' | 'OFFLINE';
export type NodeDeploymentMode = 'LOCAL_ISOLATED' | 'REMOTE_NODE';
export type DispatchMode = 'LOCAL_TICK' | 'TEMPORAL';
export type OutboxDispatchStatus = 'PENDING' | 'DISPATCHING' | 'ACKED' | 'RECONCILING' | 'FAILED';
export type BrowserRunnerMode = 'playwright_chromium' | 'ego_lite' | 'deterministic_stub';
export type BrowserProfilePolicy = 'ISOLATED_EPHEMERAL' | 'NAMED_TEST_PROFILE';

export type ExecutionNodeErrorCode =
  | 'EXECUTION_NODE_OFFLINE'
  | 'EXECUTION_NODE_DRAINING'
  | 'TEMPORAL_DISPATCH_FAILED'
  | 'EGO_LITE_UNAVAILABLE'
  | 'EGO_LITE_USER_TAKEOVER'
  | 'EGO_LITE_PROFILE_LOCKED'
  | 'BROWSER_RUNNER_NOT_ALLOWED';

export interface ExecutionNodeSummary {
  node_id: string;
  status: ExecutionNodeStatus;
  deployment_mode: NodeDeploymentMode;
  temporal_task_queue: string;
  capabilities: string[];
  browser_runners: BrowserRunnerMode[];
  max_concurrency: number;
  active_runs: number;
  docker_ready: boolean;
  last_heartbeat_at: string | null;
  os_family?: 'darwin' | 'linux' | 'windows' | null;
  supported_projects?: string[];
}

export interface ExecutionNodesSummaryStats {
  online: number;
  draining: number;
  offline: number;
  total_slots: number;
  used_slots: number;
}

export interface AdminExecutionNodesResponse {
  items: ExecutionNodeSummary[];
  summary: ExecutionNodesSummaryStats;
}

export type AdminExecutionNodesResult =
  | { available: true; data: AdminExecutionNodesResponse }
  | { available: false; reason: 'NOT_ENABLED' };

export interface DrainExecutionNodeRequest {
  action: 'DRAIN' | 'RESUME';
  reason: string;
}

export interface DrainExecutionNodeResponse {
  node_id: string;
  status: ExecutionNodeStatus;
  active_runs: number;
  operation_id: string;
}

export interface TemporalDispatchRef {
  dispatch_mode: DispatchMode;
  namespace?: string | null;
  task_queue?: string | null;
  workflow_id?: string | null;
  workflow_run_id?: string | null;
  outbox_status: OutboxDispatchStatus;
  last_dispatched_at?: string | null;
}

export interface NodeExecutionError {
  code: string;
  message: string;
  retryable: boolean;
  counts_against_fix_limit: false;
  occurred_at?: string | null;
  node_id?: string | null;
  last_heartbeat_at?: string | null;
}

export interface BrowserRunEvidence {
  runner_mode: BrowserRunnerMode;
  runner_version?: string | null;
  profile_policy?: BrowserProfilePolicy | null;
  task_space_name?: string | null;
  user_takeover_detected: boolean;
  finished_cleanly: boolean;
  sanitized_screenshot_count: number;
  quarantined_count: number;
}

export interface BrowserExecutionError {
  code: string;
  message: string;
  runner_mode: BrowserRunnerMode;
  retryable: boolean;
  auto_retry_suppressed?: boolean;
  counts_against_fix_limit: false;
  interrupted_ac_id?: string | null;
  task_space_name?: string | null;
  profile_policy?: BrowserProfilePolicy | null;
  reason?: string | null;
  occurred_at?: string | null;
}

export interface SseExecutionNodeUpdatedPayload {
  task_id: string;
  run_id?: string | null;
  node_id?: string | null;
  node_status?: ExecutionNodeStatus | string | null;
  dispatch_mode?: DispatchMode | string | null;
  browser_runner_mode?: BrowserRunnerMode | string | null;
  phase?: string | null;
  state_version?: number | null;
}

export interface CleanEvidencePreview {
  blobUrl: string;
  cacheControl: string | null;
  csp: string | null;
  contentType: string | null;
}

export const EXECUTION_NODE_ERROR_CATALOG: Record<ExecutionNodeErrorCode, CodeMappingSpec> = {
  EXECUTION_NODE_OFFLINE: {
    title: '绑定执行节点已离线（保持原节点绑定，绝不静默迁移）',
    guidance:
      '本次异常未扣除 3 轮自动修复次数；请等待原节点心跳恢复后原地继续，或取消任务并由运维提交独立停机证据后再重做。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  EXECUTION_NODE_DRAINING: {
    title: '目标执行节点正在优雅下线，暂不接纳新执行',
    guidance:
      '本次异常未扣除 3 轮自动修复次数；在途执行将继续安全收尾，新执行请稍候或等待其他在线节点槽位。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  TEMPORAL_DISPATCH_FAILED: {
    title: 'Temporal 调度派发失败，命令已安全保留在控制面 Outbox',
    guidance:
      '本次异常未扣除 3 轮自动修复次数且不会产生重复 Run；系统将按幂等键对账补发，亦可手动刷新或原地重试派发。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  EGO_LITE_UNAVAILABLE: {
    title: 'Ego Lite 浏览器驱动不可达（零静默降级为 Playwright）',
    guidance:
      '本次异常未扣除 3 轮自动修复次数；请核查 Ego Lite 守护进程与受控 CLI/MCP 就绪后重新运行 Ego Lite 自测，绝不静默切回 Playwright。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  EGO_LITE_USER_TAKEOVER: {
    title: 'Ego Lite 任务空间已交由本人接管，自动化已立即停手',
    guidance:
      '本次异常未扣除 3 轮自动修复次数且绝不自动重试、不触碰个人日常标签页；请在隔离测试窗口完成后点击「已完成操作，交回并续测」。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  EGO_LITE_PROFILE_LOCKED: {
    title: '指定 Ego Lite 独立测试 Profile 正被占用（防会话串写）',
    guidance:
      '本次异常未扣除 3 轮自动修复次数；请等待前序任务完成释放后点击「稍后重试」，或改用一次性临时隔离 Profile。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  BROWSER_RUNNER_NOT_ALLOWED: {
    title: '请求的浏览器自测驱动或隔离策略未在项目允许范围内',
    guidance:
      '本次校验未扣除 3 轮自动修复次数；请改选项目允许的浏览器驱动（默认 Playwright Chromium）或联系项目管理员放开能力。',
    defaultRetryable: false,
    countsAgainstFixLimit: false,
  },
};

const EXTRA_SECRET_PATTERNS: ReadonlyArray<{ pattern: RegExp; replacement: string }> = [
  { pattern: /\b(cookie|session[_-]?id|set-cookie)\s*[:=]\s*([^\s,;]+)/gi, replacement: '$1=[已脱敏]' },
  { pattern: /\/(?:Users|home|root)\/[^\s,;'"()]+/g, replacement: '[私有路径已隐藏]' },
  { pattern: /\b1[3-9]\d{9}\b/g, replacement: '[手机号已脱敏]' },
];

export function redactNodeAndBrowserText(input: unknown, fallback = '—', maxLen = 220): string {
  if (typeof input !== 'string') return fallback;
  let text = redactAiSecretsOnly(input, fallback);
  for (const rule of EXTRA_SECRET_PATTERNS) {
    text = text.replace(rule.pattern, rule.replacement);
  }
  return sanitizeAiText(text, fallback, maxLen);
}

export function normalizeNodeStatus(raw: unknown): ExecutionNodeStatus {
  const s = typeof raw === 'string' ? raw.trim().toUpperCase() : '';
  return s === 'ONLINE' || s === 'DRAINING' ? s : 'OFFLINE';
}
export function normalizeDeploymentMode(raw: unknown): NodeDeploymentMode {
  return typeof raw === 'string' && raw.trim().toUpperCase() === 'REMOTE_NODE' ? 'REMOTE_NODE' : 'LOCAL_ISOLATED';
}
export function normalizeDispatchMode(raw: unknown): DispatchMode {
  return typeof raw === 'string' && raw.trim().toUpperCase() === 'TEMPORAL' ? 'TEMPORAL' : 'LOCAL_TICK';
}
export function normalizeOutboxStatus(raw: unknown): OutboxDispatchStatus {
  const s = typeof raw === 'string' ? raw.trim().toUpperCase() : '';
  return s === 'PENDING' || s === 'DISPATCHING' || s === 'ACKED' || s === 'RECONCILING' || s === 'FAILED' ? s : 'ACKED';
}
export function normalizeBrowserRunnerMode(raw: unknown): BrowserRunnerMode {
  const s = typeof raw === 'string' ? raw.trim().toLowerCase() : '';
  return s === 'ego_lite' || s === 'deterministic_stub' ? s : 'playwright_chromium';
}
export function normalizeBrowserProfilePolicy(raw: unknown): BrowserProfilePolicy {
  return typeof raw === 'string' && raw.trim().toUpperCase() === 'NAMED_TEST_PROFILE' ? 'NAMED_TEST_PROFILE' : 'ISOLATED_EPHEMERAL';
}

export function sanitizeExecutionNodeSummary(raw: unknown): ExecutionNodeSummary | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  const nodeId = redactNodeAndBrowserText(r.node_id, '', 64);
  if (!nodeId) return null;
  const caps = Array.isArray(r.capabilities)
    ? r.capabilities.map((c) => redactNodeAndBrowserText(c, '', 64)).filter(Boolean)
    : [];
  const runners = Array.isArray(r.browser_runners)
    ? r.browser_runners.map((b) => normalizeBrowserRunnerMode(b))
    : [];
  const maxConc = typeof r.max_concurrency === 'number' && Number.isFinite(r.max_concurrency)
    ? Math.max(1, Math.floor(r.max_concurrency))
    : 1;
  const activeRuns = typeof r.active_runs === 'number' && Number.isFinite(r.active_runs)
    ? Math.max(0, Math.floor(r.active_runs))
    : 0;
  const osRaw = typeof r.os_family === 'string' ? r.os_family.trim().toLowerCase() : '';
  const osFamily = osRaw === 'darwin' || osRaw === 'linux' || osRaw === 'windows' ? osRaw : null;
  const supportedProjects = Array.isArray(r.supported_projects)
    ? r.supported_projects.map((p) => redactNodeAndBrowserText(p, '', 64)).filter(Boolean)
    : undefined;
  return {
    node_id: nodeId,
    status: normalizeNodeStatus(r.status),
    deployment_mode: normalizeDeploymentMode(r.deployment_mode),
    temporal_task_queue: redactNodeAndBrowserText(r.temporal_task_queue, `orchestrail-node-${nodeId}`, 96),
    capabilities: caps,
    browser_runners: runners,
    max_concurrency: maxConc,
    active_runs: activeRuns,
    docker_ready: Boolean(r.docker_ready),
    last_heartbeat_at: typeof r.last_heartbeat_at === 'string' ? redactNodeAndBrowserText(r.last_heartbeat_at, '', 48) || null : null,
    ...(osFamily ? { os_family: osFamily } : {}),
    ...(supportedProjects ? { supported_projects: supportedProjects } : {}),
  };
}

export function sanitizeAdminExecutionNodesResponse(raw: unknown): AdminExecutionNodesResponse {
  const root = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const rawItems = Array.isArray(raw) ? raw : Array.isArray(root.items) ? root.items : [];
  const items = rawItems
    .map((entry) => sanitizeExecutionNodeSummary(entry))
    .filter((entry): entry is ExecutionNodeSummary => entry !== null);
  const s = root.summary && typeof root.summary === 'object' ? (root.summary as Record<string, unknown>) : {};
  const numOr = (val: unknown, fallback: number) =>
    typeof val === 'number' && Number.isFinite(val) ? Math.max(0, Math.floor(val)) : fallback;
  return {
    items,
    summary: {
      online: numOr(s.online, items.filter((n) => n.status === 'ONLINE').length),
      draining: numOr(s.draining, items.filter((n) => n.status === 'DRAINING').length),
      offline: numOr(s.offline, items.filter((n) => n.status === 'OFFLINE').length),
      total_slots: numOr(s.total_slots, items.reduce((acc, n) => acc + n.max_concurrency, 0)),
      used_slots: numOr(s.used_slots, items.reduce((acc, n) => acc + n.active_runs, 0)),
    },
  };
}

export function sanitizeTemporalDispatch(raw: unknown): TemporalDispatchRef | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return {
    dispatch_mode: normalizeDispatchMode(r.dispatch_mode),
    namespace: typeof r.namespace === 'string' ? redactNodeAndBrowserText(r.namespace, '', 64) || null : null,
    task_queue: typeof r.task_queue === 'string' ? redactNodeAndBrowserText(r.task_queue, '', 96) || null : null,
    workflow_id: typeof r.workflow_id === 'string' ? redactNodeAndBrowserText(r.workflow_id, '', 96) || null : null,
    workflow_run_id: typeof r.workflow_run_id === 'string' ? redactNodeAndBrowserText(r.workflow_run_id, '', 96) || null : null,
    outbox_status: normalizeOutboxStatus(r.outbox_status),
    last_dispatched_at: typeof r.last_dispatched_at === 'string' ? redactNodeAndBrowserText(r.last_dispatched_at, '', 48) || null : null,
  };
}

export function sanitizeBrowserRunEvidence(raw: unknown): BrowserRunEvidence | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return {
    runner_mode: normalizeBrowserRunnerMode(r.runner_mode),
    runner_version: typeof r.runner_version === 'string' ? redactNodeAndBrowserText(r.runner_version, '', 32) || null : null,
    profile_policy: r.profile_policy ? normalizeBrowserProfilePolicy(r.profile_policy) : null,
    task_space_name: typeof r.task_space_name === 'string' ? redactNodeAndBrowserText(r.task_space_name, '', 80) || null : null,
    user_takeover_detected: Boolean(r.user_takeover_detected),
    finished_cleanly: Boolean(r.finished_cleanly),
    sanitized_screenshot_count:
      typeof r.sanitized_screenshot_count === 'number' && Number.isFinite(r.sanitized_screenshot_count)
        ? Math.max(0, Math.floor(r.sanitized_screenshot_count))
        : 0,
    quarantined_count:
      typeof r.quarantined_count === 'number' && Number.isFinite(r.quarantined_count)
        ? Math.max(0, Math.floor(r.quarantined_count))
        : 0,
  };
}

export function sanitizeBrowserExecutionError(raw: unknown): BrowserExecutionError | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return {
    code: redactNodeAndBrowserText(r.code, 'EGO_LITE_UNAVAILABLE', 64),
    message: redactNodeAndBrowserText(r.message, '浏览器自测执行暂停，未扣除自动修复次数', 220),
    runner_mode: normalizeBrowserRunnerMode(r.runner_mode ?? 'ego_lite'),
    retryable: r.retryable !== false,
    auto_retry_suppressed: Boolean(r.auto_retry_suppressed),
    counts_against_fix_limit: false,
    interrupted_ac_id: typeof r.interrupted_ac_id === 'string' ? redactNodeAndBrowserText(r.interrupted_ac_id, '', 32) || null : null,
    task_space_name: typeof r.task_space_name === 'string' ? redactNodeAndBrowserText(r.task_space_name, '', 80) || null : null,
    profile_policy: r.profile_policy ? normalizeBrowserProfilePolicy(r.profile_policy) : null,
    reason: typeof r.reason === 'string' ? redactNodeAndBrowserText(r.reason, '', 120) || null : null,
    occurred_at: typeof r.occurred_at === 'string' ? redactNodeAndBrowserText(r.occurred_at, '', 48) || null : null,
  };
}

export function sanitizeNodeExecutionError(raw: unknown): NodeExecutionError | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return {
    code: redactNodeAndBrowserText(r.code, 'EXECUTION_NODE_OFFLINE', 64),
    message: redactNodeAndBrowserText(r.message, '独立执行节点或调度通道异常，未扣除自动修复次数', 220),
    retryable: r.retryable !== false,
    counts_against_fix_limit: false,
    occurred_at: typeof r.occurred_at === 'string' ? redactNodeAndBrowserText(r.occurred_at, '', 48) || null : null,
    node_id: typeof r.node_id === 'string' ? redactNodeAndBrowserText(r.node_id, '', 64) || null : null,
    last_heartbeat_at: typeof r.last_heartbeat_at === 'string' ? redactNodeAndBrowserText(r.last_heartbeat_at, '', 48) || null : null,
  };
}

export function browserRunnerMeta(
  mode: BrowserRunnerMode | string | null | undefined,
  version?: string | null,
): {
  mode: BrowserRunnerMode;
  symbol: string;
  label: string;
  shortLabel: string;
  isolationNote: string;
  badgeClass: string;
} {
  const norm = normalizeBrowserRunnerMode(mode);
  const verText = version ? ` v${version.replace(/^v/i, '')}` : '';
  if (norm === 'ego_lite') {
    return {
      mode: 'ego_lite',
      symbol: '◎',
      label: `Ego Lite${verText || ' v2.3.1'} · 独立测试 Profile（零触碰日常会话）`,
      shortLabel: `Ego Lite${verText || ' v2.3.1'}`,
      isolationNote: '独立测试 Profile 与隔离 TaskSpace，绝不读取个人日常 Cookie 或触碰 (user) 标签页',
      badgeClass: 'badge-accent browser-chip-ego',
    };
  }
  if (norm === 'deterministic_stub') {
    return {
      mode: 'deterministic_stub',
      symbol: '◇',
      label: '离线确定性测试桩（无真实浏览器）',
      shortLabel: '离线确定性测试桩',
      isolationNote: '离线 CI 确定性测试桩，不拉起真实浏览器进程',
      badgeClass: 'badge-sim',
    };
  }
  return {
    mode: 'playwright_chromium',
    symbol: '▸',
    label: 'Playwright Chromium · 无头默认自动测试',
    shortLabel: 'Playwright Chromium',
    isolationNote: '无头浏览器隔离沙箱默认自动测试路径',
    badgeClass: 'badge-neutral',
  };
}

export function executionNodeStatusMeta(status: ExecutionNodeStatus | string | null | undefined) {
  const norm = normalizeNodeStatus(status);
  if (norm === 'ONLINE') return { status: 'ONLINE' as const, symbol: '✓', label: '✓ 在线', badgeClass: 'badge-ok', textClass: 'st-ok' };
  if (norm === 'DRAINING') return { status: 'DRAINING' as const, symbol: '!', label: '! 优雅下线中', badgeClass: 'badge-warn', textClass: 'st-warn' };
  return { status: 'OFFLINE' as const, symbol: '✕', label: '✕ 离线', badgeClass: 'badge-danger', textClass: 'st-danger' };
}

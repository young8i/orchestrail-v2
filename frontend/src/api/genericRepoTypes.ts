/**
 * 通用 1..N 真实业务项目契约类型、7 个新语义错误码与脱敏工具
 * 对齐 docs/architecture/api-contract-v2-generic-business-repo.md (v1.0)
 */
import { redactAiSecretsOnly } from './aiTypes';
import type { CodeMappingSpec } from './errorCatalog';
import { redactNodeAndBrowserText } from './executionNodeTypes';
import type { Actor } from './types';
import type { BrowserRunnerMode, ExecutionNodeSummary } from './executionNodeTypes';
import type { EmergencyHaltStop } from './writeTypes';

export type RepoTopology = 'SINGLE_REPO' | 'MULTI_REPO';
export type WorkspaceKind = 'REAL_GIT' | 'SANDBOX_TEMPLATE';
export type RepoRole = 'MODIFIABLE' | 'INTEGRATION_ONLY';
export type PreviewMode = 'MANAGED_PREVIEW' | 'HEADLESS_CHECKS_ONLY';
export type GitTransportPolicy = 'HTTPS_STRICT' | 'CONTROLLED_INTRANET_HTTP';
export type NodeOsFamily = 'darwin' | 'linux' | 'windows';
export type CommandSlot =
  | 'install'
  | 'build'
  | 'lint'
  | 'unit_test'
  | 'preview_start'
  | 'preview_healthcheck'
  | string;
export type CommandStepStatus =
  | 'PASS'
  | 'ENV_COMMAND_ERROR'
  | 'COMMAND_TIMEOUT'
  | 'COMMAND_NOT_ALLOWED'
  | 'BUILD_COMPILE_FAILURE'
  | 'TEST_ASSERTION_FAILURE'
  | 'LINT_FAILURE'
  | 'QUARANTINED'
  | string;

export type GenericRepoErrorCode =
  | 'COMMAND_NOT_ALLOWED'
  | 'COMMAND_TIMEOUT'
  | 'ENV_COMMAND_ERROR'
  | 'COMMAND_PROFILE_MISSING'
  | 'GITLAB_HTTP_POLICY_VIOLATION'
  | 'REAL_REPO_MIRROR_UNAVAILABLE'
  | 'REPO_TARGET_BRANCH_INVALID';

export interface ProjectSummary {
  project_id: string;
  name: string;
  readiness_status: string;
  repo_topology?: RepoTopology;
  repo_count?: number;
  default_delivery_mode?: 'SIMULATION' | 'REAL';
  real_delivery_allowed?: boolean;
  preview_mode?: PreviewMode;
  transport_policy?: GitTransportPolicy;
  policy_version?: string;
}

export interface ProjectListResponse {
  actor?: Actor;
  items: ProjectSummary[];
  default_project_id?: string | null;
}

export interface ProjectRepoReadiness {
  repo_key: string;
  display_name?: string;
  target_branch: string;
  node: string;
  status: string;
  baseline?: string | null;
  repo_role?: RepoRole | string;
  workspace_kind?: WorkspaceKind | string;
  remote_origin_redacted?: string | null;
  project_path?: string | null;
  transport_policy?: GitTransportPolicy | string;
}

export interface ProjectCheckItem {
  key?: string;
  name: string;
  kind: 'MANDATORY' | 'PROJECT_OPTIONAL' | string;
  enabled: boolean;
  description?: string;
}

export interface ProjectReadinessResponse {
  project_id: string;
  name: string;
  policy_version: string;
  policy_updated_by?: string | null;
  policy_updated_at?: string;
  readiness_status: string;
  blocking_reasons?: string[];
  emergency_halts?: EmergencyHaltStop[];
  repositories: ProjectRepoReadiness[];
  checks: ProjectCheckItem[];
  real_delivery_allowed?: boolean;
  default_delivery_mode?: 'SIMULATION' | 'REAL';
  default_browser_runner?: BrowserRunnerMode;
  allowed_browser_runners?: BrowserRunnerMode[];
  execution_nodes?: ExecutionNodeSummary[];
  repo_topology?: RepoTopology;
  preview_mode?: PreviewMode;
  transport_policy?: GitTransportPolicy;
  command_profile_summary?: CommandProfileSummary | null;
}

export interface CommandProfileStep {
  repo_key: string;
  slot: CommandSlot;
  display_command: string;
  timeout_seconds: number;
  required: boolean;
}

export interface CommandProfileSummary {
  profile_version: string;
  config_source: 'CONTROL_PLANE_ALLOWLIST' | 'HASH_PINNED_REPO_DECLARATION' | string;
  preview_mode?: PreviewMode;
  steps: CommandProfileStep[];
}

export interface CommandStepResult {
  step_id: string;
  repo_key: string;
  slot: CommandSlot;
  status: CommandStepStatus;
  exit_code: number | null;
  duration_ms: number;
  failure_category?: 'ENV_INTERRUPTED' | 'FUNCTIONAL_FAILURE' | 'EVIDENCE_INCOMPLETE' | string | null;
  counts_against_fix_limit: boolean;
  sanitization_status: 'CLEAN' | 'QUARANTINED' | string;
  log_artifact_id?: string | null;
  truncated?: boolean;
  summary?: string | null;
}

export interface CommandLogView {
  artifact_id: string;
  task_id: string;
  run_id: string;
  round_no: number;
  repo_key: string;
  slot: CommandSlot;
  tested_commits_hash?: string | null;
  exit_code: number | null;
  duration_ms: number;
  sanitization_status: 'CLEAN' | 'QUARANTINED' | string;
  truncated: boolean;
  content: string;
}

export const GENERIC_REPO_ERROR_CATALOG: Record<GenericRepoErrorCode, CodeMappingSpec> = {
  COMMAND_NOT_ALLOWED: {
    title: '构建或自测命令未在项目白名单内，已被硬拒绝',
    guidance:
      '本次拦截未扣除 3 轮自动修复次数；平台仅允许执行控制面预审白名单 argv 命令，严禁执行仓库内未受审脚本或 AI 动态拼接命令。',
    defaultRetryable: false,
    countsAgainstFixLimit: false,
  },
  COMMAND_TIMEOUT: {
    title: '白名单构建或自测命令执行超时，已强制终止进程组',
    guidance:
      '本次超时归类为环境中断，未扣除 3 轮自动修复次数；请查看脱敏命令日志排查耗时或依赖源阻塞后原地重试。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  ENV_COMMAND_ERROR: {
    title: '构建或自测命令因运行环境异常中断',
    guidance:
      '本次环境中断未扣除 3 轮自动修复次数；请核对依赖源、工具链或节点资源状态并查看脱敏日志后原地重试。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  COMMAND_PROFILE_MISSING: {
    title: '项目尚未登记受控构建/自测白名单命令配置',
    guidance:
      '本次准入阻塞未扣除 3 轮自动修复次数；请联系项目管理员在控制面登记预审 argv 白名单命令模板后再提交规划。',
    defaultRetryable: false,
    countsAgainstFixLimit: false,
  },
  GITLAB_HTTP_POLICY_VIOLATION: {
    title: '项目远端违反 GitLab 安全传输策略（禁跳转/禁代理/禁降级）',
    guidance:
      '本次拦截未扣除 3 轮自动修复次数；默认强制 HTTPS，内网 HTTP 仅允许后端受控配置精确锁定私有 host:port，请联系管理员核实配置。',
    defaultRetryable: false,
    countsAgainstFixLimit: false,
  },
  REAL_REPO_MIRROR_UNAVAILABLE: {
    title: '执行节点无法拉取真实仓库只读镜像或创建隔离工作树',
    guidance:
      '本次异常未扣除 3 轮自动修复次数；已保留现场状态，请待远端或镜像锁恢复后重新核验准入或原地重试。',
    defaultRetryable: true,
    countsAgainstFixLimit: false,
  },
  REPO_TARGET_BRANCH_INVALID: {
    title: '项目登记的目标分支不存在或未满足保护分支策略',
    guidance:
      '本次校验未扣除 3 轮自动修复次数；请核实目标分支存在于远端且禁止强推与交付机器人直推。',
    defaultRetryable: false,
    countsAgainstFixLimit: false,
  },
};

export const GENERIC_REPO_ERROR_CODES: ReadonlySet<string> = new Set<string>(
  Object.keys(GENERIC_REPO_ERROR_CATALOG),
);

export function redactOriginSafe(raw: unknown): string | null {
  if (typeof raw !== 'string') return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const u = new URL(trimmed);
    const scheme = u.protocol.toLowerCase();
    if (scheme !== 'http:' && scheme !== 'https:') return null;
    const hostPort = u.port ? `${u.hostname}:${u.port}` : u.hostname;
    return `${scheme}//${hostPort}`;
  } catch {
    return redactNodeAndBrowserText(trimmed.replace(/\/\/[^/@]+@/g, '//'), '', 120) || null;
  }
}

export function normalizePreviewMode(raw: unknown): PreviewMode | undefined {
  const s = typeof raw === 'string' ? raw.trim().toUpperCase() : '';
  if (s === 'HEADLESS_CHECKS_ONLY') return 'HEADLESS_CHECKS_ONLY';
  if (s === 'MANAGED_PREVIEW') return 'MANAGED_PREVIEW';
  return undefined;
}

export function normalizeTransportPolicy(raw: unknown): GitTransportPolicy | undefined {
  const s = typeof raw === 'string' ? raw.trim().toUpperCase() : '';
  if (s === 'CONTROLLED_INTRANET_HTTP') return 'CONTROLLED_INTRANET_HTTP';
  if (s === 'HTTPS_STRICT') return 'HTTPS_STRICT';
  return undefined;
}

export function normalizeNodeOsFamily(raw: unknown): NodeOsFamily | null {
  const s = typeof raw === 'string' ? raw.trim().toLowerCase() : '';
  if (s === 'darwin' || s === 'linux' || s === 'windows') return s;
  return null;
}

export function formatNodeOsFamily(osFamily?: NodeOsFamily | string | null): string {
  const norm = normalizeNodeOsFamily(osFamily);
  if (norm === 'darwin') return 'macOS';
  if (norm === 'linux') return 'Linux';
  if (norm === 'windows') return 'Windows';
  return '';
}

export function resolveRepoTopology(
  readiness: Pick<ProjectReadinessResponse, 'repo_topology' | 'repositories'> | null | undefined,
): RepoTopology {
  if (readiness?.repo_topology === 'SINGLE_REPO') return 'SINGLE_REPO';
  if (readiness?.repo_topology === 'MULTI_REPO') return 'MULTI_REPO';
  return readiness && readiness.repositories.length === 1 ? 'SINGLE_REPO' : 'MULTI_REPO';
}

export function sanitizeCommandSteps(raw: unknown): CommandStepResult[] {
  if (!Array.isArray(raw)) return [];
  const list: CommandStepResult[] = [];
  for (let i = 0; i < raw.length; i += 1) {
    const item = raw[i];
    if (!item || typeof item !== 'object') continue;
    const r = item as Record<string, unknown>;
    const status = redactNodeAndBrowserText(r.status, 'PASS', 48).toUpperCase();
    const sanitization =
      typeof r.sanitization_status === 'string'
        ? r.sanitization_status.trim().toUpperCase()
        : status === 'QUARANTINED'
          ? 'QUARANTINED'
          : 'CLEAN';
    const isQuarantined = status === 'QUARANTINED' || sanitization === 'QUARANTINED';
    list.push({
      step_id: redactNodeAndBrowserText(r.step_id, `step-${i + 1}`, 64),
      repo_key: redactNodeAndBrowserText(r.repo_key, 'repo', 80),
      slot: redactNodeAndBrowserText(r.slot, 'build', 48),
      status,
      exit_code: typeof r.exit_code === 'number' && Number.isFinite(r.exit_code) ? r.exit_code : null,
      duration_ms:
        typeof r.duration_ms === 'number' && Number.isFinite(r.duration_ms)
          ? Math.max(0, Math.floor(r.duration_ms))
          : 0,
      failure_category:
        typeof r.failure_category === 'string' ? redactNodeAndBrowserText(r.failure_category, '', 48) || null : null,
      counts_against_fix_limit: Boolean(r.counts_against_fix_limit),
      sanitization_status: sanitization,
      log_artifact_id:
        isQuarantined || typeof r.log_artifact_id !== 'string'
          ? null
          : redactNodeAndBrowserText(r.log_artifact_id, '', 96) || null,
      truncated: Boolean(r.truncated),
      summary:
        typeof r.summary === 'string' ? redactNodeAndBrowserText(r.summary, '', 200) || null : null,
    });
  }
  return list;
}

function redactMultilineLogText(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  let text = redactAiSecretsOnly(raw, '');
  text = text.replace(/\b(cookie|session[_-]?id|set-cookie)\s*[:=]\s*([^\s,;]+)/gi, '$1=[已脱敏]');
  text = text.replace(/\/(?:Users|home|root)\/[^\s,;'"()]+/g, '[私有路径已隐藏]');
  return text.slice(0, 65536);
}

export function sanitizeCommandLogView(raw: unknown): CommandLogView {
  const r = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const sanitization =
    typeof r.sanitization_status === 'string' ? r.sanitization_status.trim().toUpperCase() : 'CLEAN';
  const isQuarantined = sanitization === 'QUARANTINED';
  return {
    artifact_id: redactNodeAndBrowserText(r.artifact_id, '', 96),
    task_id: redactNodeAndBrowserText(r.task_id, '', 64),
    run_id: redactNodeAndBrowserText(r.run_id, '', 64),
    round_no: typeof r.round_no === 'number' && Number.isFinite(r.round_no) ? r.round_no : 1,
    repo_key: redactNodeAndBrowserText(r.repo_key, 'repo', 80),
    slot: redactNodeAndBrowserText(r.slot, 'build', 48),
    tested_commits_hash:
      typeof r.tested_commits_hash === 'string'
        ? redactNodeAndBrowserText(r.tested_commits_hash, '', 80) || null
        : null,
    exit_code: typeof r.exit_code === 'number' && Number.isFinite(r.exit_code) ? r.exit_code : null,
    duration_ms:
      typeof r.duration_ms === 'number' && Number.isFinite(r.duration_ms)
        ? Math.max(0, Math.floor(r.duration_ms))
        : 0,
    sanitization_status: sanitization,
    truncated: Boolean(r.truncated),
    content: isQuarantined
      ? '原始命令日志已隔离，普通入口禁止查看或下载。'
      : redactMultilineLogText(r.content),
  };
}

export function sanitizeProjectListResponse(raw: unknown): ProjectListResponse {
  const root = raw && typeof raw === 'object' ? (raw as Record<string, unknown>) : {};
  const rawItems = Array.isArray(raw) ? raw : Array.isArray(root.items) ? root.items : [];
  const items: ProjectSummary[] = [];
  for (const entry of rawItems) {
    if (!entry || typeof entry !== 'object') continue;
    const r = entry as Record<string, unknown>;
    const projectId = redactNodeAndBrowserText(r.project_id, '', 80);
    if (!projectId) continue;
    const repoCount =
      typeof r.repo_count === 'number' && Number.isFinite(r.repo_count)
        ? Math.max(0, Math.floor(r.repo_count))
        : undefined;
    const topology =
      r.repo_topology === 'SINGLE_REPO' || r.repo_topology === 'MULTI_REPO'
        ? r.repo_topology
        : repoCount === 1
          ? 'SINGLE_REPO'
          : repoCount && repoCount > 1
            ? 'MULTI_REPO'
            : undefined;
    items.push({
      project_id: projectId,
      name: redactNodeAndBrowserText(r.name, projectId, 120),
      readiness_status: redactNodeAndBrowserText(r.readiness_status, 'READY', 48),
      repo_topology: topology,
      repo_count: repoCount,
      default_delivery_mode: r.default_delivery_mode === 'REAL' ? 'REAL' : 'SIMULATION',
      real_delivery_allowed:
        typeof r.real_delivery_allowed === 'boolean' ? r.real_delivery_allowed : undefined,
      preview_mode: normalizePreviewMode(r.preview_mode),
      transport_policy: normalizeTransportPolicy(r.transport_policy),
      policy_version:
        typeof r.policy_version === 'string'
          ? redactNodeAndBrowserText(r.policy_version, '', 48) || undefined
          : undefined,
    });
  }
  return {
    actor: root.actor && typeof root.actor === 'object' ? (root.actor as Actor) : undefined,
    items,
    default_project_id:
      typeof root.default_project_id === 'string'
        ? redactNodeAndBrowserText(root.default_project_id, '', 80) || null
        : items[0]?.project_id ?? null,
  };
}

import { sanitizeTraceSteps } from './aiTypes';
import {
  normalizeBrowserProfilePolicy,
  normalizeBrowserRunnerMode,
  normalizeNodeStatus,
  redactNodeAndBrowserText,
  sanitizeBrowserExecutionError,
  sanitizeBrowserRunEvidence,
  sanitizeNodeExecutionError,
  sanitizeTemporalDispatch,
} from './executionNodeTypes';
import {
  normalizePreviewMode,
  sanitizeCommandSteps,
} from './genericRepoTypes';
import type { TaskDetailResponse } from './types';
import type { ExecutionView, HandoverConflictFile, TaskTestReportsResponse } from './wave2Types';
import type { PlanVersionDetail } from './writeTypes';

function toStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => (typeof item === 'string' ? item : item == null ? '' : String(item)))
    .filter((s) => s.length > 0);
}

/**
 * 兼容 eff7daa:contracts/openapi.json（Record<string, string>）与旧版布尔/对象格式：
 * - string 原样保留；
 * - boolean 映射为 PASS / FAIL；
 * - { status } 对象提取其状态字符串。
 */
export function normalizeOptionalChecks(raw: unknown): Record<string, string> {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return {};
  const result: Record<string, string> = {};
  for (const [key, val] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof val === 'string') {
      result[key] = val;
    } else if (typeof val === 'boolean') {
      result[key] = val ? 'PASS' : 'FAIL';
    } else if (val && typeof val === 'object' && 'status' in (val as Record<string, unknown>)) {
      const st = (val as Record<string, unknown>).status;
      result[key] = typeof st === 'string' && st.trim() ? st.trim() : 'UNKNOWN';
    } else if (val != null) {
      result[key] = String(val);
    }
  }
  return result;
}

/**
 * 兼容 ExecutionView.conflict_files（eff7daa 为 string[]）与旧版结构化冲突对象数组。
 */
export function normalizeExecutionConflictFiles(raw: unknown): string[] {
  if (!Array.isArray(raw)) return [];
  const items: string[] = [];
  for (const entry of raw) {
    if (typeof entry === 'string' && entry.trim()) {
      items.push(entry.trim());
    } else if (entry && typeof entry === 'object') {
      const rec = entry as Partial<HandoverConflictFile>;
      const path = typeof rec.file_path === 'string' ? rec.file_path.trim() : '';
      const repo = typeof rec.repo_key === 'string' ? rec.repo_key.trim() : '';
      if (repo && path) items.push(`${repo}:${path}`);
      else if (path) items.push(path);
      else if (repo) items.push(repo);
    }
  }
  return items;
}

/**
 * 展示层兼容字符串路径与结构化 HandoverConflictFile，避免字符串项导致属性空指针。
 */
export function normalizeHandoverConflictEntry(
  entry: HandoverConflictFile | string,
): HandoverConflictFile {
  if (typeof entry === 'string') {
    const idx = entry.indexOf(':');
    const repoKey = idx > 0 ? entry.slice(0, idx).trim() : 'workspace';
    const filePath = idx > 0 ? entry.slice(idx + 1).trim() : entry.trim();
    return {
      repo_key: repoKey || 'workspace',
      file_path: filePath || entry,
      conflict_type: 'MERGE_CONFLICT',
      summary: '检测到差异冲突或超范围变更，请在隔离工作区核对后重新交还',
    };
  }
  return {
    repo_key: entry.repo_key || 'workspace',
    file_path: entry.file_path || '—',
    conflict_type: entry.conflict_type || 'MERGE_CONFLICT',
    summary: entry.summary || '检测到差异冲突或超范围变更',
    local_diff: entry.local_diff,
    baseline_diff: entry.baseline_diff,
  };
}

/**
 * 规划期与执行期安全归一化：对 confirmed_repos、writable_repos、available_actions、
 * conflict_files、sanitized_trace_steps、optional_checks 全部提供空安全兜底。
 */
export function normalizeExecutionView(raw: ExecutionView): ExecutionView {
  const rec = (raw ?? {}) as ExecutionView & {
    repos?: unknown;
    operations?: unknown;
  };
  const confirmed = toStringArray(rec.confirmed_repos ?? rec.repos);
  const writable = toStringArray(rec.writable_repos);
  const actions = toStringArray(rec.available_actions ?? rec.operations);
  return {
    ...rec,
    run_id: rec.run_id ?? null,
    stage: typeof rec.stage === 'string' ? rec.stage : 'PLANNING',
    state_version: typeof rec.state_version === 'number' ? rec.state_version : 0,
    available_actions: actions,
    confirmed_repos: confirmed,
    writable_repos: writable,
    conflict_files: normalizeExecutionConflictFiles(rec.conflict_files),
    optional_checks: normalizeOptionalChecks(rec.optional_checks),
    sanitized_trace_steps: sanitizeTraceSteps(rec.sanitized_trace_steps),
    node_id: typeof rec.node_id === 'string' ? redactNodeAndBrowserText(rec.node_id, '', 64) || null : null,
    node_status: rec.node_status ? normalizeNodeStatus(rec.node_status) : null,
    temporal_dispatch: sanitizeTemporalDispatch(rec.temporal_dispatch),
    browser_runner_mode: rec.browser_runner_mode
      ? normalizeBrowserRunnerMode(rec.browser_runner_mode)
      : null,
    browser_profile_policy: rec.browser_profile_policy
      ? normalizeBrowserProfilePolicy(rec.browser_profile_policy)
      : null,
    last_node_error: sanitizeNodeExecutionError(rec.last_node_error),
    last_browser_error: sanitizeBrowserExecutionError(rec.last_browser_error),
  };
}

export function normalizeTestReportsResponse(raw: TaskTestReportsResponse): TaskTestReportsResponse {
  const rounds = Array.isArray(raw?.rounds)
    ? raw.rounds.map((r) => ({
        ...r,
        executed_node_id:
          typeof r.executed_node_id === 'string'
            ? redactNodeAndBrowserText(r.executed_node_id, '', 64) || null
            : null,
        browser_run: sanitizeBrowserRunEvidence(r.browser_run),
        preview_mode: normalizePreviewMode(r.preview_mode) ?? null,
        command_steps: Array.isArray(r.command_steps) ? sanitizeCommandSteps(r.command_steps) : null,
        ac_results: Array.isArray(r.ac_results) ? r.ac_results : [],
      }))
    : [];
  return {
    fix_rounds_used: typeof raw?.fix_rounds_used === 'number' ? raw.fix_rounds_used : 0,
    fix_rounds_limit: typeof raw?.fix_rounds_limit === 'number' ? raw.fix_rounds_limit : 3,
    preview_lease: raw?.preview_lease ?? null,
    rounds,
  };
}

function normalizePlanVersion(plan: PlanVersionDetail): PlanVersionDetail {
  return {
    ...plan,
    testcases: Array.isArray(plan.testcases) ? plan.testcases : [],
    confirmed_repos: toStringArray(plan.confirmed_repos),
    repo_baselines:
      plan.repo_baselines && typeof plan.repo_baselines === 'object' ? plan.repo_baselines : {},
    changed_ids: toStringArray(plan.changed_ids),
  };
}

export function normalizeTaskDetailResponse(raw: TaskDetailResponse): TaskDetailResponse {
  const normalizedRevision = raw.viewing_revision ?? raw.current_revision ?? raw.revision ?? null;
  const planVersions = Array.isArray(raw.plan_versions)
    ? raw.plan_versions.map(normalizePlanVersion)
    : [];
  return {
    ...raw,
    revision: normalizedRevision,
    runs: Array.isArray(raw.runs) ? raw.runs : [],
    open_decisions: Array.isArray(raw.open_decisions) ? raw.open_decisions : [],
    artifacts: Array.isArray(raw.artifacts) ? raw.artifacts : [],
    delivery_repositories: Array.isArray(raw.delivery_repositories)
      ? raw.delivery_repositories
      : [],
    available_actions: toStringArray(raw.available_actions),
    plan_versions: planVersions,
    missing_admission_items: toStringArray(raw.missing_admission_items),
    emergency_halts: Array.isArray(raw.emergency_halts) ? raw.emergency_halts : [],
    handover: raw.handover
      ? {
          ...raw.handover,
          conflict_files: Array.isArray(raw.handover.conflict_files)
            ? raw.handover.conflict_files.map(normalizeHandoverConflictEntry)
            : [],
          allowed_repos: toStringArray(raw.handover.allowed_repos),
          repo_keys: toStringArray(raw.handover.repo_keys),
          missing_write_repos: toStringArray(raw.handover.missing_write_repos),
        }
      : raw.handover,
  };
}

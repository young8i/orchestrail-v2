import type { ExecutorMode, RoleProfile, TokenUsage } from './aiTypes';
import type { BrowserRunEvidence } from './executionNodeTypes';
import type { CommandStepResult, PreviewMode } from './genericRepoTypes';
import type { Pagination } from './types';
import type { AdminAuditLogRecord } from './writeTypes';

/** F-22 ~ F-24: 多轮测修矩阵、三类故障分流与隔离预览 */
export type TestOutcomeCategory =
  | 'PASS'
  | 'FUNCTIONAL_FAILURE'
  | 'ENV_INTERRUPTED'
  | 'EVIDENCE_INCOMPLETE';

export interface SanitizedScreenshotRef {
  id: string;
  title: string;
  caption?: string;
}

export interface TestAcRoundResult {
  ac_id: string;
  status: string;
  outcome_category?: TestOutcomeCategory;
  expected: string;
  actual: string;
  failure_reason?: string | null;
  sanitized_screenshots?: SanitizedScreenshotRef[];
  quarantined_count?: number;
}

export interface TestPreviewLease {
  lease_id: string;
  preview_path: string;
  expires_at: string;
  status: 'ACTIVE' | 'EXPIRED' | string;
  tested_commits_hash?: string;
  note?: string;
}

export interface TestRoundRecord {
  round_no: number;
  run_id: string;
  tested_commits_map: Record<string, string>;
  outcome_category: TestOutcomeCategory;
  env_retry_count: number;
  env_retry_limit?: number;
  counts_against_fix_limit: boolean;
  manual_code_edit?: boolean;
  summary?: string;
  executed_node_id?: string | null;
  browser_run?: BrowserRunEvidence | null;
  preview_mode?: PreviewMode | null;
  command_steps?: CommandStepResult[] | null;
  ac_results: TestAcRoundResult[];
}

export interface TaskTestReportsResponse {
  fix_rounds_used: number;
  fix_rounds_limit: number;
  preview_lease?: TestPreviewLease | null;
  rounds: TestRoundRecord[];
}

/** F-25: 独立只读审查与结构化异议复审 */
export interface ReviewIssue {
  id: string;
  severity: 'BLOCKING' | 'ADVISORY' | string;
  repo_key?: string;
  file_path?: string;
  title: string;
  detail: string;
  status?: 'OPEN' | 'OBJECTION_PENDING' | 'RESOLVED' | string;
}

export interface ReviewObjectionRecord {
  id: string;
  issue_id: string;
  facts: string;
  testcase_ref: string;
  rationale: string;
  submitted_at: string;
  status: 'PENDING_RE_REVIEW' | 'UPHELD' | 'OVERTURNED' | string;
  reviewer_reply?: string | null;
}

export interface ReviewRecord {
  review_id: string;
  reviewer_profile: string;
  reviewed_commits_map: Record<string, string>;
  covers_manual_changes: boolean;
  verdict: 'PASS' | 'CHANGES_REQUESTED' | 'INCOMPLETE' | string;
  blocking_issues: ReviewIssue[];
  advisory_notes: ReviewIssue[];
  objections: ReviewObjectionRecord[];
  reviewed_at?: string;
  executor_mode?: ExecutorMode | string;
  role_profile?: 'INDEPENDENT_REVIEWER' | RoleProfile | string;
  model_id?: string | null;
  heterogeneous_model?: boolean | null;
  isolated_session_id?: string | null;
  token_usage?: TokenUsage | null;
  cost_usd?: string | null;
  cost_estimated?: boolean;
}

export interface SubmitReviewObjectionsRequest {
  expected_state_version: number;
  items: Array<{
    issue_id: string;
    facts: string;
    testcase_ref: string;
    rationale: string;
  }>;
}

export interface SubmitReviewObjectionsResponse {
  review_id: string;
  state_version: number;
  operation_id: string;
  status: string;
}

/** F-28 / F-30 模拟 / F-38: 交付预检与模拟交付隔离态 */
export interface DeliveryPreflightRepo {
  repo_key: string;
  action_kind: 'CREATE_MR' | 'UPDATE_MR' | 'PLANNED_NOOP' | string;
  re_delivery_branch?: string | null;
  tested_commit: string;
  source_branch?: string | null;
  target_branch: string;
  frozen_target_head: string;
  current_target_head?: string | null;
  previous_mr_ref?: string | null;
  previous_mr_url?: string | null;
  previous_mr_state?: string | null;
  expected_source_head_sha?: string | null;
  remote_source_head_sha?: string | null;
  external_commit_count?: number | null;
  external_commit_authors?: string[];
  candidate_mrs?: string[];
  has_delivery_permission: boolean;
  has_acceptance_access?: boolean;
  blocking_code?: string | null;
}

export interface DeliveryPreflightRequest {
  expected_state_version?: number | null;
}

export interface DeliveryPreflightResponse {
  preflight_id: string;
  decision_id?: string | null;
  task_id: string;
  revision_id: string;
  run_id: string;
  state_version?: number;
  delivery_mode: 'SIMULATION' | 'REAL' | string;
  ready: boolean;
  binding_hash: string;
  expected_binding_hash?: string;
  approval_ttl_seconds?: number;
  expires_at: string;
  no_auto_merge_notice?: string;
  reused_checks_from_stop_or_expiry?: boolean;
  previous_delivery_context?: {
    previous_delivery_id?: string;
    reason?: string;
  } | null;
  checks_summary: {
    automated_test: string;
    independent_review: string;
    optional_checks: string;
    quarantine_blocked: boolean;
    owner_permissions_ok: boolean;
    owner_acceptance_access_ok?: boolean;
    previous_mr_check_ok?: boolean;
  };
  repositories: DeliveryPreflightRepo[];
  blocking_items: string[];
}

export interface SimulateDeliveryRequest {
  expected_state_version: number;
  decision_id: string;
  preflight_id: string;
  binding_hash: string;
}

export interface SimulateDeliveryResponse {
  delivery_id: string;
  mode: 'SIMULATION';
  real_remote_writes: 0;
  can_enter_acceptance: false;
  counts_as_success: false;
  notice: string;
  repositories: Array<{
    repo_key: string;
    action_kind: string;
    tested_commit: string;
    status: string;
    mr_ref: null;
    mr_url: null;
    real_remote_writes: 0;
  }>;
}

/** F-27 / F-45: 独立安全人员隔离原件受限只读复查与脱敏审计检索 */
export interface RestrictedArtifactItem {
  artifact_id: string;
  task_id: string;
  step_id: string;
  tested_commits_hash: string;
}

export interface QuarantineCopyPreview {
  blobUrl: string;
  cacheControl: string | null;
  csp: string | null;
  contentType: string | null;
}

export interface QuarantineArtifactDetail {
  artifact_id: string;
  task_id: string;
  run_id: string;
  step_id: string;
  tested_commits_hash: string;
  sanitization_reason: string;
  sensitive_categories?: string[];
  restricted_preview_text?: string | null;
  replacement_artifact_id?: string | null;
  replacement_summary?: string | null;
  status: 'PENDING_REVIEW' | 'VERIFIED_REPLACED' | 'KEPT_QUARANTINED' | string;
  cache_control?: string;
}

export interface VerifyQuarantineCopyRequest {
  replacement_artifact_id: string;
  step_id: string;
  tested_commits_hash: string;
  passed: boolean;
  review_note: string;
}

export interface VerifyQuarantineCopyResponse {
  artifact_id: string;
  passed: boolean;
  status: string;
  operation_id: string;
}

export interface AuditLogQueryParams {
  task_id?: string;
  repo_key?: string;
  operation_id?: string;
  actor_id?: string;
  action?: string;
  from_time?: string;
  to_time?: string;
  page?: number;
  page_size?: number;
}

export interface AuditLogPagedResponse {
  items: AdminAuditLogRecord[];
  pagination: Pagination;
}

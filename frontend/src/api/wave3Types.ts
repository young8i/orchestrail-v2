import type { PreviewMode } from './genericRepoTypes';
import type { PlanTestcaseItem } from './writeTypes';

/** V2-3 原 MR 四分支再交付枚举（api-contract-v2-3-pilot.md §2.1） */
export type ReDeliveryBranch =
  | 'INITIAL_CREATE'
  | 'UPDATE_OPEN_MR'
  | 'CREATE_AFTER_MERGED'
  | 'CREATE_AFTER_CLOSED'
  | 'BLOCKED_EXTERNAL_COMMITS'
  | 'BLOCKED_UNKNOWN_OR_CONFLICT'
  | 'REUSE_UNCHANGED_MR';

/** V2-3 整单交付状态枚举（api-contract-v2-3-pilot.md §3.1） */
export type DeliveryStatus =
  | 'APPROVED_PENDING_EXEC'
  | 'IN_PROGRESS'
  | 'ALL_VERIFIED'
  | 'PAUSED_WRITE_UNKNOWN'
  | 'PARTIAL_READY_FOR_DECISION'
  | 'STOPPED_BEFORE_WRITE'
  | 'PARTIAL_TERMINATED';

/** V2-3 逐仓交付状态枚举（v2-3-ui-spec.md §2.1） */
export type DeliveryRepoStatus =
  | 'PENDING'
  | 'IN_FLIGHT'
  | 'PUSHED'
  | 'MR_VERIFIED'
  | 'WRITE_UNKNOWN'
  | 'CONFIRMED_NOT_APPLIED'
  | 'FAILED'
  | 'PLANNED_NOOP'
  | 'REUSED_MR'
  | 'SIMULATED'
  | 'NOOP'
  | 'UNKNOWN';

export type MergeState = 'OPENED' | 'MERGED' | 'CLOSED' | 'UNKNOWN' | 'NOT_DELIVERED' | 'NOOP';

export type ReconcileOutcome = 'MR_VERIFIED' | 'CONFIRMED_NOT_APPLIED' | 'UNKNOWN_BLOCKED';

export type AcceptanceLeaseStatus =
  | 'PROVISIONING'
  | 'READY'
  | 'STOPPED_EXPIRED'
  | 'RESTARTING'
  | 'RESTORE_BLOCKED'
  | 'NOT_APPLICABLE';

export type OverdueReminderStage = 'NONE' | 'DAY_2' | 'DAY_5' | 'DAY_10';

export type ReopenMode = 'FIX_ORIGINAL_REVISION' | 'NEW_REVISION';

/** POST /v2/tasks/{id}/deliveries/execute */
export interface RealDeliveryExecuteRequest {
  expected_state_version: number;
  decision_id: string;
  preflight_id: string;
  binding_hash: string;
  resume_missing_only?: boolean;
  repo_keys?: string[] | null;
}

export interface ExecutedDeliveryRepoItem {
  repo_key: string;
  action_kind: 'CREATE_MR' | 'UPDATE_MR' | 'PLANNED_NOOP' | string;
  re_delivery_branch?: ReDeliveryBranch | string | null;
  tested_commit: string;
  source_branch?: string | null;
  target_branch: string;
  frozen_target_head?: string | null;
  current_target_head?: string | null;
  has_delivery_permission?: boolean;
  repo_status: DeliveryRepoStatus | string;
  mr_ref: string | null;
  mr_url?: string | null;
  previous_mr_ref?: string | null;
  merge_state: MergeState | string;
  observed_at?: string | null;
  real_remote_writes?: number;
  failure_reason?: string | null;
}

export interface RealDeliveryExecuteResponse {
  delivery_id: string;
  mode: 'REAL' | string;
  delivery_status: DeliveryStatus | string;
  real_remote_writes: number;
  can_enter_acceptance: boolean;
  acceptance_decision_id?: string | null;
  state_version: number;
  repositories: ExecutedDeliveryRepoItem[];
  operation_id: string;
}

/** POST /v2/tasks/{id}/deliveries/{delivery_id}/stop */
export interface StopDeliveryRequest {
  expected_state_version: number;
  reason: string;
}

export interface StopDeliveryResponse {
  delivery_id: string;
  status: 'STOPPED_BEFORE_WRITE' | string;
  real_remote_writes: number;
  state_version: number;
  operation_id: string;
}

/** POST /v2/tasks/{id}/deliveries/{delivery_id}/repos/{repo_key}/reconcile */
export interface ReconcileRepoRequest {
  expected_state_version: number;
}

export interface ReconcileRepoResponse {
  delivery_id: string;
  repo_key: string;
  reconcile_outcome: ReconcileOutcome;
  repo_status: DeliveryRepoStatus | string;
  mr_ref: string | null;
  mr_url: string | null;
  remote_head_sha?: string | null;
  observed_at: string;
  real_remote_writes: 0;
  can_enter_acceptance: boolean;
  state_version: number;
  operation_id: string;
  detail?: string | null;
  candidate_mrs?: string[];
}

/** POST /v2/tasks/{id}/deliveries/{delivery_id}/terminate-partial */
export interface LegacyMrAckItem {
  repo_key: string;
  mr_ref: string;
}

export interface TerminatePartialDeliveryRequest {
  expected_state_version: number;
  reason: string;
  acknowledged_legacy_mrs: LegacyMrAckItem[];
  followup_plan: string;
}

export interface TerminatePartialDeliveryResponse {
  delivery_id: string;
  delivery_status: 'PARTIAL_TERMINATED' | string;
  counts_as_success: false;
  can_enter_acceptance: false;
  legacy_mrs_preserved: LegacyMrAckItem[];
  state_version: number;
  operation_id: string;
}

/** POST /v2/tasks/{id}/deliveries/{delivery_id}/refresh-merge-status */
export interface RefreshMergeStatusRequest {
  repo_keys?: string[] | null;
}

export interface MergeStatusObservationItem {
  repo_key: string;
  mr_ref: string | null;
  merge_state: MergeState | string;
  observed_at: string | null;
  last_verified_at?: string | null;
  refresh_succeeded: boolean;
  error_reason?: string | null;
}

export interface RefreshMergeStatusResponse {
  delivery_id?: string;
  repositories: MergeStatusObservationItem[];
  operation_id?: string;
}

/** GET /v2/tasks/{id}/acceptance-workspace */
export interface AcceptanceAccessChecks {
  preview_service_accessible: boolean;
  test_report_accessible: boolean;
  all_required_mrs_accessible: boolean;
  missing_access_items: string[];
}

export interface AcceptancePreviewService {
  lease_id: string;
  status: AcceptanceLeaseStatus | string;
  preview_path: string | null;
  tested_commits_hash: string;
  snapshot_manifest_ref: string;
  ready_at: string | null;
  expires_at: string | null;
  remaining_seconds: number | null;
  can_restart: boolean;
  restore_unavailable_reason: string | null;
  missing_items?: string[];
}

export interface AcceptanceTestReportSummary {
  latest_round_no: number;
  fix_rounds_used: number;
  fix_rounds_limit: number;
  outcome_category: string;
  ac_total: number;
  ac_passed: number;
  sanitized_all_clean: boolean;
}

export interface AcceptanceRepoItem {
  repo_key: string;
  action_kind: 'CREATE_MR' | 'UPDATE_MR' | 'PLANNED_NOOP' | string;
  tested_commit: string;
  target_branch?: string;
  mr_ref: string | null;
  mr_url: string | null;
  merge_state: MergeState | string;
  observed_at: string | null;
  last_verified_at?: string | null;
  refresh_succeeded?: boolean;
  error_reason?: string | null;
  owner_can_access_mr: boolean;
}

export interface AcceptanceOverdueStatus {
  waiting_since: string | null;
  days_elapsed: number;
  reminder_stage: OverdueReminderStage | string;
  is_overdue: boolean;
}

export interface AcceptanceWorkspaceResponse {
  task_id: string;
  revision_id: string;
  run_id: string;
  delivery_id: string;
  state_version: number;
  acceptance_decision_id: string | null;
  acceptance_todo_version: number;
  can_submit_acceptance: boolean;
  preview_mode?: PreviewMode;
  access_checks: AcceptanceAccessChecks;
  preview_service: AcceptancePreviewService;
  test_report_summary: AcceptanceTestReportSummary;
  review_summary?: Record<string, unknown> | null;
  repositories: AcceptanceRepoItem[];
  overdue_status: AcceptanceOverdueStatus;
  next_revision_draft: {
    exists: boolean;
    updated_at: string | null;
  };
}

/** POST /v2/tasks/{id}/acceptance-service/restart */
export interface RestartAcceptanceServiceRequest {
  expected_state_version: number;
  previous_lease_id: string;
}

export interface RestartAcceptanceServiceResponse {
  lease_id: string;
  status: 'PROVISIONING' | 'READY' | string;
  preview_path: string | null;
  tested_commits_hash: string;
  snapshot_manifest_ref: string;
  ready_at: string | null;
  expires_at: string | null;
  remaining_seconds?: number | null;
  can_restart?: boolean;
  restore_unavailable_reason?: string | null;
  state_version?: number;
  operation_id: string;
}

/** ACCEPTANCE_DECIDE / DELIVERY_CONFIRM_REAL 决议载荷 */
export interface Wave3DecisionPayload {
  preflight_id?: string;
  binding_hash?: string;
  acceptance_note?: string;
  failed_ac_ids?: string[];
  repro_steps?: string;
  expected_behavior?: string;
  actual_behavior?: string;
  updated_testcases?: PlanTestcaseItem[];
  acknowledged_legacy_mrs?: LegacyMrAckItem[];
  followup_plan?: string;
}

/** POST /v2/tasks/{id}/reopen */
export interface UnmergedMrDependencyAck {
  acknowledged: boolean;
  strategy: string;
  note: string;
}

export interface ReopenTaskRequest {
  expected_state_version: number;
  reopen_mode: ReopenMode;
  reason: string;
  unmerged_mr_dependency_ack?: UnmergedMrDependencyAck | null;
  new_revision_goal?: string | null;
  new_acceptance_criteria?: Array<{ id: string; title: string; expected: string }> | null;
}

export interface ReopenTaskResponse {
  task_id: string;
  reopen_id: string;
  reopen_mode: ReopenMode | string;
  active_revision_id: string;
  revision_no: number;
  state_version: number;
  operation_id: string;
}

/** GET /v2/tasks/{id}/retention */
export interface TaskRetentionResponse {
  task_id: string;
  closure_state: string | null;
  closed_at: string | null;
  user_access_until: string | null;
  user_access_expired: boolean;
  audit_retain_until: string | null;
  audit_hold: boolean;
  policy_source: 'DEFAULT_90D_365D' | 'PROJECT_OVERRIDE' | string;
}

/** V2-3 新增 2 类无正文增量 SSE 帧（api-contract-v2-3-pilot.md §5） */
export interface SseDeliveryRepoUpdatedPayload {
  task_id: string;
  delivery_id: string;
  repo_key: string;
  repo_status: DeliveryRepoStatus | string;
  delivery_status: DeliveryStatus | string;
  state_version: number;
}

export interface SseAcceptanceLeaseUpdatedPayload {
  task_id: string;
  lease_id: string;
  status: AcceptanceLeaseStatus | string;
  ready_at: string | null;
  expires_at: string | null;
}

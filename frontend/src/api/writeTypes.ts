import type { ExecutorMode, RoleProfile, TokenUsage } from './aiTypes';
import type { BrowserProfilePolicy, BrowserRunnerMode } from './executionNodeTypes';
import type { Wave2DecisionPayload } from './wave2Types';
import type { Wave3DecisionPayload } from './wave3Types';

export interface ExternalSourceInput {
  system: string;
  space: string;
  kind: string;
  external_id: string;
}

export interface AcceptanceCriterionDraft {
  id: string;
  title: string;
  expected: string;
}

export interface DuplicateSourceMatch {
  task_id: string;
  project_id: string;
  title: string;
  owner_name: string;
  stage_label: string;
}

/** 对齐 ff1da0f OpenAPI Create (additionalProperties: false) */
export interface CreateTaskDraftRequest {
  project_id: string;
  title: string;
  goal: string;
  task_type?: string | null;
  acceptance_criteria?: AcceptanceCriterionDraft[];
  primary_source?: ExternalSourceInput | null;
  extra_sources?: ExternalSourceInput[];
  split_from_task_id?: string | null;
  split_reason?: string | null;
  browser_runner?: BrowserRunnerMode | null;
  browser_profile_policy?: BrowserProfilePolicy | null;
  target_repo_keys?: string[] | null;
}

/** 对齐 ff1da0f OpenAPI DraftResult */
export interface CreateTaskDraftResponse {
  task_id: string;
  revision_id: string;
  state_version: number;
  status: 'DRAFT' | 'ADMISSION_BLOCKED' | string;
  missing_admission_items: string[];
  target_repo_keys?: string[] | null;
}

/** 对齐 ff1da0f OpenAPI Patch (additionalProperties: false) */
export interface UpdateTaskDraftRequest {
  expected_state_version: number;
  title?: string | null;
  goal?: string | null;
  task_type?: string | null;
  acceptance_criteria?: AcceptanceCriterionDraft[] | null;
  primary_source?: ExternalSourceInput | null;
  extra_sources?: ExternalSourceInput[];
  split_from_task_id?: string | null;
  split_reason?: string | null;
  browser_runner?: BrowserRunnerMode | null;
  browser_profile_policy?: BrowserProfilePolicy | null;
  target_repo_keys?: string[] | null;
}

export type UpdateTaskDraftResponse = CreateTaskDraftResponse;

/** 对齐 ff1da0f OpenAPI Submit (additionalProperties: false) */
export interface SubmitRevisionRequest {
  expected_state_version: number;
  mode: 'SUBMIT_INITIAL' | 'SWITCH_NEW_REVISION';
  goal: string;
  acceptance_criteria: AcceptanceCriterionDraft[];
  change_reason?: string | null;
  delivery_mode: 'SIMULATION' | 'REAL';
  browser_runner?: BrowserRunnerMode | null;
  browser_profile_policy?: BrowserProfilePolicy | null;
  target_repo_keys?: string[] | null;
}

/** 对齐 ff1da0f OpenAPI Started */
export interface SubmitRevisionResponse {
  task_id: string;
  revision_id: string;
  run_id: string;
  state_version: number;
  pinned_policy_release_id: string;
  workflow_release_id: string;
  operation_id: string;
  target_repo_keys?: string[] | null;
}

/** 对齐 ff1da0f OpenAPI NextDraft (additionalProperties: false) */
export interface NextRevisionDraftRequest {
  goal: string;
  acceptance_criteria: AcceptanceCriterionDraft[];
  change_reason?: string | null;
  expected_state_version?: number | null;
}

/** 对齐 ff1da0f OpenAPI Saved */
export interface NextRevisionDraftResponse {
  task_id: string;
  state_version: number;
}

/** 对齐 ff1da0f OpenAPI Expected */
export interface AdmissionResumeRequest {
  expected_state_version: number;
}

export type AdmissionResumeResponse = SubmitRevisionResponse;

/** 对齐 ff1da0f OpenAPI Case */
export interface PlanTestcaseItem {
  id: string;
  ac_id: string;
  title: string;
  steps: string[];
  expected_result: string;
}

/** 对齐 ff1da0f OpenAPI Plan */
export interface PlanVersionDetail {
  plan_version_id: string;
  plan_no: number;
  run_id: string;
  plan: string;
  testcases: PlanTestcaseItem[];
  testcase_digest: string;
  confirmed_repos: string[];
  repo_baselines: Record<string, string>;
  changed_ids: string[];
  reason: string | null;
  rejection_reason?: string | null;
  status: string;
  executor_mode?: ExecutorMode | string;
  role_profile?: 'PLANNER' | RoleProfile | string;
  model_id?: string | null;
  token_usage?: TokenUsage | null;
  cost_usd?: string | null;
  cost_estimated?: boolean;
}

/** 对齐 ff1da0f OpenAPI Binding */
export interface DecisionBindingPayload {
  plan_version_id: string;
  testcase_digest: string;
  confirmed_repos: string[];
  repo_baselines: Record<string, string>;
}

/** 对齐 ff1da0f OpenAPI Edit (additionalProperties: false) */
export interface UpdatePlanTestcasesRequest {
  expected_state_version: number;
  expected_todo_version: number;
  testcases: PlanTestcaseItem[];
  plan?: string | null;
}

/** 对齐 ff1da0f OpenAPI Edited */
export interface UpdatePlanTestcasesResponse {
  task_id: string;
  state_version: number;
  decision_id: string;
  plan_version_id: string;
  todo_version: number;
  testcase_digest: string;
}

/** 对齐 ff1da0f OpenAPI Supplement (additionalProperties: false) */
export interface StepsSupplementRequest {
  expected_state_version: number;
  changed_testcases: Array<{
    id: string;
    steps: string[];
  }>;
  reason: string;
}

export type StepsSupplementResponse = UpdatePlanTestcasesResponse;

export type DecisionActionType =
  | 'CONFIRM'
  | 'REJECT'
  | 'REJECT_REPLAN'
  | 'CANCEL'
  | 'CONFIRM_ADJUSTMENT'
  | 'REPLAN'
  | 'SELECT_OPTION'
  | 'PAUSE_TASK'
  | 'CONFIRM_SIMULATION'
  | 'CONFIRM_REAL_DELIVERY'
  | 'RETURN_TO_FIX'
  | 'CANCEL_DELIVERY'
  | 'CONFIRM_NOOP_CLOSE'
  | 'RETURN_CLARIFY'
  | 'ACCEPT_PASS'
  | 'REJECT_RETURN'
  | 'ABANDON_ACCEPTANCE';

/** 对齐 ff1da0f OpenAPI Resolve (additionalProperties: false) 并扩展 Wave 2 / Wave 3A 决议载荷 */
export interface ResolveDecisionRequest {
  expected_state_version: number;
  expected_todo_version: number;
  action: DecisionActionType;
  reason?: string | null;
  payload?: DecisionBindingPayload | Wave2DecisionPayload | Wave3DecisionPayload | null;
}

/** 对齐 ff1da0f OpenAPI Resolved 并扩展 Wave 3A 交付确认字段 */
export interface ResolveDecisionResponse {
  decision_id: string;
  resolution_id: string;
  status: 'ACCEPTED' | 'APPLIED' | string;
  state_version: number;
  operation_id: string;
  delivery_id?: string | null;
  approved_at?: string | null;
  expires_at?: string | null;
}

/** 对齐 ff1da0f OpenAPI Toggle & Policy (additionalProperties: false) */
export interface OptionalCheckSetting {
  key: string;
  enabled: boolean;
}

export interface UpdatePolicyPackRequest {
  optional_checks: OptionalCheckSetting[];
  change_reason: string;
}

/** 对齐 ff1da0f OpenAPI Governed */
export interface GovernedResponse {
  operation_id: string;
  updated: boolean;
  policy_version?: string | null;
}

/** 对齐 ff1da0f OpenAPI Halt (additionalProperties: false) */
export interface EmergencyHaltRequest {
  scope_type: 'PROJECT' | 'GLOBAL';
  scope_id: string;
  active: boolean;
  reason: string;
}

/** 对齐 ff1da0f OpenAPI Stop */
export interface EmergencyHaltStop {
  scope_type: 'PROJECT' | 'GLOBAL' | string;
  scope_id: string;
  reason: string;
  actor_id: string;
  updated_at: string;
}

/** 对齐 ff1da0f OpenAPI Budget (additionalProperties: false) */
export interface BudgetOverrideRequest {
  task_id: string;
  revision_id: string;
  extra_amount_limit: number;
  expires_at: string;
  reason: string;
}

/** 对齐 ff1da0f OpenAPI Node，并扩展失联节点运行上下文供运维核实安全停止 */
export interface AdminNodeRecord {
  node_id: string;
  heartbeat: string;
  capabilities: string[];
  task_ids: string[];
  queued: number;
  status: 'ONLINE' | 'HEARTBEAT_TIMEOUT' | 'OFFLINE' | string;
  lost_runs?: Array<{
    task_id: string;
    run_id: string;
    reason?: string;
    last_heartbeat?: string;
  }>;
}

/** 对齐 ff1da0f OpenAPI Audit，并支持详情抽屉字段 */
export interface AdminAuditLogRecord {
  operation_id: string;
  task_id: string | null;
  project_id: string | null;
  repo_key?: string | null;
  actor_id: string;
  action: string;
  summary?: string | null;
  details?: Record<string, unknown> | null;
  created_at: string;
}

export interface NextRevisionDraftData {
  goal: string;
  acceptance_criteria: AcceptanceCriterionDraft[];
  change_reason?: string | null;
  expected_state_version?: number | null;
}

export interface TaskQueryParams {
  project_id?: string;
  stage?: string;
  q?: string;
  page?: number;
  page_size?: number;
}

export interface WriteGuardState {
  isConnectionLocked: boolean;
  isRevoked: boolean;
}

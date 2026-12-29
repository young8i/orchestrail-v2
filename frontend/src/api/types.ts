import type { ExecutorMode, SseAIExecutionUpdatedPayload } from './aiTypes';
import type {
  BrowserProfilePolicy,
  BrowserRunnerMode,
  DispatchMode,
  ExecutionNodeSummary,
  SseExecutionNodeUpdatedPayload,
} from './executionNodeTypes';
import type { ExecutionControlState, HandoverState, Wave2DecisionContext } from './wave2Types';
import type {
  EmergencyHaltStop,
  ExternalSourceInput,
  NextRevisionDraftData,
  PlanVersionDetail,
} from './writeTypes';

export type { SseAIExecutionUpdatedPayload, SseExecutionNodeUpdatedPayload };

export interface Actor {
  id: string;
  name: string;
  dept: string;
  email?: string;
  org_id?: string;
  roles?: string[];
}

export interface UserCapabilities {
  can_create_task: boolean;
  can_manage_project_policy: boolean;
  can_trigger_emergency_halt: boolean;
  can_manage_emergency_halt?: boolean;
  can_verify_ops_safe_stop: boolean;
  can_review_quarantine: boolean;
  can_view_audit_logs: boolean;
  real_delivery_pilot_projects?: string[];
}

export type AuthMode = 'cookie_session' | 'sandbox_header';

export interface AuthSession {
  mode: AuthMode;
  actor: Actor | null;
  roles: string[];
  capabilities: UserCapabilities;
  milestone: string;
  serverTime?: string | null;
  authenticated: boolean;
  loginUrl: string | null;
  sandboxAuthAllowed?: boolean;
  authProviderMode?: 'oidc' | 'oidc_only' | 'sandbox' | string;
  oidcConfigured?: boolean;
  unauthenticatedCode?: string | null;
  unauthenticatedMessage?: string | null;
}

export interface CookieLoginRequest { user_id: string; }
export interface CookieLoginResponse { user_id: string; }
export interface CookieLogoutResponse { logged_out: boolean; }

export interface HealthResponse {
  status: string;
  milestone: string;
  mode: string;
  git_delivery_integration: string;
  external_mcp_required: boolean;
  real_delivery_enabled?: boolean;
  allow_sandbox_auth?: boolean;
  sandbox_auth_enabled?: boolean;
  auth_mode?: 'oidc' | 'sandbox' | 'oidc_only' | string;
  oidc_configured?: boolean;
  oidc_login_url?: string | null;
  infra_readiness_enabled?: boolean;
  ai_executor_mode?: ExecutorMode | string;
  mn01_demo_direct?: boolean;
  dispatch_mode?: DispatchMode;
  default_browser_runner?: BrowserRunnerMode;
  available_browser_runners?: BrowserRunnerMode[];
  default_delivery_mode?: 'SIMULATION' | 'REAL';
}

export interface InboxItem {
  decision_id: string;
  task_id: string;
  task_title: string;
  project_id?: string;
  revision_id: string;
  revision_no?: number;
  run_id: string;
  decision_type: string;
  title: string;
  todo_version: number;
  state_version?: number;
  binding_hash: string;
  created_at?: string;
  expires_at?: string | null;
  readonly_phase_note?: string;
}

export interface InboxResponse {
  actor: Actor;
  items: InboxItem[];
}

export interface Pagination {
  page: number;
  page_size: number;
  total: number;
}

export interface TaskListItem {
  id: string;
  project_id: string;
  owner_user_id: string;
  owner_name: string;
  title: string;
  external_source: string;
  current_revision_id: string;
  revision_no?: number;
  active_run_id?: string | null;
  stage_label: string;
  state_version: number;
  runs_count: number;
  fix_rounds_used: number;
  fix_rounds_limit: number;
  access_revoked: boolean;
  blocked_reason?: string | null;
  updated_at?: string;
  is_overdue?: boolean;
  overdue_days?: number;
  closure_state?: string | null;
}

export interface TaskListResponse {
  actor: Actor;
  pagination?: Pagination;
  tasks: TaskListItem[];
}

export type ACStatus = 'PASS' | 'FAIL' | 'INSUFFICIENT_EVIDENCE' | 'NOT_RUN' | string;

export interface AcceptanceCriterion {
  id: string;
  title: string;
  status?: ACStatus;
  evidence?: string;
  expected?: string;
  method?: string;
}

export interface TaskDetailCore {
  id: string;
  project_id: string;
  owner_user_id: string;
  owner_name: string;
  title: string;
  external_source: string;
  stage_label: string;
  state_version: number;
  can_decide: boolean;
  readonly_workspace_only: boolean;
  active_run_id?: string | null;
  current_revision_id?: string;
  review_required?: boolean | null;
  closure_state?: string | null;
  active_delivery_id?: string | null;
  delivery_status?: string | null;
  delivery_decision_id?: string | null;
  delivery_preflight_id?: string | null;
  delivery_binding_hash?: string | null;
  approval_expires_at?: string | null;
  is_overdue?: boolean | null;
  overdue_days?: number | null;
}

export interface TaskRevisionDetail {
  id: string;
  revision_no: number;
  goal: string;
  pinned_policy_release_id: string;
  workflow_release_id?: string | null;
  parent_revision_id?: string | null;
  delivery_mode?: 'SIMULATION' | 'REAL' | string | null;
  fix_rounds_used: number;
  fix_rounds_limit: number;
  acceptance_criteria: AcceptanceCriterion[];
  change_reason?: string | null;
  task_type?: string | null;
  primary_source?: ExternalSourceInput | null;
  extra_sources?: ExternalSourceInput[];
  split_from_task_id?: string | null;
  split_reason?: string | null;
  browser_runner?: BrowserRunnerMode | null;
  browser_profile_policy?: BrowserProfilePolicy | null;
}

export interface TaskRunDetail {
  id: string;
  run_no: number;
  node_id: string;
  status: string;
  attempt_fence_token: number;
  summary: string;
  approved_plan_id?: string | null;
  testing_started_at?: string | null;
  executor_mode?: ExecutorMode | string;
  model_id?: string | null;
  total_tokens?: number | null;
  cost_usd?: string | null;
}

export interface OpenDecision {
  id: string;
  decision_type: string;
  title: string;
  todo_version: number;
  binding_hash: string;
  target_ref?: string | null;
  run_id?: string;
  revision_id?: string;
  expires_at?: string | null;
  context?: Wave2DecisionContext | null;
}

export interface ArtifactItem {
  id: string;
  run_id: string;
  kind: string;
  title: string;
  tested_commits_hash?: string | null;
  sanitization_status: 'CLEAN' | 'QUARANTINED' | 'REPLACED' | string;
  visible_in_normal_view: boolean;
  summary?: string | null;
  evidence_missing_reason?: string | null;
}

export interface DeliveryRepoItem {
  task_id?: string;
  delivery_id?: string;
  repo_key: string;
  mode: 'REAL' | 'SIMULATION' | string;
  action_kind: 'CREATE_MR' | 'UPDATE_MR' | 'PLANNED_NOOP' | string;
  tested_commit: string;
  source_branch?: string | null;
  target_branch: string;
  frozen_target_head?: string | null;
  current_target_head?: string | null;
  delivery_status?: string | null;
  mr_ref: string | null;
  mr_url?: string | null;
  repo_status: string;
  merge_state: string;
  observed_at?: string | null;
  last_verified_at?: string | null;
  refresh_succeeded?: boolean;
  refresh_error_reason?: string | null;
  re_delivery_branch?: string | null;
  previous_mr_ref?: string | null;
  previous_mr_state?: string | null;
  expected_source_head_sha?: string | null;
  remote_source_head_sha?: string | null;
  external_commit_count?: number | null;
  failure_reason?: string | null;
  owner_can_access_mr?: boolean;
  summary: string;
}

/**
 * 对齐 0ff4173 OpenAPI Detail schema，同时兼容早期 V2-1 仅返回 revision 的格式
 */
export interface TaskDetailResponse {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  current_revision?: TaskRevisionDetail | null;
  viewing_revision?: TaskRevisionDetail | null;
  is_viewing_history?: boolean;
  revisions?: TaskRevisionDetail[];
  runs: TaskRunDetail[];
  open_decisions: OpenDecision[];
  artifacts: ArtifactItem[];
  delivery_repositories: DeliveryRepoItem[];
  available_actions?: string[];
  plan_versions?: PlanVersionDetail[];
  missing_admission_items?: string[];
  emergency_halts?: EmergencyHaltStop[];
  next_revision_draft?: NextRevisionDraftData | null;
  handover?: HandoverState | null;
  execution_control?: ExecutionControlState | null;
}

export interface TimelineEvent {
  id: string;
  run_id: string;
  task_sequence: number;
  tag: string;
  title: string;
  detail: string;
  occurred_at: string;
}

export interface TimelineResponse {
  task_id: string;
  last_sequence?: number;
  has_more?: boolean;
  events: TimelineEvent[];
}

export interface DeliveriesSummary {
  pending_confirm: number;
  unknown_reconcile: number;
  partial: number;
  verified_mr: number;
  simulated: number;
}

export interface DeliveriesResponse {
  actor: Actor;
  summary?: DeliveriesSummary;
  repositories: Array<DeliveryRepoItem & { task_id: string; delivery_id: string }>;
}

export interface ProjectRepoReadiness {
  repo_key: string;
  target_branch: string;
  node: string;
  status: string;
  baseline?: string | null;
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
}

export type SseConnectionState = 'idle' | 'connecting' | 'connected' | 'reconnecting' | 'disconnected' | 'revoked';

export interface PermissionInvalidatedPayload {
  type: 'PERMISSION_INVALIDATED' | string;
  task_id: string;
  reason_code: string;
  occurred_at?: string;
  message?: string;
}

export interface SseTimelineEventPayload {
  task_id: string;
  run_id: string;
  task_sequence: number;
  tag: string;
  title: string;
  detail?: string;
  occurred_at?: string;
}

export interface SseTodoUpdatedPayload {
  task_id: string;
  decision_id: string;
  state_version: number;
  todo_version: number;
  action?: string;
}

export type NavView = 'workbench' | 'create' | 'task' | 'delivery' | 'project' | 'admin';
export type TaskSubTab = 'overview' | 'plan' | 'verify' | 'delivery' | 'acceptance' | 'timeline';

export interface RevocationNotice {
  taskId: string;
  code: string;
  message: string;
  source: 'sse' | 'http_403';
  occurredAt: string;
}

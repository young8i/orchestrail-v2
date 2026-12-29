import type {
  AIBudgetSnapshot,
  AIExecutionError,
  ExecutorMode,
  RoleProfile,
  SanitizedTraceStep,
  TokenUsage,
} from './aiTypes';
import type {
  BrowserExecutionError,
  BrowserProfilePolicy,
  BrowserRunnerMode,
  ExecutionNodeStatus,
  NodeExecutionError,
  TemporalDispatchRef,
} from './executionNodeTypes';
export * from './wave2VerifyTypes';

/** F-13: 增补仓库确认上下文 */
export interface AddRepoExtraTestcase {
  id: string;
  title: string;
  expected_result: string;
}

export interface AddRepoDecisionContext {
  repo_key: string;
  previous_role?: string;
  baseline_sha: string;
  reason: string;
  impact_scope: string;
  plan_diff: string;
  extra_testcases: AddRepoExtraTestcase[];
  repo_grants: Array<{
    repo_key: string;
    has_write_grant: boolean;
    detail?: string;
  }>;
  range_confirmed?: boolean;
}

/** F-14: 目标基线前进影响确认上下文 */
export type BaselineImpactLevel = 'NO_IMPACT' | 'CLEAR_IMPACT' | 'UNKNOWN_IMPACT';

export interface BaselineRepoChange {
  repo_key: string;
  old_baseline: string;
  new_baseline: string;
  affected_commits: string[];
  affected_files: string[];
  diff_summary: string;
}

export interface BaselineImpactDecisionContext {
  impact_level: BaselineImpactLevel;
  repo_changes: BaselineRepoChange[];
  plan_adjustment_summary: string;
  affected_testcases: string[];
  recommended_strategy?: 'CONFIRM_ADJUSTMENT' | 'REPLAN';
}

/** F-15: 跨业务影响评估与做法选择上下文 */
export interface BizImpactModule {
  module_name: string;
  stakeholders: string;
  behavior_diff: string;
  related_apis: string[];
}

export interface BizImpactOption {
  id: string;
  title: string;
  description: string;
  extra_tests: string[];
  residual_risk: string;
  recommended?: boolean;
}

export interface BizImpactDecisionContext {
  affected_modules: BizImpactModule[];
  evidence_summary: string;
  unknown_points: string[];
  options: BizImpactOption[];
}

export interface Wave2DecisionContext {
  add_repo?: AddRepoDecisionContext | null;
  baseline_impact?: BaselineImpactDecisionContext | null;
  biz_impact?: BizImpactDecisionContext | null;
}

export interface Wave2DecisionPayload {
  repo_key?: string;
  recheck_permission?: boolean;
  sync_strategy?: 'CONFIRM_ADJUSTMENT' | 'REPLAN' | string;
  selected_option_id?: string;
  confirmed_extra_tests?: string[];
  preflight_id?: string;
  binding_hash?: string;
}

/** F-16: 本人代码接手与交还四态强互斥（含交还差异核对中 RETURNING 过渡态） */
export type HandoverStatus =
  | 'AVAILABLE'
  | 'WAITING_AGENT_STOP'
  | 'IN_HANDOVER'
  | 'RETURN_CONFLICT'
  | 'RETURNING';

export interface HandoverStopBarrier {
  repo_key: string;
  stream_id: string;
  stopped: boolean;
  acked_at?: string | null;
}

export interface HandoverConflictFile {
  repo_key: string;
  file_path: string;
  conflict_type: 'MERGE_CONFLICT' | 'OUT_OF_SCOPE' | string;
  summary: string;
  local_diff?: string;
  baseline_diff?: string;
}

export interface HandoverState {
  status: HandoverStatus;
  can_write_repos: boolean;
  missing_write_repos?: string[];
  allowed_repos?: string[];
  repo_keys?: string[];
  fence_token?: number;
  stop_barriers?: HandoverStopBarrier[];
  workspace_path?: string | null;
  branch_name?: string | null;
  baseline_map?: Record<string, string>;
  stopped_at?: string | null;
  reason?: string | null;
  diff_summary?: string | null;
  conflict_files?: Array<HandoverConflictFile | string>;
  last_operation_id?: string | null;
}

export interface HandoverRequestBody {
  expected_state_version: number;
  repo_keys: string[];
  reason: string;
}

export interface HandoverRequestResponse {
  handover_status: string;
  operation_id: string;
  state_version?: number;
}

export interface HandoverReturnBody {
  expected_state_version: number;
  change_summary: string;
  remaining_notes?: string | null;
}

export interface HandoverReturnResponse {
  handover_status: string;
  operation_id?: string;
  state_version?: number;
  diff_summary?: string | null;
  conflict_files?: HandoverConflictFile[];
}

/** F-18 / F-19: 执行控制、取消中与失联节点核实 */
export type TaskOperationAction =
  | 'PAUSE'
  | 'RESUME'
  | 'CANCEL'
  | 'REDO'
  | 'RETRY'
  | 'CLOSE_CANCELLED'
  | 'CLOSE_FAILED'
  | 'CLOSE_NOOP';

/** 严禁包含 V2-056 取消中重做草稿参数 */
export interface TaskOperationRequest {
  expected_state_version: number;
  action: TaskOperationAction;
  reason?: string | null;
  redo_notes?: string | null;
}

export interface TaskOperationResponse {
  operation_id: string;
  action: string;
  status: 'PENDING' | 'SUCCEEDED' | 'FAILED' | 'UNKNOWN' | string;
  state_version?: number;
  retryable?: boolean;
  error?: { code?: string; message?: string } | null;
  result?: Record<string, unknown> | null;
}

export interface ExecutionPrecheckItem {
  key: string;
  label: string;
  passed: boolean;
  detail?: string;
}

export interface CancelStageItem {
  key: string;
  label: string;
  status: 'DONE' | 'IN_PROGRESS' | 'PENDING' | string;
  detail?: string;
}

export interface NodeLostInfo {
  node_id: string;
  run_id: string;
  last_heartbeat: string;
  reason: string;
  safe_stop_verified?: boolean;
  safe_stop_evidence_ref?: string | null;
}

export interface TerminalClosureInfo {
  kind: 'PLANNED_NOOP' | 'CANCELLED' | 'FAILED' | 'SIMULATED' | string;
  reason: string;
  closed_at?: string;
  counts_as_success: false;
}

export interface ExecutionControlState {
  run_status:
    | 'RUNNING'
    | 'PAUSED'
    | 'CANCELLING'
    | 'STOP_VERIFICATION_PENDING'
    | 'CANCELLED'
    | 'FAILED'
    | 'COMPLETED'
    | string;
  pause_prechecks?: ExecutionPrecheckItem[];
  resume_prechecks?: ExecutionPrecheckItem[];
  cancel_stages?: CancelStageItem[];
  pending_external_ops?: boolean;
  node_lost_info?: NodeLostInfo | null;
  terminal_closure?: TerminalClosureInfo | null;
}

export interface SafeStopVerifyRequest {
  no_external_write_verified: true;
  termination_evidence_ref: string;
  verification_note: string;
}

export interface SafeStopVerifyResponse {
  task_id: string;
  run_id: string;
  safe_stop_evidence_ref: string;
  run_slot_released: boolean;
  operation_id: string;
}

/** 083b131 对齐：逐仓写授权、受阻影响发起与执行态查询 */
export interface RepoWriteGrantsRequest {
  expected_state_version: number;
  repo_keys: string[];
  reason: string;
}

export type TaskImpactKind =
  | 'ADD_REPO'
  | 'BASELINE_CHANGED'
  | 'BUSINESS_IMPACT'
  | 'APPROACH';

export interface CreateImpactRequest {
  expected_state_version: number;
  kind: TaskImpactKind;
  assessment: string;
  repo_key?: string | null;
}

export interface ImpactView {
  id: string;
  kind: string;
  assessment: string;
  repo_key?: string | null;
  old?: Record<string, unknown> | null;
  new?: Record<string, unknown> | null;
  todo_version: number;
}

export interface ExecutionView {
  run_id: string | null;
  stage: string;
  phase?: string | null;
  state_version: number;
  available_actions: string[];
  confirmed_repos: string[];
  writable_repos: string[];
  conflict_files?: string[];
  impact?: ImpactView | null;
  node_online?: boolean | null;
  optional_checks?: Record<string, string>;
  workspaces?: Record<string, string> | null;
  executor_mode?: ExecutorMode | string;
  role_profile?: RoleProfile | string | null;
  model_id?: string | null;
  token_usage?: TokenUsage | null;
  cost_usd?: string | null;
  cost_estimated?: boolean;
  sanitized_trace_steps?: SanitizedTraceStep[];
  ai_budget?: AIBudgetSnapshot | null;
  last_ai_error?: AIExecutionError | null;
  node_id?: string | null;
  node_status?: ExecutionNodeStatus | null;
  temporal_dispatch?: TemporalDispatchRef | null;
  browser_runner_mode?: BrowserRunnerMode | null;
  browser_profile_policy?: BrowserProfilePolicy | null;
  last_node_error?: NodeExecutionError | null;
  last_browser_error?: BrowserExecutionError | null;
}

export interface StepResult {
  operation_id: string;
  stage: string;
  state_version: number;
  action?: string | null;
  status?: string | null;
  task_id?: string | null;
  run_id?: string | null;
  handover_status?: string | null;
  diff_summary?: string | null;
  conflict_files?: HandoverConflictFile[] | null;
  impact?: ImpactView | null;
}

/**
 * 平台管理台「业务项目与仓库可视化接入」纯编译期 TypeScript 类型契约
 * 严格零运行时值/函数，避免被 vite.config.ts 纳入首屏 app-core 分块。
 * 对齐 docs/architecture/api-contract-v2-web-project-onboarding.md (v1.2 · O1=A, O2=B, O3=A, O4=A)
 */
import type {
  CommandSlot,
  GitTransportPolicy,
  NodeOsFamily,
  PreviewMode,
  RepoRole,
  RepoTopology,
  WorkspaceKind,
} from './genericRepoTypes';
import type { Actor } from './types';

export type ProjectOnboardingErrorCode =
  | 'PROTECTED_PROJECT_IMMUTABLE'
  | 'PROJECT_ID_ALREADY_EXISTS'
  | 'STALE_PROJECT_CONFIG_VERSION'
  | 'PROJECT_HAS_ACTIVE_RUNS'
  | 'INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED'
  | 'CREDENTIAL_REUSE_FORBIDDEN'
  | 'PROJECT_VERIFY_REQUIRED'
  | 'ADMIN_PROBE_RATE_LIMITED'
  | 'CREDENTIAL_VAULT_UNAVAILABLE';

export type ProjectSourceKind = 'BUILTIN_DEMO' | 'WEB_MANAGED' | 'CLI_MANAGED';

export type ProjectOnboardingStatus =
  | 'DRAFT'
  | 'VERIFIED'
  | 'ACTIVE_SIMULATION'
  | 'DISABLED'
  | 'REVOKED';

export type LastVerifyStatus = 'UNVERIFIED' | 'PASS' | 'FAIL';

export type Step1CheckCode =
  | 'TRANSPORT_SECURITY'
  | 'OBSERVER_BOT_POLICY'
  | 'DELIVERY_BOT_POLICY'
  | 'TARGET_BRANCH_PROTECTION'
  | 'HUMAN_MEMBER_MAPPING'
  | 'R1_COMMAND_PROFILE';

export type Step1CheckStatus = 'PASS' | 'FAIL' | 'SKIPPED';

export type ProjectLifecycleAction = 'ENABLE_SIMULATION' | 'DISABLE' | 'WITHDRAW';

export type OnboardingMemberRole = 'DEVELOPER' | 'INDEPENDENT_SECURITY';

export interface AdminAvailableNode {
  node_id: string;
  os_family?: NodeOsFamily | string;
  status: string;
  supported_projects?: string[];
}

export interface AdminAvailableMember {
  actor_id: string;
  name: string;
  dept?: string;
  eligible_roles: OnboardingMemberRole[];
}

export interface AdminBotBindingState {
  delivery_configured: boolean;
  observer_configured: boolean;
  last_rotated_at?: string | null;
}

export interface AdminRepoConfigView {
  repo_key: string;
  display_name?: string;
  project_path: string | null;
  gitlab_project_id: number | null;
  target_branch: string;
  node_selector: string;
  repo_role: RepoRole;
  workspace_kind?: WorkspaceKind;
  baseline?: string | null;
  bot_user_id: number | null;
  delivery_token_id: number | null;
  observer_bot_id: number | null;
  observer_token_id: number | null;
  bot_binding_state: AdminBotBindingState;
}

export interface AdminRepoCreateInput {
  repo_key: string;
  display_name: string;
  project_path: string;
  gitlab_project_id: number;
  target_branch: string;
  node_selector: string;
  repo_role: RepoRole;
  baseline: string | null;
  bot_user_id: number;
  delivery_token_id: number;
  observer_bot_id: number;
  observer_token_id: number;
  delivery_token: string;
  observer_token: string;
}

export interface AdminRepoPatchInput {
  repo_key: string;
  display_name: string;
  project_path: string;
  gitlab_project_id: number;
  target_branch: string;
  node_selector: string;
  repo_role: RepoRole;
  baseline: string | null;
  bot_user_id?: number;
  delivery_token_id?: number;
  observer_bot_id?: number;
  observer_token_id?: number;
}

export interface MemberBindingRights {
  write_repos: string[];
  deliver_repos: string[];
  accept_repos: string[];
}

export interface MemberBindingView {
  actor_id: string;
  gitlab_user_id: number | null;
  project_role: OnboardingMemberRole;
  rights: MemberBindingRights;
}

export interface MemberBindingInput {
  actor_id: string;
  gitlab_user_id: number | null;
  project_role: OnboardingMemberRole;
  rights: MemberBindingRights;
}

export interface AdminCommandStepInput {
  repo_key: string;
  slot: CommandSlot;
  argv: string[];
  cwd: string;
  timeout_seconds: number | null;
  required?: true;
  reviewed_files: Record<string, string>;
}

export interface AdminCommandProfileInput {
  profile_version: string;
  config_source: 'CONTROL_PLANE_ALLOWLIST';
  steps: AdminCommandStepInput[];
}

export interface AdminAdmissionFlags {
  read_allowed: boolean;
  preview: boolean;
  report: boolean;
}

export interface Step1CheckItem {
  check_code: Step1CheckCode;
  label: string;
  status: Step1CheckStatus;
  reason_code: string | null;
  summary: string;
  remediation: string | null;
}

export interface Step1RepoVerifyResult {
  repo_key: string;
  project_path: string;
  target_branch: string;
  status: Step1CheckStatus;
  checks: Step1CheckItem[];
}

export interface Step1VerifyReport {
  verify_id: string;
  project_id: string;
  config_version: number;
  overall_status: 'PASS' | 'FAIL';
  onboarding_status: ProjectOnboardingStatus;
  verified_at: string;
  duration_ms: number;
  remote_writes: number;
  can_enable_simulation: boolean;
  repositories: Step1RepoVerifyResult[];
}

export interface AdminProjectSummary {
  project_id: string;
  org_id?: string;
  name: string;
  source_kind: ProjectSourceKind;
  managed_via_web: boolean;
  deletable: boolean;
  onboarding_status: ProjectOnboardingStatus;
  readiness_status: string;
  config_version: number;
  policy_version: string;
  repo_topology: RepoTopology;
  repo_count: number;
  remote_origin_redacted: string | null;
  transport_policy: GitTransportPolicy;
  preview_mode: PreviewMode;
  default_delivery_mode: 'SIMULATION' | 'REAL';
  real_delivery_allowed: boolean;
  bots_configured: boolean;
  last_verify_status: LastVerifyStatus;
  last_verify_at: string | null;
  updated_at?: string | null;
  updated_by?: string | null;
}

export interface AdminProjectListResponse {
  actor?: Actor;
  can_manage: boolean;
  allowed_intranet_http_origins?: string[];
  available_nodes: AdminAvailableNode[];
  available_members?: AdminAvailableMember[];
  items: AdminProjectSummary[];
}

export interface AdminProjectDetail extends AdminProjectSummary {
  origin?: string | null;
  ca_bundle_configured?: boolean;
  admission_flags?: AdminAdmissionFlags;
  repos: AdminRepoConfigView[];
  member_bindings: MemberBindingView[];
  command_profile?: AdminCommandProfileInput | null;
  last_step1_report?: Step1VerifyReport | null;
  last_verify_config_version?: number | null;
  readonly?: boolean;
  read_only?: boolean;
  operation_id?: string | null;
}

export interface CreateAdminProjectRequest {
  project_id: string;
  name: string;
  policy_version: string;
  transport_policy: GitTransportPolicy;
  origin: string;
  confirm_intranet_http_risk: boolean;
  ca_bundle_pem: string | null;
  preview_mode: PreviewMode;
  admission_flags: AdminAdmissionFlags;
  repos: AdminRepoCreateInput[];
  member_bindings: MemberBindingInput[];
  command_profile: AdminCommandProfileInput;
  change_reason: string;
}

export interface UpdateAdminProjectRequest {
  expected_config_version: number;
  name?: string;
  policy_version?: string;
  transport_policy?: GitTransportPolicy;
  origin?: string;
  confirm_intranet_http_risk?: boolean;
  ca_bundle_pem?: string | null;
  preview_mode?: PreviewMode;
  admission_flags?: AdminAdmissionFlags;
  repos?: AdminRepoPatchInput[];
  member_bindings?: MemberBindingInput[];
  command_profile?: AdminCommandProfileInput;
  change_reason: string;
}

export interface RepoCredentialRotationInput {
  repo_key: string;
  bot_user_id: number;
  delivery_token_id: number;
  observer_bot_id: number;
  observer_token_id: number;
  delivery_token: string;
  observer_token: string;
}

export interface RotateProjectCredentialsRequest {
  expected_config_version: number;
  reason: string;
  rotations: RepoCredentialRotationInput[];
}

export interface VerifyAdminProjectRequest {
  repo_keys?: string[];
}

export interface DraftInspectConnectionInput {
  transport_policy: GitTransportPolicy;
  origin: string;
  confirm_intranet_http_risk: boolean;
  ca_bundle_pem?: string | null;
  project_path: string;
  gitlab_project_id: number;
  delivery_token: string;
  observer_token: string;
}

export interface RemoteInspectRequest {
  repo_key: string;
  target_branch: string;
  file_paths: string[];
  draft_connection?: DraftInspectConnectionInput | null;
}

export interface RemoteProtectedBranchItem {
  name: string;
  allow_force_push: boolean;
  bot_can_push: boolean;
  compliant: boolean;
}

export interface RemoteReviewedFileItem {
  path: string;
  found: boolean;
  sha256: string | null;
  size_bytes: number | null;
  ref_commit?: string | null;
}

export interface RemoteInspectResponse {
  inspected_at: string;
  remote_writes: number;
  protected_branches: RemoteProtectedBranchItem[];
  reviewed_files: RemoteReviewedFileItem[];
}

export interface ProjectLifecycleRequest {
  action: ProjectLifecycleAction;
  expected_config_version: number;
  reason: string;
  confirm_project_id?: string | null;
}

export interface OnboardingWriteActions {
  createAdminProject: (body: CreateAdminProjectRequest) => Promise<AdminProjectDetail>;
  updateAdminProject: (
    projectId: string,
    body: UpdateAdminProjectRequest,
  ) => Promise<AdminProjectDetail>;
  rotateProjectCredentials: (
    projectId: string,
    body: RotateProjectCredentialsRequest,
  ) => Promise<AdminProjectDetail>;
  verifyAdminProject: (
    projectId: string,
    body?: VerifyAdminProjectRequest,
  ) => Promise<Step1VerifyReport>;
  inspectAdminProjectRemote: (
    projectId: string,
    body: RemoteInspectRequest,
  ) => Promise<RemoteInspectResponse>;
  inspectDraftProjectRemote: (
    body: RemoteInspectRequest,
  ) => Promise<RemoteInspectResponse>;
  transitionAdminProjectLifecycle: (
    projectId: string,
    body: ProjectLifecycleRequest,
  ) => Promise<AdminProjectDetail>;
}

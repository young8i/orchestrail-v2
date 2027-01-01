import type {
  AdminAvailableMember,
  AdminAvailableNode,
  AdminCommandStepInput,
  AdminProjectDetail,
  AdminProjectSummary,
  CreateAdminProjectRequest,
  LastVerifyStatus,
  MemberBindingRights,
  OnboardingMemberRole,
  ProjectOnboardingStatus,
  Step1CheckCode,
  Step1CheckItem,
  UpdateAdminProjectRequest,
} from '../../api/projectOnboardingTypes';
import type { CommandSlot } from '../../api/genericRepoTypes';
import { assertProjectEdit, newRepoDraft, requiredSteps, sameValue } from './onboardingEdits';
import type {
  GitTransportPolicy,
  PreviewMode,
  ProjectReadinessResponse,
  RepoRole,
} from '../../api/types';

export const APPROVED_R1_TOOLS = [
  'mvn', 'maven', 'gradle', 'java',
  'npm', 'yarn', 'pnpm', 'node',
  'python', 'python3', 'python3.12', 'pytest',
  'go', 'cargo', 'make', 'ruby',
] as const;

export const COMMAND_SLOT_LIMITS: Record<string, number> = {
  install: 300,
  build: 300,
  lint: 120,
  unit_test: 300,
  preview_start: 60,
  preview_healthcheck: 30,
};

export interface WizardRepoDraft {
  repo_key: string;
  display_name: string;
  project_path: string;
  gitlab_project_id: string;
  target_branch: string;
  node_selector: string;
  repo_role: RepoRole;
  baseline?: string | null;
  bot_user_id: string;
  delivery_token_id: string;
  observer_bot_id: string;
  observer_token_id: string;
  delivery_token: string;
  observer_token: string;
  delivery_configured?: boolean;
  observer_configured?: boolean;
}

export interface WizardMemberDraft {
  actor_id: string;
  gitlab_user_id: string;
  project_role: OnboardingMemberRole;
  rights: MemberBindingRights;
}

export interface WizardReviewedFileDraft {
  path: string;
  sha256: string;
}

export interface WizardCommandStepDraft {
  repo_key: string;
  slot: CommandSlot;
  tool: string;
  args: string[];
  cwd: string;
  timeout_seconds: string;
  reviewed_files: WizardReviewedFileDraft[];
}

export interface WizardDraftState {
  project_id: string;
  name: string;
  policy_version: string;
  transport_policy: GitTransportPolicy;
  origin: string;
  confirm_intranet_http_risk: boolean;
  ca_bundle_pem: string;
  ca_bundle_configured?: boolean;
  preview_mode: PreviewMode;
  profile_version: string;
  change_reason: string;
  repos: WizardRepoDraft[];
  removedRepoKeys: string[];
  member_bindings: WizardMemberDraft[];
  steps: WizardCommandStepDraft[];
}

export function parsePositiveInt(raw: string): number | null {
  const s = raw.trim();
  if (!/^[1-9]\d*$/.test(s)) return null;
  const n = Number(s);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

export function isProtectedProject(
  project: Pick<AdminProjectSummary, 'project_id' | 'source_kind' | 'deletable'>,
): boolean {
  return (
    project.source_kind === 'BUILTIN_DEMO' ||
    !project.deletable ||
    project.project_id.trim().toLowerCase() === 'mall-core'
  );
}

export function formatOnboardingStatus(status: ProjectOnboardingStatus): {
  label: string;
  badgeClass: string;
} {
  switch (status) {
    case 'ACTIVE_SIMULATION':
      return { label: 'SIMULATION 试点中', badgeClass: 'badge-sim' };
    case 'VERIFIED':
      return { label: '已核验待启用', badgeClass: 'badge-ok' };
    case 'DISABLED':
      return { label: '已停用', badgeClass: 'badge-warn' };
    case 'REVOKED':
      return { label: '已撤出', badgeClass: 'badge-danger' };
    case 'DRAFT':
    default:
      return { label: '草稿', badgeClass: 'badge-neutral' };
  }
}

export function formatVerifyStatus(status: LastVerifyStatus | 'EXPIRED', total = 6) {
  if (status === 'EXPIRED') return { label: '! 核验已过期', className: 'st-warn' };
  if (status === 'PASS') return { label: `✓ ${total}/${total} 通过`, className: 'st-ok' };
  if (status === 'FAIL') return { label: '✕ 存在失败项', className: 'st-danger' };
  return { label: '○ 待核验', className: 'st-muted' };
}

export function createEmptyWizardDraft(
  nodes: AdminAvailableNode[],
  members: AdminAvailableMember[],
): WizardDraftState {
  const defaultNode = nodes[0]?.node_id ?? 'mn01-node-01';
  const defaultRepoKey = 'app_repo';
  const firstDev = members.find((m) => m.eligible_roles.includes('DEVELOPER'));
  return {
    project_id: '',
    name: '',
    policy_version: 'policy-v1.0',
    transport_policy: 'HTTPS_STRICT',
    origin: '',
    confirm_intranet_http_risk: false,
    ca_bundle_pem: '',
    preview_mode: 'HEADLESS_CHECKS_ONLY',
    profile_version: 'cmd-v1',
    change_reason: '管理台可视化接入业务项目（默认 SIMULATION 试点）',
    removedRepoKeys: [],
    repos: [newRepoDraft(defaultRepoKey, defaultNode)],
    member_bindings: firstDev
      ? [
          {
            actor_id: firstDev.actor_id, gitlab_user_id: '', project_role: 'DEVELOPER',
            rights: { write_repos: [defaultRepoKey], deliver_repos: [defaultRepoKey], accept_repos: [defaultRepoKey] },
          },
        ]
      : [],
    steps: requiredSteps(defaultRepoKey),
  };
}

export function createDraftFromDetail(detail: AdminProjectDetail): WizardDraftState {
  const steps: WizardCommandStepDraft[] = (detail.command_profile?.steps ?? []).map((s: AdminCommandStepInput) => ({
    repo_key: s.repo_key,
    slot: s.slot,
    tool: s.argv[0] ?? 'mvn',
    args: s.argv.slice(1),
    cwd: s.cwd || '.',
    timeout_seconds: String(s.timeout_seconds ?? ''),
    reviewed_files: Object.entries(s.reviewed_files ?? {}).map(([path, sha256]) => ({ path, sha256 })),
  }));
  return {
    project_id: detail.project_id,
    name: detail.name,
    policy_version: detail.policy_version,
    transport_policy: detail.transport_policy,
    origin: detail.origin ?? detail.remote_origin_redacted ?? '',
    confirm_intranet_http_risk: detail.transport_policy === 'CONTROLLED_INTRANET_HTTP',
    ca_bundle_pem: '',
    ca_bundle_configured: detail.ca_bundle_configured,
    preview_mode: detail.preview_mode,
    profile_version: detail.command_profile?.profile_version ?? 'cmd-v1',
    change_reason: '',
    removedRepoKeys: [],
    repos: detail.repos.map((r) => ({
      repo_key: r.repo_key, display_name: r.display_name ?? '', project_path: r.project_path ?? '',
      gitlab_project_id: String(r.gitlab_project_id ?? ''), target_branch: r.target_branch,
      node_selector: r.node_selector, repo_role: r.repo_role, baseline: r.baseline,
      bot_user_id: String(r.bot_user_id ?? ''), delivery_token_id: String(r.delivery_token_id ?? ''),
      observer_bot_id: String(r.observer_bot_id ?? ''), observer_token_id: String(r.observer_token_id ?? ''),
      delivery_token: '', observer_token: '',
      delivery_configured: r.bot_binding_state?.delivery_configured,
      observer_configured: r.bot_binding_state?.observer_configured,
    })),
    member_bindings: detail.member_bindings.map((m) => ({
      actor_id: m.actor_id,
      gitlab_user_id: m.gitlab_user_id != null ? String(m.gitlab_user_id) : '',
      project_role: m.project_role,
      rights: {
        write_repos: [...m.rights.write_repos],
        deliver_repos: [...m.rights.deliver_repos],
        accept_repos: [...m.rights.accept_repos],
      },
    })),
    steps,
  };
}

export function wipeDraftTokens(draft: WizardDraftState): WizardDraftState {
  return { ...draft, ca_bundle_pem: '', repos: draft.repos.map((r) => ({ ...r, delivery_token: '', observer_token: '' })) };
}

function buildSharedPayload(draft: WizardDraftState) {
  return {
    name: draft.name.trim(),
    policy_version: draft.policy_version.trim(),
    transport_policy: draft.transport_policy,
    origin: draft.origin.trim(),
    confirm_intranet_http_risk: draft.confirm_intranet_http_risk,
    preview_mode: draft.preview_mode,
    admission_flags: {
      read_allowed: true,
      preview: draft.preview_mode === 'MANAGED_PREVIEW',
      report: true,
    },
    member_bindings: draft.member_bindings.map((m) => ({
      actor_id: m.actor_id.trim(),
      gitlab_user_id: parsePositiveInt(m.gitlab_user_id),
      project_role: m.project_role,
      rights: m.rights,
    })),
    command_profile: {
      profile_version: draft.profile_version.trim(),
      config_source: 'CONTROL_PLANE_ALLOWLIST' as const,
      steps: draft.steps.map((s) => ({
        repo_key: s.repo_key.trim(),
        slot: s.slot,
        argv: [s.tool, ...s.args],
        cwd: s.cwd || '.',
        timeout_seconds: parsePositiveInt(s.timeout_seconds),
        required: true as const,
        reviewed_files: Object.fromEntries(
          s.reviewed_files.map((rf) => [rf.path, rf.sha256.trim().toLowerCase()]),
        ),
      })),
    },
    change_reason: draft.change_reason.trim(),
  };
}

function repoSettings(repo: WizardRepoDraft) {
  return {
    repo_key: repo.repo_key.trim(),
    display_name: repo.display_name || repo.repo_key.trim(),
    project_path: repo.project_path.trim(),
    gitlab_project_id: parsePositiveInt(repo.gitlab_project_id)!,
    target_branch: repo.target_branch.trim(),
    node_selector: repo.node_selector.trim(),
    repo_role: repo.repo_role,
    baseline: repo.baseline ?? null,
  };
}

export function buildCreateProjectPayload(draft: WizardDraftState): CreateAdminProjectRequest {
  return {
    project_id: draft.project_id.trim(),
    ...buildSharedPayload(draft),
    ca_bundle_pem: draft.transport_policy === 'HTTPS_STRICT' ? draft.ca_bundle_pem.trim() || null : null,
    repos: draft.repos.map((r) => ({
      ...repoSettings({ ...r, display_name: r.display_name.trim() }),
      bot_user_id: parsePositiveInt(r.bot_user_id)!,
      delivery_token_id: parsePositiveInt(r.delivery_token_id)!,
      observer_bot_id: parsePositiveInt(r.observer_bot_id)!,
      observer_token_id: parsePositiveInt(r.observer_token_id)!,
      delivery_token: r.delivery_token,
      observer_token: r.observer_token,
    })),
  };
}

export function buildUpdateProjectPayload(
  draft: WizardDraftState,
  detail: AdminProjectDetail,
): UpdateAdminProjectRequest {
  assertProjectEdit(draft, detail);
  const original = createDraftFromDetail(detail);
  const values = buildSharedPayload(draft);
  const patch: UpdateAdminProjectRequest = {
    expected_config_version: detail.config_version,
    change_reason: values.change_reason,
  };
  // PATCH uses field presence. Only a newly supplied certificate may replace the private bundle.
  if (draft.ca_bundle_pem.trim()) patch.ca_bundle_pem = draft.ca_bundle_pem.trim();
  if (draft.name !== original.name) patch.name = values.name;
  if (draft.policy_version !== original.policy_version) patch.policy_version = values.policy_version;
  if (draft.transport_policy !== original.transport_policy || draft.origin !== original.origin) {
    patch.transport_policy = values.transport_policy;
    patch.origin = values.origin;
    patch.confirm_intranet_http_risk = values.confirm_intranet_http_risk;
  }
  if (draft.preview_mode !== original.preview_mode) {
    patch.preview_mode = draft.preview_mode;
    if (draft.preview_mode === 'MANAGED_PREVIEW' && !detail.admission_flags?.preview) {
      patch.admission_flags = { ...values.admission_flags, ...detail.admission_flags, preview: true };
    }
  }
  if (!sameValue(draft.member_bindings, original.member_bindings)) patch.member_bindings = values.member_bindings;
  if (draft.profile_version !== original.profile_version || !sameValue(draft.steps, original.steps)) {
    patch.command_profile = values.command_profile;
  }
  // Nested lists replace the entire collection, including metadata that has no editor.
  const repos = draft.repos.map(repoSettings);
  if (!sameValue(repos, original.repos.map(repoSettings))) patch.repos = repos;
  return patch;
}

export function getCheckRemediationAction(check: Step1CheckItem): {
  guidance: string;
  jumpTarget: 'step1' | 'step3' | 'rotate' | null;
  jumpLabel: string | null;
} {
  if (check.remediation) {
    const code = check.check_code;
    if (code === 'OBSERVER_BOT_POLICY' || code === 'DELIVERY_BOT_POLICY') {
      return { guidance: check.remediation, jumpTarget: 'rotate', jumpLabel: '去轮换令牌' };
    }
    if (code === 'R1_COMMAND_PROFILE') {
      return { guidance: check.remediation, jumpTarget: 'step3', jumpLabel: '去修改 R1 命令白名单' };
    }
    return { guidance: check.remediation, jumpTarget: 'step1', jumpLabel: '去修改仓库配置' };
  }
  const map: Record<Step1CheckCode, { guidance: string; jumpTarget: 'step1' | 'step3' | 'rotate'; jumpLabel: string }> = {
    TRANSPORT_SECURITY: { guidance: '请核对远端原点协议、RFC1918 私网 IPv4:port 与可选附加白名单设置。', jumpTarget: 'step1', jumpLabel: '去修改传输配置' },
    OBSERVER_BOT_POLICY: { guidance: '请确保观察机器人为项目级 Maintainer 且仅具 read_api 权限、未过期。', jumpTarget: 'rotate', jumpLabel: '去轮换令牌' },
    DELIVERY_BOT_POLICY: { guidance: '请确保交付机器人为 Developer 且仅具 api+write_repository 权限并与观察机器人互斥。', jumpTarget: 'rotate', jumpLabel: '去轮换令牌' },
    TARGET_BRANCH_PROTECTION: { guidance: '请在 GitLab 受保护分支设置中关闭 Allow force push 且禁止交付机器人直推目标分支。', jumpTarget: 'step1', jumpLabel: '去修改目标分支' },
    HUMAN_MEMBER_MAPPING: { guidance: '请核实已绑定的实名开发者 GitLab ID 活跃且具备仓库项目成员资格。', jumpTarget: 'step1', jumpLabel: '去修改成员映射' },
    R1_COMMAND_PROFILE: { guidance: '请核对 build/unit_test 必选槽位与受审文件 64 位 SHA-256 摘要是否与目标分支一致。', jumpTarget: 'step3', jumpLabel: '去修改 R1 白名单' },
  };
  return map[check.check_code];
}

export function toProjectReadinessSummary(detail: AdminProjectDetail): ProjectReadinessResponse {
  return {
    project_id: detail.project_id,
    name: detail.name,
    policy_version: detail.policy_version,
    readiness_status: detail.readiness_status,
    repo_topology: detail.repo_topology,
    preview_mode: detail.preview_mode,
    transport_policy: detail.transport_policy,
    default_delivery_mode: detail.default_delivery_mode,
    real_delivery_allowed: detail.real_delivery_allowed,
    repositories: detail.repos.map((r) => ({
      repo_key: r.repo_key, display_name: r.display_name, target_branch: r.target_branch,
      node: r.node_selector, status: detail.readiness_status === 'READY' ? 'READY' : detail.onboarding_status,
      baseline: r.baseline ?? null, repo_role: r.repo_role, workspace_kind: r.workspace_kind ?? 'REAL_GIT',
      remote_origin_redacted: detail.remote_origin_redacted, project_path: r.project_path, transport_policy: detail.transport_policy,
    })),
    checks: [],
    command_profile_summary: detail.command_profile
      ? {
          profile_version: detail.command_profile.profile_version,
          config_source: detail.command_profile.config_source,
          preview_mode: detail.preview_mode,
          steps: detail.command_profile.steps.map((s) => ({
            repo_key: s.repo_key, slot: s.slot, display_command: s.argv.join(' '),
            timeout_seconds: s.timeout_seconds ?? COMMAND_SLOT_LIMITS[s.slot]!, required: s.required ?? true,
          })),
        }
      : null,
  };
}

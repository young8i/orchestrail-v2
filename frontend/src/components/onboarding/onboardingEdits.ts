import type { AdminProjectDetail } from '../../api/projectOnboardingTypes';
import type { WizardCommandStepDraft, WizardDraftState, WizardRepoDraft } from './onboardingHelpers';

export class ProjectEditError extends Error {}

export function newRepoDraft(repo_key: string, node_selector: string): WizardRepoDraft {
  return {
    repo_key, node_selector, display_name: '', project_path: '', gitlab_project_id: '',
    target_branch: 'main', repo_role: 'MODIFIABLE',
    bot_user_id: '', delivery_token_id: '', observer_bot_id: '', observer_token_id: '',
    delivery_token: '', observer_token: '',
  };
}

export function requiredSteps(repo_key: string): WizardCommandStepDraft[] {
  return (['build', 'unit_test'] as const).map((slot) => ({
    repo_key, slot, tool: 'mvn', cwd: '.', timeout_seconds: '300',
    args: slot === 'build' ? ['-B', '-DskipTests', 'compile'] : ['-B', 'test'],
    reviewed_files: [{ path: 'pom.xml', sha256: '' }],
  }));
}

export function canRemoveRepo(draft: WizardDraftState, index: number, editing: boolean) {
  return draft.repos.length > 1 && (!editing ||
    draft.repos.some((r, i) => i !== index && r.repo_role === 'MODIFIABLE'));
}

export function removeRepoDraft(draft: WizardDraftState, index: number, editing: boolean, confirmed: string | null) {
  const key = draft.repos[index]?.repo_key;
  if (key === undefined || !canRemoveRepo(draft, index, editing) || (editing && confirmed !== key)) return draft;
  return {
    ...draft,
    removedRepoKeys: editing ? [...draft.removedRepoKeys, key] : draft.removedRepoKeys,
    repos: draft.repos.filter((_, i) => i !== index),
    steps: draft.steps.filter((s) => s.repo_key !== key),
    member_bindings: draft.member_bindings.map((m) => ({
      ...m,
      rights: {
        write_repos: m.rights.write_repos.filter((k) => k !== key),
        deliver_repos: m.rights.deliver_repos.filter((k) => k !== key),
        accept_repos: m.rights.accept_repos.filter((k) => k !== key),
      },
    })),
  };
}

export function visibleStep(draft: WizardDraftState, step: WizardCommandStepDraft) {
  if (step.slot.startsWith('preview_') && draft.preview_mode !== 'MANAGED_PREVIEW') return false;
  return draft.repos.some((r) => r.repo_key === step.repo_key && r.repo_role === 'MODIFIABLE');
}

// Keep temporarily hidden steps and rights in the draft if the role is toggled back.
export function forSubmission(draft: WizardDraftState): WizardDraftState {
  const writable = new Set(draft.repos.filter((r) => r.repo_role === 'MODIFIABLE').map((r) => r.repo_key));
  return {
    ...draft,
    steps: draft.steps.filter((s) => visibleStep(draft, s)),
    member_bindings: draft.member_bindings.map((m) => {
      const allowed = (key: string) => m.project_role === 'DEVELOPER' && writable.has(key);
      return {
        ...m,
        rights: {
          write_repos: m.rights.write_repos.filter(allowed),
          deliver_repos: m.rights.deliver_repos.filter(allowed),
          accept_repos: m.rights.accept_repos.filter(allowed),
        },
      };
    }),
  };
}

// Both sides come from the same draft projection, with stable member, repo and slot order.
export function sameValue(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function assertProjectEdit(draft: WizardDraftState, detail: AdminProjectDetail) {
  if (detail.project_id !== draft.project_id || detail.read_only || detail.readonly || !detail.deletable) {
    throw new ProjectEditError('当前项目不可编辑，请重新加载详情。');
  }
  if (draft.transport_policy === 'CONTROLLED_INTRANET_HTTP' &&
      (detail.ca_bundle_configured || draft.ca_bundle_pem.trim())) {
    throw new ProjectEditError('受控内网 HTTP 不支持 CA 证书。请保留 HTTPS，当前配置未保存。');
  }

  // PATCH replaces the installation. A missing key also destroys that repo's private binding.
  const removed = new Set(draft.removedRepoKeys);
  const expected = detail.repos.filter((r) => !removed.has(r.repo_key));
  const keys = draft.repos.map((r) => r.repo_key);
  if (detail.repo_count !== detail.repos.length || expected.length + removed.size !== detail.repos.length ||
      !sameValue(expected.map((r) => r.repo_key), keys) || new Set(keys).size !== keys.length ||
      keys.length > 16 || !draft.repos.some((r) => r.repo_role === 'MODIFIABLE')) {
    throw new ProjectEditError('编辑时不能新增仓库、修改仓库键或移除未经确认的仓库，且须保留可修改仓库。');
  }
  if (expected.some((r, i) => r.baseline !== draft.repos[i]?.baseline)) {
    throw new ProjectEditError('仓库基线与原配置不一致，请重新加载详情。');
  }
}

function mergeField<T>(original: T, local: T, latest: T, label: string): T {
  if (sameValue(original, local)) return latest;
  if (sameValue(original, latest) || sameValue(local, latest)) return local;
  throw new ProjectEditError(`双方都修改了${label}。已保留草稿，请对照后重新打开编辑，避免覆盖他人的更改。`);
}

function mergeRepo(original: WizardRepoDraft, local: WizardRepoDraft, latest: WizardRepoDraft) {
  const merged = { ...latest };
  const fields = ['display_name', 'project_path', 'gitlab_project_id', 'target_branch', 'node_selector'] as const;
  for (const field of fields) {
    merged[field] = mergeField(original[field], local[field], latest[field], '仓库配置');
  }
  merged.repo_role = mergeField(original.repo_role, local.repo_role, latest.repo_role, '仓库角色');
  return merged;
}

export function rebaseProjectDraft(
  original: WizardDraftState,
  local: WizardDraftState,
  latest: WizardDraftState,
): WizardDraftState {
  const repoKeys = (draft: WizardDraftState) => draft.repos.map((r) => r.repo_key);
  if (local.removedRepoKeys.length || !sameValue(repoKeys(original), repoKeys(local)) ||
      !sameValue(repoKeys(original), repoKeys(latest)) || original.project_id !== latest.project_id) {
    throw new ProjectEditError('仓库清单有变动。已保留草稿，请重新打开编辑并核对仓库及托管凭据。');
  }

  // Keep concurrent changes to unedited fields. Never retry a stale nested list over a newer one.
  return {
    ...latest,
    name: mergeField(original.name, local.name, latest.name, '名称'),
    policy_version: mergeField(original.policy_version, local.policy_version, latest.policy_version, '策略版本'),
    origin: mergeField(original.origin, local.origin, latest.origin, 'GitLab 原点'),
    transport_policy: mergeField(original.transport_policy, local.transport_policy, latest.transport_policy, '传输策略'),
    confirm_intranet_http_risk: mergeField(original.confirm_intranet_http_risk, local.confirm_intranet_http_risk,
      latest.confirm_intranet_http_risk, '风险确认'),
    preview_mode: mergeField(original.preview_mode, local.preview_mode, latest.preview_mode, '预览模式'),
    profile_version: mergeField(original.profile_version, local.profile_version, latest.profile_version, '命令版本'),
    steps: mergeField(original.steps, local.steps, latest.steps, '命令白名单'),
    member_bindings: mergeField(original.member_bindings, local.member_bindings, latest.member_bindings, '成员权限'),
    repos: latest.repos.map((r, i) => mergeRepo(original.repos[i]!, local.repos[i]!, r)),
    ca_bundle_pem: local.ca_bundle_pem,
    change_reason: local.change_reason,
  };
}

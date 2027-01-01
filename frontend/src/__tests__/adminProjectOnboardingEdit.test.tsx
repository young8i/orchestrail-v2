import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import type { AdminProjectDetail, UpdateAdminProjectRequest } from '../api/projectOnboardingTypes';
import { ControlledWriteClient } from '../api/writeClient';
import { AdminProjectWizardDrawer } from '../components/onboarding/AdminProjectWizardDrawer';
import {
  buildUpdateProjectPayload,
  createDraftFromDetail,
  wipeDraftTokens,
} from '../components/onboarding/onboardingHelpers';

const PEM = '-----BEGIN CERTIFICATE-----\nU3ludGhldGlj\n-----END CERTIFICATE-----';
const reason = '修订项目配置';
const primary = {
  repo_key: 'primary', display_name: ' 主仓 ', project_path: 'lab/primary', gitlab_project_id: 21,
  target_branch: 'trunk', node_selector: 'node-a', repo_role: 'MODIFIABLE' as const, baseline: 'a'.repeat(40),
};
const secondary = {
  repo_key: 'support', display_name: '联调', project_path: 'lab/support', gitlab_project_id: 22,
  target_branch: 'release/2', node_selector: 'node-b', repo_role: 'INTEGRATION_ONLY' as const, baseline: 'b'.repeat(64),
};

function detail(configured = true): AdminProjectDetail {
  return {
    project_id: 'edit-lab', name: '合成项目', source_kind: 'WEB_MANAGED', managed_via_web: true,
    deletable: true, onboarding_status: 'VERIFIED', readiness_status: 'PENDING_VERIFY',
    config_version: 8, policy_version: 'custom-policy', repo_topology: 'MULTI_REPO', repo_count: 2,
    remote_origin_redacted: 'https://lab.example.invalid', transport_policy: 'HTTPS_STRICT',
    preview_mode: 'HEADLESS_CHECKS_ONLY', default_delivery_mode: 'SIMULATION', real_delivery_allowed: false,
    bots_configured: true, last_verify_status: 'PASS', last_verify_at: null, ca_bundle_configured: configured,
    admission_flags: { read_allowed: true, report: true, preview: true },
    repos: [primary, secondary].map((r, i) => ({
      ...r, workspace_kind: 'REAL_GIT', bot_user_id: 100 + i, delivery_token_id: 200 + i,
      observer_bot_id: 300 + i, observer_token_id: 400 + i,
      bot_binding_state: { delivery_configured: true, observer_configured: true, last_rotated_at: null },
    })),
    member_bindings: [
      { actor_id: 'lab-dev', gitlab_user_id: 10, project_role: 'DEVELOPER',
        rights: { write_repos: ['primary'], deliver_repos: [], accept_repos: ['primary'] } },
      { actor_id: 'lab-sec', gitlab_user_id: null, project_role: 'INDEPENDENT_SECURITY',
        rights: { write_repos: [], deliver_repos: [], accept_repos: [] } },
    ],
    command_profile: {
      config_source: 'CONTROL_PLANE_ALLOWLIST', profile_version: 'r1-custom',
      steps: (['build', 'unit_test', 'lint'] as const).map((slot, i) => ({
        repo_key: 'primary', slot, argv: ['node', 'check.js', '--label=two words'], cwd: 'pkg/tools',
        timeout_seconds: i ? 37 : null, required: true,
        reviewed_files: { 'check.js': 'a'.repeat(64), 'lib.js': 'b'.repeat(64) },
      })),
    },
  };
}

const field = (id: string) => screen.getByTestId(id);
const fill = (id: string, value: string) => fireEvent.change(field(id), { target: { value } });
const click = (id: string) => fireEvent.click(field(id));
const submit = () => { click('wizard-step-tab-3'); click('wizard-submit-btn'); };

// Use the production write client and capture the JSON at fetch, before the simulated response.
function edit(initial = detail(), latest?: AdminProjectDetail) {
  const requests: UpdateAdminProjectRequest[] = [];
  const onSaved = vi.fn();
  const fetchImpl = vi.fn(async (url: RequestInfo | URL, init?: RequestInit) => {
    expect(url).toBe('/v2/admin/projects/edit-lab');
    expect(init?.method).toBe('PATCH');
    const body: UpdateAdminProjectRequest = JSON.parse(String(init?.body));
    requests.push(body);
    if (latest && requests.length === 1) {
      return Response.json({ error: { code: 'STALE_PROJECT_CONFIG_VERSION',
        details: { current_config_version: latest.config_version } } }, { status: 409 });
    }
    const saved = latest ?? initial;
    return Response.json({
      ...saved, name: body.name ?? saved.name, config_version: saved.config_version + 1,
      ca_bundle_configured: 'ca_bundle_pem' in body ? !!body.ca_bundle_pem : saved.ca_bundle_configured,
      admission_flags: body.admission_flags ?? saved.admission_flags,
    });
  });
  const client = new ControlledWriteClient({ authClient: new DefaultAuthClient({ fetchImpl }), fetchImpl });
  render(
    <AdminProjectWizardDrawer
      open mode="edit" editingDetail={initial} allowedIntranetOrigins={[]} availableNodes={[]} availableMembers={[]}
      connectionLocked={false} busy={false} registerDirtyGuard={vi.fn()} onCreate={vi.fn()}
      onUpdate={client.updateAdminProject.bind(client)} onInspectRemote={vi.fn()} onRequestRotate={vi.fn()}
      onReloadDetail={vi.fn().mockResolvedValue(latest)} onSaved={onSaved} onClose={vi.fn()}
    />,
  );
  fill('wizard-change-reason-input', reason);
  return { requests, onSaved, fetchImpl };
}

describe('普通编辑的 PATCH 与保存结果', () => {
  it.each([true, false])('只改名称保留 CA、准入和各仓配置，已配置 CA = %s', async (configured) => {
    const before = detail(configured);
    const { requests, onSaved } = edit(before);
    expect(field('wizard-ca-pem-input')).toHaveValue('');
    fill('wizard-project-name-input', '改名');
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests[0]).not.toHaveProperty('ca_bundle_pem');
    expect(requests).toEqual([{ name: '改名', expected_config_version: 8, change_reason: reason }]);
    expect(onSaved).toHaveBeenCalledWith({ ...before, name: '改名', config_version: 9 });
  });

  it('修改单仓分支时保留两仓基线、原始显示名、角色和节点，不发送任何绑定字段', async () => {
    const { requests, onSaved } = edit();
    fill('repo-branch-input-1', 'release/3');
    fill('wizard-ca-pem-input', '   ');
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests[0]?.repos).toEqual([primary, { ...secondary, target_branch: 'release/3' }]);
    expect(Object.keys(requests[0]!).sort()).toEqual(['change_reason', 'expected_config_version', 'repos']);
  });

  it('显式替换 CA、变更成员和命令时保留其余权限、参数、受审文件与服务端默认超时', async () => {
    const before = detail();
    const { requests, onSaved } = edit(before);
    fill('wizard-ca-pem-input', PEM);
    click('wizard-step-tab-2');
    fill('member-gitlab-id-input-0', '17');
    click('wizard-step-tab-3');
    fill('wizard-profile-version-input', 'r1-next');
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    const body = requests[0]!;
    expect(body.ca_bundle_pem === PEM).toBe(true);
    expect(body.command_profile).toEqual({ ...before.command_profile, profile_version: 'r1-next' });
    expect(body.member_bindings).toEqual([{ ...before.member_bindings[0], gitlab_user_id: 17 }, before.member_bindings[1]]);
    expect(body).not.toHaveProperty('admission_flags');
    expect(body).not.toHaveProperty('repos');
    click('wizard-step-tab-1');
    expect(field('wizard-ca-pem-input')).toHaveValue('');
  });

  it('409 重载后保留本地分支修改，使用最新 CA 状态、基线和其它仓配置重试', async () => {
    const latest = detail();
    latest.config_version = 9;
    latest.name = '他人改名';
    latest.repos[0]!.baseline = 'c'.repeat(40);
    latest.repos[0]!.delivery_token_id = 605;
    latest.repos[1]!.node_selector = 'node-new';
    latest.member_bindings[0]!.gitlab_user_id = 26;
    latest.command_profile!.steps[1]!.timeout_seconds = 50;
    const { requests, onSaved } = edit(detail(false), latest);
    fill('repo-branch-input-0', 'release/new');
    submit();
    fireEvent.click(await screen.findByTestId('wizard-reload-latest-btn'));
    await screen.findByTestId('wizard-stale-reloaded-notice');
    click('wizard-step-tab-1');
    expect(field('wizard-project-name-input')).toHaveValue(latest.name);
    expect(field('repo-branch-input-0')).toHaveValue('release/new');
    expect(field('repo-node-select-1')).toHaveValue('node-new');
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests[1]).toEqual({
      expected_config_version: 9, change_reason: reason,
      repos: [{ ...primary, baseline: 'c'.repeat(40), target_branch: 'release/new' }, { ...secondary, node_selector: 'node-new' }],
    });
    expect(onSaved.mock.calls[0]![0].ca_bundle_configured).toBe(true);
  });

  it('切换预览再切回时保留原有命令，不覆盖准入标志或预览参数', async () => {
    const before = detail();
    before.preview_mode = 'MANAGED_PREVIEW';
    const steps = before.command_profile!.steps;
    steps.push({ ...steps[0]!, slot: 'preview_start', timeout_seconds: 24 },
      { ...steps[1]!, slot: 'preview_healthcheck', timeout_seconds: 9 });
    const { requests, onSaved } = edit(before);
    click('wizard-step-tab-3');
    fill('wizard-preview-mode-select', 'HEADLESS_CHECKS_ONLY');
    expect(screen.queryByTestId('cmd-step-card-preview_start-3')).not.toBeInTheDocument();
    fill('wizard-preview-mode-select', 'MANAGED_PREVIEW');
    expect(field('cmd-step-card-preview_start-3')).toHaveTextContent('two words');
    fill('wizard-profile-version-input', 'next');
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests[0]?.command_profile?.steps).toEqual(steps);
    expect(requests[0]).not.toHaveProperty('admission_flags');
  });

  it('启用受控预览时仅补齐必要的预览许可，原有只读准入值保持不变', async () => {
    const before = detail();
    before.admission_flags = { read_allowed: true, report: true, preview: false };
    const { requests, onSaved } = edit(before);
    click('wizard-step-tab-3');
    fill('wizard-preview-mode-select', 'MANAGED_PREVIEW');
    fill('step-rf-sha-3-0', 'a'.repeat(64));
    fill('step-rf-sha-4-0', 'b'.repeat(64));
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests[0]?.admission_flags).toEqual({ ...before.admission_flags, preview: true });
    expect(requests[0]?.command_profile?.steps.slice(0, 3)).toEqual(before.command_profile?.steps);
  });

  it('不回填或序列化详情中意外出现的只写字段，保留长数字 ID、缺省 ID 和只读绑定', () => {
    const base = detail();
    const original = { ...base, ca_bundle_pem: PEM };
    Object.assign(original.repos[0]!, { delivery_token: 'synthetic', observer_token: 'synthetic', bot_user_id: null });
    original.member_bindings[1]!.gitlab_user_id = 12345678901;
    const draft = createDraftFromDetail(original);
    expect(draft.ca_bundle_pem).toBe('');
    expect(draft.repos[0]).toMatchObject({ bot_user_id: '', delivery_token: '', observer_token: '' });
    draft.repos[0]!.target_branch = 'changed';
    draft.member_bindings[0]!.gitlab_user_id = '70';
    const patch = buildUpdateProjectPayload(draft, original);
    expect(patch.member_bindings?.[1]?.gitlab_user_id).toBe(12345678901);
    expect(patch.repos).toEqual([{ ...primary, target_branch: 'changed' }, secondary]);
    expect(patch).not.toHaveProperty('ca_bundle_pem');
  });

  it('编辑态禁止改键和新增，禁止移除唯一可修改仓库', () => {
    const { fetchImpl } = edit();
    expect(field('repo-key-input-0')).toBeDisabled();
    expect(field('repo-key-input-1')).toBeDisabled();
    expect(screen.queryByTestId('wizard-add-repo-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('wizard-remove-repo-btn-0')).not.toBeInTheDocument();
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it('配置 CA 时禁止切换 HTTP，拒绝私钥，不发请求', () => {
    const { fetchImpl } = edit();
    expect(field('policy-intranet-http-radio')).toBeDisabled();
    expect(screen.getByText(/留空保留原证书/)).toBeInTheDocument();
    fill('wizard-ca-pem-input', '-----BEGIN PRIVATE KEY-----');
    submit();
    expect(field('wizard-validation-errors')).toHaveTextContent('严禁包含私钥');
    expect(fetchImpl).not.toHaveBeenCalled();
    const before = detail();
    const draft = createDraftFromDetail(before);
    draft.transport_policy = 'CONTROLLED_INTRANET_HTTP';
    expect(() => buildUpdateProjectPayload(draft, before)).toThrow(/不支持 CA/);
  });

  it('无 CA 的项目显式切换 HTTP 时要求风险确认，且不触碰 CA', async () => {
    const { requests, fetchImpl, onSaved } = edit(detail(false));
    click('policy-intranet-http-radio');
    fill('wizard-origin-input', 'http://10.1.2.3:8080');
    submit();
    expect(fetchImpl).not.toHaveBeenCalled();
    click('wizard-step-tab-1');
    click('wizard-confirm-http-risk-checkbox');
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests).toEqual([{
      expected_config_version: 8, change_reason: reason, origin: 'http://10.1.2.3:8080',
      transport_policy: 'CONTROLLED_INTRANET_HTTP', confirm_intranet_http_risk: true,
    }]);
  });

  it('移除联调仓必须确认影响，取消时不变，确认后仅发送剩余仓库的完整配置', async () => {
    const { requests, onSaved, fetchImpl } = edit();
    click('wizard-remove-repo-btn-1');
    expect(screen.getByRole('alert')).toHaveTextContent('托管凭据');
    fireEvent.click(screen.getByRole('button', { name: '取消' }));
    expect(field('wizard-repo-row-1')).toBeInTheDocument();
    click('wizard-remove-repo-btn-1');
    fireEvent.click(screen.getByRole('button', { name: '确认移除 support' }));
    expect(screen.queryByTestId('wizard-repo-row-1')).not.toBeInTheDocument();
    expect(fetchImpl).not.toHaveBeenCalled();
    submit();
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(requests).toEqual([{ expected_config_version: 8, change_reason: reason, repos: [primary] }]);
  });

  it.each(['same-field', 'repo-list'])('409 后不覆盖并发修改 %s，保留草稿且零重试请求', async (scenario) => {
    const latest = detail();
    latest.config_version++;
    if (scenario === 'same-field') latest.repos[0]!.target_branch = 'other';
    else { latest.repos.pop(); latest.repo_count--; }
    const { requests } = edit(detail(), latest);
    fill('repo-branch-input-0', 'local');
    submit();
    fireEvent.click(await screen.findByTestId('wizard-reload-latest-btn'));
    expect(await screen.findByTestId('wizard-validation-errors')).toHaveTextContent('已保留草稿');
    expect(field('wizard-submit-btn')).toBeDisabled();
    click('wizard-submit-btn');
    click('wizard-step-tab-1');
    expect(field('repo-branch-input-0')).toHaveValue('local');
    expect(requests).toHaveLength(1);
  });

  it('详情仓库数量不一致时阻断整单保存，不发请求', () => {
    const { fetchImpl } = edit({ ...detail(), repo_count: 3 });
    fill('repo-branch-input-1', 'other');
    submit();
    expect(field('wizard-validation-errors')).toHaveTextContent('仓库');
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it.each(['rename', 'add', 'duplicate', 'missing', 'baseline'])('构造请求时拦截异常仓库配置 %s', (operation) => {
    const base = detail();
    const draft = createDraftFromDetail(base);
    if (operation === 'rename') draft.repos[0]!.repo_key = 'Primary';
    if (operation === 'add') draft.repos.push({ ...draft.repos[0]!, repo_key: 'new-repo' });
    if (operation === 'duplicate') draft.repos[1]!.repo_key = draft.repos[0]!.repo_key;
    if (operation === 'missing') draft.repos.pop();
    if (operation === 'baseline') draft.repos[0]!.baseline = null;
    expect(() => buildUpdateProjectPayload(draft, base)).toThrow(/仓库/);
  });

  it('销毁草稿时一并清除 CA 输入和双令牌', () => {
    const draft = createDraftFromDetail(detail());
    draft.ca_bundle_pem = PEM;
    draft.repos[0]!.delivery_token = 'synthetic';
    draft.repos[0]!.observer_token = 'synthetic';
    const cleared = wipeDraftTokens(draft);
    expect(cleared.ca_bundle_pem).toBe('');
    expect(cleared.repos[0]).toMatchObject({ delivery_token: '', observer_token: '' });
  });
});

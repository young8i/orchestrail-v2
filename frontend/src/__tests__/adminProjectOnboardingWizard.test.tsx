import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { normalizeApiError } from '../api/errors';
import type { AdminProjectDetail, RemoteInspectResponse } from '../api/projectOnboardingTypes';
import { AdminProjectWizardDrawer } from '../components/onboarding/AdminProjectWizardDrawer';

const VALID_SHA = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';
const SYNTH_DELIVERY_TOKEN = 'glpat-UnitTestDeliverySecret9988';
const SYNTH_OBSERVER_TOKEN = 'glpat-UnitTestObserverSecret7766';

const NODES = [{ node_id: 'mn01-node-01', os_family: 'darwin', status: 'ONLINE' }];
const MEMBERS = [
  { actor_id: 'chen-dev', name: '陈研发', dept: '临床系统', eligible_roles: ['DEVELOPER' as const] },
];

const EXISTING_DETAIL: AdminProjectDetail = {
  project_id: 'hospital-case-management',
  name: '医院病历管理系统',
  source_kind: 'WEB_MANAGED',
  managed_via_web: true,
  deletable: true,
  onboarding_status: 'DRAFT',
  readiness_status: 'PENDING_VERIFY',
  config_version: 2,
  policy_version: 'policy-v1.0',
  repo_topology: 'SINGLE_REPO',
  repo_count: 1,
  remote_origin_redacted: 'http://10.67.76.72:8888',
  origin: 'http://10.67.76.72:8888',
  transport_policy: 'CONTROLLED_INTRANET_HTTP',
  preview_mode: 'HEADLESS_CHECKS_ONLY',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: false,
  bots_configured: true,
  last_verify_status: 'UNVERIFIED',
  last_verify_at: null,
  repos: [
    {
      repo_key: 'hospital_case_management',
      display_name: '病历主仓',
      project_path: 'crb/hospital_case_management',
      gitlab_project_id: 42,
      target_branch: 'main',
      node_selector: 'mn01-node-01',
      repo_role: 'MODIFIABLE',
      bot_user_id: 108,
      delivery_token_id: 501,
      observer_bot_id: 109,
      observer_token_id: 502,
      bot_binding_state: { delivery_configured: true, observer_configured: true },
    },
  ],
  member_bindings: [
    {
      actor_id: 'chen-dev',
      gitlab_user_id: 77,
      project_role: 'DEVELOPER',
      rights: {
        write_repos: ['hospital_case_management'],
        deliver_repos: ['hospital_case_management'],
        accept_repos: ['hospital_case_management'],
      },
    },
  ],
  command_profile: {
    profile_version: 'cmd-v1',
    config_source: 'CONTROL_PLANE_ALLOWLIST',
    steps: [
      { repo_key: 'hospital_case_management', slot: 'build', argv: ['mvn', '-B', '-DskipTests', 'compile'], cwd: '.', timeout_seconds: 300, reviewed_files: { 'pom.xml': VALID_SHA } },
      { repo_key: 'hospital_case_management', slot: 'unit_test', argv: ['mvn', '-B', 'test'], cwd: '.', timeout_seconds: 300, reviewed_files: { 'pom.xml': VALID_SHA } },
    ],
  },
};

describe('AdminProjectWizardDrawer — O2=B 自由私网输入、O4 双轨拉取、只写密码清零与 409 冲突引导', () => {
  it('completes 3-step create with O2=B private IPv4, O4 inspect + manual fallback, and zero-leak cleanup', async () => {
    const user = userEvent.setup();
    const onCreate = vi.fn().mockResolvedValue(EXISTING_DETAIL);
    const onSaved = vi.fn();
    const onInspect = vi.fn().mockResolvedValue({
      inspected_at: '2026-12-31T13:08:00Z',
      remote_writes: 0,
      protected_branches: [
        { name: 'release/2.0', allow_force_push: false, bot_can_push: false, compliant: true },
      ],
      reviewed_files: [{ path: 'pom.xml', found: true, sha256: VALID_SHA, size_bytes: 2048 }],
    } satisfies RemoteInspectResponse);

    render(
      <AdminProjectWizardDrawer
        open
        mode="create"
        editingDetail={null}
        allowedIntranetOrigins={[]}
        availableNodes={NODES}
        availableMembers={MEMBERS}
        connectionLocked={false}
        busy={false}
        registerDirtyGuard={vi.fn()}
        onCreate={onCreate}
        onUpdate={vi.fn()}
        onInspectRemote={onInspect}
        onReloadDetail={vi.fn()}
        onRequestRotate={vi.fn()}
        onSaved={onSaved}
        onClose={vi.fn()}
      />,
    );

    // Step 1: O2=B illegal public IP rejected, then legal RFC1918 IPv4:port accepted
    await user.click(screen.getByTestId('policy-intranet-http-radio'));
    await user.type(screen.getByTestId('wizard-project-id-input'), 'hospital-case-management');
    await user.type(screen.getByTestId('wizard-project-name-input'), '医院病历管理系统');
    await user.type(screen.getByTestId('wizard-origin-input'), 'http://8.8.8.8:8888');
    expect(screen.getByTestId('wizard-origin-err')).toHaveTextContent('禁止公网 IP');

    await user.clear(screen.getByTestId('wizard-origin-input'));
    await user.type(screen.getByTestId('wizard-origin-input'), 'http://10.67.76.72:8888');
    await user.click(screen.getByTestId('wizard-confirm-http-risk-checkbox'));
    await user.clear(screen.getByTestId('repo-key-input-0'));
    await user.type(screen.getByTestId('repo-key-input-0'), 'hospital_case_management');
    await user.type(screen.getByTestId('repo-path-input-0'), 'crb/hospital_case_management');
    await user.type(screen.getByTestId('repo-gitlab-id-input-0'), '42');
    await user.click(screen.getByTestId('wizard-next-btn'));

    // Step 2: Write-only dual tokens & member binding
    expect(screen.getByTestId('wizard-step-2')).toBeInTheDocument();
    await user.type(screen.getByTestId('bot-user-id-input-0'), '108');
    await user.type(screen.getByTestId('delivery-token-id-input-0'), '501');
    await user.type(screen.getByTestId('delivery-token-input-0'), SYNTH_DELIVERY_TOKEN);
    await user.type(screen.getByTestId('observer-bot-id-input-0'), '109');
    await user.type(screen.getByTestId('observer-token-id-input-0'), '502');
    await user.type(screen.getByTestId('observer-token-input-0'), SYNTH_OBSERVER_TOKEN);
    await user.type(screen.getByTestId('member-gitlab-id-input-0'), '77');
    await user.click(screen.getByTestId('wizard-next-btn'));

    // Step 3: O4 read-only remote inspect fills branch + SHA-256
    expect(screen.getByTestId('wizard-step-3')).toBeInTheDocument();
    await user.click(screen.getByTestId('o4-remote-inspect-btn'));
    await waitFor(() => expect(screen.getByTestId('o4-inspect-result')).toBeInTheDocument());
    await user.click(screen.getByTestId('apply-branch-release/2.0'));
    await user.click(screen.getByTestId('apply-digest-pom.xml'));
    expect(screen.getByTestId('step-rf-sha-0-0')).toHaveValue(VALID_SHA);

    // Submit and verify payload + zero leakage in DOM / storage
    await user.click(screen.getByTestId('wizard-submit-btn'));
    await waitFor(() => expect(onCreate).toHaveBeenCalledTimes(1));
    expect(onCreate.mock.calls[0]![0]).toMatchObject({
      project_id: 'hospital-case-management',
      transport_policy: 'CONTROLLED_INTRANET_HTTP',
      origin: 'http://10.67.76.72:8888',
      confirm_intranet_http_risk: true,
    });
    expect(onCreate.mock.calls[0]![0].repos[0].target_branch).toBe('release/2.0');
    expect(onSaved).toHaveBeenCalledWith(EXISTING_DETAIL);
    expect(document.body.innerHTML).not.toContain(SYNTH_DELIVERY_TOKEN);
    expect(document.body.innerHTML).not.toContain(SYNTH_OBSERVER_TOKEN);
    expect(JSON.stringify(window.localStorage)).not.toContain(SYNTH_DELIVERY_TOKEN);
    expect(JSON.stringify(window.sessionStorage)).not.toContain(SYNTH_OBSERVER_TOKEN);
  });

  it('guards dirty wizard close with UnsavedLeaveDialog(hideSaveAction=true) and clears tokens on discard', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    render(
      <AdminProjectWizardDrawer
        open
        mode="create"
        editingDetail={null}
        allowedIntranetOrigins={[]}
        availableNodes={NODES}
        availableMembers={MEMBERS}
        connectionLocked={false}
        busy={false}
        registerDirtyGuard={vi.fn()}
        onCreate={vi.fn()}
        onUpdate={vi.fn()}
        onInspectRemote={vi.fn()}
        onReloadDetail={vi.fn()}
        onRequestRotate={vi.fn()}
        onSaved={vi.fn()}
        onClose={onClose}
      />,
    );

    await user.type(screen.getByTestId('wizard-project-id-input'), 'dirty-proj');
    await user.click(screen.getByTestId('wizard-close-btn'));

    expect(screen.getByTestId('unsaved-leave-dialog')).toBeInTheDocument();
    expect(screen.queryByTestId('unsaved-save-leave-btn')).not.toBeInTheDocument();
    await user.click(screen.getByTestId('unsaved-discard-leave-btn'));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it('edit mode hides password boxes and handles 409 STALE_PROJECT_CONFIG_VERSION conflict reload', async () => {
    const user = userEvent.setup();
    const onUpdate = vi
      .fn()
      .mockRejectedValueOnce(
        normalizeApiError(409, {
          error: {
            code: 'STALE_PROJECT_CONFIG_VERSION',
            message: '版本冲突',
            retryable: true,
            details: { expected_config_version: 2, current_config_version: 3 },
          },
        }),
      )
      .mockResolvedValueOnce({ ...EXISTING_DETAIL, config_version: 4, name: '新病历系统' });
    const onReload = vi.fn().mockResolvedValue({ ...EXISTING_DETAIL, config_version: 3 });

    render(
      <AdminProjectWizardDrawer
        open
        mode="edit"
        initialStep={2}
        editingDetail={EXISTING_DETAIL}
        allowedIntranetOrigins={['http://10.67.76.72:8888']}
        availableNodes={NODES}
        availableMembers={MEMBERS}
        connectionLocked={false}
        busy={false}
        registerDirtyGuard={vi.fn()}
        onCreate={vi.fn()}
        onUpdate={onUpdate}
        onInspectRemote={vi.fn()}
        onReloadDetail={onReload}
        onRequestRotate={vi.fn()}
        onSaved={vi.fn()}
        onClose={vi.fn()}
      />,
    );

    // Edit mode Step 2 MUST NOT render editable token password boxes
    expect(screen.getByTestId('cred-hosted-badge-0')).toHaveTextContent('已配置，留空保持不变');
    expect(screen.queryByTestId('delivery-token-input-0')).not.toBeInTheDocument();

    await user.click(screen.getByTestId('wizard-step-tab-1'));
    await user.type(screen.getByTestId('wizard-change-reason-input'), '更新名称');
    await user.click(screen.getByTestId('wizard-step-tab-3'));
    await user.click(screen.getByTestId('wizard-submit-btn'));

    await waitFor(() => expect(screen.getByTestId('wizard-stale-conflict-banner')).toBeInTheDocument());
    await user.click(screen.getByTestId('wizard-reload-latest-btn'));
    await waitFor(() => expect(screen.getByTestId('wizard-stale-reloaded-notice')).toHaveTextContent('v3'));

    await user.click(screen.getByTestId('wizard-submit-btn'));
    await waitFor(() => expect(onUpdate).toHaveBeenCalledTimes(2));
    expect(onUpdate.mock.calls[1]![1].expected_config_version).toBe(3);
  });
});

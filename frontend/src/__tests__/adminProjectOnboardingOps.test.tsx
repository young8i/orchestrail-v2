import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { ReadOnlyApiClient } from '../api/client';
import { normalizeApiError } from '../api/errors';
import type {
  AdminProjectDetail,
  AdminProjectListResponse,
  Step1VerifyReport,
} from '../api/projectOnboardingTypes';
import { AdminProjectOnboardingPanel } from '../components/onboarding/AdminProjectOnboardingPanel';
import type { WorkspaceWriteActions } from '../state/workspaceTypes';

const VALID_SHA = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';
const ROTATE_DEL_TOKEN = 'glpat-RotateDeliverySecret123456';
const ROTATE_OBS_TOKEN = 'glpat-RotateObserverSecret654321';

function buildReport(overall: 'PASS' | 'FAIL', configVersion = 2): Step1VerifyReport {
  return {
    verify_id: 'vrf-001',
    project_id: 'hospital-case-management',
    config_version: configVersion,
    overall_status: overall,
    onboarding_status: overall === 'PASS' ? 'VERIFIED' : 'DRAFT',
    verified_at: new Date().toISOString(),
    duration_ms: 820,
    remote_writes: 0,
    can_enable_simulation: overall === 'PASS',
    repositories: [
      {
        repo_key: 'hospital_case_management',
        project_path: 'crb/hospital_case_management',
        target_branch: 'main',
        status: overall,
        checks: [
          { check_code: 'TRANSPORT_SECURITY', label: '传输安全策略', status: 'PASS', reason_code: null, summary: 'RFC1918 私网校验通过', remediation: null },
          { check_code: 'OBSERVER_BOT_POLICY', label: '观察机器人权限', status: 'PASS', reason_code: null, summary: 'read_api 权限匹配', remediation: null },
          { check_code: 'DELIVERY_BOT_POLICY', label: '交付机器人权限', status: 'PASS', reason_code: null, summary: 'Developer 最小权限匹配', remediation: null },
          {
            check_code: 'TARGET_BRANCH_PROTECTION',
            label: '目标分支保护策略',
            status: overall === 'PASS' ? 'PASS' : 'FAIL',
            reason_code: overall === 'PASS' ? null : 'BOT_CAN_PUSH_TARGET',
            summary: overall === 'PASS' ? '受保护分支合规' : '交付机器人可直推 main 分支',
            remediation: overall === 'PASS' ? null : '请在 GitLab 收紧 main 分支 Allowed to push 为 Maintainers 并关闭 Allow force push',
          },
          { check_code: 'HUMAN_MEMBER_MAPPING', label: '实名开发者映射', status: 'PASS', reason_code: null, summary: '1 位开发者成员活跃', remediation: null },
          { check_code: 'R1_COMMAND_PROFILE', label: 'R1 命令白名单', status: 'PASS', reason_code: null, summary: 'build/unit_test 校验通过', remediation: null },
        ],
      },
    ],
  };
}

const MALL_CORE: AdminProjectDetail = {
  project_id: 'mall-core',
  name: '核心商城演示项目',
  source_kind: 'BUILTIN_DEMO',
  managed_via_web: false,
  deletable: false,
  onboarding_status: 'ACTIVE_SIMULATION',
  readiness_status: 'READY',
  config_version: 1,
  policy_version: 'policy-v2.4',
  repo_topology: 'MULTI_REPO',
  repo_count: 2,
  remote_origin_redacted: 'https://gitlab.demo.internal',
  transport_policy: 'HTTPS_STRICT',
  preview_mode: 'MANAGED_PREVIEW',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: false,
  bots_configured: true,
  last_verify_status: 'PASS',
  last_verify_at: '2026-12-31T10:00:00Z',
  repos: [],
  member_bindings: [],
};

const HOSP_DETAIL: AdminProjectDetail = {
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
  transport_policy: 'CONTROLLED_INTRANET_HTTP',
  preview_mode: 'HEADLESS_CHECKS_ONLY',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: false,
  bots_configured: true,
  last_verify_status: 'FAIL',
  last_verify_at: '2026-12-31T13:05:00Z',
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
      rights: { write_repos: ['hospital_case_management'], deliver_repos: ['hospital_case_management'], accept_repos: ['hospital_case_management'] },
    },
  ],
  command_profile: {
    profile_version: 'cmd-v1',
    config_source: 'CONTROL_PLANE_ALLOWLIST',
    steps: [
      { repo_key: 'hospital_case_management', slot: 'build', argv: ['mvn', '-B', 'compile'], cwd: '.', timeout_seconds: 300, reviewed_files: { 'pom.xml': VALID_SHA } },
      { repo_key: 'hospital_case_management', slot: 'unit_test', argv: ['mvn', '-B', 'test'], cwd: '.', timeout_seconds: 300, reviewed_files: { 'pom.xml': VALID_SHA } },
    ],
  },
  last_step1_report: buildReport('FAIL', 2),
};

function verifiedDetail(): AdminProjectDetail {
  const report = buildReport('PASS', 1);
  return {
    ...HOSP_DETAIL, onboarding_status: 'VERIFIED', last_verify_status: 'PASS',
    last_verify_at: report.verified_at, last_step1_report: report,
  };
}

function makeMocks(canManage = true, initial = HOSP_DETAIL, other?: AdminProjectDetail) {
  let detailState = { ...initial };
  const apiClient = {
    getAdminProjects: vi.fn().mockImplementation(async (): Promise<AdminProjectListResponse> => ({
      can_manage: canManage,
      allowed_intranet_http_origins: canManage ? [] : undefined,
      available_nodes: [{ node_id: 'mn01-node-01', os_family: 'darwin', status: 'ONLINE' }],
      available_members: canManage ? [{ actor_id: 'chen-dev', name: '陈研发', eligible_roles: ['DEVELOPER'] }] : undefined,
      items: [MALL_CORE, detailState, ...(other ? [other] : [])].map(
        ({ repos, last_step1_report, ...summary }) => summary,
      ),
    })),
    getAdminProjectDetail: vi.fn().mockImplementation(async (pid: string) =>
      pid === 'mall-core' ? MALL_CORE : other?.project_id === pid ? other : detailState,
    ),
  } as unknown as ReadOnlyApiClient;

  const writeActions = {
    writeBusy: false,
    writeError: null,
    writeNotice: null,
    clearWriteFeedback: vi.fn(),
    createAdminProject: vi.fn(),
    updateAdminProject: vi.fn(),
    verifyAdminProject: vi.fn().mockImplementation(async () => {
      const passReport = buildReport('PASS', detailState.config_version);
      detailState = {
        ...detailState, onboarding_status: 'VERIFIED', last_verify_status: 'PASS',
        last_verify_at: passReport.verified_at, last_step1_report: passReport,
      };
      return passReport;
    }),
    rotateProjectCredentials: vi.fn().mockImplementation(async (_pid, body) => {
      if (body.expected_config_version === 2) {
        detailState = { ...detailState, config_version: 3 };
        throw normalizeApiError(409, {
          error: { code: 'STALE_PROJECT_CONFIG_VERSION', retryable: true, details: { current_config_version: 3 } },
        });
      }
      detailState = { ...detailState, config_version: 4, last_verify_status: 'UNVERIFIED' };
      return detailState;
    }),
    transitionAdminProjectLifecycle: vi.fn().mockImplementation(async (_pid, body) => {
      if (body.action === 'ENABLE_SIMULATION') {
        detailState = { ...detailState, onboarding_status: 'ACTIVE_SIMULATION', readiness_status: 'READY', config_version: 3 };
        return detailState;
      }
      if (body.action === 'WITHDRAW' && body.reason === 'trigger-active-runs') {
        throw normalizeApiError(409, {
          error: { code: 'PROJECT_HAS_ACTIVE_RUNS', message: '存在活动 Run', details: { active_runs: 2 } },
        });
      }
      detailState = { ...detailState, onboarding_status: 'REVOKED', readiness_status: 'REVOKED' };
      return detailState;
    }),
    inspectAdminProjectRemote: vi.fn(),
    inspectDraftProjectRemote: vi.fn(),
  } as unknown as WorkspaceWriteActions;

  return { apiClient, writeActions };
}

describe('AdminProjectOnboardingPanel — 6 项诊断、启用 SIMULATION、轮换/撤出与非管理员只读态', () => {
  const quick = 'quick-enable-btn-hospital-case-management';
  const card = 'enable-simulation-btn';

  function showProject(detail: AdminProjectDetail, other?: AdminProjectDetail) {
    const mocks = makeMocks(true, detail, other);
    render(
      <AdminProjectOnboardingPanel
        {...mocks} canManage connectionLocked={false} registerDirtyGuard={vi.fn()} onRefreshGlobal={vi.fn()}
      />,
    );
    return mocks.writeActions;
  }

  it.each<[string, (d: AdminProjectDetail, r: Step1VerifyReport) => void]>([
    ['branch edit clears verification', (d) => {
      d.repos = [{ ...d.repos[0]!, target_branch: 'release' }];
      d.onboarding_status = 'DRAFT';
      d.last_verify_status = 'UNVERIFIED';
      d.last_verify_at = null;
      d.last_step1_report = null;
    }],
    ['server invalidated retained report', (d) => { d.last_verify_status = 'UNVERIFIED'; }],
    ['failed recheck while still VERIFIED', (d) => { d.last_verify_status = 'FAIL'; }],
    ['explicit stale verification version', (d) => { d.last_verify_config_version = 1; }],
    ['missing report', (d) => { d.last_step1_report = null; }],
    ['missing timestamp', (d) => { d.last_verify_at = null; }],
    ['expired server timestamp', (d) => { d.last_verify_at = new Date(Date.now() - 86400001).toISOString(); }],
    ['future timestamp', (d, r) => { d.last_verify_at = r.verified_at = new Date(Date.now() + 60000).toISOString(); }],
    ['future report version', (_, r) => { r.config_version = 3; }],
    ['report for another project', (_, r) => { r.project_id = 'other'; }],
    ['mismatched branch', (_, r) => { r.repositories[0]!.target_branch = 'old'; }],
    ['failed report', (_, r) => { r.overall_status = 'FAIL'; }],
    ['remote write', (_, r) => { r.remote_writes = 1; }],
    ['partial result', (_, r) => { r.can_enable_simulation = false; }],
    ['missing repository', (d) => {
      d.repo_count = 2;
      d.repos = [...d.repos, { ...d.repos[0]!, repo_key: 'another' }];
    }],
    ['failed repository', (_, r) => { r.repositories[0]!.status = 'FAIL'; }],
    ['skipped check', (_, r) => { r.repositories[0]!.checks[0]!.status = 'SKIPPED'; }],
    ['missing check', (_, r) => { r.repositories[0]!.checks.pop(); }],
    ['read-only detail', (d) => { d.read_only = true; }],
    ['already active', (d) => { d.onboarding_status = 'ACTIVE_SIMULATION'; }],
  ])('blocks both enable actions for %s', async (_, change) => {
    const detail = verifiedDetail();
    change(detail, detail.last_step1_report!);
    const actions = showProject(detail);
    await screen.findByTestId('admin-project-verify-card');
    expect(screen.queryByTestId(quick)).not.toBeInTheDocument();
    expect(screen.queryByTestId(card)).not.toBeInTheDocument();
    expect(actions.verifyAdminProject).not.toHaveBeenCalled();
    expect(actions.transitionAdminProjectLifecycle).not.toHaveBeenCalled();
  });

  it('keeps a disabled project eligible when the server confirms the current version', async () => {
    showProject({ ...verifiedDetail(), onboarding_status: 'DISABLED', last_verify_config_version: 2 });
    expect(await screen.findByTestId(card)).toBeEnabled();
    expect(screen.getByTestId(quick)).toBeEnabled();
  });

  it('checks the detail before a quick action on an unselected PASS summary', async () => {
    const user = userEvent.setup();
    const target = verifiedDetail();
    target.last_step1_report!.remote_writes = 1;
    const actions = showProject({ ...HOSP_DETAIL, project_id: 'first' }, target);
    await user.click(await screen.findByTestId(quick));
    expect(await screen.findByTestId('verify-stale-banner')).toHaveTextContent('远端写入次数异常');
    expect(screen.queryByTestId(quick)).not.toBeInTheDocument();
    expect(screen.queryByTestId(card)).not.toBeInTheDocument();
    expect(actions.verifyAdminProject).not.toHaveBeenCalled();
    expect(actions.transitionAdminProjectLifecycle).not.toHaveBeenCalled();
  });

  it('expires both actions together just after the inclusive 24-hour limit', async () => {
    vi.useFakeTimers();
    try {
      const detail = verifiedDetail();
      detail.last_verify_at = detail.last_step1_report!.verified_at = new Date(Date.now() - 86400000).toISOString();
      await act(async () => { showProject(detail); });
      expect(screen.getByTestId(quick)).toBeEnabled();
      expect(screen.getByTestId(card)).toBeEnabled();
      act(() => { vi.advanceTimersByTime(1); });
      expect(screen.queryByTestId(quick)).not.toBeInTheDocument();
      expect(screen.queryByTestId(card)).not.toBeInTheDocument();
      expect(screen.getByTestId('verify-stale-banner')).toHaveTextContent('24 小时');
    } finally {
      vi.useRealTimers();
    }
  });

  it('protects mall-core, shows 6-item FAIL remediation -> PASS -> ENABLE_SIMULATION', async () => {
    const user = userEvent.setup();
    const { apiClient, writeActions } = makeMocks(true);
    const onRefreshGlobal = vi.fn().mockResolvedValue(undefined);

    render(
      <AdminProjectOnboardingPanel
        canManage
        connectionLocked={false}
        apiClient={apiClient}
        writeActions={writeActions}
        registerDirtyGuard={vi.fn()}
        onRefreshGlobal={onRefreshGlobal}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('onboarding-row-mall-core')).toBeInTheDocument());
    // mall-core MUST NOT have edit/rotate/withdraw buttons
    expect(screen.queryByTestId('edit-project-btn-mall-core')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rotate-project-btn-mall-core')).not.toBeInTheDocument();
    expect(screen.queryByTestId('withdraw-project-btn-mall-core')).not.toBeInTheDocument();

    // FAIL diagnostic card shows remediation guidance
    expect(screen.getByTestId('verify-remediation-TARGET_BRANCH_PROTECTION')).toHaveTextContent('BOT_CAN_PUSH_TARGET');

    // Re-run Step-1 verify -> PASS -> enable SIMULATION
    await user.click(screen.getByTestId('run-step1-verify-btn'));
    await waitFor(() => expect(screen.getByTestId('verify-pass-summary')).toBeInTheDocument());
    await user.click(screen.getByTestId('enable-simulation-btn'));
    await waitFor(() => expect(onRefreshGlobal).toHaveBeenCalledTimes(1));
  });

  it('handles credential rotation 409 retry with token zeroing and withdraw active-runs guard', async () => {
    const user = userEvent.setup();
    const { apiClient, writeActions } = makeMocks(true);

    render(
      <AdminProjectOnboardingPanel
        canManage
        connectionLocked={false}
        apiClient={apiClient}
        writeActions={writeActions}
        registerDirtyGuard={vi.fn()}
        onRefreshGlobal={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('rotate-project-btn-hospital-case-management')).toBeInTheDocument());
    await user.click(screen.getByTestId('rotate-project-btn-hospital-case-management'));
    await waitFor(() => expect(screen.getByTestId('onboarding-modal-rotate')).toBeInTheDocument());

    await user.type(screen.getByTestId('rotate-del-token-hospital_case_management'), ROTATE_DEL_TOKEN);
    await user.type(screen.getByTestId('rotate-obs-token-hospital_case_management'), ROTATE_OBS_TOKEN);
    await user.type(screen.getByTestId('onb-modal-reason-input'), '季度安全轮换');
    await user.click(screen.getByTestId('onb-modal-submit-btn'));

    // 409 conflict triggers reload banner without losing inputs
    await waitFor(() => expect(screen.getByTestId('modal-stale-conflict-banner')).toBeInTheDocument());
    await user.click(screen.getByTestId('modal-reload-version-btn'));
    await waitFor(() => expect(screen.getByTestId('modal-reloaded-notice')).toHaveTextContent('v3'));
    await user.click(screen.getByTestId('onb-modal-submit-btn'));

    await waitFor(() => expect(screen.queryByTestId('onboarding-modal-rotate')).not.toBeInTheDocument());
    expect(document.body.innerHTML).not.toContain(ROTATE_DEL_TOKEN);
    expect(document.body.innerHTML).not.toContain(ROTATE_OBS_TOKEN);

    // Withdraw modal: active run 409 displayed, then succeeds with confirm_project_id
    await user.click(screen.getByTestId('withdraw-project-btn-hospital-case-management'));
    await waitFor(() => expect(screen.getByTestId('onboarding-modal-withdraw')).toBeInTheDocument());
    await user.type(screen.getByTestId('withdraw-confirm-id-input'), 'hospital-case-management');
    await user.type(screen.getByTestId('onb-modal-reason-input'), 'trigger-active-runs');
    await user.click(screen.getByTestId('onb-modal-submit-btn'));
    await waitFor(() => expect(screen.getByTestId('modal-api-error')).toHaveTextContent('活动 Run 数量：2'));

    await user.clear(screen.getByTestId('onb-modal-reason-input'));
    await user.type(screen.getByTestId('onb-modal-reason-input'), '项目正式下线撤出');
    await user.click(screen.getByTestId('onb-modal-submit-btn'));
    await waitFor(() => expect(screen.queryByTestId('onboarding-modal-withdraw')).not.toBeInTheDocument());
  });

  it('renders strict read-only view with ZERO write/rotate/enable/withdraw buttons for non-PLATFORM_ADMIN', async () => {
    const { apiClient, writeActions } = makeMocks(false, verifiedDetail());
    render(
      <AdminProjectOnboardingPanel
        canManage={false}
        connectionLocked={false}
        apiClient={apiClient}
        writeActions={writeActions}
        registerDirtyGuard={vi.fn()}
        onRefreshGlobal={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('onboarding-readonly-banner')).toBeInTheDocument());
    expect(screen.queryByTestId('open-create-project-wizard-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId('edit-project-btn-hospital-case-management')).not.toBeInTheDocument();
    expect(screen.queryByTestId('rotate-project-btn-hospital-case-management')).not.toBeInTheDocument();
    expect(screen.queryByTestId('withdraw-project-btn-hospital-case-management')).not.toBeInTheDocument();
    expect(screen.queryByTestId('run-step1-verify-btn')).not.toBeInTheDocument();
    expect(screen.queryByTestId(quick)).not.toBeInTheDocument();
    expect(screen.queryByTestId('enable-simulation-btn')).not.toBeInTheDocument();
  });
});

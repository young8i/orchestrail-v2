import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { ApiError, normalizeApiError } from '../api/errors';
import type { ProjectReadinessResponse } from '../api/types';
import { AdminEmergencyTab } from '../components/AdminEmergencyTab';
import { AppTopbar } from '../components/AppTopbar';
import { ProjectReposSummaryCard } from '../components/ProjectReposSummaryCard';
import { UnauthenticatedView } from '../components/UnauthenticatedView';

const SINGLE_REPO_READINESS: ProjectReadinessResponse = {
  project_id: 'hospital-case-management',
  name: '医院病历管理系统',
  policy_version: 'policy-v1.0',
  readiness_status: 'READY',
  repo_topology: 'SINGLE_REPO',
  preview_mode: 'HEADLESS_CHECKS_ONLY',
  transport_policy: 'CONTROLLED_INTRANET_HTTP',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: false,
  execution_nodes: [
    {
      node_id: 'mn01-node-01',
      status: 'ONLINE',
      deployment_mode: 'LOCAL_ISOLATED',
      temporal_task_queue: 'orchestrail-node-mn01-node-01',
      capabilities: ['hospital_case_management'],
      browser_runners: ['playwright_chromium'],
      max_concurrency: 2,
      active_runs: 0,
      docker_ready: true,
      last_heartbeat_at: '2026-12-30T08:00:00Z',
      os_family: 'darwin',
    },
  ],
  repositories: [
    {
      repo_key: 'hospital_case_management',
      display_name: '病历管理主仓',
      target_branch: 'release/2.0',
      node: 'mn01-node-01',
      status: 'READY',
      repo_role: 'MODIFIABLE',
      workspace_kind: 'REAL_GIT',
      remote_origin_redacted: 'http://user:secret-pass@10.67.76.72:8888/token=abc',
      project_path: 'crb/hospital_case_management',
      transport_policy: 'CONTROLLED_INTRANET_HTTP',
    },
  ],
  checks: [],
  command_profile_summary: {
    profile_version: 'cmd-v1',
    config_source: 'CONTROL_PLANE_ALLOWLIST',
    preview_mode: 'HEADLESS_CHECKS_ONLY',
    steps: [
      { repo_key: 'hospital_case_management', slot: 'install', display_command: 'mvn -B dependency:resolve', timeout_seconds: 180, required: true },
      { repo_key: 'hospital_case_management', slot: 'build', display_command: 'mvn -B -DskipTests compile', timeout_seconds: 300, required: true },
      { repo_key: 'hospital_case_management', slot: 'lint', display_command: 'mvn -B checkstyle:check', timeout_seconds: 120, required: false },
      { repo_key: 'hospital_case_management', slot: 'unit_test', display_command: 'mvn -B test', timeout_seconds: 300, required: true },
    ],
  },
};

describe('Wave R-3 — 7 个新语义错误码与 GET /v2/projects 404 回退', () => {
  it.each([
    [422, 'COMMAND_NOT_ALLOWED', false],
    [503, 'COMMAND_TIMEOUT', true],
    [503, 'ENV_COMMAND_ERROR', true],
    [422, 'COMMAND_PROFILE_MISSING', false],
    [422, 'GITLAB_HTTP_POLICY_VIOLATION', false],
    [503, 'REAL_REPO_MIRROR_UNAVAILABLE', true],
    [422, 'REPO_TARGET_BRANCH_INVALID', false],
  ])('normalizes HTTP %i %s with retryable=%s and countsAgainstFixLimit=false', (status, code, retryable) => {
    const err = normalizeApiError(status, {
      error: { code, message: `${code} glpat-leak-999`, retryable },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe(code);
    expect(err.retryable).toBe(retryable);
    expect(err.countsAgainstFixLimit).toBe(false);
    expect(err.userMessage).not.toContain('glpat-leak-999');
    expect(err.guidance).toContain('未扣除 3 轮自动修复次数');
  });

  it('returns sanitized projects from GET /v2/projects and returns null on legacy 404', async () => {
    const fetch404 = vi.fn().mockResolvedValue(new Response('Not Found', { status: 404 }));
    const client404 = new ReadOnlyApiClient({
      authClient: new DefaultAuthClient({ fetchImpl: fetch404 }),
      fetchImpl: fetch404,
    });
    expect(await client404.getProjects()).toBeNull();

    const fetchOk = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          default_project_id: 'hospital-case-management',
          items: [
            {
              project_id: 'hospital-case-management',
              name: '医院病历管理系统',
              readiness_status: 'READY',
              repo_topology: 'SINGLE_REPO',
              repo_count: 1,
            },
          ],
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const clientOk = new ReadOnlyApiClient({
      authClient: new DefaultAuthClient({ fetchImpl: fetchOk }),
      fetchImpl: fetchOk,
    });
    const res = await clientOk.getProjects();
    expect(res?.default_project_id).toBe('hospital-case-management');
    expect(res?.items[0]?.repo_topology).toBe('SINGLE_REPO');
  });
});

describe('Wave R-3 — ProjectReposSummaryCard 与动态项目壳层', () => {
  it('renders single-repo focused card with redacted intranet HTTP chip, OS chip and collapsible whitelist steps', async () => {
    const user = userEvent.setup();
    render(<ProjectReposSummaryCard readiness={SINGLE_REPO_READINESS} />);
    expect(screen.getByTestId('repo-topology-badge')).toHaveTextContent('单仓项目 · 1 个仓库');
    expect(screen.getByTestId('single-repo-focus-card')).toBeInTheDocument();
    expect(screen.getByTestId('single-repo-branch')).toHaveTextContent('release/2.0');
    expect(screen.getByTestId('single-repo-node')).toHaveTextContent('mn01-node-01 · macOS');
    expect(screen.getByTestId('repo-transport-chip')).toHaveTextContent('10.67.76.72:8888');
    expect(document.body.textContent).not.toContain('secret-pass');
    expect(screen.queryByTestId('cmd-profile-step-unit_test')).toBeNull();
    await user.click(screen.getByTestId('toggle-cmd-profile-steps-btn'));
    expect(screen.getByTestId('cmd-profile-step-unit_test')).toHaveTextContent('mvn -B test');
  });

  it('switches between 2..4 repo grid and >4 compact table', () => {
    const mkRepo = (i: number) => ({
      repo_key: `svc-${i}`,
      target_branch: 'main',
      node: 'linux-node-01',
      status: 'READY',
    });
    const { rerender } = render(
      <ProjectReposSummaryCard
        readiness={{ ...SINGLE_REPO_READINESS, repo_topology: 'MULTI_REPO', repositories: [mkRepo(1), mkRepo(2)] }}
      />,
    );
    expect(screen.getByTestId('multi-repo-grid')).toBeInTheDocument();
    expect(screen.getByTestId('repo-topology-badge')).toHaveTextContent('多仓项目 · 2 个仓库');

    rerender(
      <ProjectReposSummaryCard
        readiness={{
          ...SINGLE_REPO_READINESS,
          repo_topology: 'MULTI_REPO',
          repositories: [mkRepo(1), mkRepo(2), mkRepo(3), mkRepo(4), mkRepo(5)],
        }}
      />,
    );
    expect(screen.getByTestId('project-repos-compact-table')).toBeInTheDocument();
  });

  it('renders dynamic AppTopbar project name, AdminEmergencyTab default project and UnauthenticatedView workspace_scope_summary', async () => {
    const user = userEvent.setup();
    render(
      <AppTopbar
        activeView="project"
        activeTaskId={null}
        activeProjectName="医院病历管理系统"
        authSession={{
          mode: 'cookie_session',
          actor: { id: 'wang', name: '王工', dept: '医疗研发' },
          roles: ['DEVELOPER'],
          capabilities: {
            can_create_task: true,
            can_manage_project_policy: false,
            can_trigger_emergency_halt: false,
            can_verify_ops_safe_stop: false,
            can_review_quarantine: false,
            can_view_audit_logs: false,
          },
          milestone: 'v2-3',
          authenticated: true,
          loginUrl: null,
        }}
        authBusy={false}
        knownSandboxActors={[]}
        inboxCount={0}
        isConnectionLocked={false}
        drawerOpen={false}
        onToggleDrawer={vi.fn()}
        onNavigateWorkbench={vi.fn()}
        onSwitchSandboxActor={vi.fn()}
        onLogout={vi.fn()}
      />,
    );
    expect(screen.getByTestId('topbar-project-breadcrumb')).toHaveTextContent('医院病历管理系统');

    render(
      <AdminEmergencyTab
        canTriggerHalt
        connectionLocked={false}
        writeBusy={false}
        writeError={null}
        halts={[]}
        projects={[
          { project_id: 'hospital-case-management', name: '医院病历管理系统', readiness_status: 'READY' },
        ]}
        defaultProjectId="hospital-case-management"
        onSubmitHalt={vi.fn()}
      />,
    );
    await user.click(screen.getByTestId('open-emergency-halt-modal-btn'));
    expect(screen.getByTestId('halt-scope-id')).toHaveValue('hospital-case-management');

    render(
      <UnauthenticatedView
        authSession={{
          mode: 'cookie_session',
          actor: null,
          roles: [],
          capabilities: {
            can_create_task: false,
            can_manage_project_policy: false,
            can_trigger_emergency_halt: false,
            can_verify_ops_safe_stop: false,
            can_review_quarantine: false,
            can_view_audit_logs: false,
          },
          milestone: 'v2-3',
          authenticated: false,
          loginUrl: '/v2/auth/oidc/start?device=mn01',
          sandboxAuthAllowed: false,
        }}
        health={{
          status: 'ok',
          milestone: 'v2-3',
          mode: 'pilot',
          git_delivery_integration: 'builtin',
          external_mcp_required: false,
          workspace_scope_summary: '通用受控业务项目空间：支持单仓 hospital_case_management 与多仓项目（默认模拟交付）。',
        }}
        authBusy={false}
        authError={null}
        onLoginWithCookie={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );
    expect(screen.getByTestId('health-workspace-scope-summary')).toHaveTextContent(
      '通用受控业务项目空间：支持单仓 hospital_case_management 与多仓项目（默认模拟交付）。',
    );
  });
});

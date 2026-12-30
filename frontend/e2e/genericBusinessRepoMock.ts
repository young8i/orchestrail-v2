import type { Page } from '@playwright/test';

export interface GenericRepoMockState {
  legacyProjects404: boolean;
  egoNonRetryable: boolean;
  projectsCalls: number;
  grantedRepos: string[];
  operationsSubmitted: Array<{ action: string; reason?: string }>;
}

const HOSPITAL_READINESS = {
  project_id: 'hospital-case-management',
  name: '医院病历管理系统',
  policy_version: 'policy-v1.0',
  readiness_status: 'READY',
  repo_topology: 'SINGLE_REPO',
  preview_mode: 'HEADLESS_CHECKS_ONLY',
  transport_policy: 'CONTROLLED_INTRANET_HTTP',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: true,
  default_browser_runner: 'playwright_chromium',
  allowed_browser_runners: ['playwright_chromium', 'ego_lite'],
  execution_nodes: [
    {
      node_id: 'mn01-node-01', status: 'ONLINE', deployment_mode: 'LOCAL_ISOLATED',
      temporal_task_queue: 'orchestrail-node-mn01-node-01', capabilities: ['hospital_case_management'],
      browser_runners: ['playwright_chromium', 'ego_lite'], max_concurrency: 2, active_runs: 1,
      docker_ready: true, last_heartbeat_at: '2026-12-30T08:00:00Z', os_family: 'darwin',
      supported_projects: ['hospital-case-management'],
    },
  ],
  repositories: [
    {
      repo_key: 'hospital_case_management', display_name: '病历管理主仓', target_branch: 'release/2.0',
      node: 'mn01-node-01', status: 'READY', baseline: '9c2e41b', repo_role: 'MODIFIABLE',
      workspace_kind: 'REAL_GIT', remote_origin_redacted: 'http://10.67.76.72:8888',
      project_path: 'crb/hospital_case_management', transport_policy: 'CONTROLLED_INTRANET_HTTP',
    },
  ],
  checks: [
    { key: 'auto_test', name: '自动化构建与单测', kind: 'MANDATORY', enabled: true },
    { key: 'independent_review', name: '独立只读审查', kind: 'MANDATORY', enabled: true },
  ],
  command_profile_summary: {
    profile_version: 'cmd-v1', config_source: 'CONTROL_PLANE_ALLOWLIST', preview_mode: 'HEADLESS_CHECKS_ONLY',
    steps: [
      { repo_key: 'hospital_case_management', slot: 'build', display_command: 'mvn -B -DskipTests compile', timeout_seconds: 300, required: true },
      { repo_key: 'hospital_case_management', slot: 'unit_test', display_command: 'mvn -B test', timeout_seconds: 300, required: true },
    ],
  },
};

const MALL_READINESS = {
  project_id: 'mall-core', name: '核心商城项目', policy_version: 'policy-v2.4', readiness_status: 'READY',
  repo_topology: 'MULTI_REPO', preview_mode: 'MANAGED_PREVIEW', transport_policy: 'HTTPS_STRICT',
  default_delivery_mode: 'SIMULATION', real_delivery_allowed: false,
  repositories: [
    { repo_key: 'order-api', target_branch: 'main', node: 'mn01-node-01', status: 'READY', repo_role: 'MODIFIABLE' },
    { repo_key: 'shop-web', target_branch: 'main', node: 'mn01-node-01', status: 'READY', repo_role: 'MODIFIABLE' },
  ],
  checks: [{ key: 'auto_test', name: '自动化测试', kind: 'MANDATORY', enabled: true }],
};

export async function installGenericBusinessRepoMock(
  page: Page,
  initial: Partial<GenericRepoMockState> = {},
): Promise<GenericRepoMockState> {
  const state: GenericRepoMockState = {
    legacyProjects404: false, egoNonRetryable: true, projectsCalls: 0,
    grantedRepos: [], operationsSubmitted: [], ...initial,
  };
  const actor = { id: 'wang', name: '王工', dept: '医疗研发部', roles: ['DEVELOPER', 'PROJECT_MANAGER'] };
  const json = (data: unknown, status = 200) => ({
    status, headers: { 'content-type': 'application/json', 'cache-control': 'no-store' }, body: JSON.stringify(data),
  });

  await page.route('**/v2/**', async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;

    if (path.endsWith('/events')) {
      // 保持 SSE 长连接挂起，避免 route.fulfill EOF 触发断线写锁
      await new Promise<void>(() => undefined);
      return;
    }

    if (path === '/v2/health') {
      return route.fulfill(json({
        status: 'ok', milestone: 'v2-3', mode: 'pilot', git_delivery_integration: 'builtin',
        external_mcp_required: false, real_delivery_enabled: true, allow_sandbox_auth: true,
        default_project_id: state.legacyProjects404 ? null : 'hospital-case-management',
        workspace_scope_summary: '通用 1..N 真实业务项目工作区（默认 SIMULATION 零远端写入）',
      }));
    }

    if (path === '/v2/me') {
      return route.fulfill(json({
        actor, roles: actor.roles, milestone: 'v2-3', auth_mode: 'sandbox', allow_sandbox_auth: true,
        capabilities: {
          can_create_task: true, can_manage_project_policy: true, can_trigger_emergency_halt: true,
          can_verify_ops_safe_stop: false, can_review_quarantine: false, can_view_audit_logs: false,
          real_delivery_pilot_projects: ['hospital-case-management'],
        },
      }));
    }

    if (path === '/v2/projects') {
      state.projectsCalls += 1;
      if (state.legacyProjects404) {
        return route.fulfill(json({ error: { code: 'RESOURCE_NOT_FOUND', message: 'not found' } }, 404));
      }
      return route.fulfill(json({
        actor, default_project_id: 'hospital-case-management',
        items: [
          {
            project_id: 'hospital-case-management', name: '医院病历管理系统', readiness_status: 'READY',
            repo_topology: 'SINGLE_REPO', repo_count: 1, default_delivery_mode: 'SIMULATION',
            real_delivery_allowed: true, preview_mode: 'HEADLESS_CHECKS_ONLY', transport_policy: 'CONTROLLED_INTRANET_HTTP',
          },
          {
            project_id: 'mall-core', name: '核心商城项目', readiness_status: 'READY',
            repo_topology: 'MULTI_REPO', repo_count: 2, default_delivery_mode: 'SIMULATION',
            real_delivery_allowed: false, preview_mode: 'MANAGED_PREVIEW', transport_policy: 'HTTPS_STRICT',
          },
        ],
      }));
    }

    if (path === '/v2/projects/hospital-case-management/readiness') return route.fulfill(json(HOSPITAL_READINESS));
    if (path === '/v2/projects/mall-core/readiness') return route.fulfill(json(MALL_READINESS));
    if (path === '/v2/inbox') return route.fulfill(json({ actor, items: [] }));
    if (path === '/v2/deliveries') return route.fulfill(json({ actor, repositories: [] }));

    if (path === '/v2/tasks' && req.method() === 'GET') {
      return route.fulfill(json({
        actor,
        tasks: [{
          id: 'TASK-HOSP-1', project_id: 'hospital-case-management', owner_user_id: 'wang', owner_name: '王工',
          title: '病历检索单仓构建与无预览验收', external_source: 'REQ-801', current_revision_id: 'REV-1',
          revision_no: 1, active_run_id: 'RUN-H1', stage_label: '待用户验收', state_version: 7,
          runs_count: 1, fix_rounds_used: 1, fix_rounds_limit: 3, access_revoked: false,
        }],
      }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1') {
      return route.fulfill(json({
        task: {
          id: 'TASK-HOSP-1', project_id: 'hospital-case-management', owner_user_id: 'wang', owner_name: '王工',
          title: '病历检索单仓构建与无预览验收', external_source: 'REQ-801', stage_label: '待用户验收',
          state_version: 7, can_decide: true, readonly_workspace_only: false, active_run_id: 'RUN-H1',
          delivery_status: 'ALL_VERIFIED',
        },
        revision: {
          id: 'REV-1', revision_no: 1, goal: '单仓增加病历编号精确筛选与单测覆盖',
          pinned_policy_release_id: 'policy-v1.0', delivery_mode: 'REAL', fix_rounds_used: 1, fix_rounds_limit: 3,
          browser_runner: 'ego_lite', browser_profile_policy: 'ISOLATED_EPHEMERAL',
          acceptance_criteria: [{ id: 'A1', title: '构建与单测通过', status: 'PASS' }],
        },
        runs: [{ id: 'RUN-H1', run_no: 1, node_id: 'mn01-node-01', status: 'RUNNING', attempt_fence_token: 2, summary: '单仓构建与自测完成' }],
        open_decisions: [], artifacts: [],
        delivery_repositories: [{
          task_id: 'TASK-HOSP-1', delivery_id: 'DEL-H1', repo_key: 'hospital_case_management', mode: 'REAL',
          action_kind: 'CREATE_MR', tested_commit: '9c2e41b', target_branch: 'release/2.0', mr_ref: '!12',
          mr_url: 'http://10.67.76.72:8888/crb/hospital_case_management/-/merge_requests/12',
          repo_status: 'MR_VERIFIED', merge_state: 'OPENED', summary: '已核实与受测提交一致（绝不自动合并）',
        }],
        available_actions: ['TEST_REPORTS', 'REVIEWS', 'GRANT_WRITE', 'RETRY', 'CANCEL', 'ACCEPTANCE_WORKSPACE'],
        plan_versions: [{
          plan_version_id: 'PLAN-1', plan_no: 1, run_id: 'RUN-H1', plan: '仅修改 hospital_case_management 检索服务',
          testcases: [], testcase_digest: 'sha256:p1', confirmed_repos: ['hospital_case_management'],
          repo_baselines: { hospital_case_management: '9c2e41b' }, changed_ids: [], reason: null, status: 'APPROVED',
        }],
      }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1/timeline') return route.fulfill(json({ task_id: 'TASK-HOSP-1', events: [] }));
    if (path === '/v2/tasks/TASK-HOSP-1/reviews') return route.fulfill(json([]));

    if (path === '/v2/tasks/TASK-HOSP-1/execution') {
      return route.fulfill(json({
        run_id: 'RUN-H1', stage: 'VERIFY', state_version: 7, available_actions: ['RETRY', 'CANCEL'],
        confirmed_repos: ['hospital_case_management'], writable_repos: state.grantedRepos,
        node_id: 'mn01-node-01', node_status: 'ONLINE', browser_runner_mode: 'ego_lite',
        browser_profile_policy: 'ISOLATED_EPHEMERAL',
        last_browser_error: {
          code: 'EGO_LITE_USER_TAKEOVER', message: '隔离测试空间句柄已失联，请保留现场并联系维护者',
          runner_mode: 'ego_lite', retryable: !state.egoNonRetryable, auto_retry_suppressed: true,
          counts_against_fix_limit: false, interrupted_ac_id: 'A1', task_space_name: 'task-hosp-01',
          profile_policy: 'ISOLATED_EPHEMERAL',
        },
      }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1/test-reports') {
      return route.fulfill(json({
        fix_rounds_used: 1, fix_rounds_limit: 3,
        rounds: [{
          round_no: 1, run_id: 'RUN-H1', tested_commits_map: { hospital_case_management: '9c2e41b' },
          outcome_category: 'PASS', env_retry_count: 1, counts_against_fix_limit: false,
          preview_mode: 'HEADLESS_CHECKS_ONLY',
          command_steps: [
            {
              step_id: 'step-build', repo_key: 'hospital_case_management', slot: 'build', status: 'COMMAND_TIMEOUT',
              exit_code: 124, duration_ms: 300000, failure_category: 'ENV_INTERRUPTED', counts_against_fix_limit: false,
              sanitization_status: 'CLEAN', log_artifact_id: 'log-build-01', truncated: true, summary: 'Maven 构建超时',
            },
            {
              step_id: 'step-unit', repo_key: 'hospital_case_management', slot: 'unit_test', status: 'PASS',
              exit_code: 0, duration_ms: 14230, counts_against_fix_limit: false,
              sanitization_status: 'CLEAN', log_artifact_id: 'log-unit-01',
            },
            {
              step_id: 'step-lint', repo_key: 'hospital_case_management', slot: 'lint', status: 'QUARANTINED',
              exit_code: 0, duration_ms: 1800, counts_against_fix_limit: false,
              sanitization_status: 'QUARANTINED', log_artifact_id: null,
            },
          ],
          ac_results: [{ ac_id: 'A1', status: 'PASS', expected: '单测通过', actual: 'PASS' }],
        }],
      }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1/command-logs/log-build-01') {
      return route.fulfill(json({
        artifact_id: 'log-build-01', task_id: 'TASK-HOSP-1', run_id: 'RUN-H1', round_no: 1,
        repo_key: 'hospital_case_management', slot: 'build', tested_commits_hash: 'sha256:9c2e41b8a0f3',
        exit_code: 124, duration_ms: 300000, sanitization_status: 'CLEAN', truncated: true,
        content: '[INFO] Building hospital_case_management\n[ERROR] Command timed out after 300s (glpat-e2e-never-leak)',
      }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1/acceptance-workspace') {
      return route.fulfill(json({
        task_id: 'TASK-HOSP-1', revision_id: 'REV-1', run_id: 'RUN-H1', delivery_id: 'DEL-H1', state_version: 7,
        acceptance_decision_id: 'DEC-ACC-1', acceptance_todo_version: 1, can_submit_acceptance: true,
        preview_mode: 'HEADLESS_CHECKS_ONLY',
        access_checks: { preview_service_accessible: false, test_report_accessible: true, all_required_mrs_accessible: true, missing_access_items: [] },
        preview_service: {
          lease_id: 'lease-na', status: 'NOT_APPLICABLE', preview_path: null, tested_commits_hash: '9c2e41b',
          snapshot_manifest_ref: 'snap-na', ready_at: null, expires_at: null, remaining_seconds: 0,
          can_restart: false, restore_unavailable_reason: null,
        },
        test_report_summary: { latest_round_no: 1, fix_rounds_used: 1, fix_rounds_limit: 3, outcome_category: 'PASS', ac_total: 1, ac_passed: 1, sanitized_all_clean: true },
        repositories: [{
          repo_key: 'hospital_case_management', action_kind: 'CREATE_MR', tested_commit: '9c2e41b',
          target_branch: 'release/2.0', mr_ref: '!12',
          mr_url: 'http://10.67.76.72:8888/crb/hospital_case_management/-/merge_requests/12',
          merge_state: 'OPENED', observed_at: '2026-12-30T08:10:00Z', owner_can_access_mr: true,
        }],
        overdue_status: { waiting_since: null, days_elapsed: 0, reminder_stage: 'NONE', is_overdue: false },
        next_revision_draft: { exists: false, updated_at: null },
      }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1/repo-write-grants' && req.method() === 'POST') {
      const body = req.postDataJSON() as { repo_keys?: string[] };
      state.grantedRepos = body.repo_keys ?? [];
      return route.fulfill(json({ operation_id: 'op-grant-1', stage: 'VERIFY', state_version: 8 }));
    }

    if (path === '/v2/tasks/TASK-HOSP-1/operations' && req.method() === 'POST') {
      const body = req.postDataJSON() as { action: string; reason?: string };
      state.operationsSubmitted.push(body);
      return route.fulfill(json({ operation_id: 'op-1', action: body.action, status: 'SUCCEEDED', state_version: 8 }));
    }

    return route.fulfill(json({}));
  });

  return state;
}

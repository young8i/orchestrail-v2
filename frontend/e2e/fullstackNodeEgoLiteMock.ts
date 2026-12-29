import type { Page, Route } from '@playwright/test';

const ONE_PIXEL_PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64',
);

async function json(route: Route, body: unknown, status = 200) {
  await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
}

export interface FullstackE2EMockState {
  role: 'dev' | 'ops';
  legacySixProbes: boolean;
  nodeStatus: 'ONLINE' | 'DRAINING' | 'OFFLINE';
  dispatchMode: 'TEMPORAL' | 'LOCAL_TICK';
  outboxStatus: 'ACKED' | 'FAILED';
  browserRunnerMode: 'playwright_chromium' | 'ego_lite' | 'deterministic_stub';
  browserError: Record<string, unknown> | null;
  nodeError: Record<string, unknown> | null;
  deliveryMode: 'SIMULATION' | 'REAL';
  realDeliveryNotEnabled: boolean;
  ssePushNodeAndRevoke: boolean;
  drainCalls: Array<{ nodeId: string; action: string; reason: string }>;
  operationsSubmitted: Array<{ action: string; reason?: string }>;
  evidenceFetches: string[];
}

export async function installFullstackNodeEgoLiteMock(
  page: Page,
  overrides: Partial<FullstackE2EMockState> = {},
): Promise<FullstackE2EMockState> {
  const state: FullstackE2EMockState = {
    role: 'dev',
    legacySixProbes: false,
    nodeStatus: 'ONLINE',
    dispatchMode: 'TEMPORAL',
    outboxStatus: 'ACKED',
    browserRunnerMode: 'ego_lite',
    browserError: null,
    nodeError: null,
    deliveryMode: 'SIMULATION',
    realDeliveryNotEnabled: false,
    ssePushNodeAndRevoke: false,
    drainCalls: [],
    operationsSubmitted: [],
    evidenceFetches: [],
    ...overrides,
  };

  await page.route('**/v2/**', async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    const method = route.request().method().toUpperCase();

    if (pathname === '/v2/health') {
      return json(route, {
        status: 'ok',
        milestone: 'V2-3',
        mode: 'PILOT_PRODUCTION',
        git_delivery_integration: 'builtin-git-cli+internal-gitlab-rest',
        external_mcp_required: false,
        real_delivery_enabled: !state.realDeliveryNotEnabled,
        allow_sandbox_auth: true,
        auth_mode: 'sandbox',
        infra_readiness_enabled: true,
        dispatch_mode: state.dispatchMode,
        default_browser_runner: 'playwright_chromium',
        available_browser_runners: ['playwright_chromium', 'ego_lite'],
        default_delivery_mode: 'SIMULATION',
      });
    }

    if (pathname === '/v2/me') {
      const isOps = state.role === 'ops';
      return json(route, {
        user: isOps
          ? { id: 'ops', name: '运维值守', dept: '平台运维组' }
          : { id: 'wang', name: '王工', dept: '订单交易组' },
        roles: isOps ? ['OPS', 'AUDITOR'] : ['DEVELOPER'],
        capabilities: {
          can_create_task: true,
          can_manage_project_policy: false,
          can_trigger_emergency_halt: isOps,
          can_verify_ops_safe_stop: isOps,
          can_review_quarantine: false,
          can_view_audit_logs: isOps,
        },
        milestone: 'V2-3',
      });
    }

    if (pathname === '/v2/admin/infra-readiness') {
      const components: Record<string, unknown> = {
        gitlab: { status: 'READY', mode: 'GITLAB_V4', checked_at: '2026-12-29T09:30:00Z', summary: 'D2 令牌与本人映射就绪', token: 'glpat-e2e-never-leak' },
        docker: { status: 'READY', mode: 'DOCKER', checked_at: '2026-12-29T09:30:00Z', summary: '非 Root 镜像摘要核验通过' },
        minio: { status: 'READY', mode: 'S3', checked_at: '2026-12-29T09:30:00Z', summary: 'RustFS 双桶 + review.sock 就绪', secret_key: 's3-e2e-never-leak' },
        temporal: { status: 'READY', mode: 'TEMPORAL', checked_at: '2026-12-29T09:30:00Z', summary: '命名空间 default 连通' },
        oidc: { status: 'READY', mode: 'OIDC', checked_at: '2026-12-29T09:30:00Z', summary: '设备确认 OIDC 就绪' },
        ai_executor: { status: 'READY', mode: 'CLI_AGENT', checked_at: '2026-12-29T09:30:00Z', summary: 'Engineer CLI 三角色隔离就绪' },
      };
      if (!state.legacySixProbes) {
        components.execution_node = { status: 'READY', mode: 'TEMPORAL_NODE', checked_at: '2026-12-29T09:30:00Z', summary: '在线 1 台 · 槽位 1/4 · 优雅下线 0' };
        components.browser_runner = { status: 'READY', mode: 'EGO_LITE_ENABLED', checked_at: '2026-12-29T09:30:00Z', summary: 'Playwright 就绪 · Ego Lite v2.3.1 独立 Profile 就绪' };
      }
      return json(route, { overall_status: 'READY', mode: 'PILOT', checked_at: '2026-12-29T09:30:00Z', summary: '7+1 全栈基础设施探针汇总', components });
    }

    if (pathname === '/v2/admin/execution-nodes' && method === 'GET') {
      if (state.role !== 'ops') return json(route, { error: { code: 'ROLE_FORBIDDEN', message: '无权访问节点运维表' } }, 403);
      return json(route, {
        items: [{
          node_id: 'mn01-node-01', status: state.nodeStatus, deployment_mode: 'LOCAL_ISOLATED',
          temporal_task_queue: 'orchestrail-node-mn01-node-01',
          capabilities: ['docker', 'cli_agent:engineer', 'browser:playwright_chromium', 'browser:ego_lite'],
          browser_runners: ['playwright_chromium', 'ego_lite'], max_concurrency: 4, active_runs: 1,
          docker_ready: true, last_heartbeat_at: '2026-12-29T09:30:00Z',
        }],
        summary: {
          online: state.nodeStatus === 'ONLINE' ? 1 : 0, draining: state.nodeStatus === 'DRAINING' ? 1 : 0,
          offline: state.nodeStatus === 'OFFLINE' ? 1 : 0, total_slots: 4, used_slots: 1,
        },
      });
    }

    if (pathname === '/v2/admin/execution-nodes/mn01-node-01/drain' && method === 'POST') {
      const body = route.request().postDataJSON() as { action: 'DRAIN' | 'RESUME'; reason: string };
      state.drainCalls.push({ nodeId: 'mn01-node-01', action: body.action, reason: body.reason });
      state.nodeStatus = body.action === 'DRAIN' ? 'DRAINING' : 'ONLINE';
      return json(route, { node_id: 'mn01-node-01', status: state.nodeStatus, active_runs: 1, operation_id: 'op-drain-e2e-1' });
    }

    if (pathname.startsWith('/v2/evidence/')) {
      const artifactId = pathname.split('/').pop() ?? '';
      state.evidenceFetches.push(artifactId);
      return route.fulfill({
        status: 200,
        headers: { 'content-type': 'image/png', 'cache-control': 'no-store' },
        body: ONE_PIXEL_PNG,
      });
    }

    if (pathname.endsWith('/events')) {
      if (state.ssePushNodeAndRevoke) {
        return route.fulfill({
          status: 200,
          headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-store' },
          body:
            'id: node-3096-1-8\nevent: execution_node_updated\ndata: {"task_id":"TASK-3096","run_id":"RUN-3096-1","node_id":"mn01-node-01","node_status":"ONLINE","dispatch_mode":"TEMPORAL","browser_runner_mode":"ego_lite","phase":"TEST","state_version":15}\n\n' +
            'id: perm-e2e\nevent: permission_invalidated\ndata: {"type":"PERMISSION_INVALIDATED","task_id":"TASK-3096","reason_code":"PERMISSION_REVOKED","message":"权限已实时撤销"}\n\n',
        });
      }
      await new Promise<void>(() => undefined);
      return;
    }

    if (pathname === '/v2/tasks/TASK-3096/operations' && method === 'POST') {
      const body = route.request().postDataJSON() as { action: string; reason?: string };
      state.operationsSubmitted.push(body);
      if (body.action === 'RETRY') {
        state.browserError = null;
        state.nodeError = null;
        state.outboxStatus = 'ACKED';
      }
      return json(route, { operation_id: 'op-e2e-retry', action: body.action, status: 'SUCCEEDED', state_version: 16 });
    }

    if (pathname === '/v2/tasks/TASK-3096/delivery-preflight' && method === 'POST') {
      if (state.realDeliveryNotEnabled) {
        return json(
          route,
          {
            error: {
              code: 'REAL_DELIVERY_NOT_ENABLED',
              message: '项目尚未启用真实交付开关 real_delivery_allowed',
              retryable: false,
            },
          },
          422,
        );
      }
      return json(route, {
        preflight_id: 'PRE-3096',
        decision_id: 'DEC-3096',
        task_id: 'TASK-3096',
        revision_id: 'REV-3096-1',
        run_id: 'RUN-3096-1',
        delivery_mode: state.deliveryMode,
        ready: true,
        binding_hash: 'sha256:bind3096',
        expires_at: '2026-12-30T09:30:00Z',
        checks_summary: {
          automated_test: 'PASS',
          independent_review: 'PASS',
          optional_checks: 'PASS',
          quarantine_blocked: false,
          owner_permissions_ok: true,
        },
        repositories: [],
        blocking_items: [],
      });
    }

    if (pathname === '/v2/tasks/TASK-3096/execution') {
      return json(route, {
        run_id: 'RUN-3096-1',
        stage: 'TEST',
        phase: 'TEST',
        state_version: 15,
        available_actions: ['RETRY', 'PAUSE', 'CANCEL'],
        confirmed_repos: ['order-api', 'shop-web'],
        writable_repos: ['order-api', 'shop-web'],
        node_id: 'mn01-node-01',
        node_status: state.nodeStatus,
        temporal_dispatch: {
          dispatch_mode: state.dispatchMode,
          namespace: 'default',
          task_queue: 'orchestrail-node-mn01-node-01',
          workflow_id: 'run-3096-1',
          outbox_status: state.outboxStatus,
          last_dispatched_at: '2026-12-29T09:29:41Z',
        },
        browser_runner_mode: state.browserRunnerMode,
        browser_profile_policy: 'ISOLATED_EPHEMERAL',
        last_node_error: state.nodeError,
        last_browser_error: state.browserError,
      });
    }

    if (pathname === '/v2/tasks/TASK-3096/test-reports') {
      return json(route, {
        fix_rounds_used: 1,
        fix_rounds_limit: 3,
        rounds: [
          {
            round_no: 1,
            run_id: 'RUN-3096-1',
            tested_commits_map: { 'order-api': 'a31f02c', 'shop-web': 'b72e901' },
            outcome_category: 'PASS',
            env_retry_count: 0,
            counts_against_fix_limit: false,
            executed_node_id: 'mn01-node-01',
            browser_run: {
              runner_mode: state.browserRunnerMode,
              runner_version: state.browserRunnerMode === 'ego_lite' ? '2.3.1' : null,
              profile_policy: 'ISOLATED_EPHEMERAL',
              task_space_name: 'orchestrail-run3096-r1',
              user_takeover_detected: state.browserRunnerMode === 'ego_lite',
              finished_cleanly: true,
              sanitized_screenshot_count: 2,
              quarantined_count: 0,
            },
            ac_results: [
              {
                ac_id: 'A1',
                status: 'PASS',
                outcome_category: 'PASS',
                expected: '显示 paid',
                actual: '页面已显示 paid',
                sanitized_screenshots: [
                  { id: 'ART-E2E-1', title: '脱敏截图 1' },
                  { id: 'ART-E2E-2', title: '脱敏截图 2' },
                ],
                quarantined_count: 0,
              },
              {
                ac_id: 'A2',
                status: 'INSUFFICIENT_EVIDENCE',
                outcome_category: 'EVIDENCE_INCOMPLETE',
                expected: '零敏感泄露',
                actual: '命中敏感隔离',
                sanitized_screenshots: [],
                quarantined_count: 1,
              },
            ],
          },
        ],
      });
    }

    if (pathname === '/v2/tasks/TASK-3096/reviews') return json(route, []);
    if (pathname === '/v2/tasks/TASK-3096/timeline') return json(route, { task_id: 'TASK-3096', events: [] });
    if (pathname === '/v2/tasks/TASK-3096') {
      return json(route, {
        task: {
          id: 'TASK-3096',
          project_id: 'mall-core',
          owner_user_id: 'wang',
          owner_name: '王工',
          title: '全栈 7+1、独立节点与 Ego Lite 契约任务',
          external_source: 'JIRA-3096',
          stage_label: '自动测试中',
          state_version: 15,
          can_decide: true,
          readonly_workspace_only: false,
          active_run_id: 'RUN-3096-1',
        },
        revision: {
          id: 'REV-3096-1',
          revision_no: 1,
          goal: '验证独立执行节点与 Ego Lite 隔离自测',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: state.deliveryMode,
          browser_runner: state.browserRunnerMode,
          browser_profile_policy: 'ISOLATED_EPHEMERAL',
          fix_rounds_used: 1,
          fix_rounds_limit: 3,
          acceptance_criteria: [{ id: 'A1', title: '展示 paid', status: 'PASS', evidence: '已核验' }],
        },
        runs: [{ id: 'RUN-3096-1', run_no: 1, node_id: 'mn01-node-01', status: 'RUNNING', attempt_fence_token: 4, summary: '执行中' }],
        open_decisions: [],
        artifacts: [
          {
            id: 'ART-QUAR-9',
            run_id: 'RUN-3096-1',
            kind: 'SCREENSHOT',
            title: '隔离敏感截图原件',
            sanitization_status: 'QUARANTINED',
            visible_in_normal_view: false,
            summary: 'RAW_QUARANTINE_BODY_MUST_NEVER_LEAK',
          },
        ],
        delivery_repositories: [],
        available_actions: ['RETRY', 'PAUSE', 'CANCEL'],
      });
    }

    if (pathname === '/v2/tasks') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单组' },
        tasks: [
          {
            id: 'TASK-3096',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '全栈 7+1、独立节点与 Ego Lite 契约任务',
            external_source: 'JIRA-3096',
            current_revision_id: 'REV-3096-1',
            stage_label: '自动测试中',
            state_version: 15,
            runs_count: 1,
            fix_rounds_used: 1,
            fix_rounds_limit: 3,
            access_revoked: false,
          },
        ],
      });
    }
    if (pathname === '/v2/inbox') return json(route, { actor: { id: 'wang', name: '王工', dept: '订单组' }, items: [] });
    if (pathname === '/v2/deliveries') return json(route, { actor: { id: 'wang', name: '王工', dept: '订单组' }, repositories: [] });
    if (pathname.startsWith('/v2/projects/')) {
      return json(route, {
        project_id: 'mall-core',
        name: '核心商城',
        policy_version: 'policy-v2.4',
        readiness_status: 'READY',
        real_delivery_allowed: !state.realDeliveryNotEnabled,
        default_delivery_mode: 'SIMULATION',
        default_browser_runner: 'playwright_chromium',
        allowed_browser_runners: ['playwright_chromium', 'ego_lite'],
        execution_nodes: [
          {
            node_id: 'mn01-node-01',
            status: state.nodeStatus,
            deployment_mode: 'LOCAL_ISOLATED',
            temporal_task_queue: 'orchestrail-node-mn01-node-01',
            capabilities: ['docker', 'browser:ego_lite'],
            browser_runners: ['playwright_chromium', 'ego_lite'],
            max_concurrency: 4,
            active_runs: 1,
            docker_ready: true,
            last_heartbeat_at: '2026-12-29T09:30:00Z',
          },
        ],
        repositories: [],
        checks: [],
      });
    }
    return json(route, { error: { code: 'RESOURCE_NOT_FOUND', message: pathname } }, 404);
  });

  return state;
}

import type { Page, Route } from '@playwright/test';

export type Wave3ScenarioName =
  | 'real_delivery_confirm'
  | 'write_unknown_reconcile'
  | 'acceptance_three_in_one'
  | 'redelivery_four_branches'
  | 'completed_reopen_retention';

export interface Wave3MockController {
  setScenario: (scenario: Wave3ScenarioName) => void;
  setSnapshotUnavailable: (unavailable: boolean) => void;
  setStopReturnsConflict: (conflict: boolean) => void;
  setSseFail: (fail: boolean) => void;
  getIdempotencyKeys: () => string[];
}

export async function installWave3ContractMock(
  page: Page,
  initialScenario: Wave3ScenarioName = 'real_delivery_confirm',
): Promise<Wave3MockController> {
  let scenario: Wave3ScenarioName = initialScenario;
  let stateVersion = 18;
  let snapshotUnavailable = false;
  let stopConflict = false;
  let sseFail = false;
  let orderApiStatus: 'WRITE_UNKNOWN' | 'CONFIRMED_NOT_APPLIED' | 'MR_VERIFIED' = 'WRITE_UNKNOWN';
  let leaseStatus: 'READY' | 'STOPPED_EXPIRED' | 'RESTORE_BLOCKED' = 'STOPPED_EXPIRED';
  let shopWebMergeState: 'OPENED' | 'MERGED' = 'OPENED';
  let deliveryStatus = 'APPROVED_PENDING_EXEC';
  const seenKeys: string[] = [];

  const json = (route: Route, body: unknown, status = 200) =>
    route.fulfill({
      status,
      contentType: 'application/json; charset=utf-8',
      headers: { 'cache-control': 'no-store' },
      body: JSON.stringify(body),
    });

  const buildRepos = () => {
    if (scenario === 'write_unknown_reconcile') {
      return [
        {
          task_id: 'TASK-1024',
          delivery_id: 'DEL-1024-2',
          repo_key: 'shop-web',
          mode: 'REAL',
          action_kind: 'CREATE_MR',
          tested_commit: 'b72e901',
          target_branch: 'main',
          mr_ref: '!83',
          mr_url: 'https://gitlab.internal/mall/shop-web/-/merge_requests/83',
          repo_status: 'MR_VERIFIED',
          merge_state: 'OPENED',
          observed_at: '2026-12-26T12:05:10Z',
          summary: '前端精确订单号查询改造',
        },
        {
          task_id: 'TASK-1024',
          delivery_id: 'DEL-1024-2',
          repo_key: 'order-api',
          mode: 'REAL',
          action_kind: 'CREATE_MR',
          tested_commit: 'e51d209',
          target_branch: 'main',
          mr_ref: null,
          mr_url: null,
          repo_status: orderApiStatus,
          merge_state: 'UNKNOWN',
          summary: '建 MR 响应超时待对账',
        },
      ];
    }
    return [
      {
        task_id: 'TASK-1024',
        delivery_id: 'DEL-1024-2',
        repo_key: 'shop-web',
        mode: 'REAL',
        action_kind: 'UPDATE_MR',
        tested_commit: 'b72e901',
        target_branch: 'main',
        mr_ref: '!83',
        mr_url: 'https://gitlab.internal/mall/shop-web/-/merge_requests/83',
        repo_status: 'MR_VERIFIED',
        merge_state: shopWebMergeState,
        observed_at: '2026-12-26T12:05:10Z',
        summary: '前端查询改造',
      },
      {
        task_id: 'TASK-1024',
        delivery_id: 'DEL-1024-2',
        repo_key: 'mall-gateway',
        mode: 'REAL',
        action_kind: 'PLANNED_NOOP',
        tested_commit: '2c11f90',
        target_branch: 'main',
        mr_ref: null,
        mr_url: null,
        repo_status: 'PLANNED_NOOP',
        merge_state: 'NOOP',
        summary: '仅联调只读，无空 MR',
      },
    ];
  };

  const buildDecisions = () => {
    if (scenario === 'real_delivery_confirm' || scenario === 'redelivery_four_branches') {
      return [
        {
          id: 'DEC-1024-REAL-2',
          decision_type: 'DELIVERY_CONFIRM_REAL',
          title: '整单真实交付确认（批准 24h 有效）',
          todo_version: 2,
          binding_hash: 'sha256:9c1e74f2-real',
          expires_at: new Date(Date.now() + 20 * 3600 * 1000).toISOString(),
        },
      ];
    }
    if (scenario === 'acceptance_three_in_one') {
      return [
        {
          id: 'DEC-1024-ACC-2',
          decision_type: 'ACCEPTANCE_DECIDE',
          title: '本人三合一验收决定',
          todo_version: 1,
          binding_hash: 'sha256:9c1e74f2-real',
        },
      ];
    }
    return [];
  };

  await page.route('**/v2/**', async (route) => {
    const req = route.request();
    const pathname = new URL(req.url()).pathname;
    const method = req.method().toUpperCase();
    if (method !== 'GET') {
      const idem = req.headers()['idempotency-key'];
      if (idem) seenKeys.push(idem);
    }

    if (pathname === '/v2/me') {
      return json(route, {
        user: { id: 'wang', name: '王工', dept: '订单交易组', org_id: 'org-1' },
        roles: ['DEVELOPER'],
        capabilities: {
          can_create_task: true,
          can_manage_project_policy: false,
          can_trigger_emergency_halt: false,
          can_verify_ops_safe_stop: false,
          can_review_quarantine: false,
          can_view_audit_logs: false,
          real_delivery_pilot_projects: ['mall-core'],
        },
        milestone: 'V2-3',
        server_time: '2026-12-26T12:15:00Z',
      });
    }

    if (pathname === '/v2/health') {
      return json(route, {
        status: 'ok',
        milestone: 'V2-3',
        mode: 'PILOT_REAL_DELIVERY',
        git_delivery_integration: 'builtin-git-cli+internal-gitlab-rest',
        external_mcp_required: false,
        real_delivery_enabled: true,
      });
    }

    if (pathname === '/v2/inbox') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        items: buildDecisions().map((d) => ({
          decision_id: d.id,
          task_id: 'TASK-1024',
          task_title: '订单列表按完整订单号精确查询',
          revision_id: 'REV-1024-1',
          run_id: 'RUN-1024-3',
          decision_type: d.decision_type,
          title: d.title,
          todo_version: d.todo_version,
          state_version: stateVersion,
          binding_hash: d.binding_hash,
        })),
      });
    }

    if (pathname === '/v2/tasks' && method === 'GET') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        pagination: { page: 1, page_size: 20, total: 1 },
        tasks: [
          {
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '订单列表按完整订单号精确查询',
            external_source: 'JIRA-4812',
            current_revision_id: 'REV-1024-1',
            revision_no: 1,
            stage_label:
              scenario === 'completed_reopen_retention'
                ? '已完成'
                : scenario === 'acceptance_three_in_one'
                  ? '待用户验收'
                  : '待确认整单交付',
            state_version: stateVersion,
            runs_count: 3,
            fix_rounds_used: 1,
            fix_rounds_limit: 3,
            access_revoked: false,
            is_overdue: scenario === 'acceptance_three_in_one',
            overdue_days: scenario === 'acceptance_three_in_one' ? 11 : 0,
            closure_state: scenario === 'completed_reopen_retention' ? 'COMPLETED' : null,
          },
        ],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024' && method === 'GET') {
      return json(route, {
        task: {
          id: 'TASK-1024',
          project_id: 'mall-core',
          owner_user_id: 'wang',
          owner_name: '王工',
          title: '订单列表按完整订单号精确查询',
          external_source: 'JIRA-4812',
          stage_label:
            scenario === 'completed_reopen_retention'
              ? '已完成'
              : scenario === 'acceptance_three_in_one'
                ? '待用户验收'
                : '待确认整单交付',
          state_version: stateVersion,
          can_decide: true,
          readonly_workspace_only: false,
          active_run_id: 'RUN-1024-3',
          current_revision_id: 'REV-1024-1',
          closure_state: scenario === 'completed_reopen_retention' ? 'COMPLETED' : null,
          active_delivery_id: 'DEL-1024-2',
          delivery_status: deliveryStatus,
          approval_expires_at: new Date(Date.now() + 20 * 3600 * 1000).toISOString(),
          is_overdue: scenario === 'acceptance_three_in_one',
          overdue_days: scenario === 'acceptance_three_in_one' ? 11 : 0,
        },
        revision: {
          id: 'REV-1024-1',
          revision_no: 1,
          goal: '支持按完整订单号精确查询',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'REAL',
          fix_rounds_used: 1,
          fix_rounds_limit: 3,
          acceptance_criteria: [
            { id: 'A1', title: '精确查询订单号', status: 'PASS', evidence: '已通过' },
            { id: 'A2', title: '脱敏截图合规', status: 'PASS', evidence: '已补采脱敏副本' },
          ],
        },
        runs: [
          {
            id: 'RUN-1024-3',
            run_no: 3,
            node_id: 'runner-sh-02',
            status: 'RUNNING',
            attempt_fence_token: 5,
            summary: 'V2-3 真实交付验证执行',
          },
        ],
        open_decisions: buildDecisions(),
        artifacts: [
          {
            id: 'ART-CLEAN-1',
            run_id: 'RUN-1024-3',
            kind: 'TEST_REPORT',
            title: '全量复测脱敏报告',
            tested_commits_hash: 'b72e901',
            sanitization_status: 'CLEAN',
            visible_in_normal_view: true,
            summary: '全部验收条件通过',
          },
        ],
        delivery_repositories: buildRepos(),
        available_actions: ['ACCEPTANCE_WORKSPACE', 'RETENTION', 'REOPEN'],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/timeline') {
      return json(route, { task_id: 'TASK-1024', last_sequence: 1, events: [] });
    }

    if (pathname === '/v2/tasks/TASK-1024/events') {
      if (sseFail) return route.abort('failed');
      await new Promise<void>(() => undefined);
      return;
    }

    if (pathname === '/v2/tasks/TASK-1024/acceptance-workspace' && method === 'GET') {
      return json(route, {
        task_id: 'TASK-1024',
        revision_id: 'REV-1024-1',
        run_id: 'RUN-1024-3',
        delivery_id: 'DEL-1024-2',
        state_version: stateVersion,
        acceptance_decision_id: 'DEC-1024-ACC-2',
        acceptance_todo_version: 1,
        can_submit_acceptance: true,
        access_checks: {
          preview_service_accessible: true,
          test_report_accessible: true,
          all_required_mrs_accessible: true,
          missing_access_items: [],
        },
        preview_service: {
          lease_id: 'LEASE-1024-2',
          status: leaseStatus,
          preview_path: '/preview/LEASE-1024-2/',
          tested_commits_hash: 'sha256:6b2e',
          snapshot_manifest_ref: 'snap://run-1024-3/commits-6b2e',
          ready_at: '2026-12-26T12:10:00Z',
          expires_at:
            leaseStatus === 'READY'
              ? new Date(Date.now() + 23 * 3600 * 1000).toISOString()
              : '2026-12-26T10:00:00Z',
          remaining_seconds: leaseStatus === 'READY' ? 23 * 3600 : 0,
          can_restart: leaseStatus === 'STOPPED_EXPIRED',
          restore_unavailable_reason:
            leaseStatus === 'RESTORE_BLOCKED' ? '共享外部测试库快照不可还原' : null,
        },
        test_report_summary: {
          latest_round_no: 2,
          fix_rounds_used: 1,
          fix_rounds_limit: 3,
          outcome_category: 'PASS',
          ac_total: 2,
          ac_passed: 2,
          sanitized_all_clean: true,
        },
        repositories: [
          {
            repo_key: 'shop-web',
            action_kind: 'UPDATE_MR',
            tested_commit: 'b72e901',
            mr_ref: '!83',
            mr_url: 'https://gitlab.internal/mall/shop-web/-/merge_requests/83',
            merge_state: shopWebMergeState,
            observed_at: '2026-12-26T12:05:10Z',
            owner_can_access_mr: true,
          },
        ],
        overdue_status: {
          waiting_since: '2026-12-15T12:05:10Z',
          days_elapsed: 11,
          reminder_stage: 'DAY_10',
          is_overdue: true,
        },
        next_revision_draft: { exists: true, updated_at: '2026-12-26T11:00:00Z' },
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/retention' && method === 'GET') {
      return json(route, {
        task_id: 'TASK-1024',
        closure_state: 'COMPLETED',
        closed_at: '2026-09-01T10:00:00Z',
        user_access_until: '2026-11-30T10:00:00Z',
        user_access_expired: scenario === 'completed_reopen_retention',
        audit_retain_until: '2027-09-01T10:00:00Z',
        audit_hold: true,
        policy_source: 'DEFAULT_90D_365D',
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/delivery-preflight' && method === 'POST') {
      const isFourBranch = scenario === 'redelivery_four_branches';
      return json(route, {
        preflight_id: 'PRE-1024-R2',
        decision_id: 'DEC-1024-REAL-2',
        task_id: 'TASK-1024',
        revision_id: 'REV-1024-1',
        run_id: 'RUN-1024-3',
        state_version: stateVersion,
        delivery_mode: 'REAL',
        ready: !isFourBranch,
        binding_hash: 'sha256:9c1e74f2-real',
        approval_ttl_seconds: 86400,
        expires_at: new Date(Date.now() + 20 * 3600 * 1000).toISOString(),
        no_auto_merge_notice: '平台仅推送分支并创建或更新 MR，不执行代码合并与生产发布。',
        checks_summary: {
          automated_test: 'PASS',
          independent_review: 'PASS',
          optional_checks: 'PASS',
          quarantine_blocked: false,
          owner_permissions_ok: true,
          owner_acceptance_access_ok: true,
          previous_mr_check_ok: !isFourBranch,
        },
        repositories: isFourBranch
          ? [
              {
                repo_key: 'shop-web',
                action_kind: 'UPDATE_MR',
                re_delivery_branch: 'UPDATE_OPEN_MR',
                tested_commit: 'b72e901',
                target_branch: 'main',
                frozen_target_head: '91de044',
                previous_mr_ref: '!83',
                has_delivery_permission: true,
              },
              {
                repo_key: 'order-api',
                action_kind: 'CREATE_MR',
                re_delivery_branch: 'CREATE_AFTER_MERGED',
                tested_commit: 'e51d209',
                target_branch: 'main',
                frozen_target_head: '7f3c812',
                previous_mr_ref: '!42',
                has_delivery_permission: true,
              },
              {
                repo_key: 'pay-svc',
                action_kind: 'CREATE_MR',
                re_delivery_branch: 'CREATE_AFTER_CLOSED',
                tested_commit: 'c11d902',
                target_branch: 'main',
                frozen_target_head: '8a1b002',
                previous_mr_ref: '!19',
                has_delivery_permission: true,
              },
              {
                repo_key: 'promo-svc',
                action_kind: 'UPDATE_MR',
                re_delivery_branch: 'BLOCKED_EXTERNAL_COMMITS',
                tested_commit: 'd44a101',
                target_branch: 'main',
                frozen_target_head: '99ef201',
                previous_mr_ref: '!77',
                expected_source_head_sha: 'a31f02c',
                remote_source_head_sha: 'f92c110',
                external_commit_count: 2,
                has_delivery_permission: true,
                blocking_code: 'PREVIOUS_MR_EXTERNAL_COMMITS',
              },
            ]
          : [
              {
                repo_key: 'shop-web',
                action_kind: 'CREATE_MR',
                tested_commit: 'b72e901',
                target_branch: 'main',
                frozen_target_head: '91de044',
                has_delivery_permission: true,
              },
            ],
        blocking_items: isFourBranch ? ['promo-svc 原开放 MR 检测到他人新提交'] : [],
      });
    }

    if (/^\/v2\/decisions\/[^/]+\/resolve$/.test(pathname) && method === 'POST') {
      stateVersion += 1;
      return json(route, {
        decision_id: pathname.split('/')[3],
        resolution_id: 'RES-W3',
        delivery_id: 'DEL-1024-2',
        status: 'APPLIED',
        state_version: stateVersion,
        approved_at: '2026-12-26T12:15:00Z',
        expires_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
        operation_id: 'op-w3-res',
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/deliveries/execute' && method === 'POST') {
      stateVersion += 1;
      deliveryStatus = 'ALL_VERIFIED';
      return json(route, {
        delivery_id: 'DEL-1024-2',
        mode: 'REAL',
        delivery_status: 'ALL_VERIFIED',
        real_remote_writes: 2,
        can_enter_acceptance: true,
        acceptance_decision_id: 'DEC-1024-ACC-2',
        state_version: stateVersion,
        repositories: [],
        operation_id: 'op-w3-exec',
      });
    }

    if (/\/deliveries\/[^/]+\/stop$/.test(pathname) && method === 'POST') {
      if (stopConflict) {
        return json(
          route,
          {
            error: {
              code: 'STOP_REQUIRES_RECONCILIATION',
              message: 'order-api 已发出外部写入，须先只读对账',
              retryable: false,
              operation_id: 'op-stop-409',
              details: { in_flight_or_written_repos: ['order-api'] },
            },
          },
          409,
        );
      }
      stateVersion += 1;
      deliveryStatus = 'STOPPED_BEFORE_WRITE';
      return json(route, {
        delivery_id: 'DEL-1024-2',
        status: 'STOPPED_BEFORE_WRITE',
        real_remote_writes: 0,
        state_version: stateVersion,
        operation_id: 'op-w3-stop',
      });
    }

    if (/\/deliveries\/[^/]+\/repos\/[^/]+\/reconcile$/.test(pathname) && method === 'POST') {
      stateVersion += 1;
      orderApiStatus = 'CONFIRMED_NOT_APPLIED';
      return json(route, {
        delivery_id: 'DEL-1024-2',
        repo_key: 'order-api',
        reconcile_outcome: 'CONFIRMED_NOT_APPLIED',
        repo_status: 'CONFIRMED_NOT_APPLIED',
        mr_ref: null,
        mr_url: null,
        observed_at: '2026-12-26T12:20:00Z',
        real_remote_writes: 0,
        can_enter_acceptance: false,
        state_version: stateVersion,
        operation_id: 'op-w3-recon',
      });
    }

    if (/\/deliveries\/[^/]+\/terminate-partial$/.test(pathname) && method === 'POST') {
      stateVersion += 1;
      deliveryStatus = 'PARTIAL_TERMINATED';
      return json(route, {
        delivery_id: 'DEL-1024-2',
        delivery_status: 'PARTIAL_TERMINATED',
        counts_as_success: false,
        can_enter_acceptance: false,
        legacy_mrs_preserved: [{ repo_key: 'shop-web', mr_ref: '!83' }],
        state_version: stateVersion,
        operation_id: 'op-w3-term',
      });
    }

    if (/\/deliveries\/[^/]+\/refresh-merge-status$/.test(pathname) && method === 'POST') {
      shopWebMergeState = 'MERGED';
      return json(route, {
        delivery_id: 'DEL-1024-2',
        repositories: [
          {
            repo_key: 'shop-web',
            mr_ref: '!83',
            merge_state: 'MERGED',
            observed_at: '2026-12-26T12:22:00Z',
            refresh_succeeded: true,
          },
        ],
        operation_id: 'op-w3-mr-refresh',
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/acceptance-service/restart' && method === 'POST') {
      if (snapshotUnavailable) {
        leaseStatus = 'RESTORE_BLOCKED';
        return json(
          route,
          {
            error: {
              code: 'SNAPSHOT_RESTORE_UNAVAILABLE',
              message: '共享外部测试库不可还原原版本快照',
              retryable: false,
              operation_id: 'op-snap-422',
              details: {
                lease_id: 'LEASE-1024-2',
                snapshot_manifest_ref: 'snap://run-1024-3/commits-6b2e',
                missing_items: ['db-snapshot-6b2e 缺失'],
              },
            },
          },
          422,
        );
      }
      leaseStatus = 'READY';
      return json(route, {
        lease_id: 'LEASE-1024-3',
        status: 'READY',
        preview_path: '/preview/LEASE-1024-3/',
        tested_commits_hash: 'sha256:6b2e',
        snapshot_manifest_ref: 'snap://run-1024-3/commits-6b2e',
        ready_at: '2026-12-26T12:25:00Z',
        expires_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
        operation_id: 'op-w3-restart',
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/reopen' && method === 'POST') {
      stateVersion += 1;
      return json(route, {
        task_id: 'TASK-1024',
        reopen_id: 'REOPEN-1024-1',
        reopen_mode: 'FIX_ORIGINAL_REVISION',
        active_revision_id: 'REV-1024-1',
        revision_no: 1,
        state_version: stateVersion,
        operation_id: 'op-w3-reopen',
      });
    }

    if (pathname === '/v2/deliveries') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        summary: { pending_confirm: 0, unknown_reconcile: 1, partial: 1, verified_mr: 1, simulated: 0 },
        repositories: buildRepos(),
      });
    }

    if (pathname === '/v2/projects/mall-core/readiness') {
      return json(route, {
        project_id: 'mall-core',
        name: '核心商城项目',
        policy_version: 'policy-v2.4',
        readiness_status: 'READY',
        repositories: [],
        checks: [],
      });
    }

    return route.continue();
  });

  return {
    setScenario: (next) => {
      scenario = next;
      if (next === 'write_unknown_reconcile') orderApiStatus = 'WRITE_UNKNOWN';
      if (next === 'acceptance_three_in_one') {
        leaseStatus = 'STOPPED_EXPIRED';
        shopWebMergeState = 'OPENED';
      }
      if (next === 'real_delivery_confirm') deliveryStatus = 'APPROVED_PENDING_EXEC';
    },
    setSnapshotUnavailable: (v) => {
      snapshotUnavailable = v;
    },
    setStopReturnsConflict: (v) => {
      stopConflict = v;
    },
    setSseFail: (v) => {
      sseFail = v;
    },
    getIdempotencyKeys: () => [...seenKeys],
  };
}

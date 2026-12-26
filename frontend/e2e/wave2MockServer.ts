import type { Page, Route } from '@playwright/test';

export interface Wave2MockController {
  setScenario: (scenario: Wave2ScenarioName) => void;
  setPreflightDrift: (drifted: boolean) => void;
  injectNextResolve409: () => void;
  setSseFail: (fail: boolean) => void;
  getIdempotencyKeys: () => string[];
}

export type Wave2ScenarioName =
  | 'add_repo_blocked'
  | 'baseline_blocked'
  | 'biz_blocked'
  | 'handover_flow'
  | 'cancelling_and_node_lost'
  | 'review_and_sim_delivery';

export async function installWave2ContractMock(
  page: Page,
  initialScenario: Wave2ScenarioName = 'add_repo_blocked',
): Promise<Wave2MockController> {
  let scenario: Wave2ScenarioName = initialScenario;
  let preflightDrifted = true;
  let nextResolve409 = false;
  let sseFail = false;
  let stateVersion = 10;
  let todoVersion = 2;
  let handoverStatus: 'AVAILABLE' | 'WAITING_AGENT_STOP' | 'IN_HANDOVER' | 'RETURN_CONFLICT' =
    'AVAILABLE';
  let execRunStatus: 'RUNNING' | 'PAUSED' | 'CANCELLING' | 'STOP_VERIFICATION_PENDING' = 'PAUSED';
  let writableRepos: string[] = ['shop-web'];
  let objectionSubmitted = false;
  const seenKeys: string[] = [];

  const json = (route: Route, body: unknown, status = 200, extraHeaders?: Record<string, string>) =>
    route.fulfill({
      status,
      contentType: 'application/json; charset=utf-8',
      headers: { 'cache-control': 'no-store', ...extraHeaders },
      body: JSON.stringify(body),
    });

  const buildOpenDecision = () => {
    if (scenario === 'add_repo_blocked') {
      return [
        {
          id: 'DEC-W2-ADD-REPO',
          decision_type: 'ADD_REPO_CONFIRM',
          title: '增补 order-api 进入本次修改范围',
          todo_version: todoVersion,
          binding_hash: 'sha256:w2-add-repo',
          target_ref: 'order-api',
          context: {
            add_repo: {
              repo_key: 'order-api',
              previous_role: '仅联调（只读）',
              baseline_sha: '87ca410',
              reason: '订单精确匹配需在后端新增 exact_order_no 过滤',
              impact_scope: '仅影响订单查询服务，不改变前端已改内容',
              plan_diff: '新增 order-api 查询过滤与单测',
              extra_testcases: [
                { id: 'TC-ADD-1', title: 'order-api 精确命中', expected_result: '仅返回 1 条' },
              ],
              repo_grants: [{ repo_key: 'order-api', has_write_grant: true }],
              range_confirmed: false,
            },
          },
        },
      ];
    }
    if (scenario === 'baseline_blocked') {
      return [
        {
          id: 'DEC-W2-BASELINE',
          decision_type: 'BASELINE_IMPACT_CONFIRM',
          title: 'shop-web 目标基线前进影响确认',
          todo_version: todoVersion,
          binding_hash: 'sha256:w2-base',
          context: {
            baseline_impact: {
              impact_level: 'UNKNOWN_IMPACT',
              repo_changes: [
                {
                  repo_key: 'shop-web',
                  old_baseline: 'a31f02c',
                  new_baseline: 'c91e40b',
                  affected_commits: ['b78a112', 'c91e40b'],
                  affected_files: ['src/pages/OrderList.tsx'],
                  diff_summary: '主干合入分页参数重构',
                },
              ],
              plan_adjustment_summary: '同步新分页入参并复测 A2',
              affected_testcases: ['TC-2'],
            },
          },
        },
      ];
    }
    if (scenario === 'biz_blocked') {
      return [
        {
          id: 'DEC-W2-BIZ',
          decision_type: 'BIZ_IMPACT_CONFIRM',
          title: '售后退款检索跨业务影响做法选择',
          todo_version: todoVersion,
          binding_hash: 'sha256:w2-biz',
        },
      ];
    }
    if (scenario === 'review_and_sim_delivery') {
      return [
        {
          id: 'DEC-W2-SIM-DELIVER',
          decision_type: 'DELIVERY_CONFIRM_SIMULATION',
          title: '整单模拟交付确认（物理零远端写入）',
          todo_version: todoVersion,
          binding_hash: 'sha256:expected-binding-1024',
        },
      ];
    }
    return [];
  };

  await page.route('**/v2/**', async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const pathname = url.pathname;
    const method = req.method().toUpperCase();

    if (method !== 'GET') {
      const idem = req.headers()['idempotency-key'];
      if (idem) seenKeys.push(idem);
    }

    if (pathname === '/v2/me') {
      return json(route, {
        user: { id: 'sec-ops-wang', name: '王工（联调全能力）', dept: '订单交易组', org_id: 'org-1' },
        roles: ['DEVELOPER', 'PROJECT_MANAGER', 'OPS', 'INDEPENDENT_SECURITY', 'AUDITOR'],
        capabilities: {
          can_create_task: true,
          can_manage_project_policy: true,
          can_trigger_emergency_halt: true,
          can_verify_ops_safe_stop: true,
          can_review_quarantine: true,
          can_view_audit_logs: true,
        },
        milestone: 'V2-2',
        server_time: '2026-12-26T10:30:00Z',
      });
    }

    if (pathname === '/v2/health') {
      return json(route, {
        status: 'ok',
        milestone: 'V2-2',
        mode: 'CONTROLLED_DEV_SANDBOX',
        git_delivery_integration: 'DRY_RUN_SIMULATION_ONLY',
        external_mcp_required: false,
      });
    }

    if (pathname === '/v2/inbox') {
      return json(route, {
        actor: { id: 'sec-ops-wang', name: '王工（联调全能力）', dept: '订单交易组' },
        items: buildOpenDecision().map((d) => ({
          decision_id: d.id,
          task_id: 'TASK-1024',
          task_title: '订单列表按完整订单号精确查询',
          revision_id: 'REV-1024-2',
          run_id: 'RUN-1024-2',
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
        actor: { id: 'sec-ops-wang', name: '王工（联调全能力）', dept: '订单交易组' },
        pagination: { page: 1, page_size: 20, total: 1 },
        tasks: [
          {
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'sec-ops-wang',
            owner_name: '王工',
            title: '订单列表按完整订单号精确查询',
            external_source: 'JIRA-4812',
            current_revision_id: 'REV-1024-2',
            revision_no: 2,
            stage_label: '受控开发与验证中',
            state_version: stateVersion,
            runs_count: 2,
            fix_rounds_used: 2,
            fix_rounds_limit: 3,
            access_revoked: false,
          },
        ],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024' && method === 'GET') {
      return json(route, {
        task: {
          id: 'TASK-1024',
          project_id: 'mall-core',
          owner_user_id: 'sec-ops-wang',
          owner_name: '王工',
          title: '订单列表按完整订单号精确查询',
          external_source: 'JIRA-4812',
          stage_label: '受控开发与验证中',
          state_version: stateVersion,
          can_decide: true,
          readonly_workspace_only: false,
          active_run_id: 'RUN-1024-2',
          current_revision_id: 'REV-1024-2',
        },
        revision: {
          id: 'REV-1024-2',
          revision_no: 2,
          goal: '支持按完整订单号精确查询并清空恢复分页',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'SIMULATION',
          fix_rounds_used: 2,
          fix_rounds_limit: 3,
          acceptance_criteria: [
            { id: 'A1', title: '精确查询订单号', status: 'PASS', evidence: '已通过' },
            { id: 'A2', title: '脱敏隔离复查', status: 'INSUFFICIENT_EVIDENCE', evidence: '原件隔离补采中' },
            { id: 'A3', title: '清空恢复第一页', status: 'FAIL', evidence: '首轮功能失败，修复验证中' },
          ],
        },
        runs: [
          {
            id: 'RUN-1024-2',
            run_no: 2,
            node_id: 'runner-sh-02',
            status: execRunStatus,
            attempt_fence_token: 4,
            summary: 'Wave 2 受控验证执行',
          },
        ],
        open_decisions: buildOpenDecision(),
        artifacts: [
          {
            id: 'ART-QUAR-1024',
            run_id: 'RUN-1024-2',
            kind: 'SCREENSHOT_RAW',
            title: 'A2 原始截图（含敏感手机号已隔离）',
            sanitization_status: 'QUARANTINED',
            visible_in_normal_view: false,
            summary: 'LEAK-GUARD-SHOULD-NEVER-APPEAR-13800138000',
            evidence_missing_reason: '含明文手机号已物理隔离至受限桶',
          },
        ],
        delivery_repositories: [
          {
            repo_key: 'shop-web',
            mode: 'SIMULATION',
            action_kind: 'CREATE_MR',
            tested_commit: 'a31f02d',
            target_branch: 'main',
            mr_ref: null,
            mr_url: null,
            repo_status: 'SIMULATED',
            merge_state: 'NOT_DELIVERED',
            summary: '模拟交付，零远端写入',
          },
          {
            repo_key: 'mall-gateway',
            mode: 'SIMULATION',
            action_kind: 'PLANNED_NOOP',
            tested_commit: '2c11f90',
            target_branch: 'main',
            mr_ref: null,
            mr_url: null,
            repo_status: 'NOOP',
            merge_state: 'NOOP',
            summary: '仅联调只读，无空 MR',
          },
        ],
        handover: {
          status: handoverStatus,
          can_write_repos: true,
          allowed_repos: ['shop-web', 'order-api'],
          fence_token: 4,
          stop_barriers: [
            { repo_key: 'shop-web', stream_id: 'exec-web', stopped: true, acked_at: '10:01:00' },
            { repo_key: 'order-api', stream_id: 'exec-api', stopped: false, acked_at: null },
          ],
          workspace_path: '/worktrees/isolated/task-1024',
          branch_name: 'task/1024-handover',
          baseline_map: { 'shop-web': 'a31f02c' },
          stopped_at: '2026-12-26T10:01:05Z',
          diff_summary: 'shop-web 改动 2 文件，检测到 1 处基线合并冲突',
          conflict_files: [
            {
              repo_key: 'shop-web',
              file_path: 'src/pages/OrderList.tsx',
              conflict_type: 'MERGE_CONFLICT',
              summary: '与主干分页参数重构存在冲突',
            },
          ],
        },
        execution_control: {
          run_status: execRunStatus,
          pause_prechecks: [{ key: 'no_ext', label: '无未决外部写入', passed: true }],
          resume_prechecks: [
            { key: 'node', label: '执行节点在线', passed: true },
            { key: 'perm', label: '本人权限有效', passed: true },
          ],
          cancel_stages: [
            { key: 's1', label: '撤销防串写令牌', status: 'DONE' },
            { key: 's2', label: '终止隔离测试服务', status: 'IN_PROGRESS' },
          ],
          pending_external_ops: false,
          node_lost_info: {
            node_id: 'runner-sh-02',
            run_id: 'RUN-1024-2',
            last_heartbeat: '2026-12-26T09:50:00Z',
            reason: '节点心跳超时失联',
          },
          terminal_closure:
            scenario === 'review_and_sim_delivery'
              ? {
                  kind: 'SIMULATED',
                  reason: 'V2-2 模拟验证结案（不计入成功交付）',
                  closed_at: '2026-12-26T10:28:00Z',
                  counts_as_success: false,
                }
              : null,
        },
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/execution' && method === 'GET') {
      return json(route, {
        run_id: 'RUN-1024-2',
        stage: scenario === 'review_and_sim_delivery' ? 'PREFLIGHT' : 'DEV',
        phase: handoverStatus === 'AVAILABLE' ? 'DEV' : handoverStatus,
        state_version: stateVersion,
        available_actions: writableRepos.length < 2 ? ['RETRY'] : [],
        confirmed_repos: ['shop-web', 'order-api'],
        writable_repos: writableRepos,
        conflict_files: [],
        node_online: true,
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/repo-write-grants' && method === 'POST') {
      const body = req.postDataJSON() as { repo_keys?: string[] };
      stateVersion += 1;
      writableRepos = Array.from(new Set([...writableRepos, ...(body.repo_keys ?? [])]));
      return json(route, {
        operation_id: 'op-repo-grant-1',
        stage: 'DEV',
        state_version: stateVersion,
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/impacts' && method === 'POST') {
      stateVersion += 1;
      return json(route, {
        operation_id: 'op-impact-1',
        stage: 'IMPACT_PENDING',
        state_version: stateVersion,
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/test-reports' && method === 'GET') {
      return json(route, {
        fix_rounds_used: 2,
        fix_rounds_limit: 3,
        preview_lease: {
          lease_id: 'lease-w2-01',
          preview_path: '/preview/lease-w2-01/',
          expires_at: '2026-12-26T22:00:00Z',
          status: 'ACTIVE',
          tested_commits_hash: 'a31f02d+87ca410',
        },
        rounds: [
          {
            round_no: 1,
            run_id: 'RUN-1024-2',
            tested_commits_map: { 'shop-web': 'a31f02c' },
            outcome_category: 'FUNCTIONAL_FAILURE',
            env_retry_count: 0,
            counts_against_fix_limit: true,
            ac_results: [
              {
                ac_id: 'A3',
                status: 'FAIL',
                outcome_category: 'FUNCTIONAL_FAILURE',
                expected: '清空恢复第 1 页',
                actual: '页码仍停在第 2 页',
                failure_reason: 'reset 未重置 page',
              },
            ],
          },
          {
            round_no: 2,
            run_id: 'RUN-1024-2',
            tested_commits_map: { 'shop-web': 'a31f02d' },
            outcome_category: 'ENV_INTERRUPTED',
            env_retry_count: 1,
            counts_against_fix_limit: false,
            ac_results: [],
          },
          {
            round_no: 3,
            run_id: 'RUN-1024-2',
            tested_commits_map: { 'shop-web': 'a31f02d' },
            outcome_category: 'EVIDENCE_INCOMPLETE',
            env_retry_count: 1,
            counts_against_fix_limit: false,
            ac_results: [
              {
                ac_id: 'A2',
                status: 'INSUFFICIENT_EVIDENCE',
                outcome_category: 'EVIDENCE_INCOMPLETE',
                expected: '脱敏截图',
                actual: '原件隔离补采中',
                quarantined_count: 1,
              },
            ],
          },
        ],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/reviews' && method === 'GET') {
      return json(route, [
        {
          review_id: 'REVW-1024-1',
          reviewer_profile: 'INDEPENDENT_REVIEWER',
          reviewed_commits_map: { 'shop-web': 'a31f02d', 'order-api': '87ca410' },
          covers_manual_changes: true,
          verdict: objectionSubmitted ? 'PASS' : 'CHANGES_REQUESTED',
          blocking_issues: [
            {
              id: 'BLK-1',
              severity: 'BLOCKING',
              repo_key: 'shop-web',
              file_path: 'src/pages/OrderList.tsx',
              title: '清空条件后未做防抖处理',
              detail: '建议避免重复请求',
              status: objectionSubmitted ? 'OBJECTION_PENDING' : 'OPEN',
            },
          ],
          advisory_notes: [
            { id: 'ADV-1', severity: 'ADVISORY', title: '常量抽离', detail: '纯建议，不阻塞' },
          ],
          objections: objectionSubmitted
            ? [
                {
                  id: 'OBJ-1',
                  issue_id: 'BLK-1',
                  facts: '清空按钮已在提交态禁用',
                  testcase_ref: 'TC-2',
                  rationale: '不会并发触发',
                  submitted_at: '2026-12-26T10:15:00Z',
                  status: 'PENDING_RE_REVIEW',
                },
              ]
            : [],
        },
      ]);
    }

    if (pathname === '/v2/tasks/TASK-1024/timeline') {
      return json(route, {
        task_id: 'TASK-1024',
        last_sequence: 1,
        events: [
          {
            id: 'EV-1',
            run_id: 'RUN-1024-2',
            task_sequence: 1,
            tag: '执行',
            title: 'Wave 2 隔离执行启动',
            detail: '已挂载受控 Worktree',
            occurred_at: '2026-12-26T10:00:00Z',
          },
        ],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/events') {
      if (sseFail) {
        return route.abort('failed');
      }
      // 保持 SSE 请求处于未结束的挂起连接态（避免 route.fulfill 立即 EOF 触发断线锁止）
      await new Promise<void>(() => {
        // intentionally pending until page/context closes
      });
      return;
    }

    if (pathname === '/v2/deliveries') {
      return json(route, {
        actor: { id: 'sec-ops-wang', name: '王工', dept: '订单交易组' },
        summary: { pending_confirm: 0, unknown_reconcile: 0, partial: 0, verified_mr: 0, simulated: 1 },
        repositories: [],
      });
    }

    if (pathname === '/v2/projects/mall-core/readiness') {
      return json(route, {
        project_id: 'mall-core',
        name: '商城核心交易',
        policy_version: 'policy-v2.4',
        readiness_status: 'READY',
        repositories: [],
        checks: [],
      });
    }

    if (/^\/v2\/decisions\/[^/]+\/resolve$/.test(pathname) && method === 'POST') {
      if (nextResolve409) {
        nextResolve409 = false;
        stateVersion += 1;
        return json(
          route,
          {
            error: {
              code: 'STALE_STATE_VERSION',
              message: '任务状态已在另一窗口更新',
              retryable: true,
              operation_id: 'op-w2-409',
              details: { current_state_version: stateVersion, current_todo_version: todoVersion },
            },
          },
          409,
        );
      }
      stateVersion += 1;
      return json(route, {
        decision_id: pathname.split('/')[3],
        resolution_id: 'RES-W2',
        status: 'APPLIED',
        state_version: stateVersion,
        operation_id: 'op-w2-resolve',
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/handover/request' && method === 'POST') {
      stateVersion += 1;
      handoverStatus = 'WAITING_AGENT_STOP';
      return json(route, { handover_status: handoverStatus, operation_id: 'op-ho-req', state_version: stateVersion }, 202);
    }

    if (pathname === '/v2/tasks/TASK-1024/handover/return' && method === 'POST') {
      stateVersion += 1;
      if (handoverStatus === 'IN_HANDOVER') {
        handoverStatus = 'RETURN_CONFLICT';
        return json(route, {
          handover_status: handoverStatus,
          state_version: stateVersion,
          conflict_files: [{ repo_key: 'shop-web', file_path: 'src/pages/OrderList.tsx', conflict_type: 'MERGE_CONFLICT', summary: '合并冲突' }],
        });
      }
      handoverStatus = 'AVAILABLE';
      return json(route, { handover_status: handoverStatus, state_version: stateVersion, diff_summary: '冲突已解决并交还' });
    }

    if (pathname === '/v2/tasks/TASK-1024/operations' && method === 'POST') {
      const body = req.postDataJSON() as { action?: string };
      stateVersion += 1;
      if (body.action === 'CANCEL') execRunStatus = 'CANCELLING';
      if (body.action === 'RESUME') execRunStatus = 'RUNNING';
      if (body.action === 'PAUSE') execRunStatus = 'PAUSED';
      return json(route, { operation_id: 'op-exec-1', action: body.action, status: 'SUCCEEDED', state_version: stateVersion });
    }

    if (/^\/v2\/tasks\/TASK-1024\/reviews\/[^/]+\/objections$/.test(pathname) && method === 'POST') {
      stateVersion += 1;
      objectionSubmitted = true;
      return json(route, { review_id: 'REVW-1024-1', state_version: stateVersion, operation_id: 'op-obj-1', status: 'SUBMITTED' });
    }

    if (pathname === '/v2/tasks/TASK-1024/delivery-preflight' && method === 'POST') {
      return json(route, {
        preflight_id: preflightDrifted ? 'PRE-DRIFT-1' : 'PRE-OK-2',
        decision_id: 'DEC-W2-SIM-DELIVER',
        task_id: 'TASK-1024',
        revision_id: 'REV-1024-2',
        run_id: 'RUN-1024-2',
        state_version: stateVersion,
        delivery_mode: 'SIMULATION',
        ready: true,
        binding_hash: preflightDrifted ? 'sha256:drifted-head-999' : 'sha256:expected-binding-1024',
        expires_at: '2026-12-27T10:00:00Z',
        checks_summary: {
          automated_test: 'PASS',
          independent_review: 'PASS',
          optional_checks: 'PASS',
          quarantine_blocked: false,
          owner_permissions_ok: true,
        },
        repositories: [
          {
            repo_key: 'shop-web',
            action_kind: 'CREATE_MR',
            tested_commit: 'a31f02d',
            target_branch: 'main',
            frozen_target_head: '91de044',
            has_delivery_permission: true,
          },
          {
            repo_key: 'mall-gateway',
            action_kind: 'PLANNED_NOOP',
            tested_commit: '2c11f90',
            target_branch: 'main',
            frozen_target_head: '2c11f90',
            has_delivery_permission: true,
          },
        ],
        blocking_items: [],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/deliveries/simulate' && method === 'POST') {
      return json(route, {
        delivery_id: 'DEL-SIM-1024',
        mode: 'SIMULATION',
        real_remote_writes: 0,
        can_enter_acceptance: false,
        counts_as_success: false,
        notice: '模拟交付完成：未向远端代码托管平台执行任何写入，未创建真实 MR，不可进入正式验收。',
        repositories: [],
      });
    }

    if (pathname === '/v2/admin/nodes') {
      return json(route, [
        {
          node_id: 'runner-sh-02',
          heartbeat: '2026-12-26T09:50:00Z',
          capabilities: ['docker', 'ego-browser'],
          task_ids: ['TASK-1024'],
          queued: 0,
          status: 'OFFLINE',
          lost_runs: [{ task_id: 'TASK-1024', run_id: 'RUN-1024-2', reason: '节点失联超时' }],
        },
      ]);
    }

    if (/^\/v2\/tasks\/[^/]+\/runs\/[^/]+\/safe-stop-verify$/.test(pathname) && method === 'POST') {
      return json(route, {
        task_id: 'TASK-1024',
        run_id: 'RUN-1024-2',
        safe_stop_evidence_ref: 'ops://INC-2026-01',
        run_slot_released: true,
        operation_id: 'op-safe-stop-01',
      });
    }

    if (pathname === '/v2/quarantine' && method === 'GET') {
      return json(route, [
        {
          artifact_id: 'ART-QUAR-1024',
          task_id: 'TASK-1024',
          step_id: 'step-a2',
          tested_commits_hash: 'sha256:tc99',
        },
      ]);
    }

    if (/^\/v2\/quarantine\/[^/]+$/.test(pathname) && method === 'GET') {
      if (url.searchParams.get('copy') === 'true') {
        const tinyPng = Buffer.from(
          'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
          'base64',
        );
        return route.fulfill({
          status: 200,
          contentType: 'image/png',
          headers: {
            'cache-control': 'no-store',
            'content-security-policy': "default-src 'none'; frame-ancestors 'none'; sandbox",
          },
          body: tinyPng,
        });
      }
      return json(route, {
        artifact_id: 'ART-QUAR-1024',
        task_id: 'TASK-1024',
        run_id: 'RUN-1024-2',
        step_id: 'step-a2',
        tested_commits_hash: 'sha256:tc99',
        sanitization_reason: '截图包含明文手机号，已物理隔离至受限桶',
        sensitive_categories: ['MOBILE_PHONE'],
        restricted_preview_text: 'SEC-ONLY-RAW-CONTENT-13999998888',
        replacement_artifact_id: 'ART-CLEAN-1024',
        replacement_summary: '已按原 step_id 补采打码副本',
        status: 'PENDING_REVIEW',
      });
    }

    if (/^\/v2\/quarantine\/[^/]+\/verify-copy$/.test(pathname) && method === 'POST') {
      return json(route, {
        artifact_id: 'ART-QUAR-1024',
        passed: true,
        status: 'VERIFIED_REPLACED',
        operation_id: 'op-quar-verify-01',
      });
    }

    if (pathname === '/v2/admin/audit-logs') {
      const pageNum = Number(url.searchParams.get('page') ?? '1');
      return json(route, {
        items: [
          {
            operation_id: pageNum === 2 ? 'op-aud-011' : 'op-aud-001',
            task_id: 'TASK-1024',
            project_id: 'mall-core',
            repo_key: 'shop-web',
            actor_id: 'ops',
            action: 'SAFE_STOP_VERIFY',
            summary: '运维提交独立停机证据并释放活动名额',
            details: { real_remote_writes: 0, evidence: 'ops://INC-2026-01' },
            created_at: '2026-12-26T10:20:00Z',
          },
        ],
        pagination: { page: pageNum, page_size: 10, total: 12 },
      });
    }

    return route.continue();
  });

  return {
    setScenario: (next) => {
      scenario = next;
      if (next === 'handover_flow') handoverStatus = 'AVAILABLE';
      if (next === 'cancelling_and_node_lost') execRunStatus = 'STOP_VERIFICATION_PENDING';
    },
    setPreflightDrift: (drifted) => {
      preflightDrifted = drifted;
    },
    injectNextResolve409: () => {
      nextResolve409 = true;
    },
    setSseFail: (fail) => {
      sseFail = fail;
    },
    getIdempotencyKeys: () => [...seenKeys],
  };
}

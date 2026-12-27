import { expect, test, type Page, type Route } from '@playwright/test';

async function json(route: Route, body: unknown, status = 200) {
  await route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
}

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

interface RealAiMockState {
  role: 'dev' | 'ops';
  executorMode: 'openai_compat' | 'cli_agent' | 'deterministic';
  phase: string;
  budgetStatus: 'OK' | 'SOFT_LIMIT_PAUSED' | 'HARD_LIMIT_EXCEEDED';
  spentUsd: string;
  availableActions: string[];
  lastAiError: Record<string, unknown> | null;
  heterogeneousReview: boolean;
  cancellingRun: boolean;
  legacyFiveProbes: boolean;
  aiProbeStatus: 'READY' | 'DEGRADED';
  sseFail: boolean;
  operationsSubmitted: Array<{ action: string }>;
}

async function installRealAiMock(page: Page, overrides: Partial<RealAiMockState> = {}) {
  const state: RealAiMockState = {
    role: 'dev',
    executorMode: 'openai_compat',
    phase: 'DEVELOP',
    budgetStatus: 'OK',
    spentUsd: '0.4250',
    availableActions: ['PAUSE', 'CANCEL'],
    lastAiError: null,
    heterogeneousReview: true,
    cancellingRun: false,
    legacyFiveProbes: false,
    aiProbeStatus: 'READY',
    sseFail: false,
    operationsSubmitted: [],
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
        real_delivery_enabled: true,
        allow_sandbox_auth: true,
        auth_mode: 'sandbox',
        infra_readiness_enabled: true,
        ai_executor_mode: state.executorMode,
      });
    }

    if (pathname === '/v2/me') {
      const isOps = state.role === 'ops';
      return json(route, {
        user: isOps
          ? { id: 'ops', name: '运维值守', dept: '平台运维组', org_id: 'org-1' }
          : { id: 'wang', name: '王工', dept: '订单交易组', org_id: 'org-1' },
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
        gitlab: { status: 'READY', mode: 'REAL', checked_at: '2026-12-27T06:30:00Z', summary: 'GitLab 连通正常' },
        docker: { status: 'READY', mode: 'DOCKER', checked_at: '2026-12-27T06:30:00Z', summary: 'Docker 就绪' },
        minio: { status: 'READY', mode: 'MINIO', checked_at: '2026-12-27T06:30:00Z', summary: '双桶就绪' },
        temporal: { status: 'READY', mode: 'TEMPORAL', checked_at: '2026-12-27T06:30:00Z', summary: 'Temporal 就绪' },
        oidc: { status: 'READY', mode: 'OIDC', checked_at: '2026-12-27T06:30:00Z', summary: 'OIDC 就绪' },
      };
      if (!state.legacyFiveProbes) {
        components.ai_executor = {
          status: state.aiProbeStatus,
          mode: state.executorMode.toUpperCase(),
          checked_at: '2026-12-27T06:30:00Z',
          summary: '只读核验通过 · planner=gpt-4.1 / reviewer=claude-sonnet-4-5 · token=sk-e2e-probe-secret-7777',
          api_key: 'sk-ant-e2e-never-leak-9999',
        };
      }
      return json(route, {
        overall_status: state.aiProbeStatus,
        mode: 'PILOT',
        checked_at: '2026-12-27T06:30:00Z',
        summary: '6 项基础设施探针完成',
        components,
      });
    }

    if (pathname === '/v2/admin/nodes') {
      return json(route, { nodes: [] });
    }
    if (pathname === '/v2/admin/audit-logs') {
      return json(route, { items: [], pagination: { page: 1, page_size: 20, total: 0 } });
    }

    if (pathname.endsWith('/events')) {
      if (state.sseFail) {
        return route.abort('failed');
      }
      // 保持 SSE 长连接挂起，避免 route.fulfill 立即 EOF 触发断线待同步写锁止
      await new Promise<void>(() => undefined);
      return;
    }

    if (pathname === '/v2/tasks/TASK-2048/operations' && method === 'POST') {
      const body = route.request().postDataJSON() as { action: string };
      state.operationsSubmitted.push({ action: body.action });
      if (body.action === 'RETRY') {
        state.phase = 'DEVELOP';
        state.budgetStatus = 'OK';
        state.lastAiError = null;
        state.availableActions = ['PAUSE', 'CANCEL'];
      }
      return json(route, { operation_id: 'op-ai-1', action: body.action, status: 'SUCCEEDED', state_version: 12 });
    }

    if (pathname === '/v2/tasks/TASK-2048/execution') {
      return json(route, {
        run_id: 'RUN-2048-1',
        stage: state.phase,
        phase: state.phase,
        state_version: 11,
        available_actions: state.availableActions,
        confirmed_repos: ['order-api', 'shop-web'],
        writable_repos: ['order-api', 'shop-web'],
        executor_mode: state.executorMode,
        role_profile: 'CODER',
        model_id: state.executorMode === 'deterministic' ? 'deterministic-v1' : 'gpt-4.1',
        token_usage: { prompt_tokens: 8420, completion_tokens: 4060, total_tokens: 12480, cached_tokens: 1200 },
        cost_usd: state.spentUsd,
        cost_estimated: state.executorMode === 'cli_agent',
        sanitized_trace_steps: [
          {
            step_no: 1,
            role_profile: 'PLANNER',
            executor_mode: state.executorMode,
            model_id: 'gpt-4.1',
            action: 'GENERATE_PLAN',
            status: 'SUCCEEDED',
            summary: '只读规划完成：确认 order-api, shop-web 与 A1 验收用例',
            duration_ms: 2150,
            occurred_at: '2026-12-27T06:20:02Z',
          },
          {
            step_no: 2,
            role_profile: 'CODER',
            executor_mode: state.executorMode,
            model_id: 'gpt-4.1',
            action: 'GENERATE_PATCH',
            status: 'RUNNING',
            summary: '生成双仓受控补丁（敏感片段 sk-e2e-trace-secret-12345 与 Bearer e2eSecretTok 须脱敏）',
            duration_ms: null,
            occurred_at: '2026-12-27T06:21:14Z',
            raw_prompt: 'RAW_PROMPT_MUST_NOT_APPEAR',
          },
        ],
        ai_budget: {
          spent_usd: state.spentUsd,
          soft_limit_usd: '1.0000',
          hard_limit_usd: '3.0000',
          override_extra_usd: state.budgetStatus === 'SOFT_LIMIT_PAUSED' ? '0.5000' : '0.0000',
          projected_next_usd: '0.0800',
          cost_estimated: false,
          status: state.budgetStatus,
        },
        last_ai_error: state.lastAiError,
      });
    }

    if (pathname === '/v2/tasks/TASK-2048/reviews') {
      return json(route, [
        {
          review_id: 'REV-AI-2048',
          reviewer_profile: 'INDEPENDENT_REVIEWER',
          reviewed_commits_map: { 'order-api': 'a31f02c', 'shop-web': 'b72e901' },
          covers_manual_changes: true,
          verdict: 'PASS',
          blocking_issues: [],
          advisory_notes: [],
          objections: [],
          executor_mode: state.executorMode,
          role_profile: 'INDEPENDENT_REVIEWER',
          model_id: state.heterogeneousReview ? 'claude-sonnet-4-5' : 'gpt-4.1',
          heterogeneous_model: state.heterogeneousReview,
          isolated_session_id: 'iso-rev-4091',
          token_usage: { prompt_tokens: 3000, completion_tokens: 1120, total_tokens: 4120 },
          cost_usd: '0.0180',
        },
      ]);
    }

    if (pathname === '/v2/tasks/TASK-2048/test-reports') {
      return json(route, { fix_rounds_used: 1, fix_rounds_limit: 3, rounds: [] });
    }

    if (pathname === '/v2/tasks/TASK-2048/timeline') {
      return json(route, { task_id: 'TASK-2048', events: [] });
    }

    if (pathname === '/v2/tasks/TASK-2048') {
      return json(route, {
        task: {
          id: 'TASK-2048',
          project_id: 'mall-core',
          owner_user_id: 'wang',
          owner_name: '王工',
          title: '真实 AI 双仓受控改码与独立审查闭环',
          external_source: 'JIRA-2048',
          stage_label: '开发验证中',
          state_version: 11,
          can_decide: true,
          readonly_workspace_only: false,
          active_run_id: 'RUN-2048-1',
        },
        revision: {
          id: 'REV-2048-1',
          revision_no: 1,
          goal: '更新 order-api 与 shop-web 订单状态',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'REAL',
          fix_rounds_used: 1,
          fix_rounds_limit: 3,
          acceptance_criteria: [{ id: 'A1', title: '页面展示 paid', status: 'PASS', evidence: '已核验' }],
        },
        runs: [
          {
            id: 'RUN-2048-1',
            run_no: 1,
            node_id: 'node-ai-1',
            status: state.cancellingRun ? 'CANCELLING' : 'RUNNING',
            attempt_fence_token: 3,
            summary: '真 AI 受控执行中',
            executor_mode: state.executorMode,
            model_id: 'gpt-4.1',
          },
        ],
        plan_versions: [
          {
            plan_version_id: 'PLAN-2048-1',
            plan_no: 1,
            run_id: 'RUN-2048-1',
            plan: '更新 order-api/order.json 并同步 shop-web/index.html',
            testcases: [{ id: 'TC-1', ac_id: 'A1', title: '订单状态为 paid', steps: ['访问首页'], expected_result: 'paid' }],
            testcase_digest: 'sha256:plan1',
            confirmed_repos: ['order-api', 'shop-web'],
            repo_baselines: { 'order-api': 'base1', 'shop-web': 'base2' },
            changed_ids: [],
            reason: null,
            status: 'APPROVED',
            executor_mode: state.executorMode,
            role_profile: 'PLANNER',
            model_id: 'gpt-4.1',
            token_usage: { prompt_tokens: 2100, completion_tokens: 900, total_tokens: 3000 },
            cost_usd: '0.0120',
          },
        ],
        execution_control: {
          run_status: state.cancellingRun ? 'CANCELLING' : 'RUNNING',
        },
        open_decisions: [],
        artifacts: [],
        delivery_repositories: [],
        available_actions: ['AI_EXECUTION', 'REVIEWS', 'TEST_REPORTS', ...state.availableActions],
      });
    }

    if (pathname === '/v2/tasks') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        tasks: [
          {
            id: 'TASK-2048',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '真实 AI 双仓受控改码与独立审查闭环',
            external_source: 'JIRA-2048',
            current_revision_id: 'REV-2048-1',
            stage_label: '开发验证中',
            state_version: 11,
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
      return json(route, { project_id: 'mall-core', name: '核心商城', policy_version: 'policy-v2.4', readiness_status: 'READY', repositories: [], checks: [] });
    }
    return json(route, { error: { code: 'RESOURCE_NOT_FOUND', message: pathname } }, 404);
  });

  return state;
}

test.describe('Orchestrail V2 真实 AI 执行器契约 E2E（进度卡、预算熔断、异常恢复、6 项探针与双视口 A11y）', () => {
  test('AI 透明进度卡、独立审查隔离、脱敏防密钥泄露、软/硬预算与红线负向断言', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installRealAiMock(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-2048');

    await expect(page.getByTestId('ai-execution-progress-card')).toBeVisible();
    await expect(page.getByTestId('ai-driver-mode-badge')).toContainText('OpenAI 兼容 API');
    await expect(page.getByTestId('ai-model-id-chip')).toContainText('gpt-4.1');
    await expect(page.getByTestId('ai-budget-progressbar')).toHaveAttribute('role', 'progressbar');

    // 脱敏防泄露：整页文本与 HTML 绝不含模拟密钥或原始提示词
    const bodyText = await page.locator('body').innerText();
    expect(bodyText).not.toContain('sk-e2e-trace-secret-12345');
    expect(bodyText).not.toContain('e2eSecretTok');
    expect(bodyText).not.toContain('RAW_PROMPT_MUST_NOT_APPEAR');
    expect(bodyText).toContain('[已脱敏]');

    // V2-019 / D4 / V2-4 负向红线断言：零自动合并、零降级按钮、零 V2-4 后移项
    expect(await page.getByRole('button', { name: /自动合并|强制通过|降级为模拟/ }).count()).toBe(0);
    for (const forbidden of ['刷新外部摘要', '取消中重做草稿', '沿用旧改动']) {
      expect(bodyText).not.toContain(forbidden);
    }

    // 切换至「变更与验证」查看独立审查异构模型隔离标识
    await page.locator('[data-task-tab="verify"]').click();
    await expect(page.getByTestId('review-isolation-badge')).toContainText('异构模型独立会话');

    // 软预算超限暂停态 -> 展示未扣修复次数并可显式确认继续
    state.phase = 'AI_SOFT_BUDGET_PAUSED';
    state.budgetStatus = 'SOFT_LIMIT_PAUSED';
    state.spentUsd = '1.1200';
    state.availableActions = ['RETRY', 'CANCEL'];
    await page.goto('/?view=task&task=TASK-2048');
    await expect(page.getByTestId('ai-soft-budget-banner')).toBeVisible();
    await expect(page.getByTestId('ai-fix-round-accounting-badge')).toContainText('未扣除 3 轮自动修复次数');
    await page.getByTestId('ai-soft-budget-continue-btn').click();
    expect(state.operationsSubmitted.some((op) => op.action === 'RETRY')).toBe(true);

    // 硬预算上限熔断态 -> 深红 alert 且零 AI 重试按钮
    state.phase = 'AI_BUDGET_HARD_LIMIT_BLOCKED';
    state.budgetStatus = 'HARD_LIMIT_EXCEEDED';
    state.spentUsd = '3.0500';
    state.availableActions = ['HANDOVER_REQUEST', 'CLOSE_FAILED', 'CANCEL'];
    state.lastAiError = {
      code: 'AI_BUDGET_HARD_LIMIT_EXCEEDED',
      message: '累计花费超出硬预算',
      retryable: false,
      counts_against_fix_limit: false,
    };
    await page.goto('/?view=task&task=TASK-2048');
    await expect(page.getByTestId('ai-hard-budget-banner')).toHaveAttribute('role', 'alert');
    expect(await page.getByTestId('ai-recovery-retry-btn').count()).toBe(0);

    // V2-056 红线核验：CANCELLING 纯进度展示态严禁出现重做草稿输入
    state.cancellingRun = true;
    await page.goto('/?view=task&task=TASK-2048');
    await page.locator('[data-task-tab="verify"]').click();
    await expect(page.getByTestId('exec-state-cancelling')).toBeVisible();
    expect(await page.getByTestId('exec-redo-notes-input').count()).toBe(0);

    expect(errors).toEqual([]);
  });

  test('双视口（1440×900 & 390×844）零横向溢出、键盘 A11y 与管理中心 6 项就绪度含旧 5 项兼容', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installRealAiMock(page, {
      role: 'ops',
      phase: 'AI_RETRYABLE_BLOCKED',
      availableActions: ['RETRY', 'HANDOVER_REQUEST', 'CANCEL'],
      lastAiError: {
        code: 'AI_OUTPUT_SCHEMA_INVALID',
        message: '输出缺少必需字段',
        retryable: true,
        counts_against_fix_limit: false,
        validation_errors: ['缺少 A1 测试步骤'],
      },
    });

    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=task&task=TASK-2048');
      await expect(page.getByTestId('ai-error-recovery-banner')).toBeVisible();
      await assertNoHorizontalOverflow(page, `${vp.name} task-ai`);

      // 键盘 A11y：展开校验失配摘要
      const toggleBtn = page.getByTestId('toggle-schema-errors-btn');
      await toggleBtn.focus();
      await page.keyboard.press('Enter');
      await expect(page.getByTestId('ai-schema-validation-errors')).toBeVisible();

      // 管理中心 6 项探针零横向溢出与防 API Key 泄露
      await page.goto('/?view=admin');
      await page.locator('[data-capability-tab="infra"]').click();
      await expect(page.getByTestId('infra-probe-row-ai_executor')).toBeVisible();
      await expect(page.getByTestId('infra-probe-status-ai_executor')).toHaveAttribute('data-status', 'READY');
      await assertNoHorizontalOverflow(page, `${vp.name} admin-6-probes`);

      const adminText = await page.locator('body').innerText();
      expect(adminText).not.toContain('sk-e2e-probe-secret-7777');
      expect(adminText).not.toContain('sk-ant-e2e-never-leak-9999');
    }

    // 旧 5 项探针响应兼容（不崩、不报红错）
    state.legacyFiveProbes = true;
    await page.getByTestId('infra-readiness-refresh-btn').click();
    await expect(page.getByTestId('infra-probe-status-ai_executor')).toHaveAttribute('data-status', 'NOT_CONFIGURED');
    await expect(page.getByTestId('global-error-banner')).toHaveCount(0);

    expect(errors).toEqual([]);
  });
});

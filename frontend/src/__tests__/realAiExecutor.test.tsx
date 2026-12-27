import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { sanitizeTraceSteps } from '../api/aiTypes';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { ApiError, normalizeApiError } from '../api/errors';
import { sanitizeInfraReadinessPayload } from '../api/infraReadiness';
import type { TaskDetailCore, TaskRevisionDetail } from '../api/types';
import type { ExecutionView, ReviewRecord } from '../api/wave2Types';
import { AdminInfraReadinessPanel } from '../components/AdminInfraReadinessPanel';
import { AIExecutionProgressCard } from '../components/AIExecutionProgressCard';
import { IndependentReviewPanel } from '../components/IndependentReviewPanel';
import { TaskEventStream } from '../sse/taskEventStream';

const baseTask: TaskDetailCore = {
  id: 'TASK-2048',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '双仓订单状态更新与页面展示闭环',
  external_source: 'JIRA-2048',
  stage_label: '受控改码中',
  state_version: 11,
  can_decide: true,
  readonly_workspace_only: false,
  active_run_id: 'RUN-2048-1',
};

const baseRevision: TaskRevisionDetail = {
  id: 'REV-2048-1',
  revision_no: 1,
  goal: '将订单状态从 pending 更新为 paid',
  pinned_policy_release_id: 'policy-v2.4',
  delivery_mode: 'REAL',
  fix_rounds_used: 1,
  fix_rounds_limit: 3,
  acceptance_criteria: [{ id: 'A1', title: '接口返回 paid', status: 'NOT_RUN' }],
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

describe('Real AI Executor — 透明进度卡三驱动形态、独立审查隔离与脱敏清洗', () => {
  it.each([
    ['deterministic', '确定性离线执行器（deterministic）', 'deterministic-v1'],
    ['openai_compat', 'OpenAI 兼容 API（openai_compat）', 'gpt-4.1'],
    ['cli_agent', '受控 CLI Agent（cli_agent）', 'codex-cli-sandbox'],
  ] as const)('renders driver mode %s with role profile, model id, and sanitized trace steps', async (mode, expectedLabel, modelId) => {
    const execution: ExecutionView = {
      run_id: 'RUN-2048-1',
      stage: 'DEVELOP',
      phase: 'DEVELOP',
      state_version: 11,
      available_actions: ['PAUSE', 'CANCEL'],
      confirmed_repos: ['order-api', 'shop-web'],
      writable_repos: ['order-api', 'shop-web'],
      executor_mode: mode,
      role_profile: 'CODER',
      model_id: modelId,
      token_usage: { prompt_tokens: 8420, completion_tokens: 4060, total_tokens: 12480, cached_tokens: 1200 },
      cost_usd: '0.0425',
      cost_estimated: mode === 'cli_agent',
      sanitized_trace_steps: [
        {
          step_no: 1,
          role_profile: 'PLANNER',
          executor_mode: mode,
          model_id: modelId,
          action: 'GENERATE_PLAN',
          status: 'SUCCEEDED',
          summary: '只读规划完成：覆盖 A1',
          duration_ms: 1200,
          occurred_at: '2026-12-27T06:20:00Z',
        },
        {
          step_no: 2,
          role_profile: 'CODER',
          executor_mode: mode,
          model_id: modelId,
          action: 'GENERATE_PATCH',
          status: 'RUNNING',
          summary: '调用密钥 sk-test-secret-99887766 与 Bearer eyJhbGciOiSecretToken 与 evidence-quarantine/raw/1.png 已清洗',
          duration_ms: null,
          occurred_at: '2026-12-27T06:21:00Z',
        },
      ],
      ai_budget: {
        spent_usd: '0.0425',
        soft_limit_usd: '1.0000',
        hard_limit_usd: '3.0000',
        override_extra_usd: '0.0000',
        projected_next_usd: '0.0300',
        cost_estimated: mode === 'cli_agent',
        status: 'OK',
      },
      last_ai_error: null,
    };

    const { unmount } = render(
      <AIExecutionProgressCard
        task={baseTask}
        revision={baseRevision}
        execution={execution}
        runs={[]}
        plans={[]}
        reviews={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );

    expect(screen.getByTestId('ai-driver-mode-badge')).toHaveTextContent(expectedLabel);
    expect(screen.getByTestId('ai-model-id-chip')).toHaveTextContent(modelId);
    expect(screen.getByTestId('ai-role-profile-badge')).toHaveTextContent('Coder · 受控改码');
    expect(screen.getByTestId('ai-token-metrics')).toHaveTextContent('8,420');
    expect(screen.getByTestId('ai-token-metrics')).toHaveTextContent('4,060');
    expect(screen.getByTestId('ai-token-metrics')).toHaveTextContent('12,480 tok');
    if (mode === 'cli_agent') {
      expect(screen.getByTestId('ai-budget-cost-summary')).toHaveTextContent('（估算）');
    }
    if (mode === 'deterministic') {
      expect(screen.getByTestId('ai-deterministic-notice')).toHaveTextContent('确定性离线执行器');
    }

    // 脱敏防泄露：DOM 严禁出现 API Key、Bearer Token 或隔离原件地址
    const html = document.body.innerHTML;
    expect(html).not.toContain('sk-test-secret-99887766');
    expect(html).not.toContain('eyJhbGciOiSecretToken');
    expect(html).not.toContain('evidence-quarantine/raw/1.png');
    expect(screen.getByTestId('ai-trace-step-2')).toHaveTextContent('[已脱敏]');
    expect(screen.getByTestId('ai-trace-step-2')).toHaveTextContent('[隔离原件地址已隐藏]');
    unmount();
  });

  it('distinguishes heterogeneous vs homogeneous independent review isolation and hides cleanly on legacy payloads', () => {
    // 1. 旧后端无 AI 扩展字段时静默返回 null，不报错
    const { container, unmount: unmountEmpty } = render(
      <AIExecutionProgressCard
        task={baseTask}
        revision={baseRevision}
        execution={{
          run_id: 'RUN-LEGACY',
          stage: 'DEVELOP',
          state_version: 1,
          available_actions: [],
          confirmed_repos: [],
          writable_repos: [],
        }}
        runs={[]}
        plans={[]}
        reviews={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );
    expect(container.firstChild).toBeNull();
    unmountEmpty();

    // 2. 异构模型独立会话 vs 同模型独立会话
    const heteroReview: ReviewRecord = {
      review_id: 'REV-AI-1',
      reviewer_profile: 'INDEPENDENT_REVIEWER',
      reviewed_commits_map: { 'order-api': 'a1b2c3d' },
      covers_manual_changes: true,
      verdict: 'PASS',
      blocking_issues: [],
      advisory_notes: [],
      objections: [],
      executor_mode: 'openai_compat',
      role_profile: 'INDEPENDENT_REVIEWER',
      model_id: 'claude-sonnet-4-5',
      heterogeneous_model: true,
      isolated_session_id: 'sess-iso-8841',
      token_usage: { prompt_tokens: 3000, completion_tokens: 1120, total_tokens: 4120 },
      cost_usd: '0.0180',
    };

    const { rerender } = render(
      <IndependentReviewPanel
        task={baseTask}
        reviews={[heteroReview]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onSubmitObjections={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('review-isolation-badge')).toHaveTextContent('异构模型独立会话');
    expect(screen.getByTestId('review-isolation-badge')).toHaveAttribute('data-isolation-kind', 'heterogeneous');
    expect(screen.getByTestId('review-model-chip')).toHaveTextContent('claude-sonnet-4-5');

    rerender(
      <IndependentReviewPanel
        task={baseTask}
        reviews={[{ ...heteroReview, model_id: 'gpt-4.1', heterogeneous_model: false }]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onSubmitObjections={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('review-isolation-badge')).toHaveTextContent('同模型独立会话');
    expect(screen.getByTestId('review-isolation-badge')).toHaveAttribute('data-isolation-kind', 'homogeneous');

    // 白名单清洗物理丢弃非白名单字段（raw_prompt / api_key / quarantine_body），且不误伤 task- / disk- 等普通单词
    const cleaned = sanitizeTraceSteps([
      {
        step_no: 1,
        role_profile: 'CODER',
        executor_mode: 'openai_compat',
        model_id: 'gpt-4.1',
        action: 'GENERATE_PATCH',
        status: 'SUCCEEDED',
        summary: 'task-master-shell 正常词保留，x-api-key: sk-ant-topsecret12345 补丁完成',
        duration_ms: 420,
        occurred_at: '2026-12-27T06:20:00Z',
        raw_prompt: 'NEVER_KEEP_PROMPT',
        api_key: 'sk-never-keep-key-9999',
        quarantine_body: 'SENSITIVE_QUARANTINE_RAW',
      },
    ]);
    expect(cleaned).toHaveLength(1);
    const serialized = JSON.stringify(cleaned);
    expect(serialized).toContain('task-master-shell');
    expect(serialized).not.toContain('NEVER_KEEP_PROMPT');
    expect(serialized).not.toContain('sk-never-keep-key-9999');
    expect(serialized).not.toContain('sk-ant-topsecret12345');
    expect(serialized).not.toContain('SENSITIVE_QUARANTINE_RAW');
  });
});

describe('Real AI Executor — 软/硬预算三态消耗条与 AI 语义错误恢复引导', () => {
  it.each([
    [503, 'AI_PROVIDER_UNAVAILABLE', true, false],
    [429, 'AI_PROVIDER_RATE_LIMITED', true, false],
    [422, 'AI_OUTPUT_SCHEMA_INVALID', true, false],
    [422, 'AI_BUDGET_HARD_LIMIT_EXCEEDED', false, false],
    [409, 'AI_FENCE_REJECTED', false, false],
    [428, 'SOFT_BUDGET_APPROVAL_REQUIRED', false, false],
  ])('maps HTTP %i %s strictly by error.code (retryable=%s, countsAgainstFix=%s) and redacts secrets', (status, code, retryable, countsFix) => {
    const err = normalizeApiError(status, {
      error: {
        code,
        message: `upstream error sk-test-leak-12345678 for ${code}`,
        retryable,
        operation_id: `op-${code}`,
        details: { counts_against_fix_limit: countsFix },
      },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe(code);
    expect(err.retryable).toBe(retryable);
    expect(err.countsAgainstFixLimit).toBe(countsFix);
    expect(err.userMessage).not.toContain('sk-test-leak-12345678');
    expect(err.userMessage).toContain('[已脱敏]');
    expect(err.guidance).toContain('未扣除 3 轮自动修复次数');
  });

  it('renders soft budget pause -> explicit continue, hard budget circuit-breaker (zero AI retry), and schema/rate-limit recovery cards', async () => {
    const user = userEvent.setup();
    const onOp = vi.fn().mockResolvedValue(undefined);
    const onHandover = vi.fn();

    // 1. 软预算超限放行后等待本人显式确认继续
    const { rerender } = render(
      <AIExecutionProgressCard
        task={baseTask}
        revision={baseRevision}
        execution={{
          run_id: 'RUN-2048-1',
          stage: 'DEVELOP',
          phase: 'AI_SOFT_BUDGET_PAUSED',
          state_version: 11,
          available_actions: ['RETRY', 'CANCEL'],
          confirmed_repos: ['order-api'],
          writable_repos: ['order-api'],
          executor_mode: 'openai_compat',
          role_profile: 'CODER',
          model_id: 'gpt-4.1',
          ai_budget: {
            spent_usd: '1.0800',
            soft_limit_usd: '1.0000',
            hard_limit_usd: '3.0000',
            override_extra_usd: '0.5000',
            projected_next_usd: '0.1200',
            status: 'SOFT_LIMIT_PAUSED',
          },
        }}
        runs={[]}
        plans={[]}
        reviews={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
        onNavigateToHandover={onHandover}
      />,
    );

    expect(screen.getByTestId('ai-budget-bar')).toHaveAttribute('data-budget-tone', 'warn');
    expect(screen.getByTestId('ai-soft-budget-banner')).toBeInTheDocument();
    expect(screen.getByTestId('ai-fix-round-accounting-badge')).toHaveTextContent('未扣除 3 轮自动修复次数（当前已用 1/3）');
    await user.click(screen.getByTestId('ai-soft-budget-continue-btn'));
    expect(onOp).toHaveBeenCalledWith({ expected_state_version: 11, action: 'RETRY' });

    // 2. 硬预算熔断（不可绕过，严禁渲染任何 AI 重试按钮）
    rerender(
      <AIExecutionProgressCard
        task={baseTask}
        revision={baseRevision}
        execution={{
          run_id: 'RUN-2048-1',
          stage: 'DEVELOP',
          phase: 'AI_BUDGET_HARD_LIMIT_BLOCKED',
          state_version: 12,
          available_actions: ['HANDOVER_REQUEST', 'CLOSE_FAILED', 'CANCEL'],
          confirmed_repos: ['order-api'],
          writable_repos: ['order-api'],
          executor_mode: 'openai_compat',
          role_profile: 'CODER',
          model_id: 'gpt-4.1',
          ai_budget: {
            spent_usd: '3.0500',
            soft_limit_usd: '1.0000',
            hard_limit_usd: '3.0000',
            status: 'HARD_LIMIT_EXCEEDED',
          },
          last_ai_error: {
            code: 'AI_BUDGET_HARD_LIMIT_EXCEEDED',
            message: '已达硬预算上限',
            retryable: false,
            counts_against_fix_limit: false,
          },
        }}
        runs={[]}
        plans={[]}
        reviews={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
        onNavigateToHandover={onHandover}
      />,
    );

    expect(screen.getByTestId('ai-budget-bar')).toHaveAttribute('data-budget-tone', 'danger');
    expect(screen.getByTestId('ai-hard-budget-banner')).toHaveAttribute('role', 'alert');
    expect(screen.queryByTestId('ai-recovery-retry-btn')).toBeNull();
    expect(screen.queryByRole('button', { name: /原地重试|重新生成|绕过硬预算/ })).toBeNull();
    await user.click(screen.getByTestId('ai-hard-budget-handover-btn'));
    expect(onHandover).toHaveBeenCalledTimes(1);

    // 3. Schema 校验失败引导卡（展开失配摘要 + 断线硬锁止重试按钮）
    rerender(
      <AIExecutionProgressCard
        task={baseTask}
        revision={baseRevision}
        execution={{
          run_id: 'RUN-2048-1',
          stage: 'PLANNING',
          phase: 'AI_RETRYABLE_BLOCKED',
          state_version: 13,
          available_actions: ['RETRY', 'CANCEL'],
          confirmed_repos: ['order-api'],
          writable_repos: ['order-api'],
          executor_mode: 'openai_compat',
          role_profile: 'PLANNER',
          model_id: 'gpt-4.1',
          last_ai_error: {
            code: 'AI_OUTPUT_SCHEMA_INVALID',
            message: '结构化方案校验失败',
            retryable: true,
            counts_against_fix_limit: false,
            validation_errors: ['缺少验收条件 A2 对应测试用例'],
          },
        }}
        runs={[]}
        plans={[]}
        reviews={[]}
        connectionLocked={true}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );

    expect(screen.getByTestId('ai-error-recovery-banner')).toHaveAttribute('data-error-code', 'AI_OUTPUT_SCHEMA_INVALID');
    expect(screen.getByTestId('ai-recovery-retry-btn')).toBeDisabled();
    await user.click(screen.getByTestId('toggle-schema-errors-btn'));
    expect(screen.getByTestId('ai-schema-validation-errors')).toHaveTextContent('缺少验收条件 A2 对应测试用例');
  });
});

describe('Real AI Executor — 增量 AI SSE 帧去重、不覆盖数字游标与 6 项基础设施探针', () => {
  it('dispatches ai_execution_updated / ai_step_updated / ai_budget_updated without mutating numeric Last-Event-ID and coalesces read-only refresh', async () => {
    const encoder = new TextEncoder();
    let ctrl!: ReadableStreamDefaultController<Uint8Array>;
    const streamBody = new ReadableStream<Uint8Array>({
      start(c) {
        ctrl = c;
      },
    });
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(streamBody, { status: 200, headers: { 'content-type': 'text/event-stream' } }),
    );
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const onAi = vi.fn();

    const sse = new TaskEventStream({
      taskId: 'TASK-2048',
      authClient: auth,
      fetchImpl: fetchMock,
      initialLastEventId: '28',
      onAIExecutionUpdated: onAi,
    });
    sse.start();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    ctrl.enqueue(
      encoder.encode(
        'id: ai-2048-1-2\nevent: ai_execution_updated\ndata: {"task_id":"TASK-2048","run_id":"RUN-2048-1","phase":"DEVELOP","executor_mode":"openai_compat","role_profile":"CODER","status":"RUNNING","step_no":2,"state_version":11}\n\n' +
          'id: ai-step-3\nevent: ai_step_updated\ndata: {"task_id":"TASK-2048","step_no":3,"status":"SUCCEEDED"}\n\n' +
          'id: ai-budget-4\nevent: ai_budget_updated\ndata: {"task_id":"TASK-2048","status":"SOFT_WARN"}\n\n',
      ),
    );
    await act(async () => {
      await Promise.resolve();
    });

    expect(onAi).toHaveBeenCalledTimes(3);
    expect(onAi).toHaveBeenNthCalledWith(
      1,
      expect.objectContaining({ task_id: 'TASK-2048', executor_mode: 'openai_compat', step_no: 2 }),
      'ai-2048-1-2',
      'ai_execution_updated',
    );
    expect(sse.getLastEventId()).toBe('28');
    sse.close();
  });

  it('deduplicates repeated ai_execution_updated eventId in App subscription and never replays writes', async () => {
    let executionFetchCount = 0;
    let writeFetchCount = 0;
    let streamOpts!: ConstructorParameters<typeof TaskEventStream>[0];

    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method && init.method !== 'GET') writeFetchCount += 1;
      if (url === '/v2/me') {
        return jsonResponse({
          user: { id: 'wang', name: '王工', dept: '订单组' },
          roles: ['DEVELOPER'],
          capabilities: {
            can_create_task: true,
            can_manage_project_policy: false,
            can_trigger_emergency_halt: false,
            can_verify_ops_safe_stop: false,
            can_review_quarantine: false,
            can_view_audit_logs: false,
          },
          milestone: 'V2-3',
        });
      }
      if (url === '/v2/health') {
        return jsonResponse({
          status: 'ok',
          milestone: 'V2-3',
          mode: 'dev',
          git_delivery_integration: 'builtin',
          external_mcp_required: false,
          ai_executor_mode: 'openai_compat',
        });
      }
      if (url.startsWith('/v2/tasks/TASK-2048/execution')) {
        executionFetchCount += 1;
        return jsonResponse({
          run_id: 'RUN-2048-1',
          stage: 'DEVELOP',
          phase: 'DEVELOP',
          state_version: 11,
          available_actions: ['PAUSE'],
          confirmed_repos: ['order-api'],
          writable_repos: ['order-api'],
          executor_mode: 'openai_compat',
          role_profile: 'CODER',
          model_id: 'gpt-4.1',
        });
      }
      if (url.startsWith('/v2/tasks/TASK-2048/test-reports')) {
        return jsonResponse({ fix_rounds_used: 0, fix_rounds_limit: 3, rounds: [] });
      }
      if (url.startsWith('/v2/tasks/TASK-2048/reviews')) return jsonResponse([]);
      if (url.startsWith('/v2/tasks/TASK-2048/timeline')) return jsonResponse({ task_id: 'TASK-2048', events: [] });
      if (url.startsWith('/v2/tasks/TASK-2048')) {
        return jsonResponse({
          task: baseTask,
          revision: baseRevision,
          runs: [{ id: 'RUN-2048-1', run_no: 1, node_id: 'n1', status: 'RUNNING', attempt_fence_token: 1, summary: '改码', executor_mode: 'openai_compat', model_id: 'gpt-4.1' }],
          open_decisions: [],
          artifacts: [],
          delivery_repositories: [],
          available_actions: ['AI_EXECUTION'],
        });
      }
      if (url.startsWith('/v2/tasks')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单组' }, tasks: [] });
      if (url.startsWith('/v2/inbox')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单组' }, items: [] });
      if (url.startsWith('/v2/deliveries')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单组' }, repositories: [] });
      if (url.startsWith('/v2/projects/')) {
        return jsonResponse({ project_id: 'mall-core', name: '核心商城', policy_version: 'v2.4', readiness_status: 'READY', repositories: [], checks: [] });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    render(
      <App
        authClient={authClient}
        apiClient={apiClient}
        initialView="task"
        initialTaskId="TASK-2048"
        createEventStream={(opts) => {
          streamOpts = opts;
          return {
            start: () => opts.onStatusChange?.('connected', { attempt: 0 }),
            close: vi.fn(),
            reconnectNow: vi.fn(),
            getLastEventId: () => '28',
          } as unknown as TaskEventStream;
        }}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('ai-execution-progress-card')).toBeInTheDocument());
    const before = executionFetchCount;

    act(() => {
      streamOpts.onAIExecutionUpdated?.({ task_id: 'TASK-2048', step_no: 2 }, 'ai-dup-1', 'ai_execution_updated');
      streamOpts.onAIExecutionUpdated?.({ task_id: 'TASK-2048', step_no: 2 }, 'ai-dup-1', 'ai_execution_updated');
    });

    await waitFor(() => expect(executionFetchCount).toBe(before + 1));
    expect(writeFetchCount).toBe(0);
  });

  it('renders 6th ai_executor infra readiness probe without leaking API keys and stays compatible with legacy 5-probe responses', async () => {
    let legacyMode = false;
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/admin/infra-readiness') {
        const components: Record<string, unknown> = {
          gitlab: { status: 'READY', mode: 'SANDBOX', summary: '就绪' },
          docker: { status: 'READY', mode: 'LOOPBACK', summary: '就绪' },
          minio: { status: 'READY', mode: 'DIRECTORY', summary: '就绪' },
          temporal: { status: 'READY', mode: 'LOCAL', summary: '就绪' },
          oidc: { status: 'READY', mode: 'SANDBOX', summary: '就绪' },
        };
        if (!legacyMode) {
          components.ai_executor = {
            status: 'READY',
            mode: 'OPENAI_COMPAT',
            checked_at: '2026-12-27T06:30:00Z',
            summary: '只读核验通过 · planner=gpt-4.1 / reviewer=claude-sonnet-4-5 · key=sk-live-secret99999',
            api_key: 'sk-ant-never-render-88888',
          };
        }
        return jsonResponse({ overall_status: 'READY', mode: 'PILOT', checked_at: '2026-12-27T06:30:00Z', components });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    render(<AdminInfraReadinessPanel canViewInfraReadiness apiClient={apiClient} />);
    await waitFor(() => expect(screen.getByTestId('infra-probe-row-ai_executor')).toBeInTheDocument());
    expect(screen.getByTestId('infra-probe-status-ai_executor')).toHaveAttribute('data-status', 'READY');
    expect(screen.getByTestId('infra-probe-row-ai_executor')).toHaveTextContent('OPENAI_COMPAT');
    expect(document.body.innerHTML).not.toContain('sk-live-secret99999');
    expect(document.body.innerHTML).not.toContain('sk-ant-never-render-88888');

    // 旧后端仅返回 5 项探针：平滑降级为 NOT_CONFIGURED，零报错
    legacyMode = true;
    await userEvent.click(screen.getByTestId('infra-readiness-refresh-btn'));
    await waitFor(() =>
      expect(screen.getByTestId('infra-probe-status-ai_executor')).toHaveAttribute('data-status', 'NOT_CONFIGURED'),
    );
    expect(screen.getByTestId('infra-probe-row-ai_executor')).toHaveTextContent('当前控制面未上报 AI 执行器探针');

    const legacyParsed = sanitizeInfraReadinessPayload({ components: { gitlab: { status: 'READY', mode: 'REAL', summary: 'ok' } } });
    expect(legacyParsed.components.map((c) => c.key)).toEqual([
      'gitlab',
      'docker',
      'minio',
      'temporal',
      'oidc',
      'ai_executor',
    ]);
  });
});

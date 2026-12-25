import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import type { TaskDetailResponse, TaskListResponse, TimelineResponse } from '../api/types';
import { TaskEventStream } from '../sse/taskEventStream';

interface StreamControllerHandle {
  push: (text: string) => void;
  close: () => void;
  error: (err: Error) => void;
}

function createControlledSseResponse(): {
  response: Response;
  handle: StreamControllerHandle;
} {
  const encoder = new TextEncoder();
  let streamCtrl!: ReadableStreamDefaultController<Uint8Array>;
  const stream = new ReadableStream<Uint8Array>({
    start(ctrl) {
      streamCtrl = ctrl;
    },
  });

  const response = new Response(stream, {
    status: 200,
    headers: { 'content-type': 'text/event-stream' },
  });

  return {
    response,
    handle: {
      push: (text: string) => streamCtrl.enqueue(encoder.encode(text)),
      close: () => streamCtrl.close(),
      error: (err: Error) => streamCtrl.error(err),
    },
  };
}

const WANG_TASK_DETAIL: TaskDetailResponse = {
  task: {
    id: 'TASK-1024',
    project_id: 'mall-core',
    owner_user_id: 'wang',
    owner_name: '王工',
    title: '订单列表按完整订单号精确查询',
    external_source: 'JIRA-4812',
    stage_label: '待确认整单交付',
    state_version: 8,
    can_decide: true,
    readonly_workspace_only: true,
  },
  revision: {
    id: 'REV-1024-1',
    revision_no: 1,
    goal: '精确匹配订单号',
    pinned_policy_release_id: 'policy-v2.4',
    fix_rounds_used: 1,
    fix_rounds_limit: 3,
    acceptance_criteria: [
      { id: 'A1', title: '精确返回订单', status: 'PASS', evidence: '通过' },
    ],
  },
  runs: [
    {
      id: 'RUN-1024-2',
      run_no: 2,
      node_id: 'runner-sh-02',
      status: 'RUNNING',
      attempt_fence_token: 3,
      summary: '复测通过',
    },
  ],
  open_decisions: [
    {
      id: 'DEC-1024-DELIVER',
      decision_type: 'DELIVERY_CONFIRM',
      title: '一次确认整单交付两个仓库',
      todo_version: 2,
      binding_hash: 'sha256:a31f02c',
    },
  ],
  artifacts: [
    {
      id: 'ART-1024-PASS-2',
      run_id: 'RUN-1024-2',
      kind: 'TEST_REPORT',
      title: '修复后全量复测报告',
      tested_commits_hash: 'a31f02c+87ca410',
      sanitization_status: 'CLEAN',
      visible_in_normal_view: true,
      summary: '仅王工可见的受控测试证据正文',
    },
  ],
  delivery_repositories: [
    {
      repo_key: 'shop-web',
      mode: 'REAL',
      action_kind: 'CREATE_MR',
      tested_commit: 'a31f02c',
      target_branch: 'main',
      mr_ref: null,
      repo_status: 'PENDING',
      merge_state: 'NOT_DELIVERED',
      summary: '前端查询改造',
    },
  ],
};

const LI_TASK_DETAIL: TaskDetailResponse = {
  task: {
    id: 'TASK-1025',
    project_id: 'mall-core',
    owner_user_id: 'li',
    owner_name: '李工',
    title: '导出当前筛选结果（订单列表 CSV）',
    external_source: 'JIRA-4812（拆单）',
    stage_label: '待用户验收',
    state_version: 4,
    can_decide: true,
    readonly_workspace_only: true,
  },
  revision: {
    id: 'REV-1025-1',
    revision_no: 1,
    goal: '仅导出筛选命中订单',
    pinned_policy_release_id: 'policy-v2.4',
    fix_rounds_used: 0,
    fix_rounds_limit: 3,
    acceptance_criteria: [
      { id: 'A1', title: '仅导出筛选行', status: 'PASS', evidence: '通过' },
    ],
  },
  runs: [],
  open_decisions: [],
  artifacts: [],
  delivery_repositories: [],
};

afterEach(() => {
  vi.useRealTimers();
});

describe('TaskEventStream — Last-Event-ID 续传、指数退避重连与撤权即停', () => {
  it('sends Last-Event-ID on exponential backoff reconnect and stops permanently on permission_invalidated', async () => {
    vi.useFakeTimers();

    const first = createControlledSseResponse();
    const second = createControlledSseResponse();
    const receivedHeaders: Array<Record<string, string>> = [];

    let callCount = 0;
    const fetchMock = vi.fn().mockImplementation(async (_url: string, init?: RequestInit) => {
      receivedHeaders.push((init?.headers ?? {}) as Record<string, string>);
      callCount += 1;
      if (callCount === 1) return first.response;
      if (callCount === 2) throw new Error('network down');
      return second.response;
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock, defaultSandboxActorId: 'wang' });
    const statuses: Array<{ status: string; nextRetryMs?: number }> = [];
    const invalidated = vi.fn();
    const timelineEvents = vi.fn();
    const todoUpdated = vi.fn();

    const stream = new TaskEventStream({
      taskId: 'TASK-1024',
      authClient: auth,
      fetchImpl: fetchMock,
      baseRetryDelayMs: 1000,
      maxRetryDelayMs: 8000,
      jitterRatio: 0,
      onStatusChange: (status, meta) => statuses.push({ status, nextRetryMs: meta.nextRetryMs }),
      onTimelineEvent: timelineEvents,
      onTodoUpdated: todoUpdated,
      onPermissionInvalidated: invalidated,
    });

    stream.start();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    // 推送 sequence=2 事件 + todo_updated（非数字 id 不应覆盖 Last-Event-ID 游标）
    first.handle.push(
      'id: 2\nevent: timeline_event\ndata: {"task_id":"TASK-1024","run_id":"RUN-1024-2","task_sequence":2,"tag":"复测","title":"A3 复测通过"}\n\n' +
        'id: todo-9\nevent: todo_updated\ndata: {"task_id":"TASK-1024","decision_id":"DEC-1024-DELIVER","state_version":9,"todo_version":3,"action":"REFRESH_REQUIRED"}\n\n',
    );
    await act(async () => {
      await Promise.resolve();
    });
    expect(timelineEvents).toHaveBeenCalledTimes(1);
    expect(todoUpdated).toHaveBeenCalledWith(
      expect.objectContaining({
        task_id: 'TASK-1024',
        state_version: 9,
        todo_version: 3,
      }),
      'todo-9',
    );
    expect(stream.getLastEventId()).toBe('2');

    // 断开第一条连接 -> 触发第 1 次指数退避 (1000ms)
    first.handle.close();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(statuses.some((s) => s.status === 'reconnecting' && s.nextRetryMs === 1000)).toBe(true);

    // 1000ms 后重连（第 2 次 fetch 抛网络错误 -> 触发第 2 次指数退避 2000ms）
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(receivedHeaders[1]?.['Last-Event-ID']).toBe('2');
    expect(statuses.some((s) => s.status === 'reconnecting' && s.nextRetryMs === 2000)).toBe(true);

    // 2000ms 后重连成功，携带 Last-Event-ID: 2
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2000);
    });
    expect(callCount).toBe(3);
    expect(receivedHeaders[2]?.['Last-Event-ID']).toBe('2');

    // 收到 permission_invalidated -> 立即回调且不再重试
    second.handle.push(
      'id: invalidation\nevent: permission_invalidated\ndata: {"type":"PERMISSION_INVALIDATED","task_id":"TASK-1024","reason_code":"PERMISSION_REVOKED"}\n\n',
    );
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(invalidated).toHaveBeenCalledWith(
      expect.objectContaining({
        task_id: 'TASK-1024',
        reason_code: 'PERMISSION_REVOKED',
      }),
    );

    // 继续推进时间，确认绝不会再次重试拉取
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(callCount).toBe(3);
  });

  it('triggers revocation immediately and never retries when SSE endpoint returns HTTP 403', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({ detail: { code: 'PERMISSION_REVOKED', message: '权限已撤回' } }),
        { status: 403, headers: { 'content-type': 'application/json' } },
      ),
    );
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const invalidated = vi.fn();

    const stream = new TaskEventStream({
      taskId: 'TASK-1024',
      authClient: auth,
      fetchImpl: fetchMock,
      onPermissionInvalidated: invalidated,
    });
    stream.start();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });

    expect(invalidated).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe('WorkspaceProvider + App — 撤权即时清空、断线禁提交与双人切换隔离', () => {
  function createMockEnvironment() {
    let wangRevoked = false;
    let delayNextTaskDetail: (() => void) | null = null;
    let holdNextTaskDetail = false;
    const activeStreams: StreamControllerHandle[] = [];

    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      const actor = headers['X-Actor-Id'] ?? 'wang';

      if (url === '/v2/me') {
        return new Response('Not Found', { status: 404 });
      }
      if (url === '/v2/health') {
        return new Response(
          JSON.stringify({
            status: 'ok',
            milestone: 'V2-1',
            mode: 'READ_ONLY_WORKSPACE',
            git_delivery_integration: 'BUILTIN_CONTROLLED_GIT_AND_GITLAB_API',
            external_mcp_required: false,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === '/v2/inbox') {
        const items =
          actor === 'wang' && !wangRevoked
            ? [
                {
                  decision_id: 'DEC-1024-DELIVER',
                  task_id: 'TASK-1024',
                  task_title: WANG_TASK_DETAIL.task.title,
                  revision_id: 'REV-1024-1',
                  run_id: 'RUN-1024-2',
                  decision_type: 'DELIVERY_CONFIRM',
                  title: '一次确认整单交付两个仓库',
                  todo_version: 2,
                  binding_hash: 'sha256:a31f02c',
                },
              ]
            : [];
        return new Response(JSON.stringify({ actor: { id: actor, name: actor === 'wang' ? '王工' : '李工', dept: '订单交易组' }, items }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url === '/v2/tasks') {
        const resp: TaskListResponse =
          actor === 'wang'
            ? {
                actor: { id: 'wang', name: '王工', dept: '订单交易组' },
                tasks: [
                  {
                    id: 'TASK-1024',
                    project_id: 'mall-core',
                    owner_user_id: 'wang',
                    owner_name: '王工',
                    title: wangRevoked ? '[权限已撤销 · 受限内容已隐藏]' : WANG_TASK_DETAIL.task.title,
                    external_source: wangRevoked ? '[已隐藏]' : 'JIRA-4812',
                    current_revision_id: 'REV-1024-1',
                    stage_label: wangRevoked ? '权限撤销 · 受阻' : '待确认整单交付',
                    state_version: 8,
                    runs_count: 2,
                    fix_rounds_used: 1,
                    fix_rounds_limit: 3,
                    access_revoked: wangRevoked,
                  },
                ],
              }
            : {
                actor: { id: 'li', name: '李工', dept: '订单交易组' },
                tasks: [
                  {
                    id: 'TASK-1025',
                    project_id: 'mall-core',
                    owner_user_id: 'li',
                    owner_name: '李工',
                    title: LI_TASK_DETAIL.task.title,
                    external_source: 'JIRA-4812（拆单）',
                    current_revision_id: 'REV-1025-1',
                    stage_label: '待用户验收',
                    state_version: 4,
                    runs_count: 1,
                    fix_rounds_used: 0,
                    fix_rounds_limit: 3,
                    access_revoked: false,
                  },
                ],
              };
        return new Response(JSON.stringify(resp), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url === '/v2/deliveries') {
        return new Response(
          JSON.stringify({
            actor: { id: actor, name: actor === 'wang' ? '王工' : '李工', dept: '订单交易组' },
            repositories: [],
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === '/v2/projects/mall-core/readiness') {
        return new Response(
          JSON.stringify({
            project_id: 'mall-core',
            name: '核心商城项目',
            policy_version: 'policy-v2.4',
            readiness_status: 'READY',
            repositories: [],
            checks: [],
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === '/v2/tasks/TASK-1024') {
        if (holdNextTaskDetail) {
          holdNextTaskDetail = false;
          await new Promise<void>((resolve) => {
            delayNextTaskDetail = resolve;
          });
        }
        if (actor !== 'wang' || wangRevoked) {
          return new Response(
            JSON.stringify({
              detail: {
                code: wangRevoked ? 'PERMISSION_REVOKED' : 'OWNER_ONLY_FORBIDDEN',
                message: wangRevoked ? 'order-api 权限已撤销' : '由王工独立负责',
              },
            }),
            { status: 403, headers: { 'content-type': 'application/json' } },
          );
        }
        return new Response(JSON.stringify(WANG_TASK_DETAIL), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url === '/v2/tasks/TASK-1025') {
        return new Response(JSON.stringify(LI_TASK_DETAIL), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url.includes('/timeline')) {
        const tl: TimelineResponse = {
          task_id: url.includes('1024') ? 'TASK-1024' : 'TASK-1025',
          events: [
            {
              id: 'EV-1',
              run_id: 'RUN-1024-2',
              task_sequence: 1,
              tag: '审查',
              title: '独立代码审查通过',
              detail: '详情',
              occurred_at: '10:28',
            },
          ],
        };
        return new Response(JSON.stringify(tl), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url.includes('/events')) {
        const controlled = createControlledSseResponse();
        activeStreams.push(controlled.handle);
        return controlled.response;
      }

      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock, defaultSandboxActorId: 'wang' });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    return {
      fetchMock,
      authClient,
      apiClient,
      activeStreams,
      setWangRevoked: (v: boolean) => {
        wangRevoked = v;
      },
      holdNextDetailFetch: () => {
        holdNextTaskDetail = true;
      },
      releaseDetailFetch: () => {
        delayNextTaskDetail?.();
        delayNextTaskDetail = null;
      },
    };
  }

  it('wipes all sensitive task DOM immediately upon SSE permission_invalidated', async () => {
    const env = createMockEnvironment();
    render(
      <App
        authClient={env.authClient}
        apiClient={env.apiClient}
        initialView="task"
        initialTaskId="TASK-1024"
        sseRetryBaseMs={50}
        createEventStream={(opts) => new TaskEventStream({ ...opts, fetchImpl: env.fetchMock })}
      />,
    );

    await screen.findByText('仅王工可见的受控测试证据正文');
    expect(env.activeStreams.length).toBeGreaterThanOrEqual(1);

    // 服务端推送 permission_invalidated
    act(() => {
      env.activeStreams[env.activeStreams.length - 1]!.push(
        'id: invalidation\nevent: permission_invalidated\ndata: {"type":"PERMISSION_INVALIDATED","task_id":"TASK-1024","reason_code":"PERMISSION_REVOKED"}\n\n',
      );
    });

    await screen.findByTestId('revoked-placeholder-view');
    expect(screen.queryByText('仅王工可见的受控测试证据正文')).not.toBeInTheDocument();
    expect(screen.queryByTestId('decision-card')).not.toBeInTheDocument();
  });

  it('locks submissions on SSE disconnect and unlocks only after reconnect AND authoritative re-fetch succeed', async () => {
    const env = createMockEnvironment();
    render(
      <App
        authClient={env.authClient}
        apiClient={env.apiClient}
        initialView="task"
        initialTaskId="TASK-1024"
        sseRetryBaseMs={40}
        createEventStream={(opts) => new TaskEventStream({ ...opts, fetchImpl: env.fetchMock })}
      />,
    );

    await screen.findByText('仅王工可见的受控测试证据正文');
    expect(screen.queryByTestId('sse-disconnect-banner')).not.toBeInTheDocument();

    // 冻结重连后的权威状态拉取，以便验证“仅重连但未完成权威同步前仍保持锁定”
    env.holdNextDetailFetch();
    act(() => {
      env.activeStreams[env.activeStreams.length - 1]!.close();
    });

    // 断线后立刻出现“连接已断开 · 待同步”并禁用决策按钮
    await screen.findByTestId('sse-disconnect-banner');
    expect(screen.getByTestId('sse-disconnect-banner')).toHaveTextContent('连接已断开 · 待同步');
    const primaryBtn = screen.getByRole('button', { name: '一次确认整单交付' });
    expect(primaryBtn).toBeDisabled();

    // 等待 SSE 自动重连建链成功，但因为权威 REST 重拉被挂起，保护态仍不得解除
    await waitFor(() => expect(env.activeStreams.length).toBeGreaterThanOrEqual(2));
    expect(screen.getByTestId('sse-disconnect-banner')).toBeInTheDocument();
    expect(primaryBtn).toBeDisabled();

    // 放行权威状态拉取后，断线横幅解除
    act(() => {
      env.releaseDetailFetch();
    });
    await waitFor(() => {
      expect(screen.queryByTestId('sse-disconnect-banner')).not.toBeInTheDocument();
    });
  });

  it('wipes previous user data completely when switching between Wang and Li', async () => {
    const user = userEvent.setup();
    const env = createMockEnvironment();
    render(
      <App
        authClient={env.authClient}
        apiClient={env.apiClient}
        initialView="workbench"
        sseRetryBaseMs={50}
        createEventStream={(opts) => new TaskEventStream({ ...opts, fetchImpl: env.fetchMock })}
      />,
    );

    await screen.findByText('王工的工作台');
    await screen.findByText('订单列表按完整订单号精确查询');

    await user.click(screen.getByRole('button', { name: '李工' }));

    await screen.findByText('李工的工作台');
    await screen.findByText('导出当前筛选结果（订单列表 CSV）');
    expect(screen.queryByText('订单列表按完整订单号精确查询')).not.toBeInTheDocument();
  });

  it('switches immediately to restricted placeholder when task fetch returns HTTP 403', async () => {
    const env = createMockEnvironment();
    env.setWangRevoked(true);
    render(
      <App
        authClient={env.authClient}
        apiClient={env.apiClient}
        initialView="task"
        initialTaskId="TASK-1024"
        sseRetryBaseMs={50}
        createEventStream={(opts) => new TaskEventStream({ ...opts, fetchImpl: env.fetchMock })}
      />,
    );

    await screen.findByTestId('revoked-placeholder-view');
    expect(screen.queryByText('仅王工可见的受控测试证据正文')).not.toBeInTheDocument();
    expect(screen.queryByTestId('decision-card')).not.toBeInTheDocument();
  });
});

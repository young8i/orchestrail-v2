import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { normalizeApiError } from '../api/errors';
import { AdminInfraReadinessPanel } from '../components/AdminInfraReadinessPanel';
import { DeliveryPreflightPanel } from '../components/DeliveryPreflightPanel';
import { EvidenceScreenshotDrawer } from '../components/EvidenceScreenshotDrawer';
import { TestRoundsSection } from '../components/TestRoundsSection';
import { TaskEventStream } from '../sse/taskEventStream';
import {
  FULL_INFRA_7_PLUS_1_PAYLOAD,
  jsonResponse,
  SAMPLE_ADMIN_NODES_RESPONSE,
  SAMPLE_EXECUTION_ONLINE,
  SAMPLE_REVISION,
  SAMPLE_TASK,
  SAMPLE_TEST_REPORTS,
} from './fullstackNodeEgoLiteFixtures';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('Fullstack Node & Ego Lite — 脱敏截图查看器内存清理、隔离红标与第 7 类 SSE 帧', () => {
  it('loads clean evidence via GET /v2/evidence/{id}, supports ArrowRight/Escape, revokes ObjectURL, and disables quarantined viewer', async () => {
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    const createObjSpy = vi
      .fn<typeof URL.createObjectURL>()
      .mockReturnValueOnce('blob:clean-1')
      .mockReturnValueOnce('blob:clean-2');
    const revokeObjSpy = vi.fn<typeof URL.revokeObjectURL>();
    URL.createObjectURL = createObjSpy;
    URL.revokeObjectURL = revokeObjSpy;
    try {
      const fetchMock = vi.fn().mockImplementation(async (url: string) => {
        if (url.startsWith('/v2/evidence/')) {
          return new Response(new Uint8Array([137, 80, 78, 71]), {
            status: 200,
            headers: { 'content-type': 'image/png', 'cache-control': 'no-store' },
          });
        }
        return new Response('Not Found', { status: 404 });
      });
      const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
      const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

      const { unmount } = render(
        <TestRoundsSection testReports={SAMPLE_TEST_REPORTS} apiClient={apiClient} />,
      );
      expect(screen.getByTestId('round-node-chip-1')).toHaveTextContent('mn01-node-01');
      expect(screen.getByTestId('round-browser-chip-1')).toHaveTextContent('Ego Lite v2.3.1');
      expect(screen.getByTestId('round-takeover-chip-1')).toHaveTextContent('含本人接管协同（不扣次）');
      expect(screen.getByTestId('quarantined-ac-badge-1-A2')).toHaveTextContent('1 份原件已隔离');
      expect(screen.queryByTestId('open-evidence-screenshots-btn-1-A2')).toBeNull();

      await userEvent.click(screen.getByTestId('open-evidence-screenshots-btn-1-A1'));
      await waitFor(() =>
        expect(screen.getByTestId('evidence-screenshot-img')).toHaveAttribute('src', 'blob:clean-1'),
      );
      expect(fetchMock).toHaveBeenCalledWith(
        '/v2/evidence/ART-CLEAN-1',
        expect.objectContaining({ cache: 'no-store' }),
      );

      fireEvent.keyDown(window, { key: 'ArrowRight' });
      await waitFor(() =>
        expect(screen.getByTestId('evidence-screenshot-img')).toHaveAttribute('src', 'blob:clean-2'),
      );
      expect(revokeObjSpy).toHaveBeenCalledWith('blob:clean-1');

      fireEvent.keyDown(window, { key: 'Escape' });
      await waitFor(() => expect(screen.queryByTestId('evidence-screenshot-drawer')).toBeNull());
      expect(revokeObjSpy).toHaveBeenCalledWith('blob:clean-2');
      expect(createObjSpy).toHaveBeenCalledTimes(2);
      unmount();

      const { unmount: unmountDirect } = render(
        <EvidenceScreenshotDrawer
          open
          roundNo={1}
          acId="A1"
          testedCommitsSummary="order-api@a31f02c"
          screenshots={[{ id: 'ART-CLEAN-1', title: '图 1' }]}
          apiClient={apiClient}
          onClose={vi.fn()}
        />,
      );
      unmountDirect();
    } finally {
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });

  it('handles 7th SSE frame execution_node_updated without moving numeric Last-Event-ID, deduplicates refresh, and keeps permission_invalidated highest priority', async () => {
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
    const onNode = vi.fn();
    const onRevoked = vi.fn();
    const sse = new TaskEventStream({
      taskId: 'TASK-3096',
      authClient: auth,
      fetchImpl: fetchMock,
      initialLastEventId: '42',
      onExecutionNodeUpdated: onNode,
      onPermissionInvalidated: onRevoked,
    });
    sse.start();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    ctrl.enqueue(
      encoder.encode(
        'id: node-3096-1-8\nevent: execution_node_updated\ndata: {"task_id":"TASK-3096","run_id":"RUN-3096-1","node_id":"mn01-node-01","node_status":"ONLINE","dispatch_mode":"TEMPORAL","browser_runner_mode":"ego_lite","phase":"TEST","state_version":15}\n\n' +
          'id: perm-1\nevent: permission_invalidated\ndata: {"type":"PERMISSION_INVALIDATED","task_id":"TASK-3096","reason_code":"PERMISSION_REVOKED"}\n\n' +
          'id: node-3096-1-9\nevent: execution_node_updated\ndata: {"task_id":"TASK-3096","node_status":"OFFLINE"}\n\n',
      ),
    );
    await act(async () => {
      await Promise.resolve();
    });

    expect(onNode).toHaveBeenCalledTimes(1);
    expect(onRevoked).toHaveBeenCalledTimes(1);
    expect(sse.getLastEventId()).toBe('42');

    let execFetches = 0;
    let writeCount = 0;
    let streamOpts!: ConstructorParameters<typeof TaskEventStream>[0];
    const appFetch = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      if (init?.method && init.method !== 'GET') writeCount += 1;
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
        });
      }
      if (url.startsWith('/v2/tasks/TASK-3096/execution')) {
        execFetches += 1;
        return jsonResponse(SAMPLE_EXECUTION_ONLINE);
      }
      if (url.startsWith('/v2/tasks/TASK-3096/test-reports')) return jsonResponse(SAMPLE_TEST_REPORTS);
      if (url.startsWith('/v2/tasks/TASK-3096/reviews')) return jsonResponse([]);
      if (url.startsWith('/v2/tasks/TASK-3096/timeline')) return jsonResponse({ task_id: 'TASK-3096', events: [] });
      if (url.startsWith('/v2/tasks/TASK-3096')) {
        return jsonResponse({
          task: SAMPLE_TASK,
          revision: SAMPLE_REVISION,
          runs: [{ id: 'RUN-3096-1', run_no: 1, node_id: 'mn01-node-01', status: 'RUNNING', attempt_fence_token: 4, summary: '执行中' }],
          open_decisions: [],
          artifacts: [],
          delivery_repositories: [],
          available_actions: ['TEST_REPORTS', 'RETRY'],
        });
      }
      if (url.startsWith('/v2/tasks')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单组' }, tasks: [] });
      if (url.startsWith('/v2/inbox')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单组' }, items: [] });
      if (url.startsWith('/v2/deliveries')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单组' }, repositories: [] });
      if (url.startsWith('/v2/projects/')) {
        return jsonResponse({
          project_id: 'mall-core',
          name: '核心商城',
          policy_version: 'v2.4',
          readiness_status: 'READY',
          repositories: [],
          checks: [],
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const appAuth = new DefaultAuthClient({ fetchImpl: appFetch });
    const appApi = new ReadOnlyApiClient({ authClient: appAuth, fetchImpl: appFetch });
    render(
      <App
        authClient={appAuth}
        apiClient={appApi}
        initialView="task"
        initialTaskId="TASK-3096"
        createEventStream={(opts) => {
          streamOpts = opts;
          return {
            start: () => opts.onStatusChange?.('connected', { attempt: 0 }),
            close: vi.fn(),
            reconnectNow: vi.fn(),
            getLastEventId: () => '42',
          } as unknown as TaskEventStream;
        }}
      />,
    );

    await waitFor(() => expect(screen.getByTestId('execution-node-status-bar')).toBeInTheDocument());
    const before = execFetches;
    act(() => {
      streamOpts.onExecutionNodeUpdated?.({ task_id: 'TASK-3096', node_status: 'ONLINE' }, 'node-dup-1');
      streamOpts.onExecutionNodeUpdated?.({ task_id: 'TASK-3096', node_status: 'ONLINE' }, 'node-dup-1');
    });
    await waitFor(() => expect(execFetches).toBe(before + 1));
    expect(writeCount).toBe(0);
  });

  it('skips /v2/admin/execution-nodes when execution_node probe is NOT_CONFIGURED (Wave N-1 LOCAL_TICK) and mounts once enabled', async () => {
    let nodeEnabled = false;
    let nodesApiCalls = 0;
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/admin/infra-readiness') {
        return jsonResponse({
          ...FULL_INFRA_7_PLUS_1_PAYLOAD,
          components: {
            ...FULL_INFRA_7_PLUS_1_PAYLOAD.components,
            execution_node: nodeEnabled
              ? { status: 'UNAVAILABLE', mode: 'TEMPORAL_NODE', summary: '节点离线检测中' }
              : { status: 'NOT_CONFIGURED', mode: 'LOCAL_TICK', summary: '本地单节点轮询模式' },
          },
        });
      }
      if (url === '/v2/admin/execution-nodes') {
        nodesApiCalls += 1;
        return jsonResponse(SAMPLE_ADMIN_NODES_RESPONSE);
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });
    render(<AdminInfraReadinessPanel canViewInfraReadiness canDrainNodes apiClient={apiClient} />);

    await waitFor(() => expect(screen.getByTestId('execution-nodes-not-enabled')).toBeInTheDocument());
    expect(screen.getByTestId('execution-nodes-not-enabled')).toHaveTextContent(
      '当前运行模式为 LOCAL_TICK，尚未启用独立执行节点注册表',
    );
    expect(nodesApiCalls).toBe(0);

    // 探针切换为已启用（UNAVAILABLE -> UNREACHABLE !== NOT_CONFIGURED）后懒加载节点表并请求接口
    nodeEnabled = true;
    await userEvent.click(screen.getByTestId('infra-readiness-refresh-btn'));
    await waitFor(() => expect(screen.getByTestId('execution-node-row-mn01-node-01')).toBeInTheDocument());
    expect(nodesApiCalls).toBe(1);
  });

  it('deduplicates error code in DeliveryPreflightPanel preflight-error-box when message equals code', () => {
    const dupErr = normalizeApiError(422, {
      error: {
        code: 'REAL_DELIVERY_NOT_ENABLED',
        message: 'REAL_DELIVERY_NOT_ENABLED',
        retryable: false,
      },
    });
    render(
      <DeliveryPreflightPanel
        task={SAMPLE_TASK}
        revision={{ ...SAMPLE_REVISION, delivery_mode: 'REAL' }}
        decision={null}
        repositories={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={dupErr}
        onRunPreflight={vi.fn()}
        onExecuteSimulation={vi.fn()}
      />,
    );
    const boxText = screen.getByTestId('preflight-error-box').textContent ?? '';
    const occurrences = boxText.match(/REAL_DELIVERY_NOT_ENABLED/g) ?? [];
    expect(occurrences).toHaveLength(1);
    expect(boxText).toContain('real_delivery_allowed');
  });
});

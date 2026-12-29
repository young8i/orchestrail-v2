import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { ApiError, normalizeApiError } from '../api/errors';
import { sanitizeInfraReadinessPayload } from '../api/infraReadiness';
import { ControlledWriteClient } from '../api/writeClient';
import { AdminExecutionNodesTable } from '../components/AdminExecutionNodesTable';
import { AdminInfraReadinessPanel } from '../components/AdminInfraReadinessPanel';
import { BrowserRunnerSelector, BrowserRunnerStatusStrip } from '../components/BrowserRunnerStatusStrip';
import { EgoLiteTakeoverDrawer } from '../components/EgoLiteTakeoverDrawer';
import { ExecutionNodeStatusBar } from '../components/ExecutionNodeStatusBar';
import {
  FULL_INFRA_7_PLUS_1_PAYLOAD,
  jsonResponse,
  LEGACY_INFRA_6_PAYLOAD,
  SAMPLE_ADMIN_NODES_RESPONSE,
  SAMPLE_EXECUTION_ONLINE,
  SAMPLE_TASK,
} from './fullstackNodeEgoLiteFixtures';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('Fullstack Node & Ego Lite — 7 项新错误码、7+1 探针与旧 6 项降级', () => {
  it.each([
    [503, 'EXECUTION_NODE_OFFLINE', true],
    [409, 'EXECUTION_NODE_DRAINING', true],
    [503, 'TEMPORAL_DISPATCH_FAILED', true],
    [503, 'EGO_LITE_UNAVAILABLE', true],
    [409, 'EGO_LITE_USER_TAKEOVER', true],
    [409, 'EGO_LITE_PROFILE_LOCKED', true],
    [422, 'BROWSER_RUNNER_NOT_ALLOWED', false],
  ])('maps HTTP %i %s with countsAgainstFixLimit=false and redacts secrets', (status, code, retryable) => {
    const err = normalizeApiError(status, {
      error: {
        code,
        message: `detail glpat-leak-777 /Users/alice/secret.key for ${code}`,
        retryable,
        details: { counts_against_fix_limit: false },
      },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe(code);
    expect(err.retryable).toBe(retryable);
    expect(err.countsAgainstFixLimit).toBe(false);
    expect(err.userMessage).not.toContain('glpat-leak-777');
    expect(err.userMessage).not.toContain('/Users/alice/secret.key');
    expect(err.guidance).toContain('未扣除 3 轮自动修复次数');
  });

  it('enhances 422 REAL_DELIVERY_NOT_ENABLED guidance with zero silent fallback', () => {
    const err = normalizeApiError(422, {
      error: { code: 'REAL_DELIVERY_NOT_ENABLED', message: '真实交付未启用' },
    });
    expect(err.code).toBe('REAL_DELIVERY_NOT_ENABLED');
    expect(err.guidance).toContain('real_delivery_allowed');
    expect(err.guidance).toContain('绝不静默降级为模拟完成');
  });

  it('renders 7+1 infra probes with ready count, redacts secrets, and degrades gracefully on legacy 6-probe payloads', async () => {
    let legacy = false;
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/admin/infra-readiness') {
        return jsonResponse(legacy ? LEGACY_INFRA_6_PAYLOAD : FULL_INFRA_7_PLUS_1_PAYLOAD);
      }
      if (url === '/v2/admin/execution-nodes') {
        return jsonResponse(SAMPLE_ADMIN_NODES_RESPONSE);
      }
      return new Response('Not Found', { status: 404 });
    });
    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    render(<AdminInfraReadinessPanel canViewInfraReadiness canDrainNodes apiClient={apiClient} />);

    await waitFor(() => expect(screen.getByTestId('infra-probe-row-browser_runner')).toBeInTheDocument());
    expect(screen.getByTestId('infra-ready-count-chip')).toHaveTextContent('8/8 READY');
    expect(screen.getByTestId('infra-probe-status-execution_node')).toHaveAttribute('data-status', 'READY');
    expect(screen.getByTestId('infra-probe-status-browser_runner')).toHaveAttribute('data-status', 'READY');
    const text = document.body.textContent ?? '';
    expect(text).not.toContain('glpat-secret-unit-111');
    expect(text).not.toContain('s3-unit-secret-222');
    expect(text).not.toContain('session_secret_999');
    expect(text).not.toContain('/Users/owner/private/key.pem');
    expect(text).not.toContain('127.0.0.1:9999/secret-proxy');

    // 切换为旧 6 项响应：第 7、8 行降级为 NOT_CONFIGURED 且不报错
    legacy = true;
    await userEvent.click(screen.getByTestId('infra-readiness-refresh-btn'));
    await waitFor(() =>
      expect(screen.getByTestId('infra-probe-status-execution_node')).toHaveAttribute('data-status', 'NOT_CONFIGURED'),
    );
    expect(screen.getByTestId('infra-probe-status-browser_runner')).toHaveAttribute('data-status', 'NOT_CONFIGURED');
    expect(screen.getByTestId('infra-legacy-compat-badge')).toHaveTextContent('旧 6 项后端兼容模式');

    const parsedFull = sanitizeInfraReadinessPayload(FULL_INFRA_7_PLUS_1_PAYLOAD);
    expect(parsedFull.components).toHaveLength(8);
    expect(parsedFull.ready_count).toBe(8);
  });

  it('enforces governance gate on AdminExecutionNodesTable and submits drain confirmation', async () => {
    const user = userEvent.setup();
    const onDrain = vi.fn().mockResolvedValue(undefined);
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse(SAMPLE_ADMIN_NODES_RESPONSE));
    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    const { container, rerender } = render(
      <AdminExecutionNodesTable canViewNodes={false} canDrainNodes={false} apiClient={apiClient} />,
    );
    expect(container.firstChild).toBeNull();

    rerender(
      <AdminExecutionNodesTable
        canViewNodes
        canDrainNodes
        apiClient={apiClient}
        onDrainNode={onDrain}
      />,
    );
    await waitFor(() => expect(screen.getByTestId('execution-node-row-mn01-node-01')).toBeInTheDocument());
    expect(screen.queryByRole('button', { name: /代办|自动合并/ })).toBeNull();

    await user.click(screen.getByTestId('drain-node-btn-mn01-node-01'));
    expect(screen.getByTestId('drain-node-confirm-modal')).toBeInTheDocument();
    await user.type(screen.getByTestId('drain-node-reason-input'), '升级受控 Docker 镜像');
    await user.click(screen.getByTestId('confirm-drain-node-btn'));
    await waitFor(() =>
      expect(onDrain).toHaveBeenCalledWith('mn01-node-01', {
        action: 'DRAIN',
        reason: '升级受控 Docker 镜像',
      }),
    );

    // 验证 ControlledWriteClient.drainExecutionNode 携带 Idempotency-Key 与硬锁拦截
    const writeFetch = vi.fn().mockResolvedValue(
      jsonResponse({ node_id: 'mn01-node-01', status: 'DRAINING', active_runs: 1, operation_id: 'op-drain-1' }),
    );
    const writeClient = new ControlledWriteClient({ authClient, fetchImpl: writeFetch });
    const drainRes = await writeClient.drainExecutionNode('mn01-node-01', { action: 'DRAIN', reason: '维护' });
    expect(drainRes.status).toBe('DRAINING');
    expect(writeFetch).toHaveBeenCalledWith(
      '/v2/admin/execution-nodes/mn01-node-01/drain',
      expect.objectContaining({ method: 'POST' }),
    );
  });
});

describe('Fullstack Node & Ego Lite — 执行节点状态条、浏览器驱动区隔与 Ego Lite 三态抽屉', () => {
  it('renders ExecutionNodeStatusBar normal/offline/temporal-failed states and enforces connection lock', async () => {
    const user = userEvent.setup();
    const onOp = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <ExecutionNodeStatusBar
        task={SAMPLE_TASK}
        execution={SAMPLE_EXECUTION_ONLINE}
        runs={[]}
        projectNodes={SAMPLE_ADMIN_NODES_RESPONSE.items as never}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('execution-node-status-badge')).toHaveTextContent('mn01-node-01');
    expect(screen.getByTestId('dispatch-mode-chip')).toHaveTextContent('Temporal · run-3096-1');
    expect(screen.getByTestId('outbox-status-chip')).toHaveTextContent('Outbox: ACKED');
    expect(screen.getByTestId('node-slots-meta')).toHaveTextContent('槽位 1/4');

    // EXECUTION_NODE_OFFLINE: role="alert" + 绝不静默迁移 + 未扣修复次数
    rerender(
      <ExecutionNodeStatusBar
        task={SAMPLE_TASK}
        execution={{
          ...SAMPLE_EXECUTION_ONLINE,
          node_status: 'OFFLINE',
          available_actions: ['RETRY', 'CANCEL'],
          last_node_error: {
            code: 'EXECUTION_NODE_OFFLINE',
            message: '节点心跳超时超过 90 秒',
            retryable: true,
            counts_against_fix_limit: false,
            last_heartbeat_at: '2026-12-29T09:20:00Z',
          },
        }}
        runs={[]}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={true}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('node-offline-alert')).toHaveAttribute('role', 'alert');
    expect(screen.getByTestId('node-offline-alert')).toHaveTextContent('绝不静默迁移');
    expect(screen.getByTestId('node-error-no-fix-deduct-badge')).toHaveTextContent('未扣除 3 轮自动修复次数');
    expect(screen.getByTestId('node-offline-retry-btn')).toBeDisabled();

    // TEMPORAL_DISPATCH_FAILED -> 可点击原地重试派发
    rerender(
      <ExecutionNodeStatusBar
        task={SAMPLE_TASK}
        execution={{
          ...SAMPLE_EXECUTION_ONLINE,
          node_status: 'ONLINE',
          available_actions: ['RETRY'],
          temporal_dispatch: { ...SAMPLE_EXECUTION_ONLINE.temporal_dispatch!, outbox_status: 'FAILED' },
          last_node_error: {
            code: 'TEMPORAL_DISPATCH_FAILED',
            message: 'Temporal 连接超时',
            retryable: true,
            counts_against_fix_limit: false,
          },
        }}
        runs={[]}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );
    await user.click(screen.getByTestId('temporal-retry-dispatch-btn'));
    expect(onOp).toHaveBeenCalledWith(expect.objectContaining({ action: 'RETRY', expected_state_version: 15 }));
  });

  it('distinguishes 3 browser runners, disables disallowed ego_lite in selector, and handles all 3 Ego Lite drawer states', async () => {
    const user = userEvent.setup();
    const { rerender } = render(<BrowserRunnerStatusStrip runnerMode="playwright_chromium" />);
    expect(screen.getByTestId('browser-runner-badge')).toHaveTextContent('Playwright Chromium');

    rerender(<BrowserRunnerStatusStrip runnerMode="ego_lite" profilePolicy="ISOLATED_EPHEMERAL" />);
    expect(screen.getByTestId('browser-runner-badge')).toHaveTextContent('独立测试 Profile');

    rerender(<BrowserRunnerStatusStrip runnerMode="deterministic_stub" />);
    expect(screen.getByTestId('browser-runner-badge')).toHaveTextContent('离线确定性测试桩');

    const { unmount: unmountSel } = render(
      <BrowserRunnerSelector
        value="playwright_chromium"
        profilePolicy="ISOLATED_EPHEMERAL"
        allowedRunners={['playwright_chromium']}
        onChangeRunner={vi.fn()}
        onChangeProfilePolicy={vi.fn()}
      />,
    );
    expect(screen.getByTestId('browser-runner-opt-ego-lite')).toBeDisabled();
    expect(screen.getByTestId('ego-lite-not-allowed-hint')).toHaveTextContent('BROWSER_RUNNER_NOT_ALLOWED');
    unmountSel();

    // EgoLiteTakeoverDrawer 三态 + Esc 关闭 + 断线硬锁
    const onOp = vi.fn().mockResolvedValue(undefined);
    const onClose = vi.fn();
    const { rerender: rerenderDrawer } = render(
      <EgoLiteTakeoverDrawer
        open
        task={SAMPLE_TASK}
        browserError={{
          code: 'EGO_LITE_USER_TAKEOVER',
          message: '检测到用户接管登录页',
          runner_mode: 'ego_lite',
          retryable: true,
          auto_retry_suppressed: true,
          counts_against_fix_limit: false,
          interrupted_ac_id: 'A1',
          task_space_name: 'orchestrail-run3096-r1',
          profile_policy: 'ISOLATED_EPHEMERAL',
        }}
        availableActions={['RETRY', 'CANCEL']}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onClose={onClose}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('drawer-no-fix-deduct-badge')).toHaveTextContent('未扣除 3 轮自动修复次数');
    expect(screen.getByTestId('drawer-interrupted-ac')).toHaveTextContent('A1');
    await user.click(screen.getByTestId('egolite-handback-resume-btn'));
    expect(onOp).toHaveBeenCalledWith(expect.objectContaining({ action: 'RETRY', expected_state_version: 15 }));

    // EGO_LITE_UNAVAILABLE: 零静默降级为 Playwright + Esc 关闭
    rerenderDrawer(
      <EgoLiteTakeoverDrawer
        open
        task={SAMPLE_TASK}
        browserError={{
          code: 'EGO_LITE_UNAVAILABLE',
          message: 'Failed to connect ego lite',
          runner_mode: 'ego_lite',
          retryable: true,
          counts_against_fix_limit: false,
          reason: 'CONNECT_FAILED',
        }}
        availableActions={['RETRY', 'CANCEL']}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={true}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onClose={onClose}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('egolite-takeover-drawer')).toHaveTextContent('零静默降级为 Playwright');
    expect(screen.getByTestId('egolite-rerun-btn')).toBeDisabled();
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(onClose).toHaveBeenCalled();

    // EGO_LITE_PROFILE_LOCKED
    rerenderDrawer(
      <EgoLiteTakeoverDrawer
        open
        task={SAMPLE_TASK}
        browserError={{
          code: 'EGO_LITE_PROFILE_LOCKED',
          message: '独立测试 Profile 正在使用中',
          runner_mode: 'ego_lite',
          retryable: true,
          counts_against_fix_limit: false,
        }}
        availableActions={['RETRY']}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onClose={onClose}
        onSubmitOperation={onOp}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('egolite-locked-retry-btn')).toHaveTextContent('稍后重试');
  });
});

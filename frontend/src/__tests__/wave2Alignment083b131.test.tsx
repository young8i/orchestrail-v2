import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { normalizeApiError } from '../api/errors';
import type { TaskDetailCore } from '../api/types';
import { ControlledWriteClient } from '../api/writeClient';
import { AdminQuarantineReviewPanel } from '../components/AdminQuarantineReviewPanel';
import { DeliveryPreflightPanel } from '../components/DeliveryPreflightPanel';
import { ExecutionControlPanel } from '../components/ExecutionControlPanel';
import { HandoverControlPanel } from '../components/HandoverControlPanel';
import { RepoWriteGrantsPanel } from '../components/RepoWriteGrantsPanel';
import { TaskImpactTriggerPanel } from '../components/TaskImpactTriggerPanel';

const baseTask: TaskDetailCore = {
  id: 'TASK-1024',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '订单状态显示 paid',
  external_source: 'JIRA-4812',
  stage_label: '受控开发中',
  state_version: 6,
  can_decide: true,
  readonly_workspace_only: false,
};

describe('083b131 契约对齐 — 写客户端、逐仓授权、受阻影响发起与 RETRY', () => {
  it('calls /repo-write-grants, /impacts, and /delivery-preflight ({} vs expected_state_version) with unique Idempotency-Key', async () => {
    const calls: Array<{ url: string; body: unknown; key: string }> = [];
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      calls.push({
        url,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
        key: headers['Idempotency-Key'] ?? '',
      });
      return new Response(JSON.stringify({ operation_id: 'op-1', stage: 'DEV', state_version: 7 }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const client = new ControlledWriteClient({ authClient: auth, fetchImpl: fetchMock });

    await client.grantRepoWriteAccess('TASK-1024', {
      expected_state_version: 6,
      repo_keys: ['shop-web', 'order-api'],
      reason: '授予本版本写权',
    });
    await client.submitTaskImpact('TASK-1024', {
      expected_state_version: 7,
      kind: 'ADD_REPO',
      repo_key: 'order-api',
      assessment: '需同步调整接口',
    });
    await client.runDeliveryPreflight('TASK-1024');
    await client.runDeliveryPreflight('TASK-1024', { expected_state_version: 8 });

    expect(calls[0]!.url).toBe('/v2/tasks/TASK-1024/repo-write-grants');
    expect(calls[0]!.body).toEqual({
      expected_state_version: 6,
      repo_keys: ['shop-web', 'order-api'],
      reason: '授予本版本写权',
    });
    expect(calls[1]!.url).toBe('/v2/tasks/TASK-1024/impacts');
    expect(calls[2]!.body).toEqual({});
    expect(calls[3]!.body).toEqual({ expected_state_version: 8 });
    expect(new Set(calls.map((c) => c.key)).size).toBe(4);
  });

  it('renders missing write grants, submits grant request and triggers RETRY operation', async () => {
    const user = userEvent.setup();
    const onGrant = vi.fn().mockResolvedValue(undefined);
    const onRetry = vi.fn().mockResolvedValue(undefined);
    const err422 = normalizeApiError(422, {
      error: { code: 'WRITE_GRANT_MISSING', message: '缺少 order-api 写权限', details: { missing_items: ['order-api'] } },
    });

    render(
      <RepoWriteGrantsPanel
        task={baseTask}
        execution={{
          run_id: 'RUN-1',
          stage: 'DEV',
          state_version: 6,
          available_actions: ['RETRY'],
          confirmed_repos: ['shop-web', 'order-api'],
          writable_repos: ['shop-web'],
        }}
        handover={null}
        isTerminal={false}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={err422}
        onGrantWriteAccess={onGrant}
        onRetryOperation={onRetry}
      />,
    );

    expect(screen.getByTestId('write-grant-missing-badge')).toHaveTextContent('order-api');
    expect(screen.getByTestId('write-grant-422-banner')).toHaveTextContent('WRITE_GRANT_MISSING');
    await user.type(screen.getByTestId('repo-grant-reason-input'), '补齐 order-api 本版本写权');
    await user.click(screen.getByTestId('submit-repo-write-grants-btn'));
    expect(onGrant).toHaveBeenCalledWith({
      expected_state_version: 6,
      repo_keys: ['order-api'],
      reason: '补齐 order-api 本版本写权',
    });

    await user.click(screen.getByTestId('retry-after-grant-btn'));
    expect(onRetry).toHaveBeenCalledWith(expect.objectContaining({ action: 'RETRY', expected_state_version: 6 }));
  });

  it('submits task impact via TaskImpactTriggerPanel', async () => {
    const user = userEvent.setup();
    const onSubmitImpact = vi.fn().mockResolvedValue(undefined);
    render(
      <TaskImpactTriggerPanel
        task={baseTask}
        stateVersion={6}
        isTerminal={false}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitImpact={onSubmitImpact}
      />,
    );

    await user.click(screen.getByTestId('toggle-impact-form-btn'));
    await user.type(screen.getByTestId('impact-repo-input'), 'order-api');
    await user.type(screen.getByTestId('impact-assessment-input'), '需补充接口过滤');
    await user.click(screen.getByTestId('submit-impact-btn'));
    expect(onSubmitImpact).toHaveBeenCalledWith({
      expected_state_version: 6,
      kind: 'ADD_REPO',
      repo_key: 'order-api',
      assessment: '需补充接口过滤',
    });
  });
});

describe('083b131 契约对齐 — 接手 RETURNING/停写栅栏红线、隔离队列无自造 ID、预检/NOOP/终态锁', () => {
  it('hides workspace_path until all stop_barriers are stopped and renders RETURNING state', () => {
    const { rerender } = render(
      <HandoverControlPanel
        task={baseTask}
        handover={{
          status: 'IN_HANDOVER',
          can_write_repos: true,
          workspace_path: '/tmp/secret-worktree',
          stop_barriers: [
            { repo_key: 'shop-web', stream_id: 's1', stopped: true },
            { repo_key: 'order-api', stream_id: 's2', stopped: false },
          ],
        }}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRequestHandover={vi.fn()}
        onReturnHandover={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );

    // 停写栅栏未齐全时绝不展示 workspace_path 且禁用交还按钮
    expect(screen.queryByTestId('handover-workspace-path')).toBeNull();
    expect(screen.queryByText('/tmp/secret-worktree')).toBeNull();
    expect(screen.getByTestId('handover-workspace-hidden-notice')).toBeInTheDocument();
    expect(screen.getByTestId('handover-return-btn')).toBeDisabled();

    // 交还差异核对中 RETURNING 态
    rerender(
      <HandoverControlPanel
        task={baseTask}
        handover={{ status: 'AVAILABLE', can_write_repos: true, diff_summary: '核对中' }}
        executionPhase="RETURNING"
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRequestHandover={vi.fn()}
        onReturnHandover={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );
    expect(screen.getByTestId('handover-state-returning')).toBeInTheDocument();
    expect(screen.queryByTestId('handover-workspace-path')).toBeNull();
  });

  it('loads real /v2/quarantine queue, renders ?copy=true PNG, revokes ObjectURL on unmount, and never fabricates CLEAN-*', async () => {
    const user = userEvent.setup();
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    const createObjSpy = vi.fn().mockReturnValue('blob:mock-copy-png');
    const revokeObjSpy = vi.fn();
    URL.createObjectURL = createObjSpy;
    URL.revokeObjectURL = revokeObjSpy;

    let replacementId: string | null = null;
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/quarantine') {
        return new Response(
          JSON.stringify([
            { artifact_id: 'REAL-ART-01', task_id: 'TASK-1024', step_id: 'step-1', tested_commits_hash: 'h1' },
          ]),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url.includes('copy=true')) {
        return new Response(new Blob(['png-bytes'], { type: 'image/png' }), {
          status: 200,
          headers: {
            'content-type': 'image/png',
            'cache-control': 'no-store',
            'content-security-policy': "default-src 'none'; sandbox",
          },
        });
      }
      return new Response(
        JSON.stringify({
          artifact_id: 'REAL-ART-01',
          task_id: 'TASK-1024',
          run_id: 'RUN-1',
          step_id: 'step-1',
          tested_commits_hash: 'h1',
          sanitization_reason: '含敏感字段',
          sensitive_categories: ['PHONE'],
          restricted_preview_text: 'RAW-SECRET-PREVIEW',
          replacement_artifact_id: replacementId,
          replacement_summary: replacementId ? '真实脱敏副本' : null,
          status: 'PENDING_REVIEW',
          cache_control: 'no-store',
        }),
        { status: 200, headers: { 'content-type': 'application/json', 'cache-control': 'no-store' } },
      );
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient: auth, fetchImpl: fetchMock });

    const { unmount } = render(
      <AdminQuarantineReviewPanel
        actorId="security"
        canReviewQuarantine
        connectionLocked={false}
        writeBusy={false}
        apiClient={apiClient}
        onVerifyCopy={vi.fn()}
      />,
    );

    // 1. 队列加载真实 ID，点击复查且服务端尚无副本 -> 严禁自造 CLEAN-* 且禁用提交按钮
    await user.click(await screen.findByTestId('select-quarantine-REAL-ART-01'));
    expect(await screen.findByTestId('quarantine-no-replacement-notice')).toBeInTheDocument();
    expect(screen.getByTestId('quarantine-verify-pass-btn')).toBeDisabled();
    expect(screen.queryByText(/CLEAN-REAL-ART-01/)).toBeNull();

    // 2. 服务端存在真实 replacement_artifact_id -> 拉取 ?copy=true PNG 展示，卸载时 revokeObjectURL
    replacementId = 'REAL-COPY-99';
    await user.click(screen.getByTestId('select-quarantine-REAL-ART-01'));
    await waitFor(() => {
      expect(screen.getByTestId('quarantine-copy-png-img')).toHaveAttribute('src', 'blob:mock-copy-png');
    });
    expect(screen.getByTestId('quarantine-replacement-id')).toHaveTextContent('REAL-COPY-99');

    unmount();
    expect(revokeObjSpy).toHaveBeenCalledWith('blob:mock-copy-png');
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
  });

  it('never fabricates DEC-SIM-*, shows NOOP card from NOOP_CLOSE_CONFIRM without delivery rows, and locks terminal execution controls', async () => {
    const user = userEvent.setup();
    const onRunPreflight = vi.fn().mockResolvedValue({
      preflight_id: 'PRE-1',
      decision_id: null,
      task_id: 'TASK-1024',
      revision_id: 'REV-1',
      run_id: 'RUN-1',
      state_version: 6,
      delivery_mode: 'SIMULATION',
      ready: true,
      binding_hash: 'sha256:ok',
      expires_at: '2026-12-27T00:00:00Z',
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

    render(
      <>
        <DeliveryPreflightPanel
          task={baseTask}
          revision={{
            id: 'REV-1',
            revision_no: 1,
            goal: 'goal',
            pinned_policy_release_id: 'policy-v2.4',
            delivery_mode: 'SIMULATION',
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            acceptance_criteria: [],
          }}
          decision={{
            id: 'DEC-NOOP-1',
            decision_type: 'NOOP_CLOSE_CONFIRM',
            title: '确认无需改动结案',
            todo_version: 1,
            binding_hash: 'sha256:ok',
          }}
          repositories={[]}
          connectionLocked={false}
          isViewingHistory={false}
          readOnly={false}
          writeBusy={false}
          writeError={null}
          onRunPreflight={onRunPreflight}
          onExecuteSimulation={vi.fn()}
          onConfirmNoopClose={vi.fn()}
        />
        <ExecutionControlPanel
          task={baseTask}
          control={{
            run_status: 'COMPLETED',
            terminal_closure: { kind: 'SIMULATED', reason: '已完成模拟验证', counts_as_success: false },
          }}
          fixRoundsUsed={0}
          fixRoundsLimit={3}
          connectionLocked={false}
          isViewingHistory={false}
          readOnly={false}
          writeBusy={false}
          onSubmitOperation={vi.fn()}
          onRefreshState={vi.fn()}
        />
      </>,
    );

    // NOOP 卡片直接显示（即使 repositories 为空）
    expect(screen.getByTestId('planned-noop-summary-card')).toBeInTheDocument();
    expect(screen.getByTestId('confirm-noop-close-btn')).toBeEnabled();

    // 预检无服务端 decision_id 时禁止模拟提交，绝不构造 DEC-SIM-*
    await user.click(screen.getByTestId('run-delivery-preflight-btn'));
    expect(onRunPreflight).toHaveBeenCalledWith();
    expect(screen.getByTestId('missing-server-decision-id-notice')).toBeInTheDocument();
    expect(screen.getByTestId('execute-simulation-delivery-btn')).toBeDisabled();

    // 点击重建预检绑定传 expected_state_version
    await user.click(screen.getByTestId('rebuild-delivery-preflight-btn'));
    expect(onRunPreflight).toHaveBeenCalledWith(6);

    // 终态执行控制隐藏全部写操作按钮
    expect(screen.getByTestId('exec-state-terminal')).toBeInTheDocument();
    expect(screen.queryByTestId('exec-pause-btn')).toBeNull();
    expect(screen.queryByTestId('exec-cancel-btn')).toBeNull();
  });
});

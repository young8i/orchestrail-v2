import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ApiError, normalizeApiError } from '../api/errors';
import type { DeliveryRepoItem, TaskDetailCore } from '../api/types';
import { ControlledWriteClient } from '../api/writeClient';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { DeliveryPreflightPanel } from '../components/DeliveryPreflightPanel';
import { PreviousMrBranchCards } from '../components/PreviousMrBranchCards';
import { TaskEventStream } from '../sse/taskEventStream';

const baseTask: TaskDetailCore = {
  id: 'TASK-1024',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '订单列表按完整订单号精确查询',
  external_source: 'JIRA-4812',
  stage_label: '待确认整单交付',
  state_version: 18,
  can_decide: true,
  readonly_workspace_only: false,
  active_delivery_id: 'DEL-1024-2',
};

describe('V2-3 14 个语义错误码精确映射（严禁中文文案字符串匹配）', () => {
  it.each([
    [403, 'ACCEPTANCE_ACCESS_MISSING', false],
    [403, 'REOPEN_PERMISSION_DENIED', false],
    [403, 'EVIDENCE_RETENTION_EXPIRED', false],
    [409, 'APPROVAL_EXPIRED_24H', false],
    [409, 'TARGET_BRANCH_ADVANCED', false],
    [409, 'STOP_REQUIRES_RECONCILIATION', false],
    [409, 'PARTIAL_DELIVERY_UNRECONCILED', false],
    [409, 'PREVIOUS_MR_EXTERNAL_COMMITS', false],
    [409, 'PREVIOUS_MR_STATE_UNKNOWN', false],
    [422, 'REAL_DELIVERY_NOT_ENABLED', false],
    [422, 'DELIVERY_RESULT_UNKNOWN', false],
    [422, 'ACCEPTANCE_MR_NOT_VERIFIED', false],
    [422, 'SNAPSHOT_RESTORE_UNAVAILABLE', false],
    [422, 'UNMERGED_MR_DEPENDENCY_REQUIRED', false],
  ])('maps HTTP %i %s with Chinese guidance and triggersTaskIsolation=%s', (status, code, iso) => {
    const err = normalizeApiError(status, {
      error: { code, message: `server ${code}`, operation_id: `op-${code}` },
    });
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe(code);
    expect(err.status).toBe(status);
    expect(err.triggersTaskIsolation).toBe(iso);
    expect(err.guidance.length).toBeGreaterThan(8);
    expect(err.operationId).toBe(`op-${code}`);
  });
});

describe('TaskEventStream V2-3 — 2 类无正文增量 SSE 帧与游标保护', () => {
  it('dispatches delivery_repo_updated & acceptance_lease_updated without overwriting numeric Last-Event-ID', async () => {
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
    const onDelivery = vi.fn();
    const onLease = vi.fn();

    const sse = new TaskEventStream({
      taskId: 'TASK-1024',
      authClient: auth,
      fetchImpl: fetchMock,
      initialLastEventId: '15',
      onDeliveryRepoUpdated: onDelivery,
      onAcceptanceLeaseUpdated: onLease,
    });
    sse.start();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    ctrl.enqueue(
      encoder.encode(
        'id: del-1024-2-shop-web\nevent: delivery_repo_updated\ndata: {"task_id":"TASK-1024","delivery_id":"DEL-1024-2","repo_key":"shop-web","repo_status":"MR_VERIFIED","delivery_status":"IN_PROGRESS","state_version":20}\n\n' +
          'id: lease-1024-2\nevent: acceptance_lease_updated\ndata: {"task_id":"TASK-1024","lease_id":"LEASE-1024-2","status":"STOPPED_EXPIRED","ready_at":"2026-12-26T12:10:00Z","expires_at":"2026-12-27T12:10:00Z"}\n\n',
      ),
    );
    await act(async () => {
      await Promise.resolve();
    });

    expect(onDelivery).toHaveBeenCalledWith(
      expect.objectContaining({
        task_id: 'TASK-1024',
        delivery_id: 'DEL-1024-2',
        repo_key: 'shop-web',
        repo_status: 'MR_VERIFIED',
      }),
      'del-1024-2-shop-web',
    );
    expect(onLease).toHaveBeenCalledWith(
      expect.objectContaining({
        task_id: 'TASK-1024',
        lease_id: 'LEASE-1024-2',
        status: 'STOPPED_EXPIRED',
      }),
      'lease-1024-2',
    );
    // 非数字帧 ID 绝不覆盖序列游标
    expect(sse.getLastEventId()).toBe('15');
    sse.close();
  });
});

describe('ControlledWriteClient Wave 3A — 7 类真实交付/验收写接口幂等键与断线/撤权双重硬禁写', () => {
  it('blocks Wave 3A write endpoints when disconnected or revoked and sends unique Idempotency-Key when active', async () => {
    const keys: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (_url: string, init?: RequestInit) => {
      const h = (init?.headers ?? {}) as Record<string, string>;
      keys.push(h['Idempotency-Key'] ?? '');
      return new Response(JSON.stringify({ ok: true, operation_id: 'op-w3' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    let locked = true;
    let revoked = false;
    const client = new ControlledWriteClient({
      authClient: auth,
      fetchImpl: fetchMock,
      getGuardState: () => ({ isConnectionLocked: locked, isRevoked: revoked }),
    });

    await expect(
      client.executeRealDelivery('TASK-1024', {
        expected_state_version: 18,
        decision_id: 'DEC-1',
        preflight_id: 'PRE-1',
        binding_hash: 'sha256:abc',
      }),
    ).rejects.toMatchObject({ code: 'CLIENT_CONNECTION_LOCKED' });
    locked = false;
    revoked = true;
    await expect(
      client.reopenTask('TASK-1024', {
        expected_state_version: 24,
        reopen_mode: 'FIX_ORIGINAL_REVISION',
        reason: '补失败场景',
      }),
    ).rejects.toMatchObject({ code: 'PERMISSION_REVOKED' });
    expect(fetchMock).not.toHaveBeenCalled();

    revoked = false;
    await client.executeRealDelivery('TASK-1024', {
      expected_state_version: 18,
      decision_id: 'DEC-1',
      preflight_id: 'PRE-1',
      binding_hash: 'sha256:abc',
    });
    await client.stopDeliveryBeforeWrite('TASK-1024', 'DEL-1', {
      expected_state_version: 19,
      reason: '复核配置',
    });
    await client.reconcileDeliveryRepo('TASK-1024', 'DEL-1', 'order-api', {
      expected_state_version: 19,
    });
    await client.terminatePartialDelivery('TASK-1024', 'DEL-1', {
      expected_state_version: 20,
      reason: '线下协调',
      acknowledged_legacy_mrs: [{ repo_key: 'shop-web', mr_ref: '!83' }],
      followup_plan: '标记 Draft',
    });
    await client.refreshMergeStatus('TASK-1024', 'DEL-1', { repo_keys: ['shop-web'] });
    await client.restartAcceptanceService('TASK-1024', {
      expected_state_version: 20,
      previous_lease_id: 'LEASE-1',
    });
    await client.reopenTask('TASK-1024', {
      expected_state_version: 24,
      reopen_mode: 'FIX_ORIGINAL_REVISION',
      reason: '漏单修复',
    });

    expect(keys).toHaveLength(7);
    expect(new Set(keys).size).toBe(7);
  });
});

describe('真实交付五重区隔、WRITE_UNKNOWN 琥珀锁止与原 MR 四分支引导卡', () => {
  it('renders REAL cobalt-blue 5-fold separation, no-auto-merge commitment, and stops before write', async () => {
    const user = userEvent.setup();
    const onRunPreflight = vi.fn().mockResolvedValue({
      preflight_id: 'PRE-REAL-1',
      decision_id: 'DEC-REAL-1',
      task_id: 'TASK-1024',
      revision_id: 'REV-1024-1',
      run_id: 'RUN-1024-3',
      state_version: 18,
      delivery_mode: 'REAL',
      ready: true,
      binding_hash: 'sha256:real-1024',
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
        previous_mr_check_ok: true,
      },
      repositories: [
        {
          repo_key: 'shop-web',
          action_kind: 'CREATE_MR',
          tested_commit: 'b72e901',
          target_branch: 'main',
          frozen_target_head: '91de044',
          has_delivery_permission: true,
        },
      ],
      blocking_items: [],
    });
    const onConfirmReal = vi.fn().mockResolvedValue({
      decision_id: 'DEC-REAL-1',
      resolution_id: 'RES-REAL-1',
      status: 'ACCEPTED',
      state_version: 19,
      delivery_id: 'DEL-1024-2',
      operation_id: 'op-res-1',
    });
    const onExecuteReal = vi.fn().mockResolvedValue({
      delivery_id: 'DEL-1024-2',
      mode: 'REAL',
      delivery_status: 'ALL_VERIFIED',
      real_remote_writes: 2,
      can_enter_acceptance: true,
      state_version: 20,
      repositories: [],
      operation_id: 'op-exec',
    });
    const onStop = vi.fn().mockResolvedValue({
      delivery_id: 'DEL-1024-2',
      status: 'STOPPED_BEFORE_WRITE',
      real_remote_writes: 0,
      state_version: 21,
      operation_id: 'op-stop',
    });

    render(
      <DeliveryPreflightPanel
        task={baseTask}
        revision={{
          id: 'REV-1024-1', revision_no: 1, goal: '查询订单', pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'REAL', fix_rounds_used: 1, fix_rounds_limit: 3, acceptance_criteria: [],
        }}
        decision={{
          id: 'DEC-REAL-1', decision_type: 'DELIVERY_CONFIRM_REAL', title: '确认真实交付',
          todo_version: 1, binding_hash: 'sha256:real-1024',
        }}
        repositories={[]} connectionLocked={false} isViewingHistory={false} readOnly={false}
        writeBusy={false} writeError={null} onRunPreflight={onRunPreflight}
        onExecuteSimulation={vi.fn()} onConfirmRealDecision={onConfirmReal}
        onExecuteRealDelivery={onExecuteReal} onStopDelivery={onStop}
      />,
    );

    expect(screen.getByTestId('real-delivery-mode-banner')).toHaveTextContent('真实受控交付');
    expect(screen.getByTestId('no-auto-merge-commitment')).toHaveTextContent('本平台绝不自动合并');
    expect(screen.getByTestId('approval-24h-clock')).toBeInTheDocument();
    // 严禁出现自动合并按钮
    expect(screen.queryByRole('button', { name: /自动合并|立即合并|执行合并/ })).toBeNull();

    await user.click(screen.getByTestId('run-delivery-preflight-btn'));
    await user.click(screen.getByTestId('execute-real-delivery-btn'));
    expect(onConfirmReal).toHaveBeenCalledWith({
      preflight_id: 'PRE-REAL-1',
      binding_hash: 'sha256:real-1024',
    });
    expect(onExecuteReal).toHaveBeenCalledWith(
      expect.objectContaining({
        expected_state_version: 19,
        decision_id: 'DEC-REAL-1',
        preflight_id: 'PRE-REAL-1',
        binding_hash: 'sha256:real-1024',
      }),
    );

    await user.click(screen.getByTestId('open-stop-before-write-btn'));
    await user.type(screen.getByTestId('stop-delivery-reason-input'), '需核对配置项');
    await user.click(screen.getByTestId('confirm-stop-before-write-btn'));
    expect(onStop).toHaveBeenCalledWith('DEL-1024-2', {
      expected_state_version: 20,
      reason: '需核对配置项',
    });
  });

  it('locks WRITE_UNKNOWN repo to read-only reconcile only (no retry button) and renders 4 previous MR branches', async () => {
    const user = userEvent.setup();
    const onReconcile = vi.fn();
    const repos: DeliveryRepoItem[] = [
      {
        delivery_id: 'DEL-1024-2',
        repo_key: 'shop-web',
        mode: 'REAL',
        action_kind: 'CREATE_MR',
        tested_commit: 'b72e901',
        target_branch: 'main',
        mr_ref: '!83',
        mr_url: 'https://gitlab.internal/shop-web/-/merge_requests/83',
        repo_status: 'MR_VERIFIED',
        merge_state: 'OPENED',
        observed_at: '2026-12-26T12:05:10Z',
        summary: '已核实',
      },
      {
        delivery_id: 'DEL-1024-2',
        repo_key: 'order-api',
        mode: 'REAL',
        action_kind: 'CREATE_MR',
        tested_commit: 'e51d209',
        target_branch: 'main',
        mr_ref: null,
        repo_status: 'WRITE_UNKNOWN',
        merge_state: 'UNKNOWN',
        summary: '建 MR 响应超时',
      },
    ];

    render(
      <>
        <DeliveryLedger repositories={repos} onReconcileRepo={onReconcile} onRefreshMergeStatus={vi.fn()} />
        <PreviousMrBranchCards
          repositories={[
            { repo_key: 'r-open', action_kind: 'UPDATE_MR', re_delivery_branch: 'UPDATE_OPEN_MR', tested_commit: 'a1', target_branch: 'main', frozen_target_head: 'h1', previous_mr_ref: '!11', has_delivery_permission: true },
            { repo_key: 'r-merged', action_kind: 'CREATE_MR', re_delivery_branch: 'CREATE_AFTER_MERGED', tested_commit: 'a2', target_branch: 'main', frozen_target_head: 'h2', previous_mr_ref: '!12', has_delivery_permission: true },
            { repo_key: 'r-closed', action_kind: 'CREATE_MR', re_delivery_branch: 'CREATE_AFTER_CLOSED', tested_commit: 'a3', target_branch: 'main', frozen_target_head: 'h3', previous_mr_ref: '!13', has_delivery_permission: true },
            { repo_key: 'r-ext', action_kind: 'UPDATE_MR', re_delivery_branch: 'BLOCKED_EXTERNAL_COMMITS', tested_commit: 'a4', target_branch: 'main', frozen_target_head: 'h4', previous_mr_ref: '!14', expected_source_head_sha: 'a31f02c', remote_source_head_sha: 'f92c110', external_commit_count: 2, has_delivery_permission: true },
          ]}
        />
      </>,
    );

    expect(screen.getByTestId('repo-status-order-api')).toHaveTextContent('! 写入未知 · 已锁止');
    expect(screen.queryByRole('button', { name: /重试推送|重复推送|自动合并|执行合并|立即合并/ })).toBeNull();
    await user.click(screen.getByTestId('reconcile-repo-btn-order-api'));
    expect(onReconcile).toHaveBeenCalledWith(expect.objectContaining({ repo_key: 'order-api' }));

    expect(screen.getByTestId('branch-card-r-open')).toHaveAttribute('data-branch-type', 'UPDATE_OPEN_MR');
    expect(screen.getByTestId('branch-card-r-merged')).toHaveAttribute('data-branch-type', 'CREATE_AFTER_MERGED');
    expect(screen.getByTestId('branch-card-r-closed')).toHaveAttribute('data-branch-type', 'CREATE_AFTER_CLOSED');
    const extCard = screen.getByTestId('branch-card-r-ext');
    expect(extCard).toHaveAttribute('data-branch-type', 'BLOCKED_EXTERNAL_COMMITS');
    expect(extCard).toHaveAttribute('role', 'alert');
    expect(screen.getByTestId('expected-head-r-ext')).toHaveTextContent('a31f02c');
    expect(screen.getByTestId('remote-head-r-ext')).toHaveTextContent('f92c110');
  });
});

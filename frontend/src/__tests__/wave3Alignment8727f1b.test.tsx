import { act, render, renderHook, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import type { DeliveryRepoItem, TaskDetailCore } from '../api/types';
import { ControlledWriteClient } from '../api/writeClient';
import { DeliveryPreflightPanel } from '../components/DeliveryPreflightPanel';
import { PartialDeliveryRecoveryCard } from '../components/PartialDeliveryRecoveryCard';
import { RealDeliveryConfirmPanel } from '../components/RealDeliveryConfirmPanel';
import { TaskEventStream } from '../sse/taskEventStream';
import { useTaskEventSubscription } from '../state/useTaskEventSubscription';

const baseRealTask: TaskDetailCore = {
  id: 'TASK-3001',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '8727f1b 真实交付联调对齐',
  external_source: 'JIRA-5001',
  stage_label: '待确认整单交付',
  state_version: 11,
  can_decide: true,
  readonly_workspace_only: false,
  active_delivery_id: 'DEL-SRV-99',
  delivery_status: 'PARTIAL_READY_FOR_DECISION',
  delivery_decision_id: 'DEC-SRV-99',
  delivery_preflight_id: 'PRE-SRV-99',
  delivery_binding_hash: 'sha256:srv-binding-99',
  approval_expires_at: new Date(Date.now() + 18 * 3600 * 1000).toISOString(),
};

describe('8727f1b 契约对齐回归 — 版本链、无 PRE-ACTIVE、逐仓分支与 SSE 去重', () => {
  it('chains resolve.state_version directly into execute.expected_state_version (never stale preflight version)', async () => {
    const user = userEvent.setup();
    const callOrder: string[] = [];
    const onConfirmReal = vi.fn().mockImplementation(async () => {
      callOrder.push('resolve');
      return {
        decision_id: 'DEC-SRV-99',
        resolution_id: 'RES-99',
        delivery_id: 'DEL-SRV-99',
        status: 'ACCEPTED',
        state_version: 12,
        approved_at: '2026-12-26T12:00:00Z',
        expires_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
        operation_id: 'op-res-99',
      };
    });
    const onExecuteReal = vi.fn().mockImplementation(async () => {
      callOrder.push('execute');
      return {
        delivery_id: 'DEL-SRV-99',
        mode: 'REAL',
        delivery_status: 'ALL_VERIFIED',
        real_remote_writes: 2,
        can_enter_acceptance: true,
        acceptance_decision_id: 'DEC-ACC-99',
        state_version: 13,
        repositories: [],
        operation_id: 'op-exec-99',
      };
    });

    render(
      <RealDeliveryConfirmPanel
        task={{ ...baseRealTask, state_version: 11, delivery_status: null }}
        decision={{
          id: 'DEC-SRV-99',
          decision_type: 'DELIVERY_CONFIRM_REAL',
          title: '确认真实交付',
          todo_version: 1,
          binding_hash: 'sha256:srv-binding-99',
        }}
        preflight={{
          preflight_id: 'PRE-SRV-99',
          decision_id: 'DEC-SRV-99',
          task_id: 'TASK-3001',
          revision_id: 'REV-1',
          run_id: 'RUN-1',
          state_version: 11,
          delivery_mode: 'REAL',
          ready: true,
          binding_hash: 'sha256:srv-binding-99',
          expires_at: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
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
              tested_commit: 'abc1234',
              target_branch: 'main',
              frozen_target_head: 'def5678',
              has_delivery_permission: true,
            },
          ],
          blocking_items: [],
        }}
        repositories={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onConfirmRealDecision={onConfirmReal}
        onExecuteRealDelivery={onExecuteReal}
        onRebuildPreflight={vi.fn()}
      />,
    );

    await user.click(screen.getByTestId('execute-real-delivery-btn'));
    expect(callOrder).toEqual(['resolve', 'execute']);
    expect(onExecuteReal).toHaveBeenCalledWith({
      expected_state_version: 12,
      decision_id: 'DEC-SRV-99',
      preflight_id: 'PRE-SRV-99',
      binding_hash: 'sha256:srv-binding-99',
      resume_missing_only: false,
    });
  });

  it('recovers server decision_id/preflight_id/binding_hash without PRE-ACTIVE and handles PUSHED MR-only resume', async () => {
    const user = userEvent.setup();
    const onExecuteReal = vi.fn().mockResolvedValue({
      delivery_id: 'DEL-SRV-99',
      mode: 'REAL',
      delivery_status: 'ALL_VERIFIED',
      real_remote_writes: 1,
      can_enter_acceptance: true,
      state_version: 14,
      repositories: [],
      operation_id: 'op-resume',
    });

    const repos: DeliveryRepoItem[] = [
      {
        delivery_id: 'DEL-OLD-01',
        repo_key: 'stale-repo',
        mode: 'REAL',
        action_kind: 'CREATE_MR',
        tested_commit: '0000000',
        target_branch: 'main',
        mr_ref: null,
        repo_status: 'WRITE_UNKNOWN',
        merge_state: 'UNKNOWN',
        summary: '旧交付历史不应污染当前 active_delivery_id',
      },
      {
        delivery_id: 'DEL-SRV-99',
        repo_key: 'shop-web',
        mode: 'REAL',
        action_kind: 'CREATE_MR',
        tested_commit: 'abc1234',
        target_branch: 'main',
        mr_ref: '!83',
        repo_status: 'MR_VERIFIED',
        merge_state: 'OPENED',
        summary: '已核实',
      },
      {
        delivery_id: 'DEL-SRV-99',
        repo_key: 'order-api',
        mode: 'REAL',
        action_kind: 'CREATE_MR',
        tested_commit: 'def5678',
        target_branch: 'main',
        mr_ref: null,
        repo_status: 'PUSHED',
        merge_state: 'NOT_DELIVERED',
        summary: '分支已推送，仅缺 MR',
      },
    ];

    const { rerender } = render(
      <DeliveryPreflightPanel
        task={baseRealTask}
        revision={{
          id: 'REV-1',
          revision_no: 1,
          goal: 'goal',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'REAL',
          fix_rounds_used: 0,
          fix_rounds_limit: 3,
          acceptance_criteria: [],
        }}
        decision={null}
        repositories={repos}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRunPreflight={vi.fn()}
        onExecuteSimulation={vi.fn()}
        onExecuteRealDelivery={onExecuteReal}
      />,
    );

    // 应按 active_delivery_id 过滤掉旧交付的 WRITE_UNKNOWN，并识别 PUSHED 为仅补建 MR（严禁重复推送）
    expect(screen.queryByTestId('write-unknown-lock-banner')).toBeNull();
    expect(screen.getByTestId('pushed-mr-only-notice')).toHaveTextContent('resume_missing_only=true');
    expect(screen.getByTestId('resume-missing-repos-btn')).toHaveTextContent('仅补建缺失 MR');

    await user.click(screen.getByTestId('resume-missing-repos-btn'));
    expect(onExecuteReal).toHaveBeenCalledWith({
      expected_state_version: 11,
      decision_id: 'DEC-SRV-99',
      preflight_id: 'PRE-SRV-99',
      binding_hash: 'sha256:srv-binding-99',
      resume_missing_only: true,
      repo_keys: ['order-api'],
    });
    expect(JSON.stringify(onExecuteReal.mock.calls)).not.toContain('PRE-ACTIVE');

    // 当服务端持久化绑定缺失时，严禁构造 PRE-ACTIVE，必须禁用补交按钮
    rerender(
      <DeliveryPreflightPanel
        task={{ ...baseRealTask, delivery_preflight_id: null, delivery_binding_hash: null }}
        revision={{
          id: 'REV-1',
          revision_no: 1,
          goal: 'goal',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'REAL',
          fix_rounds_used: 0,
          fix_rounds_limit: 3,
          acceptance_criteria: [],
        }}
        decision={null}
        repositories={repos}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRunPreflight={vi.fn()}
        onExecuteSimulation={vi.fn()}
        onExecuteRealDelivery={onExecuteReal}
      />,
    );
    expect(screen.getByTestId('missing-resume-binding-notice')).toBeInTheDocument();
    expect(screen.getByTestId('resume-missing-repos-btn')).toBeDisabled();
  });

  it('blocks resume/terminate when any repo is IN_FLIGHT and requires verifying progress first', async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    render(
      <PartialDeliveryRecoveryCard
        task={baseRealTask}
        deliveryId="DEL-SRV-99"
        repositories={[
          {
            delivery_id: 'DEL-SRV-99',
            repo_key: 'order-api',
            mode: 'REAL',
            action_kind: 'CREATE_MR',
            tested_commit: 'def5678',
            target_branch: 'main',
            mr_ref: null,
            repo_status: 'IN_FLIGHT',
            merge_state: 'NOT_DELIVERED',
            summary: '推送中',
          },
        ]}
        canResumeMissing
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onResumeMissingRepos={vi.fn()}
        onTerminatePartial={vi.fn()}
        onRefreshState={onRefresh}
      />,
    );

    expect(screen.getByTestId('in-flight-verify-banner')).toHaveTextContent('严禁盲目重复推送');
    expect(screen.queryByTestId('resume-missing-repos-btn')).toBeNull();
    await user.click(screen.getByTestId('in-flight-refresh-btn'));
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it('sends empty {} on refreshMergeStatus and deduplicates replayed del-*/lease-* SSE frames without advancing cursor', async () => {
    const sentBodies: unknown[] = [];
    const fetchMock = vi.fn().mockImplementation(async (_url: string, init?: RequestInit) => {
      sentBodies.push(init?.body ? JSON.parse(String(init.body)) : undefined);
      return new Response(
        JSON.stringify({ delivery_id: 'DEL-SRV-99', repositories: [], operation_id: 'op-ref' }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    });
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const writeClient = new ControlledWriteClient({ authClient: auth, fetchImpl: fetchMock });
    await writeClient.refreshMergeStatus('TASK-3001', 'DEL-SRV-99', {});
    expect(sentBodies[0]).toEqual({});

    // 测试 useTaskEventSubscription 对重放的 del-a173 / lease-b126 去重且不覆盖数字游标
    let streamCtrl!: ReadableStreamDefaultController<Uint8Array>;
    const encoder = new TextEncoder();
    const sseFetch = vi.fn().mockResolvedValue(
      new Response(
        new ReadableStream<Uint8Array>({
          start(c) {
            streamCtrl = c;
          },
        }),
        { status: 200, headers: { 'content-type': 'text/event-stream' } },
      ),
    );
    const loadTask = vi.fn().mockResolvedValue(true);
    const loadLists = vi.fn().mockResolvedValue({ firstTaskId: 'TASK-3001', ok: true });
    const loadAcc = vi.fn().mockResolvedValue(undefined);
    const onAppend = vi.fn();
    const onRevoked = vi.fn();
    const onRefreshAll = vi.fn().mockResolvedValue(undefined);
    const epochRef = { current: 1 };
    let capturedStream!: TaskEventStream;
    const createStream = (opts: ConstructorParameters<typeof TaskEventStream>[0]) => {
      capturedStream = new TaskEventStream({ ...opts, fetchImpl: sseFetch });
      return capturedStream;
    };

    const { unmount } = renderHook(() =>
      useTaskEventSubscription({
        subscribedTaskId: 'TASK-3001',
        actorId: 'wang',
        revocationNotice: null,
        initialLastSeq: '42',
        authClient: auth,
        epochRef,
        createEventStream: createStream,
        loadTaskAuthoritativeState: loadTask,
        loadWorkspaceLists: loadLists,
        loadAcceptanceAndRetention: loadAcc,
        onAppendTimelineEvent: onAppend,
        onRevoked,
        onRefreshAll,
      }),
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    const dupFrame =
      'id: del-a173\nevent: delivery_repo_updated\ndata: {"task_id":"TASK-3001","delivery_id":"DEL-SRV-99","repo_key":"shop-web","repo_status":"MR_VERIFIED","delivery_status":"IN_PROGRESS","state_version":13}\n\n' +
      'id: del-a173\nevent: delivery_repo_updated\ndata: {"task_id":"TASK-3001","delivery_id":"DEL-SRV-99","repo_key":"shop-web","repo_status":"MR_VERIFIED","delivery_status":"IN_PROGRESS","state_version":13}\n\n' +
      'id: lease-b126\nevent: acceptance_lease_updated\ndata: {"task_id":"TASK-3001","lease_id":"L-1","status":"STOPPED_EXPIRED","ready_at":"2026-12-26T00:00:00Z","expires_at":"2026-12-27T00:00:00Z"}\n\n' +
      'id: lease-b126\nevent: acceptance_lease_updated\ndata: {"task_id":"TASK-3001","lease_id":"L-1","status":"STOPPED_EXPIRED","ready_at":"2026-12-26T00:00:00Z","expires_at":"2026-12-27T00:00:00Z"}\n\n';
    act(() => {
      streamCtrl.enqueue(encoder.encode(dupFrame));
    });
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    // 每个重复通知 ID 仅触发一次只读重拉（del-a173 一次 + lease-b126 一次 = 共 2 次），数字游标保持 42
    expect(loadTask).toHaveBeenCalledTimes(2);
    expect(loadAcc).toHaveBeenCalledTimes(2);
    expect(capturedStream.getLastEventId()).toBe('42');
    unmount();
  });
});

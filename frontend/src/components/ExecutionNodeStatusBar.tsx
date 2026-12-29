import {
  executionNodeStatusMeta,
  type ExecutionNodeSummary,
  type OutboxDispatchStatus,
} from '../api/executionNodeTypes';
import type { TaskDetailCore, TaskRunDetail } from '../api/types';
import type { ExecutionView, TaskOperationRequest } from '../api/wave2Types';

export interface ExecutionNodeStatusBarProps {
  task: TaskDetailCore;
  execution: ExecutionView | null;
  runs: TaskRunDetail[];
  projectNodes?: ExecutionNodeSummary[];
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onSubmitOperation: (body: TaskOperationRequest) => Promise<void>;
  onRefreshState: () => Promise<void>;
  onNavigateToVerify?: () => void;
}

function outboxBadgeMeta(status: OutboxDispatchStatus): { label: string; className: string } {
  switch (status) {
    case 'ACKED':
      return { label: 'Outbox: ACKED', className: 'badge-ok' };
    case 'PENDING':
    case 'DISPATCHING':
    case 'RECONCILING':
      return { label: `! Outbox: 待对账 (${status})`, className: 'badge-warn' };
    case 'FAILED':
      return { label: '✕ Outbox: 派发失败', className: 'badge-danger' };
    default:
      return { label: `Outbox: ${status}`, className: 'badge-neutral' };
  }
}

/**
 * 执行节点与 Temporal 调度状态条：
 * - 正常态：紧凑单行展示节点状态、Temporal / LOCAL_TICK 调度芯片、Outbox 对账态、槽位与心跳；
 * - 异常态：自动展开 EXECUTION_NODE_OFFLINE（保持原节点绑定，绝不静默迁移 + 未扣修复次数）
 *   或 TEMPORAL_DISPATCH_FAILED（命令保留控制面 Outbox 待对账补发 + 未扣修复次数）；
 * - 所有写操作受 SSE 断线与撤权双重硬锁止；旧后端缺失新增字段时优雅降级为 LOCAL_TICK。
 */
export function ExecutionNodeStatusBar({
  task,
  execution,
  runs,
  projectNodes = [],
  fixRoundsUsed,
  fixRoundsLimit,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onSubmitOperation,
  onRefreshState,
  onNavigateToVerify,
}: ExecutionNodeStatusBarProps) {
  const activeRun = runs.find((r) => r.id === task.active_run_id) ?? runs[0] ?? null;
  const nodeId = execution?.node_id ?? activeRun?.node_id ?? null;
  const temporal = execution?.temporal_dispatch ?? null;
  const lastNodeError = execution?.last_node_error ?? null;

  const hasNodeSignal = Boolean(
    nodeId ||
      execution?.node_status ||
      temporal ||
      lastNodeError ||
      execution?.node_online === false,
  );
  if (!hasNodeSignal) {
    return null;
  }

  const matchedNode = nodeId ? projectNodes.find((n) => n.node_id === nodeId) ?? null : null;
  const effectiveStatus =
    execution?.node_status ??
    (lastNodeError?.code === 'EXECUTION_NODE_OFFLINE'
      ? 'OFFLINE'
      : lastNodeError?.code === 'EXECUTION_NODE_DRAINING'
        ? 'DRAINING'
        : execution?.node_online === false
          ? 'OFFLINE'
          : matchedNode?.status ?? 'ONLINE');

  const statusMeta = executionNodeStatusMeta(effectiveStatus);
  const dispatchMode = temporal?.dispatch_mode ?? 'LOCAL_TICK';
  const outboxMeta = temporal ? outboxBadgeMeta(temporal.outbox_status) : null;

  const isOffline =
    effectiveStatus === 'OFFLINE' || lastNodeError?.code === 'EXECUTION_NODE_OFFLINE';
  const isTemporalFailed =
    lastNodeError?.code === 'TEMPORAL_DISPATCH_FAILED' ||
    temporal?.outbox_status === 'FAILED';
  const isDraining =
    effectiveStatus === 'DRAINING' || lastNodeError?.code === 'EXECUTION_NODE_DRAINING';

  const writeDisabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;
  const availableActions = Array.isArray(execution?.available_actions)
    ? execution.available_actions
    : [];
  const canRetry = availableActions.includes('RETRY');
  const heartbeatText = lastNodeError?.last_heartbeat_at ?? matchedNode?.last_heartbeat_at ?? temporal?.last_dispatched_at ?? null;

  return (
    <section
      className="node-status-shell stack-8"
      data-testid="execution-node-status-bar"
      data-node-status={effectiveStatus}
      data-dispatch-mode={dispatchMode}
      aria-label="独立执行节点与调度状态"
    >
      <div className="node-status-strip">
        <div className="node-status-chips">
          <span
            className={`badge ${statusMeta.badgeClass}`}
            data-testid="execution-node-status-badge"
          >
            {statusMeta.symbol} 执行节点 {nodeId ?? '未绑定'}
          </span>

          {dispatchMode === 'TEMPORAL' ? (
            <span className="badge badge-accent mono" data-testid="dispatch-mode-chip">
              Temporal{temporal?.workflow_id ? ` · ${temporal.workflow_id}` : ''}
            </span>
          ) : (
            <span className="code-chip mono" data-testid="dispatch-mode-chip">
              LOCAL_TICK（本地轮询）
            </span>
          )}

          {outboxMeta ? (
            <span className={`badge ${outboxMeta.className} mono`} data-testid="outbox-status-chip">
              {outboxMeta.label}
            </span>
          ) : null}
        </div>

        <div className="node-status-meta mono tabular">
          {matchedNode ? (
            <span data-testid="node-slots-meta">
              槽位 {matchedNode.active_runs}/{matchedNode.max_concurrency}
            </span>
          ) : null}
          {heartbeatText ? (
            <span data-testid="node-heartbeat-meta">心跳 {heartbeatText}</span>
          ) : null}
        </div>
      </div>

      <div className="sr-only" aria-live="polite" data-testid="execution-node-live-region">
        执行节点 {nodeId ?? '默认'} 状态：{statusMeta.label}，调度模式：{dispatchMode}
      </div>

      {isOffline ? (
        <div
          className="ai-recovery-card is-danger stack-8"
          role="alert"
          data-testid="node-offline-alert"
        >
          <div className="ai-recovery-head">
            <strong className="ai-recovery-title">
              <span aria-hidden="true">✕</span>
              <span>
                绑定执行节点 <span className="mono">{nodeId ?? '未知节点'}</span> 已离线（保持原节点绑定，绝不静默迁移）
              </span>
            </strong>
            <span className="badge badge-ok" data-testid="node-error-no-fix-deduct-badge">
              ✓ 未扣除 3 轮自动修复次数（当前已用 {fixRoundsUsed}/{fixRoundsLimit}）
            </span>
          </div>
          <p className="ai-recovery-body">
            {lastNodeError?.message ??
              '执行节点心跳超时离线；为防止带工作区状态的活动 Run 产生双写漂移，平台保持原节点粘性绑定，绝不静默迁移至其他节点。'}
          </p>
          <div className="ai-recovery-meta mono">
            <span>错误码：EXECUTION_NODE_OFFLINE</span>
            {heartbeatText ? <span>最后心跳：{heartbeatText}</span> : null}
            <span>counts_against_fix_limit: false</span>
          </div>
          <div className="ai-recovery-actions">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="node-offline-refresh-btn"
              onClick={() => void onRefreshState()}
            >
              刷新节点心跳
            </button>
            {canRetry ? (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                data-testid="node-offline-retry-btn"
                disabled={writeDisabled}
                onClick={() =>
                  void onSubmitOperation({
                    expected_state_version: task.state_version,
                    action: 'RETRY',
                    reason: '原执行节点心跳恢复后原地继续执行',
                  })
                }
              >
                节点已恢复，原地继续
              </button>
            ) : null}
            {onNavigateToVerify ? (
              <button
                type="button"
                className="btn btn-danger-outline btn-sm"
                data-testid="node-offline-cancel-nav-btn"
                onClick={onNavigateToVerify}
              >
                取消任务（须运维核实停机）
              </button>
            ) : null}
          </div>
        </div>
      ) : null}

      {!isOffline && isTemporalFailed ? (
        <div
          className="ai-recovery-card is-warn stack-8"
          role="status"
          aria-live="polite"
          data-testid="temporal-dispatch-failed-alert"
        >
          <div className="ai-recovery-head">
            <strong className="ai-recovery-title">
              <span aria-hidden="true">!</span>
              <span>Temporal 调度派发失败（命令已安全保留在控制面 Outbox 待对账补发）</span>
            </strong>
            <span className="badge badge-ok" data-testid="temporal-error-no-fix-deduct-badge">
              ✓ 未扣除 3 轮自动修复次数（当前已用 {fixRoundsUsed}/{fixRoundsLimit}）
            </span>
          </div>
          <p className="ai-recovery-body">
            {lastNodeError?.message ??
              'Temporal 工作流调度通道暂不可达；命令已落盘至 PG Outbox，按幂等 command_key 对账补发，绝不产生重复 Run。'}
          </p>
          <div className="ai-recovery-meta mono">
            <span>错误码：TEMPORAL_DISPATCH_FAILED</span>
            {temporal?.task_queue ? <span>队列：{temporal.task_queue}</span> : null}
            <span>counts_against_fix_limit: false</span>
          </div>
          <div className="ai-recovery-actions">
            {canRetry ? (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                data-testid="temporal-retry-dispatch-btn"
                disabled={writeDisabled}
                onClick={() =>
                  void onSubmitOperation({
                    expected_state_version: task.state_version,
                    action: 'RETRY',
                    reason: '手动触发 Outbox 对账并重试 Temporal 派发',
                  })
                }
              >
                原地重试派发
              </button>
            ) : null}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="temporal-refresh-btn"
              onClick={() => void onRefreshState()}
            >
              刷新调度状态
            </button>
          </div>
        </div>
      ) : null}

      {!isOffline && !isTemporalFailed && isDraining ? (
        <div
          className="ai-recovery-card is-warn stack-6"
          role="status"
          aria-live="polite"
          data-testid="node-draining-notice"
        >
          <div className="ai-recovery-head">
            <strong className="ai-recovery-title">
              <span aria-hidden="true">!</span>
              <span>绑定执行节点 {nodeId} 正处于优雅下线（DRAINING）</span>
            </strong>
            <span className="badge badge-ok">
              ✓ 未扣除 3 轮自动修复次数（{fixRoundsUsed}/{fixRoundsLimit}）
            </span>
          </div>
          <p className="ai-recovery-body">
            该节点已停止接纳新执行，当前在途 Run 将继续原位安全收尾，不静默迁移至其他节点。
          </p>
        </div>
      ) : null}
    </section>
  );
}

export default ExecutionNodeStatusBar;

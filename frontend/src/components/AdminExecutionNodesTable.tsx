import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import {
  executionNodeStatusMeta,
  type AdminExecutionNodesResponse,
  type DrainExecutionNodeRequest,
  type ExecutionNodeSummary,
} from '../api/executionNodeTypes';

export interface AdminExecutionNodesTableProps {
  canViewNodes: boolean;
  canDrainNodes: boolean;
  connectionLocked?: boolean;
  writeBusy?: boolean;
  apiClient: ReadOnlyApiClient;
  onDrainNode?: (nodeId: string, body: DrainExecutionNodeRequest) => Promise<void>;
}

type NodesState =
  | { kind: 'loading' }
  | { kind: 'ready'; data: AdminExecutionNodesResponse }
  | { kind: 'not_enabled' }
  | { kind: 'error'; message: string };

function formatCapabilityLabel(cap: string): string {
  const low = cap.toLowerCase();
  if (low === 'docker') return 'Docker';
  if (low === 'cli_agent:engineer') return 'Engineer CLI';
  if (low === 'browser:playwright_chromium') return 'Playwright';
  if (low === 'browser:ego_lite') return 'Ego Lite';
  if (low === 'snapshot') return 'Snapshot';
  return cap;
}

/**
 * 管理中心独立执行节点 5 列表格（按需 React.lazy 挂载）：
 * - 严格治理门禁，普通研发完全不可见，绝不渲染任何他人任务代办按钮；
 * - 获授权运维/管理员可执行 [优雅下线] / [恢复接单] 二次确认（POST /v2/admin/execution-nodes/{node_id}/drain）；
 * - 旧后端返回 404/501 时静默降级为中性说明，不报红错。
 */
export function AdminExecutionNodesTable({
  canViewNodes,
  canDrainNodes,
  connectionLocked = false,
  writeBusy = false,
  apiClient,
  onDrainNode,
}: AdminExecutionNodesTableProps) {
  const [state, setState] = useState<NodesState>({ kind: 'loading' });
  const [refreshing, setRefreshing] = useState(false);
  const [pendingAction, setPendingAction] = useState<{
    node: ExecutionNodeSummary;
    action: 'DRAIN' | 'RESUME';
  } | null>(null);
  const [reason, setReason] = useState('');
  const [modalError, setModalError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const loadNodes = useCallback(
    async (signal?: AbortSignal) => {
      setRefreshing(true);
      try {
        const res = await apiClient.getAdminExecutionNodes(signal);
        if (signal?.aborted) return;
        if (!res.available) {
          setState({ kind: 'not_enabled' });
          return;
        }
        setState({ kind: 'ready', data: res.data });
      } catch (err) {
        if (signal?.aborted || (err instanceof DOMException && err.name === 'AbortError')) return;
        setState({ kind: 'error', message: '暂无法读取独立执行节点集群台账，请稍后点击刷新。' });
      } finally {
        if (!signal?.aborted) setRefreshing(false);
      }
    },
    [apiClient],
  );

  useEffect(() => {
    if (!canViewNodes) return;
    const ctrl = new AbortController();
    void loadNodes(ctrl.signal);
    return () => ctrl.abort();
  }, [canViewNodes, loadNodes]);

  useEffect(() => {
    if (!pendingAction) return;
    prevFocusRef.current = document.activeElement as HTMLElement | null;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setPendingAction(null);
        setModalError(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.removeEventListener('keydown', onKeyDown);
      prevFocusRef.current?.focus();
    };
  }, [pendingAction]);

  if (!canViewNodes) return null;

  const openConfirmModal = (node: ExecutionNodeSummary, action: 'DRAIN' | 'RESUME') => {
    setPendingAction({ node, action });
    setReason('');
    setModalError(null);
  };

  const handleConfirmDrain = async () => {
    if (!pendingAction || !onDrainNode) return;
    if (!reason.trim()) {
      setModalError('请填写运维操作原因（将记入不可篡改审计台账）。');
      return;
    }
    setModalError(null);
    setSubmitting(true);
    try {
      await onDrainNode(pendingAction.node.node_id, {
        action: pendingAction.action,
        reason: reason.trim(),
      });
      setPendingAction(null);
      setReason('');
      await loadNodes();
    } catch (err) {
      setModalError(err instanceof Error ? err.message : '操作提交失败，请重试。');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="flat-section stack-12" data-testid="admin-execution-nodes-panel">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h3 className="section-title">独立执行节点集群台账（5 列运维视图）</h3>
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
            <span className="mono">GET /v2/admin/execution-nodes</span> · 仅展示脱敏槽位与驱动能力，绝不透出内网反代凭据或授予任务代办权
          </div>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={refreshing}
          data-testid="execution-nodes-refresh-btn"
          onClick={() => void loadNodes()}
        >
          {refreshing ? '刷新中...' : '刷新节点台账'}
        </button>
      </div>

      {state.kind === 'loading' ? (
        <div className="empty-state" data-testid="execution-nodes-loading">
          正在读取独立执行节点集群状态...
        </div>
      ) : null}

      {state.kind === 'not_enabled' ? (
        <div className="callout-strip" data-testid="execution-nodes-not-enabled">
          当前控制面未启用 <span className="mono">/v2/admin/execution-nodes</span> 独立执行节点协议（处于兼容模式），不影响基础探针核查。
        </div>
      ) : null}

      {state.kind === 'error' ? (
        <div className="callout-strip" data-testid="execution-nodes-error">
          {state.message}
        </div>
      ) : null}

      {state.kind === 'ready' ? (
        <>
          <div className="ai-meta-chips" data-testid="execution-nodes-summary">
            <span className="badge badge-ok mono tabular">✓ 在线 {state.data.summary.online}</span>
            <span className="badge badge-warn mono tabular">! 优雅下线中 {state.data.summary.draining}</span>
            <span className="badge badge-danger mono tabular">✕ 离线 {state.data.summary.offline}</span>
            <span className="code-chip mono tabular">
              槽位 {state.data.summary.used_slots}/{state.data.summary.total_slots}
            </span>
          </div>

          {state.data.items.length === 0 ? (
            <div className="empty-state" data-testid="execution-nodes-empty">
              当前暂无已注册的独立执行节点。
            </div>
          ) : (
            <div className="table-wrap">
              <table className="responsive-table" data-testid="execution-nodes-table">
                <thead>
                  <tr>
                    <th>节点 ID / 部署形态</th>
                    <th>在线态</th>
                    <th>并发槽位</th>
                    <th>能力与驱动芯片</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {state.data.items.map((node) => {
                    const meta = executionNodeStatusMeta(node.status);
                    const chips = Array.from(
                      new Set([
                        ...(node.docker_ready ? ['Docker'] : []),
                        ...node.capabilities.map(formatCapabilityLabel),
                        ...node.browser_runners.map((b) =>
                          b === 'ego_lite' ? 'Ego Lite' : b === 'playwright_chromium' ? 'Playwright' : 'Stub',
                        ),
                      ]),
                    );
                    const actionDisabled = connectionLocked || writeBusy || submitting || !onDrainNode;
                    return (
                      <tr key={node.node_id} data-testid={`execution-node-row-${node.node_id}`}>
                        <td className="cell-primary">
                          <div className="mono" style={{ fontWeight: 600 }}>{node.node_id}</div>
                          <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                            {node.deployment_mode} · {node.temporal_task_queue}
                          </div>
                        </td>
                        <td data-label="在线态">
                          <span
                            className={`badge ${meta.badgeClass}`}
                            data-testid={`execution-node-status-${node.node_id}`}
                            data-status={node.status}
                          >
                            {meta.label}
                          </span>
                          {node.last_heartbeat_at ? (
                            <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
                              {node.last_heartbeat_at}
                            </div>
                          ) : null}
                        </td>
                        <td data-label="并发槽位" className="mono tabular">
                          {node.active_runs}/{node.max_concurrency}
                        </td>
                        <td data-label="能力与驱动">
                          <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap' }}>
                            {chips.length > 0 ? (
                              chips.map((cap) => (
                                <span key={cap} className="code-chip">
                                  {cap}
                                </span>
                              ))
                            ) : (
                              <span className="st-muted">—</span>
                            )}
                          </div>
                        </td>
                        <td data-label="操作" className="cell-action">
                          {canDrainNodes ? (
                            node.status === 'ONLINE' ? (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                disabled={actionDisabled}
                                data-testid={`drain-node-btn-${node.node_id}`}
                                onClick={() => openConfirmModal(node, 'DRAIN')}
                              >
                                优雅下线
                              </button>
                            ) : node.status === 'DRAINING' ? (
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                disabled={actionDisabled}
                                data-testid={`resume-node-btn-${node.node_id}`}
                                onClick={() => openConfirmModal(node, 'RESUME')}
                              >
                                恢复接单
                              </button>
                            ) : (
                              <span className="st-muted" style={{ fontSize: 12 }}>离线只读</span>
                            )
                          ) : (
                            <span className="st-muted" style={{ fontSize: 12 }}>仅只读观测</span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : null}

      {pendingAction ? (
        <div
          className="modal-backdrop"
          role="presentation"
          data-testid="drain-node-confirm-modal"
          onClick={(e) => {
            if (e.target === e.currentTarget) setPendingAction(null);
          }}
        >
          <div
            ref={dialogRef}
            className="modal-card stack-16"
            role="dialog"
            aria-modal="true"
            aria-labelledby="drain-node-modal-title"
          >
            <h3 id="drain-node-modal-title" className="section-title">
              {pendingAction.action === 'DRAIN'
                ? `确认将节点 ${pendingAction.node.node_id} 优雅下线？`
                : `确认恢复节点 ${pendingAction.node.node_id} 接单？`}
            </h3>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              {pendingAction.action === 'DRAIN'
                ? `优雅下线将停止向 ${pendingAction.node.node_id} 派发新 Run；当前 ${pendingAction.node.active_runs} 个在途执行保持原节点粘性继续安全收尾，不静默漂移、不扣修复次数。`
                : `恢复接单后，控制面将重新允许向 ${pendingAction.node.node_id} 派发新执行（最大并发槽位 ${pendingAction.node.max_concurrency}）。`}
            </p>
            <div className="stack-8">
              <label htmlFor="drain-node-reason-input" className="field-label">
                操作原因（必填，记入审计日志）
              </label>
              <input
                id="drain-node-reason-input"
                className="input"
                data-testid="drain-node-reason-input"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="例如：维护升级 Docker 运行时镜像或 Ego Lite 守护进程"
                autoFocus
              />
              {modalError ? (
                <div className="field-error" role="alert">
                  {modalError}
                </div>
              ) : null}
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="cancel-drain-node-btn"
                onClick={() => setPendingAction(null)}
              >
                取消
              </button>
              <button
                type="button"
                className={pendingAction.action === 'DRAIN' ? 'btn btn-danger-outline btn-sm' : 'btn btn-primary btn-sm'}
                disabled={submitting || connectionLocked}
                data-testid="confirm-drain-node-btn"
                onClick={() => void handleConfirmDrain()}
              >
                {submitting
                  ? '提交中...'
                  : pendingAction.action === 'DRAIN'
                    ? '确认优雅下线'
                    : '确认恢复接单'}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}

export default AdminExecutionNodesTable;

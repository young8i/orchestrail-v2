import { useState } from 'react';
import type { DeliveryRepoItem } from '../api/types';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { useWorkspace } from '../state/workspaceStore';

type DeliveryFilter = 'all' | 'unknown' | 'pending' | 'verified' | 'simulated' | 'noop';

export function DeliveryCenterView() {
  const {
    authSession,
    deliveries,
    deliveriesSummary,
    isConnectionLocked,
    writeActions,
    openTask,
    refreshAll,
  } = useWorkspace();
  const [filter, setFilter] = useState<DeliveryFilter>('all');

  const actorName = authSession.actor?.name ?? '当前用户';

  const filtered = deliveries.filter((repo) => {
    if (filter === 'unknown') {
      return repo.repo_status === 'WRITE_UNKNOWN' || repo.repo_status === 'UNKNOWN';
    }
    if (filter === 'pending') {
      return (
        repo.action_kind !== 'PLANNED_NOOP' &&
        repo.mode !== 'SIMULATION' &&
        repo.repo_status !== 'MR_VERIFIED' &&
        repo.repo_status !== 'REUSED_MR'
      );
    }
    if (filter === 'verified') {
      return repo.repo_status === 'MR_VERIFIED' || repo.repo_status === 'REUSED_MR';
    }
    if (filter === 'simulated') {
      return repo.mode === 'SIMULATION' || repo.repo_status === 'SIMULATED';
    }
    if (filter === 'noop') {
      return repo.action_kind === 'PLANNED_NOOP';
    }
    return true;
  });

  const handleReconcile = async (repo: DeliveryRepoItem) => {
    if (!repo.task_id || !repo.delivery_id) return;
    await writeActions.reconcileDeliveryRepo(repo.task_id, repo.delivery_id, repo.repo_key, {
      expected_state_version: 0,
    });
  };

  const handleRefreshMerge = async (repo: DeliveryRepoItem) => {
    if (!repo.task_id || !repo.delivery_id) return;
    await writeActions.refreshMergeStatus(repo.task_id, repo.delivery_id, {
      repo_keys: [repo.repo_key],
    });
  };

  return (
    <div className="stack-24" data-testid="view-delivery">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">交付中心</h1>
          <div className="page-meta">
            <span>仅索引 {actorName} 本人可访问任务的逐仓交付记录</span>
            {deliveriesSummary ? (
              <span className="delivery-summary-line mono" data-testid="deliveries-summary-chip">
                <span className={`summary-metric ${deliveriesSummary.pending_confirm > 0 ? 'summary-metric-accent' : ''}`}>
                  待确认 {deliveriesSummary.pending_confirm}
                </span>
                <span className="summary-sep">·</span>
                <span className="summary-metric">已核实 MR {deliveriesSummary.verified_mr}</span>
                <span className="summary-sep">·</span>
                <span className={`summary-metric ${deliveriesSummary.unknown_reconcile > 0 ? 'summary-metric-warn' : ''}`}>
                  待对账 {deliveriesSummary.unknown_reconcile}
                </span>
                <span className="summary-sep">·</span>
                <span className="summary-metric">部分交付 {deliveriesSummary.partial}</span>
                <span className="summary-sep">·</span>
                <span className="summary-metric">模拟 {deliveriesSummary.simulated}</span>
              </span>
            ) : null}
          </div>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
          刷新台账
        </button>
      </div>

      <div className="filter-chips">
        <button
          type="button"
          className={`chip-btn ${filter === 'all' ? 'active' : ''}`}
          onClick={() => setFilter('all')}
        >
          全部 ({deliveries.length})
        </button>
        <button
          type="button"
          className={`chip-btn ${filter === 'unknown' ? 'active' : ''}`}
          data-testid="delivery-filter-unknown"
          onClick={() => setFilter('unknown')}
        >
          写入未知 · 待对账
        </button>
        <button
          type="button"
          className={`chip-btn ${filter === 'pending' ? 'active' : ''}`}
          onClick={() => setFilter('pending')}
        >
          待确认 / 待补交
        </button>
        <button
          type="button"
          className={`chip-btn ${filter === 'verified' ? 'active' : ''}`}
          onClick={() => setFilter('verified')}
        >
          已核实 MR
        </button>
        <button
          type="button"
          className={`chip-btn ${filter === 'simulated' ? 'active' : ''}`}
          onClick={() => setFilter('simulated')}
        >
          模拟交付（零写入）
        </button>
        <button
          type="button"
          className={`chip-btn ${filter === 'noop' ? 'active' : ''}`}
          onClick={() => setFilter('noop')}
        >
          无需改动
        </button>
      </div>

      <DeliveryLedger
        repositories={filtered}
        title="本人逐仓交付结果与只读合并追踪"
        showTaskColumn
        actionDisabled={isConnectionLocked || writeActions.writeBusy}
        onOpenTask={(taskId) => openTask(taskId, 'delivery')}
        onReconcileRepo={handleReconcile}
        onRefreshMergeStatus={handleRefreshMerge}
      />
    </div>
  );
}

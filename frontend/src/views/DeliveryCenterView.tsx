import { useState } from 'react';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { useWorkspace } from '../state/workspaceStore';

type DeliveryFilter = 'all' | 'pending' | 'verified' | 'noop';

export function DeliveryCenterView() {
  const { authSession, deliveries, deliveriesSummary, openTask, refreshAll } = useWorkspace();
  const [filter, setFilter] = useState<DeliveryFilter>('all');

  const actorName = authSession.actor?.name ?? '当前用户';

  const filtered = deliveries.filter((repo) => {
    if (filter === 'pending') {
      return repo.action_kind !== 'PLANNED_NOOP' && repo.repo_status !== 'MR_VERIFIED';
    }
    if (filter === 'verified') {
      return repo.repo_status === 'MR_VERIFIED';
    }
    if (filter === 'noop') {
      return repo.action_kind === 'PLANNED_NOOP';
    }
    return true;
  });

  return (
    <div className="stack-24" data-testid="view-delivery">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">交付中心</h1>
          <div className="page-meta">
            <span>
              仅索引 {actorName} 本人可访问任务的逐仓交付台账（来自 <span className="mono">/v2/deliveries</span>）
            </span>
            {deliveriesSummary ? (
              <span className="code-chip">
                待确认 {deliveriesSummary.pending_confirm} · 已核实 MR {deliveriesSummary.verified_mr} · 待对账 {deliveriesSummary.unknown_reconcile} · 模拟 {deliveriesSummary.simulated}
              </span>
            ) : null}
          </div>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
          只读刷新台账
        </button>
      </div>

      <div className="filter-chips">
        <button
          type="button"
          className={`chip-btn ${filter === 'all' ? 'active' : ''}`}
          onClick={() => setFilter('all')}
        >
          全部（{deliveries.length}）
        </button>
        <button
          type="button"
          className={`chip-btn ${filter === 'pending' ? 'active' : ''}`}
          onClick={() => setFilter('pending')}
        >
          待确认 / 待核对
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
          className={`chip-btn ${filter === 'noop' ? 'active' : ''}`}
          onClick={() => setFilter('noop')}
        >
          无需改动（PLANNED_NOOP）
        </button>
      </div>

      <DeliveryLedger
        repositories={filtered}
        title="本人逐仓交付结果"
        showTaskColumn
        onOpenTask={(taskId) => openTask(taskId, 'delivery')}
      />
    </div>
  );
}

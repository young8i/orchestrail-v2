import { useEffect, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import type { ApiError } from '../api/errors';
import type { SafeStopVerifyRequest } from '../api/wave2Types';
import type { AdminNodeRecord, BudgetOverrideRequest } from '../api/writeTypes';
import { AdminSafeStopPanel } from './AdminSafeStopPanel';
import { GuardBanner } from './GuardBanner';

export interface AdminBudgetOpsTabProps {
  canApproveBudget: boolean;
  canViewOps: boolean;
  connectionLocked: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  apiClient: ReadOnlyApiClient;
  onSubmitBudgetOverride: (body: BudgetOverrideRequest) => Promise<void>;
  onVerifySafeStop: (
    taskId: string,
    runId: string,
    body: SafeStopVerifyRequest,
  ) => Promise<void>;
}

export function AdminBudgetOpsTab({
  canApproveBudget,
  canViewOps,
  connectionLocked,
  writeBusy,
  writeError,
  apiClient,
  onSubmitBudgetOverride,
  onVerifySafeStop,
}: AdminBudgetOpsTabProps) {
  const [taskId, setTaskId] = useState('TASK-1024');
  const [revisionId, setRevisionId] = useState('REV-1024-1');
  const [extraAmount, setExtraAmount] = useState('200');
  const [expiresAt, setExpiresAt] = useState('2026-12-26T23:59:59Z');
  const [reason, setReason] = useState('');
  const [localErr, setLocalErr] = useState<string | null>(null);
  const [nodes, setNodes] = useState<AdminNodeRecord[]>([]);

  useEffect(() => {
    if (!canViewOps) return;
    let cancelled = false;
    void apiClient
      .getAdminNodes()
      .then((list) => {
        if (!cancelled) setNodes(list);
      })
      .catch(() => {
        if (!cancelled) setNodes([]);
      });
    return () => {
      cancelled = true;
    };
  }, [apiClient, canViewOps]);

  if (!canApproveBudget && !canViewOps) {
    return (
      <GuardBanner
        variant="forbidden"
        code="ROLE_FORBIDDEN"
        title="缺少软预算放行或节点运维权限"
        description="仅获授 PROJECT_MANAGER、OPS 或 PLATFORM_ADMIN 专项角色可操作软预算单次放行或查看受控节点健康状态。"
      />
    );
  }

  const handleBudgetSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLocalErr(null);
    const amountNum = Number(extraAmount);
    if (!taskId.trim() || !revisionId.trim()) {
      setLocalErr('请填写目标任务号与需求版本 ID。');
      return;
    }
    if (!Number.isFinite(amountNum) || amountNum <= 0) {
      setLocalErr('请输入大于 0 的单次放行额度。');
      return;
    }
    if (!reason.trim()) {
      setLocalErr('请填写软预算放行审批原因。');
      return;
    }
    await onSubmitBudgetOverride({
      task_id: taskId.trim().toUpperCase(),
      revision_id: revisionId.trim(),
      extra_amount_limit: amountNum,
      expires_at: expiresAt.trim(),
      reason: reason.trim(),
    });
    setReason('');
  };

  return (
    <div className="stack-24" data-testid="admin-ops-panel">
      {writeError ? (
        <GuardBanner
          variant={writeError.isReadOnlyBlocked ? 'readonly' : 'error'}
          code={`${writeError.status || 'NET'} · ${writeError.code}`}
          title={writeError.userMessage}
          description={writeError.guidance}
          testId="admin-budget-error-banner"
        />
      ) : null}

      {canApproveBudget ? (
        <form
          className="focus-panel bar-warn stack-12"
          onSubmit={(e) => void handleBudgetSubmit(e)}
          data-testid="budget-override-form"
        >
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h2 className="section-title">软预算单次放行审批（POST /v2/admin/budget-overrides）</h2>
            <span className="badge badge-warn">仅放行软限额 · 硬限额与紧急停用不可绕过</span>
          </div>

          <div className="form-row-4">
            <div className="stack-8">
              <label htmlFor="budget-task-id" className="field-label">
                任务编号
              </label>
              <input
                id="budget-task-id"
                className="input mono"
                data-testid="budget-task-id-input"
                value={taskId}
                onChange={(e) => setTaskId(e.target.value)}
              />
            </div>
            <div className="stack-8">
              <label htmlFor="budget-rev-id" className="field-label">
                需求版本 ID
              </label>
              <input
                id="budget-rev-id"
                className="input mono"
                data-testid="budget-rev-id-input"
                value={revisionId}
                onChange={(e) => setRevisionId(e.target.value)}
              />
            </div>
            <div className="stack-8">
              <label htmlFor="budget-amount" className="field-label">
                附加额度上限
              </label>
              <input
                id="budget-amount"
                type="number"
                className="input mono"
                data-testid="budget-amount-input"
                value={extraAmount}
                onChange={(e) => setExtraAmount(e.target.value)}
              />
            </div>
            <div className="stack-8">
              <label htmlFor="budget-expires" className="field-label">
                有效期（ISO UTC）
              </label>
              <input
                id="budget-expires"
                className="input mono"
                value={expiresAt}
                onChange={(e) => setExpiresAt(e.target.value)}
              />
            </div>
          </div>

          <div className="stack-8">
            <label htmlFor="budget-reason" className="field-label">
              审批放行原因（必填）
            </label>
            <input
              id="budget-reason"
              className="input"
              data-testid="budget-reason-input"
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="例如：核心交易大促前紧急修复，批准本次软预算放行"
            />
          </div>

          {localErr ? <div className="field-error">{localErr}</div> : null}

          <div>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              disabled={connectionLocked || writeBusy}
              data-testid="submit-budget-override-btn"
            >
              {writeBusy ? '正在审批...' : '授予单次软预算额度'}
            </button>
          </div>
        </form>
      ) : null}

      {canViewOps ? (
        <>
          <AdminSafeStopPanel
            nodes={nodes}
            connectionLocked={connectionLocked}
            writeBusy={writeBusy}
            onVerifySafeStop={onVerifySafeStop}
          />
          <section className="flat-section stack-12">
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h2 className="section-title">受控执行节点运行态（只读）</h2>
            <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              /v2/admin/nodes
            </span>
          </div>
          {nodes.length === 0 ? (
            <div className="empty-state">当前无在线节点数据或后端尚未暴露 /v2/admin/nodes。</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>节点 ID</th>
                    <th>状态</th>
                    <th>能力标签</th>
                    <th>绑定任务</th>
                    <th>最近心跳</th>
                  </tr>
                </thead>
                <tbody>
                  {nodes.map((node) => (
                    <tr key={node.node_id}>
                      <td className="mono">
                        <strong>{node.node_id}</strong>
                      </td>
                      <td>
                        <span
                          className={
                            node.status === 'ONLINE'
                              ? 'st-ok'
                              : node.status === 'OFFLINE'
                                ? 'st-danger'
                                : 'st-warn'
                          }
                        >
                          {node.status}
                        </span>
                      </td>
                      <td className="mono">{node.capabilities.join(', ')}</td>
                      <td className="mono">
                        {node.task_ids.length > 0 ? node.task_ids.join(', ') : '空闲'}
                        {node.queued > 0 ? `（排队 ${node.queued}）` : ''}
                      </td>
                      <td className="mono">{node.heartbeat}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          </section>
        </>
      ) : null}
    </div>
  );
}

import { useEffect, useState } from 'react';
import type { AdminNodeRecord } from '../api/writeTypes';
import type { SafeStopVerifyRequest } from '../api/wave2Types';

export interface AdminSafeStopPanelProps {
  nodes: AdminNodeRecord[];
  connectionLocked: boolean;
  writeBusy: boolean;
  onVerifySafeStop: (
    taskId: string,
    runId: string,
    body: SafeStopVerifyRequest,
  ) => Promise<void>;
}

/**
 * 运维失联节点核实安全停止留据操作台（capabilities.can_verify_ops_safe_stop）：
 * - 展示失联节点与关联任务/Run 上下文；
 * - 填写核实依据、证据摘要并经二次确认弹窗提交安全停止留据；
 * - 严禁包含他人任务业务代办按钮，绝不因留据自动启动重做。
 */
export function AdminSafeStopPanel({
  nodes,
  connectionLocked,
  writeBusy,
  onVerifySafeStop,
}: AdminSafeStopPanelProps) {
  const lostNodes = nodes.filter(
    (n) => n.status === 'OFFLINE' || n.status === 'HEARTBEAT_TIMEOUT' || (n.lost_runs?.length ?? 0) > 0,
  );
  const firstLost = lostNodes[0]?.lost_runs?.[0];

  const [taskId, setTaskId] = useState(firstLost?.task_id ?? 'TASK-1024');
  const [runId, setRunId] = useState(firstLost?.run_id ?? 'RUN-1024-2');
  const [noExternalWrite, setNoExternalWrite] = useState(false);
  const [evidenceRef, setEvidenceRef] = useState('');
  const [note, setNote] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (!confirmOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setConfirmOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirmOpen]);

  const handleOpenConfirm = () => {
    setLocalError(null);
    if (!taskId.trim() || !runId.trim()) {
      setLocalError('请填写失联任务编号与执行 Run ID。');
      return;
    }
    if (!noExternalWrite) {
      setLocalError('必须勾选确认已独立核实无外部写入（no_external_write_verified）。');
      return;
    }
    if (!evidenceRef.trim()) {
      setLocalError('缺少独立停机证据引用（SAFE_STOP_EVIDENCE_REQUIRED），严禁直接释放 Run 名额。');
      return;
    }
    if (!note.trim()) {
      setLocalError('请填写运维核实依据与停机检查摘要。');
      return;
    }
    setConfirmOpen(true);
  };

  const handleFinalSubmit = async () => {
    await onVerifySafeStop(taskId.trim(), runId.trim(), {
      no_external_write_verified: true,
      termination_evidence_ref: evidenceRef.trim(),
      verification_note: note.trim(),
    });
    setConfirmOpen(false);
    setEvidenceRef('');
    setNote('');
    setNoExternalWrite(false);
  };

  return (
    <section
      className="focus-panel bar-danger stack-12"
      data-testid="ops-safe-stop-panel"
      aria-label="运维失联节点核实安全停止留据操作台"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h2 className="section-title">失联节点安全停止留据操作台（OPS）</h2>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            POST /v2/tasks/{'{task_id}'}/runs/{'{run_id}'}/safe-stop-verify · 仅释放活动名额，绝不自动重做
          </div>
        </div>
        <span className="badge badge-danger">须提供独立停机证据</span>
      </div>

      {lostNodes.length > 0 ? (
        <div className="stack-8" data-testid="ops-lost-nodes-list">
          <div className="field-label">当前失联 / 心跳超时节点上下文</div>
          <ul className="structured-missing-list">
            {lostNodes.map((node) => (
              <li key={node.node_id} className="missing-item-row">
                <span className="code-chip">{node.node_id}</span>
                <span className="badge badge-danger">{node.status}</span>
                <span className="mono" style={{ fontSize: 12 }}>
                  最后心跳 {node.heartbeat}
                </span>
                {node.lost_runs?.map((lr) => (
                  <button
                    key={`${lr.task_id}-${lr.run_id}`}
                    type="button"
                    className="btn btn-secondary btn-sm"
                    data-testid={`select-lost-run-${lr.run_id}`}
                    onClick={() => {
                      setTaskId(lr.task_id);
                      setRunId(lr.run_id);
                    }}
                  >
                    载入 {lr.task_id} / {lr.run_id}
                  </button>
                ))}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      <div className="form-row-2">
        <div className="stack-8">
          <label htmlFor="ops-safe-task-id" className="field-label">
            失联任务编号
          </label>
          <input
            id="ops-safe-task-id"
            className="input mono"
            data-testid="ops-safe-task-id-input"
            disabled={connectionLocked || writeBusy}
            value={taskId}
            onChange={(e) => setTaskId(e.target.value)}
          />
        </div>
        <div className="stack-8">
          <label htmlFor="ops-safe-run-id" className="field-label">
            关联活动 Run ID
          </label>
          <input
            id="ops-safe-run-id"
            className="input mono"
            data-testid="ops-safe-run-id-input"
            disabled={connectionLocked || writeBusy}
            value={runId}
            onChange={(e) => setRunId(e.target.value)}
          />
        </div>
      </div>

      <div className="stack-8">
        <label htmlFor="ops-evidence-ref" className="field-label">
          独立停机证明引用（必填，如工单号 / 容器销毁日志哈希）
        </label>
        <input
          id="ops-evidence-ref"
          className="input mono"
          data-testid="ops-evidence-ref-input"
          disabled={connectionLocked || writeBusy}
          value={evidenceRef}
          onChange={(e) => setEvidenceRef(e.target.value)}
          placeholder="例如：ops-ticket://INC-20261226-08#sha256:9f2c1b"
        />
      </div>

      <div className="stack-8">
        <label htmlFor="ops-verification-note" className="field-label">
          核实依据与证据摘要（必填）
        </label>
        <textarea
          id="ops-verification-note"
          className="input"
          rows={2}
          data-testid="ops-verification-note-input"
          disabled={connectionLocked || writeBusy}
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="说明宿主机容器已终止、网络策略阻断且远端代码仓核查零写入"
        />
      </div>

      <label className="switch-label">
        <input
          type="checkbox"
          data-testid="ops-no-external-write-checkbox"
          disabled={connectionLocked || writeBusy}
          checked={noExternalWrite}
          onChange={(e) => {
            setNoExternalWrite(e.target.checked);
            setLocalError(null);
          }}
        />
        <span>我已独立核实该失联执行未发生任何未决外部写入（no_external_write_verified = true）</span>
      </label>

      {localError ? <div className="field-error">{localError}</div> : null}

      <div>
        <button
          type="button"
          className="btn btn-danger-outline btn-sm"
          data-testid="open-safe-stop-confirm-btn"
          disabled={connectionLocked || writeBusy}
          onClick={handleOpenConfirm}
        >
          提交失联节点安全停止留据
        </button>
      </div>

      {confirmOpen ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="safe-stop-modal-title"
          data-testid="safe-stop-confirm-modal"
        >
          <div className="modal-card stack-12">
            <h2 id="safe-stop-modal-title" className="section-title">
              二次确认：提交安全停止留据并释放 Run 名额
            </h2>
            <div className="callout-strip">
              确认后将向审计库写入 <span className="mono">{evidenceRef}</span> 并释放{' '}
              <span className="mono">
                {taskId} / {runId}
              </span>{' '}
              的活动执行名额；系统将通知任务本人核对，<strong>绝不会自动启动重做</strong>。
            </div>
            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setConfirmOpen(false)}
              >
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                data-testid="confirm-safe-stop-submit-btn"
                disabled={connectionLocked || writeBusy}
                onClick={() => void handleFinalSubmit()}
              >
                {writeBusy ? '正在留据...' : '确认提交安全停止留据'}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}

import { useEffect, useState } from 'react';
import type { DeliveryRepoItem, TaskDetailCore } from '../api/types';
import type { TerminatePartialDeliveryRequest } from '../api/wave3Types';
import { CountdownClock } from './CountdownClock';

export interface PartialDeliveryRecoveryCardProps {
  task: TaskDetailCore;
  deliveryId: string | null;
  repositories: DeliveryRepoItem[];
  approvalExpiresAt?: string | null;
  canResumeMissing: boolean;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onResumeMissingRepos?: (missingRepoKeys: string[]) => Promise<void>;
  onTerminatePartial?: (deliveryId: string, body: TerminatePartialDeliveryRequest) => Promise<void>;
}

/**
 * WRITE_UNKNOWN 全局琥珀锁止条 & 部分交付恢复卡（F-31、S26/S27/S58/S59）：
 * - 任一仓库 WRITE_UNKNOWN 时仅提示先执行只读对账，硬禁用补缺、终止与验收入口；
 * - 全部 WRITE_UNKNOWN 核清且存在「已核实 + 明确缺项」时提供「仅补缺项」与「安全终止部分交付」二次确认弹窗。
 */
export function PartialDeliveryRecoveryCard({
  task,
  deliveryId,
  repositories,
  approvalExpiresAt,
  canResumeMissing,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onResumeMissingRepos,
  onTerminatePartial,
}: PartialDeliveryRecoveryCardProps) {
  const [showTerminateModal, setShowTerminateModal] = useState(false);
  const [termReason, setTermReason] = useState('');
  const [followupPlan, setFollowupPlan] = useState('');
  const [ackedRefs, setAckedRefs] = useState<Record<string, boolean>>({});
  const [modalErr, setModalErr] = useState<string | null>(null);

  const realRepos = repositories.filter(
    (r) => r.mode !== 'SIMULATION' && r.action_kind !== 'PLANNED_NOOP',
  );
  const unknownRepos = realRepos.filter(
    (r) => r.repo_status === 'WRITE_UNKNOWN' || r.repo_status === 'UNKNOWN',
  );
  const verifiedRepos = realRepos.filter(
    (r) => r.repo_status === 'MR_VERIFIED' || r.repo_status === 'REUSED_MR',
  );
  const missingRepos = realRepos.filter((r) =>
    ['CONFIRMED_NOT_APPLIED', 'FAILED', 'PENDING'].includes(r.repo_status),
  );

  const disabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  useEffect(() => {
    if (!showTerminateModal) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setShowTerminateModal(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [showTerminateModal]);

  const effectiveDeliveryId =
    deliveryId ?? task.active_delivery_id ?? realRepos.find((r) => r.delivery_id)?.delivery_id ?? null;

  if (unknownRepos.length > 0) {
    return (
      <div
        className="branch-card branch-warn stack-8"
        role="alert"
        data-testid="write-unknown-lock-banner"
      >
        <div style={{ fontWeight: 600, color: 'var(--warn)' }}>
          ! 交付已暂停（{verifiedRepos.length}/{realRepos.length} 已核实，
          {unknownRepos.map((r) => r.repo_key).join('、')} 写入结果未知）· 严禁重复提交，请先执行只读对账
        </div>
        <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
          锁止期间已禁用「补交缺项」「终止部分交付」与「进入验收」，请点击下方逐仓台账中受影响仓库的「只读对账」按钮（物理零写入）。
        </div>
      </div>
    );
  }

  const isPartialReady = verifiedRepos.length > 0 && missingRepos.length > 0;
  if (!isPartialReady) return null;

  const allLegacyChecked = verifiedRepos.every((r) =>
    Boolean(ackedRefs[`${r.repo_key}:${r.mr_ref ?? ''}`]),
  );

  const handleConfirmTerminate = async () => {
    if (!effectiveDeliveryId || !onTerminatePartial || disabled) return;
    if (!termReason.trim()) {
      setModalErr('请填写终止部分交付的原因。');
      return;
    }
    if (!allLegacyChecked) {
      setModalErr('请逐条勾选确认已知晓全部遗留已建 MR。');
      return;
    }
    if (!followupPlan.trim()) {
      setModalErr('请填写遗留 MR 的后续人工处理计划。');
      return;
    }
    setModalErr(null);
    await onTerminatePartial(effectiveDeliveryId, {
      expected_state_version: task.state_version,
      reason: termReason.trim(),
      acknowledged_legacy_mrs: verifiedRepos.map((r) => ({
        repo_key: r.repo_key,
        mr_ref: r.mr_ref ?? 'UNREF',
      })),
      followup_plan: followupPlan.trim(),
    });
    setShowTerminateModal(false);
    setTermReason('');
    setFollowupPlan('');
  };

  return (
    <section
      className="focus-panel bar-warn stack-12"
      data-testid="partial-delivery-recovery-card"
      aria-label="部分交付恢复与安全终止"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h3 className="subsection-title">部分交付恢复引导（已核清无未知结果）</h3>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            已核实 {verifiedRepos.length} 仓（
            {verifiedRepos.map((r) => `${r.repo_key} ${r.mr_ref ?? ''}`.trim()).join('、')}）· 待补{' '}
            {missingRepos.length} 仓（{missingRepos.map((r) => r.repo_key).join('、')}）· 无未知结果
          </div>
        </div>
        <CountdownClock kind="approval" expiresAt={approvalExpiresAt} testId="partial-approval-clock" />
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="resume-missing-repos-btn"
          disabled={disabled || !canResumeMissing || !onResumeMissingRepos}
          onClick={() => void onResumeMissingRepos?.(missingRepos.map((r) => r.repo_key))}
        >
          仅补交缺失仓库（{missingRepos.length} 个，不重推已核实 MR）
        </button>
        <button
          type="button"
          className="btn btn-danger-outline btn-sm"
          data-testid="open-terminate-partial-btn"
          disabled={disabled || !effectiveDeliveryId || !onTerminatePartial}
          onClick={() => {
            setModalErr(null);
            setShowTerminateModal(true);
          }}
        >
          安全终止部分交付…
        </button>
      </div>

      {showTerminateModal ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="terminate-partial-title"
          data-testid="terminate-partial-modal"
          onClick={(e) => {
            if (e.target === e.currentTarget) setShowTerminateModal(false);
          }}
        >
          <div className="modal-card stack-12">
            <h2 id="terminate-partial-title" className="section-title">
              确认终止部分交付（保留遗留 MR）
            </h2>
            <div
              className="callout-strip"
              role="alert"
              style={{ background: 'var(--warn-soft)', color: 'var(--warn)', border: '1px solid var(--warn-border)' }}
            >
              平台不会自动关闭已建 MR、不会删除远端分支；终止后本任务将标记为「部分交付已终止」，不计入成功交付且不进入验收。
            </div>

            <div className="stack-8">
              <label htmlFor="term-reason-input" className="field-label">
                1. 终止原因（必填）
              </label>
              <textarea
                id="term-reason-input"
                className="input"
                rows={2}
                data-testid="terminate-partial-reason-input"
                value={termReason}
                onChange={(e) => setTermReason(e.target.value)}
                placeholder="说明终止本次部分交付的业务或工程原因"
              />
            </div>

            <div className="stack-8">
              <div className="field-label">2. 逐条确认已知晓的遗留已建 MR（必选）</div>
              {verifiedRepos.map((r) => {
                const k = `${r.repo_key}:${r.mr_ref ?? ''}`;
                return (
                  <label key={k} className="switch-label">
                    <input
                      type="checkbox"
                      data-testid={`ack-legacy-mr-${r.repo_key}`}
                      checked={Boolean(ackedRefs[k])}
                      onChange={(e) =>
                        setAckedRefs((prev) => ({ ...prev, [k]: e.target.checked }))
                      }
                    />
                    <span className="mono">
                      {r.repo_key} {r.mr_ref ?? ''}
                    </span>
                    {r.mr_url ? (
                      <a href={r.mr_url} target="_blank" rel="noreferrer noopener" className="mono">
                        查看 ↗
                      </a>
                    ) : null}
                  </label>
                );
              })}
            </div>

            <div className="stack-8">
              <label htmlFor="term-followup-input" className="field-label">
                3. 遗留 MR 后续人工处理计划（必填）
              </label>
              <textarea
                id="term-followup-input"
                className="input"
                rows={2}
                data-testid="terminate-partial-plan-input"
                value={followupPlan}
                onChange={(e) => setFollowupPlan(e.target.value)}
                placeholder="例如：人工在 GitLab 标记该 MR 为 Draft，待依赖发布后处理"
              />
            </div>

            {modalErr ? <div className="field-error">{modalErr}</div> : null}

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setShowTerminateModal(false)}
              >
                取消
              </button>
              <button
                type="button"
                className="btn btn-danger-outline btn-sm"
                data-testid="confirm-terminate-partial-btn"
                disabled={disabled}
                onClick={() => void handleConfirmTerminate()}
              >
                确认终止部分交付（保留遗留 MR）
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}

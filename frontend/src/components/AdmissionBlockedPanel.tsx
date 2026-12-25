import type { TaskDetailCore } from '../api/types';
import type { EmergencyHaltStop } from '../api/writeTypes';
import { GuardBanner } from './GuardBanner';

export interface AdmissionBlockedPanelProps {
  task: TaskDetailCore;
  missingItems: string[];
  emergencyHalts: EmergencyHaltStop[];
  availableActions: string[];
  connectionLocked: boolean;
  isViewingHistory: boolean;
  writeBusy: boolean;
  onResumeAdmission: () => Promise<void>;
  onEditDraft?: () => void;
}

export function AdmissionBlockedPanel({
  task,
  missingItems,
  emergencyHalts,
  availableActions,
  connectionLocked,
  isViewingHistory,
  writeBusy,
  onResumeAdmission,
  onEditDraft,
}: AdmissionBlockedPanelProps) {
  const hasHalts = emergencyHalts.length > 0;
  const reviewRequired = Boolean(task.review_required);
  const canResumeByAction =
    availableActions.includes('ADMISSION_RESUME') || availableActions.includes('RESUME');
  const isBlockedOrDraft =
    missingItems.length > 0 ||
    hasHalts ||
    reviewRequired ||
    canResumeByAction ||
    task.stage_label.includes('受阻') ||
    task.stage_label.includes('草稿');

  if (!isBlockedOrDraft) {
    return null;
  }

  const isReadyToResume =
    !hasHalts &&
    missingItems.length === 0 &&
    (reviewRequired || canResumeByAction || task.stage_label.includes('受阻'));

  const resumeDisabled =
    !isReadyToResume || connectionLocked || isViewingHistory || !task.can_decide || writeBusy;

  return (
    <section
      className={`focus-panel ${isReadyToResume ? 'bar-ok' : 'bar-warn'} stack-12`}
      data-testid="admission-blocked-panel"
      aria-label="准入受阻与恢复确认"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h2 className="section-title">
            {reviewRequired
              ? '紧急停用已解除 · 待本人复核继续'
              : isReadyToResume
                ? '准入阻塞已解除 · 待本人确认继续'
                : '准入受阻清单与恢复指引'}
          </h2>
          <span className={`badge ${isReadyToResume ? 'badge-ok' : 'badge-warn'}`}>
            {reviewRequired ? 'review_required · 须本人确认' : isReadyToResume ? '待本人显式继续' : '准入受阻'}
          </span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          状态版本 v{task.state_version}
        </span>
      </div>

      {hasHalts ? (
        <GuardBanner
          variant="error"
          code="EMERGENCY_HALT_ACTIVE"
          title={`紧急停用生效中（${emergencyHalts.map((h) => `${h.scope_type}:${h.scope_id}`).join('、')}）`}
          description={emergencyHalts.map((h) => `${h.reason}（操作人 ${h.actor_id}）`).join('；')}
          testId="task-emergency-halt-banner"
        />
      ) : null}

      {missingItems.length > 0 ? (
        <div className="stack-8" data-testid="admission-missing-list">
          <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--danger)' }}>
            以下准入条件尚未满足（已保留稳定单号 {task.id}，缺项补齐前不会进入规划）：
          </div>
          <ul className="structured-missing-list">
            {missingItems.map((item, idx) => (
              <li key={`${item}-${idx}`} className="missing-item-row">
                <span className="st-danger">✕ 缺失</span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : isReadyToResume ? (
        <div className="callout-strip" style={{ background: 'var(--ok-soft)', color: 'var(--ok)' }}>
          ✓ 阻塞条件已解除。为防止停用解除或额度放行后静默开工，系统不会自动启动规划，须由本人显式点击确认继续。
        </div>
      ) : null}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        {isReadyToResume ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={resumeDisabled}
            data-testid="admission-resume-btn"
            onClick={() => void onResumeAdmission()}
          >
            {writeBusy ? '正在提交确认...' : '确认条件已就绪，进入规划'}
          </button>
        ) : null}
        {onEditDraft && (missingItems.length > 0 || task.stage_label.includes('草稿')) ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={connectionLocked || isViewingHistory}
            onClick={onEditDraft}
          >
            补充草稿与验收条件
          </button>
        ) : null}
      </div>
    </section>
  );
}

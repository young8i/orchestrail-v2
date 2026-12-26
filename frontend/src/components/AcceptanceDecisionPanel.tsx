import { useEffect, useState } from 'react';
import type { ApiError } from '../api/errors';
import type { AcceptanceCriterion, TaskDetailCore } from '../api/types';
import type { AcceptanceWorkspaceResponse, Wave3DecisionPayload } from '../api/wave3Types';
import type { DecisionActionType } from '../api/writeTypes';
import { AcceptanceAbandonModal, AcceptanceRejectForm } from './AcceptanceDecisionForms';

export interface AcceptanceDecisionPanelProps {
  task: TaskDetailCore;
  workspace: AcceptanceWorkspaceResponse;
  criteria: AcceptanceCriterion[];
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onResolveAcceptance: (
    decisionId: string,
    todoVersion: number,
    action: DecisionActionType,
    reason?: string,
    payload?: Wave3DecisionPayload,
  ) => Promise<void>;
  onRecheckAccess: () => Promise<void>;
}

/**
 * ACCEPTANCE_DECIDE 验收裁决面板（F-36 / F-37）：
 * - 三项访问权实时门禁自检，缺项即硬禁「验收通过」；
 * - 2/5/10 日逾期阶梯横幅与主动放弃二次确认弹窗（不自动关闭外部 MR）；
 * - 退回原版补场景修复表单（留在原 revision，累计修复次数，保留 v2 草稿不启动）。
 */
export function AcceptanceDecisionPanel({
  task,
  workspace,
  criteria,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onResolveAcceptance,
  onRecheckAccess,
}: AcceptanceDecisionPanelProps) {
  const [acceptanceNote, setAcceptanceNote] = useState('');
  const [showRejectDrawer, setShowRejectDrawer] = useState(false);
  const [showAbandonModal, setShowAbandonModal] = useState(false);

  useEffect(() => {
    if (!showAbandonModal && !showRejectDrawer) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setShowAbandonModal(false);
        setShowRejectDrawer(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [showAbandonModal, showRejectDrawer]);

  const baseDisabled =
    connectionLocked ||
    isViewingHistory ||
    readOnly ||
    !task.can_decide ||
    writeBusy ||
    !workspace.acceptance_decision_id;

  const accessAllOk =
    workspace.access_checks.preview_service_accessible &&
    workspace.access_checks.test_report_accessible &&
    workspace.access_checks.all_required_mrs_accessible;

  const canPass = !baseDisabled && workspace.can_submit_acceptance && accessAllOk;

  const { overdue_status: overdue } = workspace;
  const overdueTierLabel =
    overdue.is_overdue || overdue.reminder_stage === 'DAY_10' || overdue.days_elapsed >= 10
      ? `逾期 · 已等 ${Math.max(10, overdue.days_elapsed)} 天（满 10 日提醒，绝不自动通过或转交他人）`
      : overdue.reminder_stage === 'DAY_5' || overdue.days_elapsed >= 5
        ? `待验收满 ${overdue.days_elapsed} 日提醒（满 5 日阶梯提示，请及时核验）`
        : overdue.reminder_stage === 'DAY_2' || overdue.days_elapsed >= 2
          ? `待验收满 ${overdue.days_elapsed} 日提醒（满 2 日阶梯提示）`
          : null;

  const mrRepos = workspace.repositories.filter(
    (r) => r.action_kind !== 'PLANNED_NOOP' && Boolean(r.mr_ref),
  );

  const handlePass = async () => {
    if (!canPass || !workspace.acceptance_decision_id) return;
    await onResolveAcceptance(
      workspace.acceptance_decision_id,
      workspace.acceptance_todo_version,
      'ACCEPT_PASS',
      undefined,
      acceptanceNote.trim() ? { acceptance_note: acceptanceNote.trim() } : undefined,
    );
  };

  return (
    <section
      className={`focus-panel ${!accessAllOk ? 'bar-danger' : overdue.is_overdue ? 'bar-warn' : 'bar-accent'} stack-12`}
      id="acceptanceDecisionPanel"
      data-testid="acceptance-decision-panel"
      aria-label="本人验收裁决"
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        <span className={`badge ${!accessAllOk ? 'badge-danger' : 'badge-accent'}`}>
          ACCEPTANCE_DECIDE · 本人亲自验收
        </span>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          待办 #{workspace.acceptance_todo_version}
        </span>
      </div>

      {overdueTierLabel ? (
        <div
          className="callout-strip"
          role="status"
          data-testid="acceptance-overdue-banner"
          style={{
            background: 'var(--warn-soft)',
            border: '1px solid var(--warn-border)',
            color: 'var(--warn)',
            fontWeight: 500,
          }}
        >
          {overdueTierLabel}
        </div>
      ) : null}

      <ul className="check-list" data-testid="acceptance-access-checklist">
        <li className="check-row">
          <span>① 受测业务系统访问权</span>
          <span className={workspace.access_checks.preview_service_accessible ? 'st-ok' : 'st-danger'}>
            {workspace.access_checks.preview_service_accessible ? '✓ 可访问' : '✕ 缺权限'}
          </span>
        </li>
        <li className="check-row">
          <span>② 脱敏自动化测试报告</span>
          <span className={workspace.access_checks.test_report_accessible ? 'st-ok' : 'st-danger'}>
            {workspace.access_checks.test_report_accessible ? '✓ 可访问' : '✕ 缺权限'}
          </span>
        </li>
        <li className="check-row">
          <span>③ 全部必要 MR 访问权</span>
          <span className={workspace.access_checks.all_required_mrs_accessible ? 'st-ok' : 'st-danger'}>
            {workspace.access_checks.all_required_mrs_accessible ? '✓ 全部可访问' : '✕ 缺仓权限'}
          </span>
        </li>
      </ul>

      {!accessAllOk ? (
        <div className="stack-8">
          <div style={{ fontSize: 12, color: 'var(--danger)' }}>
            缺失访问项：{workspace.access_checks.missing_access_items.join('、') || '存在受限项'}（已禁用验收通过，绝不转交他人代验）。
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="recheck-acceptance-access-btn"
            onClick={() => void onRecheckAccess()}
          >
            权限恢复后重查访问资格
          </button>
        </div>
      ) : null}

      {workspace.next_revision_draft.exists ? (
        <div className="callout-strip" data-testid="acceptance-next-draft-notice" style={{ fontSize: 12 }}>
          已保存下一版需求草稿（未启动）：验收通过或退回均保留该草稿且绝不自动启动新版执行。
        </div>
      ) : null}

      {writeError ? (
        <div
          className="callout-strip"
          role="alert"
          data-testid="acceptance-error-box"
          style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
        >
          <span className="code-chip" style={{ marginRight: 6 }}>{writeError.code}</span>
          {writeError.userMessage}
        </div>
      ) : null}

      <div className="stack-8">
        <label htmlFor="acceptance-pass-note" className="field-label">
          验收备注（选填）
        </label>
        <input
          id="acceptance-pass-note"
          className="input"
          data-testid="acceptance-note-input"
          value={acceptanceNote}
          onChange={(e) => setAcceptanceNote(e.target.value)}
          placeholder="例如：已核验业务系统查询与分页复位均符合预期"
        />
      </div>

      <button
        type="button"
        className="btn btn-primary btn-block"
        data-testid="acceptance-pass-btn"
        disabled={!canPass}
        onClick={() => void handlePass()}
      >
        {writeBusy ? '正在提交验收决定...' : '确认验收通过（完成本任务）'}
      </button>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="open-acceptance-reject-btn"
          disabled={baseDisabled}
          onClick={() => setShowRejectDrawer((v) => !v)}
        >
          验收不通过，退回原版修复
        </button>
        <button
          type="button"
          className="btn btn-danger-outline btn-sm"
          data-testid="open-acceptance-abandon-btn"
          disabled={baseDisabled}
          onClick={() => setShowAbandonModal(true)}
        >
          放弃本轮验收…
        </button>
      </div>

      {showRejectDrawer ? (
        <AcceptanceRejectForm
          criteria={criteria}
          disabled={baseDisabled}
          onCancel={() => setShowRejectDrawer(false)}
          onSubmitReject={async (reason, payload) => {
            if (!workspace.acceptance_decision_id) return;
            await onResolveAcceptance(
              workspace.acceptance_decision_id,
              workspace.acceptance_todo_version,
              'REJECT_RETURN',
              reason,
              payload,
            );
            setShowRejectDrawer(false);
          }}
        />
      ) : null}

      {showAbandonModal ? (
        <AcceptanceAbandonModal
          mrRepos={mrRepos}
          disabled={baseDisabled}
          onClose={() => setShowAbandonModal(false)}
          onSubmitAbandon={async (reason, payload) => {
            if (!workspace.acceptance_decision_id) return;
            await onResolveAcceptance(
              workspace.acceptance_decision_id,
              workspace.acceptance_todo_version,
              'ABANDON_ACCEPTANCE',
              reason,
              payload,
            );
            setShowAbandonModal(false);
          }}
        />
      ) : null}
    </section>
  );
}

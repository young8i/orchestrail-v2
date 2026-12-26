import { useEffect, useState } from 'react';
import type { ApiError } from '../api/errors';
import type { DeliveryRepoItem, TaskDetailCore, TaskRevisionDetail } from '../api/types';
import type { ReopenMode, ReopenTaskRequest } from '../api/wave3Types';

export interface ReopenTaskModalProps {
  open: boolean;
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  repositories: DeliveryRepoItem[];
  disabled: boolean;
  writeError: ApiError | null;
  onClose: () => void;
  onSubmitReopen: (body: ReopenTaskRequest) => Promise<void>;
}

/**
 * 已完成 / 已取消任务受控重开弹窗（F-39、S63/S75、V2-095）：
 * - 仅向仍具项目提单权的原任务本人开放；
 * - 两种模式：FIX_ORIGINAL_REVISION（回原版累计修复次数） vs NEW_REVISION（新建版本重准入重授权）；
 * - 存在未合并旧 MR 时强制确认基线依赖策略（UNMERGED_MR_DEPENDENCY_REQUIRED）。
 */
export function ReopenTaskModal({
  open,
  task,
  revision,
  repositories,
  disabled,
  writeError,
  onClose,
  onSubmitReopen,
}: ReopenTaskModalProps) {
  const [reopenMode, setReopenMode] = useState<ReopenMode>('FIX_ORIGINAL_REVISION');
  const [reason, setReason] = useState('');
  const [newGoal, setNewGoal] = useState(revision?.goal ?? '');
  const [depAcked, setDepAcked] = useState(false);
  const [depStrategy, setDepStrategy] = useState('REBASE_ON_VERIFIED_BASE');
  const [depNote, setDepNote] = useState('');
  const [localErr, setLocalErr] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const unmergedRepos = repositories.filter(
    (r) =>
      r.mode !== 'SIMULATION' &&
      r.action_kind !== 'PLANNED_NOOP' &&
      Boolean(r.mr_ref) &&
      r.merge_state !== 'MERGED' &&
      r.merge_state !== 'CLOSED',
  );
  const requiresUnmergedAck =
    unmergedRepos.length > 0 || writeError?.code === 'UNMERGED_MR_DEPENDENCY_REQUIRED';

  const handleSubmit = async () => {
    if (disabled) return;
    if (!reason.trim()) {
      setLocalErr('请说明重开任务的具体理由。');
      return;
    }
    if (reopenMode === 'NEW_REVISION' && !newGoal.trim()) {
      setLocalErr('新建需求版本时请填写更新后的需求目标。');
      return;
    }
    if (requiresUnmergedAck && !depAcked) {
      setLocalErr('旧版本存在未合并 MR，请先勾选确认基线依赖策略。');
      return;
    }
    setLocalErr(null);
    await onSubmitReopen({
      expected_state_version: task.state_version,
      reopen_mode: reopenMode,
      reason: reason.trim(),
      unmerged_mr_dependency_ack: requiresUnmergedAck
        ? {
            acknowledged: true,
            strategy: depStrategy,
            note: depNote.trim() || '已核实默认分支尚未包含旧 MR 变更，按选定策略继续',
          }
        : null,
      new_revision_goal: reopenMode === 'NEW_REVISION' ? newGoal.trim() : null,
      new_acceptance_criteria:
        reopenMode === 'NEW_REVISION' && revision
          ? revision.acceptance_criteria.map((ac) => ({
              id: ac.id,
              title: ac.title.trim(),
              expected: (ac.expected ?? '').trim() || ac.title.trim(),
            }))
          : null,
    });
    onClose();
  };

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="reopen-task-modal-title"
      data-testid="reopen-task-modal"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="modal-card modal-card-lg stack-12">
        <h2 id="reopen-task-modal-title" className="section-title">
          受控重开任务（{task.id}）
        </h2>
        <div className="callout-strip" style={{ fontSize: 12 }}>
          独立新目标请改用「新建研发任务」；重开仅用于原任务延续，且保留原验收结论、证据与旧 MR 历史。
        </div>

        <div className="stack-8" role="radiogroup" aria-label="选择重开模式">
          <label
            className={`option-card ${reopenMode === 'FIX_ORIGINAL_REVISION' ? 'selected' : ''}`}
          >
            <input
              type="radio"
              name="reopen-mode"
              data-testid="reopen-mode-original"
              checked={reopenMode === 'FIX_ORIGINAL_REVISION'}
              onChange={() => setReopenMode('FIX_ORIGINAL_REVISION')}
            />
            <div>
              <div style={{ fontWeight: 600, fontSize: 13 }}>
                原验收条件未满足（回原版 v{revision?.revision_no ?? 1} 补失败场景）
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                保留原验收结论与旧 MR 记录，失效授权须重新申请，自动修复次数继续累计不重置。
              </div>
            </div>
          </label>

          <label className={`option-card ${reopenMode === 'NEW_REVISION' ? 'selected' : ''}`}>
            <input
              type="radio"
              name="reopen-mode"
              data-testid="reopen-mode-new-rev"
              checked={reopenMode === 'NEW_REVISION'}
              onChange={() => setReopenMode('NEW_REVISION')}
            />
            <div>
              <div style={{ fontWeight: 600, fontSize: 13 }}>
                需求目标或验收条件变化（新建需求版本 v{(revision?.revision_no ?? 1) + 1}）
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                重新准入、重新冻结规则与申请逐仓写授权，不沿用旧版写授权。
              </div>
            </div>
          </label>
        </div>

        {reopenMode === 'NEW_REVISION' ? (
          <div className="stack-8">
            <label htmlFor="reopen-new-goal" className="field-label">
              新版需求目标（必填）
            </label>
            <textarea
              id="reopen-new-goal"
              className="input"
              rows={2}
              data-testid="reopen-new-goal-input"
              value={newGoal}
              onChange={(e) => setNewGoal(e.target.value)}
            />
          </div>
        ) : null}

        {requiresUnmergedAck ? (
          <div
            className="branch-card branch-warn stack-8"
            data-testid="reopen-unmerged-mr-box"
          >
            <div style={{ fontWeight: 600, fontSize: 13, color: 'var(--warn)' }}>
              旧版本存在未合并 MR，须显式确认基线依赖策略
            </div>
            <div className="mono" style={{ fontSize: 12 }}>
              {unmergedRepos.map((r) => `${r.repo_key} ${r.mr_ref ?? ''}`).join(' · ') || '存在未合并旧 MR'}
            </div>
            <select
              className="input"
              aria-label="未合并旧 MR 基线策略"
              data-testid="reopen-dep-strategy"
              value={depStrategy}
              onChange={(e) => setDepStrategy(e.target.value)}
            >
              <option value="REBASE_ON_VERIFIED_BASE">沿用原任务分支核对基线（REBASE_ON_VERIFIED_BASE）</option>
              <option value="WAIT_FOR_MERGE">等待旧 MR 合并后再拉取新基线（WAIT_FOR_MERGE）</option>
              <option value="NEW_BASELINE_WITHOUT_OLD_MR">基于默认分支另建独立变更（NEW_BASELINE_WITHOUT_OLD_MR）</option>
            </select>
            <input
              className="input"
              data-testid="reopen-dep-note-input"
              value={depNote}
              onChange={(e) => setDepNote(e.target.value)}
              placeholder="补充基线核对说明（选填）"
            />
            <label className="switch-label">
              <input
                type="checkbox"
                data-testid="reopen-unmerged-ack-checkbox"
                checked={depAcked}
                onChange={(e) => setDepAcked(e.target.checked)}
              />
              <span>我已确认默认分支未含旧 MR 变更，并核定本次基线策略</span>
            </label>
          </div>
        ) : null}

        <div className="stack-8">
          <label htmlFor="reopen-reason-input" className="field-label">
            重开理由（必填）
          </label>
          <textarea
            id="reopen-reason-input"
            className="input"
            rows={2}
            data-testid="reopen-reason-input"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="例如：线上复查发现列表第二页精确查订单号漏单（属于 A1）"
          />
        </div>

        {writeError ? (
          <div className="field-error" data-testid="reopen-server-error">
            [{writeError.code}] {writeError.userMessage}
          </div>
        ) : null}
        {localErr ? <div className="field-error">{localErr}</div> : null}

        <div className="modal-actions">
          <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>
            取消
          </button>
          <button
            type="button"
            className="btn btn-primary btn-sm"
            data-testid="confirm-reopen-task-btn"
            disabled={disabled}
            onClick={() => void handleSubmit()}
          >
            确认重开任务
          </button>
        </div>
      </div>
    </div>
  );
}

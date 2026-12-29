import { useEffect, useState } from 'react';
import {
  normalizeBrowserProfilePolicy,
  normalizeBrowserRunnerMode,
  type BrowserProfilePolicy,
  type BrowserRunnerMode,
} from '../api/executionNodeTypes';
import type { TaskDetailCore, TaskRevisionDetail } from '../api/types';
import type {
  AcceptanceCriterionDraft,
  NextRevisionDraftData,
  NextRevisionDraftRequest,
  SubmitRevisionRequest,
} from '../api/writeTypes';
import { GuardBanner } from './GuardBanner';

export interface TaskRevisionBarProps {
  task: TaskDetailCore;
  currentRevision: TaskRevisionDetail | null;
  viewingRevision: TaskRevisionDetail | null;
  revisions: TaskRevisionDetail[];
  isViewingHistory: boolean;
  nextRevisionDraft: NextRevisionDraftData | null;
  connectionLocked: boolean;
  writeBusy: boolean;
  compact?: boolean;
  onSelectRevision: (revisionId: string | null) => Promise<void>;
  onSaveNextDraft: (body: NextRevisionDraftRequest) => Promise<void>;
  onSwitchNewRevision: (body: SubmitRevisionRequest) => Promise<void>;
}

export function TaskRevisionBar({
  task,
  currentRevision,
  viewingRevision,
  revisions,
  isViewingHistory,
  nextRevisionDraft,
  connectionLocked,
  writeBusy,
  compact = false,
  onSelectRevision,
  onSaveNextDraft,
  onSwitchNewRevision,
}: TaskRevisionBarProps) {
  const [draftOpen, setDraftOpen] = useState(false);
  const [confirmSwitchOpen, setConfirmSwitchOpen] = useState(false);
  const [draftGoal, setDraftGoal] = useState(
    nextRevisionDraft?.goal ?? currentRevision?.goal ?? '',
  );
  const [draftReason, setDraftReason] = useState(nextRevisionDraft?.change_reason ?? '');
  const currentRevRunner: BrowserRunnerMode = currentRevision?.browser_runner
    ? normalizeBrowserRunnerMode(currentRevision.browser_runner)
    : 'playwright_chromium';
  const [draftRunner, setDraftRunner] = useState<BrowserRunnerMode>(currentRevRunner);
  const [draftRunnerExplicit, setDraftRunnerExplicit] = useState(false);
  const [draftProfilePolicy] = useState<BrowserProfilePolicy>(() =>
    currentRevision?.browser_profile_policy
      ? normalizeBrowserProfilePolicy(currentRevision.browser_profile_policy)
      : 'ISOLATED_EPHEMERAL',
  );
  const [draftCriteriaText, setDraftCriteriaText] = useState(() => {
    if (nextRevisionDraft?.acceptance_criteria?.length) {
      return nextRevisionDraft.acceptance_criteria.map((c) => `${c.title} | ${c.expected}`).join('\n');
    }
    return (currentRevision?.acceptance_criteria ?? [])
      .map((c) => `${c.title} | ${c.evidence ?? '可验证通过'}`)
      .join('\n');
  });
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (nextRevisionDraft) {
      setDraftGoal(nextRevisionDraft.goal);
      setDraftReason(nextRevisionDraft.change_reason ?? '');
      if (nextRevisionDraft.acceptance_criteria.length > 0) {
        setDraftCriteriaText(
          nextRevisionDraft.acceptance_criteria.map((c) => `${c.title} | ${c.expected}`).join('\n'),
        );
      }
    }
  }, [nextRevisionDraft]);

  useEffect(() => {
    if (!confirmSwitchOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setConfirmSwitchOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [confirmSwitchOpen]);

  const parseCriteria = (): AcceptanceCriterionDraft[] =>
    draftCriteriaText
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line, idx) => {
        const [titlePart, expectedPart] = line.split('|').map((s) => s.trim());
        return {
          id: `A${idx + 1}`,
          title: titlePart || `验收条件 ${idx + 1}`,
          expected: expectedPart || '满足目标预期并可自动复测验证',
        };
      });

  const nextRevNo = (currentRevision?.revision_no ?? 1) + 1;
  const writeLocked = connectionLocked || isViewingHistory || !task.can_decide || writeBusy;

  const handleSaveNextDraft = async () => {
    setLocalError(null);
    if (!draftGoal.trim()) {
      setLocalError('请填写下一版需求目标后再保存草稿。');
      return;
    }
    const criteria = parseCriteria();
    await onSaveNextDraft({
      goal: draftGoal.trim(),
      acceptance_criteria: criteria,
      change_reason: draftReason.trim() || undefined,
      expected_state_version: task.state_version,
    });
  };

  useEffect(() => {
    setDraftRunner(currentRevRunner);
    setDraftRunnerExplicit(false);
  }, [currentRevision?.id, currentRevRunner]);

  const handleConfirmSwitch = async () => {
    setLocalError(null);
    const criteria = parseCriteria();
    if (!draftGoal.trim() || criteria.length === 0) {
      setLocalError('正式切版前须填写目标与至少 1 条验收条件。');
      setConfirmSwitchOpen(false);
      return;
    }
    const browserFields =
      draftRunner === 'ego_lite'
        ? { browser_runner: draftRunner, browser_profile_policy: draftProfilePolicy }
        : draftRunner !== 'playwright_chromium' || draftRunnerExplicit || currentRevRunner === 'ego_lite'
          ? { browser_runner: draftRunner, browser_profile_policy: null }
          : {};
    await onSwitchNewRevision({
      expected_state_version: task.state_version,
      mode: 'SWITCH_NEW_REVISION',
      goal: draftGoal.trim(),
      acceptance_criteria: criteria,
      change_reason: draftReason.trim() || '切入下一需求版本重规划',
      delivery_mode: currentRevision?.delivery_mode === 'REAL' ? 'REAL' : 'SIMULATION',
      ...browserFields,
    });
    setConfirmSwitchOpen(false);
    setDraftOpen(false);
  };

  return (
    <div className={compact ? 'revision-inline' : 'stack-12'} data-testid="task-revision-bar">
      {!compact && isViewingHistory && viewingRevision && currentRevision ? (
        <GuardBanner
          variant="partial"
          title={`正在查看历史需求版本 v${viewingRevision.revision_no} · 当前版本为 v${currentRevision.revision_no}（历史版本只读）`}
          description="历史版本与旧改动仅允许只读查阅，当前页面所有写提交与决策按钮已禁用；切版后新版将独立重规划，不沿用旧改动。"
          action={
            <button
              type="button"
              className="btn btn-primary btn-sm"
              data-testid="return-current-revision-btn"
              onClick={() => void onSelectRevision(null)}
            >
              返回当前版本 v{currentRevision.revision_no}
            </button>
          }
          testId="history-revision-banner"
        />
      ) : null}

      <div className="revision-inline">
        <label htmlFor="revision-switcher" className="sr-only">
          需求版本
        </label>
        <select
          id="revision-switcher"
          className="revision-select-compact mono"
          aria-label="切换需求版本"
          value={viewingRevision?.id ?? currentRevision?.id ?? ''}
          data-testid="revision-switcher"
          onChange={(e) => {
            const val = e.target.value;
            void onSelectRevision(val === currentRevision?.id ? null : val);
          }}
        >
          {revisions.length > 0 ? (
            revisions.map((rev) => (
              <option key={rev.id} value={rev.id}>
                版本 v{rev.revision_no}
                {rev.id === currentRevision?.id ? '（当前）' : '（历史只读）'}
              </option>
            ))
          ) : currentRevision ? (
            <option value={currentRevision.id}>版本 v{currentRevision.revision_no}</option>
          ) : null}
        </select>

        {nextRevisionDraft ? (
          <span className="badge badge-neutral" data-testid="next-revision-draft-badge">
            含 v{nextRevNo} 草稿（未生效）
          </span>
        ) : null}

        {task.can_decide ? (
          <button
            type="button"
            className="btn btn-text-quiet btn-sm"
            disabled={writeLocked}
            data-testid="toggle-next-revision-draft-btn"
            onClick={() => setDraftOpen((v) => !v)}
          >
            {draftOpen
              ? '收起草稿'
              : nextRevisionDraft
                ? `编辑 v${nextRevNo} 草稿`
                : `起草 v${nextRevNo}`}
          </button>
        ) : null}
      </div>

      {compact && isViewingHistory && viewingRevision && currentRevision ? (
        <div style={{ flexBasis: '100%' }}>
          <GuardBanner
            variant="partial"
            title={`正在查看历史需求版本 v${viewingRevision.revision_no} · 当前版本为 v${currentRevision.revision_no}（历史版本只读）`}
            description="历史版本与旧改动仅允许只读查阅，当前页面所有写提交与决策按钮已禁用；切版后新版将独立重规划，不沿用旧改动。"
            action={
              <button
                type="button"
                className="btn btn-primary btn-sm"
                data-testid="return-current-revision-btn"
                onClick={() => void onSelectRevision(null)}
              >
                返回当前版本 v{currentRevision.revision_no}
              </button>
            }
            testId="history-revision-banner"
          />
        </div>
      ) : null}

      {draftOpen && !isViewingHistory ? (
        <div className="modal-backdrop" role="presentation" onClick={(e) => { if (e.target === e.currentTarget) setDraftOpen(false); }}>
          <section className="modal-card modal-card-lg stack-12" role="dialog" aria-modal="true" data-testid="next-revision-draft-editor" aria-label="下一版需求草稿编辑器">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h3 className="subsection-title">
                下一版需求草稿（<span className="mono">v{nextRevNo}</span>）
              </h3>
              <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                保存草稿不撤销当前待办；正式切版后重新准入与规划
              </span>
            </div>

            <div className="stack-8">
              <label htmlFor="next-rev-goal" className="field-label">
                新版目标说明
              </label>
              <textarea
                id="next-rev-goal"
                className="input"
                rows={2}
                value={draftGoal}
                onChange={(e) => setDraftGoal(e.target.value)}
                placeholder="输入新版需求目标边界"
              />
            </div>

            <div className="stack-8">
              <label htmlFor="next-rev-criteria" className="field-label">
                新版验收条件（每行一条，格式：标题 | 预期结果）
              </label>
              <textarea
                id="next-rev-criteria"
                className="input mono"
                rows={3}
                value={draftCriteriaText}
                onChange={(e) => setDraftCriteriaText(e.target.value)}
              />
            </div>

            <div className="stack-8">
              <label htmlFor="next-rev-reason" className="field-label">
                切版变更说明
              </label>
              <input
                id="next-rev-reason"
                className="input"
                value={draftReason}
                onChange={(e) => setDraftReason(e.target.value)}
                placeholder="说明为何调整需求并切入新版"
              />
            </div>

            <div className="stack-8">
              <label htmlFor="next-rev-browser" className="field-label">
                新版浏览器自测驱动
              </label>
              <select
                id="next-rev-browser"
                className="input mono"
                data-testid="next-rev-browser-select"
                value={draftRunner}
                onChange={(e) => {
                  setDraftRunner(e.target.value as BrowserRunnerMode);
                  setDraftRunnerExplicit(true);
                }}
              >
                <option value="playwright_chromium">playwright_chromium（默认无头）</option>
                <option value="ego_lite">ego_lite（独立测试 Profile · 零触碰日常会话）</option>
              </select>
            </div>

            {localError ? <div className="field-error">{localError}</div> : null}

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-text-quiet btn-sm"
                onClick={() => setDraftOpen(false)}
              >
                收起
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={writeLocked}
                data-testid="save-next-draft-btn"
                onClick={() => void handleSaveNextDraft()}
              >
                保存 v{nextRevNo} 草稿（不切版）
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={writeLocked}
                data-testid="open-switch-revision-modal-btn"
                onClick={() => setConfirmSwitchOpen(true)}
              >
                正式切换到新版 v{nextRevNo}
              </button>
            </div>
          </section>
        </div>
      ) : null}

      {confirmSwitchOpen ? (
        <div className="modal-backdrop" role="presentation" data-testid="switch-revision-confirm-modal" onClick={(e) => { if (e.target === e.currentTarget) setConfirmSwitchOpen(false); }}>
          <div className="modal-card stack-16" role="dialog" aria-modal="true" aria-labelledby="switch-rev-modal-title">
            <h2 id="switch-rev-modal-title" className="section-title">
              确认正式切换到需求版本 v{nextRevNo}？
            </h2>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              切换后将撤销当前版本（v{currentRevision?.revision_no ?? 1}）在全部入口的待办，安全结束当前执行后，v{nextRevNo} 须重新准入、只读规划与授权。旧版代码改动仅留存历史只读查阅，不会自动沿用或迁移。
            </p>
            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setConfirmSwitchOpen(false)}
              >
                取消
              </button>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={writeLocked}
                data-testid="confirm-switch-revision-btn"
                onClick={() => void handleConfirmSwitch()}
              >
                {writeBusy ? '正在切版...' : `确认正式切换到 v${nextRevNo}`}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

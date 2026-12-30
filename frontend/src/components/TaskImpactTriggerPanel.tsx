import { useEffect, useState } from 'react';
import type { TaskDetailCore } from '../api/types';
import type { CreateImpactRequest, TaskImpactKind } from '../api/wave2Types';

export interface TaskImpactTriggerPanelProps {
  task: TaskDetailCore;
  stateVersion: number;
  isSingleRepo?: boolean;
  isTerminal: boolean;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onSubmitImpact: (body: CreateImpactRequest) => Promise<void>;
}

const IMPACT_KINDS: Array<{ value: TaskImpactKind; label: string }> = [
  { value: 'ADD_REPO', label: 'ADD_REPO · 申请增补仓库' },
  { value: 'BASELINE_CHANGED', label: 'BASELINE_CHANGED · 登记目标基线前进' },
  { value: 'BUSINESS_IMPACT', label: 'BUSINESS_IMPACT · 登记跨业务影响' },
  { value: 'APPROACH', label: 'APPROACH · 登记技术做法变更' },
];

/**
 * 083b131 契约项 2：开发期受阻影响发起入口（POST /v2/tasks/{id}/impacts），
 * 提交后由后端生成结构化 open_decisions[].context 并在顶部受阻确认卡呈现。
 */
export function TaskImpactTriggerPanel({
  task,
  stateVersion,
  isSingleRepo = false,
  isTerminal,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onSubmitImpact,
}: TaskImpactTriggerPanelProps) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<TaskImpactKind>(isSingleRepo ? 'BASELINE_CHANGED' : 'ADD_REPO');
  const [repoKey, setRepoKey] = useState('');
  const [assessment, setAssessment] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    if (isSingleRepo && kind === 'ADD_REPO') {
      setKind('BASELINE_CHANGED');
    }
  }, [isSingleRepo, kind]);

  if (isTerminal) return null;

  const disabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSingleRepo && kind === 'ADD_REPO') {
      setLocalError('当前项目为单仓结构，无需增补仓库。');
      return;
    }
    if (!assessment.trim()) {
      setLocalError('请填写受阻影响评估说明。');
      return;
    }
    if (kind === 'ADD_REPO' && !repoKey.trim()) {
      setLocalError('申请增补仓库时请填写目标仓库名（如 target-repo）。');
      return;
    }
    setLocalError(null);
    await onSubmitImpact({
      expected_state_version: stateVersion,
      kind,
      assessment: assessment.trim(),
      repo_key: repoKey.trim() || null,
    });
    setAssessment('');
    setRepoKey('');
    setOpen(false);
  };

  return (
    <section
      className="flat-section stack-12"
      data-testid="task-impact-trigger-panel"
      aria-label="发起开发期受阻影响确认"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div>
          <h3 className="subsection-title">开发期受阻影响登记（增补仓 / 基线 / 跨业务）</h3>
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            POST /v2/tasks/{task.id}/impacts · 提交后生成结构化待办供本人裁决
          </div>
        </div>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="toggle-impact-form-btn"
          disabled={disabled}
          aria-expanded={open}
          onClick={() => {
            setOpen((v) => !v);
            setLocalError(null);
          }}
        >
          {open ? '收起登记表' : '发起受阻影响确认'}
        </button>
      </div>

      {open ? (
        <form
          className="focus-panel bar-warn stack-12"
          data-testid="task-impact-form"
          onSubmit={(e) => void handleSubmit(e)}
        >
          <div className="form-row-2">
            <div className="stack-8">
              <label htmlFor="impact-kind-select" className="field-label">
                受阻影响类型
              </label>
              <select
                id="impact-kind-select"
                className="input mono"
                data-testid="impact-kind-select"
                disabled={disabled}
                value={kind}
                onChange={(e) => setKind(e.target.value as TaskImpactKind)}
              >
                {IMPACT_KINDS.map((item) => {
                  const disabledOpt = isSingleRepo && item.value === 'ADD_REPO';
                  return (
                    <option key={item.value} value={item.value} disabled={disabledOpt}>
                      {disabledOpt ? `${item.label}（当前项目为单仓结构）` : item.label}
                    </option>
                  );
                })}
              </select>
              {isSingleRepo ? (
                <div
                  style={{ fontSize: 12, color: 'var(--text-muted)' }}
                  data-testid="single-repo-add-repo-disabled-note"
                >
                  当前项目为单仓结构，已禁用 <span className="mono">ADD_REPO</span> 增补仓库选项。
                </div>
              ) : null}
            </div>
            <div className="stack-8">
              <label htmlFor="impact-repo-input" className="field-label">
                关联仓库名（增补仓必填，其他选填）
              </label>
              <input
                id="impact-repo-input"
                className="input mono"
                data-testid="impact-repo-input"
                disabled={disabled}
                value={repoKey}
                onChange={(e) => setRepoKey(e.target.value)}
                placeholder="例如：target-repo"
              />
            </div>
          </div>

          <div className="stack-8">
            <label htmlFor="impact-assessment-input" className="field-label">
              影响评估与事实依据（必填）
            </label>
            <textarea
              id="impact-assessment-input"
              className="input"
              rows={2}
              data-testid="impact-assessment-input"
              disabled={disabled}
              value={assessment}
              onChange={(e) => setAssessment(e.target.value)}
              placeholder="说明新增仓库理由、基线前进差异或跨业务受影响调用方"
            />
            {localError ? <div className="field-error">{localError}</div> : null}
          </div>

          <div style={{ display: 'flex', gap: 8 }}>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              data-testid="submit-impact-btn"
              disabled={disabled}
            >
              {writeBusy ? '正在提交...' : '提交受阻影响并生成确认待办'}
            </button>
          </div>
        </form>
      ) : null}
    </section>
  );
}

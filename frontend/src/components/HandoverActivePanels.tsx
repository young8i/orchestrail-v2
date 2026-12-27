import { useState, type ReactNode } from 'react';
import { normalizeHandoverConflictEntry } from '../api/responseNormalizers';
import type { TaskDetailCore } from '../api/types';
import type { HandoverReturnBody, HandoverState } from '../api/wave2Types';

export interface HandoverActiveSubPanelProps {
  task: TaskDetailCore;
  handover: HandoverState;
  baseDisabled: boolean;
  writeBusy: boolean;
  conflictErrorBox: ReactNode;
  onReturnHandover: (body: HandoverReturnBody) => Promise<void>;
  onCancelConflictReturn: () => void;
}

/** 态 3/4：接手中态 */
export function InHandoverStatePanel({
  task,
  handover,
  baseDisabled,
  conflictErrorBox,
  onReturnHandover,
}: Omit<HandoverActiveSubPanelProps, 'writeBusy' | 'onCancelConflictReturn'>) {
  const [changeSummary, setChangeSummary] = useState('');
  const [remainingNotes, setRemainingNotes] = useState('');
  const [copiedPath, setCopiedPath] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const baselines = Object.entries(handover.baseline_map ?? {});
  const allBarriersStopped =
    !handover.stop_barriers ||
    handover.stop_barriers.length === 0 ||
    handover.stop_barriers.every((b) => b.stopped);
  const canExposeWorkspace = Boolean(allBarriersStopped && handover.workspace_path);

  const handleCopyPath = async () => {
    if (!handover.workspace_path) return;
    try {
      await navigator.clipboard?.writeText(handover.workspace_path);
      setCopiedPath(true);
      setTimeout(() => setCopiedPath(false), 1500);
    } catch {
      setCopiedPath(false);
    }
  };

  const handleReturn = async () => {
    if (!changeSummary.trim()) {
      setLocalError('请填写本人改动说明后再交还给 Agent。');
      return;
    }
    setLocalError(null);
    await onReturnHandover({
      expected_state_version: task.state_version,
      change_summary: changeSummary.trim(),
      remaining_notes: remainingNotes.trim() || null,
    });
  };

  return (
    <section
      className="focus-panel bar-accent stack-12"
      data-testid="handover-state-in-handover"
      aria-label="本人接手中"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">本人代码接手（态 3/4 · 本人接手中）</h3>
          <span className="badge badge-accent">Agent 全单已停写</span>
        </div>
        {handover.stopped_at ? (
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            停写确认 {handover.stopped_at}
          </span>
        ) : null}
      </div>

      <div
        className="callout-strip"
        style={{
          background: 'var(--accent-soft)',
          color: 'var(--text-primary)',
          border: '1px solid var(--accent-border)',
        }}
      >
        <strong>人工改码不扣减自动修复次数</strong>。您可随时离开页面，任务持续保持接手中、不丢失进度、不转交他人；修改完成并停写后点击下方交还，人工改动将自动纳入完整测试与独立审查。
      </div>

      <div className="kv-list">
        <div className="kv-k">隔离工作区</div>
        <div className="kv-v" style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {canExposeWorkspace ? (
            <>
              <span className="code-chip" data-testid="handover-workspace-path">
                {handover.workspace_path}
              </span>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleCopyPath()}>
                {copiedPath ? '已复制路径' : '复制路径'}
              </button>
            </>
          ) : (
            <span className="st-warn" data-testid="handover-workspace-hidden-notice">
              停写栅栏回执未齐全，工作区路径已隐藏（收到全单回执前严禁修改代码）
            </span>
          )}
        </div>
        <div className="kv-k">分支信息</div>
        <div className="kv-v mono">{handover.branch_name ?? 'task/isolated-handover'}</div>
        <div className="kv-k">允许修改白名单</div>
        <div className="kv-v mono">
          {(handover.allowed_repos ?? handover.repo_keys ?? []).join(', ') || '—'}
        </div>
        {baselines.length > 0 ? (
          <>
            <div className="kv-k">基线提交</div>
            <div className="kv-v mono">
              {baselines.map(([repo, sha]) => `${repo}@${sha}`).join(' · ')}
            </div>
          </>
        ) : null}
      </div>

      <div className="stack-8">
        <label htmlFor="handover-change-summary" className="field-label">
          本人改动说明（必填）
        </label>
        <textarea
          id="handover-change-summary"
          className="input"
          rows={2}
          data-testid="handover-change-summary-input"
          disabled={baseDisabled}
          value={changeSummary}
          onChange={(e) => setChangeSummary(e.target.value)}
          placeholder="简述本次手工改码涉及的文件与修复点"
        />
        <label htmlFor="handover-remaining-notes" className="field-label">
          未完成事项与交接提示（选填）
        </label>
        <input
          id="handover-remaining-notes"
          className="input"
          data-testid="handover-remaining-notes-input"
          disabled={baseDisabled}
          value={remainingNotes}
          onChange={(e) => setRemainingNotes(e.target.value)}
          placeholder="例如：请 Agent 补跑完整回归并核验独立审查"
        />
        {localError ? <div className="field-error">{localError}</div> : null}
      </div>

      {conflictErrorBox}

      <div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="handover-return-btn"
          disabled={baseDisabled || !canExposeWorkspace}
          onClick={() => void handleReturn()}
        >
          我已停写，交还给 Agent
        </button>
      </div>
    </section>
  );
}

/** 态 4/4：交还差异核对与冲突处理态 */
export function ReturnConflictStatePanel({
  task,
  handover,
  baseDisabled,
  writeBusy,
  conflictErrorBox,
  onReturnHandover,
  onCancelConflictReturn,
}: HandoverActiveSubPanelProps) {
  const [conflictResolvedChecked, setConflictResolvedChecked] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);
  const conflicts = Array.isArray(handover.conflict_files)
    ? handover.conflict_files.map(normalizeHandoverConflictEntry)
    : [];

  const handleRetryReturn = async () => {
    if (!conflictResolvedChecked) {
      setLocalError('请先勾选确认已在隔离工作区解决上述冲突或移除超范围改动。');
      return;
    }
    setLocalError(null);
    await onReturnHandover({
      expected_state_version: task.state_version,
      change_summary: '已解决交还冲突并重新核对差异',
      remaining_notes: null,
    });
  };

  return (
    <section
      className="focus-panel bar-danger stack-12"
      data-testid="handover-state-return-conflict"
      aria-label="交还差异核对与冲突处理"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">本人代码接手（态 4/4 · 交还差异核对与冲突处理）</h3>
          <span className="badge badge-danger">检测到 {conflicts.length} 处冲突 / 超范围变更</span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          绝不静默丢弃人工改动
        </span>
      </div>

      {handover.diff_summary ? (
        <div className="callout-strip">本地与基线变更摘要：{handover.diff_summary}</div>
      ) : null}

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>仓库</th>
              <th>文件路径</th>
              <th>问题类型</th>
              <th>差异与冲突说明</th>
            </tr>
          </thead>
          <tbody>
            {conflicts.map((item) => (
              <tr key={`${item.repo_key}-${item.file_path}`}>
                <td className="mono">
                  <strong>{item.repo_key}</strong>
                </td>
                <td className="mono">{item.file_path}</td>
                <td>
                  <span className="badge badge-danger">
                    {item.conflict_type === 'OUT_OF_SCOPE' ? '超出授权范围' : '基线合并冲突'}
                  </span>
                </td>
                <td>{item.summary}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <label className="switch-label">
        <input
          type="checkbox"
          data-testid="handover-conflict-resolved-checkbox"
          disabled={baseDisabled}
          checked={conflictResolvedChecked}
          onChange={(e) => {
            setConflictResolvedChecked(e.target.checked);
            setLocalError(null);
          }}
        />
        <span>我已在隔离工作区解决冲突或移除未授权仓库改动，并确认当前已停写</span>
      </label>

      {localError ? <div className="field-error">{localError}</div> : null}
      {conflictErrorBox}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="handover-retry-return-btn"
          disabled={baseDisabled || !conflictResolvedChecked}
          onClick={() => void handleRetryReturn()}
        >
          解决冲突后重新交还
        </button>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="handover-cancel-return-btn"
          disabled={writeBusy}
          onClick={onCancelConflictReturn}
        >
          取消交还，回退到接手中继续处理
        </button>
      </div>
    </section>
  );
}

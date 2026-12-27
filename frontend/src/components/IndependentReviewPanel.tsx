import { useState } from 'react';
import type { ApiError } from '../api/errors';
import type { TaskDetailCore } from '../api/types';
import { AIReviewMetaStrip } from './AIMetadataStrips';
import type {
  ReviewRecord,
  SubmitReviewObjectionsRequest,
} from '../api/wave2Types';

export interface IndependentReviewPanelProps {
  task: TaskDetailCore;
  reviews: ReviewRecord[];
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onSubmitObjections: (
    reviewId: string,
    body: SubmitReviewObjectionsRequest,
  ) => Promise<void>;
  onRefreshState: () => Promise<void>;
}

/**
 * F-25 独立只读审查结果与结构化异议复审面板：
 * - 明确标识审查范围覆盖「含人工改动在内的全量变更」；
 * - 区分阻断项与折叠纯建议项；
 * - 结构化异议表单提交独立 Agent 复审，严禁提供「强制通过 / 忽略阻断」按钮。
 */
export function IndependentReviewPanel({
  task,
  reviews,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onSubmitObjections,
  onRefreshState,
}: IndependentReviewPanelProps) {
  const [selectedIssueId, setSelectedIssueId] = useState('');
  const [facts, setFacts] = useState('');
  const [testcaseRef, setTestcaseRef] = useState('');
  const [rationale, setRationale] = useState('');
  const [showAdvisory, setShowAdvisory] = useState(false);
  const [localError, setLocalError] = useState<string | null>(null);

  if (reviews.length === 0) return null;

  const latest = reviews[0]!;
  const disabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;
  const incompleteOrMissingManual =
    !latest.covers_manual_changes || latest.verdict.toUpperCase() === 'INCOMPLETE';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const issueId = selectedIssueId || latest.blocking_issues[0]?.id || '';
    if (!issueId) {
      setLocalError('请先选择需要提出异议的阻断审查项。');
      return;
    }
    if (!facts.trim() || !testcaseRef.trim() || !rationale.trim()) {
      setLocalError('事实描述、关联用例编号与异议理由均为必填项。');
      return;
    }
    setLocalError(null);
    await onSubmitObjections(latest.review_id, {
      expected_state_version: task.state_version,
      items: [
        {
          issue_id: issueId,
          facts: facts.trim(),
          testcase_ref: testcaseRef.trim(),
          rationale: rationale.trim(),
        },
      ],
    });
    setFacts('');
    setTestcaseRef('');
    setRationale('');
  };

  return (
    <section
      className="flat-section stack-16"
      data-testid="independent-review-panel"
      aria-label="独立只读审查结果与异议复审"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h2 className="section-title">独立只读代码审查结果</h2>
          <span className="badge badge-neutral">
            {latest.reviewer_profile || 'INDEPENDENT_REVIEWER'} · 只读隔离会话
          </span>
          <span
            className={`badge ${
              latest.verdict === 'PASS' && !incompleteOrMissingManual
                ? 'badge-ok'
                : 'badge-danger'
            }`}
            data-testid="review-verdict-badge"
          >
            结论：{latest.verdict}
          </span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {latest.review_id}
        </span>
      </div>

      <AIReviewMetaStrip review={latest} />

      {/* 覆盖范围标识：含人工改动在内的全量变更 */}
      {incompleteOrMissingManual ? (
        <div
          className="callout-strip"
          role="alert"
          data-testid="review-incomplete-alert"
          style={{
            background: 'var(--danger-soft)',
            color: 'var(--danger)',
            border: '1px solid var(--danger-border)',
            fontWeight: 600,
          }}
        >
          独立审查未完成或遗漏人工接手改动，当前禁止生成交付确认！必须等待独立只读审查完整覆盖含人工改动在内的全部变更并输出 PASS。
        </div>
      ) : (
        <div
          className="callout-strip"
          data-testid="review-manual-coverage-badge"
          style={{
            background: 'var(--ok-soft)',
            color: 'var(--ok)',
            border: '1px solid var(--ok-border)',
          }}
        >
          ✓ 审查范围已核验覆盖<strong>含人工改动在内的全量变更</strong>（
          <span className="mono">
            {Object.entries(latest.reviewed_commits_map)
              .map(([repo, sha]) => `${repo}@${sha}`)
              .join(' · ') || '全量变更'}
          </span>
          ）。
        </div>
      )}

      {/* 阻断项列表 */}
      <div className="stack-8">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">
            阻断审查项（{latest.blocking_issues.length}）
          </h3>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            须修复或经独立审查 Agent 复审消除，严禁人工强制通过
          </span>
        </div>

        {latest.blocking_issues.length === 0 ? (
          <div className="empty-state">当前无阻断审查项。</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>编号</th>
                  <th>级别</th>
                  <th>位置</th>
                  <th>审查结论与依据</th>
                  <th>状态</th>
                </tr>
              </thead>
              <tbody>
                {latest.blocking_issues.map((issue) => (
                  <tr key={issue.id} data-review-issue={issue.id}>
                    <td className="mono">
                      <strong>{issue.id}</strong>
                    </td>
                    <td>
                      <span className="badge badge-danger">阻断</span>
                    </td>
                    <td className="mono">
                      {issue.repo_key ? `${issue.repo_key}:` : ''}
                      {issue.file_path ?? '—'}
                    </td>
                    <td>
                      <strong>{issue.title}</strong>
                      <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
                        {issue.detail}
                      </div>
                    </td>
                    <td>
                      <span
                        className={
                          issue.status === 'OBJECTION_PENDING'
                            ? 'st-warn'
                            : issue.status === 'RESOLVED'
                              ? 'st-ok'
                              : 'st-danger'
                        }
                      >
                        {issue.status === 'OBJECTION_PENDING'
                          ? '待独立 Agent 复审'
                          : issue.status === 'RESOLVED'
                            ? '✓ 已解决'
                            : '阻断交付'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 结构化异议复审表单（仅在存在阻断项时呈现） */}
      {latest.blocking_issues.length > 0 ? (
        <form
          className="focus-panel bar-warn stack-12"
          data-testid="review-objection-form"
          onSubmit={(e) => void handleSubmit(e)}
        >
          <div className="section-bar" style={{ marginBottom: 0 }}>
            <h3 className="subsection-title">提交事实异议并请求独立 Agent 复审</h3>
            <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              state v{task.state_version}
            </span>
          </div>

          <div className="form-row-2">
            <div className="stack-8">
              <label htmlFor="objection-issue-select" className="field-label">
                选择阻断异议项
              </label>
              <select
                id="objection-issue-select"
                className="input mono"
                data-testid="objection-issue-select"
                disabled={disabled}
                value={selectedIssueId || latest.blocking_issues[0]?.id || ''}
                onChange={(e) => setSelectedIssueId(e.target.value)}
              >
                {latest.blocking_issues.map((issue) => (
                  <option key={issue.id} value={issue.id}>
                    {issue.id} · {issue.title}
                  </option>
                ))}
              </select>
            </div>
            <div className="stack-8">
              <label htmlFor="objection-testcase-ref" className="field-label">
                关联用例 / 验收条件编号（必填）
              </label>
              <input
                id="objection-testcase-ref"
                className="input mono"
                data-testid="objection-testcase-input"
                disabled={disabled}
                value={testcaseRef}
                onChange={(e) => setTestcaseRef(e.target.value)}
                placeholder="例如：A1 / TC-1"
              />
            </div>
          </div>

          <div className="stack-8">
            <label htmlFor="objection-facts" className="field-label">
              客观事实与代码依据（必填）
            </label>
            <textarea
              id="objection-facts"
              className="input"
              rows={2}
              data-testid="objection-facts-input"
              disabled={disabled}
              value={facts}
              onChange={(e) => setFacts(e.target.value)}
              placeholder="引用具体提交、调用链或自动化测试实测证据"
            />
          </div>

          <div className="stack-8">
            <label htmlFor="objection-rationale" className="field-label">
              异议复审理由（必填）
            </label>
            <input
              id="objection-rationale"
              className="input"
              data-testid="objection-rationale-input"
              disabled={disabled}
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              placeholder="说明为何认为该阻断项属于误报或已被测试覆盖"
            />
          </div>

          {localError ? <div className="field-error">{localError}</div> : null}

          {writeError ? (
            <div
              className="callout-strip stack-8"
              data-testid="review-objection-error"
              style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
            >
              <div>
                <span className="code-chip" style={{ marginRight: 6 }}>
                  {writeError.code}
                </span>
                {writeError.userMessage}
              </div>
              {writeError.isVersionConflict ? (
                <div>
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    data-testid="review-conflict-refresh-btn"
                    onClick={() => void onRefreshState()}
                  >
                    刷新最新状态重核
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}

          <div>
            <button
              type="submit"
              className="btn btn-primary btn-sm"
              data-testid="submit-review-objection-btn"
              disabled={disabled}
            >
              {writeBusy ? '正在提交复审...' : '提交结构化异议并触发独立复审'}
            </button>
          </div>
        </form>
      ) : null}

      {/* 历史异议复审记录 */}
      {latest.objections.length > 0 ? (
        <div className="stack-8" data-testid="review-objections-history">
          <h3 className="subsection-title">历次异议复审记录（{latest.objections.length}）</h3>
          <ul className="structured-missing-list">
            {latest.objections.map((obj) => (
              <li key={obj.id} className="missing-item-row">
                <span className="code-chip">{obj.issue_id}</span>
                <span className="code-chip">{obj.testcase_ref}</span>
                <span className="badge badge-warn">{obj.status}</span>
                <span>{obj.facts}</span>
                {obj.reviewer_reply ? (
                  <span style={{ color: 'var(--text-secondary)' }}>
                    · 复审回复：{obj.reviewer_reply}
                  </span>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {/* 纯建议折叠区 */}
      {latest.advisory_notes.length > 0 ? (
        <div className="stack-8">
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            style={{ alignSelf: 'flex-start' }}
            data-testid="toggle-advisory-notes-btn"
            aria-expanded={showAdvisory}
            onClick={() => setShowAdvisory((v) => !v)}
          >
            {showAdvisory ? '收起' : '展开'}纯建议项（{latest.advisory_notes.length} 条 · 仅记录，不阻塞交付）
          </button>
          {showAdvisory ? (
            <ul className="structured-missing-list" data-testid="advisory-notes-list">
              {latest.advisory_notes.map((note) => (
                <li key={note.id} className="missing-item-row">
                  <span className="code-chip">{note.id}</span>
                  <strong>{note.title}</strong>
                  <span style={{ color: 'var(--text-secondary)' }}>{note.detail}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

import { useState } from 'react';
import type { ApiError } from '../api/errors';
import type { OpenDecision, TaskDetailCore } from '../api/types';
import type { Wave2DecisionPayload } from '../api/wave2Types';
import type { DecisionActionType } from '../api/writeTypes';
import {
  BaselineImpactBlockedPanel,
  BizImpactBlockedPanel,
} from './BlockedBaselineBizPanels';

export interface BlockedDecisionPanelProps {
  task: TaskDetailCore;
  decision: OpenDecision;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onResolve: (
    decisionId: string,
    action: DecisionActionType,
    reason?: string,
    payload?: Wave2DecisionPayload,
  ) => Promise<void>;
  onRefreshState: () => Promise<void>;
}

const BLOCKED_TYPES = new Set([
  'ADD_REPO_CONFIRM',
  'BASELINE_IMPACT_CONFIRM',
  'BIZ_IMPACT_CONFIRM',
]);

export function isBlockedDecisionType(decisionType?: string): boolean {
  return Boolean(decisionType && BLOCKED_TYPES.has(decisionType));
}

export function BlockedDecisionPanel({
  task,
  decision,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onResolve,
  onRefreshState,
}: BlockedDecisionPanelProps) {
  const [reason, setReason] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  if (!isBlockedDecisionType(decision.decision_type)) return null;

  const disabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  const conflictBox = writeError ? (
    <div
      className="callout-strip stack-8"
      data-testid="blocked-decision-error"
      style={{
        background: 'var(--danger-soft)',
        color: 'var(--danger)',
        border: '1px solid var(--danger-border)',
      }}
    >
      <div style={{ fontWeight: 600 }}>
        <span className="code-chip" style={{ marginRight: 6 }}>
          {writeError.code}
        </span>
        {writeError.userMessage}
      </div>
      <div style={{ fontSize: 12 }}>
        {writeError.isVersionConflict
          ? `服务端最新版本：state v${writeError.details?.current_state_version ?? '?'} / todo #${writeError.details?.current_todo_version ?? '?'}。您的选择与说明已保留，请先一键刷新重核。`
          : writeError.guidance}
      </div>
      {writeError.isVersionConflict ? (
        <div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="blocked-conflict-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            一键刷新并重核最新事实
          </button>
        </div>
      ) : null}
    </div>
  ) : null;

  if (decision.decision_type === 'BASELINE_IMPACT_CONFIRM') {
    return (
      <BaselineImpactBlockedPanel
        task={task}
        decision={decision}
        disabled={disabled}
        conflictBox={conflictBox}
        onResolve={onResolve}
      />
    );
  }

  if (decision.decision_type === 'BIZ_IMPACT_CONFIRM') {
    return (
      <BizImpactBlockedPanel
        task={task}
        decision={decision}
        disabled={disabled}
        conflictBox={conflictBox}
        onResolve={onResolve}
      />
    );
  }

  // F-13: ADD_REPO_CONFIRM
  const fallbackRepoKey = decision.target_ref ?? 'target-repo';
  const addRepo = decision.context?.add_repo ?? {
    repo_key: fallbackRepoKey,
    previous_role: '仅联调（只读）',
    baseline_sha: '待核实',
    reason: '需同步调整关联仓库逻辑以满足验收条件',
    impact_scope: '仅影响目标变更接口，不改变已确认仓进度',
    plan_diff: `新增 ${fallbackRepoKey} 参数校验与精确匹配查询逻辑`,
    extra_testcases: [
      { id: 'TC-ADD-1', title: '增补仓接口精确匹配', expected_result: '返回精确命中记录' },
    ],
    repo_grants: [{ repo_key: fallbackRepoKey, has_write_grant: true }],
    range_confirmed: false,
  };
  const missingGrant = addRepo.repo_grants.some((g) => !g.has_write_grant);

  const handleConfirm = async () => {
    setLocalError(null);
    await onResolve(decision.id, 'CONFIRM', reason.trim() || undefined, {
      repo_key: addRepo.repo_key,
      recheck_permission: missingGrant && Boolean(addRepo.range_confirmed),
    });
  };

  const handleReject = async () => {
    if (!reason.trim()) {
      setLocalError('拒绝增补仓库时请填写理由，以便在原仓库范围内另提方案。');
      return;
    }
    setLocalError(null);
    await onResolve(decision.id, 'REJECT', reason.trim(), { repo_key: addRepo.repo_key });
  };

  return (
    <section
      className="focus-panel bar-warn stack-12"
      data-testid="blocked-panel-add-repo"
      aria-label="增补仓库结构化确认"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span className="badge badge-warn">开发期受阻 · 增补仓库确认</span>
          <span className="code-chip">{addRepo.repo_key}</span>
          <span className="code-chip">基线 {addRepo.baseline_sha}</span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          待办 #{decision.todo_version} · state v{task.state_version}
        </span>
      </div>

      <h2 className="section-title">{decision.title}</h2>

      <div className="kv-list">
        <div className="kv-k">角色变化</div>
        <div className="kv-v">
          {addRepo.previous_role ?? '仅联调（只读）'} → <strong>拟修改</strong>
        </div>
        <div className="kv-k">增补理由</div>
        <div className="kv-v">{addRepo.reason}</div>
        <div className="kv-k">影响范围</div>
        <div className="kv-v">{addRepo.impact_scope}</div>
        <div className="kv-k">方案差异</div>
        <div className="kv-v">{addRepo.plan_diff}</div>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>仓库</th>
              <th>实时写权限状态</th>
              <th>说明</th>
            </tr>
          </thead>
          <tbody>
            {addRepo.repo_grants.map((grant) => (
              <tr key={grant.repo_key}>
                <td className="mono">
                  <strong>{grant.repo_key}</strong>
                </td>
                <td>
                  <span className={grant.has_write_grant ? 'st-ok' : 'st-danger'}>
                    {grant.has_write_grant ? '✓ 已有写权' : '✕ 缺少写权'}
                  </span>
                </td>
                <td>
                  {grant.detail ??
                    (grant.has_write_grant ? '满足逐仓写授权交集' : '请先在既有权限系统补齐写权限')}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {addRepo.extra_testcases.length > 0 ? (
        <div className="stack-8">
          <div className="subsection-title">新增补测用例（未变内容不重问）</div>
          <ul className="structured-missing-list">
            {addRepo.extra_testcases.map((tc) => (
              <li key={tc.id} className="missing-item-row">
                <span className="code-chip">{tc.id}</span>
                <strong>{tc.title}</strong>
                <span style={{ color: 'var(--text-secondary)' }}>预期：{tc.expected_result}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {missingGrant ? (
        <div
          className="callout-strip"
          data-testid="add-repo-missing-grant-notice"
          style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
        >
          {addRepo.range_confirmed
            ? `范围已确认，缺少 ${addRepo.repo_key} 写权限；请先补齐该仓写授权后再点击「复核权限并继续」。`
            : `当前缺少 ${addRepo.repo_key} 实时写权限，已暂禁该仓写入；确认范围后仍须补齐权限方可执行。`}
        </div>
      ) : null}

      {conflictBox}

      <div className="stack-8">
        <label htmlFor="add-repo-reason" className="field-label">
          决议备注 / 拒绝理由（拒绝时必填）
        </label>
        <input
          id="add-repo-reason"
          className="input"
          data-testid="add-repo-reason-input"
          disabled={disabled}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder="可补充确认说明，或填写拒绝后要求在原仓库内另提方案的依据"
        />
        {localError ? <div className="field-error">{localError}</div> : null}
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          data-testid="add-repo-confirm-btn"
          disabled={disabled || (missingGrant && !addRepo.range_confirmed)}
          onClick={() => void handleConfirm()}
        >
          {missingGrant && addRepo.range_confirmed
            ? '复核权限并继续'
            : '仅确认新增仓库与补测变化'}
        </button>
        <button
          type="button"
          className="btn btn-danger-outline btn-sm"
          data-testid="add-repo-reject-btn"
          disabled={disabled}
          onClick={() => void handleReject()}
        >
          拒绝，要求在原仓库内另提方案
        </button>
      </div>
    </section>
  );
}

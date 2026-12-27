import { useState } from 'react';
import type { ApiError } from '../api/errors';
import type {
  DeliveryRepoItem,
  OpenDecision,
  TaskDetailCore,
  TaskRevisionDetail,
} from '../api/types';
import type {
  DecisionActionType,
  DecisionBindingPayload,
  PlanVersionDetail,
} from '../api/writeTypes';
import { CountdownClock } from './CountdownClock';
import { resolveDecisionMeta } from './decisionCardMeta';

export interface DecisionCardProps {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  decision: OpenDecision | null;
  repos: DeliveryRepoItem[];
  planVersions?: PlanVersionDetail[];
  connectionLocked: boolean;
  isViewingHistory?: boolean;
  readOnly?: boolean;
  writeBusy?: boolean;
  writeError?: ApiError | null;
  onResolveDecision?: (
    action: DecisionActionType,
    reason?: string,
    payload?: DecisionBindingPayload,
  ) => Promise<void>;
  onRefreshState?: () => Promise<void>;
  onPrimaryAction?: () => void;
  onSecondaryAction?: () => void;
  onCancelAction?: () => void;
}

export function DecisionCard({
  task,
  revision,
  decision,
  repos,
  planVersions = [],
  connectionLocked,
  isViewingHistory = false,
  readOnly = task.readonly_workspace_only,
  writeBusy = false,
  writeError = null,
  onResolveDecision,
  onRefreshState,
  onPrimaryAction,
  onSecondaryAction,
  onCancelAction,
}: DecisionCardProps) {
  const [showRejectBox, setShowRejectBox] = useState(false);
  const [rejectReason, setRejectReason] = useState('');
  const [localReasonErr, setLocalReasonErr] = useState<string | null>(null);

  const boundPlan =
    (decision?.target_ref
      ? planVersions.find((p) => p.plan_version_id === decision.target_ref)
      : undefined) ??
    [...planVersions].sort((a, b) => b.plan_no - a.plan_no)[0] ??
    null;

  const hasSimulation =
    repos.some((r) => r.mode === 'SIMULATION') ||
    decision?.decision_type === 'DELIVERY_CONFIRM_SIMULATION';
  const isRealDeliveryDecision =
    decision?.decision_type === 'DELIVERY_CONFIRM_REAL' ||
    (!hasSimulation && decision?.decision_type === 'DELIVERY_CONFIRM');
  const hasUnknownRepo = repos.some(
    (r) => r.repo_status === 'WRITE_UNKNOWN' || r.repo_status === 'UNKNOWN',
  );
  const hasPrevMrExternalBlock = repos.some(
    (r) => r.re_delivery_branch === 'BLOCKED_EXTERNAL_COMMITS',
  );
  const modifiedRepos = repos.filter((r) => r.action_kind !== 'PLANNED_NOOP');
  const confirmedRepos = boundPlan?.confirmed_repos ?? [];
  const meta = resolveDecisionMeta(
    decision,
    task.stage_label,
    confirmedRepos.length || modifiedRepos.length,
  );

  const barClass =
    connectionLocked || isViewingHistory || hasUnknownRepo || hasPrevMrExternalBlock
      ? 'bar-warn'
      : hasSimulation
        ? 'bar-sim'
        : decision
          ? 'bar-accent'
          : '';
  const badgeClass =
    connectionLocked || isViewingHistory || hasUnknownRepo || hasPrevMrExternalBlock
      ? 'badge-warn'
      : hasSimulation
        ? 'badge-sim'
        : meta.badgeClass;

  const submitDisabled =
    connectionLocked ||
    isViewingHistory ||
    readOnly ||
    !task.can_decide ||
    !decision ||
    hasUnknownRepo ||
    hasPrevMrExternalBlock ||
    writeBusy;

  const lockReason = connectionLocked
    ? '连接已断开 · 待同步：已全局禁用全部决策与提交按钮，仅当事件流重连且重新拉取服务端权威状态成功后解除。'
    : isViewingHistory
      ? '正在查看历史需求版本：已禁止所有写提交与决策动作，请返回当前版本后再操作。'
      : hasPrevMrExternalBlock
        ? '检测到原开放 MR 源分支含他人新提交（BLOCKED_EXTERNAL_COMMITS）：已硬性阻断交付确认，严禁强推覆盖。'
        : hasUnknownRepo
          ? '存在远端结果未知的仓库（WRITE_UNKNOWN）：已锁止提交，请先执行只读对账。'
          : readOnly
            ? '当前处于 V2-1 只读任务工作区阶段：仅展示绑定依据与前置核验，严禁发起写提交或执行触发。'
            : !task.can_decide
              ? '当前账号非任务唯一负责人，禁止代办提交。'
              : null;

  const handlePrimary = () => {
    if (submitDisabled) return;
    if (onPrimaryAction) {
      onPrimaryAction();
      return;
    }
    if (onResolveDecision && decision) {
      if (decision.decision_type === 'PLAN_CONFIRM' && boundPlan) {
        const binding: DecisionBindingPayload = {
          plan_version_id: boundPlan.plan_version_id,
          testcase_digest: boundPlan.testcase_digest,
          confirmed_repos: [...boundPlan.confirmed_repos],
          repo_baselines: { ...boundPlan.repo_baselines },
        };
        void onResolveDecision('CONFIRM', undefined, binding);
        return;
      }
      void onResolveDecision(meta.primaryAction);
    }
  };

  const handleSecondary = () => {
    if (submitDisabled) return;
    if (onSecondaryAction) {
      onSecondaryAction();
      return;
    }
    if (decision?.decision_type === 'PLAN_CONFIRM') {
      setShowRejectBox((v) => !v);
      setLocalReasonErr(null);
      return;
    }
    if (onResolveDecision) void onResolveDecision(meta.secondaryAction);
  };

  const handleConfirmRejectReplan = async () => {
    if (submitDisabled || !onResolveDecision) return;
    if (!rejectReason.trim()) {
      setLocalReasonErr('请填写退回重拟意见，以便同 Run 重新规划方案。');
      return;
    }
    setLocalReasonErr(null);
    await onResolveDecision('REJECT_REPLAN', rejectReason.trim());
    setShowRejectBox(false);
    setRejectReason('');
  };

  return (
    <section
      className={`decision-bar ${barClass} stack-12`}
      id="decisionPanel"
      aria-label="决策绑定卡"
      data-testid="decision-card"
    >
      <div className="decision-bar-main">
        <div className="decision-bar-info">
          <div className="decision-bar-title-row">
            <h2 className="section-title">
              {decision ? decision.title : '当前无待提交决策'}
            </h2>
            {hasSimulation || connectionLocked || isViewingHistory || hasUnknownRepo || hasPrevMrExternalBlock ? (
              <span className={`badge ${badgeClass}`}>
                {connectionLocked
                  ? '连接已断开'
                  : isViewingHistory
                    ? '历史版本只读'
                    : hasSimulation
                      ? '模拟交付（零写入）'
                      : meta.badgeText}
              </span>
            ) : null}
          </div>

          <div className="decision-bar-meta">
            {isRealDeliveryDecision ? (
              <span
                style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}
                data-testid="decision-card-real-commitment"
              >
                <CountdownClock
                  kind="approval"
                  expiresAt={decision?.expires_at ?? task.approval_expires_at}
                  testId="decision-card-approval-clock"
                />
                <span>本平台绝不自动合并或触发生产发布</span>
              </span>
            ) : (
              <span>
                负责人 {task.owner_name}（{task.can_decide ? '本人有效' : '非负责人不可代办'}）
              </span>
            )}
            {decision?.binding_hash ? (
              <span className="mono" title={decision.binding_hash}>
                校验 {decision.binding_hash}
              </span>
            ) : null}
          </div>

          {boundPlan && decision?.decision_type === 'STEPS_SUPPLEMENT_CONFIRM' ? (
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              仅重确认变化用例：<span className="mono">{boundPlan.changed_ids.join('、') || '变化项'}</span>
              ；其余用例与方案范围沿用原确认。
            </div>
          ) : null}
        </div>

        <div className="decision-bar-actions">
          <button
            type="button"
            className="btn btn-text-quiet btn-sm"
            disabled={
              submitDisabled ||
              Boolean(
                decision &&
                  [
                    'ADD_REPO_CONFIRM',
                    'BASELINE_IMPACT_CONFIRM',
                    'BIZ_IMPACT_CONFIRM',
                    'NOOP_CLOSE_CONFIRM',
                  ].includes(decision.decision_type),
              )
            }
            aria-disabled={submitDisabled}
            data-decision-action="cancel"
            onClick={
              submitDisabled
                ? undefined
                : (onCancelAction ??
                  (() => {
                    if (onResolveDecision) void onResolveDecision(meta.cancelAction);
                  }))
            }
          >
            {meta.cancelLabel}
          </button>

          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={submitDisabled}
            aria-disabled={submitDisabled}
            data-decision-action="secondary"
            onClick={handleSecondary}
          >
            {meta.secondaryLabel}
          </button>

          <button
            type="button"
            className={`btn ${meta.isSimPrimary ? 'btn-sim' : 'btn-primary'}`}
            disabled={submitDisabled}
            aria-disabled={submitDisabled}
            data-decision-action="primary"
            onClick={handlePrimary}
          >
            {writeBusy ? '正在提交决定...' : meta.primaryLabel}
          </button>
        </div>
      </div>

      {writeError ? (
        <div
          className="callout-strip stack-8"
          data-testid="decision-error-box"
          style={{
            background: writeError.isReadOnlyBlocked ? 'var(--bg-subtle)' : 'var(--danger-soft)',
            color: writeError.isReadOnlyBlocked ? 'var(--text-primary)' : 'var(--danger)',
            borderLeft: `3px solid ${writeError.isReadOnlyBlocked ? 'var(--border-strong)' : 'var(--danger)'}`,
          }}
        >
          <div style={{ fontWeight: 500 }}>
            <span className="code-chip" style={{ marginRight: 6 }}>
              {writeError.code}
            </span>
            {writeError.userMessage}
          </div>
          {writeError.isVersionConflict ? (
            <div style={{ fontSize: 12 }}>
              服务端最新版本：
              <span className="mono">
                state v{writeError.details?.current_state_version ?? '?'}
                {writeError.details?.current_todo_version != null
                  ? ` / todo #${writeError.details.current_todo_version}`
                  : ''}
              </span>
              。您的输入已保留，请先刷新核对最新事实。
            </div>
          ) : (
            <div style={{ fontSize: 12 }}>{writeError.guidance}</div>
          )}
          {writeError.isVersionConflict && onRefreshState ? (
            <div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                data-testid="conflict-refresh-btn"
                onClick={() => void onRefreshState()}
              >
                刷新最新权威状态
              </button>
            </div>
          ) : null}
        </div>
      ) : null}

      {lockReason ? (
        <div
          className="callout-strip"
          data-testid="decision-lock-reason"
          style={{
            background: connectionLocked || isViewingHistory ? 'var(--warn-soft)' : 'var(--bg-subtle)',
            color: connectionLocked || isViewingHistory ? 'var(--warn)' : 'var(--text-secondary)',
          }}
        >
          {lockReason}
        </div>
      ) : null}

      {showRejectBox ? (
        <div className="stack-8" data-testid="reject-replan-form">
          <label htmlFor="reject-replan-reason" className="field-label">
            退回重拟意见（必填，留在同 Run 生成新版方案）
          </label>
          <textarea
            id="reject-replan-reason"
            className="input"
            rows={2}
            data-testid="reject-replan-reason-input"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="说明需要调整的方案范围或补充的验收步骤"
          />
          {localReasonErr ? <div className="field-error">{localReasonErr}</div> : null}
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              type="button"
              className="btn btn-danger-outline btn-sm"
              disabled={submitDisabled}
              data-testid="confirm-reject-replan-btn"
              onClick={() => void handleConfirmRejectReplan()}
            >
              确认退回重拟
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setShowRejectBox(false)}
            >
              收起
            </button>
          </div>
        </div>
      ) : null}

      <details className="decision-details-drawer">
        <summary className="decision-details-summary">
          <span>核对前置检查、绑定仓库与安全边界 ▾</span>
        </summary>
        <div className="decision-details-body">
          <ul className="check-list">
            <li className="check-row">
              <span>单人负责与实时权限</span>
              <span className={task.can_decide ? 'st-ok' : 'st-danger'}>
                {task.can_decide ? `✓ ${task.owner_name} 本人有效` : '× 非负责人禁止代办'}
              </span>
            </li>
            <li className="check-row">
              <span>自动修复计数</span>
              <span className="mono">
                {revision ? `${revision.fix_rounds_used}/${revision.fix_rounds_limit}` : '—'}
              </span>
            </li>
            <li className="check-row">
              <span>实时连接与权威同步</span>
              <span className={connectionLocked ? 'st-warn' : 'st-ok'}>
                {connectionLocked ? '连接已断开 · 待同步' : '✓ 已与服务端同步'}
              </span>
            </li>
          </ul>

          <div className="kv-list">
            <div className="kv-k">需求版本</div>
            <div className="kv-v mono">
              {revision ? `v${revision.revision_no} (${revision.id})` : '—'}
            </div>
            <div className="kv-k">检查规则</div>
            <div className="kv-v mono">{revision?.pinned_policy_release_id || '待冻结'}</div>
            {decision ? (
              <>
                <div className="kv-k">待办版本</div>
                <div className="kv-v mono">待办 #{decision.todo_version}</div>
              </>
            ) : null}
            <div className="kv-k">证据留存</div>
            <div className="kv-v">本人 90 天 / 审计 365 天</div>
          </div>

          {boundPlan && decision?.decision_type === 'PLAN_CONFIRM' && confirmedRepos.length > 0 ? (
            <div className="stack-8" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              <div style={{ fontWeight: 500, color: 'var(--text-primary)' }}>拟修改仓库与基线</div>
              {confirmedRepos.map((repoKey) => (
                <div key={repoKey} style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                  <span className="mono">{repoKey}</span>
                  <span className="mono" style={{ color: 'var(--text-muted)' }}>
                    {boundPlan.repo_baselines[repoKey] ?? '—'}
                  </span>
                </div>
              ))}
            </div>
          ) : modifiedRepos.length > 0 ? (
            <div className="stack-8" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              <div style={{ fontWeight: 500, color: 'var(--text-primary)' }}>绑定仓库与受测提交</div>
              {modifiedRepos.map((repo) => (
                <div
                  key={`${repo.repo_key}-${repo.tested_commit}`}
                  style={{ display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}
                >
                  <span className="mono">
                    {repo.repo_key} · {repo.tested_commit}
                  </span>
                  <span className="mono" style={{ color: 'var(--text-muted)' }}>
                    {repo.mr_ref ? `${repo.mr_ref} → ${repo.target_branch}` : `→ ${repo.target_branch}`}
                  </span>
                </div>
              ))}
            </div>
          ) : null}
        </div>
      </details>
    </section>
  );
}

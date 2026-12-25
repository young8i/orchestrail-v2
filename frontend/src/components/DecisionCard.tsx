import type { DeliveryRepoItem, OpenDecision, TaskDetailCore, TaskRevisionDetail } from '../api/types';

export interface DecisionCardProps {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  decision: OpenDecision | null;
  repos: DeliveryRepoItem[];
  /** SSE 断线或重连后尚未同步服务端权威状态时为 true，全局禁用所有提交/决策按钮 */
  connectionLocked: boolean;
  /** V2-1 只读阶段默认 true；保留参数以兼容后续可写阶段且可验证断线锁止行为 */
  readOnly?: boolean;
  onPrimaryAction?: () => void;
  onSecondaryAction?: () => void;
  onCancelAction?: () => void;
}

function decisionMeta(decision: OpenDecision | null, stageLabel: string): {
  badgeText: string;
  primaryLabel: string;
  secondaryLabel: string;
  cancelLabel: string;
  barClass: string;
  badgeClass: string;
} {
  if (!decision) {
    return {
      badgeText: stageLabel || '当前无待办决定',
      primaryLabel: '当前无可提交决定',
      secondaryLabel: '查看交付台账',
      cancelLabel: '刷新状态',
      barClass: 'bar-ok',
      badgeClass: 'badge-ok',
    };
  }

  switch (decision.decision_type) {
    case 'PLAN_CONFIRM':
      return {
        badgeText: '第 ① 次决定 · 方案与用例',
        primaryLabel: '确认方案和用例并开始实现',
        secondaryLabel: '退回重拟',
        cancelLabel: '取消本轮',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'DELIVERY_CONFIRM':
      return {
        badgeText: '第 ② 次决定 · 整单交付确认',
        primaryLabel: '一次确认整单交付',
        secondaryLabel: '返回修改',
        cancelLabel: '取消本轮',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    case 'OWNER_ACCEPTANCE':
      return {
        badgeText: '第 ③ 次决定 · 本人亲自验收',
        primaryLabel: '验收通过，完成任务',
        secondaryLabel: '验收不通过，补充失败场景',
        cancelLabel: '保留现场待复核',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
    default:
      return {
        badgeText: `待确认决定 · ${decision.decision_type}`,
        primaryLabel: '提交当前决定',
        secondaryLabel: '退回修改',
        cancelLabel: '取消',
        barClass: 'bar-accent',
        badgeClass: 'badge-accent',
      };
  }
}

export function DecisionCard({
  task,
  revision,
  decision,
  repos,
  connectionLocked,
  readOnly = task.readonly_workspace_only,
  onPrimaryAction,
  onSecondaryAction,
  onCancelAction,
}: DecisionCardProps) {
  const hasSimulation = repos.some((r) => r.mode === 'SIMULATION');
  const hasUnknownRepo = repos.some((r) => r.repo_status === 'UNKNOWN');
  const modifiedRepos = repos.filter((r) => r.action_kind !== 'PLANNED_NOOP');
  const meta = decisionMeta(decision, task.stage_label);

  const barClass = connectionLocked
    ? 'bar-warn'
    : hasSimulation
      ? 'bar-sim'
      : hasUnknownRepo
        ? 'bar-warn'
        : meta.barClass;

  const badgeClass = connectionLocked
    ? 'badge-warn'
    : hasSimulation
      ? 'badge-sim'
      : hasUnknownRepo
        ? 'badge-warn'
        : meta.badgeClass;

  const submitDisabled =
    connectionLocked || readOnly || !task.can_decide || !decision || hasUnknownRepo;

  const lockReason = connectionLocked
    ? '连接已断开 · 待同步：已全局禁用全部决策与提交按钮，仅当事件流重连且重新拉取服务端权威状态成功后解除。'
    : hasUnknownRepo
      ? '存在远端结果未知的仓库：已锁止提交，请先对账远端结果。'
      : readOnly
        ? '当前处于 V2-1 只读任务工作区阶段：仅展示绑定依据与前置核验，严禁发起写提交或执行触发。'
        : !task.can_decide
          ? '当前账号非任务唯一负责人，禁止代办提交。'
          : null;

  return (
    <section
      className={`focus-panel ${barClass} stack-12`}
      id="decisionPanel"
      aria-label="决策绑定卡"
      data-testid="decision-card"
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <span className={`badge ${badgeClass}`}>
          {connectionLocked
            ? '连接已断开 · 决策已锁止'
            : hasSimulation
              ? '模拟交付模式（零写入）'
              : meta.badgeText}
        </span>
        {decision ? (
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            待办 #{decision.todo_version}
          </span>
        ) : null}
      </div>

      <h2 className="section-title">
        {decision ? decision.title : '当前无待提交决策'}
      </h2>

      <div className="kv-list">
        <div className="kv-k">需求版本</div>
        <div className="kv-v mono">
          {revision ? `v${revision.revision_no} (${revision.id})` : '—'}
        </div>
        <div className="kv-k">绑定规则</div>
        <div className="kv-v mono">{revision?.pinned_policy_release_id ?? '—'}</div>
        {decision?.binding_hash ? (
          <>
            <div className="kv-k">绑定摘要</div>
            <div className="kv-v mono" title={decision.binding_hash}>
              {decision.binding_hash}
            </div>
          </>
        ) : null}
      </div>

      {modifiedRepos.length > 0 ? (
        <div className="stack-8" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>绑定仓库与精确受测提交</div>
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
        <li className="check-row">
          <span>工作区模式</span>
          <span className={readOnly ? 'st-muted' : 'st-accent'}>
            {readOnly ? 'V2-1 只读核查' : '受控可提交'}
          </span>
        </li>
      </ul>

      {lockReason ? (
        <div
          className="callout-strip"
          data-testid="decision-lock-reason"
          style={{
            background: connectionLocked ? 'var(--warn-soft)' : 'var(--bg-subtle)',
            color: connectionLocked ? 'var(--warn)' : 'var(--text-secondary)',
          }}
        >
          {lockReason}
        </div>
      ) : null}

      <button
        type="button"
        className="btn btn-primary btn-block"
        disabled={submitDisabled}
        aria-disabled={submitDisabled}
        data-decision-action="primary"
        onClick={submitDisabled ? undefined : onPrimaryAction}
      >
        {meta.primaryLabel}
      </button>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          disabled={submitDisabled}
          aria-disabled={submitDisabled}
          data-decision-action="secondary"
          onClick={submitDisabled ? undefined : onSecondaryAction}
        >
          {meta.secondaryLabel}
        </button>
        <button
          type="button"
          className="btn btn-subtle btn-sm"
          disabled={submitDisabled}
          aria-disabled={submitDisabled}
          data-decision-action="cancel"
          onClick={submitDisabled ? undefined : onCancelAction}
        >
          {meta.cancelLabel}
        </button>
      </div>
    </section>
  );
}

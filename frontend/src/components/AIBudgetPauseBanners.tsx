import { formatUsdAmount, type AIBudgetSnapshot } from '../api/aiTypes';

export interface AIBudgetPauseBannerProps {
  budget?: AIBudgetSnapshot | null;
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  writeLocked: boolean;
  canRetryAction: boolean;
  canHandoverAction: boolean;
  canCancelAction: boolean;
  canCloseFailedAction: boolean;
  onRunOp: (action: 'RETRY' | 'CANCEL' | 'CLOSE_FAILED', reason?: string) => Promise<void>;
  onRefreshState: () => Promise<void>;
  onNavigateToHandover?: () => void;
}

export function AIHardBudgetCircuitBanner({
  budget,
  fixRoundsUsed,
  fixRoundsLimit,
  writeLocked,
  canHandoverAction,
  canCloseFailedAction,
  onRunOp,
  onRefreshState,
  onNavigateToHandover,
}: AIBudgetPauseBannerProps) {
  return (
    <div
      className="ai-recovery-card is-danger stack-10"
      role="alert"
      data-testid="ai-hard-budget-banner"
      data-error-code="AI_BUDGET_HARD_LIMIT_EXCEEDED"
    >
      <div className="ai-recovery-head">
        <div className="ai-recovery-title">
          <span aria-hidden="true">✕</span>
          <strong>已达硬预算上限 · AI 自动执行已熔断（本版不可绕过）</strong>
          <span className="code-chip">AI_BUDGET_HARD_LIMIT_EXCEEDED</span>
        </div>
        <span
          className="badge badge-ok"
          data-testid="ai-fix-round-accounting-badge"
          data-counts-against-fix="false"
        >
          ✓ 未扣除 3 轮自动修复次数（当前已用 {fixRoundsUsed}/{fixRoundsLimit}）
        </span>
      </div>

      <p className="ai-recovery-body">
        本需求版本累计花费已达硬预算上限
        {budget ? (
          <>
            （<span className="mono tabular">{formatUsdAmount(budget.spent_usd)}</span> / 硬限{' '}
            <span className="mono tabular">{formatUsdAmount(budget.hard_limit_usd)}</span>）
          </>
        ) : null}
        ，平台已永久锁止本版后续 AI 自动调用（不可通过单次审批绕过）。已有工作区与验证成果完整保留。
      </p>

      <div className="ai-recovery-actions">
        {canHandoverAction && onNavigateToHandover ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="ai-hard-budget-handover-btn"
            disabled={writeLocked}
            onClick={onNavigateToHandover}
          >
            本人接手继续开发
          </button>
        ) : null}
        {canCloseFailedAction ? (
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            data-testid="ai-hard-budget-close-failed-btn"
            disabled={writeLocked}
            onClick={() => void onRunOp('CLOSE_FAILED', '达到硬预算上限后以失败结案')}
          >
            以失败结案
          </button>
        ) : null}
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="ai-recovery-refresh-btn"
          onClick={() => void onRefreshState()}
        >
          刷新最新状态
        </button>
      </div>
    </div>
  );
}

export function AISoftBudgetPauseBanner({
  budget,
  fixRoundsUsed,
  fixRoundsLimit,
  writeLocked,
  canRetryAction,
  canCancelAction,
  onRunOp,
  onRefreshState,
}: AIBudgetPauseBannerProps) {
  const approvedReady = canRetryAction;
  return (
    <div
      className={`ai-recovery-card ${approvedReady ? 'is-ok' : 'is-warn'} stack-10`}
      role="status"
      aria-live="polite"
      data-testid="ai-soft-budget-banner"
      data-error-code="SOFT_BUDGET_APPROVAL_REQUIRED"
    >
      <div className="ai-recovery-head">
        <div className="ai-recovery-title">
          <span aria-hidden="true">{approvedReady ? '✓' : '!'}</span>
          <strong>
            {approvedReady
              ? '单次软预算额度已就绪 · 请本人显式确认后继续执行'
              : '触发软预算限额 · 已暂停后续 AI 调用'}
          </strong>
          <span className="code-chip">SOFT_BUDGET_APPROVAL_REQUIRED</span>
        </div>
        <span
          className="badge badge-ok"
          data-testid="ai-fix-round-accounting-badge"
          data-counts-against-fix="false"
        >
          ✓ 未扣除 3 轮自动修复次数（当前已用 {fixRoundsUsed}/{fixRoundsLimit}）
        </span>
      </div>

      <p className="ai-recovery-body">
        {budget ? (
          <>
            已用 <span className="mono tabular">{formatUsdAmount(budget.spent_usd)}</span> / 软限{' '}
            <span className="mono tabular">{formatUsdAmount(budget.soft_limit_usd)}</span> / 硬限{' '}
            <span className="mono tabular">{formatUsdAmount(budget.hard_limit_usd)}</span>
            {budget.projected_next_usd ? (
              <>
                {' · '}下一步预估增量{' '}
                <span className="mono tabular">{formatUsdAmount(budget.projected_next_usd)}</span>
              </>
            ) : null}
            。
          </>
        ) : null}
        {approvedReady
          ? '单次预算放行审批已生效（绝不静默续跑），核对额度无误后点击下方按钮继续执行。'
          : '请经管理中心「预算放行」（POST /v2/admin/budget-overrides）申请单次追加额度，获批后再由本人显式确认继续。'}
      </p>

      <div className="ai-recovery-actions">
        {approvedReady ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            data-testid="ai-soft-budget-continue-btn"
            disabled={writeLocked}
            onClick={() => void onRunOp('RETRY')}
          >
            确认额度已就绪，继续执行
          </button>
        ) : null}
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="ai-recovery-refresh-btn"
          onClick={() => void onRefreshState()}
        >
          刷新审批状态
        </button>
        {canCancelAction ? (
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            data-testid="ai-recovery-cancel-btn"
            disabled={writeLocked}
            onClick={() => void onRunOp('CANCEL', '软预算暂停期间由本人取消执行')}
          >
            取消本次执行
          </button>
        ) : null}
      </div>
    </div>
  );
}

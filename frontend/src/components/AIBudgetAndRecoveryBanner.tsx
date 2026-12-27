import { useEffect, useState } from 'react';
import {
  sanitizeAiError,
  type AIBudgetSnapshot,
  type AIExecutionError,
} from '../api/aiTypes';
import { ERROR_CODE_CATALOG, type KnownErrorCode } from '../api/errorCatalog';
import type { TaskDetailCore } from '../api/types';
import type { TaskOperationRequest } from '../api/wave2Types';
import {
  AIHardBudgetCircuitBanner,
  AISoftBudgetPauseBanner,
} from './AIBudgetPauseBanners';

export interface AIBudgetAndRecoveryBannerProps {
  task: TaskDetailCore;
  phase?: string | null;
  budget?: AIBudgetSnapshot | null;
  lastError?: AIExecutionError | null;
  availableActions: string[];
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onSubmitOperation: (body: TaskOperationRequest) => Promise<void>;
  onRefreshState: () => Promise<void>;
  onNavigateToHandover?: () => void;
}

interface RecoveryCardSpec {
  tone: 'warn' | 'danger' | 'neutral';
  symbol: string;
  heading: string;
  retryLabel: string;
  forbidRetry: boolean;
}

function specForAiErrorCode(code: string): RecoveryCardSpec {
  switch (code) {
    case 'AI_PROVIDER_RATE_LIMITED':
      return {
        tone: 'warn',
        symbol: '!',
        heading: '模型接口触发限流（429）· 已暂停当前步骤',
        retryLabel: '原地重试当前步骤',
        forbidRetry: false,
      };
    case 'AI_PROVIDER_UNAVAILABLE':
      return {
        tone: 'warn',
        symbol: '!',
        heading: '模型服务不可达或响应超时 · 已安全暂停',
        retryLabel: '原地重试当前步骤',
        forbidRetry: false,
      };
    case 'AI_OUTPUT_SCHEMA_INVALID':
      return {
        tone: 'warn',
        symbol: '!',
        heading: '模型输出未通过结构化格式校验 · 已拒绝落盘',
        retryLabel: '重新生成当前步骤',
        forbidRetry: false,
      };
    case 'AI_BUDGET_HARD_LIMIT_EXCEEDED':
      return {
        tone: 'danger',
        symbol: '✕',
        heading: '已达硬预算上限 · AI 自动执行已熔断（本版不可绕过）',
        retryLabel: '',
        forbidRetry: true,
      };
    case 'AI_FENCE_REJECTED':
      return {
        tone: 'neutral',
        symbol: '○',
        heading: '停写栅栏已生效 · 在途 AI 改动已安全丢弃（工作区零写入）',
        retryLabel: '',
        forbidRetry: true,
      };
    default:
      return {
        tone: 'warn',
        symbol: '!',
        heading: 'AI 执行步骤发生可恢复异常 · 已安全暂停',
        retryLabel: '原地重试当前步骤',
        forbidRetry: false,
      };
  }
}

/**
 * 软预算暂停引导、硬预算熔断卡与 AI 语义错误恢复引导卡：
 * - 严格按 error.code 枚举路由，严禁字符串匹配中文文案；
 * - 明确声明是否扣除 3 轮自动修复次数；
 * - 硬预算熔断绝不渲染 AI 重试按钮；全部写动作严格受断线/撤权/历史/只读硬锁止。
 */
export function AIBudgetAndRecoveryBanner({
  task,
  phase,
  budget,
  lastError,
  availableActions,
  fixRoundsUsed,
  fixRoundsLimit,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onSubmitOperation,
  onRefreshState,
  onNavigateToHandover,
}: AIBudgetAndRecoveryBannerProps) {
  const cleanError = sanitizeAiError(lastError);
  const [cooldownLeft, setCooldownLeft] = useState<number>(cleanError?.retry_after_seconds ?? 0);
  const [showSchemaDetails, setShowSchemaDetails] = useState(false);

  useEffect(() => {
    setCooldownLeft(cleanError?.retry_after_seconds ?? 0);
  }, [cleanError?.code, cleanError?.occurred_at, cleanError?.retry_after_seconds]);

  useEffect(() => {
    if (cooldownLeft <= 0) return;
    const timer = setInterval(() => {
      setCooldownLeft((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [cooldownLeft]);

  const upperPhase = (phase ?? '').toUpperCase();
  const budgetStatus = (budget?.status ?? '').toUpperCase();
  const writeLocked =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;

  const isHardBudget =
    budgetStatus === 'HARD_LIMIT_EXCEEDED' ||
    upperPhase === 'AI_BUDGET_HARD_LIMIT_BLOCKED' ||
    cleanError?.code === 'AI_BUDGET_HARD_LIMIT_EXCEEDED';

  const isSoftBudgetPaused =
    !isHardBudget &&
    (budgetStatus === 'SOFT_LIMIT_PAUSED' || upperPhase === 'AI_SOFT_BUDGET_PAUSED');

  const canRetryAction = !isHardBudget && availableActions.includes('RETRY');
  const canHandoverAction = availableActions.includes('HANDOVER_REQUEST');
  const canCancelAction = availableActions.includes('CANCEL');
  const canCloseFailedAction = availableActions.includes('CLOSE_FAILED');

  if (!isHardBudget && !isSoftBudgetPaused && !cleanError) {
    return null;
  }

  const runOp = async (action: 'RETRY' | 'CANCEL' | 'CLOSE_FAILED', reason?: string) => {
    await onSubmitOperation({
      expected_state_version: task.state_version,
      action,
      ...(reason ? { reason } : {}),
    });
  };

  const pauseProps = {
    budget,
    fixRoundsUsed,
    fixRoundsLimit,
    writeLocked,
    canRetryAction,
    canHandoverAction,
    canCancelAction,
    canCloseFailedAction,
    onRunOp: runOp,
    onRefreshState,
    onNavigateToHandover,
  };

  if (isHardBudget) return <AIHardBudgetCircuitBanner {...pauseProps} />;
  if (isSoftBudgetPaused) return <AISoftBudgetPauseBanner {...pauseProps} />;

  const err = cleanError!;
  const spec = specForAiErrorCode(err.code);
  const catalogSpec = ERROR_CODE_CATALOG[err.code as KnownErrorCode];
  const countsAgainstFix = err.counts_against_fix_limit;
  const isRateLimitedCooling = err.code === 'AI_PROVIDER_RATE_LIMITED' && cooldownLeft > 0;
  const showRetryButton = !spec.forbidRetry && canRetryAction;
  const validationErrors = err.validation_errors ?? [];

  return (
    <div
      className={`ai-recovery-card is-${spec.tone} stack-10`}
      role={spec.tone === 'danger' ? 'alert' : 'status'}
      aria-live="polite"
      data-testid="ai-error-recovery-banner"
      data-error-code={err.code}
    >
      <div className="ai-recovery-head">
        <div className="ai-recovery-title">
          <span aria-hidden="true">{spec.symbol}</span>
          <strong>{spec.heading}</strong>
          <span className="code-chip">{err.code}</span>
        </div>
        <span
          className={`badge ${countsAgainstFix ? 'badge-warn' : 'badge-ok'}`}
          data-testid="ai-fix-round-accounting-badge"
          data-counts-against-fix={String(countsAgainstFix)}
        >
          {countsAgainstFix
            ? `已计入自动修复次数（当前已用 ${fixRoundsUsed}/${fixRoundsLimit}）`
            : `✓ 未扣除 3 轮自动修复次数（当前已用 ${fixRoundsUsed}/${fixRoundsLimit}）`}
        </span>
      </div>

      <p className="ai-recovery-body">
        {err.message}
        {catalogSpec ? ` — ${catalogSpec.guidance}` : ''}
      </p>

      <div className="ai-recovery-meta mono tabular">
        {err.role_profile ? <span>阶段角色：{err.role_profile}</span> : null}
        {typeof err.auto_retries_attempted === 'number' ? (
          <span>已自动退避重试：{err.auto_retries_attempted} 次</span>
        ) : null}
        {err.code === 'AI_PROVIDER_RATE_LIMITED' ? (
          <span data-testid="ai-rate-limit-cooldown">
            {cooldownLeft > 0 ? `冷却剩余 ${cooldownLeft}s` : '冷却已结束，可原地重试'}
          </span>
        ) : null}
      </div>

      {err.code === 'AI_OUTPUT_SCHEMA_INVALID' && validationErrors.length > 0 ? (
        <div className="stack-6">
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            style={{ alignSelf: 'flex-start' }}
            data-testid="toggle-schema-errors-btn"
            aria-expanded={showSchemaDetails}
            onClick={() => setShowSchemaDetails((v) => !v)}
          >
            {showSchemaDetails ? '收起' : '展开'}校验失配摘要（{validationErrors.length} 条）
          </button>
          {showSchemaDetails ? (
            <ul className="structured-missing-list" data-testid="ai-schema-validation-errors">
              {validationErrors.map((item, idx) => (
                <li key={idx} className="missing-item-row">
                  <span className="code-chip">#{idx + 1}</span>
                  <span>{item}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <div className="ai-recovery-actions">
        {showRetryButton ? (
          <button
            type="button"
            className="btn btn-primary btn-sm"
            data-testid="ai-recovery-retry-btn"
            disabled={writeLocked || isRateLimitedCooling}
            onClick={() => void runOp('RETRY')}
          >
            {isRateLimitedCooling
              ? `等待冷却（${cooldownLeft}s）`
              : spec.retryLabel || '原地重试当前步骤'}
          </button>
        ) : null}
        {canHandoverAction && onNavigateToHandover ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="ai-recovery-handover-btn"
            disabled={writeLocked}
            onClick={onNavigateToHandover}
          >
            转本人接手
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
        {canCancelAction ? (
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            data-testid="ai-recovery-cancel-btn"
            disabled={writeLocked}
            onClick={() => void runOp('CANCEL', `AI 异常（${err.code}）暂停后由本人取消`)}
          >
            取消本次执行
          </button>
        ) : null}
      </div>
    </div>
  );
}

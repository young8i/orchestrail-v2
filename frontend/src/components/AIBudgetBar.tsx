import {
  formatTokenCount,
  formatUsdAmount,
  parseUsdAmount,
  type AIBudgetSnapshot,
  type TokenUsage,
} from '../api/aiTypes';

export interface AIBudgetBarProps {
  tokenUsage?: TokenUsage | null;
  costUsd?: string | null;
  costEstimated?: boolean;
  budget?: AIBudgetSnapshot | null;
  isDeterministic?: boolean;
}

type ResolvedBudgetTone = 'ok' | 'warn' | 'danger';

function resolveBudgetTone(
  budget: AIBudgetSnapshot | null | undefined,
  spent: number,
  effectiveSoft: number,
  hard: number,
): { tone: ResolvedBudgetTone; statusText: string; symbol: string; normalizedStatus: string } {
  const raw = (budget?.status ?? '').toUpperCase();
  if (raw === 'HARD_LIMIT_EXCEEDED' || (hard > 0 && spent >= hard)) {
    return {
      tone: 'danger',
      statusText: '已达硬预算上限 · 已熔断停止',
      symbol: '✕',
      normalizedStatus: 'HARD_LIMIT_EXCEEDED',
    };
  }
  if (raw === 'SOFT_LIMIT_PAUSED' || (effectiveSoft > 0 && spent > effectiveSoft)) {
    return {
      tone: 'warn',
      statusText: '超出软预算 · 等待单次审批放行',
      symbol: '!',
      normalizedStatus: 'SOFT_LIMIT_PAUSED',
    };
  }
  if (raw === 'SOFT_WARN' || (effectiveSoft > 0 && spent >= effectiveSoft * 0.8)) {
    return {
      tone: 'warn',
      statusText: '临近软预算限额',
      symbol: '!',
      normalizedStatus: 'SOFT_WARN',
    };
  }
  return {
    tone: 'ok',
    statusText: '预算正常',
    symbol: '✓',
    normalizedStatus: 'OK',
  };
}

/**
 * 单任务累计 Token 与软/硬预算消耗进度条：
 * - 展示输入/输出/总 Token 及预估费用（估算态显式附 "(估算)"）；
 * - 6px 工程刻度轨道内嵌软限刻度线，区分正常（钴蓝）、超软限（琥珀）、超硬限（深红熔断）；
 * - 提供标准 role="progressbar" 读屏属性，不单靠颜色传达状态。
 */
export function AIBudgetBar({
  tokenUsage,
  costUsd,
  costEstimated = false,
  budget,
  isDeterministic = false,
}: AIBudgetBarProps) {
  if (!tokenUsage && !budget && !costUsd) return null;

  const spent = parseUsdAmount(budget?.spent_usd ?? costUsd ?? '0', 0);
  const softBase = parseUsdAmount(budget?.soft_limit_usd ?? '1.00', 1.0);
  const overrideExtra = parseUsdAmount(budget?.override_extra_usd ?? '0', 0);
  const effectiveSoft = softBase + overrideExtra;
  const hard = Math.max(parseUsdAmount(budget?.hard_limit_usd ?? '3.00', 3.0), effectiveSoft, 0.01);
  const estimatedFlag = Boolean(budget?.cost_estimated || costEstimated);

  const { tone, statusText, symbol, normalizedStatus } = resolveBudgetTone(
    budget,
    spent,
    effectiveSoft,
    hard,
  );

  const fillPercent = Math.min(100, Math.max(0, (spent / hard) * 100));
  const softTickPercent = Math.min(98, Math.max(2, (effectiveSoft / hard) * 100));
  const spentLabel = formatUsdAmount(budget?.spent_usd ?? costUsd ?? '0');
  const softLabel = formatUsdAmount(budget?.soft_limit_usd ?? '1.00');
  const hardLabel = formatUsdAmount(budget?.hard_limit_usd ?? '3.00');
  const projectedNext = budget?.projected_next_usd ? formatUsdAmount(budget.projected_next_usd) : null;

  return (
    <div
      className="ai-budget-section"
      data-testid="ai-budget-bar"
      data-budget-status={normalizedStatus}
      data-budget-tone={tone}
    >
      <div className="ai-budget-header">
        <div className="ai-token-metrics mono tabular" data-testid="ai-token-metrics">
          {tokenUsage ? (
            <>
              <span>输入 {formatTokenCount(tokenUsage.prompt_tokens)}</span>
              <span className="summary-sep">·</span>
              <span>输出 {formatTokenCount(tokenUsage.completion_tokens)}</span>
              <span className="summary-sep">·</span>
              <strong>合计 {formatTokenCount(tokenUsage.total_tokens)} tok</strong>
              {typeof tokenUsage.cached_tokens === 'number' && tokenUsage.cached_tokens > 0 ? (
                <>
                  <span className="summary-sep">·</span>
                  <span>缓存命中 {formatTokenCount(tokenUsage.cached_tokens)}</span>
                </>
              ) : null}
            </>
          ) : (
            <span>Token 统计：{isDeterministic ? '0 tok（确定性离线脚本）' : '—'}</span>
          )}
        </div>

        <div className="ai-budget-summary mono tabular" data-testid="ai-budget-cost-summary">
          <span className={`ai-budget-state-tag is-${tone}`}>
            {symbol} {statusText}
          </span>
          <span>
            累计 <strong>{spentLabel}</strong>
            {estimatedFlag ? '（估算）' : ''}
            {budget ? (
              <>
                {' / '}软限 {softLabel}
                {overrideExtra > 0 ? ` (+${formatUsdAmount(overrideExtra)})` : ''}
                {' / '}硬限 {hardLabel}
              </>
            ) : null}
          </span>
          {projectedNext ? <span>· 下步预估 +{projectedNext}</span> : null}
        </div>
      </div>

      {budget ? (
        <div
          className="ai-budget-track"
          role="progressbar"
          aria-label="单任务 AI 预算消耗进度"
          aria-valuemin={0}
          aria-valuemax={Number(hard.toFixed(4))}
          aria-valuenow={Number(spent.toFixed(4))}
          aria-valuetext={`已消耗 ${spentLabel}${estimatedFlag ? '（估算）' : ''}，软限 ${softLabel}，硬限 ${hardLabel}，状态：${statusText}`}
          data-testid="ai-budget-progressbar"
        >
          <div
            className={`ai-budget-fill is-${tone}`}
            style={{ width: `${tone === 'danger' ? 100 : fillPercent}%` }}
          />
          <div
            className="ai-budget-soft-tick"
            style={{ left: `${softTickPercent}%` }}
            title={`软预算阈值 ${formatUsdAmount(effectiveSoft)}`}
          />
        </div>
      ) : null}
    </div>
  );
}

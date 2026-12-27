import {
  executorModeMeta,
  formatTokenCount,
  formatUsdAmount,
  sanitizeAiText,
} from '../api/aiTypes';
import type { ReviewRecord } from '../api/wave2Types';
import type { PlanVersionDetail } from '../api/writeTypes';

/**
 * 独立审查面板顶栏轻量 AI 驱动与会话隔离元数据条（旧响应无字段时完全隐藏）。
 */
export function AIReviewMetaStrip({ review }: { review: ReviewRecord }) {
  const hasMeta = Boolean(
    review.executor_mode ||
      review.model_id ||
      review.heterogeneous_model != null ||
      review.isolated_session_id ||
      review.token_usage ||
      review.cost_usd,
  );
  if (!hasMeta) return null;

  const modeInfo = executorModeMeta(review.executor_mode);
  const modelId = review.model_id ? sanitizeAiText(review.model_id, '—', 128) : null;
  const sessionId = review.isolated_session_id
    ? sanitizeAiText(review.isolated_session_id, '', 64)
    : null;
  const isolationMeta =
    review.heterogeneous_model === true
      ? { label: '异构模型独立会话', cls: 'badge-ok', kind: 'heterogeneous' }
      : review.heterogeneous_model === false
        ? { label: '同模型独立会话', cls: 'badge-neutral', kind: 'homogeneous' }
        : !modeInfo.isRealAi
          ? { label: '确定性离线审查', cls: 'badge-neutral', kind: 'deterministic' }
          : null;

  return (
    <div className="ai-inline-meta-strip" data-testid="review-ai-meta-strip">
      {review.executor_mode ? (
        <span className={`badge ${modeInfo.badgeClass}`} data-testid="review-driver-badge">
          驱动: {modeInfo.mode}
        </span>
      ) : null}
      {modelId ? (
        <span className="code-chip" data-testid="review-model-chip">
          审查模型: {modelId}
        </span>
      ) : null}
      {isolationMeta ? (
        <span
          className={`badge ${isolationMeta.cls}`}
          data-testid="review-isolation-badge"
          data-isolation-kind={isolationMeta.kind}
        >
          {isolationMeta.label}
        </span>
      ) : null}
      {sessionId ? <span className="code-chip">会话: {sessionId}</span> : null}
      {review.token_usage || review.cost_usd ? (
        <span className="mono tabular" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          本轮审查消耗：
          {review.token_usage ? `${formatTokenCount(review.token_usage.total_tokens)} tok` : ''}
          {review.token_usage && review.cost_usd ? ' · ' : ''}
          {review.cost_usd ? formatUsdAmount(review.cost_usd) : ''}
          {review.cost_estimated ? '（估算）' : ''}
        </span>
      ) : null}
    </div>
  );
}

/**
 * 方案设计面板轻量 AI 规划驱动与消耗元数据条（旧响应无字段时完全隐藏）。
 */
export function AIPlanMetaStrip({ plan }: { plan: PlanVersionDetail }) {
  const hasMeta = Boolean(
    plan.executor_mode || plan.model_id || plan.token_usage || plan.cost_usd,
  );
  if (!hasMeta) return null;

  const modeInfo = executorModeMeta(plan.executor_mode);
  const modelId = plan.model_id ? sanitizeAiText(plan.model_id, '—', 128) : null;

  return (
    <div className="ai-inline-meta-strip" data-testid="plan-ai-meta-strip">
      {plan.executor_mode ? (
        <span className={`badge ${modeInfo.badgeClass}`} data-testid="plan-driver-badge">
          {modeInfo.shortLabel}（{modeInfo.mode}）
        </span>
      ) : null}
      <span className="badge badge-neutral">Planner · 只读规划</span>
      {modelId ? <span className="code-chip">model: {modelId}</span> : null}
      {plan.token_usage || plan.cost_usd ? (
        <span className="mono tabular" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          规划消耗：
          {plan.token_usage ? `${formatTokenCount(plan.token_usage.total_tokens)} tok` : ''}
          {plan.token_usage && plan.cost_usd ? ' · ' : ''}
          {plan.cost_usd ? formatUsdAmount(plan.cost_usd) : ''}
          {plan.cost_estimated ? '（估算）' : ''}
        </span>
      ) : null}
    </div>
  );
}

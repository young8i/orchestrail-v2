import { useMemo, useState } from 'react';
import {
  executorModeMeta,
  formatTokenCount,
  formatUsdAmount,
  roleProfileMeta,
  sanitizeAiText,
  sanitizeTraceSteps,
  type SanitizedTraceStep,
} from '../api/aiTypes';
import type { TaskDetailCore, TaskRevisionDetail, TaskRunDetail } from '../api/types';
import type { ExecutionView, ReviewRecord, TaskOperationRequest } from '../api/wave2Types';
import type { PlanVersionDetail } from '../api/writeTypes';
import { AIBudgetAndRecoveryBanner } from './AIBudgetAndRecoveryBanner';
import { AIBudgetBar } from './AIBudgetBar';

export interface AIExecutionProgressCardProps {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  execution: ExecutionView | null;
  runs: TaskRunDetail[];
  plans: PlanVersionDetail[];
  reviews: ReviewRecord[];
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onSubmitOperation: (body: TaskOperationRequest) => Promise<void>;
  onRefreshState: () => Promise<void>;
  onNavigateToHandover?: () => void;
}

const ACTIVE_AI_PHASES = new Set([
  'PLANNING',
  'DEVELOP',
  'FIX',
  'REVIEW',
  'RETURNING',
  'AI_RETRYABLE_BLOCKED',
  'AI_SOFT_BUDGET_PAUSED',
  'AI_BUDGET_HARD_LIMIT_BLOCKED',
]);

function stepStatusSymbol(status: string): { symbol: string; className: string; label: string } {
  const s = status.toUpperCase();
  if (s === 'SUCCEEDED') return { symbol: '✓', className: 'st-ok', label: '已完成' };
  if (s === 'RUNNING' || s === 'RETRYING') return { symbol: '◌', className: 'st-accent', label: '进行中' };
  if (s === 'PAUSED' || s === 'REJECTED_BY_FENCE') {
    return { symbol: '!', className: 'st-warn', label: '已暂停' };
  }
  if (s === 'FAILED') return { symbol: '✕', className: 'st-danger', label: '失败' };
  return { symbol: '○', className: 'st-muted', label: s };
}

function formatDurationMs(ms: number | null | undefined): string {
  if (typeof ms !== 'number' || !Number.isFinite(ms)) return '进行中';
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function hasAiExecutionMetadata(
  execution: ExecutionView | null,
  runs: TaskRunDetail[],
  plans: PlanVersionDetail[],
  reviews: ReviewRecord[],
): boolean {
  if (
    execution &&
    (execution.executor_mode ||
      execution.role_profile ||
      execution.model_id ||
      execution.token_usage ||
      execution.cost_usd ||
      execution.ai_budget ||
      execution.last_ai_error ||
      (execution.sanitized_trace_steps && execution.sanitized_trace_steps.length > 0))
  ) {
    return true;
  }
  if (runs.some((r) => Boolean(r.executor_mode || r.model_id || r.cost_usd))) return true;
  if (plans.some((p) => Boolean(p.executor_mode || p.model_id || p.cost_usd))) return true;
  if (reviews.some((rv) => Boolean(rv.executor_mode || rv.model_id || rv.heterogeneous_model != null))) {
    return true;
  }
  return false;
}

/**
 * 真实 AI 执行透明进度卡：
 * - 展示驱动形态（deterministic / openai_compat / cli_agent / hybrid）、角色 Profile 与模型 ID；
 * - 独立审查清晰区分「异构模型独立会话」与「同模型独立会话」；
 * - 白名单脱敏清洗 trace 步骤摘要，默认展示最近 3 步并支持展开全部；
 * - 非活跃且无异常时自动收拢为紧凑单行摘要条，旧后端无字段时静默隐藏不报错。
 */
export function AIExecutionProgressCard({
  task,
  revision,
  execution,
  runs,
  plans,
  reviews,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onSubmitOperation,
  onRefreshState,
  onNavigateToHandover,
}: AIExecutionProgressCardProps) {
  const [userToggledExpand, setUserToggledExpand] = useState<boolean | null>(null);
  const [showAllSteps, setShowAllSteps] = useState(false);

  const hasData = hasAiExecutionMetadata(execution, runs, plans, reviews);
  const activeRun = runs.find((r) => r.id === task.active_run_id) ?? runs[0] ?? null;
  const latestPlan = plans[0] ?? null;
  const latestReview = reviews[0] ?? null;

  const cleanSteps: SanitizedTraceStep[] = useMemo(
    () => sanitizeTraceSteps(execution?.sanitized_trace_steps ?? []),
    [execution?.sanitized_trace_steps],
  );

  if (!hasData) {
    return null;
  }

  const rawMode =
    execution?.executor_mode ??
    activeRun?.executor_mode ??
    latestReview?.executor_mode ??
    latestPlan?.executor_mode ??
    'deterministic';
  const modeInfo = executorModeMeta(rawMode);

  const rawRole =
    execution?.role_profile ??
    (latestReview?.role_profile || (latestPlan?.role_profile ?? null)) ??
    (execution?.phase === 'PLANNING'
      ? 'PLANNER'
      : execution?.phase === 'REVIEW'
        ? 'INDEPENDENT_REVIEWER'
        : 'CODER');
  const roleInfo = roleProfileMeta(rawRole);

  const modelId = sanitizeAiText(
    execution?.model_id ??
      activeRun?.model_id ??
      latestReview?.model_id ??
      latestPlan?.model_id ??
      (modeInfo.isRealAi ? '未声明' : 'deterministic-v1'),
    '—',
    128,
  );

  const phase = (execution?.phase ?? execution?.stage ?? '').toUpperCase();
  const budgetStatus = (execution?.ai_budget?.status ?? '').toUpperCase();
  const hasHardBudget =
    budgetStatus === 'HARD_LIMIT_EXCEEDED' ||
    phase === 'AI_BUDGET_HARD_LIMIT_BLOCKED' ||
    execution?.last_ai_error?.code === 'AI_BUDGET_HARD_LIMIT_EXCEEDED';
  const hasWarningState =
    !hasHardBudget &&
    Boolean(
      execution?.last_ai_error ||
        budgetStatus === 'SOFT_LIMIT_PAUSED' ||
        budgetStatus === 'SOFT_WARN' ||
        phase === 'AI_RETRYABLE_BLOCKED' ||
        phase === 'AI_SOFT_BUDGET_PAUSED',
    );
  const isActivelyRunning =
    ACTIVE_AI_PHASES.has(phase) ||
    cleanSteps.some((s) => s.status.toUpperCase() === 'RUNNING' || s.status.toUpperCase() === 'RETRYING');

  const isExpanded = userToggledExpand ?? (isActivelyRunning || hasHardBudget || hasWarningState);

  const barToneClass = hasHardBudget
    ? 'ai-bar-danger'
    : hasWarningState
      ? 'ai-bar-warn'
      : modeInfo.isRealAi
        ? 'ai-bar-accent'
        : 'ai-bar-neutral';

  const tokenCount =
    execution?.token_usage?.total_tokens ?? activeRun?.total_tokens ?? latestPlan?.token_usage?.total_tokens ?? null;
  const costDisplay = formatUsdAmount(
    execution?.ai_budget?.spent_usd ?? execution?.cost_usd ?? activeRun?.cost_usd ?? latestPlan?.cost_usd,
  );
  const costEstimated = Boolean(execution?.ai_budget?.cost_estimated ?? execution?.cost_estimated);

  const reviewIsolationBadge =
    roleInfo.role === 'INDEPENDENT_REVIEWER' || latestReview?.heterogeneous_model != null
      ? latestReview?.heterogeneous_model === true
        ? { text: '异构模型独立会话', cls: 'badge-ok', kind: 'heterogeneous' }
        : latestReview?.heterogeneous_model === false
          ? { text: '同模型独立会话', cls: 'badge-neutral', kind: 'homogeneous' }
          : !modeInfo.isRealAi
            ? { text: '确定性离线审查', cls: 'badge-neutral', kind: 'deterministic' }
            : { text: '同模型独立会话', cls: 'badge-neutral', kind: 'homogeneous' }
      : null;

  const visibleSteps = showAllSteps ? cleanSteps : cleanSteps.slice(-3);
  const hiddenStepsCount = Math.max(0, cleanSteps.length - visibleSteps.length);
  const writableRepos = Array.isArray(execution?.writable_repos) ? execution.writable_repos : [];
  const availableActions = Array.isArray(execution?.available_actions)
    ? execution.available_actions
    : [];

  if (!isExpanded) {
    return (
      <section
        className={`ai-progress-card ai-progress-compact ${barToneClass}`}
        data-testid="ai-execution-progress-card"
        data-executor-mode={modeInfo.mode}
        data-collapsed="true"
        aria-label="AI 执行摘要条"
      >
        <div className="ai-compact-row">
          <div className="ai-meta-chips">
            <span className={`badge ${modeInfo.badgeClass}`} data-testid="ai-driver-mode-badge">
              {modeInfo.label}
            </span>
            <span className="badge badge-neutral" data-testid="ai-role-profile-badge">
              {roleInfo.label}
            </span>
            <span className="code-chip" data-testid="ai-model-id-chip">
              model: {modelId}
            </span>
            {reviewIsolationBadge ? (
              <span
                className={`badge ${reviewIsolationBadge.cls}`}
                data-testid="ai-review-isolation-badge"
                data-isolation-kind={reviewIsolationBadge.kind}
              >
                {reviewIsolationBadge.text}
              </span>
            ) : null}
          </div>
          <div className="ai-compact-right">
            <span className="mono tabular ai-compact-cost" data-testid="ai-compact-cost">
              {tokenCount !== null ? `${formatTokenCount(tokenCount)} tok · ` : ''}
              {costDisplay}
              {costEstimated && costDisplay !== '—' ? '（估算）' : ''}
            </span>
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              data-testid="ai-progress-toggle-btn"
              aria-expanded="false"
              onClick={() => setUserToggledExpand(true)}
            >
              展开详情
            </button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section
      className={`ai-progress-card stack-12 ${barToneClass}`}
      data-testid="ai-execution-progress-card"
      data-executor-mode={modeInfo.mode}
      data-collapsed="false"
      aria-label="AI 执行透明进度卡"
    >
      <div className="ai-meta-row">
        <div className="ai-meta-chips">
          <span className={`badge ${modeInfo.badgeClass}`} data-testid="ai-driver-mode-badge">
            {modeInfo.label}
          </span>
          <span className="badge badge-neutral" data-testid="ai-role-profile-badge">
            {roleInfo.label} · {roleInfo.permissionNote}
          </span>
          <span className="code-chip" data-testid="ai-model-id-chip">
            model: {modelId}
          </span>
          {reviewIsolationBadge ? (
            <span
              className={`badge ${reviewIsolationBadge.cls}`}
              data-testid="ai-review-isolation-badge"
              data-isolation-kind={reviewIsolationBadge.kind}
            >
              {reviewIsolationBadge.text}
            </span>
          ) : null}
          {roleInfo.role === 'CODER' && writableRepos.length > 0 ? (
            <span className="code-chip" data-testid="ai-authorized-repos-chip">
              授权仓: {writableRepos.join(', ')}
            </span>
          ) : null}
        </div>

        <div className="ai-compact-right">
          <span className="mono tabular ai-compact-cost" data-testid="ai-header-cost">
            {tokenCount !== null ? `${formatTokenCount(tokenCount)} tok · ` : ''}
            {costDisplay}
            {costEstimated && costDisplay !== '—' ? '（估算）' : ''}
          </span>
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="ai-progress-toggle-btn"
            aria-expanded="true"
            onClick={() => setUserToggledExpand(false)}
          >
            收起
          </button>
        </div>
      </div>

      {!modeInfo.isRealAi ? (
        <div className="ai-deterministic-note" data-testid="ai-deterministic-notice">
          确定性离线执行器（无真实模型调用，零外部密钥依赖），流程闸门与受控审计与真实驱动保持一致。
        </div>
      ) : null}

      <div className="sr-only" aria-live="polite" data-testid="ai-status-live-region">
        当前执行器：{modeInfo.shortLabel}，角色：{roleInfo.label}，阶段：{phase || task.stage_label}
      </div>

      {cleanSteps.length > 0 ? (
        <div className="stack-8" data-testid="ai-trace-steps-section">
          <div className="ai-trace-header">
            <span className="field-label">脱敏步骤摘要流（共 {cleanSteps.length} 步）</span>
            {cleanSteps.length > 3 ? (
              <button
                type="button"
                className="btn btn-subtle btn-sm"
                data-testid="ai-toggle-all-steps-btn"
                aria-expanded={showAllSteps}
                onClick={() => setShowAllSteps((v) => !v)}
              >
                {showAllSteps ? '仅看最近 3 步' : `展开全部 ${cleanSteps.length} 步（另含 ${hiddenStepsCount} 步）`}
              </button>
            ) : null}
          </div>
          <ol className="ai-trace-list" data-testid="ai-trace-steps-list">
            {visibleSteps.map((step) => {
              const st = stepStatusSymbol(step.status);
              const stepRole = roleProfileMeta(step.role_profile);
              return (
                <li
                  key={`${step.step_no}-${step.action}-${step.occurred_at}`}
                  className="ai-trace-row"
                  data-testid={`ai-trace-step-${step.step_no}`}
                >
                  <span className={`ai-trace-status mono ${st.className}`} title={st.label}>
                    {st.symbol}
                  </span>
                  <span className="code-chip ai-trace-role">{stepRole.shortTag}</span>
                  <span className="ai-trace-summary">{step.summary}</span>
                  <span className="mono tabular ai-trace-duration">
                    {formatDurationMs(step.duration_ms)}
                  </span>
                </li>
              );
            })}
          </ol>
        </div>
      ) : null}

      <AIBudgetBar
        tokenUsage={execution?.token_usage ?? latestPlan?.token_usage}
        costUsd={execution?.cost_usd ?? activeRun?.cost_usd ?? latestPlan?.cost_usd}
        costEstimated={costEstimated}
        budget={execution?.ai_budget}
        isDeterministic={!modeInfo.isRealAi}
      />

      <AIBudgetAndRecoveryBanner
        task={task}
        phase={execution?.phase ?? execution?.stage}
        budget={execution?.ai_budget}
        lastError={execution?.last_ai_error}
        availableActions={availableActions}
        fixRoundsUsed={revision?.fix_rounds_used ?? 0}
        fixRoundsLimit={revision?.fix_rounds_limit ?? 3}
        connectionLocked={connectionLocked}
        isViewingHistory={isViewingHistory}
        readOnly={readOnly}
        writeBusy={writeBusy}
        onSubmitOperation={onSubmitOperation}
        onRefreshState={onRefreshState}
        onNavigateToHandover={onNavigateToHandover}
      />
    </section>
  );
}

export default AIExecutionProgressCard;

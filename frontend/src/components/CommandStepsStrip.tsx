import type { CommandStepResult } from '../api/genericRepoTypes';

export interface CommandStepsStripProps {
  roundNo: number;
  steps: CommandStepResult[];
  canViewLog?: boolean;
  onOpenLog?: (step: CommandStepResult) => void;
}

const ENV_FAILURE_STATUSES = new Set([
  'ENV_COMMAND_ERROR',
  'COMMAND_TIMEOUT',
  'COMMAND_NOT_ALLOWED',
]);

const CODE_FAILURE_STATUSES = new Set([
  'BUILD_COMPILE_FAILURE',
  'TEST_ASSERTION_FAILURE',
  'LINT_FAILURE',
]);

export function formatCommandStepStatus(step: CommandStepResult): {
  label: string;
  badgeClass: string;
  kind: 'pass' | 'env' | 'code' | 'quarantined';
} {
  const status = step.status.toUpperCase();
  if (status === 'QUARANTINED' || step.sanitization_status.toUpperCase() === 'QUARANTINED') {
    return { label: '✕ 日志已隔离', badgeClass: 'badge-danger', kind: 'quarantined' };
  }
  if (status === 'PASS') {
    return { label: '✓ 通过', badgeClass: 'badge-ok', kind: 'pass' };
  }
  if (ENV_FAILURE_STATUSES.has(status) || step.failure_category === 'ENV_INTERRUPTED') {
    return { label: '! 环境失败 · 不扣次', badgeClass: 'badge-warn', kind: 'env' };
  }
  if (CODE_FAILURE_STATUSES.has(status) || step.failure_category === 'FUNCTIONAL_FAILURE') {
    return { label: '✕ 代码失败 · 进修复', badgeClass: 'badge-danger', kind: 'code' };
  }
  return {
    label: step.counts_against_fix_limit ? '✕ 代码失败 · 进修复' : '! 环境失败 · 不扣次',
    badgeClass: step.counts_against_fix_limit ? 'badge-danger' : 'badge-warn',
    kind: step.counts_against_fix_limit ? 'code' : 'env',
  };
}

export function formatDurationSeconds(durationMs: number): string {
  const secs = Math.max(0, durationMs) / 1000;
  return `${secs.toFixed(1)}s`;
}

export function CommandStepsStrip({
  roundNo,
  steps,
  canViewLog = false,
  onOpenLog,
}: CommandStepsStripProps) {
  if (steps.length === 0) return null;

  return (
    <div
      className="cmd-steps-strip stack-6"
      data-testid={`command-steps-strip-${roundNo}`}
      aria-live="polite"
    >
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 8,
          flexWrap: 'wrap',
        }}
      >
        <strong style={{ fontSize: 12, color: 'var(--text-primary)' }}>
          白名单构建与自测命令步骤（共 {steps.length} 步）
        </strong>
        <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          环境/超时失败不扣 3 轮自动修复次数；敏感命中日志自动隔离
        </span>
      </div>

      <div className="table-wrap">
        <table className="cmd-steps-table">
          <thead>
            <tr>
              <th>步骤与仓库</th>
              <th>执行结果与归因</th>
              <th>退出码与耗时</th>
              <th>脱敏日志</th>
            </tr>
          </thead>
          <tbody>
            {steps.map((step) => {
              const st = formatCommandStepStatus(step);
              const isQuarantined = st.kind === 'quarantined';
              const isTimeout = step.status.toUpperCase() === 'COMMAND_TIMEOUT';
              const exitLabel =
                step.exit_code === null
                  ? isTimeout
                    ? '超时终止'
                    : '—'
                  : isTimeout
                    ? `exit ${step.exit_code} (超时)`
                    : `exit ${step.exit_code}`;

              return (
                <tr
                  key={`${roundNo}-${step.step_id}`}
                  data-testid={`cmd-step-row-${roundNo}-${step.step_id}`}
                  data-step-status={step.status}
                >
                  <td className="mono">
                    <strong>{step.slot}</strong>
                    <span style={{ color: 'var(--text-muted)' }}> · {step.repo_key}</span>
                  </td>
                  <td>
                    <span
                      className={`badge ${st.badgeClass}`}
                      data-testid={`cmd-step-status-${roundNo}-${step.step_id}`}
                    >
                      {st.label}
                    </span>
                  </td>
                  <td className="mono tabular" style={{ whiteSpace: 'nowrap' }}>
                    {exitLabel} · {formatDurationSeconds(step.duration_ms)}
                  </td>
                  <td>
                    {isQuarantined ? (
                      <span
                        className="badge badge-danger"
                        role="alert"
                        data-testid={`cmd-step-quarantined-${roundNo}-${step.step_id}`}
                      >
                        日志已隔离（普通入口禁看）
                      </span>
                    ) : step.log_artifact_id && canViewLog && onOpenLog ? (
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        data-testid={`open-cmd-log-btn-${roundNo}-${step.step_id}`}
                        onClick={() => onOpenLog(step)}
                      >
                        查看脱敏日志
                      </button>
                    ) : step.log_artifact_id ? (
                      <span className="st-ok">✓ 已脱敏留档</span>
                    ) : (
                      <span className="st-muted">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

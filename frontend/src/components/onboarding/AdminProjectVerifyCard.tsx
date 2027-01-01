import type {
  AdminProjectDetail,
  Step1CheckItem,
} from '../../api/projectOnboardingTypes';
import { getCheckRemediationAction } from './onboardingHelpers';
import { projectVerification } from './onboardingVerification';

export interface AdminProjectVerifyCardProps {
  detail: AdminProjectDetail;
  now: number;
  verifying: boolean;
  enabling: boolean;
  canManage: boolean;
  connectionLocked: boolean;
  verifyError: string | null;
  onRunVerify: () => Promise<void>;
  onEnableSimulation: () => Promise<void>;
  onJumpEdit: (step: 1 | 3) => void;
  onOpenRotate: () => void;
}

const SKELETON_LABELS = [
  '传输安全与内网私网校验策略',
  '观察机器人只读权限（Maintainer / read_api）',
  '交付机器人最小权限（Developer / api+write_repository）',
  '目标分支保护与禁直推策略',
  '实名开发者成员与权限核验',
  'R1 受控命令白名单与受审文件摘要',
];

function renderCheckPrefix(status: Step1CheckItem['status']) {
  if (status === 'PASS') return { text: '✓ 通过', cls: 'st-ok' };
  if (status === 'FAIL') return { text: '✕ 未通过', cls: 'st-danger' };
  return { text: '○ 跳过', cls: 'st-muted' };
}

export function AdminProjectVerifyCard({
  detail,
  now,
  verifying,
  enabling,
  canManage,
  connectionLocked,
  verifyError,
  onRunVerify,
  onEnableSimulation,
  onJumpEdit,
  onOpenRotate,
}: AdminProjectVerifyCardProps) {
  const report = detail.last_step1_report;
  const { status, writable, canEnable } = projectVerification(detail, canManage, now);
  const allPassed = status === 'PASS';
  const unsafeWrites = report && report.remote_writes !== 0;
  const isStaleReport = report && !allPassed && (unsafeWrites || report.overall_status !== 'FAIL');

  const totalChecks = report
    ? report.repositories.reduce((sum, r) => sum + r.checks.length, 0)
    : 0;
  const passedChecks = report
    ? report.repositories.reduce(
        (sum, r) => sum + r.checks.filter((c) => c.status === 'PASS').length,
        0,
      )
    : 0;
  const failedChecks = report
    ? report.repositories.reduce(
        (sum, r) => sum + r.checks.filter((c) => c.status === 'FAIL').length,
        0,
      )
    : 0;

  const barClass = verifying
    ? 'bar-accent'
    : isStaleReport
      ? 'bar-warn'
      : allPassed
        ? 'bar-ok'
        : report?.overall_status === 'FAIL'
          ? 'bar-danger'
          : 'bar-accent';

  return (
    <section
      className="flat-section stack-12"
      data-testid="admin-project-verify-card"
      aria-label="Step-1 只读连通核验诊断卡"
    >
      <div className={`focus-panel ${barClass} stack-10`} aria-live="polite">
        <div className="onb-verify-head">
          <div className="stack-6">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <h3 className="subsection-title">Step-1 只读连通与 D2 策略诊断卡</h3>
              <span className="badge badge-neutral mono">{unsafeWrites ? '远端写入异常' : '0 远端写入'}</span>
              <span className="code-chip mono">config_version: v{detail.config_version}</span>
              {report && <span className="code-chip mono">核验报告 v{report.config_version}</span>}
            </div>

            {verifying ? (
              <div className="onb-hint" data-testid="verify-progress-text">
                正在发起受控只读 GET 探针核验双机器人权限、分支保护、实名成员与 R1 白名单（最长 60s，绝不推送或创建 MR）...
              </div>
            ) : isStaleReport ? (
              <div className="st-warn" style={{ whiteSpace: 'normal' }} data-testid="verify-stale-banner">
                {unsafeWrites
                  ? '报告中的远端写入次数异常，已阻止启用。'
                  : status === 'EXPIRED'
                    ? '核验已超过 24 小时，请重新执行 Step-1 核验。'
                    : '当前配置缺少有效的全仓通过记录，请重新执行 Step-1 核验。'}
              </div>
            ) : allPassed && report ? (
              <div className="st-ok" style={{ whiteSpace: 'normal' }} data-testid="verify-pass-summary">
                ✓ 全仓 {passedChecks}/{totalChecks} 项只读核验通过（0 远端写入 · 有效期 24 小时 · 耗时{' '}
                <span className="mono tabular">{report.duration_ms}ms</span>）
              </div>
            ) : report?.overall_status === 'FAIL' ? (
              <div className="st-danger" style={{ whiteSpace: 'normal' }} data-testid="verify-fail-summary">
                ✕ {passedChecks}/{totalChecks} 通过 · {failedChecks} 项阻断（0 远端写入 · 耗时{' '}
                <span className="mono tabular">{report.duration_ms}ms</span>）
              </div>
            ) : (
              <div className="onb-hint">
                尚未执行当前配置版本的只读 Step-1 连通核验；全绿后方可启用 SIMULATION 试点。
              </div>
            )}
          </div>

          {writable ? (
            <div className="onb-verify-actions">
              {canEnable ? (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  data-testid="enable-simulation-btn"
                  disabled={enabling || verifying || connectionLocked}
                  onClick={() => void onEnableSimulation()}
                >
                  {enabling ? '正在启用 SIMULATION 试点...' : '启用 SIMULATION 试点'}
                </button>
              ) : null}
              <button
                type="button"
                className={`btn btn-sm ${canEnable ? 'btn-secondary' : 'btn-primary'}`}
                data-testid="run-step1-verify-btn"
                disabled={verifying || enabling || connectionLocked}
                onClick={() => void onRunVerify()}
              >
                {verifying
                  ? '核验进行中...'
                  : report
                    ? '重新执行 Step-1 核验'
                    : '执行只读连通测试（Step-1 · 0 远端写入）'}
              </button>
            </div>
          ) : null}
        </div>

        {canEnable ? (
          <div className="onb-enable-note" data-testid="enable-simulation-scope-note">
            启用后，已绑定开发者将立即在工作台与提单页看到该项目；默认交付模式锁定为{' '}
            <strong className="mono">SIMULATION</strong>（零远端写入），不开放真实 MR 推送。
          </div>
        ) : null}

        {verifyError ? (
          <div className="ai-recovery-card is-danger" role="alert" data-testid="verify-error-alert">
            {verifyError}
          </div>
        ) : null}
      </div>

      {verifying ? (
        <div className="stack-6" data-testid="verify-skeleton-list">
          {SKELETON_LABELS.map((label, i) => (
            <div key={i} className="onb-check-row is-loading">
              <span className="st-muted">○ 核验中</span>
              <span>{label}</span>
            </div>
          ))}
        </div>
      ) : report ? (
        <div className="stack-12" data-testid="verify-report-repos">
          {report.repositories.map((repo) => (
            <div key={repo.repo_key} className="onb-card stack-8" data-testid={`verify-repo-${repo.repo_key}`}>
              <div className="section-bar" style={{ marginBottom: 0 }}>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
                  <strong className="mono">{repo.repo_key}</strong>
                  <span className="code-chip mono">{repo.project_path}</span>
                  <span className="code-chip mono">分支: {repo.target_branch}</span>
                </div>
                <span className={repo.status === 'PASS' ? 'st-ok' : 'st-danger'}>
                  {repo.status === 'PASS' ? '✓ 全部通过' : '✕ 存在失败项'}
                </span>
              </div>

              <div className="stack-6">
                {repo.checks.map((check) => {
                  const prefix = renderCheckPrefix(check.status);
                  const isFail = check.status === 'FAIL';
                  const rem = isFail ? getCheckRemediationAction(check) : null;
                  return (
                    <div
                      key={check.check_code}
                      className={`onb-check-item ${isFail ? 'is-fail' : ''}`}
                      data-testid={`verify-check-${repo.repo_key}-${check.check_code}`}
                    >
                      <div className="onb-check-row">
                        <span className={`${prefix.cls} onb-check-badge`}>{prefix.text}</span>
                        <div className="onb-check-main">
                          <strong>{check.label}</strong>
                          <span className="onb-check-summary">{check.summary}</span>
                        </div>
                        <span className="code-chip mono">{check.check_code}</span>
                      </div>

                      {isFail && rem ? (
                        <div
                          className="onb-remediation-box stack-6"
                          role="alert"
                          data-testid={`verify-remediation-${check.check_code}`}
                        >
                          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                            {check.reason_code ? (
                              <span className="code-chip mono">{check.reason_code}</span>
                            ) : null}
                            <strong>修复指引</strong>
                          </div>
                          <p style={{ margin: 0, fontSize: 13 }}>{rem.guidance}</p>
                          {writable && rem.jumpTarget && rem.jumpLabel ? (
                            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                              <button
                                type="button"
                                className="btn btn-secondary btn-sm"
                                data-testid={`remediation-jump-${check.check_code}`}
                                onClick={() => {
                                  if (rem.jumpTarget === 'rotate') onOpenRotate();
                                  else onJumpEdit(rem.jumpTarget === 'step3' ? 3 : 1);
                                }}
                              >
                                {rem.jumpLabel}
                              </button>
                            </div>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      ) : null}
    </section>
  );
}

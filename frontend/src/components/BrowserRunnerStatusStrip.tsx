import {
  browserRunnerMeta,
  type BrowserExecutionError,
  type BrowserProfilePolicy,
  type BrowserRunnerMode,
} from '../api/executionNodeTypes';

export interface BrowserRunnerStatusStripProps {
  runnerMode?: BrowserRunnerMode | string | null;
  runnerVersion?: string | null;
  profilePolicy?: BrowserProfilePolicy | string | null;
  lastBrowserError?: BrowserExecutionError | null;
  fixRoundsUsed?: number;
  fixRoundsLimit?: number;
  compact?: boolean;
  onOpenTakeoverDrawer?: () => void;
}

/**
 * 浏览器自测驱动视觉强区隔条：
 * - 强区隔 playwright_chromium（无头默认）、ego_lite（独立测试 Profile，零触碰日常会话）
 *   与 deterministic_stub（离线确定性桩），绝不单靠颜色表达；
 * - 检测到 Ego Lite 受阻或用户接管错误时，展示醒目引导与展开抽屉按钮，并标明未扣修复次数。
 */
export function BrowserRunnerStatusStrip({
  runnerMode,
  runnerVersion,
  profilePolicy,
  lastBrowserError,
  fixRoundsUsed = 0,
  fixRoundsLimit = 3,
  compact = false,
  onOpenTakeoverDrawer,
}: BrowserRunnerStatusStripProps) {
  const effectiveMode = runnerMode ?? lastBrowserError?.runner_mode ?? 'playwright_chromium';
  const meta = browserRunnerMeta(effectiveMode, runnerVersion);
  const policyLabel =
    meta.mode === 'ego_lite'
      ? profilePolicy === 'NAMED_TEST_PROFILE'
        ? '专用白名单测试 Profile（与日常隔离）'
        : '一次性独立测试 Profile（ISOLATED_EPHEMERAL）'
      : null;

  const isTakeover = lastBrowserError?.code === 'EGO_LITE_USER_TAKEOVER';
  const isUnavailable = lastBrowserError?.code === 'EGO_LITE_UNAVAILABLE';
  const isLocked = lastBrowserError?.code === 'EGO_LITE_PROFILE_LOCKED';
  const isNonRetryable = lastBrowserError?.retryable === false;

  const baseErrorTitle = isTakeover
    ? 'Ego Lite 任务空间已交由您接管（自动化已停手 · 绝不自动重试）'
    : isUnavailable
      ? 'Ego Lite 浏览器驱动暂不可达（零静默降级为 Playwright）'
      : '指定 Ego Lite 独立测试 Profile 正被占用（防会话串写）';
  const errorTitle = isNonRetryable
    ? `${baseErrorTitle}（不可自动交回 · 请保留现场）`
    : baseErrorTitle;

  return (
    <div
      className={compact ? 'browser-runner-inline' : 'stack-8'}
      data-testid="browser-runner-status-strip"
      data-runner-mode={meta.mode}
    >
      <div className="browser-runner-bar">
        <div className="ai-meta-chips">
          <span
            className={`badge ${meta.badgeClass}`}
            data-testid="browser-runner-badge"
            data-runner-mode={meta.mode}
          >
            <span aria-hidden="true">{meta.symbol}</span> {meta.label}
          </span>
          {policyLabel ? (
            <span className="code-chip" data-testid="browser-profile-policy-chip">
              {policyLabel}
            </span>
          ) : null}
        </div>
        {!compact ? (
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>{meta.isolationNote}</span>
        ) : null}
      </div>

      {lastBrowserError && (isTakeover || isUnavailable || isLocked) ? (
        <div
          className={`ai-recovery-card ${isTakeover && !isNonRetryable ? 'is-accent' : 'is-warn'} stack-8`}
          role={isUnavailable || isNonRetryable ? 'alert' : 'status'}
          aria-live="polite"
          data-testid="browser-error-summary-banner"
          data-error-code={lastBrowserError.code}
          data-retryable={String(!isNonRetryable)}
        >
          <div className="ai-recovery-head">
            <strong className="ai-recovery-title">
              <span aria-hidden="true">{isTakeover && !isNonRetryable ? '○' : '!'}</span>
              <span>{errorTitle}</span>
            </strong>
            <span className="badge badge-ok" data-testid="browser-error-no-fix-deduct">
              ✓ 未扣除 3 轮自动修复次数（当前已用 {fixRoundsUsed}/{fixRoundsLimit}）
            </span>
          </div>
          <p className="ai-recovery-body">{lastBrowserError.message}</p>
          <div className="ai-recovery-actions">
            {onOpenTakeoverDrawer ? (
              <button
                type="button"
                className={
                  isNonRetryable
                    ? 'btn btn-secondary btn-sm'
                    : isTakeover
                      ? 'btn btn-primary btn-sm'
                      : 'btn btn-secondary btn-sm'
                }
                data-testid="open-egolite-drawer-btn"
                onClick={onOpenTakeoverDrawer}
              >
                {isNonRetryable
                  ? '保留现场并联系维护者（查看详情）'
                  : isTakeover
                    ? '展开接管引导并交回续测'
                    : '查看 Ego Lite 排查与恢复引导'}
              </button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

export interface BrowserRunnerSelectorProps {
  value: BrowserRunnerMode;
  profilePolicy: BrowserProfilePolicy;
  allowedRunners?: BrowserRunnerMode[];
  disabled?: boolean;
  onChangeRunner: (mode: BrowserRunnerMode) => void;
  onChangeProfilePolicy: (policy: BrowserProfilePolicy) => void;
}

/**
 * 提单 / 修订草稿浏览器自测驱动选择器：
 * - 默认 playwright_chromium，支持按项目白名单显式切换 ego_lite；
 * - 若项目未放开 ego_lite，置灰并明确提示 422 BROWSER_RUNNER_NOT_ALLOWED 边界。
 */
export function BrowserRunnerSelector({
  value,
  profilePolicy,
  allowedRunners,
  disabled = false,
  onChangeRunner,
  onChangeProfilePolicy,
}: BrowserRunnerSelectorProps) {
  const egoLiteAllowed = !allowedRunners || allowedRunners.includes('ego_lite');

  return (
    <div className="stack-8" data-testid="browser-runner-selector">
      <span className="field-label">浏览器自测驱动</span>
      <div className="filter-chips" role="radiogroup" aria-label="浏览器自测驱动选择">
        <button
          type="button"
          role="radio"
          aria-checked={value === 'playwright_chromium'}
          className={`chip-btn ${value === 'playwright_chromium' ? 'active' : ''}`}
          disabled={disabled}
          data-testid="browser-runner-opt-playwright"
          onClick={() => onChangeRunner('playwright_chromium')}
        >
          ▸ Playwright Chromium（默认无头自动）
        </button>
        <button
          type="button"
          role="radio"
          aria-checked={value === 'ego_lite'}
          className={`chip-btn ${value === 'ego_lite' ? 'active' : ''}`}
          disabled={disabled || !egoLiteAllowed}
          data-testid="browser-runner-opt-ego-lite"
          onClick={() => onChangeRunner('ego_lite')}
        >
          ◎ Ego Lite v2.3.1（独立测试 Profile · 零触碰日常会话）
        </button>
      </div>

      {!egoLiteAllowed ? (
        <div
          style={{ fontSize: 12, color: 'var(--text-muted)' }}
          data-testid="ego-lite-not-allowed-hint"
        >
          当前项目未启用 Ego Lite 驱动（强制提交将返回 <span className="mono">422 BROWSER_RUNNER_NOT_ALLOWED</span>），默认使用 Playwright Chromium 无头自测。
        </div>
      ) : value === 'ego_lite' ? (
        <div
          className="callout-strip stack-6"
          data-testid="ego-lite-isolation-policy-box"
          style={{ background: 'var(--accent-soft)', color: 'var(--text-primary)' }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <strong style={{ fontSize: 12, color: 'var(--accent)' }}>
              Ego Lite 安全隔离策略（绝不静默降级为 Playwright）
            </strong>
            <select
              aria-label="Ego Lite Profile 隔离策略"
              className="revision-select-compact mono"
              disabled={disabled}
              data-testid="browser-profile-policy-select"
              value={profilePolicy}
              onChange={(e) => onChangeProfilePolicy(e.target.value as BrowserProfilePolicy)}
            >
              <option value="ISOLATED_EPHEMERAL">ISOLATED_EPHEMERAL（推荐 · 一次性独立测试 Profile）</option>
              <option value="NAMED_TEST_PROFILE">NAMED_TEST_PROFILE（白名单专用测试 Profile）</option>
            </select>
          </div>
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
            严禁读取个人日常 Cookie 或触碰 <span className="mono">(user)</span> 标签页；如受测系统需要人工登录将返回{' '}
            <span className="mono">409 EGO_LITE_USER_TAKEOVER</span> 暂停等待本人交回，且不扣减 3 轮自动修复次数。
          </div>
        </div>
      ) : null}
    </div>
  );
}

export default BrowserRunnerStatusStrip;

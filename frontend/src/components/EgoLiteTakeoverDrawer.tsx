import { useEffect, useRef } from 'react';
import type { BrowserExecutionError } from '../api/executionNodeTypes';
import type { TaskDetailCore } from '../api/types';
import type { TaskOperationRequest } from '../api/wave2Types';

export interface EgoLiteTakeoverDrawerProps {
  open: boolean;
  task: TaskDetailCore;
  browserError: BrowserExecutionError | null;
  availableActions?: string[];
  fixRoundsUsed: number;
  fixRoundsLimit: number;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  onClose: () => void;
  onSubmitOperation: (body: TaskOperationRequest) => Promise<void>;
  onRefreshState: () => Promise<void>;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * 懒加载 Ego Lite 受阻与本人接管侧滑抽屉：
 * - 覆盖 EGO_LITE_USER_TAKEOVER / EGO_LITE_UNAVAILABLE / EGO_LITE_PROFILE_LOCKED 三态；
 * - 完整键盘 Focus Trap（Tab/Shift+Tab 循环）、Escape 关闭并归还焦点；
 * - 全部三态显式标明「未扣除 3 轮自动修复次数」；
 * - 主按钮 [已完成操作，交回并续测] 触发 operations RETRY，严格受断线/撤权硬锁止。
 */
export function EgoLiteTakeoverDrawer({
  open,
  task,
  browserError,
  availableActions = [],
  fixRoundsUsed,
  fixRoundsLimit,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  onClose,
  onSubmitOperation,
  onRefreshState,
}: EgoLiteTakeoverDrawerProps) {
  const drawerRef = useRef<HTMLElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!open) return;
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    const focusTimer = window.setTimeout(() => {
      const focusables = drawerRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR);
      focusables?.[0]?.focus();
    }, 0);

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === 'Tab' && drawerRef.current) {
        const focusables = Array.from(
          drawerRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        );
        if (focusables.length === 0) return;
        const first = focusables[0]!;
        const last = focusables[focusables.length - 1]!;
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener('keydown', onKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [open, onClose]);

  if (!open || !browserError) {
    return null;
  }

  const code = browserError.code;
  const isTakeover = code === 'EGO_LITE_USER_TAKEOVER';
  const isUnavailable = code === 'EGO_LITE_UNAVAILABLE';
  const isLocked = code === 'EGO_LITE_PROFILE_LOCKED';
  const isNonRetryable = browserError.retryable === false;
  const writeDisabled =
    connectionLocked || isViewingHistory || readOnly || !task.can_decide || writeBusy;
  const canRetry =
    browserError.retryable !== false &&
    (availableActions.length === 0 || availableActions.includes('RETRY'));
  const canCancel = availableActions.length === 0 || availableActions.includes('CANCEL');

  const toneClass = isTakeover && !isNonRetryable ? 'bar-accent' : 'bar-warn';
  const titleText = isTakeover
    ? isNonRetryable
      ? 'Ego Lite 任务空间已停手（不可自动交回 · 请保留现场）'
      : 'Ego Lite 任务空间已交由您接管'
    : isUnavailable
      ? 'Ego Lite 浏览器驱动暂不可达'
      : isLocked
        ? 'Ego Lite 独立测试 Profile 锁冲突'
        : 'Ego Lite 浏览器自测暂停';

  const handleRetryAction = async (reason: string) => {
    await onSubmitOperation({
      expected_state_version: task.state_version,
      action: 'RETRY',
      reason,
    });
    onClose();
  };

  const handleCancelRun = async () => {
    await onSubmitOperation({
      expected_state_version: task.state_version,
      action: 'CANCEL',
      reason: `Ego Lite ${code} 状态下由本人取消本轮执行`,
    });
    onClose();
  };

  return (
    <div
      className="egolite-drawer-backdrop"
      role="presentation"
      data-testid="egolite-takeover-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        ref={drawerRef}
        className={`side-drawer ${toneClass} stack-16`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="egolite-drawer-title"
        data-testid="egolite-takeover-drawer"
        data-error-code={code}
      >
        <div className="drawer-head">
          <div className="stack-6">
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
              <span className={`badge ${isTakeover ? 'badge-accent' : 'badge-warn'} mono`}>
                {isTakeover ? '○' : '!'} {code}
              </span>
              <span className="badge badge-ok" data-testid="drawer-no-fix-deduct-badge">
                ✓ 未扣除 3 轮自动修复次数（当前已用 {fixRoundsUsed}/{fixRoundsLimit}）
              </span>
            </div>
            <h2 id="egolite-drawer-title" className="section-title">
              {titleText}
            </h2>
          </div>
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="close-egolite-drawer-btn"
            aria-label="关闭 Ego Lite 引导抽屉"
            onClick={onClose}
          >
            关闭 (Esc)
          </button>
        </div>

        <div
          className={`ai-recovery-card ${isTakeover && !isNonRetryable ? 'is-accent' : 'is-warn'} stack-8`}
          role={isUnavailable || isNonRetryable ? 'alert' : 'status'}
          aria-live="polite"
        >
          <p className="ai-recovery-body" style={{ color: 'var(--text-primary)', fontWeight: 500 }}>
            {browserError.message}
          </p>

          {isTakeover ? (
            isNonRetryable ? (
              <p className="ai-recovery-body" data-testid="egolite-non-retryable-notice">
                <strong>自动化已立即停手且不自动重试，绝未触碰您的个人日常标签页与日常 Cookie。</strong>
                当前状态不可自动交回续测，请保留现场并联系维护者处理（保留下方 TaskSpace 与错误码信息，切勿手动关闭隔离窗口）。
              </p>
            ) : (
              <p className="ai-recovery-body">
                <strong>自动化已立即停手且不自动重试，绝未触碰您的个人日常标签页与日常 Cookie。</strong>
                请仅在当前隔离测试窗口完成所需人工登录或校验，完成后点击下方主按钮交回任务空间并从中断用例续测。
              </p>
            )
          ) : isUnavailable ? (
            <p className="ai-recovery-body">
              <strong>零静默降级为 Playwright：</strong>任务已显式选用 Ego Lite，平台拒绝在不可用时静默切换其他浏览器冒充通过，当前测试保持未完成。
            </p>
          ) : (
            <p className="ai-recovery-body">
              <strong>防会话串写保护：</strong>指定独立测试 Profile 正被另一自动化任务或残留进程占用，已拒绝强抢。请等待前序任务 <span className="mono">task.finish</span> 释放后重试。
            </p>
          )}
        </div>

        <div className="kv-list" data-testid="egolite-drawer-meta">
          <div className="kv-k">错误码</div>
          <div className="kv-v mono">{code}</div>
          <div className="kv-k">修复次数扣减</div>
          <div className="kv-v mono">否（counts_against_fix_limit: false）</div>
          {browserError.interrupted_ac_id ? (
            <>
              <div className="kv-k">中断验收用例</div>
              <div className="kv-v mono" data-testid="drawer-interrupted-ac">
                {browserError.interrupted_ac_id}
              </div>
            </>
          ) : null}
          {browserError.task_space_name ? (
            <>
              <div className="kv-k">独立 TaskSpace</div>
              <div className="kv-v mono" data-testid="drawer-task-space">
                {browserError.task_space_name}
              </div>
            </>
          ) : null}
          <div className="kv-k">Profile 隔离策略</div>
          <div className="kv-v mono" data-testid="drawer-profile-policy">
            {browserError.profile_policy ?? 'ISOLATED_EPHEMERAL'}
          </div>
          {browserError.reason ? (
            <>
              <div className="kv-k">脱敏原因</div>
              <div className="kv-v mono">{browserError.reason}</div>
            </>
          ) : null}
        </div>

        {isUnavailable ? (
          <div className="callout-strip stack-6" data-testid="egolite-unavailable-checklist">
            <strong style={{ fontSize: 12, color: 'var(--text-primary)' }}>精简排查步骤</strong>
            <ol style={{ margin: 0, paddingLeft: 18, fontSize: 12, color: 'var(--text-secondary)' }}>
              <li>核实执行节点本机 Ego Lite 守护进程与 <span className="mono">ego-browser nodejs</span> v2.3.1 已启动；</li>
              <li>确认受控沙箱或 MCP 通道允许访问独立测试 Profile；</li>
              <li>就绪后点击下方「重新运行 Ego Lite 自测」，或由本人取消本轮执行。</li>
            </ol>
          </div>
        ) : null}

        {connectionLocked ? (
          <div className="callout-strip" role="alert" style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}>
            当前 SSE 连接断开或待权威同步，所有恢复与取消写操作已硬锁止，请先恢复连接。
          </div>
        ) : null}

        <div className="drawer-footer-actions">
          {isTakeover && canRetry ? (
            <button
              type="button"
              className="btn btn-primary"
              data-testid="egolite-handback-resume-btn"
              disabled={writeDisabled}
              onClick={() => void handleRetryAction('本人已完成 Ego Lite 接管操作，交回任务空间并从中断用例续测')}
            >
              {writeBusy ? '正在交回续测...' : '已完成操作，交回并续测'}
            </button>
          ) : null}

          {isUnavailable && canRetry ? (
            <button
              type="button"
              className="btn btn-primary"
              data-testid="egolite-rerun-btn"
              disabled={writeDisabled}
              onClick={() => void handleRetryAction('Ego Lite 就绪后重新运行自测')}
            >
              {writeBusy ? '正在重试...' : '重新运行 Ego Lite 自测'}
            </button>
          ) : null}

          {isLocked && canRetry ? (
            <button
              type="button"
              className="btn btn-primary"
              data-testid="egolite-locked-retry-btn"
              disabled={writeDisabled}
              onClick={() => void handleRetryAction('等待测试 Profile 释放后重试 Ego Lite 自测')}
            >
              {writeBusy ? '正在重试...' : '稍后重试'}
            </button>
          ) : null}

          <button
            type="button"
            className="btn btn-secondary"
            data-testid="egolite-drawer-refresh-btn"
            onClick={() => void onRefreshState()}
          >
            刷新状态
          </button>

          {canCancel && (isTakeover || isUnavailable) ? (
            <button
              type="button"
              className="btn btn-danger-outline"
              data-testid="egolite-drawer-cancel-btn"
              disabled={writeDisabled}
              onClick={() => void handleCancelRun()}
            >
              取消本轮执行
            </button>
          ) : null}
        </div>
      </aside>
    </div>
  );
}

export default EgoLiteTakeoverDrawer;

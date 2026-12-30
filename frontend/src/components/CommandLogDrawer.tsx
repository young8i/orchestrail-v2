import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import { ApiError } from '../api/errors';
import type { CommandLogView, CommandStepResult } from '../api/genericRepoTypes';
import { formatCommandStepStatus, formatDurationSeconds } from './CommandStepsStrip';

export interface CommandLogDrawerProps {
  open: boolean;
  taskId: string;
  roundNo: number;
  step: CommandStepResult | null;
  apiClient: ReadOnlyApiClient;
  onClose: () => void;
}

const FOCUSABLE_SELECTOR =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * 懒加载脱敏命令日志抽屉（React.lazy 独立分块）：
 * - 对接 GET /v2/tasks/{task_id}/command-logs/{artifact_id}；
 * - 纯文本等宽只读渲染（严禁 dangerouslySetInnerHTML）；
 * - 完整键盘 Focus Trap（Tab/Shift+Tab）与 Esc 关闭归还焦点。
 */
export function CommandLogDrawer({
  open,
  taskId,
  roundNo,
  step,
  apiClient,
  onClose,
}: CommandLogDrawerProps) {
  const [loading, setLoading] = useState(false);
  const [logView, setLogView] = useState<CommandLogView | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copiedNotice, setCopiedNotice] = useState<string | null>(null);
  const drawerRef = useRef<HTMLElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const loadLog = useCallback(
    async (signal?: AbortSignal) => {
      if (!step?.log_artifact_id) return;
      setLoading(true);
      setErrorMsg(null);
      try {
        const res = await apiClient.getCommandLog(taskId, step.log_artifact_id, signal);
        if (!signal?.aborted) setLogView(res);
      } catch (err) {
        if (signal?.aborted || (err instanceof DOMException && err.name === 'AbortError')) return;
        if (err instanceof ApiError) {
          setErrorMsg(`${err.code}：${err.userMessage}`);
        } else {
          setErrorMsg('无法加载脱敏命令日志，请稍后重试。');
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [apiClient, step?.log_artifact_id, taskId],
  );

  useEffect(() => {
    if (!open || !step?.log_artifact_id) {
      setLogView(null);
      setErrorMsg(null);
      setCopiedNotice(null);
      return;
    }
    const ctrl = new AbortController();
    void loadLog(ctrl.signal);
    return () => ctrl.abort();
  }, [open, step?.log_artifact_id, loadLog]);

  useEffect(() => {
    if (!open) return;
    prevFocusRef.current = document.activeElement as HTMLElement | null;
    const timer = window.setTimeout(() => {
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
      window.clearTimeout(timer);
      window.removeEventListener('keydown', onKeyDown);
      prevFocusRef.current?.focus();
    };
  }, [open, onClose]);

  if (!open || !step) return null;

  const statusMeta = formatCommandStepStatus(step);
  const isFailed = statusMeta.kind !== 'pass';
  const isEnvFailure = statusMeta.kind === 'env';
  const exitCode = logView?.exit_code ?? step.exit_code;
  const durationMs = logView?.duration_ms ?? step.duration_ms;
  const shortSha = logView?.tested_commits_hash
    ? logView.tested_commits_hash.slice(0, 18)
    : null;

  const handleCopySummary = async () => {
    const lines = [
      `task=${taskId} round=${roundNo} repo=${step.repo_key} slot=${step.slot}`,
      `status=${step.status} exit_code=${exitCode ?? 'null'} duration=${formatDurationSeconds(durationMs)}`,
      logView?.content ? logView.content.slice(0, 1200) : '',
    ]
      .filter(Boolean)
      .join('\n');
    try {
      await navigator.clipboard?.writeText(lines);
      setCopiedNotice('已复制脱敏摘要');
    } catch {
      setCopiedNotice('请手动选中上方脱敏纯文本复制');
    }
  };

  return (
    <div
      className="egolite-drawer-backdrop"
      role="presentation"
      data-testid="command-log-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        ref={drawerRef}
        className={`side-drawer cmd-log-drawer ${isFailed ? 'bar-warn' : 'bar-accent'} stack-12`}
        role="dialog"
        aria-modal="true"
        aria-labelledby="command-log-drawer-title"
        data-testid="command-log-drawer"
      >
        <div className="drawer-head">
          <div className="stack-6">
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              <span className="badge badge-ok" data-testid="cmd-log-clean-badge">
                ✓ 脱敏合格副本
              </span>
              <span className={`badge ${statusMeta.badgeClass}`}>{statusMeta.label}</span>
              {isEnvFailure && !step.counts_against_fix_limit ? (
                <span className="badge badge-ok" data-testid="cmd-log-no-deduct-badge">
                  ! 失败未扣自动修复次数
                </span>
              ) : null}
            </div>
            <h2 id="command-log-drawer-title" className="section-title mono">
              {step.slot} · {step.repo_key}
            </h2>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', fontSize: 12 }}>
              <span className="code-chip mono">第 {roundNo} 轮</span>
              {shortSha ? <span className="code-chip mono">提交 {shortSha}</span> : null}
              <span className="code-chip mono tabular">
                exit {exitCode ?? '—'} · {formatDurationSeconds(durationMs)}
              </span>
            </div>
          </div>

          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="close-command-log-drawer-btn"
            aria-label="关闭脱敏命令日志抽屉"
            onClick={onClose}
          >
            关闭 (Esc)
          </button>
        </div>

        {isFailed ? (
          <div
            className={`ai-recovery-card ${isEnvFailure ? 'is-warn' : 'is-danger'} stack-6`}
            role={isEnvFailure ? 'status' : 'alert'}
            data-testid="cmd-log-attribution-strip"
          >
            <strong style={{ fontSize: 13 }}>
              {isEnvFailure
                ? '失败归因：环境/命令基础设施失败（0 扣次，未扣除 3 轮自动修复次数）'
                : '失败归因：业务代码或单测断言失败（进入受控修复轮次核算）'}
            </strong>
            <div className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              脱敏原因码：{step.status}
              {step.summary ? ` · ${step.summary}` : ''}
            </div>
          </div>
        ) : null}

        <div className="cmd-log-viewport stack-8" data-testid="command-log-viewport">
          <div className="cmd-log-notice">
            已按零子串脱敏策略过滤敏感凭据；超长输出已截断保留关键尾部
            {logView?.truncated ? '（本份日志已截断）' : ''}。
          </div>

          {loading ? (
            <div className="empty-state" data-testid="command-log-loading">
              正在经鉴权只读端点加载脱敏命令日志（no-store）...
            </div>
          ) : errorMsg ? (
            <div
              className="callout-strip"
              role="alert"
              data-testid="command-log-error"
              style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}
            >
              {errorMsg}
            </div>
          ) : logView ? (
            <pre className="cmd-log-pre" data-testid="command-log-content">
              {logView.content || '（无输出内容）'}
            </pre>
          ) : null}
        </div>

        {copiedNotice ? (
          <div style={{ fontSize: 12, color: 'var(--text-secondary)' }} aria-live="polite">
            {copiedNotice}
          </div>
        ) : null}

        <div className="drawer-footer-actions">
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="copy-command-log-summary-btn"
            disabled={!logView}
            onClick={() => void handleCopySummary()}
          >
            复制脱敏摘要
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="refresh-command-log-btn"
            disabled={loading}
            onClick={() => void loadLog()}
          >
            刷新状态
          </button>
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="footer-close-command-log-btn"
            onClick={onClose}
          >
            关闭
          </button>
        </div>
      </aside>
    </div>
  );
}

export default CommandLogDrawer;

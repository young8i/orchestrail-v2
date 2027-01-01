import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/errors';
import type {
  AdminProjectDetail,
  ProjectLifecycleRequest,
} from '../../api/projectOnboardingTypes';

export interface AdminProjectLifecycleModalProps {
  mode: 'disable' | 'withdraw' | null;
  detail: AdminProjectDetail | null;
  connectionLocked: boolean;
  busy: boolean;
  onLifecycle: (projectId: string, body: ProjectLifecycleRequest) => Promise<AdminProjectDetail>;
  onReloadDetail: (projectId: string) => Promise<AdminProjectDetail | null>;
  onCompleted: (updated: AdminProjectDetail) => void;
  onClose: () => void;
}

const FOCUSABLE_SEL =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function AdminProjectLifecycleModal({
  mode,
  detail,
  connectionLocked,
  busy,
  onLifecycle,
  onReloadDetail,
  onCompleted,
  onClose,
}: AdminProjectLifecycleModalProps) {
  const [reason, setReason] = useState('');
  const [confirmProjectId, setConfirmProjectId] = useState('');
  const [expectedVersion, setExpectedVersion] = useState(1);
  const [localError, setLocalError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiError | null>(null);
  const [reloadNotice, setReloadNotice] = useState<string | null>(null);

  const modalRef = useRef<HTMLDivElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const handleClose = useCallback(() => {
    setConfirmProjectId('');
    setLocalError(null);
    setApiError(null);
    setReloadNotice(null);
    onClose();
  }, [onClose]);

  useEffect(() => {
    if (!mode || !detail) return;
    setExpectedVersion(detail.config_version);
    setReason('');
    setConfirmProjectId('');
    setLocalError(null);
    setApiError(null);
    setReloadNotice(null);
  }, [mode, detail?.project_id]);

  useEffect(() => {
    if (!mode) return;
    prevFocusRef.current = document.activeElement as HTMLElement | null;
    const timer = window.setTimeout(() => {
      modalRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE_SEL)?.[0]?.focus();
    }, 0);
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.preventDefault();
        handleClose();
        return;
      }
      if (e.key === 'Tab' && modalRef.current) {
        const list = Array.from(modalRef.current.querySelectorAll<HTMLElement>(FOCUSABLE_SEL));
        if (list.length === 0) return;
        const first = list[0]!;
        const last = list[list.length - 1]!;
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
  }, [mode, handleClose]);

  if (!mode || !detail) return null;

  const handleSubmit = async () => {
    if (!reason.trim()) {
      setLocalError(mode === 'withdraw' ? '请填写撤出原因（将记入不可变审计）。' : '请填写停用原因。');
      return;
    }
    if (mode === 'withdraw' && confirmProjectId.trim() !== detail.project_id) {
      setLocalError(`请精确输入项目标识「${detail.project_id}」以确认撤出与凭据销毁。`);
      return;
    }
    setLocalError(null);
    setApiError(null);
    try {
      const updated = await onLifecycle(detail.project_id, {
        action: mode === 'withdraw' ? 'WITHDRAW' : 'DISABLE',
        expected_config_version: expectedVersion,
        reason: reason.trim(),
        confirm_project_id: mode === 'withdraw' ? confirmProjectId.trim() : null,
      });
      setConfirmProjectId('');
      onCompleted(updated);
    } catch (err) {
      if (err instanceof ApiError) setApiError(err);
      else setLocalError('生命周期操作失败，请稍后重试。');
    }
  };

  const handleReloadVersion = async () => {
    const latest = await onReloadDetail(detail.project_id);
    if (latest) {
      setExpectedVersion(latest.config_version);
      setApiError(null);
      setReloadNotice(`已同步最新配置版本 v${latest.config_version}，可直接重试提交。`);
    }
  };

  const isStaleConflict = apiError?.code === 'STALE_PROJECT_CONFIG_VERSION';

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      data-testid={`onboarding-modal-${mode}`}
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div
        ref={modalRef}
        className="modal-card onb-modal-wide stack-16"
        role="dialog"
        aria-modal="true"
        aria-labelledby="onb-lifecycle-modal-title"
      >
        <div className="drawer-head" style={{ paddingBottom: 10 }}>
          <div className="stack-6">
            <h2 id="onb-lifecycle-modal-title" className="section-title">
              {mode === 'disable'
                ? `停用业务项目 · ${detail.project_id}`
                : `撤出业务项目并销毁托管凭据 · ${detail.project_id}`}
            </h2>
            <span className="code-chip mono">expected_config_version: v{expectedVersion}</span>
          </div>
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            data-testid="onb-modal-close-btn"
            onClick={handleClose}
          >
            关闭 (Esc)
          </button>
        </div>

        {isStaleConflict ? (
          <div className="ai-recovery-card is-warn stack-8" role="alert" data-testid="modal-stale-conflict-banner">
            <strong>
              配置版本冲突：服务端已更新至 v{apiError.details?.current_config_version ?? '?'}（已保留输入）
            </strong>
            <p className="ai-recovery-body">{apiError.guidance}</p>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="modal-reload-version-btn"
              onClick={() => void handleReloadVersion()}
            >
              刷新最新版本号并重试
            </button>
          </div>
        ) : apiError ? (
          <div className="ai-recovery-card is-danger stack-6" role="alert" data-testid="modal-api-error">
            <strong>
              {apiError.code}：{apiError.userMessage}
            </strong>
            <p className="ai-recovery-body">
              {apiError.guidance}
              {typeof apiError.details?.active_runs === 'number'
                ? `（当前活动 Run 数量：${apiError.details.active_runs}）`
                : ''}
            </p>
          </div>
        ) : null}

        {reloadNotice ? (
          <div className="ai-recovery-card is-accent" role="status" data-testid="modal-reloaded-notice">
            {reloadNotice}
          </div>
        ) : null}

        {localError ? (
          <div className="onb-field-err" role="alert" data-testid="modal-local-error">
            {localError}
          </div>
        ) : null}

        {mode === 'disable' ? (
          <div className="onb-security-note">
            停用后将停止该项目新建任务与新 Run，从普通研发提单列表隐藏；历史记录与不可变审计只读保留，可随时重新核验启用。
          </div>
        ) : (
          <div className="ai-recovery-card is-danger stack-8" data-testid="withdraw-impact-summary">
            <strong>高风险不可逆操作：即将销毁托管凭据并撤销项目成员访问权</strong>
            <div style={{ fontSize: 13 }}>
              受影响仓库（{detail.repos.length} 个）：
              <span className="mono">{detail.repos.map((r) => r.repo_key).join(', ')}</span>
            </div>
            <div style={{ fontSize: 13 }}>
              受影响成员（{detail.member_bindings.length} 位）：
              <span className="mono">{detail.member_bindings.map((m) => m.actor_id).join(', ') || '无'}</span>
            </div>
            <label className="field">
              <span className="field-label">
                请精确输入项目标识 <strong className="mono">{detail.project_id}</strong> 确认撤出 *
              </span>
              <input
                type="text"
                className="input mono"
                data-testid="withdraw-confirm-id-input"
                placeholder={detail.project_id}
                value={confirmProjectId}
                onChange={(e) => setConfirmProjectId(e.target.value)}
              />
            </label>
          </div>
        )}

        <label className="field">
          <span className="field-label">{mode === 'disable' ? '停用原因 *' : '撤出原因 *'}</span>
          <input
            type="text"
            className="input"
            data-testid="onb-modal-reason-input"
            placeholder={
              mode === 'disable' ? '例如 暂停本阶段模拟试点' : '例如 项目下线撤出并销毁私有托管凭据'
            }
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>

        <div className="modal-actions">
          <button
            type="button"
            className={`btn btn-sm ${mode === 'withdraw' ? 'btn-danger-outline' : 'btn-primary'}`}
            data-testid="onb-modal-submit-btn"
            disabled={busy || connectionLocked}
            onClick={() => void handleSubmit()}
          >
            {busy
              ? '正在提交...'
              : mode === 'disable'
                ? '确认停用项目'
                : `确认撤出 ${detail.project_id} 并清理托管凭据`}
          </button>
          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={handleClose}>
            取消
          </button>
        </div>
      </div>
    </div>
  );
}

export default AdminProjectLifecycleModal;

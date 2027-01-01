import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../api/errors';
import type {
  AdminProjectDetail,
  RotateProjectCredentialsRequest,
} from '../../api/projectOnboardingTypes';
import { parsePositiveInt } from './onboardingHelpers';
import { validateTokenValue } from './onboardingValidators';

export interface AdminProjectRotateModalProps {
  open: boolean;
  detail: AdminProjectDetail | null;
  connectionLocked: boolean;
  busy: boolean;
  onRotate: (
    projectId: string,
    body: RotateProjectCredentialsRequest,
  ) => Promise<AdminProjectDetail>;
  onReloadDetail: (projectId: string) => Promise<AdminProjectDetail | null>;
  onCompleted: (updated: AdminProjectDetail) => void;
  onClose: () => void;
}

interface RepoRotationForm {
  repo_key: string;
  selected: boolean;
  bot_user_id: string;
  delivery_token_id: string;
  observer_bot_id: string;
  observer_token_id: string;
  delivery_token: string;
  observer_token: string;
}

const FOCUSABLE_SEL =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

export function AdminProjectRotateModal({
  open,
  detail,
  connectionLocked,
  busy,
  onRotate,
  onReloadDetail,
  onCompleted,
  onClose,
}: AdminProjectRotateModalProps) {
  const [rotations, setRotations] = useState<RepoRotationForm[]>([]);
  const [reason, setReason] = useState('');
  const [expectedVersion, setExpectedVersion] = useState(1);
  const [localError, setLocalError] = useState<string | null>(null);
  const [apiError, setApiError] = useState<ApiError | null>(null);
  const [reloadNotice, setReloadNotice] = useState<string | null>(null);

  const modalRef = useRef<HTMLDivElement | null>(null);
  const prevFocusRef = useRef<HTMLElement | null>(null);

  const wipeMemory = useCallback(() => {
    setRotations((prev) => prev.map((r) => ({ ...r, delivery_token: '', observer_token: '' })));
    setLocalError(null);
    setApiError(null);
    setReloadNotice(null);
  }, []);

  const handleClose = useCallback(() => {
    wipeMemory();
    onClose();
  }, [onClose, wipeMemory]);

  useEffect(() => {
    if (!open || !detail) return;
    setExpectedVersion(detail.config_version);
    setReason('');
    setLocalError(null);
    setApiError(null);
    setReloadNotice(null);
    setRotations(
      detail.repos.map((r) => ({
        repo_key: r.repo_key,
        selected: detail.repos.length === 1,
        bot_user_id: String(r.bot_user_id),
        delivery_token_id: String(r.delivery_token_id),
        observer_bot_id: String(r.observer_bot_id),
        observer_token_id: String(r.observer_token_id),
        delivery_token: '',
        observer_token: '',
      })),
    );
  }, [open, detail?.project_id]);

  useEffect(() => () => setRotations((prev) => prev.map((r) => ({ ...r, delivery_token: '', observer_token: '' }))), []);

  useEffect(() => {
    if (!open) return;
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
  }, [open, handleClose]);

  if (!open || !detail) return null;

  const updateRow = (idx: number, patch: Partial<RepoRotationForm>) => {
    setRotations((prev) => prev.map((r, i) => (i === idx ? { ...r, ...patch } : r)));
    setLocalError(null);
  };

  const handleSubmit = async () => {
    const selected = rotations.filter((r) => r.selected);
    if (selected.length === 0) {
      setLocalError('请至少勾选 1 个需要轮换双机器人令牌的仓库。');
      return;
    }
    if (!reason.trim()) {
      setLocalError('请填写令牌轮换审计原因。');
      return;
    }
    const payloadRows: RotateProjectCredentialsRequest['rotations'] = [];
    for (const r of selected) {
      const botId = parsePositiveInt(r.bot_user_id);
      const delId = parsePositiveInt(r.delivery_token_id);
      const obsId = parsePositiveInt(r.observer_bot_id);
      const obsTokId = parsePositiveInt(r.observer_token_id);
      if (!botId || !delId || !obsId || !obsTokId || botId === obsId || delId === obsTokId) {
        setLocalError(`${r.repo_key} 的 4 项机器人与令牌 ID 须为互异正整数。`);
        return;
      }
      const dErr = validateTokenValue(r.delivery_token, `${r.repo_key} 新交付令牌`);
      const oErr = validateTokenValue(r.observer_token, `${r.repo_key} 新观察令牌`);
      if (dErr || oErr) {
        setLocalError(dErr ?? oErr);
        return;
      }
      if (r.delivery_token === r.observer_token) {
        setLocalError(`${r.repo_key} 的新交付令牌与新观察令牌严禁相同。`);
        return;
      }
      payloadRows.push({
        repo_key: r.repo_key,
        bot_user_id: botId,
        delivery_token_id: delId,
        observer_bot_id: obsId,
        observer_token_id: obsTokId,
        delivery_token: r.delivery_token,
        observer_token: r.observer_token,
      });
    }
    setLocalError(null);
    setApiError(null);
    try {
      const updated = await onRotate(detail.project_id, {
        expected_config_version: expectedVersion,
        reason: reason.trim(),
        rotations: payloadRows,
      });
      wipeMemory();
      onCompleted(updated);
    } catch (err) {
      if (err instanceof ApiError) {
        setApiError(err);
        if (err.isUnauthorized) wipeMemory();
      } else {
        setLocalError('令牌轮换请求失败，请检查网络连接后重试。');
      }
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
      data-testid="onboarding-modal-rotate"
      onClick={(e) => {
        if (e.target === e.currentTarget) handleClose();
      }}
    >
      <div
        ref={modalRef}
        className="modal-card onb-modal-wide stack-16"
        role="dialog"
        aria-modal="true"
        aria-labelledby="onb-rotate-modal-title"
      >
        <div className="drawer-head" style={{ paddingBottom: 10 }}>
          <div className="stack-6">
            <h2 id="onb-rotate-modal-title" className="section-title">
              轮换双机器人令牌 · {detail.project_id}
            </h2>
            <span className="code-chip mono">expected_config_version: v{expectedVersion}</span>
          </div>
          <button type="button" className="btn btn-subtle btn-sm" data-testid="onb-modal-close-btn" onClick={handleClose}>
            关闭 (Esc)
          </button>
        </div>

        {isStaleConflict ? (
          <div className="ai-recovery-card is-warn stack-8" role="alert" data-testid="modal-stale-conflict-banner">
            <strong>
              配置版本冲突：服务端已更新至 v{apiError.details?.current_config_version ?? '?'}（已保留输入）
            </strong>
            <p className="ai-recovery-body">{apiError.guidance}</p>
            <button type="button" className="btn btn-secondary btn-sm" data-testid="modal-reload-version-btn" onClick={() => void handleReloadVersion()}>
              刷新最新版本号并重试
            </button>
          </div>
        ) : apiError ? (
          <div className="ai-recovery-card is-danger stack-6" role="alert" data-testid="modal-api-error">
            <strong>{apiError.code}：{apiError.userMessage}</strong>
            <p className="ai-recovery-body">{apiError.guidance}</p>
          </div>
        ) : null}

        {reloadNotice ? (
          <div className="ai-recovery-card is-accent" role="status" data-testid="modal-reloaded-notice">
            {reloadNotice}
          </div>
        ) : null}

        {localError ? (
          <div className="onb-field-err" role="alert" data-testid="modal-local-error">{localError}</div>
        ) : null}

        <div className="onb-security-note">
          当前令牌仅显示托管态（<strong>✓ 已托管 · 不可查看</strong>）；轮换成功后原 Step-1 核验将自动失效，请立即复跑只读连通测试。
        </div>

        <div className="stack-12">
          {rotations.map((row, idx) => (
            <div key={row.repo_key} className="onb-subcard stack-10">
              <label className="onb-check-inline">
                <input
                  type="checkbox"
                  data-testid={`rotate-toggle-${row.repo_key}`}
                  checked={row.selected}
                  onChange={(e) => updateRow(idx, { selected: e.target.checked })}
                />
                <strong className="mono">更换 {row.repo_key} 双机器人令牌</strong>
              </label>

              {row.selected ? (
                <div className="onb-grid-2">
                  <label className="field">
                    <span className="field-label">新 bot_user_id *</span>
                    <input type="text" inputMode="numeric" className="input mono" data-testid={`rotate-bot-id-${row.repo_key}`} value={row.bot_user_id} onChange={(e) => updateRow(idx, { bot_user_id: e.target.value })} />
                  </label>
                  <label className="field">
                    <span className="field-label">新 delivery_token_id *</span>
                    <input type="text" inputMode="numeric" className="input mono" data-testid={`rotate-del-tid-${row.repo_key}`} value={row.delivery_token_id} onChange={(e) => updateRow(idx, { delivery_token_id: e.target.value })} />
                  </label>
                  <label className="field onb-span-2">
                    <span className="field-label">新交付机器人令牌（只写不回显）*</span>
                    <input type="password" autoComplete="new-password" spellCheck={false} className="input mono" data-testid={`rotate-del-token-${row.repo_key}`} placeholder="粘贴全新交付令牌（须与旧令牌不同，≥ 16 位）" value={row.delivery_token} onChange={(e) => updateRow(idx, { delivery_token: e.target.value })} />
                  </label>
                  <label className="field">
                    <span className="field-label">新 observer_bot_id *</span>
                    <input type="text" inputMode="numeric" className="input mono" data-testid={`rotate-obs-id-${row.repo_key}`} value={row.observer_bot_id} onChange={(e) => updateRow(idx, { observer_bot_id: e.target.value })} />
                  </label>
                  <label className="field">
                    <span className="field-label">新 observer_token_id *</span>
                    <input type="text" inputMode="numeric" className="input mono" data-testid={`rotate-obs-tid-${row.repo_key}`} value={row.observer_token_id} onChange={(e) => updateRow(idx, { observer_token_id: e.target.value })} />
                  </label>
                  <label className="field onb-span-2">
                    <span className="field-label">新观察机器人令牌（只写不回显）*</span>
                    <input type="password" autoComplete="new-password" spellCheck={false} className="input mono" data-testid={`rotate-obs-token-${row.repo_key}`} placeholder="粘贴全新观察令牌（须与交付令牌及旧令牌不同）" value={row.observer_token} onChange={(e) => updateRow(idx, { observer_token: e.target.value })} />
                  </label>
                </div>
              ) : null}
            </div>
          ))}
        </div>

        <label className="field">
          <span className="field-label">轮换审计原因 *</span>
          <input
            type="text"
            className="input"
            data-testid="onb-modal-reason-input"
            placeholder="例如 按季度安全策略轮换双机器人令牌"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
        </label>

        <div className="modal-actions">
          <button type="button" className="btn btn-primary btn-sm" data-testid="onb-modal-submit-btn" disabled={busy || connectionLocked} onClick={() => void handleSubmit()}>
            {busy ? '正在提交...' : '确认轮换令牌'}
          </button>
          <button type="button" className="btn btn-secondary btn-sm" disabled={busy} onClick={handleClose}>
            取消
          </button>
        </div>
      </div>
    </div>
  );
}

export default AdminProjectRotateModal;

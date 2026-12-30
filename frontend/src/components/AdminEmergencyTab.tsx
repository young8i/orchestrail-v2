import { useEffect, useState } from 'react';
import type { ApiError } from '../api/errors';
import type { ProjectSummary } from '../api/types';
import type { EmergencyHaltRequest, EmergencyHaltStop } from '../api/writeTypes';
import { GuardBanner } from './GuardBanner';

export interface AdminEmergencyTabProps {
  canTriggerHalt: boolean;
  connectionLocked: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  halts: EmergencyHaltStop[];
  projects?: ProjectSummary[];
  defaultProjectId?: string;
  onSubmitHalt: (body: EmergencyHaltRequest) => Promise<void>;
}

export function AdminEmergencyTab({
  canTriggerHalt,
  connectionLocked,
  writeBusy,
  writeError,
  halts,
  projects = [],
  defaultProjectId,
  onSubmitHalt,
}: AdminEmergencyTabProps) {
  const initialProjectScope = defaultProjectId || projects[0]?.project_id || 'mall-core';
  const [modalMode, setModalMode] = useState<'trigger' | 'release' | null>(null);
  const [scopeType, setScopeType] = useState<'PROJECT' | 'GLOBAL'>('PROJECT');
  const [scopeId, setScopeId] = useState(initialProjectScope);
  const [reason, setReason] = useState('');
  const [confirmText, setConfirmText] = useState('');
  const [localErr, setLocalErr] = useState<string | null>(null);

  useEffect(() => {
    if (!modalMode) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setModalMode(null);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [modalMode]);

  if (!canTriggerHalt) {
    return (
      <GuardBanner
        variant="forbidden"
        code="ROLE_FORBIDDEN"
        title="缺少紧急停用治理权限（can_trigger_emergency_halt）"
        description="仅获授 PROJECT_MANAGER 或 PLATFORM_ADMIN 角色可查看与触发项目级/跨项目紧急停用；内部停用配置已隐藏。"
      />
    );
  }

  const expectedConfirmToken = scopeType === 'GLOBAL' ? 'GLOBAL' : scopeId.trim();
  const isConfirmMatched =
    expectedConfirmToken.length > 0 && confirmText.trim() === expectedConfirmToken;

  const openTriggerModal = () => {
    setScopeType('PROJECT');
    setScopeId(initialProjectScope);
    setReason('');
    setConfirmText('');
    setLocalErr(null);
    setModalMode('trigger');
  };

  const openReleaseModal = (halt: EmergencyHaltStop) => {
    setScopeType(halt.scope_type === 'GLOBAL' ? 'GLOBAL' : 'PROJECT');
    setScopeId(halt.scope_id);
    setReason('');
    setConfirmText('');
    setLocalErr(null);
    setModalMode('release');
  };

  const handleConfirm = async () => {
    if (!reason.trim()) {
      setLocalErr('请填写停用/解除原因以便审计留痕。');
      return;
    }
    if (!isConfirmMatched) {
      setLocalErr(`请输入 ${expectedConfirmToken} 完成二次确认。`);
      return;
    }
    setLocalErr(null);
    await onSubmitHalt({
      scope_type: scopeType,
      scope_id: expectedConfirmToken,
      active: modalMode === 'trigger',
      reason: reason.trim(),
    });
    setModalMode(null);
  };

  return (
    <div className="stack-16" data-testid="admin-emergency-panel">
      {writeError ? (
        <GuardBanner
          variant={writeError.isReadOnlyBlocked ? 'readonly' : 'error'}
          code={`${writeError.status || 'NET'} · ${writeError.code}`}
          title={writeError.userMessage}
          description={writeError.guidance}
          testId="admin-emergency-error-banner"
        />
      ) : null}

      <div className="focus-panel bar-danger stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <div>
            <h2 className="section-title">紧急停用治理（项目级 / 跨项目）</h2>
            <p style={{ margin: '4px 0 0', fontSize: 13, color: 'var(--text-secondary)' }}>
              触发后立即阻断受影响范围的新准入与写操作，<strong>绝不改写任务已冻结检查规则</strong>；治理角色不可代办他人任务。
            </p>
          </div>
          <button
            type="button"
            className="btn btn-danger-outline btn-sm"
            disabled={connectionLocked || writeBusy}
            data-testid="open-emergency-halt-modal-btn"
            onClick={openTriggerModal}
          >
            触发紧急停用
          </button>
        </div>

        {halts.length === 0 ? (
          <div className="empty-state">当前无生效中的紧急停用记录。</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>范围</th>
                  <th>状态</th>
                  <th>原因</th>
                  <th>时间</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {halts.map((halt) => (
                  <tr key={`${halt.scope_type}-${halt.scope_id}`} data-halt-row={halt.scope_id}>
                    <td className="mono">
                      <strong>
                        {halt.scope_type}:{halt.scope_id}
                      </strong>
                    </td>
                    <td>
                      <span className="badge badge-danger">停用生效中</span>
                    </td>
                    <td>
                      {halt.reason}
                      <span className="mono" style={{ marginLeft: 8, fontSize: 12, color: 'var(--text-muted)' }}>
                        by {halt.actor_id}
                      </span>
                    </td>
                    <td className="mono">{halt.updated_at}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        disabled={connectionLocked || writeBusy}
                        data-testid={`release-halt-${halt.scope_id}`}
                        onClick={() => openReleaseModal(halt)}
                      >
                        解除停用
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {modalMode ? (
        <div
          className="modal-backdrop"
          role="presentation"
          data-testid="emergency-halt-confirm-modal"
          onClick={(e) => {
            if (e.target === e.currentTarget) setModalMode(null);
          }}
        >
          <div
            className="modal-card stack-16"
            role="dialog"
            aria-modal="true"
            aria-labelledby="emergency-modal-title"
          >
            <h2 id="emergency-modal-title" className="section-title">
              {modalMode === 'trigger'
                ? '二次确认：触发紧急停用'
                : `二次确认：解除紧急停用（${scopeId}）`}
            </h2>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              {modalMode === 'trigger'
                ? '此高风险操作立即生效，将阻断范围内任务推进（但不改写已冻结检查规则）。'
                : '解除停用后将留据并通知受影响任务本人复核继续，不会自动启动任何任务。'}
            </p>

            {modalMode === 'trigger' ? (
              <div className="form-row-2">
                <div className="stack-8">
                  <label htmlFor="halt-scope-type" className="field-label">
                    停用范围
                  </label>
                  <select
                    id="halt-scope-type"
                    className="input"
                    data-testid="halt-scope-type"
                    value={scopeType}
                    onChange={(e) => {
                      const next = e.target.value as 'PROJECT' | 'GLOBAL';
                      setScopeType(next);
                      setScopeId(next === 'GLOBAL' ? 'GLOBAL' : initialProjectScope);
                      setConfirmText('');
                    }}
                  >
                    <option value="PROJECT">项目级（PROJECT）</option>
                    <option value="GLOBAL">跨项目全局（GLOBAL）</option>
                  </select>
                </div>
                <div className="stack-8">
                  <label htmlFor="halt-scope-id" className="field-label">
                    目标项目 ID / 范围标识
                  </label>
                  <input
                    id="halt-scope-id"
                    list="admin-emergency-projects-list"
                    className="input mono"
                    data-testid="halt-scope-id"
                    disabled={scopeType === 'GLOBAL'}
                    value={scopeType === 'GLOBAL' ? 'GLOBAL' : scopeId}
                    onChange={(e) => setScopeId(e.target.value)}
                  />
                  {projects.length > 0 ? (
                    <datalist id="admin-emergency-projects-list">
                      {projects.map((p) => (
                        <option key={p.project_id} value={p.project_id}>
                          {p.name}
                        </option>
                      ))}
                    </datalist>
                  ) : null}
                </div>
              </div>
            ) : null}

            <div className="stack-8">
              <label htmlFor="halt-reason" className="field-label">
                操作原因（必填）
              </label>
              <textarea
                id="halt-reason"
                className="input"
                rows={2}
                data-testid="halt-reason-input"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="填写触发或解除紧急停用的事实说明"
              />
            </div>

            <div className="stack-8">
              <label htmlFor="halt-confirm-text" className="field-label">
                手动输入 <span className="code-chip">{expectedConfirmToken}</span> 完成二次确认
              </label>
              <input
                id="halt-confirm-text"
                className="input mono"
                data-testid="halt-confirm-text-input"
                value={confirmText}
                onChange={(e) => setConfirmText(e.target.value)}
                placeholder={`输入 ${expectedConfirmToken}`}
              />
            </div>

            {localErr ? <div className="field-error">{localErr}</div> : null}

            <div className="modal-actions">
              <button
                type="button"
                className="btn btn-danger-outline btn-sm"
                disabled={connectionLocked || writeBusy || !isConfirmMatched || !reason.trim()}
                data-testid="confirm-emergency-halt-btn"
                onClick={() => void handleConfirm()}
              >
                {writeBusy
                  ? '正在提交...'
                  : modalMode === 'trigger'
                    ? `确认触发紧急停用（${expectedConfirmToken}）`
                    : `确认解除停用（${expectedConfirmToken}）`}
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setModalMode(null)}
              >
                取消
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

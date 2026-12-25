import { useEffect, useMemo, useState } from 'react';
import type { ApiError } from '../api/errors';
import type { ProjectCheckItem } from '../api/types';
import type { OptionalCheckSetting, UpdatePolicyPackRequest } from '../api/writeTypes';
import { GuardBanner } from './GuardBanner';
import { LockIcon } from './Icons';

export interface ProjectPolicyEditorProps {
  projectId: string;
  policyVersion: string;
  checks: ProjectCheckItem[];
  canManagePolicy: boolean;
  connectionLocked: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onPublishPolicy: (body: UpdatePolicyPackRequest) => Promise<void>;
}

const DEFAULT_MANDATORY_CHECKS: ProjectCheckItem[] = [
  { key: 'automated_test', name: '自动化测试（Ego 浏览器与核心回归）', kind: 'MANDATORY', enabled: true },
  { key: 'independent_review', name: '独立只读 Agent 代码审查', kind: 'MANDATORY', enabled: true },
  { key: 'sanitization_guard', name: '证据自动脱敏与敏感原件物理隔离', kind: 'MANDATORY', enabled: true },
  { key: 'owner_gate_confirm', name: '本人预确认与交付强绑定闸门', kind: 'MANDATORY', enabled: true },
];

export function ProjectPolicyEditor({
  projectId,
  policyVersion,
  checks,
  canManagePolicy,
  connectionLocked,
  writeBusy,
  writeError,
  onPublishPolicy,
}: ProjectPolicyEditorProps) {
  const mandatoryChecks = useMemo(() => {
    const fromServer = checks.filter((c) => c.kind === 'MANDATORY');
    return fromServer.length > 0 ? fromServer : DEFAULT_MANDATORY_CHECKS;
  }, [checks]);

  const optionalChecks = useMemo(
    () =>
      checks
        .filter((c) => c.kind !== 'MANDATORY')
        .map((c, idx) => ({
          ...c,
          key: c.key ?? `opt_${idx}_${c.name}`,
        })),
    [checks],
  );

  const [draftState, setDraftState] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(optionalChecks.map((c) => [c.key, c.enabled])),
  );
  const [changeReason, setChangeReason] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    setDraftState(Object.fromEntries(optionalChecks.map((c) => [c.key, c.enabled])));
  }, [optionalChecks]);

  const isDirty = optionalChecks.some((c) => draftState[c.key] !== c.enabled);

  const handleToggleOptional = (key: string) => {
    if (!canManagePolicy || connectionLocked) return;
    setDraftState((prev) => ({ ...prev, [key]: !prev[key] }));
    setLocalError(null);
  };

  const handlePublish = async () => {
    setLocalError(null);
    if (!changeReason.trim()) {
      setLocalError('发布新规则版本前必须填写变更原因说明。');
      return;
    }
    const optionalPayload: OptionalCheckSetting[] = optionalChecks.map((c) => ({
      key: c.key,
      enabled: Boolean(draftState[c.key]),
    }));
    await onPublishPolicy({
      optional_checks: optionalPayload,
      change_reason: changeReason.trim(),
    });
    setChangeReason('');
  };

  return (
    <div className="stack-24" data-testid="project-policy-editor">
      {writeError ? (
        <GuardBanner
          variant={writeError.isReadOnlyBlocked ? 'readonly' : 'error'}
          code={`${writeError.status || 'NET'} · ${writeError.code}`}
          title={writeError.userMessage}
          description={writeError.guidance}
          testId="policy-error-banner"
        />
      ) : null}

      <section className="flat-section stack-12" aria-label="平台必做检查">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            平台必做检查（<span className="mono">{mandatoryChecks.length}</span> 项 · 已锁定）
          </h2>
          <span className="badge badge-neutral">
            <LockIcon size={12} /> 平台强制门禁，不可关闭
          </span>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>必做检查项</th>
                <th>锁定说明</th>
                <th>开关状态</th>
              </tr>
            </thead>
            <tbody>
              {mandatoryChecks.map((chk) => {
                const key = chk.key ?? chk.name;
                return (
                  <tr key={key} data-mandatory-check={key}>
                    <td>
                      <strong>{chk.name}</strong>
                    </td>
                    <td style={{ color: 'var(--text-secondary)' }}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                        <LockIcon size={12} /> 平台必做，不可关闭（编译期硬拦截削弱）
                      </span>
                    </td>
                    <td>
                      <label className="switch-label locked">
                        <input
                          type="checkbox"
                          checked
                          disabled
                          aria-disabled="true"
                          data-testid={`mandatory-switch-${key}`}
                        />
                        <span className="st-ok">已锁定开启</span>
                      </label>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      <section className="flat-section stack-12" aria-label="项目可选自动检查">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">项目可选自动检查（按 capabilities 驱动）</h2>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            {canManagePolicy
              ? `具备配置权限（PROJECT_POLICY_ADMIN） · 目标项目 ${projectId}`
              : '当前为只读视图 · 仅 PROJECT_POLICY_ADMIN 可调整可选检查'}
          </span>
        </div>

        {optionalChecks.length === 0 ? (
          <div className="empty-state">该项目当前未配置可选自动检查项。</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>可选检查项</th>
                  <th>规则标识</th>
                  <th>启用状态</th>
                </tr>
              </thead>
              <tbody>
                {optionalChecks.map((chk) => {
                  const enabled = Boolean(draftState[chk.key]);
                  return (
                    <tr key={chk.key} data-optional-check={chk.key}>
                      <td>
                        <strong>{chk.name}</strong>
                        {chk.description ? (
                          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                            {chk.description}
                          </div>
                        ) : null}
                      </td>
                      <td className="mono">{chk.key}</td>
                      <td>
                        {canManagePolicy ? (
                          <label className="switch-label">
                            <input
                              type="checkbox"
                              checked={enabled}
                              disabled={connectionLocked || writeBusy}
                              data-testid={`optional-switch-${chk.key}`}
                              onChange={() => handleToggleOptional(chk.key)}
                            />
                            <span className={enabled ? 'st-ok' : 'st-muted'}>
                              {enabled ? '已启用' : '已关闭'}
                            </span>
                          </label>
                        ) : (
                          <span className={chk.enabled ? 'st-ok' : 'st-muted'}>
                            {chk.enabled ? '✓ 已启用' : '停用'}
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {canManagePolicy && isDirty ? (
          <div className="focus-panel bar-accent stack-12" data-testid="policy-save-bar">
            <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
              <strong>规则冻结边界：</strong>
              新规则仅对尚未首次进入规划的任务生效，已进入规划的任务沿用已冻结版本（
              <span className="mono">{policyVersion}</span>）。
            </div>
            <div className="stack-8">
              <label htmlFor="policy-change-reason" className="field-label">
                规则变更原因（必填）
              </label>
              <input
                id="policy-change-reason"
                className={`input ${localError ? 'input-error' : ''}`}
                aria-invalid={Boolean(localError)}
                data-testid="policy-change-reason-input"
                value={changeReason}
                onChange={(e) => setChangeReason(e.target.value)}
                placeholder="例如：大促前启用安全静态扫描规则"
              />
              {localError ? <div className="field-error">{localError}</div> : null}
            </div>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled={connectionLocked || writeBusy}
                data-testid="publish-policy-btn"
                onClick={() => void handlePublish()}
              >
                {writeBusy ? '正在发布...' : '发布新规则版本'}
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setDraftState(Object.fromEntries(optionalChecks.map((c) => [c.key, c.enabled])));
                  setChangeReason('');
                  setLocalError(null);
                }}
              >
                撤销未保存修改
              </button>
            </div>
          </div>
        ) : null}
      </section>
    </div>
  );
}

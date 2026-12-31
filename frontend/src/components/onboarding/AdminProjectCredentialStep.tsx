import { useEffect, useState } from 'react';
import type {
  AdminAvailableMember,
  OnboardingMemberRole,
} from '../../api/projectOnboardingTypes';
import type {
  WizardDraftState,
  WizardMemberDraft,
  WizardRepoDraft,
} from './onboardingHelpers';
import { validateTokenValue } from './onboardingValidators';

export interface AdminProjectCredentialStepProps {
  mode: 'create' | 'edit';
  draft: WizardDraftState;
  availableMembers: AdminAvailableMember[];
  onChange: (updater: (prev: WizardDraftState) => WizardDraftState) => void;
  onRequestRotate?: () => void;
}

export function AdminProjectCredentialStep({
  mode,
  draft,
  availableMembers,
  onChange,
  onRequestRotate,
}: AdminProjectCredentialStepProps) {
  const [revealField, setRevealField] = useState<string | null>(null);
  useEffect(() => () => setRevealField(null), []);

  const updateRepo = (idx: number, patch: Partial<WizardRepoDraft>) => {
    onChange((prev) => ({ ...prev, repos: prev.repos.map((r, i) => (i === idx ? { ...r, ...patch } : r)) }));
  };

  const modifiableKeys = draft.repos.filter((r) => r.repo_role === 'MODIFIABLE').map((r) => r.repo_key);

  const addMember = () => {
    const used = new Set(draft.member_bindings.map((m) => m.actor_id));
    const nextCandidate = availableMembers.find((m) => !used.has(m.actor_id));
    const defaultRole: OnboardingMemberRole = nextCandidate?.eligible_roles[0] ?? 'DEVELOPER';
    onChange((prev) => ({
      ...prev,
      member_bindings: [
        ...prev.member_bindings,
        {
          actor_id: nextCandidate?.actor_id ?? '',
          gitlab_user_id: '',
          project_role: defaultRole,
          rights: {
            write_repos: defaultRole === 'DEVELOPER' ? [...modifiableKeys] : [],
            deliver_repos: defaultRole === 'DEVELOPER' ? [...modifiableKeys] : [],
            accept_repos: defaultRole === 'DEVELOPER' ? [...modifiableKeys] : [],
          },
        },
      ],
    }));
  };

  const updateMember = (idx: number, patch: Partial<WizardMemberDraft>) => {
    onChange((prev) => ({ ...prev, member_bindings: prev.member_bindings.map((m, i) => (i === idx ? { ...m, ...patch } : m)) }));
  };

  const toggleMemberRight = (
    idx: number,
    rightKey: 'write_repos' | 'deliver_repos' | 'accept_repos',
    repoKey: string,
  ) => {
    onChange((prev) => ({
      ...prev,
      member_bindings: prev.member_bindings.map((m, i) => {
        if (i !== idx) return m;
        const list = m.rights[rightKey];
        const nextList = list.includes(repoKey) ? list.filter((k) => k !== repoKey) : [...list, repoKey];
        return { ...m, rights: { ...m.rights, [rightKey]: nextList } };
      }),
    }));
  };

  const removeMember = (idx: number) => {
    onChange((prev) => ({ ...prev, member_bindings: prev.member_bindings.filter((_, i) => i !== idx) }));
  };

  return (
    <div className="stack-16" data-testid="wizard-step-2">
      <div className="onb-security-note" role="status">
        <strong>只写不回显安全声明：</strong>
        令牌经 HTTPS 一次性写入服务端受控私密托管层，数据库不存明文，保存后永不回显；关闭或提交抽屉后立即清零内存态。
      </div>

      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">1. 双机器人最小权限凭据（按仓隔离）</h3>
          {mode === 'edit' && onRequestRotate ? (
            <button type="button" className="btn btn-secondary btn-sm" data-testid="step2-goto-rotate-btn" onClick={onRequestRotate}>
              去轮换令牌
            </button>
          ) : null}
        </div>

        <div className="stack-12">
          {draft.repos.map((repo, idx) => {
            const delKey = `del-${idx}`;
            const obsKey = `obs-${idx}`;
            const delErr = mode === 'create' && repo.delivery_token ? validateTokenValue(repo.delivery_token, '交付令牌') : null;
            const obsErr = mode === 'create' && repo.observer_token ? validateTokenValue(repo.observer_token, '观察令牌') : null;
            const sameTokenErr =
              mode === 'create' && repo.delivery_token && repo.observer_token && repo.delivery_token === repo.observer_token
                ? '交付令牌与观察令牌严禁相同。'
                : null;

            return (
              <div key={idx} className="onb-subcard stack-10" data-testid={`cred-repo-card-${idx}`}>
                <div className="section-bar" style={{ marginBottom: 0 }}>
                  <strong className="mono">{repo.repo_key || `仓库 #${idx + 1}`}</strong>
                  {mode === 'edit' ? (
                    <span
                      className={`badge ${repo.delivery_configured && repo.observer_configured ? 'badge-ok' : 'badge-neutral'}`}
                      data-testid={`cred-hosted-badge-${idx}`}
                    >
                      {repo.delivery_configured && repo.observer_configured ? '✓ 已配置，留空保持不变（零回显）' : '○ 待配置双令牌'}
                    </span>
                  ) : (
                    <span className="code-chip">Developer(交付) + Maintainer(观察)</span>
                  )}
                </div>

                {mode === 'edit' ? (
                  <div className="onb-hint" data-testid={`cred-edit-readonly-note-${idx}`}>
                    当前处于配置编辑态：双机器人令牌已安全托管且绝不回显，本次保存不会覆盖已有令牌。如需更换，请点击上方「去轮换令牌」。
                  </div>
                ) : (
                  <div className="onb-grid-2">
                    <label className="field">
                      <span className="field-label">交付机器人用户 ID（bot_user_id）*</span>
                      <input type="text" inputMode="numeric" className="input mono" data-testid={`bot-user-id-input-${idx}`} placeholder="108" value={repo.bot_user_id} onChange={(e) => updateRepo(idx, { bot_user_id: e.target.value })} />
                    </label>
                    <label className="field">
                      <span className="field-label">交付令牌数字 ID（delivery_token_id）*</span>
                      <input type="text" inputMode="numeric" className="input mono" data-testid={`delivery-token-id-input-${idx}`} placeholder="501" value={repo.delivery_token_id} onChange={(e) => updateRepo(idx, { delivery_token_id: e.target.value })} />
                    </label>
                    <label className="field onb-span-2">
                      <span className="field-label">交付机器人只写令牌（Developer · api+write_repository）*</span>
                      <div className="onb-secret-row">
                        <input
                          type={revealField === delKey ? 'text' : 'password'}
                          autoComplete="new-password"
                          spellCheck={false}
                          className="input mono"
                          data-testid={`delivery-token-input-${idx}`}
                          placeholder="仅写一次，长度 ≥ 16，保存后永不回显"
                          value={repo.delivery_token}
                          onBlur={() => setRevealField((cur) => (cur === delKey ? null : cur))}
                          onChange={(e) => updateRepo(idx, { delivery_token: e.target.value })}
                        />
                        <button type="button" className="btn btn-secondary btn-sm" onMouseDown={(e) => e.preventDefault()} onClick={() => setRevealField((cur) => (cur === delKey ? null : delKey))}>
                          {revealField === delKey ? '隐藏' : '临时查看'}
                        </button>
                      </div>
                      {delErr ? <span className="onb-field-err" role="alert">{delErr}</span> : null}
                    </label>

                    <label className="field">
                      <span className="field-label">观察机器人用户 ID（observer_bot_id）*</span>
                      <input type="text" inputMode="numeric" className="input mono" data-testid={`observer-bot-id-input-${idx}`} placeholder="109" value={repo.observer_bot_id} onChange={(e) => updateRepo(idx, { observer_bot_id: e.target.value })} />
                    </label>
                    <label className="field">
                      <span className="field-label">观察令牌数字 ID（observer_token_id）*</span>
                      <input type="text" inputMode="numeric" className="input mono" data-testid={`observer-token-id-input-${idx}`} placeholder="502" value={repo.observer_token_id} onChange={(e) => updateRepo(idx, { observer_token_id: e.target.value })} />
                    </label>
                    <label className="field onb-span-2">
                      <span className="field-label">观察机器人只写令牌（Maintainer · read_api）*</span>
                      <div className="onb-secret-row">
                        <input
                          type={revealField === obsKey ? 'text' : 'password'}
                          autoComplete="new-password"
                          spellCheck={false}
                          className="input mono"
                          data-testid={`observer-token-input-${idx}`}
                          placeholder="仅写一次，长度 ≥ 16，须与交付令牌不同"
                          value={repo.observer_token}
                          onBlur={() => setRevealField((cur) => (cur === obsKey ? null : cur))}
                          onChange={(e) => updateRepo(idx, { observer_token: e.target.value })}
                        />
                        <button type="button" className="btn btn-secondary btn-sm" onMouseDown={(e) => e.preventDefault()} onClick={() => setRevealField((cur) => (cur === obsKey ? null : obsKey))}>
                          {revealField === obsKey ? '隐藏' : '临时查看'}
                        </button>
                      </div>
                      {obsErr ? <span className="onb-field-err" role="alert">{obsErr}</span> : null}
                      {sameTokenErr ? <span className="onb-field-err" role="alert" data-testid={`same-token-err-${idx}`}>{sameTokenErr}</span> : null}
                    </label>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>

      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">2. 实名成员绑定（member_bindings）</h3>
          <button type="button" className="btn btn-secondary btn-sm" data-testid="wizard-add-member-btn" onClick={addMember}>
            + 添加实名成员
          </button>
        </div>

        {draft.member_bindings.length === 0 ? (
          <div className="empty-state">请至少添加 1 位已预置 OIDC 身份的实名成员（禁止演示账号）。</div>
        ) : (
          <div className="stack-10">
            {draft.member_bindings.map((m, idx) => (
              <div key={idx} className="onb-subcard stack-10" data-testid={`member-row-${idx}`}>
                <div className="onb-grid-3">
                  <label className="field">
                    <span className="field-label">实名账号（actor_id）*</span>
                    {availableMembers.length > 0 ? (
                      <select className="select" data-testid={`member-actor-select-${idx}`} value={m.actor_id} onChange={(e) => updateMember(idx, { actor_id: e.target.value })}>
                        <option value="">请选择已预置实名账号</option>
                        {availableMembers.map((am) => (
                          <option key={am.actor_id} value={am.actor_id}>
                            {am.name} ({am.actor_id}{am.dept ? ` · ${am.dept}` : ''})
                          </option>
                        ))}
                        {m.actor_id && !availableMembers.some((am) => am.actor_id === m.actor_id) ? (
                          <option value={m.actor_id}>{m.actor_id}</option>
                        ) : null}
                      </select>
                    ) : (
                      <input type="text" className="input mono" data-testid={`member-actor-select-${idx}`} placeholder="chen-dev" value={m.actor_id} onChange={(e) => updateMember(idx, { actor_id: e.target.value })} />
                    )}
                  </label>
                  <label className="field">
                    <span className="field-label">项目角色 *</span>
                    <select className="select" data-testid={`member-role-select-${idx}`} value={m.project_role} onChange={(e) => updateMember(idx, { project_role: e.target.value as OnboardingMemberRole })}>
                      <option value="DEVELOPER">DEVELOPER（研发负责人）</option>
                      <option value="INDEPENDENT_SECURITY">INDEPENDENT_SECURITY（独立安全员）</option>
                    </select>
                  </label>
                  <label className="field">
                    <span className="field-label">GitLab 用户数字 ID{m.project_role === 'DEVELOPER' ? ' *' : ''}</span>
                    <input type="text" inputMode="numeric" className="input mono" data-testid={`member-gitlab-id-input-${idx}`} placeholder="77" value={m.gitlab_user_id} onChange={(e) => updateMember(idx, { gitlab_user_id: e.target.value })} />
                  </label>
                </div>

                {m.project_role === 'DEVELOPER' && modifiableKeys.length > 0 ? (
                  <div className="onb-rights-row">
                    {modifiableKeys.map((rk) => (
                      <div key={rk} className="onb-right-group">
                        <span className="code-chip mono">{rk}</span>
                        {(['write_repos', 'deliver_repos', 'accept_repos'] as const).map((rightKey) => (
                          <label key={rightKey} className="onb-check-inline">
                            <input type="checkbox" checked={m.rights[rightKey].includes(rk)} onChange={() => toggleMemberRight(idx, rightKey, rk)} />
                            <span>{rightKey === 'write_repos' ? '写权' : rightKey === 'deliver_repos' ? '交付' : '验收'}</span>
                          </label>
                        ))}
                      </div>
                    ))}
                  </div>
                ) : null}

                <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
                  <button type="button" className="btn btn-danger-outline btn-sm" data-testid={`remove-member-btn-${idx}`} onClick={() => removeMember(idx)}>
                    移除成员
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

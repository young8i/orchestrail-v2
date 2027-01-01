import { useState } from 'react';
import type { AdminAvailableNode } from '../../api/projectOnboardingTypes';
import type { GitTransportPolicy, RepoRole } from '../../api/types';
import type { WizardDraftState, WizardRepoDraft } from './onboardingHelpers';
import { canRemoveRepo, newRepoDraft, removeRepoDraft, requiredSteps } from './onboardingEdits';
import { validateOriginInput, validateProjectId } from './onboardingValidators';

export interface AdminProjectRepoStepProps {
  mode: 'create' | 'edit';
  draft: WizardDraftState;
  allowedIntranetOrigins: string[];
  availableNodes: AdminAvailableNode[];
  onChange: (updater: (prev: WizardDraftState) => WizardDraftState) => void;
}

export function AdminProjectRepoStep({
  mode,
  draft,
  allowedIntranetOrigins,
  availableNodes,
  onChange,
}: AdminProjectRepoStepProps) {
  const [pendingRemoval, setPendingRemoval] = useState<string | null>(null);
  const editing = mode === 'edit';
  const idErr = mode === 'create' && draft.project_id ? validateProjectId(draft.project_id) : null;
  const originErr = draft.origin
    ? validateOriginInput(
        draft.transport_policy,
        draft.origin,
        allowedIntranetOrigins,
        draft.confirm_intranet_http_risk,
        draft.ca_bundle_pem,
      )
    : null;

  const setPolicy = (policy: GitTransportPolicy) => {
    if (draft.ca_bundle_configured && policy === 'CONTROLLED_INTRANET_HTTP') return;
    onChange((prev) => ({
      ...prev,
      transport_policy: policy,
      confirm_intranet_http_risk: policy === 'CONTROLLED_INTRANET_HTTP' ? prev.confirm_intranet_http_risk : false,
      ca_bundle_pem: policy === 'CONTROLLED_INTRANET_HTTP' ? '' : prev.ca_bundle_pem,
    }));
  };

  const updateRepo = (idx: number, patch: Partial<WizardRepoDraft>) => {
    if (editing && patch.repo_key !== undefined) return;
    onChange((prev) => {
      const oldKey = prev.repos[idx]?.repo_key;
      const nextRepos = prev.repos.map((r, i) => (i === idx ? { ...r, ...patch } : r));
      if (patch.repo_role === 'MODIFIABLE' && oldKey && !prev.steps.some((s) => s.repo_key === oldKey)) {
        return { ...prev, repos: nextRepos, steps: [...prev.steps, ...requiredSteps(oldKey)] };
      }
      if (patch.repo_key === undefined || oldKey === undefined || patch.repo_key === oldKey) {
        return { ...prev, repos: nextRepos };
      }
      const newKey = patch.repo_key;
      return {
        ...prev,
        repos: nextRepos,
        steps: prev.steps.map((s) => (s.repo_key === oldKey ? { ...s, repo_key: newKey } : s)),
        member_bindings: prev.member_bindings.map((m) => ({
          ...m,
          rights: {
            write_repos: m.rights.write_repos.map((k) => (k === oldKey ? newKey : k)),
            deliver_repos: m.rights.deliver_repos.map((k) => (k === oldKey ? newKey : k)),
            accept_repos: m.rights.accept_repos.map((k) => (k === oldKey ? newKey : k)),
          },
        })),
      };
    });
  };

  const addRepo = () => {
    if (editing) return;
    onChange((prev) => {
      if (prev.repos.length >= 16) return prev;
      let suffix = prev.repos.length + 1;
      while (prev.repos.some((r) => r.repo_key.toLowerCase() === `repo_${suffix}`)) suffix++;
      const nextKey = `repo_${suffix}`;
      const defaultNode = availableNodes[0]?.node_id ?? 'mn01-node-01';
      return {
        ...prev,
        repos: [...prev.repos, newRepoDraft(nextKey, defaultNode)],
        steps: [...prev.steps, ...requiredSteps(nextKey)],
      };
    });
  };

  const removeRepo = (idx: number) => {
    setPendingRemoval(null);
    onChange((prev) => removeRepoDraft(prev, idx, editing, pendingRemoval));
  };

  return (
    <div className="stack-16" data-testid="wizard-step-1">
      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">1. 项目基本信息</h3>
          <span className="badge badge-sim">默认锁定 SIMULATION · 0 远端写入</span>
        </div>

        <div className="onb-grid-2">
          <label className="field">
            <span className="field-label">项目标识（project_id）*</span>
            <input
              type="text"
              className="input mono"
              data-testid="wizard-project-id-input"
              placeholder="例如 hospital-case-management"
              disabled={mode === 'edit'}
              value={draft.project_id}
              onChange={(e) => onChange((p) => ({ ...p, project_id: e.target.value }))}
            />
            {idErr ? <span className="onb-field-err" role="alert" data-testid="wizard-project-id-err">{idErr}</span> : null}
          </label>
          <label className="field">
            <span className="field-label">项目显示名称 *</span>
            <input
              type="text"
              className="input"
              data-testid="wizard-project-name-input"
              placeholder="例如 医院病历管理系统"
              value={draft.name}
              onChange={(e) => onChange((p) => ({ ...p, name: e.target.value }))}
            />
          </label>
          <label className="field">
            <span className="field-label">策略版本（policy_version）*</span>
            <input
              type="text"
              className="input mono"
              data-testid="wizard-policy-version-input"
              value={draft.policy_version}
              onChange={(e) => onChange((p) => ({ ...p, policy_version: e.target.value }))}
            />
          </label>
          <label className="field">
            <span className="field-label">变更审计原因 *</span>
            <input
              type="text"
              className="input"
              data-testid="wizard-change-reason-input"
              placeholder="例如 接入医院病历单仓 SIMULATION 试点"
              value={draft.change_reason}
              onChange={(e) => onChange((p) => ({ ...p, change_reason: e.target.value }))}
            />
          </label>
        </div>
      </div>

      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">2. GitLab 传输安全策略</h3>
          <span className="code-chip mono">禁跳转 · 禁代理 · SSRF 围栏</span>
        </div>

        <div className="onb-radio-row" role="radiogroup" aria-label="传输安全策略">
          <label className={`onb-radio-card ${draft.transport_policy === 'HTTPS_STRICT' ? 'active' : ''}`}>
            <input
              type="radio"
              name="transport-policy"
              data-testid="policy-https-radio"
              checked={draft.transport_policy === 'HTTPS_STRICT'}
              onChange={() => setPolicy('HTTPS_STRICT')}
            />
            <div>
              <strong>HTTPS_STRICT（默认推荐）</strong>
              <div className="onb-hint">严格校验证书，硬拒回环与链路本地 SSRF</div>
            </div>
          </label>
          <label className={`onb-radio-card ${draft.transport_policy === 'CONTROLLED_INTRANET_HTTP' ? 'active' : ''}`}>
            <input
              type="radio"
              name="transport-policy"
              data-testid="policy-intranet-http-radio"
              disabled={draft.ca_bundle_configured}
              checked={draft.transport_policy === 'CONTROLLED_INTRANET_HTTP'}
              onChange={() => setPolicy('CONTROLLED_INTRANET_HTTP')}
            />
            <div>
              <strong>CONTROLLED_INTRANET_HTTP（受控内网 HTTP）</strong>
              <div className="onb-hint">仅限 RFC1918 私网 IPv4 + 显式端口，四把硬锁</div>
            </div>
          </label>
        </div>

        <label className="field">
          <span className="field-label">GitLab 远端原点（origin）*</span>
          <input
            type="text"
            className="input mono"
            data-testid="wizard-origin-input"
            placeholder={
              draft.transport_policy === 'CONTROLLED_INTRANET_HTTP'
                ? 'http://10.67.76.72:8888'
                : 'https://gitlab.corp.internal'
            }
            value={draft.origin}
            onChange={(e) => onChange((p) => ({ ...p, origin: e.target.value }))}
          />
          {originErr ? (
            <span className="onb-field-err" role="alert" data-testid="wizard-origin-err">{originErr}</span>
          ) : (
            <span className="onb-hint">
              {draft.transport_policy === 'CONTROLLED_INTRANET_HTTP'
                ? '支持自由填写任意合法 RFC1918 私网 IPv4（10.x / 172.16-31.x / 192.168.x）加显式端口（1..65535）。'
                : '仅填写协议与主机（含可选端口），勿附带仓库路径或令牌。'}
            </span>
          )}
        </label>

        {draft.transport_policy === 'CONTROLLED_INTRANET_HTTP' && allowedIntranetOrigins.length > 0 ? (
          <div className="onb-allowlist-box stack-6" data-testid="intranet-allowlist-chips">
            <span className="onb-hint">运维已配置附加收紧围栏（点击快捷填入限定原点）：</span>
            <div className="onb-chip-row">
              {allowedIntranetOrigins.map((orig) => (
                <button
                  key={orig}
                  type="button"
                  className={`btn btn-sm mono ${draft.origin.trim() === orig ? 'btn-primary' : 'btn-secondary'}`}
                  data-testid={`allowlist-chip-${orig}`}
                  onClick={() => onChange((p) => ({ ...p, origin: orig }))}
                >
                  {orig}
                </button>
              ))}
            </div>
          </div>
        ) : null}

        {draft.transport_policy === 'CONTROLLED_INTRANET_HTTP' ? (
          <label className="onb-warn-check" data-testid="intranet-risk-confirm-box">
            <input
              type="checkbox"
              data-testid="wizard-confirm-http-risk-checkbox"
              checked={draft.confirm_intranet_http_risk}
              onChange={(e) => onChange((p) => ({ ...p, confirm_intranet_http_risk: e.target.checked }))}
            />
            <span>
              我已知晓内网明文 HTTP 风险，确认仅限精确 RFC1918 私网 IPv4:port、禁跳转、禁代理且默认 SIMULATION 零远端写入。
            </span>
          </label>
        ) : (
          <details className="onb-details">
            <summary>
              {draft.ca_bundle_configured
                ? '已配置企业 CA。留空保留原证书，粘贴新证书可替换。保留 CA 时须使用 HTTPS。'
                : '粘贴企业 CA 公共证书链（可选）'}
              （PEM，≤ 32 KiB，严禁私钥）
            </summary>
            <textarea
              className="textarea mono"
              aria-label="企业 CA 公共证书链"
              autoComplete="off"
              spellCheck={false}
              rows={3}
              data-testid="wizard-ca-pem-input"
              placeholder="-----BEGIN CERTIFICATE-----"
              value={draft.ca_bundle_pem}
              onChange={(e) => onChange((p) => ({ ...p, ca_bundle_pem: e.target.value }))}
            />
          </details>
        )}
      </div>

      <div className="onb-card stack-12">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">3. 仓库清单（{draft.repos.length} 个 · 支持 1..16 仓）</h3>
          {editing ? <span className="onb-hint">仓库键已绑定托管凭据，不能改键或新增仓库。</span> : (
            <button type="button" className="btn btn-secondary btn-sm" data-testid="wizard-add-repo-btn"
              disabled={draft.repos.length >= 16} onClick={addRepo}>
              + 添加仓库
            </button>
          )}
        </div>

        <div className="stack-12">
          {draft.repos.map((repo, idx) => (
            <div key={idx} className="onb-subcard stack-10" data-testid={`wizard-repo-row-${idx}`}>
              <div className="section-bar" style={{ marginBottom: 0 }}>
                <strong className="mono">仓库 #{idx + 1} · {repo.repo_key || '未命名'}</strong>
                {canRemoveRepo(draft, idx, editing) ? (
                  <button
                    type="button"
                    className="btn btn-danger-outline btn-sm"
                    data-testid={`wizard-remove-repo-btn-${idx}`}
                    onClick={() => editing ? setPendingRemoval(repo.repo_key) : removeRepo(idx)}
                  >
                    移除仓库
                  </button>
                ) : null}
              </div>
              {editing && pendingRemoval === repo.repo_key ? (
                <div className="ai-recovery-card is-warn stack-8" role="alert">
                  <strong>保存后将删除 {repo.repo_key} 的托管凭据、成员权限和命令配置，无法在编辑页重新添加。</strong>
                  <div className="ai-recovery-actions">
                    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setPendingRemoval(null)}>取消</button>
                    <button type="button" className="btn btn-danger-outline btn-sm" onClick={() => removeRepo(idx)}>确认移除 {repo.repo_key}</button>
                  </div>
                </div>
              ) : null}

              <div className="onb-grid-2">
                <label className="field">
                  <span className="field-label">仓库键（repo_key）*</span>
                  <input type="text" className="input mono" data-testid={`repo-key-input-${idx}`} disabled={editing} placeholder="hospital_case_management" value={repo.repo_key} onChange={(e) => updateRepo(idx, { repo_key: e.target.value })} />
                </label>
                <label className="field">
                  <span className="field-label">中文显示名</span>
                  <input type="text" className="input" data-testid={`repo-display-name-input-${idx}`} placeholder="病历管理主仓" value={repo.display_name} onChange={(e) => updateRepo(idx, { display_name: e.target.value })} />
                </label>
                <label className="field">
                  <span className="field-label">GitLab 路径（project_path）*</span>
                  <input type="text" className="input mono" data-testid={`repo-path-input-${idx}`} placeholder="crb/hospital_case_management" value={repo.project_path} onChange={(e) => updateRepo(idx, { project_path: e.target.value })} />
                </label>
                <label className="field">
                  <span className="field-label">GitLab 项目数字 ID *</span>
                  <input type="text" inputMode="numeric" className="input mono" data-testid={`repo-gitlab-id-input-${idx}`} placeholder="42" value={repo.gitlab_project_id} onChange={(e) => updateRepo(idx, { gitlab_project_id: e.target.value })} />
                </label>
                <label className="field">
                  <span className="field-label">目标受保护分支（target_branch）*</span>
                  <input type="text" className="input mono" data-testid={`repo-branch-input-${idx}`} value={repo.target_branch} onChange={(e) => updateRepo(idx, { target_branch: e.target.value })} />
                </label>
                <label className="field">
                  <span className="field-label">仓库角色 *</span>
                  <select className="select" data-testid={`repo-role-select-${idx}`} value={repo.repo_role} onChange={(e) => updateRepo(idx, { repo_role: e.target.value as RepoRole })}>
                    <option value="MODIFIABLE">可修改（MODIFIABLE）</option>
                    <option value="INTEGRATION_ONLY">仅联调只读（INTEGRATION_ONLY）</option>
                  </select>
                  {repo.repo_role === 'INTEGRATION_ONLY' ? (
                    <span className="onb-hint">保存时不保留此仓的写入、交付、验收权限及命令。</span>
                  ) : null}
                </label>
                <label className="field">
                  <span className="field-label">执行节点（node_selector）*</span>
                  {availableNodes.length > 0 ? (
                    <select className="select mono" data-testid={`repo-node-select-${idx}`} value={repo.node_selector} onChange={(e) => updateRepo(idx, { node_selector: e.target.value })}>
                      {availableNodes.map((n) => (
                        <option key={n.node_id} value={n.node_id}>
                          {n.node_id} ({n.os_family ?? 'node'} · {n.status})
                        </option>
                      ))}
                      {!availableNodes.some((n) => n.node_id === repo.node_selector) && repo.node_selector ? (
                        <option value={repo.node_selector}>{repo.node_selector}</option>
                      ) : null}
                    </select>
                  ) : (
                    <input type="text" className="input mono" data-testid={`repo-node-select-${idx}`} value={repo.node_selector} onChange={(e) => updateRepo(idx, { node_selector: e.target.value })} />
                  )}
                </label>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

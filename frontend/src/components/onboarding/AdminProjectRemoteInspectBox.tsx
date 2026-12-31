import { useState } from 'react';
import { ApiError } from '../../api/errors';
import type { RemoteInspectRequest, RemoteInspectResponse } from '../../api/projectOnboardingTypes';
import { parsePositiveInt, type WizardDraftState } from './onboardingHelpers';

export interface AdminProjectRemoteInspectBoxProps {
  mode: 'create' | 'edit';
  draft: WizardDraftState;
  activeRepoKey: string;
  connectionLocked: boolean;
  onSelectRepoKey: (repoKey: string) => void;
  onInspectRemote: (body: RemoteInspectRequest) => Promise<RemoteInspectResponse>;
  onApplyBranch: (branchName: string) => void;
  onApplyDigest: (filePath: string, sha256: string) => void;
}

export function AdminProjectRemoteInspectBox({
  mode,
  draft,
  activeRepoKey,
  connectionLocked,
  onSelectRepoKey,
  onInspectRemote,
  onApplyBranch,
  onApplyDigest,
}: AdminProjectRemoteInspectBoxProps) {
  const [inspectPathsRaw, setInspectPathsRaw] = useState('pom.xml, package.json, build.gradle, pyproject.toml');
  const [inspectBusy, setInspectBusy] = useState(false);
  const [inspectError, setInspectError] = useState<string | null>(null);
  const [inspectResult, setInspectResult] = useState<RemoteInspectResponse | null>(null);

  const handleRunInspect = async () => {
    const repo = draft.repos.find((r) => r.repo_key === activeRepoKey) ?? draft.repos[0];
    if (!repo) return;
    const filePaths = inspectPathsRaw.split(/[,，\s]+/).map((s) => s.trim()).filter(Boolean).slice(0, 10);
    if (filePaths.length === 0) {
      setInspectError('请至少输入 1 个相对文件路径（如 pom.xml 或 package.json）。');
      return;
    }
    setInspectBusy(true);
    setInspectError(null);
    try {
      let payload: RemoteInspectRequest;
      if (mode === 'create') {
        const glId = parsePositiveInt(repo.gitlab_project_id);
        if (!glId || !repo.delivery_token || !repo.observer_token || !draft.origin.trim()) {
          setInspectError('新建草稿态拉取须先在第 1、2 步填妥原点地址、GitLab 项目 ID 与双机器人令牌；亦可直接手工填写 64 位 SHA-256。');
          return;
        }
        payload = {
          repo_key: repo.repo_key,
          target_branch: repo.target_branch.trim() || 'main',
          file_paths: filePaths,
          draft_connection: {
            transport_policy: draft.transport_policy,
            origin: draft.origin.trim(),
            confirm_intranet_http_risk: draft.confirm_intranet_http_risk,
            ca_bundle_pem: draft.ca_bundle_pem.trim() || null,
            project_path: repo.project_path.trim(),
            gitlab_project_id: glId,
            delivery_token: repo.delivery_token,
            observer_token: repo.observer_token,
          },
        };
      } else {
        payload = {
          repo_key: repo.repo_key,
          target_branch: repo.target_branch.trim() || 'main',
          file_paths: filePaths,
          draft_connection: null,
        };
      }
      setInspectResult(await onInspectRemote(payload));
    } catch (err) {
      if (err instanceof ApiError) {
        setInspectError(`${err.code}：${err.userMessage}（仍可直接在下方手工粘贴 64 位 SHA-256）`);
      } else {
        setInspectError('远端只读拉取失败，仍可直接在下方手工粘贴 64 位 SHA-256。');
      }
    } finally {
      setInspectBusy(false);
    }
  };

  return (
    <div className="onb-card stack-10" data-testid="o4-remote-inspect-box">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <h3 className="subsection-title">2. 只读辅助拉取受保护分支与文件 SHA-256（O4 双轨）</h3>
        <span className="badge badge-neutral">0 远端写入 · 手工粘贴始终可用</span>
      </div>

      <div className="onb-grid-3">
        <label className="field">
          <span className="field-label">目标仓库</span>
          <select
            className="select mono"
            data-testid="inspect-repo-select"
            value={activeRepoKey}
            onChange={(e) => onSelectRepoKey(e.target.value)}
          >
            {draft.repos.map((r) => (
              <option key={r.repo_key} value={r.repo_key}>
                {r.repo_key} ({r.target_branch})
              </option>
            ))}
          </select>
        </label>

        <label className="field onb-span-2">
          <span className="field-label">待计算摘要的相对文件路径（逗号分隔，≤ 10 个）</span>
          <input
            type="text"
            className="input mono"
            data-testid="inspect-file-paths-input"
            value={inspectPathsRaw}
            onChange={(e) => setInspectPathsRaw(e.target.value)}
          />
        </label>
      </div>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          data-testid="o4-remote-inspect-btn"
          disabled={inspectBusy || connectionLocked}
          onClick={() => void handleRunInspect()}
        >
          {inspectBusy ? '正在只读拉取分支与摘要...' : '只读读取受保护分支与文件摘要'}
        </button>
        <span className="onb-hint">流式上限 1 MiB，计算摘要后立即丢弃原文零落盘。</span>
      </div>

      {inspectError ? (
        <div className="onb-field-err" role="alert" data-testid="o4-inspect-error">
          {inspectError}
        </div>
      ) : null}

      {inspectResult ? (
        <div className="onb-inspect-grid" data-testid="o4-inspect-result">
          <div className="onb-subcard stack-8">
            <strong>受保护分支（{inspectResult.protected_branches.length}）</strong>
            {inspectResult.protected_branches.map((b) => (
              <div key={b.name} className="onb-inspect-row">
                <span className="mono">{b.name}</span>
                <span className={`badge ${b.compliant ? 'badge-ok' : 'badge-warn'}`}>
                  {b.compliant ? '✓ 禁强推/禁直推' : '! 规则不合规'}
                </span>
                <button
                  type="button"
                  className="btn btn-subtle btn-sm"
                  data-testid={`apply-branch-${b.name}`}
                  onClick={() => onApplyBranch(b.name)}
                >
                  选用
                </button>
              </div>
            ))}
          </div>

          <div className="onb-subcard stack-8">
            <strong>受审文件 SHA-256（0 远端写入）</strong>
            {inspectResult.reviewed_files.map((f) => (
              <div key={f.path} className="onb-inspect-row">
                <span className="mono">{f.path}</span>
                {f.found && f.sha256 ? (
                  <>
                    <span className="code-chip mono" title={f.sha256}>{f.sha256.slice(0, 12)}…</span>
                    <button
                      type="button"
                      className="btn btn-subtle btn-sm"
                      data-testid={`apply-digest-${f.path}`}
                      onClick={() => onApplyDigest(f.path, f.sha256!)}
                    >
                      填入受审摘要
                    </button>
                  </>
                ) : (
                  <span className="st-muted">未找到</span>
                )}
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}

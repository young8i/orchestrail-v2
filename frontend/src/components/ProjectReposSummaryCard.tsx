import { useState } from 'react';
import {
  formatNodeOsFamily,
  redactOriginSafe,
  resolveRepoTopology,
} from '../api/genericRepoTypes';
import type { ProjectReadinessResponse, ProjectRepoReadiness } from '../api/types';

export interface ProjectReposSummaryCardProps {
  readiness: ProjectReadinessResponse | null;
  compact?: boolean;
}

function formatRepoStatus(status: string): { label: string; className: string } {
  const norm = status.toUpperCase();
  if (norm === 'READY') return { label: '✓ 就绪', className: 'st-ok' };
  if (norm === 'INTEGRATION_ONLY') return { label: '○ 仅联调只读', className: 'st-muted' };
  return { label: `! ${status}`, className: 'st-warn' };
}

function formatRoleBadge(repo: ProjectRepoReadiness): { label: string; cls: string } {
  const role = (repo.repo_role ?? '').toUpperCase();
  const st = repo.status.toUpperCase();
  if (role === 'INTEGRATION_ONLY' || st === 'INTEGRATION_ONLY') {
    return { label: '仅联调只读', cls: 'badge-neutral' };
  }
  return { label: '可修改', cls: 'badge-accent' };
}

function extractHostPort(origin: string | null): string {
  if (!origin) return '';
  try {
    const u = new URL(origin);
    return u.port ? `${u.hostname}:${u.port}` : u.hostname;
  } catch {
    return origin.replace(/^https?:\/\//i, '');
  }
}

export function ProjectReposSummaryCard({
  readiness,
  compact = false,
}: ProjectReposSummaryCardProps) {
  const [stepsExpanded, setStepsExpanded] = useState(false);

  if (!readiness) return null;

  const repos = readiness.repositories ?? [];
  const topology = resolveRepoTopology(readiness);
  const isSingleRepo = topology === 'SINGLE_REPO' || repos.length === 1;
  const previewMode = readiness.preview_mode ?? 'MANAGED_PREVIEW';
  const isHeadless = previewMode === 'HEADLESS_CHECKS_ONLY';
  const transportPolicy = readiness.transport_policy ?? 'HTTPS_STRICT';
  const isIntranetHttp = transportPolicy === 'CONTROLLED_INTRANET_HTTP';

  const nodeMap = new Map(
    (readiness.execution_nodes ?? []).map((n) => [n.node_id, n]),
  );

  const renderNodeChip = (nodeId: string) => {
    const nodeInfo = nodeMap.get(nodeId);
    const osLabel = formatNodeOsFamily(nodeInfo?.os_family);
    return osLabel ? `${nodeId} · ${osLabel}` : nodeId;
  };

  const renderTransportChip = (repo?: ProjectRepoReadiness) => {
    const policy = (repo?.transport_policy ?? transportPolicy).toUpperCase();
    const safeOrigin = redactOriginSafe(repo?.remote_origin_redacted);
    const hostPort = extractHostPort(safeOrigin);
    if (policy === 'CONTROLLED_INTRANET_HTTP') {
      return (
        <span
          className="badge badge-warn mono"
          data-testid="repo-transport-chip"
          title="受控内网 HTTP：已锁精确 host:port，禁跳转/禁代理/禁降级"
        >
          ! 受控内网 HTTP{hostPort ? ` · ${hostPort}` : ''} · 禁跳转/禁代理
        </span>
      );
    }
    return (
      <span className="badge badge-neutral mono" data-testid="repo-transport-chip">
        HTTPS（证书校验）
      </span>
    );
  };

  const cmdProfile = readiness.command_profile_summary;
  const cmdSteps = cmdProfile?.steps ?? [];
  const visibleSteps = stepsExpanded || cmdSteps.length <= 3 ? cmdSteps : cmdSteps.slice(0, 3);
  const defaultMode = readiness.default_delivery_mode ?? 'SIMULATION';

  return (
    <section
      className={compact ? 'repo-summary-shell stack-10' : 'flat-section stack-12'}
      data-testid="project-repos-summary-card"
      data-repo-topology={isSingleRepo ? 'SINGLE_REPO' : 'MULTI_REPO'}
      data-preview-mode={previewMode}
      aria-label="项目仓库拓扑与构建自测白名单摘要"
    >
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h3 className="subsection-title">项目仓库拓扑与受控配置摘要</h3>
          <span
            className={`badge ${isSingleRepo ? 'badge-accent' : 'badge-neutral'}`}
            data-testid="repo-topology-badge"
          >
            {isSingleRepo ? '单仓项目 · 1 个仓库' : `多仓项目 · ${repos.length} 个仓库`}
          </span>
          <span
            className={`badge ${isHeadless ? 'badge-neutral' : 'badge-accent'}`}
            data-testid="project-preview-mode-badge"
          >
            {isHeadless ? '无预览 · 仅构建与单测' : '受控预览 · 真实 URL'}
          </span>
        </div>
        <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
          {readiness.project_id} · {readiness.policy_version}
        </span>
      </div>

      {repos.length === 0 ? (
        <div className="empty-state">当前项目尚未登记仓库元数据。</div>
      ) : isSingleRepo ? (
        (() => {
          const repo = repos[0]!;
          const st = formatRepoStatus(repo.status);
          const safeOrigin = redactOriginSafe(repo.remote_origin_redacted);
          const safePath = repo.project_path || (safeOrigin ? `${safeOrigin}/${repo.repo_key}` : null);
          return (
            <div
              className="focus-panel bar-accent stack-8"
              data-testid="single-repo-focus-card"
              style={{ padding: '12px 14px' }}
            >
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  gap: 8,
                  flexWrap: 'wrap',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <strong className="mono" data-testid="single-repo-key">
                    {repo.repo_key}
                  </strong>
                  {repo.display_name ? (
                    <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                      {repo.display_name}
                    </span>
                  ) : null}
                  <span className="code-chip mono" data-testid="single-repo-branch">
                    分支: {repo.target_branch}
                  </span>
                  <span className="code-chip mono" data-testid="single-repo-node">
                    {renderNodeChip(repo.node)}
                  </span>
                </div>
                <span className={st.className}>{st.label}</span>
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                {safePath ? (
                  <span className="mono" style={{ fontSize: 12, color: 'var(--text-secondary)' }} data-testid="single-repo-path">
                    路径：{safePath}
                  </span>
                ) : null}
                {renderTransportChip(repo)}
              </div>
            </div>
          );
        })()
      ) : repos.length <= 4 ? (
        <div className="repo-summary-grid" data-testid="multi-repo-grid">
          {repos.map((repo) => {
            const st = formatRepoStatus(repo.status);
            const role = formatRoleBadge(repo);
            return (
              <div key={repo.repo_key} className="repo-mini-card stack-6" data-repo-card={repo.repo_key}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 6 }}>
                  <strong className="mono">{repo.repo_key}</strong>
                  <span className={`badge ${role.cls}`}>{role.label}</span>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                  <span className="code-chip mono">分支: {repo.target_branch}</span>
                  <span className="code-chip mono">{renderNodeChip(repo.node)}</span>
                  <span className={st.className} style={{ fontSize: 12, marginLeft: 'auto' }}>
                    {st.label}
                  </span>
                </div>
                {repo.project_path ? (
                  <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                    {repo.project_path}
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : (
        <div className="table-wrap" data-testid="project-repos-compact-table">
          <table>
            <thead>
              <tr>
                <th>仓库</th>
                <th>角色</th>
                <th>目标分支</th>
                <th>执行节点</th>
                <th>就绪态</th>
              </tr>
            </thead>
            <tbody>
              {repos.map((repo) => {
                const st = formatRepoStatus(repo.status);
                const role = formatRoleBadge(repo);
                return (
                  <tr key={repo.repo_key}>
                    <td className="mono">
                      <strong>{repo.repo_key}</strong>
                    </td>
                    <td>
                      <span className={`badge ${role.cls}`}>{role.label}</span>
                    </td>
                    <td className="mono">{repo.target_branch}</td>
                    <td className="mono">{renderNodeChip(repo.node)}</td>
                    <td>
                      <span className={st.className}>{st.label}</span>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div
        className="callout-strip stack-8"
        data-testid="project-command-profile-summary"
        style={{ background: 'var(--bg-subtle)' }}
      >
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <strong style={{ fontSize: 12, color: 'var(--text-primary)' }}>
              项目构建/自测白名单配置摘要（只读）
            </strong>
            <span className="code-chip">
              {cmdProfile?.config_source === 'HASH_PINNED_REPO_DECLARATION'
                ? '基线哈希锁定声明'
                : '控制面受控白名单（SSOT）'}
            </span>
            {cmdProfile?.profile_version ? (
              <span className="code-chip mono">{cmdProfile.profile_version}</span>
            ) : null}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
            <span className={`badge ${defaultMode === 'SIMULATION' ? 'badge-sim' : 'badge-accent'}`}>
              默认模式：{defaultMode}
              {defaultMode === 'SIMULATION' ? '（零远端写入）' : ''}
            </span>
            <span className={`badge ${readiness.real_delivery_allowed ? 'badge-ok' : 'badge-neutral'}`}>
              真实交付：{readiness.real_delivery_allowed ? '已开启（绝不自动合并）' : '未开启'}
            </span>
            {isIntranetHttp && !isSingleRepo ? renderTransportChip() : null}
          </div>
        </div>

        {cmdSteps.length > 0 ? (
          <div className="stack-6">
            <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
              {visibleSteps.map((step, idx) => (
                <span
                  key={`${step.repo_key}-${step.slot}-${idx}`}
                  className="code-chip mono"
                  data-testid={`cmd-profile-step-${step.slot}`}
                  title={`${step.repo_key}: ${step.display_command}`}
                >
                  {idx + 1}. {step.slot} · {step.display_command} · {step.timeout_seconds}s
                </span>
              ))}
              {cmdSteps.length > 3 ? (
                <button
                  type="button"
                  className="btn btn-subtle btn-sm"
                  data-testid="toggle-cmd-profile-steps-btn"
                  onClick={() => setStepsExpanded((v) => !v)}
                >
                  {stepsExpanded ? '收起步骤' : `展开其余 ${cmdSteps.length - 3} 项`}
                </button>
              ) : null}
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
              绝不执行仓库内未受审脚本或 AI 动态拼接命令；命令输出经脱敏截断后留档。
            </div>
          </div>
        ) : (
          <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            后端未返回显式白名单构建命令摘要（兼容既有演示/旧版后端模式），仍执行平台必做自动测试与独立审查门禁。
          </div>
        )}
      </div>
    </section>
  );
}

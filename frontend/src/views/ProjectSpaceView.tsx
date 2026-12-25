import { useWorkspace } from '../state/workspaceStore';

function formatRepoReadinessStatus(status: string): { label: string; className: string } {
  switch (status.toUpperCase()) {
    case 'READY':
      return { label: '✓ 就绪', className: 'st-ok' };
    case 'INTEGRATION_ONLY':
      return { label: '仅联调（只读路由）', className: 'st-muted' };
    default:
      return { label: status, className: 'st-warn' };
  }
}

export function ProjectSpaceView() {
  const { authSession, projectReadiness, refreshAll } = useWorkspace();
  const canManagePolicy = authSession.capabilities.can_manage_project_policy;

  return (
    <div className="stack-24" data-testid="view-project">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">
            项目空间 · {projectReadiness ? projectReadiness.name : '核心商城项目'}
            {projectReadiness ? (
              <span className="mono" style={{ marginLeft: 8, fontSize: 15, color: 'var(--text-muted)' }}>
                ({projectReadiness.project_id})
              </span>
            ) : null}
          </h1>
          <div className="page-meta">
            <span className="st-ok">
              ✓ {projectReadiness?.readiness_status === 'READY' ? '环境就绪 · 可准入' : projectReadiness?.readiness_status ?? '加载中'}
            </span>
            <span>
              当前生效规则：<span className="code-chip">{projectReadiness?.policy_version ?? '—'}</span>
            </span>
            {projectReadiness?.blocking_reasons && projectReadiness.blocking_reasons.length > 0 ? (
              <span className="badge badge-warn">
                阻塞项：{projectReadiness.blocking_reasons.join('；')}
              </span>
            ) : null}
          </div>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
          刷新就绪度
        </button>
      </div>

      {!projectReadiness ? (
        <div className="empty-state">正在读取项目环境与检查规则就绪度...</div>
      ) : (
        <>
          <section className="flat-section stack-12">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h2 className="section-title">逐仓环境与基线就绪度</h2>
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                /v2/projects/{projectReadiness.project_id}/readiness
              </span>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>仓库</th>
                    <th>默认目标分支</th>
                    <th>受控执行节点</th>
                    <th>就绪态</th>
                  </tr>
                </thead>
                <tbody>
                  {projectReadiness.repositories.map((repo) => {
                    const st = formatRepoReadinessStatus(repo.status);
                    return (
                      <tr key={repo.repo_key}>
                        <td className="mono">
                          <strong>{repo.repo_key}</strong>
                        </td>
                        <td className="mono">{repo.target_branch}</td>
                        <td className="mono">{repo.node}</td>
                        <td>
                          <span className={st.className}>{st.label}</span>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          <section className="flat-section stack-12">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h2 className="section-title">平台必做检查与项目加选自动检查</h2>
              <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                {canManagePolicy
                  ? '具备项目规则配置权限（V2-1 只读展示，平台 4 项必做门禁不可关闭）'
                  : '当前为只读视图 · 配置权与任务决定权互不授予'}
              </span>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>检查项</th>
                    <th>类型</th>
                    <th>启用状态</th>
                  </tr>
                </thead>
                <tbody>
                  {projectReadiness.checks.map((chk) => (
                    <tr key={chk.name}>
                      <td>
                        <strong>{chk.name}</strong>
                      </td>
                      <td>
                        <span className={chk.kind === 'MANDATORY' ? 'st-accent' : 'st-muted'}>
                          {chk.kind === 'MANDATORY' ? '平台必做' : '项目加选'}
                        </span>
                      </td>
                      <td>
                        <span className={chk.enabled ? 'st-ok' : 'st-muted'}>
                          {chk.enabled ? '✓ 已启用' : '停用'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}

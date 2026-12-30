import { GuardBanner } from '../components/GuardBanner';
import { ProjectPolicyEditor } from '../components/ProjectPolicyEditor';
import { ProjectReposSummaryCard } from '../components/ProjectReposSummaryCard';
import { useWorkspace } from '../state/workspaceStore';

export function ProjectSpaceView() {
  const {
    authSession,
    projects,
    selectedProjectId,
    selectProject,
    projectReadiness,
    isConnectionLocked,
    writeActions,
    refreshAll,
  } = useWorkspace();
  const canManagePolicy = authSession.capabilities.can_manage_project_policy;
  const activeProject = projects.find((p) => p.project_id === selectedProjectId) ?? projects[0] ?? null;
  const displayName = projectReadiness?.name ?? activeProject?.name ?? '项目空间';

  return (
    <div className="stack-24" data-testid="view-project">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title" data-testid="project-space-title">
            项目空间 · {displayName}
            {projectReadiness ? (
              <span className="mono" style={{ marginLeft: 8, fontSize: 15, color: 'var(--text-muted)' }}>
                ({projectReadiness.project_id})
              </span>
            ) : null}
          </h1>
          <div className="page-meta">
            <span className="st-ok">
              ✓{' '}
              {projectReadiness?.readiness_status === 'READY'
                ? '环境就绪 · 可准入'
                : projectReadiness?.readiness_status ?? '加载中'}
            </span>
            <span>
              当前生效规则：
              <span className="code-chip" data-testid="project-policy-version">
                {projectReadiness?.policy_version ?? '—'}
              </span>
            </span>
            {projectReadiness?.blocking_reasons && projectReadiness.blocking_reasons.length > 0 ? (
              <span className="badge badge-warn">
                阻塞项：{projectReadiness.blocking_reasons.join('；')}
              </span>
            ) : null}
          </div>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {projects.length > 0 ? (
            <select
              aria-label="切换项目空间"
              className="input mono"
              style={{ width: 'auto', minWidth: 220 }}
              data-testid="project-space-selector"
              value={selectedProjectId || projectReadiness?.project_id || projects[0]!.project_id}
              onChange={(e) => void selectProject(e.target.value)}
            >
              {projects.map((p) => {
                const topo =
                  p.repo_topology === 'SINGLE_REPO' || p.repo_count === 1
                    ? '单仓'
                    : p.repo_count && p.repo_count > 1
                      ? `${p.repo_count} 仓`
                      : '';
                return (
                  <option key={p.project_id} value={p.project_id}>
                    {p.project_id} · {p.name}
                    {topo ? `（${topo}）` : ''}
                  </option>
                );
              })}
            </select>
          ) : null}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
            刷新就绪度
          </button>
        </div>
      </div>

      {writeActions.writeNotice ? (
        <GuardBanner
          variant="readonly"
          title={writeActions.writeNotice.title}
          description={writeActions.writeNotice.detail ?? '项目策略已更新。'}
          testId="project-write-notice"
        />
      ) : null}

      {!projectReadiness ? (
        <div className="empty-state">正在读取项目环境与检查规则就绪度...</div>
      ) : (
        <>
          <ProjectReposSummaryCard readiness={projectReadiness} />

          <ProjectPolicyEditor
            projectId={projectReadiness.project_id}
            policyVersion={projectReadiness.policy_version}
            checks={projectReadiness.checks}
            canManagePolicy={canManagePolicy}
            connectionLocked={isConnectionLocked}
            writeBusy={writeActions.writeBusy}
            writeError={writeActions.writeError}
            onPublishPolicy={async (body) => {
              await writeActions.updateProjectPolicyPack(projectReadiness.project_id, body);
            }}
          />
        </>
      )}
    </div>
  );
}

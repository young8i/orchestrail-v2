import { lazy, Suspense, useState } from 'react';
import { GuardBanner } from '../components/GuardBanner';
import { ViewSkeleton } from '../components/ViewSkeleton';
import { useWorkspace } from '../state/workspaceStore';

const AdminAuditLogsPanel = lazy(() =>
  import('../components/AdminAuditLogsPanel').then((m) => ({ default: m.AdminAuditLogsPanel })),
);
const AdminBudgetOpsTab = lazy(() =>
  import('../components/AdminBudgetOpsTab').then((m) => ({ default: m.AdminBudgetOpsTab })),
);
const AdminEmergencyTab = lazy(() =>
  import('../components/AdminEmergencyTab').then((m) => ({ default: m.AdminEmergencyTab })),
);
const AdminInfraReadinessPanel = lazy(() =>
  import('../components/AdminInfraReadinessPanel').then((m) => ({
    default: m.AdminInfraReadinessPanel,
  })),
);
const AdminQuarantineReviewPanel = lazy(() =>
  import('../components/AdminQuarantineReviewPanel').then((m) => ({
    default: m.AdminQuarantineReviewPanel,
  })),
);

type AdminTab = 'overview' | 'infra' | 'emergency' | 'ops' | 'audit';

export function AdminCenterView() {
  const {
    authSession,
    health,
    projects,
    selectedProjectId,
    projectReadiness,
    sseState,
    sseMeta,
    activeTaskId,
    isConnectionLocked,
    apiClient,
    writeActions,
    refreshAll,
  } = useWorkspace();
  const [tab, setTab] = useState<AdminTab>('overview');

  const { capabilities, roles, milestone } = authSession;
  const canManageEmergencyHalt = Boolean(
    capabilities.can_trigger_emergency_halt || capabilities.can_manage_emergency_halt,
  );
  const canViewInfraReadiness = Boolean(
    capabilities.can_view_audit_logs ||
      capabilities.can_verify_ops_safe_stop ||
      canManageEmergencyHalt,
  );
  const hasAnyGovernanceCap = canViewInfraReadiness || capabilities.can_review_quarantine;

  const capRows: Array<{
    key: keyof typeof capabilities;
    label: string;
    granted: boolean;
    scopeNote: string;
  }> = [
    {
      key: 'can_create_task',
      label: '创建本人研发任务',
      granted: capabilities.can_create_task,
      scopeNote: '负责人自动绑定为当前本人，不可代建转派',
    },
    {
      key: 'can_manage_project_policy',
      label: '配置项目可选自动检查',
      granted: capabilities.can_manage_project_policy,
      scopeNote: '仅可调整可选检查，不可关闭平台 4 项必做门禁',
    },
    {
      key: 'can_trigger_emergency_halt',
      label: '触发/解除紧急停用与软预算放行',
      granted: canManageEmergencyHalt,
      scopeNote: '须二次确认，不改写任务已冻结检查规则，不授予任务代办权',
    },
    {
      key: 'can_verify_ops_safe_stop',
      label: '核实失联节点安全结束',
      granted: capabilities.can_verify_ops_safe_stop,
      scopeNote: '须附独立停机证据，不授予任务业务代办权',
    },
    {
      key: 'can_review_quarantine',
      label: '独立安全隔离原件复查',
      granted: capabilities.can_review_quarantine,
      scopeNote: '严禁任务本人与本轮开发者查看原件（V2-034）',
    },
    {
      key: 'can_view_audit_logs',
      label: '检索脱敏审计台账',
      granted: capabilities.can_view_audit_logs,
      scopeNote: '只读审计检索，不含隔离原件与导出能力',
    },
  ];

  return (
    <div className="stack-24" data-testid="view-admin">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">管理中心 · 受控治理与能力门禁</h1>
          <div className="page-meta">
            <span className="badge badge-warn">
              角色严格隔离 · 运维/管理员/安全角色绝不显示他人任务代办按钮
            </span>
            <span className="code-chip">milestone: {milestone}</span>
            <span className="code-chip">roles: {roles.join(', ') || '—'}</span>
          </div>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
          刷新运行态
        </button>
      </div>

      {writeActions.writeNotice ? (
        <GuardBanner
          variant={writeActions.writeNotice.tone === 'warn' ? 'partial' : 'readonly'}
          title={writeActions.writeNotice.title}
          description={writeActions.writeNotice.detail ?? '治理操作已完成并记入审计日志。'}
          testId="admin-write-notice"
        />
      ) : null}

      <GuardBanner
        variant="readonly"
        title="权限隔离红线声明（按 /v2/me capabilities 显隐）"
        description={
          hasAnyGovernanceCap
            ? '当前账号具备专项治理能力，可按权限执行紧急停用二次确认、基础设施就绪度只读核查或软预算放行；治理模块严禁代办任何人的研发任务决定。'
            : '当前账号未获授紧急停用、运维安全结束、隔离复查或审计检索专项角色，以下仅展示控制面健康度与会话诊断只读信息。'
        }
      />

      <div className="sub-tabs" role="tablist" aria-label="管理中心视图切换">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'overview'}
          className={`sub-tab ${tab === 'overview' ? 'active' : ''}`}
          onClick={() => setTab('overview')}
        >
          控制面与会话诊断
        </button>
        {canViewInfraReadiness ? (
          <button
            type="button"
            role="tab"
            aria-selected={tab === 'infra'}
            className={`sub-tab ${tab === 'infra' ? 'active' : ''}`}
            data-capability-tab="infra"
            onClick={() => setTab('infra')}
          >
            试点基础设施就绪度
          </button>
        ) : null}
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'emergency'}
          className={`sub-tab ${tab === 'emergency' ? 'active' : ''}`}
          data-capability-tab="emergency"
          onClick={() => {
            writeActions.clearWriteFeedback();
            setTab('emergency');
          }}
        >
          紧急停用{canManageEmergencyHalt ? '' : '（无权限）'}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'ops'}
          className={`sub-tab ${tab === 'ops' ? 'active' : ''}`}
          data-capability-tab="ops"
          onClick={() => {
            writeActions.clearWriteFeedback();
            setTab('ops');
          }}
        >
          软预算放行与节点运维
          {canManageEmergencyHalt || capabilities.can_verify_ops_safe_stop ? '' : '（无权限）'}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'audit'}
          className={`sub-tab ${tab === 'audit' ? 'active' : ''}`}
          data-capability-tab="audit"
          onClick={() => setTab('audit')}
        >
          脱敏审计与隔离复查
          {capabilities.can_view_audit_logs || capabilities.can_review_quarantine ? '' : '（无权限）'}
        </button>
      </div>

      {tab === 'overview' ? (
        <>
          <section className="flat-section stack-12">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h2 className="section-title">控制面与交付内核态（只读）</h2>
              <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                服务与交付内核运行态
              </span>
            </div>
            <div className="focus-panel stack-12">
              <div className="kv-list">
                <div className="kv-k">服务状态</div>
                <div className="kv-v mono">{health?.status ?? '未读取'}</div>
                <div className="kv-k">当前里程碑</div>
                <div className="kv-v mono">{health?.milestone ?? milestone}</div>
                <div className="kv-k">运行模式</div>
                <div className="kv-v mono">{health?.mode ?? '—'}</div>
                <div className="kv-k">Git 交付内核</div>
                <div className="kv-v mono">{health?.git_delivery_integration ?? '—'}</div>
                <div className="kv-k">调度与浏览器默认驱动</div>
                <div className="kv-v mono">
                  {health?.dispatch_mode ?? 'LOCAL_TICK'} · {health?.default_browser_runner ?? 'playwright_chromium'} · 默认交付 {health?.default_delivery_mode ?? 'SIMULATION'}
                </div>
                <div className="kv-k">外部 MCP 依赖</div>
                <div className="kv-v mono">
                  {health ? (health.external_mcp_required ? 'true' : 'false（内置受控执行）') : '—'}
                </div>
                <div className="kv-k">鉴权适配模式</div>
                <div className="kv-v mono">{authSession.mode}</div>
                <div className="kv-k">SSE 实时通道</div>
                <div className="kv-v mono">
                  {sseState}
                  {activeTaskId ? ` · ${activeTaskId}` : ''} · Last-Event-ID:{' '}
                  {sseMeta.lastEventId ?? '—'}
                </div>
              </div>
            </div>
          </section>

          <section className="flat-section stack-12" data-testid="capabilities-table">
            <div className="section-bar" style={{ marginBottom: 0 }}>
              <h2 className="section-title">当前会话角色与 6 项能力声明</h2>
              <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                {authSession.actor ? `${authSession.actor.name} (${authSession.actor.id})` : '未登录'}
              </span>
            </div>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>能力标识</th>
                    <th>能力名称</th>
                    <th>授予态</th>
                    <th>边界说明</th>
                  </tr>
                </thead>
                <tbody>
                  {capRows.map((row) => (
                    <tr key={row.key}>
                      <td className="mono">{row.key}</td>
                      <td>
                        <strong>{row.label}</strong>
                      </td>
                      <td>
                        <span className={row.granted ? 'st-ok' : 'st-muted'}>
                          {row.granted ? '✓ 已授予' : '未授予'}
                        </span>
                      </td>
                      <td>{row.scopeNote}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : null}

      {tab === 'infra' && canViewInfraReadiness ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载基础设施就绪度探针..." />}>
          <AdminInfraReadinessPanel
            canViewInfraReadiness={canViewInfraReadiness}
            canDrainNodes={Boolean(
              capabilities.can_verify_ops_safe_stop || canManageEmergencyHalt,
            )}
            connectionLocked={isConnectionLocked}
            writeBusy={writeActions.writeBusy}
            apiClient={apiClient}
            health={health}
            onDrainNode={async (nodeId, body) => {
              await writeActions.drainExecutionNode(nodeId, body);
            }}
          />
        </Suspense>
      ) : null}

      {tab === 'emergency' ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载紧急停用治理面板..." />}>
          <AdminEmergencyTab
            canTriggerHalt={canManageEmergencyHalt}
            connectionLocked={isConnectionLocked}
            writeBusy={writeActions.writeBusy}
            writeError={writeActions.writeError}
            halts={projectReadiness?.emergency_halts ?? []}
            projects={projects}
            defaultProjectId={selectedProjectId || projectReadiness?.project_id || projects[0]?.project_id}
            onSubmitHalt={async (body) => {
              await writeActions.submitEmergencyHalt(body);
            }}
          />
        </Suspense>
      ) : null}

      {tab === 'ops' ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载软预算与节点运维面板..." />}>
          <AdminBudgetOpsTab
            canApproveBudget={canManageEmergencyHalt}
            canViewOps={capabilities.can_verify_ops_safe_stop}
            connectionLocked={isConnectionLocked}
            writeBusy={writeActions.writeBusy}
            writeError={writeActions.writeError}
            apiClient={apiClient}
            onSubmitBudgetOverride={async (body) => {
              await writeActions.submitBudgetOverride(body);
            }}
            onVerifySafeStop={async (taskId, runId, body) => {
              await writeActions.verifyOpsSafeStop(taskId, runId, body);
            }}
          />
        </Suspense>
      ) : null}

      {tab === 'audit' ? (
        capabilities.can_view_audit_logs || capabilities.can_review_quarantine ? (
          <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载审计与隔离复查面板..." />}>
            <div className="stack-24" data-testid="admin-audit-panel">
              {capabilities.can_review_quarantine ? (
                <AdminQuarantineReviewPanel
                  actorId={authSession.actor?.id ?? 'security-reviewer'}
                  canReviewQuarantine={capabilities.can_review_quarantine}
                  connectionLocked={isConnectionLocked}
                  writeBusy={writeActions.writeBusy}
                  apiClient={apiClient}
                  onVerifyCopy={async (artifactId, body) => {
                    await writeActions.verifyQuarantineCopy(artifactId, body);
                  }}
                />
              ) : null}
              {capabilities.can_view_audit_logs ? (
                <AdminAuditLogsPanel
                  canViewAuditLogs={capabilities.can_view_audit_logs}
                  apiClient={apiClient}
                />
              ) : null}
            </div>
          </Suspense>
        ) : (
          <GuardBanner
            variant="forbidden"
            code="ROLE_FORBIDDEN"
            title="缺少脱敏审计检索或独立安全复查权限"
            description="需具备 can_view_audit_logs 或 can_review_quarantine 能力方可进入对应治理视图；普通开发身份严禁访问隔离原件。"
          />
        )
      ) : null}
    </div>
  );
}

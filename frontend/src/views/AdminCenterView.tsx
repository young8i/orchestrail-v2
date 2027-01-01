import { lazy, Suspense, useState } from 'react';
import { AdminOverviewTab } from '../components/AdminOverviewTab';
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
const AdminProjectOnboardingPanel = lazy(() =>
  import('../components/onboarding/AdminProjectOnboardingPanel').then((m) => ({
    default: m.AdminProjectOnboardingPanel,
  })),
);
const AdminQuarantineReviewPanel = lazy(() =>
  import('../components/AdminQuarantineReviewPanel').then((m) => ({
    default: m.AdminQuarantineReviewPanel,
  })),
);

type AdminTab = 'overview' | 'projects' | 'infra' | 'emergency' | 'ops' | 'audit';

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
    registerDirtyGuard,
    refreshAll,
  } = useWorkspace();
  const [tab, setTab] = useState<AdminTab>('overview');

  const { capabilities, roles, milestone } = authSession;
  const canManageEmergencyHalt = Boolean(
    capabilities.can_trigger_emergency_halt || capabilities.can_manage_emergency_halt,
  );
  const canManageOnboarding = Boolean(capabilities.can_manage_project_onboarding);
  const canReadOnboarding = Boolean(
    canManageOnboarding ||
      capabilities.can_view_audit_logs ||
      capabilities.can_verify_ops_safe_stop ||
      capabilities.can_manage_project_policy ||
      canManageEmergencyHalt,
  );
  const canViewInfraReadiness = Boolean(
    capabilities.can_view_audit_logs ||
      capabilities.can_verify_ops_safe_stop ||
      canManageEmergencyHalt,
  );
  const hasAnyGovernanceCap =
    canManageOnboarding || canViewInfraReadiness || capabilities.can_review_quarantine;

  const projectsTabLabel = canManageOnboarding
    ? '项目接入'
    : canReadOnboarding
      ? '项目接入（只读）'
      : '项目接入（无权限）';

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
            ? '当前账号具备专项治理能力，可按权限执行项目接入治理、紧急停用二次确认、基础设施就绪度只读核查或软预算放行；治理模块严禁代办任何人的研发任务决定。'
            : '当前账号未获授项目接入、紧急停用、运维安全结束、隔离复查或审计检索专项角色，以下仅展示控制面健康度与会话诊断只读信息。'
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
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'projects'}
          className={`sub-tab ${tab === 'projects' ? 'active' : ''}`}
          data-capability-tab="projects"
          onClick={() => {
            writeActions.clearWriteFeedback();
            setTab('projects');
          }}
        >
          {projectsTabLabel}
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
        <AdminOverviewTab
          authSession={authSession}
          health={health}
          sseState={sseState}
          sseMeta={sseMeta}
          activeTaskId={activeTaskId}
        />
      ) : null}

      {tab === 'projects' ? (
        canReadOnboarding ? (
          <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载业务项目与仓库接入台账..." />}>
            <AdminProjectOnboardingPanel
              canManage={canManageOnboarding}
              connectionLocked={isConnectionLocked}
              apiClient={apiClient}
              writeActions={writeActions}
              registerDirtyGuard={registerDirtyGuard}
              onRefreshGlobal={refreshAll}
            />
          </Suspense>
        ) : (
          <GuardBanner
            variant="forbidden"
            code="ROLE_FORBIDDEN"
            title="缺少业务项目接入与治理查看权限"
            description="仅平台管理员（PLATFORM_ADMIN）可执行项目接入、凭据轮换与启停；审计、运维或项目管理员可只读查看已授权项目，普通研发身份不展示项目接入配置与内网地址。"
            testId="onboarding-forbidden-banner"
          />
        )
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

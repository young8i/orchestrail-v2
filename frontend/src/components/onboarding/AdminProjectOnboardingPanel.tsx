import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import type { ReadOnlyApiClient } from '../../api/client';
import { ApiError } from '../../api/errors';
import type {
  AdminProjectDetail,
  AdminProjectListResponse,
  AdminProjectSummary,
} from '../../api/projectOnboardingTypes';
import type { DirtyDraftGuard, WorkspaceWriteActions } from '../../state/workspaceTypes';
import { GuardBanner } from '../GuardBanner';
import { ProjectReposSummaryCard } from '../ProjectReposSummaryCard';
import { ViewSkeleton } from '../ViewSkeleton';
import { AdminProjectListTable, type ProjectRowAction } from './AdminProjectListTable';
import { AdminProjectVerifyCard } from './AdminProjectVerifyCard';
import { isProtectedProject, toProjectReadinessSummary } from './onboardingHelpers';
import { projectVerification, useVerificationTime } from './onboardingVerification';

const AdminProjectWizardDrawer = lazy(() =>
  import('./AdminProjectWizardDrawer').then((m) => ({ default: m.AdminProjectWizardDrawer })),
);
const AdminProjectRotateModal = lazy(() =>
  import('./AdminProjectRotateModal').then((m) => ({ default: m.AdminProjectRotateModal })),
);
const AdminProjectLifecycleModal = lazy(() =>
  import('./AdminProjectLifecycleModal').then((m) => ({ default: m.AdminProjectLifecycleModal })),
);

export interface AdminProjectOnboardingPanelProps {
  canManage: boolean;
  connectionLocked: boolean;
  apiClient: ReadOnlyApiClient;
  writeActions: WorkspaceWriteActions;
  registerDirtyGuard: (guard: DirtyDraftGuard | null) => void;
  onRefreshGlobal: () => Promise<void>;
}

export function AdminProjectOnboardingPanel({
  canManage,
  connectionLocked,
  apiClient,
  writeActions,
  registerDirtyGuard,
  onRefreshGlobal,
}: AdminProjectOnboardingPanelProps) {
  const [listData, setListData] = useState<AdminProjectListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState<ApiError | null>(null);
  const [selectedDetail, setSelectedDetail] = useState<AdminProjectDetail | null>(null);
  const selectedId = selectedDetail?.project_id ?? null;
  const [detailLoading, setDetailLoading] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [enabling, setEnabling] = useState(false);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const [wizardState, setWizardState] = useState<{
    open: boolean;
    mode: 'create' | 'edit';
    step: 1 | 2 | 3;
  }>({ open: false, mode: 'create', step: 1 });
  const [rotateOpen, setRotateOpen] = useState(false);
  const [lifecycleMode, setLifecycleMode] = useState<'disable' | 'withdraw' | null>(null);

  const loadDetail = useCallback(
    async (projectId: string): Promise<AdminProjectDetail | null> => {
      setDetailLoading(true);
      setVerifyError(null);
      try {
        const detail = await apiClient.getAdminProjectDetail(projectId);
        setSelectedDetail(detail);
        return detail;
      } catch (err) {
        if (err instanceof ApiError) setListError(err);
        return null;
      } finally {
        setDetailLoading(false);
      }
    },
    [apiClient],
  );

  const loadList = useCallback(
    async (preserveSelected?: string | null) => {
      setLoading(true);
      setListError(null);
      try {
        const res = await apiClient.getAdminProjects();
        setListData(res);
        const targetId =
          preserveSelected ??
          selectedId ??
          res.items.find((i) => !isProtectedProject(i))?.project_id ??
          res.items[0]?.project_id ??
          null;
        if (targetId && res.items.some((i) => i.project_id === targetId)) {
          await loadDetail(targetId);
        } else {
          setSelectedDetail(null);
        }
      } catch (err) {
        if (err instanceof ApiError) setListError(err);
      } finally {
        setLoading(false);
      }
    },
    [apiClient, loadDetail, selectedId],
  );

  useEffect(() => {
    void loadList();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const items = (listData?.items ?? []).map((item) =>
    item.project_id === selectedDetail?.project_id ? selectedDetail : item,
  );
  const now = useVerificationTime(items);

  if (listError?.code === 'ROLE_FORBIDDEN') {
    return (
      <GuardBanner
        variant="forbidden"
        code="ROLE_FORBIDDEN"
        title="缺少业务项目接入与治理查看权限"
        description={listError.guidance}
        testId="onboarding-forbidden-banner"
      />
    );
  }

  const effectiveCanManage = canManage && (listData ? listData.can_manage : true);
  const actionsLocked = connectionLocked || loading || detailLoading || Boolean(listError);
  const allowedOrigins = listData?.allowed_intranet_http_origins ?? [];
  const businessCount = items.filter((p) => !isProtectedProject(p)).length;

  const handleRunVerify = async (target: AdminProjectDetail) => {
    setVerifying(true);
    setVerifyError(null);
    try {
      await writeActions.verifyAdminProject(target.project_id, {});
      await loadList(target.project_id);
    } catch (err) {
      if (err instanceof ApiError) {
        setVerifyError(`${err.code}：${err.userMessage} ${err.guidance}`);
      } else {
        setVerifyError('Step-1 只读连通测试异常中断，请稍后重试。');
      }
    } finally {
      setVerifying(false);
    }
  };

  const handleEnableSimulation = async (target: AdminProjectDetail) => {
    if (!projectVerification(target, effectiveCanManage, Date.now()).canEnable) return;
    setEnabling(true);
    setVerifyError(null);
    try {
      await writeActions.transitionAdminProjectLifecycle(target.project_id, {
        action: 'ENABLE_SIMULATION',
        expected_config_version: target.config_version,
        reason: 'Step-1 只读核验全绿，启用 SIMULATION 试点',
        confirm_project_id: null,
      });
      await Promise.all([loadList(target.project_id), onRefreshGlobal()]);
    } catch (err) {
      if (err instanceof ApiError) {
        setVerifyError(`${err.code}：${err.userMessage} ${err.guidance}`);
      }
    } finally {
      setEnabling(false);
    }
  };

  const handleRowAction = async (item: AdminProjectSummary, action: ProjectRowAction) => {
    const detail =
      selectedDetail?.project_id === item.project_id
        ? selectedDetail
        : await loadDetail(item.project_id);
    if (!detail) return;
    if (action === 'edit') setWizardState({ open: true, mode: 'edit', step: 1 });
    else if (action === 'rotate') setRotateOpen(true);
    else if (action === 'disable') setLifecycleMode('disable');
    else if (action === 'withdraw') setLifecycleMode('withdraw');
    else if (action === 'verify') await handleRunVerify(detail);
    else if (action === 'enable') await handleEnableSimulation(detail);
  };

  return (
    <div className="stack-20" data-testid="admin-project-onboarding-panel">
      <div className="section-bar" style={{ marginBottom: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <h2 className="section-title">业务项目与仓库接入台账</h2>
          <span className="code-chip mono">已接入 {businessCount} 个业务项目</span>
          <span className="badge badge-sim">默认锁定 SIMULATION · 0 远端写入</span>
          {effectiveCanManage && allowedOrigins.length > 0 ? (
            <span className="badge badge-neutral" data-testid="allowlist-fence-chip">
              运维附加内网 HTTP 收紧：{allowedOrigins.length} 个精确原点
            </span>
          ) : null}
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="refresh-onboarding-list-btn"
            disabled={loading}
            onClick={() => void loadList(selectedId)}
          >
            刷新台账
          </button>
          {effectiveCanManage ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              data-testid="open-create-project-wizard-btn"
              disabled={connectionLocked}
              onClick={() => setWizardState({ open: true, mode: 'create', step: 1 })}
            >
              + 接入业务项目
            </button>
          ) : null}
        </div>
      </div>

      {!effectiveCanManage ? (
        <GuardBanner
          variant="readonly"
          title="已授权项目只读视图（无写权限）"
          description="当前账号仅具已授权项目只读查看权限，新建、轮换与启停仅限 PLATFORM_ADMIN 执行；不展示可选运维附加围栏与成员目录。"
          testId="onboarding-readonly-banner"
        />
      ) : null}

      {listError ? (
        <GuardBanner
          variant="error"
          code={listError.code}
          title={listError.userMessage}
          description={listError.guidance}
          testId="onboarding-list-error"
        />
      ) : null}

      {loading && items.length === 0 ? (
        <ViewSkeleton variant="panel" label="正在加载项目接入治理台账..." />
      ) : (
        <AdminProjectListTable
          items={items}
          selectedId={selectedId}
          now={now}
          effectiveCanManage={effectiveCanManage}
          connectionLocked={actionsLocked}
          verifying={verifying}
          enabling={enabling}
          onAction={(item, action) => void handleRowAction(item, action)}
        />
      )}

      {detailLoading ? (
        <ViewSkeleton variant="panel" label="正在加载选中项目的脱敏详情..." />
      ) : selectedDetail ? (
        <div className="stack-16" data-testid="onboarding-selected-detail">
          <ProjectReposSummaryCard readiness={toProjectReadinessSummary(selectedDetail)} />
          {!isProtectedProject(selectedDetail) ? (
            <AdminProjectVerifyCard
              detail={selectedDetail}
              now={now}
              verifying={verifying}
              enabling={enabling}
              canManage={effectiveCanManage}
              connectionLocked={actionsLocked}
              verifyError={verifyError}
              onRunVerify={() => handleRunVerify(selectedDetail)}
              onEnableSimulation={() => handleEnableSimulation(selectedDetail)}
              onJumpEdit={(targetStep) => setWizardState({ open: true, mode: 'edit', step: targetStep })}
              onOpenRotate={() => setRotateOpen(true)}
            />
          ) : (
            <div className="callout-strip" data-testid="protected-project-readonly-note">
              内置演示项目 <strong className="mono">{selectedDetail.project_id}</strong> 受不可变保护，仅提供只读摘要，严禁编辑、轮换或撤出。
            </div>
          )}
        </div>
      ) : null}

      {wizardState.open ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载三步接入向导..." />}>
          <AdminProjectWizardDrawer
            open={wizardState.open}
            mode={wizardState.mode}
            initialStep={wizardState.step}
            editingDetail={wizardState.mode === 'edit' ? selectedDetail : null}
            allowedIntranetOrigins={allowedOrigins}
            availableNodes={listData?.available_nodes ?? []}
            availableMembers={listData?.available_members ?? []}
            connectionLocked={connectionLocked}
            busy={writeActions.writeBusy}
            registerDirtyGuard={registerDirtyGuard}
            onCreate={writeActions.createAdminProject}
            onUpdate={writeActions.updateAdminProject}
            onInspectRemote={(mode, pid, body) =>
              mode === 'edit' && pid
                ? writeActions.inspectAdminProjectRemote(pid, body)
                : writeActions.inspectDraftProjectRemote(body)
            }
            onReloadDetail={loadDetail}
            onRequestRotate={() => setRotateOpen(true)}
            onSaved={(saved) => {
              setWizardState({ open: false, mode: 'create', step: 1 });
              void loadList(saved.project_id);
            }}
            onClose={() => setWizardState({ open: false, mode: 'create', step: 1 })}
          />
        </Suspense>
      ) : null}

      {rotateOpen && selectedDetail ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载双机器人令牌轮换弹窗..." />}>
          <AdminProjectRotateModal
            open={rotateOpen}
            detail={selectedDetail}
            connectionLocked={connectionLocked}
            busy={writeActions.writeBusy}
            onRotate={writeActions.rotateProjectCredentials}
            onReloadDetail={loadDetail}
            onCompleted={(updated) => {
              setRotateOpen(false);
              void Promise.all([loadList(updated.project_id), onRefreshGlobal()]);
            }}
            onClose={() => setRotateOpen(false)}
          />
        </Suspense>
      ) : null}

      {lifecycleMode && selectedDetail ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载生命周期确认弹窗..." />}>
          <AdminProjectLifecycleModal
            mode={lifecycleMode}
            detail={selectedDetail}
            connectionLocked={connectionLocked}
            busy={writeActions.writeBusy}
            onLifecycle={writeActions.transitionAdminProjectLifecycle}
            onReloadDetail={loadDetail}
            onCompleted={(updated) => {
              setLifecycleMode(null);
              void Promise.all([loadList(updated.project_id), onRefreshGlobal()]);
            }}
            onClose={() => setLifecycleMode(null)}
          />
        </Suspense>
      ) : null}
    </div>
  );
}

export default AdminProjectOnboardingPanel;

import { lazy, Suspense, useEffect, useState } from 'react';
import type { NavView } from './api/types';
import { AppSidebar } from './components/AppSidebar';
import { AppTopbar } from './components/AppTopbar';
import { GuardBanner } from './components/GuardBanner';
import { UnauthenticatedView } from './components/UnauthenticatedView';
import { UnsavedLeaveDialog } from './components/UnsavedLeaveDialog';
import { ViewSkeleton } from './components/ViewSkeleton';
import {
  useWorkspace,
  WorkspaceProvider,
  type WorkspaceProviderProps,
} from './state/workspaceStore';

const WorkbenchView = lazy(() =>
  import('./views/WorkbenchView').then((m) => ({ default: m.WorkbenchView })),
);
const TaskComposerView = lazy(() =>
  import('./views/TaskComposerView').then((m) => ({ default: m.TaskComposerView })),
);
const TaskDetailView = lazy(() =>
  import('./views/TaskDetailView').then((m) => ({ default: m.TaskDetailView })),
);
const DeliveryCenterView = lazy(() =>
  import('./views/DeliveryCenterView').then((m) => ({ default: m.DeliveryCenterView })),
);
const ProjectSpaceView = lazy(() =>
  import('./views/ProjectSpaceView').then((m) => ({ default: m.ProjectSpaceView })),
);
const AdminCenterView = lazy(() =>
  import('./views/AdminCenterView').then((m) => ({ default: m.AdminCenterView })),
);

function WorkspaceShell() {
  const {
    authSession,
    authReady,
    authBusy,
    authError,
    oidcCallbackError,
    health,
    knownSandboxActors,
    activeView,
    activeTaskId,
    inbox,
    tasks,
    deliveries,
    projects,
    selectedProjectId,
    projectReadiness,
    sseState,
    sseMeta,
    isConnectionLocked,
    needsAuthoritativeSync,
    globalError,
    pendingNavIntent,
    writeActions,
    setActiveView,
    confirmLeaveWithSave,
    confirmLeaveDiscard,
    cancelLeaveDialog,
    switchSandboxActor,
    loginWithCookie,
    logout,
    reconnectSse,
    refreshAll,
    dismissError,
  } = useWorkspace();

  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setDrawerOpen(false);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const handleNav = (view: NavView) => {
    setActiveView(view);
    setDrawerOpen(false);
  };

  const actor = authSession.actor;
  const isTaskMasterDetail =
    authReady && authSession.authenticated && Boolean(actor) && activeView === 'task';

  const renderActiveRoute = () => {
    switch (activeView) {
      case 'workbench':
        return <WorkbenchView />;
      case 'create':
        return <TaskComposerView />;
      case 'task':
        return <TaskDetailView />;
      case 'delivery':
        return <DeliveryCenterView />;
      case 'project':
        return <ProjectSpaceView />;
      case 'admin':
        return <AdminCenterView />;
    }
  };

  const renderView = () => {
    if (!authReady) {
      return <div className="empty-state">正在校验登录会话与权限状态...</div>;
    }

    if (!authSession.authenticated || !actor) {
      return (
        <UnauthenticatedView
          authSession={authSession}
          health={health}
          authBusy={authBusy}
          authError={authError}
          oidcCallbackError={oidcCallbackError}
          onLoginWithCookie={loginWithCookie}
          onRefresh={refreshAll}
        />
      );
    }

    return (
      <Suspense fallback={<ViewSkeleton variant="page" label="正在加载当前工作区视图..." />}>
        {renderActiveRoute()}
      </Suspense>
    );
  };

  return (
    <>
      <div
        className={`drawer-backdrop ${drawerOpen ? 'open' : ''}`}
        onClick={() => setDrawerOpen(false)}
        aria-hidden={!drawerOpen}
      />

      <div className="app-shell">
        <AppSidebar
          drawerOpen={drawerOpen}
          activeView={activeView}
          actor={actor}
          milestone={authSession.milestone}
          capabilities={authSession.capabilities}
          inboxCount={inbox.length}
          tasksCount={tasks.length}
          deliveriesCount={deliveries.length}
          authMode={authSession.mode}
          authBusy={authBusy}
          onNavigate={handleNav}
          onLogout={logout}
        />

        <div className="main-col">
          <AppTopbar
            activeView={activeView}
            activeTaskId={activeTaskId}
            activeProjectName={
              projectReadiness?.name ??
              projects.find((p) => p.project_id === selectedProjectId)?.name ??
              null
            }
            authSession={authSession}
            authBusy={authBusy}
            knownSandboxActors={knownSandboxActors}
            inboxCount={inbox.length}
            isConnectionLocked={isConnectionLocked}
            drawerOpen={drawerOpen}
            onToggleDrawer={() => setDrawerOpen((prev) => !prev)}
            onNavigateWorkbench={() => handleNav('workbench')}
            onSwitchSandboxActor={switchSandboxActor}
            onLogout={logout}
          />

          <main
            className={isTaskMasterDetail ? 'content content-bleed' : 'content'}
            tabIndex={-1}
          >
            {isConnectionLocked ? (
              <div className={isTaskMasterDetail ? 'global-banner-pad' : ''}>
                <GuardBanner
                  variant="disconnected"
                  title="连接已断开 · 待同步"
                  description={
                    sseState === 'connected' && needsAuthoritativeSync
                      ? '实时事件流已重连，正在重新拉取服务端权威状态；同步确认完成前所有决策/提交按钮保持禁用。'
                      : `与服务端实时事件流已断开（第 ${sseMeta.attempt} 次重连${sseMeta.nextRetryMs ? ` · 约 ${Math.max(1, Math.round(sseMeta.nextRetryMs / 1000))}s 后重试` : ''}）。已全局禁用所有决策与提交按钮，仅当重连且重新拉取服务端权威状态成功后解除。`
                  }
                  action={
                    <button type="button" className="btn btn-secondary btn-sm" onClick={reconnectSse}>
                      立即重连并同步
                    </button>
                  }
                  testId="sse-disconnect-banner"
                />
              </div>
            ) : null}

            {globalError ? (
              <div className={isTaskMasterDetail ? 'global-banner-pad' : ''}>
                <GuardBanner
                  variant={globalError.isReadOnlyBlocked ? 'readonly' : 'error'}
                  code={`${globalError.status || 'NET'} · ${globalError.code}${globalError.operationId ? ` · ${globalError.operationId}` : ''}`}
                  title={globalError.userMessage}
                  description={
                    globalError.details?.missing_items && globalError.details.missing_items.length > 0
                      ? `${globalError.guidance} 缺失项：${globalError.details.missing_items.join('、')}`
                      : globalError.guidance
                  }
                  action={
                    <>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => void refreshAll()}
                      >
                        重试刷新
                      </button>
                      <button type="button" className="btn btn-subtle btn-sm" onClick={dismissError}>
                        忽略提示
                      </button>
                    </>
                  }
                  testId="global-error-banner"
                />
              </div>
            ) : null}

            {renderView()}
          </main>
        </div>
      </div>

      <UnsavedLeaveDialog
        open={Boolean(pendingNavIntent)}
        label={pendingNavIntent?.label ?? '当前草稿'}
        hideSaveAction={Boolean(pendingNavIntent?.hideSaveAction)}
        busy={writeActions.writeBusy}
        connectionLocked={isConnectionLocked}
        onSaveAndLeave={confirmLeaveWithSave}
        onDiscardAndLeave={confirmLeaveDiscard}
        onCancel={cancelLeaveDialog}
      />
    </>
  );
}

export function App(props: Omit<WorkspaceProviderProps, 'children'> = {}) {
  return (
    <WorkspaceProvider {...props}>
      <WorkspaceShell />
    </WorkspaceProvider>
  );
}

export default App;

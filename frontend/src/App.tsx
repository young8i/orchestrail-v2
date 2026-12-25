import { useEffect, useState } from 'react';
import { GuardBanner } from './components/GuardBanner';
import {
  AdminIcon,
  BrandIcon,
  DeliveryIcon,
  MenuIcon,
  ProjectIcon,
  TaskIcon,
  WorkbenchIcon,
} from './components/Icons';
import { useWorkspace, WorkspaceProvider, type WorkspaceProviderProps } from './state/workspaceStore';
import type { NavView } from './api/types';
import { AdminCenterView } from './views/AdminCenterView';
import { DeliveryCenterView } from './views/DeliveryCenterView';
import { ProjectSpaceView } from './views/ProjectSpaceView';
import { TaskDetailView } from './views/TaskDetailView';
import { WorkbenchView } from './views/WorkbenchView';

function WorkspaceShell() {
  const {
    authSession,
    authReady,
    knownSandboxActors,
    activeView,
    activeTaskId,
    inbox,
    tasks,
    deliveries,
    sseState,
    sseMeta,
    isConnectionLocked,
    needsAuthoritativeSync,
    globalError,
    setActiveView,
    switchSandboxActor,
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
  const hasGovernanceCapability =
    authSession.capabilities.can_trigger_emergency_halt ||
    authSession.capabilities.can_verify_ops_safe_stop ||
    authSession.capabilities.can_review_quarantine ||
    authSession.capabilities.can_view_audit_logs;

  const renderBreadcrumb = () => {
    switch (activeView) {
      case 'workbench':
        return (
          <>
            <strong>工作台</strong>
            <span className="breadcrumb-prefix">/ {actor?.name ?? '本人'}的本人待办</span>
          </>
        );
      case 'task':
        return (
          <>
            <span className="breadcrumb-prefix">研发任务 /</span>
            <strong className="mono">{activeTaskId ?? '未选择'}</strong>
          </>
        );
      case 'delivery':
        return (
          <>
            <strong>交付中心</strong>
            <span className="breadcrumb-prefix">/ 本人逐仓结果</span>
          </>
        );
      case 'project':
        return (
          <>
            <strong>项目空间</strong>
            <span className="breadcrumb-prefix">/ 核心商城项目</span>
          </>
        );
      case 'admin':
        return (
          <>
            <strong>管理中心</strong>
            <span className="breadcrumb-prefix">/ 只读运维与审计</span>
          </>
        );
    }
  };

  const renderView = () => {
    if (!authReady) {
      return <div className="empty-state">正在校验登录会话与权限状态...</div>;
    }

    if (!authSession.authenticated || !actor) {
      return (
        <div className="stack-16" data-testid="unauthenticated-view">
          <GuardBanner
            variant="error"
            code="UNAUTHENTICATED"
            title="未登录或会话已过期（HTTP 401）"
            description="Orchestrail V2 默认拒绝未认证访问。请通过企业 OAuth / Cookie 会话重新登录后再访问工作台。"
            action={
              authSession.loginUrl ? (
                <a className="btn btn-primary btn-sm" href={authSession.loginUrl}>
                  前往登录 ↗
                </a>
              ) : (
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
                  重新校验会话
                </button>
              )
            }
          />
        </div>
      );
    }

    switch (activeView) {
      case 'workbench':
        return <WorkbenchView />;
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

  return (
    <>
      <div
        className={`drawer-backdrop ${drawerOpen ? 'open' : ''}`}
        onClick={() => setDrawerOpen(false)}
        aria-hidden={!drawerOpen}
      />

      <div className="app-shell">
        <aside className={`sidebar ${drawerOpen ? 'open' : ''}`} aria-label="主导航">
          <div className="brand">
            <span className="brand-mark" aria-hidden="true">
              <BrandIcon size={14} />
            </span>
            <span className="brand-name">Orchestrail</span>
            <span className="brand-tag">V2</span>
          </div>

          <nav className="nav-group" aria-label="本人工作区">
            <div className="nav-label">本人工作区</div>
            <button
              type="button"
              className={`nav-item ${activeView === 'workbench' ? 'active' : ''}`}
              aria-current={activeView === 'workbench' ? 'page' : undefined}
              data-nav="workbench"
              onClick={() => handleNav('workbench')}
            >
              <WorkbenchIcon size={16} />
              <span>工作台</span>
              <span className="nav-badge">{inbox.length}</span>
            </button>
            <button
              type="button"
              className={`nav-item ${activeView === 'task' ? 'active' : ''}`}
              aria-current={activeView === 'task' ? 'page' : undefined}
              data-nav="task"
              onClick={() => handleNav('task')}
            >
              <TaskIcon size={16} />
              <span>研发任务</span>
              <span className="nav-badge">{tasks.length}</span>
            </button>
            <button
              type="button"
              className={`nav-item ${activeView === 'delivery' ? 'active' : ''}`}
              aria-current={activeView === 'delivery' ? 'page' : undefined}
              data-nav="delivery"
              onClick={() => handleNav('delivery')}
            >
              <DeliveryIcon size={16} />
              <span>交付中心</span>
              <span className="nav-badge">{deliveries.length}</span>
            </button>
          </nav>

          <nav className="nav-group" aria-label="项目与管理">
            <div className="nav-label">项目与运维</div>
            <button
              type="button"
              className={`nav-item ${activeView === 'project' ? 'active' : ''}`}
              aria-current={activeView === 'project' ? 'page' : undefined}
              data-nav="project"
              onClick={() => handleNav('project')}
            >
              <ProjectIcon size={16} />
              <span>项目空间</span>
            </button>
            <button
              type="button"
              className={`nav-item ${activeView === 'admin' ? 'active' : ''}`}
              aria-current={activeView === 'admin' ? 'page' : undefined}
              data-nav="admin"
              onClick={() => handleNav('admin')}
            >
              <AdminIcon size={16} />
              <span>管理中心</span>
              <span className="nav-badge">{hasGovernanceCapability ? '治理' : '只读'}</span>
            </button>
          </nav>

          <div className="sidebar-footer">
            {actor ? (
              <div className="actor-row">
                <span className={`avatar ${actor.id === 'li' ? 'li' : ''}`}>
                  {actor.name.slice(0, 1)}
                </span>
                <div className="actor-meta">
                  <div className="actor-name">{actor.name}</div>
                  <div className="actor-role">{actor.dept}</div>
                </div>
              </div>
            ) : null}
            <div className="sidebar-note">
              V2-1 只读模式 · 零执行启动与零外部写入
            </div>
          </div>
        </aside>

        <div className="main-col">
          <header className="topbar">
            <div className="topbar-left">
              <button
                type="button"
                className="menu-btn"
                aria-label="打开导航菜单"
                aria-expanded={drawerOpen}
                onClick={() => setDrawerOpen((prev) => !prev)}
              >
                <MenuIcon size={16} />
              </button>
              <div className="breadcrumb">{renderBreadcrumb()}</div>
            </div>

            <div className="topbar-controls">
              {isConnectionLocked ? (
                <span className="badge badge-warn" data-testid="topbar-disconnect-badge">
                  连接已断开 · 待同步
                </span>
              ) : null}

              {authSession.mode === 'sandbox_header' ? (
                <div className="sandbox-pill" role="group" aria-label="切换 V2-1 联调账号">
                  <span className="sandbox-label">联调账号</span>
                  {knownSandboxActors.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`seg-btn ${actor?.id === item.id ? 'active' : ''}`}
                      data-actor-switch={item.id}
                      onClick={() => switchSandboxActor(item.id)}
                    >
                      {item.name}
                    </button>
                  ))}
                </div>
              ) : actor ? (
                <span className="badge badge-neutral">
                  Cookie 会话 · {actor.name}
                </span>
              ) : null}
            </div>
          </header>

          <main className="content" tabIndex={-1}>
            {isConnectionLocked ? (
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
            ) : null}

            {globalError ? (
              <GuardBanner
                variant="error"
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
            ) : null}

            {renderView()}
          </main>
        </div>
      </div>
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

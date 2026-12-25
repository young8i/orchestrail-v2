import type { Actor, AuthSession, NavView } from '../api/types';
import { MenuIcon } from './Icons';

export interface AppTopbarProps {
  activeView: NavView;
  activeTaskId: string | null;
  authSession: AuthSession;
  authBusy: boolean;
  knownSandboxActors: Actor[];
  inboxCount: number;
  isConnectionLocked: boolean;
  drawerOpen: boolean;
  onToggleDrawer: () => void;
  onNavigateWorkbench: () => void;
  onSwitchSandboxActor: (actorId: string) => void;
  onLogout: () => Promise<void>;
}

export function AppTopbar({
  activeView,
  activeTaskId,
  authSession,
  authBusy,
  knownSandboxActors,
  inboxCount,
  isConnectionLocked,
  drawerOpen,
  onToggleDrawer,
  onNavigateWorkbench,
  onSwitchSandboxActor,
  onLogout,
}: AppTopbarProps) {
  const actor = authSession.actor;

  const renderBreadcrumb = () => {
    switch (activeView) {
      case 'workbench':
        return (
          <>
            <strong>工作台</strong>
            <span className="breadcrumb-prefix">/ {actor?.name ?? '本人'}的本人待办</span>
          </>
        );
      case 'create':
        return (
          <>
            <span className="breadcrumb-prefix">工作台 /</span>
            <strong>新建任务与准入草稿</strong>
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
            <span className="breadcrumb-prefix">/ 受控治理与审计</span>
          </>
        );
    }
  };

  return (
    <header className="topbar">
      <div className="topbar-left">
        <button
          type="button"
          className="menu-btn"
          aria-label="打开导航菜单"
          aria-expanded={drawerOpen}
          onClick={onToggleDrawer}
        >
          <MenuIcon size={16} />
        </button>
        <div className="breadcrumb">{renderBreadcrumb()}</div>
      </div>

      <div className="topbar-controls">
        {actor ? (
          <button
            type="button"
            className="badge badge-accent"
            data-testid="topbar-inbox-pill"
            onClick={onNavigateWorkbench}
            title="当前本人待办数量，跨入口实时同步"
          >
            待办 <span className="mono">{inboxCount}</span>
          </button>
        ) : null}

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
                onClick={() => onSwitchSandboxActor(item.id)}
              >
                {item.name}
              </button>
            ))}
          </div>
        ) : actor ? (
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
            <span className="badge badge-neutral" data-testid="cookie-session-badge">
              Cookie 会话 · {actor.name}
            </span>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={authBusy}
              data-testid="logout-btn"
              onClick={() => void onLogout()}
            >
              {authBusy ? '退出中...' : '退出登录'}
            </button>
          </div>
        ) : null}
      </div>
    </header>
  );
}

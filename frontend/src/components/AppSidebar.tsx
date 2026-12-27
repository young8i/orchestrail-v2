import type { Actor, NavView, UserCapabilities } from '../api/types';
import {
  AdminIcon,
  BrandIcon,
  DeliveryIcon,
  ProjectIcon,
  TaskIcon,
  WorkbenchIcon,
} from './Icons';

export interface AppSidebarProps {
  drawerOpen: boolean;
  activeView: NavView;
  actor: Actor | null;
  milestone: string;
  capabilities: UserCapabilities;
  inboxCount: number;
  tasksCount: number;
  deliveriesCount: number;
  authMode?: string;
  authBusy?: boolean;
  onNavigate: (view: NavView) => void;
  onLogout?: () => Promise<void>;
}

function formatMilestoneNote(milestone: string): string {
  if (milestone === 'V2-1') return 'V2-1 只读模式 · 零执行与零外部写入';
  if (milestone === 'V2-2') return 'V2-2 受控开发验证 · 模拟交付模式';
  return '实时已连接 · 仅展示本人负责任务';
}

export function AppSidebar({
  drawerOpen,
  activeView,
  actor,
  milestone,
  capabilities,
  inboxCount,
  tasksCount,
  deliveriesCount,
  authMode,
  authBusy = false,
  onNavigate,
  onLogout,
}: AppSidebarProps) {
  const hasGovernanceCapability =
    capabilities.can_trigger_emergency_halt ||
    capabilities.can_verify_ops_safe_stop ||
    capabilities.can_review_quarantine ||
    capabilities.can_view_audit_logs;

  return (
    <aside className={`sidebar ${drawerOpen ? 'open' : ''}`} aria-label="主导航">
      <div className="brand">
        <span className="brand-mark" aria-hidden="true">
          <BrandIcon size={15} />
        </span>
        <span className="brand-name">Orchestrail</span>
        <span className="brand-tag">V2</span>
      </div>

      <nav className="nav-group" aria-label="本人工作区">
        <div className="nav-label">本人工作区</div>
        <button
          type="button"
          className={`nav-item ${activeView === 'workbench' || activeView === 'create' ? 'active' : ''}`}
          aria-current={activeView === 'workbench' ? 'page' : undefined}
          aria-label={`工作台（${inboxCount} 项待办）`}
          title={`工作台（待办 ${inboxCount}）`}
          data-nav="workbench"
          onClick={() => onNavigate('workbench')}
        >
          <WorkbenchIcon size={17} />
          <span className="nav-text">工作台</span>
          <span
            className={`nav-badge ${inboxCount > 0 ? 'has-count' : ''}`}
            data-testid="sidebar-inbox-count"
          >
            {inboxCount}
          </span>
        </button>

        <button
          type="button"
          className={`nav-item ${activeView === 'task' ? 'active' : ''}`}
          aria-current={activeView === 'task' ? 'page' : undefined}
          aria-label={`研发任务（${tasksCount} 项）`}
          title={`研发任务（${tasksCount}）`}
          data-nav="task"
          onClick={() => onNavigate('task')}
        >
          <TaskIcon size={17} />
          <span className="nav-text">研发任务</span>
          <span className="nav-badge" data-testid="sidebar-tasks-count">
            {tasksCount}
          </span>
        </button>

        <button
          type="button"
          className={`nav-item ${activeView === 'delivery' ? 'active' : ''}`}
          aria-current={activeView === 'delivery' ? 'page' : undefined}
          aria-label={`交付中心（${deliveriesCount} 项）`}
          title={`交付中心（${deliveriesCount}）`}
          data-nav="delivery"
          onClick={() => onNavigate('delivery')}
        >
          <DeliveryIcon size={17} />
          <span className="nav-text">交付中心</span>
          <span className="nav-badge">{deliveriesCount}</span>
        </button>
      </nav>

      <nav className="nav-group" aria-label="项目与管理">
        <div className="nav-label">项目与运维</div>
        <button
          type="button"
          className={`nav-item ${activeView === 'project' ? 'active' : ''}`}
          aria-current={activeView === 'project' ? 'page' : undefined}
          aria-label="项目空间"
          title="项目空间"
          data-nav="project"
          onClick={() => onNavigate('project')}
        >
          <ProjectIcon size={17} />
          <span className="nav-text">项目空间</span>
        </button>

        <button
          type="button"
          className={`nav-item ${activeView === 'admin' ? 'active' : ''}`}
          aria-current={activeView === 'admin' ? 'page' : undefined}
          aria-label={`管理中心（${hasGovernanceCapability ? '治理' : '只读'}）`}
          title={`管理中心（${hasGovernanceCapability ? '治理' : '只读'}）`}
          data-nav="admin"
          onClick={() => onNavigate('admin')}
        >
          <AdminIcon size={17} />
          <span className="nav-text">管理中心</span>
          <span className="nav-badge nav-badge-text-only">
            {hasGovernanceCapability ? '治理' : '只读'}
          </span>
        </button>
      </nav>

      <div className="sidebar-footer">
        {actor ? (
          <div className="actor-row" title={`${actor.name} · ${actor.dept}`}>
            <span className={`avatar ${actor.id === 'li' ? 'li' : ''}`}>
              {actor.name.slice(0, 1)}
            </span>
            <div className="actor-meta">
              <div className="actor-name">{actor.name}</div>
              <div className="actor-role">{actor.dept}</div>
            </div>
          </div>
        ) : null}
        <div className="sidebar-note">{formatMilestoneNote(milestone)}</div>
        {actor && authMode !== 'sandbox_header' && onLogout ? (
          <button
            type="button"
            className="btn btn-secondary btn-sm sidebar-mobile-logout"
            disabled={authBusy}
            onClick={() => void onLogout()}
          >
            {authBusy ? '退出中...' : '退出登录'}
          </button>
        ) : null}
      </div>
    </aside>
  );
}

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
  onNavigate: (view: NavView) => void;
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
  onNavigate,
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
          <BrandIcon size={14} />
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
          data-nav="workbench"
          onClick={() => onNavigate('workbench')}
        >
          <WorkbenchIcon size={16} />
          <span>工作台</span>
          <span className="nav-badge" data-testid="sidebar-inbox-count">
            {inboxCount}
          </span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeView === 'task' ? 'active' : ''}`}
          aria-current={activeView === 'task' ? 'page' : undefined}
          data-nav="task"
          onClick={() => onNavigate('task')}
        >
          <TaskIcon size={16} />
          <span>研发任务</span>
          <span className="nav-badge" data-testid="sidebar-tasks-count">
            {tasksCount}
          </span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeView === 'delivery' ? 'active' : ''}`}
          aria-current={activeView === 'delivery' ? 'page' : undefined}
          data-nav="delivery"
          onClick={() => onNavigate('delivery')}
        >
          <DeliveryIcon size={16} />
          <span>交付中心</span>
          <span className="nav-badge">{deliveriesCount}</span>
        </button>
      </nav>

      <nav className="nav-group" aria-label="项目与管理">
        <div className="nav-label">项目与运维</div>
        <button
          type="button"
          className={`nav-item ${activeView === 'project' ? 'active' : ''}`}
          aria-current={activeView === 'project' ? 'page' : undefined}
          data-nav="project"
          onClick={() => onNavigate('project')}
        >
          <ProjectIcon size={16} />
          <span>项目空间</span>
        </button>
        <button
          type="button"
          className={`nav-item ${activeView === 'admin' ? 'active' : ''}`}
          aria-current={activeView === 'admin' ? 'page' : undefined}
          data-nav="admin"
          onClick={() => onNavigate('admin')}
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
          {milestone === 'V2-1'
            ? 'V2-1 只读模式 · 零执行启动与零外部写入'
            : 'V2-2 受控开发验证 · 零真实远端写入'}
        </div>
      </div>
    </aside>
  );
}

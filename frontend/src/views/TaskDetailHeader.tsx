import type {
  TaskDetailCore,
  TaskRevisionDetail,
  TaskSubTab,
} from '../api/types';
import type { NextRevisionDraftData, NextRevisionDraftRequest, SubmitRevisionRequest } from '../api/writeTypes';
import { TaskRevisionBar } from '../components/TaskRevisionBar';

export interface TaskDetailHeaderProps {
  task: TaskDetailCore;
  activeRevision: TaskRevisionDetail | null;
  currentRevision: TaskRevisionDetail | null;
  revisions: TaskRevisionDetail[];
  isViewingHistory: boolean;
  nextRevisionDraft: NextRevisionDraftData | null;
  sseState: string;
  needsAuthoritativeSync: boolean;
  isConnectionLocked: boolean;
  writeBusy: boolean;
  isOverdue: boolean;
  overdueDays: number;
  canShowReopen: boolean;
  tasksCount: number;
  tabs: Array<{ key: TaskSubTab; label: string }>;
  taskSubTab: TaskSubTab;
  onSelectTab: (tab: TaskSubTab) => void;
  onToggleMobileQueue: () => void;
  onOpenReopen: () => void;
  onSelectRevision: (revisionId: string | null) => Promise<void>;
  onSaveNextDraft: (body: NextRevisionDraftRequest) => Promise<void>;
  onSwitchNewRevision: (body: SubmitRevisionRequest) => Promise<void>;
}

function sseText(sseState: string, needsSync: boolean): { text: string; className: string } {
  if (sseState === 'revoked') return { text: '权限已撤销', className: 'st-danger' };
  if (sseState === 'reconnecting' || sseState === 'disconnected' || needsSync) {
    return { text: '连接断开 · 待同步', className: 'st-warn' };
  }
  if (sseState === 'connected') return { text: '实时已同步', className: 'st-ok' };
  if (sseState === 'connecting') return { text: '连接中', className: 'st-muted' };
  return { text: '实时空闲', className: 'st-muted' };
}

export function TaskDetailHeader({
  task,
  activeRevision,
  currentRevision,
  revisions,
  isViewingHistory,
  nextRevisionDraft,
  sseState,
  needsAuthoritativeSync,
  isConnectionLocked,
  writeBusy,
  isOverdue,
  overdueDays,
  canShowReopen,
  tasksCount,
  tabs,
  taskSubTab,
  onSelectTab,
  onToggleMobileQueue,
  onOpenReopen,
  onSelectRevision,
  onSaveNextDraft,
  onSwitchNewRevision,
}: TaskDetailHeaderProps) {
  const streamIndicator = sseText(sseState, needsAuthoritativeSync);

  return (
    <header className="task-white-header">
      <div className="task-header-top">
        <div style={{ minWidth: 0 }}>
          <div className="task-kicker">
            <span className="mono">{task.id}</span>
            <span>·</span>
            <span className="mono">{task.project_id}</span>
            {task.external_source ? (
              <>
                <span className="page-meta-extra">·</span>
                <span className="page-meta-extra mono">{task.external_source}</span>
              </>
            ) : null}
            {activeRevision?.pinned_policy_release_id ? (
              <>
                <span className="page-meta-extra">·</span>
                <span className="page-meta-extra mono">
                  {activeRevision.pinned_policy_release_id}
                </span>
              </>
            ) : null}
            <span>·</span>
            <span className={streamIndicator.className} data-testid="sse-status-badge">
              {streamIndicator.text}
            </span>
            {isOverdue ? (
              <span className="badge badge-warn" data-testid="task-overdue-badge">
                逾期 · 已等 {Math.max(10, overdueDays)} 天
              </span>
            ) : null}
          </div>
          <h1 className="page-title">{task.title}</h1>
        </div>

        {canShowReopen ? (
          <div className="task-header-tools">
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="open-reopen-task-btn"
              disabled={isConnectionLocked || writeBusy}
              onClick={onOpenReopen}
            >
              重开任务
            </button>
          </div>
        ) : null}
      </div>

      <div className="task-header-tabbar">
        <div className="sub-tabs" role="tablist" aria-label="任务详情视图切换">
          {tabs.map((tab) => (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={taskSubTab === tab.key}
              className={`sub-tab ${taskSubTab === tab.key ? 'active' : ''}`}
              data-task-tab={tab.key}
              onClick={() => onSelectTab(tab.key)}
            >
              {tab.label}
            </button>
          ))}
        </div>

        <div className="task-header-right-tools">
          <button
            type="button"
            className="btn btn-secondary btn-sm queue-toggle-btn"
            onClick={onToggleMobileQueue}
          >
            切换任务 ({tasksCount})
          </button>
          <TaskRevisionBar
            task={task}
            currentRevision={currentRevision}
            viewingRevision={activeRevision}
            revisions={revisions}
            isViewingHistory={isViewingHistory}
            nextRevisionDraft={nextRevisionDraft}
            connectionLocked={isConnectionLocked}
            writeBusy={writeBusy}
            compact
            onSelectRevision={onSelectRevision}
            onSaveNextDraft={onSaveNextDraft}
            onSwitchNewRevision={onSwitchNewRevision}
          />
        </div>
      </div>
    </header>
  );
}

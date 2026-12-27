import { useState } from 'react';
import type { Actor, InboxItem, TaskListItem } from '../api/types';

export interface TaskQueueSidebarProps {
  tasks: TaskListItem[];
  inbox: InboxItem[];
  activeTaskId: string | null;
  actor: Actor | null;
  isConnectionLocked: boolean;
  openMobile: boolean;
  onCloseMobile: () => void;
  onSelectTask: (taskId: string) => void;
}

type QueueFilter = 'todo' | 'all';

export function TaskQueueSidebar({
  tasks,
  inbox,
  activeTaskId,
  actor,
  isConnectionLocked,
  openMobile,
  onCloseMobile,
  onSelectTask,
}: TaskQueueSidebarProps) {
  const [filter, setFilter] = useState<QueueFilter>('all');

  const todoTaskIds = new Set(inbox.map((item) => item.task_id));
  const todoTasks = tasks.filter((t) => todoTaskIds.has(t.id));
  const visibleTasks = filter === 'todo' ? todoTasks : tasks;

  return (
    <>
      <div
        className={`queue-backdrop ${openMobile ? 'open' : ''}`}
        onClick={onCloseMobile}
        aria-hidden={!openMobile}
      />
      <aside
        className={`task-queue-rail ${openMobile ? 'open' : ''}`}
        aria-label="本人任务队列"
        data-testid="task-queue-sidebar"
      >
        <div className="queue-head">
          <span className="queue-title">研发任务</span>
          <span className="queue-owner-tag">本人负责</span>
        </div>

        <div className="queue-filters" role="tablist" aria-label="任务队列筛选">
          <button
            type="button"
            role="tab"
            aria-selected={filter === 'todo'}
            className={`queue-filter-tab ${filter === 'todo' ? 'active' : ''}`}
            onClick={() => setFilter('todo')}
          >
            待我处理 <span className="mono">{todoTasks.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={filter === 'all'}
            className={`queue-filter-tab ${filter === 'all' ? 'active' : ''}`}
            onClick={() => setFilter('all')}
          >
            全部任务 <span className="mono">{tasks.length}</span>
          </button>
        </div>

        <div className="queue-list">
          {visibleTasks.length === 0 ? (
            <div className="queue-empty">
              {filter === 'todo' ? '当前无待处理任务' : '暂无本人负责的任务'}
            </div>
          ) : (
            visibleTasks.map((item) => {
              const isActive = item.id === activeTaskId;
              const isCompleted =
                item.stage_label.includes('已完成') || item.stage_label.includes('已验收');
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`queue-item ${isActive ? 'active' : ''}`}
                  aria-current={isActive ? 'true' : undefined}
                  onClick={() => {
                    onSelectTask(item.id);
                    onCloseMobile();
                  }}
                >
                  <div className="queue-item-top">
                    <span className={`mono ${isActive ? 'st-accent' : 'st-muted'}`}>{item.id}</span>
                    <span
                      className={
                        item.access_revoked
                          ? 'st-danger'
                          : isCompleted
                            ? 'st-ok'
                            : isActive
                              ? 'st-accent'
                              : 'st-muted'
                      }
                    >
                      {item.stage_label}
                    </span>
                  </div>
                  <div className="queue-item-title">{item.title}</div>
                  <div className="queue-item-meta mono">
                    修复 {item.fix_rounds_used}/{item.fix_rounds_limit} · 执行 {item.runs_count} 次
                  </div>
                </button>
              );
            })
          )}
        </div>

        <div className="queue-foot">
          {actor ? (
            <div className="queue-foot-actor">
              {actor.name} · {actor.dept}
            </div>
          ) : null}
          <div className="queue-foot-status">
            {isConnectionLocked ? '连接已断开 · 待同步' : '实时已连接 · 仅展示本人负责任务'}
          </div>
        </div>
      </aside>
    </>
  );
}

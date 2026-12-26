import { useState } from 'react';
import { GuardBanner } from '../components/GuardBanner';
import { useWorkspace } from '../state/workspaceStore';

type AccessFilter = 'all' | 'todo' | 'revoked';

const STAGE_OPTIONS = [
  { value: '', label: '全部阶段' },
  { value: '草稿', label: '草稿 / 待准入' },
  { value: '待确认方案与用例', label: '待确认方案与用例' },
  { value: '待确认整单交付', label: '待确认整单交付' },
  { value: '待用户验收', label: '待用户验收' },
];

export function WorkbenchView() {
  const {
    authSession,
    inbox,
    tasks,
    taskQuery,
    taskPagination,
    loading,
    isConnectionLocked,
    openTask,
    openTaskComposer,
    setTaskQuery,
    refreshAll,
  } = useWorkspace();

  const [accessFilter, setAccessFilter] = useState<AccessFilter>('all');
  const [searchInput, setSearchInput] = useState(taskQuery.q ?? '');
  const [directTaskInput, setDirectTaskInput] = useState('');

  const actorName = authSession.actor?.name ?? '当前用户';
  const canCreateTask = authSession.capabilities.can_create_task;
  const isV21 = authSession.milestone === 'V2-1';

  const filteredTasks = tasks.filter((t) => {
    if (accessFilter === 'todo') return !t.access_revoked;
    if (accessFilter === 'revoked') return t.access_revoked;
    return true;
  });

  const totalPages = Math.max(1, Math.ceil(taskPagination.total / Math.max(1, taskPagination.page_size)));

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setTaskQuery({ q: searchInput.trim() || undefined, page: 1 });
  };

  const handleDirectInspect = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = directTaskInput.trim().toUpperCase();
    if (!cleaned) return;
    openTask(cleaned);
    setDirectTaskInput('');
  };

  return (
    <div className="stack-24" data-testid="view-workbench">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">{actorName}的工作台</h1>
          <div className="page-meta">
            <span>仅展示本人名下任务与待办（单人负责制 · 多人数据严格隔离）</span>
            <span className="code-chip">
              {isV21
                ? 'V2-1 只读核查'
                : authSession.milestone === 'V2-3'
                  ? 'V2-3 受控真实交付试点'
                  : 'V2-2 受控开发验证'}
            </span>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void refreshAll()}
          >
            刷新服务端状态
          </button>
          {canCreateTask ? (
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={isConnectionLocked}
              data-testid="new-task-btn"
              onClick={() => openTaskComposer(null)}
            >
              新建研发任务
            </button>
          ) : null}
        </div>
      </div>

      {isV21 ? (
        <GuardBanner
          variant="readonly"
          title="V2-1 只读任务工作区模式"
          description="当前页面数据全部来自服务端实时鉴权接口（/v2/inbox、/v2/tasks）。当前连接的后端处于只读里程碑阶段，写操作提交将返回友好提示，不触发执行或外部写入。"
        />
      ) : null}

      <section className="flat-section stack-12" aria-label="本人待办">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            本人待办（<span className="mono" data-testid="workbench-inbox-count">{inbox.length}</span> 项）
          </h2>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            与顶栏及任务详情共用同一 decision_id 实时同步
          </span>
        </div>

        {loading && inbox.length === 0 ? (
          <div className="empty-state">正在从服务端读取本人待办...</div>
        ) : inbox.length === 0 ? (
          <div className="empty-state">
            当前无待我决定事项（若相关任务已撤权，原待办仍保留在本人名下但不展示受限详情）。
          </div>
        ) : (
          <div className="todo-list" data-testid="workbench-inbox-list">
            {inbox.map((item) => (
              <article key={item.decision_id} className="todo-row">
                <div className="todo-row-main">
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                    <span className="code-chip">{item.task_id}</span>
                    <span className="code-chip">{item.run_id}</span>
                    <span className="badge badge-accent">{item.decision_type}</span>
                    <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      待办 #{item.todo_version}
                    </span>
                  </div>
                  <h3 className="todo-row-title">{item.title}</h3>
                  <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                    关联任务：{item.task_title}
                    {item.binding_hash ? (
                      <>
                        {' '}
                        · 绑定 <span className="mono">{item.binding_hash}</span>
                      </>
                    ) : null}
                  </div>
                </div>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() =>
                    openTask(
                      item.task_id,
                      item.decision_type === 'PLAN_CONFIRM' ||
                        item.decision_type === 'STEPS_SUPPLEMENT_CONFIRM'
                        ? 'plan'
                        : item.decision_type === 'DELIVERY_CONFIRM_REAL' ||
                            item.decision_type === 'DELIVERY_CONFIRM_SIMULATION' ||
                            item.decision_type === 'DELIVERY_CONFIRM'
                          ? 'delivery'
                          : item.decision_type === 'ACCEPTANCE_DECIDE' ||
                              item.decision_type === 'OWNER_ACCEPTANCE'
                            ? 'acceptance'
                            : 'overview',
                    )
                  }
                >
                  {isV21 ? '只读核对证据' : '前往核对并决定'}
                </button>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="flat-section stack-12" aria-label="本人研发任务列表">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            本人研发任务（<span className="mono">{taskPagination.total}</span> 项）
          </h2>
          <div className="filter-chips">
            <button
              type="button"
              className={`chip-btn ${accessFilter === 'all' ? 'active' : ''}`}
              onClick={() => setAccessFilter('all')}
            >
              全部（{tasks.length}）
            </button>
            <button
              type="button"
              className={`chip-btn ${accessFilter === 'todo' ? 'active' : ''}`}
              onClick={() => setAccessFilter('todo')}
            >
              正常可读
            </button>
            <button
              type="button"
              className={`chip-btn ${accessFilter === 'revoked' ? 'active' : ''}`}
              onClick={() => setAccessFilter('revoked')}
            >
              已撤权
            </button>
          </div>
        </div>

        <form className="search-toolbar" onSubmit={handleSearchSubmit}>
          <input
            className="input"
            style={{ flex: '1 1 220px' }}
            data-testid="workbench-search-input"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="按任务号或标题关键字搜索..."
            aria-label="搜索任务关键字"
          />
          <select
            className="input"
            style={{ width: 'auto', minWidth: 160 }}
            data-testid="workbench-stage-filter"
            aria-label="按阶段状态筛选"
            value={taskQuery.stage ?? ''}
            onChange={(e) =>
              setTaskQuery({ stage: e.target.value || undefined, page: 1 })
            }
          >
            {STAGE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>
          <button type="submit" className="btn btn-secondary btn-sm" data-testid="workbench-search-btn">
            搜索
          </button>
          {taskQuery.q || taskQuery.stage ? (
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              data-testid="workbench-reset-filter-btn"
              onClick={() => {
                setSearchInput('');
                setTaskQuery({ q: undefined, stage: undefined, page: 1 });
              }}
            >
              重置筛选
            </button>
          ) : null}
        </form>

        {filteredTasks.length === 0 ? (
          <div className="empty-state">当前筛选条件下暂无任务记录。</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>任务编号</th>
                  <th>任务标题</th>
                  <th>阶段状态</th>
                  <th>执行轮次</th>
                  <th>自动修复</th>
                  <th>版本</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {filteredTasks.map((task) => (
                  <tr key={task.id} className="clickable" data-task-row={task.id}>
                    <td className="mono">
                      <strong>{task.id}</strong>
                    </td>
                    <td>
                      <div style={{ fontWeight: 500 }}>{task.title}</div>
                      <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                        来源：{task.external_source}
                      </div>
                    </td>
                    <td>
                      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
                        <span
                          className={`badge ${task.access_revoked ? 'badge-danger' : 'badge-accent'}`}
                        >
                          {task.stage_label}
                        </span>
                        {task.is_overdue || (task.overdue_days ?? 0) >= 10 ? (
                          <span className="badge badge-warn">
                            逾期 · 已等 {Math.max(10, task.overdue_days ?? 10)} 天
                          </span>
                        ) : null}
                      </div>
                    </td>
                    <td className="mono">{task.runs_count} 次</td>
                    <td className="mono">
                      {task.fix_rounds_used}/{task.fix_rounds_limit}
                    </td>
                    <td className="mono">v{task.state_version}</td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={() => openTask(task.id)}
                      >
                        查看详情
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="pagination-bar" data-testid="workbench-pagination">
          <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            第 {taskPagination.page} / {totalPages} 页 · 共 {taskPagination.total} 条（每页{' '}
            {taskPagination.page_size} 条）
          </span>
          <div style={{ display: 'flex', gap: 8 }}>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={taskPagination.page <= 1}
              data-testid="pagination-prev-btn"
              onClick={() => setTaskQuery({ page: Math.max(1, taskPagination.page - 1) })}
            >
              上一页
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={taskPagination.page >= totalPages}
              data-testid="pagination-next-btn"
              onClick={() => setTaskQuery({ page: Math.min(totalPages, taskPagination.page + 1) })}
            >
              下一页
            </button>
          </div>
        </div>
      </section>

      <section className="flat-section stack-12" aria-label="按任务号直达核验">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h3 className="subsection-title">按任务号直达查验（实时权限校验）</h3>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            输入非本人任务号将由服务端实时拦截并返回受限占位页
          </span>
        </div>
        <form
          onSubmit={handleDirectInspect}
          style={{ display: 'flex', gap: 8, flexWrap: 'wrap', maxWidth: 460 }}
        >
          <input
            className="input mono"
            style={{ flex: '1 1 200px' }}
            value={directTaskInput}
            onChange={(e) => setDirectTaskInput(e.target.value)}
            placeholder="输入任务号，如 TASK-1024 或 TASK-1025"
            aria-label="按任务号直达"
          />
          <button type="submit" className="btn btn-secondary btn-sm">
            直达查验
          </button>
        </form>
      </section>
    </div>
  );
}

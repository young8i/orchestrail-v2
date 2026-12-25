import { useState } from 'react';
import { GuardBanner } from '../components/GuardBanner';
import { useWorkspace } from '../state/workspaceStore';

type WorkbenchFilter = 'all' | 'todo' | 'revoked';

export function WorkbenchView() {
  const { authSession, inbox, tasks, loading, openTask, refreshAll } = useWorkspace();
  const [filter, setFilter] = useState<WorkbenchFilter>('all');
  const [directTaskInput, setDirectTaskInput] = useState('');

  const actorName = authSession.actor?.name ?? '当前用户';
  const isReadOnlyMilestone = authSession.milestone === 'V2-1';
  const canCreateTask = authSession.capabilities.can_create_task;

  const filteredTasks = tasks.filter((t) => {
    if (filter === 'todo') return !t.access_revoked;
    if (filter === 'revoked') return t.access_revoked;
    return true;
  });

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
            <span className="code-chip">V2-1 只读核查</span>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
            刷新服务端状态
          </button>
          {canCreateTask ? (
            <button
              type="button"
              className="btn btn-subtle btn-sm"
              disabled={isReadOnlyMilestone}
              title={
                isReadOnlyMilestone
                  ? 'V2-1 只读工作区阶段禁止新建写入任务（待 Wave 1 启用）'
                  : '新建研发任务草稿'
              }
            >
              {isReadOnlyMilestone ? '新建研发任务（V2-1 只读禁用）' : '新建研发任务'}
            </button>
          ) : null}
        </div>
      </div>

      <GuardBanner
        variant="readonly"
        title="V2-1 只读任务工作区模式"
        description="当前页面数据全部来自服务端实时鉴权接口（/v2/inbox、/v2/tasks）。所有只读浏览均不触发执行启动、Agent 改码或外部 Git 仓库写入。"
      />

      <section className="flat-section stack-12" aria-label="本人待办">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            本人待办（<span className="mono">{inbox.length}</span> 项）
          </h2>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            已撤权任务不会展示受限待办正文
          </span>
        </div>

        {loading && inbox.length === 0 ? (
          <div className="empty-state">正在从服务端读取本人待办...</div>
        ) : inbox.length === 0 ? (
          <div className="empty-state">
            当前无可访问待办（若相关任务已撤权，原待办仍保留在本人名下但不展示受限详情）。
          </div>
        ) : (
          <div className="todo-list">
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
                  onClick={() => openTask(item.task_id)}
                >
                  只读核对证据
                </button>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="flat-section stack-12" aria-label="本人研发任务列表">
        <div className="section-bar" style={{ marginBottom: 0 }}>
          <h2 className="section-title">
            本人研发任务（<span className="mono">{tasks.length}</span> 项）
          </h2>
          <div className="filter-chips">
            <button
              type="button"
              className={`chip-btn ${filter === 'all' ? 'active' : ''}`}
              onClick={() => setFilter('all')}
            >
              全部（{tasks.length}）
            </button>
            <button
              type="button"
              className={`chip-btn ${filter === 'todo' ? 'active' : ''}`}
              onClick={() => setFilter('todo')}
            >
              正常可读
            </button>
            <button
              type="button"
              className={`chip-btn ${filter === 'revoked' ? 'active' : ''}`}
              onClick={() => setFilter('revoked')}
            >
              已撤权
            </button>
          </div>
        </div>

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
                  <tr key={task.id} className="clickable">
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
                      <span
                        className={`badge ${task.access_revoked ? 'badge-danger' : 'badge-accent'}`}
                      >
                        {task.stage_label}
                      </span>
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

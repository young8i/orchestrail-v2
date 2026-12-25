import { ACMatrix } from '../components/ACMatrix';
import { DecisionCard } from '../components/DecisionCard';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { GateStepper } from '../components/GateStepper';
import { GuardBanner } from '../components/GuardBanner';
import { useWorkspace } from '../state/workspaceStore';
import type { TaskSubTab } from '../api/types';

function sseBadge(
  sseState: string,
  needsSync: boolean,
): { text: string; className: string } {
  if (sseState === 'revoked') {
    return { text: '权限已撤销 · 已断开', className: 'badge-danger' };
  }
  if (sseState === 'reconnecting' || sseState === 'disconnected' || needsSync) {
    return { text: '连接已断开 · 待同步', className: 'badge-warn' };
  }
  if (sseState === 'connected') {
    return { text: '实时事件流已同步', className: 'badge-ok' };
  }
  if (sseState === 'connecting') {
    return { text: '正在连接事件流', className: 'badge-neutral' };
  }
  return { text: '事件流空闲', className: 'badge-neutral' };
}

export function TaskDetailView() {
  const {
    authSession,
    activeTaskId,
    taskSubTab,
    setTaskSubTab,
    setActiveView,
    taskDetail,
    timeline,
    loading,
    sseState,
    isConnectionLocked,
    needsAuthoritativeSync,
    revocationNotice,
    refreshAll,
  } = useWorkspace();

  const currentActorName = authSession.actor?.name ?? '当前用户';

  // 撤权或 403 受限占位页：确保零受限正文、零材料卡片、零时间线、零提交按钮
  if (revocationNotice && (!activeTaskId || revocationNotice.taskId === activeTaskId)) {
    const isRevoked =
      revocationNotice.code === 'PERMISSION_REVOKED' ||
      revocationNotice.code === 'PERMISSION_INVALIDATED';

    return (
      <div className="stack-24" data-testid="revoked-placeholder-view">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
              <span className="code-chip">{revocationNotice.taskId}</span>
              <span className="badge badge-danger">
                {isRevoked ? '权限已撤销 · 受限遮蔽' : '无权访问 · 拒绝代办'}
              </span>
            </div>
            <h1 className="page-title">
              {isRevoked
                ? '受限内容已即时隐藏：当前任务权限已变更或撤销'
                : '访问受限：当前账号无权查看或代办该任务'}
            </h1>
          </div>
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={() => setActiveView('workbench')}
            >
              返回{currentActorName}的工作台
            </button>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void refreshAll()}
            >
              恢复权限后重新核验
            </button>
          </div>
        </div>

        <GuardBanner
          variant={isRevoked ? 'revoked' : 'forbidden'}
          title={
            isRevoked
              ? '检测到权限撤销，已清空页面内存并断开实时事件流'
              : '严格执行单人负责制，禁止越权查看与代办'
          }
          code={revocationNotice.code}
          description={revocationNotice.message}
        />

        <div className="focus-panel bar-danger stack-12">
          <h2 className="section-title">受限撤权占位说明</h2>
          <div className="kv-list">
            <div className="kv-k">受限任务</div>
            <div className="kv-v mono">{revocationNotice.taskId}</div>
            <div className="kv-k">触发通道</div>
            <div className="kv-v">
              {revocationNotice.source === 'sse'
                ? 'SSE 实时撤权通知（permission_invalidated）'
                : '服务端实时鉴权拦截（HTTP 403）'}
            </div>
            <div className="kv-k">触发时间</div>
            <div className="kv-v mono">{revocationNotice.occurredAt}</div>
            <div className="kv-k">安全处置</div>
            <div className="kv-v">
              已立即清空该任务在页面内存中的详情、验收材料、时间线与逐仓结果，已关闭 SSE 订阅且不再自动重试拉取敏感内容；本页不提供任何提交入口。
            </div>
            <div className="kv-k">合规恢复</div>
            <div className="kv-v">
              请在既有权限系统恢复访问权限后点击「恢复权限后重新核验」，由服务端重新签发实时视图。
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (!activeTaskId) {
    return (
      <div className="stack-16" data-testid="view-task-empty">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <h1 className="page-title">研发任务</h1>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setActiveView('workbench')}
          >
            返回工作台
          </button>
        </div>
        <div className="empty-state">请从工作台选择一张本人负责的任务查看详细证据与交付台账。</div>
      </div>
    );
  }

  if (loading && !taskDetail) {
    return (
      <div className="stack-16" data-testid="view-task-loading">
        <div className="empty-state">正在按实时权限加载 {activeTaskId} 任务证据与时间线...</div>
      </div>
    );
  }

  if (!taskDetail) {
    return (
      <div className="stack-16" data-testid="view-task-unavailable">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <h1 className="page-title">任务暂不可读取（{activeTaskId}）</h1>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void refreshAll()}
          >
            重新加载
          </button>
        </div>
        <div className="empty-state">未能读取该任务详情，请检查连接状态或返回工作台。</div>
      </div>
    );
  }

  const { task, revision, runs, open_decisions, artifacts, delivery_repositories } = taskDetail;
  const primaryDecision = open_decisions[0] ?? null;
  const hasSimulation = delivery_repositories.some((r) => r.mode === 'SIMULATION');
  const hasUnknownRepo = delivery_repositories.some((r) => r.repo_status === 'UNKNOWN');
  const hasFailedRun = runs.some((r) => r.status === 'FAILED');
  const streamIndicator = sseBadge(sseState, needsAuthoritativeSync);

  const tabs: Array<{ key: TaskSubTab; label: string }> = [
    { key: 'overview', label: '概览' },
    { key: 'plan', label: '方案与用例' },
    { key: 'verify', label: `变更与验证（${runs.length} 轮）` },
    { key: 'delivery', label: `交付记录（${delivery_repositories.length} 仓）` },
    { key: 'timeline', label: `执行时间线（${timeline.length}）` },
  ];

  const scrollToDecision = () => {
    document.getElementById('decisionPanel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="stack-16" data-testid="view-task-detail">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
            <span className="code-chip head-id-dup">{task.id}</span>
            {revision ? (
              <span className="code-chip head-id-dup">v{revision.revision_no}</span>
            ) : null}
            <span className="badge badge-accent">{task.stage_label}</span>
            <span className={`badge ${streamIndicator.className}`} data-testid="sse-status-badge">
              {streamIndicator.text}
            </span>
            <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>
              负责人 · {task.owner_name}
            </span>
          </div>
          <h1 className="page-title">{task.title}</h1>
          <div className="page-meta">
            <span className="mono">{task.project_id}</span>
            <span className="page-meta-extra">
              · 来源 <span className="mono">{task.external_source}</span>
            </span>
            {revision ? (
              <span className="page-meta-extra">
                · 规则 <span className="mono">{revision.pinned_policy_release_id}</span>
              </span>
            ) : null}
            <span className="page-meta-extra">
              · 状态版本 <span className="mono">#{task.state_version}</span>
            </span>
          </div>
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm head-back-btn"
            onClick={() => setActiveView('workbench')}
          >
            返回工作台
          </button>
        </div>
      </div>

      {hasSimulation ? (
        <GuardBanner
          variant="simulation"
          title="受控模拟交付模式（零远端写入）"
          description="本任务存在模拟交付记录：真实代码仓库写入为 0，不会生成真实 MR，不可进入正式验收。"
        />
      ) : null}

      {hasUnknownRepo ? (
        <GuardBanner
          variant="partial"
          title="部分仓库交付结果未知 · 已暂停后续写入"
          description="存在远端状态未知的仓库，严禁盲目重复推送或提前验收，须先对账远端结果。"
        />
      ) : null}

      <GateStepper
        stageLabel={task.stage_label}
        decisionType={primaryDecision?.decision_type}
        hasBlockedOrReturned={hasUnknownRepo || isConnectionLocked}
      />

      {/* 窄屏遵循“证据先于决定”，顶部提供轻量定位跳转至决策卡 */}
      <button type="button" className="mobile-decision-jump" onClick={scrollToDecision}>
        <span>核对完证据与仓库后前往：决策绑定卡</span>
        <span aria-hidden="true">↓</span>
      </button>

      <div className="task-grid">
        <div className="stack-24" style={{ minWidth: 0 }}>
          <div>
            <div className="sub-tabs" role="tablist" aria-label="任务详情视图切换">
              {tabs.map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  role="tab"
                  aria-selected={taskSubTab === tab.key}
                  className={`sub-tab ${taskSubTab === tab.key ? 'active' : ''}`}
                  onClick={() => setTaskSubTab(tab.key)}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {taskSubTab === 'overview' ? (
              <div className="stack-24">
                {revision ? (
                  <ACMatrix
                    revisionNo={revision.revision_no}
                    criteria={revision.acceptance_criteria}
                    fixRoundsUsed={revision.fix_rounds_used}
                    fixRoundsLimit={revision.fix_rounds_limit}
                    runs={runs}
                    artifacts={artifacts}
                    showEvidenceCards
                  />
                ) : null}

                <DeliveryLedger
                  repositories={delivery_repositories}
                  title="涉及仓库与当前交付核对"
                />
              </div>
            ) : null}

            {taskSubTab === 'plan' ? (
              <section className="flat-section stack-12">
                <div className="section-bar" style={{ marginBottom: 0 }}>
                  <h2 className="section-title">
                    需求目标与规则基线（
                    <span className="mono">{revision?.pinned_policy_release_id ?? '—'}</span>）
                  </h2>
                </div>
                <div className="callout-strip">
                  {revision?.goal ?? '暂无需求目标说明'}
                </div>
                {revision ? (
                  <ACMatrix
                    revisionNo={revision.revision_no}
                    criteria={revision.acceptance_criteria}
                    fixRoundsUsed={revision.fix_rounds_used}
                    fixRoundsLimit={revision.fix_rounds_limit}
                    showEvidenceCards={false}
                  />
                ) : null}
              </section>
            ) : null}

            {taskSubTab === 'verify' ? (
              <div className="stack-24">
                {hasFailedRun ? (
                  <div className="callout-strip">
                    历史执行记录如实保留：包含失败重做轮次与 A3 首败复测记录，不掩盖历史失败，且隔离原件仅以合规占位展示。
                  </div>
                ) : null}
                {revision ? (
                  <ACMatrix
                    revisionNo={revision.revision_no}
                    criteria={revision.acceptance_criteria}
                    fixRoundsUsed={revision.fix_rounds_used}
                    fixRoundsLimit={revision.fix_rounds_limit}
                    runs={runs}
                    artifacts={artifacts}
                    showEvidenceCards
                  />
                ) : null}
              </div>
            ) : null}

            {taskSubTab === 'delivery' ? (
              <DeliveryLedger
                repositories={delivery_repositories}
                title="逐仓 MR 交付台账与只读合并进度"
              />
            ) : null}

            {taskSubTab === 'timeline' ? (
              <section className="flat-section stack-12" data-testid="task-timeline">
                <div className="section-bar" style={{ marginBottom: 0 }}>
                  <h2 className="section-title">任务时间线（单调 task_sequence 续传）</h2>
                  <span className="mono" style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                    Last-Event-ID:{' '}
                    {timeline.length > 0 ? `#${timeline[timeline.length - 1]!.task_sequence}` : '—'}
                  </span>
                </div>
                {timeline.length === 0 ? (
                  <div className="empty-state">暂无时间线事件记录。</div>
                ) : (
                  <div className="timeline">
                    {timeline.map((ev) => (
                      <div key={`${ev.id}-${ev.task_sequence}`} className="tl-item">
                        <div className="tl-time">
                          <div>#{ev.task_sequence}</div>
                          <div>{ev.occurred_at}</div>
                        </div>
                        <div>
                          <div
                            style={{
                              display: 'flex',
                              alignItems: 'center',
                              gap: 8,
                              flexWrap: 'wrap',
                              marginBottom: 2,
                            }}
                          >
                            <span className="badge badge-neutral">{ev.tag}</span>
                            <span className="code-chip">{ev.run_id}</span>
                            <strong>{ev.title}</strong>
                          </div>
                          <div style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
                            {ev.detail}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            ) : null}
          </div>
        </div>

        <aside className="decision-col" aria-label="当前决定与边界信息">
          <DecisionCard
            task={task}
            revision={revision}
            decision={primaryDecision}
            repos={delivery_repositories}
            connectionLocked={isConnectionLocked}
            readOnly={task.readonly_workspace_only}
          />
          <div style={{ padding: '12px 4px', borderTop: '1px solid var(--border-hairline)' }}>
            <div
              style={{
                fontSize: 12,
                fontWeight: 600,
                color: 'var(--text-secondary)',
                marginBottom: 8,
              }}
            >
              任务边界与安全约束
            </div>
            <div className="kv-list">
              <div className="kv-k">执行归属</div>
              <div className="kv-v">{task.owner_name}（单人负责）</div>
              <div className="kv-k">实时通道</div>
              <div className="kv-v mono">/v2/tasks/{task.id}/events</div>
              <div className="kv-k">只读保护</div>
              <div className="kv-v">V2-1 严禁写提交与外部推送</div>
              <div className="kv-k">证据留存</div>
              <div className="kv-v">本人 90 天 / 审计 365 天</div>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}

import { ACMatrix } from '../components/ACMatrix';
import { AdmissionBlockedPanel } from '../components/AdmissionBlockedPanel';
import { DecisionCard } from '../components/DecisionCard';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { GateStepper } from '../components/GateStepper';
import { GuardBanner } from '../components/GuardBanner';
import { PlanAndTestcaseEditor } from '../components/PlanAndTestcaseEditor';
import { RevokedPlaceholderView } from '../components/RevokedPlaceholderView';
import { TaskRevisionBar } from '../components/TaskRevisionBar';
import { TaskTimelinePanel } from '../components/TaskTimelinePanel';
import { useWorkspace } from '../state/workspaceStore';
import type { TaskSubTab } from '../api/types';

function sseBadge(sseState: string, needsSync: boolean): { text: string; className: string } {
  if (sseState === 'revoked') return { text: '权限已撤销 · 已断开', className: 'badge-danger' };
  if (sseState === 'reconnecting' || sseState === 'disconnected' || needsSync) {
    return { text: '连接已断开 · 待同步', className: 'badge-warn' };
  }
  if (sseState === 'connected') return { text: '实时事件流已同步', className: 'badge-ok' };
  if (sseState === 'connecting') return { text: '正在连接事件流', className: 'badge-neutral' };
  return { text: '事件流空闲', className: 'badge-neutral' };
}

export function TaskDetailView() {
  const {
    authSession,
    activeTaskId,
    taskSubTab,
    setTaskSubTab,
    setActiveView,
    openTaskComposer,
    taskDetail,
    timeline,
    loading,
    sseState,
    isConnectionLocked,
    needsAuthoritativeSync,
    revocationNotice,
    selectRevision,
    refreshAll,
    refreshActiveTask,
    writeActions,
  } = useWorkspace();

  const currentActorName = authSession.actor?.name ?? '当前用户';

  if (revocationNotice && (!activeTaskId || revocationNotice.taskId === activeTaskId)) {
    return (
      <RevokedPlaceholderView
        notice={revocationNotice}
        currentActorName={currentActorName}
        onBackToWorkbench={() => setActiveView('workbench')}
        onRefresh={refreshAll}
      />
    );
  }

  if (!activeTaskId) {
    return (
      <div className="stack-16" data-testid="view-task-empty">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <h1 className="page-title">研发任务</h1>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setActiveView('workbench')}>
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
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>
            重新加载
          </button>
        </div>
        <div className="empty-state">未能读取该任务详情，请检查连接状态或返回工作台。</div>
      </div>
    );
  }

  const {
    task,
    revision,
    current_revision,
    viewing_revision,
    is_viewing_history = false,
    revisions = [],
    runs,
    open_decisions,
    artifacts,
    delivery_repositories,
    available_actions = [],
    plan_versions = [],
    missing_admission_items = [],
    emergency_halts = [],
    next_revision_draft = null,
  } = taskDetail;

  const activeRevision = viewing_revision ?? revision ?? current_revision ?? null;
  const currentRevision = current_revision ?? revision ?? null;
  const primaryDecision = open_decisions[0] ?? null;
  const hasSimulation = delivery_repositories.some((r) => r.mode === 'SIMULATION');
  const hasUnknownRepo = delivery_repositories.some((r) => r.repo_status === 'UNKNOWN');
  const hasFailedRun = runs.some((r) => r.status === 'FAILED');
  const streamIndicator = sseBadge(sseState, needsAuthoritativeSync);

  const tabs: Array<{ key: TaskSubTab; label: string }> = [
    { key: 'overview', label: '概览' },
    { key: 'plan', label: `方案与用例${plan_versions.length > 0 ? `（${plan_versions.length} 版）` : ''}` },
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
            {activeRevision ? (
              <span className="code-chip head-id-dup">v{activeRevision.revision_no}</span>
            ) : null}
            <span className="badge badge-accent">{task.stage_label}</span>
            <span className={`badge ${streamIndicator.className}`} data-testid="sse-status-badge">
              {streamIndicator.text}
            </span>
            <span style={{ fontSize: 13, color: 'var(--text-muted)' }}>负责人 · {task.owner_name}</span>
          </div>
          <h1 className="page-title">{task.title}</h1>
          <div className="page-meta">
            <span className="mono">{task.project_id}</span>
            <span className="page-meta-extra">
              · 来源 <span className="mono">{task.external_source}</span>
            </span>
            {activeRevision ? (
              <span className="page-meta-extra">
                · 规则 <span className="mono">{activeRevision.pinned_policy_release_id}</span>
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

      {writeActions.writeNotice ? (
        <GuardBanner
          variant={writeActions.writeNotice.tone === 'warn' ? 'partial' : 'readonly'}
          title={writeActions.writeNotice.title}
          description={writeActions.writeNotice.detail ?? '已完成受控写操作并同步权威状态。'}
          testId="task-write-notice"
        />
      ) : null}

      <TaskRevisionBar
        task={task}
        currentRevision={currentRevision}
        viewingRevision={activeRevision}
        revisions={revisions}
        isViewingHistory={is_viewing_history}
        nextRevisionDraft={next_revision_draft}
        connectionLocked={isConnectionLocked}
        writeBusy={writeActions.writeBusy}
        onSelectRevision={selectRevision}
        onSaveNextDraft={async (body) => {
          await writeActions.saveNextRevisionDraft(task.id, body);
        }}
        onSwitchNewRevision={async (body) => {
          await writeActions.submitRevision(task.id, body);
        }}
      />

      <AdmissionBlockedPanel
        task={task}
        missingItems={missing_admission_items}
        emergencyHalts={emergency_halts}
        availableActions={available_actions}
        connectionLocked={isConnectionLocked}
        isViewingHistory={is_viewing_history}
        writeBusy={writeActions.writeBusy}
        onResumeAdmission={async () => {
          await writeActions.resumeAdmission(task.id, task.state_version);
        }}
        onEditDraft={() => openTaskComposer(task.id)}
      />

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
                  data-task-tab={tab.key}
                  onClick={() => setTaskSubTab(tab.key)}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {taskSubTab === 'overview' ? (
              <div className="stack-24">
                {activeRevision ? (
                  <ACMatrix
                    revisionNo={activeRevision.revision_no}
                    criteria={activeRevision.acceptance_criteria}
                    fixRoundsUsed={activeRevision.fix_rounds_used}
                    fixRoundsLimit={activeRevision.fix_rounds_limit}
                    runs={runs}
                    artifacts={artifacts}
                    showEvidenceCards
                  />
                ) : null}
                <DeliveryLedger repositories={delivery_repositories} title="涉及仓库与当前交付核对" />
              </div>
            ) : null}

            {taskSubTab === 'plan' ? (
              <div className="stack-24">
                <PlanAndTestcaseEditor
                  task={task}
                  revision={activeRevision}
                  runs={runs}
                  decision={primaryDecision}
                  plans={plan_versions}
                  availableActions={available_actions}
                  connectionLocked={isConnectionLocked}
                  isViewingHistory={is_viewing_history}
                  writeBusy={writeActions.writeBusy}
                  onSaveTestcases={async (planId, body) => {
                    await writeActions.updatePlanTestcases(task.id, planId, body);
                  }}
                  onSubmitStepsSupplement={async (planId, body) => {
                    await writeActions.submitStepsSupplement(task.id, planId, body);
                  }}
                />
                {activeRevision ? (
                  <ACMatrix
                    revisionNo={activeRevision.revision_no}
                    criteria={activeRevision.acceptance_criteria}
                    fixRoundsUsed={activeRevision.fix_rounds_used}
                    fixRoundsLimit={activeRevision.fix_rounds_limit}
                    showEvidenceCards={false}
                  />
                ) : null}
              </div>
            ) : null}

            {taskSubTab === 'verify' ? (
              <div className="stack-24">
                {hasFailedRun ? (
                  <div className="callout-strip">
                    历史执行记录如实保留：包含失败重做轮次与首败复测记录，不掩盖历史失败，且隔离原件仅以合规占位展示。
                  </div>
                ) : null}
                {activeRevision ? (
                  <ACMatrix
                    revisionNo={activeRevision.revision_no}
                    criteria={activeRevision.acceptance_criteria}
                    fixRoundsUsed={activeRevision.fix_rounds_used}
                    fixRoundsLimit={activeRevision.fix_rounds_limit}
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

            {taskSubTab === 'timeline' ? <TaskTimelinePanel timeline={timeline} /> : null}
          </div>
        </div>

        <aside className="decision-col" aria-label="当前决定与边界信息">
          <DecisionCard
            task={task}
            revision={activeRevision}
            decision={primaryDecision}
            repos={delivery_repositories}
            planVersions={plan_versions}
            connectionLocked={isConnectionLocked}
            isViewingHistory={is_viewing_history}
            readOnly={task.readonly_workspace_only}
            writeBusy={writeActions.writeBusy}
            writeError={writeActions.writeError}
            onRefreshState={refreshActiveTask}
            onResolveDecision={async (action, reason, payload) => {
              if (!primaryDecision) return;
              await writeActions.resolveDecision(
                primaryDecision.id,
                {
                  expected_state_version: task.state_version,
                  expected_todo_version: primaryDecision.todo_version,
                  action,
                  ...(reason ? { reason } : {}),
                  ...(payload ? { payload } : {}),
                },
                task.id,
              );
            }}
          />
          <div style={{ padding: '12px 4px', borderTop: '1px solid var(--border-hairline)' }}>
            <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 8 }}>
              任务边界与安全约束
            </div>
            <div className="kv-list">
              <div className="kv-k">执行归属</div>
              <div className="kv-v">{task.owner_name}（单人负责）</div>
              <div className="kv-k">实时通道</div>
              <div className="kv-v mono">/v2/tasks/{task.id}/events</div>
              <div className="kv-k">交付模式</div>
              <div className="kv-v mono">{activeRevision?.delivery_mode ?? 'SIMULATION'}</div>
              <div className="kv-k">证据留存</div>
              <div className="kv-v">本人 90 天 / 审计 365 天</div>
            </div>
          </div>
        </aside>
      </div>
    </div>
  );
}

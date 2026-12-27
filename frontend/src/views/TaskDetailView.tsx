import { lazy, Suspense, useState } from 'react';
import type { TaskSubTab } from '../api/types';
import { AdmissionBlockedPanel } from '../components/AdmissionBlockedPanel';
import {
  BlockedDecisionPanel,
  isBlockedDecisionType,
} from '../components/BlockedDecisionPanel';
import { DecisionCard } from '../components/DecisionCard';
import { GateStepper } from '../components/GateStepper';
import { GuardBanner } from '../components/GuardBanner';
import { RevokedPlaceholderView } from '../components/RevokedPlaceholderView';
import { TaskQueueSidebar } from '../components/TaskQueueSidebar';
import { TaskRevisionBar } from '../components/TaskRevisionBar';
import { ViewSkeleton } from '../components/ViewSkeleton';
import { useWorkspace } from '../state/workspaceStore';
import { TaskDetailTabs } from './TaskDetailTabs';

const ReopenTaskModal = lazy(() =>
  import('../components/ReopenTaskModal').then((m) => ({ default: m.ReopenTaskModal })),
);

function sseText(sseState: string, needsSync: boolean): { text: string; className: string } {
  if (sseState === 'revoked') return { text: '权限已撤销', className: 'st-danger' };
  if (sseState === 'reconnecting' || sseState === 'disconnected' || needsSync) {
    return { text: '连接断开 · 待同步', className: 'st-warn' };
  }
  if (sseState === 'connected') return { text: '实时已同步', className: 'st-ok' };
  if (sseState === 'connecting') return { text: '连接中', className: 'st-muted' };
  return { text: '实时空闲', className: 'st-muted' };
}

export function TaskDetailView() {
  const {
    authSession,
    activeTaskId,
    tasks,
    inbox,
    taskSubTab,
    setTaskSubTab,
    setActiveView,
    openTask,
    openTaskComposer,
    taskDetail,
    execution,
    testReports,
    reviews,
    acceptanceWorkspace,
    taskRetention,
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

  const [showReopenModal, setShowReopenModal] = useState(false);
  const [mobileQueueOpen, setMobileQueueOpen] = useState(false);
  const currentActorName = authSession.actor?.name ?? '当前用户';

  const queueRail = (
    <TaskQueueSidebar
      tasks={tasks}
      inbox={inbox}
      activeTaskId={activeTaskId}
      actor={authSession.actor}
      isConnectionLocked={isConnectionLocked}
      openMobile={mobileQueueOpen}
      onCloseMobile={() => setMobileQueueOpen(false)}
      onSelectTask={(id) => openTask(id)}
    />
  );

  if (revocationNotice && (!activeTaskId || revocationNotice.taskId === activeTaskId)) {
    return (
      <div className="task-master-shell">
        {queueRail}
        <div className="task-detail-main">
          <div className="task-canvas-body">
            <RevokedPlaceholderView
              notice={revocationNotice}
              currentActorName={currentActorName}
              onBackToWorkbench={() => setActiveView('workbench')}
              onRefresh={refreshAll}
            />
          </div>
        </div>
      </div>
    );
  }
  if (!activeTaskId) {
    return (
      <div className="task-master-shell">
        {queueRail}
        <div className="task-detail-main">
          <div className="task-canvas-body" data-testid="view-task-empty">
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
            <div className="empty-state">请从左侧任务队列或工作台选择一张本人负责的任务。</div>
          </div>
        </div>
      </div>
    );
  }
  if (loading && !taskDetail) {
    return (
      <div className="task-master-shell">
        {queueRail}
        <div className="task-detail-main">
          <div className="task-canvas-body" data-testid="view-task-loading">
            <div className="empty-state">正在按实时权限加载 {activeTaskId} 任务证据与交付台账...</div>
          </div>
        </div>
      </div>
    );
  }
  if (!taskDetail) {
    return (
      <div className="task-master-shell">
        {queueRail}
        <div className="task-detail-main">
          <div className="task-canvas-body" data-testid="view-task-unavailable">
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
        </div>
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
    handover = null,
    execution_control = null,
  } = taskDetail;

  const activeRevision = viewing_revision ?? revision ?? current_revision ?? null;
  const currentRevision = current_revision ?? revision ?? null;
  const primaryDecision = open_decisions[0] ?? null;
  const blockedDecision =
    open_decisions.find((d) => isBlockedDecisionType(d.decision_type)) ?? null;
  const hasSimulation =
    delivery_repositories.some((r) => r.mode === 'SIMULATION') ||
    activeRevision?.delivery_mode === 'SIMULATION';
  const isRealMode =
    !hasSimulation &&
    (activeRevision?.delivery_mode === 'REAL' ||
      primaryDecision?.decision_type === 'DELIVERY_CONFIRM_REAL' ||
      delivery_repositories.some((r) => r.mode === 'REAL'));
  const hasUnknownRepo = delivery_repositories.some(
    (r) => r.repo_status === 'WRITE_UNKNOWN' || r.repo_status === 'UNKNOWN',
  );
  const hasFailedRun = runs.some((r) => r.status === 'FAILED');
  const streamIndicator = sseText(sseState, needsAuthoritativeSync);

  // 修复 C5：排除 closure_state === 'OPEN'，避免进行中任务误现「重开任务」按钮
  const closureState =
    task.closure_state ??
    taskRetention?.closure_state ??
    execution_control?.terminal_closure?.kind ??
    null;
  const isClosedState = Boolean(closureState && closureState.toUpperCase() !== 'OPEN');
  const canShowReopen =
    !is_viewing_history &&
    !task.readonly_workspace_only &&
    authSession.capabilities.can_create_task &&
    task.can_decide &&
    Boolean(
      isClosedState ||
        available_actions.includes('REOPEN') ||
        task.stage_label.includes('已完成') ||
        task.stage_label.includes('已取消') ||
        task.stage_label.includes('已放弃') ||
        task.stage_label.includes('已终止'),
    );

  const overdueDays =
    acceptanceWorkspace?.overdue_status.days_elapsed ?? task.overdue_days ?? 0;
  const isOverdue = Boolean(
    acceptanceWorkspace?.overdue_status.is_overdue || task.is_overdue || overdueDays >= 10,
  );
  const isDeliveryDecision = Boolean(
    primaryDecision &&
      [
        'DELIVERY_CONFIRM_REAL',
        'DELIVERY_CONFIRM_SIMULATION',
        'DELIVERY_CONFIRM',
        'NOOP_CLOSE_CONFIRM',
      ].includes(primaryDecision.decision_type),
  );
  // 交付记录 Tab 已内置权威预检与确认控制，隐藏顶部重复决策卡以避免同屏双按钮冲突
  const showTopDecisionCard = !(taskSubTab === 'delivery' && isDeliveryDecision);

  const scrollToDecision = () => {
    document.getElementById('decisionPanel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const tabs: Array<{ key: TaskSubTab; label: string }> = [
    { key: 'overview', label: '概览' },
    {
      key: 'plan',
      label: `方案与用例${plan_versions.length > 0 ? ` (${plan_versions.length})` : ''}`,
    },
    { key: 'verify', label: `变更与验证 (${runs.length})` },
    { key: 'delivery', label: `交付记录 (${delivery_repositories.length})` },
    { key: 'acceptance', label: `三合一验收${acceptanceWorkspace ? ' ●' : ''}` },
    { key: 'timeline', label: `时间线 (${timeline.length})` },
  ];

  return (
    <div className="task-master-shell" data-testid="view-task-detail">
      {queueRail}

      <div className="task-detail-main">
        {/* R3-03 White Sticky Task Header */}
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
                  disabled={isConnectionLocked || writeActions.writeBusy}
                  onClick={() => setShowReopenModal(true)}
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
                  onClick={() => setTaskSubTab(tab.key)}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="task-header-right-tools">
              <button
                type="button"
                className="btn btn-secondary btn-sm queue-toggle-btn"
                onClick={() => setMobileQueueOpen((v) => !v)}
              >
                切换任务 ({tasks.length})
              </button>
              <TaskRevisionBar
              task={task}
              currentRevision={currentRevision}
              viewingRevision={activeRevision}
              revisions={revisions}
              isViewingHistory={is_viewing_history}
              nextRevisionDraft={next_revision_draft}
              connectionLocked={isConnectionLocked}
              writeBusy={writeActions.writeBusy}
              compact
              onSelectRevision={selectRevision}
              onSaveNextDraft={async (body) => {
                await writeActions.saveNextRevisionDraft(task.id, body);
              }}
              onSwitchNewRevision={async (body) => {
                await writeActions.submitRevision(task.id, body);
              }}
            />
            </div>
          </div>
        </header>

        {/* Cloud-Grey Canvas Body */}
        <div className="task-canvas-body">
          {writeActions.writeNotice ? (
            <GuardBanner
              variant={writeActions.writeNotice.tone === 'warn' ? 'partial' : 'readonly'}
              title={writeActions.writeNotice.title}
              description={writeActions.writeNotice.detail ?? '已完成受控写操作并同步权威状态。'}
              testId="task-write-notice"
            />
          ) : null}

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

          {hasUnknownRepo ? (
            <GuardBanner
              variant="partial"
              title="部分仓库写入结果未知（WRITE_UNKNOWN）· 已暂停后续写入"
              description="存在远端状态未知的仓库，严禁盲目重复推送或提前验收，请先在交付台账执行只读对账。"
            />
          ) : null}

          {blockedDecision ? (
            <BlockedDecisionPanel
              task={task}
              decision={blockedDecision}
              connectionLocked={isConnectionLocked}
              isViewingHistory={is_viewing_history}
              readOnly={task.readonly_workspace_only}
              writeBusy={writeActions.writeBusy}
              writeError={writeActions.writeError}
              onRefreshState={refreshActiveTask}
              onResolve={async (decisionId, action, reason, payload) => {
                await writeActions.resolveDecision(
                  decisionId,
                  {
                    expected_state_version: task.state_version,
                    expected_todo_version: blockedDecision.todo_version,
                    action,
                    ...(reason ? { reason } : {}),
                    ...(payload ? { payload } : {}),
                  },
                  task.id,
                );
              }}
            />
          ) : null}

          {/* Single-Line Progress & Real/Sim Mode Strip (Zero Duplicate Boxed Banners!) */}
          <div className="task-status-bar">
            <GateStepper
              stageLabel={task.stage_label}
              decisionType={primaryDecision?.decision_type}
              hasBlockedOrReturned={hasUnknownRepo || isConnectionLocked}
            />

            {hasSimulation ? (
              <div
                className="mode-inline-strip sim-mode"
                role="status"
                data-testid="guard-banner-simulation"
              >
                模拟交付模式 · 真实远端写入为 0 · 不建真实 MR · 不进入验收
              </div>
            ) : isRealMode && taskSubTab !== 'delivery' ? (
              <div
                className="mode-inline-strip real-mode"
                role="status"
                data-testid="task-top-real-delivery-banner"
              >
                真实受控交付 · 仅创建 MR，不自动合并或发布 · 24 小时内有效
              </div>
            ) : null}
          </div>

          {showTopDecisionCard ? (
            <button type="button" className="mobile-decision-jump" onClick={scrollToDecision}>
              <span>核对完证据与仓库后前往：当前决策确认</span>
              <span aria-hidden="true">↓</span>
            </button>
          ) : null}

          {/* DOM Order = Evidence FIRST, Decision AFTER (Mobile Evidence-First; Desktop Top Decision Bar via CSS order) */}
          <div className="task-flow-stack">
            <div className="task-evidence-slot">
              <TaskDetailTabs
                task={task}
                activeRevision={activeRevision}
                runs={runs}
                primaryDecision={primaryDecision}
                artifacts={artifacts}
                deliveryRepositories={delivery_repositories}
                availableActions={available_actions}
                planVersions={plan_versions}
                handover={handover}
                executionControl={execution_control}
                execution={execution}
                testReports={testReports}
                reviews={reviews}
                acceptanceWorkspace={acceptanceWorkspace}
                taskRetention={taskRetention}
                timeline={timeline}
                taskSubTab={taskSubTab}
                hasFailedRun={hasFailedRun}
                isConnectionLocked={isConnectionLocked}
                isViewingHistory={is_viewing_history}
                writeActions={writeActions}
                hideTabs
                onSelectTab={setTaskSubTab}
                onRefreshActiveTask={refreshActiveTask}
              />
            </div>

            {showTopDecisionCard ? (
              <div className="task-decision-slot">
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
              </div>
            ) : null}
          </div>
        </div>
      </div>

      {showReopenModal ? (
        <Suspense fallback={<ViewSkeleton variant="modal" label="正在加载重开任务确认框..." />}>
          <ReopenTaskModal
            open={showReopenModal}
            task={task}
            revision={activeRevision}
            repositories={delivery_repositories}
            disabled={isConnectionLocked || writeActions.writeBusy}
            writeError={writeActions.writeError}
            onClose={() => setShowReopenModal(false)}
            onSubmitReopen={async (body) => {
              await writeActions.reopenTask(task.id, body);
            }}
          />
        </Suspense>
      ) : null}
    </div>
  );
}

import { lazy, Suspense, useState } from 'react';
import type { TaskSubTab } from '../api/types';
import { isBlockedDecisionType } from '../components/BlockedDecisionPanel';
import { DecisionCard } from '../components/DecisionCard';
import { TaskQueueSidebar } from '../components/TaskQueueSidebar';
import { ViewSkeleton } from '../components/ViewSkeleton';
import { useWorkspace } from '../state/workspaceStore';
import { TaskDetailBanners, TaskDetailGuardStateShell } from './TaskDetailBanners';
import { TaskDetailHeader } from './TaskDetailHeader';
import { LazyAIExecutionProgressCard } from './TaskDetailLazyPanels';
import { TaskDetailTabs } from './TaskDetailTabs';

const ReopenTaskModal = lazy(() =>
  import('../components/ReopenTaskModal').then((m) => ({ default: m.ReopenTaskModal })),
);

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

  const isRevokedView = Boolean(
    revocationNotice && (!activeTaskId || revocationNotice.taskId === activeTaskId),
  );
  if (isRevokedView || !activeTaskId || !taskDetail) {
    return (
      <TaskDetailGuardStateShell
        queueRail={queueRail}
        revocationNotice={revocationNotice}
        activeTaskId={activeTaskId}
        loading={loading}
        currentActorName={currentActorName}
        onBackToWorkbench={() => setActiveView('workbench')}
        onRefreshAll={refreshAll}
      />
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
  const showTopDecisionCard = !(taskSubTab === 'delivery' && isDeliveryDecision);

  const hasAiMetadata = Boolean(
    execution?.executor_mode ||
      execution?.role_profile ||
      execution?.model_id ||
      execution?.token_usage ||
      execution?.cost_usd ||
      execution?.ai_budget ||
      execution?.last_ai_error ||
      (execution?.sanitized_trace_steps && execution.sanitized_trace_steps.length > 0) ||
      runs.some((r) => Boolean(r.executor_mode || r.model_id || r.cost_usd)) ||
      plan_versions.some((p) => Boolean(p.executor_mode || p.model_id || p.cost_usd)) ||
      reviews.some((rv) => Boolean(rv.executor_mode || rv.model_id || rv.heterogeneous_model != null)),
  );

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
        <TaskDetailHeader
          task={task}
          activeRevision={activeRevision}
          currentRevision={currentRevision}
          revisions={revisions}
          isViewingHistory={is_viewing_history}
          nextRevisionDraft={next_revision_draft}
          sseState={sseState}
          needsAuthoritativeSync={needsAuthoritativeSync}
          isConnectionLocked={isConnectionLocked}
          writeBusy={writeActions.writeBusy}
          isOverdue={isOverdue}
          overdueDays={overdueDays}
          canShowReopen={canShowReopen}
          tasksCount={tasks.length}
          tabs={tabs}
          taskSubTab={taskSubTab}
          onSelectTab={setTaskSubTab}
          onToggleMobileQueue={() => setMobileQueueOpen((v) => !v)}
          onOpenReopen={() => setShowReopenModal(true)}
          onSelectRevision={selectRevision}
          onSaveNextDraft={async (body) => {
            await writeActions.saveNextRevisionDraft(task.id, body);
          }}
          onSwitchNewRevision={async (body) => {
            await writeActions.submitRevision(task.id, body);
          }}
        />

        <div className="task-canvas-body">
          <TaskDetailBanners
            task={task}
            missingAdmissionItems={missing_admission_items}
            emergencyHalts={emergency_halts}
            availableActions={available_actions}
            primaryDecision={primaryDecision}
            blockedDecision={blockedDecision}
            taskSubTab={taskSubTab}
            hasSimulation={hasSimulation}
            isRealMode={isRealMode}
            hasUnknownRepo={hasUnknownRepo}
            isConnectionLocked={isConnectionLocked}
            isViewingHistory={is_viewing_history}
            writeActions={writeActions}
            onEditDraft={() => openTaskComposer(task.id)}
            onRefreshActiveTask={refreshActiveTask}
          />

          {showTopDecisionCard ? (
            <button type="button" className="mobile-decision-jump" onClick={scrollToDecision}>
              <span>核对完证据与仓库后前往：当前决策确认</span>
              <span aria-hidden="true">↓</span>
            </button>
          ) : null}

          <div className="task-flow-stack">
            <div className="task-evidence-slot stack-16">
              {hasAiMetadata ? (
                <Suspense fallback={null}>
                  <LazyAIExecutionProgressCard
                    task={task}
                    revision={activeRevision}
                    execution={execution}
                    runs={runs}
                    plans={plan_versions}
                    reviews={reviews}
                    connectionLocked={isConnectionLocked}
                    isViewingHistory={is_viewing_history}
                    readOnly={task.readonly_workspace_only}
                    writeBusy={writeActions.writeBusy}
                    onSubmitOperation={async (body) => {
                      await writeActions.submitTaskOperation(task.id, body);
                    }}
                    onRefreshState={refreshActiveTask}
                    onNavigateToHandover={() => setTaskSubTab('verify')}
                  />
                </Suspense>
              ) : null}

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

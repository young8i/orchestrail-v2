import { Suspense } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import { resolveRepoTopology } from '../api/genericRepoTypes';
import type {
  ArtifactItem, DeliveryRepoItem, OpenDecision, ProjectReadinessResponse, TaskDetailCore,
  TaskRevisionDetail, TaskRunDetail, TaskSubTab, TimelineEvent,
} from '../api/types';
import type {
  ExecutionControlState, ExecutionView, HandoverState, ReviewRecord, TaskTestReportsResponse,
} from '../api/wave2Types';
import type { AcceptanceWorkspaceResponse, TaskRetentionResponse } from '../api/wave3Types';
import type { PlanVersionDetail } from '../api/writeTypes';
import { ACMatrix } from '../components/ACMatrix';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { RetentionNoticeCard } from '../components/RetentionNoticeCard';
import { TaskTimelinePanel } from '../components/TaskTimelinePanel';
import { ViewSkeleton } from '../components/ViewSkeleton';
import type { WorkspaceWriteActions } from '../state/workspaceTypes';
import {
  LazyAcceptanceWorkspacePanel,
  LazyDeliveryPreflightPanel,
  LazyExecutionControlPanel,
  LazyHandoverControlPanel,
  LazyIndependentReviewPanel,
  LazyPlanAndTestcaseEditor,
  LazyRepoWriteGrantsPanel,
  LazyTaskImpactTriggerPanel,
} from './TaskDetailLazyPanels';

export interface TaskDetailTabsProps {
  task: TaskDetailCore;
  activeRevision: TaskRevisionDetail | null;
  runs: TaskRunDetail[];
  primaryDecision: OpenDecision | null;
  artifacts: ArtifactItem[];
  deliveryRepositories: DeliveryRepoItem[];
  availableActions: string[];
  planVersions: PlanVersionDetail[];
  handover: HandoverState | null;
  executionControl: ExecutionControlState | null;
  execution: ExecutionView | null;
  testReports: TaskTestReportsResponse | null;
  reviews: ReviewRecord[];
  acceptanceWorkspace: AcceptanceWorkspaceResponse | null;
  taskRetention: TaskRetentionResponse | null;
  timeline: TimelineEvent[];
  taskSubTab: TaskSubTab;
  hasFailedRun: boolean;
  isConnectionLocked: boolean;
  isViewingHistory: boolean;
  projectReadiness?: ProjectReadinessResponse | null;
  apiClient?: ReadOnlyApiClient;
  writeActions: WorkspaceWriteActions;
  hideTabs?: boolean;
  onSelectTab: (tab: TaskSubTab) => void;
  onRefreshActiveTask: () => Promise<void>;
}

export function TaskDetailTabs({
  task, activeRevision, runs, primaryDecision, artifacts, deliveryRepositories, availableActions,
  planVersions, handover, executionControl, execution, testReports, reviews, acceptanceWorkspace,
  taskRetention, timeline, taskSubTab, hasFailedRun, isConnectionLocked, isViewingHistory,
  projectReadiness = null, apiClient, writeActions, hideTabs = false, onSelectTab, onRefreshActiveTask,
}: TaskDetailTabsProps) {
  const tabs: Array<{ key: TaskSubTab; label: string }> = [
    { key: 'overview', label: '概览' },
    { key: 'plan', label: `方案与用例${planVersions.length > 0 ? `（${planVersions.length} 版）` : ''}` },
    { key: 'verify', label: `变更与验证（${runs.length} 轮）` },
    { key: 'delivery', label: `交付记录（${deliveryRepositories.length} 仓）` },
    { key: 'acceptance', label: `三合一验收${acceptanceWorkspace ? ' ●' : ''}` },
    { key: 'timeline', label: `执行时间线（${timeline.length}）` },
  ];

  const isTerminal = Boolean(
    executionControl?.terminal_closure ||
      executionControl?.run_status?.toUpperCase() === 'COMPLETED' ||
      execution?.stage?.toUpperCase() === 'TERMINAL',
  );
  const confirmedReposFallback = planVersions[0]?.confirmed_repos ?? [];
  const isSingleRepoProject = Boolean(
    projectReadiness && projectReadiness.project_id === task.project_id && resolveRepoTopology(projectReadiness) === 'SINGLE_REPO',
  );
  const writeDisabled = isConnectionLocked || isViewingHistory || task.readonly_workspace_only || writeActions.writeBusy;

  const handleReconcileRepo = async (repo: DeliveryRepoItem) => {
    const delId = repo.delivery_id ?? task.active_delivery_id;
    if (delId) await writeActions.reconcileDeliveryRepo(task.id, delId, repo.repo_key, { expected_state_version: task.state_version });
  };
  const handleRefreshRepoMerge = async (repo: DeliveryRepoItem) => {
    const delId = repo.delivery_id ?? task.active_delivery_id;
    if (delId) await writeActions.refreshMergeStatus(task.id, delId, { repo_keys: [repo.repo_key] });
  };

  const renderExecutionControl = () =>
    executionControl ? (
      <LazyExecutionControlPanel
        task={task}
        control={executionControl}
        executionStage={execution?.stage}
        executionPhase={execution?.phase}
        availableActions={execution?.available_actions ?? availableActions}
        fixRoundsUsed={activeRevision?.fix_rounds_used ?? 0}
        fixRoundsLimit={activeRevision?.fix_rounds_limit ?? 3}
        connectionLocked={isConnectionLocked}
        isViewingHistory={isViewingHistory}
        readOnly={task.readonly_workspace_only}
        writeBusy={writeActions.writeBusy}
        onSubmitOperation={async (body) => { await writeActions.submitTaskOperation(task.id, body); }}
        onRefreshState={onRefreshActiveTask}
      />
    ) : null;

  const renderRepoGrantsPanel = () => (
    <LazyRepoWriteGrantsPanel
      task={task}
      execution={execution}
      handover={handover}
      projectReadiness={projectReadiness}
      deliveryMode={activeRevision?.delivery_mode}
      confirmedReposFallback={confirmedReposFallback}
      isTerminal={isTerminal}
      connectionLocked={isConnectionLocked}
      isViewingHistory={isViewingHistory}
      readOnly={task.readonly_workspace_only}
      writeBusy={writeActions.writeBusy}
      writeError={writeActions.writeError}
      onGrantWriteAccess={async (body) => { await writeActions.grantRepoWriteAccess(task.id, body); }}
      onRetryOperation={async (body) => { await writeActions.submitTaskOperation(task.id, body); }}
    />
  );

  return (
    <div>
      {!hideTabs ? (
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
      ) : null}

      {taskSubTab === 'overview' ? (
        <div className="stack-16">
          {taskRetention ? <RetentionNoticeCard retention={taskRetention} /> : null}
          {execution &&
          (execution.confirmed_repos ?? []).some(
            (r) => !(execution.writable_repos ?? []).includes(r),
          ) ? (
            <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载仓库写权限面板..." />}>
              {renderRepoGrantsPanel()}
            </Suspense>
          ) : null}
          <DeliveryLedger
            repositories={deliveryRepositories}
            title="本次交付仓库与提交核对"
            actionDisabled={writeDisabled}
            onReconcileRepo={handleReconcileRepo}
            onRefreshMergeStatus={handleRefreshRepoMerge}
          />
          {taskRetention?.user_access_expired ? null : activeRevision ? (
            <ACMatrix
              taskId={task.id}
              revisionNo={activeRevision.revision_no}
              criteria={activeRevision.acceptance_criteria}
              fixRoundsUsed={activeRevision.fix_rounds_used}
              fixRoundsLimit={activeRevision.fix_rounds_limit}
              runs={runs}
              artifacts={artifacts}
              testReports={testReports}
              apiClient={apiClient}
              browserRunnerMode={execution?.browser_runner_mode ?? activeRevision.browser_runner}
              browserProfilePolicy={execution?.browser_profile_policy ?? activeRevision.browser_profile_policy}
              showEvidenceCards
            />
          ) : null}
        </div>
      ) : null}

      {taskSubTab === 'plan' ? (
        <div className="stack-24">
          <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载方案与用例编辑器..." />}>
            <LazyPlanAndTestcaseEditor
              task={task}
              revision={activeRevision}
              runs={runs}
              decision={primaryDecision}
              plans={planVersions}
              availableActions={availableActions}
              connectionLocked={isConnectionLocked}
              isViewingHistory={isViewingHistory}
              writeBusy={writeActions.writeBusy}
              onSaveTestcases={async (planId, body) => {
                await writeActions.updatePlanTestcases(task.id, planId, body);
              }}
              onSubmitStepsSupplement={async (planId, body) => {
                await writeActions.submitStepsSupplement(task.id, planId, body);
              }}
            />
          </Suspense>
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
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载开发验证与审查面板..." />}>
          <div className="stack-24">
            {renderExecutionControl()}
            {execution || handover ? renderRepoGrantsPanel() : null}
            {execution || executionControl ? (
              <LazyTaskImpactTriggerPanel
                task={task} stateVersion={execution?.state_version ?? task.state_version} isSingleRepo={isSingleRepoProject}
                isTerminal={isTerminal} connectionLocked={isConnectionLocked} isViewingHistory={isViewingHistory}
                readOnly={task.readonly_workspace_only} writeBusy={writeActions.writeBusy}
                onSubmitImpact={async (body) => { await writeActions.submitTaskImpact(task.id, body); }}
              />
            ) : null}
            {handover ? (
              <LazyHandoverControlPanel
                task={task} handover={handover} executionPhase={execution?.phase}
                fixRoundsUsed={activeRevision?.fix_rounds_used ?? 0} fixRoundsLimit={activeRevision?.fix_rounds_limit ?? 3}
                connectionLocked={isConnectionLocked} isViewingHistory={isViewingHistory} readOnly={task.readonly_workspace_only}
                writeBusy={writeActions.writeBusy} writeError={writeActions.writeError}
                onRequestHandover={async (body) => { await writeActions.requestHandover(task.id, body); }}
                onReturnHandover={async (body) => { await writeActions.returnHandover(task.id, body); }}
                onRefreshState={onRefreshActiveTask}
              />
            ) : null}
            {hasFailedRun ? (
              <div className="callout-strip">
                历史执行记录如实保留：包含失败重做轮次与首败复测记录，不掩盖历史失败，且隔离原件仅以合规占位展示。
              </div>
            ) : null}
            {taskRetention?.user_access_expired ? (
              <RetentionNoticeCard retention={taskRetention} />
            ) : activeRevision ? (
              <ACMatrix
                taskId={task.id}
                revisionNo={activeRevision.revision_no}
                criteria={activeRevision.acceptance_criteria}
                fixRoundsUsed={activeRevision.fix_rounds_used}
                fixRoundsLimit={activeRevision.fix_rounds_limit}
                runs={runs}
                artifacts={artifacts}
                testReports={testReports}
                apiClient={apiClient}
                showEvidenceCards
              />
            ) : null}
            <LazyIndependentReviewPanel
              task={task}
              reviews={reviews}
              connectionLocked={isConnectionLocked}
              isViewingHistory={isViewingHistory}
              readOnly={task.readonly_workspace_only}
              writeBusy={writeActions.writeBusy}
              writeError={writeActions.writeError}
              onSubmitObjections={async (reviewId, body) => {
                await writeActions.submitReviewObjections(task.id, reviewId, body);
              }}
              onRefreshState={onRefreshActiveTask}
            />
          </div>
        </Suspense>
      ) : null}

      {taskSubTab === 'delivery' ? (
        <div className="stack-24">
          <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载受控交付预检面板..." />}>
            <LazyDeliveryPreflightPanel
              task={task}
              revision={activeRevision}
              decision={primaryDecision}
              repositories={deliveryRepositories}
              executionControl={executionControl}
              connectionLocked={isConnectionLocked}
              isViewingHistory={isViewingHistory}
              readOnly={task.readonly_workspace_only}
              writeBusy={writeActions.writeBusy}
              writeError={writeActions.writeError}
              onRunPreflight={(ver) => writeActions.runDeliveryPreflight(task.id, ver)}
              onExecuteSimulation={(body) => writeActions.executeSimulatedDelivery(task.id, body)}
              onConfirmRealDecision={
                primaryDecision?.decision_type === 'DELIVERY_CONFIRM_REAL'
                  ? async (payload) =>
                      writeActions.resolveDecision(primaryDecision.id, {
                        expected_state_version: task.state_version,
                        expected_todo_version: primaryDecision.todo_version,
                        action: 'CONFIRM_REAL_DELIVERY',
                        payload,
                      }, task.id)
                  : undefined
              }
              onExecuteRealDelivery={(body) => writeActions.executeRealDelivery(task.id, body)}
              onStopDelivery={(deliveryId, body) => writeActions.stopDeliveryBeforeWrite(task.id, deliveryId, body)}
              onTerminatePartial={async (deliveryId, body) => { await writeActions.terminatePartialDelivery(task.id, deliveryId, body); }}
              onRefreshState={onRefreshActiveTask}
              onConfirmNoopClose={
                primaryDecision?.decision_type === 'NOOP_CLOSE_CONFIRM'
                  ? async () => {
                      await writeActions.resolveDecision(primaryDecision.id, {
                        expected_state_version: task.state_version,
                        expected_todo_version: primaryDecision.todo_version,
                        action: 'CONFIRM_NOOP_CLOSE',
                      }, task.id);
                    }
                  : undefined
              }
            />
          </Suspense>
          <DeliveryLedger
            repositories={deliveryRepositories}
            title="逐仓 MR 交付台账与只读合并进度"
            actionDisabled={writeDisabled}
            onReconcileRepo={handleReconcileRepo}
            onRefreshMergeStatus={handleRefreshRepoMerge}
          />
        </div>
      ) : null}

      {taskSubTab === 'acceptance' ? (
        <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载三合一验收工作区..." />}>
          <LazyAcceptanceWorkspacePanel
            task={task}
            revision={activeRevision}
            runs={runs}
            artifacts={artifacts}
            testReports={testReports}
            apiClient={apiClient}
            workspace={acceptanceWorkspace}
            retention={taskRetention}
            connectionLocked={isConnectionLocked}
            isViewingHistory={isViewingHistory}
            readOnly={task.readonly_workspace_only}
            writeBusy={writeActions.writeBusy}
            writeError={writeActions.writeError}
            onRefreshMergeStatus={async (deliveryId, repoKeys) => {
              await writeActions.refreshMergeStatus(task.id, deliveryId, repoKeys && repoKeys.length > 0 ? { repo_keys: repoKeys } : {});
            }}
            onRestartService={async (leaseId) => {
              await writeActions.restartAcceptanceService(task.id, { expected_state_version: task.state_version, previous_lease_id: leaseId });
            }}
            onResolveAcceptance={async (decisionId, todoVersion, action, reason, payload) => {
              await writeActions.resolveDecision(decisionId, {
                expected_state_version: task.state_version,
                expected_todo_version: todoVersion,
                action,
                ...(reason ? { reason } : {}),
                ...(payload ? { payload } : {}),
              }, task.id);
            }}
            onRecheckAccess={onRefreshActiveTask}
          />
        </Suspense>
      ) : null}

      {taskSubTab === 'timeline' ? (
        <div className="stack-24">
          <Suspense fallback={<ViewSkeleton variant="panel" label="正在加载执行控制栏..." />}>
            {renderExecutionControl()}
          </Suspense>
          <TaskTimelinePanel timeline={timeline} />
        </div>
      ) : null}
    </div>
  );
}

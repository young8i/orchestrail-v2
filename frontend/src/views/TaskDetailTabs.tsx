import type {
  ArtifactItem,
  DeliveryRepoItem,
  OpenDecision,
  TaskDetailCore,
  TaskRevisionDetail,
  TaskRunDetail,
  TaskSubTab,
  TimelineEvent,
} from '../api/types';
import type {
  ExecutionControlState,
  ExecutionView,
  HandoverState,
  ReviewRecord,
  TaskTestReportsResponse,
} from '../api/wave2Types';
import type { PlanVersionDetail } from '../api/writeTypes';
import { ACMatrix } from '../components/ACMatrix';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { DeliveryPreflightPanel } from '../components/DeliveryPreflightPanel';
import { ExecutionControlPanel } from '../components/ExecutionControlPanel';
import { HandoverControlPanel } from '../components/HandoverControlPanel';
import { IndependentReviewPanel } from '../components/IndependentReviewPanel';
import { PlanAndTestcaseEditor } from '../components/PlanAndTestcaseEditor';
import { RepoWriteGrantsPanel } from '../components/RepoWriteGrantsPanel';
import { TaskImpactTriggerPanel } from '../components/TaskImpactTriggerPanel';
import { TaskTimelinePanel } from '../components/TaskTimelinePanel';
import type { WorkspaceWriteActions } from '../state/workspaceTypes';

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
  timeline: TimelineEvent[];
  taskSubTab: TaskSubTab;
  hasFailedRun: boolean;
  isConnectionLocked: boolean;
  isViewingHistory: boolean;
  writeActions: WorkspaceWriteActions;
  onSelectTab: (tab: TaskSubTab) => void;
  onRefreshActiveTask: () => Promise<void>;
}

export function TaskDetailTabs({
  task,
  activeRevision,
  runs,
  primaryDecision,
  artifacts,
  deliveryRepositories,
  availableActions,
  planVersions,
  handover,
  executionControl,
  execution,
  testReports,
  reviews,
  timeline,
  taskSubTab,
  hasFailedRun,
  isConnectionLocked,
  isViewingHistory,
  writeActions,
  onSelectTab,
  onRefreshActiveTask,
}: TaskDetailTabsProps) {
  const tabs: Array<{ key: TaskSubTab; label: string }> = [
    { key: 'overview', label: '概览' },
    {
      key: 'plan',
      label: `方案与用例${planVersions.length > 0 ? `（${planVersions.length} 版）` : ''}`,
    },
    { key: 'verify', label: `变更与验证（${runs.length} 轮）` },
    { key: 'delivery', label: `交付记录（${deliveryRepositories.length} 仓）` },
    { key: 'timeline', label: `执行时间线（${timeline.length}）` },
  ];

  const isTerminal = Boolean(
    executionControl?.terminal_closure ||
      executionControl?.run_status?.toUpperCase() === 'COMPLETED' ||
      execution?.stage?.toUpperCase() === 'TERMINAL',
  );
  const confirmedReposFallback = planVersions[0]?.confirmed_repos ?? [];

  const renderExecutionControl = () =>
    executionControl ? (
      <ExecutionControlPanel
        task={task}
        control={executionControl}
        executionStage={execution?.stage}
        availableActions={execution?.available_actions ?? availableActions}
        fixRoundsUsed={activeRevision?.fix_rounds_used ?? 0}
        fixRoundsLimit={activeRevision?.fix_rounds_limit ?? 3}
        connectionLocked={isConnectionLocked}
        isViewingHistory={isViewingHistory}
        readOnly={task.readonly_workspace_only}
        writeBusy={writeActions.writeBusy}
        onSubmitOperation={async (body) => {
          await writeActions.submitTaskOperation(task.id, body);
        }}
        onRefreshState={onRefreshActiveTask}
      />
    ) : null;

  const renderRepoGrantsPanel = () => (
    <RepoWriteGrantsPanel
      task={task}
      execution={execution}
      handover={handover}
      confirmedReposFallback={confirmedReposFallback}
      isTerminal={isTerminal}
      connectionLocked={isConnectionLocked}
      isViewingHistory={isViewingHistory}
      readOnly={task.readonly_workspace_only}
      writeBusy={writeActions.writeBusy}
      writeError={writeActions.writeError}
      onGrantWriteAccess={async (body) => {
        await writeActions.grantRepoWriteAccess(task.id, body);
      }}
      onRetryOperation={async (body) => {
        await writeActions.submitTaskOperation(task.id, body);
      }}
    />
  );

  return (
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
            onClick={() => onSelectTab(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {taskSubTab === 'overview' ? (
        <div className="stack-24">
          {execution &&
          execution.confirmed_repos.some((r) => !execution.writable_repos.includes(r))
            ? renderRepoGrantsPanel()
            : null}
          {activeRevision ? (
            <ACMatrix
              revisionNo={activeRevision.revision_no}
              criteria={activeRevision.acceptance_criteria}
              fixRoundsUsed={activeRevision.fix_rounds_used}
              fixRoundsLimit={activeRevision.fix_rounds_limit}
              runs={runs}
              artifacts={artifacts}
              testReports={testReports}
              showEvidenceCards
            />
          ) : null}
          <DeliveryLedger repositories={deliveryRepositories} title="涉及仓库与当前交付核对" />
        </div>
      ) : null}

      {taskSubTab === 'plan' ? (
        <div className="stack-24">
          <PlanAndTestcaseEditor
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
          {renderExecutionControl()}
          {execution || handover ? renderRepoGrantsPanel() : null}
          {execution || executionControl ? (
            <TaskImpactTriggerPanel
              task={task}
              stateVersion={execution?.state_version ?? task.state_version}
              isTerminal={isTerminal}
              connectionLocked={isConnectionLocked}
              isViewingHistory={isViewingHistory}
              readOnly={task.readonly_workspace_only}
              writeBusy={writeActions.writeBusy}
              onSubmitImpact={async (body) => {
                await writeActions.submitTaskImpact(task.id, body);
              }}
            />
          ) : null}
          {handover ? (
            <HandoverControlPanel
              task={task}
              handover={handover}
              executionPhase={execution?.phase}
              fixRoundsUsed={activeRevision?.fix_rounds_used ?? 0}
              fixRoundsLimit={activeRevision?.fix_rounds_limit ?? 3}
              connectionLocked={isConnectionLocked}
              isViewingHistory={isViewingHistory}
              readOnly={task.readonly_workspace_only}
              writeBusy={writeActions.writeBusy}
              writeError={writeActions.writeError}
              onRequestHandover={async (body) => {
                await writeActions.requestHandover(task.id, body);
              }}
              onReturnHandover={async (body) => {
                await writeActions.returnHandover(task.id, body);
              }}
              onRefreshState={onRefreshActiveTask}
            />
          ) : null}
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
              testReports={testReports}
              showEvidenceCards
            />
          ) : null}
          <IndependentReviewPanel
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
      ) : null}

      {taskSubTab === 'delivery' ? (
        <div className="stack-24">
          <DeliveryPreflightPanel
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
            onRefreshState={onRefreshActiveTask}
            onConfirmNoopClose={
              primaryDecision?.decision_type === 'NOOP_CLOSE_CONFIRM'
                ? async () => {
                    await writeActions.resolveDecision(
                      primaryDecision.id,
                      {
                        expected_state_version: task.state_version,
                        expected_todo_version: primaryDecision.todo_version,
                        action: 'CONFIRM_NOOP_CLOSE',
                      },
                      task.id,
                    );
                  }
                : undefined
            }
          />
          <DeliveryLedger
            repositories={deliveryRepositories}
            title="逐仓 MR 交付台账与只读合并进度"
          />
        </div>
      ) : null}

      {taskSubTab === 'timeline' ? (
        <div className="stack-24">
          {renderExecutionControl()}
          <TaskTimelinePanel timeline={timeline} />
        </div>
      ) : null}
    </div>
  );
}

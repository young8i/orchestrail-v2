import type { ReactNode } from 'react';
import type {
  OpenDecision,
  RevocationNotice,
  TaskDetailCore,
  TaskSubTab,
} from '../api/types';
import type { EmergencyHaltStop } from '../api/writeTypes';
import { AdmissionBlockedPanel } from '../components/AdmissionBlockedPanel';
import { BlockedDecisionPanel } from '../components/BlockedDecisionPanel';
import { GateStepper } from '../components/GateStepper';
import { GuardBanner } from '../components/GuardBanner';
import { RevokedPlaceholderView } from '../components/RevokedPlaceholderView';
import type { WorkspaceWriteActions } from '../state/workspaceTypes';

export interface TaskDetailEmptyShellProps {
  queueRail: ReactNode;
  revocationNotice: RevocationNotice | null;
  activeTaskId: string | null;
  loading: boolean;
  currentActorName: string;
  onBackToWorkbench: () => void;
  onRefreshAll: () => Promise<void>;
}

export function TaskDetailGuardStateShell({
  queueRail,
  revocationNotice,
  activeTaskId,
  loading,
  currentActorName,
  onBackToWorkbench,
  onRefreshAll,
}: TaskDetailEmptyShellProps) {
  let body: ReactNode;
  if (revocationNotice && (!activeTaskId || revocationNotice.taskId === activeTaskId)) {
    body = (
      <RevokedPlaceholderView
        notice={revocationNotice}
        currentActorName={currentActorName}
        onBackToWorkbench={onBackToWorkbench}
        onRefresh={onRefreshAll}
      />
    );
  } else if (!activeTaskId) {
    body = (
      <div className="task-canvas-body" data-testid="view-task-empty">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <h1 className="page-title">研发任务</h1>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onBackToWorkbench}>
            返回工作台
          </button>
        </div>
        <div className="empty-state">请从左侧任务队列或工作台选择一张本人负责的任务。</div>
      </div>
    );
  } else if (loading) {
    body = (
      <div className="task-canvas-body" data-testid="view-task-loading">
        <div className="empty-state">正在按实时权限加载 {activeTaskId} 任务证据与交付台账...</div>
      </div>
    );
  } else {
    body = (
      <div className="task-canvas-body" data-testid="view-task-unavailable">
        <div className="page-head" style={{ marginBottom: 0 }}>
          <h1 className="page-title">任务暂不可读取（{activeTaskId}）</h1>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void onRefreshAll()}
          >
            重新加载
          </button>
        </div>
        <div className="empty-state">未能读取该任务详情，请检查连接状态或返回工作台。</div>
      </div>
    );
  }

  return (
    <div className="task-master-shell">
      {queueRail}
      <div className="task-detail-main">
        {revocationNotice && (!activeTaskId || revocationNotice.taskId === activeTaskId) ? (
          <div className="task-canvas-body">{body}</div>
        ) : (
          body
        )}
      </div>
    </div>
  );
}

export interface TaskDetailBannersProps {
  task: TaskDetailCore;
  missingAdmissionItems: string[];
  emergencyHalts: EmergencyHaltStop[];
  availableActions: string[];
  primaryDecision: OpenDecision | null;
  blockedDecision: OpenDecision | null;
  taskSubTab: TaskSubTab;
  hasSimulation: boolean;
  isRealMode: boolean;
  hasUnknownRepo: boolean;
  isConnectionLocked: boolean;
  isViewingHistory: boolean;
  writeActions: WorkspaceWriteActions;
  onEditDraft: () => void;
  onRefreshActiveTask: () => Promise<void>;
}

export function TaskDetailBanners({
  task,
  missingAdmissionItems,
  emergencyHalts,
  availableActions,
  primaryDecision,
  blockedDecision,
  taskSubTab,
  hasSimulation,
  isRealMode,
  hasUnknownRepo,
  isConnectionLocked,
  isViewingHistory,
  writeActions,
  onEditDraft,
  onRefreshActiveTask,
}: TaskDetailBannersProps) {
  return (
    <>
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
        missingItems={missingAdmissionItems}
        emergencyHalts={emergencyHalts}
        availableActions={availableActions}
        connectionLocked={isConnectionLocked}
        isViewingHistory={isViewingHistory}
        writeBusy={writeActions.writeBusy}
        onResumeAdmission={async () => {
          await writeActions.resumeAdmission(task.id, task.state_version);
        }}
        onEditDraft={onEditDraft}
      />

      {writeActions.writeError?.code === 'REAL_DELIVERY_NOT_ENABLED' ? (
        <GuardBanner
          variant="error"
          code="422 · REAL_DELIVERY_NOT_ENABLED"
          title="项目尚未获准启用真实交付（绝不降级为模拟完成）"
          description="请确认项目已显式开启 real_delivery_allowed、已配置本人内部 GitLab 成员映射且通过 D2 权限核验；本任务保持真实交付阻塞态，绝不静默切为 DryRun。"
          testId="task-real-delivery-not-enabled-banner"
        />
      ) : null}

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
          isViewingHistory={isViewingHistory}
          readOnly={task.readonly_workspace_only}
          writeBusy={writeActions.writeBusy}
          writeError={writeActions.writeError}
          onRefreshState={onRefreshActiveTask}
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
            DryRun 模拟交付模式 · real_remote_writes = 0 · 不建真实 MR · 不进入三合一验收
          </div>
        ) : isRealMode && taskSubTab !== 'delivery' ? (
          <div
            className="mode-inline-strip real-mode"
            role="status"
            data-testid="task-top-real-delivery-banner"
          >
            真实受控交付（REAL）· 仅推送内部 GitLab 并建 MR，绝不自动合并或发布（V2-019）· 24 小时内有效
          </div>
        ) : null}
      </div>
    </>
  );
}

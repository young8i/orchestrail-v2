import { lazy, Suspense, useState } from 'react';
import { AdmissionBlockedPanel } from '../components/AdmissionBlockedPanel';
import {
  BlockedDecisionPanel,
  isBlockedDecisionType,
} from '../components/BlockedDecisionPanel';
import { DecisionCard } from '../components/DecisionCard';
import { GateStepper } from '../components/GateStepper';
import { GuardBanner } from '../components/GuardBanner';
import { RevokedPlaceholderView } from '../components/RevokedPlaceholderView';
import { TaskRevisionBar } from '../components/TaskRevisionBar';
import { ViewSkeleton } from '../components/ViewSkeleton';
import { useWorkspace } from '../state/workspaceStore';
import { TaskDetailTabs } from './TaskDetailTabs';

const ReopenTaskModal = lazy(() =>
  import('../components/ReopenTaskModal').then((m) => ({ default: m.ReopenTaskModal })),
);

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
    authSession, activeTaskId, taskSubTab, setTaskSubTab, setActiveView, openTaskComposer,
    taskDetail, execution, testReports, reviews, acceptanceWorkspace, taskRetention, timeline,
    loading, sseState, isConnectionLocked, needsAuthoritativeSync, revocationNotice,
    selectRevision, refreshAll, refreshActiveTask, writeActions,
  } = useWorkspace();

  const [showReopenModal, setShowReopenModal] = useState(false);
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
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => setActiveView('workbench')}>返回工作台</button>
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
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void refreshAll()}>重新加载</button>
        </div>
        <div className="empty-state">未能读取该任务详情，请检查连接状态或返回工作台。</div>
      </div>
    );
  }

  const {
    task, revision, current_revision, viewing_revision, is_viewing_history = false,
    revisions = [], runs, open_decisions, artifacts, delivery_repositories,
    available_actions = [], plan_versions = [], missing_admission_items = [],
    emergency_halts = [], next_revision_draft = null, handover = null, execution_control = null,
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
  const streamIndicator = sseBadge(sseState, needsAuthoritativeSync);

  const closureState =
    task.closure_state ?? taskRetention?.closure_state ?? execution_control?.terminal_closure?.kind ?? null;
  const canShowReopen =
    !is_viewing_history &&
    !task.readonly_workspace_only &&
    authSession.capabilities.can_create_task &&
    task.can_decide &&
    Boolean(
      closureState ||
        available_actions.includes('REOPEN') ||
        task.stage_label.includes('已完成') ||
        task.stage_label.includes('已取消') ||
        task.stage_label.includes('已放弃') ||
        task.stage_label.includes('已终止'),
    );

  const overdueDays =
    acceptanceWorkspace?.overdue_status.days_elapsed ?? task.overdue_days ?? 0;
  const isOverdue =
    Boolean(acceptanceWorkspace?.overdue_status.is_overdue || task.is_overdue || overdueDays >= 10);

  const scrollToDecision = () => {
    document.getElementById('decisionPanel')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="stack-16" data-testid="view-task-detail">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 6 }}>
            <span className="code-chip head-id-dup">{task.id}</span>
            {activeRevision ? <span className="code-chip head-id-dup">v{activeRevision.revision_no}</span> : null}
            <span className="badge badge-accent">{task.stage_label}</span>
            {isOverdue ? (
              <span className="badge badge-warn" data-testid="task-overdue-badge">
                逾期 · 已等 {Math.max(10, overdueDays)} 天
              </span>
            ) : null}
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
          {canShowReopen ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              data-testid="open-reopen-task-btn"
              disabled={isConnectionLocked || writeActions.writeBusy}
              onClick={() => setShowReopenModal(true)}
            >
              重开任务
            </button>
          ) : null}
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
          title="模拟交付模式 · 真实远端写入为 0 · 不建真实 MR · 不进入验收"
          description="本任务运行于模拟交付隔离态：真实代码仓库写入为 0，不会生成真实 MR，不可进入正式验收。"
        />
      ) : isRealMode ? (
        <GuardBanner
          variant="real_delivery"
          title="真实受控交付 · 将写入内部 GitLab 并生成 MR（不自动合并 V2-019）"
          description="本任务采用真实交付通道（工程钴蓝态）：仅向获准内部 GitLab 推送受测提交并生成/更新 MR，绝不自动合并代码。"
          testId="task-top-real-delivery-banner"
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
            onSelectTab={setTaskSubTab}
            onRefreshActiveTask={refreshActiveTask}
          />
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

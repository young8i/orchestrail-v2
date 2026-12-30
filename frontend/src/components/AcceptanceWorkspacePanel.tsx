import type { ReadOnlyApiClient } from '../api/client';
import type { ApiError } from '../api/errors';
import type {
  ArtifactItem,
  DeliveryRepoItem,
  TaskDetailCore,
  TaskRevisionDetail,
  TaskRunDetail,
} from '../api/types';
import type { TaskTestReportsResponse } from '../api/wave2Types';
import type {
  AcceptanceWorkspaceResponse,
  TaskRetentionResponse,
  Wave3DecisionPayload,
} from '../api/wave3Types';
import type { DecisionActionType } from '../api/writeTypes';
import { ACMatrix } from './ACMatrix';
import { AcceptanceDecisionPanel } from './AcceptanceDecisionPanel';
import { AcceptanceLeaseCard } from './AcceptanceLeaseCard';
import { CountdownClock } from './CountdownClock';
import { DeliveryLedger } from './DeliveryLedger';
import { GuardBanner } from './GuardBanner';
import { RetentionNoticeCard } from './RetentionNoticeCard';

export interface AcceptanceWorkspacePanelProps {
  task: TaskDetailCore;
  revision: TaskRevisionDetail | null;
  runs: TaskRunDetail[];
  artifacts: ArtifactItem[];
  testReports: TaskTestReportsResponse | null;
  apiClient?: ReadOnlyApiClient;
  workspace: AcceptanceWorkspaceResponse | null;
  retention: TaskRetentionResponse | null;
  connectionLocked: boolean;
  isViewingHistory: boolean;
  readOnly: boolean;
  writeBusy: boolean;
  writeError: ApiError | null;
  onRefreshMergeStatus: (deliveryId: string, repoKeys?: string[]) => Promise<void>;
  onRestartService: (leaseId: string) => Promise<void>;
  onResolveAcceptance: (
    decisionId: string,
    todoVersion: number,
    action: DecisionActionType,
    reason?: string,
    payload?: Wave3DecisionPayload,
  ) => Promise<void>;
  onRecheckAccess: () => Promise<void>;
}

/**
 * 三合一用户验收工作区（F-34~F-37、V2-010、V2-019）：
 * - 整合 ① 同源业务系统预览（/preview/{lease_id}/*）② 脱敏测试/审查报告 ③ 全部必要 MR + 只读合并状态刷新；
 * - 窄屏（390×844）严格坚持「证据先于决定」：MR 核对台账与脱敏报告在前，24h 租约与验收裁决紧随其后；
 * - 全屏绝不渲染任何自动合并按钮。
 */
export function AcceptanceWorkspacePanel({
  task,
  revision,
  runs,
  artifacts,
  testReports,
  apiClient,
  workspace,
  retention,
  connectionLocked,
  isViewingHistory,
  readOnly,
  writeBusy,
  writeError,
  onRefreshMergeStatus,
  onRestartService,
  onResolveAcceptance,
  onRecheckAccess,
}: AcceptanceWorkspacePanelProps) {
  if (!workspace) {
    return (
      <section className="flat-section stack-12" data-testid="acceptance-workspace-empty">
        <h2 className="section-title">三合一用户验收工作区</h2>
        <div className="empty-state">
          全部必要真实交付 MR 核实一致且本人三项访问资格齐全后，将自动激活三合一验收工作区（受测业务系统预览 + 脱敏测试报告 + 全部 MR 核对）。
        </div>
      </section>
    );
  }

  const { access_checks: access, preview_service: preview, test_report_summary: report } = workspace;
  const isHeadless =
    workspace.preview_mode === 'HEADLESS_CHECKS_ONLY' ||
    preview.status === 'NOT_APPLICABLE';
  const missingAccess =
    (!isHeadless && !access.preview_service_accessible) ||
    !access.test_report_accessible ||
    !access.all_required_mrs_accessible;

  const ledgerRepos: DeliveryRepoItem[] = workspace.repositories.map((r) => ({
    task_id: workspace.task_id,
    delivery_id: workspace.delivery_id,
    repo_key: r.repo_key,
    mode: 'REAL',
    action_kind: r.action_kind,
    tested_commit: r.tested_commit,
    target_branch: r.target_branch ?? 'main',
    mr_ref: r.mr_ref,
    mr_url: r.owner_can_access_mr ? r.mr_url : null,
    repo_status: r.action_kind === 'PLANNED_NOOP' ? 'PLANNED_NOOP' : 'MR_VERIFIED',
    merge_state: r.merge_state,
    observed_at: r.observed_at,
    last_verified_at: r.last_verified_at,
    refresh_succeeded: r.refresh_succeeded,
    refresh_error_reason: r.error_reason,
    owner_can_access_mr: r.owner_can_access_mr,
    summary: r.action_kind === 'PLANNED_NOOP' ? '无需改动，无 MR' : '已核实与受测提交一致（绝不自动合并）',
  }));

  const verifiedMrCount = workspace.repositories.filter(
    (r) => r.action_kind !== 'PLANNED_NOOP' && Boolean(r.mr_ref),
  ).length;
  const requiredMrCount = workspace.repositories.filter(
    (r) => r.action_kind !== 'PLANNED_NOOP',
  ).length;
  const actionDisabled = connectionLocked || isViewingHistory || readOnly || writeBusy;

  const scrollToAcceptanceDecision = () => {
    document
      .getElementById('acceptanceDecisionPanel')
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };
  const scrollToReport = () => {
    document
      .getElementById('acceptanceReportSection')
      ?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  return (
    <div className="stack-16" data-testid="acceptance-workspace-panel">
      {missingAccess ? (
        <GuardBanner
          variant="forbidden"
          code="ACCEPTANCE_ACCESS_MISSING"
          title="缺少三合一验收必要访问权 · 已隐藏受限地址并阻塞验收通过"
          description={`缺失项：${access.missing_access_items.join('、') || '存在受限访问项'}。请先在既有权限系统补齐权限后点击重查，绝不转交他人代验。`}
          testId="acceptance-access-missing-banner"
          action={
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => void onRecheckAccess()}
            >
              权限恢复后重查
            </button>
          }
        />
      ) : null}

      {/* 三合一核对概览条（桌面三等分，窄屏三行紧凑列表） */}
      <section
        className="acceptance-overview-strip"
        data-testid="acceptance-three-in-one-strip"
        aria-label="三合一验收核对概览"
      >
        <div className="acceptance-overview-cell" data-testid="acceptance-preview-slot">
          {isHeadless ? (
            <>
              <div className="metrics-label">① 验证运行形态</div>
              <div className="metrics-value" data-testid="headless-acceptance-notice">
                无可视化预览（仅构建与单测验收）
              </div>
              <span className="st-muted" style={{ fontSize: 12 }}>
                本项目不拉起业务 Web 服务；请核对 ② 脱敏命令日志/审查报告 与 ③ 全部必要 MR
              </span>
            </>
          ) : (
            <>
              <div className="metrics-label">① 受测业务系统（同源反代）</div>
              <div className="metrics-value" style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                <CountdownClock
                  kind="lease"
                  expiresAt={preview.expires_at}
                  remainingSeconds={preview.remaining_seconds}
                  testId="strip-lease-clock"
                />
              </div>
              {access.preview_service_accessible && preview.status === 'READY' && preview.preview_path ? (
                <a
                  href={preview.preview_path}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="btn btn-secondary btn-sm"
                  data-testid="strip-open-preview-link"
                >
                  打开业务系统 ↗
                </a>
              ) : (
                <span className="st-muted" style={{ fontSize: 12 }}>
                  {access.preview_service_accessible ? `当前状态：${preview.status}` : '缺少访问权 · 已隐藏'}
                </span>
              )}
            </>
          )}
        </div>

        <div className="acceptance-overview-cell">
          <div className="metrics-label">② 脱敏自动化测试报告</div>
          <div className="metrics-value">
            <span className={report.sanitized_all_clean ? 'st-ok' : 'st-warn'}>
              {report.ac_passed}/{report.ac_total} 通过 · 第 {report.latest_round_no} 轮
            </span>
          </div>
          <button
            type="button"
            className="btn btn-subtle btn-sm"
            onClick={scrollToReport}
          >
            定位至脱敏报告
          </button>
        </div>

        <div className="acceptance-overview-cell">
          <div className="metrics-label">③ 全部必要 MR（只读合并追踪 · 绝不自动合并）</div>
          <div className="metrics-value mono">
            {verifiedMrCount}/{requiredMrCount} 已核实
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            data-testid="acceptance-refresh-all-mr-btn"
            disabled={actionDisabled}
            onClick={() => void onRefreshMergeStatus(workspace.delivery_id)}
          >
            刷新全部合并状态
          </button>
        </div>
      </section>

      <button
        type="button"
        className="mobile-decision-jump"
        data-testid="mobile-acceptance-jump-btn"
        onClick={scrollToAcceptanceDecision}
      >
        <span>核对完三合一证据后前往：验收决定</span>
        <span aria-hidden="true">↓</span>
      </button>

      {/* 证据先于决定：上方/左侧证据流，下方/右侧租约与裁决 */}
      <div className="stack-24" data-testid="acceptance-evidence-first">
        <DeliveryLedger
          repositories={ledgerRepos}
          title="三合一核对 · 全部必要 MR 与只读合并状态"
          subtitle="仅提供只读刷新合并状态，平台绝不自动合并（V2-019）；外部已合并亦不自动改变本人验收状态"
          actionDisabled={actionDisabled}
          onRefreshMergeStatus={(repo) =>
            onRefreshMergeStatus(workspace.delivery_id, [repo.repo_key])
          }
        />

        <div id="acceptanceReportSection">
          {retention?.user_access_expired ? (
            <RetentionNoticeCard retention={retention} />
          ) : access.test_report_accessible && revision ? (
            <ACMatrix
              taskId={task.id}
              revisionNo={revision.revision_no}
              criteria={revision.acceptance_criteria}
              fixRoundsUsed={report.fix_rounds_used}
              fixRoundsLimit={report.fix_rounds_limit}
              runs={runs}
              artifacts={artifacts}
              testReports={testReports}
              apiClient={apiClient}
              showEvidenceCards
            />
          ) : (
            <div className="empty-state">缺少脱敏测试报告访问权限，已隐藏报告详情。</div>
          )}
        </div>
      </div>

      <div className="acceptance-action-grid">
        <AcceptanceLeaseCard
          previewService={preview}
          previewMode={workspace.preview_mode}
          previewAccessible={access.preview_service_accessible}
          connectionLocked={connectionLocked}
          isViewingHistory={isViewingHistory}
          readOnly={readOnly}
          writeBusy={writeBusy}
          writeError={writeError}
          onRestartService={onRestartService}
        />
        <AcceptanceDecisionPanel
          task={task}
          workspace={workspace}
          criteria={revision?.acceptance_criteria ?? []}
          connectionLocked={connectionLocked}
          isViewingHistory={isViewingHistory}
          readOnly={readOnly}
          writeBusy={writeBusy}
          writeError={writeError}
          onResolveAcceptance={onResolveAcceptance}
          onRecheckAccess={onRecheckAccess}
        />
      </div>
    </div>
  );
}

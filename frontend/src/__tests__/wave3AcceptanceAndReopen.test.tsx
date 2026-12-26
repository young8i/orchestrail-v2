import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { normalizeApiError } from '../api/errors';
import type { TaskDetailCore, TaskRevisionDetail } from '../api/types';
import type { AcceptanceWorkspaceResponse } from '../api/wave3Types';
import { AcceptanceLeaseCard } from '../components/AcceptanceLeaseCard';
import { AcceptanceWorkspacePanel } from '../components/AcceptanceWorkspacePanel';
import { ReopenTaskModal } from '../components/ReopenTaskModal';
import { RetentionNoticeCard } from '../components/RetentionNoticeCard';

const baseTask: TaskDetailCore = {
  id: 'TASK-1024',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '订单列表按完整订单号精确查询',
  external_source: 'JIRA-4812',
  stage_label: '待用户验收',
  state_version: 20,
  can_decide: true,
  readonly_workspace_only: false,
  closure_state: null,
};

const baseRevision: TaskRevisionDetail = {
  id: 'REV-1024-1',
  revision_no: 1,
  goal: '支持精确查询订单号',
  pinned_policy_release_id: 'policy-v2.4',
  delivery_mode: 'REAL',
  fix_rounds_used: 1,
  fix_rounds_limit: 3,
  acceptance_criteria: [
    { id: 'A1', title: '精确返回唯一订单', status: 'PASS', evidence: '通过' },
    { id: 'A2', title: '脱敏截图合规', status: 'PASS', evidence: '已补采脱敏副本' },
  ],
};

function makeWorkspace(overrides: Partial<AcceptanceWorkspaceResponse> = {}): AcceptanceWorkspaceResponse {
  return {
    task_id: 'TASK-1024',
    revision_id: 'REV-1024-1',
    run_id: 'RUN-1024-3',
    delivery_id: 'DEL-1024-2',
    state_version: 20,
    acceptance_decision_id: 'DEC-1024-ACC-2',
    acceptance_todo_version: 1,
    can_submit_acceptance: true,
    access_checks: {
      preview_service_accessible: true,
      test_report_accessible: true,
      all_required_mrs_accessible: true,
      missing_access_items: [],
    },
    preview_service: {
      lease_id: 'LEASE-1024-2',
      status: 'READY',
      preview_path: '/preview/LEASE-1024-2/',
      tested_commits_hash: 'sha256:6b2e',
      snapshot_manifest_ref: 'snap://run-1024-3/commits-6b2e',
      ready_at: '2026-12-26T12:10:00Z',
      expires_at: new Date(Date.now() + 22 * 3600 * 1000).toISOString(),
      remaining_seconds: 22 * 3600,
      can_restart: false,
      restore_unavailable_reason: null,
    },
    test_report_summary: {
      latest_round_no: 2,
      fix_rounds_used: 1,
      fix_rounds_limit: 3,
      outcome_category: 'PASS',
      ac_total: 2,
      ac_passed: 2,
      sanitized_all_clean: true,
    },
    repositories: [
      {
        repo_key: 'shop-web',
        action_kind: 'UPDATE_MR',
        tested_commit: 'b72e901',
        mr_ref: '!83',
        mr_url: 'https://gitlab.internal/mall/shop-web/-/merge_requests/83',
        merge_state: 'OPENED',
        observed_at: '2026-12-26T12:05:10Z',
        owner_can_access_mr: true,
      },
    ],
    overdue_status: {
      waiting_since: '2026-12-15T12:05:10Z',
      days_elapsed: 11,
      reminder_stage: 'DAY_10',
      is_overdue: true,
    },
    next_revision_draft: { exists: true, updated_at: '2026-12-26T11:00:00Z' },
    ...overrides,
  };
}

describe('三合一验收工作区、24h 原版本重启五态与 D4 零降级红线', () => {
  it('renders 3-in-1 workspace, refresh merge status, overdue 10-day banner, reject-return and zero auto-merge buttons', async () => {
    const user = userEvent.setup();
    const onRefreshMerge = vi.fn().mockResolvedValue(undefined);
    const onResolve = vi.fn().mockResolvedValue(undefined);

    render(
      <AcceptanceWorkspacePanel
        task={baseTask}
        revision={baseRevision}
        runs={[]}
        artifacts={[]}
        testReports={null}
        workspace={makeWorkspace()}
        retention={null}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRefreshMergeStatus={onRefreshMerge}
        onRestartService={vi.fn()}
        onResolveAcceptance={onResolve}
        onRecheckAccess={vi.fn()}
      />,
    );

    expect(screen.getByTestId('strip-open-preview-link')).toHaveAttribute('href', '/preview/LEASE-1024-2/');
    expect(screen.getByTestId('acceptance-overdue-banner')).toHaveTextContent('逾期 · 已等 11 天');
    expect(screen.getByTestId('acceptance-next-draft-notice')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /自动合并|立即合并|合并 MR/ })).toBeNull();

    await user.click(screen.getByTestId('acceptance-refresh-all-mr-btn'));
    expect(onRefreshMerge).toHaveBeenCalledWith('DEL-1024-2');

    await user.click(screen.getByTestId('open-acceptance-reject-btn'));
    await user.type(screen.getByTestId('reject-repro-steps-input'), '第 2 页输入订单号查询');
    await user.type(screen.getByTestId('reject-expected-input'), '返回 1 条精确订单');
    await user.type(screen.getByTestId('reject-actual-input'), '返回空列表');
    await user.click(screen.getByTestId('confirm-acceptance-reject-btn'));

    expect(onResolve).toHaveBeenCalledWith(
      'DEC-1024-ACC-2',
      1,
      'REJECT_RETURN',
      expect.stringContaining('A1'),
      expect.objectContaining({
        failed_ac_ids: ['A1'],
        repro_steps: '第 2 页输入订单号查询',
        expected_behavior: '返回 1 条精确订单',
        actual_behavior: '返回空列表',
      }),
    );
  });

  it('hides restricted MR URL and disables ACCEPT_PASS when ACCEPTANCE_ACCESS_MISSING', () => {
    const ws = makeWorkspace({
      can_submit_acceptance: false,
      access_checks: {
        preview_service_accessible: true,
        test_report_accessible: true,
        all_required_mrs_accessible: false,
        missing_access_items: ['order-api MR 只读访问权'],
      },
      repositories: [
        {
          repo_key: 'order-api',
          action_kind: 'CREATE_MR',
          tested_commit: 'e51d209',
          mr_ref: '!42',
          mr_url: 'https://gitlab.internal/secret-should-hide/42',
          merge_state: 'OPENED',
          observed_at: null,
          owner_can_access_mr: false,
        },
      ],
    });

    const { container } = render(
      <AcceptanceWorkspacePanel
        task={baseTask}
        revision={baseRevision}
        runs={[]}
        artifacts={[]}
        testReports={null}
        workspace={ws}
        retention={null}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRefreshMergeStatus={vi.fn()}
        onRestartService={vi.fn()}
        onResolveAcceptance={vi.fn()}
        onRecheckAccess={vi.fn()}
      />,
    );

    expect(screen.getByTestId('acceptance-access-missing-banner')).toBeInTheDocument();
    expect(screen.getByTestId('acceptance-pass-btn')).toBeDisabled();
    expect(container.innerHTML).not.toContain('secret-should-hide');
  });

  it('enforces D4 on SNAPSHOT_RESTORE_UNAVAILABLE with ZERO downgrade-to-latest buttons and supports STOPPED_EXPIRED restart', async () => {
    const user = userEvent.setup();
    const onRestart = vi.fn().mockResolvedValue(undefined);
    const basePreview = makeWorkspace().preview_service;

    const { rerender } = render(
      <AcceptanceLeaseCard
        previewService={{ ...basePreview, status: 'STOPPED_EXPIRED', remaining_seconds: 0, can_restart: true }}
        previewAccessible
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRestartService={onRestart}
      />,
    );

    expect(screen.getByTestId('lease-state-stopped-expired')).toBeInTheDocument();
    await user.click(screen.getByTestId('restart-original-service-btn'));
    expect(onRestart).toHaveBeenCalledWith('LEASE-1024-2');

    // D4 硬红线：422 SNAPSHOT_RESTORE_UNAVAILABLE -> 仅展示阻塞与人工/运维说明，绝无降级按钮
    const snapErr = normalizeApiError(422, {
      error: {
        code: 'SNAPSHOT_RESTORE_UNAVAILABLE',
        message: '共享外部测试库不可按原快照还原',
        details: { missing_items: ['db-snapshot-6b2e 不可还原'] },
      },
    });
    rerender(
      <AcceptanceLeaseCard
        previewService={{ ...basePreview, status: 'RESTORE_BLOCKED', can_restart: false }}
        previewAccessible
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={snapErr}
        onRestartService={onRestart}
      />,
    );

    const blocked = screen.getByTestId('lease-state-restore-blocked');
    expect(blocked).toHaveAttribute('role', 'alert');
    expect(blocked).toHaveTextContent('SNAPSHOT_RESTORE_UNAVAILABLE');
    expect(screen.getByTestId('restore-missing-items')).toHaveTextContent('db-snapshot-6b2e 不可还原');
    // 严格负向断言：严禁出现任何降级至最新分支或脏环境启动按钮
    expect(screen.queryByRole('button', { name: /最新分支|降级|脏环境|直接启动|忽略快照/ })).toBeNull();
    expect(screen.queryByTestId('restart-original-service-btn')).toBeNull();
  });
});

describe('受控重开（ReopenTaskModal）与 90d/365d 证据留存占位（RetentionNoticeCard）', () => {
  it('requires unmerged MR dependency acknowledgment before submitting reopen', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);

    render(
      <ReopenTaskModal
        open
        task={{ ...baseTask, closure_state: 'COMPLETED', state_version: 24 }}
        revision={baseRevision}
        repositories={[
          {
            repo_key: 'shop-web',
            mode: 'REAL',
            action_kind: 'UPDATE_MR',
            tested_commit: 'b72e901',
            target_branch: 'main',
            mr_ref: '!83',
            repo_status: 'MR_VERIFIED',
            merge_state: 'OPENED',
            summary: '未合并 MR',
          },
        ]}
        disabled={false}
        writeError={null}
        onClose={vi.fn()}
        onSubmitReopen={onSubmit}
      />,
    );

    expect(screen.getByTestId('reopen-unmerged-mr-box')).toBeInTheDocument();
    await user.type(screen.getByTestId('reopen-reason-input'), '第 2 页查询漏单');
    await user.click(screen.getByTestId('confirm-reopen-task-btn'));
    expect(onSubmit).not.toHaveBeenCalled();

    await user.click(screen.getByTestId('reopen-unmerged-ack-checkbox'));
    await user.click(screen.getByTestId('confirm-reopen-task-btn'));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({
        expected_state_version: 24,
        reopen_mode: 'FIX_ORIGINAL_REVISION',
        reason: '第 2 页查询漏单',
        unmerged_mr_dependency_ack: expect.objectContaining({ acknowledged: true }),
      }),
    );
  });

  it('renders 90d expired retention placeholder with zero images/downloads and shows 365d audit retention', () => {
    const { container } = render(
      <RetentionNoticeCard
        retention={{
          task_id: 'TASK-1024',
          closure_state: 'COMPLETED',
          closed_at: '2026-09-01T10:00:00Z',
          user_access_until: '2026-11-30T10:00:00Z',
          user_access_expired: true,
          audit_retain_until: '2027-09-01T10:00:00Z',
          audit_hold: true,
          policy_source: 'DEFAULT_90D_365D',
        }}
      />,
    );

    expect(screen.getByTestId('retention-expired-placeholder')).toHaveTextContent(
      '普通访问期（结案后 90 天）已到期',
    );
    expect(screen.getByTestId('retention-audit-retain-until')).toHaveTextContent('2027-09-01T10:00:00Z');
    expect(container.querySelectorAll('img').length).toBe(0);
    expect(container.querySelectorAll('a[download]').length).toBe(0);
  });
});

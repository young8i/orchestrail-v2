import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { ProjectReadinessResponse, TaskDetailCore } from '../api/types';
import { AcceptanceWorkspacePanel } from '../components/AcceptanceWorkspacePanel';
import { RealDeliveryConfirmPanel } from '../components/RealDeliveryConfirmPanel';
import { RepoWriteGrantsPanel } from '../components/RepoWriteGrantsPanel';
import { TaskImpactTriggerPanel } from '../components/TaskImpactTriggerPanel';

const SINGLE_REPO_READINESS: ProjectReadinessResponse = {
  project_id: 'hospital-case-management',
  name: '医院病历管理系统',
  policy_version: 'policy-v1.0',
  readiness_status: 'READY',
  repo_topology: 'SINGLE_REPO',
  preview_mode: 'HEADLESS_CHECKS_ONLY',
  transport_policy: 'CONTROLLED_INTRANET_HTTP',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: false,
  repositories: [
    {
      repo_key: 'hospital_case_management',
      display_name: '病历管理主仓',
      target_branch: 'release/2.0',
      node: 'mn01-node-01',
      status: 'READY',
      repo_role: 'MODIFIABLE',
      workspace_kind: 'REAL_GIT',
      project_path: 'crb/hospital_case_management',
      transport_policy: 'CONTROLLED_INTRANET_HTTP',
    },
  ],
  checks: [],
};

const SAMPLE_TASK: TaskDetailCore = {
  id: 'TASK-HOSP-1',
  project_id: 'hospital-case-management',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '病历号精确检索',
  external_source: 'REQ-801',
  stage_label: '受控开发中',
  state_version: 5,
  can_decide: true,
  readonly_workspace_only: false,
};

describe('Wave R-3 — 单仓写授权、单仓禁 ADD_REPO、无预览验收态、真实分支与单仓交付按钮', () => {
  it('renders single-repo strong confirm card in RepoWriteGrantsPanel and disables ADD_REPO in TaskImpactTriggerPanel', async () => {
    const user = userEvent.setup();
    const onGrant = vi.fn().mockResolvedValue(undefined);
    render(
      <RepoWriteGrantsPanel
        task={SAMPLE_TASK}
        execution={{
          run_id: 'RUN-H1',
          stage: 'DEV',
          state_version: 5,
          available_actions: ['RETRY'],
          confirmed_repos: ['hospital_case_management'],
          writable_repos: [],
        }}
        handover={null}
        projectReadiness={SINGLE_REPO_READINESS}
        deliveryMode="SIMULATION"
        isTerminal={false}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onGrantWriteAccess={onGrant}
        onRetryOperation={vi.fn()}
      />,
    );
    expect(screen.getByTestId('single-repo-write-grant-card')).toBeInTheDocument();
    expect(screen.getByTestId('submit-repo-write-grants-btn')).toHaveTextContent(
      '确认授予 hospital_case_management 本版本隔离写权',
    );
    await user.type(screen.getByTestId('repo-grant-reason-input'), '单仓核对无误');
    await user.click(screen.getByTestId('submit-repo-write-grants-btn'));
    expect(onGrant).toHaveBeenCalledWith({
      expected_state_version: 5,
      repo_keys: ['hospital_case_management'],
      reason: '单仓核对无误',
    });

    render(
      <TaskImpactTriggerPanel
        task={SAMPLE_TASK}
        stateVersion={5}
        isSingleRepo
        isTerminal={false}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitImpact={vi.fn()}
      />,
    );
    await user.click(screen.getByTestId('toggle-impact-form-btn'));
    expect(screen.getByTestId('single-repo-add-repo-disabled-note')).toHaveTextContent(
      '当前项目为单仓结构',
    );
    const addRepoOpt = screen.getByRole('option', { name: /ADD_REPO/ }) as HTMLOptionElement;
    expect(addRepoOpt.disabled).toBe(true);
  });

  it('renders honest HEADLESS_CHECKS_ONLY acceptance state with real target_branch and named single-repo real delivery button', () => {
    render(
      <AcceptanceWorkspacePanel
        task={SAMPLE_TASK}
        revision={{
          id: 'REV-1',
          revision_no: 1,
          goal: '支持病历编号精确查询',
          pinned_policy_release_id: 'policy-v1.0',
          fix_rounds_used: 0,
          fix_rounds_limit: 3,
          acceptance_criteria: [{ id: 'A1', title: '单测全绿', status: 'PASS' }],
        }}
        runs={[]}
        artifacts={[]}
        testReports={null}
        workspace={{
          task_id: 'TASK-HOSP-1',
          revision_id: 'REV-1',
          run_id: 'RUN-H1',
          delivery_id: 'DEL-H1',
          state_version: 6,
          acceptance_decision_id: 'DEC-ACC-1',
          acceptance_todo_version: 1,
          can_submit_acceptance: true,
          preview_mode: 'HEADLESS_CHECKS_ONLY',
          access_checks: {
            preview_service_accessible: false,
            test_report_accessible: true,
            all_required_mrs_accessible: true,
            missing_access_items: [],
          },
          preview_service: {
            lease_id: 'lease-na',
            status: 'NOT_APPLICABLE',
            preview_path: null,
            tested_commits_hash: 'abc1234',
            snapshot_manifest_ref: 'snap-na',
            ready_at: null,
            expires_at: null,
            remaining_seconds: 0,
            can_restart: false,
            restore_unavailable_reason: null,
          },
          test_report_summary: {
            latest_round_no: 1,
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            outcome_category: 'PASS',
            ac_total: 1,
            ac_passed: 1,
            sanitized_all_clean: true,
          },
          repositories: [
            {
              repo_key: 'hospital_case_management',
              action_kind: 'CREATE_MR',
              tested_commit: '9c2e41b',
              target_branch: 'release/2.0',
              mr_ref: '!12',
              mr_url: 'http://10.67.76.72:8888/crb/hospital_case_management/-/merge_requests/12',
              merge_state: 'OPENED',
              observed_at: '2026-12-30T08:10:00Z',
              owner_can_access_mr: true,
            },
          ],
          overdue_status: { waiting_since: null, days_elapsed: 0, reminder_stage: 'NONE', is_overdue: false },
          next_revision_draft: { exists: false, updated_at: null },
        }}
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

    expect(screen.getByTestId('headless-acceptance-notice')).toHaveTextContent(
      '无可视化预览（仅构建与单测验收）',
    );
    expect(screen.queryByTestId('strip-open-preview-link')).toBeNull();
    expect(screen.queryByTestId('strip-lease-clock')).toBeNull();
    expect(screen.queryByTestId('acceptance-access-missing-banner')).toBeNull();
    expect(screen.getByTestId('lease-state-headless')).toBeInTheDocument();
    expect(document.body.textContent).toContain('release/2.0');

    render(
      <RealDeliveryConfirmPanel
        task={SAMPLE_TASK}
        decision={{
          id: 'DEC-REAL-H1',
          decision_type: 'DELIVERY_CONFIRM_REAL',
          title: '确认真实交付',
          todo_version: 1,
          binding_hash: 'sha256:h1',
        }}
        preflight={{
          preflight_id: 'PF-H1',
          decision_id: 'DEC-REAL-H1',
          task_id: 'TASK-HOSP-1',
          revision_id: 'REV-1',
          run_id: 'RUN-H1',
          delivery_mode: 'REAL',
          ready: true,
          binding_hash: 'sha256:h1',
          expires_at: '2026-12-31T08:00:00Z',
          checks_summary: {
            automated_test: 'PASS',
            independent_review: 'PASS',
            optional_checks: 'PASS',
            quarantine_blocked: false,
            owner_permissions_ok: true,
          },
          repositories: [
            {
              repo_key: 'hospital_case_management',
              action_kind: 'CREATE_MR',
              tested_commit: '9c2e41b',
              target_branch: 'release/2.0',
              frozen_target_head: '111aaaa',
              has_delivery_permission: true,
            },
          ],
          blocking_items: [],
        }}
        repositories={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onConfirmRealDecision={vi.fn()}
        onExecuteRealDelivery={vi.fn()}
        onRebuildPreflight={vi.fn()}
      />,
    );
    expect(screen.getByTestId('execute-real-delivery-btn')).toHaveTextContent(
      '确认真实交付 hospital_case_management 并生成 MR',
    );
    expect(screen.getByTestId('no-auto-merge-commitment')).toHaveTextContent('本平台绝不自动合并');
  });
});

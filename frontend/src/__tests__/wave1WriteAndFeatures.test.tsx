import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { normalizeApiError } from '../api/errors';
import { ControlledWriteClient } from '../api/writeClient';
import type { PlanVersionDetail } from '../api/writeTypes';
import { AdminEmergencyTab } from '../components/AdminEmergencyTab';
import { DecisionCard } from '../components/DecisionCard';
import { PlanAndTestcaseEditor } from '../components/PlanAndTestcaseEditor';
import { buildTestcaseDiff } from '../components/PlanDiffPanel';
import { ProjectPolicyEditor } from '../components/ProjectPolicyEditor';
import { TaskRevisionBar } from '../components/TaskRevisionBar';

describe('ControlledWriteClient — 幂等键、乐观锁、错误码映射与断线/撤权双重硬拦截', () => {
  it('blocks write requests immediately when connection is locked or task is revoked without calling fetch', async () => {
    const fetchMock = vi.fn();
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    let locked = true;
    let revoked = false;
    const client = new ControlledWriteClient({
      authClient: auth,
      fetchImpl: fetchMock,
      getGuardState: () => ({ isConnectionLocked: locked, isRevoked: revoked }),
    });

    await expect(
      client.resolveDecision('DEC-1', {
        expected_state_version: 2,
        expected_todo_version: 1,
        action: 'CONFIRM',
      }),
    ).rejects.toMatchObject({ code: 'CLIENT_CONNECTION_LOCKED' });
    expect(fetchMock).not.toHaveBeenCalled();

    locked = false;
    revoked = true;
    await expect(
      client.resolveDecision('DEC-1', {
        expected_state_version: 2,
        expected_todo_version: 1,
        action: 'CONFIRM',
      }),
    ).rejects.toMatchObject({ code: 'PERMISSION_REVOKED' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends unique 1-128 char non-whitespace Idempotency-Key, credentials: include, and handles 409/422/405', async () => {
    const keys: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      keys.push(headers['Idempotency-Key'] ?? '');
      expect(init?.credentials).toBe('include');

      if (url === '/v2/tasks') {
        return new Response(
          JSON.stringify({
            task_id: 'TASK-2001',
            revision_id: 'REV-2001-1',
            state_version: 1,
            status: 'DRAFT',
            missing_admission_items: [],
          }),
          { status: 201, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url.includes('/resolve')) {
        return new Response(
          JSON.stringify({
            error: {
              code: 'STATE_VERSION_CONFLICT',
              message: '版本已过期',
              retryable: true,
              operation_id: 'op-409',
              details: { current_state_version: 5, expected_state_version: 4 },
            },
          }),
          { status: 409, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({
          error: {
            code: 'READ_ONLY_MILESTONE_V2_1',
            message: '只读阶段',
            retryable: false,
            operation_id: 'op-405',
            details: {},
          },
        }),
        { status: 405, headers: { 'content-type': 'application/json' } },
      );
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const client = new ControlledWriteClient({ authClient: auth, fetchImpl: fetchMock });

    const created = await client.createTaskDraft({
      project_id: 'mall-core',
      title: '订单查询',
      goal: '精确匹配',
    });
    expect(created.task_id).toBe('TASK-2001');

    await expect(
      client.resolveDecision('DEC-1', {
        expected_state_version: 4,
        expected_todo_version: 1,
        action: 'CONFIRM',
      }),
    ).rejects.toMatchObject({ status: 409, code: 'STATE_VERSION_CONFLICT', isVersionConflict: true });

    await expect(
      client.resumeAdmission('TASK-2001', { expected_state_version: 1 }),
    ).rejects.toMatchObject({ status: 405, code: 'READ_ONLY_MILESTONE_V2_1', isReadOnlyBlocked: true });

    expect(keys).toHaveLength(3);
    expect(new Set(keys).size).toBe(3);
    for (const k of keys) {
      expect(k.length).toBeGreaterThanOrEqual(1);
      expect(k.length).toBeLessThanOrEqual(128);
      expect(/\s/.test(k)).toBe(false);
    }
  });
});

describe('Wave 1 核心组件 — 方案 Diff、必做项锁定、紧急停用二次确认与历史版本只读', () => {
  const plan1: PlanVersionDetail = {
    plan_version_id: 'PLAN-1',
    plan_no: 1,
    run_id: 'RUN-1024-1',
    status: 'REJECTED',
    plan: '仅改前端查询参数',
    reason: null,
    rejection_reason: '需补充后端精确查询校验与清空条件用例',
    testcase_digest: 'sha256:digest-p1',
    confirmed_repos: ['shop-web'],
    repo_baselines: { 'shop-web': 'a31f02c', 'mall-gateway': '2c11f90' },
    changed_ids: [],
    testcases: [
      { id: 'TC-1', ac_id: 'A1', title: '精确查询订单', steps: ['输入订单号'], expected_result: '返回 1 条' },
    ],
  };

  const plan2: PlanVersionDetail = {
    plan_version_id: 'PLAN-2',
    plan_no: 2,
    run_id: 'RUN-1024-1',
    status: 'CURRENT',
    plan: '前后端联改：前端传完整订单号，后端精确匹配',
    reason: null,
    testcase_digest: 'sha256:digest-p2',
    confirmed_repos: ['shop-web', 'order-api'],
    repo_baselines: { 'shop-web': 'a31f02c', 'order-api': '87ca410', 'mall-gateway': '2c11f90' },
    changed_ids: [],
    testcases: [
      { id: 'TC-1', ac_id: 'A1', title: '精确查询订单', steps: ['输入完整订单号', '点击查询'], expected_result: '返回 1 条' },
      { id: 'TC-2', ac_id: 'A2', title: '清空条件恢复列表', steps: ['点击清空'], expected_result: '恢复第一页' },
    ],
  };

  it('computes plan diff and renders PlanAndTestcaseEditor with Diff view & steps supplement lock', async () => {
    const user = userEvent.setup();
    const diff = buildTestcaseDiff(plan1, plan2);
    expect(diff.find((d) => d.id === 'TC-1')?.kind).toBe('MODIFIED');
    expect(diff.find((d) => d.id === 'TC-2')?.kind).toBe('ADDED');

    render(
      <PlanAndTestcaseEditor
        task={{
          id: 'TASK-1024',
          project_id: 'mall-core',
          owner_user_id: 'wang',
          owner_name: '王工',
          title: '订单查询',
          external_source: 'JIRA-4812',
          stage_label: '待确认方案与用例',
          state_version: 3,
          can_decide: true,
          readonly_workspace_only: false,
        }}
        revision={null}
        runs={[
          {
            id: 'RUN-1024-1',
            run_no: 1,
            node_id: 'runner-sh-02',
            status: 'RUNNING',
            attempt_fence_token: 1,
            summary: 'ok',
            approved_plan_id: 'PLAN-2',
            testing_started_at: null,
          },
        ]}
        decision={{
          id: 'DEC-PLAN',
          decision_type: 'PLAN_CONFIRM',
          title: '确认方案与用例',
          todo_version: 2,
          binding_hash: 'sha256:plan2',
          target_ref: 'PLAN-2',
        }}
        plans={[plan1, plan2]}
        availableActions={['STEPS_SUPPLEMENT']}
        connectionLocked={false}
        isViewingHistory={false}
        writeBusy={false}
        onSaveTestcases={vi.fn()}
        onSubmitStepsSupplement={vi.fn()}
      />,
    );

    await user.click(screen.getByTestId('toggle-plan-diff-btn'));
    const diffPanel = screen.getByTestId('plan-diff-view');
    expect(diffPanel).toBeInTheDocument();
    expect(within(diffPanel).getByText('+ 新增用例')).toBeInTheDocument();
    expect(within(diffPanel).getByText('~ 步骤/预期已变更')).toBeInTheDocument();

    await user.click(screen.getByTestId('toggle-steps-supplement-btn'));
    expect(screen.getByTestId('steps-supplement-preserved-note')).toBeInTheDocument();
    expect(screen.getByText(/方案正文与仓库范围已锁定只读/)).toBeInTheDocument();
  });

  it('locks mandatory project policy switches and publishes optional check changes', async () => {
    const user = userEvent.setup();
    const onPublish = vi.fn().mockResolvedValue(undefined);
    render(
      <ProjectPolicyEditor
        projectId="mall-core"
        policyVersion="policy-v2.4"
        checks={[
          { key: 'automated_test', name: '自动化测试', kind: 'MANDATORY', enabled: true },
          { key: 'independent_review', name: '独立审查', kind: 'MANDATORY', enabled: true },
          { key: 'sanitization_guard', name: '自动脱敏', kind: 'MANDATORY', enabled: true },
          { key: 'owner_gate_confirm', name: '本人确认', kind: 'MANDATORY', enabled: true },
          { key: 'sast_scan', name: '静态安全扫描', kind: 'PROJECT_OPTIONAL', enabled: false },
        ]}
        canManagePolicy
        connectionLocked={false}
        writeBusy={false}
        writeError={null}
        onPublishPolicy={onPublish}
      />,
    );

    expect(screen.getByTestId('mandatory-switch-automated_test')).toBeDisabled();
    expect(screen.getByTestId('mandatory-switch-independent_review')).toBeDisabled();
    expect(screen.getByTestId('mandatory-switch-sanitization_guard')).toBeDisabled();
    expect(screen.getByTestId('mandatory-switch-owner_gate_confirm')).toBeDisabled();

    await user.click(screen.getByTestId('optional-switch-sast_scan'));
    await user.type(screen.getByTestId('policy-change-reason-input'), '大促前加强安全检查');
    await user.click(screen.getByTestId('publish-policy-btn'));
    expect(onPublish).toHaveBeenCalledWith({
      optional_checks: [{ key: 'sast_scan', enabled: true }],
      change_reason: '大促前加强安全检查',
    });
  });

  it('requires exact scope confirmation text before triggering emergency halt', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(
      <AdminEmergencyTab
        canTriggerHalt
        connectionLocked={false}
        writeBusy={false}
        writeError={null}
        halts={[]}
        onSubmitHalt={onSubmit}
      />,
    );

    await user.click(screen.getByTestId('open-emergency-halt-modal-btn'));
    expect(screen.getByTestId('confirm-emergency-halt-btn')).toBeDisabled();

    await user.type(screen.getByTestId('halt-reason-input'), '数据库异常应急止损');
    await user.type(screen.getByTestId('halt-confirm-text-input'), 'wrong-id');
    expect(screen.getByTestId('confirm-emergency-halt-btn')).toBeDisabled();

    await user.clear(screen.getByTestId('halt-confirm-text-input'));
    await user.type(screen.getByTestId('halt-confirm-text-input'), 'mall-core');
    expect(screen.getByTestId('confirm-emergency-halt-btn')).toBeEnabled();

    await user.click(screen.getByTestId('confirm-emergency-halt-btn'));
    expect(onSubmit).toHaveBeenCalledWith({
      scope_type: 'PROJECT',
      scope_id: 'mall-core',
      active: true,
      reason: '数据库异常应急止损',
    });
  });

  it('renders history revision read-only banner and 409 conflict refresh in DecisionCard', async () => {
    const user = userEvent.setup();
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const conflictErr = normalizeApiError(409, {
      error: {
        code: 'STALE_STATE_VERSION',
        message: '任务状态已更新',
        retryable: true,
        operation_id: 'op-c409',
        details: { current_state_version: 9, expected_state_version: 8 },
      },
    });

    render(
      <>
        <TaskRevisionBar
          task={{
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '订单查询',
            external_source: 'JIRA-4812',
            stage_label: '待确认方案与用例',
            state_version: 8,
            can_decide: true,
            readonly_workspace_only: false,
          }}
          currentRevision={{
            id: 'REV-2',
            revision_no: 2,
            goal: 'v2',
            pinned_policy_release_id: 'policy-v2.4',
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            acceptance_criteria: [],
          }}
          viewingRevision={{
            id: 'REV-1',
            revision_no: 1,
            goal: 'v1',
            pinned_policy_release_id: 'policy-v2.4',
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            acceptance_criteria: [],
          }}
          revisions={[]}
          isViewingHistory
          nextRevisionDraft={null}
          connectionLocked={false}
          writeBusy={false}
          onSelectRevision={vi.fn()}
          onSaveNextDraft={vi.fn()}
          onSwitchNewRevision={vi.fn()}
        />
        <DecisionCard
          task={{
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '订单查询',
            external_source: 'JIRA-4812',
            stage_label: '待确认方案与用例',
            state_version: 8,
            can_decide: true,
            readonly_workspace_only: false,
          }}
          revision={null}
          decision={{
            id: 'DEC-1',
            decision_type: 'PLAN_CONFIRM',
            title: '确认方案',
            todo_version: 2,
            binding_hash: 'sha256:abc',
          }}
          repos={[]}
          connectionLocked={false}
          isViewingHistory
          readOnly={false}
          writeError={conflictErr}
          onRefreshState={onRefresh}
        />
      </>,
    );

    expect(screen.getByTestId('history-revision-banner')).toHaveTextContent('正在查看历史需求版本 v1');
    expect(screen.getByTestId('decision-card').querySelector('[data-decision-action="primary"]')).toBeDisabled();
    await user.click(screen.getByTestId('conflict-refresh-btn'));
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });
});

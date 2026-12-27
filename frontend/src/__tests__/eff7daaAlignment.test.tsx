import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import {
  normalizeExecutionConflictFiles,
  normalizeExecutionView,
  normalizeHandoverConflictEntry,
  normalizeOptionalChecks,
  normalizeTaskDetailResponse,
} from '../api/responseNormalizers';
import type { TaskDetailCore, TaskDetailResponse } from '../api/types';
import type { ExecutionView } from '../api/wave2Types';
import { AIExecutionProgressCard } from '../components/AIExecutionProgressCard';
import { ReturnConflictStatePanel } from '../components/HandoverActivePanels';
import { PlanRepoBaselineTable } from '../components/PlanRepoBaselineTable';
import { RepoWriteGrantsPanel } from '../components/RepoWriteGrantsPanel';

const planningTask: TaskDetailCore = {
  id: 'TASK-PLAN-1',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '规划期空数组安全回归验证',
  external_source: 'JIRA-PLAN-1',
  stage_label: '只读规划中',
  state_version: 2,
  can_decide: true,
  readonly_workspace_only: false,
  active_run_id: 'RUN-PLAN-1',
};

describe('eff7daa 契约校正：ExecutionView.optional_checks / conflict_files 与规划期空数组兜底', () => {
  it('normalizes optional_checks string values while remaining compatible with legacy boolean and object values', () => {
    expect(
      normalizeOptionalChecks({
        sast_scan: 'PASS',
        perf_check: 'SKIPPED',
        legacy_ok: true,
        legacy_fail: false,
        legacy_obj: { status: 'WARN' },
      }),
    ).toEqual({
      sast_scan: 'PASS',
      perf_check: 'SKIPPED',
      legacy_ok: 'PASS',
      legacy_fail: 'FAIL',
      legacy_obj: 'WARN',
    });

    expect(normalizeOptionalChecks(null)).toEqual({});
    expect(normalizeOptionalChecks(undefined)).toEqual({});
  });

  it('normalizes ExecutionView.conflict_files as string[] and renders both string and structured entries in ReturnConflictStatePanel', () => {
    expect(
      normalizeExecutionConflictFiles([
        'order-api:order.json',
        { repo_key: 'shop-web', file_path: 'index.html', conflict_type: 'OUT_OF_SCOPE', summary: '越权改动' },
      ]),
    ).toEqual(['order-api:order.json', 'shop-web:index.html']);

    expect(normalizeExecutionConflictFiles(undefined)).toEqual([]);

    const fromString = normalizeHandoverConflictEntry('order-api:order.json');
    expect(fromString).toMatchObject({ repo_key: 'order-api', file_path: 'order.json' });

    render(
      <ReturnConflictStatePanel
        task={planningTask}
        handover={{
          status: 'RETURN_CONFLICT',
          can_write_repos: true,
          conflict_files: [
            'order-api:order.json',
            {
              repo_key: 'shop-web',
              file_path: 'index.html',
              conflict_type: 'OUT_OF_SCOPE',
              summary: '超出授权范围',
            },
          ],
        }}
        baseDisabled={false}
        writeBusy={false}
        conflictErrorBox={null}
        onReturnHandover={vi.fn()}
        onCancelConflictReturn={vi.fn()}
      />,
    );

    expect(screen.getByTestId('handover-state-return-conflict')).toHaveTextContent('order-api');
    expect(screen.getByTestId('handover-state-return-conflict')).toHaveTextContent('order.json');
    expect(screen.getByTestId('handover-state-return-conflict')).toHaveTextContent('index.html');
    expect(screen.getByTestId('handover-state-return-conflict')).toHaveTextContent('超出授权范围');
  });

  it('provides safe empty-array fallbacks for planning-phase ExecutionView and TaskDetail payloads via ReadOnlyApiClient', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url.endsWith('/execution')) {
        return new Response(
          JSON.stringify({
            run_id: 'RUN-PLAN-1',
            stage: 'PLANNING',
            phase: 'PLANNING',
            state_version: 2,
            executor_mode: 'deterministic',
            role_profile: 'PLANNER',
            model_id: 'deterministic-v1',
            optional_checks: { lint: 'PASS' },
            conflict_files: null,
            confirmed_repos: undefined,
            writable_repos: null,
            available_actions: undefined,
            sanitized_trace_steps: null,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response(
        JSON.stringify({
          task: planningTask,
          revision: null,
          runs: null,
          open_decisions: undefined,
          artifacts: null,
          delivery_repositories: undefined,
          plan_versions: [
            {
              plan_version_id: 'PLAN-1',
              plan_no: 1,
              run_id: 'RUN-PLAN-1',
              plan: '只读规划中',
              testcases: null,
              testcase_digest: 'sha256:empty',
              confirmed_repos: null,
              repo_baselines: { 'order-api': 'abc1234' },
              changed_ids: null,
              reason: null,
              status: 'DRAFT',
            },
          ],
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const client = new ReadOnlyApiClient({ authClient: auth, fetchImpl: fetchMock });

    const exec = await client.getTaskExecution('TASK-PLAN-1');
    expect(exec.confirmed_repos).toEqual([]);
    expect(exec.writable_repos).toEqual([]);
    expect(exec.available_actions).toEqual([]);
    expect(exec.conflict_files).toEqual([]);
    expect(exec.sanitized_trace_steps).toEqual([]);
    expect(exec.optional_checks).toEqual({ lint: 'PASS' });

    const detail = await client.getTaskDetail('TASK-PLAN-1');
    expect(detail.runs).toEqual([]);
    expect(detail.open_decisions).toEqual([]);
    expect(detail.artifacts).toEqual([]);
    expect(detail.delivery_repositories).toEqual([]);
    expect(detail.plan_versions?.[0]?.confirmed_repos).toEqual([]);
    expect(detail.plan_versions?.[0]?.testcases).toEqual([]);
    expect(detail.plan_versions?.[0]?.changed_ids).toEqual([]);

    // 直接向组件传入缺失数组字段也不抛出任何空指针
    const rawPlanningExec = normalizeExecutionView({
      run_id: 'RUN-PLAN-1',
      stage: 'PLANNING',
      state_version: 2,
      executor_mode: 'deterministic',
      role_profile: 'PLANNER',
      model_id: 'deterministic-v1',
    } as ExecutionView);

    const normalizedDetail = normalizeTaskDetailResponse({
      task: planningTask,
      revision: null,
    } as unknown as TaskDetailResponse);
    expect(normalizedDetail.available_actions).toEqual([]);

    render(
      <>
        <AIExecutionProgressCard
          task={planningTask}
          revision={null}
          execution={rawPlanningExec}
          runs={[]}
          plans={[]}
          reviews={[]}
          connectionLocked={false}
          isViewingHistory={false}
          readOnly={false}
          writeBusy={false}
          onSubmitOperation={vi.fn()}
          onRefreshState={vi.fn()}
        />
        <RepoWriteGrantsPanel
          task={planningTask}
          execution={rawPlanningExec}
          handover={null}
          isTerminal={false}
          connectionLocked={false}
          isViewingHistory={false}
          readOnly={false}
          writeBusy={false}
          writeError={null}
          onGrantWriteAccess={vi.fn()}
          onRetryOperation={vi.fn()}
        />
        <PlanRepoBaselineTable
          plan={{
            plan_version_id: 'PLAN-1',
            plan_no: 1,
            run_id: 'RUN-PLAN-1',
            plan: '只读规划中',
            testcases: [],
            testcase_digest: 'sha256:empty',
            confirmed_repos: undefined as unknown as string[],
            repo_baselines: { 'order-api': 'abc1234' },
            changed_ids: [],
            reason: null,
            status: 'DRAFT',
          }}
        />
      </>,
    );

    expect(screen.getByTestId('ai-execution-progress-card')).toBeInTheDocument();
    expect(screen.getByText('order-api')).toBeInTheDocument();
  });
});

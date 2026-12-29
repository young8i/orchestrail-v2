import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ControlledWriteClient } from '../api/writeClient';
import type { TaskDetailResponse } from '../api/types';
import { TaskRevisionBar } from '../components/TaskRevisionBar';
import { TaskComposerView } from '../views/TaskComposerView';

const mockWorkspace = vi.hoisted(() => ({
  authSession: { actor: { id: 'wang', name: '王工', dept: '电商' } },
  health: {
    mn01_demo_direct: false,
    default_browser_runner: 'playwright_chromium' as 'playwright_chromium' | 'ego_lite',
  },
  projectReadiness: {
    project_id: 'mall-core',
    name: '核心商城',
    policy_version: 'policy-v2.4',
    readiness_status: 'READY',
    repositories: [],
    checks: [],
    default_browser_runner: 'playwright_chromium' as 'playwright_chromium' | 'ego_lite',
    allowed_browser_runners: ['playwright_chromium', 'ego_lite'] as Array<'playwright_chromium' | 'ego_lite'>,
  },
  editingDraftTaskId: null as string | null,
  taskDetail: null as TaskDetailResponse | null,
  isConnectionLocked: false,
  apiClient: { getTaskDetail: vi.fn() },
  writeActions: {
    writeBusy: false,
    createTaskDraft: vi.fn(),
    updateTaskDraft: vi.fn(),
    submitRevision: vi.fn(),
    checkDuplicateSources: vi.fn(),
    resumeAdmission: vi.fn(),
  },
  openTask: vi.fn(),
  setActiveView: vi.fn(),
  registerDirtyGuard: vi.fn(),
}));

vi.mock('../state/workspaceStore', () => ({ useWorkspace: () => mockWorkspace }));

function makeEgoLiteDraftDetail(taskId = 'TASK-EGO-01'): TaskDetailResponse {
  return {
    task: {
      id: taskId,
      project_id: 'mall-core',
      owner_user_id: 'wang',
      owner_name: '王工',
      title: '已保存 Ego Lite 草稿',
      external_source: '',
      stage_label: 'DRAFT',
      state_version: 2,
      can_decide: true,
      readonly_workspace_only: false,
    },
    revision: {
      id: 'REV-EGO-1',
      revision_no: 1,
      goal: '已保存草稿目标边界',
      pinned_policy_release_id: '',
      delivery_mode: 'SIMULATION',
      fix_rounds_used: 0,
      fix_rounds_limit: 3,
      acceptance_criteria: [{ id: 'A1', title: '订单状态一致', expected: 'paid' }],
      browser_runner: 'ego_lite',
      browser_profile_policy: 'ISOLATED_EPHEMERAL',
    },
    runs: [],
    open_decisions: [],
    artifacts: [],
    delivery_repositories: [],
    missing_admission_items: [],
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  mockWorkspace.health = { mn01_demo_direct: false, default_browser_runner: 'playwright_chromium' };
  mockWorkspace.projectReadiness = {
    project_id: 'mall-core',
    name: '核心商城',
    policy_version: 'policy-v2.4',
    readiness_status: 'READY',
    repositories: [],
    checks: [],
    default_browser_runner: 'playwright_chromium',
    allowed_browser_runners: ['playwright_chromium', 'ego_lite'],
  };
  mockWorkspace.editingDraftTaskId = null;
  mockWorkspace.taskDetail = null;
  mockWorkspace.writeActions.createTaskDraft.mockResolvedValue({
    task_id: 'TASK-NEW-01',
    revision_id: 'REV-NEW-1',
    state_version: 1,
    status: 'DRAFT',
    missing_admission_items: [],
  });
  mockWorkspace.writeActions.updateTaskDraft.mockResolvedValue({
    task_id: 'TASK-EGO-01',
    revision_id: 'REV-EGO-1',
    state_version: 3,
    status: 'DRAFT',
    missing_admission_items: [],
  });
  mockWorkspace.writeActions.submitRevision.mockResolvedValue({
    task_id: 'TASK-EGO-01',
    revision_id: 'REV-EGO-1',
    run_id: 'RUN-EGO-1',
    state_version: 4,
    pinned_policy_release_id: 'pol-1',
    workflow_release_id: 'wf-1',
    operation_id: 'op-sub-1',
  });
});

describe('Wave N-2/N-3 浏览器驱动切回 playwright_chromium 显式回传对齐', () => {
  it('sends browser_runner="playwright_chromium" and browser_profile_policy=null on PATCH and POST /revisions when switching a saved ego_lite draft back', async () => {
    const user = userEvent.setup();
    mockWorkspace.editingDraftTaskId = 'TASK-EGO-01';
    mockWorkspace.taskDetail = makeEgoLiteDraftDetail('TASK-EGO-01');

    render(<TaskComposerView />);

    expect(screen.getByTestId('browser-runner-opt-ego-lite')).toHaveAttribute('aria-checked', 'true');
    await user.click(screen.getByTestId('browser-runner-opt-playwright'));
    expect(screen.getByTestId('browser-runner-opt-playwright')).toHaveAttribute('aria-checked', 'true');

    await user.click(screen.getByTestId('save-draft-btn'));
    await waitFor(() => expect(mockWorkspace.writeActions.updateTaskDraft).toHaveBeenCalledTimes(1));
    expect(mockWorkspace.writeActions.updateTaskDraft).toHaveBeenCalledWith(
      'TASK-EGO-01',
      expect.objectContaining({
        expected_state_version: 2,
        browser_runner: 'playwright_chromium',
        browser_profile_policy: null,
      }),
    );

    await user.click(screen.getByTestId('submit-initial-revision-btn'));
    await waitFor(() => expect(mockWorkspace.writeActions.submitRevision).toHaveBeenCalledTimes(1));
    expect(mockWorkspace.writeActions.submitRevision).toHaveBeenCalledWith(
      'TASK-EGO-01',
      expect.objectContaining({
        expected_state_version: 3,
        mode: 'SUBMIT_INITIAL',
        browser_runner: 'playwright_chromium',
        browser_profile_policy: null,
      }),
    );
  });

  it('sends explicit switchback fields on POST/PATCH/revisions when a newly saved ego_lite draft is switched back to playwright_chromium in the same session', async () => {
    const user = userEvent.setup();
    mockWorkspace.writeActions.updateTaskDraft.mockResolvedValue({
      task_id: 'TASK-NEW-01',
      revision_id: 'REV-NEW-1',
      state_version: 2,
      status: 'DRAFT',
      missing_admission_items: [],
    });

    render(<TaskComposerView />);
    await user.type(screen.getByTestId('composer-title-input'), '同会话切回演练');
    await user.type(screen.getByTestId('composer-goal-input'), '验证切回驱动');
    await user.type(screen.getByTestId('ac-title-0'), '核对驱动');
    await user.type(screen.getByTestId('ac-expected-0'), 'playwright_chromium');
    await user.click(screen.getByTestId('browser-runner-opt-ego-lite'));
    await user.click(screen.getByTestId('save-draft-btn'));

    await waitFor(() => expect(mockWorkspace.writeActions.createTaskDraft).toHaveBeenCalledTimes(1));
    expect(mockWorkspace.writeActions.createTaskDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        browser_runner: 'ego_lite',
        browser_profile_policy: 'ISOLATED_EPHEMERAL',
      }),
    );

    await user.click(screen.getByTestId('browser-runner-opt-playwright'));
    await user.click(screen.getByTestId('submit-initial-revision-btn'));

    await waitFor(() => expect(mockWorkspace.writeActions.submitRevision).toHaveBeenCalledTimes(1));
    expect(mockWorkspace.writeActions.updateTaskDraft).toHaveBeenCalledWith(
      'TASK-NEW-01',
      expect.objectContaining({
        expected_state_version: 1,
        browser_runner: 'playwright_chromium',
        browser_profile_policy: null,
      }),
    );
    expect(mockWorkspace.writeActions.submitRevision).toHaveBeenCalledWith(
      'TASK-NEW-01',
      expect.objectContaining({
        expected_state_version: 2,
        mode: 'SUBMIT_INITIAL',
        browser_runner: 'playwright_chromium',
        browser_profile_policy: null,
      }),
    );
  });

  it('keeps PUT /next-revision-draft compliant with 61a860b NextDraft (additionalProperties: false) and sends browser_runner="playwright_chromium" + browser_profile_policy=null on SWITCH_NEW_REVISION', async () => {
    const user = userEvent.setup();
    const onSaveNextDraft = vi.fn().mockResolvedValue(undefined);
    const onSwitchNewRevision = vi.fn().mockResolvedValue(undefined);
    const baseProps = {
      task: {
        id: 'TASK-REV-01',
        project_id: 'mall-core',
        owner_user_id: 'wang',
        owner_name: '王工',
        title: '修订切回演练',
        external_source: 'JIRA-9001',
        stage_label: '待确认方案与用例',
        state_version: 5,
        can_decide: true,
        readonly_workspace_only: false,
      },
      currentRevision: {
        id: 'REV-1',
        revision_no: 1,
        goal: 'v1 目标',
        pinned_policy_release_id: 'pol-1',
        delivery_mode: 'SIMULATION',
        fix_rounds_used: 0,
        fix_rounds_limit: 3,
        acceptance_criteria: [{ id: 'A1', title: '订单状态', expected: 'paid' }],
        browser_runner: 'ego_lite' as const,
        browser_profile_policy: 'ISOLATED_EPHEMERAL' as const,
      },
      viewingRevision: null,
      revisions: [],
      isViewingHistory: false,
      nextRevisionDraft: {
        goal: 'v2 已保存草稿目标',
        acceptance_criteria: [{ id: 'A1', title: '订单状态', expected: 'paid' }],
        change_reason: '准备切回默认无头浏览器',
      },
      connectionLocked: false,
      writeBusy: false,
      onSelectRevision: vi.fn().mockResolvedValue(undefined),
      onSaveNextDraft,
      onSwitchNewRevision,
    };

    const { rerender } = render(<TaskRevisionBar {...baseProps} />);
    await user.click(screen.getByTestId('toggle-next-revision-draft-btn'));
    const select = screen.getByTestId('next-rev-browser-select') as HTMLSelectElement;
    expect(select.value).toBe('ego_lite');

    await user.selectOptions(select, 'playwright_chromium');
    expect(select.value).toBe('playwright_chromium');

    // 1. PUT /v2/tasks/{id}/next-revision-draft 严格遵循 61a860b NextDraft (additionalProperties: false)
    await user.click(screen.getByTestId('save-next-draft-btn'));
    await waitFor(() => expect(onSaveNextDraft).toHaveBeenCalledTimes(1));
    const draftPayload = onSaveNextDraft.mock.calls[0]![0] as Record<string, unknown>;
    expect(draftPayload).toEqual({
      goal: 'v2 已保存草稿目标',
      acceptance_criteria: [{ id: 'A1', title: '订单状态', expected: 'paid' }],
      change_reason: '准备切回默认无头浏览器',
      expected_state_version: 5,
    });
    expect('browser_runner' in draftPayload).toBe(false);
    expect('browser_profile_policy' in draftPayload).toBe(false);

    // 保存草稿后服务端回传更新的 nextRevisionDraft，不冲掉刚选中的 playwright_chromium
    rerender(
      <TaskRevisionBar
        {...baseProps}
        nextRevisionDraft={{
          goal: 'v2 已保存草稿目标',
          acceptance_criteria: [{ id: 'A1', title: '订单状态', expected: 'paid' }],
          change_reason: '准备切回默认无头浏览器',
        }}
      />,
    );
    expect((screen.getByTestId('next-rev-browser-select') as HTMLSelectElement).value).toBe(
      'playwright_chromium',
    );

    // 2. 正式切版 POST /v2/tasks/{id}/revisions 精确携带 browser_runner: "playwright_chromium" 与 browser_profile_policy: null
    await user.click(screen.getByTestId('open-switch-revision-modal-btn'));
    await user.click(screen.getByTestId('confirm-switch-revision-btn'));
    await waitFor(() => expect(onSwitchNewRevision).toHaveBeenCalledTimes(1));
    expect(onSwitchNewRevision).toHaveBeenCalledWith(
      expect.objectContaining({
        expected_state_version: 5,
        mode: 'SWITCH_NEW_REVISION',
        browser_runner: 'playwright_chromium',
        browser_profile_policy: null,
      }),
    );
  });

  it('serializes browser_profile_policy: null verbatim on PATCH /v2/tasks/{id} and POST /v2/tasks/{id}/revisions in ControlledWriteClient', async () => {
    const sentBodies: Array<{ url: string; method: string; body: Record<string, unknown> }> = [];
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      sentBodies.push({
        url,
        method: init?.method ?? 'GET',
        body: JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>,
      });
      return new Response(
        JSON.stringify({
          task_id: 'TASK-EGO-01',
          revision_id: 'REV-1',
          run_id: 'RUN-1',
          state_version: 3,
          status: 'DRAFT',
          missing_admission_items: [],
          pinned_policy_release_id: 'pol-1',
          workflow_release_id: 'wf-1',
          operation_id: 'op-1',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    });
    const client = new ControlledWriteClient({
      authClient: new DefaultAuthClient({ fetchImpl: fetchMock }),
      fetchImpl: fetchMock,
    });

    await client.updateTaskDraft('TASK-EGO-01', {
      expected_state_version: 2,
      browser_runner: 'playwright_chromium',
      browser_profile_policy: null,
    });
    await client.submitRevision('TASK-EGO-01', {
      expected_state_version: 3,
      mode: 'SWITCH_NEW_REVISION',
      goal: '切回无头浏览器',
      acceptance_criteria: [{ id: 'A1', title: '状态一致', expected: 'paid' }],
      delivery_mode: 'SIMULATION',
      browser_runner: 'playwright_chromium',
      browser_profile_policy: null,
    });

    expect(sentBodies).toHaveLength(2);
    expect(sentBodies[0]!.body).toMatchObject({
      browser_runner: 'playwright_chromium',
      browser_profile_policy: null,
    });
    expect(sentBodies[1]!.body).toMatchObject({
      mode: 'SWITCH_NEW_REVISION',
      browser_runner: 'playwright_chromium',
      browser_profile_policy: null,
    });
  });

  it('explicitly sends playwright_chromium and null policy on POST /v2/tasks when project default is ego_lite', async () => {
    const user = userEvent.setup();
    mockWorkspace.projectReadiness.default_browser_runner = 'ego_lite';
    render(<TaskComposerView />);
    await user.type(screen.getByTestId('composer-title-input'), '覆盖项目默认驱动');
    await user.type(screen.getByTestId('composer-goal-input'), '明确使用无头浏览器');
    await user.click(screen.getByTestId('browser-runner-opt-playwright'));
    await user.click(screen.getByTestId('save-draft-btn'));
    await waitFor(() => expect(mockWorkspace.writeActions.createTaskDraft).toHaveBeenCalledTimes(1));
    expect(mockWorkspace.writeActions.createTaskDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        browser_runner: 'playwright_chromium',
        browser_profile_policy: null,
      }),
    );
  });
});

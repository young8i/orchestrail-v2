import { useCallback, useState, type MutableRefObject } from 'react';
import { ApiError } from '../api/errors';
import type { ControlledWriteClient } from '../api/writeClient';
import type {
  BudgetOverrideRequest,
  CreateTaskDraftRequest,
  EmergencyHaltRequest,
  ExternalSourceInput,
  NextRevisionDraftRequest,
  ResolveDecisionRequest,
  StepsSupplementRequest,
  SubmitRevisionRequest,
  UpdatePlanTestcasesRequest,
  UpdatePolicyPackRequest,
  UpdateTaskDraftRequest,
} from '../api/writeTypes';
import { useOnboardingWriteActions } from './useOnboardingWriteActions';
import { useWave2WriteActions } from './useWave2WriteActions';
import { useWave3WriteActions } from './useWave3WriteActions';
import type { WorkspaceWriteActions, WriteFeedbackNotice } from './workspaceTypes';

export interface UseWorkspaceWriteActionsParams {
  writeClient: ControlledWriteClient;
  epochRef: MutableRefObject<number>;
  loadWorkspaceLists: (epoch: number) => Promise<{ firstTaskId: string | null; ok: boolean }>;
  loadTaskAuthoritativeState: (
    taskId: string,
    epoch: number,
    revisionId?: string | null,
  ) => Promise<boolean>;
  loadAcceptanceAndRetention: (taskId: string, epoch: number) => Promise<void>;
}

export function useWorkspaceWriteActions({
  writeClient,
  epochRef,
  loadWorkspaceLists,
  loadTaskAuthoritativeState,
  loadAcceptanceAndRetention,
}: UseWorkspaceWriteActionsParams): WorkspaceWriteActions {
  const [writeBusy, setWriteBusy] = useState(false);
  const [writeError, setWriteError] = useState<ApiError | null>(null);
  const [writeNotice, setWriteNotice] = useState<WriteFeedbackNotice | null>(null);

  const clearWriteFeedback = useCallback(() => {
    setWriteError(null);
    setWriteNotice(null);
  }, []);

  const runWrite = useCallback(
    async <T,>(fn: () => Promise<T>, noticeBuilder?: (result: T) => WriteFeedbackNotice | null) => {
      setWriteBusy(true);
      setWriteError(null);
      try {
        const res = await fn();
        if (noticeBuilder) setWriteNotice(noticeBuilder(res));
        return res;
      } catch (err) {
        if (err instanceof ApiError) setWriteError(err);
        throw err;
      } finally {
        setWriteBusy(false);
      }
    },
    [],
  );

  const createTaskDraft = useCallback(
    (body: CreateTaskDraftRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.createTaskDraft(body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `草稿已保存（${res.task_id}）`,
          detail: `状态版本 v${res.state_version} · 负责人已自动绑定为当前本人`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const updateTaskDraft = useCallback(
    (taskId: string, body: UpdateTaskDraftRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.updateTaskDraft(taskId, body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `草稿已更新（${res.task_id}）`,
          detail: `当前状态版本 v${res.state_version}`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const checkDuplicateSources = useCallback(
    (taskId: string, source: ExternalSourceInput) =>
      writeClient.checkDuplicateSources(taskId, source),
    [writeClient],
  );

  const submitRevision = useCallback(
    (taskId: string, body: SubmitRevisionRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitRevision(taskId, body);
          const epoch = epochRef.current;
          await Promise.all([
            loadWorkspaceLists(epoch),
            loadTaskAuthoritativeState(taskId, epoch, null),
          ]);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title:
            body.mode === 'SWITCH_NEW_REVISION'
              ? `已正式切换到新版需求（${res.revision_id}）`
              : `已受理准入并进入只读规划（${res.task_id}）`,
          detail: res.pinned_policy_release_id
            ? `已冻结规则版本 ${res.pinned_policy_release_id} · operation_id: ${res.operation_id}`
            : `operation_id: ${res.operation_id}`,
        }),
      ),
    [epochRef, loadTaskAuthoritativeState, loadWorkspaceLists, runWrite, writeClient],
  );

  const saveNextRevisionDraft = useCallback(
    (taskId: string, body: NextRevisionDraftRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.saveNextRevisionDraft(taskId, body);
          await loadTaskAuthoritativeState(taskId, epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'info',
          title: '已存下一版需求草稿（未生效）',
          detail: `未改变当前状态版本（v${res.state_version}），原待办不受影响`,
        }),
      ),
    [epochRef, loadTaskAuthoritativeState, runWrite, writeClient],
  );

  const resumeAdmission = useCallback(
    (taskId: string, expectedStateVersion: number) =>
      runWrite(
        async () => {
          const res = await writeClient.resumeAdmission(taskId, {
            expected_state_version: expectedStateVersion,
          });
          const epoch = epochRef.current;
          await Promise.all([
            loadWorkspaceLists(epoch),
            loadTaskAuthoritativeState(taskId, epoch),
          ]);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: '本人已确认条件就绪，已受理进入只读规划',
          detail: res.pinned_policy_release_id
            ? `已冻结规则版本 ${res.pinned_policy_release_id} · v${res.state_version}`
            : `状态版本 v${res.state_version}`,
        }),
      ),
    [epochRef, loadTaskAuthoritativeState, loadWorkspaceLists, runWrite, writeClient],
  );

  const updatePlanTestcases = useCallback(
    (taskId: string, planId: string, body: UpdatePlanTestcasesRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.updatePlanTestcases(taskId, planId, body);
          const epoch = epochRef.current;
          await Promise.all([
            loadWorkspaceLists(epoch),
            loadTaskAuthoritativeState(taskId, epoch),
          ]);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `测试用例修改已保存（待办版本 #${res.todo_version}）`,
          detail: `新方案版本 ${res.plan_version_id} · 摘要 ${res.testcase_digest.slice(0, 16)}`,
        }),
      ),
    [epochRef, loadTaskAuthoritativeState, loadWorkspaceLists, runWrite, writeClient],
  );

  const submitStepsSupplement = useCallback(
    (taskId: string, planId: string, body: StepsSupplementRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitStepsSupplement(taskId, planId, body);
          const epoch = epochRef.current;
          await Promise.all([
            loadWorkspaceLists(epoch),
            loadTaskAuthoritativeState(taskId, epoch),
          ]);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已提交开测前步骤补充（待办 #${res.todo_version}）`,
          detail: '仅需局部重确认变化用例，未变用例与原方案范围保持沿用',
        }),
      ),
    [epochRef, loadTaskAuthoritativeState, loadWorkspaceLists, runWrite, writeClient],
  );

  const resolveDecision = useCallback(
    (decisionId: string, body: ResolveDecisionRequest, taskId?: string) =>
      runWrite(
        async () => {
          const res = await writeClient.resolveDecision(decisionId, body, taskId);
          const epoch = epochRef.current;
          const tasksToSync: Array<Promise<unknown>> = [loadWorkspaceLists(epoch)];
          if (taskId) tasksToSync.push(loadTaskAuthoritativeState(taskId, epoch));
          await Promise.all(tasksToSync);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title:
            res.status === 'ACCEPTED'
              ? '命令已受理，等待执行端确认'
              : `决定已生效（状态版本 v${res.state_version}）`,
          detail: `resolution_id: ${res.resolution_id} · operation_id: ${res.operation_id}`,
        }),
      ),
    [epochRef, loadTaskAuthoritativeState, loadWorkspaceLists, runWrite, writeClient],
  );

  const updateProjectPolicyPack = useCallback(
    (projectId: string, body: UpdatePolicyPackRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.updateProjectPolicyPack(projectId, body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `项目规则已发布新版本（${res.policy_version ?? '已更新'}）`,
          detail: `operation_id: ${res.operation_id} · 仅影响尚未首次进入规划的任务`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const submitEmergencyHalt = useCallback(
    (body: EmergencyHaltRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitEmergencyHalt(body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: body.active ? 'warn' : 'ok',
          title: body.active
            ? `已触发紧急停用（${body.scope_type}:${body.scope_id}）`
            : `已解除紧急停用（${body.scope_type}:${body.scope_id}）`,
          detail: `operation_id: ${res.operation_id} · ${
            body.active
              ? '实时生效且不改写任务已冻结检查规则'
              : '已留据并通知受影响任务本人复核继续（review_required 时须本人 resume）'
          }`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const submitBudgetOverride = useCallback(
    (body: BudgetOverrideRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitBudgetOverride(body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已批准单次软预算额度放行（${res.operation_id}）`,
          detail: `任务 ${body.task_id} · 附加额度 ${body.extra_amount_limit} · 放行后仍须本人显式确认继续`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const wave2 = useWave2WriteActions({
    writeClient,
    epochRef,
    runWrite,
    loadWorkspaceLists,
    loadTaskAuthoritativeState,
  });

  const wave3 = useWave3WriteActions({
    writeClient,
    epochRef,
    runWrite,
    loadWorkspaceLists,
    loadTaskAuthoritativeState,
    loadAcceptanceAndRetention,
  });

  const onboarding = useOnboardingWriteActions({
    writeClient,
    epochRef,
    runWrite,
    loadWorkspaceLists,
  });

  return {
    writeBusy,
    writeError,
    writeNotice,
    clearWriteFeedback,
    createTaskDraft,
    updateTaskDraft,
    checkDuplicateSources,
    submitRevision,
    saveNextRevisionDraft,
    resumeAdmission,
    updatePlanTestcases,
    submitStepsSupplement,
    resolveDecision,
    updateProjectPolicyPack,
    submitEmergencyHalt,
    submitBudgetOverride,
    ...wave2,
    ...wave3,
    ...onboarding,
  };
}

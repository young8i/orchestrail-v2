import { useCallback, type MutableRefObject } from 'react';
import type {
  DrainExecutionNodeRequest,
  DrainExecutionNodeResponse,
} from '../api/executionNodeTypes';
import type { ControlledWriteClient } from '../api/writeClient';
import type {
  CreateImpactRequest,
  DeliveryPreflightResponse,
  HandoverRequestBody,
  HandoverReturnBody,
  RepoWriteGrantsRequest,
  SafeStopVerifyRequest,
  SimulateDeliveryRequest,
  SubmitReviewObjectionsRequest,
  TaskOperationRequest,
  VerifyQuarantineCopyRequest,
} from '../api/wave2Types';
import type { WriteFeedbackNotice } from './workspaceTypes';

export interface UseWave2WriteActionsParams {
  writeClient: ControlledWriteClient;
  epochRef: MutableRefObject<number>;
  runWrite: <T>(
    fn: () => Promise<T>,
    noticeBuilder?: (result: T) => WriteFeedbackNotice | null,
  ) => Promise<T>;
  loadWorkspaceLists: (epoch: number) => Promise<{ firstTaskId: string | null; ok: boolean }>;
  loadTaskAuthoritativeState: (
    taskId: string,
    epoch: number,
    revisionId?: string | null,
  ) => Promise<boolean>;
}

export function useWave2WriteActions({
  writeClient,
  epochRef,
  runWrite,
  loadWorkspaceLists,
  loadTaskAuthoritativeState,
}: UseWave2WriteActionsParams) {
  const syncTask = useCallback(
    async (taskId: string) => {
      const epoch = epochRef.current;
      await Promise.all([
        loadWorkspaceLists(epoch),
        loadTaskAuthoritativeState(taskId, epoch),
      ]);
    },
    [epochRef, loadTaskAuthoritativeState, loadWorkspaceLists],
  );

  const requestHandover = useCallback(
    (taskId: string, body: HandoverRequestBody) =>
      runWrite(
        async () => {
          const res = await writeClient.requestHandover(taskId, body);
          await syncTask(taskId);
          return res;
        },
        (res) => ({
          tone: 'warn',
          title: '已发起本人接手请求，等待 Agent 全单停写回执',
          detail: `operation_id: ${res.operation_id} · 收到停写回执前请勿修改代码`,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const returnHandover = useCallback(
    (taskId: string, body: HandoverReturnBody) =>
      runWrite(
        async () => {
          const res = await writeClient.returnHandover(taskId, body);
          await syncTask(taskId);
          return res;
        },
        (res) =>
          res.conflict_files && res.conflict_files.length > 0
            ? {
                tone: 'warn',
                title: `交还检测到 ${res.conflict_files.length} 处冲突或超范围文件`,
                detail: '已保留人工改动，请核对差异并处理冲突后重新交还',
              }
            : {
                tone: 'ok',
                title: '已交还给 Agent，人工改动将纳入完整自动测试与独立审查',
                detail: res.diff_summary ?? '差异核对无冲突，人工改码不扣减自动修复次数',
              },
      ),
    [runWrite, syncTask, writeClient],
  );

  const submitTaskOperation = useCallback(
    (taskId: string, body: TaskOperationRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitTaskOperation(taskId, body);
          await syncTask(taskId);
          return res;
        },
        (res) => ({
          tone: body.action === 'CANCEL' || body.action === 'CLOSE_FAILED' ? 'warn' : 'ok',
          title: `已提交执行控制动作（${body.action}）`,
          detail: `operation_id: ${res.operation_id} · 状态 ${res.status}`,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const verifyOpsSafeStop = useCallback(
    (taskId: string, runId: string, body: SafeStopVerifyRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.verifyOpsSafeStop(taskId, runId, body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已提交失联节点安全停止留据（${res.task_id} / ${res.run_id}）`,
          detail: `证据引用 ${res.safe_stop_evidence_ref} · 仅释放活动 Run 名额，绝不自动启动重做`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const submitReviewObjections = useCallback(
    (taskId: string, reviewId: string, body: SubmitReviewObjectionsRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitReviewObjections(taskId, reviewId, body);
          await syncTask(taskId);
          return res;
        },
        (res) => ({
          tone: 'info',
          title: '已提交结构化异议并触发独立审查 Agent 复审',
          detail: `operation_id: ${res.operation_id} · 保留历次审查意见，严禁人工改判通过`,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const grantRepoWriteAccess = useCallback(
    (taskId: string, body: RepoWriteGrantsRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.grantRepoWriteAccess(taskId, body);
          await syncTask(taskId);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已提交本版本逐仓写授权（${body.repo_keys.join(', ')}）`,
          detail: `operation_id: ${res.operation_id} · 状态版本 v${res.state_version}`,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const submitTaskImpact = useCallback(
    (taskId: string, body: CreateImpactRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.submitTaskImpact(taskId, body);
          await syncTask(taskId);
          return res;
        },
        (res) => ({
          tone: 'warn',
          title: `已发起开发期受阻影响确认（${body.kind}）`,
          detail: `operation_id: ${res.operation_id} · 请在受阻确认卡核对并裁决`,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const runDeliveryPreflight = useCallback(
    (taskId: string, expectedStateVersion?: number): Promise<DeliveryPreflightResponse> =>
      runWrite(
        async () => {
          const body =
            expectedStateVersion !== undefined
              ? { expected_state_version: expectedStateVersion }
              : {};
          const res = await writeClient.runDeliveryPreflight(taskId, body);
          if (expectedStateVersion !== undefined || res.decision_id) {
            await syncTask(taskId);
          }
          return res;
        },
        (res) => ({
          tone: res.ready ? 'ok' : 'warn',
          title: res.ready
            ? `交付只读预检通过（${res.preflight_id}）`
            : `交付只读预检未通过（阻塞 ${res.blocking_items.length} 项）`,
          detail: `binding_hash: ${res.binding_hash}`,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const executeSimulatedDelivery = useCallback(
    (taskId: string, body: SimulateDeliveryRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.executeSimulatedDelivery(taskId, body);
          await syncTask(taskId);
          return res;
        },
        (res) => ({
          tone: 'info',
          title: `模拟交付已完成（${res.delivery_id} · 物理零远端写入）`,
          detail: res.notice,
        }),
      ),
    [runWrite, syncTask, writeClient],
  );

  const verifyQuarantineCopy = useCallback(
    (artifactId: string, body: VerifyQuarantineCopyRequest) =>
      runWrite(
        async () => writeClient.verifyQuarantineCopy(artifactId, body),
        (res) => ({
          tone: res.passed ? 'ok' : 'warn',
          title: res.passed
            ? `隔离原件补采副本复查放行（${res.artifact_id}）`
            : `已维持隔离阻塞（${res.artifact_id}）`,
          detail: `operation_id: ${res.operation_id}`,
        }),
      ),
    [runWrite, writeClient],
  );

  const drainExecutionNode = useCallback(
    (nodeId: string, body: DrainExecutionNodeRequest): Promise<DrainExecutionNodeResponse> =>
      runWrite(
        async () => writeClient.drainExecutionNode(nodeId, body),
        (res) => ({
          tone: body.action === 'DRAIN' ? 'warn' : 'ok',
          title:
            body.action === 'DRAIN'
              ? `已将执行节点 ${res.node_id} 置为优雅下线（DRAINING）`
              : `已恢复执行节点 ${res.node_id} 接单（ONLINE）`,
          detail: `在途执行 ${res.active_runs} 个 · operation_id: ${res.operation_id} · 不授予任何任务代办权`,
        }),
      ),
    [runWrite, writeClient],
  );

  return {
    requestHandover,
    returnHandover,
    submitTaskOperation,
    verifyOpsSafeStop,
    submitReviewObjections,
    grantRepoWriteAccess,
    submitTaskImpact,
    runDeliveryPreflight,
    executeSimulatedDelivery,
    verifyQuarantineCopy,
    drainExecutionNode,
  };
}

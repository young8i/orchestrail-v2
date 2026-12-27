import { useCallback, type MutableRefObject } from 'react';
import type { ControlledWriteClient } from '../api/writeClient';
import type {
  RealDeliveryExecuteRequest,
  ReconcileRepoRequest,
  RefreshMergeStatusRequest,
  ReopenTaskRequest,
  RestartAcceptanceServiceRequest,
  StopDeliveryRequest,
  TerminatePartialDeliveryRequest,
} from '../api/wave3Types';
import type { WriteFeedbackNotice } from './workspaceTypes';

export interface UseWave3WriteActionsParams {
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
  loadAcceptanceAndRetention: (taskId: string, epoch: number) => Promise<void>;
}

export function useWave3WriteActions({
  writeClient,
  epochRef,
  runWrite,
  loadWorkspaceLists,
  loadTaskAuthoritativeState,
  loadAcceptanceAndRetention,
}: UseWave3WriteActionsParams) {
  const syncTaskAll = useCallback(
    async (taskId: string, includeAcceptance = false) => {
      const epoch = epochRef.current;
      const tasks: Promise<unknown>[] = [
        loadWorkspaceLists(epoch),
        loadTaskAuthoritativeState(taskId, epoch),
      ];
      if (includeAcceptance) {
        tasks.push(loadAcceptanceAndRetention(taskId, epoch));
      }
      await Promise.all(tasks);
    },
    [epochRef, loadAcceptanceAndRetention, loadTaskAuthoritativeState, loadWorkspaceLists],
  );

  const executeRealDelivery = useCallback(
    (taskId: string, body: RealDeliveryExecuteRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.executeRealDelivery(taskId, body);
          await syncTaskAll(taskId, Boolean(res.can_enter_acceptance));
          return res;
        },
        (res) => ({
          tone:
            res.delivery_status === 'PAUSED_WRITE_UNKNOWN' ||
            res.delivery_status === 'PARTIAL_READY_FOR_DECISION'
              ? 'warn'
              : 'ok',
          title:
            res.delivery_status === 'ALL_VERIFIED'
              ? `真实交付全部 MR 已核实（${res.delivery_id} · 不自动合并）`
              : res.delivery_status === 'PAUSED_WRITE_UNKNOWN'
                ? `交付已暂停：存在 WRITE_UNKNOWN 仓库，请先只读对账`
                : `逐仓真实交付已更新（${res.delivery_status}）`,
          detail: `operation_id: ${res.operation_id} · 状态版本 v${res.state_version} · ${
            res.can_enter_acceptance ? '已激活三合一验收工作区' : '尚不可进入验收'
          }`,
        }),
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  const stopDeliveryBeforeWrite = useCallback(
    (taskId: string, deliveryId: string, body: StopDeliveryRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.stopDeliveryBeforeWrite(taskId, deliveryId, body);
          await syncTaskAll(taskId);
          return res;
        },
        (res) => ({
          tone: 'warn',
          title: `已在首次外部写入前停止整单交付（${res.delivery_id}）`,
          detail: `real_remote_writes = ${res.real_remote_writes} · 原批准已作废，条件未变可重新预检沿用有效检查`,
        }),
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  const reconcileDeliveryRepo = useCallback(
    (taskId: string, deliveryId: string, repoKey: string, body: ReconcileRepoRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.reconcileDeliveryRepo(taskId, deliveryId, repoKey, body);
          await syncTaskAll(taskId);
          return res;
        },
        (res) => ({
          tone: res.reconcile_outcome === 'MR_VERIFIED' ? 'ok' : 'warn',
          title:
            res.reconcile_outcome === 'MR_VERIFIED'
              ? `${res.repo_key} 只读对账唯一匹配，已补记 ${res.mr_ref ?? 'MR'}（零重复写入）`
              : res.reconcile_outcome === 'CONFIRMED_NOT_APPLIED'
                ? `${res.repo_key} 已权威确认远端未生效，可在部分交付恢复卡仅补缺项`
                : `${res.repo_key} 远端核对结果仍不明（UNKNOWN_BLOCKED），继续保持锁止`,
          detail: `real_remote_writes = 0 · operation_id: ${res.operation_id}`,
        }),
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  const terminatePartialDelivery = useCallback(
    (taskId: string, deliveryId: string, body: TerminatePartialDeliveryRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.terminatePartialDelivery(taskId, deliveryId, body);
          await syncTaskAll(taskId);
          return res;
        },
        (res) => ({
          tone: 'warn',
          title: `已安全终止部分交付（${res.delivery_id} · 不计入成功交付）`,
          detail: `已保留 ${res.legacy_mrs_preserved.length} 个遗留 MR 且未自动关闭或删分支 · operation_id: ${res.operation_id}`,
        }),
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  const refreshMergeStatus = useCallback(
    (taskId: string, deliveryId: string, body: RefreshMergeStatusRequest = {}) =>
      runWrite(
        async () => {
          const res = await writeClient.refreshMergeStatus(taskId, deliveryId, body);
          await syncTaskAll(taskId, true);
          return res;
        },
        (res) => {
          const failedCount = res.repositories.filter((r) => !r.refresh_succeeded).length;
          return {
            tone: failedCount > 0 ? 'warn' : 'info',
            title:
              failedCount > 0
                ? `只读合并状态刷新完成（${failedCount} 仓刷新失败，已保留上次核实时间）`
                : `已刷新 ${res.repositories.length} 个仓库的只读合并状态（绝不自动合并）`,
            detail: '合并状态仅用于只读追踪，不自动改变任务验收状态',
          };
        },
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  const restartAcceptanceService = useCallback(
    (taskId: string, body: RestartAcceptanceServiceRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.restartAcceptanceService(taskId, body);
          await syncTaskAll(taskId, true);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已按原受测快照触发验收服务重启（${res.lease_id}）`,
          detail: `快照 ${res.snapshot_manifest_ref} · 不重建 MR、不拉取最新分支、就绪后重新计 24 小时`,
        }),
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  const reopenTask = useCallback(
    (taskId: string, body: ReopenTaskRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.reopenTask(taskId, body);
          await syncTaskAll(taskId);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title:
            res.reopen_mode === 'FIX_ORIGINAL_REVISION'
              ? `已重开任务并回到原版本 v${res.revision_no}（修复次数继续累计）`
              : `已重开任务并创建新需求版本 v${res.revision_no}（需重新准入与授权）`,
          detail: `reopen_id: ${res.reopen_id} · operation_id: ${res.operation_id}`,
        }),
      ),
    [runWrite, syncTaskAll, writeClient],
  );

  return {
    executeRealDelivery,
    stopDeliveryBeforeWrite,
    reconcileDeliveryRepo,
    terminatePartialDelivery,
    refreshMergeStatus,
    restartAcceptanceService,
    reopenTask,
  };
}

import { useCallback, type MutableRefObject } from 'react';
import type {
  CreateAdminProjectRequest,
  OnboardingWriteActions,
  ProjectLifecycleRequest,
  RemoteInspectRequest,
  RotateProjectCredentialsRequest,
  UpdateAdminProjectRequest,
  VerifyAdminProjectRequest,
} from '../api/projectOnboardingTypes';
import type { ControlledWriteClient } from '../api/writeClient';
import type { WriteFeedbackNotice } from './workspaceTypes';

export interface UseOnboardingWriteActionsParams {
  writeClient: ControlledWriteClient;
  epochRef: MutableRefObject<number>;
  runWrite: <T>(
    fn: () => Promise<T>,
    noticeBuilder?: (result: T) => WriteFeedbackNotice | null,
  ) => Promise<T>;
  loadWorkspaceLists: (epoch: number) => Promise<{ firstTaskId: string | null; ok: boolean }>;
}

export function useOnboardingWriteActions({
  writeClient,
  epochRef,
  runWrite,
  loadWorkspaceLists,
}: UseOnboardingWriteActionsParams): OnboardingWriteActions {
  const createAdminProject = useCallback(
    (body: CreateAdminProjectRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.createAdminProject(body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已保存并安全托管（数据库零明文 · ${res.project_id}）`,
          detail: `配置版本 v${res.config_version} · 当前为 DRAFT 草稿（0 远端写入），请继续执行只读 Step-1 连通核验。`,
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const updateAdminProject = useCallback(
    (projectId: string, body: UpdateAdminProjectRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.updateAdminProject(projectId, body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'ok',
          title: `已保存并安全托管（数据库零明文 · ${res.project_id} v${res.config_version}）`,
          detail:
            res.last_verify_status === 'UNVERIFIED'
              ? '关键配置已变更，原 Step-1 核验已重置为待核验，请重新执行只读连通测试。'
              : '配置已更新并记入不可变审计台账。',
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const rotateProjectCredentials = useCallback(
    (projectId: string, body: RotateProjectCredentialsRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.rotateProjectCredentials(projectId, body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => ({
          tone: 'warn',
          title: `双机器人令牌已原子轮换（${res.project_id} v${res.config_version} · 零回显）`,
          detail: '原 Step-1 核验态已自动失效，请立即重新执行只读连通测试验证新令牌。',
        }),
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  const verifyAdminProject = useCallback(
    (projectId: string, body: VerifyAdminProjectRequest = {}) =>
      runWrite(
        async () => writeClient.verifyAdminProject(projectId, body),
        (res) => ({
          tone: res.overall_status === 'PASS' ? 'ok' : 'warn',
          title:
            res.overall_status === 'PASS' && res.remote_writes === 0
              ? `6 项只读核验通过（0 远端写入 · ${res.project_id} v${res.config_version}）`
              : `Step-1 只读核验存在阻断项（0 远端写入 · ${res.project_id}）`,
          detail:
            res.overall_status === 'PASS'
              ? '已满足 SIMULATION 试点启用条件（24 小时内有效）。'
              : '请查看诊断卡标红项的中文修复指引，修正后原地重新核验。',
        }),
      ),
    [runWrite, writeClient],
  );

  const inspectAdminProjectRemote = useCallback(
    (projectId: string, body: RemoteInspectRequest) =>
      writeClient.inspectAdminProjectRemote(projectId, body),
    [writeClient],
  );

  const inspectDraftProjectRemote = useCallback(
    (body: RemoteInspectRequest) => writeClient.inspectDraftProjectRemote(body),
    [writeClient],
  );

  const transitionAdminProjectLifecycle = useCallback(
    (projectId: string, body: ProjectLifecycleRequest) =>
      runWrite(
        async () => {
          const res = await writeClient.transitionAdminProjectLifecycle(projectId, body);
          await loadWorkspaceLists(epochRef.current);
          return res;
        },
        (res) => {
          if (body.action === 'ENABLE_SIMULATION') {
            return {
              tone: 'ok',
              title: `已启用 SIMULATION 试点，已对已绑定开发者可见（${res.project_id} v${res.config_version}）`,
              detail: '默认交付模式锁定 SIMULATION（0 远端写入），已热同步至工作台与提单页。',
            };
          }
          if (body.action === 'WITHDRAW') {
            return {
              tone: 'warn',
              title: `托管凭据已销毁（${res.project_id} 已撤出）`,
              detail: '已撤销该项目成员授权与材料读取权并热卸载适配器，审计记录只读保留。',
            };
          }
          return {
            tone: 'info',
            title: `项目已停用（${res.project_id} v${res.config_version}）`,
            detail: '已停止新建任务与新 Run，历史与审计只读保留，可随时重新核验启用。',
          };
        },
      ),
    [epochRef, loadWorkspaceLists, runWrite, writeClient],
  );

  return {
    createAdminProject,
    updateAdminProject,
    rotateProjectCredentials,
    verifyAdminProject,
    inspectAdminProjectRemote,
    inspectDraftProjectRemote,
    transitionAdminProjectLifecycle,
  };
}

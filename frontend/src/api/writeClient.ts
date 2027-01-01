import type { AuthClient } from './authClient';
import type {
  DrainExecutionNodeRequest,
  DrainExecutionNodeResponse,
} from './executionNodeTypes';
import type * as OB from './projectOnboardingTypes';
import type * as W2 from './wave2Types';
import type * as W3 from './wave3Types';
import {
  executeControlledWrite,
  type ControlledWriteHooks,
  type WriteRequestOptions,
} from './writeTransport';
import type * as W1 from './writeTypes';

export type { ControlledWriteHooks };

export interface ControlledWriteClientOptions {
  authClient: AuthClient;
  fetchImpl?: typeof fetch;
  baseUrl?: string;
  getGuardState?: () => W1.WriteGuardState;
  hooks?: ControlledWriteHooks;
}

const enc = encodeURIComponent;

/**
 * Wave 1 + Wave 2 + Wave 3A 受控写操作客户端：
 * - 自动生成唯一 Idempotency-Key，统一携带同源 Cookie 与乐观锁版本；
 * - SSE 断线「待同步」或撤权状态前置硬拦截，不触发 fetch；
 * - 严禁暴露代码合并（V2-019）或已后移至 V2-4 的写接口（V2-096/V2-056/V2-058）。
 */
export class ControlledWriteClient {
  private readonly authClient: AuthClient;
  private readonly fetchImpl: typeof fetch;
  private readonly baseUrl: string;
  private getGuardState: () => W1.WriteGuardState;
  private hooks: ControlledWriteHooks;

  constructor(options: ControlledWriteClientOptions) {
    this.authClient = options.authClient;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.baseUrl = (options.baseUrl ?? '').replace(/\/$/, '');
    this.getGuardState =
      options.getGuardState ?? (() => ({ isConnectionLocked: false, isRevoked: false }));
    this.hooks = options.hooks ?? {};
  }

  setGuardStateProvider(provider: () => W1.WriteGuardState): void {
    this.getGuardState = provider;
  }

  setHooks(hooks: ControlledWriteHooks): void {
    this.hooks = hooks;
  }

  requestWrite<T>(
    method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
    path: string,
    body: unknown,
    options: WriteRequestOptions = {},
  ): Promise<T> {
    return executeControlledWrite<T>(
      {
        authClient: this.authClient,
        fetchImpl: this.fetchImpl,
        baseUrl: this.baseUrl,
        getGuardState: this.getGuardState,
        hooks: this.hooks,
      },
      method,
      path,
      body,
      options,
    );
  }

  createTaskDraft(body: W1.CreateTaskDraftRequest): Promise<W1.CreateTaskDraftResponse> {
    return this.requestWrite('POST', '/v2/tasks', body, { keyPrefix: 'create-task', bypassRevokedCheck: true });
  }

  updateTaskDraft(taskId: string, body: W1.UpdateTaskDraftRequest): Promise<W1.UpdateTaskDraftResponse> {
    return this.requestWrite('PATCH', `/v2/tasks/${enc(taskId)}`, body, { keyPrefix: 'patch-task', taskId });
  }

  async checkDuplicateSources(taskId: string, source: W1.ExternalSourceInput): Promise<W1.DuplicateSourceMatch[]> {
    const raw = await this.requestWrite<W1.DuplicateSourceMatch[] | { matches?: W1.DuplicateSourceMatch[] }>(
      'POST',
      `/v2/tasks/${enc(taskId)}/sources/check-duplicates`,
      source,
      { keyPrefix: 'dup-check', taskId, bypassRevokedCheck: true },
    );
    return Array.isArray(raw) ? raw : raw.matches ?? [];
  }

  submitRevision(taskId: string, body: W1.SubmitRevisionRequest): Promise<W1.SubmitRevisionResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/revisions`, body, {
      keyPrefix: body.mode === 'SWITCH_NEW_REVISION' ? 'switch-rev' : 'submit-rev',
      taskId,
    });
  }

  saveNextRevisionDraft(taskId: string, body: W1.NextRevisionDraftRequest): Promise<W1.NextRevisionDraftResponse> {
    return this.requestWrite('PUT', `/v2/tasks/${enc(taskId)}/next-revision-draft`, body, { keyPrefix: 'next-rev-draft', taskId });
  }

  resumeAdmission(taskId: string, body: W1.AdmissionResumeRequest): Promise<W1.AdmissionResumeResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/admission/resume`, body, { keyPrefix: 'resume-adm', taskId });
  }

  updatePlanTestcases(taskId: string, planId: string, body: W1.UpdatePlanTestcasesRequest): Promise<W1.UpdatePlanTestcasesResponse> {
    return this.requestWrite('PUT', `/v2/tasks/${enc(taskId)}/plans/${enc(planId)}/testcases`, body, { keyPrefix: 'edit-tc', taskId });
  }

  submitStepsSupplement(taskId: string, planId: string, body: W1.StepsSupplementRequest): Promise<W1.StepsSupplementResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/plans/${enc(planId)}/steps-supplement`, body, { keyPrefix: 'steps-supp', taskId });
  }

  resolveDecision(decisionId: string, body: W1.ResolveDecisionRequest, taskId?: string): Promise<W1.ResolveDecisionResponse> {
    return this.requestWrite('POST', `/v2/decisions/${enc(decisionId)}/resolve`, body, { keyPrefix: 'resolve-dec', taskId });
  }

  updateProjectPolicyPack(projectId: string, body: W1.UpdatePolicyPackRequest): Promise<W1.GovernedResponse> {
    return this.requestWrite('POST', `/v2/projects/${enc(projectId)}/policy-packs`, body, { keyPrefix: 'policy-pack', bypassRevokedCheck: true });
  }

  submitEmergencyHalt(body: W1.EmergencyHaltRequest): Promise<W1.GovernedResponse> {
    return this.requestWrite('POST', '/v2/admin/emergency-halts', body, { keyPrefix: 'emer-halt', bypassRevokedCheck: true });
  }

  submitBudgetOverride(body: W1.BudgetOverrideRequest): Promise<W1.GovernedResponse> {
    return this.requestWrite('POST', '/v2/admin/budget-overrides', body, { keyPrefix: 'budget-ovr', bypassRevokedCheck: true });
  }

  requestHandover(taskId: string, body: W2.HandoverRequestBody): Promise<W2.HandoverRequestResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/handover/request`, body, { keyPrefix: 'handover-req', taskId });
  }

  returnHandover(taskId: string, body: W2.HandoverReturnBody): Promise<W2.HandoverReturnResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/handover/return`, body, { keyPrefix: 'handover-ret', taskId });
  }

  submitTaskOperation(taskId: string, body: W2.TaskOperationRequest): Promise<W2.TaskOperationResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/operations`, body, {
      keyPrefix: `op-${body.action.toLowerCase()}`,
      taskId,
    });
  }

  verifyOpsSafeStop(taskId: string, runId: string, body: W2.SafeStopVerifyRequest): Promise<W2.SafeStopVerifyResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/runs/${enc(runId)}/safe-stop-verify`, body, {
      keyPrefix: 'safe-stop',
      taskId,
      bypassRevokedCheck: true,
    });
  }

  submitReviewObjections(taskId: string, reviewId: string, body: W2.SubmitReviewObjectionsRequest): Promise<W2.SubmitReviewObjectionsResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/reviews/${enc(reviewId)}/objections`, body, { keyPrefix: 'rev-obj', taskId });
  }

  grantRepoWriteAccess(taskId: string, body: W2.RepoWriteGrantsRequest): Promise<W2.StepResult> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/repo-write-grants`, body, { keyPrefix: 'repo-grant', taskId });
  }

  submitTaskImpact(taskId: string, body: W2.CreateImpactRequest): Promise<W2.StepResult> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/impacts`, body, { keyPrefix: 'task-impact', taskId });
  }

  runDeliveryPreflight(taskId: string, body: W2.DeliveryPreflightRequest = {}): Promise<W2.DeliveryPreflightResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/delivery-preflight`, body, { keyPrefix: 'preflight', taskId });
  }

  executeSimulatedDelivery(taskId: string, body: W2.SimulateDeliveryRequest): Promise<W2.SimulateDeliveryResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/deliveries/simulate`, body, { keyPrefix: 'sim-deliver', taskId });
  }

  verifyQuarantineCopy(artifactId: string, body: W2.VerifyQuarantineCopyRequest): Promise<W2.VerifyQuarantineCopyResponse> {
    return this.requestWrite('POST', `/v2/quarantine/${enc(artifactId)}/verify-copy`, body, {
      keyPrefix: 'quar-verify',
      bypassRevokedCheck: true,
    });
  }

  executeRealDelivery(taskId: string, body: W3.RealDeliveryExecuteRequest): Promise<W3.RealDeliveryExecuteResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/deliveries/execute`, body, {
      keyPrefix: body.resume_missing_only ? 'real-resume' : 'real-deliver',
      taskId,
    });
  }

  stopDeliveryBeforeWrite(taskId: string, deliveryId: string, body: W3.StopDeliveryRequest): Promise<W3.StopDeliveryResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/deliveries/${enc(deliveryId)}/stop`, body, { keyPrefix: 'del-stop', taskId });
  }

  reconcileDeliveryRepo(taskId: string, deliveryId: string, repoKey: string, body: W3.ReconcileRepoRequest): Promise<W3.ReconcileRepoResponse> {
    return this.requestWrite(
      'POST',
      `/v2/tasks/${enc(taskId)}/deliveries/${enc(deliveryId)}/repos/${enc(repoKey)}/reconcile`,
      body,
      { keyPrefix: 'del-recon', taskId },
    );
  }

  terminatePartialDelivery(taskId: string, deliveryId: string, body: W3.TerminatePartialDeliveryRequest): Promise<W3.TerminatePartialDeliveryResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/deliveries/${enc(deliveryId)}/terminate-partial`, body, {
      keyPrefix: 'del-term',
      taskId,
    });
  }

  refreshMergeStatus(taskId: string, deliveryId: string, body: W3.RefreshMergeStatusRequest = {}): Promise<W3.RefreshMergeStatusResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/deliveries/${enc(deliveryId)}/refresh-merge-status`, body, {
      keyPrefix: 'mr-refresh',
      taskId,
    });
  }

  restartAcceptanceService(taskId: string, body: W3.RestartAcceptanceServiceRequest): Promise<W3.RestartAcceptanceServiceResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/acceptance-service/restart`, body, {
      keyPrefix: 'acc-restart',
      taskId,
    });
  }

  reopenTask(taskId: string, body: W3.ReopenTaskRequest): Promise<W3.ReopenTaskResponse> {
    return this.requestWrite('POST', `/v2/tasks/${enc(taskId)}/reopen`, body, { keyPrefix: 'task-reopen', taskId });
  }

  drainExecutionNode(
    nodeId: string,
    body: DrainExecutionNodeRequest,
  ): Promise<DrainExecutionNodeResponse> {
    return this.requestWrite(
      'POST',
      `/v2/admin/execution-nodes/${enc(nodeId)}/drain`,
      body,
      { keyPrefix: `node-${body.action.toLowerCase()}`, bypassRevokedCheck: true },
    );
  }

  createAdminProject(body: OB.CreateAdminProjectRequest): Promise<OB.AdminProjectDetail> {
    return this.requestWrite('POST', '/v2/admin/projects', body, {
      keyPrefix: 'admin-proj-create',
      bypassRevokedCheck: true,
    });
  }

  updateAdminProject(
    projectId: string,
    body: OB.UpdateAdminProjectRequest,
  ): Promise<OB.AdminProjectDetail> {
    return this.requestWrite('PATCH', `/v2/admin/projects/${enc(projectId)}`, body, {
      keyPrefix: 'admin-proj-patch',
      bypassRevokedCheck: true,
    });
  }

  rotateProjectCredentials(
    projectId: string,
    body: OB.RotateProjectCredentialsRequest,
  ): Promise<OB.AdminProjectDetail> {
    return this.requestWrite(
      'POST',
      `/v2/admin/projects/${enc(projectId)}/credentials/rotate`,
      body,
      { keyPrefix: 'admin-proj-rotate', bypassRevokedCheck: true },
    );
  }

  verifyAdminProject(
    projectId: string,
    body: OB.VerifyAdminProjectRequest = {},
  ): Promise<OB.Step1VerifyReport> {
    return this.requestWrite('POST', `/v2/admin/projects/${enc(projectId)}/verify`, body, {
      keyPrefix: 'admin-proj-verify',
      bypassRevokedCheck: true,
    });
  }

  inspectAdminProjectRemote(
    projectId: string,
    body: OB.RemoteInspectRequest,
  ): Promise<OB.RemoteInspectResponse> {
    return this.requestWrite(
      'POST',
      `/v2/admin/projects/${enc(projectId)}/remote-inspect`,
      body,
      { keyPrefix: 'admin-proj-inspect', bypassRevokedCheck: true },
    );
  }

  inspectDraftProjectRemote(
    body: OB.RemoteInspectRequest,
  ): Promise<OB.RemoteInspectResponse> {
    return this.requestWrite('POST', '/v2/admin/projects/_draft/remote-inspect', body, {
      keyPrefix: 'admin-draft-inspect',
      bypassRevokedCheck: true,
    });
  }

  transitionAdminProjectLifecycle(
    projectId: string,
    body: OB.ProjectLifecycleRequest,
  ): Promise<OB.AdminProjectDetail> {
    return this.requestWrite('POST', `/v2/admin/projects/${enc(projectId)}/lifecycle`, body, {
      keyPrefix: `admin-proj-${body.action.toLowerCase()}`,
      bypassRevokedCheck: true,
    });
  }
}

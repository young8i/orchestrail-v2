import type { AuthClient } from './authClient';
import type {
  CreateImpactRequest,
  DeliveryPreflightRequest,
  DeliveryPreflightResponse,
  HandoverRequestBody,
  HandoverRequestResponse,
  HandoverReturnBody,
  HandoverReturnResponse,
  RepoWriteGrantsRequest,
  SafeStopVerifyRequest,
  SafeStopVerifyResponse,
  SimulateDeliveryRequest,
  SimulateDeliveryResponse,
  StepResult,
  SubmitReviewObjectionsRequest,
  SubmitReviewObjectionsResponse,
  TaskOperationRequest,
  TaskOperationResponse,
  VerifyQuarantineCopyRequest,
  VerifyQuarantineCopyResponse,
} from './wave2Types';
import {
  executeControlledWrite,
  type ControlledWriteHooks,
  type WriteRequestOptions,
} from './writeTransport';
import type {
  AdmissionResumeRequest,
  AdmissionResumeResponse,
  BudgetOverrideRequest,
  CreateTaskDraftRequest,
  CreateTaskDraftResponse,
  DuplicateSourceMatch,
  EmergencyHaltRequest,
  ExternalSourceInput,
  GovernedResponse,
  NextRevisionDraftRequest,
  NextRevisionDraftResponse,
  ResolveDecisionRequest,
  ResolveDecisionResponse,
  StepsSupplementRequest,
  StepsSupplementResponse,
  SubmitRevisionRequest,
  SubmitRevisionResponse,
  UpdatePlanTestcasesRequest,
  UpdatePlanTestcasesResponse,
  UpdatePolicyPackRequest,
  UpdateTaskDraftRequest,
  UpdateTaskDraftResponse,
  WriteGuardState,
} from './writeTypes';

export type { ControlledWriteHooks };

export interface ControlledWriteClientOptions {
  authClient: AuthClient;
  fetchImpl?: typeof fetch;
  baseUrl?: string;
  getGuardState?: () => WriteGuardState;
  hooks?: ControlledWriteHooks;
}

/**
 * Wave 1 + Wave 2 受控写操作客户端（严格对齐 docs/architecture/api-contract-v2-1-to-v2-2.md §3~§4）：
 * - 每次写请求自动生成 1–128 位无空白字符的唯一 Idempotency-Key；
 * - 统一携带同源 credentials: 'include' 与乐观锁版本字段；
 * - 双重安全拦截：SSE 断线「待同步」或撤权状态下直接阻断请求，不触发 fetch；
 * - 严格不包含已后移至 V2-4 的写接口（V2-096 外部摘要刷新 / V2-056 取消中草稿 / V2-058 沿用旧改动）。
 */
export class ControlledWriteClient {
  private readonly authClient: AuthClient;
  private readonly fetchImpl: typeof fetch;
  private readonly baseUrl: string;
  private getGuardState: () => WriteGuardState;
  private hooks: ControlledWriteHooks;

  constructor(options: ControlledWriteClientOptions) {
    this.authClient = options.authClient;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.baseUrl = (options.baseUrl ?? '').replace(/\/$/, '');
    this.getGuardState =
      options.getGuardState ?? (() => ({ isConnectionLocked: false, isRevoked: false }));
    this.hooks = options.hooks ?? {};
  }

  setGuardStateProvider(provider: () => WriteGuardState): void {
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

  createTaskDraft(body: CreateTaskDraftRequest): Promise<CreateTaskDraftResponse> {
    return this.requestWrite<CreateTaskDraftResponse>('POST', '/v2/tasks', body, {
      keyPrefix: 'create-task',
      bypassRevokedCheck: true,
    });
  }

  updateTaskDraft(
    taskId: string,
    body: UpdateTaskDraftRequest,
  ): Promise<UpdateTaskDraftResponse> {
    return this.requestWrite<UpdateTaskDraftResponse>(
      'PATCH',
      `/v2/tasks/${encodeURIComponent(taskId)}`,
      body,
      { keyPrefix: 'patch-task', taskId },
    );
  }

  async checkDuplicateSources(
    taskId: string,
    source: ExternalSourceInput,
  ): Promise<DuplicateSourceMatch[]> {
    const raw = await this.requestWrite<DuplicateSourceMatch[] | { matches?: DuplicateSourceMatch[] }>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/sources/check-duplicates`,
      source,
      { keyPrefix: 'dup-check', taskId, bypassRevokedCheck: true },
    );
    return Array.isArray(raw) ? raw : raw.matches ?? [];
  }

  submitRevision(
    taskId: string,
    body: SubmitRevisionRequest,
  ): Promise<SubmitRevisionResponse> {
    return this.requestWrite<SubmitRevisionResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/revisions`,
      body,
      { keyPrefix: body.mode === 'SWITCH_NEW_REVISION' ? 'switch-rev' : 'submit-rev', taskId },
    );
  }

  saveNextRevisionDraft(
    taskId: string,
    body: NextRevisionDraftRequest,
  ): Promise<NextRevisionDraftResponse> {
    return this.requestWrite<NextRevisionDraftResponse>(
      'PUT',
      `/v2/tasks/${encodeURIComponent(taskId)}/next-revision-draft`,
      body,
      { keyPrefix: 'next-rev-draft', taskId },
    );
  }

  resumeAdmission(
    taskId: string,
    body: AdmissionResumeRequest,
  ): Promise<AdmissionResumeResponse> {
    return this.requestWrite<AdmissionResumeResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/admission/resume`,
      body,
      { keyPrefix: 'resume-adm', taskId },
    );
  }

  updatePlanTestcases(
    taskId: string,
    planId: string,
    body: UpdatePlanTestcasesRequest,
  ): Promise<UpdatePlanTestcasesResponse> {
    return this.requestWrite<UpdatePlanTestcasesResponse>(
      'PUT',
      `/v2/tasks/${encodeURIComponent(taskId)}/plans/${encodeURIComponent(planId)}/testcases`,
      body,
      { keyPrefix: 'edit-tc', taskId },
    );
  }

  submitStepsSupplement(
    taskId: string,
    planId: string,
    body: StepsSupplementRequest,
  ): Promise<StepsSupplementResponse> {
    return this.requestWrite<StepsSupplementResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/plans/${encodeURIComponent(planId)}/steps-supplement`,
      body,
      { keyPrefix: 'steps-supp', taskId },
    );
  }

  resolveDecision(
    decisionId: string,
    body: ResolveDecisionRequest,
    taskId?: string,
  ): Promise<ResolveDecisionResponse> {
    return this.requestWrite<ResolveDecisionResponse>(
      'POST',
      `/v2/decisions/${encodeURIComponent(decisionId)}/resolve`,
      body,
      { keyPrefix: 'resolve-dec', taskId },
    );
  }

  updateProjectPolicyPack(
    projectId: string,
    body: UpdatePolicyPackRequest,
  ): Promise<GovernedResponse> {
    return this.requestWrite<GovernedResponse>(
      'POST',
      `/v2/projects/${encodeURIComponent(projectId)}/policy-packs`,
      body,
      { keyPrefix: 'policy-pack', bypassRevokedCheck: true },
    );
  }

  submitEmergencyHalt(body: EmergencyHaltRequest): Promise<GovernedResponse> {
    return this.requestWrite<GovernedResponse>(
      'POST',
      '/v2/admin/emergency-halts',
      body,
      { keyPrefix: 'emer-halt', bypassRevokedCheck: true },
    );
  }

  submitBudgetOverride(body: BudgetOverrideRequest): Promise<GovernedResponse> {
    return this.requestWrite<GovernedResponse>(
      'POST',
      '/v2/admin/budget-overrides',
      body,
      { keyPrefix: 'budget-ovr', bypassRevokedCheck: true },
    );
  }

  /** Wave 2: 本人代码接手请求 */
  requestHandover(
    taskId: string,
    body: HandoverRequestBody,
  ): Promise<HandoverRequestResponse> {
    return this.requestWrite<HandoverRequestResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/handover/request`,
      body,
      { keyPrefix: 'handover-req', taskId },
    );
  }

  /** Wave 2: 本人停写并交还给 Agent */
  returnHandover(
    taskId: string,
    body: HandoverReturnBody,
  ): Promise<HandoverReturnResponse> {
    return this.requestWrite<HandoverReturnResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/handover/return`,
      body,
      { keyPrefix: 'handover-ret', taskId },
    );
  }

  /** Wave 2: 暂停 / 恢复 / 取消 / 重做 / 非成功结案（不含 V2-056 取消中草稿） */
  submitTaskOperation(
    taskId: string,
    body: TaskOperationRequest,
  ): Promise<TaskOperationResponse> {
    return this.requestWrite<TaskOperationResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/operations`,
      body,
      { keyPrefix: `op-${body.action.toLowerCase()}`, taskId },
    );
  }

  /** Wave 2: 运维失联节点安全停止留据 */
  verifyOpsSafeStop(
    taskId: string,
    runId: string,
    body: SafeStopVerifyRequest,
  ): Promise<SafeStopVerifyResponse> {
    return this.requestWrite<SafeStopVerifyResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/runs/${encodeURIComponent(runId)}/safe-stop-verify`,
      body,
      { keyPrefix: 'safe-stop', taskId, bypassRevokedCheck: true },
    );
  }

  /** Wave 2: 独立审查结构化异议复审（严禁人工改判 PASS） */
  submitReviewObjections(
    taskId: string,
    reviewId: string,
    body: SubmitReviewObjectionsRequest,
  ): Promise<SubmitReviewObjectionsResponse> {
    return this.requestWrite<SubmitReviewObjectionsResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/reviews/${encodeURIComponent(reviewId)}/objections`,
      body,
      { keyPrefix: 'rev-obj', taskId },
    );
  }

  /** Wave 2: 逐仓写授权（确认方案不授予写权，须另行按当前版本逐仓授权） */
  grantRepoWriteAccess(
    taskId: string,
    body: RepoWriteGrantsRequest,
  ): Promise<StepResult> {
    return this.requestWrite<StepResult>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/repo-write-grants`,
      body,
      { keyPrefix: 'repo-grant', taskId },
    );
  }

  /** Wave 2: 发起开发期受阻影响（增补仓库 / 基线变化 / 跨业务影响 / 做法） */
  submitTaskImpact(
    taskId: string,
    body: CreateImpactRequest,
  ): Promise<StepResult> {
    return this.requestWrite<StepResult>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/impacts`,
      body,
      { keyPrefix: 'task-impact', taskId },
    );
  }

  /** Wave 2: 交付只读预检（首次读取传 {}，过期/补权后传 expected_state_version 重建待办） */
  runDeliveryPreflight(
    taskId: string,
    body: DeliveryPreflightRequest = {},
  ): Promise<DeliveryPreflightResponse> {
    return this.requestWrite<DeliveryPreflightResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/delivery-preflight`,
      body,
      { keyPrefix: 'preflight', taskId },
    );
  }

  /** Wave 2: 模拟交付执行（DryRunDeliveryAdapter，物理零远端写入） */
  executeSimulatedDelivery(
    taskId: string,
    body: SimulateDeliveryRequest,
  ): Promise<SimulateDeliveryResponse> {
    return this.requestWrite<SimulateDeliveryResponse>(
      'POST',
      `/v2/tasks/${encodeURIComponent(taskId)}/deliveries/simulate`,
      body,
      { keyPrefix: 'sim-deliver', taskId },
    );
  }

  /** Wave 2: 独立安全人员隔离原件复查放行/维持隔离 */
  verifyQuarantineCopy(
    artifactId: string,
    body: VerifyQuarantineCopyRequest,
  ): Promise<VerifyQuarantineCopyResponse> {
    return this.requestWrite<VerifyQuarantineCopyResponse>(
      'POST',
      `/v2/quarantine/${encodeURIComponent(artifactId)}/verify-copy`,
      body,
      { keyPrefix: 'quar-verify', bypassRevokedCheck: true },
    );
  }
}

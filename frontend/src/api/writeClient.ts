import { generateIdempotencyKey, type AuthClient } from './authClient';
import { ApiError, normalizeApiError } from './errors';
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

export interface ControlledWriteHooks {
  onError?: (error: ApiError, context: { path: string; taskId?: string }) => void;
}

export interface ControlledWriteClientOptions {
  authClient: AuthClient;
  fetchImpl?: typeof fetch;
  baseUrl?: string;
  getGuardState?: () => WriteGuardState;
  hooks?: ControlledWriteHooks;
}

/**
 * Wave 1 受控写操作客户端（严格对齐 docs/architecture/api-contract-v2-1-to-v2-2.md §3）：
 * - 每次写请求自动生成 1–128 位无空白字符的唯一 Idempotency-Key；
 * - 统一携带同源 credentials: 'include' 与乐观锁版本字段；
 * - 双重安全拦截：SSE 断线「待同步」或撤权状态下直接阻断请求，不触发 fetch；
 * - 按 {"error": {"code", "message", "retryable", "operation_id", "details"}} 精确映射错误码。
 *
 * 严格不包含已后移至 V2-4 的写接口（V2-096 外部摘要刷新 / V2-056 取消中草稿 / V2-058 沿用旧改动）。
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

  private assertWriteAllowed(path: string, taskId?: string): void {
    const guard = this.getGuardState();
    if (guard.isConnectionLocked) {
      const err = normalizeApiError(503, {
        error: {
          code: 'CLIENT_CONNECTION_LOCKED',
          message: '连接已断开 · 待同步：已硬拦截写请求，待实时事件流重连并同步权威状态后重试。',
          retryable: true,
          operation_id: null,
          details: {},
        },
      });
      this.hooks.onError?.(err, { path, taskId });
      throw err;
    }
    if (guard.isRevoked) {
      const err = normalizeApiError(403, {
        error: {
          code: 'PERMISSION_REVOKED',
          message: '当前任务访问权限已撤销，客户端已拦截写提交操作。',
          retryable: false,
          operation_id: null,
          details: {},
        },
      });
      this.hooks.onError?.(err, { path, taskId });
      throw err;
    }
  }

  async requestWrite<T>(
    method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
    path: string,
    body: unknown,
    options: {
      keyPrefix?: string;
      idempotencyKey?: string;
      taskId?: string;
      signal?: AbortSignal;
      bypassRevokedCheck?: boolean;
    } = {},
  ): Promise<T> {
    if (options.bypassRevokedCheck) {
      const guard = this.getGuardState();
      if (guard.isConnectionLocked) {
        this.assertWriteAllowed(path, options.taskId);
      }
    } else {
      this.assertWriteAllowed(path, options.taskId);
    }

    const idempotencyKey = (options.idempotencyKey ?? generateIdempotencyKey(options.keyPrefix ?? 'w1'))
      .replace(/\s+/g, '')
      .slice(0, 128);

    const url = `${this.baseUrl}${path}`;
    let response: Response;
    try {
      response = await this.fetchImpl(url, {
        method,
        credentials: this.authClient.getCredentials(),
        cache: 'no-store',
        headers: this.authClient.getRequestHeaders({
          'Content-Type': 'application/json',
          'Idempotency-Key': idempotencyKey,
        }),
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: options.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw err;
      }
      const networkErr = normalizeApiError(0, {
        error: {
          code: 'NETWORK_ERROR',
          message: err instanceof Error ? err.message : '写请求网络连接中断',
          retryable: true,
          operation_id: null,
          details: {},
        },
      });
      this.hooks.onError?.(networkErr, { path, taskId: options.taskId });
      throw networkErr;
    }

    let parsedBody: unknown = undefined;
    const contentType = response.headers.get('content-type') ?? '';
    if (contentType.includes('application/json')) {
      try {
        parsedBody = await response.json();
      } catch {
        parsedBody = undefined;
      }
    } else {
      try {
        const text = await response.text();
        parsedBody = text ? { message: text } : undefined;
      } catch {
        parsedBody = undefined;
      }
    }

    if (!response.ok) {
      const apiErr = normalizeApiError(response.status, parsedBody);
      this.hooks.onError?.(apiErr, { path, taskId: options.taskId });
      throw apiErr;
    }

    return parsedBody as T;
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
}

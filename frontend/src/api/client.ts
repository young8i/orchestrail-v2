import type { AuthClient } from './authClient';
import { ApiError, normalizeApiError } from './errors';
import {
  sanitizeAdminExecutionNodesResponse,
  type AdminExecutionNodesResult,
  type CleanEvidencePreview,
} from './executionNodeTypes';
import {
  sanitizeCommandLogView,
  sanitizeProjectListResponse,
  type CommandLogView,
  type ProjectListResponse,
} from './genericRepoTypes';
import { sanitizeInfraReadinessPayload, type AdminInfraReadinessResult } from './infraReadiness';
import {
  normalizeExecutionView,
  normalizeTaskDetailResponse,
  normalizeTestReportsResponse,
} from './responseNormalizers';
import type {
  AdminProjectDetail,
  AdminProjectListResponse,
} from './projectOnboardingTypes';
import type {
  DeliveriesResponse, HealthResponse, InboxResponse, ProjectReadinessResponse,
  TaskDetailResponse, TaskListResponse, TimelineResponse,
} from './types';
import type {
  AuditLogPagedResponse, AuditLogQueryParams, ExecutionView, QuarantineArtifactDetail,
  QuarantineCopyPreview, RestrictedArtifactItem, ReviewRecord, TaskOperationResponse,
  TaskTestReportsResponse,
} from './wave2Types';
import type { AcceptanceWorkspaceResponse, TaskRetentionResponse } from './wave3Types';
import type { AdminAuditLogRecord, AdminNodeRecord, TaskQueryParams } from './writeTypes';

export interface ApiClientHooks {
  onError?: (error: ApiError, context: { path: string; taskId?: string }) => void;
}

export interface ReadOnlyApiClientOptions {
  authClient: AuthClient;
  fetchImpl?: typeof fetch;
  baseUrl?: string;
  hooks?: ApiClientHooks;
}

  /** 严格只读查询 API 客户端：仅允许 GET 请求，底线拦截非 GET，统一携带 credentials 与鉴权头。 */
export class ReadOnlyApiClient {
  private readonly authClient: AuthClient;
  private readonly fetchImpl: typeof fetch;
  private readonly baseUrl: string;
  private hooks: ApiClientHooks;

  constructor(options: ReadOnlyApiClientOptions) {
    this.authClient = options.authClient;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.baseUrl = (options.baseUrl ?? '').replace(/\/$/, '');
    this.hooks = options.hooks ?? {};
  }

  setHooks(hooks: ApiClientHooks): void {
    this.hooks = hooks;
  }

  async requestReadOnly<T>(
    path: string,
    options: { method?: string; signal?: AbortSignal; taskId?: string; silent?: boolean } = {},
  ): Promise<T> {
    const method = (options.method ?? 'GET').toUpperCase();
    if (method !== 'GET') {
      const readOnlyErr = normalizeApiError(405, {
        detail: {
          code: 'CLIENT_READ_ONLY_GUARD',
          message: `只读查询客户端已拦截非只读请求（${method} ${path}），写操作须经受控写客户端发起。`,
        },
      });
      if (!options.silent) {
        this.hooks.onError?.(readOnlyErr, { path, taskId: options.taskId });
      }
      throw readOnlyErr;
    }

    const url = `${this.baseUrl}${path}`;
    let response: Response;
    try {
      response = await this.fetchImpl(url, {
        method: 'GET', credentials: this.authClient.getCredentials(), cache: 'no-store',
        headers: this.authClient.getRequestHeaders(), signal: options.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') throw err;
      const networkErr = normalizeApiError(0, { detail: { code: 'NETWORK_ERROR', message: err instanceof Error ? err.message : '网络请求异常' } });
      if (!options.silent) this.hooks.onError?.(networkErr, { path, taskId: options.taskId });
      throw networkErr;
    }

    let parsedBody: unknown = undefined;
    const contentType = response.headers.get('content-type') ?? '';
    if (contentType.includes('application/json')) {
      try { parsedBody = await response.json(); } catch { parsedBody = undefined; }
    } else {
      try { const text = await response.text(); parsedBody = text ? { message: text } : undefined; } catch { parsedBody = undefined; }
    }

    if (!response.ok) {
      const apiErr = normalizeApiError(response.status, parsedBody);
      if (!options.silent) this.hooks.onError?.(apiErr, { path, taskId: options.taskId });
      throw apiErr;
    }

    if (
      path === '/v2/health' &&
      response.headers.get('X-Orchestrail-Demo') === 'mn01-direct-197' &&
      parsedBody && typeof parsedBody === 'object'
    ) {
      return { ...parsedBody, mn01_demo_direct: true } as T;
    }
    return parsedBody as T;
  }

  getHealth(signal?: AbortSignal): Promise<HealthResponse> { return this.requestReadOnly<HealthResponse>('/v2/health', { signal }); }
  getInbox(projectId?: string, signal?: AbortSignal): Promise<InboxResponse> {
    const query = projectId ? `?project_id=${encodeURIComponent(projectId)}` : '';
    return this.requestReadOnly<InboxResponse>(`/v2/inbox${query}`, { signal });
  }

  getTasks(params?: TaskQueryParams, signal?: AbortSignal): Promise<TaskListResponse> {
    const search = new URLSearchParams();
    if (params?.project_id) search.set('project_id', params.project_id);
    if (params?.stage) search.set('stage', params.stage);
    if (params?.q && params.q.trim()) search.set('q', params.q.trim());
    if (params?.page && params.page > 1) search.set('page', String(params.page));
    if (params?.page_size && params.page_size !== 20) {
      search.set('page_size', String(params.page_size));
    }
    const qs = search.toString();
    return this.requestReadOnly<TaskListResponse>(`/v2/tasks${qs ? `?${qs}` : ''}`, { signal });
  }

  async getTaskDetail(
    taskId: string,
    options?: AbortSignal | { revisionId?: string; signal?: AbortSignal },
  ): Promise<TaskDetailResponse> {
    const isSignal = options instanceof AbortSignal;
    const signal = isSignal ? options : options?.signal;
    const revisionId = isSignal ? undefined : options?.revisionId;
    const qs = revisionId ? `?revision_id=${encodeURIComponent(revisionId)}` : '';
    const raw = await this.requestReadOnly<TaskDetailResponse>(
      `/v2/tasks/${encodeURIComponent(taskId)}${qs}`,
      { signal, taskId },
    );
    return normalizeTaskDetailResponse(raw);
  }

  getTaskTimeline(taskId: string, afterSequence = 0, signal?: AbortSignal): Promise<TimelineResponse> {
    const query = afterSequence > 0 ? `?after_sequence=${encodeURIComponent(String(afterSequence))}` : '';
    return this.requestReadOnly<TimelineResponse>(`/v2/tasks/${encodeURIComponent(taskId)}/timeline${query}`, { signal, taskId });
  }

  getDeliveries(signal?: AbortSignal): Promise<DeliveriesResponse> { return this.requestReadOnly<DeliveriesResponse>('/v2/deliveries', { signal }); }

  /** 通用 1..N 项目清单（兼容旧后端 404/501 返回 null，由调用方优雅回退 mall-core） */
  async getProjects(signal?: AbortSignal): Promise<ProjectListResponse | null> {
    try {
      const raw = await this.requestReadOnly<unknown>('/v2/projects', { signal, silent: true });
      return sanitizeProjectListResponse(raw);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) return null;
      throw err;
    }
  }

  /** 读取脱敏构建/自测命令日志（GET /v2/tasks/{task_id}/command-logs/{artifact_id}） */
  async getCommandLog(taskId: string, artifactId: string, signal?: AbortSignal): Promise<CommandLogView> {
    const raw = await this.requestReadOnly<unknown>(
      `/v2/tasks/${encodeURIComponent(taskId)}/command-logs/${encodeURIComponent(artifactId)}`,
      { signal, taskId, silent: true },
    );
    return sanitizeCommandLogView(raw);
  }

  getProjectReadiness(projectId: string, signal?: AbortSignal): Promise<ProjectReadinessResponse> {
    return this.requestReadOnly<ProjectReadinessResponse>(`/v2/projects/${encodeURIComponent(projectId)}/readiness`, { signal });
  }

  async getAdminNodes(signal?: AbortSignal): Promise<AdminNodeRecord[]> {
    const raw = await this.requestReadOnly<AdminNodeRecord[] | { nodes?: AdminNodeRecord[] }>('/v2/admin/nodes', { signal, silent: true });
    return Array.isArray(raw) ? raw : raw.nodes ?? [];
  }

  async getAdminExecutionNodes(signal?: AbortSignal): Promise<AdminExecutionNodesResult> {
    try {
      const raw = await this.requestReadOnly<unknown>('/v2/admin/execution-nodes', {
        signal,
        silent: true,
      });
      return { available: true, data: sanitizeAdminExecutionNodesResponse(raw) };
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        return { available: false, reason: 'NOT_ENABLED' };
      }
      throw err;
    }
  }

  /**
   * 试点基础设施就绪度只读探针（7+1 探针矩阵，兼容旧 6 项后端优雅降级）。
   */
  async getAdminInfraReadiness(signal?: AbortSignal): Promise<AdminInfraReadinessResult> {
    try {
      const raw = await this.requestReadOnly<unknown>('/v2/admin/infra-readiness', {
        signal,
        silent: true,
      });
      return { available: true, data: sanitizeInfraReadinessPayload(raw) };
    } catch (err) {
      if (err instanceof ApiError && (err.status === 404 || err.status === 501)) {
        return { available: false, reason: 'NOT_ENABLED' };
      }
      throw err;
    }
  }

  async getAdminAuditLogs(
    params?: AuditLogQueryParams,
    signal?: AbortSignal,
  ): Promise<AdminAuditLogRecord[]> {
    const paged = await this.getAdminAuditLogsPaged(params, signal);
    return paged.items;
  }

  async getAdminAuditLogsPaged(
    params?: AuditLogQueryParams,
    signal?: AbortSignal,
  ): Promise<AuditLogPagedResponse> {
    const search = new URLSearchParams();
    if (params?.task_id) search.set('task_id', params.task_id);
    if (params?.repo_key) search.set('repo_key', params.repo_key);
    if (params?.operation_id) search.set('operation_id', params.operation_id);
    if (params?.actor_id) search.set('actor_id', params.actor_id);
    if (params?.action) search.set('action', params.action);
    if (params?.from_time) search.set('from_time', params.from_time);
    if (params?.to_time) search.set('to_time', params.to_time);
    if (params?.page && params.page > 1) search.set('page', String(params.page));
    if (params?.page_size && params.page_size !== 20) {
      search.set('page_size', String(params.page_size));
    }
    const qs = search.toString();
    const raw = await this.requestReadOnly<
      AdminAuditLogRecord[] | { items?: AdminAuditLogRecord[]; pagination?: AuditLogPagedResponse['pagination'] }
    >(`/v2/admin/audit-logs${qs ? `?${qs}` : ''}`, { signal, silent: true });
    if (Array.isArray(raw)) {
      return {
        items: raw,
        pagination: { page: params?.page ?? 1, page_size: params?.page_size ?? 20, total: raw.length },
      };
    }
    const items = raw.items ?? [];
    return {
      items,
      pagination: raw.pagination ?? {
        page: params?.page ?? 1,
        page_size: params?.page_size ?? 20,
        total: items.length,
      },
    };
  }

  getTaskExecution(taskId: string, signal?: AbortSignal): Promise<ExecutionView> {
    return this.requestReadOnly<ExecutionView>(
      `/v2/tasks/${encodeURIComponent(taskId)}/execution`,
      { signal, taskId, silent: true },
    ).then((raw) => normalizeExecutionView(raw));
  }

  getTaskTestReports(taskId: string, signal?: AbortSignal): Promise<TaskTestReportsResponse> {
    return this.requestReadOnly<TaskTestReportsResponse>(
      `/v2/tasks/${encodeURIComponent(taskId)}/test-reports`,
      { signal, taskId, silent: true },
    ).then((raw) => normalizeTestReportsResponse(raw));
  }

  getTaskReviews(taskId: string, signal?: AbortSignal): Promise<ReviewRecord[]> {
    return this.requestReadOnly<ReviewRecord[] | { reviews?: ReviewRecord[] }>(
      `/v2/tasks/${encodeURIComponent(taskId)}/reviews`,
      { signal, taskId, silent: true },
    ).then((raw) => (Array.isArray(raw) ? raw : raw.reviews ?? []));
  }

  /** Wave 3A: 三合一用户验收工作区只读查询（实时核验本人三项访问权） */
  getAcceptanceWorkspace(
    taskId: string,
    signal?: AbortSignal,
  ): Promise<AcceptanceWorkspaceResponse> {
    return this.requestReadOnly<AcceptanceWorkspaceResponse>(
      `/v2/tasks/${encodeURIComponent(taskId)}/acceptance-workspace`,
      { signal, taskId, silent: true },
    );
  }

  /** Wave 3A: 任务与证据留存周期查询（90d 本人 / 365d 审计） */
  getTaskRetention(taskId: string, signal?: AbortSignal): Promise<TaskRetentionResponse> {
    return this.requestReadOnly<TaskRetentionResponse>(
      `/v2/tasks/${encodeURIComponent(taskId)}/retention`,
      { signal, taskId, silent: true },
    );
  }

  getOperationStatus(operationId: string, signal?: AbortSignal): Promise<TaskOperationResponse> {
    return this.requestReadOnly<TaskOperationResponse>(
      `/v2/operations/${encodeURIComponent(operationId)}`,
      { signal, silent: true },
    );
  }

  async getQuarantineQueue(signal?: AbortSignal): Promise<RestrictedArtifactItem[]> {
    const raw = await this.requestReadOnly<
      RestrictedArtifactItem[] | { items?: RestrictedArtifactItem[] }
    >('/v2/quarantine', { signal, silent: true });
    return Array.isArray(raw) ? raw : raw.items ?? [];
  }

  /**
   * 仅限另行授权的独立安全人员访问，强制 cache: 'no-store' 且调用方卸载时立即清空内存。
   */
  getQuarantineArtifact(
    artifactId: string,
    signal?: AbortSignal,
  ): Promise<QuarantineArtifactDetail> {
    return this.requestReadOnly<QuarantineArtifactDetail>(
      `/v2/quarantine/${encodeURIComponent(artifactId)}`,
      { signal, silent: true },
    );
  }

  private async fetchProtectedBlob(
    path: string,
    signal: AbortSignal | undefined,
    allowNotFound: boolean,
  ): Promise<CleanEvidencePreview | null> {
    const response = await this.fetchImpl(`${this.baseUrl}${path}`, {
      method: 'GET',
      credentials: this.authClient.getCredentials(),
      cache: 'no-store',
      headers: this.authClient.getRequestHeaders(),
      signal,
    });
    if (allowNotFound && response.status === 404) return null;
    if (!response.ok) {
      let body: unknown = undefined;
      try { body = await response.json(); } catch { body = undefined; }
      throw normalizeApiError(response.status, body);
    }
    const blob = await response.blob();
    return {
      blobUrl: URL.createObjectURL(blob),
      cacheControl: response.headers.get('cache-control'),
      csp: response.headers.get('content-security-policy'),
      contentType: response.headers.get('content-type'),
    };
  }

  /** 平台管理台业务项目接入清单（只读脱敏） */
  getAdminProjects(signal?: AbortSignal): Promise<AdminProjectListResponse> {
    return this.requestReadOnly<AdminProjectListResponse>('/v2/admin/projects', { signal, silent: true });
  }

  /** 平台管理台单项目接入完整脱敏详情（零明文令牌） */
  getAdminProjectDetail(projectId: string, signal?: AbortSignal): Promise<AdminProjectDetail> {
    return this.requestReadOnly<AdminProjectDetail>(
      `/v2/admin/projects/${encodeURIComponent(projectId)}`,
      { signal, silent: true },
    );
  }

  /** 读取脱敏合格副本（GET /v2/evidence/{artifact_id}），调用方须在切换/卸载时 revokeObjectURL。 */
  async getEvidenceBlob(artifactId: string, signal?: AbortSignal): Promise<CleanEvidencePreview> {
    const res = await this.fetchProtectedBlob(`/v2/evidence/${encodeURIComponent(artifactId)}`, signal, false);
    if (!res) throw normalizeApiError(404, { error: { code: 'RESOURCE_NOT_FOUND', message: '脱敏截图不存在' } });
    return res;
  }

  /** 独立安全人员读取脱敏替代副本 PNG（?copy=true），调用方须在切走/卸载时 revokeObjectURL。 */
  getQuarantineCopyBlob(artifactId: string, signal?: AbortSignal): Promise<QuarantineCopyPreview | null> {
    return this.fetchProtectedBlob(`/v2/quarantine/${encodeURIComponent(artifactId)}?copy=true`, signal, true);
  }
}

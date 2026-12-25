import type { AuthClient } from './authClient';
import { ApiError, normalizeApiError } from './errors';
import type {
  DeliveriesResponse,
  HealthResponse,
  InboxResponse,
  ProjectReadinessResponse,
  TaskDetailResponse,
  TaskListResponse,
  TimelineResponse,
} from './types';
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

/**
 * 严格只读查询 API 客户端：
 * - 仅允许 GET 请求，底线拦截任何 POST/PUT/PATCH/DELETE 业务变更调用；
 * - 写操作统一由 ControlledWriteClient 承担，保持读写分层清晰；
 * - 统一携带 credentials: 'include' 与 AuthClient 鉴权头。
 */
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
        method: 'GET',
        credentials: this.authClient.getCredentials(),
        cache: 'no-store',
        headers: this.authClient.getRequestHeaders(),
        signal: options.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === 'AbortError') {
        throw err;
      }
      const networkErr = normalizeApiError(0, {
        detail: {
          code: 'NETWORK_ERROR',
          message: err instanceof Error ? err.message : '网络请求异常',
        },
      });
      if (!options.silent) {
        this.hooks.onError?.(networkErr, { path, taskId: options.taskId });
      }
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
      if (!options.silent) {
        this.hooks.onError?.(apiErr, { path, taskId: options.taskId });
      }
      throw apiErr;
    }

    return parsedBody as T;
  }

  getHealth(signal?: AbortSignal): Promise<HealthResponse> {
    return this.requestReadOnly<HealthResponse>('/v2/health', { signal });
  }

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
    const normalizedRevision = raw.viewing_revision ?? raw.current_revision ?? raw.revision ?? null;
    return {
      ...raw,
      revision: normalizedRevision,
      available_actions: raw.available_actions ?? [],
    };
  }

  getTaskTimeline(
    taskId: string,
    afterSequence = 0,
    signal?: AbortSignal,
  ): Promise<TimelineResponse> {
    const query =
      afterSequence > 0 ? `?after_sequence=${encodeURIComponent(String(afterSequence))}` : '';
    return this.requestReadOnly<TimelineResponse>(
      `/v2/tasks/${encodeURIComponent(taskId)}/timeline${query}`,
      { signal, taskId },
    );
  }

  getDeliveries(signal?: AbortSignal): Promise<DeliveriesResponse> {
    return this.requestReadOnly<DeliveriesResponse>('/v2/deliveries', { signal });
  }

  getProjectReadiness(projectId: string, signal?: AbortSignal): Promise<ProjectReadinessResponse> {
    return this.requestReadOnly<ProjectReadinessResponse>(
      `/v2/projects/${encodeURIComponent(projectId)}/readiness`,
      { signal },
    );
  }

  async getAdminNodes(signal?: AbortSignal): Promise<AdminNodeRecord[]> {
    const raw = await this.requestReadOnly<AdminNodeRecord[] | { nodes?: AdminNodeRecord[] }>(
      '/v2/admin/nodes',
      { signal, silent: true },
    );
    return Array.isArray(raw) ? raw : raw.nodes ?? [];
  }

  async getAdminAuditLogs(
    params?: { task_id?: string; repo_key?: string; operation_id?: string; actor_id?: string },
    signal?: AbortSignal,
  ): Promise<AdminAuditLogRecord[]> {
    const search = new URLSearchParams();
    if (params?.task_id) search.set('task_id', params.task_id);
    if (params?.repo_key) search.set('repo_key', params.repo_key);
    if (params?.operation_id) search.set('operation_id', params.operation_id);
    if (params?.actor_id) search.set('actor_id', params.actor_id);
    const qs = search.toString();
    const raw = await this.requestReadOnly<AdminAuditLogRecord[] | { items?: AdminAuditLogRecord[] }>(
      `/v2/admin/audit-logs${qs ? `?${qs}` : ''}`,
      { signal, silent: true },
    );
    return Array.isArray(raw) ? raw : raw.items ?? [];
  }
}

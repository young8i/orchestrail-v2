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
 * V2-1 严格只读 API 客户端：
 * - 仅允许 GET 请求，底线拦截任何 POST/PUT/PATCH/DELETE 业务变更调用；
 * - 统一携带 credentials: 'include' 与 AuthClient 鉴权头；
 * - 统一拦截 401/403/405/409/422/428 并转换为语义化 ApiError。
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

  /**
   * 底层请求入口：在 V2-1 只读阶段强制仅允许 GET。
   */
  async requestReadOnly<T>(
    path: string,
    options: { method?: string; signal?: AbortSignal; taskId?: string } = {},
  ): Promise<T> {
    const method = (options.method ?? 'GET').toUpperCase();
    if (method !== 'GET') {
      const readOnlyErr = normalizeApiError(405, {
        detail: {
          code: 'CLIENT_READ_ONLY_GUARD',
          message: `V2-1 只读阶段前端已拦截非只读请求（${method} ${path}），严禁发起写提交或执行触发。`,
        },
      });
      this.hooks.onError?.(readOnlyErr, { path, taskId: options.taskId });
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

  getHealth(signal?: AbortSignal): Promise<HealthResponse> {
    return this.requestReadOnly<HealthResponse>('/v2/health', { signal });
  }

  getInbox(signal?: AbortSignal): Promise<InboxResponse> {
    return this.requestReadOnly<InboxResponse>('/v2/inbox', { signal });
  }

  getTasks(signal?: AbortSignal): Promise<TaskListResponse> {
    return this.requestReadOnly<TaskListResponse>('/v2/tasks', { signal });
  }

  async getTaskDetail(taskId: string, signal?: AbortSignal): Promise<TaskDetailResponse> {
    const raw = await this.requestReadOnly<TaskDetailResponse>(
      `/v2/tasks/${encodeURIComponent(taskId)}`,
      {
        signal,
        taskId,
      },
    );
    // 兼容当前 V2-1 revision 与 2715c10 Wave 0 契约 viewing_revision / current_revision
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
    const query = afterSequence > 0 ? `?after_sequence=${encodeURIComponent(String(afterSequence))}` : '';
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
}

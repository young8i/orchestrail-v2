import type { AuthClient } from '../api/authClient';
import { ApiError, normalizeApiError } from '../api/errors';
import type {
  PermissionInvalidatedPayload,
  SseAIExecutionUpdatedPayload,
  SseConnectionState,
  SseExecutionNodeUpdatedPayload,
  SseTimelineEventPayload,
  SseTodoUpdatedPayload,
} from '../api/types';
import type { SseAcceptanceLeaseUpdatedPayload, SseDeliveryRepoUpdatedPayload } from '../api/wave3Types';
import { SseStreamParser, type ParsedSseFrame } from './sseParser';

export { SseStreamParser, type ParsedSseFrame };

export interface SseStatusMeta {
  attempt: number;
  nextRetryMs?: number;
  reason?: string;
  lastEventId?: string | null;
}

export interface TaskEventStreamOptions {
  taskId: string;
  authClient: AuthClient;
  initialLastEventId?: string | null;
  fetchImpl?: typeof fetch;
  baseUrl?: string;
  baseRetryDelayMs?: number;
  maxRetryDelayMs?: number;
  jitterRatio?: number;
  /** 若超过此时长未收到任何字节（含 : heartbeat），主动判定半开断线并重连 */
  heartbeatTimeoutMs?: number;
  onStatusChange?: (status: SseConnectionState, meta: SseStatusMeta) => void;
  onConnected?: (info: { isReconnect: boolean; lastEventId: string | null }) => void;
  onTimelineEvent?: (payload: SseTimelineEventPayload, eventId: string | null) => void;
  onTodoUpdated?: (payload: SseTodoUpdatedPayload, eventId: string | null) => void;
  onDeliveryRepoUpdated?: (payload: SseDeliveryRepoUpdatedPayload, eventId: string | null) => void;
  onAcceptanceLeaseUpdated?: (payload: SseAcceptanceLeaseUpdatedPayload, eventId: string | null) => void;
  onAIExecutionUpdated?: (payload: SseAIExecutionUpdatedPayload, eventId: string | null, eventName: string) => void;
  onExecutionNodeUpdated?: (payload: SseExecutionNodeUpdatedPayload, eventId: string | null) => void;
  onPermissionInvalidated?: (payload: PermissionInvalidatedPayload) => void;
  onHttpError?: (error: ApiError) => void;
}

/**
 * /v2/tasks/{id}/events 只读 SSE 客户端（基于 fetch 流式读取）：
 * - 兼容 V2-1 联调头与 Cookie 会话，支持 Last-Event-ID 断线续传与指数退避重连；
 * - 支持 V2-3 新增 2 类无正文增量帧（delivery_repo_updated、acceptance_lease_updated），
 *   严禁携带敏感正文，非数字 id 不覆盖序列游标；
 * - 收到 permission_invalidated 或 HTTP 403 时立即永久断开连接。
 */
export class TaskEventStream {
  private readonly taskId: string;
  private readonly authClient: AuthClient;
  private readonly fetchImpl: typeof fetch;
  private readonly baseUrl: string;
  private readonly baseRetryDelayMs: number;
  private readonly maxRetryDelayMs: number;
  private readonly jitterRatio: number;
  private readonly heartbeatTimeoutMs: number;
  private readonly options: TaskEventStreamOptions;

  private lastEventId: string | null;
  private closed = false;
  private attempt = 0;
  private hasConnectedOnce = false;
  private abortController: AbortController | null = null;
  private retryTimer: ReturnType<typeof setTimeout> | null = null;
  private heartbeatTimer: ReturnType<typeof setTimeout> | null = null;

  constructor(options: TaskEventStreamOptions) {
    this.taskId = options.taskId;
    this.authClient = options.authClient;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.baseUrl = (options.baseUrl ?? '').replace(/\/$/, '');
    this.baseRetryDelayMs = options.baseRetryDelayMs ?? 1000;
    this.maxRetryDelayMs = options.maxRetryDelayMs ?? 30000;
    this.jitterRatio = options.jitterRatio ?? 0;
    this.heartbeatTimeoutMs = options.heartbeatTimeoutMs ?? 35000;
    this.lastEventId = options.initialLastEventId ?? null;
    this.options = options;
  }

  getLastEventId(): string | null {
    return this.lastEventId;
  }

  start(): void {
    if (this.closed) return;
    void this.connect();
  }

  reconnectNow(): void {
    if (this.closed) return;
    this.clearRetryTimer();
    this.abortController?.abort();
    this.abortController = null;
    void this.connect();
  }

  close(): void {
    this.closed = true;
    this.clearRetryTimer();
    this.clearHeartbeatTimer();
    this.abortController?.abort();
    this.abortController = null;
  }

  private clearRetryTimer(): void {
    if (this.retryTimer !== null) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
  }

  private clearHeartbeatTimer(): void {
    if (this.heartbeatTimer !== null) {
      clearTimeout(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  private armHeartbeatWatchdog(controller: AbortController): void {
    this.clearHeartbeatTimer();
    if (this.heartbeatTimeoutMs <= 0) return;
    this.heartbeatTimer = setTimeout(() => {
      this.heartbeatTimer = null;
      if (!this.closed && this.abortController === controller) {
        controller.abort(new Error('HEARTBEAT_TIMEOUT'));
      }
    }, this.heartbeatTimeoutMs);
  }

  private computeRetryDelayMs(attemptNumber: number): number {
    const exp = Math.min(
      this.maxRetryDelayMs,
      this.baseRetryDelayMs * 2 ** Math.max(0, attemptNumber - 1),
    );
    if (this.jitterRatio <= 0) return exp;
    return Math.round(exp + exp * this.jitterRatio * Math.random());
  }

  private async connect(): Promise<void> {
    if (this.closed) return;

    const isReconnect = this.hasConnectedOnce || this.attempt > 0;
    this.options.onStatusChange?.(isReconnect ? 'reconnecting' : 'connecting', {
      attempt: this.attempt,
      lastEventId: this.lastEventId,
    });

    const controller = new AbortController();
    this.abortController = controller;

    const extraHeaders: Record<string, string> = {
      Accept: 'text/event-stream',
      'Cache-Control': 'no-store',
    };
    if (this.lastEventId) {
      extraHeaders['Last-Event-ID'] = this.lastEventId;
    }

    const url = `${this.baseUrl}/v2/tasks/${encodeURIComponent(this.taskId)}/events?follow=true`;

    try {
      const response = await this.fetchImpl(url, {
        method: 'GET',
        credentials: this.authClient.getCredentials(),
        cache: 'no-store',
        headers: this.authClient.getRequestHeaders(extraHeaders),
        signal: controller.signal,
      });

      if (this.closed) return;

      if (!response.ok) {
        let errBody: unknown = undefined;
        try {
          errBody = await response.json();
        } catch {
          errBody = undefined;
        }
        const apiErr = normalizeApiError(response.status, errBody);
        this.options.onHttpError?.(apiErr);

        if (response.status === 403) {
          this.handleRevocation({
            type: 'PERMISSION_INVALIDATED',
            task_id: this.taskId,
            reason_code: apiErr.code,
            message: apiErr.userMessage,
          });
          return;
        }

        if (response.status === 401 || response.status === 404) {
          this.closed = true;
          this.options.onStatusChange?.('disconnected', {
            attempt: this.attempt,
            reason: apiErr.userMessage,
            lastEventId: this.lastEventId,
          });
          return;
        }

        this.scheduleReconnect(apiErr.userMessage);
        return;
      }

      if (!response.body) {
        this.scheduleReconnect('服务端事件流响应体为空');
        return;
      }

      const reconnected = this.hasConnectedOnce || this.attempt > 0;
      this.hasConnectedOnce = true;
      this.attempt = 0;

      this.options.onStatusChange?.('connected', { attempt: 0, lastEventId: this.lastEventId });
      this.options.onConnected?.({ isReconnect: reconnected, lastEventId: this.lastEventId });

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      const parser = new SseStreamParser();
      this.armHeartbeatWatchdog(controller);

      while (!this.closed) {
        const { done, value } = await reader.read();
        if (done) {
          this.clearHeartbeatTimer();
          for (const frame of parser.flush()) {
            if (this.dispatchFrame(frame)) return;
          }
          break;
        }

        this.armHeartbeatWatchdog(controller);
        const chunkText = decoder.decode(value, { stream: true });
        for (const frame of parser.push(chunkText)) {
          if (this.dispatchFrame(frame)) {
            this.clearHeartbeatTimer();
            await reader.cancel().catch(() => undefined);
            return;
          }
        }
      }

      this.clearHeartbeatTimer();
      if (!this.closed) {
        this.scheduleReconnect('实时连接已关闭，等待自动重连并同步权威状态');
      }
    } catch (err) {
      this.clearHeartbeatTimer();
      if (this.closed) return;
      if (err instanceof DOMException && err.name === 'AbortError') {
        if (
          controller.signal.reason instanceof Error &&
          controller.signal.reason.message === 'HEARTBEAT_TIMEOUT'
        ) {
          this.scheduleReconnect('实时事件流心跳超时，等待重连并同步权威状态');
        }
        return;
      }
      this.scheduleReconnect(err instanceof Error ? err.message : '网络连接中断');
    }
  }

  /**
   * 标准无正文增量事件分发（非数字 id 绝不覆盖数字 Last-Event-ID 游标）：
   * permission_invalidated / todo_updated / delivery_repo_updated /
   * acceptance_lease_updated / ai_execution_updated (+ ai_step_updated, ai_budget_updated) / timeline_event
   */
  private dispatchFrame(frame: ParsedSseFrame): boolean {
    if (frame.event === 'permission_invalidated') {
      let payload: PermissionInvalidatedPayload = {
        type: 'PERMISSION_INVALIDATED',
        task_id: this.taskId,
        reason_code: 'PERMISSION_REVOKED',
      };
      try {
        const parsed = JSON.parse(frame.data) as Partial<PermissionInvalidatedPayload>;
        payload = {
          type: parsed.type ?? 'PERMISSION_INVALIDATED',
          task_id: parsed.task_id ?? this.taskId,
          reason_code: parsed.reason_code ?? 'PERMISSION_REVOKED',
          occurred_at: parsed.occurred_at,
          message: parsed.message,
        };
      } catch {
        // fallback payload
      }
      this.handleRevocation(payload);
      return true;
    }

    if (frame.event === 'todo_updated' && frame.data) {
      this.safeJson(frame.data, (p) => this.options.onTodoUpdated?.(p as SseTodoUpdatedPayload, frame.id));
      return false;
    }

    if (frame.event === 'delivery_repo_updated' && frame.data) {
      this.safeJson(frame.data, (p) =>
        this.options.onDeliveryRepoUpdated?.(p as SseDeliveryRepoUpdatedPayload, frame.id),
      );
      return false;
    }

    if (frame.event === 'acceptance_lease_updated' && frame.data) {
      this.safeJson(frame.data, (p) =>
        this.options.onAcceptanceLeaseUpdated?.(p as SseAcceptanceLeaseUpdatedPayload, frame.id),
      );
      return false;
    }

    if (
      (frame.event === 'ai_execution_updated' ||
        frame.event === 'ai_step_updated' ||
        frame.event === 'ai_budget_updated') &&
      frame.data
    ) {
      this.safeJson(frame.data, (p) =>
        this.options.onAIExecutionUpdated?.(p as SseAIExecutionUpdatedPayload, frame.id, frame.event),
      );
      return false;
    }

    if (frame.event === 'execution_node_updated' && frame.data) {
      this.safeJson(frame.data, (p) =>
        this.options.onExecutionNodeUpdated?.(p as SseExecutionNodeUpdatedPayload, frame.id),
      );
      return false;
    }

    if (frame.id && /^\d+$/.test(frame.id)) {
      this.lastEventId = frame.id;
    }

    if (frame.event === 'timeline_event' && frame.data) {
      this.safeJson(frame.data, (p) => {
        const parsed = p as SseTimelineEventPayload;
        if (typeof parsed.task_sequence === 'number' && !frame.id) {
          this.lastEventId = String(parsed.task_sequence);
        }
        this.options.onTimelineEvent?.(parsed, frame.id);
      });
    }

    return false;
  }

  private safeJson(raw: string, fn: (parsed: unknown) => void): void {
    try {
      fn(JSON.parse(raw));
    } catch {
      // ignore malformed payload
    }
  }

  private handleRevocation(payload: PermissionInvalidatedPayload): void {
    this.closed = true;
    this.clearRetryTimer();
    this.abortController?.abort();
    this.abortController = null;
    this.options.onStatusChange?.('revoked', {
      attempt: this.attempt,
      reason: payload.message ?? payload.reason_code,
      lastEventId: this.lastEventId,
    });
    this.options.onPermissionInvalidated?.(payload);
  }

  private scheduleReconnect(reason: string): void {
    if (this.closed) return;
    this.attempt += 1;
    const delayMs = this.computeRetryDelayMs(this.attempt);
    this.options.onStatusChange?.('reconnecting', {
      attempt: this.attempt,
      nextRetryMs: delayMs,
      reason,
      lastEventId: this.lastEventId,
    });

    this.clearRetryTimer();
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null;
      void this.connect();
    }, delayMs);
  }
}

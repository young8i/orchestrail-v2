import type { AuthClient } from '../api/authClient';
import { ApiError, normalizeApiError } from '../api/errors';
import type {
  PermissionInvalidatedPayload,
  SseConnectionState,
  SseTimelineEventPayload,
  SseTodoUpdatedPayload,
} from '../api/types';

export interface ParsedSseFrame {
  id: string | null;
  event: string;
  data: string;
}

/**
 * 增量 SSE 帧解析器，兼容分包、\r\n、注释心跳（: heartbeat）与多行 data。
 */
export class SseStreamParser {
  private buffer = '';

  push(chunk: string): ParsedSseFrame[] {
    this.buffer += chunk.replace(/\r\n/g, '\n');
    const frames: ParsedSseFrame[] = [];

    let boundary = this.buffer.indexOf('\n\n');
    while (boundary !== -1) {
      const rawBlock = this.buffer.slice(0, boundary);
      this.buffer = this.buffer.slice(boundary + 2);
      const frame = this.parseBlock(rawBlock);
      if (frame) {
        frames.push(frame);
      }
      boundary = this.buffer.indexOf('\n\n');
    }

    return frames;
  }

  flush(): ParsedSseFrame[] {
    if (!this.buffer.trim()) {
      this.buffer = '';
      return [];
    }
    const frame = this.parseBlock(this.buffer);
    this.buffer = '';
    return frame ? [frame] : [];
  }

  private parseBlock(block: string): ParsedSseFrame | null {
    const lines = block.split('\n');
    let id: string | null = null;
    let event = 'message';
    const dataLines: string[] = [];

    for (const line of lines) {
      if (!line || line.startsWith(':')) {
        continue;
      }
      const colonIdx = line.indexOf(':');
      const field = colonIdx === -1 ? line : line.slice(0, colonIdx);
      let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1);
      if (value.startsWith(' ')) {
        value = value.slice(1);
      }

      if (field === 'id') {
        id = value;
      } else if (field === 'event') {
        event = value || 'message';
      } else if (field === 'data') {
        dataLines.push(value);
      }
    }

    if (dataLines.length === 0 && id === null && event === 'message') {
      return null;
    }

    return {
      id,
      event,
      data: dataLines.join('\n'),
    };
  }
}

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
  onPermissionInvalidated?: (payload: PermissionInvalidatedPayload) => void;
  onHttpError?: (error: ApiError) => void;
}

/**
 * /v2/tasks/{id}/events 只读 SSE 客户端（基于 fetch 流式读取）：
 * - 同时兼容 V2-1 联调头（X-Actor-Id）与 Wave 0 Cookie 会话（credentials: 'include'）；
 * - 支持 Last-Event-ID 断线续传（仅推进有效单调序号）；
 * - 指数退避重连；
 * - 收到 permission_invalidated 或 HTTP 403 时立即停止重试、彻底断开连接，避免重试拉取敏感内容；
 * - close() 彻底 abort 请求与清理定时器，确保切换任务/用户或卸载组件零泄漏。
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
    if (this.closed) {
      return;
    }
    void this.connect();
  }

  reconnectNow(): void {
    if (this.closed) {
      return;
    }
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
    const exp = Math.min(this.maxRetryDelayMs, this.baseRetryDelayMs * 2 ** Math.max(0, attemptNumber - 1));
    if (this.jitterRatio <= 0) {
      return exp;
    }
    const jitter = exp * this.jitterRatio * Math.random();
    return Math.round(exp + jitter);
  }

  private async connect(): Promise<void> {
    if (this.closed) {
      return;
    }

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

      if (this.closed) {
        return;
      }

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

      this.options.onStatusChange?.('connected', {
        attempt: 0,
        lastEventId: this.lastEventId,
      });
      this.options.onConnected?.({
        isReconnect: reconnected,
        lastEventId: this.lastEventId,
      });

      const reader = response.body.getReader();
      const decoder = new TextDecoder('utf-8');
      const parser = new SseStreamParser();
      this.armHeartbeatWatchdog(controller);

      while (!this.closed) {
        const { done, value } = await reader.read();
        if (done) {
          this.clearHeartbeatTimer();
          const tailFrames = parser.flush();
          for (const frame of tailFrames) {
            if (this.dispatchFrame(frame)) {
              return;
            }
          }
          break;
        }

        this.armHeartbeatWatchdog(controller);
        const chunkText = decoder.decode(value, { stream: true });
        const frames = parser.push(chunkText);
        for (const frame of frames) {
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
      if (this.closed) {
        return;
      }
      if (err instanceof DOMException && err.name === 'AbortError') {
        if (controller.signal.reason instanceof Error && controller.signal.reason.message === 'HEARTBEAT_TIMEOUT') {
          this.scheduleReconnect('实时事件流心跳超时，等待重连并同步权威状态');
        }
        return;
      }
      const reason = err instanceof Error ? err.message : '网络连接中断';
      this.scheduleReconnect(reason);
    }
  }

  /**
   * 固化支持 2715c10 §2.3 三类标准事件名：
   * - timeline_event（携带数字 task_sequence 作为 Last-Event-ID 续传游标）
   * - todo_updated（触发权威待办与任务详情刷新，非数字 id 不覆盖序列游标）
   * - permission_invalidated（返回 true 永久终止流并立即清空受限材料）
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
      try {
        const parsed = JSON.parse(frame.data) as SseTodoUpdatedPayload;
        this.options.onTodoUpdated?.(parsed, frame.id);
      } catch {
        // ignore malformed todo_updated payload
      }
      return false;
    }

    if (frame.id && /^\d+$/.test(frame.id)) {
      this.lastEventId = frame.id;
    }

    if (frame.event === 'timeline_event' && frame.data) {
      try {
        const parsed = JSON.parse(frame.data) as SseTimelineEventPayload;
        if (typeof parsed.task_sequence === 'number' && !frame.id) {
          this.lastEventId = String(parsed.task_sequence);
        }
        this.options.onTimelineEvent?.(parsed, frame.id);
      } catch {
        // ignore malformed timeline payload
      }
    }

    return false;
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
    if (this.closed) {
      return;
    }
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

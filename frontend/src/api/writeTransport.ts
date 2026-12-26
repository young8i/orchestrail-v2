import { generateIdempotencyKey, type AuthClient } from './authClient';
import { ApiError, normalizeApiError } from './errors';
import type { WriteGuardState } from './writeTypes';

export interface ControlledWriteHooks {
  onError?: (error: ApiError, context: { path: string; taskId?: string }) => void;
}

export interface WriteRequestOptions {
  keyPrefix?: string;
  idempotencyKey?: string;
  taskId?: string;
  signal?: AbortSignal;
  bypassRevokedCheck?: boolean;
}

export interface WriteTransportConfig {
  authClient: AuthClient;
  fetchImpl: typeof fetch;
  baseUrl: string;
  getGuardState: () => WriteGuardState;
  hooks: ControlledWriteHooks;
}

/**
 * 受控写传输层：统一处理断线/撤权双重前置拦截、Idempotency-Key 生成与错误归一化。
 */
export async function executeControlledWrite<T>(
  config: WriteTransportConfig,
  method: 'POST' | 'PUT' | 'PATCH' | 'DELETE',
  path: string,
  body: unknown,
  options: WriteRequestOptions = {},
): Promise<T> {
  const guard = config.getGuardState();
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
    config.hooks.onError?.(err, { path, taskId: options.taskId });
    throw err;
  }
  if (!options.bypassRevokedCheck && guard.isRevoked) {
    const err = normalizeApiError(403, {
      error: {
        code: 'PERMISSION_REVOKED',
        message: '当前任务访问权限已撤销，客户端已拦截写提交操作。',
        retryable: false,
        operation_id: null,
        details: {},
      },
    });
    config.hooks.onError?.(err, { path, taskId: options.taskId });
    throw err;
  }

  const idempotencyKey = (
    options.idempotencyKey ?? generateIdempotencyKey(options.keyPrefix ?? 'w2')
  )
    .replace(/\s+/g, '')
    .slice(0, 128);

  const url = `${config.baseUrl}${path}`;
  let response: Response;
  try {
    response = await config.fetchImpl(url, {
      method,
      credentials: config.authClient.getCredentials(),
      cache: 'no-store',
      headers: config.authClient.getRequestHeaders({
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
    config.hooks.onError?.(networkErr, { path, taskId: options.taskId });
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
    config.hooks.onError?.(apiErr, { path, taskId: options.taskId });
    throw apiErr;
  }

  return parsedBody as T;
}

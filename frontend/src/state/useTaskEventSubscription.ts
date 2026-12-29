import { useCallback, useEffect, useRef, useState, type MutableRefObject } from 'react';
import type { AuthClient } from '../api/authClient';
import type {
  PermissionInvalidatedPayload,
  RevocationNotice,
  SseAIExecutionUpdatedPayload,
  SseConnectionState,
  SseExecutionNodeUpdatedPayload,
  SseTimelineEventPayload,
  SseTodoUpdatedPayload,
  TimelineEvent,
} from '../api/types';
import type {
  SseAcceptanceLeaseUpdatedPayload,
  SseDeliveryRepoUpdatedPayload,
} from '../api/wave3Types';
import { TaskEventStream, type SseStatusMeta } from '../sse/taskEventStream';

export interface UseTaskEventSubscriptionParams {
  subscribedTaskId: string | null;
  actorId: string | null;
  revocationNotice: RevocationNotice | null;
  initialLastSeq: string | null;
  authClient: AuthClient;
  epochRef: MutableRefObject<number>;
  sseRetryBaseMs?: number;
  createEventStream?: (
    options: ConstructorParameters<typeof TaskEventStream>[0],
  ) => TaskEventStream;
  loadTaskAuthoritativeState: (taskId: string, epoch: number) => Promise<boolean>;
  loadWorkspaceLists: (epoch: number) => Promise<{ firstTaskId: string | null; ok: boolean }>;
  loadAcceptanceAndRetention: (taskId: string, epoch: number) => Promise<void>;
  onAppendTimelineEvent: (updater: (prev: TimelineEvent[]) => TimelineEvent[]) => void;
  onRevoked: (taskId: string, code: string, message: string, source: 'sse' | 'http_403') => void;
  onRefreshAll: () => Promise<void>;
}

export function useTaskEventSubscription({
  subscribedTaskId,
  actorId,
  revocationNotice,
  initialLastSeq,
  authClient,
  epochRef,
  sseRetryBaseMs,
  createEventStream,
  loadTaskAuthoritativeState,
  loadWorkspaceLists,
  loadAcceptanceAndRetention,
  onAppendTimelineEvent,
  onRevoked,
  onRefreshAll,
}: UseTaskEventSubscriptionParams) {
  const [sseState, setSseState] = useState<SseConnectionState>('idle');
  const [sseMeta, setSseMeta] = useState<SseStatusMeta>({ attempt: 0 });
  const [needsAuthoritativeSync, setNeedsAuthoritativeSync] = useState(false);

  const streamRef = useRef<TaskEventStream | null>(null);
  const seenNotificationIdsRef = useRef<Set<string>>(new Set());
  const notificationSyncInFlightRef = useRef(false);
  const notificationSyncPendingRef = useRef(false);

  const closeActiveStream = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.close();
      streamRef.current = null;
    }
  }, []);

  const resetSseState = useCallback(
    (nextState: SseConnectionState = 'idle') => {
      closeActiveStream();
      setSseState(nextState);
      setSseMeta({ attempt: 0 });
      setNeedsAuthoritativeSync(false);
    },
    [closeActiveStream],
  );

  useEffect(() => {
    closeActiveStream();
    seenNotificationIdsRef.current.clear();

    if (!subscribedTaskId) {
      setSseState('idle');
      setNeedsAuthoritativeSync(false);
      return;
    }

    if (revocationNotice && revocationNotice.taskId === subscribedTaskId) {
      setSseState('revoked');
      return;
    }

    let active = true;
    notificationSyncInFlightRef.current = false;
    notificationSyncPendingRef.current = false;

    const triggerAuthoritativeNotificationSync = (includeAcceptance = true) => {
      if (!active || !subscribedTaskId) return;
      if (notificationSyncInFlightRef.current) {
        notificationSyncPendingRef.current = true;
        return;
      }
      notificationSyncInFlightRef.current = true;
      const syncEpoch = epochRef.current;
      void (async () => {
        await Promise.all([
          loadTaskAuthoritativeState(subscribedTaskId, syncEpoch),
          loadWorkspaceLists(syncEpoch),
        ]);
        if (active && includeAcceptance && epochRef.current === syncEpoch) {
          await loadAcceptanceAndRetention(subscribedTaskId, syncEpoch);
        }
      })().finally(() => {
        notificationSyncInFlightRef.current = false;
        if (active && notificationSyncPendingRef.current) {
          notificationSyncPendingRef.current = false;
          triggerAuthoritativeNotificationSync(includeAcceptance);
        }
      });
    };

    const factory =
      createEventStream ??
      ((opts: ConstructorParameters<typeof TaskEventStream>[0]) => new TaskEventStream(opts));

    const stream = factory({
      taskId: subscribedTaskId,
      authClient,
      initialLastEventId: initialLastSeq,
      baseRetryDelayMs: sseRetryBaseMs,
      onStatusChange: (status, meta) => {
        if (!active) return;
        setSseState(status);
        setSseMeta(meta);
        if (status === 'reconnecting' || status === 'disconnected') {
          setNeedsAuthoritativeSync(true);
        }
      },
      onConnected: ({ isReconnect }) => {
        if (!active) return;
        if (isReconnect) {
          const syncEpoch = epochRef.current;
          void (async () => {
            const [taskOk, listRes] = await Promise.all([
              loadTaskAuthoritativeState(subscribedTaskId, syncEpoch),
              loadWorkspaceLists(syncEpoch),
            ]);
            if (!active || epochRef.current !== syncEpoch) return;
            if (taskOk && listRes.ok) {
              setNeedsAuthoritativeSync(false);
            }
          })();
        } else {
          setNeedsAuthoritativeSync(false);
        }
      },
      onTimelineEvent: (payload: SseTimelineEventPayload) => {
        if (!active || payload.task_id !== subscribedTaskId) return;
        let detectedGap = false;
        onAppendTimelineEvent((prev) => {
          if (prev.some((e) => e.task_sequence === payload.task_sequence)) {
            return prev;
          }
          const lastSeq = prev.length > 0 ? prev[prev.length - 1]!.task_sequence : 0;
          if (lastSeq > 0 && payload.task_sequence > lastSeq + 1) {
            detectedGap = true;
          }
          const next: TimelineEvent = {
            id: `SSE-${payload.task_id}-${payload.task_sequence}`,
            run_id: payload.run_id,
            task_sequence: payload.task_sequence,
            tag: payload.tag,
            title: payload.title,
            detail: payload.detail ?? '实时事件流增量同步记录',
            occurred_at:
              payload.occurred_at ??
              new Date().toLocaleTimeString('zh-CN', {
                hour: '2-digit',
                minute: '2-digit',
                hour12: false,
              }),
          };
          return [...prev, next].sort((a, b) => a.task_sequence - b.task_sequence);
        });
        if (detectedGap) {
          void loadTaskAuthoritativeState(subscribedTaskId, epochRef.current);
        }
      },
      onTodoUpdated: (payload: SseTodoUpdatedPayload) => {
        if (!active || payload.task_id !== subscribedTaskId) return;
        const syncEpoch = epochRef.current;
        void Promise.all([
          loadTaskAuthoritativeState(subscribedTaskId, syncEpoch),
          loadWorkspaceLists(syncEpoch),
        ]);
      },
      onDeliveryRepoUpdated: (payload: SseDeliveryRepoUpdatedPayload, eventId: string | null) => {
        if (!active || payload.task_id !== subscribedTaskId) return;
        if (eventId) {
          if (seenNotificationIdsRef.current.has(eventId)) return;
          if (seenNotificationIdsRef.current.size > 500) seenNotificationIdsRef.current.clear();
          seenNotificationIdsRef.current.add(eventId);
        }
        triggerAuthoritativeNotificationSync(true);
      },
      onAcceptanceLeaseUpdated: (
        payload: SseAcceptanceLeaseUpdatedPayload,
        eventId: string | null,
      ) => {
        if (!active || payload.task_id !== subscribedTaskId) return;
        if (eventId) {
          if (seenNotificationIdsRef.current.has(eventId)) return;
          if (seenNotificationIdsRef.current.size > 500) seenNotificationIdsRef.current.clear();
          seenNotificationIdsRef.current.add(eventId);
        }
        triggerAuthoritativeNotificationSync(true);
      },
      onAIExecutionUpdated: (
        payload: SseAIExecutionUpdatedPayload,
        eventId: string | null,
      ) => {
        if (!active || payload.task_id !== subscribedTaskId) return;
        if (eventId) {
          if (seenNotificationIdsRef.current.has(eventId)) return;
          if (seenNotificationIdsRef.current.size > 500) seenNotificationIdsRef.current.clear();
          seenNotificationIdsRef.current.add(eventId);
        }
        triggerAuthoritativeNotificationSync(false);
      },
      onExecutionNodeUpdated: (
        payload: SseExecutionNodeUpdatedPayload,
        eventId: string | null,
      ) => {
        if (!active || payload.task_id !== subscribedTaskId) return;
        if (eventId) {
          if (seenNotificationIdsRef.current.has(eventId)) return;
          if (seenNotificationIdsRef.current.size > 500) seenNotificationIdsRef.current.clear();
          seenNotificationIdsRef.current.add(eventId);
        }
        triggerAuthoritativeNotificationSync(false);
      },
      onPermissionInvalidated: (payload: PermissionInvalidatedPayload) => {
        if (!active) return;
        const msg =
          payload.message ??
          '服务端实时通知访问权限已撤销，已即时清空页面受限正文与材料，并禁用所有操作。';
        onRevoked(
          payload.task_id || subscribedTaskId,
          payload.reason_code || 'PERMISSION_REVOKED',
          msg,
          'sse',
        );
      },
    });

    streamRef.current = stream;
    stream.start();

    return () => {
      active = false;
      stream.close();
      if (streamRef.current === stream) {
        streamRef.current = null;
      }
    };
    // 仅在任务 ID、鉴权身份或撤权状态切换时重建 SSE 连接，不因 timeline 增量而断链
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    subscribedTaskId,
    actorId,
    revocationNotice?.taskId,
    authClient,
    closeActiveStream,
    loadTaskAuthoritativeState,
    loadWorkspaceLists,
    onAppendTimelineEvent,
    onRevoked,
    createEventStream,
    sseRetryBaseMs,
  ]);

  const reconnectSse = useCallback(() => {
    if (revocationNotice) {
      void onRefreshAll();
      return;
    }
    if (streamRef.current) {
      streamRef.current.reconnectNow();
    } else {
      void onRefreshAll();
    }
  }, [onRefreshAll, revocationNotice]);

  const isConnectionLocked =
    sseState === 'reconnecting' ||
    sseState === 'disconnected' ||
    (sseState === 'connected' && needsAuthoritativeSync);

  return {
    sseState,
    sseMeta,
    needsAuthoritativeSync,
    isConnectionLocked,
    setNeedsAuthoritativeSync,
    closeActiveStream,
    resetSseState,
    reconnectSse,
  };
}

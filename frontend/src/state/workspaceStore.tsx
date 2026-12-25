import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { DefaultAuthClient, type AuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { ApiError } from '../api/errors';
import type {
  ArtifactItem,
  AuthSession,
  DeliveriesResponse,
  DeliveriesSummary,
  HealthResponse,
  InboxItem,
  NavView,
  PermissionInvalidatedPayload,
  ProjectReadinessResponse,
  RevocationNotice,
  SseConnectionState,
  SseTimelineEventPayload,
  SseTodoUpdatedPayload,
  TaskDetailResponse,
  TaskListItem,
  TaskSubTab,
  TimelineEvent,
} from '../api/types';
import { EMPTY_CAPABILITIES, OIDC_START_URL } from '../api/authClient';
import { TaskEventStream, type SseStatusMeta } from '../sse/taskEventStream';

const QUARANTINED_MEMORY_PLACEHOLDER = '原始材料已隔离，普通入口不可查看或下载。';

/**
 * 内存入口二次清洗：确保 QUARANTINED 原件绝不在内存中残留任何敏感正文。
 */
export function sanitizeArtifactsForMemory(artifacts: ArtifactItem[]): ArtifactItem[] {
  return artifacts.map((art) => {
    if (art.sanitization_status === 'QUARANTINED' || !art.visible_in_normal_view) {
      return {
        id: art.id,
        run_id: art.run_id,
        kind: art.kind,
        title: art.title,
        sanitization_status: 'QUARANTINED',
        visible_in_normal_view: false,
        summary: QUARANTINED_MEMORY_PLACEHOLDER,
        evidence_missing_reason: art.evidence_missing_reason ?? null,
      };
    }
    return art;
  });
}

export interface WorkspaceContextValue {
  authSession: AuthSession;
  authReady: boolean;
  authBusy: boolean;
  authError: ApiError | null;
  knownSandboxActors: ReturnType<AuthClient['getKnownSandboxActors']>;
  activeView: NavView;
  activeTaskId: string | null;
  taskSubTab: TaskSubTab;
  loading: boolean;
  health: HealthResponse | null;
  inbox: InboxItem[];
  tasks: TaskListItem[];
  taskDetail: TaskDetailResponse | null;
  timeline: TimelineEvent[];
  deliveries: DeliveriesResponse['repositories'];
  deliveriesSummary: DeliveriesSummary | null;
  projectReadiness: ProjectReadinessResponse | null;
  sseState: SseConnectionState;
  sseMeta: SseStatusMeta;
  /** 断线后或重连待重新拉取权威状态期间为 true；必须全局禁用全部决策/提交按钮 */
  isConnectionLocked: boolean;
  /** 是否已完成重连后的服务端权威状态同步 */
  needsAuthoritativeSync: boolean;
  revocationNotice: RevocationNotice | null;
  globalError: ApiError | null;
  setActiveView: (view: NavView) => void;
  setTaskSubTab: (tab: TaskSubTab) => void;
  openTask: (taskId: string, tab?: TaskSubTab) => void;
  switchSandboxActor: (actorId: string) => void;
  loginWithCookie: (userId: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshAll: () => Promise<void>;
  reconnectSse: () => void;
  dismissError: () => void;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export interface WorkspaceProviderProps {
  children: ReactNode;
  authClient?: AuthClient;
  apiClient?: ReadOnlyApiClient;
  createEventStream?: (
    options: ConstructorParameters<typeof TaskEventStream>[0],
  ) => TaskEventStream;
  initialView?: NavView;
  initialTaskId?: string | null;
  sseRetryBaseMs?: number;
}

function readInitialRoute(): {
  view: NavView;
  taskId: string | null;
  actorId: string | undefined;
} {
  if (typeof window === 'undefined') {
    return { view: 'workbench', taskId: null, actorId: undefined };
  }
  const params = new URLSearchParams(window.location.search);
  const viewParam = params.get('view');
  const taskParam = params.get('task');
  const actorParam = params.get('actor') ?? undefined;
  const validViews: NavView[] = ['workbench', 'task', 'delivery', 'project', 'admin'];
  const view: NavView =
    viewParam && validViews.includes(viewParam as NavView)
      ? (viewParam as NavView)
      : taskParam
        ? 'task'
        : 'workbench';
  return { view, taskId: taskParam, actorId: actorParam };
}

export function WorkspaceProvider({
  children,
  authClient: injectedAuthClient,
  apiClient: injectedApiClient,
  createEventStream,
  initialView,
  initialTaskId,
  sseRetryBaseMs,
}: WorkspaceProviderProps) {
  const initialRoute = useMemo(() => readInitialRoute(), []);

  const authClient = useMemo(
    () =>
      injectedAuthClient ??
      new DefaultAuthClient({
        defaultSandboxActorId: initialRoute.actorId,
      }),
    [injectedAuthClient, initialRoute.actorId],
  );

  const apiClient = useMemo(
    () => injectedApiClient ?? new ReadOnlyApiClient({ authClient }),
    [injectedApiClient, authClient],
  );

  const [authSession, setAuthSession] = useState<AuthSession>(() => authClient.getSession());
  const [authReady, setAuthReady] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<ApiError | null>(null);

  const [activeView, setActiveViewState] = useState<NavView>(initialView ?? initialRoute.view);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(
    initialTaskId !== undefined ? initialTaskId : initialRoute.taskId,
  );
  const [taskSubTab, setTaskSubTab] = useState<TaskSubTab>('overview');
  const [loading, setLoading] = useState(false);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [inbox, setInbox] = useState<InboxItem[]>([]);
  const [tasks, setTasks] = useState<TaskListItem[]>([]);
  const [taskDetail, setTaskDetail] = useState<TaskDetailResponse | null>(null);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [deliveries, setDeliveries] = useState<DeliveriesResponse['repositories']>([]);
  const [deliveriesSummary, setDeliveriesSummary] = useState<DeliveriesSummary | null>(null);
  const [projectReadiness, setProjectReadiness] = useState<ProjectReadinessResponse | null>(null);

  const [sseState, setSseState] = useState<SseConnectionState>('idle');
  const [sseMeta, setSseMeta] = useState<SseStatusMeta>({ attempt: 0 });
  const [needsAuthoritativeSync, setNeedsAuthoritativeSync] = useState(false);
  const [revocationNotice, setRevocationNotice] = useState<RevocationNotice | null>(null);
  const [globalError, setGlobalError] = useState<ApiError | null>(null);

  const epochRef = useRef(0);
  const streamRef = useRef<TaskEventStream | null>(null);
  const activeTaskIdRef = useRef<string | null>(activeTaskId);
  activeTaskIdRef.current = activeTaskId;

  const closeActiveStream = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.close();
      streamRef.current = null;
    }
  }, []);

  /**
   * 彻底清空全部工作区内存状态（登出、401 失效或切换联调账号时调用，确保零残留）
   */
  const wipeAllWorkspaceMemory = useCallback(() => {
    closeActiveStream();
    setTaskDetail(null);
    setTimeline([]);
    setInbox([]);
    setTasks([]);
    setDeliveries([]);
    setDeliveriesSummary(null);
    setProjectReadiness(null);
    setRevocationNotice(null);
    setGlobalError(null);
    setSseState('idle');
    setSseMeta({ attempt: 0 });
    setNeedsAuthoritativeSync(false);
    setActiveTaskId(null);
  }, [closeActiveStream]);

  /**
   * 立即清除内存中所有与受限任务相关的正文、证据、时间线与待办/列表条目，并停止 SSE 重试。
   */
  const clearSensitiveTaskStateAndRevoke = useCallback(
    (
      taskId: string,
      code: string,
      message: string,
      source: 'sse' | 'http_403',
    ) => {
      closeActiveStream();
      setTaskDetail((prev) => (prev && prev.task.id === taskId ? null : prev));
      setTimeline([]);
      setInbox((prev) => prev.filter((item) => item.task_id !== taskId));
      setDeliveries((prev) => prev.filter((repo) => repo.task_id !== taskId));
      setTasks((prev) =>
        prev.map((item) =>
          item.id === taskId
            ? {
                ...item,
                title: '[权限已撤销 · 受限内容已隐藏]',
                external_source: '[已隐藏]',
                stage_label: '权限撤销 · 受阻',
                access_revoked: true,
              }
            : item,
        ),
      );
      setSseState('revoked');
      setNeedsAuthoritativeSync(false);
      setRevocationNotice({
        taskId,
        code,
        message,
        source,
        occurredAt: new Date().toLocaleTimeString('zh-CN', { hour12: false }),
      });
    },
    [closeActiveStream],
  );

  // 挂接全局 API 错误拦截（仅任务撤权/非本人访问触发任务隔离占位，ROLE_FORBIDDEN 等按 error.code 精准展示）
  useEffect(() => {
    apiClient.setHooks({
      onError: (err, context) => {
        if (err.isForbidden && (err.triggersTaskIsolation || context.taskId)) {
          if (err.code === 'ROLE_FORBIDDEN' || err.code === 'QUARANTINE_OWNER_FORBIDDEN') {
            setGlobalError(err);
            return;
          }
          const targetTaskId = context.taskId ?? activeTaskIdRef.current ?? 'UNKNOWN';
          clearSensitiveTaskStateAndRevoke(targetTaskId, err.code, err.userMessage, 'http_403');
          return;
        }
        if (err.isUnauthorized) {
          epochRef.current += 1;
          wipeAllWorkspaceMemory();
          setAuthSession((prev) => ({
            ...prev,
            mode: 'cookie_session',
            actor: null,
            roles: [],
            capabilities: { ...EMPTY_CAPABILITIES },
            authenticated: false,
            loginUrl: prev.loginUrl || OIDC_START_URL,
          }));
          setAuthError(err);
          return;
        }
        setGlobalError(err);
      },
    });
  }, [apiClient, clearSensitiveTaskStateAndRevoke, wipeAllWorkspaceMemory]);

  const loadWorkspaceLists = useCallback(
    async (epoch: number) => {
      const [tasksRes, inboxRes, deliveriesRes, readinessRes, healthRes] = await Promise.allSettled([
        apiClient.getTasks(),
        apiClient.getInbox(),
        apiClient.getDeliveries(),
        apiClient.getProjectReadiness('mall-core'),
        apiClient.getHealth(),
      ]);

      if (epochRef.current !== epoch) {
        return { firstTaskId: null as string | null, ok: false };
      }

      let firstTaskId: string | null = null;
      let anySuccess = false;

      if (tasksRes.status === 'fulfilled') {
        setTasks(tasksRes.value.tasks);
        firstTaskId = tasksRes.value.tasks[0]?.id ?? null;
        anySuccess = true;
      }
      if (inboxRes.status === 'fulfilled') {
        setInbox(inboxRes.value.items);
        anySuccess = true;
      }
      if (deliveriesRes.status === 'fulfilled') {
        setDeliveries(deliveriesRes.value.repositories);
        setDeliveriesSummary(deliveriesRes.value.summary ?? null);
        anySuccess = true;
      }
      if (readinessRes.status === 'fulfilled') {
        setProjectReadiness(readinessRes.value);
      }
      if (healthRes.status === 'fulfilled') {
        setHealth(healthRes.value);
      }

      return { firstTaskId, ok: anySuccess };
    },
    [apiClient],
  );

  const loadTaskAuthoritativeState = useCallback(
    async (taskId: string, epoch: number): Promise<boolean> => {
      try {
        const [detailRes, timelineRes] = await Promise.all([
          apiClient.getTaskDetail(taskId),
          apiClient.getTaskTimeline(taskId),
        ]);
        if (epochRef.current !== epoch) {
          return false;
        }
        const safeDetail: TaskDetailResponse = {
          ...detailRes,
          artifacts: sanitizeArtifactsForMemory(detailRes.artifacts),
        };
        setTaskDetail(safeDetail);
        setTimeline(timelineRes.events);
        setRevocationNotice((prev) => (prev?.taskId === taskId ? null : prev));
        setGlobalError(null);
        return true;
      } catch (err) {
        if (epochRef.current !== epoch) {
          return false;
        }
        if (err instanceof ApiError && err.isForbidden) {
          clearSensitiveTaskStateAndRevoke(taskId, err.code, err.userMessage, 'http_403');
        }
        return false;
      }
    },
    [apiClient, clearSensitiveTaskStateAndRevoke],
  );

  // 初始化 AuthSession（先探测 /v2/me，无则平滑回退到 V2-1 种子头）
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const session = await authClient.resolveSession();
      if (cancelled) return;
      setAuthSession(session);
      setAuthReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, [authClient]);

  // 鉴权就绪或切换账号后加载数据
  useEffect(() => {
    if (!authReady) return;
    if (!authSession.authenticated || !authSession.actor) {
      wipeAllWorkspaceMemory();
      return;
    }

    const epoch = ++epochRef.current;
    setLoading(true);
    setGlobalError(null);

    void (async () => {
      const { firstTaskId } = await loadWorkspaceLists(epoch);
      if (epochRef.current !== epoch) return;

      const targetTaskId = activeTaskIdRef.current ?? firstTaskId;
      if (targetTaskId && !activeTaskIdRef.current) {
        setActiveTaskId(targetTaskId);
      }
      if (targetTaskId) {
        await loadTaskAuthoritativeState(targetTaskId, epoch);
      }
      if (epochRef.current === epoch) {
        setLoading(false);
      }
    })();
  }, [
    authReady,
    authSession.authenticated,
    authSession.actor?.id,
    closeActiveStream,
    loadWorkspaceLists,
    loadTaskAuthoritativeState,
  ]);

  // 当 activeTaskId 变化且处于已登录状态时，拉取该任务详情并建立 SSE 订阅
  const subscribedTaskId =
    authReady && authSession.authenticated && authSession.actor && activeTaskId
      ? activeTaskId
      : null;

  useEffect(() => {
    closeActiveStream();

    if (!subscribedTaskId) {
      setSseState('idle');
      setNeedsAuthoritativeSync(false);
      return;
    }

    // 若该任务已知撤权，严禁继续建立 SSE 或拉取敏感内容
    if (revocationNotice && revocationNotice.taskId === subscribedTaskId) {
      setSseState('revoked');
      return;
    }

    const epoch = epochRef.current;
    const initialLastSeq =
      timeline.length > 0 && taskDetail?.task.id === subscribedTaskId
        ? String(timeline[timeline.length - 1]!.task_sequence)
        : null;

    const factory =
      createEventStream ??
      ((opts: ConstructorParameters<typeof TaskEventStream>[0]) => new TaskEventStream(opts));

    const stream = factory({
      taskId: subscribedTaskId,
      authClient,
      initialLastEventId: initialLastSeq,
      baseRetryDelayMs: sseRetryBaseMs,
      onStatusChange: (status, meta) => {
        if (epochRef.current !== epoch) return;
        setSseState(status);
        setSseMeta(meta);
        if (status === 'reconnecting' || status === 'disconnected') {
          setNeedsAuthoritativeSync(true);
        }
      },
      onConnected: ({ isReconnect }) => {
        if (epochRef.current !== epoch) return;
        if (isReconnect) {
          // 断线重连后必须重新拉取服务端权威状态成功，方可解除断线保护
          void (async () => {
            const [taskOk, listRes] = await Promise.all([
              loadTaskAuthoritativeState(subscribedTaskId, epoch),
              loadWorkspaceLists(epoch),
            ]);
            if (epochRef.current !== epoch) return;
            if (taskOk && listRes.ok) {
              setNeedsAuthoritativeSync(false);
            }
          })();
        } else {
          setNeedsAuthoritativeSync(false);
        }
      },
      onTimelineEvent: (payload: SseTimelineEventPayload) => {
        if (epochRef.current !== epoch) return;
        if (payload.task_id !== subscribedTaskId) return;
        let detectedGap = false;
        setTimeline((prev) => {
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
              new Date().toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false }),
          };
          return [...prev, next].sort((a, b) => a.task_sequence - b.task_sequence);
        });
        if (detectedGap) {
          void loadTaskAuthoritativeState(subscribedTaskId, epoch);
        }
      },
      onTodoUpdated: (payload: SseTodoUpdatedPayload) => {
        if (epochRef.current !== epoch) return;
        if (payload.task_id !== subscribedTaskId) return;
        // 收到 todo_updated（无敏感正文）后立即重新拉取权威任务详情与待办列表，确保跨窗口单向收敛
        void Promise.all([
          loadTaskAuthoritativeState(subscribedTaskId, epoch),
          loadWorkspaceLists(epoch),
        ]);
      },
      onPermissionInvalidated: (payload: PermissionInvalidatedPayload) => {
        if (epochRef.current !== epoch) return;
        const msg =
          payload.message ??
          '服务端实时通知访问权限已撤销，已即时清空页面受限正文与材料，并禁用所有操作。';
        clearSensitiveTaskStateAndRevoke(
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
      stream.close();
      if (streamRef.current === stream) {
        streamRef.current = null;
      }
    };
    // 仅在任务 ID、鉴权身份或撤权状态切换时重建 SSE 连接，不因 timeline 增量而断链
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    subscribedTaskId,
    authSession.actor?.id,
    revocationNotice?.taskId,
    authClient,
    closeActiveStream,
    clearSensitiveTaskStateAndRevoke,
    loadTaskAuthoritativeState,
    loadWorkspaceLists,
    createEventStream,
    sseRetryBaseMs,
  ]);

  const openTask = useCallback(
    (taskId: string, tab: TaskSubTab = 'overview') => {
      const epoch = ++epochRef.current;
      closeActiveStream();
      setActiveTaskId(taskId);
      setTaskSubTab(tab);
      setActiveViewState('task');
      setTaskDetail(null);
      setTimeline([]);
      setRevocationNotice(null);
      setGlobalError(null);
      setNeedsAuthoritativeSync(false);
      setLoading(true);
      void (async () => {
        await loadTaskAuthoritativeState(taskId, epoch);
        if (epochRef.current === epoch) {
          setLoading(false);
        }
      })();
    },
    [closeActiveStream, loadTaskAuthoritativeState],
  );

  const setActiveView = useCallback(
    (view: NavView) => {
      setActiveViewState(view);
      if (view === 'task') {
        const target = activeTaskIdRef.current ?? tasks[0]?.id ?? null;
        if (target && taskDetail?.task.id !== target && revocationNotice?.taskId !== target) {
          openTask(target);
        }
      }
    },
    [openTask, revocationNotice?.taskId, taskDetail?.task.id, tasks],
  );

  /**
   * 切换 V2-1 联调账号时，彻底同步清空上一账号的全部内存状态与 SSE 连接，再拉取新账号数据。
   */
  const switchSandboxActor = useCallback(
    (actorId: string) => {
      epochRef.current += 1;
      wipeAllWorkspaceMemory();
      setAuthError(null);
      const nextSession = authClient.switchSandboxActor(actorId);
      setAuthSession({ ...nextSession });
    },
    [authClient, wipeAllWorkspaceMemory],
  );

  /**
   * 同源 Cookie 沙箱登录（POST /v2/auth/login + 唯一 Idempotency-Key -> GET /v2/me）。
   */
  const loginWithCookie = useCallback(
    async (userId: string) => {
      epochRef.current += 1;
      wipeAllWorkspaceMemory();
      setAuthBusy(true);
      setAuthError(null);
      try {
        const nextSession = await authClient.loginWithCookie(userId);
        setAuthSession({ ...nextSession });
      } catch (err) {
        if (err instanceof ApiError) {
          setAuthError(err);
        } else {
          setAuthError(
            new ApiError({
              status: 0,
              code: 'NETWORK_ERROR',
              serverMessage: err instanceof Error ? err.message : '登录请求失败',
              userMessage: '登录请求未能连接到控制面服务。',
              guidance: '请检查本地后端服务是否已启动，或改用 OIDC 登录入口。',
              retryable: true,
              operationId: null,
            }),
          );
        }
      } finally {
        setAuthBusy(false);
      }
    },
    [authClient, wipeAllWorkspaceMemory],
  );

  /**
   * 同源 Cookie 登出：立即关闭 SSE、彻底清空内存与 DOM 任务状态，并调用 POST /v2/auth/logout。
   */
  const logout = useCallback(async () => {
    epochRef.current += 1;
    wipeAllWorkspaceMemory();
    setAuthBusy(true);
    setAuthError(null);
    try {
      const nextSession = await authClient.logout();
      setAuthSession({ ...nextSession });
    } catch (err) {
      setAuthSession({
        mode: 'cookie_session',
        actor: null,
        roles: [],
        capabilities: { ...EMPTY_CAPABILITIES },
        milestone: authSession.milestone || 'V2-1',
        serverTime: null,
        authenticated: false,
        loginUrl: OIDC_START_URL,
      });
      if (err instanceof ApiError) {
        setAuthError(err);
      }
    } finally {
      setAuthBusy(false);
    }
  }, [authClient, authSession.milestone, wipeAllWorkspaceMemory]);

  const refreshAll = useCallback(async () => {
    if (!authSession.authenticated || !authSession.actor) {
      const session = await authClient.resolveSession();
      setAuthSession(session);
      return;
    }
    const epoch = ++epochRef.current;
    setLoading(true);
    setGlobalError(null);
    const { firstTaskId } = await loadWorkspaceLists(epoch);
    if (epochRef.current !== epoch) return;

    const target = activeTaskIdRef.current ?? firstTaskId;
    if (target) {
      setActiveTaskId(target);
      const ok = await loadTaskAuthoritativeState(target, epoch);
      if (ok && epochRef.current === epoch) {
        setRevocationNotice(null);
        setNeedsAuthoritativeSync(false);
      }
    }
    if (epochRef.current === epoch) {
      setLoading(false);
    }
  }, [authClient, authSession.actor, authSession.authenticated, loadTaskAuthoritativeState, loadWorkspaceLists]);

  const reconnectSse = useCallback(() => {
    if (revocationNotice) {
      void refreshAll();
      return;
    }
    if (streamRef.current) {
      streamRef.current.reconnectNow();
    } else {
      void refreshAll();
    }
  }, [refreshAll, revocationNotice]);

  const dismissError = useCallback(() => {
    setGlobalError(null);
  }, []);

  const isConnectionLocked =
    sseState === 'reconnecting' ||
    sseState === 'disconnected' ||
    (sseState === 'connected' && needsAuthoritativeSync);

  const value: WorkspaceContextValue = {
    authSession,
    authReady,
    authBusy,
    authError,
    knownSandboxActors: authClient.getKnownSandboxActors(),
    activeView,
    activeTaskId,
    taskSubTab,
    loading,
    health,
    inbox,
    tasks,
    taskDetail,
    timeline,
    deliveries,
    deliveriesSummary,
    projectReadiness,
    sseState,
    sseMeta,
    isConnectionLocked,
    needsAuthoritativeSync,
    revocationNotice,
    globalError,
    setActiveView,
    setTaskSubTab,
    openTask,
    switchSandboxActor,
    loginWithCookie,
    logout,
    refreshAll,
    reconnectSse,
    dismissError,
  };

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) {
    throw new Error('useWorkspace must be used within WorkspaceProvider');
  }
  return ctx;
}

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import type { ApiError } from '../api/errors';
import {
  clearPostLoginReturnPath,
  consumePostLoginReturnPath,
  savePostLoginReturnPath,
} from '../api/oidcAuth';
import type { NavView, TaskSubTab } from '../api/types';
import { ControlledWriteClient } from '../api/writeClient';
import type { TaskQueryParams } from '../api/writeTypes';
import { useDirtyNavigationGuard } from './useDirtyNavigationGuard';
import { useTaskEventSubscription } from './useTaskEventSubscription';
import { useWorkspaceAuth } from './useWorkspaceAuth';
import { useWorkspaceData } from './useWorkspaceData';
import { useWorkspaceWriteActions } from './useWorkspaceWriteActions';
import {
  readInitialRoute,
  sanitizeArtifactsForMemory,
  type DirtyDraftGuard,
  type PendingNavIntent,
  type WorkspaceContextValue,
  type WorkspaceProviderProps,
} from './workspaceTypes';

export { sanitizeArtifactsForMemory };
export type { DirtyDraftGuard, PendingNavIntent, WorkspaceContextValue, WorkspaceProviderProps };

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({
  children,
  authClient: injectedAuthClient,
  apiClient: injectedApiClient,
  writeClient: injectedWriteClient,
  createEventStream,
  initialView,
  initialTaskId,
  sseRetryBaseMs,
}: WorkspaceProviderProps) {
  const initialRoute = useMemo(() => readInitialRoute(), []);
  const authClient = useMemo(
    () => injectedAuthClient ?? new DefaultAuthClient({ defaultSandboxActorId: initialRoute.actorId }),
    [injectedAuthClient, initialRoute.actorId],
  );
  const apiClient = useMemo(() => injectedApiClient ?? new ReadOnlyApiClient({ authClient }), [injectedApiClient, authClient]);
  const writeClient = useMemo(() => injectedWriteClient ?? new ControlledWriteClient({ authClient }), [injectedWriteClient, authClient]);

  const [activeView, setActiveViewState] = useState<NavView>(initialView ?? initialRoute.view);
  const [activeTaskId, setActiveTaskId] = useState<string | null>(initialTaskId !== undefined ? initialTaskId : initialRoute.taskId);
  const [viewingRevisionId, setViewingRevisionId] = useState<string | null>(null);
  const [editingDraftTaskId, setEditingDraftTaskId] = useState<string | null>(null);
  const [taskSubTab, setTaskSubTab] = useState<TaskSubTab>('overview');

  const navGuard = useDirtyNavigationGuard();
  const epochRef = useRef(0);
  const activeTaskIdRef = useRef<string | null>(activeTaskId);
  activeTaskIdRef.current = activeTaskId;
  const viewingRevisionIdRef = useRef<string | null>(viewingRevisionId);
  viewingRevisionIdRef.current = viewingRevisionId;

  const resetSseRef = useRef<(next?: 'idle' | 'revoked') => void>(() => undefined);
  const refreshAllRef = useRef<() => Promise<void>>(async () => undefined);
  const handleRevokedRef = useRef<
    (taskId: string, code: string, message: string, source: 'sse' | 'http_403') => void
  >(() => undefined);

  const dispatchRevoked = useCallback(
    (taskId: string, code: string, message: string, source: 'sse' | 'http_403') =>
      handleRevokedRef.current(taskId, code, message, source),
    [],
  );

  const data = useWorkspaceData({
    apiClient,
    epochRef,
    viewingRevisionIdRef,
    onRevoked: dispatchRevoked,
  });
  const {
    wipeData, maskRevokedTaskData, loadWorkspaceLists, loadTaskAuthoritativeState,
    loadAcceptanceAndRetention, setLoading, setGlobalError, setTaskDetail, setExecution,
    setTestReports, setReviews, setAcceptanceWorkspace, setTaskRetention, setTimeline,
    setRevocationNotice, setTaskQueryState, taskQueryRef,
  } = data;

  const { clearDirtyGuard, guardNavigation } = navGuard;
  const wipeAllWorkspaceMemory = useCallback(() => {
    resetSseRef.current('idle');
    wipeData();
    setActiveTaskId(null);
    setViewingRevisionId(null);
    setEditingDraftTaskId(null);
    clearDirtyGuard();
  }, [clearDirtyGuard, wipeData]);

  const auth = useWorkspaceAuth({ authClient, epochRef, wipeAllWorkspaceMemory });
  const { markUnauthenticated, revalidateSession } = auth;

  const subscribedTaskId =
    auth.authReady && auth.authSession.authenticated && auth.authSession.actor && activeTaskId
      ? activeTaskId
      : null;

  const initialLastSeq =
    data.timeline.length > 0 && data.taskDetail?.task.id === subscribedTaskId
      ? String(data.timeline[data.timeline.length - 1]!.task_sequence)
      : null;

  const dispatchRefreshAll = useCallback(() => refreshAllRef.current(), []);
  const sse = useTaskEventSubscription({
    subscribedTaskId,
    actorId: auth.authSession.actor?.id ?? null,
    revocationNotice: data.revocationNotice,
    initialLastSeq,
    authClient,
    epochRef,
    sseRetryBaseMs,
    createEventStream,
    loadTaskAuthoritativeState,
    loadWorkspaceLists,
    loadAcceptanceAndRetention,
    onAppendTimelineEvent: setTimeline,
    onRevoked: dispatchRevoked,
    onRefreshAll: dispatchRefreshAll,
  });
  const { resetSseState, closeActiveStream, setNeedsAuthoritativeSync } = sse;
  resetSseRef.current = resetSseState;

  const clearSensitiveTaskStateAndRevoke = useCallback(
    (taskId: string, code: string, message: string, source: 'sse' | 'http_403') => {
      epochRef.current += 1;
      resetSseState('revoked');
      maskRevokedTaskData(taskId, code, message, source);
    },
    [maskRevokedTaskData, resetSseState],
  );
  handleRevokedRef.current = clearSensitiveTaskStateAndRevoke;

  const isConnectionLockedRef = useRef(sse.isConnectionLocked);
  isConnectionLockedRef.current = sse.isConnectionLocked;
  const revocationNoticeRef = useRef(data.revocationNotice);
  revocationNoticeRef.current = data.revocationNotice;

  useEffect(() => {
    writeClient.setGuardStateProvider(() => ({
      isConnectionLocked: isConnectionLockedRef.current,
      isRevoked: Boolean(revocationNoticeRef.current),
    }));
  }, [writeClient]);

  useEffect(() => {
    const onApiErr = (err: ApiError, context: { path: string; taskId?: string }) => {
      if (err.isForbidden && err.triggersTaskIsolation) {
        clearSensitiveTaskStateAndRevoke(
          context.taskId ?? activeTaskIdRef.current ?? 'UNKNOWN',
          err.code,
          err.userMessage,
          'http_403',
        );
        return;
      }
      if (err.isForbidden && (err.code === 'ROLE_FORBIDDEN' || err.code === 'QUARANTINE_OWNER_FORBIDDEN')) {
        setGlobalError(err);
        return;
      }
      if (err.isUnauthorized) {
        markUnauthenticated(err);
        return;
      }
      if (!err.isVersionConflict && err.status !== 403 && err.status !== 422 && err.status !== 428) {
        setGlobalError(err);
      }
    };
    apiClient.setHooks({ onError: onApiErr });
    writeClient.setHooks({
      onError: (err, ctx) => {
        if (err.isUnauthorized || (err.isForbidden && err.triggersTaskIsolation)) {
          onApiErr(err, ctx);
        }
      },
    });
  }, [apiClient, writeClient, clearSensitiveTaskStateAndRevoke, markUnauthenticated, setGlobalError]);

  const writeActions = useWorkspaceWriteActions({
    writeClient,
    epochRef,
    loadWorkspaceLists,
    loadTaskAuthoritativeState,
    loadAcceptanceAndRetention,
  });
  const { clearWriteFeedback } = writeActions;

  useEffect(() => {
    if (!auth.authReady) return;
    if (!auth.authSession.authenticated || !auth.authSession.actor) {
      if (!auth.explicitLogout) {
        savePostLoginReturnPath();
      }
      wipeAllWorkspaceMemory();
      return;
    }
    const epoch = ++epochRef.current;
    setLoading(true);
    setGlobalError(null);
    void (async () => {
      const { firstTaskId } = await loadWorkspaceLists(epoch);
      if (epochRef.current !== epoch) return;
      const urlRoute = readInitialRoute();
      let targetTaskId = activeTaskIdRef.current ?? urlRoute.taskId;
      if (urlRoute.taskId) {
        clearPostLoginReturnPath();
      } else if (!targetTaskId) {
        const restored = consumePostLoginReturnPath();
        if (restored) {
          setActiveViewState(restored.view);
          if (restored.taskId) {
            targetTaskId = restored.taskId;
            setActiveTaskId(restored.taskId);
          }
          if (typeof window !== 'undefined' && typeof window.history?.replaceState === 'function') {
            try {
              window.history.replaceState(null, '', restored.path);
            } catch {
              // ignore restricted history environments
            }
          }
        }
      }
      targetTaskId = targetTaskId ?? firstTaskId;
      if (targetTaskId && !activeTaskIdRef.current) setActiveTaskId(targetTaskId);
      if (targetTaskId) await loadTaskAuthoritativeState(targetTaskId, epoch);
      if (epochRef.current === epoch) setLoading(false);
    })();
  }, [auth.authReady, auth.authSession.authenticated, auth.authSession.actor?.id, loadWorkspaceLists, loadTaskAuthoritativeState, setGlobalError, setLoading, wipeAllWorkspaceMemory]);

  const openTaskDirect = useCallback(
    (taskId: string, tab: TaskSubTab = 'overview', options?: { preserveNotice?: boolean }) => {
      const epoch = ++epochRef.current;
      closeActiveStream();
      setActiveTaskId(taskId);
      setViewingRevisionId(null);
      setTaskSubTab(tab);
      setActiveViewState('task');
      setTaskDetail(null);
      setExecution(null);
      setTestReports(null);
      setReviews([]);
      setAcceptanceWorkspace(null);
      setTaskRetention(null);
      setTimeline([]);
      setRevocationNotice(null);
      setGlobalError(null);
      setNeedsAuthoritativeSync(false);
      if (!options?.preserveNotice) clearWriteFeedback();
      setLoading(true);
      void (async () => {
        await loadTaskAuthoritativeState(taskId, epoch, null);
        if (epochRef.current === epoch) setLoading(false);
      })();
    },
    [clearWriteFeedback, closeActiveStream, loadTaskAuthoritativeState, setAcceptanceWorkspace, setExecution, setGlobalError, setLoading, setNeedsAuthoritativeSync, setReviews, setRevocationNotice, setTaskDetail, setTaskRetention, setTestReports, setTimeline],
  );

  const openTask = useCallback(
    (taskId: string, tab: TaskSubTab = 'overview', options?: { preserveNotice?: boolean }) =>
      guardNavigation(() => openTaskDirect(taskId, tab, options)),
    [guardNavigation, openTaskDirect],
  );

  const openTaskComposer = useCallback(
    (draftTaskId: string | null = null) =>
      guardNavigation(() => {
        clearWriteFeedback();
        setEditingDraftTaskId(draftTaskId);
        setActiveViewState('create');
      }),
    [clearWriteFeedback, guardNavigation],
  );

  const setActiveView = useCallback(
    (view: NavView) =>
      guardNavigation(() => {
        clearWriteFeedback();
        setActiveViewState(view);
        if (view === 'task') {
          const target = activeTaskIdRef.current ?? data.tasks[0]?.id ?? null;
          if (target && data.taskDetail?.task.id !== target && data.revocationNotice?.taskId !== target) {
            openTaskDirect(target);
          }
        }
      }),
    [clearWriteFeedback, data.revocationNotice?.taskId, data.taskDetail?.task.id, data.tasks, guardNavigation, openTaskDirect],
  );

  const setTaskQuery = useCallback(
    (patch: Partial<TaskQueryParams>) => {
      const next: TaskQueryParams = { ...taskQueryRef.current, ...patch };
      setTaskQueryState(next);
      taskQueryRef.current = next;
      if (auth.authSession.authenticated && auth.authSession.actor) {
        void loadWorkspaceLists(epochRef.current, next);
      }
    },
    [auth.authSession.actor, auth.authSession.authenticated, loadWorkspaceLists, setTaskQueryState, taskQueryRef],
  );

  const selectRevision = useCallback(
    async (revisionId: string | null) => {
      const taskId = activeTaskIdRef.current;
      if (!taskId) return;
      setViewingRevisionId(revisionId);
      viewingRevisionIdRef.current = revisionId;
      clearWriteFeedback();
      await loadTaskAuthoritativeState(taskId, epochRef.current, revisionId);
    },
    [clearWriteFeedback, loadTaskAuthoritativeState],
  );

  const refreshAll = useCallback(async () => {
    if (!auth.authSession.authenticated || !auth.authSession.actor) {
      await revalidateSession();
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
    if (epochRef.current === epoch) setLoading(false);
  }, [auth.authSession.actor, auth.authSession.authenticated, loadTaskAuthoritativeState, loadWorkspaceLists, revalidateSession, setGlobalError, setLoading, setNeedsAuthoritativeSync, setRevocationNotice]);
  refreshAllRef.current = refreshAll;

  const refreshActiveTask = useCallback(async () => {
    const target = activeTaskIdRef.current;
    if (!target) return;
    clearWriteFeedback();
    const epoch = epochRef.current;
    await Promise.all([loadTaskAuthoritativeState(target, epoch), loadWorkspaceLists(epoch)]);
  }, [clearWriteFeedback, loadTaskAuthoritativeState, loadWorkspaceLists]);

  const dismissError = useCallback(() => setGlobalError(null), [setGlobalError]);

  const value: WorkspaceContextValue = {
    authSession: auth.authSession, authReady: auth.authReady, authBusy: auth.authBusy, authError: auth.authError,
    oidcCallbackError: auth.oidcCallbackError,
    knownSandboxActors: authClient.getKnownSandboxActors(), activeView, activeTaskId, viewingRevisionId,
    editingDraftTaskId, taskSubTab, loading: data.loading, health: data.health, inbox: data.inbox,
    tasks: data.tasks, taskQuery: data.taskQuery, taskPagination: data.taskPagination,
    taskDetail: data.taskDetail, execution: data.execution, testReports: data.testReports,
    reviews: data.reviews, acceptanceWorkspace: data.acceptanceWorkspace, taskRetention: data.taskRetention,
    timeline: data.timeline, deliveries: data.deliveries, deliveriesSummary: data.deliveriesSummary,
    projects: data.projects, selectedProjectId: data.selectedProjectId, selectProject: data.selectProject,
    projectReadiness: data.projectReadiness, sseState: sse.sseState, sseMeta: sse.sseMeta,
    isConnectionLocked: sse.isConnectionLocked, needsAuthoritativeSync: sse.needsAuthoritativeSync,
    revocationNotice: data.revocationNotice, globalError: data.globalError,
    pendingNavIntent: navGuard.pendingNavIntent, apiClient, writeActions, setActiveView,
    setTaskSubTab, setTaskQuery, openTask, openTaskComposer, selectRevision,
    registerDirtyGuard: navGuard.registerDirtyGuard, confirmLeaveWithSave: navGuard.confirmLeaveWithSave,
    confirmLeaveDiscard: navGuard.confirmLeaveDiscard, cancelLeaveDialog: navGuard.cancelLeaveDialog,
    switchSandboxActor: auth.switchSandboxActor, loginWithCookie: auth.loginWithCookie,
    logout: auth.logout, refreshAll, refreshActiveTask, reconnectSse: sse.reconnectSse, dismissError,
  };

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error('useWorkspace must be used within WorkspaceProvider');
  return ctx;
}

import { useCallback, useRef, useState, type MutableRefObject } from 'react';
import type { ReadOnlyApiClient } from '../api/client';
import { ApiError } from '../api/errors';
import type {
  DeliveriesResponse,
  DeliveriesSummary,
  HealthResponse,
  InboxItem,
  Pagination,
  ProjectReadinessResponse,
  RevocationNotice,
  TaskDetailResponse,
  TaskListItem,
  TimelineEvent,
} from '../api/types';
import type { ExecutionView, ReviewRecord, TaskTestReportsResponse } from '../api/wave2Types';
import type { TaskQueryParams } from '../api/writeTypes';
import { sanitizeArtifactsForMemory } from './workspaceTypes';

const DEFAULT_TASK_QUERY: TaskQueryParams = { page: 1, page_size: 20 };
const DEFAULT_PAGINATION: Pagination = { page: 1, page_size: 20, total: 0 };

export interface UseWorkspaceDataParams {
  apiClient: ReadOnlyApiClient;
  epochRef: MutableRefObject<number>;
  viewingRevisionIdRef: MutableRefObject<string | null>;
  onRevoked: (taskId: string, code: string, message: string, source: 'sse' | 'http_403') => void;
}

export function useWorkspaceData({
  apiClient,
  epochRef,
  viewingRevisionIdRef,
  onRevoked,
}: UseWorkspaceDataParams) {
  const [loading, setLoading] = useState(false);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [inbox, setInbox] = useState<InboxItem[]>([]);
  const [tasks, setTasks] = useState<TaskListItem[]>([]);
  const [taskQuery, setTaskQueryState] = useState<TaskQueryParams>(DEFAULT_TASK_QUERY);
  const [taskPagination, setTaskPagination] = useState<Pagination>(DEFAULT_PAGINATION);
  const [taskDetail, setTaskDetail] = useState<TaskDetailResponse | null>(null);
  const [execution, setExecution] = useState<ExecutionView | null>(null);
  const [testReports, setTestReports] = useState<TaskTestReportsResponse | null>(null);
  const [reviews, setReviews] = useState<ReviewRecord[]>([]);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [deliveries, setDeliveries] = useState<DeliveriesResponse['repositories']>([]);
  const [deliveriesSummary, setDeliveriesSummary] = useState<DeliveriesSummary | null>(null);
  const [projectReadiness, setProjectReadiness] = useState<ProjectReadinessResponse | null>(null);
  const [revocationNotice, setRevocationNotice] = useState<RevocationNotice | null>(null);
  const [globalError, setGlobalError] = useState<ApiError | null>(null);

  const taskQueryRef = useRef<TaskQueryParams>(taskQuery);
  taskQueryRef.current = taskQuery;

  const loadWorkspaceLists = useCallback(
    async (epoch: number, overrideQuery?: TaskQueryParams) => {
      const q = overrideQuery ?? taskQueryRef.current;
      const [tasksRes, inboxRes, deliveriesRes, readinessRes, healthRes] = await Promise.allSettled([
        apiClient.getTasks(q),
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
        setTaskPagination(
          tasksRes.value.pagination ?? {
            page: q.page ?? 1,
            page_size: q.page_size ?? 20,
            total: tasksRes.value.tasks.length,
          },
        );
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
      if (readinessRes.status === 'fulfilled') setProjectReadiness(readinessRes.value);
      if (healthRes.status === 'fulfilled') setHealth(healthRes.value);
      return { firstTaskId, ok: anySuccess };
    },
    [apiClient, epochRef],
  );

  const loadTaskAuthoritativeState = useCallback(
    async (taskId: string, epoch: number, revisionId?: string | null): Promise<boolean> => {
      const targetRev = revisionId !== undefined ? revisionId : viewingRevisionIdRef.current;
      try {
        const [detailRes, timelineRes] = await Promise.all([
          apiClient.getTaskDetail(taskId, targetRev ? { revisionId: targetRev } : undefined),
          apiClient.getTaskTimeline(taskId),
        ]);
        if (epochRef.current !== epoch) return false;
        setTaskDetail({
          ...detailRes,
          artifacts: sanitizeArtifactsForMemory(detailRes.artifacts),
        });
        setTimeline(timelineRes.events);
        setRevocationNotice((prev) => (prev?.taskId === taskId ? null : prev));
        setGlobalError(null);

        // Wave 2 扩展只读接口：历史版本严禁拉取当前版报告/执行面；仅当当前版携带 Wave 2 信号时按需拉取
        const hasWave2Signals =
          !detailRes.is_viewing_history &&
          Boolean(
            detailRes.handover ||
              detailRes.execution_control ||
              detailRes.available_actions?.some((a) =>
                ['TEST_REPORTS', 'REVIEWS', 'HANDOVER', 'DELIVERY_PREFLIGHT', 'RETRY', 'GRANT_WRITE'].includes(a),
              ),
          );
        if (hasWave2Signals) {
          void Promise.allSettled([
            apiClient.getTaskExecution(taskId),
            apiClient.getTaskTestReports(taskId),
            apiClient.getTaskReviews(taskId),
          ]).then(([execRes, reportsRes, reviewsRes]) => {
            if (epochRef.current !== epoch) return;
            setExecution(execRes.status === 'fulfilled' ? execRes.value : null);
            setTestReports(reportsRes.status === 'fulfilled' ? reportsRes.value : null);
            setReviews(reviewsRes.status === 'fulfilled' ? reviewsRes.value : []);
          });
        } else {
          setExecution(null);
          setTestReports(null);
          setReviews([]);
        }
        return true;
      } catch (err) {
        if (epochRef.current !== epoch) return false;
        if (err instanceof ApiError && err.isForbidden) {
          onRevoked(taskId, err.code, err.userMessage, 'http_403');
        }
        return false;
      }
    },
    [apiClient, epochRef, onRevoked, viewingRevisionIdRef],
  );

  const wipeData = useCallback(() => {
    setTaskDetail(null);
    setExecution(null);
    setTestReports(null);
    setReviews([]);
    setTimeline([]);
    setInbox([]);
    setTasks([]);
    setTaskPagination(DEFAULT_PAGINATION);
    setDeliveries([]);
    setDeliveriesSummary(null);
    setProjectReadiness(null);
    setRevocationNotice(null);
    setGlobalError(null);
  }, []);

  const maskRevokedTaskData = useCallback(
    (taskId: string, code: string, message: string, source: 'sse' | 'http_403') => {
      setTaskDetail((prev) => (prev && prev.task.id === taskId ? null : prev));
      setExecution(null);
      setTestReports(null);
      setReviews([]);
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
      setRevocationNotice({
        taskId,
        code,
        message,
        source,
        occurredAt: new Date().toLocaleTimeString('zh-CN', { hour12: false }),
      });
    },
    [],
  );

  return {
    loading,
    setLoading,
    health,
    inbox,
    tasks,
    taskQuery,
    taskQueryRef,
    setTaskQueryState,
    taskPagination,
    taskDetail,
    setTaskDetail,
    execution,
    setExecution,
    testReports,
    setTestReports,
    reviews,
    setReviews,
    timeline,
    setTimeline,
    deliveries,
    deliveriesSummary,
    projectReadiness,
    revocationNotice,
    setRevocationNotice,
    globalError,
    setGlobalError,
    loadWorkspaceLists,
    loadTaskAuthoritativeState,
    wipeData,
    maskRevokedTaskData,
  };
}

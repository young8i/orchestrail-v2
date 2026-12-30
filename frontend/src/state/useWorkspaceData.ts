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
  ProjectSummary,
  RevocationNotice,
  TaskDetailResponse,
  TaskListItem,
  TimelineEvent,
} from '../api/types';
import type { ExecutionView, ReviewRecord, TaskTestReportsResponse } from '../api/wave2Types';
import type { AcceptanceWorkspaceResponse, TaskRetentionResponse } from '../api/wave3Types';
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
  const [acceptanceWorkspace, setAcceptanceWorkspace] =
    useState<AcceptanceWorkspaceResponse | null>(null);
  const [taskRetention, setTaskRetention] = useState<TaskRetentionResponse | null>(null);
  const [timeline, setTimeline] = useState<TimelineEvent[]>([]);
  const [deliveries, setDeliveries] = useState<DeliveriesResponse['repositories']>([]);
  const [deliveriesSummary, setDeliveriesSummary] = useState<DeliveriesSummary | null>(null);
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>('');
  const [projectReadiness, setProjectReadiness] = useState<ProjectReadinessResponse | null>(null);
  const [revocationNotice, setRevocationNotice] = useState<RevocationNotice | null>(null);
  const [globalError, setGlobalError] = useState<ApiError | null>(null);

  const taskQueryRef = useRef<TaskQueryParams>(taskQuery);
  taskQueryRef.current = taskQuery;
  const taskDetailRef = useRef<TaskDetailResponse | null>(taskDetail);
  taskDetailRef.current = taskDetail;
  const selectedProjectIdRef = useRef<string>(selectedProjectId);
  selectedProjectIdRef.current = selectedProjectId;

  const projectsUnsupportedRef = useRef(false);

  const loadWorkspaceLists = useCallback(
    async (epoch: number, overrideQuery?: TaskQueryParams) => {
      const q = overrideQuery ?? taskQueryRef.current;
      const [tasksRes, inboxRes, deliveriesRes, healthRes] = await Promise.allSettled([
        apiClient.getTasks(q),
        apiClient.getInbox(),
        apiClient.getDeliveries(),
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
      const healthData = healthRes.status === 'fulfilled' ? healthRes.value : null;
      if (healthData) setHealth(healthData);

      const supportsProjectsEndpoint =
        typeof apiClient.getProjects === 'function' &&
        !projectsUnsupportedRef.current &&
        Boolean(
          healthData &&
            ('default_project_id' in healthData || 'workspace_scope_summary' in healthData),
        );

      let projectsPayload = null;
      if (supportsProjectsEndpoint) {
        try {
          projectsPayload = await apiClient.getProjects();
          if (projectsPayload === null) projectsUnsupportedRef.current = true;
        } catch { projectsPayload = null; }
      }
      if (epochRef.current !== epoch) return { firstTaskId, ok: anySuccess };

      const projectItems = projectsPayload?.items ?? [];
      if (projectItems.length > 0) setProjects(projectItems);

      const cur = selectedProjectIdRef.current;
      const targetProjectId =
        (cur && projectItems.some((p) => p.project_id === cur) ? cur : null) ??
        projectsPayload?.default_project_id ??
        projectItems[0]?.project_id ??
        (cur || healthData?.default_project_id || 'mall-core');
      selectedProjectIdRef.current = targetProjectId;
      setSelectedProjectId(targetProjectId);

      try {
        const r = await apiClient.getProjectReadiness(targetProjectId);
        if (epochRef.current === epoch) {
          setProjectReadiness(r);
          if (projectItems.length === 0) {
            setProjects([{
              project_id: r.project_id, name: r.name, readiness_status: r.readiness_status,
              repo_topology: r.repo_topology ?? (r.repositories.length === 1 ? 'SINGLE_REPO' : 'MULTI_REPO'),
              repo_count: r.repositories.length, default_delivery_mode: r.default_delivery_mode ?? 'SIMULATION',
              real_delivery_allowed: r.real_delivery_allowed, preview_mode: r.preview_mode,
              transport_policy: r.transport_policy, policy_version: r.policy_version,
            }]);
          }
        }
      } catch { /* 兼容局部无项目就绪度权限场景 */ }

      return { firstTaskId, ok: anySuccess };
    },
    [apiClient, epochRef],
  );

  const selectProject = useCallback(
    async (projectId: string) => {
      const nextId = projectId.trim();
      if (!nextId) return;
      selectedProjectIdRef.current = nextId;
      setSelectedProjectId(nextId);
      const epoch = epochRef.current;
      try {
        const readiness = await apiClient.getProjectReadiness(nextId);
        if (epochRef.current === epoch && selectedProjectIdRef.current === nextId) {
          setProjectReadiness(readiness);
        }
      } catch {
        // 忽略切换期间读错误，交由全局 error hook 提示
      }
    },
    [apiClient, epochRef],
  );

  const loadAcceptanceAndRetention = useCallback(
    async (taskId: string, epoch: number): Promise<void> => {
      const cur = taskDetailRef.current;
      const hasKnownDetail = Boolean(cur && cur.task.id === taskId);
      const isClosed = Boolean(
        hasKnownDetail && cur!.task.closure_state && cur!.task.closure_state !== 'OPEN',
      );
      const canProbeAcceptance =
        !hasKnownDetail ||
        (!isClosed &&
          (cur!.open_decisions.some((d) => d.decision_type === 'ACCEPTANCE_DECIDE') ||
            cur!.task.delivery_status === 'ALL_VERIFIED' ||
            cur!.task.stage_label.includes('待用户验收') ||
            (cur!.available_actions ?? []).includes('ACCEPTANCE_WORKSPACE')));
      const [accRes, retRes] = await Promise.allSettled([
        canProbeAcceptance ? apiClient.getAcceptanceWorkspace(taskId) : Promise.resolve(null),
        apiClient.getTaskRetention(taskId),
      ]);
      if (epochRef.current !== epoch) return;
      setAcceptanceWorkspace(accRes.status === 'fulfilled' ? accRes.value : null);
      setTaskRetention(retRes.status === 'fulfilled' ? retRes.value : null);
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
        const nextDetail: TaskDetailResponse = {
          ...detailRes,
          artifacts: sanitizeArtifactsForMemory(detailRes.artifacts),
        };
        taskDetailRef.current = nextDetail;
        setTaskDetail(nextDetail);
        setTimeline(timelineRes.events);
        setRevocationNotice((prev) => (prev?.taskId === taskId ? null : prev));
        setGlobalError(null);

        const actions = detailRes.available_actions ?? [];
        const hasAiSignals =
          detailRes.runs.some((r) => Boolean(r.executor_mode || r.model_id)) ||
          (detailRes.plan_versions ?? []).some((p) => Boolean(p.executor_mode || p.model_id)) ||
          actions.includes('AI_EXECUTION');
        const hasWave2Signals =
          !detailRes.is_viewing_history &&
          Boolean(
            detailRes.handover ||
              detailRes.execution_control ||
              hasAiSignals ||
              actions.some((a) =>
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

        // Wave 3A：按需拉取三合一验收工作区与 90d/365d 留存信息（仅在明确具备 V2-3 信号时调用，避免向 V2-1/V2-2 或已结案任务发出无效探测）
        const isClosedTask = Boolean(
          detailRes.task.closure_state && detailRes.task.closure_state !== 'OPEN',
        );
        const hasAcceptanceSignals =
          !detailRes.is_viewing_history &&
          !isClosedTask &&
          (detailRes.open_decisions.some((d) => d.decision_type === 'ACCEPTANCE_DECIDE') ||
            detailRes.task.delivery_status === 'ALL_VERIFIED' ||
            detailRes.task.stage_label.includes('待用户验收') ||
            actions.includes('ACCEPTANCE_WORKSPACE'));
        const hasRetentionSignals =
          !detailRes.is_viewing_history &&
          Boolean(
            isClosedTask ||
              actions.includes('RETENTION') ||
              actions.includes('REOPEN'),
          );

        if (hasAcceptanceSignals || hasRetentionSignals) {
          void Promise.allSettled([
            hasAcceptanceSignals ? apiClient.getAcceptanceWorkspace(taskId) : Promise.resolve(null),
            hasRetentionSignals ? apiClient.getTaskRetention(taskId) : Promise.resolve(null),
          ]).then(([accRes, retRes]) => {
            if (epochRef.current !== epoch) return;
            setAcceptanceWorkspace(accRes.status === 'fulfilled' ? accRes.value : null);
            setTaskRetention(retRes.status === 'fulfilled' ? retRes.value : null);
          });
        } else {
          setAcceptanceWorkspace(null);
          setTaskRetention(null);
        }
        return true;
      } catch (err) {
        if (epochRef.current !== epoch) return false;
        if (err instanceof ApiError && err.triggersTaskIsolation) {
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
    setAcceptanceWorkspace(null);
    setTaskRetention(null);
    setTimeline([]);
    setInbox([]);
    setTasks([]);
    setTaskPagination(DEFAULT_PAGINATION);
    setDeliveries([]);
    setDeliveriesSummary(null);
    setProjects([]);
    projectsUnsupportedRef.current = false;
    selectedProjectIdRef.current = '';
    setSelectedProjectId('');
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
      setAcceptanceWorkspace(null);
      setTaskRetention(null);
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
    acceptanceWorkspace,
    setAcceptanceWorkspace,
    taskRetention,
    setTaskRetention,
    timeline,
    setTimeline,
    deliveries,
    deliveriesSummary,
    projects,
    selectedProjectId,
    selectProject,
    projectReadiness,
    revocationNotice,
    setRevocationNotice,
    globalError,
    setGlobalError,
    loadWorkspaceLists,
    loadTaskAuthoritativeState,
    loadAcceptanceAndRetention,
    wipeData,
    maskRevokedTaskData,
  };
}

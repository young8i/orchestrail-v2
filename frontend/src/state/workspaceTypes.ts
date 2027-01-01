import type { ReactNode } from 'react';
import type { AuthClient } from '../api/authClient';
import type { ReadOnlyApiClient } from '../api/client';
import type { ApiError } from '../api/errors';
import type {
  DrainExecutionNodeRequest,
  DrainExecutionNodeResponse,
} from '../api/executionNodeTypes';
import type { OidcCallbackError } from '../api/oidcAuth';
import type { OnboardingWriteActions } from '../api/projectOnboardingTypes';
import type {
  ArtifactItem,
  AuthSession,
  DeliveriesResponse,
  DeliveriesSummary,
  HealthResponse,
  InboxItem,
  NavView,
  Pagination,
  ProjectReadinessResponse,
  ProjectSummary,
  RevocationNotice,
  SseConnectionState,
  TaskDetailResponse,
  TaskListItem,
  TaskSubTab,
  TimelineEvent,
} from '../api/types';
import type {
  CreateImpactRequest,
  DeliveryPreflightResponse,
  ExecutionView,
  HandoverRequestBody,
  HandoverRequestResponse,
  HandoverReturnBody,
  HandoverReturnResponse,
  RepoWriteGrantsRequest,
  ReviewRecord,
  SafeStopVerifyRequest,
  SafeStopVerifyResponse,
  SimulateDeliveryRequest,
  SimulateDeliveryResponse,
  StepResult,
  SubmitReviewObjectionsRequest,
  SubmitReviewObjectionsResponse,
  TaskOperationRequest,
  TaskOperationResponse,
  TaskTestReportsResponse,
  VerifyQuarantineCopyRequest,
  VerifyQuarantineCopyResponse,
} from '../api/wave2Types';
import type {
  AcceptanceWorkspaceResponse,
  RealDeliveryExecuteRequest,
  RealDeliveryExecuteResponse,
  ReconcileRepoRequest,
  ReconcileRepoResponse,
  RefreshMergeStatusRequest,
  RefreshMergeStatusResponse,
  ReopenTaskRequest,
  ReopenTaskResponse,
  RestartAcceptanceServiceRequest,
  RestartAcceptanceServiceResponse,
  StopDeliveryRequest,
  StopDeliveryResponse,
  TaskRetentionResponse,
  TerminatePartialDeliveryRequest,
  TerminatePartialDeliveryResponse,
} from '../api/wave3Types';
import type { ControlledWriteClient } from '../api/writeClient';
import type {
  AdmissionResumeResponse,
  BudgetOverrideRequest,
  CreateTaskDraftRequest,
  CreateTaskDraftResponse,
  DuplicateSourceMatch,
  EmergencyHaltRequest,
  ExternalSourceInput,
  GovernedResponse,
  NextRevisionDraftRequest,
  NextRevisionDraftResponse,
  ResolveDecisionRequest,
  ResolveDecisionResponse,
  StepsSupplementRequest,
  StepsSupplementResponse,
  SubmitRevisionRequest,
  SubmitRevisionResponse,
  TaskQueryParams,
  UpdatePlanTestcasesRequest,
  UpdatePlanTestcasesResponse,
  UpdatePolicyPackRequest,
  UpdateTaskDraftRequest,
  UpdateTaskDraftResponse,
} from '../api/writeTypes';
import type { SseStatusMeta, TaskEventStream } from '../sse/taskEventStream';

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

export function readInitialRoute(): {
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
  const validViews: NavView[] = ['workbench', 'create', 'task', 'delivery', 'project', 'admin'];
  const view: NavView =
    viewParam && validViews.includes(viewParam as NavView)
      ? (viewParam as NavView)
      : taskParam
        ? 'task'
        : 'workbench';
  return { view, taskId: taskParam, actorId: actorParam };
}

export interface DirtyDraftGuard {
  isDirty: boolean;
  label: string;
  hideSaveAction?: boolean;
  onSaveAndLeave: () => Promise<boolean>;
  onDiscard?: () => void;
}

export interface PendingNavIntent {
  label: string;
  hideSaveAction?: boolean;
  execute: () => void;
}

export interface WriteFeedbackNotice {
  tone: 'ok' | 'info' | 'warn';
  title: string;
  detail?: string;
}

export interface WorkspaceWriteActions extends OnboardingWriteActions {
  writeBusy: boolean;
  writeError: ApiError | null;
  writeNotice: WriteFeedbackNotice | null;
  clearWriteFeedback: () => void;
  createTaskDraft: (body: CreateTaskDraftRequest) => Promise<CreateTaskDraftResponse>;
  updateTaskDraft: (
    taskId: string,
    body: UpdateTaskDraftRequest,
  ) => Promise<UpdateTaskDraftResponse>;
  checkDuplicateSources: (
    taskId: string,
    source: ExternalSourceInput,
  ) => Promise<DuplicateSourceMatch[]>;
  submitRevision: (
    taskId: string,
    body: SubmitRevisionRequest,
  ) => Promise<SubmitRevisionResponse>;
  saveNextRevisionDraft: (
    taskId: string,
    body: NextRevisionDraftRequest,
  ) => Promise<NextRevisionDraftResponse>;
  resumeAdmission: (
    taskId: string,
    expectedStateVersion: number,
  ) => Promise<AdmissionResumeResponse>;
  updatePlanTestcases: (
    taskId: string,
    planId: string,
    body: UpdatePlanTestcasesRequest,
  ) => Promise<UpdatePlanTestcasesResponse>;
  submitStepsSupplement: (
    taskId: string,
    planId: string,
    body: StepsSupplementRequest,
  ) => Promise<StepsSupplementResponse>;
  resolveDecision: (
    decisionId: string,
    body: ResolveDecisionRequest,
    taskId?: string,
  ) => Promise<ResolveDecisionResponse>;
  updateProjectPolicyPack: (
    projectId: string,
    body: UpdatePolicyPackRequest,
  ) => Promise<GovernedResponse>;
  submitEmergencyHalt: (body: EmergencyHaltRequest) => Promise<GovernedResponse>;
  submitBudgetOverride: (body: BudgetOverrideRequest) => Promise<GovernedResponse>;
  requestHandover: (
    taskId: string,
    body: HandoverRequestBody,
  ) => Promise<HandoverRequestResponse>;
  returnHandover: (
    taskId: string,
    body: HandoverReturnBody,
  ) => Promise<HandoverReturnResponse>;
  submitTaskOperation: (
    taskId: string,
    body: TaskOperationRequest,
  ) => Promise<TaskOperationResponse>;
  verifyOpsSafeStop: (
    taskId: string,
    runId: string,
    body: SafeStopVerifyRequest,
  ) => Promise<SafeStopVerifyResponse>;
  submitReviewObjections: (
    taskId: string,
    reviewId: string,
    body: SubmitReviewObjectionsRequest,
  ) => Promise<SubmitReviewObjectionsResponse>;
  grantRepoWriteAccess: (
    taskId: string,
    body: RepoWriteGrantsRequest,
  ) => Promise<StepResult>;
  submitTaskImpact: (
    taskId: string,
    body: CreateImpactRequest,
  ) => Promise<StepResult>;
  runDeliveryPreflight: (
    taskId: string,
    expectedStateVersion?: number,
  ) => Promise<DeliveryPreflightResponse>;
  executeSimulatedDelivery: (
    taskId: string,
    body: SimulateDeliveryRequest,
  ) => Promise<SimulateDeliveryResponse>;
  verifyQuarantineCopy: (
    artifactId: string,
    body: VerifyQuarantineCopyRequest,
  ) => Promise<VerifyQuarantineCopyResponse>;
  executeRealDelivery: (
    taskId: string,
    body: RealDeliveryExecuteRequest,
  ) => Promise<RealDeliveryExecuteResponse>;
  stopDeliveryBeforeWrite: (
    taskId: string,
    deliveryId: string,
    body: StopDeliveryRequest,
  ) => Promise<StopDeliveryResponse>;
  reconcileDeliveryRepo: (
    taskId: string,
    deliveryId: string,
    repoKey: string,
    body: ReconcileRepoRequest,
  ) => Promise<ReconcileRepoResponse>;
  terminatePartialDelivery: (
    taskId: string,
    deliveryId: string,
    body: TerminatePartialDeliveryRequest,
  ) => Promise<TerminatePartialDeliveryResponse>;
  refreshMergeStatus: (
    taskId: string,
    deliveryId: string,
    body?: RefreshMergeStatusRequest,
  ) => Promise<RefreshMergeStatusResponse>;
  restartAcceptanceService: (
    taskId: string,
    body: RestartAcceptanceServiceRequest,
  ) => Promise<RestartAcceptanceServiceResponse>;
  reopenTask: (taskId: string, body: ReopenTaskRequest) => Promise<ReopenTaskResponse>;
  drainExecutionNode: (
    nodeId: string,
    body: DrainExecutionNodeRequest,
  ) => Promise<DrainExecutionNodeResponse>;
}

export interface WorkspaceContextValue {
  authSession: AuthSession;
  authReady: boolean;
  authBusy: boolean;
  authError: ApiError | null;
  oidcCallbackError: OidcCallbackError | null;
  knownSandboxActors: ReturnType<AuthClient['getKnownSandboxActors']>;
  activeView: NavView;
  activeTaskId: string | null;
  viewingRevisionId: string | null;
  editingDraftTaskId: string | null;
  taskSubTab: TaskSubTab;
  loading: boolean;
  health: HealthResponse | null;
  inbox: InboxItem[];
  tasks: TaskListItem[];
  taskQuery: TaskQueryParams;
  taskPagination: Pagination;
  taskDetail: TaskDetailResponse | null;
  execution: ExecutionView | null;
  testReports: TaskTestReportsResponse | null;
  reviews: ReviewRecord[];
  acceptanceWorkspace: AcceptanceWorkspaceResponse | null;
  taskRetention: TaskRetentionResponse | null;
  timeline: TimelineEvent[];
  deliveries: DeliveriesResponse['repositories'];
  deliveriesSummary: DeliveriesSummary | null;
  projects: ProjectSummary[];
  selectedProjectId: string;
  selectProject: (projectId: string) => Promise<void>;
  projectReadiness: ProjectReadinessResponse | null;
  sseState: SseConnectionState;
  sseMeta: SseStatusMeta;
  isConnectionLocked: boolean;
  needsAuthoritativeSync: boolean;
  revocationNotice: RevocationNotice | null;
  globalError: ApiError | null;
  pendingNavIntent: PendingNavIntent | null;
  apiClient: ReadOnlyApiClient;
  writeActions: WorkspaceWriteActions;
  setActiveView: (view: NavView) => void;
  setTaskSubTab: (tab: TaskSubTab) => void;
  setTaskQuery: (patch: Partial<TaskQueryParams>) => void;
  openTask: (taskId: string, tab?: TaskSubTab, options?: { preserveNotice?: boolean }) => void;
  openTaskComposer: (draftTaskId?: string | null) => void;
  selectRevision: (revisionId: string | null) => Promise<void>;
  registerDirtyGuard: (guard: DirtyDraftGuard | null) => void;
  confirmLeaveWithSave: () => Promise<void>;
  confirmLeaveDiscard: () => void;
  cancelLeaveDialog: () => void;
  switchSandboxActor: (actorId: string) => void;
  loginWithCookie: (userId: string) => Promise<void>;
  logout: () => Promise<void>;
  refreshAll: () => Promise<void>;
  refreshActiveTask: () => Promise<void>;
  reconnectSse: () => void;
  dismissError: () => void;
}

export interface WorkspaceProviderProps {
  children: ReactNode;
  authClient?: AuthClient;
  apiClient?: ReadOnlyApiClient;
  writeClient?: ControlledWriteClient;
  createEventStream?: (
    options: ConstructorParameters<typeof TaskEventStream>[0],
  ) => TaskEventStream;
  initialView?: NavView;
  initialTaskId?: string | null;
  sseRetryBaseMs?: number;
}

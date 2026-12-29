import { lazy } from 'react';

export const LazyAcceptanceWorkspacePanel = lazy(() =>
  import('../components/AcceptanceWorkspacePanel').then((m) => ({
    default: m.AcceptanceWorkspacePanel,
  })),
);

export const LazyDeliveryPreflightPanel = lazy(() =>
  import('../components/DeliveryPreflightPanel').then((m) => ({
    default: m.DeliveryPreflightPanel,
  })),
);

export const LazyExecutionControlPanel = lazy(() =>
  import('../components/ExecutionControlPanel').then((m) => ({
    default: m.ExecutionControlPanel,
  })),
);

export const LazyHandoverControlPanel = lazy(() =>
  import('../components/HandoverControlPanel').then((m) => ({
    default: m.HandoverControlPanel,
  })),
);

export const LazyIndependentReviewPanel = lazy(() =>
  import('../components/IndependentReviewPanel').then((m) => ({
    default: m.IndependentReviewPanel,
  })),
);

export const LazyPlanAndTestcaseEditor = lazy(() =>
  import('../components/PlanAndTestcaseEditor').then((m) => ({
    default: m.PlanAndTestcaseEditor,
  })),
);

export const LazyRepoWriteGrantsPanel = lazy(() =>
  import('../components/RepoWriteGrantsPanel').then((m) => ({
    default: m.RepoWriteGrantsPanel,
  })),
);

export const LazyTaskImpactTriggerPanel = lazy(() =>
  import('../components/TaskImpactTriggerPanel').then((m) => ({
    default: m.TaskImpactTriggerPanel,
  })),
);

export const LazyAIExecutionProgressCard = lazy(() =>
  import('../components/AIExecutionProgressCard').then((m) => ({
    default: m.AIExecutionProgressCard,
  })),
);

export const LazyEgoLiteTakeoverDrawer = lazy(() =>
  import('../components/EgoLiteTakeoverDrawer').then((m) => ({
    default: m.EgoLiteTakeoverDrawer,
  })),
);

export const LazyEvidenceScreenshotDrawer = lazy(() =>
  import('../components/EvidenceScreenshotDrawer').then((m) => ({
    default: m.EvidenceScreenshotDrawer,
  })),
);

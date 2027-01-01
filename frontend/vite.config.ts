import { loadEnv } from 'vite';
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

function resolveManualChunk(id: string): string | undefined {
  const normalized = id.replace(/\\/g, '/');

  if (
    normalized.includes('/node_modules/react/') ||
    normalized.includes('/node_modules/react-dom/') ||
    normalized.includes('/node_modules/scheduler/')
  ) {
    return 'react-vendor';
  }

  if (
    normalized.includes('/src/api/') ||
    normalized.includes('/src/sse/') ||
    normalized.includes('/src/state/')
  ) {
    return 'app-core';
  }

  if (
    normalized.includes('/src/components/DeliveryLedger.') ||
    normalized.includes('/src/components/CountdownClock.') ||
    normalized.includes('/src/components/BrowserRunnerStatusStrip.') ||
    // The app shell also renders this dialog. Keep the onboarding wizard out of its static imports.
    normalized.includes('/src/components/UnsavedLeaveDialog.') ||
    normalized.includes('/src/components/ProjectReposSummaryCard.')
  ) {
    return 'shared-widgets';
  }

  if (normalized.includes('/src/components/EgoLiteTakeoverDrawer.')) {
    return 'chunk-egolite-drawer';
  }

  if (normalized.includes('/src/components/EvidenceScreenshotDrawer.')) {
    return 'chunk-evidence-drawer';
  }

  if (normalized.includes('/src/components/CommandLogDrawer.')) {
    return 'chunk-command-log-drawer';
  }

  if (normalized.includes('/src/components/AdminExecutionNodesTable.')) {
    return 'chunk-admin-nodes';
  }

  if (normalized.includes('/src/views/WorkbenchView.')) {
    return 'view-workbench';
  }

  if (
    normalized.includes('/src/views/TaskComposerView.') ||
    normalized.includes('/src/views/useTaskComposerForm.') ||
    normalized.includes('/src/components/TaskBasicFieldsSection.') ||
    normalized.includes('/src/components/AcceptanceCriteriaDraftEditor.') ||
    normalized.includes('/src/components/ExternalSourceSection.') ||
    normalized.includes('/src/components/AdmissionPreviewCard.')
  ) {
    return 'view-composer';
  }

  if (
    normalized.includes('/src/components/AcceptanceWorkspacePanel.') ||
    normalized.includes('/src/components/AcceptanceLeaseCard.') ||
    normalized.includes('/src/components/AcceptanceDecisionPanel.') ||
    normalized.includes('/src/components/AcceptanceDecisionForms.') ||
    normalized.includes('/src/components/ReopenTaskModal.')
  ) {
    return 'chunk-task-acceptance';
  }

  if (
    normalized.includes('/src/components/DeliveryPreflightPanel.') ||
    normalized.includes('/src/components/DeliveryPreflightDetails.') ||
    normalized.includes('/src/components/RealDeliveryConfirmPanel.') ||
    normalized.includes('/src/components/PartialDeliveryRecoveryCard.') ||
    normalized.includes('/src/components/PreviousMrBranchCards.')
  ) {
    return 'chunk-task-delivery';
  }

  if (
    normalized.includes('/src/components/AIExecutionProgressCard.') ||
    normalized.includes('/src/components/AIBudgetAndRecoveryBanner.') ||
    normalized.includes('/src/components/AIBudgetPauseBanners.') ||
    normalized.includes('/src/components/AIBudgetBar.')
  ) {
    return 'chunk-ai-executor';
  }

  if (
    normalized.includes('/src/components/PlanAndTestcaseEditor.') ||
    normalized.includes('/src/components/PlanDiffPanel.') ||
    normalized.includes('/src/components/PlanRepoBaselineTable.') ||
    normalized.includes('/src/components/TestcaseCardItem.') ||
    normalized.includes('/src/components/ExecutionControlPanel.') ||
    normalized.includes('/src/components/HandoverControlPanel.') ||
    normalized.includes('/src/components/HandoverActivePanels.') ||
    normalized.includes('/src/components/IndependentReviewPanel.') ||
    normalized.includes('/src/components/AIMetadataStrips.') ||
    normalized.includes('/src/components/RepoWriteGrantsPanel.') ||
    normalized.includes('/src/components/TaskImpactTriggerPanel.')
  ) {
    return 'chunk-task-verify';
  }

  if (
    normalized.includes('/src/views/TaskDetailView.') ||
    normalized.includes('/src/views/TaskDetailHeader.') ||
    normalized.includes('/src/views/TaskDetailBanners.') ||
    normalized.includes('/src/views/TaskDetailTabs.') ||
    normalized.includes('/src/views/TaskDetailLazyPanels.') ||
    normalized.includes('/src/components/DecisionCard.') ||
    normalized.includes('/src/components/decisionCardMeta.') ||
    normalized.includes('/src/components/GateStepper.') ||
    normalized.includes('/src/components/TaskRevisionBar.') ||
    normalized.includes('/src/components/AdmissionBlockedPanel.') ||
    normalized.includes('/src/components/BlockedDecisionPanel.') ||
    normalized.includes('/src/components/BlockedBaselineBizPanels.') ||
    normalized.includes('/src/components/ACMatrix.') ||
    normalized.includes('/src/components/ExecutionNodeStatusBar.') ||
    normalized.includes('/src/components/TestRoundsSection.') ||
    normalized.includes('/src/components/TestPreviewLeaseCard.') ||
    normalized.includes('/src/components/CommandStepsStrip.') ||
    normalized.includes('/src/components/TaskTimelinePanel.') ||
    normalized.includes('/src/components/RetentionNoticeCard.') ||
    normalized.includes('/src/components/RevokedPlaceholderView.')
  ) {
    return 'view-task-detail';
  }

  if (normalized.includes('/src/views/DeliveryCenterView.')) {
    return 'view-delivery-center';
  }

  if (
    normalized.includes('/src/views/ProjectSpaceView.') ||
    normalized.includes('/src/components/ProjectPolicyEditor.')
  ) {
    return 'view-project-space';
  }

  if (
    normalized.includes('/src/components/onboarding/AdminProjectWizardDrawer.') ||
    normalized.includes('/src/components/onboarding/AdminProjectRepoStep.') ||
    normalized.includes('/src/components/onboarding/AdminProjectCredentialStep.') ||
    normalized.includes('/src/components/onboarding/AdminProjectCommandStep.') ||
    normalized.includes('/src/components/onboarding/AdminProjectRemoteInspectBox.')
  ) {
    return 'chunk-admin-onboarding-wizard';
  }

  if (
    normalized.includes('/src/components/onboarding/AdminProjectRotateModal.') ||
    normalized.includes('/src/components/onboarding/AdminProjectLifecycleModal.')
  ) {
    return 'chunk-admin-onboarding-modals';
  }

  if (normalized.includes('/src/components/onboarding/')) {
    return 'chunk-admin-onboarding';
  }

  if (
    normalized.includes('/src/components/AdminEmergencyTab.') ||
    normalized.includes('/src/components/AdminBudgetOpsTab.') ||
    normalized.includes('/src/components/AdminSafeStopPanel.') ||
    normalized.includes('/src/components/AdminQuarantineReviewPanel.') ||
    normalized.includes('/src/components/AdminQuarantineQueueTable.') ||
    normalized.includes('/src/components/AdminAuditLogsPanel.') ||
    normalized.includes('/src/components/AdminInfraReadinessPanel.')
  ) {
    return 'chunk-admin-governance';
  }

  if (
    normalized.includes('/src/views/AdminCenterView.') ||
    normalized.includes('/src/components/AdminOverviewTab.')
  ) {
    return 'view-admin-center';
  }

  return undefined;
}

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const apiTarget =
    env.VITE_API_TARGET ||
    env.API_PROXY_TARGET ||
    process.env.VITE_API_TARGET ||
    process.env.API_PROXY_TARGET ||
    'http://127.0.0.1:8000';

  const previewProxy = {
    target: apiTarget,
    changeOrigin: true,
    secure: false,
    ws: false,
    headers: {
      'Accept-Encoding': 'identity',
    },
  };

  return {
    plugins: [react()],
    build: {
      rollupOptions: {
        output: {
          manualChunks: resolveManualChunk,
        },
      },
    },
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: false,
      proxy: {
        '/preview': previewProxy,
        '/v2': {
          target: apiTarget,
          changeOrigin: true,
          secure: false,
          ws: false,
          timeout: 0,
          proxyTimeout: 0,
          headers: {
            'Accept-Encoding': 'identity',
          },
          configure: (proxy) => {
            proxy.on('proxyRes', (proxyRes, req, res) => {
              const isSse =
                req.url?.includes('/events') ||
                proxyRes.headers['content-type']?.includes('text/event-stream');
              if (isSse) {
                proxyRes.headers['cache-control'] = 'no-store, no-transform';
                proxyRes.headers['x-accel-buffering'] = 'no';
                delete proxyRes.headers['content-length'];
                // 上游 SSE 连接异常中断或关闭时立即通知下游客户端，避免代理挂起连接掩盖断线保护
                const terminateDownstream = () => {
                  if (!res.destroyed) {
                    res.destroy();
                  }
                };
                proxyRes.on('aborted', terminateDownstream);
                proxyRes.on('error', terminateDownstream);
                proxyRes.on('close', () => {
                  if (!res.writableEnded && !res.destroyed) {
                    res.end();
                  }
                });
              }
            });
          },
        },
      },
    },
    preview: {
      host: '127.0.0.1',
      port: 4173,
      proxy: {
        '/preview': previewProxy,
        '/v2': previewProxy,
      },
    },
    test: {
      environment: 'jsdom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.{test,spec}.{ts,tsx}'],
      exclude: ['node_modules', 'dist', 'e2e'],
      css: false,
    },
  };
});

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import type { TaskDetailCore } from '../api/types';
import { AdminAuditLogsPanel } from '../components/AdminAuditLogsPanel';
import { AdminQuarantineReviewPanel } from '../components/AdminQuarantineReviewPanel';
import { AdminSafeStopPanel } from '../components/AdminSafeStopPanel';
import { DeliveryPreflightPanel } from '../components/DeliveryPreflightPanel';
import { IndependentReviewPanel } from '../components/IndependentReviewPanel';

const baseTask: TaskDetailCore = {
  id: 'TASK-1024',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '订单列表按完整订单号精确查询',
  external_source: 'JIRA-4812',
  stage_label: '独立审查与交付预检',
  state_version: 12,
  can_decide: true,
  readonly_workspace_only: false,
};

describe('IndependentReviewPanel — 含人工改动全量覆盖与结构化异议复审（无强制通过）', () => {
  it('shows manual changes coverage, submits structured objection, and never renders force-pass controls', async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn().mockResolvedValue(undefined);

    render(
      <IndependentReviewPanel
        task={baseTask}
        reviews={[
          {
            review_id: 'REVW-1024-1',
            reviewer_profile: 'INDEPENDENT_REVIEWER',
            reviewed_commits_map: { 'shop-web': 'a31f02d' },
            covers_manual_changes: true,
            verdict: 'CHANGES_REQUESTED',
            blocking_issues: [
              {
                id: 'BLK-1',
                severity: 'BLOCKING',
                repo_key: 'shop-web',
                file_path: 'src/OrderList.tsx',
                title: '空订单号未拦截提交',
                detail: '建议在查询前校验非空',
                status: 'OPEN',
              },
            ],
            advisory_notes: [
              {
                id: 'ADV-1',
                severity: 'ADVISORY',
                title: '提取常量',
                detail: '可将提示文案提取为常量',
              },
            ],
            objections: [],
          },
        ]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onSubmitObjections={onSubmit}
        onRefreshState={vi.fn()}
      />,
    );

    expect(screen.getByTestId('review-manual-coverage-badge')).toHaveTextContent(
      '含人工改动在内的全量变更',
    );
    // 严禁出现人工强制通过或忽略阻断按钮
    expect(screen.queryByRole('button', { name: /强制通过|忽略阻断/ })).toBeNull();

    await user.type(screen.getByTestId('objection-testcase-input'), 'TC-2');
    await user.type(screen.getByTestId('objection-facts-input'), '空订单号按验收条件应恢复默认列表');
    await user.type(screen.getByTestId('objection-rationale-input'), '符合 A2 预期，非缺陷');
    await user.click(screen.getByTestId('submit-review-objection-btn'));

    expect(onSubmit).toHaveBeenCalledWith('REVW-1024-1', {
      expected_state_version: 12,
      items: [
        {
          issue_id: 'BLK-1',
          facts: '空订单号按验收条件应恢复默认列表',
          testcase_ref: 'TC-2',
          rationale: '符合 A2 预期，非缺陷',
        },
      ],
    });
  });
});

describe('DeliveryPreflightPanel — binding_hash 漂移阻断与靛紫模拟交付强隔离', () => {
  it('blocks delivery when binding_hash drifts and allows indigo simulation delivery when matched', async () => {
    const user = userEvent.setup();
    let drift = true;
    const onRunPreflight = vi.fn().mockImplementation(async () => ({
      preflight_id: drift ? 'PRE-DRIFT' : 'PRE-OK',
      task_id: 'TASK-1024',
      revision_id: 'REV-1024-1',
      run_id: 'RUN-1024-2',
      delivery_mode: 'SIMULATION',
      ready: true,
      binding_hash: drift ? 'sha256:drifted-actual-999' : 'sha256:expected-1024',
      expires_at: '2026-12-27T10:00:00Z',
      checks_summary: {
        automated_test: 'PASS',
        independent_review: 'PASS',
        optional_checks: 'PASS',
        quarantine_blocked: false,
        owner_permissions_ok: true,
      },
      repositories: [
        {
          repo_key: 'shop-web',
          action_kind: 'CREATE_MR',
          tested_commit: 'a31f02d',
          target_branch: 'main',
          frozen_target_head: '91de044',
          has_delivery_permission: true,
        },
        {
          repo_key: 'mall-gateway',
          action_kind: 'PLANNED_NOOP',
          tested_commit: '2c11f90',
          target_branch: 'main',
          frozen_target_head: '2c11f90',
          has_delivery_permission: true,
        },
      ],
      blocking_items: [],
    }));
    const onSimulate = vi.fn().mockResolvedValue({
      delivery_id: 'DEL-SIM-1024',
      mode: 'SIMULATION',
      real_remote_writes: 0,
      can_enter_acceptance: false,
      counts_as_success: false,
      notice: '模拟交付完成：未向远端代码托管平台执行任何写入，未创建真实 MR，不可进入正式验收。',
      repositories: [],
    });

    render(
      <DeliveryPreflightPanel
        task={baseTask}
        revision={{
          id: 'REV-1024-1',
          revision_no: 1,
          goal: '查询',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'SIMULATION',
          fix_rounds_used: 1,
          fix_rounds_limit: 3,
          acceptance_criteria: [],
        }}
        decision={{
          id: 'DEC-SIM-1024',
          decision_type: 'DELIVERY_CONFIRM_SIMULATION',
          title: '模拟交付确认',
          todo_version: 2,
          binding_hash: 'sha256:expected-1024',
        }}
        repositories={[]}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRunPreflight={onRunPreflight}
        onExecuteSimulation={onSimulate}
      />,
    );

    expect(screen.getByTestId('simulation-isolation-banner')).toHaveTextContent(
      '模拟交付 · 物理零远端写入 · 不产生真实 MR · 不进入正式验收',
    );

    // 1. 首次预检命中 binding_hash 漂移 -> 阻塞态 + 禁用交付按钮
    await user.click(screen.getByTestId('run-delivery-preflight-btn'));
    expect(screen.getByTestId('binding-hash-drift-alert')).toBeInTheDocument();
    expect(screen.getByTestId('expected-binding-hash')).toHaveTextContent('sha256:expected-1024');
    expect(screen.getByTestId('actual-binding-hash')).toHaveTextContent('sha256:drifted-actual-999');
    expect(screen.getByTestId('execute-simulation-delivery-btn')).toBeDisabled();

    // 2. 重新预检指纹一致 -> 解锁模拟交付并验证零远端写入回执
    drift = false;
    await user.click(screen.getByTestId('run-delivery-preflight-btn'));
    expect(screen.queryByTestId('binding-hash-drift-alert')).toBeNull();
    expect(screen.getByTestId('execute-simulation-delivery-btn')).toBeEnabled();

    await user.click(screen.getByTestId('execute-simulation-delivery-btn'));
    expect(onSimulate).toHaveBeenCalledWith({
      expected_state_version: 12,
      decision_id: 'DEC-SIM-1024',
      preflight_id: 'PRE-OK',
      binding_hash: 'sha256:expected-1024',
    });
    expect(screen.getByTestId('simulation-delivery-result')).toHaveTextContent('real_remote_writes = 0');
  });
});

describe('管理中心 Wave 2 三大治理能力 — 运维留据、安全员无下载且离页清内存、审计检索', () => {
  it('requires evidence and secondary modal confirmation for Ops safe-stop verify', async () => {
    const user = userEvent.setup();
    const onVerify = vi.fn().mockResolvedValue(undefined);

    render(
      <AdminSafeStopPanel
        nodes={[
          {
            node_id: 'runner-sh-02',
            heartbeat: '2026-12-26T09:50:00Z',
            capabilities: ['docker'],
            task_ids: ['TASK-1024'],
            queued: 0,
            status: 'OFFLINE',
            lost_runs: [{ task_id: 'TASK-1024', run_id: 'RUN-1024-2', reason: '失联' }],
          },
        ]}
        connectionLocked={false}
        writeBusy={false}
        onVerifySafeStop={onVerify}
      />,
    );

    await user.click(screen.getByTestId('ops-no-external-write-checkbox'));
    await user.type(screen.getByTestId('ops-evidence-ref-input'), 'ops://inc-99');
    await user.type(screen.getByTestId('ops-verification-note-input'), '宿主机容器已停止，零外部写入');
    await user.click(screen.getByTestId('open-safe-stop-confirm-btn'));
    expect(screen.getByTestId('safe-stop-confirm-modal')).toBeInTheDocument();

    await user.click(screen.getByTestId('confirm-safe-stop-submit-btn'));
    expect(onVerify).toHaveBeenCalledWith('TASK-1024', 'RUN-1024-2', {
      no_external_write_verified: true,
      termination_evidence_ref: 'ops://inc-99',
      verification_note: '宿主机容器已停止，零外部写入',
    });
  });

  it('enforces zero download/export, no-copy, no-store and memory wipe on AdminQuarantineReviewPanel', async () => {
    const user = userEvent.setup();
    const secretText = 'RESTRICTED-RAW-PHONE-13900001111-ONLY-FOR-SEC';
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = vi.fn().mockReturnValue('blob:sec-copy');
    URL.revokeObjectURL = vi.fn();
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/quarantine') {
        return new Response(
          JSON.stringify([
            { artifact_id: 'ART-QUAR-1024', task_id: 'TASK-1024', step_id: 'step-a2', tested_commits_hash: 'sha256:tc99' },
          ]),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url.includes('copy=true')) {
        return new Response(new Blob(['png'], { type: 'image/png' }), {
          status: 200,
          headers: { 'content-type': 'image/png', 'cache-control': 'no-store' },
        });
      }
      return new Response(
        JSON.stringify({
          artifact_id: 'ART-QUAR-1024',
          task_id: 'TASK-1024',
          run_id: 'RUN-1024-2',
          step_id: 'step-a2',
          tested_commits_hash: 'sha256:tc99',
          sanitization_reason: '截图包含明文手机号',
          sensitive_categories: ['MOBILE_PHONE'],
          restricted_preview_text: secretText,
          replacement_artifact_id: 'ART-CLEAN-1024',
          replacement_summary: '已打码替换手机号',
          status: 'PENDING_REVIEW',
        }),
        { status: 200, headers: { 'content-type': 'application/json', 'cache-control': 'no-store' } },
      );
    });
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient: auth, fetchImpl: fetchMock });
    const onVerifyCopy = vi.fn().mockResolvedValue(undefined);

    const { container, unmount } = render(
      <AdminQuarantineReviewPanel
        actorId="sec-alice"
        canReviewQuarantine
        connectionLocked={false}
        writeBusy={false}
        apiClient={apiClient}
        onVerifyCopy={onVerifyCopy}
      />,
    );

    await user.click(await screen.findByTestId('select-quarantine-ART-QUAR-1024'));
    expect(await screen.findByTestId('quarantine-restricted-content')).toHaveTextContent(secretText);
    expect(screen.getByTestId('quarantine-no-store-badge')).toHaveTextContent('no-store');
    expect(screen.getByTestId('quarantine-no-copy-badge')).toHaveTextContent('禁止复制');

    // 严禁存在任何下载/导出按钮或 download 链接
    expect(container.querySelectorAll('a[download]').length).toBe(0);
    expect(screen.queryByRole('button', { name: /下载|导出|download|export/i })).toBeNull();

    // 拦截复制事件
    fireEvent.copy(screen.getByTestId('quarantine-restricted-viewer'));
    expect(screen.getByTestId('quarantine-copy-blocked-notice')).toBeInTheDocument();

    // 切走或点击立即关闭时清空内存内容
    await user.click(screen.getByTestId('clear-quarantine-memory-btn'));
    expect(screen.queryByText(secretText)).toBeNull();

    // 重新加载并提交复查放行 -> 提交后自动清空内存
    await user.click(screen.getByTestId('select-quarantine-ART-QUAR-1024'));
    expect(await screen.findByTestId('quarantine-restricted-content')).toHaveTextContent(secretText);
    await user.type(screen.getByTestId('quarantine-review-note-input'), '副本已核验脱敏彻底');
    await user.click(screen.getByTestId('quarantine-verify-pass-btn'));
    expect(onVerifyCopy).toHaveBeenCalledWith('ART-QUAR-1024', {
      replacement_artifact_id: 'ART-CLEAN-1024',
      step_id: 'step-a2',
      tested_commits_hash: 'sha256:tc99',
      passed: true,
      review_note: '副本已核验脱敏彻底',
    });
    expect(screen.queryByText(secretText)).toBeNull();
    unmount();
    URL.createObjectURL = origCreate;
    URL.revokeObjectURL = origRevoke;
  });

  it('filters, paginates and expands detail drawer in AdminAuditLogsPanel without export button', async () => {
    const user = userEvent.setup();
    const requestedUrls: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      requestedUrls.push(url);
      const isPage2 = url.includes('page=2');
      return new Response(
        JSON.stringify({
          items: [
            {
              operation_id: isPage2 ? 'op-aud-011' : 'op-aud-001',
              task_id: 'TASK-1024',
              project_id: 'mall-core',
              repo_key: 'shop-web',
              actor_id: 'ops',
              action: 'SAFE_STOP_VERIFY',
              summary: '运维提交独立停机留据',
              details: { evidence: 'ops://inc-99', real_remote_writes: 0 },
              created_at: '2026-12-26T10:00:00Z',
            },
          ],
          pagination: { page: isPage2 ? 2 : 1, page_size: 10, total: 15 },
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      );
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient: auth, fetchImpl: fetchMock });

    render(<AdminAuditLogsPanel canViewAuditLogs apiClient={apiClient} />);

    expect(await screen.findByText('op-aud-001')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /导出|下载/ })).toBeNull();

    // 展开详情抽屉
    await user.click(screen.getByTestId('audit-expand-op-aud-001'));
    expect(screen.getByTestId('audit-detail-drawer')).toHaveTextContent('ops://inc-99');

    // 筛选检索
    await user.type(screen.getByTestId('audit-filter-task'), 'TASK-1024');
    await user.type(screen.getByTestId('audit-filter-actor'), 'ops');
    await user.click(screen.getByTestId('audit-search-btn'));
    await waitFor(() => {
      expect(requestedUrls.some((u) => u.includes('task_id=TASK-1024') && u.includes('actor_id=ops'))).toBe(true);
    });

    // 翻页
    await user.click(screen.getByTestId('audit-next-page-btn'));
    expect(await screen.findByText('op-aud-011')).toBeInTheDocument();
  });
});

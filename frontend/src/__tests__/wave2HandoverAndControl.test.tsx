import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { TaskDetailCore } from '../api/types';
import type { HandoverState, TaskTestReportsResponse } from '../api/wave2Types';
import { ACMatrix } from '../components/ACMatrix';
import { ExecutionControlPanel } from '../components/ExecutionControlPanel';
import { HandoverControlPanel } from '../components/HandoverControlPanel';

const baseTask: TaskDetailCore = {
  id: 'TASK-1024',
  project_id: 'mall-core',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '订单列表按完整订单号精确查询',
  external_source: 'JIRA-4812',
  stage_label: '受控开发中',
  state_version: 9,
  can_decide: true,
  readonly_workspace_only: false,
};

describe('HandoverControlPanel — 本人接手与交还四态严格强互斥', () => {
  const renderHandover = (handover: HandoverState, fixRoundsUsed = 1) =>
    render(
      <HandoverControlPanel
        task={baseTask}
        handover={handover}
        fixRoundsUsed={fixRoundsUsed}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onRequestHandover={vi.fn().mockResolvedValue(undefined)}
        onReturnHandover={vi.fn().mockResolvedValue(undefined)}
        onRefreshState={vi.fn().mockResolvedValue(undefined)}
      />,
    );

  it('renders strictly one mutually exclusive state across all 4 handover states', async () => {
    const user = userEvent.setup();
    const { unmount } = renderHandover(
      { status: 'AVAILABLE', can_write_repos: true, allowed_repos: ['shop-web'] },
      3,
    );
    expect(screen.getByTestId('handover-state-available')).toBeInTheDocument();
    expect(screen.queryByTestId('handover-state-waiting-stop')).toBeNull();
    expect(screen.queryByTestId('handover-state-in-handover')).toBeNull();
    expect(screen.queryByTestId('handover-state-return-conflict')).toBeNull();
    expect(screen.getByTestId('handover-request-btn')).toHaveTextContent('本人接手修复');
    unmount();

    const w = renderHandover({
      status: 'WAITING_AGENT_STOP',
      can_write_repos: true,
      fence_token: 4,
      stop_barriers: [{ repo_key: 'shop-web', stream_id: 'exec-1', stopped: false }],
    });
    expect(screen.getByTestId('handover-state-waiting-stop')).toBeInTheDocument();
    expect(screen.queryByTestId('handover-workspace-path')).toBeNull();
    expect(screen.queryByTestId('handover-return-btn')).toBeNull();
    expect(screen.queryByTestId('handover-request-btn')).toBeNull();
    w.unmount();

    const ih = renderHandover({
      status: 'IN_HANDOVER',
      can_write_repos: true,
      workspace_path: '/worktrees/task-1024',
      branch_name: 'task/1024-handover',
      allowed_repos: ['shop-web'],
      stopped_at: '2026-12-26T10:00:00Z',
    });
    expect(screen.getByTestId('handover-state-in-handover')).toBeInTheDocument();
    expect(screen.getByText(/人工改码不扣减自动修复次数/)).toBeInTheDocument();
    expect(screen.getByTestId('handover-workspace-path')).toHaveTextContent('/worktrees/task-1024');
    expect(screen.queryByTestId('handover-request-btn')).toBeNull();
    ih.unmount();

    renderHandover({
      status: 'RETURN_CONFLICT',
      can_write_repos: true,
      diff_summary: 'shop-web 改动 2 个文件，发现 1 处合并冲突',
      conflict_files: [
        {
          repo_key: 'shop-web',
          file_path: 'src/OrderList.tsx',
          conflict_type: 'MERGE_CONFLICT',
          summary: '与新基线分页函数冲突',
        },
      ],
    });
    expect(screen.getByTestId('handover-state-return-conflict')).toBeInTheDocument();
    expect(screen.getByTestId('handover-retry-return-btn')).toBeDisabled();
    await user.click(screen.getByTestId('handover-conflict-resolved-checkbox'));
    expect(screen.getByTestId('handover-retry-return-btn')).toBeEnabled();
  });
});

describe('ExecutionControlPanel & 升级版 ACMatrix — 取消中无 V2-056、失联节点与三类故障分流', () => {
  it('renders CANCELLING as pure progress without any V2-056 redo draft input, and renders node lost alert', () => {
    const { rerender } = render(
      <ExecutionControlPanel
        task={baseTask}
        control={{
          run_status: 'CANCELLING',
          pending_external_ops: false,
          cancel_stages: [
            { key: 's1', label: '撤销令牌', status: 'DONE' },
            { key: 's2', label: '清理隔离测试服务', status: 'IN_PROGRESS' },
          ],
        }}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );

    const panel = screen.getByTestId('exec-state-cancelling');
    expect(panel).toBeInTheDocument();
    expect(panel.querySelector('textarea')).toBeNull();
    expect(panel.querySelector('input')).toBeNull();
    expect(panel.textContent).not.toContain('重做草稿');

    rerender(
      <ExecutionControlPanel
        task={baseTask}
        control={{
          run_status: 'STOP_VERIFICATION_PENDING',
          node_lost_info: {
            node_id: 'runner-sh-02',
            run_id: 'RUN-1024-2',
            last_heartbeat: '2026-12-26T09:50:00Z',
            reason: '节点心跳超时 180s',
          },
        }}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onSubmitOperation={vi.fn()}
        onRefreshState={vi.fn()}
      />,
    );

    expect(screen.getByTestId('exec-state-node-lost')).toHaveTextContent('超时或节点离线不能代替安全结束证明');
    expect(screen.getByTestId('exec-state-node-lost')).toHaveTextContent('runner-sh-02');
  });

  it('renders 3 failure classes, 1/3~3/3 counting rule, preview lease and quarantined zero-leak in ACMatrix', () => {
    const reports: TaskTestReportsResponse = {
      fix_rounds_used: 2,
      fix_rounds_limit: 3,
      preview_lease: {
        lease_id: 'lease-8891',
        preview_path: '/preview/lease-8891/',
        expires_at: '2026-12-26T20:00:00Z',
        status: 'ACTIVE',
        tested_commits_hash: 'a31f02c+87ca410',
      },
      rounds: [
        {
          round_no: 1,
          run_id: 'RUN-1024-2',
          tested_commits_map: { 'shop-web': 'a31f02c' },
          outcome_category: 'FUNCTIONAL_FAILURE',
          env_retry_count: 0,
          counts_against_fix_limit: true,
          ac_results: [
            {
              ac_id: 'A3',
              status: 'FAIL',
              outcome_category: 'FUNCTIONAL_FAILURE',
              expected: '恢复第一页',
              actual: '仍保留旧订单号',
              failure_reason: '状态未重置',
            },
          ],
        },
        {
          round_no: 2,
          run_id: 'RUN-1024-2',
          tested_commits_map: { 'shop-web': 'a31f02d' },
          outcome_category: 'ENV_INTERRUPTED',
          env_retry_count: 1,
          counts_against_fix_limit: false,
          ac_results: [],
        },
        {
          round_no: 3,
          run_id: 'RUN-1024-2',
          tested_commits_map: { 'shop-web': 'a31f02d' },
          outcome_category: 'EVIDENCE_INCOMPLETE',
          env_retry_count: 1,
          counts_against_fix_limit: false,
          ac_results: [
            {
              ac_id: 'A2',
              status: 'INSUFFICIENT_EVIDENCE',
              outcome_category: 'EVIDENCE_INCOMPLETE',
              expected: '脱敏截图',
              actual: '待补采',
              quarantined_count: 1,
            },
          ],
        },
      ],
    };

    render(
      <ACMatrix
        revisionNo={1}
        fixRoundsUsed={2}
        fixRoundsLimit={3}
        criteria={[{ id: 'A1', title: '精确查询', status: 'PASS' }]}
        testReports={reports}
      />,
    );

    expect(screen.getByTestId('fix-rounds-counter')).toHaveTextContent('2/3（剩余 1 轮）');
    expect(screen.getByTestId('fix-count-rule-note')).toHaveTextContent(
      '环境重试 / 补采证据 / 人工改码不扣减自动修复次数',
    );
    expect(screen.getByTestId('round-category-1')).toHaveTextContent('功能失败');
    expect(screen.getByTestId('round-category-2')).toHaveTextContent('环境中断重试 · 不扣次数');
    expect(screen.getByTestId('round-category-3')).toHaveTextContent('证据不全补采 · 不扣次数');
    expect(screen.getByTestId('test-preview-link')).toHaveAttribute('href', '/preview/lease-8891/');
  });
});

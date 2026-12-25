import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ACMatrix } from '../components/ACMatrix';
import { DecisionCard } from '../components/DecisionCard';
import { DeliveryLedger } from '../components/DeliveryLedger';
import { GateStepper } from '../components/GateStepper';
import { GuardBanner } from '../components/GuardBanner';
import { sanitizeArtifactsForMemory } from '../state/workspaceStore';
import type { ArtifactItem, DeliveryRepoItem, TaskDetailCore, TaskRevisionDetail } from '../api/types';

describe('ACMatrix — 多轮 Run、A3 首败复测与 A2 脱敏隔离零泄露', () => {
  it('renders multi-run history and A3 first-fail retest while strictly isolating QUARANTINED artifacts', () => {
    const sensitiveLeak = 'SENSITIVE-PHONE-13800138000-RAW-BODY';
    const rawArtifacts: ArtifactItem[] = [
      {
        id: 'ART-1024-FAIL-1',
        run_id: 'RUN-1024-2',
        kind: 'TEST_REPORT',
        title: '首次自动化测试报告（A3 失败记录）',
        tested_commits_hash: 'a31f02c-pre+87ca410',
        sanitization_status: 'CLEAN',
        visible_in_normal_view: true,
        summary: 'A3 清空条件后仍携带上一次订单号参数，已保留失败记录并触发第 1/3 轮自动修复。',
      },
      {
        id: 'ART-1024-QUAR-1',
        run_id: 'RUN-1024-2',
        kind: 'SCREENSHOT_RAW',
        title: 'A2 首次截图原件（已隔离）',
        sanitization_status: 'QUARANTINED',
        visible_in_normal_view: false,
        summary: sensitiveLeak,
        evidence_missing_reason: '原件含明文手机号，已物理隔离至受限桶并按原版补采合格副本。',
      },
    ];

    const memorySafe = sanitizeArtifactsForMemory(rawArtifacts);
    expect(JSON.stringify(memorySafe)).not.toContain(sensitiveLeak);

    render(
      <ACMatrix
        revisionNo={1}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        criteria={[
          { id: 'A1', title: '精确查询订单', status: 'PASS', evidence: '通过' },
          { id: 'A2', title: '区分未找到与异常', status: 'PASS', evidence: '原件已隔离，补采脱敏副本' },
          { id: 'A3', title: '清空条件恢复第一页', status: 'PASS', evidence: '首轮失败 → 自动修复 1/3 后完整复测通过' },
        ]}
        runs={[
          {
            id: 'RUN-1024-2',
            run_no: 2,
            node_id: 'runner-sh-02',
            status: 'RUNNING',
            attempt_fence_token: 3,
            summary: '重做执行：首次测试 A3 失败，完成第 1/3 轮自动修复并全量复测通过。',
          },
          {
            id: 'RUN-1024-1',
            run_no: 1,
            node_id: 'runner-sh-02',
            status: 'FAILED',
            attempt_fence_token: 1,
            summary: '首次执行因测试环境数据库镜像损坏中断且安全结束。',
          },
        ]}
        artifacts={rawArtifacts}
      />,
    );

    expect(screen.getByText('RUN-1024-1')).toBeInTheDocument();
    expect(screen.getAllByText('RUN-1024-2').length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/自动修复 1\/3 · 剩余 2 轮/)).toBeInTheDocument();
    expect(screen.getByText(/首轮失败 → 自动修复 1\/3 后完整复测通过/)).toBeInTheDocument();
    expect(screen.getByTestId('artifact-quarantined-ART-1024-QUAR-1')).toBeInTheDocument();
    expect(screen.getByText('原始材料已隔离，普通入口不可查看或下载。')).toBeInTheDocument();
    // 严禁在 DOM 中渲染任何受限原件正文
    expect(screen.queryByText(sensitiveLeak)).not.toBeInTheDocument();
  });
});

describe('DeliveryLedger — PLANNED_NOOP 无空 MR 占位', () => {
  it('renders PLANNED_NOOP without empty MR placeholder or MR link', () => {
    const repos: DeliveryRepoItem[] = [
      {
        repo_key: 'shop-web',
        mode: 'REAL',
        action_kind: 'CREATE_MR',
        tested_commit: 'a31f02c',
        target_branch: 'main',
        mr_ref: '!83',
        mr_url: 'https://gitlab.internal/mall-core/shop-web/-/merge_requests/83',
        repo_status: 'MR_VERIFIED',
        merge_state: 'OPENED',
        summary: '提交完整订单号',
      },
      {
        repo_key: 'mall-gateway',
        mode: 'REAL',
        action_kind: 'PLANNED_NOOP',
        tested_commit: '2c11f90',
        target_branch: 'main',
        mr_ref: null,
        mr_url: null,
        repo_status: 'NOOP',
        merge_state: 'NOOP',
        summary: '按方案无需改动（仅联调只读依赖），不创建空 MR',
      },
    ];

    render(<DeliveryLedger repositories={repos} />);

    const noopCell = screen.getByTestId('noop-state-mall-gateway');
    expect(noopCell).toHaveTextContent('无变更规划（只读联调）');
    expect(noopCell.closest('tr')).not.toHaveTextContent('待确认创建 MR');
    expect(noopCell.closest('tr')?.querySelector('a')).toBeNull();
    expect(screen.getByRole('link', { name: /!83 ↗/ })).toBeInTheDocument();
  });
});

describe('DecisionCard — 断线保护全局禁用全部决策/提交按钮', () => {
  const sampleTask: TaskDetailCore = {
    id: 'TASK-1024',
    project_id: 'mall-core',
    owner_user_id: 'wang',
    owner_name: '王工',
    title: '订单列表按完整订单号精确查询',
    external_source: 'JIRA-4812',
    stage_label: '待确认整单交付',
    state_version: 8,
    can_decide: true,
    readonly_workspace_only: false,
  };
  const sampleRev: TaskRevisionDetail = {
    id: 'REV-1024-1',
    revision_no: 1,
    goal: '精确查询订单',
    pinned_policy_release_id: 'policy-v2.4',
    fix_rounds_used: 1,
    fix_rounds_limit: 3,
    acceptance_criteria: [],
  };

  it('disables ALL decision buttons when connectionLocked is true even in writable mode', () => {
    render(
      <DecisionCard
        task={sampleTask}
        revision={sampleRev}
        decision={{
          id: 'DEC-1024-DELIVER',
          decision_type: 'DELIVERY_CONFIRM',
          title: '一次确认整单交付两个仓库',
          todo_version: 2,
          binding_hash: 'sha256:a31f02c',
        }}
        repos={[]}
        connectionLocked
        readOnly={false}
      />,
    );

    const buttons = screen.getAllByRole('button');
    expect(buttons.length).toBeGreaterThanOrEqual(3);
    for (const btn of buttons) {
      expect(btn).toBeDisabled();
    }
    expect(screen.getByTestId('decision-lock-reason')).toHaveTextContent('连接已断开 · 待同步');
  });

  it('renders GateStepper and GuardBanner semantics properly', () => {
    render(
      <>
        <GateStepper stageLabel="待确认整单交付" decisionType="DELIVERY_CONFIRM" />
        <GuardBanner variant="simulation" title="模拟模式" description="零远端写入" />
      </>,
    );
    expect(screen.getByTestId('gate-stepper')).toBeInTheDocument();
    expect(screen.getByTestId('guard-banner-simulation')).toHaveTextContent('模拟模式');
  });
});

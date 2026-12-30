import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { BrowserExecutionError } from '../api/executionNodeTypes';
import type { TaskDetailCore } from '../api/types';
import { BrowserRunnerStatusStrip } from '../components/BrowserRunnerStatusStrip';
import { EgoLiteTakeoverDrawer } from '../components/EgoLiteTakeoverDrawer';

const SAMPLE_TASK: TaskDetailCore = {
  id: 'TASK-R3-EGO',
  project_id: 'hospital-case-management',
  owner_user_id: 'wang',
  owner_name: '王工',
  title: '单仓病历校验不可重试接管场景',
  external_source: 'REQ-204',
  stage_label: '自动化自测受阻',
  state_version: 9,
  can_decide: true,
  readonly_workspace_only: false,
};

const NON_RETRYABLE_TAKEOVER: BrowserExecutionError = {
  code: 'EGO_LITE_USER_TAKEOVER',
  message: '隔离测试空间句柄已失联，无法安全交回续测',
  runner_mode: 'ego_lite',
  retryable: false,
  auto_retry_suppressed: true,
  counts_against_fix_limit: false,
  interrupted_ac_id: 'A2',
  task_space_name: 'task-hospital-case-02',
  profile_policy: 'ISOLATED_EPHEMERAL',
  reason: 'TASK_SPACE_HANDLE_DETACHED',
};

const RETRYABLE_TAKEOVER: BrowserExecutionError = {
  ...NON_RETRYABLE_TAKEOVER,
  message: '等待本人完成受控登录校验',
  retryable: true,
  reason: 'USER_LOGIN_REQUIRED',
};

describe('F-09 TDD — Ego Lite retryable === false 保留现场并联系维护者文案与交互修正', () => {
  it('renders secondary preserve-scene button and non-retryable title in BrowserRunnerStatusStrip when retryable is false', () => {
    const onOpen = vi.fn();
    render(
      <BrowserRunnerStatusStrip
        runnerMode="ego_lite"
        profilePolicy="ISOLATED_EPHEMERAL"
        lastBrowserError={NON_RETRYABLE_TAKEOVER}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        onOpenTakeoverDrawer={onOpen}
      />,
    );

    const banner = screen.getByTestId('browser-error-summary-banner');
    expect(banner).toHaveTextContent('（不可自动交回 · 请保留现场）');
    expect(screen.getByTestId('browser-error-no-fix-deduct')).toHaveTextContent(
      '未扣除 3 轮自动修复次数（当前已用 1/3）',
    );

    const btn = screen.getByTestId('open-egolite-drawer-btn');
    expect(btn).toHaveTextContent('保留现场并联系维护者（查看详情）');
    expect(btn).not.toHaveTextContent('展开接管引导并交回续测');
    expect(btn.className).toContain('btn-secondary');
    expect(btn.className).not.toContain('btn-primary');
  });

  it('keeps handback button text in BrowserRunnerStatusStrip when retryable is true', () => {
    render(
      <BrowserRunnerStatusStrip
        runnerMode="ego_lite"
        lastBrowserError={RETRYABLE_TAKEOVER}
        onOpenTakeoverDrawer={vi.fn()}
      />,
    );
    const btn = screen.getByTestId('open-egolite-drawer-btn');
    expect(btn).toHaveTextContent('展开接管引导并交回续测');
    expect(btn.className).toContain('btn-primary');
  });

  it('hides handback resume button and shows exact preserve-scene guidance in EgoLiteTakeoverDrawer when retryable is false', () => {
    render(
      <EgoLiteTakeoverDrawer
        open
        task={SAMPLE_TASK}
        browserError={NON_RETRYABLE_TAKEOVER}
        availableActions={['RETRY', 'CANCEL']}
        fixRoundsUsed={1}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onClose={vi.fn()}
        onSubmitOperation={vi.fn().mockResolvedValue(undefined)}
        onRefreshState={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    const drawer = screen.getByTestId('egolite-takeover-drawer');
    expect(drawer).toHaveTextContent(
      '自动化已立即停手且不自动重试，绝未触碰您的个人日常标签页与日常 Cookie。当前状态不可自动交回续测，请保留现场并联系维护者处理（保留下方 TaskSpace 与错误码信息，切勿手动关闭隔离窗口）。',
    );
    expect(drawer).not.toHaveTextContent('完成后点击下方主按钮交回任务空间并从中断用例续测');
    expect(screen.queryByTestId('egolite-handback-resume-btn')).toBeNull();
    expect(screen.getByTestId('drawer-no-fix-deduct-badge')).toHaveTextContent(
      '未扣除 3 轮自动修复次数（当前已用 1/3）',
    );
    expect(screen.getByTestId('egolite-drawer-refresh-btn')).toBeInTheDocument();
    expect(screen.getByTestId('egolite-drawer-cancel-btn')).toBeInTheDocument();
  });

  it('still renders handback resume button in EgoLiteTakeoverDrawer when retryable is true', () => {
    render(
      <EgoLiteTakeoverDrawer
        open
        task={SAMPLE_TASK}
        browserError={RETRYABLE_TAKEOVER}
        availableActions={['RETRY', 'CANCEL']}
        fixRoundsUsed={0}
        fixRoundsLimit={3}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        onClose={vi.fn()}
        onSubmitOperation={vi.fn().mockResolvedValue(undefined)}
        onRefreshState={vi.fn().mockResolvedValue(undefined)}
      />,
    );

    expect(screen.getByTestId('egolite-handback-resume-btn')).toHaveTextContent(
      '已完成操作，交回并续测',
    );
  });
});

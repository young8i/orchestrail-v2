import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import type { CommandStepResult } from '../api/genericRepoTypes';
import type { TaskTestReportsResponse } from '../api/wave2Types';
import { CommandLogDrawer } from '../components/CommandLogDrawer';
import { TestRoundsSection } from '../components/TestRoundsSection';

describe('Wave R-3 — CommandStepsStrip 与懒加载 CommandLogDrawer', () => {
  it('distinguishes PASS / env failure (no deduct) / code failure / quarantined log, opens lazy CommandLogDrawer with focus trap & Esc return focus', async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/tasks/TASK-HOSP-1/command-logs/log-env-01') {
        return new Response(
          JSON.stringify({
            artifact_id: 'log-env-01',
            task_id: 'TASK-HOSP-1',
            run_id: 'RUN-H1',
            round_no: 1,
            repo_key: 'hospital_case_management',
            slot: 'build',
            tested_commits_hash: 'sha256:9c2e41b8a0f3',
            exit_code: 124,
            duration_ms: 300000,
            sanitization_status: 'CLEAN',
            truncated: true,
            content: '<img src=x onerror=alert(1)>\n[ERROR] timeout glpat-should-redact-123 /Users/secret/key.pem',
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      return new Response('Not Found', { status: 404 });
    });

    const apiClient = new ReadOnlyApiClient({
      authClient: new DefaultAuthClient({ fetchImpl: fetchMock }),
      fetchImpl: fetchMock,
    });

    const reports: TaskTestReportsResponse = {
      fix_rounds_used: 1,
      fix_rounds_limit: 3,
      rounds: [
        {
          round_no: 1,
          run_id: 'RUN-H1',
          tested_commits_map: { hospital_case_management: '9c2e41b' },
          outcome_category: 'FUNCTIONAL_FAILURE',
          env_retry_count: 1,
          counts_against_fix_limit: true,
          preview_mode: 'HEADLESS_CHECKS_ONLY',
          command_steps: [
            {
              step_id: 'step-install',
              repo_key: 'hospital_case_management',
              slot: 'install',
              status: 'PASS',
              exit_code: 0,
              duration_ms: 4200,
              counts_against_fix_limit: false,
              sanitization_status: 'CLEAN',
              log_artifact_id: 'log-install-01',
            },
            {
              step_id: 'step-build',
              repo_key: 'hospital_case_management',
              slot: 'build',
              status: 'COMMAND_TIMEOUT',
              exit_code: 124,
              duration_ms: 300000,
              failure_category: 'ENV_INTERRUPTED',
              counts_against_fix_limit: false,
              sanitization_status: 'CLEAN',
              log_artifact_id: 'log-env-01',
              truncated: true,
              summary: '构建超时终止',
            },
            {
              step_id: 'step-unit',
              repo_key: 'hospital_case_management',
              slot: 'unit_test',
              status: 'TEST_ASSERTION_FAILURE',
              exit_code: 1,
              duration_ms: 14230,
              failure_category: 'FUNCTIONAL_FAILURE',
              counts_against_fix_limit: true,
              sanitization_status: 'CLEAN',
              log_artifact_id: 'log-unit-01',
            },
            {
              step_id: 'step-lint',
              repo_key: 'hospital_case_management',
              slot: 'lint',
              status: 'QUARANTINED',
              exit_code: 0,
              duration_ms: 2100,
              failure_category: 'EVIDENCE_INCOMPLETE',
              counts_against_fix_limit: false,
              sanitization_status: 'QUARANTINED',
              log_artifact_id: null,
            },
          ],
          ac_results: [],
        },
      ],
    };

    render(
      <TestRoundsSection
        taskId="TASK-HOSP-1"
        testReports={reports}
        apiClient={apiClient}
      />,
    );

    expect(screen.getByTestId('cmd-step-status-1-step-install')).toHaveTextContent('✓ 通过');
    expect(screen.getByTestId('cmd-step-status-1-step-build')).toHaveTextContent('! 环境失败 · 不扣次');
    expect(screen.getByTestId('cmd-step-status-1-step-unit')).toHaveTextContent('✕ 代码失败 · 进修复');
    expect(screen.getByTestId('cmd-step-quarantined-1-step-lint')).toHaveTextContent(
      '日志已隔离（普通入口禁看）',
    );
    expect(screen.queryByTestId('open-cmd-log-btn-1-step-lint')).toBeNull();

    const triggerBtn = screen.getByTestId('open-cmd-log-btn-1-step-build');
    triggerBtn.focus();
    await user.click(triggerBtn);

    await waitFor(() => expect(screen.getByTestId('command-log-drawer')).toBeInTheDocument());
    await waitFor(() => expect(screen.getByTestId('command-log-content')).toBeInTheDocument());

    const pre = screen.getByTestId('command-log-content');
    // 纯文本渲染：不会将 HTML 标签解析为 DOM 元素，且敏感信息被脱敏
    expect(pre.querySelector('img')).toBeNull();
    expect(pre.textContent).toContain('<img src=x onerror=alert(1)>');
    expect(pre.textContent).not.toContain('glpat-should-redact-123');
    expect(pre.textContent).not.toContain('/Users/secret/key.pem');
    expect(screen.getByTestId('cmd-log-no-deduct-badge')).toHaveTextContent('失败未扣自动修复次数');
    expect(screen.getByTestId('cmd-log-attribution-strip')).toHaveTextContent('环境/命令基础设施失败');

    // Esc 关闭并归还焦点至触发按钮
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByTestId('command-log-drawer')).toBeNull());
    expect(document.activeElement).toBe(triggerBtn);
  });

  it.each([
    { status: 'ENV_COMMAND_ERROR', slot: 'install', exitCode: 127, summary: '依赖源连接失败' },
    { status: 'COMMAND_TIMEOUT', slot: 'build', exitCode: 124, summary: '构建超时终止' },
  ])(
    'shows no-deduct badge for env failure $status when counts_against_fix_limit is false',
    async ({ status, slot, exitCode, summary }) => {
      const fetchMock = vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            artifact_id: `log-${status}`,
            task_id: 'TASK-HOSP-2',
            run_id: 'RUN-H2',
            round_no: 1,
            repo_key: 'hospital_case_management',
            slot,
            exit_code: exitCode,
            duration_ms: 5200,
            sanitization_status: 'CLEAN',
            truncated: false,
            content: `[ENV] ${summary}`,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      );
      const apiClient = new ReadOnlyApiClient({
        authClient: new DefaultAuthClient({ fetchImpl: fetchMock }),
        fetchImpl: fetchMock,
      });
      const step: CommandStepResult = {
        step_id: `step-${status}`,
        repo_key: 'hospital_case_management',
        slot,
        status,
        exit_code: exitCode,
        duration_ms: 5200,
        failure_category: 'ENV_INTERRUPTED',
        counts_against_fix_limit: false,
        sanitization_status: 'CLEAN',
        log_artifact_id: `log-${status}`,
        summary,
      };

      render(
        <CommandLogDrawer
          open
          taskId="TASK-HOSP-2"
          roundNo={1}
          step={step}
          apiClient={apiClient}
          onClose={vi.fn()}
        />,
      );

      await waitFor(() => expect(screen.getByTestId('command-log-content')).toBeInTheDocument());
      expect(screen.getByTestId('cmd-log-no-deduct-badge')).toHaveTextContent(
        '! 失败未扣自动修复次数',
      );
      expect(screen.getByTestId('cmd-log-attribution-strip')).toHaveTextContent(
        '环境/命令基础设施失败',
      );
    },
  );

  it.each([
    {
      status: 'BUILD_COMPILE_FAILURE',
      slot: 'build',
      countsAgainstFixLimit: false,
      summary: 'TypeScript 编译报错',
    },
    {
      status: 'TEST_ASSERTION_FAILURE',
      slot: 'unit_test',
      countsAgainstFixLimit: undefined as unknown as boolean,
      summary: '单测断言失败',
    },
    {
      status: 'LINT_FAILURE',
      slot: 'lint',
      countsAgainstFixLimit: false,
      summary: 'ESLint 规则不通过',
    },
  ])(
    'never shows no-deduct badge for code failure $status even when counts_against_fix_limit is false or undefined',
    async ({ status, slot, countsAgainstFixLimit, summary }) => {
      const fetchMock = vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            artifact_id: `log-${status}`,
            task_id: 'TASK-HOSP-3',
            run_id: 'RUN-H3',
            round_no: 2,
            repo_key: 'hospital_case_management',
            slot,
            exit_code: 1,
            duration_ms: 8100,
            sanitization_status: 'CLEAN',
            truncated: false,
            content: `[CODE] ${summary}`,
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
      );
      const apiClient = new ReadOnlyApiClient({
        authClient: new DefaultAuthClient({ fetchImpl: fetchMock }),
        fetchImpl: fetchMock,
      });
      const step: CommandStepResult = {
        step_id: `step-${status}`,
        repo_key: 'hospital_case_management',
        slot,
        status,
        exit_code: 1,
        duration_ms: 8100,
        failure_category: 'FUNCTIONAL_FAILURE',
        counts_against_fix_limit: countsAgainstFixLimit,
        sanitization_status: 'CLEAN',
        log_artifact_id: `log-${status}`,
        summary,
      };

      render(
        <CommandLogDrawer
          open
          taskId="TASK-HOSP-3"
          roundNo={2}
          step={step}
          apiClient={apiClient}
          onClose={vi.fn()}
        />,
      );

      await waitFor(() => expect(screen.getByTestId('command-log-content')).toBeInTheDocument());
      expect(screen.queryByTestId('cmd-log-no-deduct-badge')).toBeNull();
      expect(screen.queryByText(/未扣自动修复次数/)).toBeNull();
      expect(screen.getByTestId('cmd-log-attribution-strip')).toHaveTextContent(
        '进入受控修复轮次核算',
      );
    },
  );
});

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { normalizeApiError } from '../api/errors';
import type { TaskDetailCore } from '../api/types';
import { ControlledWriteClient } from '../api/writeClient';
import { BlockedDecisionPanel } from '../components/BlockedDecisionPanel';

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

describe('ControlledWriteClient Wave 2 — 全量写方法幂等键、错误码与断线/撤权硬锁', () => {
  it('blocks Wave 2 write endpoints immediately when connectionLocked or revoked', async () => {
    const fetchMock = vi.fn();
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    let locked = true;
    let revoked = false;
    const client = new ControlledWriteClient({
      authClient: auth,
      fetchImpl: fetchMock,
      getGuardState: () => ({ isConnectionLocked: locked, isRevoked: revoked }),
    });

    await expect(
      client.requestHandover('TASK-1024', {
        expected_state_version: 9,
        repo_keys: ['shop-web'],
        reason: '人工修复',
      }),
    ).rejects.toMatchObject({ code: 'CLIENT_CONNECTION_LOCKED' });
    await expect(
      client.verifyOpsSafeStop('TASK-1024', 'RUN-1', {
        no_external_write_verified: true,
        termination_evidence_ref: 'inc-1',
        verification_note: 'verified',
      }),
    ).rejects.toMatchObject({ code: 'CLIENT_CONNECTION_LOCKED' });
    expect(fetchMock).not.toHaveBeenCalled();

    locked = false;
    revoked = true;
    await expect(
      client.executeSimulatedDelivery('TASK-1024', {
        expected_state_version: 9,
        decision_id: 'DEC-SIM',
        preflight_id: 'PRE-1',
        binding_hash: 'sha256:abc',
      }),
    ).rejects.toMatchObject({ code: 'PERMISSION_REVOKED' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('sends unique Idempotency-Key across all Wave 2 write endpoints', async () => {
    const keys: string[] = [];
    const paths: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      keys.push(headers['Idempotency-Key'] ?? '');
      paths.push(url);
      expect(init?.credentials).toBe('include');
      return new Response(JSON.stringify({ ok: true, operation_id: 'op-w2' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const client = new ControlledWriteClient({ authClient: auth, fetchImpl: fetchMock });

    await client.requestHandover('TASK-1024', {
      expected_state_version: 9,
      repo_keys: ['shop-web'],
      reason: '修复 A3',
    });
    await client.returnHandover('TASK-1024', {
      expected_state_version: 10,
      change_summary: '已修完并停写',
    });
    await client.submitTaskOperation('TASK-1024', {
      expected_state_version: 11,
      action: 'PAUSE',
      reason: '临时核对',
    });
    await client.submitReviewObjections('TASK-1024', 'REVW-1', {
      expected_state_version: 12,
      items: [{ issue_id: 'ISS-1', facts: '已有单测', testcase_ref: 'TC-1', rationale: '误报' }],
    });
    await client.runDeliveryPreflight('TASK-1024');
    await client.executeSimulatedDelivery('TASK-1024', {
      expected_state_version: 12,
      decision_id: 'DEC-SIM',
      preflight_id: 'PRE-1',
      binding_hash: 'sha256:abc',
    });
    await client.verifyOpsSafeStop('TASK-1024', 'RUN-1', {
      no_external_write_verified: true,
      termination_evidence_ref: 'ops://inc-1',
      verification_note: '容器已销毁',
    });
    await client.verifyQuarantineCopy('ART-QUAR-1', {
      replacement_artifact_id: 'ART-CLEAN-1',
      step_id: 'step-2',
      tested_commits_hash: 'sha256:test',
      passed: true,
      review_note: '脱敏核验通过',
    });

    expect(paths).toHaveLength(8);
    expect(new Set(keys).size).toBe(8);
  });
});

describe('BlockedDecisionPanel — 三类开发期受阻结构化确认与 409 刷新重核', () => {
  it('renders ADD_REPO_CONFIRM with missing write grant lock and 409 conflict refresh', async () => {
    const user = userEvent.setup();
    const onResolve = vi.fn().mockResolvedValue(undefined);
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    const err409 = normalizeApiError(409, {
      error: {
        code: 'STALE_STATE_VERSION',
        message: '任务版本已更新',
        details: { current_state_version: 10, current_todo_version: 3 },
      },
    });

    render(
      <BlockedDecisionPanel
        task={baseTask}
        decision={{
          id: 'DEC-ADD-REPO',
          decision_type: 'ADD_REPO_CONFIRM',
          title: '增补 order-api 进入修改范围',
          todo_version: 2,
          binding_hash: 'sha256:addrepo',
          context: {
            add_repo: {
              repo_key: 'order-api',
              baseline_sha: '87ca410',
              reason: '需同步增加精确订单号过滤',
              impact_scope: '仅限订单查询接口',
              plan_diff: '新增 exact_order_no 过滤分支',
              extra_testcases: [{ id: 'TC-ADD-1', title: '后端精确匹配', expected_result: '返回 1 条' }],
              repo_grants: [{ repo_key: 'order-api', has_write_grant: false }],
              range_confirmed: false,
            },
          },
        }}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={err409}
        onResolve={onResolve}
        onRefreshState={onRefresh}
      />,
    );

    expect(screen.getByTestId('blocked-panel-add-repo')).toBeInTheDocument();
    expect(screen.getByTestId('add-repo-missing-grant-notice')).toBeInTheDocument();
    expect(screen.getByTestId('add-repo-confirm-btn')).toBeDisabled();

    await user.click(screen.getByTestId('blocked-conflict-refresh-btn'));
    expect(onRefresh).toHaveBeenCalledTimes(1);

    await user.type(screen.getByTestId('add-repo-reason-input'), '原前端即可完成');
    await user.click(screen.getByTestId('add-repo-reject-btn'));
    expect(onResolve).toHaveBeenCalledWith('DEC-ADD-REPO', 'REJECT', '原前端即可完成', {
      repo_key: 'order-api',
    });
  });

  it('requires explicit strategy selection on UNKNOWN_IMPACT baseline and option+rationale on BIZ_IMPACT', async () => {
    const user = userEvent.setup();
    const onResolve = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <BlockedDecisionPanel
        task={baseTask}
        decision={{
          id: 'DEC-BASE',
          decision_type: 'BASELINE_IMPACT_CONFIRM',
          title: 'shop-web 目标基线前进影响确认',
          todo_version: 3,
          binding_hash: 'sha256:base',
          context: {
            baseline_impact: {
              impact_level: 'UNKNOWN_IMPACT',
              repo_changes: [
                {
                  repo_key: 'shop-web',
                  old_baseline: 'a31f02c',
                  new_baseline: 'c91e40b',
                  affected_commits: ['c91e40b'],
                  affected_files: ['src/OrderList.tsx'],
                  diff_summary: '分页重构',
                },
              ],
              plan_adjustment_summary: '对齐新分页参数',
              affected_testcases: ['TC-2'],
            },
          },
        }}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onResolve={onResolve}
        onRefreshState={vi.fn()}
      />,
    );

    expect(screen.getByTestId('baseline-impact-level')).toHaveTextContent('影响不明');
    expect(screen.getByTestId('baseline-submit-btn')).toBeDisabled();
    await user.click(screen.getByTestId('baseline-strategy-adjust'));
    expect(screen.getByTestId('baseline-submit-btn')).toBeEnabled();
    await user.click(screen.getByTestId('baseline-submit-btn'));
    expect(onResolve).toHaveBeenCalledWith('DEC-BASE', 'CONFIRM_ADJUSTMENT', undefined, {
      sync_strategy: 'CONFIRM_ADJUSTMENT',
      confirmed_extra_tests: ['TC-2'],
    });

    rerender(
      <BlockedDecisionPanel
        task={baseTask}
        decision={{
          id: 'DEC-BIZ',
          decision_type: 'BIZ_IMPACT_CONFIRM',
          title: '售后退款检索跨业务影响评估',
          todo_version: 4,
          binding_hash: 'sha256:biz',
        }}
        connectionLocked={false}
        isViewingHistory={false}
        readOnly={false}
        writeBusy={false}
        writeError={null}
        onResolve={onResolve}
        onRefreshState={vi.fn()}
      />,
    );

    expect(screen.getByTestId('biz-submit-btn')).toBeDisabled();
    await user.click(screen.getByTestId('biz-option-opt-compat'));
    await user.type(screen.getByTestId('biz-rationale-input'), '保持售后向后兼容');
    await user.click(screen.getByTestId('biz-submit-btn'));
    expect(onResolve).toHaveBeenCalledWith('DEC-BIZ', 'SELECT_OPTION', '保持售后向后兼容', {
      selected_option_id: 'opt-compat',
      confirmed_extra_tests: ['TC-COMPAT-1 既有兼容路径回归'],
    });
  });
});

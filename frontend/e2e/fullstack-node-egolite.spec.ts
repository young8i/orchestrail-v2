import { expect, test, type Page } from '@playwright/test';
import { installFullstackNodeEgoLiteMock } from './fullstackNodeEgoLiteMock';

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

test.describe('Orchestrail V2 全栈 7+1、独立执行节点与 Ego Lite 契约 E2E（双视口 + 键盘 A11y）', () => {
  test('管理中心 7+1 探针、旧 6 项降级、懒加载执行节点表与治理 [优雅下线] 门禁', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installFullstackNodeEgoLiteMock(page, { role: 'ops' });

    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=admin');
      await page.locator('[data-capability-tab="infra"]').click();

      await expect(page.getByTestId('infra-ready-count-chip')).toContainText('8/8 READY');
      await expect(page.getByTestId('infra-probe-status-execution_node')).toHaveAttribute('data-status', 'READY');
      await expect(page.getByTestId('infra-probe-status-browser_runner')).toHaveAttribute('data-status', 'READY');
      await expect(page.getByTestId('execution-node-row-mn01-node-01')).toBeVisible();
      await assertNoHorizontalOverflow(page, `${vp.name} admin-7+1-nodes`);

      const bodyText = await page.locator('body').innerText();
      expect(bodyText).not.toContain('glpat-e2e-never-leak');
      expect(bodyText).not.toContain('s3-e2e-never-leak');
      expect(await page.getByRole('button', { name: /代办|自动合并/ }).count()).toBe(0);
    }

    // 治理角色执行 [优雅下线] 二次确认
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId('drain-node-btn-mn01-node-01').click();
    await expect(page.getByTestId('drain-node-confirm-modal')).toBeVisible();
    await page.getByTestId('drain-node-reason-input').fill('升级独立执行节点容器');
    await page.getByTestId('confirm-drain-node-btn').click();
    await expect(page.getByTestId('execution-node-status-mn01-node-01')).toHaveAttribute('data-status', 'DRAINING');
    expect(state.drainCalls).toHaveLength(1);

    // 旧 6 项后端响应降级：第 7、8 项平静展示 NOT_CONFIGURED
    state.legacySixProbes = true;
    await page.getByTestId('infra-readiness-refresh-btn').click();
    await expect(page.getByTestId('infra-probe-status-execution_node')).toHaveAttribute('data-status', 'NOT_CONFIGURED');
    await expect(page.getByTestId('infra-probe-status-browser_runner')).toHaveAttribute('data-status', 'NOT_CONFIGURED');

    // 普通研发严禁可见基础设施与节点表
    state.role = 'dev';
    await page.goto('/?view=admin');
    expect(await page.locator('[data-capability-tab="infra"]').count()).toBe(0);
    expect(await page.getByTestId('admin-execution-nodes-panel').count()).toBe(0);
    expect(errors).toEqual([]);
  });

  test('执行节点状态条、Ego Lite 三态抽屉键盘 Focus Trap/Esc、脱敏截图方向键与隔离件禁入口', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installFullstackNodeEgoLiteMock(page, {
      browserRunnerMode: 'ego_lite',
      browserError: {
        code: 'EGO_LITE_USER_TAKEOVER',
        message: '检测到用户接管登录页，已暂停自动化',
        runner_mode: 'ego_lite',
        retryable: true,
        auto_retry_suppressed: true,
        counts_against_fix_limit: false,
        interrupted_ac_id: 'A1',
        task_space_name: 'orchestrail-run3096-r1',
        profile_policy: 'ISOLATED_EPHEMERAL',
      },
    });

    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=task&task=TASK-3096');

      await expect(page.getByTestId('execution-node-status-bar')).toBeVisible();
      await expect(page.getByTestId('dispatch-mode-chip')).toContainText('Temporal');
      await expect(page.getByTestId('browser-runner-badge').first()).toContainText('Ego Lite');
      await assertNoHorizontalOverflow(page, `${vp.name} task-node-egolite`);

      // 打开懒加载 Ego Lite 接管抽屉并校验 Focus Trap + Esc 关闭
      await page.getByTestId('open-egolite-drawer-btn').click();
      await expect(page.getByTestId('egolite-takeover-drawer')).toBeVisible();
      await expect(page.getByTestId('drawer-no-fix-deduct-badge')).toContainText('未扣除 3 轮自动修复次数');
      await page.keyboard.press('Tab');
      const focusInsideDrawer = await page.evaluate(() =>
        Boolean(document.activeElement?.closest('[data-testid="egolite-takeover-drawer"]')),
      );
      expect(focusInsideDrawer).toBe(true);
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('egolite-takeover-drawer')).toHaveCount(0);
    }

    // 点击主按钮 [已完成操作，交回并续测] 触发 operations RETRY
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByTestId('open-egolite-drawer-btn').click();
    await page.getByTestId('egolite-handback-resume-btn').click();
    expect(state.operationsSubmitted.some((op) => op.action === 'RETRY')).toBe(true);

    // 验证 EGO_LITE_UNAVAILABLE（零静默降级为 Playwright）与 EXECUTION_NODE_OFFLINE（不静默迁移）
    state.nodeStatus = 'OFFLINE';
    state.nodeError = {
      code: 'EXECUTION_NODE_OFFLINE',
      message: '绑定节点心跳超时',
      retryable: true,
      counts_against_fix_limit: false,
      last_heartbeat_at: '2026-12-29T09:20:00Z',
    };
    state.browserError = {
      code: 'EGO_LITE_UNAVAILABLE',
      message: 'Ego Lite 守护进程未启动',
      runner_mode: 'ego_lite',
      retryable: true,
      counts_against_fix_limit: false,
      reason: 'CONNECT_FAILED',
    };
    await page.goto('/?view=task&task=TASK-3096');
    await expect(page.getByTestId('node-offline-alert')).toHaveAttribute('role', 'alert');
    await expect(page.getByTestId('node-offline-alert')).toContainText('绝不静默迁移');
    await page.getByTestId('open-egolite-drawer-btn').click();
    await expect(page.getByTestId('egolite-takeover-drawer')).toContainText('零静默降级为 Playwright');
    await page.keyboard.press('Escape');

    // 验证脱敏截图查看器（GET /v2/evidence/{id} + 方向键切图 + Esc 关闭）与隔离件红标禁入口
    await page.getByTestId('open-evidence-screenshots-btn-1-A1').click();
    await expect(page.getByTestId('evidence-screenshot-drawer')).toBeVisible();
    await expect(page.getByTestId('evidence-clean-badge')).toContainText('evidence-clean');
    await expect(page.getByTestId('evidence-screenshot-img')).toBeVisible();
    await page.keyboard.press('ArrowRight');
    await expect(page.getByTestId('evidence-screenshot-drawer')).toContainText('(2/2 · ART-E2E-2)');
    expect(Array.from(new Set(state.evidenceFetches))).toEqual(['ART-E2E-1', 'ART-E2E-2']);
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('evidence-screenshot-drawer')).toHaveCount(0);

    // 隔离原件红标禁入口且零泄露正文
    await expect(page.getByTestId('quarantined-ac-badge-1-A2')).toContainText('1 份原件已隔离');
    expect(await page.getByTestId('open-evidence-screenshots-btn-1-A2').count()).toBe(0);
    const pageText = await page.locator('body').innerText();
    expect(pageText).not.toContain('RAW_QUARANTINE_BODY_MUST_NEVER_LEAK');

    // 负向红线断言（V2-019 / V2-096 / V2-056 / V2-058）
    expect(await page.getByRole('button', { name: /自动合并|降级为模拟/ }).count()).toBe(0);
    for (const forbidden of ['刷新外部摘要', '取消中重做草稿', '沿用旧改动']) {
      expect(pageText).not.toContain(forbidden);
    }

    expect(errors).toEqual([]);
  });

  test('422 REAL_DELIVERY_NOT_ENABLED 阻断、SSE execution_node_updated 与 permission_invalidated 最高优先级', async ({ page }) => {
    const pageErrors: string[] = [];
    const unexpectedConsoleErrors: string[] = [];
    page.on('pageerror', (e) => pageErrors.push(String(e)));
    page.on('console', (m) => {
      if (m.type() === 'error' && !m.text().includes('status of 422')) {
        unexpectedConsoleErrors.push(m.text());
      }
    });

    const state = await installFullstackNodeEgoLiteMock(page, {
      deliveryMode: 'REAL',
      realDeliveryNotEnabled: true,
    });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-3096');

    await page.locator('[data-task-tab="delivery"]').click();
    await page.getByTestId('run-delivery-preflight-btn').click();
    await expect(page.getByTestId('real-delivery-not-enabled-alert')).toHaveAttribute('role', 'alert');
    await expect(page.getByTestId('real-delivery-not-enabled-alert')).toContainText('绝不静默降级为模拟完成');

    // SSE 推送 execution_node_updated 后紧跟 permission_invalidated -> 最高优先级立即清空受限 DOM
    state.ssePushNodeAndRevoke = true;
    await page.goto('/?view=task&task=TASK-3096');
    await expect(page.getByTestId('revoked-placeholder-view')).toBeVisible();
    await expect(page.getByTestId('execution-node-status-bar')).toHaveCount(0);
    expect(pageErrors).toEqual([]);
    expect(unexpectedConsoleErrors).toEqual([]);
  });
});

import { expect, test, type Page } from '@playwright/test';
import { installWave3ContractMock } from './wave3aMockServer';

const FORBIDDEN_V2_4_PATTERNS = [
  '刷新摘要',
  '刷新外部摘要',
  '取消中重做草稿',
  '沿用旧改动',
  '逐项沿用旧改动',
];

async function assertComplianceRedlines(page: Page) {
  const bodyText = await page.locator('body').innerText();
  for (const forbidden of FORBIDDEN_V2_4_PATTERNS) {
    expect(bodyText, `严禁出现 V2-4 后移项文案: ${forbidden}`).not.toContain(forbidden);
  }
  expect(
    await page.getByRole('button', { name: /自动合并|立即合并|合并 MR|降级至最新分支|用最新分支启动/ }).count(),
  ).toBe(0);
}

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

test.describe('Orchestrail V2-3 Wave 3A 契约 Mock 全流程 E2E', () => {
  test('真实交付五重区隔、DELIVERY_CONFIRM_REAL、首次写入前 stop 与幂等键唯一性', async ({ page }) => {
    const mock = await installWave3ContractMock(page, 'real_delivery_confirm');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    await expect(page.getByTestId('task-top-real-delivery-banner')).toContainText('真实受控交付');
    await expect(page.getByTestId('decision-card-real-commitment')).toContainText('本平台绝不自动合并');

    await page.locator('[data-task-tab="delivery"]').click();
    await expect(page.getByTestId('real-delivery-mode-banner')).toBeVisible();
    await expect(page.getByTestId('no-auto-merge-commitment')).toContainText('本平台绝不自动合并');
    await expect(page.getByTestId('approval-24h-clock')).toBeVisible();

    // 1. 首次写入前停止（先测 409 STOP_REQUIRES_RECONCILIATION 再测成功停止）
    mock.setStopReturnsConflict(true);
    await page.getByTestId('open-stop-before-write-btn').click();
    await page.getByTestId('stop-delivery-reason-input').fill('需复核配置项');
    await page.getByTestId('confirm-stop-before-write-btn').click();
    await expect(page.getByTestId('stop-requires-reconcile-alert')).toContainText(
      'STOP_REQUIRES_RECONCILIATION',
    );

    mock.setStopReturnsConflict(false);
    await page.getByTestId('confirm-stop-before-write-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('已在首次外部写入前停止');

    // 2. 预检 + 确认真实交付执行
    await page.getByTestId('run-delivery-preflight-btn').click();
    await expect(page.getByTestId('execute-real-delivery-btn')).toBeEnabled();
    await page.getByTestId('execute-real-delivery-btn').click();
    await expect(page.getByTestId('real-delivery-result-summary')).toContainText('ALL_VERIFIED');

    const keys = mock.getIdempotencyKeys();
    expect(keys.length).toBeGreaterThanOrEqual(4);
    expect(new Set(keys).size).toBe(keys.length);
    await assertComplianceRedlines(page);
  });

  test('WRITE_UNKNOWN 琥珀锁止对账与部分交付安全终止（含 Escape 键盘关闭）', async ({ page }) => {
    await installWave3ContractMock(page, 'write_unknown_reconcile');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');
    await page.locator('[data-task-tab="delivery"]').click();

    // 1. WRITE_UNKNOWN 琥珀锁止：仅允许只读对账，无重试按钮
    await expect(page.getByTestId('write-unknown-lock-banner')).toHaveAttribute('role', 'alert');
    await expect(page.getByTestId('repo-status-order-api')).toContainText('写入未知 · 已锁止');
    expect(await page.getByRole('button', { name: /重试推送|重复推送/ }).count()).toBe(0);

    // 2. 点击只读对账 -> CONFIRMED_NOT_APPLIED -> 解锁部分交付恢复卡
    await page.getByTestId('reconcile-repo-btn-order-api').click();
    await expect(page.getByTestId('partial-delivery-recovery-card')).toBeVisible();

    // 3. 打开部分交付安全终止弹窗 -> Escape 关闭 -> 重新打开并完整提交
    await page.getByTestId('open-terminate-partial-btn').click();
    await expect(page.getByTestId('terminate-partial-modal')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('terminate-partial-modal')).toHaveCount(0);

    await page.getByTestId('open-terminate-partial-btn').click();
    await page.getByTestId('terminate-partial-reason-input').fill('外部依赖变更暂缓');
    await page.getByTestId('ack-legacy-mr-shop-web').check();
    await page.getByTestId('terminate-partial-plan-input').fill('人工将 !83 标为 Draft');
    await page.getByTestId('confirm-terminate-partial-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('已安全终止部分交付');
    await assertComplianceRedlines(page);
  });

  test('三合一验收工作区、只读刷新合并状态、24h 原版重启与 D4 快照不可还原阻塞', async ({ page }) => {
    const mock = await installWave3ContractMock(page, 'acceptance_three_in_one');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    await expect(page.getByTestId('task-overdue-badge')).toContainText('逾期 · 已等 11 天');
    await page.locator('[data-task-tab="acceptance"]').click();
    await expect(page.getByTestId('acceptance-three-in-one-strip')).toBeVisible();
    await expect(page.getByTestId('acceptance-overdue-banner')).toContainText('逾期 · 已等 11 天');

    // 1. 只读刷新合并状态（严禁自动合并，外部已合并仍待本人验收）
    await page.getByTestId('acceptance-refresh-all-mr-btn').click();
    await expect(page.getByTestId('merge-state-shop-web')).toContainText('已合并');

    // 2. 停服态触发 422 SNAPSHOT_RESTORE_UNAVAILABLE -> 深红阻塞卡且绝无降级按钮（D4）
    mock.setSnapshotUnavailable(true);
    await expect(page.getByTestId('lease-state-stopped-expired')).toBeVisible();
    await page.getByTestId('restart-original-service-btn').click();
    await expect(page.getByTestId('lease-state-restore-blocked')).toHaveAttribute('role', 'alert');
    await expect(page.getByTestId('lease-state-restore-blocked')).toContainText(
      'SNAPSHOT_RESTORE_UNAVAILABLE',
    );
    await expect(page.getByTestId('restart-original-service-btn')).toHaveCount(0);
    await assertComplianceRedlines(page);

    // 3. 退回原版补场景修复
    await page.getByTestId('open-acceptance-reject-btn').click();
    await page.getByTestId('reject-repro-steps-input').fill('列表第 2 页查精确订单号');
    await page.getByTestId('reject-expected-input').fill('返回 1 条订单');
    await page.getByTestId('reject-actual-input').fill('空列表');
    await page.getByTestId('confirm-acceptance-reject-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('决定已生效');
  });

  test('再交付原 MR 四分支（含他人提交深红停顿卡）、已结案重开、90d/365d 留存与双视口/A11y', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    page.on('pageerror', (e) => errors.push(String(e)));

    const mock = await installWave3ContractMock(page, 'redelivery_four_branches');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');
    await page.locator('[data-task-tab="delivery"]').click();
    await page.getByTestId('run-delivery-preflight-btn').click();

    // 1. 原 MR 四分支全部渲染 + 他人提交深红停顿卡硬禁用交付确认按钮
    await expect(page.getByTestId('branch-card-shop-web')).toHaveAttribute('data-branch-type', 'UPDATE_OPEN_MR');
    await expect(page.getByTestId('branch-card-order-api')).toHaveAttribute('data-branch-type', 'CREATE_AFTER_MERGED');
    await expect(page.getByTestId('branch-card-pay-svc')).toHaveAttribute('data-branch-type', 'CREATE_AFTER_CLOSED');
    await expect(page.getByTestId('branch-card-promo-svc')).toHaveAttribute('data-branch-type', 'BLOCKED_EXTERNAL_COMMITS');
    await expect(page.getByTestId('execute-real-delivery-btn')).toBeDisabled();

    // 2. 已结案任务重开 + 90d/365d 证据留存到期占位
    mock.setScenario('completed_reopen_retention');
    await page.goto('/?view=task&task=TASK-1024');
    await expect(page.getByTestId('retention-expired-placeholder')).toContainText('普通访问期（结案后 90 天）已到期');
    await expect(page.getByTestId('open-reopen-task-btn')).toBeVisible();
    await page.getByTestId('open-reopen-task-btn').click();
    await expect(page.getByTestId('reopen-task-modal')).toBeVisible();
    await page.getByTestId('reopen-unmerged-ack-checkbox').check();
    await page.getByTestId('reopen-reason-input').fill('线上复查发现漏单');
    await page.getByTestId('confirm-reopen-task-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('已重开任务');

    // 3. 双视口（1440×900 & 390×844）零横向溢出 + 移动端「证据先于决定」顺序核验 + 键盘 Tab 导航
    mock.setScenario('acceptance_three_in_one');
    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=task&task=TASK-1024');
      await page.locator('[data-task-tab="acceptance"]').click();
      await page.waitForTimeout(150);
      await assertNoHorizontalOverflow(page, `${vp.name} acceptance`);
      await assertComplianceRedlines(page);
      if (vp.width === 390) {
        const evidenceBox = await page.getByTestId('acceptance-evidence-first').boundingBox();
        const decisionBox = await page.getByTestId('acceptance-decision-panel').boundingBox();
        expect(evidenceBox && decisionBox && evidenceBox.y < decisionBox.y).toBe(true);
      }
      await page.keyboard.press('Tab');
    }

    expect(errors).toEqual([]);
  });
});

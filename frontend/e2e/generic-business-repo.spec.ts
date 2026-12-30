import { expect, test, type Page } from '@playwright/test';
import { installGenericBusinessRepoMock } from './genericBusinessRepoMock';

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

test.describe('Orchestrail V2 Wave R-3 通用 1..N 项目仓库、脱敏命令日志抽屉与 Ego 不可重试契约 E2E', () => {
  test('动态单仓/多仓项目切换、旧后端 404 回退 mall-core 与双视口零横向溢出', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installGenericBusinessRepoMock(page);

    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=project');

      await expect(page.getByTestId('project-space-title')).toContainText('医院病历管理系统');
      await expect(page.getByTestId('repo-topology-badge')).toContainText('单仓项目 · 1 个仓库');
      await expect(page.getByTestId('single-repo-branch')).toContainText('release/2.0');
      await expect(page.getByTestId('single-repo-node')).toContainText('mn01-node-01 · macOS');
      await expect(page.getByTestId('repo-transport-chip')).toContainText('10.67.76.72:8888');
      await expect(page.getByTestId('project-command-profile-summary')).toContainText('mvn -B test');
      await assertNoHorizontalOverflow(page, `${vp.name} project-single-repo`);

      // 切换至多仓项目 mall-core
      await page.getByTestId('project-space-selector').selectOption('mall-core');
      await expect(page.getByTestId('project-space-title')).toContainText('核心商城项目');
      await expect(page.getByTestId('repo-topology-badge')).toContainText('多仓项目 · 2 个仓库');
      await expect(page.getByTestId('multi-repo-grid')).toBeVisible();
      await assertNoHorizontalOverflow(page, `${vp.name} project-multi-repo`);

      // 切回单仓并核验提单页动态项目下拉与仓库摘要
      await page.goto('/?view=create');
      await expect(page.getByTestId('composer-project-select')).toHaveValue('hospital-case-management');
      await expect(page.getByTestId('single-repo-focus-card')).toBeVisible();
      await assertNoHorizontalOverflow(page, `${vp.name} composer-single-repo`);
    }

    // 正常流零控制台错误
    expect(errors).toEqual([]);

    // 验证旧后端 GET /v2/projects 404 时优雅回退 mall-core 且零页面错误
    const pageErrorsOn404: string[] = [];
    page.on('pageerror', (e) => pageErrorsOn404.push(String(e)));
    const callsBefore = state.projectsCalls;
    state.legacyProjects404 = true;
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=project');
    await expect(page.getByTestId('project-space-title')).toContainText('核心商城项目');
    await expect(page.getByTestId('topbar-project-breadcrumb')).toContainText('核心商城项目');
    expect(state.projectsCalls).toBeGreaterThan(callsBefore);
    expect(pageErrorsOn404).toEqual([]);
  });

  test('单仓写授权与禁 ADD_REPO、无预览验收与真实分支、懒加载 CommandLogDrawer 与 Ego 不可重试保留现场（双视口 + A11y + 负向断言）', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installGenericBusinessRepoMock(page, { egoNonRetryable: true });

    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=task&task=TASK-HOSP-1');

      // 1. Ego Lite retryable === false：保留现场按钮与抽屉无交回主按钮
      await expect(page.getByTestId('browser-error-summary-banner')).toContainText('（不可自动交回 · 请保留现场）');
      await expect(page.getByTestId('open-egolite-drawer-btn')).toContainText('保留现场并联系维护者（查看详情）');
      await page.getByTestId('open-egolite-drawer-btn').click();
      await expect(page.getByTestId('egolite-takeover-drawer')).toBeVisible();
      await expect(page.getByTestId('egolite-non-retryable-notice')).toContainText('当前状态不可自动交回续测，请保留现场并联系维护者处理');
      await expect(page.getByTestId('egolite-handback-resume-btn')).toHaveCount(0);
      await expect(page.getByTestId('drawer-no-fix-deduct-badge')).toContainText('未扣除 3 轮自动修复次数');
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('egolite-takeover-drawer')).toHaveCount(0);

      // 2. 命令步骤状态条 + 懒加载 CommandLogDrawer（Focus Trap / Esc 归还焦点 / 脱敏）
      await expect(page.getByTestId('cmd-step-status-1-step-build')).toContainText('! 环境失败 · 不扣次');
      await expect(page.getByTestId('cmd-step-status-1-step-unit')).toContainText('✓ 通过');
      await expect(page.getByTestId('cmd-step-quarantined-1-step-lint')).toContainText('日志已隔离（普通入口禁看）');

      const logTrigger = page.getByTestId('open-cmd-log-btn-1-step-build');
      await logTrigger.click();
      await expect(page.getByTestId('command-log-drawer')).toBeVisible();
      await expect(page.getByTestId('command-log-content')).toContainText('Building hospital_case_management');
      const drawerText = await page.getByTestId('command-log-drawer').innerText();
      expect(drawerText).not.toContain('glpat-e2e-never-leak');

      await page.keyboard.press('Tab');
      const focusInsideLog = await page.evaluate(() =>
        Boolean(document.activeElement?.closest('[data-testid="command-log-drawer"]')),
      );
      expect(focusInsideLog).toBe(true);
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('command-log-drawer')).toHaveCount(0);
      const focusedBackToTrigger = await page.evaluate(() =>
        document.activeElement?.getAttribute('data-testid'),
      );
      expect(focusedBackToTrigger).toBe('open-cmd-log-btn-1-step-build');

      await assertNoHorizontalOverflow(page, `${vp.name} task-overview-command-log`);

      // 3. 切换至「变更与验证」核验单仓写授权强确认卡与禁 ADD_REPO
      await page.locator('[data-task-tab="verify"]').click();
      await expect(page.getByTestId('single-repo-write-grant-card')).toBeVisible();
      await expect(page.getByTestId('submit-repo-write-grants-btn')).toContainText(
        '确认授予 hospital_case_management 本版本隔离写权',
      );
      await page.getByTestId('toggle-impact-form-btn').click();
      await expect(page.getByTestId('single-repo-add-repo-disabled-note')).toContainText('当前项目为单仓结构');
      await assertNoHorizontalOverflow(page, `${vp.name} task-verify-single-repo`);

      // 4. 切换至「三合一验收」核验 HEADLESS_CHECKS_ONLY 诚实态与真实 target_branch
      await page.locator('[data-task-tab="acceptance"]').click();
      await expect(page.getByTestId('headless-acceptance-notice')).toContainText('无可视化预览（仅构建与单测验收）');
      await expect(page.getByTestId('strip-open-preview-link')).toHaveCount(0);
      await expect(page.getByTestId('strip-lease-clock')).toHaveCount(0);
      await expect(page.getByTestId('lease-state-headless')).toBeVisible();
      await expect(page.getByTestId('acceptance-workspace-panel')).toContainText('release/2.0');
      await assertNoHorizontalOverflow(page, `${vp.name} task-acceptance-headless`);

      // 5. V2-4 后移项与 V2-019 自动 Merge 负向断言
      const bodyText = await page.locator('body').innerText();
      expect(bodyText).not.toContain('主动刷新外部来源');
      expect(bodyText).not.toContain('取消中保存重做草稿');
      expect(bodyText).not.toContain('逐项沿用旧改动');
      expect(await page.getByRole('button', { name: /自动合并|立即合并|Merge MR/i }).count()).toBe(0);
    }

    // 提交单仓写授权验证
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.locator('[data-task-tab="verify"]').click();
    await page.getByTestId('repo-grant-reason-input').fill('核对单仓范围与基线无误');
    await page.getByTestId('submit-repo-write-grants-btn').click();
    await expect.poll(() => state.grantedRepos).toEqual(['hospital_case_management']);

    expect(errors).toEqual([]);
  });
});

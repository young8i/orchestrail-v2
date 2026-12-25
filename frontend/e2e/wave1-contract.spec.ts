import { expect, test, type Page } from '@playwright/test';
import { installWave1ContractMock } from './wave1MockServer';

const FORBIDDEN_V2_4_PATTERNS = [
  '刷新摘要',
  '刷新外部摘要',
  '取消中重做草稿',
  '沿用旧改动',
  '逐项沿用旧改动',
];

async function assertNoDeferredV24Controls(page: Page) {
  const bodyText = await page.locator('body').innerText();
  for (const forbidden of FORBIDDEN_V2_4_PATTERNS) {
    expect(bodyText, `禁止出现 V2-4 后移项文案: ${forbidden}`).not.toContain(forbidden);
  }
}

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(() => {
    return document.documentElement.scrollWidth - document.documentElement.clientWidth;
  });
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

test.describe('Orchestrail V2 Wave 1 契约 Mock 全流程 E2E', () => {
  test('工作台搜索、状态筛选、分页与跨入口待办计数同步', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    page.on('pageerror', (e) => errors.push(String(e)));

    await installWave1ContractMock(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');

    await expect(page.getByTestId('view-workbench')).toBeVisible();
    // 跨入口待办数同步（工作台、侧边栏、顶栏均为 1）
    await expect(page.getByTestId('workbench-inbox-count')).toHaveText('1');
    await expect(page.getByTestId('sidebar-inbox-count')).toHaveText('1');
    await expect(page.getByTestId('topbar-inbox-pill')).toContainText('1');

    // 分页：共 25 条，切到第 2 页看到第 2 页专属任务
    await expect(page.getByTestId('workbench-pagination')).toContainText('第 1 / 2 页');
    await page.getByTestId('pagination-next-btn').click();
    await expect(page.getByTestId('workbench-pagination')).toContainText('第 2 / 2 页');
    await expect(page.getByText('分页第二页专属核验任务')).toBeVisible();

    // 关键字搜索
    await page.getByTestId('workbench-search-input').fill('精确查询');
    await page.getByTestId('workbench-search-btn').click();
    await expect(page.getByText('订单列表按完整订单号精确查询')).toBeVisible();
    await expect(page.getByText('分页第二页专属核验任务')).toHaveCount(0);

    // 重置筛选 + 状态筛选（校验任务列表过滤掉非交付阶段任务，同时待办区不受列表筛选影响）
    await page.getByTestId('workbench-reset-filter-btn').click();
    await page.getByTestId('workbench-stage-filter').selectOption('待确认整单交付');
    await expect(page.locator('[data-task-row="TASK-1024"]')).toHaveCount(0);

    await assertNoDeferredV24Controls(page);
    expect(errors).toEqual([]);
  });

  test('提单草稿、未保存离开拦截、外部来源重复拆单提醒、422/428 准入受阻与显式继续', async ({ page }) => {
    const mock = await installWave1ContractMock(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/');

    await page.getByTestId('new-task-btn').click();
    await expect(page.getByTestId('view-task-composer')).toBeVisible();

    // 填标题触发未保存脏状态 -> 点击侧边栏触发离开拦截弹窗 -> Escape 关闭
    await page.getByTestId('composer-title-input').fill('新订单导出能力');
    await page.locator('[data-nav="project"]').click();
    await expect(page.getByTestId('unsaved-leave-dialog')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('unsaved-leave-dialog')).toHaveCount(0);

    // 外部来源手工登记 + 重复拆单提醒（严禁存在 V2-096 刷新摘要）
    await page.getByTestId('primary-source-id-input').fill('JIRA-4812');
    await page.getByTestId('check-duplicate-source-btn').click();
    await expect(page.getByTestId('duplicate-source-alert')).toBeVisible();
    await page.getByTestId('confirm-split-checkbox').check();
    await page.getByTestId('split-reason-input').fill('拆分为独立导出子任务');

    await assertNoDeferredV24Controls(page);

    // 填写目标与验收条件并保存草稿
    await page.getByTestId('composer-goal-input').fill('按筛选条件导出 CSV');
    await page.getByTestId('ac-title-0').fill('仅导出命中行');
    await page.getByTestId('ac-expected-0').fill('CSV 行数与列表命中数一致');
    await page.getByTestId('save-draft-btn').click();
    await expect(page.getByTestId('draft-saved-banner')).toContainText('草稿已保存（TASK-2001');

    // 模拟 422 ADMISSION_BLOCKED 结构化缺项高亮
    mock.injectNextSubmit422(['项目目标边界缺少安全说明', '目标仓库写权限待同步']);
    await page.getByTestId('submit-initial-revision-btn').click();
    await expect(page.getByTestId('composer-error-banner')).toContainText('ADMISSION_BLOCKED');
    await expect(page.getByTestId('preview-server-missing')).toContainText('项目目标边界缺少安全说明');
    await expect(page.getByTestId('field-error-goal')).toContainText('目标范围描述过短');

    // 模拟 428 SOFT_BUDGET_APPROVAL_REQUIRED 软预算受阻提示
    mock.injectNextSubmit428();
    await page.getByTestId('submit-initial-revision-btn').click();
    await expect(page.getByTestId('composer-soft-budget-banner')).toContainText(
      'SOFT_BUDGET_APPROVAL_REQUIRED',
    );

    // 受阻解除后显式点击「确认条件已就绪，进入规划」
    await page.getByTestId('composer-resume-admission-btn').click();
    await expect(page.getByTestId('view-task-detail')).toBeVisible();
    await expect(page.getByTestId('task-write-notice')).toContainText('已受理进入只读规划');

    // 验证每次写操作都携带了唯一 Idempotency-Key
    const keys = mock.getIdempotencyKeys();
    expect(keys.length).toBeGreaterThanOrEqual(4);
    expect(new Set(keys).size).toBe(keys.length);
  });

  test('历史版本只读横幅、下一版草稿与正式切版、方案用例编辑/409冲突/重拟Diff/仅补步骤与强绑定确认', async ({ page }) => {
    const mock = await installWave1ContractMock(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    await expect(page.getByTestId('view-task-detail')).toBeVisible();

    // 1. 切换历史版本 v1 -> 展示历史版本只读横幅并禁用所有决策按钮
    await page.getByTestId('revision-switcher').selectOption('REV-1024-1');
    await expect(page.getByTestId('history-revision-banner')).toContainText('正在查看历史需求版本 v1');
    await expect(page.locator('[data-decision-action="primary"]')).toBeDisabled();

    // 返回当前版本 v2
    await page.getByTestId('return-current-revision-btn').click();
    await expect(page.getByTestId('history-revision-banner')).toHaveCount(0);

    // 2. 进入「方案与用例」Tab -> 编辑用例递增 todo_version
    await page.locator('[data-task-tab="plan"]').click();
    await expect(page.getByTestId('plan-and-testcase-editor')).toBeVisible();
    await page.getByTestId('tc-steps-A1').fill('打开订单列表\n输入 ORD-9001\n点击查询并校验条数');
    await page.getByTestId('save-testcases-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('待办版本 #3');

    // 3. 模拟 409 STALE_STATE_VERSION 冲突 -> 展示最新版本号与一键刷新，保留输入
    mock.injectNextResolve409();
    await page.locator('[data-decision-action="secondary"]').click();
    await page.getByTestId('reject-replan-reason-input').fill('需补充不存在订单号异常用例');
    await page.getByTestId('confirm-reject-replan-btn').click();
    await expect(page.getByTestId('decision-error-box')).toContainText('STALE_STATE_VERSION');
    await expect(page.getByTestId('reject-replan-reason-input')).toHaveValue('需补充不存在订单号异常用例');
    await page.getByTestId('conflict-refresh-btn').click();

    // 4. 刷新后退回重拟成功 -> 展示方案 1 vs 方案 2 Diff 对照视图
    await page.getByTestId('confirm-reject-replan-btn').click();
    await expect(page.getByTestId('toggle-plan-diff-btn')).toBeVisible();
    await page.getByTestId('toggle-plan-diff-btn').click();
    await expect(page.getByTestId('plan-diff-view')).toBeVisible();
    await expect(page.getByTestId('plan-diff-view')).toContainText('异常订单号明确区分未找到与接口错误');

    // 5. 一次强绑定确认方案、用例与首轮修改仓库（校验 ff1da0f Binding payload）
    await page.locator('[data-decision-action="primary"]').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('命令已受理');
    expect(mock.getLastResolveBody()).toMatchObject({
      action: 'CONFIRM',
      payload: {
        plan_version_id: 'PLAN-TASK-1024-2',
        testcase_digest: 'sha256:tc-digest-plan2',
        confirmed_repos: ['shop-web', 'order-api'],
        repo_baselines: {
          'shop-web': 'a31f02c',
          'order-api': '87ca410',
          'mall-gateway': '2c11f90',
        },
      },
    });
    // 跨入口待办计数实时归零
    await expect(page.getByTestId('topbar-inbox-pill')).toContainText('0');

    // 6. 开测前「仅补步骤」局部重确认流
    await page.getByTestId('toggle-steps-supplement-btn').click();
    await expect(page.getByTestId('steps-supplement-preserved-note')).toBeVisible();
    await page.getByTestId('tc-steps-A2').fill('点击清空条件\n核对分页回到第 1 页');
    await page.getByTestId('steps-supplement-reason').fill('补充核对分页重置行为');
    await page.getByTestId('submit-steps-supplement-btn').click();
    await expect(page.getByTestId('decision-card')).toContainText('重新确认变化的完整用例');
    await expect(page.getByTestId('decision-card')).toContainText('仅重确认变化用例：TC-2');

    // 7. 起草下一版需求草稿 + 正式切版二次确认（严禁 V2-058/V2-056）
    await page.getByTestId('toggle-next-revision-draft-btn').click();
    await page.getByTestId('save-next-draft-btn').click();
    await expect(page.getByTestId('next-revision-draft-badge')).toContainText('含 v3 草稿');
    await page.getByTestId('open-switch-revision-modal-btn').click();
    await expect(page.getByTestId('switch-revision-confirm-modal')).toBeVisible();
    await page.getByTestId('confirm-switch-revision-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('已正式切换到新版需求');

    await assertNoDeferredV24Controls(page);
  });

  test('项目空间可选检查配置（必做项锁定）与管理中心紧急停用二次确认、软预算放行', async ({ page }) => {
    await installWave1ContractMock(page);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=project');

    await expect(page.getByTestId('view-project')).toBeVisible();
    // 4 项必做门禁强制锁定不可关
    await expect(page.getByTestId('mandatory-switch-automated_test')).toBeDisabled();
    await expect(page.getByTestId('mandatory-switch-independent_review')).toBeDisabled();
    await expect(page.getByTestId('mandatory-switch-sanitization_guard')).toBeDisabled();
    await expect(page.getByTestId('mandatory-switch-owner_gate_confirm')).toBeDisabled();

    // 切换可选检查并发布新规则版本
    await page.getByTestId('optional-switch-sast_scan').click();
    await expect(page.getByTestId('policy-save-bar')).toBeVisible();
    await page.getByTestId('policy-change-reason-input').fill('大促前开启静态安全扫描');
    await page.getByTestId('publish-policy-btn').click();
    await expect(page.getByTestId('project-policy-version')).toHaveText('policy-v2.5');

    // 进入管理中心：应急停用二次确认弹窗 + 软预算放行审批（无他人任务代办按钮）
    await page.locator('[data-nav="admin"]').click();
    await expect(page.getByTestId('view-admin')).toBeVisible();
    expect(await page.getByRole('button', { name: /代办/ }).count()).toBe(0);

    await page.locator('[data-capability-tab="emergency"]').click();
    await page.getByTestId('open-emergency-halt-modal-btn').click();
    await expect(page.getByTestId('emergency-halt-confirm-modal')).toBeVisible();
    await expect(page.getByTestId('confirm-emergency-halt-btn')).toBeDisabled();

    await page.getByTestId('halt-reason-input').fill('应急演练停用 mall-core');
    await page.getByTestId('halt-confirm-text-input').fill('mall-core');
    await expect(page.getByTestId('confirm-emergency-halt-btn')).toBeEnabled();
    await page.getByTestId('confirm-emergency-halt-btn').click();
    await expect(page.locator('[data-halt-row="mall-core"]')).toContainText('停用生效中');

    // 解除停用二次确认 -> 刷新后 activeHalts 清空
    await page.getByTestId('release-halt-mall-core').click();
    await page.getByTestId('halt-reason-input').fill('演练完成恢复');
    await page.getByTestId('halt-confirm-text-input').fill('mall-core');
    await page.getByTestId('confirm-emergency-halt-btn').click();
    await expect(page.locator('[data-halt-row="mall-core"]')).toHaveCount(0);
    await expect(page.getByTestId('admin-write-notice')).toContainText('已解除紧急停用');

    // 软预算放行审批表单
    await page.locator('[data-capability-tab="ops"]').click();
    await page.getByTestId('budget-reason-input').fill('大促核心交易临时扩容');
    await page.getByTestId('submit-budget-override-btn').click();
    await expect(page.getByTestId('admin-write-notice')).toContainText('op-budget-ovr-01');

    await assertNoDeferredV24Controls(page);
  });

  test('双视口（1440×900 与 390×844）无横向溢出、零报错与键盘 A11y 验收', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    page.on('pageerror', (e) => errors.push(String(e)));

    await installWave1ContractMock(page);

    const viewports = [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ];

    for (const vp of viewports) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      for (const routePath of ['/', '/?view=create', '/?view=task&task=TASK-1024', '/?view=project', '/?view=admin']) {
        await page.goto(routePath);
        await page.waitForTimeout(150);
        await assertNoHorizontalOverflow(page, `${vp.name} ${routePath}`);
        await assertNoDeferredV24Controls(page);
      }
    }

    // 键盘 Tab / Enter / Escape A11y 验证
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=admin');
    const emergencyTab = page.locator('[data-capability-tab="emergency"]');
    await emergencyTab.focus();
    await page.keyboard.press('Enter');
    await expect(emergencyTab).toHaveAttribute('aria-selected', 'true');

    await page.getByTestId('open-emergency-halt-modal-btn').focus();
    await page.keyboard.press('Enter');
    const dialog = page.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute('aria-modal', 'true');
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);

    expect(errors).toEqual([]);
  });
});

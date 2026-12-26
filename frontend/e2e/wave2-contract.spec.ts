import { expect, test, type Page } from '@playwright/test';
import { installWave2ContractMock } from './wave2MockServer';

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
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

test.describe('Orchestrail V2 Wave 2 契约 Mock 全流程 E2E', () => {
  test('三类开发期受阻确认（增补仓库/409刷新、基线前进、跨业务影响）与幂等键校验', async ({ page }) => {
    const mock = await installWave2ContractMock(page, 'add_repo_blocked');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    // 1. 增补仓库确认 + 409 版本冲突一键刷新重核
    await expect(page.getByTestId('blocked-panel-add-repo')).toBeVisible();
    mock.injectNextResolve409();
    await page.getByTestId('add-repo-reason-input').fill('确认增补后端精确过滤');
    await page.getByTestId('add-repo-confirm-btn').click();
    await expect(page.getByTestId('blocked-decision-error')).toContainText('STALE_STATE_VERSION');
    await expect(page.getByTestId('add-repo-reason-input')).toHaveValue('确认增补后端精确过滤');
    await page.getByTestId('blocked-conflict-refresh-btn').click();
    await page.getByTestId('add-repo-confirm-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('决定已生效');

    // 2. 目标基线前进影响确认（影响不明严禁默认继续）
    mock.setScenario('baseline_blocked');
    await page.goto('/?view=task&task=TASK-1024');
    await expect(page.getByTestId('blocked-panel-baseline-impact')).toBeVisible();
    await expect(page.getByTestId('baseline-submit-btn')).toBeDisabled();
    await page.getByTestId('baseline-strategy-adjust').click();
    await expect(page.getByTestId('baseline-submit-btn')).toBeEnabled();
    await page.getByTestId('baseline-submit-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('决定已生效');

    // 3. 跨业务影响评估与做法选择
    mock.setScenario('biz_blocked');
    await page.goto('/?view=task&task=TASK-1024');
    await expect(page.getByTestId('blocked-panel-biz-impact')).toBeVisible();
    await page.getByTestId('biz-option-opt-compat').click();
    await page.getByTestId('biz-rationale-input').fill('兼容历史售后检索逻辑');
    await page.getByTestId('biz-submit-btn').click();
    await expect(page.getByTestId('task-write-notice')).toContainText('决定已生效');

    const keys = mock.getIdempotencyKeys();
    expect(keys.length).toBeGreaterThanOrEqual(4);
    expect(new Set(keys).size).toBe(keys.length);
    await assertNoDeferredV24Controls(page);
  });

  test('本人接手四态强互斥、取消中纯进度无 V2-056、失联节点告警与测修矩阵三类故障分流', async ({ page }) => {
    const mock = await installWave2ContractMock(page, 'handover_flow');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    await page.locator('[data-task-tab="verify"]').click();

    // 1. 态 1 请求接手 -> 提交后进入态 2 等待 Agent 全单停写（绝不展示工作区路径与交还按钮）
    await expect(page.getByTestId('repo-write-grants-panel')).toBeVisible();
    await page.getByTestId('repo-grant-reason-input').fill('补齐 order-api 本版本写权');
    await page.getByTestId('submit-repo-write-grants-btn').click();
    await expect(page.getByTestId('write-grant-ready-badge')).toBeVisible();

    await expect(page.getByTestId('handover-state-available')).toBeVisible();
    await page.getByTestId('handover-reason-input').fill('由本人修复 A3 重置逻辑');
    await page.getByTestId('handover-request-btn').click();
    await expect(page.getByTestId('handover-state-waiting-stop')).toBeVisible();
    await expect(page.getByTestId('handover-workspace-path')).toHaveCount(0);
    await expect(page.getByTestId('handover-return-btn')).toHaveCount(0);

    // 2. 执行控制：取消中纯进度展示态（严禁出现 V2-056 重做草稿输入）
    await page.getByTestId('exec-op-reason-input').fill('临时终止当前轮次');
    await page.getByTestId('exec-cancel-btn').click();
    await expect(page.getByTestId('exec-state-cancelling')).toBeVisible();
    expect(await page.getByTestId('exec-state-cancelling').locator('textarea, input').count()).toBe(0);

    // 3. 测修矩阵三类故障分流、计数规则、预览入口与隔离原件零泄露
    await expect(page.getByTestId('round-category-1')).toContainText('功能失败');
    await expect(page.getByTestId('round-category-2')).toContainText('环境中断重试 · 不扣次数');
    await expect(page.getByTestId('round-category-3')).toContainText('证据不全补采 · 不扣次数');
    await expect(page.getByTestId('fix-count-rule-note')).toContainText('环境重试 / 补采证据 / 人工改码不扣减自动修复次数');
    await expect(page.getByTestId('test-preview-link')).toHaveAttribute('href', '/preview/lease-w2-01/');
    expect(await page.locator('body').innerText()).not.toContain('LEAK-GUARD-SHOULD-NEVER-APPEAR-13800138000');

    // 4. 节点失联待运维核实留据告警
    mock.setScenario('cancelling_and_node_lost');
    await page.goto('/?view=task&task=TASK-1024');
    await page.locator('[data-task-tab="verify"]').click();
    await expect(page.getByTestId('exec-state-node-lost')).toContainText('执行节点失联');
    await assertNoDeferredV24Controls(page);
  });

  test('独立审查异议复审、交付预检 binding_hash 漂移阻断与靛紫模拟交付强隔离态', async ({ page }) => {
    const mock = await installWave2ContractMock(page, 'review_and_sim_delivery');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    // 1. 独立审查：覆盖含人工改动全量变更 + 异议复审（严禁出现强制通过）
    await page.locator('[data-task-tab="verify"]').click();
    await expect(page.getByTestId('review-manual-coverage-badge')).toContainText('含人工改动在内的全量变更');
    expect(await page.getByRole('button', { name: /强制通过|忽略阻断/ }).count()).toBe(0);

    await page.getByTestId('objection-testcase-input').fill('TC-2');
    await page.getByTestId('objection-facts-input').fill('清空按钮提交期间已禁用');
    await page.getByTestId('objection-rationale-input').fill('不会并发重复请求');
    await page.getByTestId('submit-review-objection-btn').click();
    await expect(page.getByTestId('review-objections-history')).toBeVisible();

    // 2. 交付预检：binding_hash 漂移阻断重核 -> 重新预检匹配 -> 靛紫模拟交付零远端写入
    await page.locator('[data-task-tab="delivery"]').click();
    await expect(page.getByTestId('simulation-isolation-banner')).toContainText(
      '模拟交付 · 物理零远端写入 · 不产生真实 MR · 不进入正式验收',
    );
    await expect(page.getByTestId('terminal-ledger-card')).toContainText('SIMULATED');

    await page.getByTestId('run-delivery-preflight-btn').click();
    await expect(page.getByTestId('binding-hash-drift-alert')).toBeVisible();
    await expect(page.getByTestId('execute-simulation-delivery-btn')).toBeDisabled();

    mock.setPreflightDrift(false);
    await page.getByTestId('run-delivery-preflight-btn').click();
    await expect(page.getByTestId('binding-hash-drift-alert')).toHaveCount(0);
    await expect(page.getByTestId('execute-simulation-delivery-btn')).toBeEnabled();
    await page.getByTestId('execute-simulation-delivery-btn').click();
    await expect(page.getByTestId('simulation-delivery-result')).toContainText('real_remote_writes = 0');
  });

  test('管理中心三大治理：运维留据、独立安全人员无下载且切走清内存、脱敏审计检索与双视口 A11y', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    page.on('pageerror', (e) => errors.push(String(e)));

    await installWave2ContractMock(page, 'review_and_sim_delivery');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=admin');

    // 1. 运维失联节点安全停止留据二次确认（无他人任务代办按钮）
    expect(await page.getByRole('button', { name: /代办/ }).count()).toBe(0);
    await page.locator('[data-capability-tab="ops"]').click();
    await expect(page.getByTestId('ops-safe-stop-panel')).toBeVisible();
    await page.getByTestId('ops-no-external-write-checkbox').check();
    await page.getByTestId('ops-evidence-ref-input').fill('ops://INC-2026-01');
    await page.getByTestId('ops-verification-note-input').fill('宿主机容器销毁确认无外部写入');
    await page.getByTestId('open-safe-stop-confirm-btn').click();
    await expect(page.getByTestId('safe-stop-confirm-modal')).toBeVisible();
    // 键盘 Escape 关闭再打开确认
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('safe-stop-confirm-modal')).toHaveCount(0);
    await page.getByTestId('open-safe-stop-confirm-btn').click();
    await page.getByTestId('confirm-safe-stop-submit-btn').click();
    await expect(page.getByTestId('admin-write-notice')).toContainText('已提交失联节点安全停止留据');

    // 2. 独立安全人员隔离原件受限只读复查（服务端真实队列 + ?copy=true PNG + 严禁下载/导出 + 切走清内存）+ 脱敏审计检索
    await page.locator('[data-capability-tab="audit"]').click();
    await expect(page.getByTestId('admin-quarantine-review-panel')).toBeVisible();
    await page.getByTestId('select-quarantine-ART-QUAR-1024').click();
    await expect(page.getByTestId('quarantine-restricted-content')).toContainText(
      'SEC-ONLY-RAW-CONTENT-13999998888',
    );
    await expect(page.getByTestId('quarantine-copy-png-img')).toBeVisible();
    expect(await page.locator('a[download]').count()).toBe(0);
    expect(await page.getByRole('button', { name: /下载|导出|download|export/i }).count()).toBe(0);

    // 脱敏审计检索：详情展开 + 翻页
    await expect(page.getByTestId('admin-audit-logs-panel')).toBeVisible();
    await page.getByTestId('audit-expand-op-aud-001').click();
    await expect(page.getByTestId('audit-detail-drawer')).toContainText('ops://INC-2026-01');
    await page.getByTestId('audit-next-page-btn').click();
    await expect(page.locator('[data-audit-row="op-aud-011"]')).toBeVisible();

    // 切换离开 audit 页签再切回 -> 原件内存已清空
    await page.locator('[data-capability-tab="ops"]').click();
    await page.locator('[data-capability-tab="audit"]').click();
    await expect(page.getByTestId('quarantine-restricted-content')).toHaveCount(0);

    // 3. 双视口（1440×900 与 390×844）零横向溢出检查
    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      for (const routePath of ['/?view=task&task=TASK-1024', '/?view=admin']) {
        await page.goto(routePath);
        await page.waitForTimeout(150);
        await assertNoHorizontalOverflow(page, `${vp.name} ${routePath}`);
        await assertNoDeferredV24Controls(page);
      }
    }

    expect(errors).toEqual([]);
  });

  test('SSE 断线「待同步」状态下全局硬禁用 Wave 2 所有写按钮', async ({ page }) => {
    const mock = await installWave2ContractMock(page, 'add_repo_blocked');
    mock.setSseFail(true);
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=task&task=TASK-1024');

    await expect(page.getByTestId('sse-disconnect-banner')).toBeVisible();
    await expect(page.getByTestId('add-repo-confirm-btn')).toBeDisabled();
    await expect(page.getByTestId('add-repo-reject-btn')).toBeDisabled();
    await expect(page.locator('[data-decision-action="primary"]')).toBeDisabled();
  });
});

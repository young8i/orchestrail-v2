import { expect, test, type Page } from '@playwright/test';
import { installWebProjectOnboardingMock } from './webProjectOnboardingMock';

const E2E_DELIVERY_TOKEN = 'glpat-E2EDeliverySecret998811';
const E2E_OBSERVER_TOKEN = 'glpat-E2EObserverSecret776622';
const E2E_ROTATE_DEL = 'glpat-E2ERotateDelivery554433';
const E2E_ROTATE_OBS = 'glpat-E2ERotateObserver221100';

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

async function assertZeroSecretsInClient(page: Page, secrets: string[]) {
  const snapshot = await page.evaluate(() => ({
    html: document.body.innerHTML,
    local: JSON.stringify(window.localStorage),
    session: JSON.stringify(window.sessionStorage),
    url: window.location.href,
  }));
  for (const s of secrets) {
    expect(snapshot.html).not.toContain(s);
    expect(snapshot.local).not.toContain(s);
    expect(snapshot.session).not.toContain(s);
    expect(snapshot.url).not.toContain(s);
  }
}

test.describe('Orchestrail V2 Wave W-2 管理中心「业务项目与仓库可视化接入」契约 E2E', () => {
  for (const [width, height, withCA, entry] of [
    [1440, 900, true, 'enable-simulation-btn'],
    [390, 844, false, 'quick-enable-btn-edit-lab'],
  ] as const) {
    test(`${width}×${height} 新建双仓后改名保留配置和核验，刷新后从 ${entry} 启用`, async ({ page }) => {
      const errors: string[] = [];
      page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
      page.on('pageerror', (e) => errors.push(String(e)));
      const state = await installWebProjectOnboardingMock(page, { failFirstVerify: false });
      await page.setViewportSize({ width, height });
      await page.goto('/?view=admin');
      await page.locator('[data-capability-tab="projects"]').click();
      const field = (id: string) => page.getByTestId(id);
      await field('open-create-project-wizard-btn').click();
      await field('wizard-project-id-input').fill('edit-lab');
      await field('wizard-project-name-input').fill('合成项目');
      await field('wizard-origin-input').fill('https://lab.example.invalid');
      const pem = '-----BEGIN CERTIFICATE-----\nU3ludGhldGlj\n-----END CERTIFICATE-----';
      if (withCA) {
        await page.getByText(/粘贴企业 CA/).click();
        await field('wizard-ca-pem-input').fill(pem);
      }
      await field('wizard-add-repo-btn').click();
      await field('wizard-remove-repo-btn-1').click();
      await field('wizard-add-repo-btn').click();
      for (const [i, key] of ['core-lib', 'support'].entries()) {
        await field(`repo-key-input-${i}`).fill(key);
        await field(`repo-path-input-${i}`).fill(`lab/${key}`);
        await field(`repo-gitlab-id-input-${i}`).fill(String(80 + i));
      }
      await field('repo-role-select-1').selectOption('INTEGRATION_ONLY');
      await field('wizard-next-btn').click();
      const secrets = [E2E_DELIVERY_TOKEN, E2E_OBSERVER_TOKEN, E2E_ROTATE_DEL, E2E_ROTATE_OBS];
      for (const i of [0, 1]) {
        await field(`bot-user-id-input-${i}`).fill(String(110 + i));
        await field(`delivery-token-id-input-${i}`).fill(String(210 + i));
        await field(`observer-bot-id-input-${i}`).fill(String(310 + i));
        await field(`observer-token-id-input-${i}`).fill(String(410 + i));
        await field(`delivery-token-input-${i}`).fill(secrets[2 * i]!);
        await field(`observer-token-input-${i}`).fill(secrets[2 * i + 1]!);
      }
      await field('member-gitlab-id-input-0').fill('77');
      await field('wizard-next-btn').click();
      await field('step-rf-sha-0-0').fill('a'.repeat(64));
      await field('step-rf-sha-1-0').fill('a'.repeat(64));
      await expect(field('step-rf-sha-2-0')).toHaveCount(0);
      const create = page.waitForResponse((r) => r.url().endsWith('/v2/admin/projects') && r.request().method() === 'POST');
      await field('wizard-submit-btn').click();
      const created = await create;
      expect(created.status()).toBe(201);
      const request = created.request().postDataJSON();
      expect(request.ca_bundle_pem === (withCA ? pem : null)).toBe(true);
      expect(request.repos.length).toBe(2);
      expect(request.repos.every((r: { delivery_token: string; observer_token: string }, i: number) =>
        r.delivery_token === secrets[2 * i] && r.observer_token === secrets[2 * i + 1])).toBe(true);
      expect(request.command_profile.steps.map((s: { repo_key: string }) => s.repo_key)).toEqual(['core-lib', 'core-lib']);
      const before = await created.json();
      expect(before.ca_bundle_configured).toBe(withCA);
      const endpoint = '/v2/admin/projects/edit-lab';
      const verify = page.waitForResponse((r) => r.url().endsWith(endpoint + '/verify'));
      await field('run-step1-verify-btn').click();
      const report = await (await verify).json();
      expect(report).toMatchObject({ config_version: 1, overall_status: 'PASS', remote_writes: 0 });
      await expect(field('verify-pass-summary')).toContainText('12/12');
      await field('edit-project-btn-edit-lab').click();
      await expect(field('wizard-ca-pem-input')).toHaveValue('');
      await expect(field('repo-key-input-0')).toBeDisabled();
      await expect(field('repo-key-input-1')).toBeDisabled();
      await expect(field('wizard-add-repo-btn')).toHaveCount(0);
      await expect(field('wizard-remove-repo-btn-0')).toHaveCount(0);
      await assertNoHorizontalOverflow(page, 'edit');
      await field('wizard-project-name-input').fill('新名称');
      await field('wizard-change-reason-input').fill('改名');
      await field('wizard-step-tab-2').click();
      await expect(page.locator('input[type="password"]')).toHaveCount(0);
      await field('wizard-step-tab-3').click();
      const save = page.waitForResponse((r) => r.url().endsWith(endpoint) && r.request().method() === 'PATCH');
      const readDetail = () => page.waitForResponse((r) => r.url().endsWith(endpoint) && r.request().method() === 'GET');
      const reload = readDetail();
      await field('wizard-submit-btn').click();
      const saved = await save;
      expect(saved.request().postDataJSON()).toEqual({ expected_config_version: 1, name: '新名称', change_reason: '改名' });
      const renamed = {
        ...before, config_version: 2, name: '新名称', onboarding_status: 'VERIFIED',
        last_verify_status: 'PASS', last_verify_at: report.verified_at, last_step1_report: report,
      };
      expect(await (await reload).json()).toEqual(renamed);
      await expect(field('project-wizard-drawer')).toHaveCount(0);
      const assertBothEntrances = async () => {
        await expect(field('admin-project-verify-card')).toContainText('config_version: v2');
        await expect(field('onboarding-row-edit-lab')).toContainText('12/12');
        await expect(field('quick-enable-btn-edit-lab')).toBeEnabled();
        await expect(field('verify-stale-banner')).toHaveCount(0);
        await expect(field('verify-pass-summary')).toContainText('12/12');
        await expect(field('admin-project-verify-card')).toContainText('核验报告 v1');
        await expect(field('enable-simulation-btn')).toBeEnabled();
        await assertNoHorizontalOverflow(page, 'v2');
        const header = field('admin-project-verify-card').locator('.onb-verify-head');
        expect(await header.evaluate((el) => el.scrollWidth - el.clientWidth), '核验摘要不能被卡片裁切').toBe(0);
        expect(state.verifyAttempts).toBe(1);
      };
      await assertBothEntrances();
      await assertZeroSecretsInClient(page, [...secrets, 'U3ludGhldGlj']);
      const fresh = readDetail();
      await page.reload();
      await page.locator('[data-capability-tab="projects"]').click();
      expect(await (await fresh).json()).toEqual(renamed);
      await assertBothEntrances();
      const enable = page.waitForResponse((r) => r.url().endsWith(endpoint + '/lifecycle'));
      await field(entry).focus();
      await expect(field(entry)).toBeFocused();
      await page.keyboard.press('Enter');
      const enabled = await enable;
      expect(enabled.request().postDataJSON()).toMatchObject({ action: 'ENABLE_SIMULATION', expected_config_version: 2 });
      expect(await enabled.json()).toMatchObject({
        config_version: 3, onboarding_status: 'ACTIVE_SIMULATION', last_step1_report: report,
      });
      await expect(field('onboarding-row-edit-lab')).toContainText('SIMULATION 试点中');
      expect(state.verifyAttempts).toBe(1);
      expect(state.enabledIds).toEqual(['edit-lab']);
      expect(errors).toEqual([]);
    });
  }

  test('PLATFORM_ADMIN 全流程：三步懒加载向导、O2=B 私网、O4 拉取、Step-1 诊断、启用 SIMULATION、轮换、双视口零溢出与键盘 A11y', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installWebProjectOnboardingMock(page, { role: 'PLATFORM_ADMIN' });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=admin');
    await expect(page.getByTestId('capabilities-table')).toContainText('can_manage_project_onboarding');

    // 进入「项目接入」Tab，核验 mall-core 受保护不可编辑/轮换/撤出
    await page.locator('[data-capability-tab="projects"]').click();
    await expect(page.getByTestId('admin-project-onboarding-panel')).toBeVisible();
    await expect(page.getByTestId('onboarding-row-mall-core')).toContainText('内置演示 · 只读不可删');
    await expect(page.getByTestId('edit-project-btn-mall-core')).toHaveCount(0);
    await expect(page.getByTestId('rotate-project-btn-mall-core')).toHaveCount(0);
    await expect(page.getByTestId('withdraw-project-btn-mall-core')).toHaveCount(0);
    await assertNoHorizontalOverflow(page, 'desktop-1440x900 onboarding-list');

    // 打开三步懒加载向导，验证 Focus Trap、脏关闭保护（hideSaveAction）与 O2=B 校验
    const openBtn = page.getByTestId('open-create-project-wizard-btn');
    await openBtn.click();
    await expect(page.getByTestId('project-wizard-drawer')).toBeVisible();
    await page.keyboard.press('Tab');
    const focusInsideWizard = await page.evaluate(() =>
      Boolean(document.activeElement?.closest('[data-testid="project-wizard-drawer"]')),
    );
    expect(focusInsideWizard).toBe(true);

    // Step 1：O2=B 拒绝公网 IP，接受 RFC1918 私网 IPv4 + 显式端口 + 风险勾选
    await page.getByTestId('wizard-project-id-input').fill('hospital-case-management');
    // 测试 Esc 触发未保存离开保护（无「保存草稿并离开」按钮），点「继续编辑」留守
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('unsaved-leave-dialog')).toBeVisible();
    await expect(page.getByTestId('unsaved-save-leave-btn')).toHaveCount(0);
    await page.getByTestId('unsaved-stay-btn').click();
    await expect(page.getByTestId('unsaved-leave-dialog')).toHaveCount(0);

    await page.getByTestId('wizard-project-name-input').fill('医院病历管理系统');
    await page.getByTestId('policy-intranet-http-radio').check();
    await page.getByTestId('wizard-origin-input').fill('http://8.8.8.8:8888');
    await expect(page.getByTestId('wizard-origin-err')).toContainText('禁止公网 IP');
    await page.getByTestId('wizard-origin-input').fill('http://10.67.76.72:8888');
    await page.getByTestId('wizard-confirm-http-risk-checkbox').check();
    await page.getByTestId('repo-key-input-0').fill('hospital_case_management');
    await page.getByTestId('repo-path-input-0').fill('crb/hospital_case_management');
    await page.getByTestId('repo-gitlab-id-input-0').fill('42');
    await page.getByTestId('wizard-next-btn').click();

    // Step 2：只写双机器人令牌与实名成员绑定
    await expect(page.getByTestId('wizard-step-2')).toBeVisible();
    await page.getByTestId('bot-user-id-input-0').fill('108');
    await page.getByTestId('delivery-token-id-input-0').fill('501');
    await page.getByTestId('delivery-token-input-0').fill(E2E_DELIVERY_TOKEN);
    await page.getByTestId('observer-bot-id-input-0').fill('109');
    await page.getByTestId('observer-token-id-input-0').fill('502');
    await page.getByTestId('observer-token-input-0').fill(E2E_OBSERVER_TOKEN);
    await page.getByTestId('member-gitlab-id-input-0').fill('77');
    await page.getByTestId('wizard-next-btn').click();

    // Step 3：O4 一键只读拉取分支与 SHA-256 -> 提交保存
    await expect(page.getByTestId('wizard-step-3')).toBeVisible();
    await page.getByTestId('o4-remote-inspect-btn').click();
    await expect(page.getByTestId('o4-inspect-result')).toBeVisible();
    await page.getByTestId('apply-branch-release/2.0').click();
    await page.getByTestId('apply-digest-pom.xml').click();
    await page.getByTestId('wizard-submit-btn').click();

    await expect(page.getByTestId('project-wizard-drawer')).toHaveCount(0);
    await expect(page.getByTestId('onboarding-row-hospital-case-management')).toBeVisible();
    expect(state.createdIds).toEqual(['hospital-case-management']);
    await assertZeroSecretsInClient(page, [E2E_DELIVERY_TOKEN, E2E_OBSERVER_TOKEN]);

    // 一键只读 Step-1：首测 FAIL 显示中文修复指引 -> 复测 6/6 PASS -> 一键启用 SIMULATION
    await page.getByTestId('run-step1-verify-btn').click();
    await expect(page.getByTestId('verify-remediation-TARGET_BRANCH_PROTECTION')).toContainText('BOT_CAN_PUSH_TARGET');
    await page.getByTestId('run-step1-verify-btn').click();
    await expect(page.getByTestId('verify-pass-summary')).toContainText('0 远端写入');
    await page.getByTestId('enable-simulation-btn').click();
    await expect(page.getByTestId('onboarding-row-hospital-case-management')).toContainText('SIMULATION 试点中');
    expect(state.enabledIds).toEqual(['hospital-case-management']);

    // 轮换令牌弹窗：Esc 关闭归还焦点 + 轮换提交零明文残留
    const rotateBtn = page.getByTestId('rotate-project-btn-hospital-case-management');
    await rotateBtn.click();
    await expect(page.getByTestId('onboarding-modal-rotate')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('onboarding-modal-rotate')).toHaveCount(0);
    await rotateBtn.click();
    await page.getByTestId('rotate-del-token-hospital_case_management').fill(E2E_ROTATE_DEL);
    await page.getByTestId('rotate-obs-token-hospital_case_management').fill(E2E_ROTATE_OBS);
    await page.getByTestId('onb-modal-reason-input').fill('季度安全轮换');
    await page.getByTestId('onb-modal-submit-btn').click();
    await expect(page.getByTestId('onboarding-modal-rotate')).toHaveCount(0);
    expect(state.rotatedIds).toEqual(['hospital-case-management']);
    await assertZeroSecretsInClient(page, [E2E_DELIVERY_TOKEN, E2E_OBSERVER_TOKEN, E2E_ROTATE_DEL, E2E_ROTATE_OBS]);

    // 移动视口 390×844 零横向溢出 + 向导全屏渲染检查
    await page.setViewportSize({ width: 390, height: 844 });
    await assertNoHorizontalOverflow(page, 'mobile-390x844 onboarding-list-and-verify');
    await page.getByTestId('open-create-project-wizard-btn').click();
    await expect(page.getByTestId('project-wizard-drawer')).toBeVisible();
    await assertNoHorizontalOverflow(page, 'mobile-390x844 onboarding-wizard');
    await page.keyboard.press('Escape');
    await expect(page.getByTestId('project-wizard-drawer')).toHaveCount(0);

    // 负向红线断言：零 V2-4 后移项、零自动合并、零治理角色代办按钮
    const bodyText = await page.locator('body').innerText();
    expect(bodyText).not.toContain('主动刷新外部来源');
    expect(bodyText).not.toContain('取消中保存重做草稿');
    expect(bodyText).not.toContain('逐项沿用旧改动');
    expect(await page.getByRole('button', { name: /自动合并|立即合并|Merge MR/i }).count()).toBe(0);
    expect(errors).toEqual([]);
  });

  test('非管理员权限隔离：AUDITOR 只读零写按钮，普通 DEVELOPER 显示 ROLE_FORBIDDEN', async ({ page }) => {
    const errors: string[] = [];
    page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installWebProjectOnboardingMock(page, { role: 'AUDITOR' });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=admin');
    await expect(page.locator('[data-capability-tab="projects"]')).toContainText('项目接入（只读）');
    await page.locator('[data-capability-tab="projects"]').click();
    await expect(page.getByTestId('onboarding-readonly-banner')).toBeVisible();
    await expect(page.getByTestId('open-create-project-wizard-btn')).toHaveCount(0);
    await expect(page.getByTestId('run-step1-verify-btn')).toHaveCount(0);
    await expect(page.getByTestId('enable-simulation-btn')).toHaveCount(0);
    await assertNoHorizontalOverflow(page, 'desktop-1440x900 auditor-readonly');

    state.role = 'DEVELOPER';
    await page.goto('/?view=admin');
    await expect(page.locator('[data-capability-tab="projects"]')).toContainText('项目接入（无权限）');
    await page.locator('[data-capability-tab="projects"]').click();
    await expect(page.getByTestId('onboarding-forbidden-banner')).toContainText('ROLE_FORBIDDEN');
    await expect(page.getByTestId('onboarding-projects-table')).toHaveCount(0);
    expect(errors).toEqual([]);
  });
});

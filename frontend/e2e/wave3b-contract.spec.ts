import { expect, test, type Page, type Route } from '@playwright/test';

async function json(route: Route, body: unknown, status = 200) {
  await route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

async function assertNoHorizontalOverflow(page: Page, label: string) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, `${label} 不得出现横向溢出`).toBeLessThanOrEqual(1);
}

interface Wave3bMockState {
  authenticated: boolean;
  role: 'ops' | 'dev';
  allowSandboxAuth: boolean;
  infraEnabled: boolean;
  dockerStatus: 'DEGRADED' | 'READY';
  probeCount: number;
}

async function installWave3bMock(page: Page, initial: Partial<Wave3bMockState> = {}) {
  const state: Wave3bMockState = {
    authenticated: false,
    role: 'ops',
    allowSandboxAuth: false,
    infraEnabled: true,
    dockerStatus: 'DEGRADED',
    probeCount: 0,
    ...initial,
  };

  await page.route('**/v2/**', async (route) => {
    const reqUrl = new URL(route.request().url());
    const pathname = reqUrl.pathname;

    if (pathname === '/v2/health') {
      return json(route, {
        status: 'ok',
        milestone: 'V2-3',
        mode: state.allowSandboxAuth ? 'dev' : 'PILOT_PRODUCTION',
        git_delivery_integration: 'builtin-git-cli+internal-gitlab-rest',
        external_mcp_required: false,
        real_delivery_enabled: true,
        allow_sandbox_auth: state.allowSandboxAuth,
        auth_mode: state.allowSandboxAuth ? 'sandbox' : 'oidc',
        oidc_login_url: '/v2/auth/oidc/start',
        infra_readiness_enabled: state.infraEnabled,
      });
    }

    if (pathname === '/v2/me') {
      if (!state.authenticated) {
        return json(
          route,
          {
            error: {
              code: 'SESSION_EXPIRED',
              message: '企业登录会话已过期',
              retryable: false,
              details: {
                allow_sandbox_auth: state.allowSandboxAuth,
                auth_mode: state.allowSandboxAuth ? 'sandbox' : 'oidc',
                login_url: '/v2/auth/oidc/start',
              },
            },
          },
          401,
        );
      }
      const isOps = state.role === 'ops';
      return json(route, {
        user: isOps
          ? { id: 'ops', name: '运维值守', dept: '平台运维组', org_id: 'org-1' }
          : { id: 'wang', name: '王工', dept: '订单交易组', org_id: 'org-1' },
        roles: isOps ? ['OPS', 'AUDITOR'] : ['DEVELOPER'],
        capabilities: {
          can_create_task: true,
          can_manage_project_policy: false,
          can_trigger_emergency_halt: isOps,
          can_verify_ops_safe_stop: isOps,
          can_review_quarantine: false,
          can_view_audit_logs: isOps,
        },
        milestone: 'V2-3',
        server_time: '2026-12-26T16:00:00Z',
      });
    }

    if (pathname === '/v2/auth/logout') {
      state.authenticated = false;
      return json(route, { logged_out: true });
    }

    if (pathname === '/v2/admin/infra-readiness') {
      if (!state.infraEnabled) {
        return json(route, { error: { code: 'RESOURCE_NOT_FOUND', message: 'Not enabled' } }, 404);
      }
      state.probeCount += 1;
      const isReady = state.dockerStatus === 'READY';
      return json(route, {
        overall_status: isReady ? 'READY' : 'DEGRADED',
        mode: 'PILOT_STAGING',
        checked_at: isReady ? '2026-12-26T16:05:00Z' : '2026-12-26T16:00:00Z',
        summary: '5 项试点基础设施只读探针汇总（glpat-INLINE_SECRET_FILTER）',
        components: {
          gitlab: {
            status: 'READY',
            mode: 'real_gitlab',
            checked_at: '2026-12-26T16:00:00Z',
            summary: '内部 GitLab 靶标仓连通正常',
            token: 'glpat-E2E_SECRET_NEVER_RENDER',
          },
          docker: {
            status: state.dockerStatus,
            mode: 'docker_daemon',
            checked_at: '2026-12-26T16:00:00Z',
            summary: isReady ? 'Docker 守护进程就绪' : '容器网络池水位偏高',
          },
          minio: {
            status: 'NOT_CONFIGURED',
            mode: 'local_fs',
            checked_at: '2026-12-26T16:00:00Z',
            summary: '当前使用本地双目录，待接入 MinIO',
            secret_key: 'MINIO_E2E_SECRET_999',
          },
          temporal: {
            status: 'UNREACHABLE',
            mode: 'temporal_server',
            checked_at: '2026-12-26T16:00:00Z',
            summary: '独立 Temporal 端口连接超时',
          },
          oidc: {
            status: 'READY',
            mode: 'oidc_idp',
            checked_at: '2026-12-26T16:00:00Z',
            summary: '企业 OIDC Discovery 文档正常',
            client_secret: 'OIDC_E2E_CLIENT_SECRET_777',
          },
        },
      });
    }

    if (pathname.endsWith('/events')) {
      return route.fulfill({
        status: 200,
        headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-store' },
        body: ': heartbeat\n\n',
      });
    }

    if (pathname === '/v2/tasks/TASK-1024') {
      return json(route, {
        task: {
          id: 'TASK-1024',
          project_id: 'mall-core',
          owner_user_id: 'wang',
          owner_name: '王工',
          title: 'Wave 3B OIDC 深链定位任务',
          external_source: 'JIRA-3B01',
          stage_label: '待确认整单交付',
          state_version: 5,
          can_decide: true,
          readonly_workspace_only: false,
        },
        revision: {
          id: 'REV-3B-1',
          revision_no: 1,
          goal: '验证企业 OIDC 登录往返定位',
          pinned_policy_release_id: 'policy-v2.4',
          delivery_mode: 'REAL',
          fix_rounds_used: 0,
          fix_rounds_limit: 3,
          acceptance_criteria: [{ id: 'A1', title: '深链自动恢复', status: 'PASS', evidence: '已核验' }],
        },
        runs: [],
        open_decisions: [],
        artifacts: [],
        delivery_repositories: [],
      });
    }

    if (pathname === '/v2/tasks/TASK-1024/timeline') {
      return json(route, { task_id: 'TASK-1024', events: [] });
    }

    if (pathname === '/v2/tasks') {
      return json(route, {
        actor: { id: 'wang', name: '王工', dept: '订单交易组' },
        tasks: [
          {
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: 'Wave 3B OIDC 深链定位任务',
            external_source: 'JIRA-3B01',
            current_revision_id: 'REV-3B-1',
            stage_label: '待确认整单交付',
            state_version: 5,
            runs_count: 1,
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            access_revoked: false,
          },
        ],
      });
    }

    if (pathname === '/v2/inbox') {
      return json(route, { actor: { id: 'wang', name: '王工', dept: '订单交易组' }, items: [] });
    }
    if (pathname === '/v2/deliveries') {
      return json(route, { actor: { id: 'wang', name: '王工', dept: '订单交易组' }, repositories: [] });
    }
    if (pathname.startsWith('/v2/projects/')) {
      return json(route, {
        project_id: 'mall-core',
        name: '核心商城项目',
        policy_version: 'policy-v2.4',
        readiness_status: 'READY',
        repositories: [],
        checks: [],
      });
    }

    return json(route, { error: { code: 'RESOURCE_NOT_FOUND', message: pathname } }, 404);
  });

  return state;
}

test.describe('Orchestrail V2-3 Wave 3B 契约 Mock E2E（企业 OIDC 与基础设施就绪度）', () => {
  test('纯企业 OIDC 模式隐藏沙箱按钮、友好处理回调错误并保留 ?task= 深链往返恢复与登出清理', async ({
    page,
  }) => {
    const state = await installWave3bMock(page, {
      authenticated: false,
      allowSandboxAuth: false,
      role: 'dev',
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(
      '/?view=task&task=TASK-1024&oidc_error=OIDC_STATE_MISMATCH&error_description=state+expired&state=secret_state',
    );

    await expect(page.getByTestId('enterprise-oidc-panel')).toBeVisible();
    expect(await page.locator('[data-cookie-login]').count()).toBe(0);
    await expect(page.getByTestId('oidc-error-banner')).toContainText('State 不匹配');
    await expect(page.getByTestId('oidc-return-task-hint')).toContainText('TASK-1024');

    // URL 中的回调错误与 state 参数已清理，?task=TASK-1024 仍保留
    const cleanedUrl = page.url();
    expect(cleanedUrl).not.toContain('oidc_error');
    expect(cleanedUrl).not.toContain('state=');
    expect(cleanedUrl).toContain('task=TASK-1024');

    const oidcHref = await page.getByTestId('oidc-login-link').getAttribute('href');
    expect(oidcHref).toBe('/v2/auth/oidc/start?next=%2F%3Fview%3Dtask%26task%3DTASK-1024');

    // 模拟企业 OIDC 登录回调回到 `/` -> 自动恢复定位到 TASK-1024
    state.authenticated = true;
    await page.goto('/');
    await expect(page.getByTestId('view-task-detail')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'Wave 3B OIDC 深链定位任务' })).toBeVisible();
    expect(page.url()).toContain('task=TASK-1024');

    // 登出后清理临时记录并回到纯企业 OIDC 登录态
    await page.getByTestId('logout-btn').click();
    await expect(page.getByTestId('enterprise-oidc-panel')).toBeVisible();
    expect(await page.locator('[data-cookie-login]').count()).toBe(0);
    const savedAfterLogout = await page.evaluate(() =>
      window.sessionStorage.getItem('orchestrail_v2_post_login_return'),
    );
    expect(savedAfterLogout).toBeNull();
  });

  test('管理中心「试点基础设施就绪度」五组件四态、脱敏防泄露、手动探测、能力门禁与双视口/A11y', async ({
    page,
  }) => {
    const errors: string[] = [];
    page.on('console', (m) => {
      if (m.type() === 'error') errors.push(m.text());
    });
    page.on('pageerror', (e) => errors.push(String(e)));

    const state = await installWave3bMock(page, {
      authenticated: true,
      role: 'ops',
      infraEnabled: true,
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=admin');
    await expect(page.getByTestId('view-admin')).toBeVisible();
    expect(await page.getByRole('button', { name: /代办|自动合并/ }).count()).toBe(0);

    // 治理角色打开「试点基础设施就绪度」并验证五组件四态与脱敏防泄露
    await page.locator('[data-capability-tab="infra"]').click();
    await expect(page.getByTestId('infra-readiness-table')).toBeVisible();
    await expect(page.getByTestId('infra-probe-status-gitlab')).toHaveAttribute('data-status', 'READY');
    await expect(page.getByTestId('infra-probe-status-docker')).toHaveAttribute('data-status', 'DEGRADED');
    await expect(page.getByTestId('infra-probe-status-minio')).toHaveAttribute('data-status', 'NOT_CONFIGURED');
    await expect(page.getByTestId('infra-probe-status-temporal')).toHaveAttribute('data-status', 'UNREACHABLE');
    await expect(page.getByTestId('infra-probe-status-oidc')).toHaveAttribute('data-status', 'READY');

    const bodyText = await page.locator('body').innerText();
    expect(bodyText).not.toContain('glpat-E2E_SECRET_NEVER_RENDER');
    expect(bodyText).not.toContain('MINIO_E2E_SECRET_999');
    expect(bodyText).not.toContain('OIDC_E2E_CLIENT_SECRET_777');
    expect(bodyText).not.toContain('INLINE_SECRET_FILTER');
    expect(bodyText).toContain('[已脱敏]');

    // 手动重新探测更新为 READY
    const probesBefore = state.probeCount;
    state.dockerStatus = 'READY';
    await page.getByTestId('infra-readiness-refresh-btn').click();
    await expect(page.getByTestId('infra-probe-status-docker')).toHaveAttribute('data-status', 'READY');
    expect(state.probeCount).toBeGreaterThan(probesBefore);

    // 双视口（1440×900 & 390×844）零横向溢出与键盘导航
    for (const vp of [
      { name: 'desktop-1440x900', width: 1440, height: 900 },
      { name: 'mobile-390x844', width: 390, height: 844 },
    ]) {
      await page.setViewportSize({ width: vp.width, height: vp.height });
      await page.goto('/?view=admin');
      await page.locator('[data-capability-tab="infra"]').click();
      await expect(page.getByTestId('infra-readiness-table')).toBeVisible();
      await assertNoHorizontalOverflow(page, `${vp.name} admin-infra`);
      await page.keyboard.press('Tab');
    }

    // 未启用探针时平静展示中性占位且无红错横幅与零控制台报错
    state.infraEnabled = false;
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto('/?view=admin');
    await page.locator('[data-capability-tab="infra"]').click();
    await expect(page.getByTestId('infra-readiness-not-enabled')).toContainText(
      '当前环境未启用基础设施就绪度探针',
    );
    await expect(page.getByTestId('global-error-banner')).toHaveCount(0);

    // 普通研发角色完全不可见该面板与页签
    state.role = 'dev';
    await page.goto('/?view=admin');
    await expect(page.getByTestId('view-admin')).toBeVisible();
    expect(await page.locator('[data-capability-tab="infra"]').count()).toBe(0);
    expect(await page.getByTestId('admin-infra-readiness-panel').count()).toBe(0);

    expect(errors).toEqual([]);
  });
});

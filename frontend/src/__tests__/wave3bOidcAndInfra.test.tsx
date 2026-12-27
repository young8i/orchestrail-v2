import fs from 'node:fs';
import path from 'node:path';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { DefaultAuthClient } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { sanitizeInfraReadinessPayload } from '../api/infraReadiness';
import {
  buildOidcStartHref,
  clearPostLoginReturnPath,
  POST_LOGIN_RETURN_STORAGE_KEY,
  sanitizeSameOriginReturnPath,
} from '../api/oidcAuth';
import { AdminInfraReadinessPanel } from '../components/AdminInfraReadinessPanel';
import { UnauthenticatedView } from '../components/UnauthenticatedView';

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

afterEach(() => {
  clearPostLoginReturnPath();
  window.history.replaceState(null, '', '/');
  vi.restoreAllMocks();
});

describe('Wave 3B: 企业 OIDC 生产登录态、回调错误引导与 ?task= 深链往返恢复', () => {
  it('纯企业 OIDC 模式下彻底隐藏开发沙箱快捷登录按钮并突出企业 OIDC 入口', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/me') {
        return jsonResponse(
          { error: { code: 'UNAUTHENTICATED', message: '未登录' } },
          401,
        );
      }
      if (url === '/v2/health') {
        return jsonResponse({
          status: 'ok',
          milestone: 'V2-3',
          mode: 'PILOT_PRODUCTION',
          git_delivery_integration: 'builtin-git-cli+internal-gitlab-rest',
          external_mcp_required: false,
          allow_sandbox_auth: false,
          auth_mode: 'oidc',
          oidc_login_url: '/v2/auth/oidc/start',
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const session = await authClient.resolveSession();
    expect(session.authenticated).toBe(false);
    expect(session.sandboxAuthAllowed).toBe(false);
    expect(session.authProviderMode).toBe('oidc');

    render(
      <UnauthenticatedView
        authSession={session}
        authBusy={false}
        authError={null}
        onLoginWithCookie={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByTestId('enterprise-oidc-panel')).toBeInTheDocument();
    expect(screen.queryByTestId('sandbox-login-panel')).toBeNull();
    expect(document.querySelectorAll('[data-cookie-login]').length).toBe(0);
    expect(screen.getByTestId('oidc-login-link')).toHaveAttribute('href', '/v2/auth/oidc/start');
  });

  it.each([
    { label: 'null', loginUrl: null, oidcLoginUrl: null },
    { label: 'empty string', loginUrl: '', oidcLoginUrl: '' },
    { label: 'missing', loginUrl: undefined, oidcLoginUrl: undefined },
  ])(
    'oidc_only + allow_sandbox_auth=false 且 login_url/oidc_login_url 为 $label 时严禁回填默认地址并禁用登录按钮',
    async ({ loginUrl, oidcLoginUrl }) => {
      const fetchMock = vi.fn().mockImplementation(async (url: string) => {
        if (url === '/v2/me') {
          return jsonResponse(
            {
              error: {
                code: 'UNAUTHENTICATED',
                message: '请登录或重新验证会话',
                retryable: false,
                details: {
                  auth_mode: 'oidc_only',
                  allow_sandbox_auth: false,
                  ...(loginUrl !== undefined ? { login_url: loginUrl } : {}),
                  ...(oidcLoginUrl !== undefined ? { oidc_login_url: oidcLoginUrl } : {}),
                },
              },
            },
            401,
          );
        }
        if (url === '/v2/health') {
          return jsonResponse({
            status: 'ok',
            milestone: 'V2-3',
            mode: 'CONTROL_PLANE',
            git_delivery_integration: 'builtin-git-cli+internal-gitlab-rest',
            external_mcp_required: false,
            real_delivery_enabled: false,
            allow_sandbox_auth: false,
            auth_mode: 'oidc_only',
            ...(oidcLoginUrl !== undefined ? { oidc_login_url: oidcLoginUrl } : {}),
          });
        }
        return new Response('Not Found', { status: 404 });
      });

      const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
      const session = await authClient.resolveSession();

      expect(session.authenticated).toBe(false);
      expect(session.sandboxAuthAllowed).toBe(false);
      expect(session.authProviderMode).toBe('oidc_only');
      expect(session.oidcConfigured).toBe(false);
      expect(session.loginUrl).toBeNull();
      expect(buildOidcStartHref(session.loginUrl, '/?task=TASK-1024')).toBeNull();

      render(
        <UnauthenticatedView
          authSession={session}
          authBusy={false}
          authError={null}
          onLoginWithCookie={vi.fn()}
          onRefresh={vi.fn()}
        />,
      );

      expect(screen.queryByTestId('sandbox-login-panel')).toBeNull();
      expect(document.querySelectorAll('[data-cookie-login]').length).toBe(0);
      expect(screen.getByTestId('oidc-unconfigured-banner')).toHaveTextContent(
        '企业登录服务未配置，请联系平台管理员',
      );
      expect(screen.getByTestId('oidc-unconfigured-notice')).toHaveTextContent(
        '企业登录服务未配置，请联系平台管理员',
      );

      const loginBtn = screen.getByTestId('oidc-login-link');
      const reloginBtn = screen.getByTestId('oidc-relogin-btn');
      expect(loginBtn).toBeDisabled();
      expect(reloginBtn).toBeDisabled();
      expect(loginBtn).not.toHaveAttribute('href');
      expect(reloginBtn).not.toHaveAttribute('href');
      expect(document.body.innerHTML).not.toContain('/v2/auth/oidc/start');
    },
  );

  it('开发沙箱模式（allow_sandbox_auth=true）下保留快捷账号按钮', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/me') return jsonResponse({ error: { code: 'UNAUTHENTICATED' } }, 401);
      if (url === '/v2/health') {
        return jsonResponse({
          status: 'ok',
          milestone: 'V2-3',
          mode: 'dev',
          git_delivery_integration: 'builtin',
          external_mcp_required: false,
          allow_sandbox_auth: true,
          auth_mode: 'sandbox',
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const session = await authClient.resolveSession();
    render(
      <UnauthenticatedView
        authSession={session}
        authBusy={false}
        authError={null}
        onLoginWithCookie={vi.fn()}
        onRefresh={vi.fn()}
      />,
    );

    expect(screen.getByTestId('sandbox-login-panel')).toBeInTheDocument();
    expect(document.querySelector('[data-cookie-login="wang"]')).not.toBeNull();
  });

  it('解析 OIDC 回调错误并清理敏感 URL 参数，同时保留 ?task= 深链并在登录后自动恢复与登出清理', async () => {
    // 1. 安全路径校验：拒绝外部协议/双斜杠注入
    expect(sanitizeSameOriginReturnPath('//evil.example/?task=TASK-1')).toBeNull();
    expect(sanitizeSameOriginReturnPath('javascript:alert(1)')).toBeNull();
    expect(sanitizeSameOriginReturnPath('/?task=TASK-1024')).toBe('/?view=task&task=TASK-1024');
    expect(buildOidcStartHref('/v2/auth/oidc/start', '/?task=TASK-1024')).toBe(
      '/v2/auth/oidc/start?next=%2F%3Fview%3Dtask%26task%3DTASK-1024',
    );

    // 2. 未登录访问带回调错误与 ?task=TASK-1024 的深链
    window.history.replaceState(
      null,
      '',
      '/?view=task&task=TASK-1024&oidc_error=OIDC_STATE_MISMATCH&error_description=state+expired&state=leak123',
    );

    let authenticated = false;
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/health') {
        return jsonResponse({
          status: 'ok',
          milestone: 'V2-3',
          mode: 'PILOT_PRODUCTION',
          git_delivery_integration: 'builtin',
          external_mcp_required: false,
          allow_sandbox_auth: false,
          auth_mode: 'oidc',
        });
      }
      if (url === '/v2/me') {
        if (!authenticated) {
          return jsonResponse({ error: { code: 'SESSION_EXPIRED', message: '会话已过期' } }, 401);
        }
        return jsonResponse({
          user: { id: 'wang', name: '王工', dept: '订单交易组' },
          roles: ['DEVELOPER'],
          capabilities: {
            can_create_task: true,
            can_manage_project_policy: false,
            can_trigger_emergency_halt: false,
            can_verify_ops_safe_stop: false,
            can_review_quarantine: false,
            can_view_audit_logs: false,
          },
          milestone: 'V2-3',
        });
      }
      if (url === '/v2/auth/logout') return jsonResponse({ logged_out: true });
      if (url.startsWith('/v2/tasks/TASK-1024/timeline')) {
        return jsonResponse({ task_id: 'TASK-1024', events: [] });
      }
      if (url.startsWith('/v2/tasks/TASK-1024')) {
        return jsonResponse({
          task: {
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '深链恢复目标任务',
            external_source: 'JIRA-1024',
            stage_label: '待确认整单交付',
            state_version: 3,
            can_decide: true,
            readonly_workspace_only: false,
          },
          revision: {
            id: 'REV-1',
            revision_no: 1,
            goal: '验证深链恢复',
            pinned_policy_release_id: 'policy-v2.4',
            fix_rounds_used: 0,
            fix_rounds_limit: 3,
            acceptance_criteria: [],
          },
          runs: [],
          open_decisions: [],
          artifacts: [],
          delivery_repositories: [],
        });
      }
      if (url.startsWith('/v2/tasks')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单交易组' }, tasks: [] });
      if (url.startsWith('/v2/inbox')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单交易组' }, items: [] });
      if (url.startsWith('/v2/deliveries')) return jsonResponse({ actor: { id: 'wang', name: '王工', dept: '订单交易组' }, repositories: [] });
      if (url.startsWith('/v2/projects/')) {
        return jsonResponse({
          project_id: 'mall-core',
          name: '核心商城',
          policy_version: 'policy-v2.4',
          readiness_status: 'READY',
          repositories: [],
          checks: [],
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });
    const { unmount } = render(<App authClient={authClient} apiClient={apiClient} />);

    await waitFor(() => {
      expect(screen.getByTestId('oidc-error-banner')).toBeInTheDocument();
    });
    expect(screen.getByTestId('oidc-error-banner')).toHaveTextContent('State 不匹配');
    expect(screen.getByTestId('oidc-relogin-btn')).toHaveTextContent('重新使用企业身份登录');
    // URL 中敏感回调参数已清除，但保留 task 深链
    expect(window.location.search).not.toContain('oidc_error');
    expect(window.location.search).not.toContain('state=');
    expect(window.location.search).toContain('task=TASK-1024');
    // sessionStorage 已记录同源返回路径
    expect(window.sessionStorage.getItem(POST_LOGIN_RETURN_STORAGE_KEY)).toBe(
      '/?view=task&task=TASK-1024',
    );
    unmount();

    // 3. 模拟 OIDC 回调落地到根目录 `/` 且已鉴权 -> 自动恢复定位至 TASK-1024 并清除临时记录
    authenticated = true;
    window.history.replaceState(null, '', '/');
    const authClient2 = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient2 = new ReadOnlyApiClient({ authClient: authClient2, fetchImpl: fetchMock });
    render(<App authClient={authClient2} apiClient={apiClient2} />);

    await waitFor(() => {
      expect(screen.getByTestId('view-task-detail')).toBeInTheDocument();
    });
    expect(screen.getByText('深链恢复目标任务')).toBeInTheDocument();
    expect(window.location.search).toContain('task=TASK-1024');
    expect(window.sessionStorage.getItem(POST_LOGIN_RETURN_STORAGE_KEY)).toBeNull();

    // 4. 登出后清理临时记录且不再回写
    await userEvent.click(screen.getByTestId('logout-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('unauthenticated-view')).toBeInTheDocument();
    });
    expect(window.sessionStorage.getItem(POST_LOGIN_RETURN_STORAGE_KEY)).toBeNull();
  });
});

describe('Wave 3B: AdminInfraReadinessPanel 五组件四态、404/501 降级、门禁与脱敏白名单', () => {
  it('展示五项探针四态并支持手动重新探测，且物理丢弃凭据/Token/Secret/DSN 字段', async () => {
    let callCount = 0;
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/admin/infra-readiness') {
        callCount += 1;
        return jsonResponse({
          overall_status: callCount === 1 ? 'DEGRADED' : 'READY',
          mode: 'PILOT_STAGING',
          checked_at: callCount === 1 ? '2026-12-26T15:00:00Z' : '2026-12-26T15:05:00Z',
          summary: '已探测 5 项基础设施（token=glpat-SECRET_SHOULD_REDACT）',
          components: {
            gitlab: {
              status: 'READY',
              mode: 'real_gitlab',
              checked_at: '2026-12-26T15:00:00Z',
              summary: '内部 GitLab 连通正常',
              token: 'glpat-DO_NOT_LEAK_TOKEN_999',
              private_key: '-----BEGIN PRIVATE KEY-----',
            },
            docker: {
              status: callCount === 1 ? 'DEGRADED' : 'READY',
              mode: 'docker_daemon',
              summary: '连接池水位偏高 postgres://root:SuperSecretPwd@10.0.0.2/db',
              dsn: 'postgres://admin:RawDsnPwd@internal/db',
            },
            minio: {
              status: 'NOT_CONFIGURED',
              mode: 'local_fs',
              summary: '尚未接入真实 MinIO 双桶',
              secret_key: 'MINIO_SECRET_KEY_888',
            },
            temporal: {
              status: 'UNREACHABLE',
              mode: 'temporal_server',
              summary: '独立 Temporal 端口不可达',
            },
            oidc: {
              status: 'READY',
              mode: 'oidc_idp',
              summary: '企业 IdP 发现文档就绪',
              client_secret: 'OIDC_CLIENT_SECRET_777',
            },
          },
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    render(<AdminInfraReadinessPanel canViewInfraReadiness apiClient={apiClient} />);

    await waitFor(() => {
      expect(screen.getByTestId('infra-readiness-table')).toBeInTheDocument();
    });

    expect(screen.getByTestId('infra-probe-status-gitlab')).toHaveAttribute('data-status', 'READY');
    expect(screen.getByTestId('infra-probe-status-docker')).toHaveAttribute('data-status', 'DEGRADED');
    expect(screen.getByTestId('infra-probe-status-minio')).toHaveAttribute('data-status', 'NOT_CONFIGURED');
    expect(screen.getByTestId('infra-probe-status-temporal')).toHaveAttribute('data-status', 'UNREACHABLE');
    expect(screen.getByTestId('infra-probe-status-oidc')).toHaveAttribute('data-status', 'READY');

    // 脱敏白名单与内联清洗防泄露校验
    const text = document.body.textContent ?? '';
    expect(text).not.toContain('glpat-DO_NOT_LEAK_TOKEN_999');
    expect(text).not.toContain('BEGIN PRIVATE KEY');
    expect(text).not.toContain('RawDsnPwd');
    expect(text).not.toContain('SuperSecretPwd');
    expect(text).not.toContain('MINIO_SECRET_KEY_888');
    expect(text).not.toContain('OIDC_CLIENT_SECRET_777');
    expect(text).not.toContain('SECRET_SHOULD_REDACT');
    expect(text).toContain('[已脱敏]');

    // 手动重新探测刷新状态
    await userEvent.click(screen.getByTestId('infra-readiness-refresh-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('infra-probe-status-docker')).toHaveAttribute('data-status', 'READY');
    });
    expect(callCount).toBe(2);
  });

  it('旧后端返回 404/501 时静默降级为中性占位，零红错横幅且零控制台报错', async () => {
    const consoleErrSpy = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    const onGlobalErr = vi.fn();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response('Not Found', { status: 404 }))
      .mockResolvedValueOnce(new Response('Not Implemented', { status: 501 }));

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({
      authClient,
      fetchImpl: fetchMock,
      hooks: { onError: onGlobalErr },
    });

    render(<AdminInfraReadinessPanel canViewInfraReadiness apiClient={apiClient} />);

    await waitFor(() => {
      expect(screen.getByTestId('infra-readiness-not-enabled')).toBeInTheDocument();
    });
    expect(screen.getByTestId('infra-readiness-not-enabled')).toHaveTextContent(
      '当前环境未启用基础设施就绪度探针',
    );
    expect(onGlobalErr).not.toHaveBeenCalled();

    // 501 同样平静降级
    await userEvent.click(screen.getByTestId('infra-readiness-refresh-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('infra-readiness-not-enabled')).toBeInTheDocument();
    });
    expect(onGlobalErr).not.toHaveBeenCalled();
    expect(consoleErrSpy).not.toHaveBeenCalled();
  });

  it('普通研发无治理能力时面板完全不渲染，且支持数组形态载荷白名单解析', () => {
    const fetchMock = vi.fn();
    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });

    const { container } = render(
      <AdminInfraReadinessPanel canViewInfraReadiness={false} apiClient={apiClient} />,
    );
    expect(container.firstChild).toBeNull();
    expect(fetchMock).not.toHaveBeenCalled();

    const parsed = sanitizeInfraReadinessPayload({
      probes: [{ key: 'gitlab', status: 'READY', mode: 'real', summary: 'ok', token: 'secret' }],
    });
    expect(parsed.components).toHaveLength(6);
    expect(parsed.components[0]?.status).toBe('READY');
    expect(parsed.components[1]?.status).toBe('NOT_CONFIGURED');
    expect(parsed.components[5]?.key).toBe('ai_executor');
    expect(parsed.components[5]?.status).toBe('NOT_CONFIGURED');
  });
});

describe('Wave 3B: 路由懒加载切换与静态反代同源核查', () => {
  it('按需懒加载切换 5 大视图无报错', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/v2/me') {
        return jsonResponse({
          user: { id: 'ops', name: '运维值守', dept: '平台运维组' },
          roles: ['OPS'],
          capabilities: {
            can_create_task: true,
            can_manage_project_policy: false,
            can_trigger_emergency_halt: true,
            can_verify_ops_safe_stop: true,
            can_review_quarantine: false,
            can_view_audit_logs: true,
          },
          milestone: 'V2-3',
        });
      }
      if (url === '/v2/health') {
        return jsonResponse({
          status: 'ok',
          milestone: 'V2-3',
          mode: 'dev',
          git_delivery_integration: 'builtin',
          external_mcp_required: false,
          infra_readiness_enabled: false,
        });
      }
      if (url.startsWith('/v2/tasks')) return jsonResponse({ actor: { id: 'ops', name: '运维值守', dept: '平台运维组' }, tasks: [] });
      if (url.startsWith('/v2/inbox')) return jsonResponse({ actor: { id: 'ops', name: '运维值守', dept: '平台运维组' }, items: [] });
      if (url.startsWith('/v2/deliveries')) return jsonResponse({ actor: { id: 'ops', name: '运维值守', dept: '平台运维组' }, repositories: [] });
      if (url.startsWith('/v2/projects/')) {
        return jsonResponse({
          project_id: 'mall-core',
          name: '核心商城',
          policy_version: 'policy-v2.4',
          readiness_status: 'READY',
          repositories: [],
          checks: [],
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const authClient = new DefaultAuthClient({ fetchImpl: fetchMock });
    const apiClient = new ReadOnlyApiClient({ authClient, fetchImpl: fetchMock });
    render(<App authClient={authClient} apiClient={apiClient} />);

    await waitFor(() => expect(screen.getByTestId('view-workbench')).toBeInTheDocument());

    await userEvent.click(document.querySelector('[data-nav="delivery"]')!);
    await waitFor(() => expect(screen.getByTestId('view-delivery')).toBeInTheDocument());

    await userEvent.click(document.querySelector('[data-nav="project"]')!);
    await waitFor(() => expect(screen.getByTestId('view-project')).toBeInTheDocument());

    await userEvent.click(document.querySelector('[data-nav="admin"]')!);
    await waitFor(() => expect(screen.getByTestId('view-admin')).toBeInTheDocument());
    await userEvent.click(document.querySelector('[data-capability-tab="infra"]')!);
    await waitFor(() => expect(screen.getByTestId('infra-readiness-not-enabled')).toBeInTheDocument());
  });

  it('frontend/src 运行时源码中零硬编码 localhost / 127.0.0.1 地址', () => {
    const srcRoot = path.resolve(process.cwd(), 'src');
    const offenders: string[] = [];

    const walk = (dir: string) => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) {
          if (entry.name === '__tests__' || entry.name === 'test') continue;
          walk(full);
        } else if (/\.(ts|tsx)$/.test(entry.name)) {
          const content = fs.readFileSync(full, 'utf8');
          if (/localhost|127\.0\.0\.1/.test(content)) {
            offenders.push(path.relative(srcRoot, full));
          }
        }
      }
    };

    walk(srcRoot);
    expect(offenders).toEqual([]);
  });
});

import type { Page } from '@playwright/test';

export type OnboardingMockRole = 'PLATFORM_ADMIN' | 'AUDITOR' | 'DEVELOPER';

export interface OnboardingE2EMockState {
  role: OnboardingMockRole;
  allowedIntranetOrigins: string[];
  verifyAttempts: number;
  createdIds: string[];
  rotatedIds: string[];
  enabledIds: string[];
  inspectCalls: number;
}

const VALID_SHA = 'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855';

const MALL_CORE = {
  project_id: 'mall-core',
  name: '核心商城项目',
  source_kind: 'BUILTIN_DEMO',
  managed_via_web: false,
  deletable: false,
  onboarding_status: 'ACTIVE_SIMULATION',
  readiness_status: 'READY',
  config_version: 1,
  policy_version: 'policy-v2.4',
  repo_topology: 'MULTI_REPO',
  repo_count: 2,
  remote_origin_redacted: 'https://gitlab.demo.internal',
  transport_policy: 'HTTPS_STRICT',
  preview_mode: 'MANAGED_PREVIEW',
  default_delivery_mode: 'SIMULATION',
  real_delivery_allowed: false,
  bots_configured: true,
  last_verify_status: 'PASS',
  last_verify_at: '2026-12-31T10:00:00Z',
  repos: [
    {
      repo_key: 'order-api', display_name: '订单服务', project_path: 'mall/order-api',
      gitlab_project_id: 11, target_branch: 'main', node_selector: 'mn01-node-01',
      repo_role: 'MODIFIABLE', workspace_kind: 'SANDBOX_TEMPLATE',
      bot_user_id: 1, delivery_token_id: 1, observer_bot_id: 2, observer_token_id: 2,
      bot_binding_state: { delivery_configured: true, observer_configured: true },
    },
  ],
  member_bindings: [],
};

function buildStep1Report(project: Record<string, unknown>, pass: boolean) {
  const repos = project.repos as Array<Record<string, unknown>>;
  return {
    verify_id: `vrf-${pass ? 'pass' : 'fail'}`,
    project_id: project.project_id,
    config_version: project.config_version,
    overall_status: pass ? 'PASS' : 'FAIL',
    onboarding_status: pass ? 'VERIFIED' : 'DRAFT',
    verified_at: new Date().toISOString(),
    duration_ms: 940,
    remote_writes: 0,
    can_enable_simulation: pass,
    repositories: repos.map(({ repo_key, project_path, target_branch }) =>
      ({
        repo_key, project_path, target_branch,
        status: pass ? 'PASS' : 'FAIL',
        checks: [
          { check_code: 'TRANSPORT_SECURITY', label: '传输安全与内网私网校验策略', status: 'PASS', reason_code: null, summary: 'RFC1918 私网校验通过', remediation: null },
          { check_code: 'OBSERVER_BOT_POLICY', label: '观察机器人只读权限', status: 'PASS', reason_code: null, summary: 'read_api 匹配且未过期', remediation: null },
          { check_code: 'DELIVERY_BOT_POLICY', label: '交付机器人最小权限', status: 'PASS', reason_code: null, summary: 'Developer 最小权限匹配', remediation: null },
          {
            check_code: 'TARGET_BRANCH_PROTECTION',
            label: '目标分支保护与禁直推策略',
            status: pass ? 'PASS' : 'FAIL',
            reason_code: pass ? null : 'BOT_CAN_PUSH_TARGET',
            summary: pass ? '受保护分支合规' : '交付机器人具备直推权限',
            remediation: pass ? null : '请在 GitLab 收紧 Allowed to push 为 Maintainers 并关闭 Allow force push',
          },
          { check_code: 'HUMAN_MEMBER_MAPPING', label: '实名开发者成员映射', status: 'PASS', reason_code: null, summary: '实名成员活跃', remediation: null },
          { check_code: 'R1_COMMAND_PROFILE', label: 'R1 受控命令白名单', status: 'PASS', reason_code: null, summary: 'build/unit_test 摘要匹配', remediation: null },
        ],
      }),
    ),
  };
}

export async function installWebProjectOnboardingMock(
  page: Page,
  { failFirstVerify = true, ...initial }: Partial<OnboardingE2EMockState> & { failFirstVerify?: boolean } = {},
): Promise<OnboardingE2EMockState> {
  const state: OnboardingE2EMockState = {
    role: 'PLATFORM_ADMIN',
    allowedIntranetOrigins: [],
    verifyAttempts: 0,
    createdIds: [],
    rotatedIds: [],
    enabledIds: [],
    inspectCalls: 0,
    ...initial,
  };

  const projectsMap = new Map<string, Record<string, unknown>>([['mall-core', MALL_CORE]]);

  const json = (data: unknown, status = 200) => ({
    status,
    headers: { 'content-type': 'application/json', 'cache-control': 'no-store' },
    body: JSON.stringify(data),
  });

  await page.route('**/v2/**', async (route) => {
    const req = route.request();
    const method = req.method().toUpperCase();
    const path = new URL(req.url()).pathname;

    if (path.endsWith('/events')) {
      await new Promise<void>(() => undefined);
      return;
    }

    if (path === '/v2/health') {
      return route.fulfill(json({
        status: 'ok', milestone: 'v2-3', mode: 'pilot', git_delivery_integration: 'builtin',
        external_mcp_required: false, default_delivery_mode: 'SIMULATION', allow_sandbox_auth: true,
      }));
    }

    if (path === '/v2/me') {
      const isAdmin = state.role === 'PLATFORM_ADMIN';
      const isAuditor = state.role === 'AUDITOR';
      return route.fulfill(json({
        user: {
          id: isAdmin ? 'admin-zhang' : isAuditor ? 'audit-li' : 'dev-wang',
          name: isAdmin ? '张管理员' : isAuditor ? '李审计' : '王研发',
          dept: '平台研发', org_id: 'org-clinical',
        },
        roles: [state.role],
        milestone: 'v2-3',
        capabilities: {
          can_create_task: state.role === 'DEVELOPER',
          can_manage_project_policy: isAdmin,
          can_manage_project_onboarding: isAdmin,
          can_trigger_emergency_halt: isAdmin,
          can_verify_ops_safe_stop: false,
          can_review_quarantine: false,
          can_view_audit_logs: isAdmin || isAuditor,
        },
      }));
    }

    if (path === '/v2/inbox') return route.fulfill(json({ actor: { id: 'admin-zhang', name: '张管理员', dept: '平台研发' }, items: [] }));
    if (path === '/v2/tasks') return route.fulfill(json({ actor: { id: 'admin-zhang', name: '张管理员', dept: '平台研发' }, tasks: [] }));
    if (path === '/v2/deliveries') return route.fulfill(json({ actor: { id: 'admin-zhang', name: '张管理员', dept: '平台研发' }, repositories: [] }));
    if (path === '/v2/projects') {
      return route.fulfill(json({
        items: Array.from(projectsMap.values())
          .filter((p) => p.readiness_status === 'READY')
          .map((p) => ({
            project_id: p.project_id, name: p.name, readiness_status: p.readiness_status,
            repo_topology: p.repo_topology, repo_count: p.repo_count, default_delivery_mode: 'SIMULATION',
          })),
      }));
    }
    if (path.startsWith('/v2/projects/') && path.endsWith('/readiness')) {
      return route.fulfill(json({
        project_id: 'mall-core', name: '核心商城项目', policy_version: 'policy-v2.4',
        readiness_status: 'READY', repositories: [], checks: [], emergency_halts: [],
      }));
    }

    if (path === '/v2/admin/projects' && method === 'GET') {
      if (state.role === 'DEVELOPER') {
        return route.fulfill(json({ error: { code: 'ROLE_FORBIDDEN', message: '无权访问管理台项目接入' } }, 403));
      }
      const canManage = state.role === 'PLATFORM_ADMIN';
      return route.fulfill(json({
        can_manage: canManage,
        allowed_intranet_http_origins: canManage ? state.allowedIntranetOrigins : [],
        available_nodes: [{ node_id: 'mn01-node-01', os_family: 'darwin', status: 'ONLINE' }],
        available_members: canManage
          ? [{ actor_id: 'chen-dev', name: '陈医生端研发', dept: '临床系统', eligible_roles: ['DEVELOPER'] }]
          : [],
        items: Array.from(projectsMap.values(), ({ last_step1_report, repos, ...summary }) => summary),
      }));
    }

    if (path === '/v2/admin/projects' && method === 'POST') {
      const body = JSON.parse(req.postData() || '{}') as Record<string, unknown>;
      const repos = (body.repos as Array<Record<string, unknown>>) ?? [];
      const pid = String(body.project_id);
      state.createdIds.push(pid);
      const detail = {
        project_id: pid, name: body.name, source_kind: 'WEB_MANAGED', managed_via_web: true, deletable: true,
        onboarding_status: 'DRAFT', readiness_status: 'PENDING_VERIFY', config_version: 1,
        policy_version: body.policy_version, repo_topology: repos.length === 1 ? 'SINGLE_REPO' : 'MULTI_REPO',
        repo_count: repos.length, remote_origin_redacted: body.origin, read_only: false,
        ca_bundle_configured: !!body.ca_bundle_pem, admission_flags: body.admission_flags,
        transport_policy: body.transport_policy, preview_mode: body.preview_mode,
        default_delivery_mode: 'SIMULATION', real_delivery_allowed: false, bots_configured: true,
        last_verify_status: 'UNVERIFIED', last_verify_at: null,
        repos: repos.map((r) => ({
          repo_key: r.repo_key, display_name: r.display_name, project_path: r.project_path,
          gitlab_project_id: r.gitlab_project_id, target_branch: r.target_branch,
          node_selector: r.node_selector, repo_role: r.repo_role, workspace_kind: 'REAL_GIT', baseline: r.baseline,
          bot_user_id: r.bot_user_id, delivery_token_id: r.delivery_token_id,
          observer_bot_id: r.observer_bot_id, observer_token_id: r.observer_token_id,
          bot_binding_state: { delivery_configured: true, observer_configured: true },
        })),
        member_bindings: body.member_bindings,
        command_profile: body.command_profile,
        last_step1_report: null,
      };
      projectsMap.set(pid, detail);
      return route.fulfill(json(detail, 201));
    }

    if (path === '/v2/admin/projects/_draft/remote-inspect' && method === 'POST') {
      state.inspectCalls += 1;
      return route.fulfill(json({
        inspected_at: '2026-12-31T13:08:00Z',
        remote_writes: 0,
        protected_branches: [{ name: 'release/2.0', allow_force_push: false, bot_can_push: false, compliant: true }],
        reviewed_files: [{ path: 'pom.xml', found: true, sha256: VALID_SHA, size_bytes: 4128 }],
      }));
    }

    const detailMatch = /^\/v2\/admin\/projects\/([^/]+)$/.exec(path);
    if (detailMatch && method === 'GET') {
      const item = projectsMap.get(decodeURIComponent(detailMatch[1]!));
      return item ? route.fulfill(json(item)) : route.fulfill(json({ error: { code: 'PROJECT_NOT_FOUND' } }, 404));
    }
    if (detailMatch && method === 'PATCH') {
      const pid = decodeURIComponent(detailMatch[1]!);
      const cur = projectsMap.get(pid);
      if (!cur) return route.fulfill(json({ error: { code: 'PROJECT_NOT_FOUND' } }, 404));
      const patch = req.postDataJSON();
      if (patch.expected_config_version !== cur.config_version) {
        return route.fulfill(json({ error: { code: 'STALE_PROJECT_CONFIG_VERSION' } }, 409));
      }
      // Name-edit fixture. Mirror field presence without storing or echoing the supplied PEM.
      const updated = {
        ...cur, config_version: Number(cur.config_version) + 1, name: patch.name ?? cur.name,
        ca_bundle_configured: 'ca_bundle_pem' in patch ? !!patch.ca_bundle_pem : cur.ca_bundle_configured,
      };
      projectsMap.set(pid, updated);
      return route.fulfill(json(updated));
    }

    const verifyMatch = /^\/v2\/admin\/projects\/([^/]+)\/verify$/.exec(path);
    if (verifyMatch && method === 'POST') {
      const pid = decodeURIComponent(verifyMatch[1]!);
      const cur = projectsMap.get(pid);
      if (!cur) return route.fulfill(json({ error: { code: 'PROJECT_NOT_FOUND' } }, 404));
      state.verifyAttempts += 1;
      const pass = !failFirstVerify || state.verifyAttempts >= 2;
      const report = buildStep1Report(cur, pass);
      projectsMap.set(pid, {
        ...cur,
        onboarding_status: pass ? 'VERIFIED' : 'DRAFT',
        last_verify_status: pass ? 'PASS' : 'FAIL',
        last_verify_at: report.verified_at,
        last_step1_report: report,
      });
      return route.fulfill(json(report));
    }

    const rotateMatch = /^\/v2\/admin\/projects\/([^/]+)\/credentials\/rotate$/.exec(path);
    if (rotateMatch && method === 'POST') {
      const pid = decodeURIComponent(rotateMatch[1]!);
      const cur = projectsMap.get(pid);
      if (!cur) return route.fulfill(json({ error: { code: 'PROJECT_NOT_FOUND' } }, 404));
      state.rotatedIds.push(pid);
      const updated = { ...cur, config_version: Number(cur.config_version) + 1, last_verify_status: 'UNVERIFIED' };
      projectsMap.set(pid, updated);
      return route.fulfill(json(updated));
    }

    const lifecycleMatch = /^\/v2\/admin\/projects\/([^/]+)\/lifecycle$/.exec(path);
    if (lifecycleMatch && method === 'POST') {
      const pid = decodeURIComponent(lifecycleMatch[1]!);
      const cur = projectsMap.get(pid);
      if (!cur) return route.fulfill(json({ error: { code: 'PROJECT_NOT_FOUND' } }, 404));
      const body = JSON.parse(req.postData() || '{}') as { action?: string };
      if (body.action === 'ENABLE_SIMULATION') state.enabledIds.push(pid);
      const nextStatus =
        body.action === 'ENABLE_SIMULATION'
          ? 'ACTIVE_SIMULATION'
          : body.action === 'DISABLE'
            ? 'DISABLED'
            : 'REVOKED';
      const updated = {
        ...cur,
        onboarding_status: nextStatus,
        readiness_status: nextStatus === 'ACTIVE_SIMULATION' ? 'READY' : nextStatus,
        config_version: Number(cur.config_version) + 1,
      };
      projectsMap.set(pid, updated);
      return route.fulfill(json(updated));
    }

    return route.fulfill(json({ error: { code: 'RESOURCE_NOT_FOUND', message: path } }, 404));
  });

  return state;
}

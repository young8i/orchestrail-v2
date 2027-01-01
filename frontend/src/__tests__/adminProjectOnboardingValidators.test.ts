import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';
import { normalizeApiError } from '../api/errors';
import { ControlledWriteClient } from '../api/writeClient';
import {
  APPROVED_R1_TOOLS,
  createEmptyWizardDraft,
} from '../components/onboarding/onboardingHelpers';
import {
  validateOriginInput,
  validateProjectId,
  validateStep3,
} from '../components/onboarding/onboardingValidators';

describe('O2=B 受控内网 HTTP 自由 RFC1918 私网校验与 HTTPS SSRF 拦截', () => {
  it('allows any valid RFC1918 private IPv4 + explicit port when allowlist is empty and risk confirmed', () => {
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://10.67.76.72:8888', [], true, '')).toBeNull();
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://172.16.4.20:8080', [], true, '')).toBeNull();
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://192.168.10.5:9000', [], true, '')).toBeNull();
  });

  it('rejects public IP, loopback, link-local, domains, missing port, non-http, and unconfirmed risk', () => {
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://8.8.8.8:8888', [], true, '')).toMatch(/公网 IP/);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://127.0.0.1:8888', [], true, '')).toMatch(/回环/);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://localhost:8888', [], true, '')).toMatch(/回环/);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://169.254.169.254:80', [], true, '')).toMatch(/链路本地/);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://gitlab.corp.internal:8888', [], true, '')).toMatch(/域名/);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://10.67.76.72', [], true, '')).toMatch(/显式合法端口/);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'https://10.67.76.72:8888', [], true, '')).toMatch(/http:\/\//);
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://10.67.76.72:8888', [], false, '')).toMatch(/二次确认/);
  });

  it('enforces optional allowed_intranet_http_origins when server configures a non-empty list', () => {
    const allowed = ['http://10.67.76.72:8888'];
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://10.67.76.72:8888', allowed, true, '')).toBeNull();
    expect(validateOriginInput('CONTROLLED_INTRANET_HTTP', 'http://10.67.76.99:8888', allowed, true, '')).toMatch(/附加收紧围栏/);
  });

  it('blocks loopback, link-local, and private key PEM in HTTPS_STRICT mode', () => {
    expect(validateOriginInput('HTTPS_STRICT', 'https://gitlab.corp.internal', [], false, '')).toBeNull();
    expect(validateOriginInput('HTTPS_STRICT', 'https://127.0.0.1:28003', [], false, '')).toMatch(/回环/);
    expect(validateOriginInput('HTTPS_STRICT', 'https://169.254.169.254', [], false, '')).toMatch(/链路本地/);
    expect(
      validateOriginInput('HTTPS_STRICT', 'https://gitlab.corp.internal', [], false, '-----BEGIN PRIVATE KEY-----'),
    ).toMatch(/私钥/);
  });

  it('blocks mall-core and demo prefixes for project_id and enforces 16 approved R1 tools', () => {
    expect(validateProjectId('mall-core')).toMatch(/mall-core/);
    expect(validateProjectId('demo-app')).toMatch(/演示前缀/);
    expect(validateProjectId('hospital-case-management')).toBeNull();
    expect(APPROVED_R1_TOOLS).toHaveLength(16);

    const draft = createEmptyWizardDraft([], []);
    draft.steps[0]!.args = ['-B', 'compile;rm -rf /'];
    const errs = validateStep3(draft);
    expect(errs.some((e) => e.includes('shell 元字符'))).toBe(true);
  });
});

describe('9 个新增项目接入语义错误码、capabilities 透传与 bypassRevokedCheck', () => {
  it.each([
    [403, 'PROTECTED_PROJECT_IMMUTABLE', false],
    [409, 'PROJECT_ID_ALREADY_EXISTS', false],
    [409, 'STALE_PROJECT_CONFIG_VERSION', true],
    [409, 'PROJECT_HAS_ACTIVE_RUNS', false],
    [422, 'INTRANET_HTTP_ORIGIN_NOT_ALLOWLISTED', false],
    [422, 'CREDENTIAL_REUSE_FORBIDDEN', false],
    [422, 'PROJECT_VERIFY_REQUIRED', false],
    [429, 'ADMIN_PROBE_RATE_LIMITED', true],
    [503, 'CREDENTIAL_VAULT_UNAVAILABLE', true],
  ])('normalizes HTTP %i %s with retryable=%s', (status, code, expectedRetryable) => {
    const err = normalizeApiError(status, { error: { code, operation_id: `op-${code}` } });
    expect(err.code).toBe(code);
    expect(err.retryable).toBe(expectedRetryable);
    expect(err.guidance.length).toBeGreaterThan(8);
    if (code === 'STALE_PROJECT_CONFIG_VERSION') {
      expect(err.isVersionConflict).toBe(true);
    }
  });

  it('preserves can_manage_project_onboarding in DefaultAuthClient.resolveSession()', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          user: { id: 'admin-zhang', name: '张管理员', dept: '平台研发', org_id: 'org-1' },
          roles: ['PLATFORM_ADMIN'],
          capabilities: {
            can_create_task: false,
            can_manage_project_policy: true,
            can_manage_project_onboarding: true,
            can_trigger_emergency_halt: true,
            can_verify_ops_safe_stop: false,
            can_review_quarantine: false,
            can_view_audit_logs: true,
          },
          milestone: 'V2-3',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const session = await auth.resolveSession();
    expect(session.capabilities.can_manage_project_onboarding).toBe(true);
  });

  it('sends all 7 admin onboarding write/probe requests with bypassRevokedCheck=true and unique Idempotency-Key', async () => {
    const keys: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (_url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      keys.push(headers['Idempotency-Key'] ?? '');
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const writeClient = new ControlledWriteClient({
      authClient: auth,
      fetchImpl: fetchMock,
      // Simulate an unrelated task being revoked: admin onboarding writes MUST still succeed!
      getGuardState: () => ({ isConnectionLocked: false, isRevoked: true }),
    });

    await writeClient.verifyAdminProject('hosp-1', {});
    await writeClient.inspectAdminProjectRemote('hosp-1', {
      repo_key: 'r1',
      target_branch: 'main',
      file_paths: ['pom.xml'],
      draft_connection: null,
    });
    await writeClient.inspectDraftProjectRemote({
      repo_key: 'r1',
      target_branch: 'main',
      file_paths: ['pom.xml'],
      draft_connection: null,
    });
    await writeClient.transitionAdminProjectLifecycle('hosp-1', {
      action: 'DISABLE',
      expected_config_version: 2,
      reason: '停用维护',
    });
    await writeClient.rotateProjectCredentials('hosp-1', {
      expected_config_version: 2,
      reason: '季度轮换',
      rotations: [],
    });
    await writeClient.updateAdminProject('hosp-1', {
      expected_config_version: 2,
      change_reason: '更新名称',
    });
    await writeClient.createAdminProject({
      project_id: 'hosp-2',
      name: '新项目',
      policy_version: 'policy-v1.0',
      transport_policy: 'HTTPS_STRICT',
      origin: 'https://gitlab.corp.internal',
      confirm_intranet_http_risk: false,
      ca_bundle_pem: null,
      preview_mode: 'HEADLESS_CHECKS_ONLY',
      admission_flags: { read_allowed: true, preview: false, report: true },
      repos: [],
      member_bindings: [],
      command_profile: { profile_version: 'cmd-v1', config_source: 'CONTROL_PLANE_ALLOWLIST', steps: [] },
      change_reason: '新建',
    });

    expect(fetchMock).toHaveBeenCalledTimes(7);
    expect(new Set(keys).size).toBe(7);

    // Still hard-blocked when SSE connection is locked!
    writeClient.setGuardStateProvider(() => ({ isConnectionLocked: true, isRevoked: false }));
    await expect(writeClient.verifyAdminProject('hosp-1', {})).rejects.toMatchObject({
      code: 'CLIENT_CONNECTION_LOCKED',
    });
  });
});

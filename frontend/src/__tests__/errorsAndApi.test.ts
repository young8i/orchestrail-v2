import { describe, expect, it, vi } from 'vitest';
import { DefaultAuthClient, generateIdempotencyKey, OIDC_START_URL } from '../api/authClient';
import { ReadOnlyApiClient } from '../api/client';
import { ApiError, normalizeApiError } from '../api/errors';

describe('normalizeApiError — 2715c10 统一 error Envelope 与全量 error.code 映射', () => {
  it.each([
    [
      401,
      { error: { code: 'UNAUTHENTICATED', message: '会话已过期', retryable: false, operation_id: 'op-401' } },
      'UNAUTHENTICATED',
      false,
      'op-401',
    ],
    [
      403,
      { error: { code: 'PERMISSION_REVOKED', message: 'order-api 权限已撤回', retryable: false, operation_id: 'op-403r' } },
      'PERMISSION_REVOKED',
      false,
      'op-403r',
    ],
    [
      403,
      { error: { code: 'OWNER_ONLY_FORBIDDEN', message: '由王工独立负责', retryable: false, operation_id: 'op-403o' } },
      'OWNER_ONLY_FORBIDDEN',
      false,
      'op-403o',
    ],
    [
      403,
      { error: { code: 'ROLE_FORBIDDEN', message: '缺少运维角色', retryable: false, operation_id: 'op-403role' } },
      'ROLE_FORBIDDEN',
      false,
      'op-403role',
    ],
    [
      403,
      { error: { code: 'QUARANTINE_OWNER_FORBIDDEN', message: '禁止查看原件', retryable: false, operation_id: 'op-403q' } },
      'QUARANTINE_OWNER_FORBIDDEN',
      false,
      'op-403q',
    ],
    [
      405,
      { error: { code: 'READ_ONLY_MILESTONE_V2_1', message: 'V2-1 只读阶段', retryable: false, operation_id: 'op-405' } },
      'READ_ONLY_MILESTONE_V2_1',
      false,
      'op-405',
    ],
    [
      409,
      {
        error: {
          code: 'STALE_STATE_VERSION',
          message: '状态已更新',
          retryable: true,
          operation_id: 'op-409s',
          details: { current_state_version: 9, expected_state_version: 8 },
        },
      },
      'STALE_STATE_VERSION',
      true,
      'op-409s',
    ],
    [
      409,
      { error: { code: 'STALE_TODO_VERSION', message: '待办已更新', retryable: true, operation_id: 'op-409t' } },
      'STALE_TODO_VERSION',
      true,
      'op-409t',
    ],
    [
      422,
      {
        error: {
          code: 'ADMISSION_BLOCKED',
          message: '准入受阻',
          retryable: false,
          operation_id: 'op-422',
          details: { missing_items: ['至少 1 条验收条件'] },
        },
      },
      'ADMISSION_BLOCKED',
      false,
      'op-422',
    ],
    [
      428,
      { error: { code: 'SOFT_BUDGET_APPROVAL_REQUIRED', message: '触发软限额', retryable: false, operation_id: 'op-428' } },
      'SOFT_BUDGET_APPROVAL_REQUIRED',
      false,
      'op-428',
    ],
    [
      500,
      { error: { code: 'INTERNAL_ERROR', message: '内部错误', retryable: true, operation_id: 'op-500' } },
      'INTERNAL_ERROR',
      true,
      'op-500',
    ],
  ])(
    'maps HTTP %i standard error envelope by error.code (%s)',
    (status, payload, expectedCode, expectedRetryable, expectedOpId) => {
      const err = normalizeApiError(status, payload);
      expect(err).toBeInstanceOf(ApiError);
      expect(err.status).toBe(status);
      expect(err.code).toBe(expectedCode);
      expect(err.retryable).toBe(expectedRetryable);
      expect(err.operationId).toBe(expectedOpId);
      expect(err.guidance.length).toBeGreaterThan(5);
    },
  );

  it('still parses legacy V2-1 FastAPI detail format as fallback', () => {
    const err = normalizeApiError(403, {
      detail: { code: 'PERMISSION_REVOKED', message: '旧格式撤权提示' },
    });
    expect(err.code).toBe('PERMISSION_REVOKED');
    expect(err.isPermissionRevoked).toBe(true);
    expect(err.triggersTaskIsolation).toBe(true);
    expect(err.userMessage).toBe('旧格式撤权提示');
  });

  it('strictly distinguishes task isolation 403s from ROLE_FORBIDDEN and QUARANTINE_OWNER_FORBIDDEN', () => {
    const revoked = normalizeApiError(403, { error: { code: 'PERMISSION_REVOKED' } });
    const otherOwner = normalizeApiError(403, { error: { code: 'OWNER_ONLY_FORBIDDEN' } });
    const roleErr = normalizeApiError(403, { error: { code: 'ROLE_FORBIDDEN' } });
    const quarantineErr = normalizeApiError(403, { error: { code: 'QUARANTINE_OWNER_FORBIDDEN' } });

    expect(revoked.triggersTaskIsolation).toBe(true);
    expect(otherOwner.triggersTaskIsolation).toBe(true);
    expect(roleErr.triggersTaskIsolation).toBe(false);
    expect(quarantineErr.triggersTaskIsolation).toBe(false);
  });
});

describe('DefaultAuthClient — 2715c10 GET /v2/me 角色与 6 项 capabilities 消费', () => {
  it('parses user, roles[], 6 capabilities, and milestone from /v2/me 200', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          user: {
            id: 'wang',
            name: '王工',
            email: 'wang@corp.internal',
            dept: '订单交易组',
            org_id: 'org-1',
          },
          roles: ['DEVELOPER', 'PROJECT_POLICY_ADMIN'],
          capabilities: {
            can_create_task: true,
            can_manage_project_policy: true,
            can_trigger_emergency_halt: false,
            can_verify_ops_safe_stop: false,
            can_review_quarantine: false,
            can_view_audit_logs: true,
          },
          milestone: 'V2-1',
          server_time: '2026-12-25T10:30:00Z',
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const session = await auth.resolveSession();

    expect(fetchMock).toHaveBeenCalledWith(
      '/v2/me',
      expect.objectContaining({ credentials: 'include', method: 'GET' }),
    );
    expect(session.mode).toBe('cookie_session');
    expect(session.authenticated).toBe(true);
    expect(session.actor?.id).toBe('wang');
    expect(session.actor?.email).toBe('wang@corp.internal');
    expect(session.roles).toEqual(['DEVELOPER', 'PROJECT_POLICY_ADMIN']);
    expect(session.capabilities).toEqual({
      can_create_task: true,
      can_manage_project_policy: true,
      can_trigger_emergency_halt: false,
      can_verify_ops_safe_stop: false,
      can_review_quarantine: false,
      can_view_audit_logs: true,
    });
    expect(session.milestone).toBe('V2-1');
    expect(auth.getRequestHeaders()['X-Actor-Id']).toBeUndefined();
  });

  it('falls back smoothly to sandbox_header with default DEVELOPER capabilities when /v2/me returns 404', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('Not Found', { status: 404 }));
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock, defaultSandboxActorId: 'wang' });

    const session = await auth.resolveSession();
    expect(session.mode).toBe('sandbox_header');
    expect(session.actor?.id).toBe('wang');
    expect(session.roles).toEqual(['DEVELOPER']);
    expect(session.capabilities.can_create_task).toBe(true);
    expect(session.capabilities.can_trigger_emergency_halt).toBe(false);
    expect(auth.getRequestHeaders()['X-Actor-Id']).toBe('wang');

    const next = auth.switchSandboxActor('li');
    expect(next.actor?.id).toBe('li');
    expect(auth.getRequestHeaders()['X-Actor-Id']).toBe('li');
  });

  it('marks session unauthenticated with default /v2/auth/oidc/start when /v2/me returns 401 without login_url', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'UNAUTHENTICATED',
            message: '未登录',
            retryable: false,
            operation_id: 'op-401',
            details: {},
          },
        }),
        { status: 401, headers: { 'content-type': 'application/json' } },
      ),
    );
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const session = await auth.resolveSession();

    expect(session.mode).toBe('cookie_session');
    expect(session.authenticated).toBe(false);
    expect(session.actor).toBeNull();
    expect(session.loginUrl).toBe(OIDC_START_URL);
    expect(auth.getRequestHeaders()['X-CSRF-Token']).toBeUndefined();
    expect(auth.getRequestHeaders()['X-Actor-Id']).toBeUndefined();
  });

  it('supports same-origin Cookie login/logout with unique valid Idempotency-Key (1-128 non-whitespace chars)', async () => {
    const k1 = generateIdempotencyKey('login');
    const k2 = generateIdempotencyKey('login');
    expect(k1).not.toBe(k2);
    expect(k1.length).toBeGreaterThanOrEqual(1);
    expect(k1.length).toBeLessThanOrEqual(128);
    expect(/\s/.test(k1)).toBe(false);

    const capturedKeys: string[] = [];
    const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
      const headers = (init?.headers ?? {}) as Record<string, string>;
      if (url === '/v2/auth/login') {
        expect(init?.method).toBe('POST');
        expect(init?.credentials).toBe('include');
        expect(JSON.parse(String(init?.body))).toEqual({ user_id: 'wang' });
        capturedKeys.push(headers['Idempotency-Key'] ?? '');
        return new Response(JSON.stringify({ user_id: 'wang' }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url === '/v2/me') {
        return new Response(
          JSON.stringify({
            user: {
              id: 'wang',
              name: '王工',
              email: 'wang@corp.internal',
              dept: '订单交易组',
              org_id: 'org-1',
            },
            roles: ['DEVELOPER'],
            capabilities: {
              can_create_task: true,
              can_manage_project_policy: false,
              can_trigger_emergency_halt: false,
              can_verify_ops_safe_stop: false,
              can_review_quarantine: false,
              can_view_audit_logs: false,
            },
            milestone: 'V2-1',
            server_time: '2026-12-25T10:30:00Z',
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        );
      }
      if (url === '/v2/auth/logout') {
        expect(init?.method).toBe('POST');
        expect(init?.credentials).toBe('include');
        capturedKeys.push(headers['Idempotency-Key'] ?? '');
        return new Response(JSON.stringify({ logged_out: true }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      return new Response('Not Found', { status: 404 });
    });

    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const loggedIn = await auth.loginWithCookie('wang');
    expect(loggedIn.mode).toBe('cookie_session');
    expect(loggedIn.authenticated).toBe(true);
    expect(loggedIn.actor?.id).toBe('wang');

    const loggedOut = await auth.logout();
    expect(loggedOut.authenticated).toBe(false);
    expect(loggedOut.actor).toBeNull();

    expect(capturedKeys).toHaveLength(2);
    for (const key of capturedKeys) {
      expect(key.length).toBeGreaterThanOrEqual(1);
      expect(key.length).toBeLessThanOrEqual(128);
      expect(/\s/.test(key)).toBe(false);
    }
    expect(capturedKeys[0]).not.toBe(capturedKeys[1]);
  });
});

describe('ReadOnlyApiClient — V2-1 只读护栏与契约兼容', () => {
  it('blocks non-GET requests at client boundary without calling fetch', async () => {
    const fetchMock = vi.fn();
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const client = new ReadOnlyApiClient({ authClient: auth, fetchImpl: fetchMock });

    await expect(
      client.requestReadOnly('/v2/decisions/DEC-1/resolve', { method: 'POST' }),
    ).rejects.toMatchObject({
      status: 405,
      code: 'CLIENT_READ_ONLY_GUARD',
    });

    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('normalizes 2715c10 viewing_revision / current_revision into revision seamlessly', async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          task: {
            id: 'TASK-1024',
            project_id: 'mall-core',
            owner_user_id: 'wang',
            owner_name: '王工',
            title: '测试任务',
            external_source: 'JIRA-1',
            stage_label: '待确认整单交付',
            state_version: 9,
            can_decide: true,
            readonly_workspace_only: true,
          },
          current_revision: {
            id: 'REV-1024-1',
            revision_no: 1,
            goal: '目标',
            pinned_policy_release_id: 'policy-v2.4',
            fix_rounds_used: 1,
            fix_rounds_limit: 3,
            acceptance_criteria: [],
          },
          runs: [],
          open_decisions: [],
          artifacts: [],
          delivery_repositories: [],
          available_actions: [],
        }),
        { status: 200, headers: { 'content-type': 'application/json' } },
      ),
    );
    const auth = new DefaultAuthClient({ fetchImpl: fetchMock });
    const client = new ReadOnlyApiClient({ authClient: auth, fetchImpl: fetchMock });
    const detail = await client.getTaskDetail('TASK-1024');
    expect(detail.revision?.id).toBe('REV-1024-1');
    expect(detail.available_actions).toEqual([]);
  });
});

/// <reference types="vite/client" />
import { normalizeApiError } from './errors';
import {
  clearPostLoginReturnPath,
  OIDC_START_URL,
  resolveSandboxAuthPolicy,
  sanitizeSafeLoginUrl,
  type Me401AuthPayload,
} from './oidcAuth';
import type { Actor, AuthMode, AuthSession, HealthResponse, UserCapabilities } from './types';

export { OIDC_START_URL };

export const SANDBOX_ACTORS: Record<string, Actor> = {
  wang: { id: 'wang', name: '王工', dept: '订单交易组', org_id: 'org-1', roles: ['DEVELOPER'] },
  li: { id: 'li', name: '李工', dept: '订单交易组', org_id: 'org-1', roles: ['DEVELOPER'] },
};

export interface SandboxLoginAccount {
  id: 'wang' | 'li' | 'manager' | 'ops' | 'security' | 'audit';
  name: string;
  roleSummary: string;
}

export const COOKIE_SANDBOX_ACCOUNTS: SandboxLoginAccount[] = [
  { id: 'wang', name: '王工', roleSummary: 'DEVELOPER · 负责 TASK-1024' },
  { id: 'li', name: '李工', roleSummary: 'DEVELOPER · 负责 TASK-1025' },
  { id: 'manager', name: '项目管理员', roleSummary: 'PROJECT_MANAGER + POLICY_ADMIN' },
  { id: 'ops', name: '运维值守', roleSummary: 'OPS · 运维与撤权演练' },
  { id: 'security', name: '独立安全员', roleSummary: 'INDEPENDENT_SECURITY · 隔离原件只读复查' },
  { id: 'audit', name: '审计员', roleSummary: 'AUDITOR · 只读审计台账' },
];

export const DEFAULT_DEVELOPER_CAPABILITIES: UserCapabilities = {
  can_create_task: true,
  can_manage_project_policy: false,
  can_trigger_emergency_halt: false,
  can_verify_ops_safe_stop: false,
  can_review_quarantine: false,
  can_view_audit_logs: false,
};

export const EMPTY_CAPABILITIES: UserCapabilities = {
  can_create_task: false,
  can_manage_project_policy: false,
  can_trigger_emergency_halt: false,
  can_verify_ops_safe_stop: false,
  can_review_quarantine: false,
  can_view_audit_logs: false,
};

export function generateIdempotencyKey(prefix = 'op'): string {
  const cleanPrefix = prefix.replace(/\s+/g, '').slice(0, 24) || 'op';
  const randomPart =
    typeof globalThis.crypto !== 'undefined' && typeof globalThis.crypto.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}-${Math.random().toString(36).slice(2, 10)}`;
  return `${cleanPrefix}-${randomPart}`.slice(0, 128);
}

export interface AuthClient {
  resolveSession(): Promise<AuthSession>;
  loginWithCookie(userId: string): Promise<AuthSession>;
  logout(): Promise<AuthSession>;
  getSession(): AuthSession;
  getCredentials(): RequestCredentials;
  getRequestHeaders(extra?: Record<string, string>): Record<string, string>;
  switchSandboxActor(actorId: string): AuthSession;
  getKnownSandboxActors(): Actor[];
}

interface MeEndpointPayload extends Me401AuthPayload {
  user?: { id?: string; name?: string; email?: string; dept?: string; org_id?: string };
  roles?: string[];
  capabilities?: Partial<UserCapabilities>;
  milestone?: string;
  server_time?: string;
  id?: string;
  user_id?: string;
  name?: string;
  display_name?: string;
  dept?: string;
  department?: string;
  actor?: { id?: string; name?: string; dept?: string; roles?: string[] };
}

export interface DefaultAuthClientOptions {
  fetchImpl?: typeof fetch;
  defaultSandboxActorId?: string;
  allowSandboxFallback?: boolean;
  meEndpoint?: string;
  healthEndpoint?: string;
  loginEndpoint?: string;
  logoutEndpoint?: string;
}

function normalizeCapabilities(raw?: Partial<UserCapabilities>): UserCapabilities {
  const canHalt = Boolean(raw?.can_trigger_emergency_halt ?? raw?.can_manage_emergency_halt ?? false);
  return {
    can_create_task: Boolean(raw?.can_create_task ?? false),
    can_manage_project_policy: Boolean(raw?.can_manage_project_policy ?? false),
    ...(raw?.can_manage_project_onboarding !== undefined
      ? { can_manage_project_onboarding: Boolean(raw.can_manage_project_onboarding) }
      : {}),
    can_trigger_emergency_halt: canHalt,
    ...(raw?.can_manage_emergency_halt !== undefined ? { can_manage_emergency_halt: Boolean(raw.can_manage_emergency_halt) } : {}),
    can_verify_ops_safe_stop: Boolean(raw?.can_verify_ops_safe_stop ?? false),
    can_review_quarantine: Boolean(raw?.can_review_quarantine ?? false),
    can_view_audit_logs: Boolean(raw?.can_view_audit_logs ?? false),
    ...(Array.isArray(raw?.real_delivery_pilot_projects) ? { real_delivery_pilot_projects: raw.real_delivery_pilot_projects } : {}),
  };
}

function parseMePayload(data: MeEndpointPayload) {
  const source = data.user ?? data.actor ?? data;
  const id = source.id ?? data.user_id;
  const name = source.name ?? data.display_name;
  const roles = Array.isArray(data.roles)
    ? data.roles
    : Array.isArray(data.actor?.roles)
      ? data.actor.roles
      : ['DEVELOPER'];
  const loginUrl = sanitizeSafeLoginUrl(data.login_url);
  if (!id || !name) {
    return { actor: null, roles: [], capabilities: { ...EMPTY_CAPABILITIES }, milestone: data.milestone ?? 'V2-1', serverTime: data.server_time ?? null, loginUrl };
  }
  return {
    actor: { id, name, dept: source.dept ?? data.department ?? '研发团队', email: data.user?.email, org_id: data.user?.org_id, roles },
    roles,
    capabilities: data.capabilities ? normalizeCapabilities(data.capabilities) : { ...DEFAULT_DEVELOPER_CAPABILITIES },
    milestone: data.milestone ?? 'V2-1',
    serverTime: data.server_time ?? null,
    loginUrl,
  };
}

function extract401ErrorInfo(body: Me401AuthPayload | null) {
  const detailObj = body?.detail && typeof body.detail === 'object' ? body.detail : undefined;
  return {
    code: body?.error?.code ?? detailObj?.code ?? body?.code ?? 'UNAUTHENTICATED',
    message:
      body?.error?.message ??
      detailObj?.message ??
      (typeof body?.detail === 'string' ? body.detail : null) ??
      body?.message ??
      null,
  };
}

function buildUnauthenticatedSession(params: {
  milestone: string;
  loginUrl: string | null;
  sandboxAuthAllowed: boolean;
  authProviderMode: string;
  oidcConfigured?: boolean;
  code?: string | null;
  message?: string | null;
}): AuthSession {
  return {
    mode: 'cookie_session',
    actor: null,
    roles: [],
    capabilities: { ...EMPTY_CAPABILITIES },
    milestone: params.milestone || 'V2-1',
    serverTime: null,
    authenticated: false,
    loginUrl: params.loginUrl,
    sandboxAuthAllowed: params.sandboxAuthAllowed,
    authProviderMode: params.authProviderMode,
    oidcConfigured: params.oidcConfigured ?? Boolean(params.loginUrl),
    unauthenticatedCode: params.code ?? 'UNAUTHENTICATED',
    unauthenticatedMessage: params.message ?? null,
  };
}

export class DefaultAuthClient implements AuthClient {
  private readonly fetchImpl: typeof fetch;
  private readonly allowSandboxFallback: boolean;
  private readonly mn01 = import.meta.env.VITE_MN01_ACCESS === 'true';
  private readonly devicePolicy = {
    loginUrl: '/v2/auth/oidc/start?device=mn01',
    sandboxAuthAllowed: false,
    authProviderMode: 'oidc' as const,
    oidcConfigured: true,
  };
  private readonly meEndpoint: string;
  private readonly healthEndpoint: string;
  private readonly loginEndpoint: string;
  private readonly logoutEndpoint: string;
  private sandboxActorId: string;
  private session: AuthSession;

  constructor(options: DefaultAuthClientOptions = {}) {
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.allowSandboxFallback = !this.mn01 && (options.allowSandboxFallback ?? true);
    this.meEndpoint = options.meEndpoint ?? '/v2/me';
    this.healthEndpoint = options.healthEndpoint ?? '/v2/health';
    this.loginEndpoint = options.loginEndpoint ?? '/v2/auth/login';
    this.logoutEndpoint = options.logoutEndpoint ?? '/v2/auth/logout';
    this.sandboxActorId =
      options.defaultSandboxActorId && SANDBOX_ACTORS[options.defaultSandboxActorId]
        ? options.defaultSandboxActorId
        : 'wang';
    this.session = this.mn01
      ? buildUnauthenticatedSession({ milestone: 'V2-3', ...this.devicePolicy })
      : this.buildSandboxSession(this.sandboxActorId);
  }

  private buildSandboxSession(actorId: string): AuthSession {
    const actor = SANDBOX_ACTORS[actorId] ?? SANDBOX_ACTORS.wang!;
    return {
      mode: 'sandbox_header',
      actor,
      roles: actor.roles ?? ['DEVELOPER'],
      capabilities: { ...DEFAULT_DEVELOPER_CAPABILITIES },
      milestone: 'V2-1',
      serverTime: null,
      authenticated: true,
      loginUrl: OIDC_START_URL,
      sandboxAuthAllowed: true,
      authProviderMode: 'sandbox',
    };
  }

  private async probeHealthForAuthPolicy(): Promise<HealthResponse | null> {
    try {
      const res = await this.fetchImpl(this.healthEndpoint, {
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
        headers: { Accept: 'application/json' },
      });
      return res.ok ? ((await res.json()) as HealthResponse) : null;
    } catch {
      return null;
    }
  }

  async resolveSession(): Promise<AuthSession> {
    try {
      const res = await this.fetchImpl(this.meEndpoint, {
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
        headers: { Accept: 'application/json' },
      });
      if (res.ok) {
        const body = (await res.json()) as MeEndpointPayload;
        const parsed = parseMePayload(body);
        if (parsed.actor) {
          const policy = resolveSandboxAuthPolicy(body, null);
          this.session = {
            mode: 'cookie_session',
            actor: parsed.actor,
            roles: parsed.roles,
            capabilities: parsed.capabilities,
            milestone: parsed.milestone,
            serverTime: parsed.serverTime,
            authenticated: true,
            loginUrl: parsed.loginUrl,
            sandboxAuthAllowed: policy.sandboxAuthAllowed,
            authProviderMode: policy.authProviderMode,
            ...(this.mn01 ? this.devicePolicy : {}),
            unauthenticatedCode: null,
            unauthenticatedMessage: null,
          };
          return this.session;
        }
      }
      if (res.status === 401) {
        let body: Me401AuthPayload | null = null;
        try {
          body = (await res.json()) as Me401AuthPayload;
        } catch {
          body = null;
        }
        const health = await this.probeHealthForAuthPolicy();
        const policy = resolveSandboxAuthPolicy(body, health);
        const errInfo = extract401ErrorInfo(body);
        this.session = buildUnauthenticatedSession({
          milestone: health?.milestone ?? this.session.milestone,
          loginUrl: policy.loginUrl,
          sandboxAuthAllowed: policy.sandboxAuthAllowed,
          authProviderMode: policy.authProviderMode,
          oidcConfigured: policy.oidcConfigured,
          ...(this.mn01 ? this.devicePolicy : {}),
          code: errInfo.code,
          message: errInfo.message,
        });
        return this.session;
      }
      if ((res.status === 404 || res.status === 405) && this.allowSandboxFallback) {
        this.session = this.buildSandboxSession(this.sandboxActorId);
        return this.session;
      }
    } catch {
      if (this.allowSandboxFallback) {
        this.session = this.buildSandboxSession(this.sandboxActorId);
        return this.session;
      }
    }
    this.session = buildUnauthenticatedSession({
      milestone: 'V2-1',
      loginUrl: OIDC_START_URL,
      sandboxAuthAllowed: true,
      authProviderMode: 'sandbox',
      ...(this.mn01 ? this.devicePolicy : {}),
    });
    return this.session;
  }

  async loginWithCookie(userId: string): Promise<AuthSession> {
    if (this.mn01) throw new Error('仅允许 mn01 本人确认登录');
    const res = await this.fetchImpl(this.loginEndpoint, {
      method: 'POST',
      credentials: 'include',
      cache: 'no-store',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'Idempotency-Key': generateIdempotencyKey('login'),
      },
      body: JSON.stringify({ user_id: userId.trim() }),
    });
    if (!res.ok) {
      let errBody: unknown = undefined;
      try {
        errBody = await res.json();
      } catch {
        errBody = undefined;
      }
      throw normalizeApiError(res.status, errBody);
    }
    return this.resolveSession();
  }

  async logout(): Promise<AuthSession> {
    const prev = {
      milestone: this.session.milestone || 'V2-1',
      loginUrl:
        this.session.authProviderMode === 'oidc_only' && this.session.oidcConfigured === false
          ? null
          : this.session.loginUrl ?? OIDC_START_URL,
      sandboxAuthAllowed: this.session.sandboxAuthAllowed ?? true,
      authProviderMode: this.session.authProviderMode ?? 'sandbox',
      oidcConfigured: this.session.oidcConfigured,
    };
    clearPostLoginReturnPath();
    try {
      const res = await this.fetchImpl(this.logoutEndpoint, {
        method: 'POST',
        credentials: 'include',
        cache: 'no-store',
        headers: {
          Accept: 'application/json',
          'Idempotency-Key': generateIdempotencyKey('logout'),
        },
      });
      if (!res.ok && res.status !== 401) {
        let errBody: unknown = undefined;
        try {
          errBody = await res.json();
        } catch {
          errBody = undefined;
        }
        throw normalizeApiError(res.status, errBody);
      }
    } finally {
      this.session = buildUnauthenticatedSession(prev);
    }
    return this.session;
  }

  getSession(): AuthSession { return this.session; }
  getMode(): AuthMode { return this.session.mode; }
  getCredentials(): RequestCredentials { return 'include'; }
  getRequestHeaders(extra: Record<string, string> = {}): Record<string, string> {
    const headers: Record<string, string> = { Accept: 'application/json', ...extra };
    if (this.session.mode === 'sandbox_header' && this.session.actor) {
      headers['X-Actor-Id'] = this.session.actor.id;
    }
    return headers;
  }
  switchSandboxActor(actorId: string): AuthSession {
    if (this.session.mode !== 'sandbox_header') {
      throw new Error('Cookie 会话模式下禁止直接切换 X-Actor-Id，请通过登出/登录切换账号');
    }
    if (!SANDBOX_ACTORS[actorId]) throw new Error(`未知的 V2-1 联调账号: ${actorId}`);
    this.sandboxActorId = actorId;
    this.session = this.buildSandboxSession(actorId);
    return this.session;
  }
  getKnownSandboxActors(): Actor[] { return Object.values(SANDBOX_ACTORS); }
}

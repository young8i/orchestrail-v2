import { normalizeApiError } from './errors';
import type { Actor, AuthMode, AuthSession, UserCapabilities } from './types';

export const OIDC_START_URL = '/v2/auth/oidc/start';

export const SANDBOX_ACTORS: Record<string, Actor> = {
  wang: { id: 'wang', name: '王工', dept: '订单交易组', org_id: 'org-1', roles: ['DEVELOPER'] },
  li: { id: 'li', name: '李工', dept: '订单交易组', org_id: 'org-1', roles: ['DEVELOPER'] },
};

/**
 * Wave 0 沙箱同源 Cookie 登录快捷账号清单（对齐 0ff4173 POST /v2/auth/login）
 */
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

/**
 * 为每次认证 POST（login/logout）生成合法的唯一 Idempotency-Key：
 * 1–128 字符、不含任何空白字符（对齐 0ff4173 后端校验规则）。
 */
export function generateIdempotencyKey(prefix = 'op'): string {
  const cleanPrefix = prefix.replace(/\s+/g, '').slice(0, 24) || 'op';
  const randomPart =
    typeof globalThis.crypto !== 'undefined' && typeof globalThis.crypto.randomUUID === 'function'
      ? globalThis.crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}-${Math.random().toString(36).slice(2, 10)}`;
  return `${cleanPrefix}-${randomPart}`.slice(0, 128);
}

export interface AuthClient {
  /**
   * 探测当前鉴权态（对齐 0ff4173 GET /v2/me）：
   * 1. 以 credentials: 'include' 探测 GET /v2/me；
   * 2. 返回 200 -> cookie_session 模式，消费 user / roles[] / 6 项 capabilities / milestone；
   * 3. 返回 401 -> cookie_session 未认证态，展示登录引导（绝不回退演示头）；
   * 4. 返回 404/405 -> 仅当对接尚未上线 /v2/me 的早期 V2-1 后端时平滑回退 sandbox_header（X-Actor-Id）。
   */
  resolveSession(): Promise<AuthSession>;
  /**
   * 同源 Cookie 沙箱登录（POST /v2/auth/login + 唯一 Idempotency-Key + credentials: 'include'），
   * 成功后自动刷新 GET /v2/me 返回权威会话。
   */
  loginWithCookie(userId: string): Promise<AuthSession>;
  /**
   * 同源 Cookie 登出（POST /v2/auth/logout + 唯一 Idempotency-Key + credentials: 'include'），
   * 撤销会话并重置本地认证态为未认证。
   */
  logout(): Promise<AuthSession>;
  getSession(): AuthSession;
  getCredentials(): RequestCredentials;
  getRequestHeaders(extra?: Record<string, string>): Record<string, string>;
  switchSandboxActor(actorId: string): AuthSession;
  getKnownSandboxActors(): Actor[];
}

interface MeEndpointPayload {
  user?: {
    id?: string;
    name?: string;
    email?: string;
    dept?: string;
    org_id?: string;
  };
  roles?: string[];
  capabilities?: Partial<UserCapabilities>;
  milestone?: string;
  server_time?: string;
  login_url?: string;
  /* 兼容简化载荷 */
  id?: string;
  user_id?: string;
  name?: string;
  display_name?: string;
  dept?: string;
  department?: string;
  actor?: {
    id?: string;
    name?: string;
    dept?: string;
    roles?: string[];
  };
}

export interface DefaultAuthClientOptions {
  fetchImpl?: typeof fetch;
  defaultSandboxActorId?: string;
  allowSandboxFallback?: boolean;
  meEndpoint?: string;
  loginEndpoint?: string;
  logoutEndpoint?: string;
}

function normalizeCapabilities(raw?: Partial<UserCapabilities>): UserCapabilities {
  return {
    can_create_task: Boolean(raw?.can_create_task ?? false),
    can_manage_project_policy: Boolean(raw?.can_manage_project_policy ?? false),
    can_trigger_emergency_halt: Boolean(raw?.can_trigger_emergency_halt ?? false),
    can_verify_ops_safe_stop: Boolean(raw?.can_verify_ops_safe_stop ?? false),
    can_review_quarantine: Boolean(raw?.can_review_quarantine ?? false),
    can_view_audit_logs: Boolean(raw?.can_view_audit_logs ?? false),
  };
}

function parseMePayload(data: MeEndpointPayload): {
  actor: Actor | null;
  roles: string[];
  capabilities: UserCapabilities;
  milestone: string;
  serverTime: string | null;
  loginUrl: string;
} {
  const source = data.user ?? data.actor ?? data;
  const id = source.id ?? data.user_id;
  const name = source.name ?? data.display_name;
  const roles = Array.isArray(data.roles)
    ? data.roles
    : Array.isArray(data.actor?.roles)
      ? data.actor.roles
      : ['DEVELOPER'];

  if (!id || !name) {
    return {
      actor: null,
      roles: [],
      capabilities: { ...EMPTY_CAPABILITIES },
      milestone: data.milestone ?? 'V2-1',
      serverTime: data.server_time ?? null,
      loginUrl: data.login_url ?? OIDC_START_URL,
    };
  }

  return {
    actor: {
      id,
      name,
      dept: source.dept ?? data.department ?? '研发团队',
      email: data.user?.email,
      org_id: data.user?.org_id,
      roles,
    },
    roles,
    capabilities: data.capabilities
      ? normalizeCapabilities(data.capabilities)
      : { ...DEFAULT_DEVELOPER_CAPABILITIES },
    milestone: data.milestone ?? 'V2-1',
    serverTime: data.server_time ?? null,
    loginUrl: data.login_url ?? OIDC_START_URL,
  };
}

/**
 * 独立认证适配器：
 * - Wave 0 生产/联调采用同源 HttpOnly + SameSite=Lax Cookie 会话（orchestrail_session），
 *   后端当前无独立 csrf_token / X-CSRF-Token 校验（OIDC 登录回调校验 state）；
 * - 仅认证流（POST /v2/auth/login、POST /v2/auth/logout）在此封装并携带唯一 Idempotency-Key，
 *   业务 ReadOnlyApiClient 严格保持仅允许 GET。
 */
export class DefaultAuthClient implements AuthClient {
  private readonly fetchImpl: typeof fetch;
  private readonly allowSandboxFallback: boolean;
  private readonly meEndpoint: string;
  private readonly loginEndpoint: string;
  private readonly logoutEndpoint: string;
  private sandboxActorId: string;
  private session: AuthSession;

  constructor(options: DefaultAuthClientOptions = {}) {
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.allowSandboxFallback = options.allowSandboxFallback ?? true;
    this.meEndpoint = options.meEndpoint ?? '/v2/me';
    this.loginEndpoint = options.loginEndpoint ?? '/v2/auth/login';
    this.logoutEndpoint = options.logoutEndpoint ?? '/v2/auth/logout';
    const initialId =
      options.defaultSandboxActorId && SANDBOX_ACTORS[options.defaultSandboxActorId]
        ? options.defaultSandboxActorId
        : 'wang';
    this.sandboxActorId = initialId;
    const actor = SANDBOX_ACTORS[initialId] ?? SANDBOX_ACTORS.wang!;
    this.session = {
      mode: 'sandbox_header',
      actor,
      roles: actor.roles ?? ['DEVELOPER'],
      capabilities: { ...DEFAULT_DEVELOPER_CAPABILITIES },
      milestone: 'V2-1',
      authenticated: true,
      loginUrl: OIDC_START_URL,
    };
  }

  async resolveSession(): Promise<AuthSession> {
    try {
      const res = await this.fetchImpl(this.meEndpoint, {
        method: 'GET',
        credentials: 'include',
        cache: 'no-store',
        headers: {
          Accept: 'application/json',
        },
      });

      if (res.ok) {
        const body = (await res.json()) as MeEndpointPayload;
        const parsed = parseMePayload(body);
        if (parsed.actor) {
          this.session = {
            mode: 'cookie_session',
            actor: parsed.actor,
            roles: parsed.roles,
            capabilities: parsed.capabilities,
            milestone: parsed.milestone,
            serverTime: parsed.serverTime,
            authenticated: true,
            loginUrl: parsed.loginUrl,
          };
          return this.session;
        }
      }

      if (res.status === 401) {
        let loginUrl = OIDC_START_URL;
        try {
          const body = (await res.json()) as {
            login_url?: string;
            error?: { details?: { login_url?: string } };
            detail?: { login_url?: string };
          };
          loginUrl =
            body.login_url ??
            body.error?.details?.login_url ??
            body.detail?.login_url ??
            OIDC_START_URL;
        } catch {
          // 0ff4173 未认证 /v2/me 返回标准 401 Envelope（无 login_url），默认指向 /v2/auth/oidc/start
        }
        this.session = {
          mode: 'cookie_session',
          actor: null,
          roles: [],
          capabilities: { ...EMPTY_CAPABILITIES },
          milestone: 'V2-1',
          serverTime: null,
          authenticated: false,
          loginUrl,
        };
        return this.session;
      }

      // 仅当后端尚未实现 /v2/me（404/405）时平滑回退到早期 V2-1 种子身份头
      if ((res.status === 404 || res.status === 405) && this.allowSandboxFallback) {
        return this.useSandboxFallback();
      }
    } catch {
      if (this.allowSandboxFallback) {
        return this.useSandboxFallback();
      }
    }

    this.session = {
      mode: 'cookie_session',
      actor: null,
      roles: [],
      capabilities: { ...EMPTY_CAPABILITIES },
      milestone: 'V2-1',
      authenticated: false,
      loginUrl: OIDC_START_URL,
    };
    return this.session;
  }

  async loginWithCookie(userId: string): Promise<AuthSession> {
    const cleanUserId = userId.trim();
    const res = await this.fetchImpl(this.loginEndpoint, {
      method: 'POST',
      credentials: 'include',
      cache: 'no-store',
      headers: {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        'Idempotency-Key': generateIdempotencyKey('login'),
      },
      body: JSON.stringify({ user_id: cleanUserId }),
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
      this.session = {
        mode: 'cookie_session',
        actor: null,
        roles: [],
        capabilities: { ...EMPTY_CAPABILITIES },
        milestone: this.session.milestone || 'V2-1',
        serverTime: null,
        authenticated: false,
        loginUrl: OIDC_START_URL,
      };
    }
    return this.session;
  }

  private useSandboxFallback(): AuthSession {
    const actor = SANDBOX_ACTORS[this.sandboxActorId] ?? SANDBOX_ACTORS.wang!;
    this.session = {
      mode: 'sandbox_header',
      actor,
      roles: actor.roles ?? ['DEVELOPER'],
      capabilities: { ...DEFAULT_DEVELOPER_CAPABILITIES },
      milestone: 'V2-1',
      serverTime: null,
      authenticated: true,
      loginUrl: OIDC_START_URL,
    };
    return this.session;
  }

  getSession(): AuthSession {
    return this.session;
  }

  getMode(): AuthMode {
    return this.session.mode;
  }

  getCredentials(): RequestCredentials {
    return 'include';
  }

  getRequestHeaders(extra: Record<string, string> = {}): Record<string, string> {
    const headers: Record<string, string> = {
      Accept: 'application/json',
      ...extra,
    };

    // Cookie 会话模式无需 X-Actor-Id 或 X-CSRF-Token；仅早期 V2-1 回退模式附带 X-Actor-Id
    if (this.session.mode === 'sandbox_header' && this.session.actor) {
      headers['X-Actor-Id'] = this.session.actor.id;
    }

    return headers;
  }

  switchSandboxActor(actorId: string): AuthSession {
    if (this.session.mode !== 'sandbox_header') {
      throw new Error('Cookie 会话模式下禁止直接切换 X-Actor-Id，请通过登出/登录切换账号');
    }
    const next = SANDBOX_ACTORS[actorId];
    if (!next) {
      throw new Error(`未知的 V2-1 联调账号: ${actorId}`);
    }
    this.sandboxActorId = actorId;
    this.session = {
      mode: 'sandbox_header',
      actor: next,
      roles: next.roles ?? ['DEVELOPER'],
      capabilities: { ...DEFAULT_DEVELOPER_CAPABILITIES },
      milestone: 'V2-1',
      authenticated: true,
      loginUrl: OIDC_START_URL,
    };
    return this.session;
  }

  getKnownSandboxActors(): Actor[] {
    return Object.values(SANDBOX_ACTORS);
  }
}

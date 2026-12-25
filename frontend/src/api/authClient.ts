import type { Actor, AuthMode, AuthSession, UserCapabilities } from './types';

export const SANDBOX_ACTORS: Record<string, Actor> = {
  wang: { id: 'wang', name: '王工', dept: '订单交易组', org_id: 'org-1', roles: ['DEVELOPER'] },
  li: { id: 'li', name: '李工', dept: '订单交易组', org_id: 'org-1', roles: ['DEVELOPER'] },
};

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

export interface AuthClient {
  /**
   * 探测当前鉴权态（对齐 2715c10 契约 §2.1 GET /v2/me）：
   * 1. 优先以 credentials: 'include' 探测 GET /v2/me；
   * 2. 若返回 200，进入 cookie_session 模式并消费 user / roles[] / 6 项 capabilities / milestone；
   * 3. 若返回 401，保持 cookie_session 并标记未登录（引导 OAuth/Cookie 登录）；
   * 4. 若返回 404/405（当前本地 V2-1 后端尚未实现 /v2/me），平滑回退为 sandbox_header（X-Actor-Id）联调模式。
   */
  resolveSession(): Promise<AuthSession>;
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
  csrf_token?: string;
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
  csrfToken: string | null;
  loginUrl: string | null;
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
      capabilities: EMPTY_CAPABILITIES,
      milestone: data.milestone ?? 'V2-1',
      serverTime: data.server_time ?? null,
      csrfToken: data.csrf_token ?? null,
      loginUrl: data.login_url ?? null,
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
    csrfToken: data.csrf_token ?? null,
    loginUrl: data.login_url ?? null,
  };
}

export class DefaultAuthClient implements AuthClient {
  private readonly fetchImpl: typeof fetch;
  private readonly allowSandboxFallback: boolean;
  private readonly meEndpoint: string;
  private sandboxActorId: string;
  private session: AuthSession;

  constructor(options: DefaultAuthClientOptions = {}) {
    this.fetchImpl = options.fetchImpl ?? ((input, init) => globalThis.fetch(input, init));
    this.allowSandboxFallback = options.allowSandboxFallback ?? true;
    this.meEndpoint = options.meEndpoint ?? '/v2/me';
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
            csrfToken: parsed.csrfToken,
            loginUrl: parsed.loginUrl,
          };
          return this.session;
        }
      }

      if (res.status === 401) {
        let loginUrl: string | null = null;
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
            null;
        } catch {
          // ignore non-JSON 401 body
        }
        this.session = {
          mode: 'cookie_session',
          actor: null,
          roles: [],
          capabilities: { ...EMPTY_CAPABILITIES },
          milestone: 'V2-1',
          authenticated: false,
          csrfToken: null,
          loginUrl,
        };
        return this.session;
      }

      // /v2/me 尚未实现（404/405）时平滑回退到 V2-1 种子用户联调头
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
    };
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
      csrfToken: null,
      loginUrl: null,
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

    if (this.session.mode === 'sandbox_header' && this.session.actor) {
      headers['X-Actor-Id'] = this.session.actor.id;
    } else if (this.session.mode === 'cookie_session' && this.session.csrfToken) {
      headers['X-CSRF-Token'] = this.session.csrfToken;
    }

    return headers;
  }

  switchSandboxActor(actorId: string): AuthSession {
    if (this.session.mode !== 'sandbox_header') {
      throw new Error('Cookie 会话模式下禁止在前端切换种子账号');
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
    };
    return this.session;
  }

  getKnownSandboxActors(): Actor[] {
    return Object.values(SANDBOX_ACTORS);
  }
}

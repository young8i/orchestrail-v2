import type { HealthResponse, NavView } from './types';

export const OIDC_START_URL = '/v2/auth/oidc/start';
export const POST_LOGIN_RETURN_STORAGE_KEY = 'orchestrail_v2_post_login_return';

const VALID_NAV_VIEWS: ReadonlySet<string> = new Set<NavView>([
  'workbench',
  'create',
  'task',
  'delivery',
  'project',
  'admin',
]);

const CALLBACK_CLEANUP_PARAMS = [
  'oidc_error',
  'oidc_error_description',
  'error',
  'error_code',
  'error_description',
  'code',
  'state',
  'session_state',
] as const;

interface AuthDetailFields {
  login_url?: string | null;
  oidc_login_url?: string | null;
  auth_mode?: string;
  allow_sandbox_auth?: boolean;
  sandbox_auth_enabled?: boolean;
  [key: string]: unknown;
}

export interface Me401AuthPayload extends AuthDetailFields {
  code?: string;
  message?: string;
  error?: { code?: string; message?: string; details?: AuthDetailFields };
  detail?: string | ({ code?: string; message?: string } & AuthDetailFields);
}

export interface SandboxAuthPolicy {
  sandboxAuthAllowed: boolean;
  authProviderMode: 'oidc' | 'oidc_only' | 'sandbox';
  loginUrl: string | null;
  oidcConfigured: boolean;
}

export interface OidcCallbackError {
  code: string;
  title: string;
  guidance: string;
  rawDescription?: string | null;
}

const AUTH_ERROR_DESCRIPTIONS: Record<string, { title: string; guidance: string }> = {
  UNAUTHENTICATED: {
    title: '未登录或当前会话未建立',
    guidance: '请点击下方入口完成企业统一身份认证登录；未认证状态下系统默认拒绝访问任何任务或内部配置。',
  },
  SESSION_EXPIRED: {
    title: '当前登录会话已过期',
    guidance: '为保障受控研发与交付安全，会话已自动失效并清空页面内存，请重新使用企业身份登录。',
  },
  OIDC_CALLBACK_FAILED: {
    title: '企业身份认证回调失败',
    guidance: '企业身份提供方（OIDC IdP）返回异常或令牌交换失败，请点击「重新使用企业身份登录」重试。',
  },
  OIDC_STATE_MISMATCH: {
    title: '企业登录状态校验失败（State 不匹配）',
    guidance: '可能因登录页停留超时、跨标签页回调或刷新旧回调链接导致，请重新发起企业身份登录。',
  },
  OIDC_NONCE_MISMATCH: {
    title: '身份令牌防重放校验失败（Nonce 不匹配）',
    guidance: '本次登录凭证校验未通过，请重新发起企业身份登录。',
  },
  OIDC_ACCESS_DENIED: {
    title: '企业身份认证已取消或未获准访问',
    guidance: '您取消了本次授权，或当前企业账号尚未加入 Orchestrail V2 访问白名单，请联系平台管理员核查。',
  },
  OIDC_IDP_UNAVAILABLE: {
    title: '企业统一身份认证服务暂不可用',
    guidance: '当前无法连接企业身份提供方（OIDC IdP），请稍后点击「重新使用企业身份登录」重试。',
  },
};

function normalizeOidcCode(rawCode: string): string {
  const clean = rawCode.trim().toUpperCase().replace(/[^A-Z0-9_]/g, '_');
  if (clean === 'STATE_MISMATCH' || clean === 'INVALID_STATE') return 'OIDC_STATE_MISMATCH';
  if (clean === 'CALLBACK_FAILED' || clean === 'TOKEN_EXCHANGE_FAILED') return 'OIDC_CALLBACK_FAILED';
  if (clean === 'ACCESS_DENIED' || clean === 'LOGIN_REQUIRED') return 'OIDC_ACCESS_DENIED';
  if (clean === 'INVALID_NONCE' || clean === 'NONCE_MISMATCH') return 'OIDC_NONCE_MISMATCH';
  if (clean === 'TEMPORARILY_UNAVAILABLE' || clean === 'SERVER_ERROR') return 'OIDC_IDP_UNAVAILABLE';
  return clean || 'OIDC_CALLBACK_FAILED';
}

export function describeAuthErrorForLogin(
  code?: string | null,
  rawDescription?: string | null,
): OidcCallbackError {
  const normalized = normalizeOidcCode(code || 'UNAUTHENTICATED');
  const mapped = AUTH_ERROR_DESCRIPTIONS[normalized];
  const safeDesc = rawDescription
    ? rawDescription.replace(/[\r\n\t]+/g, ' ').trim().slice(0, 180)
    : null;
  if (mapped) {
    return {
      code: normalized,
      title: mapped.title,
      guidance: safeDesc ? `${mapped.guidance}（详情：${safeDesc}）` : mapped.guidance,
      rawDescription: safeDesc,
    };
  }
  return {
    code: normalized,
    title: `企业身份登录异常（${normalized}）`,
    guidance: safeDesc
      ? `${safeDesc}。请点击「重新使用企业身份登录」重试，切勿反复刷新回调地址。`
      : '请点击「重新使用企业身份登录」重新发起企业身份认证；若持续失败请联系平台运维。',
    rawDescription: safeDesc,
  };
}

export function parseOidcCallbackErrorFromSearch(search: string): OidcCallbackError | null {
  if (!search) return null;
  const params = new URLSearchParams(search.startsWith('?') ? search.slice(1) : search);
  const rawCode = params.get('oidc_error') ?? params.get('error_code') ?? params.get('error') ?? null;
  if (!rawCode || !rawCode.trim()) return null;
  const rawDesc = params.get('oidc_error_description') ?? params.get('error_description') ?? null;
  return describeAuthErrorForLogin(rawCode, rawDesc);
}

/** 清理 URL 中的 OIDC 回调错误及临时 state/code 参数，保留 ?view= 与 ?task= 深链。 */
export function cleanOidcCallbackUrlParams(): void {
  if (typeof window === 'undefined') return;
  const params = new URLSearchParams(window.location.search);
  let mutated = false;
  for (const key of CALLBACK_CLEANUP_PARAMS) {
    if (params.has(key)) {
      params.delete(key);
      mutated = true;
    }
  }
  if (mutated && typeof window.history?.replaceState === 'function') {
    const nextQs = params.toString();
    const nextUrl = `${window.location.pathname || '/'}${nextQs ? `?${nextQs}` : ''}${window.location.hash || ''}`;
    try {
      window.history.replaceState(null, '', nextUrl);
    } catch {
      // ignore restricted history environments
    }
  }
}

export function extractAndCleanOidcCallbackError(): OidcCallbackError | null {
  if (typeof window === 'undefined') return null;
  const parsed = parseOidcCallbackErrorFromSearch(window.location.search);
  cleanOidcCallbackUrlParams();
  return parsed;
}

/** 仅允许 SPA 根路径同源相对地址，并仅保留安全白名单参数 view / task。 */
export function sanitizeSameOriginReturnPath(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed.startsWith('/') || trimmed.startsWith('//') || /[\\\r\n]/.test(trimmed)) {
    return null;
  }
  const qIndex = trimmed.indexOf('?');
  const pathPart = qIndex >= 0 ? trimmed.slice(0, qIndex) : trimmed;
  const queryPart = qIndex >= 0 ? trimmed.slice(qIndex + 1).split('#')[0] ?? '' : '';
  if (pathPart !== '' && pathPart !== '/') return null;

  const params = new URLSearchParams(queryPart);
  const taskRaw = params.get('task')?.trim() ?? '';
  const taskId = /^[A-Za-z0-9._-]{1,64}$/.test(taskRaw) ? taskRaw : null;
  const viewRaw = params.get('view')?.trim() ?? '';
  const view: NavView | null = VALID_NAV_VIEWS.has(viewRaw) ? (viewRaw as NavView) : null;
  if (!taskId && (!view || view === 'workbench')) return null;

  const cleanParams = new URLSearchParams();
  if (taskId) {
    cleanParams.set('view', view && view !== 'workbench' ? view : 'task');
    cleanParams.set('task', taskId);
  } else if (view) {
    cleanParams.set('view', view);
  }
  return `/?${cleanParams.toString()}`;
}

export function savePostLoginReturnPath(rawPath?: string | null): string | null {
  if (typeof window === 'undefined') return null;
  const candidate = rawPath ?? `${window.location.pathname || '/'}${window.location.search || ''}`;
  const safePath = sanitizeSameOriginReturnPath(candidate);
  if (!safePath) return null;
  try {
    window.sessionStorage.setItem(POST_LOGIN_RETURN_STORAGE_KEY, safePath);
  } catch {
    // ignore storage errors
  }
  return safePath;
}

export function readPostLoginReturnPath(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    return sanitizeSameOriginReturnPath(window.sessionStorage.getItem(POST_LOGIN_RETURN_STORAGE_KEY));
  } catch {
    return null;
  }
}

export function clearPostLoginReturnPath(): void {
  if (typeof window === 'undefined') return;
  try {
    window.sessionStorage.removeItem(POST_LOGIN_RETURN_STORAGE_KEY);
  } catch {
    // ignore
  }
}

export function consumePostLoginReturnPath(): {
  path: string;
  view: NavView;
  taskId: string | null;
} | null {
  const safePath = readPostLoginReturnPath();
  clearPostLoginReturnPath();
  if (!safePath) return null;
  const qIndex = safePath.indexOf('?');
  const params = new URLSearchParams(qIndex >= 0 ? safePath.slice(qIndex + 1) : '');
  const taskId = params.get('task');
  const viewParam = params.get('view');
  const view: NavView =
    viewParam && VALID_NAV_VIEWS.has(viewParam)
      ? (viewParam as NavView)
      : taskId
        ? 'task'
        : 'workbench';
  return { path: safePath, view, taskId };
}

export function sanitizeExplicitLoginUrl(rawUrl: string | null | undefined): string | null {
  if (!rawUrl) return null;
  const trimmed = rawUrl.trim();
  if (trimmed.startsWith('/') && !trimmed.startsWith('//') && !/[\\\r\n]/.test(trimmed)) {
    return trimmed;
  }
  return null;
}

export function sanitizeSafeLoginUrl(rawUrl: string | null | undefined): string {
  return sanitizeExplicitLoginUrl(rawUrl) ?? OIDC_START_URL;
}

export function buildOidcStartHref(
  loginUrl: string | null | undefined,
  returnPath?: string | null,
): string | null {
  const safeBase = sanitizeExplicitLoginUrl(loginUrl);
  if (!safeBase) return null;
  const safeNext = sanitizeSameOriginReturnPath(returnPath);
  if (!safeNext) return safeBase;
  const sep = safeBase.includes('?') ? '&' : '?';
  if (/(?:[?&])next=/.test(safeBase)) return safeBase;
  return `${safeBase}${sep}next=${encodeURIComponent(safeNext)}`;
}

function readExplicitSandboxFlag(me401?: Me401AuthPayload | null, health?: HealthResponse | null): boolean | null {
  const detailObj = me401?.detail && typeof me401.detail === 'object' ? me401.detail : undefined;
  for (const flag of [
    me401?.allow_sandbox_auth,
    me401?.sandbox_auth_enabled,
    me401?.error?.details?.allow_sandbox_auth,
    me401?.error?.details?.sandbox_auth_enabled,
    detailObj?.allow_sandbox_auth,
    detailObj?.sandbox_auth_enabled,
    health?.allow_sandbox_auth,
    health?.sandbox_auth_enabled,
  ]) {
    if (typeof flag === 'boolean') return flag;
  }
  return null;
}

function readAuthModeSignal(me401?: Me401AuthPayload | null, health?: HealthResponse | null): string | null {
  const detailObj = me401?.detail && typeof me401.detail === 'object' ? me401.detail : undefined;
  for (const mode of [
    me401?.auth_mode,
    me401?.error?.details?.auth_mode,
    detailObj?.auth_mode,
    health?.auth_mode,
  ]) {
    if (typeof mode === 'string' && mode.trim()) return mode.trim().toLowerCase();
  }
  return null;
}

function readExplicitLoginUrl(me401?: Me401AuthPayload | null, health?: HealthResponse | null): string | null {
  const detailObj = me401?.detail && typeof me401.detail === 'object' ? me401.detail : undefined;
  for (const raw of [
    me401?.login_url,
    me401?.oidc_login_url,
    me401?.error?.details?.login_url,
    me401?.error?.details?.oidc_login_url,
    detailObj?.login_url,
    detailObj?.oidc_login_url,
    health?.oidc_login_url,
  ]) {
    const safe = sanitizeExplicitLoginUrl(raw);
    if (safe) return safe;
  }
  return null;
}

/**
 * 判断认证模式与 OIDC 登录入口：
 * - auth_mode === 'oidc_only' 且禁沙箱且未配置 login_url/oidc_login_url：绝不回填默认 /v2/auth/oidc/start；
 * - auth_mode === 'oidc' 或提供非空登录入口：正常启用企业 OIDC 登录；
 * - dev/sandbox 或旧后端缺省时保留沙箱快捷登录。
 */
export function resolveSandboxAuthPolicy(
  me401?: Me401AuthPayload | null,
  health?: HealthResponse | null,
): SandboxAuthPolicy {
  const explicitLoginUrl = readExplicitLoginUrl(me401, health);
  const explicitFlag = readExplicitSandboxFlag(me401, health);
  const authMode = readAuthModeSignal(me401, health);

  if (authMode === 'oidc_only' && explicitFlag !== true) {
    return {
      sandboxAuthAllowed: false,
      authProviderMode: 'oidc_only',
      loginUrl: explicitLoginUrl,
      oidcConfigured: Boolean(explicitLoginUrl),
    };
  }

  const fallbackLoginUrl = explicitLoginUrl ?? OIDC_START_URL;

  if (explicitFlag !== null) {
    return {
      sandboxAuthAllowed: explicitFlag,
      authProviderMode: explicitFlag ? 'sandbox' : 'oidc',
      loginUrl: fallbackLoginUrl,
      oidcConfigured: true,
    };
  }

  if (authMode === 'oidc' || authMode === 'enterprise_oidc') {
    return { sandboxAuthAllowed: false, authProviderMode: 'oidc', loginUrl: fallbackLoginUrl, oidcConfigured: true };
  }
  if (authMode === 'sandbox' || authMode === 'dev_sandbox' || authMode === 'dev') {
    return { sandboxAuthAllowed: true, authProviderMode: 'sandbox', loginUrl: fallbackLoginUrl, oidcConfigured: true };
  }

  const healthMode = (health?.mode ?? '').trim().toLowerCase();
  if (
    healthMode &&
    /(^|_|-)(prod|production|staging|enterprise|oidc)(_|-|$)/.test(healthMode) &&
    !healthMode.includes('dev') &&
    !healthMode.includes('sandbox')
  ) {
    return { sandboxAuthAllowed: false, authProviderMode: 'oidc', loginUrl: fallbackLoginUrl, oidcConfigured: true };
  }

  return { sandboxAuthAllowed: true, authProviderMode: 'sandbox', loginUrl: fallbackLoginUrl, oidcConfigured: true };
}

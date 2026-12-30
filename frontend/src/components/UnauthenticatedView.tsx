import { COOKIE_SANDBOX_ACCOUNTS, OIDC_START_URL } from '../api/authClient';
import type { ApiError } from '../api/errors';
import {
  buildOidcStartHref,
  describeAuthErrorForLogin,
  readPostLoginReturnPath,
  resolveSandboxAuthPolicy,
  sanitizeExplicitLoginUrl,
  sanitizeSameOriginReturnPath,
  savePostLoginReturnPath,
  type OidcCallbackError,
} from '../api/oidcAuth';
import type { AuthSession, HealthResponse } from '../api/types';
import { GuardBanner } from './GuardBanner';

export interface UnauthenticatedViewProps {
  authSession: AuthSession;
  health?: HealthResponse | null;
  authBusy: boolean;
  authError: ApiError | null;
  oidcCallbackError?: OidcCallbackError | null;
  onLoginWithCookie: (userId: string) => Promise<void>;
  onRefresh: () => Promise<void>;
}

function extractTaskFromReturnPath(path: string | null): string | null {
  if (!path) return null;
  const qIndex = path.indexOf('?');
  if (qIndex < 0) return null;
  return new URLSearchParams(path.slice(qIndex + 1)).get('task');
}

export function UnauthenticatedView({
  authSession,
  health,
  authBusy,
  authError,
  oidcCallbackError,
  onLoginWithCookie,
  onRefresh,
}: UnauthenticatedViewProps) {
  const healthPolicy = health ? resolveSandboxAuthPolicy(null, health) : null;
  const sandboxAuthAllowed =
    authSession.sandboxAuthAllowed !== undefined
      ? authSession.sandboxAuthAllowed && (healthPolicy ? healthPolicy.sandboxAuthAllowed : true)
      : (healthPolicy?.sandboxAuthAllowed ?? true);

  const effectiveMode = (
    authSession.authProviderMode ??
    healthPolicy?.authProviderMode ??
    (sandboxAuthAllowed ? 'sandbox' : 'oidc')
  ).toLowerCase();

  const explicitSessionUrl = sanitizeExplicitLoginUrl(authSession.loginUrl);
  const explicitHealthUrl = sanitizeExplicitLoginUrl(healthPolicy?.loginUrl);
  const isOidcOnlyUnconfigured =
    !sandboxAuthAllowed &&
    (effectiveMode === 'oidc_only' || authSession.oidcConfigured === false) &&
    !explicitSessionUrl &&
    !explicitHealthUrl;

  const baseLoginUrl = isOidcOnlyUnconfigured
    ? null
    : (explicitSessionUrl ?? explicitHealthUrl ?? OIDC_START_URL);

  const currentUrlPath =
    typeof window !== 'undefined'
      ? sanitizeSameOriginReturnPath(`${window.location.pathname || '/'}${window.location.search || ''}`)
      : null;
  const returnPath = currentUrlPath ?? readPostLoginReturnPath();
  const returnTaskId = extractTaskFromReturnPath(returnPath);
  const mn01 = baseLoginUrl === "/v2/auth/oidc/start?device=mn01";
  const oidcHref = baseLoginUrl ? buildOidcStartHref(baseLoginUrl, returnPath) : null;

  const effectiveErrorCode =
    oidcCallbackError?.code ?? authError?.code ?? authSession.unauthenticatedCode ?? 'UNAUTHENTICATED';
  const effectiveErrorDesc = oidcCallbackError
    ? oidcCallbackError
    : describeAuthErrorForLogin(
        effectiveErrorCode,
        authError?.serverMessage ?? authSession.unauthenticatedMessage ?? null,
      );
  const isCallbackOrExpiredFailure =
    Boolean(oidcCallbackError) ||
    effectiveErrorCode === 'SESSION_EXPIRED' ||
    effectiveErrorCode === 'OIDC_CALLBACK_FAILED' ||
    effectiveErrorCode === 'OIDC_STATE_MISMATCH' ||
    effectiveErrorCode === 'OIDC_ACCESS_DENIED' ||
    effectiveErrorCode === 'OIDC_NONCE_MISMATCH' ||
    effectiveErrorCode === 'OIDC_IDP_UNAVAILABLE';

  const handleOidcClick = () => {
    if (returnPath) {
      savePostLoginReturnPath(returnPath);
    }
  };

  const workspaceScopeSummary =
    health?.workspace_scope_summary?.trim() ||
    '此受控工作区受项目权限与交付模式策略保护（默认模拟交付，绝不自动合并）。请勿输入未经授权的敏感凭据。';

  if (mn01 && oidcHref && !sandboxAuthAllowed) {
    return (
      <section className="focus-panel bar-accent stack-16" data-testid="unauthenticated-view">
        <h1 className="page-title">登录 Orchestrail V2</h1>
        <p data-testid="health-workspace-scope-summary">{workspaceScopeSummary}</p>
        <p>可登录查看任务、保存草稿。Engineer 授权未就绪时，提交的任务会暂停在规划阶段。</p>
        <p>点击登录后，在 mn01 的 Orchestrail196 目录打开 Confirm.command，核对地址与核对码，完成系统验证后返回本页。</p>
        {isCallbackOrExpiredFailure && <p role="alert">{effectiveErrorDesc.title}，请重新登录。</p>}
        <a className="btn btn-primary" href={oidcHref} onClick={handleOidcClick} data-testid="oidc-login-link">
          使用 mn01 本人确认登录
        </a>
      </section>
    );
  }

  return (
    <div className="stack-24" data-testid="unauthenticated-view">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">登录 Orchestrail V2 受控交付工作台</h1>
          <div className="page-meta">
            <span className="code-chip">HTTP 401 · {effectiveErrorCode}</span>
            <span>
              {sandboxAuthAllowed
                ? '同源 HttpOnly Cookie 会话鉴权 · 未认证默认拒绝访问'
                : isOidcOnlyUnconfigured
                  ? '企业统一身份认证（OIDC）生产模式 · 企业登录服务未配置'
                  : '企业统一身份认证（OIDC）生产模式 · 已关闭开发沙箱登录'}
            </span>
          </div>
        </div>
      </div>

      {health?.workspace_scope_summary ? (
        <div className="callout-strip" data-testid="health-workspace-scope-summary">
          <strong>当前工作区范围说明：</strong>
          {health.workspace_scope_summary}
        </div>
      ) : null}

      <GuardBanner
        variant="error"
        code={isOidcOnlyUnconfigured ? 'OIDC_NOT_CONFIGURED' : effectiveErrorCode}
        title={
          isOidcOnlyUnconfigured
            ? '企业登录服务未配置，请联系平台管理员'
            : isCallbackOrExpiredFailure
              ? effectiveErrorDesc.title
              : '未登录或会话已过期（HTTP 401）'
        }
        description={
          isOidcOnlyUnconfigured
            ? '当前生产环境已关闭开发沙箱登录（oidc_only）且尚未配置企业统一身份认证入口，系统不会自动跳转默认登录地址；请联系平台管理员完成企业 OIDC 配置后重新校验。'
            : isCallbackOrExpiredFailure
              ? effectiveErrorDesc.guidance
              : sandboxAuthAllowed
                ? '请通过企业 OIDC 或本地开发沙箱同源 Cookie 登录入口建立有效会话；登出或会话失效时已自动清空页面内存中的受限任务数据。'
                : '请使用企业统一身份认证（OIDC）建立有效会话；会话失效或登出时已自动清空页面内存中的受限任务数据。'
        }
        action={
          <>
            {oidcHref ? (
              <a
                className="btn btn-primary btn-sm"
                href={oidcHref}
                onClick={handleOidcClick}
                data-testid="oidc-relogin-btn"
              >
                重新使用企业身份登录 ↗
              </a>
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled
                data-testid="oidc-relogin-btn"
              >
                企业登录服务未配置
              </button>
            )}
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              disabled={authBusy}
              onClick={() => void onRefresh()}
            >
              重新校验会话
            </button>
          </>
        }
        testId={
          isOidcOnlyUnconfigured
            ? 'oidc-unconfigured-banner'
            : isCallbackOrExpiredFailure
              ? 'oidc-error-banner'
              : 'unauthenticated-guard-banner'
        }
      />

      {authError &&
      authError.code !== 'UNAUTHENTICATED' &&
      authError.code !== 'SESSION_EXPIRED' &&
      authError.code !== 'OIDC_CALLBACK_FAILED' &&
      authError.code !== 'OIDC_STATE_MISMATCH' ? (
        <GuardBanner
          variant="error"
          code={`${authError.status || 'NET'} · ${authError.code}${authError.operationId ? ` · ${authError.operationId}` : ''}`}
          title={authError.userMessage}
          description={authError.guidance}
          testId="auth-login-error-banner"
        />
      ) : null}

      {!sandboxAuthAllowed ? (
        <section
          className="focus-panel bar-accent stack-16"
          aria-label="企业统一身份认证登录入口"
          data-testid="enterprise-oidc-panel"
        >
          <div className="stack-8">
            <h2 className="section-title">企业统一身份认证（OIDC）登录</h2>
            {isOidcOnlyUnconfigured ? (
              <p
                style={{ margin: 0, fontSize: 13, color: 'var(--danger)' }}
                data-testid="oidc-unconfigured-notice"
              >
                企业登录服务未配置，请联系平台管理员（当前环境为{' '}
                <span className="mono">oidc_only</span>，已禁用沙箱登录且未提供企业 OIDC 登录地址）。
              </p>
            ) : (
              <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
                当前环境运行于纯企业 OIDC 生产鉴权模式，已彻底隐藏开发沙箱快捷登录。点击下方入口将通过同源{' '}
                <span className="mono">{baseLoginUrl}</span> 发起安全认证（服务端校验{' '}
                <span className="mono">state</span> 并签发 <span className="mono">HttpOnly SameSite=Lax</span> 会话 Cookie）。
              </p>
            )}
            {returnTaskId ? (
              <div className="callout-strip" data-testid="oidc-return-task-hint">
                登录完成后将自动定位回目标任务 <span className="mono">{returnTaskId}</span>（仅保留同源相对路径，登出即清除）。
              </div>
            ) : null}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            {oidcHref ? (
              <a
                className="btn btn-primary"
                href={oidcHref}
                onClick={handleOidcClick}
                data-testid="oidc-login-link"
              >
                {isCallbackOrExpiredFailure ? '重新使用企业身份登录 ↗' : '使用企业统一身份登录 ↗'}
              </a>
            ) : (
              <button
                type="button"
                className="btn btn-primary"
                disabled
                data-testid="oidc-login-link"
              >
                使用企业统一身份登录（未配置）
              </button>
            )}
            <button
              type="button"
              className="btn btn-secondary"
              disabled={authBusy}
              onClick={() => void onRefresh()}
            >
              我已完成登录，校验会话
            </button>
          </div>
        </section>
      ) : (
        <section
          className="focus-panel bar-accent stack-16"
          aria-label="同源登录入口"
          data-testid="sandbox-login-panel"
        >
          <div className="stack-8">
            <h2 className="section-title">开发沙箱快捷登录（同源 Cookie 会话）</h2>
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              点击下方账号调用 <span className="mono">POST /v2/auth/login</span>（自动携带唯一{' '}
              <span className="mono">Idempotency-Key</span> 与{' '}
              <span className="mono">credentials: include</span>）签发{' '}
              <span className="mono">orchestrail_session</span> 会话 Cookie，随后自动读取{' '}
              <span className="mono">GET /v2/me</span>。
            </p>
            {returnTaskId ? (
              <div className="callout-strip" data-testid="oidc-return-task-hint">
                登录完成后将自动定位回目标任务 <span className="mono">{returnTaskId}</span>。
              </div>
            ) : null}
          </div>

          <div
            style={{
              display: 'grid',
              gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))',
              gap: 12,
            }}
          >
            {COOKIE_SANDBOX_ACCOUNTS.map((acc) => (
              <button
                key={acc.id}
                type="button"
                className="btn btn-secondary"
                style={{
                  justifyContent: 'space-between',
                  flexDirection: 'column',
                  alignItems: 'flex-start',
                  padding: '12px 14px',
                  height: 'auto',
                  textAlign: 'left',
                }}
                disabled={authBusy}
                data-cookie-login={acc.id}
                onClick={() => void onLoginWithCookie(acc.id)}
              >
                <span style={{ fontWeight: 600 }}>
                  {authBusy ? '登录中...' : `登录为 ${acc.name}`}
                  <span className="code-chip" style={{ marginLeft: 8 }}>
                    {acc.id}
                  </span>
                </span>
                <span style={{ fontSize: 12, color: 'var(--text-muted)', fontWeight: 400 }}>
                  {acc.roleSummary}
                </span>
              </button>
            ))}
          </div>

          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              gap: 12,
              flexWrap: 'wrap',
              paddingTop: 12,
              borderTop: '1px solid var(--border-hairline)',
            }}
          >
            <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
              生产 / 预发环境请使用企业统一身份认证（OIDC 回调校验 state）：
            </span>
            {oidcHref ? (
              <a
                className="btn btn-primary btn-sm"
                href={oidcHref}
                onClick={handleOidcClick}
                data-testid="oidc-login-link"
              >
                企业 OIDC 登录 ↗
              </a>
            ) : (
              <button
                type="button"
                className="btn btn-primary btn-sm"
                disabled
                data-testid="oidc-login-link"
              >
                企业 OIDC 未配置
              </button>
            )}
          </div>
        </section>
      )}
    </div>
  );
}

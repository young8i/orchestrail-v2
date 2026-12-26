import { COOKIE_SANDBOX_ACCOUNTS, OIDC_START_URL } from '../api/authClient';
import type { ApiError } from '../api/errors';
import {
  buildOidcStartHref,
  describeAuthErrorForLogin,
  readPostLoginReturnPath,
  resolveSandboxAuthPolicy,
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
  const healthPolicy = resolveSandboxAuthPolicy(null, health);
  const sandboxAuthAllowed =
    authSession.sandboxAuthAllowed !== undefined
      ? authSession.sandboxAuthAllowed && (health ? healthPolicy.sandboxAuthAllowed : true)
      : healthPolicy.sandboxAuthAllowed;

  const currentUrlPath =
    typeof window !== 'undefined'
      ? sanitizeSameOriginReturnPath(`${window.location.pathname || '/'}${window.location.search || ''}`)
      : null;
  const returnPath = currentUrlPath ?? readPostLoginReturnPath();
  const returnTaskId = extractTaskFromReturnPath(returnPath);

  const baseLoginUrl = authSession.loginUrl || healthPolicy.loginUrl || OIDC_START_URL;
  const oidcHref = buildOidcStartHref(baseLoginUrl, returnPath);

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
                : '企业统一身份认证（OIDC）生产模式 · 已关闭开发沙箱登录'}
            </span>
          </div>
        </div>
      </div>

      <GuardBanner
        variant="error"
        code={effectiveErrorCode}
        title={
          isCallbackOrExpiredFailure
            ? effectiveErrorDesc.title
            : '未登录或会话已过期（HTTP 401）'
        }
        description={
          isCallbackOrExpiredFailure
            ? effectiveErrorDesc.guidance
            : sandboxAuthAllowed
              ? '请通过企业 OIDC 或本地开发沙箱同源 Cookie 登录入口建立有效会话；登出或会话失效时已自动清空页面内存中的受限任务数据。'
              : '请使用企业统一身份认证（OIDC）建立有效会话；会话失效或登出时已自动清空页面内存中的受限任务数据。'
        }
        action={
          <>
            <a
              className="btn btn-primary btn-sm"
              href={oidcHref}
              onClick={handleOidcClick}
              data-testid="oidc-relogin-btn"
            >
              重新使用企业身份登录 ↗
            </a>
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
        testId={isCallbackOrExpiredFailure ? 'oidc-error-banner' : 'unauthenticated-guard-banner'}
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
            <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
              当前环境运行于纯企业 OIDC 生产鉴权模式，已彻底隐藏开发沙箱快捷登录。点击下方入口将通过同源{' '}
              <span className="mono">{baseLoginUrl}</span> 发起安全认证（服务端校验{' '}
              <span className="mono">state</span> 并签发 <span className="mono">HttpOnly SameSite=Lax</span> 会话 Cookie）。
            </p>
            {returnTaskId ? (
              <div className="callout-strip" data-testid="oidc-return-task-hint">
                登录完成后将自动定位回目标任务 <span className="mono">{returnTaskId}</span>（仅保留同源相对路径，登出即清除）。
              </div>
            ) : null}
          </div>

          <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <a
              className="btn btn-primary"
              href={oidcHref}
              onClick={handleOidcClick}
              data-testid="oidc-login-link"
            >
              {isCallbackOrExpiredFailure ? '重新使用企业身份登录 ↗' : '使用企业统一身份登录 ↗'}
            </a>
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
            <a
              className="btn btn-primary btn-sm"
              href={oidcHref}
              onClick={handleOidcClick}
              data-testid="oidc-login-link"
            >
              企业 OIDC 登录 ↗
            </a>
          </div>
        </section>
      )}
    </div>
  );
}

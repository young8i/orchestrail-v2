import { COOKIE_SANDBOX_ACCOUNTS, OIDC_START_URL } from '../api/authClient';
import type { ApiError } from '../api/errors';
import type { AuthSession } from '../api/types';
import { GuardBanner } from './GuardBanner';

export interface UnauthenticatedViewProps {
  authSession: AuthSession;
  authBusy: boolean;
  authError: ApiError | null;
  onLoginWithCookie: (userId: string) => Promise<void>;
  onRefresh: () => Promise<void>;
}

export function UnauthenticatedView({
  authSession,
  authBusy,
  authError,
  onLoginWithCookie,
  onRefresh,
}: UnauthenticatedViewProps) {
  const oidcHref = authSession.loginUrl || OIDC_START_URL;

  return (
    <div className="stack-24" data-testid="unauthenticated-view">
      <div className="page-head" style={{ marginBottom: 0 }}>
        <div>
          <h1 className="page-title">登录 Orchestrail V2 受控交付工作台</h1>
          <div className="page-meta">
            <span className="code-chip">HTTP 401 · UNAUTHENTICATED</span>
            <span>同源 HttpOnly Cookie 会话鉴权 · 未认证默认拒绝访问</span>
          </div>
        </div>
      </div>

      <GuardBanner
        variant="error"
        code="UNAUTHENTICATED"
        title="未登录或会话已过期（HTTP 401）"
        description="请通过企业 OIDC 或本地开发沙箱同源 Cookie 登录入口建立有效会话；登出或会话失效时已自动清空页面内存中的受限任务数据。"
        action={
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={authBusy}
            onClick={() => void onRefresh()}
          >
            重新校验会话
          </button>
        }
      />

      {authError && authError.code !== 'UNAUTHENTICATED' ? (
        <GuardBanner
          variant="error"
          code={`${authError.status || 'NET'} · ${authError.code}${authError.operationId ? ` · ${authError.operationId}` : ''}`}
          title={authError.userMessage}
          description={authError.guidance}
          testId="auth-login-error-banner"
        />
      ) : null}

      <section className="focus-panel bar-accent stack-16" aria-label="同源登录入口">
        <div className="stack-8">
          <h2 className="section-title">开发沙箱快捷登录（同源 Cookie 会话）</h2>
          <p style={{ margin: 0, fontSize: 13, color: 'var(--text-secondary)' }}>
            点击下方账号调用 <span className="mono">POST /v2/auth/login</span>（自动携带唯一{' '}
            <span className="mono">Idempotency-Key</span> 与{' '}
            <span className="mono">credentials: include</span>）签发{' '}
            <span className="mono">orchestrail_session</span> 会话 Cookie，随后自动读取{' '}
            <span className="mono">GET /v2/me</span>。
          </p>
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
          <a className="btn btn-primary btn-sm" href={oidcHref} data-testid="oidc-login-link">
            企业 OIDC 登录 ↗
          </a>
        </div>
      </section>
    </div>
  );
}

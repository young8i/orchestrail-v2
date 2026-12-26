import { useCallback, useEffect, useState, type MutableRefObject } from 'react';
import {
  EMPTY_CAPABILITIES,
  OIDC_START_URL,
  type AuthClient,
} from '../api/authClient';
import { ApiError } from '../api/errors';
import {
  cleanOidcCallbackUrlParams,
  clearPostLoginReturnPath,
  parseOidcCallbackErrorFromSearch,
  type OidcCallbackError,
} from '../api/oidcAuth';
import type { AuthSession } from '../api/types';

export interface UseWorkspaceAuthParams {
  authClient: AuthClient;
  epochRef: MutableRefObject<number>;
  wipeAllWorkspaceMemory: () => void;
}

export function useWorkspaceAuth({
  authClient,
  epochRef,
  wipeAllWorkspaceMemory,
}: UseWorkspaceAuthParams) {
  const [authSession, setAuthSession] = useState<AuthSession>(() => authClient.getSession());
  const [authReady, setAuthReady] = useState(false);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState<ApiError | null>(null);
  const [explicitLogout, setExplicitLogout] = useState(false);
  const [oidcCallbackError, setOidcCallbackError] = useState<OidcCallbackError | null>(() =>
    typeof window !== 'undefined' ? parseOidcCallbackErrorFromSearch(window.location.search) : null,
  );

  useEffect(() => {
    cleanOidcCallbackUrlParams();
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const session = await authClient.resolveSession();
      if (cancelled) return;
      setAuthSession(session);
      if (session.authenticated) {
        setExplicitLogout(false);
        setOidcCallbackError(null);
      }
      setAuthReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, [authClient]);

  const markUnauthenticated = useCallback(
    (err: ApiError) => {
      epochRef.current += 1;
      wipeAllWorkspaceMemory();
      setAuthSession((prev) => ({
        ...prev,
        mode: 'cookie_session',
        actor: null,
        roles: [],
        capabilities: { ...EMPTY_CAPABILITIES },
        authenticated: false,
        loginUrl:
          prev.authProviderMode === 'oidc_only' && prev.oidcConfigured === false
            ? null
            : prev.loginUrl ?? OIDC_START_URL,
        unauthenticatedCode: err.code || 'SESSION_EXPIRED',
        unauthenticatedMessage: err.userMessage,
      }));
      setAuthError(err);
    },
    [epochRef, wipeAllWorkspaceMemory],
  );

  const switchSandboxActor = useCallback(
    (actorId: string) => {
      epochRef.current += 1;
      wipeAllWorkspaceMemory();
      setAuthError(null);
      setOidcCallbackError(null);
      setAuthSession({ ...authClient.switchSandboxActor(actorId) });
    },
    [authClient, epochRef, wipeAllWorkspaceMemory],
  );

  const loginWithCookie = useCallback(
    async (userId: string) => {
      epochRef.current += 1;
      wipeAllWorkspaceMemory();
      setAuthBusy(true);
      setExplicitLogout(false);
      setAuthError(null);
      setOidcCallbackError(null);
      try {
        setAuthSession({ ...(await authClient.loginWithCookie(userId)) });
      } catch (err) {
        setAuthError(
          err instanceof ApiError
            ? err
            : new ApiError({
                status: 0,
                code: 'NETWORK_ERROR',
                serverMessage: err instanceof Error ? err.message : '登录请求失败',
                userMessage: '登录请求未能连接到控制面服务。',
                guidance: '请检查本地后端服务是否已启动，或改用企业 OIDC 登录入口。',
                retryable: true,
                operationId: null,
              }),
        );
      } finally {
        setAuthBusy(false);
      }
    },
    [authClient, epochRef, wipeAllWorkspaceMemory],
  );

  const logout = useCallback(async () => {
    epochRef.current += 1;
    clearPostLoginReturnPath();
    setExplicitLogout(true);
    wipeAllWorkspaceMemory();
    setAuthBusy(true);
    setAuthError(null);
    setOidcCallbackError(null);
    try {
      setAuthSession({ ...(await authClient.logout()) });
    } catch (err) {
      setAuthSession((prev) => ({
        mode: 'cookie_session',
        actor: null,
        roles: [],
        capabilities: { ...EMPTY_CAPABILITIES },
        milestone: prev.milestone || 'V2-1',
        serverTime: null,
        authenticated: false,
        loginUrl:
          prev.authProviderMode === 'oidc_only' && prev.oidcConfigured === false
            ? null
            : prev.loginUrl ?? OIDC_START_URL,
        sandboxAuthAllowed: prev.sandboxAuthAllowed,
        authProviderMode: prev.authProviderMode,
        oidcConfigured: prev.oidcConfigured,
        unauthenticatedCode: 'UNAUTHENTICATED',
        unauthenticatedMessage: null,
      }));
      if (err instanceof ApiError) setAuthError(err);
    } finally {
      setAuthBusy(false);
    }
  }, [authClient, epochRef, wipeAllWorkspaceMemory]);

  const revalidateSession = useCallback(async () => {
    const next = await authClient.resolveSession();
    setAuthSession(next);
    if (next.authenticated) {
      setAuthError(null);
      setOidcCallbackError(null);
    }
  }, [authClient]);

  return {
    authSession,
    authReady,
    authBusy,
    authError,
    explicitLogout,
    oidcCallbackError,
    markUnauthenticated,
    switchSandboxActor,
    loginWithCookie,
    logout,
    revalidateSession,
  };
}

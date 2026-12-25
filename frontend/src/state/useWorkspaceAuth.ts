import { useCallback, useEffect, useState, type MutableRefObject } from 'react';
import {
  EMPTY_CAPABILITIES,
  OIDC_START_URL,
  type AuthClient,
} from '../api/authClient';
import { ApiError } from '../api/errors';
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

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const session = await authClient.resolveSession();
      if (cancelled) return;
      setAuthSession(session);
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
        loginUrl: prev.loginUrl || OIDC_START_URL,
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
      setAuthSession({ ...authClient.switchSandboxActor(actorId) });
    },
    [authClient, epochRef, wipeAllWorkspaceMemory],
  );

  const loginWithCookie = useCallback(
    async (userId: string) => {
      epochRef.current += 1;
      wipeAllWorkspaceMemory();
      setAuthBusy(true);
      setAuthError(null);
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
                guidance: '请检查本地后端服务是否已启动，或改用 OIDC 登录入口。',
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
    wipeAllWorkspaceMemory();
    setAuthBusy(true);
    setAuthError(null);
    try {
      setAuthSession({ ...(await authClient.logout()) });
    } catch (err) {
      setAuthSession({
        mode: 'cookie_session',
        actor: null,
        roles: [],
        capabilities: { ...EMPTY_CAPABILITIES },
        milestone: authSession.milestone || 'V2-1',
        serverTime: null,
        authenticated: false,
        loginUrl: OIDC_START_URL,
      });
      if (err instanceof ApiError) setAuthError(err);
    } finally {
      setAuthBusy(false);
    }
  }, [authClient, authSession.milestone, epochRef, wipeAllWorkspaceMemory]);

  const revalidateSession = useCallback(async () => {
    setAuthSession(await authClient.resolveSession());
  }, [authClient]);

  return {
    authSession,
    authReady,
    authBusy,
    authError,
    markUnauthenticated,
    switchSandboxActor,
    loginWithCookie,
    logout,
    revalidateSession,
  };
}

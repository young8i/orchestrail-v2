import { expect, test, vi } from 'vitest';
import { DefaultAuthClient } from '../api/authClient';

test('mn01 never falls back to a demo identity', async () => {
  vi.stubEnv('VITE_MN01_ACCESS', 'true');
  try {
    const client = new DefaultAuthClient({ fetchImpl: async () => { throw new Error('offline'); } });
    expect(client.getSession().authenticated).toBe(false);
    const session = await client.resolveSession();
    expect(session.authenticated).toBe(false);
    expect(session.sandboxAuthAllowed).toBe(false);
    expect(session.loginUrl).toBe('/v2/auth/oidc/start?device=mn01');
    expect(client.getRequestHeaders()).not.toHaveProperty('X-Actor-Id');
    await expect(client.loginWithCookie('wang')).rejects.toThrow('mn01');
  } finally {
    vi.unstubAllEnvs();
  }
});

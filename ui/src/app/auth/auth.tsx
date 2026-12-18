// Who is looking: Codename: Kaiju's own word on it (/api/auth/status): no login made yet (a fresh install), a login
// that isn't signed in, or signed in. Setup and every page that reads settings ask here first. `login_needed`: an older
// Version ran this copy with no sign-in, and no page opens before its login is made (CreateLogin.tsx).
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from 'react';
import { api, onSignedOut, setToken } from '@/lib/api';

export type AuthStatus = 'loading' | 'setup_required' | 'login_needed' | 'login_required' | 'authenticated' | 'unreachable';

interface Auth {
  status: AuthStatus;
  /** A login was made or signed in: keep its token. */
  signedIn: (token: string) => void;
}

const Ctx = createContext<Auth>({ status: 'loading', signedIn: () => {} });

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>('loading');
  const ask = useCallback(async () => {
    const r = await api<{ status?: AuthStatus }>('/api/auth/status');
    const s = r.body?.status;
    setStatus(s === 'setup_required' || s === 'login_needed' || s === 'login_required' || s === 'authenticated' ? s : 'unreachable');
  }, []);
  useEffect(() => {
    void ask();
    return onSignedOut(() => void ask());
  }, [ask]);
  const signedIn = useCallback((token: string) => {
    setToken(token);
    setStatus('authenticated');
  }, []);
  return <Ctx.Provider value={{ status, signedIn }}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);

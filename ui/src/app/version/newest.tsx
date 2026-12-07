// The Version that is out (#576, spec #574): KaijuFlow's word on it (/api/version), asked again as each page opens, for
// the line on every page and the Account page's Version part. Null without a newer Version, signed out, or without the
// Kaiju Version Helper (development and the test copies).
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { useLocation } from 'react-router';
import { useAuth } from '@/auth/auth';
import { api } from '@/lib/api';

export interface Newest {
  version: string;
  /** The Release's notes: not signed, so shown only as text (Notes.tsx). */
  notes: string;
  /** Whether the line shows. */
  line: boolean;
}

interface NewestVersion {
  newest: Newest | null;
  /** Hide the line until a higher number is out; returns what went wrong, in words. */
  notNow: () => Promise<string | undefined>;
}

const Ctx = createContext<NewestVersion>({ newest: null, notNow: async () => undefined });

export function NewestVersionProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const { pathname } = useLocation();
  const [newest, setNewest] = useState<Newest | null>(null);
  const asked = useRef(0); // only the last question's answer counts
  useEffect(() => {
    const mine = ++asked.current;
    if (status !== 'authenticated') return setNewest(null);
    void api<{ newest?: Newest | null }>('/api/version').then((r) => {
      if (r.status === 200 && mine === asked.current) setNewest(r.body.newest ?? null);
    });
  }, [status, pathname]);
  const notNow = async () => {
    const r = await api<{ newest?: Newest | null; message?: string }>('/api/version/not-now', { method: 'POST', body: { version: newest?.version } });
    if (r.status !== 200) return r.body.message ?? `Not saved: KaijuFlow answered ${r.status}.`;
    asked.current++; // an answer still on its way is from before this
    setNewest(r.body.newest ?? null);
  };
  return <Ctx.Provider value={{ newest, notNow }}>{children}</Ctx.Provider>;
}

export const useNewestVersion = () => useContext(Ctx);

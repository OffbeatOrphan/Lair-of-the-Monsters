// KaijuFlow's word on the Kaiju Version Helper (#704: /api/helper, src/setup/helperRepair.ts), asked once a minute: the
// line to paste in a terminal while the helper needs a repair by hand, else null. The panel on every page shows it, and
// Update now waits for it (#576).
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { useAuth } from '@/auth/auth';
import { api } from '@/lib/api';

const Ctx = createContext<string | null>(null);

export function RepairLineProvider({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const [line, setLine] = useState<string | null>(null);
  useEffect(() => {
    if (status !== 'authenticated') return setLine(null);
    const ask = () =>
      void api<{ line?: string | null }>('/api/helper').then((r) => {
        if (r.status === 200) setLine(r.body.line ?? null);
      });
    ask();
    const asking = setInterval(ask, 60_000);
    return () => clearInterval(asking);
  }, [status]);
  return <Ctx.Provider value={line}>{children}</Ctx.Provider>;
}

export const useRepairLine = () => useContext(Ctx);

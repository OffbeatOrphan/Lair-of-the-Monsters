// Setup step 3, Set up your Biome: the eight questions for the default Biome, with nothing picked beforehand. Its answers
// are kept in this browser on the way (biomeDraft.ts) and saved together at the end, which opens Poke the Beast.
import { useEffect, useState } from 'react';
import { Navigate, useNavigate } from 'react-router';
import { notSetUp, type BiomePicks } from '@/biome';
import { MainAndRail, PageHead, box } from '@/components/layout';
import { StateLine } from '@/components/form';
import { useAuth } from '@/auth/auth';
import { SignInForm } from '@/auth/SignIn';
import { api } from '@/lib/api';
import { cn } from '@/lib/utils';
import { PlanPanel } from '@/biome/PlanPanel';
import { QuestionsPage } from '@/biome/QuestionsPage';
import { SetupRail } from './SetupRail';
import { useSetupState } from './useSetupState';
import { forgetDraft, keepDraft, keptDraft } from './biomeDraft';

interface Biome {
  key: string;
  name: string;
  default: boolean;
  picks?: BiomePicks;
}
type Refusal = { error?: string; message?: string };
const why = (status: number, body: Refusal | null) => body?.error ?? body?.message ?? `Codename: Kaiju answered ${status}. Try again.`;

export function BiomeStep() {
  const { status } = useAuth();
  const { state, error } = useSetupState();
  const navigate = useNavigate();
  const [biome, setBiome] = useState<Biome | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  useEffect(() => {
    if (status !== 'authenticated') return;
    void api<Biome[] & Refusal>('/api/profiles').then((r) => {
      const first = r.status === 200 ? r.body.find((b) => b.default) : undefined;
      setBiome(first ?? null);
      setProblem(first || r.status === 401 ? null : r.status === 200 ? 'This login has no Biome. Sign out and in again, then reload this page.' : why(r.status, r.body));
    });
  }, [status]);

  if (status === 'setup_required') return <Navigate to="/setup/login" replace />;
  const rail = <SetupRail current={3} state={state} />;
  if (status === 'authenticated' && biome) {
    return (
      <QuestionsPage
        mode="setup"
        name={biome.name}
        initial={keptDraft() ?? biome.picks ?? notSetUp()}
        rail={(answers) => (
          <div className="flex flex-col gap-8">
            {error && <StateLine tone="danger">{error}</StateLine>}
            <PlanPanel answers={answers} />
            {rail}
          </div>
        )}
        onDraft={keepDraft}
        onComplete={async (picks) => {
          const r = await api<Refusal>(`/api/profiles/${biome.key}/picks`, { method: 'PUT', body: { picks } });
          if (r.status !== 200) throw new Error(why(r.status, r.body));
          forgetDraft();
          void navigate('/setup/try');
        }}
      />
    );
  }
  return (
    <div className="flex flex-col gap-6">
      <PageHead title="Set up your Biome" sub="Setup, step 3 of 4. A Biome is one screen, and how movies and shows look on it." />
      <MainAndRail
        main={
          status === 'login_required' ? (
            <section aria-label="Sign in" className={cn(box, 'overflow-hidden')}>
              <p className="m-0 px-4 pt-4">Sign in with Codename: Kaiju's login to go on with setup.</p>
              <SignInForm />
            </section>
          ) : status === 'unreachable' ? (
            <StateLine tone="danger">Codename: Kaiju didn't answer. Check it is running, then reload this page.</StateLine>
          ) : problem ? (
            <StateLine tone="danger">{problem}</StateLine>
          ) : null
        }
        rail={rail}
      />
    </div>
  );
}

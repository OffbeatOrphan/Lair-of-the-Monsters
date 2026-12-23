// The Usenet page: the viewer's single Usenet provider, changed and tested with one Save and test,
// with "Verify TLS certificates" under Advanced, plus raw Yamata Reactor tuning numbers.
// The rail shows the Yamata Reactor's status (and keeps the legacy sidecar line only while that mode is active).
import { useCallback, useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { Block, MainAndRail, PageHead, box } from '@/components/layout';
import { Button, StateLine } from '@/components/form';
import { useAuth } from '@/auth/auth';
import { SignInForm } from '@/auth/SignIn';
import { cn } from '@/lib/utils';
import { ProviderForm, SEARCH_TARGET } from './ProviderForm';
import { YamataReactorRail } from './YamataReactorRail';
import { YamataReactorTuning, type YamataTuningLoad } from './YamataReactorTuning';
import { loadUsenetEngineStatus, loadYamataTuning } from './yamataReactorApi';
import { isYamataReactorBackend, type UsenetEngineStatus } from './yamataReactorModel';

function LegacySidecarLine({
  status,
  onCheck,
}: {
  status: UsenetEngineStatus | null;
  onCheck: () => void;
}) {
  return (
    <Block title="AltMount" note="Streams each Source">
      <div className="flex flex-col gap-1.5 px-4 py-3" role="status" aria-live="polite">
        {!status ? (
          <StateLine tone="checking">Checking AltMount…</StateLine>
        ) : (
          <>
            <StateLine tone={status.ok ? 'ok' : 'danger'}>{status.state}</StateLine>
            <p className="m-0 text-[13px] text-text-muted">
              {!status.ok
                ? (status.detail ?? 'Codename: Kaiju could not reach it.')
                : status.builtIn
                  ? 'Codename: Kaiju sets it up and gives it your provider; there is nothing to manage.'
                  : 'Your own AltMount, at the address Codename: Kaiju was given.'}
            </p>
            {!status.ok && (
              <Button kind="quiet" className="self-start" onClick={onCheck}>
                Check again
              </Button>
            )}
          </>
        )}
      </div>
    </Block>
  );
}

/** Counts the search box's landings on "Verify TLS certificates". The search box forgets a landing at once, before the
 * form has loaded, so the page (shown from the first render) notices it and the form opens Advanced when it shows. */
function useTlsLandings(): number {
  const location = useLocation();
  const [n, setN] = useState(0);
  useEffect(() => {
    if ((location.state as { searchTarget?: string } | null)?.searchTarget === SEARCH_TARGET.verifyTls) setN((x) => x + 1);
  }, [location.key, location.state]);
  return n;
}

function AuthenticatedUsenet({ tlsLandings }: { tlsLandings: number }) {
  const [engine, setEngine] = useState<UsenetEngineStatus | null>(null);
  const [tuning, setTuning] = useState<YamataTuningLoad>({ phase: 'loading' });

  const refreshEngine = useCallback(() => {
    setEngine(null);
    void loadUsenetEngineStatus().then(setEngine);
  }, []);

  const refreshTuning = useCallback(() => {
    setTuning({ phase: 'loading' });
    loadYamataTuning().then(
      (state) => setTuning({ phase: 'ready', state }),
      (e: Error) => setTuning({ phase: 'failed', why: e.message }),
    );
  }, []);

  const refreshAll = useCallback(() => {
    refreshEngine();
    refreshTuning();
  }, [refreshEngine, refreshTuning]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const activeYamata = isYamataReactorBackend(engine);
  const tuningInUse = tuning.phase === 'ready' ? tuning.state.inUse : null;
  const tuningError = tuning.phase === 'failed' ? tuning.why : null;

  return (
    <MainAndRail
      main={
        <>
          <Block title="Usenet provider" note="Tested when you save; the Yamata Reactor uses it too">
            <div className="flex flex-col p-4" data-search-target={SEARCH_TARGET.provider}>
              <ProviderForm
                advanced
                openAdvanced={tlsLandings}
                onResult={(passed) => {
                  if (passed) refreshAll();
                }}
              />
            </div>
          </Block>
          <YamataReactorTuning
            load={tuning}
            onUpdated={(state) => setTuning({ phase: 'ready', state })}
            activeYamata={activeYamata}
          />
        </>
      }
      rail={
        <>
          <YamataReactorRail
            engine={engine}
            tuningInUse={tuningInUse}
            tuningError={tuningError}
            onCheck={refreshAll}
          />
          {!activeYamata && <LegacySidecarLine status={engine} onCheck={refreshEngine} />}
        </>
      }
    />
  );
}

export function UsenetPage() {
  const { status } = useAuth();
  const tlsLandings = useTlsLandings();
  return (
    <div className="flex flex-col gap-6">
      <PageHead title="Usenet" sub="Your Usenet provider and the Yamata Reactor, which streams from it." />
      {status === 'setup_required' ? (
        <p className="m-0">
          Codename: Kaiju has no login yet.{' '}
          <Link to="/setup/login" className="font-medium text-accent-text underline decoration-1 underline-offset-[3px] hover:decoration-2">
            Start setup
          </Link>{' '}
          to create it; you enter your Usenet provider in its second step.
        </p>
      ) : status === 'login_required' ? (
        <MainAndRail
          main={
            <section aria-label="Sign in" className={cn(box, 'overflow-hidden')}>
              <p className="m-0 px-4 pt-4">Sign in with Codename: Kaiju's login to see your Usenet provider.</p>
              <SignInForm />
            </section>
          }
        />
      ) : status === 'unreachable' ? (
        <StateLine tone="danger">Codename: Kaiju didn't answer. Check it is running, then reload this page.</StateLine>
      ) : status === 'loading' ? null : (
        <AuthenticatedUsenet tlsLandings={tlsLandings} />
      )}
    </div>
  );
}

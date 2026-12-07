// The line at the top of every page while a newer Version is out (#576, spec #574): "KaijuFlow 0.1.2 is out", What
// changed, Update now, Not now. While an update is under way, and until Close once it ended, how it goes stands in its
// place (#578).
import { useState } from 'react';
import { Button, StateLine } from '@/components/form';
import { Dialog } from '@/components/Dialog';
import { cn } from '@/lib/utils';
import { useRepairLine } from '@/shell/repairLine';
import { isUnderWay, useNewestVersion, type Update } from './newest';
import { WhatChanged } from './Notes';

/** To the page, when the button that was clicked is gone. */
const toMain = () => document.getElementById('main')?.focus({ preventScroll: true });

function Wrong({ children }: { children?: string }) {
  if (!children) return null;
  return (
    <p role="alert" className="order-last m-0">
      <StateLine tone="danger">{children}</StateLine>
    </p>
  );
}

/**
 * A click that stops KaijuFlow for about a minute: it starts at once, and asks first only while a video plays. While the
 * Kaiju Version Helper needs a repair by hand (#704's panel) it cannot work, so words stand in the button's place until
 * the helper answers.
 */
function StartButton({ what, version, kind, describedBy }: { what: 'update' | 'go-back'; version: string; kind: 'primary' | 'secondary'; describedBy?: string }) {
  const { update, send } = useNewestVersion();
  const repair = useRepairLine();
  const [asks, setAsks] = useState(false);
  const [wrong, setWrong] = useState<string>();
  const [busy, setBusy] = useState(false);
  if (isUnderWay(update)) return <span className="inline-flex min-h-8 items-center text-text-muted">An update is under way</span>;
  if (repair) return <span className="inline-flex min-h-8 items-center text-text-muted">Repair updates first</span>;
  const start = async (anyway: boolean) => {
    setBusy(true);
    const r = await send(what, { version, anyway });
    setBusy(false);
    setAsks(r.playing === true);
    setWrong(r.wrong);
    if (!r.playing && !r.wrong) toMain();
  };
  const verb = what === 'update' ? 'Update' : 'Go back';
  return (
    <>
      <Button kind={kind} disabled={busy} aria-describedby={describedBy} onClick={() => start(false)}>
        {what === 'update' ? 'Update now' : `Go back to ${version}`}
      </Button>
      <Wrong>{wrong}</Wrong>
      <Dialog open={asks} onClose={() => setAsks(false)} title={`${verb} to KaijuFlow ${version}`}>
        <p className="m-0">A video is playing; it will stop for about a minute. {verb} anyway?</p>
        <div className="mt-5 flex flex-wrap gap-3">
          <Button kind="primary" disabled={busy} onClick={() => start(true)}>
            {verb} anyway
          </Button>
          <Button onClick={() => setAsks(false)}>Cancel</Button>
        </div>
      </Dialog>
    </>
  );
}

export function UpdateNow({ kind = 'primary' }: { kind?: 'primary' | 'secondary' }) {
  const { newest } = useNewestVersion();
  return newest && <StartButton what="update" version={newest.version} kind={kind} />;
}

/** Back to the Version before, with the settings copied before the update from it (#581). */
export function GoBack({ running }: { running: string | null }) {
  const { before, update } = useNewestVersion();
  if (!before || !running || isUnderWay(update)) return null;
  return (
    <div className="flex flex-col items-start gap-2">
      <StartButton what="go-back" version={before} kind="secondary" describedBy="go-back-loses" />
      <p id="go-back-loses" className="m-0">
        This brings back the settings from before the update to {running}. Settings changed since then are lost.
      </p>
    </div>
  );
}

/** How the update goes, or how it ended; the second try's question while a video plays (#579). */
function UpdateLine({ update }: { update: Update }) {
  const { send } = useNewestVersion();
  const [wrong, setWrong] = useState<string>();
  const click = async (what: 'close' | 'update') => {
    const r = await send(what, { anyway: true });
    setWrong(r.wrong);
    if (!r.wrong) toMain();
  };
  const done = update.phase === 'done';
  const asks = update.phase === 'asks';
  const bad = done && !update.ok;
  return (
    <section
      aria-label="Update"
      className={cn(
        'flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-l-4 border-border py-2 pr-3 pl-4',
        bad || asks ? 'border-l-warn bg-warn-soft' : 'border-l-accent bg-accent-soft',
      )}
    >
      <div role="status" className="flex min-h-8 min-w-0 flex-col justify-center gap-1 [overflow-wrap:anywhere]">
        <StateLine tone={bad || asks ? 'warn' : done ? 'ok' : 'checking'}>{update.words}</StateLine>
        {update.failed && <p className="m-0">What failed: {update.failed}</p>}
      </div>
      {(done || asks) && (
        <div className="flex items-center gap-x-4">
          {asks && (
            <Button kind="primary" onClick={() => click('update')}>
              Update anyway
            </Button>
          )}
          <Button kind="quiet" onClick={() => click('close')}>
            {asks ? 'Not now' : 'Close'}
          </Button>
        </div>
      )}
      <Wrong>{wrong}</Wrong>
    </section>
  );
}

export function VersionLine() {
  const { newest, update, notBack, send } = useNewestVersion();
  const [error, setError] = useState<string>();
  if (notBack) return null; // the panel below says so
  if (update) return <UpdateLine update={update} />;
  if (!newest?.line) return null;
  const hide = async () => {
    const { wrong } = await send('not-now', { version: newest.version });
    setError(wrong);
    if (!wrong) toMain(); // the button is gone
  };
  return (
    <section aria-label="New Version" className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-l-4 border-border border-l-accent bg-accent-soft py-2 pr-3 pl-4">
      <p className="m-0 font-semibold">KaijuFlow {newest.version} is out</p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <WhatChanged newest={newest} />
        <UpdateNow />
        <Button kind="quiet" onClick={hide}>
          Not now
        </Button>
      </div>
      <Wrong>{error}</Wrong>
    </section>
  );
}

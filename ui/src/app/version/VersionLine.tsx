// The line at the top of every page while a newer Version is out (#576, spec #574): "KaijuFlow 0.1.2 is out", What
// changed, Update now, Not now.
import { useState } from 'react';
import { Button, StateLine } from '@/components/form';
import { useRepairLine } from '@/shell/repairLine';
import { useNewestVersion } from './newest';
import { WhatChanged } from './Notes';

/**
 * Starts the update. It does nothing yet: the click is #578's. While the Kaiju Version Helper needs a repair by hand
 * (#704's panel) no update can work, so words stand in the button's place until the helper answers.
 */
export function UpdateNow({ kind = 'primary' }: { kind?: 'primary' | 'secondary' }) {
  if (useRepairLine()) return <span className="inline-flex min-h-8 items-center text-text-muted">Repair updates first</span>;
  return <Button kind={kind}>Update now</Button>;
}

export function VersionLine() {
  const { newest, notNow } = useNewestVersion();
  const [error, setError] = useState<string>();
  if (!newest?.line) return null;
  const hide = async () => {
    const wrong = await notNow();
    setError(wrong);
    if (!wrong) document.getElementById('main')?.focus({ preventScroll: true }); // the button is gone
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
      {error && (
        <p role="alert" className="m-0">
          <StateLine tone="danger">{error}</StateLine>
        </p>
      )}
    </section>
  );
}

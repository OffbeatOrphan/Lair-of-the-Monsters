// The line at the top of every page while a newer Version is out (#576, spec #574): "KaijuFlow 0.1.2 is out", What
// changed, Update now, Not now.
import { Button } from '@/components/form';
import { useNewestVersion } from './newest';
import { WhatChanged } from './Notes';

/** Starts the update. It does nothing yet: the click is #578's. */
export function UpdateNow() {
  return <Button kind="primary">Update now</Button>;
}

export function VersionLine() {
  const { newest } = useNewestVersion();
  if (!newest?.line) return null;
  return (
    <section aria-label="New Version" className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-l-4 border-border border-l-accent bg-accent-soft py-2 pr-3 pl-4">
      <p className="m-0 font-semibold">KaijuFlow {newest.version} is out</p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <WhatChanged newest={newest} />
        <UpdateNow />
        <Button kind="quiet">Not now</Button>
      </div>
    </section>
  );
}

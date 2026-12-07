// The Account page's Version part (#576, spec #574): the Version KaijuFlow runs, and the newer one with its notes, also
// after Not now.
import { Block } from '@/components/layout';
import { useVersion } from '@/shell/useVersion';
import { useNewestVersion } from './newest';
import { WhatChanged } from './Notes';
import { UpdateNow } from './VersionLine';

export function VersionBlock() {
  const running = useVersion();
  const { newest } = useNewestVersion();
  return (
    <Block title="Version">
      <div data-search-target="version" className="flex flex-col gap-4 p-4">
        <p className="m-0">This KaijuFlow runs {running ?? '…'}</p>
        {newest && (
          <div className="flex flex-col gap-2">
            <p className="m-0 font-semibold">KaijuFlow {newest.version} is out</p>
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <WhatChanged newest={newest} />
              {/* While the line shows, its Update now is the page's strong one. */}
              <UpdateNow kind={newest.line ? 'secondary' : 'primary'} />
            </div>
          </div>
        )}
      </div>
    </Block>
  );
}

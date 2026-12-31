/**
 * The Status page's Clear cache: the Backend's own store of video and prepared files, where it has one, then the kept
 * NZBs, the saved searches and what is remembered of Sources, ready and dead. What is on disk goes first: when it could
 * not be cleared, the searches and the Sources are not forgotten and the answer says why.
 */

import { getActiveBackend } from '../backends/index.js';
import { clearNzbCache } from '../health/nzbContentCache.js';
import { clearReadyCache, forgetDeadSources } from '../play/sourceMemory.js';

export interface ClearCacheOutcome {
  searches: number;
  sources: number;
  /** The NZB files removed. */
  nzbs?: number;
  /** The video bytes the Backend freed; absent for one that keeps none here. */
  freedBytes?: number;
}

/** `clearSearches` forgets the saved searches and says how many there were (the add-on's). */
export function clearCacheWith(clearSearches: () => number): () => Promise<ClearCacheOutcome> {
  return async () => {
    const backend = getActiveBackend();
    const freed = await backend.clearCache?.('all').catch((err: Error) => {
      throw new Error(`the ${backend.label} could not clear its cache: ${err.message}`);
    });
    const { files: nzbs } = await clearNzbCache();
    return {
      searches: clearSearches(),
      sources: clearReadyCache() + forgetDeadSources(),
      nzbs,
      ...(freed ? { freedBytes: freed.freedBytes } : {}),
    };
  };
}

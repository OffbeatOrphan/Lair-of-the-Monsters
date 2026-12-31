/**
 * One page of a search, asked of a saved indexer: the one way every search and every further page of it goes out. It
 * gives back the reply's body and knows nothing of what is in it.
 */
import type { UsenetIndexer } from '../types.js';
import { userAgent } from '../userAgent.js';
import { timeIndexerPage } from '../utils/stepTiming.js';
import { askThroughDoor, type RequestFor } from './door.js';
import { indexerIsLocal } from './indexerPlace.js';

export interface SearchPageOptions {
  for: RequestFor;
  timeoutMs: number;
  /** 1 for the first, as the log's `indexer_page` step counts them; `params.offset` is what the indexer is asked. */
  page: number;
  stop?: AbortSignal;
}

/** The body of the page the indexer answered to these Newznab `params` (its key among them). Rejects as askThroughDoor. */
export async function askSearchPage(indexer: UsenetIndexer, params: Record<string, string | number>, opts: SearchPageOptions): Promise<string> {
  const local = await indexerIsLocal(indexer);
  return timeIndexerPage(indexer.name, opts.page, () => askThroughDoor(indexer.url, {
    indexer: indexer.name, kind: 'search', for: opts.for, stop: opts.stop, timeoutMs: opts.timeoutMs,
    params, local, headers: { 'User-Agent': userAgent() },
  }));
}

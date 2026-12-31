/**
 * A Survey's asking: which episodes of a season have a sure Source, with as few searches as possible. The main indexers
 * are asked first, one after another, then Backup 1's, and so on (backupPlace); at each the whole season by ID, then
 * the episodes it did not show by ID, then by name. It ends at the last missing episode. An indexer that could not be
 * asked ends it too, with `unknown`: the ones after it are to be spared, not to stand in for it.
 *
 * What one search answered is kept by the search cache, so the next episode of the season costs nothing there. In the
 * whole app one search of a Survey is under way at a time.
 */
import { SEARCH_ANSWER_TTL_SECONDS } from '../config/fixedValues.js';
import { backupPlace } from '../indexers/backupLevel.js';
import { cooldown } from '../indexers/cooldown.js';
import { SurveySearch } from '../indexers/listSearch.js';
import { UsenetSearcher } from '../parsers/usenetSearcher.js';
import type { NZBSearchResult, UsenetIndexer } from '../types.js';

export type SurveyAnswer = 'yes' | 'no' | 'unknown';
export interface SurveyResult { episodes: Record<string, SurveyAnswer>; searches: number; retryAfterS?: number }

type Found = NZBSearchResult & { indexerName: string };
type Search = (searcher: UsenetSearcher) => Promise<NZBSearchResult[]>;

export interface SeasonAsked {
  /** The show and season: indexers of one place take turns at who begins, by it. */
  key: string;
  episodes: number[];
  /** The searches at one indexer, in their order: one for the whole season, or for one episode, passed over once that
   *  episode is found. */
  searchesAt(indexer: UsenetIndexer): Promise<{ episode?: number; search: Search }[]>;
  /** Whether these hold a sure Source of the episode that the Biome keeps (the list's rule). */
  holdsSure(episode: number, found: Found[]): boolean;
}

/** Ends when the search before it has: one at a time. */
let last: Promise<unknown> = Promise.resolve();
function oneAtATime<T>(work: () => Promise<T>): Promise<T> {
  const mine = last.then(work);
  last = mine.catch(() => {});
  return mine;
}

/** Who began for a season, for as long as its answer is kept: its next episode begins there too. */
const began = new Map<string, { indexer: string; at: number }>();
let turns = 0;
function inTurn(place: number, indexers: UsenetIndexer[], season: string): UsenetIndexer[] {
  const now = Date.now(), key = `${place}:${season}`;
  for (const [k, { at }] of began) if (now - at >= SEARCH_ANSWER_TTL_SECONDS * 1000) began.delete(k);
  let first = indexers.findIndex(i => i.name === began.get(key)?.indexer);
  if (first < 0) {
    first = turns++ % indexers.length;
    began.set(key, { indexer: indexers[first].name, at: now });
  }
  return [...indexers.slice(first), ...indexers.slice(0, first)];
}

/** In how many seconds the indexer may be asked for a search again, when that is known. */
function restsForS(indexer: string): number | undefined {
  const s = cooldown.standing(indexer);
  return s.is === 'resting' && s.only !== 'grab' && s.until ? Math.max(1, Math.ceil((s.until - Date.now()) / 1000)) : undefined;
}

/** `stop`: who asked has gone; what is under way is cut off, and it rejects with the stop's reason. */
export async function askInTurn(asked: SeasonAsked, indexers: UsenetIndexer[], stop?: AbortSignal): Promise<SurveyResult> {
  const missing = new Set(asked.episodes);
  let found: Found[] = [], searches = 0;
  const result = (left: SurveyAnswer, retryAfterS?: number): SurveyResult => ({
    episodes: Object.fromEntries(asked.episodes.map(e => [String(e), missing.has(e) ? left : 'yes'])),
    searches, ...(retryAfterS === undefined ? {} : { retryAfterS }),
  });
  for (const place of [...new Set(indexers.map(backupPlace))].sort((a, b) => a - b)) {
    const here = indexers.filter(i => backupPlace(i) === place);
    for (const indexer of inTurn(place, here, asked.key)) {
      for (const { episode, search } of await asked.searchesAt(indexer)) {
        if (episode !== undefined && !missing.has(episode)) continue;
        const searcher = new UsenetSearcher(indexer, new SurveySearch(stop));
        const came = await oneAtATime(async () => { stop?.throwIfAborted(); return search(searcher); });
        stop?.throwIfAborted();
        searches += searcher.requestsSent;
        found = [...found, ...came.map(r => ({ ...r, indexerName: indexer.name }))];
        for (const e of missing) if (asked.holdsSure(e, found)) missing.delete(e);
        if (missing.size === 0) return result('yes');
        if (!searcher.allAnswered()) return result('unknown', restsForS(indexer.name));
      }
    }
  }
  return result('no');
}

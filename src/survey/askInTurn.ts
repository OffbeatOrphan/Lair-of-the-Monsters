/**
 * A Survey's asking: whether a title has a sure Source, with as few searches as possible. The main indexers are asked
 * first, one after another, then Backup 1's, and so on (backupPlace), each its searches in their order. It ends at the
 * first sure Source. Only when all of them were asked and none is sure are they asked again, in the same order, by the
 * title's other names. An indexer that could not be asked ends it too, with `unknown`: the ones after it are to be spared,
 * not to stand in for it. What one search answered is kept by the search cache.
 */
import { SEARCH_ANSWER_TTL_SECONDS } from '../config/fixedValues.js';
import { backupPlace } from '../indexers/backupLevel.js';
import { cooldown } from '../indexers/cooldown.js';
import { SurveySearch } from '../indexers/listSearch.js';
import { UsenetSearcher } from '../parsers/usenetSearcher.js';
import type { NZBSearchResult, UsenetIndexer } from '../types.js';

type Found = NZBSearchResult & { indexerName: string };
export interface SurveyResult { answer: 'yes' | 'no' | 'unknown'; found: Found[]; retryAfterS?: number }

export type SearchesAt = (indexer: UsenetIndexer) => Promise<((searcher: UsenetSearcher) => Promise<NZBSearchResult[]>)[]>;

export interface Asked {
  /** The film, or the show and season: indexers of one place take turns at who begins, by it. */
  key: string;
  /** The searches at one indexer, in their order: every indexer's of one round, then the next round's. */
  rounds: SearchesAt[];
  /** Whether these hold a sure Source that the Biome keeps (the list's rule). */
  holdsSure(found: Found[]): boolean;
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
export async function askInTurn(asked: Asked, indexers: UsenetIndexer[], stop?: AbortSignal): Promise<SurveyResult> {
  let found: Found[] = [];
  for (const searchesAt of asked.rounds) {
    for (const place of [...new Set(indexers.map(backupPlace))].sort((a, b) => a - b)) {
      for (const indexer of inTurn(place, indexers.filter(i => backupPlace(i) === place), asked.key)) {
        for (const search of await searchesAt(indexer)) {
          stop?.throwIfAborted();
          const searcher = new UsenetSearcher(indexer, new SurveySearch(stop));
          const came = await search(searcher);
          stop?.throwIfAborted();
          found = [...found, ...came.map(r => ({ ...r, indexerName: indexer.name }))];
          if (asked.holdsSure(found)) return { answer: 'yes', found };
          if (!searcher.allAnswered()) return { answer: 'unknown', found, retryAfterS: restsForS(indexer.name) };
        }
      }
    }
  }
  return { answer: 'no', found };
}

/**
 * Search Orchestrator
 *
 * Runs the search of Codename: Kaiju's own Newznab indexers, returning combined raw results.
 */

import { config } from '../config/index.js';
import { SEARCH_SWITCHES } from '../config/searchSwitches.js';
import { ListSearch, StillOut } from '../indexers/listSearch.js';
import { UsenetSearcher } from '../parsers/usenetSearcher.js';
import { withBuffer, flushBuffer, withSubBuffer, slog, type LogEntry } from '../parsers/searchLogger.js';
import { trackQuery } from '../statsTracker.js';
import { lookUpFilmTvdbId } from './titleResolver.js';
import { tmdbIdOf, tvdbIdOf, type ExternalId, type TitleIds } from '../idResolver.js';
import { UsenetIndexer, type IndexerCaps } from '../types.js';
import { waysOf, idWaysOf, foundBy, foundByName, nameWay, ownCourWay, idWay, withNames, asking, isMemoryWay, mergeFound, mergeReleases, logSearchLines, logStrictAlone, type AskedIndexer, type MemoryAsked, type SearchWay, type RememberedWay } from './kaijuSearch.js';
import { namesAsked, type OtherNames } from '../anime/otherNames.js';
import { withFlowTitle, droppedBy, flowTitleOf, markSources } from '../parsers/searchFlow.js';
import type { ListRule } from './listRule.js';
import { logStep, devSwitchOn } from '../utils/stepTiming.js';
import { keepIndexerCaps } from './indexerCaps.js';
import { absoluteOf, type AnimeNumbers } from '../anime/animeNumbering.js';
import { forgetSearchWay } from '../play/searchMemory.js';
import { named } from '../utils/appLog.js';

/** A Newznab indexer's searcher for one pass of a title's search, its answers counted for Search memory (`asking`). */
const searcherOf = (indexer: UsenetIndexer, list: ListSearch, half: StillOut): UsenetSearcher => asking(new UsenetSearcher(indexer, list, half));

/** One Newznab indexer's pass, kept as its last search (statsTracker), which Status and the Indexers page read: failed,
 *  with the reason, when none of its requests was answered and one got an error (`UsenetSearcher.failure`), such as a
 *  reset key's error reply; a pass that only timed out is not a failure. One that sent no request (every answer was kept,
 *  or the indexer rests) leaves it as it was, and what it waited in the indexer's line is not the indexer's time. */
function trackPass(name: string, searcher: UsenetSearcher, took: number, found: number): void {
  if (searcher.askedNothing() || searcher.notAsked()) return;
  const responseTime = took - searcher.waitedMs;
  const failure = searcher.failure();
  trackQuery(name, !failure, responseTime, found, failure);
}

export interface SearchContext {
  type: string;
  imdbId: string;
  title: string;
  year?: string;
  country?: string;
  season?: number;
  episode?: number;
  episodesInSeason?: number;
  /** Cumulative episode count across prior seasons. Feeds the absolute-numbering fallback. */
  priorSeasonsEpisodeCount?: number;
  /** Canonical absolute episode number from TVDB (when set). Tier-1 source for the absolute-numbering fallback. */
  absoluteEpisodeNumber?: number;
  /** Cumulative episode count across prior aired seasons from TVDB. Tier-2 source when canonical isn't set. */
  tvdbPriorSeasonsCount?: number;
  /** The title's Other names (the Title lookup's, with Search memory's name among them): one ordered list, each
   *  name tagged with where it came from (what found a Source names it, Kaiju Search's FoundBy) and how it is
   *  asked: one of the at most 3 asked (from the start when `atOnce`: an anime's, a foreign title's; else when
   *  the main name finds nothing), a short name of TVDB's asked when nothing was found (by its air date for a dated
   *  episode), or only Search Flow's proof (a release that fits one is kept and sure). None: no other name. */
  otherNames?: OtherNames;
  isAnime: boolean;
  titleYear?: string;
  /** Air date of the targeted episode in `YYYY-MM-DD` form. Triggers a date-formatted alias query (e.g. `<alias> 2024.05.21`) instead of `<alias> SxxExx` when set, for shows whose releases are date-named rather than season/episode-numbered. */
  episodeAired?: string;
  // Pre-resolved IDs from anime database (when request came from anime ID prefix)
  /** IDs from the anime database: `tmdbId` a film's, `tmdbTvId` the show's (an episode is never asked by a film's). */
  animeResolvedIds?: { tmdbId?: string; tmdbTvId?: string; tvdbId?: string };
  // Numeric TVDB id parsed from the Stremio request when it arrived via the
  // `tvdb:` prefix: indexer searches use it as tvdbid=, with no IMDB id needed.
  tvdbIdFromRequest?: number;
  /** The same for a `tmdb:` request: a film's TMDB ID for a film, the show's TV one for an episode. */
  tmdbIdFromRequest?: number;
  /** The TMDB and TVDB IDs the Title lookup got. One it asked for and did not get is not looked up here: no search by
   *  it (TVDB's of a film, which it does not ask for, is: `idsOfTitle`). */
  titleIds?: TitleIds;
  /** An anime episode's numbers: counted straight through, and its own cour's (Anime-Lists). Kaiju Search asks
   *  by them from its first search, and Search Flow takes a release that fits one as sure. */
  animeNumbers?: AnimeNumbers;
  /** Search memory: the show (its IMDb or TVDB id) and the way that found its last played Source.
   *  Kaiju Search asks that way, names what it finds `memory:` and, when it finds nothing, forgets it. */
  remembered?: { show: string; way: RememberedWay };
}

/**
 * The query Search memory adds: the remembered name in the remembered numbering, when the search does not ask it
 * already: the main name and the other names of an anime or a foreign title in their season, and counted
 * straight through or in its own cour when it asks by its numbers from the start. Counted straight through, with the
 * number the absolute fallback takes (`absoluteOf`). None for a cour's own numbering the search does not know, or
 * without a season and an episode.
 */
function memoryAsk(ctx: SearchContext, fromStart: boolean): { name: string; numbering: 'season' | 'absolute'; absoluteEp?: number } | undefined {
  const way = ctx.remembered?.way;
  if (!way || ctx.type !== 'series' || ctx.season === undefined || ctx.episode === undefined) return undefined;
  const named = way.name === ctx.title || (!!ctx.otherNames?.atOnce && namesAsked(ctx.otherNames, 'asked').includes(way.name));
  if (way.numbering === 'season') return named ? undefined : { name: way.name, numbering: 'season' };
  if (way.numbering !== 'absolute') return undefined;
  if (fromStart && ctx.animeNumbers?.absolute !== undefined && named) return undefined;
  const absoluteEp = absoluteOf(ctx)?.number;
  return absoluteEp === undefined ? undefined : { name: way.name, numbering: 'absolute', absoluteEp };
}

/** Whether Kaiju Search asked a title's backup indexers, and why: the other
 *  indexers' answers held Sources but no sure one the list keeps, held nothing, or none of them answered (an error,
 *  "limit reached", a timeout); or, asked later by the hunt, every sure Source of it failed. Absent when no enabled
 *  indexer is a backup, or every one is: all are asked at once. */
export type BackupAsked = { backup: 'not needed' } | { backup: 'asked'; why: 'no sure Source' | 'nothing found' | 'no answer' | 'every sure Source failed' };

/** The backups asked by the hunt once every sure Source of it failed. */
const ASKED_LATE: BackupAsked = { backup: 'asked', why: 'every sure Source failed' };

/** A step line's fields saying whether the backups were asked (`backup`) and why (`backup_why`, only when asked). */
export type BackupFields = { backup: BackupAsked['backup']; backup_why?: Extract<BackupAsked, { backup: 'asked' }>['why'] };
export const backupFields = (b: BackupAsked): BackupFields => ({ backup: b.backup, ...(b.backup === 'asked' ? { backup_why: b.why } : {}) });

/** What the backups' later ask found, with the others' answer. */
interface Answered { allAnswered: boolean; othersAnswered: boolean; unasked: boolean }
interface LaterAnswer extends Answered { found: any[] }

export interface IndexerSearchOptions {
  onAnswer?: OnAnswer;
  /** Whether these Sources hold a sure one the list keeps (the list's rule, listRule.ts; Kaiju Search's list
   *  deadline): the backups are asked only when the others' do not. */
  holdsSure: (sources: any[]) => boolean;
  /** Told once whether the backups were asked, as soon as it is known. */
  onBackup?: (asked: BackupAsked) => void;
  /** Told once every search request has finished whether every indexer answered without error or timeout, whether every
   *  one but the backups did (every one, when all are backups), and whether a request was never sent (`ListSearch.unasked`). */
  onAnswered?: (answered: Answered) => void;
  /** Aborted when nobody waits for this list any more (ListSearch). */
  stop?: AbortSignal;
  /** Told, when the backups were not needed, how to ask them later: the backup half run then, its finds merged
   *  after the others' whole answer, the step line saying why (ASKED_LATE). */
  onLater?: (askBackups: () => Promise<LaterAnswer>) => void;
}

/**
 * Search Codename: Kaiju's own Newznab indexers. With backup indexers, the others are asked first, every way; the
 * backups are asked the same ways only when the others' answers hold no sure Source the list keeps (`holdsSure`). They do
 * not wait for a line: once every search that was sent is answered and what is left only waits for its turn, they are
 * asked, and the searches that wait keep their places.
 */
export function indexerSearch(ctx: SearchContext, opts: IndexerSearchOptions): Promise<any[]> {
  const title = flowTitleOf(ctx);
  const list = new ListSearch(opts.stop);
  const dev = devSwitchOn();
  // The title's search: its Search Flow title and the names it asks by. A later ask of the backups runs in it again.
  const inSearch = <T>(fn: (memory: MemoryAsked) => T, record: boolean): T =>
    withFlowTitle(title, () => withNames({ ...ctx, remembered: ctx.remembered?.way }, fn), record);
  return inSearch(async memory => {
    const asked: AskedIndexer[] = [];
    const idOf = idsOfTitle(ctx);
    const enabled = config.indexers.filter(i => i.enabled);
    // An indexer with unknown caps has them fetched in the background and never waited on: this search asks it
    // by IMDb, and the searches after the fetch by every ID its kept caps list. A backup's too, though this title may
    // not ask it: when the indexers come up after Codename: Kaiju, the startup fetch finds none, and the next search is the one to try again.
    void keepIndexerCaps(enabled);
    const backups = enabled.filter(i => i.backup), others = enabled.filter(i => !i.backup);
    let backup: BackupAsked | undefined;
    const decide = (b: BackupAsked) => { if (!backup) { backup = b; opts.onBackup?.(b); } };
    let caught = false, firstCaught = false;
    const noteError = () => { caught = true; };
    // The indexers asked first, and the backups when they are a half of their own (`tiered`): what each half has found so
    // far and which of its indexers are still out. The list goes out with what both have.
    const tiered = backups.length > 0 && others.length > 0;
    const { holdsSure } = opts;
    let listed: any[] = [], gone = false;
    const tellList = (): boolean => {
      if (gone) return false;
      const now = () => [...first.now(), ...second.now()];
      const soFar = now();
      if (!opts.onAnswer?.(soFar, [...first.out, ...second.out], now)) return false;
      gone = true;
      listed = soFar;
      if (tiered) decide({ backup: 'not needed' }); // a sure Source it keeps, so no backup is asked, unless they were
      return true;
    };
    const askBackups = (into: Half, asking = list, onError: () => void = noteError, line = asked) => askIndexers(ctx, idOf, asking, backups, line, into, onError);
    const askNow = (found: any[]) => {
      decide({ backup: 'asked', why: found.length > 0 ? 'no sure Source' : first.searchers.some(s => s.answeredAny()) ? 'nothing found' : 'no answer' });
      second.out = backups.map(i => i.name);
      return askBackups(second);
    };
    let early: Promise<any[]> | undefined;
    // Every search that was sent is answered, and the rest only wait in an indexer's line: the list does not wait there
    // with them. It goes out with a sure Source it has, a kept answer's too, and else the backups are asked.
    const onlyLineLeft = () => {
      if (early || backup || list.over || tellList() || !tiered || holdsSure(first.now())) return;
      console.log('🛟 The searches still out only wait for their turn: asking the backup indexers now');
      early = askNow(first.now());
      early.catch(() => {}); // it is awaited below
    };
    const first = new Half(tiered ? others : enabled, tellList, onlyLineLeft), second = new Half([], tellList);
    const found = await askIndexers(ctx, idOf, list, tiered ? others : enabled, asked, first, () => { caught = firstCaught = true; });
    first.over(found);
    // By its own searchers: the backups may have been asked beside them.
    const othersAnswered = first.searchers.every(s => s.allAnswered()) && !firstCaught;
    let more: any[] = [];
    if (early) {
      tellList();
      more = await (early as Promise<any[]>);
    } else if (tiered && (backup || holdsSure(found))) {
      decide({ backup: 'not needed' });
      // Asked later by the hunt, when every sure Source of it failed: the same half, in the title's search. A hunt waits
      // for them, so no newer list stops them.
      opts.onLater?.(() => inSearch(async lateMemory => {
        const late: AskedIndexer[] = [];
        let lateCaught = false;
        const lateList = new ListSearch(undefined, list.number);
        const all = mergeFound([...found, ...await askBackups(new Half(backups), lateList, () => { lateCaught = true; }, late)]);
        if (devSwitchOn()) logPassLines(ctx, ASKED_LATE, backups, late, markSources(all, title));
        return { found: all, allAnswered: othersAnswered && lateMemory.answered() && !lateCaught, othersAnswered, unasked: list.unasked || lateList.unasked };
      }, devSwitchOn()));
    } else if (tiered && !list.over) more = await askNow(found);
    // What the list went out with stays first, in its order.
    const results = mergeFound([...listed, ...found, ...more]);
    const allAnswered = memory.answered() && !caught;
    opts.onAnswered?.({ allAnswered, othersAnswered, unasked: list.unasked });
    // One miss forgets it: the remembered way was asked, answered, and found nothing. A search an indexer did not
    // answer (a timeout, an error) is no miss.
    if (ctx.remembered && memory.asked() && allAnswered && !results.some(r => (r.foundBy ?? []).some(isMemoryWay))) {
      forgetSearchWay(ctx.remembered.show, 'it found nothing');
    }
    if (dev) {
      // The other names this search received: in their order, each with where it came from and how it is asked.
      searchLog(ctx)({ other_names: ctx.otherNames?.list ?? [], at_once: !!ctx.otherNames?.atOnce });
      logPassLines(ctx, backup as BackupAsked | undefined, backups, asked, markSources(results, title));
    }
    return results;
  }, dev);
}

/** A half of a search's indexers: what it has found so far (`now`), which of them are still out by name, its searchers,
 *  and its searches still out (`waits`). `tell`: its finds changed; true when the list goes out with them. */
class Half {
  now: () => any[] = () => [];
  out: string[];
  readonly searchers: UsenetSearcher[] = [];
  readonly waits: StillOut;
  constructor(indexers: UsenetIndexer[], readonly tell: () => boolean = () => false, onlyLineLeft?: () => void) {
    this.out = indexers.map(i => i.name);
    this.waits = new StillOut(onlyLineLeft);
  }
  /** Every search of it is over. */
  over(found: any[]): void { this.now = () => found; this.out = []; }
}

/** The dev `search` lines of a pass: whether the backups were asked and why, naming them (none said when no indexer is a
 *  backup, or every one is), then one per indexer and way asked. */
function logPassLines(ctx: SearchContext, said: BackupAsked | undefined, backups: UsenetIndexer[], asked: AskedIndexer[], marked: any[]): void {
  if (said) searchLog(ctx)({ ...backupFields(said), backups: backups.map(i => i.name) });
  logSearchLines(searchLog(ctx), asked, marked, droppedBy());
}

/**
 * A search of an indexer answered (one call per search that found something, and one per indexer once all its searches
 * have): every Source found so far, in the order it came, and the indexers with a search still out. True when the caller
 * sends the list out with these: the Sources still to come are then put after them, in the indexers' order. `now` says,
 * whenever it is called, what has come by then.
 */
export type OnAnswer = (sources: any[], waitingFor: string[], now: () => any[]) => boolean;

/** What Kaiju Search found: the indexers' Releases, and whether it asked the backup indexers. `askBackups`, when
 *  the backups were not needed: asks them, for the hunt whose every sure Source failed, and answers every
 *  indexer's Releases, the backups' among them. Each call asks again: its one caller, the showing's offer
 *  (`offerBackups`), calls it once. `allAnswered`: every indexer asked answered every request; `othersAnswered`: every one
 *  but the backups did. The list is not saved without the first when the backups were asked, else without the second, nor
 *  when a search was never sent (`unasked`, ListSearch). */
export interface KaijuAnswer extends Answered { indexer: any[]; backup?: BackupAsked; askBackups?: () => Promise<KaijuAnswer> }

/** Kaiju Search's answer for the list. `late`: every indexer's answer, when the list goes out before every search is
 *  in (`notWaitedFor`: the indexers it holds nothing of, by name); the Releases already listed come first in it, in their order.
 *  `looks`: the Releases that had come at each of LATE_LOOKS_MS after the list went out, for the Ambush (undefined
 *  when the whole answer was in by then: `late` has it). */
export interface KaijuListAnswer extends KaijuAnswer { late?: Promise<KaijuAnswer>; looks?: Promise<any[] | undefined>[]; notWaitedFor?: string[] }

/** When the Ambush looks at what came since the list went out; the list itself waits for nothing. Two
 *  looks, not one per answer: a look runs the list's whole order, 47 ms at the median and 241 ms at the 90th percentile. */
export const LATE_LOOKS_MS = [1000, 2000];

/**
 * Kaiju Search: every indexer's search at once, inside the title's Search Flow. The indexers'
 * Sources come back as Releases (`mergeReleases`): an upload several indexers have is listed once, with its
 * Source on each. With the dev switch on, a `search` line when the strict rule alone would have left nothing of what
 * they found.
 *
 * The list deadline: the search answers as soon as any one search of an indexer holds a sure Source the list keeps while
 * others are still out, that indexer's own too; their Sources come in `late`, merged into the Releases. Otherwise it waits for
 * every indexer, each bounded by its own timeout. The same test decides whether the backup indexers are asked.
 * The test is the list's (`rule`, from listRule.ts): whether the list would keep a sure Source of the
 * Releases so far, so a sure Source the list drops does not send it out early. Kaiju Search
 * holds no rule of its own for what the list keeps. `stop`: nobody waits for this list any more.
 */
export async function kaijuSearch(ctx: SearchContext, rule: Pick<ListRule, 'holdsSure'>, stop?: AbortSignal): Promise<KaijuListAnswer> {
  const title = flowTitleOf(ctx);
  type Early = { soFar: any[]; notWaitedFor: string[]; now: () => any[] };
  let goOut!: (out: Early) => void;
  const early = new Promise<Early>(resolve => { goOut = resolve; });
  let gone = false;
  let answered: Answered = { allAnswered: true, othersAnswered: true, unasked: false };
  let backup: BackupAsked | undefined;
  let backupsLater: (() => Promise<LaterAnswer>) | undefined;
  const holdsSure = (soFar: any[]) => rule.holdsSure(mergeReleases(mergeFound(soFar)));
  const sources = indexerSearch(ctx, {
    holdsSure,
    onBackup: b => { backup = b; },
    onAnswered: a => { answered = a; },
    stop,
    onLater: ask => { backupsLater = ask; },
    onAnswer: (soFar, waitingFor, now) => {
      if (waitingFor.length === 0 || gone) return false;
      if (holdsSure(soFar)) {
        gone = true;
        // An indexer with finds on the list was waited for, though a search of it is still out
        goOut({ soFar, notWaitedFor: waitingFor.filter(n => !soFar.some(r => r.indexerName === n)), now });
        return true;
      }
      return false;
    },
  });
  // The backups' later ask, after every other indexer has answered. Asked once per showing by its one caller, the
  // showing's offer (`backupsOf` in src/play/backupAsk.ts keeps the answer).
  const askBackups = (): Promise<KaijuAnswer> => all.then(() => (backupsLater ? backupsLater() : Promise.reject(new Error('Kaiju Search kept no later ask of the backups'))))
    .then(({ found, ...answered }) => ({ indexer: mergeReleases(found), ...answered, backup: ASKED_LATE }));
  const backupOf = () => (backup ? { backup, ...(backup.backup === 'not needed' ? { askBackups } : {}) } : {});
  const all: Promise<KaijuAnswer> = sources.then(found => {
    const indexer = mergeReleases(found);
    if (devSwitchOn()) logStrictAlone(searchLog(ctx), markSources(indexer, title));
    return { indexer, ...answered, ...backupOf() };
  });
  all.catch(() => {});
  const first = await Promise.race([early.then(out => ({ out })), all.then(answer => ({ answer }))]);
  if ('answer' in first) return first.answer;
  const { now } = first.out;
  let whole = false;
  void all.then(() => { whole = true; }, () => { whole = true; });
  const looks = LATE_LOOKS_MS.map(ms => new Promise<any[] | undefined>(resolve => {
    setTimeout(() => resolve(whole ? undefined : mergeReleases(mergeFound(now()))), ms);
  }));
  return { indexer: mergeReleases(mergeFound(first.out.soFar)), allAnswered: false, othersAnswered: false, unasked: false, late: all, looks, ...(first.out.notWaitedFor.length > 0 ? { notWaitedFor: first.out.notWaitedFor } : {}), ...backupOf() };
}

/** A dev `search` step line for this title (names and numbers only). */
const searchLog = (ctx: SearchContext) => (fields: Record<string, unknown>) => logStep({ step: 'search', ms: 0, title: ctx.title, ...fields });

/** At startup: fetches the caps of each enabled Newznab indexer that has none saved, so the first search can
 *  already ask by every ID they list (a search never waits on a fetch). */
export function prefetchIndexerCaps(): Promise<void> {
  return keepIndexerCaps(config.indexers.filter(i => i.enabled));
}

/** A title's TMDB or TVDB ID for its searches, or none. */
type IdOf = (place: keyof TitleIds) => Promise<ExternalId | undefined>;

/**
 * The IDs one search of a title asks by, its backup indexers' searches too: those the title came with (a TVDB or TMDB ID in
 * the request; the anime database's, a film's TMDB ID for a film and the show's TV one for an episode, never a film's),
 * else the Title lookup's. The one lookup left is TVDB's ID of a film, which the Title lookup does not ask for: asked
 * once, when the first indexer needs it, and only by an IMDb ID.
 */
export function idsOfTitle(ctx: SearchContext): IdOf {
  const film = ctx.type === 'movie', anime = ctx.animeResolvedIds;
  const tmdb = (film ? anime?.tmdbId : anime?.tmdbTvId) || ctx.tmdbIdFromRequest;
  const tvdb = anime?.tvdbId || ctx.tvdbIdFromRequest;
  const ids: TitleIds = {
    tmdb: tmdb ? tmdbIdOf(tmdb) : ctx.titleIds?.tmdb,
    tvdb: tvdb ? tvdbIdOf(tvdb) : ctx.titleIds?.tvdb,
  };
  const looksUpTvdb = film && ctx.imdbId.startsWith('tt');
  let filmTvdb: Promise<ExternalId | undefined> | undefined;
  return async place => ids[place] ?? (looksUpTvdb && place === 'tvdb' ? filmTvdb ??= lookUpFilmTvdbId(ctx.imdbId) : undefined);
}

/** Whether a way asks by an ID of another place than IMDb, which a title may lack. */
const isLookedUpId = (way: SearchWay): way is keyof TitleIds => way === 'tmdb' || way === 'tvdb';

/** The ID ways an indexer is asked this time: those its caps list that the title has (IMDb needs a tt id). */
async function idsAsked(kind: 'movie' | 'tv', caps: IndexerCaps | undefined, imdbId: string, idOf: IdOf): Promise<SearchWay[]> {
  const has = await Promise.all(idWaysOf(kind, caps).map(async w => ({ w, has: isLookedUpId(w) ? !!await idOf(w) : imdbId.startsWith('tt') })));
  return has.filter(x => x.has).map(x => x.w);
}

/** Kaiju Search over these Newznab indexers, inside the title's Search Flow (`withFlowTitle`), by the IDs `idOf` gives. `asked` gets
 *  every indexer asked and the IDs it was asked by; `half`, told what comes in. */
async function askIndexers(ctx: SearchContext, idOf: IdOf, list: ListSearch, enabledIndexers: UsenetIndexer[], asked: AskedIndexer[], half: Half, onError?: () => void): Promise<any[]> {
  const kind = ctx.type === 'movie' ? 'movie' as const : 'tv' as const;
  const { type, imdbId, title, year, country, season, episode, episodesInSeason, isAnime, titleYear, episodeAired } = ctx;
  const additionalTitles = namesAsked(ctx.otherNames, 'asked'), searchAliases = namesAsked(ctx.otherNames, 'short');
  // The other names asked from the start, beside the main name: an anime's, and a foreign title's.
  const askAll = !!ctx.otherNames?.atOnce;
  // An anime episode is asked by its numbers from the first search, so its zero-result absolute fallback goes.
  const animeNumbers = ctx.animeNumbers;
  const fromStart = isAnime && type === 'series' && (animeNumbers?.absolute !== undefined || !!animeNumbers?.own);
  // Search memory: the remembered way, when none of the other queries asks it (a show that is not anime, whose other
  // names are not asked; a numbering not asked from the start).
  const memory = memoryAsk(ctx, fromStart);
  // `byName`: the title is asked by its main name. A title no place names in Latin letters has no name ingredient, only
  // its IDs are asked: names are searched in Latin letters only; so is a film whose year is not known (`no year`). One no place named in time is never asked by its empty
  // name, which fits any show's episode, but by the real names held for it (`byAnyName`): Search memory's, which is
  // among the other names when they are asked at once, and its own cour's.
  const nameless = ctx.otherNames?.nameless;
  const byName = !nameless;
  const byAnyName = byName || (nameless === 'no name' && (additionalTitles.length > 0 || !!memory || !!(fromStart && animeNumbers?.own)));

  const waysFor = (i: typeof enabledIndexers[number]) => waysOf(kind, i.caps).filter(m => byAnyName || m !== 'text');
  const searcherFor = (indexer: UsenetIndexer) => { const s = searcherOf(indexer, list, half.waits); half.searchers.push(s); return s; };

  // The ways needed across all enabled indexers: the IDs their caps list, and by name.
  const neededMethods = new Set<string>();
  for (const indexer of enabledIndexers) for (const m of waysFor(indexer)) neededMethods.add(m);
  console.log('');
  console.log('═══ Search Setup ' + '═'.repeat(46));
  console.log(`📋 Kaiju Search (Newznab): ${[...neededMethods].join(', ')} across ${enabledIndexers.length} indexer(s)`);
  for (const indexer of enabledIndexers) console.log(`   ${indexer.name}: ${waysFor(indexer).join(', ')}`);
  if (askAll && neededMethods.has('text') && additionalTitles.length > 0) {
    console.log(`🎌 Other-names search: ${[...(byName ? [title] : []), ...additionalTitles].map(t => `"${named(t)}"`).join(' + ')}`);
  }

  // Indexers that timed out during the main search pass. Scoped to this single
  // indexerSearch invocation so the text-fallback and alt-title retries can
  // skip them and avoid stacking a second timeout wait on an already-slow backend.
  const timedOutIndexers = new Set<string>();

  // Per-indexer log accumulator. Each phase (main pass, alias
  // fallback, absolute fallback, alt-title retry) appends its lines into this
  // map keyed by indexer name. A single flush at the end of this search
  // produces ONE `═══ <indexer> ═══` cluster per indexer containing every phase
  // that fired.
  const indexerLines = new Map<string, LogEntry[]>();
  const accumulate = (name: string, lines: LogEntry[]) => {
    const existing = indexerLines.get(name) ?? [];
    existing.push(...lines);
    indexerLines.set(name, existing);
  };

  if (askAll && additionalTitles.length > 0 && enabledIndexers.length > 0) {
    console.log(`🎌 Newznab other names: ${byName ? 'the main name and ' : ''}${additionalTitles.length} other name(s) asked at once`);
  }

  // The list deadline: every search's finds are told to the half as they come, an indexer's quick search by ID not
  // held for its slower ones by name.
  const cameSoFar: { name: string; search: number; found: any[] }[] = [];
  half.now = () => cameSoFar.flatMap(c => c.found);
  // Kept answers (the search cache) come before any request can: a season pack found for the last episode would send this
  // one's list out without the episode's own releases. So an indexer's kept finds wait for its first answer to a request
  // of this search, or its last; one with every answer kept is done at once.
  const heldBack = new Set<string>();
  const cameIn = (name: string, search: number, found: any[], answersNow: boolean) => {
    if (found.length > 0) cameSoFar.push({ name, search, found: found.map(r => ({ ...r, indexerName: name })) });
    if (!answersNow) { if (found.length > 0) heldBack.add(name); return; }
    if (heldBack.delete(name) || found.length > 0) half.tell();
  };

  // Search across all enabled indexers, each with its own methods and resolved IDs
  const searchPromises = enabledIndexers
    .map(async (indexer) => {
      const startTime = Date.now();
      const methodArr = waysFor(indexer);

      const searcher = searcherFor(indexer);

      const { result, lines } = await withBuffer(async (): Promise<any[]> => {
        try {
          const tasks: Promise<any[]>[] = [];
          for (let i = 0; i < methodArr.length; i++) {
            const method = methodArr[i];
            // The search by a TMDB or TVDB ID waits for that ID alone; every other search goes out at once, in its order.
            const byId = (search: (id?: ExternalId) => Promise<any[]>) => (isLookedUpId(method) ? half.waits.during(() => idOf(method)).then(search) : search());

            const way = method === 'text' ? nameWay(title, type === 'movie' ? undefined : 'season') : idWay(method as Exclude<SearchWay, 'text'>);
            if (method === 'text' && !byName) {
              // No main name to ask by: the names held for the title are asked below.
            } else if (type === 'movie') {
              tasks.push(withSubBuffer(`movie ${method} search`, () => byId(id => searcher.searchMovie(imdbId, title, year, country, id, method, additionalTitles, titleYear))).then(r => foundBy(r, way)));
            } else if (type === 'series' && season !== undefined && episode !== undefined) {
              tasks.push(withSubBuffer(`TV ${method} search S${season}E${episode}`, () => byId(id => searcher.searchTVShow(imdbId, title, season, episode, episodesInSeason, year, country, id, method, additionalTitles, titleYear, { includePacks: false }))).then(r => foundBy(r, way)));
            }

            if (method === 'text' && askAll && additionalTitles.length > 0) {
              for (const altTitle of additionalTitles) {
                if (type === 'movie') {
                  tasks.push(withSubBuffer(`movie text search [alt: "${named(altTitle)}"]`, () => searcher.searchMovie(imdbId, altTitle, year, country, undefined, 'text', additionalTitles, titleYear)).then(r => foundByName(r, altTitle)));
                } else if (type === 'series' && season !== undefined && episode !== undefined) {
                  tasks.push(withSubBuffer(`TV text search [alt: "${named(altTitle)}"]`, () => searcher.searchTVShow(imdbId, altTitle, season, episode, episodesInSeason, year, country, undefined, 'text', additionalTitles, titleYear, { includePacks: false })).then(r => foundByName(r, altTitle, 'season')));
                }
              }
            }
          }

          // An anime episode by its numbers from the first search: by each name asked, counted straight
          // through ("One Piece 1071"), and by its own cour's name in that cour's numbering ("Spy x Family Part 2 02").
          if (byAnyName && fromStart && season !== undefined && episode !== undefined) {
            const { absolute, own } = animeNumbers!;
            const byNumber = (name: string, n: number, why: string) => withSubBuffer(`TV text search [${why}: "${named(name)} ${n}"]`, () => searcher.searchTVShow(
              imdbId, name, season, episode, episodesInSeason, year, country, undefined, 'text', name === title ? additionalTitles : undefined, titleYear,
              { numberingScheme: 'number', absoluteEp: n }));
            if (absolute !== undefined) {
              for (const name of new Set([...(byName ? [title] : []), ...additionalTitles])) {
                tasks.push(byNumber(name, absolute, 'absolute').then(r => foundByName(r, name, 'absolute')));
              }
            }
            if (own) tasks.push(byNumber(own.name, own.episode, 'own cour').then(r => foundBy(r, ownCourWay(own.name, own.from ?? 'manami'))));
          }

          if (byAnyName && memory && season !== undefined && episode !== undefined) {
            const { name, numbering, absoluteEp } = memory;
            tasks.push(withSubBuffer(`TV text search [Search memory: "${named(name)}" ${numbering}]`, () => searcher.searchTVShow(
              imdbId, name, season, episode, episodesInSeason, year, country, undefined, 'text', undefined, titleYear,
              absoluteEp === undefined ? { includePacks: false } : { numberingScheme: isAnime ? 'number' : 'absolute', absoluteEp })).then(r => foundByName(r, name, numbering)));
          }

          if (byName && type === 'series' && season !== undefined && episode !== undefined) {
            // Mirror the gates inside searchTVShowPacks so the sub-buffer header doesn't print when no pack feature will run.
            const includeMultiSeasonPacks = SEARCH_SWITCHES.includeMultiSeasonPacks;
            const includeSeasonPacks = SEARCH_SWITCHES.includeSeasonPacks;
            const anyPackFeatureEnabled =
              (includeMultiSeasonPacks && season > 1)
              || (includeSeasonPacks && !!episodesInSeason);
            if (anyPackFeatureEnabled) {
              tasks.push(withSubBuffer('Pack queries', () => searcher.searchTVShowPacks(title, season, episode, episodesInSeason, year, country, additionalTitles, titleYear)).then(r => foundByName(r, title, 'season')));
            }
          }

          const allMethodResults = (await Promise.all(tasks.map((task, i) => task.then(found => { cameIn(indexer.name, i, found, searcher.answersNow()); return found; })))).flat();

          if (searcher.timedOut) timedOutIndexers.add(indexer.name);
          const responseTime = Date.now() - startTime;
          trackPass(indexer.name, searcher, responseTime, allMethodResults.length);

          return allMethodResults.map(r => ({ ...r, indexerName: indexer.name }));
        } catch (error) {
          onError?.();
          if (searcher.timedOut) timedOutIndexers.add(indexer.name);
          const responseTime = Date.now() - startTime;
          trackQuery(indexer.name, false, responseTime, 0, error instanceof Error ? error.message : 'Unknown error');
          console.error(`❌ Error searching ${indexer.name}:`, error);
          return [];
        }
      });
      return { result, lines, indexerName: indexer.name };
    });

  const answers = await Promise.all(enabledIndexers.map((indexer, i) =>
    searchPromises[i].then(r => {
      half.out = half.out.filter(name => name !== indexer.name);
      half.tell();
      return r;
    })));
  for (const i of enabledIndexers) asked.push({ source: i.name, ids: await idsAsked(kind, i.caps, imdbId, idOf), ...(byAnyName ? {} : { byName: false as const }) });
  for (const r of answers) accumulate(r.indexerName, r.lines);
  // The whole answer in the indexers' order, each indexer's searches in the order they were asked.
  let results = enabledIndexers.flatMap(x => cameSoFar.filter(c => c.name === x.name).sort((p, q) => p.search - q.search)).flatMap(c => c.found);

  // Alias title fallback: when the primary pass
  // returned zero, retry once per substring-shortcut English alias from
  // TVDB. Each alias is the indexer query AND its own filter target, so
  // results that match the alias but not the canonical title are kept.
  // Skipped for anime (anime has its own Kitsu/Cinemeta fan-out path).
  if (
    results.length === 0
    && byName
    && !isAnime
    && SEARCH_SWITCHES.aliasTitleFallback
    && searchAliases.length > 0
  ) {
    const retryIndexers = enabledIndexers.filter(i => !timedOutIndexers.has(i.name));
    if (retryIndexers.length === 0 && enabledIndexers.length > 0) {
      slog(`⚠️  Every indexer timed out in the main search, skipping alias-title fallback`);
    }
    if (retryIndexers.length > 0) {
      // When TVDB has an aired date for the targeted episode, use the
      // date-numbered query format (alias YYYY.MM.DD) so daily/talk shows
      // whose releases are dated rather than SxxExx-numbered are reachable.
      // Falls back to seasonal SxxExx when no aired date is known.
      const useDateScheme = type === 'series' && typeof episodeAired === 'string' && /^\d{4}-\d{2}-\d{2}/.test(episodeAired);
      const aliasPromises = retryIndexers.map(async (indexer) => {
        const { result, lines } = await withBuffer(async (): Promise<any[]> => {
          const subResults = await Promise.all(searchAliases.map(alias =>
            withSubBuffer(`Alias fallback: "${named(alias)}"`, async () => {
              const startTime = Date.now();
              const searcher = searcherFor(indexer);
              try {
                let fbResults: any[] = [];
                if (type === 'movie') {
                  fbResults = foundByName(await searcher.searchMovie(imdbId, alias, year, country, undefined, 'text', undefined, titleYear), alias);
                } else if (type === 'series' && season !== undefined && episode !== undefined) {
                  const tvOptions = useDateScheme
                    ? { numberingScheme: 'date' as const, airedDate: episodeAired }
                    : undefined;
                  fbResults = foundByName(await searcher.searchTVShow(imdbId, alias, season, episode, episodesInSeason, year, country, undefined, 'text', undefined, titleYear, tvOptions), alias, useDateScheme ? 'date' : 'season');
                }
                if (searcher.timedOut) timedOutIndexers.add(indexer.name);
                const responseTime = Date.now() - startTime;
                trackPass(indexer.name, searcher, responseTime, fbResults.length);
                return fbResults.map(r => ({ ...r, indexerName: indexer.name }));
              } catch (error) {
                onError?.();
                if (searcher.timedOut) timedOutIndexers.add(indexer.name);
                const responseTime = Date.now() - startTime;
                trackQuery(indexer.name, false, responseTime, 0, error instanceof Error ? error.message : 'Unknown error');
                slog(`❌ Error in alias fallback for ${indexer.name} ("${named(alias)}"): ${error instanceof Error ? error.message : 'Unknown error'}`);
                return [];
              }
            })
          ));
          return subResults.flat();
        });
        return { result, lines, indexerName: indexer.name };
      });
      const aliasResults = await Promise.all(aliasPromises);
      for (const r of aliasResults) accumulate(r.indexerName, r.lines);
      results = aliasResults.flatMap(r => r.result);
    }
  }

  // Absolute-episode fallback: covers indexers that file releases under
  // continuous absolute numbering (Title E31) rather than Title S03E07.
  // When combined results are zero after the main pass + standard
  // text-fallback, retry every non-timed-out indexer with E{absolute}.
  // By this point each has already been asked by name in the main pass,
  // so all are valid retry targets.
  // By name only: ID methods don't use the SxxExx vs E{n} distinction.
  // Downstream isTextSearchMatch still requires the resolved title to
  // appear in the result, so non-matching releases get filtered.
  // Never for a special (season 0): its number so asked is a regular episode's.
  if (
    results.length === 0
    && byName
    && type === 'series'
    && season
    && episode !== undefined
    && SEARCH_SWITCHES.absoluteEpisodeFallback
    && !fromStart
  ) {
    const retryIndexers = enabledIndexers.filter(i => !timedOutIndexers.has(i.name));
    if (retryIndexers.length === 0 && enabledIndexers.length > 0) {
      slog(`⚠️  Every indexer timed out in the main search, skipping absolute-episode fallback`);
    }
    if (retryIndexers.length > 0) {
      // The episode counted straight through (`absoluteOf`: TVDB's own number, else TVDB's or Cinemeta's count), else
      // its number in the season.
      const absolute = absoluteOf(ctx);
      if (!absolute) console.warn(`⚠️  Absolute episode fallback: no count of the seasons before (Cinemeta gap), using per-season E${episode}`);
      const absoluteEp = absolute?.number ?? episode;
      const fallbackPromises = retryIndexers.map(async (indexer) => {
        const { result, lines } = await withBuffer(async (): Promise<any[]> =>
          withSubBuffer(`Absolute fallback: "${named(title)} E${absoluteEp}"`, async () => {
            const startTime = Date.now();
            const searcher = searcherFor(indexer);
            try {
              const fbResults = foundByName(await searcher.searchTVShow(
                imdbId, title, season, episode, episodesInSeason, year, country,
                undefined, 'text', additionalTitles, titleYear,
                { numberingScheme: 'absolute', absoluteEp }
              ), title, 'absolute');
              if (searcher.timedOut) timedOutIndexers.add(indexer.name);
              const responseTime = Date.now() - startTime;
              trackPass(indexer.name, searcher, responseTime, fbResults.length);
              return fbResults.map(result => ({ ...result, indexerName: indexer.name }));
            } catch (error) {
              onError?.();
              if (searcher.timedOut) timedOutIndexers.add(indexer.name);
              const responseTime = Date.now() - startTime;
              trackQuery(indexer.name, false, responseTime, 0, error instanceof Error ? error.message : 'Unknown error');
              slog(`❌ Error in absolute episode fallback for ${indexer.name} ("${named(title)}"): ${error instanceof Error ? error.message : 'Unknown error'}`);
              return [];
            }
          }));
        return { result, lines, indexerName: indexer.name };
      });
      const fallbackResults = await Promise.all(fallbackPromises);
      for (const r of fallbackResults) accumulate(r.indexerName, r.lines);
      results = fallbackResults.flatMap(r => r.result);
    }
  }

  // Alternative-title retry: if still 0 results and alternative titles exist, retry with each.
  // Skip indexers that have timed out at any prior point in this cycle.
  if (results.length === 0 && byAnyName && additionalTitles.length > 0 && enabledIndexers.length > 0) {
    const altIndexers = enabledIndexers.filter(i => !timedOutIndexers.has(i.name));
    if (altIndexers.length === 0 && enabledIndexers.length > 0) {
      slog(`⚠️  Every indexer timed out in the main search, skipping alt-title retry`);
    }
    for (const altTitle of additionalTitles) {
      if (altIndexers.length === 0) break;
      slog(`🔄 Newznab alt-title retry: "${named(altTitle)}"`);
      const altPromises = altIndexers.map(async (indexer) => {
        const { result, lines } = await withBuffer(async (): Promise<any[]> => {
          return withSubBuffer(`Alt-title retry: "${named(altTitle)}"`, async () => {
            const startTime = Date.now();
            const searcher = searcherFor(indexer);
            try {
              let r: any[] = [];
              if (type === 'movie') {
                r = foundByName(await searcher.searchMovie(imdbId, altTitle, year, country, undefined, 'text', undefined, titleYear), altTitle);
              } else if (type === 'series' && season !== undefined && episode !== undefined) {
                r = foundByName(await searcher.searchTVShow(imdbId, altTitle, season, episode, episodesInSeason, year, country, undefined, 'text', undefined, titleYear), altTitle, 'season');
              }
              if (searcher.timedOut) timedOutIndexers.add(indexer.name);
              const responseTime = Date.now() - startTime;
              trackPass(indexer.name, searcher, responseTime, r.length);
              return r.map(result => ({ ...result, indexerName: indexer.name }));
            } catch (error) {
              onError?.();
              if (searcher.timedOut) timedOutIndexers.add(indexer.name);
              const responseTime = Date.now() - startTime;
              trackQuery(indexer.name, false, responseTime, 0, error instanceof Error ? error.message : 'Unknown error');
              slog(`❌ Error in alt-title retry for ${indexer.name}: ${error instanceof Error ? error.message : 'Unknown error'}`);
              return [];
            }
          });
        });
        return { result, lines, indexerName: indexer.name };
      });

      const altResultsList = await Promise.all(altPromises);
      for (const r of altResultsList) accumulate(r.indexerName, r.lines);
      let altResults = altResultsList.flatMap(r => r.result);

      // Absolute-episode fallback for the alt title — same rationale as the
      // primary-title fallback above. If the alt-title SxxExx came back
      // empty and we're searching a series with the toggle on, retry the
      // alt title with E{absolute}.
      if (
        altResults.length === 0
        && type === 'series'
        && season
        && episode !== undefined
        && SEARCH_SWITCHES.absoluteEpisodeFallback
        && !fromStart
      ) {
        // The same number as the primary-title block above (`absoluteOf`): no extra TVDB call here.
        const absoluteEp = absoluteOf(ctx)?.number ?? episode;
        const absoluteAltIndexers = altIndexers.filter(i => !timedOutIndexers.has(i.name));
        if (absoluteAltIndexers.length > 0) {
          const absPromises = absoluteAltIndexers.map(async (indexer) => {
            const { result, lines } = await withBuffer(async (): Promise<any[]> => {
              return withSubBuffer(`Alt-title absolute fallback: "${named(altTitle)} E${absoluteEp}"`, async () => {
                const startTime = Date.now();
                const searcher = searcherFor(indexer);
                try {
                  const fbResults = foundByName(await searcher.searchTVShow(
                    imdbId, altTitle, season, episode, episodesInSeason, year, country,
                    undefined, 'text', undefined, titleYear,
                    { numberingScheme: 'absolute', absoluteEp }
                  ), altTitle, 'absolute');
                  if (searcher.timedOut) timedOutIndexers.add(indexer.name);
                  const responseTime = Date.now() - startTime;
                  trackPass(indexer.name, searcher, responseTime, fbResults.length);
                  return fbResults.map(result => ({ ...result, indexerName: indexer.name }));
                } catch (error) {
                  onError?.();
                  if (searcher.timedOut) timedOutIndexers.add(indexer.name);
                  const responseTime = Date.now() - startTime;
                  trackQuery(indexer.name, false, responseTime, 0, error instanceof Error ? error.message : 'Unknown error');
                  slog(`❌ Error in absolute episode fallback (alt title) for ${indexer.name}: ${error instanceof Error ? error.message : 'Unknown error'}`);
                  return [];
                }
              });
            });
            return { result, lines, indexerName: indexer.name };
          });
          const absResultsList = await Promise.all(absPromises);
          for (const r of absResultsList) accumulate(r.indexerName, r.lines);
          altResults = absResultsList.flatMap(r => r.result);
        }
      }

      if (altResults.length > 0) {
        results = altResults;
        break;
      }
    }
  }

  // A film's last search: when its movie search (ID, name, alt-title retry) kept nothing, each indexer that did
  // not time out is asked once more, by the film's main name with no year in Movies and TV > Anime, where anime
  // groups post a film with no year and no IMDb id. One request per indexer, only for such a film.
  if (results.length === 0 && byName && type === 'movie') {
    const lastIndexers = enabledIndexers.filter(i => !timedOutIndexers.has(i.name));
    if (lastIndexers.length > 0) slog(`🔄 Newznab yearless film search (the movie search found nothing): "${named(title)}"`);
    const lastResults = await Promise.all(lastIndexers.map(async (indexer) => {
      const { result, lines } = await withBuffer(() => withSubBuffer('Yearless film search', async (): Promise<any[]> => {
        const startTime = Date.now();
        const searcher = searcherFor(indexer);
        try {
          const r = await searcher.searchMovieYearless(title, year, country, additionalTitles, titleYear);
          if (searcher.timedOut) timedOutIndexers.add(indexer.name);
          trackPass(indexer.name, searcher, Date.now() - startTime, r.length);
          return foundByName(r, title).map(result => ({ ...result, indexerName: indexer.name }));
        } catch (error) {
          onError?.();
          if (searcher.timedOut) timedOutIndexers.add(indexer.name);
          trackQuery(indexer.name, false, Date.now() - startTime, 0, error instanceof Error ? error.message : 'Unknown error');
          slog(`❌ Error in yearless film search for ${indexer.name}: ${error instanceof Error ? error.message : 'Unknown error'}`);
          return [];
        }
      }));
      return { result, lines, indexerName: indexer.name };
    }));
    for (const r of lastResults) accumulate(r.indexerName, r.lines);
    results = lastResults.flatMap(r => r.result);
  }

  // Single end-of-search flush per indexer: every phase that fired for an
  // indexer (main pass + parallel-alt + alias + absolute + alt-title retry)
  // accumulated into one buffer and now renders as ONE `═══ <indexer> ═══`
  // cluster.
  for (const [name, lines] of indexerLines) flushBuffer(lines, name);

  return mergeFound(results);
}

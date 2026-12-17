/**
 * The recorder's child (#1035): records ONE title with the app's own code, then ends. `headstart_record.py` starts it in
 * a private copy of the app and judges what it wrote.
 *
 *   node --import tsx tools/brain/headstart/record.ts <app folder>     (the job: one JSON line on stdin)
 *
 * It looks the title up, searches as the list does (`kaijuSearch` with the list's rule) and, once every search has
 * ended, fetches and checks each indexer's first Sources in the hunt's order one at a time (`walkGrab`, `checkSource`). It makes
 * no list, no Head start, no dead mark and no Search memory, and hands nothing to a Backend.
 *
 * The answer goes to `<app folder>/result.json`: `{ line }` (a title's line of the recording, without what only the
 * parent knows), `{ swap: why }` (too few indexers have a sure Source), `{ refused: why, copy? }` (somebody did not
 * answer: never a failed copy) or `{ crash: why }`. It ends when its stdin does, so it never outlives its parent.
 */
import fs from 'node:fs';
import path from 'node:path';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import type { RegenerationCandidate } from '../../../src/play/types.js';
import type { HealthCheckResult } from '../../../src/health/types.js';

/** What the parent asks for. `depths`: how many Sources of each indexer, by the app's name for it, in its listed order.
 *  `stuck`: copies (`copyName`) that alone gave no answer in every try before this one. */
export interface Job {
  title: { type: 'movie' | 'series'; id: string };
  depths: Record<string, number>;
  seed: number;
  clockOffsetMs: number;
  standin: string;
  stuck?: string[];
}

type Fault = 'gone' | 'bad' | 'slow';
interface Copy { id: string; indexer: string; title: string; candidate: RegenerationCandidate; nzbUrl: string; searchExitIp?: string; alsoOn: string[] }

/** Fewer indexers than this with a sure Source: nothing to choose between, so the title is swapped. */
export const MIN_INDEXERS = 2;

export const copyName = (c: { indexer: string; title: string }): string => `${c.indexer}|${c.title}`;

/** A text of the recording: no link in it (an error's message can quote one). */
export const withoutLinks = (text: string): string => text.replace(/https?:\/\/\S+/gi, '<link>');

/** An error of the app's, without the indexer's own words (they can name the account): its code says enough. */
export const ownWords = (message: string): string => withoutLinks(message
  .replace(/(is gone \(code 300\)): [\s\S]*/, '$1').replace(/(refused the grab): [\s\S]*( \(code (?:\d+|none);)/, '$1$2'));

/** What an indexer answered a download with. */
interface Answer { status: number; isNzb: boolean }
/** Notes every answer fetched under `origin`, by its link: the app's error does not say what came in the place of an NZB. */
export function noteAnswers(origin: string) {
  const real = globalThis.fetch, seen = new Map<string, Answer>();
  globalThis.fetch = async (input, init) => {
    const res = await real(input, init), link = String(input);
    if (link.startsWith(origin)) {
      seen.set(link, { status: res.status, isNzb: false });
      const text = res.text.bind(res);
      const noted = async () => { const body = await text(); seen.set(link, { status: res.status, isNzb: /<nzb[\s>]/.test(body) }); return body; };
      Object.defineProperty(res, 'text', { value: noted });
    }
    return res;
  };
  return { of: (link: string): Answer | undefined => seen.get(link), stop: () => { globalThis.fetch = real; } };
}

/** Whose fault a failed grab is. `no NZB`: the indexer sent something else in its place (a web page, a JSON error, an HTTP
 *  400): a refusal, unless this copy alone gets it each time. Undefined: a refusal, which is nobody's failed copy. The app
 *  throws a plain error for its own 30 s limit and for every refusal, so that one is known by its message
 *  (src/backends/nzbGrab.ts). */
export function faultOf(err: unknown, answer: Answer | undefined, LinkGone: new (message: string) => Error, isSourceFailure: (e: unknown) => boolean): Fault | 'no NZB' | undefined {
  if (err instanceof LinkGone) return [200, 404, 410].includes(answer?.status ?? 0) ? 'gone' : 'no NZB'; // 200: the indexer's own code for a link that is gone
  if (isSourceFailure(err)) return answer?.isNzb ? 'bad' : 'no NZB';
  return /^NZB download timed out after \d+s for /.test((err as Error)?.message ?? '') ? 'slow' : undefined;
}

/** A shuffle the title's seed gives, so no indexer always goes first. */
export function shuffled<T>(list: T[], seed: number): T[] {
  const a = [...list];
  let s = seed >>> 0;
  const next = () => { s = (s + 0x6d2b79f5) >>> 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(next() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return a;
}

/** The ids the recording gives Sources in place of their links: `<indexer>/<n>`, one link one id all through the title. */
export function sourceIds() {
  const ids = new Map<string, string>(), counts = new Map<string, number>();
  const idOf = (nzbUrl: string, indexer: string): string => {
    let id = ids.get(nzbUrl);
    if (!id) {
      const n = (counts.get(indexer) ?? 0) + 1;
      counts.set(indexer, n);
      ids.set(nzbUrl, id = `${indexer}/${n}`);
    }
    return id;
  };
  /** A candidate as the recording keeps it: the app's own, every link an id, the proxy's exit IP left out. */
  const kept = (c: RegenerationCandidate): RegenerationCandidate => {
    const { searchExitIp: _ip, sources, ...rest } = c;
    return {
      ...rest, nzbUrl: idOf(c.nzbUrl, c.indexerName),
      ...(sources ? { sources: sources.map(({ searchExitIp: _s, ...s }) => ({ ...s, nzbUrl: idOf(s.nzbUrl, s.indexerName) })) } : {}),
    };
  };
  return { idOf, kept };
}

/** The app's own rules the copies are chosen by, from the private copy of it (an import here would be the checkout's). */
interface AppRules { sureFirst: typeof import('../../../src/parsers/searchFlow.js').sureFirst; sourcesOf: typeof import('../../../src/play/sourceMemory.js').sourcesOf }

/** The copies a title's recording fetches, each indexer's first ones in the order the app's hunt would try them, maybes
 *  too: the `inFlight` it begins at once, of the list as it went out (`list`), whatever comes later; then the whole list's. */
export function copiesToFetch(list: RegenerationCandidate[], whole: RegenerationCandidate[], inFlight: number, depths: Record<string, number>,
  idOf: (nzbUrl: string, indexer: string) => string, { sureFirst, sourcesOf }: AppRules): Copy[] {
  const out: Copy[] = [];
  const left = { ...depths };
  // As the whole list has them, with the Sources that came later.
  const begun = sureFirst(list).slice(0, inFlight).map(c => whole.find(w => sourcesOf(w).some(s => s.nzbUrl === c.nzbUrl)) ?? c);
  for (const c of [...begun, ...sureFirst(whole)]) {
    const sources = sourcesOf(c);
    for (const s of sources) {
      const indexer = s.indexerName ?? '', id = idOf(s.nzbUrl, indexer);
      if (!(left[indexer] > 0) || out.some(o => o.id === id)) continue;
      left[indexer]--;
      out.push({
        id, indexer, title: c.title, candidate: c, nzbUrl: s.nzbUrl, searchExitIp: s.searchExitIp ?? c.searchExitIp,
        alsoOn: sources.map(o => o.indexerName ?? '').filter(n => n !== indexer),
      });
    }
  }
  return out;
}

/** What an indexer's answer says of a copy. `files_nzb`: counted in its NZB, known only once it was fetched, so no clue to choose by. */
interface CopyClues { age_days: number | null; group: string | null; files: number | null; size: number | null; also_on: string[]; files_nzb?: number | null }

class Refused extends Error { constructor(message: string, readonly copy?: string) { super(message); } }
class Swap extends Error {}

async function recordTitle(root: string, job: Job) {
  const load = <T>(p: string): Promise<T> => import(pathToFileURL(path.join(root, 'src', p + '.ts')).href) as Promise<T>;
  // Not asked for again for each title: the parent put the lists there, or the run's first title downloaded them.
  const axios = (await import(pathToFileURL(path.join(root, 'node_modules/axios/index.js')).href)).default as typeof import('axios').default;
  const haveLists = fs.existsSync(path.join(root, 'config/anime-db/fribb.json'));
  const gaveUp: string[] = [];
  axios.interceptors.request.use(cfg => {
    if (haveLists && /^https:\/\/(raw\.githubusercontent\.com|api\.github\.com)\//.test(cfg.url ?? '')) throw new Error('read from disk');
    return cfg;
  });
  // A search the app stopped waiting for is a refusal, though the stand-in may still get its answer.
  axios.interceptors.response.use(undefined, err => {
    if (String(err?.config?.url ?? '').startsWith(job.standin) && !err.response) {
      gaveUp.push(new URL(err.config.url).pathname.split('/')[1]);
    }
    return Promise.reject(err);
  });

  const { config } = await load<typeof import('../../../src/config/index.js')>('config/index');
  const { resolveTitleAndBuildSearchCtx } = await load<typeof import('../../../src/addon/index.js')>('addon/index');
  const { kaijuSearch, prefetchIndexerCaps } = await load<typeof import('../../../src/addon/searchOrchestrator.js')>('addon/searchOrchestrator');
  const { listRuleForTitle, titleFactsOf } = await load<typeof import('../../../src/addon/listRule.js')>('addon/listRule');
  const { LOOKUP_LIMIT_MS } = await load<typeof import('../../../src/addon/titleResolver.js')>('addon/titleResolver');
  const { within } = await load<typeof import('../../../src/lookups/nameLookup.js')>('lookups/nameLookup');
  const { initAnimeDatabase } = await load<typeof import('../../../src/anime/animeDatabase.js')>('anime/animeDatabase');
  const { resolveEpisodeRuntimeFromTmdb, getTvdbToken } = await load<typeof import('../../../src/idResolver.js')>('idResolver');
  const { recentNzbDownloadMs } = await load<typeof import('../../../src/statsTracker.js')>('statsTracker');
  const { episodeOf } = await load<typeof import('../../../src/play/playContext.js')>('play/playContext');
  const { checkSource, isHealthy } = await load<typeof import('../../../src/play/playTimeCheck.js')>('play/playTimeCheck');
  const { sureFirst, videoProof } = await load<typeof import('../../../src/parsers/searchFlow.js')>('parsers/searchFlow');
  const { sourcesOf } = await load<typeof import('../../../src/play/sourceMemory.js')>('play/sourceMemory');
  const { walkGrab, LinkGoneError } = await load<typeof import('../../../src/backends/nzbGrab.js')>('backends/nzbGrab');
  const { isSourceFailure } = await load<typeof import('../../../src/backends/types.js')>('backends/types');
  const { getCachedNzbContent } = await load<typeof import('../../../src/health/nzbContentCache.js')>('health/nzbContentCache');
  const { NntpConnectionPool } = await load<typeof import('../../../src/health/nntpConnection.js')>('health/nntpConnection');
  const { parseReleaseGroup } = await load<typeof import('../../../src/parsers/metadataParsers.js')>('parsers/metadataParsers');
  const { parseStringPromise } = (await import(pathToFileURL(path.join(root, 'node_modules/xml2js/lib/xml2js.js')).href)).default as typeof import('xml2js');

  // What the app has done since it started, long before a list is asked for: the anime lists, the indexers' caps, TVDB's login.
  await initAnimeDatabase();
  await prefetchIndexerCaps();
  if (config.searchConfig?.tvdbApiKey) await getTvdbToken().catch(() => null);
  gaveUp.length = 0;

  const names = Object.keys(job.depths);
  const download_ms = Object.fromEntries(names.map(n => [n, recentNzbDownloadMs(n)]).filter(([, ms]) => ms !== undefined)
    .map(([n, ms]) => [n, Math.round(ms as number)]));

  // ------------------------------------------------------------------ the list, as streamList (src/addon/index.ts) has it
  const { type, id } = job.title;
  const [imdbId, s, e] = id.split(':');
  const season = s ? parseInt(s, 10) : undefined, episode = e ? parseInt(e, 10) : undefined;
  const asked = Date.now() + job.clockOffsetMs, t0 = performance.now();
  const { titleInfo, searchCtx } = await resolveTitleAndBuildSearchCtx({ type, imdbId, season, episode, animeId: null, animeResolved: null });
  const facts = titleFactsOf(titleInfo, searchCtx);
  const lengthAskedAt = Date.now();
  const episodeLength = type === 'series' && season !== undefined && episode !== undefined
    ? resolveEpisodeRuntimeFromTmdb(imdbId, season, episode).catch(() => undefined) : undefined;
  const { play, rule } = listRuleForTitle({ manifestKey: 'head-start-recording', type, imdbId, season, episode }, facts);
  // Whose answer sends the list out: the indexer of what came since the search last asked the list's rule.
  let before = new Set<string>(), firstAnswerer: string | null = null;
  const links = (found: any[]) => found.flatMap(r => (r.sources ?? [r]).map((o: any) => ({ link: o.link as string, indexer: o.indexerName as string })));
  const answer = await kaijuSearch(searchCtx, {
    holdsSure: found => {
      const now = links(found), holds = rule.holdsSure(found);
      if (holds && firstAnswerer === null) firstAnswerer = now.filter(l => !before.has(l.link)).at(-1)?.indexer ?? null;
      before = new Set(now.map(l => l.link));
      return holds;
    },
  });
  const length = episodeLength && await within(episodeLength, Math.max(0, LOOKUP_LIMIT_MS - (Date.now() - lengthAskedAt)), undefined);
  if (length) { facts.tmdbLength = length; play.length = length; }

  const { idOf, kept } = sourceIds();
  await rule.lookUp(answer.indexer);
  const first = rule.candidates(answer.indexer);
  let whole = first;
  let found = answer.indexer;
  const begin = performance.now();
  const lists: { what: 'list' | 'look' | 'whole'; at: number; candidates: RegenerationCandidate[] }[] = [{ what: 'list', at: 0, candidates: whole.map(kept) }];
  if (answer.late) {
    const given = async (what: 'look' | 'whole', releases: any[]) => {
      await rule.lookUp(releases);
      const candidates = rule.candidates(releases);
      lists.push({ what, at: Math.round(performance.now() - begin), candidates: candidates.map(kept) });
      return candidates;
    };
    let ended = false;
    const looks: Promise<unknown>[] = [];
    for (const look of answer.looks ?? []) void look.then(r => { if (r && !ended) looks.push(given('look', r)); });
    found = (await answer.late).indexer;
    ended = true;
    whole = await given('whole', found);
    await Promise.all(looks);
    lists.sort((a, b) => a.at - b.at);
  } else {
    firstAnswerer = null; // it waited for every indexer: no answer sent it out
  }
  if (gaveUp.length > 0) throw new Refused(`the app gave up waiting for a search answer of ${[...new Set(gaveUp)].join(', ')}`);

  const inFlight = Math.max(1, config.play?.candidateCount ?? 1);
  const toFetch = (depths: Record<string, number>) => copiesToFetch(first, whole, inFlight, depths, idOf, { sureFirst, sourcesOf });
  const copies = toFetch(job.depths);
  const sure = new Set(whole.filter(c => c.flow !== 'maybe').flatMap(c => sourcesOf(c).map(s => s.indexerName ?? '')).filter(n => names.includes(n)));
  if (sure.size < MIN_INDEXERS) throw new Swap(sure.size === 0 ? 'no indexer has a sure copy' : `only ${[...sure][0]} has a sure copy`);

  // ------------------------------------------------------------------ the copies, one at a time
  const raw = new Map<string, any>();
  for (const r of found) for (const o of r.sources ?? [r]) raw.set(o.link, o);
  const { filePattern } = episodeOf(play);
  // What the search says of every copy listed, fetched or not: a rule orders them all by it.
  const listed: Record<string, CopyClues> = {};
  for (const c of toFetch(Object.fromEntries(names.map(n => [n, Infinity])))) {
    const result = raw.get(c.nzbUrl), group = parseReleaseGroup(c.title);
    const posted = Date.parse(result?.attributes?.usenetdate ?? '') || Date.parse(result?.pubDate ?? '');
    const files = parseInt(result?.attributes?.files ?? '', 10);
    listed[c.id] = {
      age_days: posted ? Math.max(0, Math.floor((asked - posted) / 86_400_000)) : null, group: group === 'Unknown' ? null : group,
      files: files > 0 ? files : null, size: result?.size ?? c.candidate.size ?? null, also_on: c.alsoOn,
    };
  }
  const recorded: Record<string, unknown> = {};
  const slow: { id: string; token: string }[] = []; // `token`: its link's, as the stand-in knows it
  const noNzb: Copy[] = [];
  const answers = noteAnswers(job.standin);
  const unanswered: Refused[] = [];
  let answered = 0;
  const given = new Set<string>(); // the indexers that gave an NZB
  const notAnNzb = (c: Copy) => `${c.indexer} answered a download with something that is no NZB`;
  for (const c of shuffled(copies, job.seed)) {
    // The app's NZB cache goes by link, and each indexer's link is its own: a copy is never served from another's.
    if (getCachedNzbContent(c.nzbUrl)) throw new Error(`the NZB of ${c.id} was there before it was fetched`);
    const clues: CopyClues = { ...listed[c.id] };
    const copy = { indexer: c.indexer, title: c.title, clues };
    const g0 = performance.now();
    try {
      await walkGrab(c.nzbUrl, c.title, '', c.indexer, c.searchExitIp);
    } catch (err) {
      const fault = faultOf(err, answers.of(c.nzbUrl), LinkGoneError, isSourceFailure), reason = ownWords((err as Error).message);
      if (!fault) throw new Refused(`${c.indexer} gave no NZB: ${reason}`);
      if (fault === 'no NZB') {
        if (!job.stuck?.includes(copyName(c))) throw new Refused(notAnNzb(c), copyName(c));
        noNzb.push(c);
      }
      if (fault === 'slow') slow.push({ id: c.id, token: c.nzbUrl.split('/').at(-1)! });
      recorded[c.id] = { ...copy, grab: { ms: Math.round(performance.now() - g0), ok: false, fault: fault === 'no NZB' ? 'bad' : fault, reason }, check: null };
      continue;
    }
    given.add(c.indexer);
    const grab = { ms: Math.round(performance.now() - g0), ok: true };
    const nzb = getCachedNzbContent(c.nzbUrl) ?? '';
    clues.files_nzb = nzb.match(/<file[\s>]/g)?.length ?? null;
    const pool = new NntpConnectionPool();
    const c0 = performance.now();
    let check: HealthCheckResult;
    try {
      check = await checkSource({ nzbUrl: c.nzbUrl, title: c.title, indexerName: c.indexer, searchExitIp: c.searchExitIp, episodePattern: filePattern,
        isSeasonPack: c.candidate.isSeasonPack, episodesInSeason: play.episodesInSeason }, pool);
    } finally {
      pool.stop();
    }
    const ms = Math.round(performance.now() - c0), reason = withoutLinks(check.message);
    if (check.status === 'error') {
      // An NZB that is no XML can never be checked: the copy's own, and it would be so each time. Any other error is
      // the news server's, unless this copy alone gave one in every try so far (`stuck`).
      const unreadable = await parseStringPromise(nzb).then(() => false, () => true);
      if (!unreadable) {
        const refusal = new Refused(`the Health check of a copy gave no answer: ${reason}`, copyName(c));
        if (!job.stuck?.includes(copyName(c))) throw refusal;
        unanswered.push(refusal);
      }
    } else answered++;
    recorded[c.id] = { ...copy, grab, check: {
      ms, verdict: isHealthy(check) ? 'healthy' : check.status === 'blocked' ? 'blocked' : 'error', episode_only: check.episodeOnly === true,
      source_only: check.sourceOnly === true,
      // A maybe whose NZB's video file fits the title is sure from then on, as the hunt has it (playEntry.ts).
      sure: play.flow !== undefined && videoProof(c.candidate, check.videoName, play.flow) !== undefined, length: check.videoLength ?? null, reason,
    } };
  }
  // Only another NZB of that indexer shows that the copy is at fault, not the indexer.
  const refusing = noNzb.find(c => !given.has(c.indexer));
  if (refusing) throw new Refused(notAnNzb(refusing), copyName(refusing));
  if (unanswered.length > 0 && answered === 0) throw unanswered[0]; // no other copy was answered: the news server's, after all
  return {
    asked, slow,
    line: {
      first_answerer: firstAnswerer, download_ms, in_flight: inFlight, length: play.length ?? null,
      list_ms: Math.round(begin - t0), lists, clues: listed, copies: recorded,
    },
  };
}

async function main(root: string): Promise<void> {
  process.umask(0o077); // the app writes its settings again, and they hold the Usenet login
  const input = createInterface({ input: process.stdin });
  const job = await new Promise<Job>(resolve => { input.once('line', l => resolve(JSON.parse(l) as Job)); });
  input.on('close', () => process.exit(1)); // the parent is gone
  for (const way of ['log', 'info', 'warn', 'error', 'debug'] as const) console[way] = () => {}; // the app's log holds links
  let out: unknown;
  try {
    out = await recordTitle(root, job);
  } catch (err) {
    const why = withoutLinks((err as Error)?.message ?? String(err));
    out = err instanceof Swap ? { swap: why } : err instanceof Refused ? { refused: why, copy: err.copy } : { crash: why };
  }
  fs.writeFileSync(path.join(root, 'result.json'), JSON.stringify(out), { mode: 0o600 });
  process.exit(0);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) void main(process.argv[2]);

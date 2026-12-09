/**
 * The name lookup (#746): what TMDB and TVDB (Cinemeta when no key is set) say of an odd name, a name an ID search
 * found under a title that fits none of the title's names.
 *
 * - **another**: the name is exactly another title's main or original name (a film's year at most one off), and no
 *   service gives it for the title asked for: the Source is dropped.
 * - **asked**: a service gives the name for the title asked for: the Source is sure.
 * - **unsure**: neither, or no answer in time: it plays last, with a mark.
 */

import axios from 'axios';
import NodeCache from 'node-cache';
import { config } from '../config/index.js';
import { getTvdbToken } from '../idResolver.js';
import { oddNameQuery, type FlowTitle } from '../parsers/searchFlow.js';

/** How long a title's list waits for its odd names' answers: the owner's 2 s (2026-12-09, on #746). An answer that comes
 *  later is kept for the title's next list. */
export const TITLE_LOOKUP_CAP_MS = 2000;

/** An odd name to look up: the name before the year (a film) or the episode marker (a show), and the title asked for
 *  with the names Codename: Kaiju knows it by. */
export interface NameQuery {
  name: string;
  kind: 'movie' | 'series';
  /** A film's year as the release names it: another film counts only when its year is at most one off. */
  year?: number;
  asked: { imdbId: string; names: string[] };
}

/** What the lookup says of an odd name: whose name it is, and which service said so. */
export type NameAnswer =
  | { verdict: 'another'; other: string; service: string }
  | { verdict: 'asked'; name: string; service: string }
  | { verdict: 'unsure' };

/** The name lookup at its boundary: the real one asks the services; a test hands in a stand-in. */
export interface NameLookup {
  lookUp(query: NameQuery): Promise<NameAnswer>;
}

// --------------------------------------------------------------------------- the services

/** A title a service's search gave: its IDs, its main and original names (those another title is known by), the
 *  other names the answer gives it (aliases, translations: only ever proof for the title asked for), its years. */
interface Found { id: string; imdb?: string[]; names: string[]; also: string[]; years: number[] }

/** The title asked for as a service holds it: its ID there and every name it gives it. When the service finds the
 *  title but its record of names fails, the ID and the name the find gave: the rule still knows the title by its ID,
 *  and the title lookup's own names (`NameQuery.asked`) still keep a name of it. A failed find says nothing. */
interface AskedThere { id?: string; names: string[] }

interface Service {
  name: 'TMDB' | 'TVDB' | 'Cinemeta';
  search(kind: NameQuery['kind'], name: string): Promise<Found[]>;
  asked(kind: NameQuery['kind'], imdbId: string): Promise<AskedThere>;
}

/** How long one request may take: the services answered in 0.1 to 0.5 s in the trial, the slowest in 1.3 s. */
const REQUEST_TIMEOUT_MS = 5000;
const strings = (xs: unknown[]): string[] => xs.filter((x): x is string => typeof x === 'string' && x.trim() !== '');
const yearOf = (date: unknown): number[] => (typeof date === 'string' && /^\d{4}/.test(date) ? [Number(date.slice(0, 4))] : []);

function tmdb(key: string): Service {
  const bearer = key.length > 40 || key.startsWith('eyJ');
  const get = async (path: string, params: Record<string, string> = {}) => (await axios.get(`https://api.themoviedb.org/3/${path}`, {
    params: { ...params, ...(bearer ? {} : { api_key: key }) }, headers: bearer ? { Authorization: `Bearer ${key}` } : {}, timeout: REQUEST_TIMEOUT_MS,
  })).data;
  const seg = (kind: NameQuery['kind']) => (kind === 'movie' ? 'movie' : 'tv');
  return {
    name: 'TMDB',
    async search(kind, name) {
      const data = await get(`search/${seg(kind)}`, { query: name, include_adult: 'false' });
      return (data?.results ?? []).map((r: any): Found => ({
        id: `${seg(kind)}/${r.id}`, names: strings([r.title ?? r.name, r.original_title ?? r.original_name]), also: [],
        years: yearOf(r.release_date ?? r.first_air_date),
      }));
    },
    async asked(kind, imdbId) {
      const found = await get(`find/${imdbId}`, { external_source: 'imdb_id' });
      const hit = (kind === 'movie' ? found?.movie_results : found?.tv_results)?.[0];
      if (!hit) return { names: [] };
      const d = await get(`${seg(kind)}/${hit.id}`, { append_to_response: 'alternative_titles,translations' })
        .catch(() => ({ title: hit.title, name: hit.name })); // its record of names failed: the title's ID and name
      const alt = d?.alternative_titles?.titles ?? d?.alternative_titles?.results ?? [];
      const tr = d?.translations?.translations ?? [];
      return {
        id: `${seg(kind)}/${hit.id}`,
        names: strings([d?.title ?? d?.name, d?.original_title ?? d?.original_name, ...alt.map((a: any) => a?.title),
          ...tr.map((t: any) => t?.data?.title ?? t?.data?.name)]),
      };
    },
  };
}

function tvdb(token: () => Promise<string | null>): Service {
  const get = async (path: string, params: Record<string, string> = {}) => {
    const t = await token();
    if (!t) throw new Error('no TVDB token');
    return (await axios.get(`https://api4.thetvdb.com/v4/${path}`, { params, headers: { Authorization: `Bearer ${t}` }, timeout: REQUEST_TIMEOUT_MS })).data;
  };
  const type = (kind: NameQuery['kind']) => (kind === 'movie' ? 'movie' : 'series');
  return {
    name: 'TVDB',
    async search(kind, name) {
      const data = await get('search', { query: name, type: type(kind) });
      return (data?.data ?? []).map((r: any): Found => {
        const tr: Record<string, unknown> = r.translations ?? {};
        return {
          id: `${type(kind)}/${r.tvdb_id}`, names: strings([tr.eng, r.name]), also: strings([...(r.aliases ?? []), ...Object.values(tr)]),
          imdb: strings((r.remote_ids ?? []).map((x: any) => x?.id)).filter(x => x.startsWith('tt')), years: yearOf(r.year),
        };
      });
    },
    async asked(kind, imdbId) {
      const found = await get(`search/remoteid/${imdbId}`);
      const hit = (found?.data ?? []).map((x: any) => x?.[type(kind)]).find((x: any) => x?.id);
      if (!hit) return { names: [] };
      const d = (await get(`${kind === 'movie' ? 'movies' : 'series'}/${hit.id}/extended`, { meta: 'translations', short: 'true' })
        .catch(() => ({ data: { name: hit.name } })))?.data ?? {}; // its record of names failed: the title's ID and name
      return {
        id: `${type(kind)}/${hit.id}`,
        names: strings([d.name, ...(d.aliases ?? []).map((a: any) => a?.name ?? a), ...(d.translations?.nameTranslations ?? []).map((t: any) => t?.name)]),
      };
    },
  };
}

function cinemeta(): Service {
  const type = (kind: NameQuery['kind']) => (kind === 'movie' ? 'movie' : 'series');
  const get = async (path: string) => (await axios.get(`https://v3-cinemeta.strem.io/${path}`, { timeout: REQUEST_TIMEOUT_MS })).data;
  return {
    name: 'Cinemeta',
    async search(kind, name) {
      const data = await get(`catalog/${type(kind)}/top/search=${encodeURIComponent(name)}.json`);
      return (data?.metas ?? []).map((m: any): Found => ({
        id: m.imdb_id ?? m.id, imdb: strings([m.imdb_id ?? m.id]), names: strings([m.name]), also: [], years: yearOf(m.releaseInfo),
      }));
    },
    async asked(kind, imdbId) {
      const data = await get(`meta/${type(kind)}/${imdbId}.json`);
      return { id: imdbId, names: strings([data?.meta?.name]) };
    },
  };
}

// --------------------------------------------------------------------------- the rule

/** A name as the lookup compares it: lower-case letters and digits, accents and umlauts folded, `&` as `and`, a
 *  "(2004)" at its end left out (TVDB names a remake so). */
export function comparable(name: string): string {
  let s = name.replace(/\s*\(\d{4}\)\s*$/, '').toLowerCase();
  for (const [a, b] of [['ä', 'ae'], ['ö', 'oe'], ['ü', 'ue'], ['ß', 'ss'], ['&', 'and']]) s = s.split(a).join(b);
  return s.normalize('NFKD').replace(/[^\x00-\x7f]/g, '').replace(/[^a-z0-9]/g, '');
}

/** One service's answer: `asked` when it gives the name for the title asked for (its own names of it, or those its
 *  search answer gives the title); else `another` when the name is exactly another title's main or original name (a
 *  film's year at most one off the release's), and only when the service placed the title asked for; else `unsure`. */
function judge(query: NameQuery, service: Service['name'], found: Found[], there: AskedThere): NameAnswer {
  const name = comparable(query.name);
  const isAsked = (f: Found) => (there.id !== undefined && f.id === there.id) || !!f.imdb?.includes(query.asked.imdbId);
  const askedNames = new Set([...there.names, ...found.filter(isAsked).flatMap(f => [...f.names, ...f.also])].map(comparable));
  if (askedNames.has(name)) return { verdict: 'asked', name: query.name, service };
  // A service that did not place the title asked for (no ID of it there, no hit with its IMDb id) cannot tell it from
  // another title: its search may have found the title itself, under a name the title lookup does not know.
  if (there.id === undefined && !found.some(isAsked)) return { verdict: 'unsure' };
  const other = found.find(f => !isAsked(f) && f.names.some(n => comparable(n) === name)
    && (query.kind === 'series' || (query.year !== undefined && f.years.some(y => Math.abs(y - query.year!) <= 1))));
  if (!other) return { verdict: 'unsure' };
  const otherName = other.names.find(n => comparable(n) === name)!;
  return { verdict: 'another', other: query.kind === 'movie' && other.years[0] ? `${otherName} (${other.years[0]})` : otherName, service };
}

/** The services' answers together: `asked` when one gives the name for the title asked for, else `another` when one
 *  says it is another title's (naming every service that did), else `unsure`. A service with no answer says nothing. */
function together(answers: NameAnswer[]): NameAnswer {
  const askedBy = answers.find(a => a.verdict === 'asked');
  if (askedBy) return askedBy;
  const another = answers.filter((a): a is Extract<NameAnswer, { verdict: 'another' }> => a.verdict === 'another');
  if (another.length === 0) return { verdict: 'unsure' };
  return { ...another[0], service: another.map(a => a.service).join(' and ') };
}

/** How long the lookup waits for one service before it answers with the others': a little inside the title's cap. */
const SERVICE_WAIT_MS = TITLE_LOOKUP_CAP_MS - 200;
/** How long an answer is remembered: a day, as the title lookup's IDs. */
const REMEMBER_S = 86400;

/** The name lookup every list and hunt asks (one, so its answers are remembered across a title's lists and plays). */
export const sharedNameLookup: NameLookup = { lookUp: query => theLookup().lookUp(query) };
let services: NameLookup | undefined;
const theLookup = (): NameLookup => (services ??= serviceNameLookup());

/**
 * The real name lookup: TMDB and TVDB together, each when its key is set (`config.searchConfig`, read at each lookup);
 * Cinemeta, which needs no key, only when neither is. Each answer is remembered (a day), so a title's next list asks
 * nothing again; one that comes after the services' wait is kept for then too. A failed request is not remembered.
 */
export function serviceNameLookup(): NameLookup {
  const remembered = new NodeCache({ stdTTL: REMEMBER_S, useClones: false });
  const once = <T>(key: string, ask: () => Promise<T>): Promise<T> => {
    const hit = remembered.get<Promise<T>>(key);
    if (hit) return hit;
    const p = ask();
    remembered.set(key, p);
    p.catch(() => remembered.del(key));
    return p;
  };
  const services = (): Service[] => {
    const keys = config.searchConfig;
    const list = [...(keys?.tmdbApiKey ? [tmdb(keys.tmdbApiKey)] : []), ...(keys?.tvdbApiKey ? [tvdb(getTvdbToken)] : [])];
    return list.length > 0 ? list : [cinemeta()];
  };
  return {
    async lookUp(query) {
      const answers = await Promise.all(services().map(async (s): Promise<NameAnswer> => {
        const answer = Promise.all([
          once(`${s.name}|search|${query.kind}|${query.name.toLowerCase()}`, () => s.search(query.kind, query.name)),
          once(`${s.name}|asked|${query.kind}|${query.asked.imdbId}`, () => s.asked(query.kind, query.asked.imdbId)),
        ]).then(([found, there]) => judge(query, s.name, found, { ...there, names: [...there.names, ...query.asked.names] }));
        try {
          return await within(answer, SERVICE_WAIT_MS, { verdict: 'unsure' });
        } catch (err) {
          console.warn(`⚠️  Name lookup: ${s.name} gave no answer for "${query.name}" (${(err as Error).message})`);
          return { verdict: 'unsure' };
        }
      }));
      return together(answers);
    },
  };
}

// --------------------------------------------------------------------------- an odd name, for the list and the hunt

/** `promise`'s answer, or `fallback` when none comes within `ms`; the timer is cleared either way. */
export async function within<T>(promise: Promise<T>, ms: number, fallback: T): Promise<T> {
  let timer: NodeJS.Timeout | undefined;
  const late = new Promise<T>(resolve => { timer = setTimeout(() => resolve(fallback), ms); });
  try {
    return await Promise.race([promise, late]);
  } finally {
    clearTimeout(timer);
  }
}

/**
 * The name lookup's answer for an odd name's release under a title (its IMDb id): the name its release gives
 * (`oddNameQuery`), asked with the names the title lookup knows the title by. Unsure when the name can't be looked
 * up, the lookup fails, or (with `capMs`) no answer comes in time; a later answer is still remembered by the lookup.
 * The one way the list (listRule.ts) and the hunt (playEntry.ts, streamHandler.ts) ask it.
 */
export async function lookUpOdd(release: string, flow: FlowTitle, imdbId: string,
  { capMs, names = sharedNameLookup }: { capMs?: number; names?: NameLookup } = {}): Promise<NameAnswer> {
  const unsure: NameAnswer = { verdict: 'unsure' };
  const query = oddNameQuery(release, flow);
  if (!query || !flow.name) return unsure;
  const asked = { imdbId, names: [flow.name, ...(flow.otherNames ?? []), ...(flow.knownNames ?? [])] };
  const answer = names.lookUp({ ...query, asked }).catch(() => unsure);
  return capMs === undefined ? answer : within(answer, capMs, unsure);
}

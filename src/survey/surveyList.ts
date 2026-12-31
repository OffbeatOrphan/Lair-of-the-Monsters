/**
 * A title's list while the Survey is on: the indexers one after another (askInTurn), until the first sure Source the
 * Biome keeps. At each: the season by ID (kept, so the season's next episode costs nothing), the episode by ID, the season
 * by name, and by its air date when the show has short names; a film by ID, then by name. An anime counted straight
 * through is asked by its number in place of its season. When none has a sure one, they are asked again by the title's
 * other names, those a full search asks by: a season in one request too, a short name by the air date.
 */
import { idsOfTitle, type SearchContext } from '../addon/searchOrchestrator.js';
import type { ListRule } from '../addon/listRule.js';
import { foundBy, foundByName, idWay, idWaysOf, mergeFound, mergeReleases, ownCourWay, withNames } from '../addon/kaijuSearch.js';
import { namesAsked, spelling } from '../anime/otherNames.js';
import { config } from '../config/index.js';
import type { ExternalId } from '../idResolver.js';
import { flowTitleOf, strictMatch, withFlowTitle } from '../parsers/searchFlow.js';
import { keptFromSeasonSearch, type UsenetSearcher } from '../parsers/usenetSearcher.js';
import type { NZBSearchResult, UsenetIndexer } from '../types.js';
import { askInTurn, type SearchesAt } from './askInTurn.js';

/** The list can't be told now, as an indexer could not be asked: the player's app is to ask again later. */
export class AskAgainLater extends Error {
  constructor(readonly retryAfterS?: number) { super('Survey: an indexer could not be asked'); }
}

export interface SurveyFound { found: any[]; /** An indexer could not be asked, and nothing sure was found. */ unknown: boolean; retryAfterS?: number }

export async function surveyTitle(ctx: SearchContext, rule: Pick<ListRule, 'holdsSure'>, stop?: AbortSignal): Promise<SurveyFound> {
  const flow = flowTitleOf(ctx), releases = (found: any[]): any[] => mergeReleases(mergeFound(found));
  const got = await withFlowTitle(flow, () => withNames({ ...ctx, remembered: ctx.remembered?.way }, () => askInTurn({
    key: `${ctx.type}:${ctx.imdbId}:${ctx.season ?? ''}`,
    rounds: roundsOf(ctx, flow),
    holdsSure: found => rule.holdsSure(releases(found)),
  }, config.indexers.filter(i => i.enabled), stop)));
  return { found: releases(got.found), unknown: got.answer === 'unknown', retryAfterS: got.retryAfterS };
}

function roundsOf(ctx: SearchContext, flow: ReturnType<typeof flowTitleOf>): SearchesAt[] {
  const { type, imdbId, title, year, country, season, episode, episodesInSeason, titleYear, otherNames, animeNumbers, episodeAired } = ctx;
  const kind = type === 'movie' ? 'movie' as const : 'tv' as const;
  const others = namesAsked(otherNames, 'asked'), idOf = idsOfTitle(ctx);
  // A title no place names in Latin letters is asked by the names held for it, or by its IDs alone.
  const name = !otherNames?.nameless ? title : otherNames.nameless === 'no name' ? others[0] : undefined;
  const idAt = async (indexer: UsenetIndexer) => {
    for (const way of idWaysOf(kind, indexer.caps)) {
      if (way === 'text') continue;
      const id: ExternalId | undefined = way !== 'imdb' ? await idOf(way)
        : imdbId.startsWith('tt') ? { idParam: 'imdbid', idValue: imdbId.slice(2) } as ExternalId : undefined;
      if (id) return { way, id };
    }
    return undefined;
  };
  type Searches = Awaited<ReturnType<SearchesAt>>;
  const number = animeNumbers?.absolute, own = animeNumbers?.own;
  // Of a season's releases, those that hold the episode: its packs and files of several, and what is named as it.
  const holding = (all: NZBSearchResult[]) => {
    const several = keptFromSeasonSearch(all, season!, episode!, episodesInSeason), names = new Set(several.map(r => r.title));
    return [...several, ...all.filter(r => !names.has(r.title) && strictMatch(r.title, flow).ok)];
  };
  const byText = (s: UsenetSearcher, by: string, options: { numberingScheme: 'number'; absoluteEp: number } | { numberingScheme: 'date'; airedDate: string }, also?: string[]) =>
    s.searchTVShow(imdbId, by, season!, episode!, episodesInSeason, year, country, undefined, 'text', also, titleYear, options);
  /** One search by a name: a film's, an anime's number counted straight through, or the whole season. */
  const byName = (by: string): Searches[number] => async s =>
    type === 'movie' ? foundByName(await s.searchMovie(imdbId, by, year, country, undefined, 'text', others, titleYear), by)
      : number !== undefined ? foundByName(await byText(s, by, { numberingScheme: 'number', absoluteEp: number }, others), by, 'absolute')
        : foundByName(holding(await s.searchTVSeason(season!, { title: by, year, country, otherNames: others, titleYear })), by, 'season');
  const byDate = (by: string): Searches[number] => async s => foundByName(await byText(s, by, { numberingScheme: 'date', airedDate: episodeAired! }), by, 'date');
  const dated = type !== 'movie' && !!episodeAired;
  const shorts = otherNames?.nameless || ctx.isAnime ? [] : namesAsked(otherNames, 'short');
  if (type !== 'movie' && (season === undefined || episode === undefined)) return [];

  const first: SearchesAt = async indexer => {
    const by = await idAt(indexer), searches: Searches = [];
    const lookedUp = by && by.way !== 'imdb' ? by.id : undefined;
    if (by && type === 'movie') searches.push(async s => foundBy(await s.searchMovie(imdbId, title, year, country, lookedUp, by.way, others, titleYear), idWay(by.way)));
    if (by && type !== 'movie') {
      if (number === undefined) searches.push(async s => foundBy(holding(await s.searchTVSeason(season!, { id: by.id })), idWay(by.way)));
      searches.push(async s => foundBy(await s.searchTVShow(imdbId, title, season!, episode!, episodesInSeason, year, country, lookedUp, by.way, others, titleYear, { includePacks: false }), idWay(by.way)));
    }
    if (name) searches.push(byName(name));
    if (dated && shorts[0]) searches.push(byDate(shorts[0]));
    return searches;
  };

  // The names not asked yet, each spelling once.
  const asked = new Set([name, dated ? shorts[0] : undefined].filter(n => n !== undefined).map(spelling));
  const isNew = (n: string) => !asked.has(spelling(n)) && !!asked.add(spelling(n));
  const later: Searches = otherNames?.nameless && otherNames.nameless !== 'no name' ? [] : [
    ...others.filter(isNew).map(byName),
    ...shorts.filter(isNew).map(dated ? byDate : byName),
    // A cour's own name, in that cour's numbering.
    ...(own && type !== 'movie' ? [(async s => foundBy(await byText(s, own.name, { numberingScheme: 'number', absoluteEp: own.episode }), ownCourWay(own.name, own.from ?? 'manami'))) as Searches[number]] : []),
  ];
  return [first, async () => later];
}

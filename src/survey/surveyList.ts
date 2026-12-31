/**
 * A title's list while the Survey is on: the indexers one after another (askInTurn), until the first sure Source the
 * Biome keeps. At each: the season by ID (kept, so the season's next episode costs nothing), the episode by ID, the season
 * by name, and by its air date when the show has short names; a film by ID, then by name. An anime counted straight
 * through is asked by its number in place of its season.
 */
import { idsOfTitle, type SearchContext } from '../addon/searchOrchestrator.js';
import type { ListRule } from '../addon/listRule.js';
import { foundBy, foundByName, idWay, idWaysOf, mergeFound, mergeReleases, withNames } from '../addon/kaijuSearch.js';
import { namesAsked } from '../anime/otherNames.js';
import { config } from '../config/index.js';
import type { ExternalId } from '../idResolver.js';
import { flowTitleOf, strictMatch, withFlowTitle } from '../parsers/searchFlow.js';
import { keptFromSeasonSearch } from '../parsers/usenetSearcher.js';
import type { NZBSearchResult, UsenetIndexer } from '../types.js';
import { askInTurn, type Asked } from './askInTurn.js';

/** The list can't be told now, as an indexer could not be asked: the player's app is to ask again later. */
export class AskAgainLater extends Error {
  constructor(readonly retryAfterS?: number) { super('Survey: an indexer could not be asked'); }
}

export interface SurveyFound { found: any[]; /** An indexer could not be asked, and nothing sure was found. */ unknown: boolean; retryAfterS?: number }

export async function surveyTitle(ctx: SearchContext, rule: Pick<ListRule, 'holdsSure'>, stop?: AbortSignal): Promise<SurveyFound> {
  const flow = flowTitleOf(ctx), releases = (found: any[]): any[] => mergeReleases(mergeFound(found));
  const got = await withFlowTitle(flow, () => withNames({ ...ctx, remembered: ctx.remembered?.way }, () => askInTurn({
    key: `${ctx.type}:${ctx.imdbId}:${ctx.season ?? ''}`,
    searchesAt: searchesOf(ctx, flow),
    holdsSure: found => rule.holdsSure(releases(found)),
  }, config.indexers.filter(i => i.enabled), stop)));
  return { found: releases(got.found), unknown: got.answer === 'unknown', retryAfterS: got.retryAfterS };
}

function searchesOf(ctx: SearchContext, flow: ReturnType<typeof flowTitleOf>): Asked['searchesAt'] {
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
  return async indexer => {
    const by = await idAt(indexer), searches: Awaited<ReturnType<Asked['searchesAt']>> = [];
    const lookedUp = by && by.way !== 'imdb' ? by.id : undefined;
    if (type === 'movie') {
      if (by) searches.push(async s => foundBy(await s.searchMovie(imdbId, title, year, country, lookedUp, by.way, others, titleYear), idWay(by.way)));
      if (name) searches.push(async s => foundByName(await s.searchMovie(imdbId, name, year, country, undefined, 'text', others, titleYear), name));
      return searches;
    }
    if (season === undefined || episode === undefined) return searches;
    // Of a season's releases, those that hold the episode: its packs and files of several, and what is named as it.
    const holding = (all: NZBSearchResult[]) => {
      const several = keptFromSeasonSearch(all, season, episode, episodesInSeason), names = new Set(several.map(r => r.title));
      return [...several, ...all.filter(r => !names.has(r.title) && strictMatch(r.title, flow).ok)];
    };
    const number = animeNumbers?.absolute;
    if (by && number === undefined) searches.push(async s => foundBy(holding(await s.searchTVSeason(season, { id: by.id })), idWay(by.way)));
    if (by) searches.push(async s => foundBy(await s.searchTVShow(imdbId, title, season, episode, episodesInSeason, year, country, lookedUp, by.way, others, titleYear, { includePacks: false }), idWay(by.way)));
    if (name && number !== undefined) searches.push(async s => foundByName(await s.searchTVShow(imdbId, name, season, episode, episodesInSeason, year, country, undefined, 'text', others, titleYear, { numberingScheme: 'number', absoluteEp: number }), name, 'absolute'));
    if (name && number === undefined) searches.push(async s => foundByName(holding(await s.searchTVSeason(season, { title: name, year, country, otherNames: others, titleYear })), name, 'season'));
    const short = namesAsked(otherNames, 'short')[0];
    if (short && episodeAired && !ctx.isAnime) searches.push(async s => foundByName(await s.searchTVShow(imdbId, short, season, episode, episodesInSeason, year, country, undefined, 'text', undefined, titleYear, { numberingScheme: 'date', airedDate: episodeAired }), short, 'date'));
    return searches;
  };
}

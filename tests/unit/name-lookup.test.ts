// The name lookup's services (#746): TMDB and TVDB together, Cinemeta only when no key is set. Their replies here are
// written in each service's layout from what the name-lookup trial of 2026-12-09 recorded of the real ones (the
// owner's keys, the saved checks' odd names): names, years and IDs as the services gave them, nothing else. No real
// reply of these search requests is captured: the trial kept the fields only. Any other request is refused.
// Run: npm run test:unit
import { test, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import { configData } from '../../src/config/index.ts';
import { listRuleForTitle } from '../../src/addon/listRule.ts';
import { serviceNameLookup } from '../../src/lookups/nameLookup.ts';
import type { FlowTitle } from '../../src/parsers/searchFlow.ts';
import { captureLogs } from './capture-logs.ts';

type Reply = [number, unknown];
let replies: Record<string, Reply> = {};
const asked: string[] = [];

/** A request as the replies name it: host, path and its query (sorted, no key), `POST` before a login. */
function keyOf(cfg: InternalAxiosRequestConfig): string {
  const url = new URL(cfg.url ?? '');
  const params = new URLSearchParams([...url.searchParams, ...Object.entries(cfg.params ?? {}).map(([k, v]): [string, string] => [k, String(v)])]
    .filter(([k]) => k !== 'api_key').sort(([a], [b]) => a.localeCompare(b)));
  return `${cfg.method === 'post' ? 'POST ' : ''}${url.host}${url.pathname}${params.size ? `?${params}` : ''}`;
}

const interceptor = axios.interceptors.request.use((cfg: InternalAxiosRequestConfig) => {
  const key = keyOf(cfg);
  asked.push(key);
  const reply = replies[key];
  cfg.adapter = async () => {
    if (!reply) throw new AxiosError(`refused: no reply for ${key}`, 'ECONNREFUSED', cfg);
    if (reply[0] >= 400) throw new AxiosError(`status ${reply[0]}`, 'ERR_BAD_RESPONSE', cfg, undefined, { data: reply[1], status: reply[0], statusText: '', headers: {}, config: cfg });
    return { data: reply[1], status: reply[0], statusText: 'OK', headers: {}, config: cfg };
  };
  return cfg;
});

const saved = configData.searchConfig;
const withKeys = (keys: { tmdb?: boolean; tvdb?: boolean }) => {
  configData.searchConfig = { ...saved, tmdbApiKey: keys.tmdb ? 'test-key' : '', tvdbApiKey: keys.tvdb ? 'test-key' : '' };
};
beforeEach(() => { asked.length = 0; });
after(() => {
  axios.interceptors.request.eject(interceptor);
  configData.searchConfig = saved;
});

const TVDB_LOGIN: Record<string, Reply> = { 'POST api4.thetvdb.com/v4/login': [200, { status: 'success', data: { token: '<token>' } }] };

/** Casualty (tt0096555) and Casualty 1900s, as TMDB and TVDB gave them in the trial. */
const CASUALTY: Record<string, Reply> = {
  ...TVDB_LOGIN,
  'api.themoviedb.org/3/search/tv?include_adult=false&query=Casualty+1900s': [200, { page: 1, results: [
    { id: 19101, name: 'Casualty 1900s', original_name: 'Casualty 1900s', first_air_date: '2008' }], total_results: 1 }],
  'api.themoviedb.org/3/find/tt0096555?external_source=imdb_id': [200, { movie_results: [], tv_results: [{ id: 1021, name: 'Casualty' }] }],
  'api.themoviedb.org/3/tv/1021?append_to_response=alternative_titles%2Ctranslations': [200, {
    id: 1021, name: 'Casualty', original_name: 'Casualty', alternative_titles: { results: [{ title: 'CASUAL+Y' }] },
    translations: { translations: [{ data: { name: 'Baleseti sebészet' } }, { data: { name: 'Hospitalet i Holby' } }] } }],
  'api4.thetvdb.com/v4/search?query=Casualty+1900s&type=series': [200, { status: 'success', data: [
    { tvdb_id: '99341', name: 'Casualty 1900s', translations: { eng: 'Casualty 1900s' }, aliases: ['London Hospital'], year: '2008',
      remote_ids: [{ id: 'tt1078267', sourceName: 'IMDB' }] }] }],
  'api4.thetvdb.com/v4/search/remoteid/tt0096555': [200, { status: 'success', data: [{ series: { id: 71756, name: 'Casualty' } }] }],
  'api4.thetvdb.com/v4/series/71756/extended?meta=translations&short=true': [200, { status: 'success', data: {
    id: 71756, name: 'Casualty', aliases: [{ language: 'dan', name: 'Skadestuen i Holby' }],
    translations: { nameTranslations: [{ language: 'rus', name: 'Катастрофа' }] } } }],
};

const casualty: FlowTitle = { type: 'series', name: 'Casualty', season: 1, episode: 2 };
const casualty1900s = { title: 'Casualty.1900s.S01E02.WEBRip.x264-ION10', size: 668514675, link: 'https://indexer.test/getnzb/c1900s',
  indexerName: 'DrunkenSlug', foundBy: ['id:imdb', 'id:tmdb', 'id:tvdb', 'id:tvmaze'] };

test('the list path drops Casualty 1900s under Casualty: TMDB and TVDB both know it as another show', async () => {
  withKeys({ tmdb: true, tvdb: true });
  replies = CASUALTY;
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096555', season: 1, episode: 2 }, { flow: casualty });
  let kept: any[] = [];
  const logs = await captureLogs(async () => { await rule.lookUp([casualty1900s]); kept = rule.keeps([casualty1900s], { logged: true }); });
  assert.deepEqual(kept, []);
  assert.match(logs, /its name is another title's, "Casualty 1900s" \(TMDB and TVDB\)/);
  assert.ok(!asked.some(k => k.includes('cinemeta')), 'Cinemeta is not asked when a key is set');
});

/** Frozen II (tt4520988) and the odd name "Ii" (2019): TVDB holds a film called "II" from 2019; TMDB gives "II" as a
 *  name of Frozen II (the trial's `Ii.2019.1080p.AMZN.WEB-DL…`). */
const FROZEN: Record<string, Reply> = {
  ...TVDB_LOGIN,
  'api.themoviedb.org/3/search/movie?include_adult=false&query=Ii': [200, { page: 1, results: [], total_results: 0 }],
  'api.themoviedb.org/3/find/tt4520988?external_source=imdb_id': [200, { movie_results: [{ id: 330457, title: 'Frozen II' }], tv_results: [] }],
  'api.themoviedb.org/3/movie/330457?append_to_response=alternative_titles%2Ctranslations': [200, {
    id: 330457, title: 'Frozen II', original_title: 'Frozen II', alternative_titles: { titles: [{ title: 'Frozen 2' }] },
    translations: { translations: [{ data: { title: 'II' } }, { data: { title: 'Die Eiskönigin II' } }] } }],
  'api4.thetvdb.com/v4/search?query=Ii&type=movie': [200, { status: 'success', data: [{ tvdb_id: '310439', name: 'II', year: '2019' }] }],
  'api4.thetvdb.com/v4/search/remoteid/tt4520988': [200, { status: 'success', data: [{ movie: { id: 15062, name: 'Frozen II' } }] }],
  'api4.thetvdb.com/v4/movies/15062/extended?meta=translations&short=true': [200, { status: 'success', data: { id: 15062, name: 'Frozen II', aliases: [] } }],
};

const frozenII: FlowTitle = { type: 'movie', name: 'Frozen II', year: '2019' };
const ii = { title: 'Ii.2019.1080p.AMZN.WEB-DL.DD+2.0.H.264-playWEB', size: 4294967296, link: 'https://indexer.test/getnzb/ii',
  indexerName: 'NinjaCentral', foundBy: ['id:imdb'] };

test('a name one service gives for the title asked for is kept, though another says it is another film', async () => {
  withKeys({ tmdb: true, tvdb: true });
  replies = FROZEN;
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'movie', imdbId: 'tt4520988' }, { flow: frozenII });
  let kept: any[] = [];
  await captureLogs(async () => { await rule.lookUp([ii]); kept = rule.keeps([ii]); });
  assert.deepEqual(kept.map(r => [r.flow, r.proof]), [['sure', 'name lookup']]);
  assert.match(kept[0].flowWhy, /^TMDB gives its name, "Ii", for the title/);
});

test('with no TMDB or TVDB key only Cinemeta is asked, and a name it does not place stays unsure', async () => {
  withKeys({});
  replies = {
    'v3-cinemeta.strem.io/catalog/series/top/search=Casualty%201900s.json': [200, { metas: [{ id: 'tt1332150', imdb_id: 'tt1332150', name: 'Casualty 1909', releaseInfo: '2009' }] }],
    'v3-cinemeta.strem.io/meta/series/tt0096555.json': [200, { meta: { id: 'tt0096555', name: 'Casualty' } }],
  };
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096555', season: 1, episode: 2 }, { flow: casualty });
  let kept: any[] = [];
  await captureLogs(async () => { await rule.lookUp([casualty1900s]); kept = rule.keeps([casualty1900s]); });
  assert.deepEqual(kept.map(r => [r.flow, r.nameCheck]), [['maybe', 'unsure']]);
  assert.deepEqual([...new Set(asked.map(k => k.split('/')[0]))], ['v3-cinemeta.strem.io']);
});

test("a name in another script is the asked title's only when it is one of its names, not because both lose every letter", async () => {
  withKeys({ tmdb: true, tvdb: true });
  replies = { ...CASUALTY,
    'api.themoviedb.org/3/search/tv?include_adult=false&query=%D0%A5%D0%B8%D1%80%D1%83%D1%80%D0%B3%D0%B8': [200, { page: 1, results: [], total_results: 0 }],
    'api4.thetvdb.com/v4/search?query=%D0%A5%D0%B8%D1%80%D1%83%D1%80%D0%B3%D0%B8&type=series': [200, { status: 'success', data: [] }] };
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096555', season: 1, episode: 2 }, { flow: casualty });
  const other = { ...casualty1900s, title: 'Хирурги.S01E02.WEBRip.x264-ION10', link: 'https://indexer.test/getnzb/x' };
  let kept: any[] = [];
  await captureLogs(async () => { await rule.lookUp([other]); kept = rule.keeps([other]); });
  assert.deepEqual(kept.map(r => [r.flow, r.nameCheck]), [['maybe', 'unsure']], kept.map(r => r.flowWhy).join());
});

test("a name's answer is remembered: the title's next list asks no service again", async () => {
  withKeys({ tmdb: true, tvdb: true });
  replies = CASUALTY;
  const listOf = () => listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096555', season: 1, episode: 2 }, { flow: casualty }).rule;
  const again = { ...casualty1900s, title: 'Casualty.1900s.S01E02.720p.WEBRip.x264-ION10', link: 'https://indexer.test/getnzb/c1900s-720' };
  await captureLogs(async () => { await listOf().lookUp([casualty1900s]); });
  asked.length = 0;
  let kept: any[] = [];
  await captureLogs(async () => { const rule = listOf(); await rule.lookUp([again]); kept = rule.keeps([again]); });
  assert.deepEqual(asked, []);
  assert.deepEqual(kept, []);
});

test("a service that fails says nothing: the other's answer stands", async () => {
  withKeys({ tmdb: true, tvdb: true });
  const name = 'Casualty 1910s'; // a name no other test asked, so nothing is remembered for it
  replies = { ...CASUALTY,
    'api.themoviedb.org/3/search/tv?include_adult=false&query=Casualty+1910s': [200, { page: 1, results: [
      { id: 19101, name: 'Casualty 1910s', original_name: 'Casualty 1910s', first_air_date: '2008' }] }],
    'api4.thetvdb.com/v4/search?query=Casualty+1910s&type=series': [500, { status: 'failure' }] };
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096555', season: 1, episode: 2 }, { flow: casualty });
  const odd = { ...casualty1900s, title: `${name.replace(/ /g, '.')}.S01E02.WEBRip.x264-ION10`, link: 'https://indexer.test/getnzb/c1910s' };
  let kept: any[] = [];
  const logs = await captureLogs(async () => { await rule.lookUp([odd]); kept = rule.keeps([odd], { logged: true }); });
  assert.deepEqual(kept, []);
  assert.match(logs, /another title's, "Casualty 1910s" \(TMDB\)/);
  assert.match(logs, /TVDB gave no answer for "Casualty 1910s"/);
});

test("when a service finds the asked title but not its record of names, its answer still counts, by the title's ID", async () => {
  withKeys({ tvdb: true });
  const name = 'Casualty 1920s'; // a name and a title (tt0096556) no other test asked, so nothing is remembered for them
  replies = { ...TVDB_LOGIN,
    'api4.thetvdb.com/v4/search?query=Casualty+1920s&type=series': [200, { status: 'success', data: [
      { tvdb_id: '99342', name, translations: { eng: name }, aliases: [], year: '2010' }] }],
    'api4.thetvdb.com/v4/search/remoteid/tt0096556': [200, { status: 'success', data: [{ series: { id: 71757, name: 'Casualty' } }] }],
    'api4.thetvdb.com/v4/series/71757/extended?meta=translations&short=true': [500, { status: 'failure' }] };
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096556', season: 1, episode: 2 }, { flow: casualty });
  const odd = { ...casualty1900s, title: 'Casualty.1920s.S01E02.WEBRip.x264-ION10', link: 'https://indexer.test/getnzb/c1920s' };
  let kept: any[] = [];
  const logs = await captureLogs(async () => { await rule.lookUp([odd]); kept = rule.keeps([odd], { logged: true }); });
  assert.deepEqual(kept, [], logs);
  assert.match(logs, /another title's, "Casualty 1920s" \(TVDB\)/);
});

test("a service that cannot place the title asked for never calls a name another title's: the Source stays unsure", async () => {
  withKeys({ tmdb: true });
  // TMDB finds nothing under the asked IMDb id, and its search for the release's name finds a show of exactly that
  // name: the asked show itself, under its original name, which the title lookup did not give.
  replies = {
    'api.themoviedb.org/3/find/tt0096558?external_source=imdb_id': [200, { movie_results: [], tv_results: [] }],
    'api.themoviedb.org/3/search/tv?include_adult=false&query=Holby+Notaufnahme': [200, { page: 1, results: [
      { id: 1021, name: 'Casualty', original_name: 'Holby Notaufnahme', first_air_date: '1986' }] }],
  };
  const { rule } = listRuleForTitle({ manifestKey: 'unit-test', type: 'series', imdbId: 'tt0096558', season: 1, episode: 2 }, { flow: casualty });
  const odd = { ...casualty1900s, title: 'Holby.Notaufnahme.S01E02.German.WEBRip.x264-ION10', link: 'https://indexer.test/getnzb/holby' };
  let kept: any[] = [];
  await captureLogs(async () => { await rule.lookUp([odd]); kept = rule.keeps([odd]); });
  assert.deepEqual(kept.map(r => [r.flow, r.nameCheck]), [['maybe', 'unsure']]);
});

// What the list and Pulse Hunt make of a special (season 0): its name, length and air date come from TVDB as any other
// episode's do. Through the routes a player asks: the real server with its
// fakes on loopback (npm run build && npm run build:ui first); every title is made up.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/specials-and-tmdb-films.test.ts
import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { REPO_ROOT } from './redirect-config.ts';
import { createFakeCinemeta } from '../integration/parity/fake-cinemeta.mjs';
import { createFakeTmdb, TMDB_KEY } from '../integration/parity/fake-tmdb.mjs';
import { createFakeTvdb, TVDB_KEY } from '../integration/parity/fake-tvdb.mjs';
import { assertBytes } from '../integration/parity/bytes.mjs';
import { decodeTileEnvelope } from '../../src/play/redirectHelpers.ts';
import { createReleaseIndexer } from '../integration/ui/release-indexer.mjs';

interface Entry { name: string; title: string; url: string }

const GB = 1024 ** 3;
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-specials-films-'));
const servers: http.Server[] = [];
const listen = async (handler: http.RequestListener) => {
  const server = http.createServer(handler);
  await new Promise<void>((r) => server.listen(0, '127.0.0.1', r));
  servers.push(server);
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
};
const fixture = (name: string) => JSON.parse(fs.readFileSync(path.join(REPO_ROOT, 'tests/fixtures', name), 'utf8'));
let world: any, indexer: any, cinemeta: any, tmdb: any, tvdb: any, token: string, key: string;
const cinemetaAsked: string[] = [];

before(async () => {
  for (const [from, to] of [['dist', 'dist'], ['ui/dist', 'ui/dist'], ['tests/integration/ui', 'ui-world'], ['tests/integration/parity', 'parity'], ['package.json', 'package.json']]) {
    fs.cpSync(path.join(REPO_ROOT, from), path.join(root, to), { recursive: true });
  }
  fs.symlinkSync(path.join(REPO_ROOT, 'node_modules'), path.join(root, 'node_modules'));
  indexer = await createReleaseIndexer(listen);
  cinemeta = await createFakeCinemeta((handler: http.RequestListener) => listen((req, res) => { cinemetaAsked.push(req.url!); handler(req, res); }),
    fixture('cinemeta/movie-tt7286456.json'), fixture('cinemeta/series-tt0804503.json'));
  tmdb = await createFakeTmdb(listen, fixture('tmdb/proof-titles.json'));
  tvdb = await createFakeTvdb(listen, fixture('tvdb/proof-titles.json'));
  world = await (await import(path.join(root, 'ui-world/world.mjs'))).createUiWorld({
    root,
    config: {
      indexers: [{ name: 'Fake indexer', url: indexer.url, apiKey: 'synthetic-indexer-key', enabled: true,
        caps: { version: 2, movieSearchParams: ['q', 'imdbid', 'tmdbid'], tvSearchParams: ['q', 'imdbid', 'tmdbid'] } }],
      searchConfig: { tmdbApiKey: TMDB_KEY, tvdbApiKey: TVDB_KEY },
    },
    // The offline anime lists are nowhere here: refused at once, as on a computer without them.
    redirects: { 'https://v3-cinemeta.strem.io': cinemeta.url, ...Object.fromEntries(['raw.githubusercontent.com', 'api.github.com', 'github.com', 'graphql.anilist.co'].map((host) => [`https://${host}`, 'http://127.0.0.1:9'])) },
    env: { UI_WORLD_TMDB: tmdb.url, UI_WORLD_TVDB: tvdb.url },
  });
  world.backend.useNews(world.news);
  const user = await world.setupUser();
  token = user.token;
  key = user.manifestKey;
});
after(async () => {
  await world?.stop();
  for (const s of servers) { s.closeAllConnections(); s.close(); }
  fs.rmSync(root, { recursive: true, force: true });
});

const list = async (wanted: string, biome = key): Promise<Entry[]> => {
  const res = await fetch(`${world.base}/stremio/${biome}/stream/${wanted}.json`, { signal: AbortSignal.timeout(60_000) });
  assert.equal(res.status, 200, wanted);
  return ((await res.json()) as { streams: Entry[] }).streams;
};
/** The releases a list names, in its order, Pulse Hunt's entry aside. */
const releasesOf = (entries: Entry[]) => entries.map((e) => decodeTileEnvelope(new URL(e.url).searchParams.get('t') ?? '')?.title).filter(Boolean);
/** What plays at the end of an entry's redirects. */
const played = async (entry: Entry) => {
  let address = entry.url;
  for (let steps = 0; steps < 20; steps++) {
    const { pathname, search } = new URL(address, world.base);
    const res = await fetch(world.base + pathname + search, { redirect: 'manual', signal: AbortSignal.timeout(60_000) });
    if (res.status === 302) { address = res.headers.get('location')!; continue; }
    assert.ok(pathname.endsWith('/play/v'), `${entry.name} plays, not ${res.status} at ${pathname}`);
    return Buffer.from(await res.arrayBuffer());
  }
  throw new Error('no end to the redirects');
};
const media = (tag: string) => Buffer.from(`synthetic bytes of ${tag}, 0123456789abcdefghijklmnopqrstuvwxyz`);
let posted = 0;
/** A release the indexer can offer, its NZB playable. `when`: the searches that find it. */
const release = (title: string, { size = 2 * GB, when }: { size?: number; when?: (search: any) => boolean } = {}) => {
  const tag = `r${++posted}`;
  return { title, size, link: world.backend.addMovie(tag, title, media(tag)), media: media(tag), ...(when ? { when } : {}) };
};
/** A show Cinemeta and TVDB know, with these specials beside its regular episodes. */
const show = (id: string, name: string, specials: object[], regular = [1, 2, 3]) => {
  const episodes = regular.map((episode) => ({ season: 1, episode, aired: `2026-01-0${episode}` }));
  cinemeta.addShow(id, { name, year: '2026', episodes: [...episodes, { season: 0, episode: 1 }] });
  tvdb.addShow(id, name, [...episodes, ...specials]);
};

// --------------------------------------------------------------------------- specials

test('a special of a remade show is told by its name, as any other episode is', async () => {
  show('tt9300001', 'Twice Made Monsters', [{ season: 0, episode: 1, aired: '2026-12-25', name: 'The Frozen Lake' }]);
  tvdb.addNamesake('Twice Made Monsters', '1978');
  const own = release('Twice.Made.Monsters.S00E01.The.Frozen.Lake.1080p.WEB-DL.H.264-OWN');
  const older = release('Twice.Made.Monsters.S00E01.Behind.The.Masks.1080p.WEB-DL.H.264-OLD');
  indexer.offer([own, older]);
  assert.deepEqual(releasesOf(await list('series/tt9300001:0:1')), [own.title]);
});

test('Pulse Hunt finds a special\'s file by its air date, as any other episode\'s', async () => {
  show('tt9300002', 'Dated Monsters', [{ season: 0, episode: 1, aired: '2026-12-25' }, { season: 0, episode: 2, aired: '2026-12-26' }]);
  const title = 'Dated.Monsters.S00.1080p.WEB-DL.H.264-DAY';
  indexer.offer([{ title, size: 4 * GB, link: world.backend.addSeries('dated', title, [
    { season: 0, episode: 2, media: media('the day after'), name: 'Dated.Monsters.2026.12.26' },
    { season: 0, episode: 1, media: media('the day'), name: 'Dated.Monsters.2026.12.25' }]) }]);
  assertBytes(await played((await list('series/tt9300002:0:1'))[0]), media('the day'), 'the special of that day');
});

test('a special\'s own length counts for a Biome\'s size limit; one TVDB gives no length keeps the show\'s, never the other specials\'', async () => {
  show('tt9300003', 'Sized Monsters', [
    { season: 0, episode: 1, aired: '2026-12-25', runtime: 10 }, { season: 0, episode: 2, aired: '2026-12-26', runtime: null }]);
  const profile = await fetch(`${world.base}/api/profiles`, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Small files' }) });
  const small = ((await profile.json()) as { key: string }).key;
  const { ANY_PICKS } = await import('../integration/ui/world.mjs');
  const { GB_PER_HOUR } = await import('../../src/biome/picks.ts');
  const limit = Math.max(...GB_PER_HOUR);
  const saved = await fetch(`${world.base}/api/profiles/${small}/picks`, { method: 'PUT', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ picks: { ...ANY_PICKS, maxGbPerHour: limit } }) });
  assert.equal(saved.status, 200);
  // Half an hour's allowance: too much for 10 minutes, so it goes last, and within it for the show's own length.
  const twoOf = (episode: number) => [release(`Sized.Monsters.S00E0${episode}.1080p.WEB-DL.H.264-SMALL`), release(`Sized.Monsters.S00E0${episode}.1080p.WEB-DL.H.264-BIG`, { size: (limit / 2) * 1e9 })];
  for (const [episode, order] of [[1, ['SMALL', 'BIG']], [2, ['BIG', 'SMALL']]] as const) {
    indexer.offer(twoOf(episode));
    assert.deepEqual(releasesOf(await list(`series/tt9300003:0:${episode}`, small)), order.map((group) => `Sized.Monsters.S00E0${episode}.1080p.WEB-DL.H.264-${group}`));
  }
});

test('a special is asked by its number in season 0, never by one counted straight through, and one TVDB does not know is still searched', async () => {
  show('tt9300004', 'Counted Monsters', [{ season: 0, episode: 1, aired: '2026-12-25', absolute: 590 }]);
  indexer.offer([]);
  for (const episode of [1, 7]) {
    const from = indexer.searches.length;
    assert.deepEqual(await list(`series/tt9300004:0:${episode}`), []);
    const names = new Set(indexer.searches.slice(from).map((s: any) => s.q).filter(Boolean));
    assert.deepEqual([...names].sort(), [`Counted Monsters E0${episode}`, 'Counted Monsters S00', `Counted Monsters S00E0${episode}`]);
  }
});

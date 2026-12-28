// Screen-cap and Biome isolation across handleStream, biomeOf, recentDeliveries, and walkOns.
// Runs the real Express play route, handleStream, deviceProfiles, and stand-in Yamata Reactor.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/stream-biome-isolation.test.ts
import { after, beforeEach, mock, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import type { AddressInfo } from 'node:net';
import axios, { AxiosError, type InternalAxiosRequestConfig } from 'axios';
import express from 'express';
import { redirectConfigDir } from './redirect-config.ts';
import { standInReactor, until, type PrepareAnswer } from './stand-in-reactor.ts';
import type { BiomePicks } from '../../src/biome/picks.ts';

const redirected = redirectConfigDir('ck-stream-biome-isolation-');

const LIVING_KEY = 'living-room-key';
const BEDROOM_KEY = 'bedroom-tv-key';

const LIVING_PICKS: BiomePicks = {
  screenSharpness: '4k', screenColor: 'dv',
  languages: [['en']], foreign: 'original', dubs: false, sharpness: [['4k'], ['1080p'], ['720p']], source: [], service: [],
  color: [['dvHdr'], ['hdr'], ['sdr']], extras: [], maxGbPerHour: null, holdOn: 'sharpness',
  lastResort: { cinema: false, threeD: false, burnedIn: false, aiUpscale: false, badlyMade: false },
};

const BEDROOM_PICKS: BiomePicks = {
  screenSharpness: '720p', screenColor: 'sdr',
  languages: [['en']], foreign: 'original', dubs: false, sharpness: [['720p']], source: [], service: [],
  color: [['sdr']], extras: [], maxGbPerHour: null, holdOn: 'sharpness',
  lastResort: { cinema: false, threeD: false, burnedIn: false, aiUpscale: false, badlyMade: false },
};

const BASE_FILTERS = { sortOrder: ['quality', 'videoTag', 'size', 'visualTag', 'audioTag'], enabledPriorities: { resolution: {} } };

fs.writeFileSync(path.join(redirected.tmpDir, 'users.json'), JSON.stringify({
  jwtSecret: 'synthetic-jwt-secret',
  deviceProfiles: true,
  users: [{
    id: 'viewer-1',
    username: 'viewer',
    passwordHash: 'synthetic',
    createdAt: '2026-11-01T00:00:00.000Z',
    manifests: [
      { id: LIVING_KEY, name: 'Living Room', createdAt: '2026-11-01T00:00:00.000Z' },
      {
        id: BEDROOM_KEY,
        name: 'Bedroom',
        createdAt: '2026-11-02T00:00:00.000Z',
        filters: { ...BASE_FILTERS, picks: BEDROOM_PICKS },
      },
    ],
  }],
}));

const { createKaijuBackend, setKaijuBackendForTests } = await import('../../src/backends/index.ts');
const { config, configData } = await import('../../src/config/index.ts');
const { saveProfilePicks } = await import('../../src/config/deviceProfiles.ts');
const { streamsFor, clearSearchCache } = await import('../../src/addon/index.ts');
const { requestContext } = await import('../../src/requestContext.ts');
const { handleStream, clearProfileStreamState } = await import('../../src/play/streamHandler.ts');
const { createPlayStreamRoutes } = await import('../../src/routes/play.ts');
const { biomeOf } = await import('../../src/play/biomeHunt.ts');
const { makePlayContext } = await import('../../src/play/playContext.ts');
const { clearRegenerationGroups, createRegenerationGroup } = await import('../../src/play/regeneration.ts');
const { decodeTileEnvelope, encodeTileEnvelope } = await import('../../src/play/redirectHelpers.ts');
const { linkRefsOf } = await import('../../src/play/streamLinks.ts');

const GB = 1_000_000_000;
const servers: http.Server[] = [];
const listen = async (handler: http.RequestListener): Promise<string> => {
  const server = http.createServer(handler);
  servers.push(server);
  await new Promise<void>(done => server.listen(0, '127.0.0.1', done));
  return `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
};

const reactorSays = new Map<string, PrepareAnswer>();
const BUSY: PrepareAnswer = { status: 503, body: { error: 'busy', isBadSource: false, sourceOnly: false, episodeOnly: false, reason: 'busy' } };
const reactor = await standInReactor(asked => reactorSays.get(asked.release.title) ?? {});
setKaijuBackendForTests(createKaijuBackend({ socketPath: reactor.socketPath, getProviders: () => [] }));
const triedSince = (from: number): string[] => reactor.prepares.slice(from).map(p => p.release.title).filter((t, i, all) => t !== all[i - 1]);

const films = new Map<string, { name: string; year: string }>();
const interceptor = axios.interceptors.request.use((cfg: InternalAxiosRequestConfig) => {
  const url = new URL(cfg.url ?? '');
  if (url.hostname === '127.0.0.1') return cfg;
  const id = /tt\d+/.exec(url.pathname)?.[0] ?? `tt${/\/3\/movie\/(\d+)$/.exec(url.pathname)?.[1]}`;
  const film = films.get(id);
  const data = !film ? undefined
    : url.host === 'v3-cinemeta.strem.io' ? { meta: { id, imdb_id: id, type: 'movie', name: film.name, year: film.year, releaseInfo: film.year } }
    : url.pathname.startsWith('/3/find/') ? { movie_results: [{ id: Number(id.slice(2)), title: film.name, original_title: film.name, original_language: 'en', release_date: `${film.year}-06-01`, genre_ids: [18] }], tv_results: [] }
    : url.pathname.startsWith('/3/movie/') ? { id: Number(id.slice(2)), title: film.name, release_date: `${film.year}-06-01`, runtime: 120, release_dates: { results: [] }, alternative_titles: { titles: [] } }
    : undefined;
  cfg.adapter = async () => {
    if (!data) throw new AxiosError(`no stand-in for ${cfg.url}`, 'ECONNREFUSED', cfg);
    return { data, status: 200, statusText: 'OK', headers: {}, config: cfg };
  };
  return cfg;
});

interface Offered { title: string; size: number }
async function makeIndexer(name: string, offered: Offered[]) {
  const base = await listen((req, res) => {
    const url = new URL(req.url ?? '/', 'http://indexer');
    if (url.pathname.startsWith('/nzb/')) {
      const title = decodeURIComponent(url.pathname.slice('/nzb/'.length, -'.nzb'.length));
      res.end(`<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><file poster="p" date="1" subject="&quot;a.mkv&quot; yEnc (1/1)"><groups><group>g</group></groups><segments><segment bytes="100" number="1">${name}-${title}@x</segment></segments></file></nzb>`);
      return;
    }
    const items = offered.map(r => `<item><title>${r.title}</title><guid>${name}-${r.title}</guid><link>${base}/nzb/${encodeURIComponent(r.title)}.nzb</link>`
      + `<pubDate>Mon, 01 Jan 2024 00:00:00 +0000</pubDate><newznab:attr name="size" value="${r.size * GB}"/></item>`).join('');
    res.writeHead(200, { 'Content-Type': 'text/xml;charset=UTF-8' });
    res.end(`<?xml version="1.0"?><rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel><newznab:response offset="0" total="${offered.length}"/>${items}</channel></rss>`);
  });
  return { base, entry: { name, url: `${base}/api`, apiKey: 'k', enabled: true, caps: { version: 2, movieSearchParams: ['q'], tvSearchParams: ['q'] } } };
}

const app = express();
app.use('/stremio/:manifestKey/play', createPlayStreamRoutes({ config, handleStream }));
const base = await listen(app);

const saved = { ...configData }, playDefaults = { ...config.play! };
beforeEach(() => {
  clearSearchCache();
  clearRegenerationGroups();
  reactorSays.clear();
  Object.assign(configData, {
    searchConfig: { tmdbApiKey: 'test-tmdb-key' },
    play: { ...playDefaults, whenToResolve: 'on-tile-selection' },
    devDiagnostics: false,
    filters: { ...BASE_FILTERS, picks: LIVING_PICKS },
  });
  saveProfilePicks('viewer-1', LIVING_KEY, LIVING_PICKS);
  saveProfilePicks('viewer-1', BEDROOM_KEY, BEDROOM_PICKS);
});

after(() => {
  axios.interceptors.request.eject(interceptor);
  setKaijuBackendForTests(null);
  reactor.close();
  for (const s of servers) { s.closeAllConnections(); s.close(); }
  Object.assign(configData, saved);
  redirected.restore();
});

type Entry = { url: string; title: string };
const listFor = async (manifestKey: string, filmId: string): Promise<Entry[]> =>
  (await requestContext.run({ baseUrl: base, pathPrefix: '/stremio', manifestKey }, () => streamsFor('movie', filmId))).streams as Entry[];
const envelopeOf = (entry: Entry) => decodeTileEnvelope(new URL(entry.url).searchParams.get('t')!)!;
const entryOf = (entries: Entry[], title: string): Entry => entries.slice(1).find(e => envelopeOf(e).title === title)!;
const press = async (url: string): Promise<URL> => {
  const res = await fetch(url, { redirect: 'manual', signal: AbortSignal.timeout(10_000) });
  assert.equal(res.status, 302, `expected 302 redirect, got ${res.status}`);
  return new URL(res.headers.get('location')!);
};
const videoOf = (to: URL): string | undefined => {
  assert.match(to.pathname, /\/play\/v$/, 'expected redirect to /play/v');
  return reactor.prepares.find(p => to.searchParams.get('path')!.includes(p.key.slice(0, 12)))?.release.title;
};
const film = (id: string, name: string) => {
  films.set(id, { name, year: '2024' });
  return (tags: string) => `${name} 2024 ${tags}`.replace(/[ .]+/g, '.');
};

test('M-1: restricted Biome route enforces its own screen cap across omitted sk/fbg, cross-profile sk, cross-profile fbg, and cross-profile play-entry', async () => {
  const r = film('tt9200001', 'Night Beacon');
  const uhdDv = r('2160p.WEB-DL.DV.HDR10.H.265-UHD1');
  const idx = await makeIndexer('Main', [{ title: uhdDv, size: 22 }]);
  configData.indexers = [idx.entry] as never;

  const livingEntries = await listFor(LIVING_KEY, 'tt9200001');
  const playEntryEnv = envelopeOf(livingEntries[0]);
  const tileEnv = envelopeOf(entryOf(livingEntries, uhdDv));
  assert.ok(tileEnv.ref, 'tile carries a ref');
  assert.ok(tileEnv.fbg, 'tile carries living-room fbg');
  assert.ok(typeof playEntryEnv.sk === 'string' && playEntryEnv.sk.startsWith(`${LIVING_KEY}:`), 'play-entry carries living-room sk');

  const variants: { name: string; path: string; payload: Record<string, unknown>; expectedStatus: number }[] = [
    { name: 'omitted sk and fbg', path: 'Night.Beacon.mkv', payload: { ref: tileEnv.ref, ty: 'movie' }, expectedStatus: 200 },
    { name: 'cross-profile sk', path: 'Night.Beacon.mkv', payload: { ref: tileEnv.ref, sk: playEntryEnv.sk, ty: 'movie' }, expectedStatus: 200 },
    { name: 'cross-profile fbg', path: 'Night.Beacon.mkv', payload: { ref: tileEnv.ref, fbg: tileEnv.fbg, ty: 'movie' }, expectedStatus: 200 },
    { name: 'cross-profile play-entry', path: 'play-entry', payload: { sk: playEntryEnv.sk, fbg: playEntryEnv.fbg }, expectedStatus: 400 },
  ];

  for (const v of variants) {
    const from = reactor.prepares.length;
    const t = encodeTileEnvelope(v.payload as never);
    const res = await fetch(`${base}/stremio/${BEDROOM_KEY}/play/stream/${v.path}?t=${t}`, {
      redirect: 'manual',
      signal: AbortSignal.timeout(10_000),
    });
    assert.equal(res.status, v.expectedStatus, `${v.name}: unexpected HTTP status`);
    if (v.expectedStatus === 200) {
      assert.equal(res.headers.get('content-type'), 'video/mp4', `${v.name}: expected failure video`);
    }
    await res.body?.cancel();
    assert.deepEqual(triedSince(from), [], `${v.name}: restricted Biome must never grab a 4K DV copy`);
  }
});

test('M-1: title without imdbId (empty sessionKey) stays bound to its route Biome before and after group expiry', async () => {
  const play = makePlayContext({ manifestKey: BEDROOM_KEY, type: 'movie' });
  assert.equal(play.sessionKey, '');
  assert.equal(biomeOf(play)?.picks.screenSharpness, '720p');
  assert.equal(biomeOf(play)?.picks.screenColor, 'sdr');

  const title = 'No.Imdb.Film.2024.2160p.WEB-DL.DV.HDR10.H.265-NOID';
  const idx = await makeIndexer('Main', [{ title, size: 22 }]);
  const cand = { nzbUrl: `${idx.base}/nzb/${encodeURIComponent(title)}.nzb`, title, indexerName: 'Main', size: 22 * GB };
  const [ref] = linkRefsOf([cand]);
  createRegenerationGroup('no-imdb-group', [cand], play);

  // Live group with empty sessionKey on bedroom-key route must block 4K DV.
  let from = reactor.prepares.length;
  const t = encodeTileEnvelope({ ref, fbg: 'no-imdb-group', ty: 'movie' });
  let res = await fetch(`${base}/stremio/${BEDROOM_KEY}/play/stream/NoImdb.mkv?t=${t}`, {
    redirect: 'manual',
    signal: AbortSignal.timeout(10_000),
  });
  assert.equal(res.status, 200);
  assert.equal(res.headers.get('content-type'), 'video/mp4');
  await res.body?.cancel();
  assert.deepEqual(triedSince(from), [], 'live empty-sessionKey group must stay bound to Bedroom Biome');

  // After group expires, the same tile on bedroom-key route must still block 4K DV.
  clearRegenerationGroups();
  from = reactor.prepares.length;
  res = await fetch(`${base}/stremio/${BEDROOM_KEY}/play/stream/NoImdb.mkv?t=${t}`, {
    redirect: 'manual',
    signal: AbortSignal.timeout(10_000),
  });
  assert.equal(res.status, 200);
  assert.equal(res.headers.get('content-type'), 'video/mp4');
  await res.body?.cancel();
  assert.deepEqual(triedSince(from), [], 'expired group must still resolve Bedroom Biome via routeKey');
});

test('M-2: recentDeliveries isolates Biomes and re-checks screen cap after lowering picks', async () => {
  const r = film('tt9200002', 'Harbor Drift');
  const uhdDv = r('2160p.WEB-DL.DV.HDR10.H.265-UHD2');
  const hdSdr = r('720p.WEB-DL.H.264-SDR2');
  const idx = await makeIndexer('Main', [{ title: uhdDv, size: 22 }, { title: hdSdr, size: 3 }]);
  configData.indexers = [idx.entry] as never;

  const livingEntries = await listFor(LIVING_KEY, 'tt9200002');
  const bedroomEntries = await listFor(BEDROOM_KEY, 'tt9200002');

  // Living Room clicks 720p SDR while it is BUSY -> Regeneration walks to 4K DV and populates recentDeliveries under the 720p tile.
  reactorSays.set(hdSdr, BUSY);
  assert.equal(videoOf(await press(entryOf(livingEntries, hdSdr).url)), uhdDv);

  // Now 720p SDR becomes healthy. Bedroom clicks its 720p SDR tile within the 10-minute dedup window:
  // it must NEVER receive Living Room's cached 4K DV delivery.
  reactorSays.delete(hdSdr);
  assert.equal(videoOf(await press(entryOf(bedroomEntries, hdSdr).url)), hdSdr, 'Bedroom must not receive Living Room cached 4K DV');

  // Same-profile cap lowering without clearing caches explicitly: Living Room lowers screen cap to 720p/sdr.
  // Clicking the 720p SDR tile on Living Room must re-check inHuntOrder(play, [cached.played]) and NOT serve cached 4K DV.
  saveProfilePicks('viewer-1', LIVING_KEY, BEDROOM_PICKS);
  assert.equal(videoOf(await press(entryOf(livingEntries, hdSdr).url)), hdSdr, 'Lowered Living Room cap must not serve cached 4K DV');
});

test('M-2: clearProfileStreamState evicts only the target Biome dedup entries', async () => {
  const r = film('tt9200004', 'Coral Line');
  const uhdDv = r('2160p.WEB-DL.DV.HDR10.H.265-UHD4');
  const hdA = r('720p.WEB-DL.H.264-SDRA');
  const hdB = r('720p.WEB-DL.H.264-SDRB');
  const idx = await makeIndexer('Main', [{ title: uhdDv, size: 22 }, { title: hdA, size: 3 }, { title: hdB, size: 2 }]);
  configData.indexers = [idx.entry] as never;

  const livingEntries = await listFor(LIVING_KEY, 'tt9200004');
  const bedroomEntries = await listFor(BEDROOM_KEY, 'tt9200004');

  // Populate dedup entries for both Biomes via Regeneration walk past BUSY hdB (last in both lists, so it wraps to top).
  reactorSays.set(hdB, BUSY);
  assert.equal(videoOf(await press(entryOf(livingEntries, hdB).url)), uhdDv);
  assert.equal(videoOf(await press(entryOf(bedroomEntries, hdB).url)), hdA);

  // Make hdB healthy; both Biomes still hit their cached Regeneration delivery before eviction.
  reactorSays.delete(hdB);
  assert.equal(videoOf(await press(entryOf(livingEntries, hdB).url)), uhdDv, 'Living Room hits dedup before clear');
  assert.equal(videoOf(await press(entryOf(bedroomEntries, hdB).url)), hdA, 'Bedroom hits dedup before clear');

  // Evict Living Room only: Living Room now resolves healthy hdB, while Bedroom keeps its cached delivery.
  clearProfileStreamState(LIVING_KEY);
  assert.equal(videoOf(await press(entryOf(bedroomEntries, hdB).url)), hdA, 'Bedroom dedup entry survives Living Room clear');
  assert.equal(videoOf(await press(entryOf(livingEntries, hdB).url)), hdB, 'Living Room dedup entry was evicted');
});

test('M-2: walkOns reached candidates are filtered through current Biome rules after a mid-redirect screen-cap drop', async () => {
  const r = film('tt9200003', 'Tidal Signal');
  const uhd = r('2160p.WEB-DL.DV.HDR10.H.265-UHD3');
  const fhd = r('1080p.WEB-DL.HDR10.H.265-FHD3');
  const hdSdr = r('720p.WEB-DL.H.264-SDR3');
  const idx = await makeIndexer('Main', [{ title: uhd, size: 22 }, { title: fhd, size: 10 }, { title: hdSdr, size: 3 }]);
  configData.indexers = [idx.entry] as never;

  const livingEntries = await listFor(LIVING_KEY, 'tt9200003');
  // First source (4K) stalls so first-source switch leaves it warming; 1080p also stalls until keep-alive self-redirects at ci=1.
  reactorSays.set(uhd, 'never').set(fhd, 'never');

  mock.timers.enable({ apis: ['setTimeout'] });
  let redirectUrl: URL;
  try {
    const from = reactor.prepares.length;
    const pressed = press(entryOf(livingEntries, uhd).url);
    await until(() => triedSince(from).includes(uhd), '4K started');
    mock.timers.tick(25_000); // first-source switch moves from 4K to 1080p
    await until(() => triedSince(from).includes(fhd), '1080p started');
    mock.timers.tick(55_000); // keep-alive time up -> self-redirect with ci=1 and walkOns.reached=[uhd]
    redirectUrl = await pressed;
    assert.match(redirectUrl.pathname, /\/play\/stream\//, 'expected self-redirect');
  } finally {
    mock.timers.reset();
  }

  // Lower Living Room's screen cap to 720p/sdr before the player follows the self-redirect.
  // Mark 720p SDR busy so the resumed walk exhausts later candidates and enters goBack() on candidates[0] (reached[0]).
  // If walkOns.reached or goBack() still retains the newly-blocked 4K copy, it will serve 4K instead of the failure video!
  saveProfilePicks('viewer-1', LIVING_KEY, BEDROOM_PICKS);
  reactorSays.set(fhd, BUSY).set(hdSdr, BUSY);

  const res = await fetch(redirectUrl.href, { redirect: 'manual', signal: AbortSignal.timeout(10_000) });
  assert.equal(res.status, 200, 'resumed walk must serve failure video, never goBack() to newly-blocked 4K from walkOns.reached');
  assert.equal(res.headers.get('content-type'), 'video/mp4');
  await res.body?.cancel();
});

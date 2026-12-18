// Device profiles through the real server: each install link's own list. The real Codename: Kaiju
// server (ui-world/world.mjs) with its fakes on loopback, plus a Newznab indexer offering one film in 4K, 1080p and 720p
// and a fake Cinemeta naming it. A Player is a plain HTTP client asking the stream list through a profile's link and
// pressing its entries, as Stremio does:
//  - the default profile ("King of the Kaiju") keeps today's settings, 4K first; a profile made through the settings API starts
//    from Codename: Kaiju's defaults with its own link, and one with 4K hidden gets no 4K, from the same search;
//  - Pulse Hunt through that profile's link plays a 1080p Source; a clicked entry that fails hunts on down that
//    profile's list only;
//  - a profile added with no name gets a kaiju name from the list that no other profile has, the page can ask for one
//    first, and past the 25 a sequel of one, never a number;
//  - today's link, unchanged, is the default profile "King of the Kaiju" after the upgrade, on the old routes without
//    /stremio/ too.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import { createUiWorld, UI_WORLD_BOUNDARIES } from './ui-world/world.mjs';
import { createFakeCinemeta } from './parity/fake-cinemeta.mjs';
import { createReleaseIndexer } from './ui-world/release-indexer.mjs';
import { assertBytes } from './parity/bytes.mjs';

const root = process.env.A4_APP_ROOT, output = process.env.INTEGRATION_RESULTS;
assert.ok(root && output && fs.existsSync(root + '/../app-import.started'));
assert.match(root, /codename-kaiju-a4-[^/]+\/positive\/work$/);
assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
const report = {
  id: 'INT-DEVICE-PROFILES-001',
  boundaries: [...UI_WORLD_BOUNDARIES.slice(0, 2), 'A fake Newznab indexer offering one film in 4K, 1080p and 720p, and a fake Cinemeta naming it',
    'A Player: plain HTTP requests to a profile\'s install link'],
  results: [],
};

let failed = false;
const step = async (id, fn) => {
  const started = Date.now();
  if (failed) return report.results.push({ id, status: 'skipped', reason: 'an earlier step failed; the steps build on each other' });
  try {
    await fn();
    report.results.push({ id, status: 'pass', ms: Date.now() - started });
  } catch (e) {
    failed = true;
    report.results.push({ id, status: 'fail', error: String(e?.stack || e).slice(0, 3000) });
  }
};

const servers = [];
const listen = async (handler) => {
  const s = http.createServer(handler);
  await new Promise((r) => s.listen(0, '127.0.0.1', r));
  servers.push(s);
  return 'http://127.0.0.1:' + s.address().port;
};

const FILM = 'tt6718170';
const GB = 1024 ** 3;
const NAME = 'The.Super.Mario.Bros.Movie.2023';
// The film's Sources, by tag. Sizes go down the list, so each resolution's biggest comes first within it.
const SOURCES = [
  { tag: 'dpuhd', title: `${NAME}.2160p.UHD.BluRay.x265-DPUHD`, size: 30 * GB },
  { tag: 'dpfhdone', title: `${NAME}.1080p.BluRay.x264-DPFHDONE`, size: 12 * GB },
  { tag: 'dpfhdtwo', title: `${NAME}.1080p.WEB-DL.x264-DPFHDTWO`, size: 6 * GB },
  { tag: 'dphd', title: `${NAME}.720p.WEB-DL.x264-DPHD`, size: 2 * GB },
];
/** Codename: Kaiju's own defaults for the three Results settings: every resolution shown, resolution first, no limit. */
const DEFAULTS = { sortOrder: ['quality', 'videoTag', 'size', 'visualTag', 'audioTag'], enabledPriorities: { resolution: {} } };
/** Mom's TV: 4K and 1440p left out, so 1080p is on top. */
const TV = { sortOrder: DEFAULTS.sortOrder, enabledPriorities: { resolution: { '4k': false, '1440p': false } } };

/** The 25 kaiju names a profile added with no name is given, in the owner's order. */
const KAIJU_NAMES = ['Shimagon', 'Funagon', 'Kirigon', 'Buchira', 'Hoshira', 'Inkora', 'Kemora', 'Yamirax', 'Kurerax',
  'Sunarax', 'Terulon', 'Nemulon', 'Utalon', 'Sawagar', 'Numagar', 'Tokagar', 'Akadax', 'Hebidax', 'Mizudax', 'Gorotor',
  'Mushitor', 'Hanetor', 'Kazemos', 'Otomos', 'Soramos'];

/** A list entry's Source, by the tile envelope its link carries (the Play entry has none). */
const sourceOf = (stream) => {
  const t = new URL(stream.url).searchParams.get('t');
  return JSON.parse(Buffer.from(t, 'base64url').toString()).title;
};
const tagOf = (title) => SOURCES.find((s) => s.title === title)?.tag;

let world;
try {
  const indexer = await createReleaseIndexer(listen);
  const cinemeta = await createFakeCinemeta(listen, JSON.parse(fs.readFileSync(`${root}/fixtures/cinemeta/movie-tt7286456.json`, 'utf8')));
  cinemeta.add(FILM, { name: 'The Super Mario Bros. Movie', year: '2023' });
  world = await createUiWorld({
    root,
    config: {
      indexers: [{ name: 'Release indexer', url: indexer.url, apiKey: 'synthetic-indexer-key', enabled: true,
        caps: { version: 2, movieSearchParams: ['q', 'imdbid'], tvSearchParams: ['q', 'imdbid'] } }],
      filters: DEFAULTS,
    },
    redirects: { 'https://v3-cinemeta.strem.io': cinemeta.url },
  });
  const { base, backend, news } = world;
  backend.useNews(news);
  // Every Source plays (its articles are all on the fake news server, AltMount takes it), so the list alone decides.
  const media = (tag) => Buffer.from(`synthetic device-profile bytes ${tag}`);
  const offered = SOURCES.map((s) => ({ ...s, link: backend.addMovie(s.tag, s.title, media(s.tag)) }));
  indexer.offer(offered);

  const user = await world.setupUser();
  const api = async (path, init = {}) => {
    const r = await fetch(base + path, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${user.token}` } });
    return { status: r.status, json: await r.json().catch(() => null) };
  };
  /** The stream list a Player gets through a link (`prefix` '/stremio' or '' for the old routes). */
  const list = async (key, prefix = '/stremio') => {
    const r = await fetch(`${base}${prefix}/${key}/stream/movie/${FILM}.json`);
    assert.equal(r.status, 200, `the list through ${prefix}/${key}`);
    return (await r.json()).streams;
  };
  /** The list's entries, by Source tag, top first (the Play entry left out). */
  const tagsOf = (streams) => streams.slice(1).map((s) => tagOf(sourceOf(s)));

  let tv;
  await step('a new profile starts from Codename: Kaiju\'s defaults with its own link; with 4K hidden its list has no 4K and 1080p on top, the default\'s 4K first, from the same search', async () => {
    const made = await api('/api/profiles', { method: 'POST', body: JSON.stringify({ name: 'Mom\'s TV' }) });
    assert.equal(made.status, 200, JSON.stringify(made.json));
    tv = made.json;
    assert.equal(tv.name, 'Mom\'s TV');
    assert.equal(tv.default, false);
    assert.deepEqual(tv.filters, DEFAULTS, 'a new profile starts from the defaults');
    assert.notEqual(tv.key, user.manifestKey, 'its own link');
    const saved = await api(`/api/profiles/${tv.key}`, { method: 'PUT', body: JSON.stringify({ filters: TV }) });
    assert.equal(saved.status, 200, JSON.stringify(saved.json));
    assert.deepEqual(saved.json.filters, TV);

    const tvList = tagsOf(await list(tv.key));
    assert.deepEqual(tvList, ['dpfhdone', 'dpfhdtwo', 'dphd'], 'no 4K, 1080p on top');
    const searched = indexer.searches.length;
    const laptopList = tagsOf(await list(user.manifestKey));
    assert.deepEqual(laptopList, ['dpuhd', 'dpfhdone', 'dpfhdtwo', 'dphd'], 'the default link: 4K first');
    assert.equal(indexer.searches.length, searched, 'the default link\'s list came from the same search (its cache)');

    const profiles = (await api('/api/profiles')).json;
    assert.deepEqual(profiles.map((p) => [p.name, p.default]), [['King of the Kaiju', true], ['Mom\'s TV', false]], 'a fresh setup\'s default');
    for (const p of profiles) assert.ok(Date.parse(p.createdAt) > Date.now() - 3600e3, `${p.name}'s creation time: ${p.createdAt}`);
    assert.deepEqual(profiles[0].filters, DEFAULTS, 'the default keeps today\'s settings');
  });

  /** Press an entry as a Player does, and read the video it gets. */
  const press = async (stream) => {
    const r = await fetch(stream.url);
    assert.equal(r.status, 200, 'the press answers with a video');
    return Buffer.from(await r.arrayBuffer());
  };

  await step('Pulse Hunt through the TV profile\'s link plays a 1080p Source', async () => {
    const streams = await list(tv.key);
    assert.match(streams[0].url, new RegExp(`/stremio/${tv.key}/play/stream/`), 'the Play entry, through the TV\'s link');
    assertBytes(await press(streams[0]), media('dpfhdone'), 'Pulse Hunt played the TV list\'s top Source, 1080p');
  });

  await step('a clicked entry that fails hunts on down that profile\'s list only, never into 4K', async () => {
    // A 720p Source whose articles are missing, last on the TV's list: its hunt walks on from it, round to the list's
    // top, which on the TV is 1080p (on the default it would be 4K). The Head start is off, so nothing checks it first.
    const gone = { tag: 'dpgone', title: `${NAME}.720p.WEB-DL.x264-DPGONE`, size: 1 * GB };
    SOURCES.push(gone);
    indexer.offer([...offered, { ...gone, link: backend.addMovie(gone.tag, gone.title, media(gone.tag), { dead: true }) }]);
    assert.equal((await api('/api/settings', { method: 'PUT', body: JSON.stringify({ play: { whenToResolve: 'on-tile-selection' } }) })).status, 200);
    assert.equal((await api('/api/status/clear-cache', { method: 'POST' })).status, 200);
    const streams = await list(tv.key);
    assert.deepEqual(tagsOf(streams), ['dpfhdone', 'dpfhdtwo', 'dphd', 'dpgone']);
    assertBytes(await press(streams.at(-1)), media('dpfhdone'), 'the failed entry\'s hunt went on to the TV list\'s top, 1080p');
  });

  await step('a profile added with no name gets a kaiju name no other profile has, offered first if the page asks; past the 25, a sequel of one', async () => {
    const offered = await api('/api/profiles/new-name');
    assert.equal(offered.status, 200, JSON.stringify(offered.json));
    assert.ok(KAIJU_NAMES.includes(offered.json.name), `offered ${offered.json.name}`);
    // A profile some name of the list already has, typed in another case: never given again.
    assert.equal((await api('/api/profiles', { method: 'POST', body: JSON.stringify({ name: 'otomos' }) })).status, 200);
    const given = [];
    for (let i = 0; i < 24; i++) {
      const made = await api('/api/profiles', { method: 'POST', body: JSON.stringify(i % 2 ? {} : { name: '  ' }) });
      assert.equal(made.status, 200, JSON.stringify(made.json));
      given.push(made.json.name);
    }
    assert.deepEqual([...given].sort(), KAIJU_NAMES.filter((n) => n !== 'Otomos').sort(), 'each of the other 24 once');
    const sequel = (await api('/api/profiles/new-name')).json.name;
    assert.match(sequel, /^[A-Za-z ]+ of [A-Z][a-z]+$/, `past the 25: ${sequel}`);
    const made = (await api('/api/profiles', { method: 'POST', body: JSON.stringify({}) })).json;
    assert.match(made.name, /^[A-Za-z ]+ of [A-Z][a-z]+$/);
    const names = (await api('/api/profiles')).json.map((p) => p.name.toLowerCase());
    assert.equal(names.length, 28);
    assert.equal(new Set(names).size, 28, 'no two the same');
  });

  // The upgrade: a Codename: Kaiju of before Device profiles, its one install link already installed, with its own
  // Results settings (720p hidden, one entry per resolution) and no sign-in. Started again over its config folder.
  await world.stop();
  failed = false;
  const OLD_KEY = 'synthetic-installed-link-key';
  const OLD_SETTINGS = { sortOrder: ['size', 'quality', 'videoTag', 'visualTag', 'audioTag'], enabledPriorities: { resolution: { '720p': false } }, maxStreamsPerResolution: 1 };
  fs.rmSync(root + '/config', { recursive: true, force: true });
  fs.mkdirSync(root + '/config', { recursive: true });
  fs.writeFileSync(root + '/config/users.json', JSON.stringify({ jwtSecret: 'synthetic-jwt-secret', signIn: false,
    users: [{ id: 'synthetic-user', username: '', passwordHash: '', createdAt: '2026-11-01T00:00:00.000Z',
      manifests: [{ id: OLD_KEY, name: 'Default', createdAt: '2026-11-01T00:00:00.000Z' }] }] }));
  world = await createUiWorld({
    root,
    config: {
      indexers: [{ name: 'Release indexer', url: indexer.url, apiKey: 'synthetic-indexer-key', enabled: true,
        caps: { version: 2, movieSearchParams: ['q', 'imdbid'], tvSearchParams: ['q', 'imdbid'] } }],
      filters: OLD_SETTINGS,
      // The address its player last reached it at, kept before Device profiles for the whole app.
      playerAddress: 'http://192.168.1.20:1337',
    },
    redirects: { 'https://v3-cinemeta.strem.io': cinemeta.url },
  });
  world.backend.useNews(world.news);
  indexer.offer(SOURCES.slice(0, 4).map((s) => ({ ...s, link: world.backend.addMovie(s.tag, s.title, media(s.tag)) })));
  const upgraded = world.base;

  await step('after the upgrade, today\'s link, unchanged, is the default profile "King of the Kaiju" with today\'s settings kept, on the old routes without /stremio/ too', async () => {
    const profiles = await (await fetch(upgraded + '/api/profiles')).json();
    assert.deepEqual(profiles.map((p) => [p.key, p.name, p.default, p.filters]), [[OLD_KEY, 'King of the Kaiju', true, OLD_SETTINGS]]);
    for (const prefix of ['/stremio', '']) {
      const r = await fetch(`${upgraded}${prefix}/${OLD_KEY}/stream/movie/${FILM}.json`);
      assert.equal(r.status, 200, `the list through ${prefix}/${OLD_KEY}`);
      const streams = (await r.json()).streams;
      assert.deepEqual(tagsOf(streams), ['dpuhd', 'dpfhdone'], `today's settings through ${prefix || 'the old route'}: one per resolution, 720p hidden`);
      assert.match(streams[0].url, new RegExp(`${prefix}/${OLD_KEY}/play/stream/`));
    }
    assert.deepEqual(JSON.parse(fs.readFileSync(root + '/config/config.json', 'utf8')).filters, OLD_SETTINGS, 'config.json\'s settings as they were');
  });

  await step('the address the player last used before the upgrade is the default profile\'s: its row warns when the computer\'s address moved, a new profile\'s does not', async () => {
    // The Installer's helper names the computer's address now (it moved from .20 to .30).
    fs.writeFileSync(root + '/config/helper.json', JSON.stringify({ address: '192.168.1.30', port: 1337 }));
    const made = await fetch(upgraded + '/api/profiles', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: 'Mom\'s TV' }) });
    assert.equal(made.status, 200, await made.clone().text());
    const link = await (await fetch(upgraded + '/api/install/link')).json();
    assert.deepEqual(link.profiles.map((p) => [p.name, p.default, p.url, p.tvAddress]), [
      ['King of the Kaiju', true, `http://192.168.1.30:1337/stremio/${OLD_KEY}/manifest.json`, 'http://192.168.1.20:1337'],
      ['Mom\'s TV', false, `http://192.168.1.30:1337/stremio/${(await made.json()).key}/manifest.json`, undefined],
    ]);
    fs.rmSync(root + '/config/helper.json', { force: true });
  });

  report.status = report.results.every((r) => r.status === 'pass') ? 'pass' : 'fail';
} catch (e) {
  Object.assign(report, { status: 'fail', error: String(e?.stack || e) });
} finally {
  await world?.stop().catch(() => {});
  servers.forEach((s) => { s.closeAllConnections?.(); s.close(); });
}
if (report.status !== 'pass' && world) report.log = world.log().slice(-6000);
fs.writeFileSync(output, JSON.stringify(report, null, 2));
console.log('INTEGRATION RESULT', JSON.stringify(report));
process.exit(report.status === 'pass' ? 0 : 1);

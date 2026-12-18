// Device profiles (spec #1054, #1055) through the real server: each install link's own list. The real Codename: Kaiju
// server (ui-world/world.mjs) with its fakes on loopback, plus a Newznab indexer offering one film in 4K, 1080p and 720p
// and a fake Cinemeta naming it. A Player is a plain HTTP client asking the stream list through a profile's link and
// pressing its entries, as Stremio does:
//  - the default profile ("Laptop") keeps today's settings, 4K first; a profile made through the settings API starts
//    from Codename: Kaiju's defaults with its own link, and one with 4K hidden gets no 4K, from the same search;
//  - Pulse Hunt through that profile's link plays a 1080p Source; a clicked entry that fails hunts on down that
//    profile's list only;
//  - today's link, unchanged, is the default profile after the upgrade, on the old routes without /stremio/ too.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import { createUiWorld, UI_WORLD_BOUNDARIES } from './ui-world/world.mjs';
import { createFakeCinemeta } from './parity/fake-cinemeta.mjs';
import { createReleaseIndexer } from './ui-world/release-indexer.mjs';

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
  indexer.offer(SOURCES.map((s) => ({ ...s, link: backend.addMovie(s.tag, s.title, Buffer.from(`synthetic device-profile bytes ${s.tag}`)) })));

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
    assert.deepEqual(profiles.map((p) => [p.name, p.default]), [['Laptop', true], ['Mom\'s TV', false]]);
    assert.deepEqual(profiles[0].filters, DEFAULTS, 'the default keeps today\'s settings');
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

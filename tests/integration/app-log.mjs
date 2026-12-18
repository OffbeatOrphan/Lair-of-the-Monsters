// The app's log, as Docker shows it: the real Codename: Kaiju server process's own output, read whole. Every saved key and
// password in the world is a word of its own, and so are the film's, the show's and the releases' names. The viewer
// opens both titles, plays them, meets failures, and asks for a reset code; the log is then read for those words.
// With Detailed log off (the default) no title, release name or username is in it, yet an indexer's requests can still
// be counted from it; switched on through the settings, at once, titles are there and
// the saved keys still are not.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import { createUiWorld, UI_WORLD_BOUNDARIES, TMDB_KEY, TVDB_KEY } from './ui-world/world.mjs';
import { createFakeCinemeta } from './parity/fake-cinemeta.mjs';
import { createReleaseIndexer } from './ui-world/release-indexer.mjs';

const root = process.env.A4_APP_ROOT, output = process.env.INTEGRATION_RESULTS;
assert.ok(root && output && fs.existsSync(root + '/../app-import.started'));
assert.match(root, /codename-kaiju-a4-[^/]+\/positive\/work$/);
assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
const report = {
  id: 'INT-APP-LOG-001',
  boundaries: [...UI_WORLD_BOUNDARIES, 'A fake Newznab indexer offering made-up releases, and a fake Cinemeta naming their titles'],
  results: [],
};

const servers = [];
const listen = async (handler) => {
  const s = http.createServer(handler);
  await new Promise((r) => s.listen(0, '127.0.0.1', r));
  servers.push(s);
  return 'http://127.0.0.1:' + s.address().port;
};

const FILM = 'tt99900011', SHOW = 'tt99900022', GB = 1024 ** 3;
const VIEWER = { username: 'marked-viewer-name', password: 'marked-viewer-password' };
/** What is saved and must never be in the log, by what it is. */
const SECRETS = {
  'the indexer key': 'marked-indexer-key', 'a link\'s own key': 'marked-link-key', 'the Usenet password': 'marked+news/pass word',
  'the proxy password': 'marked-proxy-password', 'the TMDB key': TMDB_KEY, 'the TVDB key': TVDB_KEY, 'the login\'s password': VIEWER.password,
};
/** Words only the titles, their releases and the usernames hold. */
const NAMES = ['quokkazilla', 'wombatron', 'QZGRP', FILM, SHOW, VIEWER.username, 'marked-news-user'];

const linesWith = (log, word) => log.split('\n').filter((l) => l.toLowerCase().includes(word.toLowerCase()));
const inForms = (secret) => [secret, encodeURIComponent(secret), JSON.stringify(secret).slice(1, -1)];

let world, failed = false;
const check = async (id, fn) => {
  if (failed) return report.results.push({ id, status: 'skipped', reason: 'an earlier step failed; the steps build on each other' });
  try {
    await fn();
    report.results.push({ id, status: 'pass' });
  } catch (e) {
    failed = true;
    report.results.push({ id, status: 'fail', error: String(e?.stack || e).slice(0, 6000) });
  }
};

try {
  const indexer = await createReleaseIndexer(listen);
  const capture = (f) => JSON.parse(fs.readFileSync(`${root}/fixtures/cinemeta/${f}`, 'utf8'));
  const shows = fs.readdirSync(`${root}/fixtures/cinemeta`).find((f) => /^(series|show)-.*\.json$/.test(f));
  const cinemeta = await createFakeCinemeta(listen, capture('movie-tt7286456.json'), capture(shows));
  cinemeta.add(FILM, { name: 'Quokkazilla Returns', year: '2023' });
  cinemeta.addShow(SHOW, { name: 'Wombatron Nights', year: '2021', episodes: [1, 2, 3].map((episode) => ({ season: 1, episode })) });
  // A site whose answers redirect to one whose address holds a key, and a link that is gone.
  const gone = await listen((req, res) => { res.writeHead(404); res.end('gone'); });
  const moved = await listen((req, res) => { res.writeHead(302, { Location: `${gone}/moved/nzb?apikey=${SECRETS["a link's own key"]}` }); res.end(); });
  world = await createUiWorld({
    root,
    config: { indexers: [], searchConfig: { tmdbApiKey: TMDB_KEY, tvdbApiKey: TVDB_KEY }, proxyUrl: `http://someone:${SECRETS['the proxy password']}@127.0.0.1:9` },
    redirects: { 'https://v3-cinemeta.strem.io': cinemeta.url },
  });
  const { base, backend, news } = world;
  backend.useNews(news);
  const key = SECRETS["a link's own key"];
  const keyed = (link) => `${link}?t=get&r=${key}&apikey=${encodeURIComponent(SECRETS['the indexer key'])}`;
  const bytes = (tag) => Buffer.from(`synthetic bytes ${tag}`);
  const films = ['2160p.UHD.BluRay.REMUX.x265-QZGRPGONE', '2160p.UHD.BluRay.x265-QZGRPREFUSED', '2160p.WEB-DL.x265-QZGRPMOVED', '2160p.WEB-DL.H265-QZGRPTOP', '1080p.BluRay.x264-QZGRPTWO']
    .map((tail, i) => ({ title: `Quokkazilla.Returns.2023.${tail}`, size: Math.round(60 * 0.6 ** i * GB), tag: `qz${i}` }));
  films[0].link = keyed(backend.addMovie('qz0', films[0].title, bytes('qz0'), { dead: true }));
  films[1].link = keyed(backend.addRejected('qz1', films[1].title));
  films[2].link = `${moved}/qz2.nzb?apikey=${key}`;
  films[3].link = keyed(backend.addMovie('qz3', films[3].title, bytes('qz3')));
  films[4].link = keyed(backend.addMovie('qz4', films[4].title, bytes('qz4')));
  const episodes = [{ title: 'Wombatron.Nights.S01E02.1080p.WEB-DL.x264-QZGRP', size: 2 * GB, tag: 'wn1' }, { title: 'Wombatron.Nights.S01E02.720p.WEB-DL.x264-QZGRP', size: GB, tag: 'wn2' }];
  for (const e of episodes) e.link = keyed(backend.addSeries(e.tag, e.title, [{ season: 1, episode: 2, media: bytes(e.tag) }]));
  indexer.offer([...films, ...episodes]);

  const user = await world.setupUser(VIEWER.username, VIEWER.password);
  let installKey = user.manifestKey;
  SECRETS['the install key'] = installKey;
  const call = async (path, init = {}) => {
    const r = await fetch(base + path, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${user.token}`, ...init.headers } });
    return { status: r.status, text: await r.text() };
  };
  const post = (path, body) => call(path, { method: 'POST', body: JSON.stringify(body) });
  const ok = async (p) => { const r = await p; assert.equal(r.status, 200, r.text); return r; };

  /** What a home does: both titles opened, Pulse Hunt and list entries played, and requests that go wrong. */
  const anEvening = async () => {
    await ok(post('/api/status/clear-cache', {}));
    for (const [type, id] of [['movie', FILM], ['series', `${SHOW}:1:2`]]) {
      const list = JSON.parse((await ok(call(`/stremio/${installKey}/stream/${type}/${id}.json`))).text).streams;
      assert.ok(list.length >= 3, `the list of ${id}: ${JSON.stringify(list).slice(0, 600)}`);
      for (const s of [list[0], list.at(-1), list[1]]) {
        const r = await fetch(s.url, { headers: { Range: 'bytes=0-', 'User-Agent': 'a player' } });
        await r.arrayBuffer();
      }
    }
    await call(`/stremio/${installKey}/stream/movie/%E0%A4%A.json?apikey=${SECRETS['the indexer key']}`);
    await call('/api/settings', { method: 'PUT', body: `{"apiKey":"${SECRETS['the indexer key']}", broken` });
    await post('/api/indexers/test', { url: `${gone}/api`, apiKey: SECRETS['the indexer key'], name: 'Gone indexer' });
  };
  const said = () => world.log().slice(from);
  let from = 0;
  const noSecret = (log) => {
    for (const [what, secret] of Object.entries(SECRETS)) for (const form of inForms(secret)) assert.deepEqual(linesWith(log, form), [], `${what} is not in the log`);
    const queries = log.split('\n').filter((l) => /[a-z]+:\/\/[^\s"']*\?[^\s"'*]/i.test(l) || /\/[\w.%-]+\?\w+=/.test(l));
    assert.deepEqual(queries, [], 'no web address keeps its query');
  };
  const noName = (log) => { for (const n of NAMES) assert.deepEqual(linesWith(log, n).slice(0, 12), [], `"${n}" is not in the log`); };

  await check('the indexer, the provider and the login are saved through the settings', async () => {
    await ok(post('/api/indexers/add', { name: 'Release indexer', url: indexer.url, apiKey: SECRETS['the indexer key'] }));
    await ok(post('/api/usenet/provider', { host: news.host, port: news.port, useTLS: false, username: 'marked-news-user', password: SECRETS['the Usenet password'], connections: 4 }));
  });

  await check('with Detailed log off, as it comes, an evening leaves no title, release name, username, key or address query in the log', async () => {
    assert.equal(JSON.parse((await call('/api/config')).text).detailedLog, false, 'off by default');
    await anEvening();
    noSecret(said());
    noName(said());
  });

  await check('and the log still says which indexer was asked and where each NZB came from', async () => {
    const steps = said().split('\n').filter((l) => l.startsWith('[KAIJU-STEP] ')).map((l) => JSON.parse(l.slice(13)));
    assert.ok(steps.some((s) => s.step === 'indexer_page' && s.source === 'Release indexer'), 'a page asked of the indexer, by its name');
    const hosts = [...said().matchAll(/Downloading NZB from indexer: (\S+)/g)].map((m) => new URL(m[1]).hostname);
    assert.ok(hosts.length > 0 && hosts.every((h) => h === '127.0.0.1'), `each NZB's site: ${hosts}`);
  });

  await check('"Lost both?" leaves its code only in its file, which only the app\'s user can read', async () => {
    const file = root + '/config/reset-code.txt';
    fs.writeFileSync(file, 'an older one', { mode: 0o644 });
    await ok(fetch(base + '/api/auth/recovery/code', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then(async (r) => ({ status: r.status, text: await r.text() })));
    const code = fs.readFileSync(file, 'utf8').match(/reset code: ([A-Z0-9]{4}-[A-Z0-9]{4})/)[1];
    assert.deepEqual(linesWith(said(), code), []);
    assert.match(said(), /config\/reset-code\.txt/, 'the log says where it is');
    assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  });

  await check('a Detailed log value that is not on or off is refused in words', async () => {
    const r = await call('/api/settings', { method: 'PUT', body: JSON.stringify({ detailedLog: 'yes' }) });
    assert.equal(r.status, 400);
    assert.match(JSON.parse(r.text).error, /Detailed log is on or off/);
  });

  await check('with Detailed log switched on, titles and releases are there at once, and still no key or query', async () => {
    await ok(call('/api/settings', { method: 'PUT', body: JSON.stringify({ detailedLog: true }) }));
    from = world.log().length;
    await anEvening();
    noSecret(said());
    for (const name of ['Quokkazilla Returns', films[3].title, episodes[0].title, FILM]) assert.ok(linesWith(said(), name).length > 0, `"${name}" is in the detailed log`);
    const steps = said().split('\n').filter((l) => l.startsWith('[KAIJU-STEP] ')).map((l) => JSON.parse(l.slice(13)));
    assert.ok(steps.some((s) => s.step === 'played' && films.some((f) => f.title === s.title)), 'the played line names its release');
    assert.ok(steps.some((s) => s.step === 'play_check' && s.ref === FILM && films.some((f) => f.title === s.title)), 'a check names its title and its release');
  });

  await check('it stays on through a restart, and off means off again at once', async () => {
    await world.restart();
    assert.equal(JSON.parse((await call('/api/config')).text).detailedLog, true);
    await ok(call('/api/settings', { method: 'PUT', body: JSON.stringify({ detailedLog: false }) }));
    from = world.log().length;
    await anEvening();
    noSecret(world.log());
    noName(said());
  });

  await check('a replaced install link: the new key stays out of the log at once, the old one too, through a restart', async () => {
    const was = installKey;
    const renewed = JSON.parse((await ok(post(`/api/profiles/${was}/new-link`, {}))).text);
    assert.notEqual(renewed.key, was);
    installKey = renewed.key;
    SECRETS['the new install key'] = installKey;
    from = world.log().length;
    await anEvening();
    noSecret(said());
    await world.restart();
    from = world.log().length;
    await anEvening();
    await fetch(`${base}/stremio/${was}/manifest.json`);
    noSecret(said());
    assert.ok(world.log().includes('profile-'), 'the log still names the profile by its short mark');
  });

  report.status = report.results.every((r) => r.status === 'pass') ? 'pass' : 'fail';
} catch (e) {
  Object.assign(report, { status: 'fail', error: String(e?.stack || e) });
} finally {
  await world?.stop();
  for (const s of servers) s.closeAllConnections?.(), s.close();
}
fs.writeFileSync(output, JSON.stringify(report, null, 2));
console.log('INTEGRATION RESULT', JSON.stringify(report));
process.exit(report.status === 'pass' ? 0 : 1);

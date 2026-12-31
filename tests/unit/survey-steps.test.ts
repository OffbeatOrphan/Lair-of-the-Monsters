// Survey as a harness over the ordinary search: with Survey on, each enabled indexer is a step of its own (Main in
// settings order, then Backups in order), stopping at the first sure Source, saving no list, and giving AskAgainLater
// (503, with Retry-After when known) when nothing sure came and an indexer could not be asked. With Survey off, steps
// are grouped as before.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/survey-steps.test.ts
import { test, after, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import axios, { type InternalAxiosRequestConfig } from 'axios';
import { redirectConfigDir } from './redirect-config.ts';

const redirected = redirectConfigDir('ck-survey-steps-');
const LAPTOP = 'laptop-key';
fs.writeFileSync(path.join(redirected.tmpDir, 'users.json'), JSON.stringify({
  version: 1,
  users: [{ id: 'one', name: 'One', createdAt: '2026-11-01T00:00:00.000Z', manifests: [{ id: LAPTOP, name: 'Laptop', createdAt: '2026-11-01T00:00:00.000Z' }] }],
}));

const { configData } = await import('../../src/config/index.ts');
const { clearSearchCache, searchCacheCount, streamsFor } = await import('../../src/addon/index.ts');
const { AskAgainLater } = await import('../../src/addon/addonRouter.ts');
const { forgetIndexerState } = await import('../../src/indexers/state.ts');
const { requestContext } = await import('../../src/requestContext.ts');

const servers: http.Server[] = [];
async function indexer(name: string, more: { backup?: boolean; backupLevel?: number } = {}) {
  const asked: string[] = [];
  const its = { name, asked, nothing: false, status: 200, retryAfter: '', entry: {} as object };
  const server = http.createServer((req, res) => {
    const q = new URL(req.url ?? '', 'http://x').searchParams;
    const film = /Film (\d+)/.exec(q.get('q') ?? '')?.[1] ?? '?';
    asked.push(film);
    if (its.status !== 200) {
      res.writeHead(its.status, its.retryAfter ? { 'Retry-After': its.retryAfter } : undefined).end();
      return;
    }
    const item = its.nothing || film === '?' ? ''
      : `<item><title>Synthetic.Film.${film}.2020.1080p.WEB.H264-${name.toUpperCase()}</title><guid>${name}${film}</guid><link>http://127.0.0.1/${name}/${film}.nzb</link>`
        + `<pubDate>Mon, 01 Jan 2024 00:00:00 +0000</pubDate><newznab:attr name="size" value="8000000000"/></item>`;
    res.end(`<?xml version="1.0"?><rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel><newznab:response offset="0" total="${item ? 1 : 0}"/>${item}</channel></rss>`);
  });
  servers.push(server);
  await new Promise<void>(r => server.listen(0, '127.0.0.1', () => r()));
  its.entry = { name, url: `http://127.0.0.1:${(server.address() as { port: number }).port}/api`, apiKey: 'k', enabled: true, local: true, caps: { version: 2, movieSearchParams: ['q'], tvSearchParams: ['q'] }, ...more };
  return its;
}

const cinemeta = axios.interceptors.request.use((cfg: InternalAxiosRequestConfig) => {
  const url = new URL(cfg.url ?? '');
  if (url.hostname === '127.0.0.1') return cfg;
  const id = /tt\d+/.exec(url.pathname)?.[0];
  cfg.adapter = async () => (id && url.host === 'v3-cinemeta.strem.io'
    ? { data: { meta: { id, imdb_id: id, type: 'movie', name: `Synthetic Film ${id.slice(-4)}`, year: '2020', releaseInfo: '2020' } }, status: 200, statusText: 'OK', headers: {}, config: cfg }
    : { data: {}, status: 404, statusText: 'Not Found', headers: {}, config: cfg });
  return cfg;
});

const saved = { ...configData };
beforeEach(() => {
  clearSearchCache();
  for (const name of ['MainA', 'MainB', 'Spare']) forgetIndexerState(name);
  Object.assign(configData, { survey: false, searchConfig: {}, devDiagnostics: false, play: { ...saved.play, whenToResolve: 'on-tile-selection' } });
});
after(() => {
  axios.interceptors.request.eject(cinemeta);
  for (const s of servers) { s.closeAllConnections(); s.close(); }
  Object.assign(configData, saved);
  redirected.restore();
});

let films = 2000;
const newFilm = () => { const n = String(++films); return { n, id: `tt880${n}` }; };
const ask = (id: string) => requestContext.run({ baseUrl: 'http://127.0.0.1:7000', pathPrefix: '', manifestKey: LAPTOP }, () => streamsFor('movie', id));

test('Survey on: each indexer is its own step in Main-then-Backup order and stops at the first sure Source; nothing saved', async () => {
  const [a, b, c] = await Promise.all([indexer('MainA'), indexer('MainB'), indexer('Spare', { backup: true })]);
  configData.indexers = [c.entry, a.entry, b.entry] as never;
  configData.survey = true;

  const first = newFilm();
  const got = await ask(first.id);
  assert.ok(got.streams.length > 0);
  assert.equal(searchCacheCount().titles, 0, 'the list is not saved');
  assert.deepEqual([a.asked, b.asked, c.asked], [[first.n], [], []]);

  // First main has nothing: asks second main, still spares the backup.
  a.nothing = true;
  const second = newFilm();
  assert.ok((await ask(second.id)).streams.length > 0);
  assert.deepEqual(a.asked.filter(x => x === second.n).length > 0, true);
  assert.deepEqual(b.asked.filter(x => x === second.n), [second.n]);
  assert.deepEqual(c.asked, []);

  // Neither main has it: asks the backup.
  b.nothing = true;
  const third = newFilm();
  assert.ok((await ask(third.id)).streams.length > 0);
  assert.deepEqual(c.asked, [third.n]);
});

test('Survey off: main indexers are asked together as before, and the list is saved', async () => {
  const [a, b, c] = await Promise.all([indexer('MainA'), indexer('MainB'), indexer('Spare', { backup: true })]);
  configData.indexers = [a.entry, b.entry, c.entry] as never;

  const film = newFilm();
  const got = await ask(film.id);
  assert.ok(got.streams.length > 0);
  assert.equal(searchCacheCount().titles, 1, 'the list is saved');
  assert.deepEqual([a.asked, b.asked, c.asked], [[film.n], [film.n], []]);
});

test('Survey on: an indexer that could not be asked goes on to the next; 503 with Retry-After only when none has a sure Source', async () => {
  const [a, b] = await Promise.all([indexer('MainA'), indexer('Spare', { backup: true })]);
  a.status = 429;
  a.retryAfter = '120';
  configData.indexers = [a.entry, b.entry] as never;
  configData.survey = true;

  // Main refuses (429), Backup has a sure Source: goes on and serves the list.
  const found = newFilm();
  assert.ok((await ask(found.id)).streams.length > 0);
  assert.deepEqual(b.asked, [found.n]);

  // Main rests, Backup has nothing: AskAgainLater (503) with Retry-After.
  b.nothing = true;
  const missing = newFilm();
  await assert.rejects(ask(missing.id), (err: unknown) => err instanceof AskAgainLater && typeof err.retryAfterS === 'number' && err.retryAfterS >= 60 && err.retryAfterS <= 120);
  assert.ok(b.asked.includes(missing.n), 'Backup was asked even while Main rested');
});

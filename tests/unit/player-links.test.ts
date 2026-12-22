// The install links' routes as server.ts mounts them (`mountPlayerLinks`), behind the settings' /api routes and ahead
// of the settings app's page: only a Player's own answers (the manifest, a stream list, a play and the logo) are for
// any website (`Access-Control-Allow-Origin: *`); Configure, a wrong key, a path no route answers and every /api
// answer are for none. What the running server answers is asked in tests/integration/settings-address.mjs.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/player-links.test.ts
import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import type { AddressInfo } from 'node:net';
import express from 'express';
import { mountPlayerLinks } from '../../src/addon/stremioRoutes.ts';
import { setStaticHeaders } from '../../src/securityHeaders.ts';

const KEY = '11111111-2222-4333-8444-555555555555';
const WRONG = '00000000-0000-4000-8000-000000000000';
const AUTH = { Authorization: 'Bearer synthetic-login' };
const NO_CACHE = 'no-cache, no-store, must-revalidate';

interface Answer { status: number; headers: http.IncomingHttpHeaders; text: string }

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-player-links-'));
fs.writeFileSync(path.join(dir, 'icon-512.png'), Buffer.from([0x89, 0x50, 0x4e, 0x47]));
const keysAsked: string[] = [];
let server: http.Server;
let port = 0;

before(async () => {
  const app = express();
  const staticMiddleware = express.static(dir, { setHeaders: setStaticHeaders });
  app.use(staticMiddleware);
  app.use('/stremio', staticMiddleware);
  // The settings' routes: a login first, then the routes there are.
  app.use('/api', (req, res, next) => {
    if (req.get('authorization') !== AUTH.Authorization) { res.status(401).json({ error: 'Login needed' }); return; }
    next();
  });
  app.get('/api/status', (_req, res) => { res.json({ ok: true }); });
  const play = express.Router({ mergeParams: true });
  play.get('/stream/:filename?', (_req, res) => { res.json({ play: true }); });
  play.get('/v', (_req, res) => { res.json({ video: true }); });
  mountPlayerLinks(app, {
    meta: {
      manifest: { id: 'com.codenamekaiju.addon', name: 'Codename: Kaiju' },
      resolveBaseUrl: () => 'http://127.0.0.1:1337',
      getContext: () => ({ manifestKey: KEY, baseUrl: 'http://127.0.0.1:1337' }),
      profileNameOf: () => undefined,
    },
    addon: { manifest: () => ({ id: 'com.codenamekaiju.addon' }), streams: async () => ({ streams: [] }) },
    playRoutes: play,
    validateManifestKey: (req, res, next) => {
      keysAsked.push(req.params.manifestKey);
      if (req.params.manifestKey !== KEY) { res.status(404).json({ error: 'Not found' }); return; }
      next();
    },
    rememberPlayerAddressOf: (_req, _res, next) => { next(); },
    contextMiddleware: () => (_req, _res, next) => { next(); },
  });
  app.get('*', (_req, res) => { res.setHeader('Cache-Control', NO_CACHE); res.type('html').send('<!doctype html><title>settings</title>'); });
  server = http.createServer(app);
  await new Promise<void>((resolve) => { server.listen(0, '127.0.0.1', resolve); });
  port = (server.address() as AddressInfo).port;
});

after(async () => {
  await new Promise((resolve) => { server.close(resolve); });
  fs.rmSync(dir, { recursive: true, force: true });
});

function ask(method: string, url: string, headers: Record<string, string> = {}): Promise<Answer> {
  return new Promise((resolve, reject) => {
    http.request({ host: '127.0.0.1', port, path: url, method, agent: false, headers: { Origin: 'https://web.example', ...headers } }, (res) => {
      let text = '';
      res.on('data', (d) => { text += d; });
      res.on('end', () => resolve({ status: res.statusCode ?? 0, headers: res.headers, text }));
    }).on('error', reject).end();
  });
}

const preflight = { 'Access-Control-Request-Method': 'GET', 'Access-Control-Request-Headers': 'range' };

test('a Player\'s own answers are for any website: the manifest, a stream list, a play and the logo', async () => {
  for (const link of [`/stremio/${KEY}`, `/${KEY}`]) {
    for (const [method, url] of [
      ['GET', `${link}/manifest.json`], ['HEAD', `${link}/manifest.json`],
      ['GET', `${link}/stream/movie/tt1.json`], ['GET', `${link}/stream/series/tt1%3A1%3A2.json`], ['GET', `${link}/stream/movie/tt1/quality=4k.json`],
      ['GET', `${link}/play/stream/pulse`], ['GET', `${link}/play/v`],
    ]) {
      const r = await ask(method, url);
      assert.deepEqual([r.status, r.headers['access-control-allow-origin']], [200, '*'], `${method} ${url}`);
    }
    for (const url of [`${link}/manifest.json`, `${link}/stream/movie/tt1.json`, `${link}/play/v`, `${link}/play/stream/x`]) {
      const r = await ask('OPTIONS', url, preflight);
      assert.deepEqual([r.status, r.headers['access-control-allow-origin'], r.headers['access-control-allow-headers']], [204, '*', 'range'], `OPTIONS ${url}`);
    }
  }
  for (const url of ['/icon-512.png', '/stremio/icon-512.png']) {
    const r = await ask('GET', url);
    assert.deepEqual([r.status, r.headers['access-control-allow-origin']], [200, '*'], url);
  }
});

test('Configure answers no website: a valid key is sent to the settings, a wrong one is not found', async () => {
  for (const link of [`/stremio/${KEY}`, `/${KEY}`]) {
    for (const method of ['GET', 'HEAD']) {
      const r = await ask(method, `${link}/configure`);
      assert.equal(r.status, 302, `${method} ${link}/configure`);
      assert.equal(r.headers.location, '/');
      assert.equal(r.headers['referrer-policy'], 'no-referrer');
      assert.equal(r.headers['cache-control'], NO_CACHE);
      assert.equal(r.headers['access-control-allow-origin'], undefined, `${method} ${link}/configure`);
    }
  }
  for (const url of [`/${KEY}/configure`, `/stremio/${KEY}/configure`, `/${WRONG}/configure`, `/stremio/${WRONG}/configure`]) {
    const r = await ask('OPTIONS', url, preflight);
    assert.notEqual(r.status, 204, `OPTIONS ${url} is no preflight answered`);
    assert.equal(r.headers['access-control-allow-origin'], undefined, `OPTIONS ${url}`);
  }
  for (const url of [`/${WRONG}/configure`, `/stremio/${WRONG}/configure`]) {
    const r = await ask('GET', url);
    assert.deepEqual([r.status, JSON.parse(r.text)], [404, { error: 'Not found' }], url);
    assert.equal(r.headers['access-control-allow-origin'], undefined, url);
    assert.equal(r.headers.location, undefined, url);
  }
});

test('a path no route answers under a valid key is not found, never the settings app, and answers no website', async () => {
  for (const url of [`/${KEY}/unknown-subpath`, `/stremio/${KEY}/unknown-subpath`, `/${KEY}`, `/${KEY}/stream/movie`]) {
    const r = await ask('GET', url);
    assert.deepEqual([r.status, r.text], [404, JSON.stringify({ error: 'Not found' })], url);
    assert.equal(r.headers['access-control-allow-origin'], undefined, url);
  }
  const page = await ask('GET', '/');
  assert.deepEqual([page.status, page.headers['access-control-allow-origin']], [200, undefined]);
  assert.match(page.text, /<title>settings<\/title>/);
});

test('an /api address no route answers is not found, is never read as an install key, and answers no website', async () => {
  keysAsked.length = 0;
  for (const [method, url] of [['GET', '/api/nonexistent'], ['POST', '/api/settings'], ['POST', '/api/play/test'], ['GET', '/api']]) {
    const r = await ask(method, url, AUTH);
    assert.deepEqual([r.status, r.text], [404, JSON.stringify({ error: 'Not found' })], `${method} ${url}`);
    assert.equal(r.headers['access-control-allow-origin'], undefined, `${method} ${url}`);
    const out = await ask(method, url);
    assert.deepEqual([out.status, out.headers['access-control-allow-origin']], [401, undefined], `${method} ${url} without a login`);
  }
  assert.deepEqual(keysAsked, []);
  const known = await ask('GET', '/api/status', AUTH);
  assert.deepEqual([known.status, known.headers['access-control-allow-origin']], [200, undefined]);
});

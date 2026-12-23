// Status routes (/api/status/clear-cache, /api/status/clear-history, /api/status) wired to the
// Yamata Reactor over a real Unix domain socket stand-in matching distributor/rust/CONTRACT.md.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/status-clear-reactor.test.ts
import { after, afterEach, before, beforeEach, test as nodeTest, type TestContext } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import express from 'express';
import { redirectConfigDir } from './redirect-config.ts';
import { captureLogs } from './capture-logs.ts';

const redirected = redirectConfigDir('ck-status-reactor-');

const { createKaijuBackend, getActiveBackend, setKaijuBackendForTests } = await import('../../src/backends/index.ts');
const { createStatusRoutes } = await import('../../src/routes/status.ts');
const { remember, recall, clearReadyCache, forgetDeadSources } = await import('../../src/play/sourceMemory.ts');
const { pressOf, recentPlays } = await import('../../src/status/plays.ts');
const { verdictOf } = await import('../../src/status/verdict.ts');
const { configData } = await import('../../src/config/index.ts');

const test = (name: string, fn: (t: TestContext) => Promise<void> | void) =>
  nodeTest(name, { timeout: 20_000 }, fn);

interface ClearCall {
  scope: string;
}

async function startClearSocket() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-clear-sock-'));
  const socketPath = path.join(dir, 'control.sock');
  const clearCalls: ClearCall[] = [];
  let nextFreedCache = 4 * 1024 * 1024;
  let nextFreedAll = 12 * 1024 * 1024;
  let failClear = false;
  let healthOk = true;

  const server = http.createServer((req, res) => {
    const chunks: Buffer[] = [];
    req.on('data', (c: Buffer) => chunks.push(c));
    req.on('end', () => {
      const body = Buffer.concat(chunks).toString('utf8');
      if (req.method === 'POST' && req.url === '/v1/cache/clear') {
        if (failClear) {
          res.writeHead(500, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ error: 'disk cache locked', isBadSource: false, sourceOnly: false, episodeOnly: false, reason: 'internal' }));
          return;
        }
        const parsed = JSON.parse(body) as { scope: 'cache' | 'all' };
        clearCalls.push({ scope: parsed.scope });
        const freedBytes = parsed.scope === 'all' ? nextFreedAll : nextFreedCache;
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ scope: parsed.scope, freedBytes }));
        return;
      }
      if (req.method === 'GET' && req.url === '/v1/health') {
        if (!healthOk) {
          res.writeHead(503, { 'Content-Type': 'application/json' });
          res.end(JSON.stringify({ error: 'not ready', isBadSource: false, sourceOnly: false, episodeOnly: false, reason: 'not_configured' }));
          return;
        }
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({
          configured: true,
          pool: { plan: 20, open: 2, busy: 0 },
          providers: [{ id: 'p1', plan: 20, open: 2, busy: 0, priority: 0, login_error: '' }],
          playing: false,
          copies: 1,
        }));
        return;
      }
      res.writeHead(404);
      res.end();
    });
  });

  await new Promise<void>(r => server.listen(socketPath, r));
  return {
    socketPath,
    clearCalls,
    setFreed(cacheBytes: number, allBytes: number) { nextFreedCache = cacheBytes; nextFreedAll = allBytes; },
    setFailClear(v: boolean) { failClear = v; },
    setHealthOk(v: boolean) { healthOk = v; },
    async close() {
      server.closeAllConnections();
      await new Promise<void>(r => server.close(() => r()));
      fs.rmSync(dir, { recursive: true, force: true });
    },
  };
}

let sock: Awaited<ReturnType<typeof startClearSocket>>;
let appServer: http.Server;
let baseUrl = '';
let savedBackendEnv: string | undefined;
let searchCount = 0;

before(async () => {
  savedBackendEnv = process.env.BACKEND_ID;
  const app = express();
  app.use('/api/status', createStatusRoutes({
    version: '0.9.0-test',
    clearCache: async () => {
      const searches = searchCount;
      searchCount = 0;
      const sources = clearReadyCache() + forgetDeadSources();
      const backend = getActiveBackend();
      if (!backend.clearCache) return { searches, sources };
      const cleared = await backend.clearCache('cache');
      return { searches, sources, freedBytes: cleared.freedBytes };
    },
    clearHistory: async () => {
      const backend = getActiveBackend();
      if (!backend.clearCache) return {};
      const cleared = await backend.clearCache('all');
      clearReadyCache();
      return { freedBytes: cleared.freedBytes };
    },
    profileNameOf: () => undefined,
  }));
  appServer = http.createServer(app);
  await new Promise<void>(r => appServer.listen(0, '127.0.0.1', r));
  baseUrl = `http://127.0.0.1:${(appServer.address() as AddressInfo).port}`;
});

after(async () => {
  appServer.closeAllConnections();
  await new Promise<void>(r => appServer.close(() => r()));
  if (savedBackendEnv === undefined) delete process.env.BACKEND_ID;
  else process.env.BACKEND_ID = savedBackendEnv;
  setKaijuBackendForTests(null);
  redirected.restore();
});

beforeEach(async () => {
  process.env.BACKEND_ID = 'kaiju';
  sock = await startClearSocket();
  setKaijuBackendForTests(createKaijuBackend({ socketPath: sock.socketPath }));
  clearReadyCache();
  forgetDeadSources();
  searchCount = 0;
});

afterEach(async () => {
  await sock.close();
  setKaijuBackendForTests(null);
  delete process.env.BACKEND_ID;
});

test('POST /api/status/clear-cache calls POST /v1/cache/clear with scope "cache" and reports freed bytes', async () => {
  const src = { nzbUrl: 'http://indexer.example/item.nzb', title: 'Cached.Film.2026' };
  await captureLogs(async () => {
    remember({ source: src, dead: new Error('missing articles'), everyEpisode: true });
  });
  searchCount = 2;

  let body!: { searches: number; sources: number; freedBytes: number; message: string };
  let status = 0;
  await captureLogs(async () => {
    const resp = await fetch(`${baseUrl}/api/status/clear-cache`, { method: 'POST' });
    status = resp.status;
    body = await resp.json() as typeof body;
  });

  assert.equal(status, 200);
  assert.deepEqual(sock.clearCalls, [{ scope: 'cache' }]);
  assert.equal(body.searches, 2);
  assert.equal(body.sources, 1);
  assert.equal(body.freedBytes, 4 * 1024 * 1024);
  assert.match(body.message, /2 saved searches.*1 Source.*4(\.0)?\s*MB of cached video\. Settings stay\./i);
  assert.equal(recall(src).dead, undefined);

  // Second call when both memory and disk cache are empty
  sock.setFreed(0, 0);
  const emptyResp = await fetch(`${baseUrl}/api/status/clear-cache`, { method: 'POST' });
  assert.equal(emptyResp.status, 200);
  const emptyBody = await emptyResp.json() as { freedBytes: number; message: string };
  assert.equal(emptyBody.freedBytes, 0);
  assert.equal(emptyBody.message, 'The cache was already empty. Settings stay.');
});

test('POST /api/status/clear-history calls POST /v1/cache/clear with scope "all", clears plays and ready catalog, and reports errors', async () => {
  const src = { nzbUrl: 'http://indexer.example/ready.nzb', title: 'Ready.Film.2026' };
  await captureLogs(async () => {
    remember({ source: src, ready: { nzoId: 'job-1', videoPath: 'fid-1', videoSize: 1024 } });
    pressOf({ key: 'play-1', title: 'Ready Film (2026)', releases: ['Ready.Film.2026'], fresh: true }).played('Ready.Film.2026', 'Mock');
  });
  assert.equal(recentPlays().length, 1);

  let body!: { plays: number; freedBytes: number; message: string };
  let status = 0;
  await captureLogs(async () => {
    const resp = await fetch(`${baseUrl}/api/status/clear-history`, { method: 'POST' });
    status = resp.status;
    body = await resp.json() as typeof body;
  });

  assert.equal(status, 200);
  assert.deepEqual(sock.clearCalls, [{ scope: 'all' }]);
  assert.equal(body.plays, 1);
  assert.equal(body.freedBytes, 12 * 1024 * 1024);
  assert.match(body.message, /^History cleared.*12(\.0)?\s*MB of cached video and saved catalog entries\.$/i);
  assert.equal(recentPlays().length, 0);
  assert.equal(recall(src).ready, undefined, 'ready catalog entries cleared after scope "all"');

  // Reactor error during clear-history surfaces as 500 with Yamata Reactor wording
  sock.setFailClear(true);
  const failed = await fetch(`${baseUrl}/api/status/clear-history`, { method: 'POST' });
  assert.equal(failed.status, 500);
  const failedBody = await failed.json() as { error: string };
  assert.match(failedBody.error, /Yamata Reactor/);
  assert.doesNotMatch(failedBody.error, /Distributor|AltMount|NNTP/);
});

test('GET /api/status and verdict use Yamata Reactor label and StatusPage.tsx exposes no banned words', async () => {
  configData.healthChecks = {
    providers: [{
      id: 'p1', name: 'Usenet', host: 'news.example', port: 563, useTLS: true,
      username: 'u', password: 'p', enabled: true, type: 'pool', connections: 20,
    }],
    verifyTlsCertificates: true,
  };
  const resp = await fetch(`${baseUrl}/api/status?fresh=1`);
  assert.equal(resp.status, 200);
  const data = await resp.json() as { connections: { altmount: { tone: string; label?: string }; provider: { tone: string } }; verdict: { text: string; reason?: string } };
  assert.equal(data.connections.altmount.tone, 'ok');
  assert.equal(data.connections.altmount.label, 'Yamata Reactor');
  assert.equal(data.connections.provider.tone, 'ok');

  const downVerdict = verdictOf({
    checkedAt: new Date().toISOString(),
    altmount: { tone: 'danger', state: 'Not answering', detail: 'Yamata Reactor is not answering', label: 'Yamata Reactor' },
    provider: { tone: 'ok', state: 'Connected' },
    indexers: { tone: 'ok', state: '1 answering', list: [], off: 0 },
    lookups: { tone: 'ok', state: 'TMDB connected', tmdb: 'ok', tvdb: 'off' },
  });
  assert.equal(downVerdict.text, 'Nothing can play: Yamata Reactor is not answering.');

  const statusPage = fs.readFileSync(path.resolve('ui/src/app/pages/status/StatusPage.tsx'), 'utf8');
  assert.doesNotMatch(statusPage, /\b(AltMount|Distributor|NNTP)\b/);
});

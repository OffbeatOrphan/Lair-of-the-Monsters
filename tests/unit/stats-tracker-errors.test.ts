// Recorded query errors in stats.json keep saved keys and passwords out and cap stored error text length.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/stats-tracker-errors.test.ts
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { redirectConfigDir } from './redirect-config.ts';
import { captureLogs } from './capture-logs.ts';

const redirect = redirectConfigDir('kaiju-stats-errors-');
after(() => redirect.restore());

const { configData } = await import('../../src/config/index.ts');
const { trackQuery, trackGrab, getIndexerStats, recentNzbDownloadMs, resetAllStats } = await import('../../src/statsTracker.ts');
const { kaijuSearch } = await import('../../src/addon/searchOrchestrator.ts');
const { grabNzb, LinkGoneError } = await import('../../src/backends/nzbGrab.ts');
const { remember, forgetDeadSources } = await import('../../src/play/sourceMemory.ts');

const savedIndexers = configData.indexers;
after(() => { configData.indexers = savedIndexers; });

test('trackQuery scrubs saved indexer keys before writing stats.json', () => {
  resetAllStats();
  const key = 'SAVED-TEST-KEY-123456789';
  configData.indexers = [{ name: 'EchoIdx', url: 'https://echo.example/api', apiKey: key, enabled: true }];
  trackQuery('EchoIdx', false, 120, 0, `Rejected key ${key} and ${encodeURIComponent(key)} and ${Buffer.from(key).toString('base64')}`);

  const row = getIndexerStats('EchoIdx');
  const stored = row?.queryHistory.at(-1)?.errorMessage ?? '';
  assert.ok(!stored.includes(key), stored);
  assert.ok(!stored.includes(Buffer.from(key).toString('base64')), stored);
  assert.match(stored, /Rejected key •••/);

  const onDisk = fs.readFileSync(path.join(redirect.tmpDir, 'stats.json'), 'utf8');
  assert.ok(!onDisk.includes(key), 'raw key absent from stats.json');
  assert.ok(!onDisk.includes(Buffer.from(key).toString('base64')), 'base64 key absent from stats.json');
});

test('trackQuery caps stored errorMessage length after scrubbing secrets', () => {
  resetAllStats();
  const key = 'BOUNDARY-SECRET-KEY-987654321';
  configData.indexers = [{ name: 'LongIdx', url: 'https://long.example/api', apiKey: key, enabled: true }];
  // Place the key right across the 500-char boundary so partial truncation would leak a prefix if scrubbed after slicing.
  const longError = `${'a'.repeat(492)}${key}${'b'.repeat(2000)}`;
  trackQuery('LongIdx', false, 50, 0, longError);

  const stored = getIndexerStats('LongIdx')?.queryHistory.at(-1)?.errorMessage ?? '';
  assert.ok(stored.length <= 500, `length was ${stored.length}`);
  assert.ok(stored.endsWith('…'), stored.slice(-10));
  assert.ok(!stored.includes('BOUNDARY-SECRET'), stored.slice(-30));

  trackQuery('LongIdx', false, 40, 0, 'Request limit reached');
  assert.equal(getIndexerStats('LongIdx')?.queryHistory.at(-1)?.errorMessage, 'Request limit reached');
});

test('statsTracker handles a non-string indexer name without throwing', () => {
  resetAllStats();
  for (const odd of [123, null, undefined, { name: 'x' }] as unknown as string[]) {
    trackQuery(odd, true, 50, 3);
    trackGrab(odd, 'Some.Release.2026', 80);
    assert.ok(getIndexerStats(odd));
    assert.equal(recentNzbDownloadMs(odd), 80);
  }
});

test('kaijuSearch scrubs repeated saved keys crossing 4096 chars before truncating stats.json, in bounded time', async () => {
  resetAllStats();
  const key64 = 'a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90';
  const key32 = '908f7e6d5c4b3a291807f6e5d4c3b2a1';
  let mode: 'repeat64' | 'repeat32' | 'huge' = 'repeat64';
  const server = http.createServer((_req, res) => {
    const desc = mode === 'repeat64'
      ? `${key64} `.repeat(70)
      : mode === 'repeat32'
        ? key32.repeat(128)
        : `${key64} `.repeat(3000);
    res.writeHead(200, { 'Content-Type': 'application/xml' });
    res.end(`<?xml version="1.0"?><error code="100" description="${desc}"/>`);
  });
  await new Promise<void>(r => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  try {
    configData.indexers = [{
      name: 'RepeatIdx', url: `${base}/api`, apiKey: key64, enabled: true, local: true,
      caps: { version: 2, movieSearchParams: ['q'], tvSearchParams: ['q'] },
    }, {
      name: 'Key32Idx', url: `${base}/unused`, apiKey: key32, enabled: false, local: true,
    }];

    for (const nextMode of ['repeat64', 'repeat32', 'huge'] as const) {
      mode = nextMode;
      const started = performance.now();
      await captureLogs(() => kaijuSearch({ type: 'movie', imdbId: 'tt0000001', title: 'Test Film', year: '2024', isAnime: false }, { holdsSure: () => false }));
      const elapsed = performance.now() - started;
      assert.ok(elapsed < 500, `${nextMode} took ${Math.round(elapsed)} ms`);
      const stored = getIndexerStats('RepeatIdx')?.queryHistory.at(-1)?.errorMessage ?? '';
      assert.ok(stored.length <= 500, `${nextMode} length ${stored.length}`);
      assert.ok(!stored.includes(key64.slice(0, 12)), `${nextMode} leaked prefix of key64: ${stored}`);
      assert.ok(!stored.includes(key32.slice(0, 12)), `${nextMode} leaked prefix of key32: ${stored}`);
      const onDisk = fs.readFileSync(path.join(redirect.tmpDir, 'stats.json'), 'utf8');
      assert.ok(!onDisk.includes(key64.slice(0, 12)), `${nextMode} leaked key64 prefix on disk`);
      assert.ok(!onDisk.includes(key32.slice(0, 12)), `${nextMode} leaked key32 prefix on disk`);
    }
  } finally {
    server.close();
  }
});

test('code-300 grab error repeating a saved key is scrubbed before writing dead-nzbs.json', async () => {
  forgetDeadSources();
  const key = 'deadmark-secret-key-0123456789abcdef0123456789abcdef0123456789ab';
  const server = http.createServer((_req, res) => {
    res.writeHead(200, { 'Content-Type': 'application/xml' });
    res.end(`<?xml version="1.0"?><error code="300" description="No such item for ${key}"/>`);
  });
  await new Promise<void>(r => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
  try {
    configData.indexers = [{ name: 'DeadIdx', url: `${base}/api`, apiKey: key, enabled: true, local: true }];
    let caught: unknown;
    await captureLogs(async () => {
      try {
        await grabNzb(`${base}/getnzb?id=1`, 'Some.Film.2024.1080p', undefined, '', 'DeadIdx');
      } catch (e) {
        caught = e;
      }
    });
    assert.ok(caught instanceof LinkGoneError, `expected LinkGoneError, got ${String(caught)}`);
    remember({
      source: { nzbUrl: `${base}/getnzb?id=1`, title: 'Some.Film.2024.1080p', indexerName: 'DeadIdx' },
      dead: caught,
      everyEpisode: true,
      linkOnly: true,
    });
    const onDisk = fs.readFileSync(path.join(redirect.tmpDir, 'dead-nzbs.json'), 'utf8');
    assert.ok(!onDisk.includes(key.slice(0, 16)), `dead-nzbs.json held key: ${onDisk}`);
    assert.match(onDisk, /No such item for •••/);
  } finally {
    forgetDeadSources();
    server.close();
  }
});

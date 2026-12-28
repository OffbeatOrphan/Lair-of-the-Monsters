// Recorded query errors in stats.json keep saved keys and passwords out and cap stored error text length.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/stats-tracker-errors.test.ts
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { redirectConfigDir } from './redirect-config.ts';

const redirect = redirectConfigDir('kaiju-stats-errors-');
after(() => redirect.restore());

const { configData } = await import('../../src/config/index.ts');
const { trackQuery, trackGrab, getIndexerStats, recentNzbDownloadMs, resetAllStats } = await import('../../src/statsTracker.ts');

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

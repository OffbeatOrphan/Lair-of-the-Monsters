// The NZBs kept in memory for reuse: each leaves by itself once it is past its 10 minutes, though nothing
// is asked or added, at most 50 are kept, and the timer that drops them neither piles up nor keeps node alive. The
// clock is faked; the grabs are real ones (walkGrab, grabNzb) at an indexer on loopback that counts them.
// Run: npm run test:unit
import { test, after, beforeEach, afterEach, mock } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { cacheNzbContent, getCachedNzbContent } from '../../src/health/nzbContentCache.ts';
import { grabNzb, walkGrab } from '../../src/backends/nzbGrab.ts';
import { captureLogs } from './capture-logs.ts';

const TEN_MINUTES = 600_000;
const NZB = '<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"></nzb>';

const grabs: string[] = []; // each NZB asked of the indexer
const indexer = http.createServer((req, res) => {
  grabs.push(req.url ?? '');
  res.writeHead(200, { 'Content-Type': 'application/x-nzb', Connection: 'close' });
  res.end(NZB);
});
await new Promise<void>(r => indexer.listen(0, '127.0.0.1', () => r()));
const base = `http://127.0.0.1:${(indexer.address() as AddressInfo).port}`;
after(() => indexer.close());

const START = Date.parse('2026-12-20T12:00:00Z');
let now = START;
/** Time goes by: the timers that came due run. */
const pass = (ms: number) => { now += ms; mock.timers.tick(ms); };
/** Whether the NZB is still in memory. Asking drops one that is too old, so it is asked as at `START`, when none is. */
const inMemory = (url: string): boolean => {
  const at = now;
  now = START;
  try { return getCachedNzbContent(url) !== undefined; } finally { now = at; }
};
const urls = (n: number) => Array.from({ length: n }, (_, i) => `http://indexer.test/${i}.nzb`);

let timers = 0; // every timer set
beforeEach(() => {
  now = START;
  mock.timers.enable({ apis: ['setTimeout'] });
  mock.method(Date, 'now', () => now);
  const faked = globalThis.setTimeout;
  timers = 0;
  mock.method(globalThis, 'setTimeout', ((...args: Parameters<typeof setTimeout>) => { timers++; return faked(...args); }) as typeof setTimeout);
});
afterEach(() => {
  pass(2 * TEN_MINUTES); // nothing is left for the next test
  mock.restoreAll();
  mock.timers.reset();
});

test('an NZB stays in memory up to its 10 minutes and then leaves by itself, with nothing asked or added', () => {
  const [url] = urls(1);
  cacheNzbContent(url, NZB);
  pass(TEN_MINUTES - 1);
  assert.equal(inMemory(url), true, 'just before');
  pass(1);
  assert.equal(inMemory(url), true, 'at 10 minutes');
  pass(1);
  assert.equal(inMemory(url), false, 'just after');
});

test('each NZB leaves at its own 10 minutes, and one stored again starts anew', () => {
  const [a, b, c] = urls(3);
  cacheNzbContent(a, NZB);
  cacheNzbContent(b, NZB);
  pass(240_000);
  cacheNzbContent(c, NZB);
  cacheNzbContent(a, NZB);
  pass(TEN_MINUTES - 240_000 + 1);
  assert.deepEqual([a, b, c].map(inMemory), [true, false, true]);
  pass(240_000);
  assert.deepEqual([a, b, c].map(inMemory), [false, false, false]);
});

test('49 and 50 NZBs are all kept; the 51st pushes out the oldest alone', () => {
  const all = urls(51);
  const kept = () => all.filter(inMemory).length;
  for (const url of all.slice(0, 49)) { cacheNzbContent(url, NZB); pass(1); }
  assert.equal(kept(), 49);
  cacheNzbContent(all[49], NZB);
  assert.equal(kept(), 50);
  pass(1);
  cacheNzbContent(all[50], NZB);
  assert.equal(kept(), 50);
  assert.equal(inMemory(all[0]), false, 'the oldest');
  pass(TEN_MINUTES + 1);
  assert.equal(kept(), 0);
});

test('an NZB stored again while 50 are kept pushes none out', () => {
  const all = urls(50);
  for (const url of all) { cacheNzbContent(url, NZB); pass(1); }
  cacheNzbContent(all[49], NZB);
  assert.equal(all.filter(inMemory).length, 50);
});

test('one timer serves them all, and none is set once the last NZB has left', () => {
  for (const url of urls(200)) cacheNzbContent(url, NZB);
  assert.equal(timers, 1);
  pass(TEN_MINUTES + 1);
  assert.equal(timers, 1, 'not set again for nothing');
  cacheNzbContent(urls(1)[0], NZB);
  assert.equal(timers, 2, 'set again for the next NZB');
});

test('a grab reuses the NZB through its 10 minutes and asks the indexer again only after', async () => {
  const url = `${base}/reuse.nzb`;
  const grab = () => grabNzb(url, 'Grab Test', undefined, '', 'FakeIndexer');
  await captureLogs(async () => {
    await walkGrab(url, 'Grab Test', '', 'FakeIndexer');
    pass(TEN_MINUTES);
    assert.equal(await grab(), NZB);
    assert.equal(grabs.length, 1, 'reused at 10 minutes');
    pass(1);
    assert.equal(inMemory(url), false, 'gone before anyone asks');
    assert.equal(await grab(), NZB);
    assert.equal(grabs.length, 2, 'asked again after');
  });
});

test('node ends by itself with an NZB still in memory', () => {
  const cache = new URL('../../src/health/nzbContentCache.ts', import.meta.url).href;
  const run = spawnSync(process.execPath, ['--import', 'tsx', '--input-type=module', '-e',
    `const { cacheNzbContent } = await import(${JSON.stringify(cache)}); cacheNzbContent('http://indexer.test/a.nzb', '<nzb></nzb>'); console.log('stored');`],
  { encoding: 'utf8', timeout: 60_000 });
  assert.equal(run.stdout.trim(), 'stored', run.stderr);
  assert.equal(run.signal, null, 'stopped by the time limit: the timer kept node alive');
  assert.equal(run.status, 0, run.stderr);
});

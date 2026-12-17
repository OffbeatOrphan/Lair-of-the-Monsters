/** The Head start recorder's child (#1035), tools/brain/headstart/record.ts: which copies it fetches, what it keeps of a
 *  candidate, and whose fault a failed grab is. The whole path is tools/brain/test_headstart_record.py's. */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { copiesToFetch, faultOf, noteAnswers, ownWords, shuffled, sourceIds, withoutLinks } from '../../tools/brain/headstart/record.js';
import { grabNzb, LinkGoneError } from '../../src/backends/nzbGrab.js';
import { isSourceFailure } from '../../src/backends/types.js';
import type { RegenerationCandidate } from '../../src/play/types.js';
import { sureFirst } from '../../src/parsers/searchFlow.js';
import { sourcesOf } from '../../src/play/sourceMemory.js';

const APP = { sureFirst, sourcesOf };
const candidate = (title: string, on: string[], more: Partial<RegenerationCandidate> = {}): RegenerationCandidate => {
  const sources = on.map(indexerName => ({ nzbUrl: `http://127.0.0.1:9/${indexerName}/nzb/${title}`, title, indexerName, size: 5 }));
  return { ...sources[0], flow: 'sure', sources, ...more };
};

test('the copies: what the hunt begins at once, then the whole list in its order, sure before maybe, each indexer its first', () => {
  const maybe = { flow: 'maybe' as const };
  const whole = [
    candidate('a', ['One', 'Two']), candidate('m', ['One'], maybe), candidate('c', ['Two']), candidate('d', ['Two', 'One']),
    candidate('e', ['One']), candidate('f', ['Three']), candidate('n', ['Three'], maybe),
  ];
  const got = (list: RegenerationCandidate[], depths: Record<string, number>, inFlight = 2) => copiesToFetch(list, whole, inFlight, depths, sourceIds().idOf, APP).map(c => `${c.indexer} ${c.title}`);
  assert.deepEqual(got(whole, { One: 2, Two: 1, Three: 2 }), ['One a', 'Two a', 'One d', 'Three f', 'Three n'], 'the maybe last');
  // The first answer held one sure copy and the maybe: the app tries both before the rest comes, so the maybe is recorded first.
  assert.deepEqual(got([candidate('e', ['One']), candidate('m', ['One'], maybe)], { One: 2, Two: 1 }), ['One e', 'One m', 'Two a']);
  assert.deepEqual(got([candidate('m', ['One'], maybe), candidate('a', ['One'])], { One: 3, Two: 1 }, 1), ['One a', 'Two a', 'One d', 'One e'], 'one try at once: the sure one; its other Source too');
  assert.equal(copiesToFetch(whole, whole, 3, { One: 9 }, sourceIds().idOf, APP)[0].alsoOn[0], 'Two');
});

test('a candidate is kept whole, its links ids that stay the same, its exit IP left out', () => {
  const { idOf, kept } = sourceIds();
  const c = candidate('a', ['One', 'Two'], { searchExitIp: 'hash', flowWhy: 'fits', listedLast: true });
  c.sources![1].searchExitIp = 'hash';
  const got = kept(c);
  assert.deepEqual(got, {
    nzbUrl: 'One/1', title: 'a', indexerName: 'One', size: 5, flow: 'sure', flowWhy: 'fits', listedLast: true,
    sources: [{ nzbUrl: 'One/1', title: 'a', indexerName: 'One', size: 5 }, { nzbUrl: 'Two/1', title: 'a', indexerName: 'Two', size: 5 }],
  });
  assert.deepEqual(kept(c), got);
  assert.equal(idOf(c.nzbUrl, 'One'), 'One/1');
  assert.equal(kept(candidate('b', ['One'])).nzbUrl, 'One/2');
});

test('a failed grab: gone, bad and slow are the copy\'s, every refusal nobody\'s', async t => {
  const server = http.createServer((req, res) => {
    if (req.url === '/hangs') { res.write('<nzb'); return; }
    const [status, body] = ({
      '/gone': [404, ''], '/code300': [200, '<error code="300" description="No such item"/>'], '/half': [200, '<?xml version="1.0"?><nzb><file>'], '/page': [200, '<html>Down for maintenance</html>'], '/empty': [200, ''],
      '/json': [200, '{"error":{"@attributes":{"code":"102","description":"Insufficient privileges"}}}'], '/pay': [402, ''], '/asked-wrong': [400, ''], '/limit': [429, ''],
      '/down': [503, ''], '/refused': [403, ''], '/code500': [200, '<error code="500" description="Request limit reached"/>'],
    } as Record<string, [number, string]>)[req.url!];
    res.writeHead(status); res.end(body);
  });
  await new Promise<void>(r => { server.listen(0, '127.0.0.1', r); });
  t.after(() => { server.closeAllConnections(); server.close(); });
  const at = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const answers = noteAnswers(at);
  t.after(answers.stop);
  const fault = (path: string) => grabNzb(at + path, 'x', 1000, '', 'One').then(() => assert.fail('it was fetched'), err => faultOf(err, answers.of(at + path), LinkGoneError, isSourceFailure));
  assert.deepEqual([await fault('/gone'), await fault('/code300'), await fault('/half'), await fault('/hangs')], ['gone', 'gone', 'bad', 'slow']);
  for (const path of ['/limit', '/down', '/refused', '/code500']) assert.equal(await fault(path), undefined, path);
  for (const path of ['/page', '/empty', '/json', '/pay', '/asked-wrong']) assert.equal(await fault(path), 'no NZB', path);
  // What an indexer says in its own words may name the account: only its code is kept.
  const said = (path: string) => grabNzb(at + path, 'x', 1000, '', 'One').then(() => '', err => ownWords(err.message));
  for (const path of ['/code300', '/code500']) assert.match(await said(path), /code [35]00/);
  for (const path of ['/code300', '/code500']) assert.doesNotMatch(await said(path), /No such|reached/);
});

test('the order of the copies goes by the title\'s seed, and no text keeps a link', () => {
  const list = [1, 2, 3, 4, 5, 6, 7, 8];
  assert.deepEqual(shuffled(list, 5), shuffled(list, 5));
  assert.notDeepEqual(shuffled(list, 5), shuffled(list, 6));
  assert.deepEqual([...shuffled(list, 5)].sort(), list);
  assert.equal(new Set([...Array(200).keys()].map(seed => shuffled(['a', 'b', 'c'], seed)[0])).size, 3);
  assert.equal(withoutLinks('from http://h/x?apikey=k now'), 'from <link> now');
});

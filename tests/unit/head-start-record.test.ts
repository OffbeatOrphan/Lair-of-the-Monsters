/** The Head start recorder's child (#1035), tools/brain/headstart/record.ts: which copies it fetches, what it keeps of a
 *  candidate, and whose fault a failed grab is. The whole path is tools/brain/test_headstart_record.py's. */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { copiesToFetch, faultOf, shuffled, sourceIds, withoutLinks } from '../../tools/brain/headstart/record.js';
import { grabNzb, LinkGoneError } from '../../src/backends/nzbGrab.js';
import { isSourceFailure } from '../../src/backends/types.js';
import type { RegenerationCandidate } from '../../src/play/types.js';

const candidate = (title: string, on: string[], more: Partial<RegenerationCandidate> = {}): RegenerationCandidate => {
  const sources = on.map(indexerName => ({ nzbUrl: `http://127.0.0.1:9/${indexerName}/nzb/${title}`, title, indexerName, size: 5 }));
  return { ...sources[0], flow: 'sure', sources, ...more };
};

test('the copies: of the whole list, each indexer its first sure Sources', () => {
  const whole = [
    candidate('a', ['One', 'Two']), candidate('b', ['One'], { flow: 'maybe' }), candidate('c', ['Two']), candidate('d', ['Two', 'One']),
    candidate('e', ['One']), candidate('f', ['Three']),
  ];
  const { idOf } = sourceIds();
  const got = copiesToFetch(whole, { One: 2, Two: 1 }, idOf);
  assert.deepEqual(got.map(c => [c.id, c.title, c.alsoOn]), [['One/1', 'a', ['Two']], ['Two/1', 'a', ['One']], ['One/2', 'd', ['Two']]]);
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
      '/gone': [404, ''], '/code300': [200, '<error code="300" description="No such item"/>'], '/bad': [200, 'no nzb'], '/limit': [429, ''],
      '/down': [503, ''], '/refused': [403, ''], '/code500': [200, '<error code="500" description="Request limit reached"/>'],
    } as Record<string, [number, string]>)[req.url!];
    res.writeHead(status); res.end(body);
  });
  await new Promise<void>(r => { server.listen(0, '127.0.0.1', r); });
  t.after(() => { server.closeAllConnections(); server.close(); });
  const at = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const fault = (path: string) => grabNzb(at + path, 'x', 1000, '', 'One').then(() => assert.fail('it was fetched'), err => faultOf(err, LinkGoneError, isSourceFailure));
  assert.deepEqual([await fault('/gone'), await fault('/code300'), await fault('/bad'), await fault('/hangs')], ['gone', 'gone', 'bad', 'slow']);
  for (const path of ['/limit', '/down', '/refused', '/code500']) assert.equal(await fault(path), undefined, path);
});

test('the order of the copies goes by the title\'s seed, and no text keeps a link', () => {
  const list = [1, 2, 3, 4, 5, 6, 7, 8];
  assert.deepEqual(shuffled(list, 5), shuffled(list, 5));
  assert.notDeepEqual(shuffled(list, 5), shuffled(list, 6));
  assert.deepEqual([...shuffled(list, 5)].sort(), list);
  assert.equal(new Set([...Array(200).keys()].map(seed => shuffled(['a', 'b', 'c'], seed)[0])).size, 3);
  assert.equal(withoutLinks('from http://h/x?apikey=k now'), 'from <link> now');
});

// A 7z's end header is read from the archive's last article first, and the one before it when the header or the
// packed header data it points to reach back there; the last 25 articles are read only when those give no answer
// (#803). On real archives from 7-Zip (tests/fixtures/archives/make.sh), through the 7z parser and the health
// check, with a fake news server that counts the articles read.
// Run: node --import tsx --test tests/unit/seven-zip-tail-read.test.ts
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { download7zEndMetadata } from '../../src/archive/sevenZipParser.ts';
import { startFakeNntp } from '../integration/parity/fake-nntp.mjs';
import { archiveFixture } from './health-nzb.ts';

const servers: Array<{ close(): Promise<void> }> = [];
after(async () => { for (const s of servers) await s.close(); });

/** `data` cut into `count` articles: the last `last` bytes long, the others of one size. */
function articles(data: Buffer, count: number, last: number): Buffer[] {
  const size = Math.ceil((data.length - last) / (count - 1));
  const pieces = Array.from({ length: count - 1 }, (_, i) => data.subarray(i * size, Math.min((i + 1) * size, data.length - last)));
  assert.ok(pieces.every(p => p.length > 0), 'every article holds bytes');
  return [...pieces, data.subarray(data.length - last)];
}

/** The 7z end header read as the health check reads it, from `parts` posted as articles 1, 2, ... in order:
 *  the result and the numbers of the articles whose bodies were read. */
async function readEnd(parts: Buffer[], password?: string) {
  const tag = `a${servers.length}`;
  const news = await startFakeNntp({ articles: new Map(parts.map((p, i) => [`${tag}-${i + 1}@fake`, p])) });
  servers.push(news);
  const segments = parts.map((p, i) => ({ messageId: `${tag}-${i + 1}@fake`, bytes: p.length, number: i + 1 }));
  const info = await download7zEndMetadata(Buffer.concat(parts.slice(0, 3)), segments, news.provider(), undefined, password);
  const read = news.state.reads.map((id: string) => Number(id.slice(tag.length + 1, -'@fake'.length)));
  return { info, read };
}

const filesOfStoredPackedHeader = ['Movie.mkv', ...Array.from({ length: 30 }, (_, i) => `Extra${String(i + 1).padStart(2, '0')}.txt`)].sort();

test('a 7z whose end header and its packed data are in the last article is read from that article alone', async () => {
  const { info, read } = await readEnd(articles(archiveFixture('stored-packed-header.7z'), 30, 600));
  assert.deepEqual(info?.files.map(f => f.name).sort(), filesOfStoredPackedHeader);
  assert.equal(info?.compression, 'stored');
  assert.deepEqual(read, [30]);
});

test('a 7z whose packed header data starts in the article before a last one of 300 bytes is read from those two', async () => {
  // stored-packed-header.7z's packed header starts 458 bytes from its end: before the last 300, in the 231 before.
  const { info, read } = await readEnd(articles(archiveFixture('stored-packed-header.7z'), 20, 300));
  assert.deepEqual(info?.files.map(f => f.name).sort(), filesOfStoredPackedHeader);
  assert.equal(info?.compression, 'stored');
  assert.deepEqual(read, [20, 19]);
});

test('a 7z whose end header itself starts in the article before the last is read from those two', async () => {
  // Its end header is 35 bytes: a last article of 20 bytes holds only its end.
  const { info, read } = await readEnd(articles(archiveFixture('stored-packed-header.7z'), 10, 20));
  assert.deepEqual(info?.files.map(f => f.name).sort(), filesOfStoredPackedHeader);
  assert.deepEqual(read, [10, 9]);
});

/** The numbers from `first` to `last`. */
const range = (first: number, last: number) => Array.from({ length: last - first + 1 }, (_, i) => first + i);
const ascending = (read: number[]) => [...read].sort((a, b) => a - b);

test('a 7z whose start header misplaces its end header (as an obfuscated one) is read from the last 25 articles, each once', async () => {
  // NextHeaderSize says 64 bytes more than the header has: where it puts the header is packed header data, so
  // only the full read's scan finds the header.
  const data = Buffer.from(archiveFixture('stored-packed-header.7z'));
  const size = Number(data.readBigUInt64LE(20));
  data.writeBigUInt64LE(BigInt(size + 64), 20);
  assert.ok(![0x17, 0x01].includes(data[data.length - size - 64]), 'no header byte where the start header points');
  const { info, read } = await readEnd(articles(data, 30, 600));
  assert.deepEqual(info?.files.map(f => f.name).sort(), filesOfStoredPackedHeader, 'as the last 25 read it before #803');
  assert.equal(info?.compression, 'stored');
  assert.deepEqual(ascending(read), range(6, 30));
});

test('a 7z whose packed header data reaches back three articles is read from the last 25', async () => {
  // Its packed header starts 458 bytes from its end: articles of 152 bytes put it three back.
  const { info, read } = await readEnd(articles(archiveFixture('stored-packed-header.7z'), 30, 300));
  assert.deepEqual(info?.files.map(f => f.name).sort(), filesOfStoredPackedHeader);
  assert.deepEqual(ascending(read), range(6, 30));
});

test('a 7z whose header is locked is read from its last article with the NZB\'s password', async () => {
  const { info, read } = await readEnd(articles(archiveFixture('encrypted-packed-header.7z'), 30, 600), 'secret');
  assert.deepEqual(info?.files.map(f => f.name).sort(), ['Extra01.txt', 'Movie.mkv']);
  assert.equal(info?.passwordProven, true);
  assert.deepEqual(read, [30]);
});

test('a 7z whose header is locked and with no password is read from its last article: locked', async () => {
  const { info, read } = await readEnd(articles(archiveFixture('encrypted-packed-header.7z'), 30, 600));
  assert.deepEqual(info?.files, []);
  assert.equal(info?.encrypted, true);
  assert.deepEqual(read, [30]);
});

test('a 7z whose header is locked and a password that does not open it is read from the last 25: locked', async () => {
  const { info, read } = await readEnd(articles(archiveFixture('encrypted-packed-header.7z'), 30, 600), 'not-it');
  assert.deepEqual(info?.files, []);
  assert.equal(info?.encrypted, true);
  assert.notEqual(info?.passwordProven, true);
  assert.deepEqual(ascending(read), range(6, 30));
});

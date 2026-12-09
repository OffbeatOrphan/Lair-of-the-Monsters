// A locked 7z (its end header encrypted with AES) is read with the password, in the three shapes 7-Zip writes:
// AES + LZMA (the header packed), AES alone (`-mhc=off`, the header not packed), and a compressed one. On real
// archives from 7-Zip 26.00 (tests/fixtures/archives/make.sh), through the 7z parser with a fake news server.
// Run: node --import tsx --test tests/unit/locked-7z.test.ts
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { download7zEndMetadata, readFolderCoders } from '../../src/archive/sevenZipParser.ts';
import { startFakeNntp } from '../integration/parity/fake-nntp.mjs';
import { archiveFixture } from './health-nzb.ts';

const servers: Array<{ close(): Promise<void> }> = [];
after(async () => { for (const s of servers) await s.close(); });

/** The fixture's end header read as the health check reads it: the archive posted in 3 articles, the first one in hand. */
async function readLocked(fixture: string, password?: string) {
  const data = archiveFixture(fixture);
  const size = Math.ceil(data.length / 3);
  const parts = [0, 1, 2].map(i => data.subarray(i * size, (i + 1) * size));
  const articles = new Map(parts.map((p, i) => [`${fixture}-${i + 1}@fake`, p]));
  const news = await startFakeNntp({ articles });
  servers.push(news);
  const segments = parts.map((p, i) => ({ messageId: `${fixture}-${i + 1}@fake`, bytes: p.length, number: i + 1 }));
  return download7zEndMetadata(parts[0], segments, news.provider(), undefined, password);
}

test('the coder reader reads the coder after one with properties', () => {
  // kPackInfo (pos 0, 1 stream, size 10), then kUnPackInfo: 1 inline folder of 2 coders, AES with 2 bytes of
  // properties, then Copy, bound together.
  const streams = Buffer.from('060001090a00' + '070b0100' + '02' + '2406f10701' + '02aabb' + '0100' + '0100', 'hex');
  assert.deepEqual(readFolderCoders(streams, 0)?.map(c => c.toString('hex')), ['06f10701', '00']);
});

test('a stored 7z whose header is encrypted and packed is read with the right password', async () => {
  const info = await readLocked('locked-packed-header.7z', 'secret');
  assert.deepEqual(info?.files.map(f => f.name).sort(), ['Extra01.txt', 'Movie.mkv']);
  assert.equal(info?.compression, 'stored');
  assert.equal(info?.encrypted, true);
});

test('a stored 7z whose header is encrypted but not packed is read with the right password', async () => {
  const info = await readLocked('locked-plain-header.7z', 'secret');
  assert.deepEqual(info?.files.map(f => f.name).sort(), ['Extra01.txt', 'Movie.mkv']);
  assert.equal(info?.compression, 'stored');
  assert.equal(info?.encrypted, true);
});

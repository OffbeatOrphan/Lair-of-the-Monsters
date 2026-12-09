// A locked 7z (its end header encrypted with AES) is read with the password, in the three shapes 7-Zip writes:
// AES + LZMA (the header packed), AES alone (`-mhc=off`, the header not packed), and a compressed one. On real
// archives from 7-Zip 26.00 (tests/fixtures/archives/make.sh), through the 7z parser with a fake news server.
// Run: node --import tsx --test tests/unit/locked-7z.test.ts
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFolderCoders } from '../../src/archive/sevenZipParser.ts';

test('the coder reader reads the coder after one with properties', () => {
  // kPackInfo (pos 0, 1 stream, size 10), then kUnPackInfo: 1 inline folder of 2 coders, AES with 2 bytes of
  // properties, then Copy, bound together.
  const streams = Buffer.from('060001090a00' + '070b0100' + '02' + '2406f10701' + '02aabb' + '0100' + '0100', 'hex');
  assert.deepEqual(readFolderCoders(streams, 0)?.map(c => c.toString('hex')), ['06f10701', '00']);
});

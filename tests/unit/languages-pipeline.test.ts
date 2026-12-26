// Languages pipeline (#1354): audio & subtitle languages from Newznab indexers and the title's
// original language travel through search, cross-indexer release merging, deduplication, the list's
// rule/order, saved search cache hits, and restart persistence in regeneration groups — with zero
// extra requests to indexers or title services, and backward compatibility with pre-change data.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/languages-pipeline.test.ts
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import { parseNewznabXmlWithMeta } from '../../src/parsers/newznabClient.ts';
import { kaijuSearch, type SearchContext } from '../../src/addon/searchOrchestrator.ts';
import { mergeFound } from '../../src/addon/kaijuSearch.ts';
import { deduplicateByIndexerContent, deduplicateByUrl } from '../../src/addon/dedup.ts';
import { listRuleOf } from './list-rule-of.ts';
import { rss, quiet, plainSettings, twoIndexers } from './fake-indexers.ts';

beforeEach(plainSettings);

const GB = 1_000_000_000;

function langItem(title: string, guid: string, size: number, extraAttrs: [string, string][] = []): string {
  const attrs = extraAttrs
    .map(([k, v]) => `<newznab:attr name="${k}" value="${v}"/>`)
    .join('');
  return `<item><title>${title}</title><guid>${guid}</guid><link>@@STANDIN@@/getnzb/${guid}.nzb</link>`
    + `<pubDate>Mon, 01 Jan 2024 00:00:00 +0000</pubDate>`
    + `<newznab:attr name="size" value="${size}"/>${attrs}</item>`;
}

async function wholeSearch(ctx: SearchContext) {
  const answer = await kaijuSearch(ctx, listRuleOf(ctx));
  return answer.late ? await answer.late : answer;
}

test('Newznab XML keeps every audio language and subtitle attribute (repeated and comma-separated, deduplicated)', async () => {
  const xml = rss([
    langItem('Lantern.Harbor.2024.2160p.REMUX.HEVC-SYNTH', 'lh-1', 42 * GB, [
      ['language', 'English'],
      ['language', 'Japanese'],
      ['language', 'english'],
      ['subs', 'English'],
      ['subs', 'French (FR), Spanish (Latin America)'],
      ['subs', ''],
      ['subs', 'english'],
    ]),
    langItem('Lantern.Harbor.2024.1080p.WEB-DL.H264-PLAIN', 'lh-2', 4 * GB),
  ]);

  const { results } = await parseNewznabXmlWithMeta(xml);
  assert.equal(results.length, 2);
  assert.deepEqual(results[0].indexerLanguages, ['English', 'Japanese']);
  assert.deepEqual(results[0].indexerSubtitles, ['English', 'French (FR)', 'Spanish (Latin America)']);
  assert.equal(results[1].indexerLanguages, undefined);
  assert.equal(results[1].indexerSubtitles, undefined);
});

test('a release found on two indexers keeps the audio and subtitle languages either one sent', async () => {
  const ctx: SearchContext = { type: 'movie', imdbId: 'tt9954001', title: 'Lantern Harbor', year: '2024', isAnime: false };
  const releaseA = 'Lantern.Harbor.2024.2160p.REMUX.HEVC-SYNTH';
  const releaseB = 'Lantern.Harbor.2024.1080p.BluRay.x264-FICTION';

  await twoIndexers(
    rss([
      // Indexer 1 sends no languages for releaseA, and English audio + English subs for releaseB.
      langItem(releaseA, 'idx1-a', 40 * GB),
      langItem(releaseB, 'idx1-b', 12 * GB, [
        ['language', 'English'],
        ['subs', 'English'],
      ]),
    ]),
    rss([
      // Indexer 2 sends Japanese/English audio + English/French subs for releaseA,
      // and adds Japanese audio + Spanish (Latin America) subs for releaseB.
      langItem(releaseA, 'idx2-a', 40 * GB + 50_000_000, [
        ['language', 'Japanese'],
        ['language', 'English'],
        ['subs', 'English'],
        ['subs', 'French'],
      ]),
      langItem(releaseB, 'idx2-b', 12 * GB, [
        ['language', 'English'],
        ['language', 'Japanese'],
        ['subs', 'Spanish (Latin America)'],
      ]),
    ]),
  );

  const { indexer } = await quiet(() => wholeSearch(ctx));
  const mergedA = indexer.find(r => r.title === releaseA);
  const mergedB = indexer.find(r => r.title === releaseB);
  assert.ok(mergedA, 'releaseA merged across indexers');
  assert.equal(mergedA.sources.length, 2);
  assert.deepEqual(mergedA.indexerLanguages, ['Japanese', 'English']);
  assert.deepEqual(mergedA.indexerSubtitles, ['English', 'French']);

  assert.ok(mergedB, 'releaseB merged across indexers');
  assert.equal(mergedB.sources.length, 2);
  assert.deepEqual(mergedB.indexerLanguages, ['English', 'Japanese']);
  assert.deepEqual(mergedB.indexerSubtitles, ['English', 'Spanish (Latin America)']);
});

test('mergeFound, deduplicateByIndexerContent, and deduplicateByUrl preserve languages from either duplicate', () => {
  const base = {
    title: 'Copper.Tide.S02E05.1080p.WEB-DL.H264-FICTION',
    size: 2 * GB,
    pubDate: 'Mon, 01 Jan 2024 00:00:00 +0000',
    indexerName: 'AlphaIdx',
  };

  // mergeFound across two search ways on the same indexer
  const found = mergeFound([
    { ...base, link: 'http://127.0.0.1/id-1.nzb', foundBy: ['id:imdb' as const], indexerLanguages: ['English'] },
    { ...base, link: 'http://127.0.0.1/name-1.nzb', foundBy: ['name:main:season' as const], indexerLanguages: ['French'], indexerSubtitles: ['English', 'German'] },
  ]);
  assert.equal(found.length, 1);
  assert.deepEqual(found[0].indexerLanguages, ['English', 'French']);
  assert.deepEqual(found[0].indexerSubtitles, ['English', 'German']);

  // deduplicateByIndexerContent merges languages onto the kept entry
  const contentDeduped = deduplicateByIndexerContent([
    { ...base, link: 'http://127.0.0.1/a.nzb' },
    { ...base, link: 'http://127.0.0.1/b.nzb', indexerLanguages: ['Korean'], indexerSubtitles: ['English'] },
  ]);
  assert.equal(contentDeduped.length, 1);
  assert.deepEqual(contentDeduped[0].indexerLanguages, ['Korean']);
  assert.deepEqual(contentDeduped[0].indexerSubtitles, ['English']);

  // deduplicateByUrl merges languages onto the kept entry
  const urlDeduped = deduplicateByUrl([
    { ...base, link: 'http://127.0.0.1/same.nzb', indexerLanguages: ['Spanish'] },
    { ...base, link: 'http://127.0.0.1/same.nzb', indexerLanguages: ['English'], indexerSubtitles: ['French'] },
  ]);
  assert.equal(urlDeduped.length, 1);
  assert.deepEqual(urlDeduped[0].indexerLanguages, ['Spanish', 'English']);
  assert.deepEqual(urlDeduped[0].indexerSubtitles, ['French']);
});

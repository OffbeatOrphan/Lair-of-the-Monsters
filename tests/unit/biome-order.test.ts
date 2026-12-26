// The order of a Biome: made-up releases and a person's answers in, the list out, and what never plays left out.
// Each test names the releases by what sets them apart; everything else about them is the same.
import test from 'node:test';
import assert from 'node:assert/strict';
import { inOrder, type ListedRelease, type TitleToOrder } from '../../src/biome/order.ts';
import type { BiomePicks, ReleaseFacts } from '../../src/biome/picks.ts';

const GB = 1e9;
const NEVER = { cinema: false, threeD: false, burnedIn: false, aiUpscale: false, badlyMade: false };
/** An English speaker who takes anything, but no dub and no last resort. */
const ANYTHING: BiomePicks = {
  languages: [['en']], foreign: 'original', dubs: false, sharpness: [], source: [], service: [], color: [], extras: [],
  maxGbPerHour: null, lastResort: NEVER, holdOn: 'sharpness',
};
const picks = (over: Partial<BiomePicks> = {}): BiomePicks => ({ ...ANYTHING, ...over });

const PLAIN: ReleaseFacts = {
  languages: [], severalLanguages: false, dubbed: false, subtitles: [], sharpness: '1080p', source: 'web', color: 'sdr',
  hybrid: false, imax: false, longer: false, atmos: false, trusted: false,
  cinema: false, threeD: false, burnedIn: false, aiUpscale: false, badlyMade: false,
};
const release = (name: string, facts: Partial<ReleaseFacts> = {}, gb = 10): ListedRelease =>
  ({ name, size: gb * GB, facts: { ...PLAIN, ...facts } });

const ENGLISH: TitleToOrder = { originalLanguage: 'en', minutes: 120 };
const JAPANESE: TitleToOrder = { originalLanguage: 'ja', minutes: 120 };

/** The list's names. Every list is asked for twice, the second time with the releases the other way round: the order
 *  may not depend on how they came in. */
function list(releases: ListedRelease[], answers: BiomePicks, title = ENGLISH): string[] {
  const names = inOrder(releases, answers, title).map((r) => r.name);
  assert.deepEqual(inOrder([...releases].reverse(), answers, title).map((r) => r.name), names, 'the same list whichever way the releases came in');
  return names;
}

// ── Language ─────────────────────────────────────────────────────────

const SPOKEN = [
  release('says french', { languages: ['fr'] }),
  release('says german', { languages: ['de'] }),
  release('says english', { languages: ['en'] }),
  release('says japanese', { languages: ['ja'] }),
];

test('original wanted: the original language first, then the person\'s languages by level, then the others', () => {
  assert.deepEqual(list(SPOKEN, picks({ dubs: true, languages: [['en'], ['de']] }), JAPANESE),
    ['says japanese', 'says english', 'says german', 'says french']);
});

test('dubbed wanted: the person\'s languages by level, then the original, then the others', () => {
  assert.deepEqual(list(SPOKEN, picks({ foreign: 'dubbed', languages: [['en'], ['de']] }), JAPANESE),
    ['says english', 'says german', 'says japanese', 'says french']);
});

test('two languages on one level are equally good: the bigger file goes first', () => {
  const both = [release('english', { languages: ['en'] }, 10), release('german', { languages: ['de'] }, 20)];
  assert.deepEqual(list(both, picks({ foreign: 'dubbed', languages: [['en', 'de']] }), JAPANESE), ['german', 'english']);
  assert.deepEqual(list(both, picks({ foreign: 'dubbed', languages: [['en'], ['de']] }), JAPANESE), ['english', 'german']);
});

test('a dub is left out when the original is wanted and dubs are off', () => {
  assert.deepEqual(list(SPOKEN, picks(), JAPANESE), ['says japanese']);
  assert.deepEqual(list([release('dubbed, no language said', { dubbed: true }), release('says nothing')], picks(), JAPANESE), ['says nothing']);
  assert.deepEqual(list([release('dubbed, with the original', { dubbed: true, languages: ['ja', 'en'] })], picks(), JAPANESE), ['dubbed, with the original']);
});

test('a dub that says no language comes after every one that does, when dubs may play', () => {
  const found = [release('dubbed, no language said', { dubbed: true }, 30), release('says english', { languages: ['en'] }), release('says nothing')];
  assert.deepEqual(list(found, picks({ dubs: true }), JAPANESE), ['says nothing', 'says english', 'dubbed, no language said']);
  assert.deepEqual(list(found, picks({ foreign: 'dubbed' }), JAPANESE), ['says english', 'says nothing', 'dubbed, no language said']);
});

test('a name that says no language counts as the original', () => {
  const found = [release('says nothing', {}, 20), release('says japanese', { languages: ['ja'] }, 10), release('says english', { languages: ['en'] }, 30)];
  assert.deepEqual(list(found, picks({ dubs: true }), JAPANESE), ['says nothing', 'says japanese', 'says english']);
  assert.deepEqual(list(found, picks({ foreign: 'dubbed' }), JAPANESE), ['says english', 'says nothing', 'says japanese']);
});

test('several languages without names has the original; with dubbed wanted it comes just after the first language', () => {
  const found = [release('several', { severalLanguages: true }, 20), release('says japanese', { languages: ['ja'] }, 10),
    release('says english', { languages: ['en'] }, 5), release('says german', { languages: ['de'] }, 30)];
  assert.deepEqual(list(found, picks(), JAPANESE), ['several', 'says japanese']);
  assert.deepEqual(list(found, picks({ foreign: 'dubbed', languages: [['en'], ['de']] }), JAPANESE),
    ['says english', 'several', 'says german', 'says japanese']);
});

test('several languages is as good as the first when the title is in the person\'s own language', () => {
  const found = [release('several', { severalLanguages: true }, 20), release('says english', { languages: ['en'] }, 10)];
  assert.deepEqual(list(found, picks({ foreign: 'dubbed' }), ENGLISH), ['several', 'says english']);
});

test('several languages with only another one named still holds the original', () => {
  const found = [release('german and more', { languages: ['de'], severalLanguages: true }), release('says german', { languages: ['de'] })];
  assert.deepEqual(list(found, picks(), ENGLISH), ['german and more']);
});

test('a title nobody knows the language of: only a name that says it is a dub is one', () => {
  const found = [release('says nothing', {}, 20), release('says english', { languages: ['en'] }, 10),
    release('says korean', { languages: ['ko'] }, 30), release('dubbed', { dubbed: true, languages: ['en'] }, 40)];
  assert.deepEqual(list(found, picks(), { minutes: 120 }), ['says nothing', 'says english', 'says korean']);
  assert.deepEqual(list(found, picks({ foreign: 'dubbed' }), { minutes: 120 }), ['dubbed', 'says english', 'says nothing', 'says korean']);
});

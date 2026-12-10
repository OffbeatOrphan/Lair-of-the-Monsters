// The hunt (walk.ts) and a Source clearly too short (#745): a Source more than 5% under the title's length on TMDB, with another
// Source checked beside it more than 5% longer, goes last: after every other Source of the list, never marked dead,
// played when nothing else plays. Copies within 5% of each other are the same cut and keep their order; a lone short
// Source plays, the backup indexers not asked first; an unknown length never moves a Source down. The adapter's side (the length read, TMDB's number in
// the play context) is tested through a press in tests/integration/short-file-last.mjs.
// Run: node --import tsx --test tests/unit/walk-short-last.test.ts
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { Walk, type WalkDecision } from '../../src/play/walk.ts';

/** The Mandalorian and Grogu on 2026-12-08: TMDB says 132 min; RiSEHD's file runs 121.5, two other releases 132.1. */
const TMDB = 132 * 60, SHORT = 7290, FULL = 7926;

function walk(size: number, { length = TMDB as number | null, inFlight = 3 } = {}) {
  return new Walk({ size, inFlight, isDead: () => false, indexersOf: () => ['NinjaCentral'], hits: new Map(), ...(length ? { length } : {}) });
}
const kinds = (ds: WalkDecision[]) => ds.map(d => ('index' in d ? `${d.type} ${d.index}` : d.type));
/** Grab and check a Source: healthy, its video `length` seconds long (undefined: not read). */
const healthy = (w: Walk, index: number, length?: number) => {
  w.on({ type: 'grabbed', index });
  return w.on({ type: 'checked', index, verdict: 'healthy', ...(length !== undefined ? { length } : {}) });
};

test('a short Source with a longer one checked beside it is played only after the others, never marked dead', () => {
  const w = walk(3);
  assert.deepEqual(kinds(w.start()), ['grab 0', 'grab 1', 'grab 2']);
  const decisions: WalkDecision[] = [];
  const on = (ds: WalkDecision[]) => { decisions.push(...ds); return kinds(ds); };
  assert.deepEqual(on(healthy(w, 0, SHORT)), [], 'a Source under the title waits for the lengths of those checked beside it');
  assert.deepEqual(on(healthy(w, 1, FULL)), ['last 0', 'prepare 1'], 'a longer one beside it: it goes last');
  assert.deepEqual(on(healthy(w, 2, FULL)), []);
  assert.deepEqual(on(w.on({ type: 'prepareFailed', index: 1, badSource: true })), ['markDead 1', 'prepare 2']);
  assert.deepEqual(on(w.on({ type: 'prepareFailed', index: 2, badSource: false })), ['prepare 0'], 'nothing else plays: it plays');
  assert.deepEqual(on(w.on({ type: 'prepared', index: 0, videoPath: '/movies/m/f.mkv' })), ['settle 0']);
  assert.ok(!decisions.some(d => d.type === 'markDead' && d.index === 0), 'never marked dead');
  const last = decisions.find(d => d.type === 'last');
  assert.deepEqual(last, { type: 'last', index: 0, length: SHORT, longer: { index: 1, length: FULL } });
});

test('a short Source checked last of three still goes after the others', () => {
  const w = walk(3);
  w.start();
  assert.deepEqual(kinds(healthy(w, 1, FULL)), []);
  assert.deepEqual(kinds(healthy(w, 2, FULL)), []);
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), ['last 0', 'prepare 1']);
});

test('a short Source goes after the rest of the list too, and leaves its place to the next one', () => {
  const w = walk(5);
  assert.deepEqual(kinds(w.start()), ['grab 0', 'grab 1', 'grab 2']);
  healthy(w, 1, FULL);
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), ['last 0', 'grab 3', 'prepare 1'], 'its place goes to the next Source');
  w.on({ type: 'grabFailed', index: 2, badSource: true, refused: [] });
  w.on({ type: 'prepareFailed', index: 1, badSource: true });
  assert.deepEqual(kinds(healthy(w, 3, FULL)), ['prepare 3']);
  assert.deepEqual(kinds(w.on({ type: 'prepareFailed', index: 3, badSource: true })), ['markDead 3']);
  assert.deepEqual(kinds(healthy(w, 4)), ['prepare 4'], 'a Source of unknown length goes before it');
  assert.deepEqual(kinds(w.on({ type: 'prepareFailed', index: 4, badSource: true })), ['markDead 4', 'prepare 0']);
});

test('three Sources within 5% of each other, all over 5% under TMDB, play in their normal order', () => {
  const w = walk(3);
  w.start();
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), []);
  assert.deepEqual(kinds(healthy(w, 1, SHORT + 120)), []);
  assert.deepEqual(kinds(healthy(w, 2, SHORT - 60)), ['prepare 0'], 'the same cut: the first plays');
});

test('a lone short Source plays', () => {
  const w = walk(1);
  assert.deepEqual(kinds(w.start()), ['grab 0']);
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), ['prepare 0']);
});

test('an unknown length never moves a Source down', () => {
  const w = walk(3);
  w.start();
  healthy(w, 1, FULL);
  assert.deepEqual(kinds(healthy(w, 0)), ['prepare 0'], 'no length read: it plays in its place');
});

test('a Source the checks beside it could not measure plays in its place', () => {
  const w = walk(3);
  w.start();
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), []);
  assert.deepEqual(kinds(healthy(w, 1)), []);
  assert.deepEqual(kinds(w.on({ type: 'checked', index: 2, verdict: 'error' })), ['prepare 0']);
});

test('a Source within 5% of TMDB plays at once, whatever is checked beside it', () => {
  const w = walk(3);
  w.start();
  assert.deepEqual(kinds(healthy(w, 0, TMDB * 0.96)), ['prepare 0']);
});

test('with no TMDB number there is no length check', () => {
  const w = walk(3, { length: null });
  w.start();
  healthy(w, 1, FULL);
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), ['prepare 0']);
});

test('a Scrambled RAR set found short after Unscramble is given back and goes last; with nothing else left it plays', () => {
  const w = walk(2);
  w.start();
  assert.deepEqual(kinds(healthy(w, 1, FULL)), [], 'it waits for the set above it');
  assert.deepEqual(kinds(healthy(w, 0)), ['prepare 0'], 'the set: its length unknown until Unscramble');
  assert.equal(w.goesLast(0, SHORT), true, 'Unscramble read it short, a longer one beside it');
  assert.deepEqual(kinds(w.on({ type: 'tooShort', index: 0, length: SHORT })), ['last 0', 'prepare 1']);
  assert.deepEqual(kinds(w.on({ type: 'prepareFailed', index: 1, badSource: true })), ['markDead 1', 'prepare 0']);
  assert.equal(w.goesLast(0, SHORT), false, 'nothing else can play: it plays');
});

test('a set found short after Unscramble with nothing longer beside it plays', () => {
  const w = walk(2);
  w.start();
  healthy(w, 1, SHORT + 60);
  healthy(w, 0);
  assert.equal(w.goesLast(0, SHORT), false);
});

test("a Source under TMDB waiting for the lengths beside it does not hold back a Gemini below it", () => {
  const w = new Walk({ size: 2, inFlight: 2, isDead: () => false, indexersOf: () => ['NinjaCentral'], hits: new Map(), length: TMDB, isGemini: () => true });
  w.start();
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), [], 'it waits for the length of the one beside it');
  assert.deepEqual(kinds(healthy(w, 1, FULL)), ['last 0', 'prepare 1']);
});

test('a Source that went last counts as skipped above the one played', () => {
  const w = walk(2);
  w.start();
  healthy(w, 0, SHORT);
  assert.deepEqual(kinds(healthy(w, 1, FULL)), ['last 0', 'prepare 1']);
  assert.deepEqual(kinds(w.on({ type: 'prepared', index: 1, videoPath: '/movies/m/f.mkv' })), ['settle 1']);
  assert.equal(w.skippedAbove(1), 1);
});

test('a Source under TMDB waits only for the Sources in flight beside it when it was found healthy, never for their replacements', () => {
  // Every copy the same cut, TMDB's number over 5% above it (the review's case B): the others' grabs fail one by one.
  const w = walk(10);
  assert.deepEqual(kinds(w.start()), ['grab 0', 'grab 1', 'grab 2']);
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), [], 'it waits for #2 and #3, in flight beside it');
  assert.deepEqual(kinds(w.on({ type: 'grabFailed', index: 1, badSource: true, refused: [] })), ['markDead 1', 'grab 3'], '#3 still in flight');
  assert.deepEqual(kinds(w.on({ type: 'grabFailed', index: 2, badSource: true, refused: [] })), ['markDead 2', 'grab 4', 'prepare 0'],
    'the ones beside it answered: it plays, not waiting for #4 and #5, which replaced them');
});

test('a Source found healthy before the others were grabbed waits for them only until they answer or are slow', () => {
  const w = walk(3);
  w.start();
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), []);
  assert.deepEqual(kinds(w.on({ type: 'slow', index: 1 })), []);
  assert.deepEqual(kinds(w.on({ type: 'slow', index: 2 })), ['prepare 0']);
});

test('a short Source left alone plays at once: the backup indexers are not asked first', () => {
  const w = new Walk({ size: 2, inFlight: 3, isDead: () => false, indexersOf: () => ['NinjaCentral'], hits: new Map(), length: TMDB, backups: true });
  w.start();
  healthy(w, 1, FULL);
  assert.deepEqual(kinds(healthy(w, 0, SHORT)), ['last 0', 'prepare 1']);
  assert.deepEqual(kinds(w.on({ type: 'prepareFailed', index: 1, badSource: true })), ['markDead 1', 'prepare 0'], 'it plays, as on main');
  assert.deepEqual(kinds(w.on({ type: 'prepareFailed', index: 0, badSource: true })), ['markDead 0', 'askBackups'], 'once it fails, the backups are asked');
});

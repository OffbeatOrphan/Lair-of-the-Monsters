// Late Sources (src/play/lateSources.ts): when the hunt switches to one, and where the others go.
// Run: npm run test:unit
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { goesFirst, placesOf } from '../../src/play/lateSources.ts';
import type { RegenerationCandidate } from '../../src/play/types.ts';

const c = (title: string, flow: 'sure' | 'maybe' = 'sure') => ({ nzbUrl: `http://x/${title}`, title, indexerName: 'One', flow }) as RegenerationCandidate;
const none = () => false;

test('a late sure Source the sort puts first goes first; one it puts lower, a maybe, or a dead one does not', () => {
  const held = [c('1080p')];
  assert.equal(goesFirst([c('2160p'), c('1080p')], held, none), true);
  assert.equal(goesFirst([c('1080p'), c('720p')], held, none), false, 'the hunt already has the first');
  assert.equal(goesFirst([c('2160p', 'maybe'), c('1080p')], held, none), false, 'a maybe is passed over');
  assert.equal(goesFirst([c('2160p'), c('1080p')], held, x => x.title === '2160p'), false, 'a dead one is passed over');
  assert.equal(goesFirst([], held, none), false);
});

test('each Source has its place in the whole list; one it does not hold has none', () => {
  const place = placesOf([c('a'), c('b')]);
  assert.deepEqual([place(c('a')), place(c('b')), place(c('z'))], [0, 1, -1]);
});

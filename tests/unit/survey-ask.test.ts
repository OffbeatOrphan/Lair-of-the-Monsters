// A Survey's asking (src/survey/askInTurn.ts): which indexer is asked what, in which order, and when it stops.
import './own-config.ts';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { askInTurn } from '../../src/survey/askInTurn.ts';
import type { UsenetIndexer } from '../../src/types.ts';

const ix = (name: string, more: Partial<UsenetIndexer> = {}) => ({ name, url: 'http://indexer.invalid/api', apiKey: 'k', enabled: true, ...more }) as UsenetIndexer;
let titles = 0;
/** `has`: which search (0, 1) of each indexer finds a sure Source; `fails`: it could not be asked. */
function world(has: Record<string, { at?: number; fails?: true }>, key = `show:${++titles}`) {
  const log: string[] = [];
  const survey = (...indexers: UsenetIndexer[]) => askInTurn({
    key,
    rounds: [[0, 1], [2]].map(round => async ({ name }) => round.map(n => async searcher => {
      log.push(`${name} ${n}`);
      if (has[name].fails) Object.assign(searcher, { unanswered: true });
      return (has[name].at === n ? [{ title: 'sure' }] : []) as any[];
    })),
    holdsSure: found => found.length > 0,
  }, indexers).then(r => r.answer);
  return { log, survey };
}
const spare = ix('Spare', { backup: true }), third = ix('Third', { backup: true, backupLevel: 12 });

test('it stops at the first sure Source: nobody else is asked', async () => {
  const w = world({ Main: { at: 0 }, Spare: {} });
  assert.equal(await w.survey(spare, ix('Main')), 'yes');
  assert.deepEqual(w.log, ['Main 0']);
});

test('the backups are asked after the main ones, in their order', async () => {
  const w = world({ Main: {}, Spare: {}, Third: { at: 1 } });
  assert.equal(await w.survey(third, spare, ix('Main')), 'yes');
  assert.deepEqual(w.log, ['Main 0', 'Main 1', 'Spare 0', 'Spare 1', 'Third 0', 'Third 1']);
});

test('the other names are asked once every indexer had nothing, in the same order, until the first sure Source', async () => {
  const w = world({ Main: {}, Spare: { at: 2 }, Third: {} });
  assert.equal(await w.survey(third, spare, ix('Main')), 'yes');
  assert.deepEqual(w.log, ['Main 0', 'Main 1', 'Spare 0', 'Spare 1', 'Third 0', 'Third 1', 'Main 2', 'Spare 2']);
});

test('nobody has it: no', async () => {
  assert.equal(await world({ Main: {}, Spare: {} }).survey(ix('Main'), spare), 'no');
});

test('an indexer that could not be asked ends it with unknown, and the backups are spared', async () => {
  const w = world({ Main: { fails: true }, Spare: { at: 0 } });
  assert.equal(await w.survey(ix('Main'), spare), 'unknown');
  assert.deepEqual(w.log, ['Main 0']);
});

test('main indexers take turns at who begins by season, and a season stays where it began', async () => {
  const began: string[] = [];
  for (const season of ['a', 'a', 'b', 'b']) {
    const w = world({ A: { at: 0 }, B: { at: 0 } }, `turns:${season}`);
    await w.survey(ix('A'), ix('B'));
    began.push(w.log[0]);
  }
  assert.equal(began[0], began[1]);
  assert.equal(began[2], began[3]);
  assert.notEqual(began[0], began[2]);
});

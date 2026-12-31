// A Survey's asking (src/survey/askInTurn.ts): which indexer is asked what, in which order, and when it stops.
import './own-config.ts';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { askInTurn, type SeasonAsked } from '../../src/survey/askInTurn.ts';
import type { UsenetIndexer } from '../../src/types.ts';

const ix = (name: string, more: Partial<UsenetIndexer> = {}) => ({ name, url: 'http://indexer.invalid/api', apiKey: 'k', enabled: true, ...more }) as UsenetIndexer;
const range = (n: number) => Array.from({ length: n }, (_, i) => i + 1);
let seasons = 0;
/** `has`: the episodes each indexer shows for the season, and for an episode's own search. */
function world(has: Record<string, { season?: number[]; own?: number[]; fails?: true }>) {
  const log: string[] = [], key = `show:${++seasons}`;
  let under = 0, most = 0;
  const survey = (indexers: UsenetIndexer[], episodes: number[], season = key) => askInTurn({
    key: season, episodes,
    searchesAt: async indexer => [undefined, ...episodes].map(episode => ({
      episode,
      search: async searcher => {
        log.push(`${indexer.name} ${episode ?? 'season'}`);
        most = Math.max(most, ++under);
        await new Promise(setImmediate);
        under--;
        const its = has[indexer.name];
        if (its.fails) Object.assign(searcher, { unanswered: true });
        const shows = episode === undefined ? its.season ?? [] : (its.own ?? []).filter(e => e === episode);
        return shows.map(e => ({ title: String(e) })) as any[];
      },
    })),
    holdsSure: (episode, found) => found.some(r => r.title === String(episode)),
  } satisfies SeasonAsked, indexers);
  return { log, survey, most: () => most };
}

test('a season Main holds is one search, and nobody else is asked', async () => {
  const w = world({ Main: { season: range(22) }, Spare: {} });
  const { episodes } = await w.survey([ix('Spare', { backup: true }), ix('Main')], range(22));
  assert.deepEqual(Object.values(episodes), range(22).map(() => 'yes'));
  assert.deepEqual(w.log, ['Main season']);
});

test('an episode the season does not show is asked by itself, then at the backups in their order', async () => {
  const w = world({ Main: { season: [1], own: [2] }, B1: {}, B12: { season: [3] } });
  const { episodes } = await w.survey([ix('B12', { backup: true, backupLevel: 12 }), ix('B1', { backup: true }), ix('Main')], [1, 2, 3, 4]);
  assert.deepEqual(episodes, { 1: 'yes', 2: 'yes', 3: 'yes', 4: 'no' });
  assert.deepEqual(w.log, ['Main season', 'Main 2', 'Main 3', 'Main 4', 'B1 season', 'B1 3', 'B1 4', 'B12 season', 'B12 4']);
});

test('an indexer that could not be asked ends it with unknown, and the backups are spared', async () => {
  const w = world({ Main: { fails: true, season: [1] }, Spare: { season: [2] } });
  const { episodes } = await w.survey([ix('Main'), ix('Spare', { backup: true })], [1, 2]);
  assert.deepEqual(episodes, { 1: 'yes', 2: 'unknown' });
  assert.deepEqual(w.log, ['Main season']);
});

test('main indexers take turns at who begins by season, and a season stays where it began', async () => {
  const w = world({ A: { season: [1, 2] }, B: { season: [1, 2] } });
  const both = [ix('A'), ix('B')];
  for (const season of ['s1', 's2']) for (const e of [1, 2]) await w.survey(both, [e], `${seasons}:${season}`);
  assert.equal(w.log[0], w.log[1]);
  assert.equal(w.log[2], w.log[3]);
  assert.notEqual(w.log[0], w.log[2]);
});

test('two Surveys at once: one search at a time', async () => {
  const w = world({ A: {}, B: {} });
  await Promise.all([w.survey([ix('A'), ix('B')], [1, 2]), w.survey([ix('A'), ix('B')], [3])]);
  assert.equal(w.most(), 1);
});

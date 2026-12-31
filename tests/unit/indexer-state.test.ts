// indexer-state.json (src/indexers/state.ts): what is known of each indexer over a restart. A missing or damaged file is
// nothing known, and an entry goes along with its indexer's name.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/indexer-state.test.ts
import { test, beforeEach } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { configData, deleteIndexer, updateIndexer } from '../../src/config/index.ts';
import { removeIndexer, restoreIndexer } from '../../src/indexers/indexerTable.ts';
import { indexerStateFile, rereadIndexerState, statePart } from '../../src/indexers/state.ts';
import { captureLogs } from './capture-logs.ts';
import { ownStateFile } from './own-state-file.ts';

type Days = { counts: number[] };
const days = statePart<Days>('days', e => (Array.isArray((e as Days)?.counts) ? e as Days : undefined));
const onDisk = () => JSON.parse(fs.readFileSync(indexerStateFile.path, 'utf8'));
const indexer = (name: string) => ({ name, url: 'http://192.0.2.1/api', apiKey: 'state-key-1', enabled: true });

beforeEach(() => { ownStateFile(); configData.indexers = [indexer('One'), indexer('Two')]; });

test('an entry survives a restart, for its own user, readable by the app alone', () => {
  assert.equal(days.get('One'), undefined);
  days.set('One', { counts: [1, 2] });
  rereadIndexerState();
  assert.deepEqual(days.get('One'), { counts: [1, 2] });
  assert.equal(days.get('Two'), undefined);
  assert.deepEqual(onDisk().days, { One: { counts: [1, 2] } });
  assert.equal(fs.statSync(indexerStateFile.path).mode & 0o777, 0o600);
});

test('a damaged file, or an entry of another form, is nothing known, and the next save mends it', async () => {
  for (const bad of ['{"days":', '[]', '', 'null', '{"days":[1]}', '{"days":{"One":{"counts":7}}}']) {
    fs.writeFileSync(indexerStateFile.path, bad);
    await captureLogs(async () => rereadIndexerState());
    assert.equal(days.get('One'), undefined, bad);
    days.set('One', { counts: [3] });
    assert.deepEqual(onDisk().days, { One: { counts: [3] } }, bad);
  }
});

test('an indexer that is renamed takes its entry along, one that is removed loses it', () => {
  days.set('One', { counts: [1] });
  days.set('Two', { counts: [2] });
  updateIndexer('One', { name: 'Uno' });
  deleteIndexer('Two');
  assert.deepEqual(onDisk().days, { Uno: { counts: [1] } });
  assert.deepEqual([days.get('One'), days.get('Uno'), days.get('Two')], [undefined, { counts: [1] }, undefined]);
});

test('an indexer the settings no longer have has no entry: not after a restart, and none is made', () => {
  days.set('One', { counts: [1] });
  configData.indexers = [indexer('Two')];
  rereadIndexerState();
  assert.equal(days.get('One'), undefined);
  days.set('Gone', { counts: [1] });
  assert.equal(days.get('Gone'), undefined);
});

test('Remove and Undo keep a count that still waited for its save, and leave the other indexers alone', () => {
  days.set('One', { counts: [1] });
  days.set('Two', { counts: [2] });
  days.setSoon('One', { counts: [1, 2] });
  assert.deepEqual(onDisk().days.One, { counts: [1] }, 'not in the file yet');
  const { undo } = removeIndexer('One');
  assert.deepEqual([days.get('One'), onDisk().days], [undefined, { Two: { counts: [2] } }]);
  assert.equal(restoreIndexer(undo!).ok, true);
  assert.deepEqual(days.get('One'), { counts: [1, 2] });
  assert.deepEqual(onDisk().days, { One: { counts: [1, 2] }, Two: { counts: [2] } });
});

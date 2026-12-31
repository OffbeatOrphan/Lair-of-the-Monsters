/** An indexer's place among the backups (src/indexers/backupLevel.ts). */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { backupPlace } from '../../src/indexers/backupLevel.ts';

test('a main indexer is 0, a backup without a level Backup 1, and the saved levels 2 and 3', () => {
  assert.equal(backupPlace({}), 0);
  assert.equal(backupPlace({ backup: false }), 0);
  assert.equal(backupPlace({ backup: true }), 1);
  assert.equal(backupPlace({ backup: true, backupLevel: 2 }), 2);
  assert.equal(backupPlace({ backup: true, backupLevel: 3 }), 3);
});

test('a level written by hand that is none is Backup 1, and a level without backup is a main indexer', () => {
  for (const level of [0, 1, 4, '2', null]) assert.equal(backupPlace({ backup: true, backupLevel: level as 2 }), 1);
  assert.equal(backupPlace({ backup: false, backupLevel: 3 }), 0);
});

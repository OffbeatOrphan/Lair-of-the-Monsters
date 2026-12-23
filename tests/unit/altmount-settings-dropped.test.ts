// AltMount's leftovers in config.json: its login to the Distributor, the two connection shares and the quiet zone. While
// AltMount is the Backend they are in use and a start keeps them; under the kaiju Backend a start drops them and says nothing.
// The starts are processes of their own over a throwaway copy of src/, so the real startup writes the real file and the
// repo's config/ is never touched.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/altmount-settings-dropped.test.ts
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { dropAltmountSettings } from '../../src/config/deletedSettingsMigration.ts';

const repo = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const LOGIN = { username: 'synthetic-am', password: 'synthetic-am-password' };
const old = () => ({
  indexers: [],
  headStartMigrated: true, // no other migration saves on this start
  distributor: { altmountLogin: { ...LOGIN }, settings: { kaiju_share_pct: 70, altmount_share_pct: 30, quiet_zone_ms: 95, gate_threshold: 900 } },
});

test('under AltMount all four stay', () => {
  const c = old();
  assert.equal(dropAltmountSettings(c, 'altmount'), false);
  assert.deepEqual(c, old());
});

test('under the kaiju Backend all four go, and the other numbers stay', () => {
  const c = old();
  assert.equal(dropAltmountSettings(c, 'kaiju'), true);
  assert.deepEqual(c, { indexers: [], headStartMigrated: true, distributor: { settings: { gate_threshold: 900 } } });
  assert.equal(dropAltmountSettings(c, 'kaiju'), false, 'a second start finds nothing to drop');
});

test('a config with no Distributor section, or half of one, is left as it is', () => {
  for (const c of [{}, { distributor: null }, { distributor: {} }, { distributor: { settings: null } }, { distributor: { settings: { piece_inflight: 6 } } }]) {
    const before = structuredClone(c);
    assert.equal(dropAltmountSettings(c as Record<string, unknown>, 'kaiju'), false);
    assert.deepEqual(c, before);
  }
});

/** One start of the real settings code with this Backend chosen: what it said, and config.json after it. */
function start(backend: 'altmount' | 'kaiju', config: object) {
  const app = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-altmount-settings-'));
  try {
    fs.cpSync(path.join(repo, 'src'), path.join(app, 'src'), { recursive: true });
    for (const f of ['package.json', 'tsconfig.json']) fs.copyFileSync(path.join(repo, f), path.join(app, f));
    fs.symlinkSync(path.join(repo, 'node_modules'), path.join(app, 'node_modules'));
    const types = path.join(app, 'src/backends/types.ts');
    const line = "export const BACKEND_ID: BackendId = 'altmount';";
    const text = fs.readFileSync(types, 'utf8');
    assert.ok(text.includes(line), 'the Backend is chosen on another line now: change this test with it');
    fs.writeFileSync(types, text.replace(line, line.replace("'altmount'", `'${backend}'`)));
    fs.mkdirSync(path.join(app, 'config'));
    const file = path.join(app, 'config/config.json');
    fs.writeFileSync(file, JSON.stringify(config));
    const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(INDEXER_|HEALTH_CHECK_|PROXY_|NODE_TEST_CONTEXT|NODE_OPTIONS)/.test(k)));
    const code = "await import('./src/config/index.ts'); console.log('STARTED');";
    const r = spawnSync(process.execPath, ['--import', 'tsx', '--input-type=module', '-e', code], { cwd: app, env, encoding: 'utf8' });
    assert.ok(r.status === 0 && r.stdout.includes('STARTED'), `the start crashed (${r.status}):\n${r.stdout}${r.stderr}`);
    return { log: r.stdout + r.stderr, saved: JSON.parse(fs.readFileSync(file, 'utf8')) };
  } finally {
    fs.rmSync(app, { recursive: true, force: true });
  }
}

test('a start under AltMount keeps them in config.json; one under the kaiju Backend drops them without a word', () => {
  const kept = start('altmount', old());
  assert.deepEqual(kept.saved, old());
  const dropped = start('kaiju', old());
  assert.deepEqual(dropped.saved, { indexers: [], headStartMigrated: true, distributor: { settings: { gate_threshold: 900 } } });
  assert.equal(dropped.log, kept.log, 'the drop is not announced');
});

// Alternating player addresses on one profile coalesce users.json writes instead of rewriting on every request,
// and the deferred save timer is unref'd so it never keeps Node alive.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, mock, test } from 'node:test';
import { fileURLToPath } from 'node:url';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const REAL_CONFIG_DIR = path.join(repoRoot, 'config');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-player-addr-'));
const mapPath = (p: fs.PathLike): fs.PathLike => {
  const s = String(p);
  if (s === REAL_CONFIG_DIR) return tmpDir;
  if (s.startsWith(REAL_CONFIG_DIR + path.sep)) return path.join(tmpDir, s.slice(REAL_CONFIG_DIR.length + 1));
  return p;
};

const real = {
  existsSync: fs.existsSync,
  statSync: fs.statSync,
  mkdirSync: fs.mkdirSync,
  readFileSync: fs.readFileSync,
  writeFileSync: fs.writeFileSync,
  rmSync: fs.rmSync,
  renameSync: fs.renameSync,
  unlinkSync: fs.unlinkSync,
};

let usersRenameCount = 0;
mock.method(fs, 'existsSync', (p: fs.PathLike) => real.existsSync(mapPath(p)));
mock.method(fs, 'statSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.statSync as (...a: unknown[]) => fs.Stats)(mapPath(p), ...rest));
mock.method(fs, 'mkdirSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.mkdirSync as (...a: unknown[]) => unknown)(mapPath(p), ...rest));
mock.method(fs, 'readFileSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.readFileSync as (...a: unknown[]) => unknown)(mapPath(p), ...rest));
mock.method(fs, 'writeFileSync', (p: fs.PathLike, data: unknown, ...rest: unknown[]) =>
  (real.writeFileSync as (...a: unknown[]) => void)(mapPath(p), data, ...rest));
mock.method(fs, 'rmSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.rmSync as (...a: unknown[]) => void)(mapPath(p), ...rest));
mock.method(fs, 'renameSync', (from: fs.PathLike, to: fs.PathLike) => {
  if (path.basename(String(to)) === 'users.json') usersRenameCount++;
  real.renameSync(mapPath(from), mapPath(to));
});
mock.method(fs, 'unlinkSync', (p: fs.PathLike) => real.unlinkSync(mapPath(p)));

const auth = await import('../../src/auth/auth.ts');
const { linksOf, rememberPlayerAddress } = await import('../../src/config/deviceProfiles.ts');

const { user } = await auth.createLogin('viewer', 'synthetic-password-1');
const manifestKey = user.manifests[0].id;

after(() => {
  mock.restoreAll();
  fs.rmSync(tmpDir, { recursive: true, force: true });
});

test('first rememberPlayerAddress saves at once for restarts, then alternating A <-> B coalesces into one deferred save', t => {
  const addrA = 'http://192.168.1.10:1337';
  const addrB = 'http://192.168.1.20:1337';

  t.mock.timers.enable({ apis: ['setTimeout'] });
  try {
    usersRenameCount = 0;

    // First seen address for a profile persists immediately so an abrupt restart keeps it
    rememberPlayerAddress(manifestKey, addrA);
    assert.equal(linksOf(user.id)[0].playerAddress, addrA);
    assert.equal(usersRenameCount, 1, 'first seen playerAddress is written once so restarts preserve it');
    const initialSaved = JSON.parse(real.readFileSync(path.join(tmpDir, 'users.json'), 'utf8') as string);
    assert.equal(initialSaved.users[0].manifests[0].playerAddress, addrA);

    // Subsequent alternating requests (A -> B -> A -> B) never rewrite users.json synchronously
    usersRenameCount = 0;
    auth.updateManifestLastUsed(manifestKey);

    rememberPlayerAddress(manifestKey, addrB);
    assert.equal(linksOf(user.id)[0].playerAddress, addrB);
    auth.updateManifestLastUsed(manifestKey);

    rememberPlayerAddress(manifestKey, addrA);
    assert.equal(linksOf(user.id)[0].playerAddress, addrA);

    rememberPlayerAddress(manifestKey, addrB);
    assert.equal(linksOf(user.id)[0].playerAddress, addrB);

    assert.equal(usersRenameCount, 0, 'alternating B -> A -> B must not synchronously rewrite users.json');

    // One deferred save flushes the latest value after 60s
    t.mock.timers.tick(60_000);
    assert.equal(usersRenameCount, 1, 'coalesced into a single deferred users.json write');
    const saved = JSON.parse(real.readFileSync(path.join(tmpDir, 'users.json'), 'utf8') as string);
    assert.equal(saved.users[0].manifests[0].playerAddress, addrB);

    // Repeating the same unchanged address schedules no new write
    rememberPlayerAddress(manifestKey, addrB);
    t.mock.timers.tick(60_000);
    assert.equal(usersRenameCount, 1, 'unchanged address schedules no additional write');

    // flushPendingUsersSave writes immediately when a deferred save is queued, and is a no-op otherwise
    rememberPlayerAddress(manifestKey, addrA);
    assert.equal(usersRenameCount, 1);
    auth.flushPendingUsersSave();
    assert.equal(usersRenameCount, 2, 'flushPendingUsersSave persists queued updates immediately');
    auth.flushPendingUsersSave();
    assert.equal(usersRenameCount, 2, 'flushPendingUsersSave is a no-op when nothing is pending');
  } finally {
    t.mock.timers.reset();
  }
});

test('deferred users.json save timer is unref\'d and does not keep Node alive', () => {
  const appDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-unref-timer-'));
  try {
    fs.cpSync(path.join(repoRoot, 'src'), path.join(appDir, 'src'), { recursive: true });
    for (const f of ['package.json', 'tsconfig.json']) fs.copyFileSync(path.join(repoRoot, f), path.join(appDir, f));
    fs.symlinkSync(path.join(repoRoot, 'node_modules'), path.join(appDir, 'node_modules'));
    fs.mkdirSync(path.join(appDir, 'config'));

    const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(RESET_PASSWORD|NODE_TEST_CONTEXT|NODE_OPTIONS)/.test(k)));
    const result = spawnSync(
      process.execPath,
      [
        '--import', 'tsx', '--input-type=module', '-e',
        [
          "const auth = await import('./src/auth/auth.ts');",
          "const dp = await import('./src/config/deviceProfiles.ts');",
          "const { user } = await auth.createLogin('viewer', 'synthetic-password-1');",
          "const key = user.manifests[0].id;",
          "auth.updateManifestLastUsed(key);",
          "dp.rememberPlayerAddress(key, 'http://192.168.1.10:1337');",
          "dp.rememberPlayerAddress(key, 'http://192.168.1.20:1337');",
          "console.log('EXITED_CLEANLY');",
        ].join(' '),
      ],
      { cwd: appDir, env, encoding: 'utf8', timeout: 5000 }
    );

    assert.equal(result.signal, null, `child process should exit promptly without timing out (stdout: ${result.stdout}, stderr: ${result.stderr})`);
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /EXITED_CLEANLY/);
  } finally {
    fs.rmSync(appDir, { recursive: true, force: true });
  }
});

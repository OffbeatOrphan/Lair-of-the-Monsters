// Small tests on GitHub (scripts/small-test.mjs, .github/workflows/ci.yml, #953):
// app and release jobs skip changes that cannot affect them, and always run when in doubt.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync, execFileSync } from 'node:child_process';
import { mkdtempSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));
const SCRIPT = join(REPO, 'scripts/small-test.mjs');
const WORKFLOW = readFileSync(join(REPO, '.github/workflows/ci.yml'), 'utf8');
/** Folders whose changes skip the app job, as scripts/small-test.mjs names them. */
const APP_SKIPPED = readFileSync(SCRIPT, 'utf8').match(/appSkipped = path => \/\^\(([\w|]+)\)\\\/\//)![1].split('|');

function run(cwd: string, ...args: string[]) {
  const r = spawnSync(process.execPath, [SCRIPT, ...args], { cwd, encoding: 'utf8' });
  return { status: r.status, out: r.stdout.trim(), err: r.stderr };
}

function put(dir: string, path: string) {
  mkdirSync(dirname(join(dir, path)), { recursive: true });
  writeFileSync(join(dir, path), `${path}\n`);
}

function neededAfter(part: 'app' | 'release', change: (dir: string) => void, base = 'HEAD^1') {
  const dir = mkdtempSync(join(tmpdir(), 'ck-small-test-'));
  try {
    const git = (...a: string[]) => execFileSync('git', ['-c', 'user.email=t@t', '-c', 'user.name=t', ...a], { cwd: dir, stdio: 'ignore' });
    put(dir, 'src/a.ts'); put(dir, 'docs/a.md');
    git('init', '-q'); git('add', '-A'); git('commit', '-qm', 'base');
    change(dir);
    git('add', '-A'); git('commit', '-qm', 'change', '--allow-empty');
    const r = run(dir, 'needed', part, base, 'HEAD');
    assert.equal(r.status, 0, r.err);
    return r.out;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test('app job skips changes to only docs, root *.md, release/, installer/ (and skipped folders)', () => {
  for (const folder of ['docs', 'release', 'installer']) {
    assert.ok(APP_SKIPPED.includes(folder), APP_SKIPPED.join(' '));
  }
  const files = ['ABOUT.md', 'docs/a.md', 'release/publishversion.py', 'installer/install.py',
    ...APP_SKIPPED.map(f => `${f}/sub/file.txt`)];
  assert.equal(neededAfter('app', dir => files.forEach(f => put(dir, f))), 'no');
});

for (const path of ['src/b.ts', 'ui/src/App.tsx', 'ui/README.md', 'package.json', 'package-lock.json',
  'tests/unit/a.test.ts', 'scripts/small-test.mjs', 'Dockerfile', '.github/workflows/ci.yml', 'somewhere/unplaced.txt']) {
  test(`app job runs on ${path}, also beside a doc`, () => {
    assert.equal(neededAfter('app', dir => { put(dir, path); put(dir, 'docs/b.md'); }), 'yes');
  });
}

test('app job runs when app code is moved into docs/', () => {
  assert.equal(neededAfter('app', dir => renameSync(join(dir, 'src/a.ts'), join(dir, 'docs/a.ts'))), 'yes');
});

for (const path of ['release/publishversion.py', 'installer/codename_kaiju.py', 'tests/integration/parity/steplines.py',
  'package.json', 'package-lock.json', 'ui/package.json', 'ui/package-lock.json',
  '.github/workflows/ci.yml', 'scripts/small-test.mjs', 'somewhere/unplaced.txt']) {
  test(`release job runs on ${path}`, () => {
    assert.equal(neededAfter('release', dir => put(dir, path)), 'yes');
  });
}

for (const path of ['src/server.ts', 'ui/src/App.tsx', 'docs/note.md', 'README.md',
  'tests/unit/a.test.ts', 'tests/integration/parity-altmount.mjs', 'Dockerfile']) {
  test(`release job skips ${path}`, () => {
    assert.equal(neededAfter('release', dir => put(dir, path)), 'no');
  });
}

test('in doubt both app and release run: no base, unknown base, empty diff', () => {
  const note = (dir: string) => put(dir, 'docs/b.md');
  for (const part of ['app', 'release'] as const) {
    assert.equal(neededAfter(part, note, ''), 'yes', `${part} empty base`);
    assert.equal(neededAfter(part, note, '0'.repeat(40)), 'yes', `${part} bad base`);
    assert.equal(neededAfter(part, () => {}), 'yes', `${part} empty diff`);
  }
});

test('workflow always runs the upstream guard on tracked files', () => {
  assert.match(WORKFLOW, /run: node scripts\/upstream-guard\.mjs\n/);
});

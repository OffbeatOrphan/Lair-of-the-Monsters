// Monthly outdated and deprecated package check (scripts/package-staleness.mjs).
// A stand-in npm answers as `npm outdated --json` and `npm view <pkg>@<ver> deprecated --json`
// (npm 11.21, 2026-12-21) do: their JSON layouts when clean, when outdated/deprecated, without
// node_modules, and when the registry cannot be reached.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { delimiter, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));
const SCRIPT = join(REPO, 'scripts/package-staleness.mjs');

interface FolderFixture {
  dependencies?: Record<string, string>;
  devDependencies?: Record<string, string>;
  locked?: Record<string, { version: string; deprecated?: string; name?: string }>;
  outdated?: Record<string, unknown>;
  outdatedStatus?: number;
  outdatedRaw?: string;
  deprecated?: Record<string, string | { error: object }>;
}

const NO_ANSWER = {
  error: {
    code: 'ECONNREFUSED',
    summary: 'FetchError: request to http://127.0.0.1:9/pkg failed, reason: connect ECONNREFUSED 127.0.0.1:9',
    detail: 'network error',
  },
};

function makeLock(fixture: FolderFixture) {
  const packages: Record<string, Record<string, unknown>> = { '': { version: '0.6.0' } };
  for (const [key, info] of Object.entries(fixture.locked ?? {})) {
    const lockPath = key.startsWith('node_modules/') ? key : `node_modules/${key}`;
    packages[lockPath] = { ...info };
  }
  return { name: 'fixture', version: '0.6.0', lockfileVersion: 3, packages };
}

function runCheck(app: FolderFixture, ui: FolderFixture, extraArgs: string[] = []) {
  const dir = mkdtempSync(join(tmpdir(), 'ck-package-staleness-'));
  try {
    const repoDir = join(dir, 'repo');
    const uiDir = join(repoDir, 'ui');
    const binDir = join(dir, 'bin');
    mkdirSync(uiDir, { recursive: true });
    mkdirSync(binDir, { recursive: true });

    writeFileSync(join(repoDir, 'package.json'), JSON.stringify({
      name: 'fixture-app',
      version: '0.6.0',
      dependencies: app.dependencies ?? {},
      devDependencies: app.devDependencies ?? {},
    }));
    writeFileSync(join(repoDir, 'package-lock.json'), JSON.stringify(makeLock(app)));

    writeFileSync(join(uiDir, 'package.json'), JSON.stringify({
      name: 'fixture-ui',
      version: '0.6.0',
      dependencies: ui.dependencies ?? {},
      devDependencies: ui.devDependencies ?? {},
    }));
    writeFileSync(join(uiDir, 'package-lock.json'), JSON.stringify(makeLock(ui)));

    const responses = {
      app: {
        outdated: app.outdated ?? {},
        outdatedStatus: app.outdatedStatus ?? (Object.keys(app.outdated ?? {}).length > 0 ? 1 : 0),
        outdatedRaw: app.outdatedRaw,
        deprecated: app.deprecated ?? {},
      },
      ui: {
        outdated: ui.outdated ?? {},
        outdatedStatus: ui.outdatedStatus ?? (Object.keys(ui.outdated ?? {}).length > 0 ? 1 : 0),
        outdatedRaw: ui.outdatedRaw,
        deprecated: ui.deprecated ?? {},
      },
    };
    const respPath = join(dir, 'responses.json');
    writeFileSync(respPath, JSON.stringify(responses));

    // Stand-in npm backed by Node so JSON lookup is exact across outdated and view calls.
    const fakeNpm = join(binDir, 'npm');
    writeFileSync(fakeNpm, `#!${process.execPath}
const fs = require('node:fs');
const data = JSON.parse(fs.readFileSync(${JSON.stringify(respPath)}, 'utf8'));
const side = process.cwd().endsWith('/ui') ? data.ui : data.app;
const [cmd, spec] = process.argv.slice(2);
if (cmd === 'outdated') {
  if (typeof side.outdatedRaw === 'string') {
    process.stdout.write(side.outdatedRaw);
  } else {
    process.stdout.write(JSON.stringify(side.outdated));
  }
  process.exit(side.outdatedStatus);
}
if (cmd === 'view') {
  const entry = side.deprecated[spec];
  if (entry && typeof entry === 'object' && 'error' in entry) {
    process.stdout.write(JSON.stringify(entry));
    process.exit(1);
  }
  if (typeof entry === 'string') {
    process.stdout.write(JSON.stringify(entry) + '\\n');
  }
  process.exit(0);
}
process.stderr.write('unexpected npm command: ' + cmd + '\\n');
process.exit(2);
`);
    chmodSync(fakeNpm, 0o755);

    const r = spawnSync(process.execPath, [SCRIPT, '--root', repoDir, ...extraArgs], {
      encoding: 'utf8',
      env: { ...process.env, PATH: `${binDir}${delimiter}${process.env.PATH}`, PACKAGE_STALENESS_WAIT_MS: '0' },
    });
    return { status: r.status, stdout: r.stdout, stderr: r.stderr, out: r.stdout + r.stderr };
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test('all packages up to date and none deprecated passes with clean summary', () => {
  const r = runCheck(
    { dependencies: { express: '^4.18.2' }, locked: { express: { version: '4.22.3' } } },
    { dependencies: { react: '^19.3.1' }, locked: { react: { version: '19.3.1' } } },
  );
  assert.equal(r.status, 0, r.out);
  assert.match(r.stdout, /0 minor\/patch updates, 0 deprecated, 0 major updates/);
});

test('major updates outside package.json range are reported without failing', () => {
  const r = runCheck(
    {
      dependencies: { express: '^4.18.2', xml2js: '^0.6.2' },
      devDependencies: { '@types/node': '^24.19.5', typescript: '^5.3.3' },
      locked: {
        express: { version: '4.22.3' },
        xml2js: { version: '0.6.2' },
        '@types/node': { version: '24.19.5' },
        typescript: { version: '5.9.3' },
      },
      outdated: {
        express: { current: '4.22.3', wanted: '4.22.3', latest: '5.3.0' },
        xml2js: { current: '0.6.2', wanted: '0.6.2', latest: '0.7.0' },
        '@types/node': { current: '24.19.5', wanted: '24.19.5', latest: '26.6.12' },
        typescript: { current: '5.9.3', wanted: '5.9.3', latest: '7.1.2' },
      },
    },
    {
      devDependencies: { typescript: '5.9' },
      locked: { typescript: { version: '5.9.3' } },
      outdated: { typescript: { current: '5.9.3', wanted: '5.9.3', latest: '7.1.2' } },
    },
  );
  assert.equal(r.status, 0, r.out);
  assert.match(r.stdout, /express: 4\.22\.3 -> latest 5\.3\.0/);
  assert.match(r.stdout, /xml2js: 0\.6\.2 -> latest 0\.7\.0/);
  assert.match(r.stdout, /@types\/node: 24\.19\.5 -> latest 26\.6\.12/);
  assert.match(r.stdout, /0 minor\/patch updates, 0 deprecated, 5 major updates/);
});

test('a within-range minor or patch update fails and names folder and versions', () => {
  const r = runCheck(
    {
      devDependencies: { tsx: '^4.7.0' },
      locked: { tsx: { version: '4.21.0' } },
      outdated: { tsx: { current: '4.21.0', wanted: '4.23.16', latest: '4.23.16' } },
    },
    {
      dependencies: { vite: '^8.4.0' },
      locked: { vite: { version: '8.4.0' } },
      outdated: { vite: { current: '8.4.0', wanted: '8.4.5', latest: '8.4.5' } },
    },
  );
  assert.equal(r.status, 1, r.out);
  assert.match(r.stdout, /tsx: 4\.21\.0 -> wanted 4\.23\.16/);
  assert.match(r.stdout, /vite: 8\.4\.0 -> wanted 8\.4\.5/);
  assert.match(r.stdout, /2 minor\/patch updates, 0 deprecated, 0 major updates/);
});

test('an exact-pinned package with a same-major minor or patch update fails as actionable', () => {
  const r = runCheck(
    {
      devDependencies: { playwright: '1.66.1' },
      locked: { playwright: { version: '1.66.1' } },
      outdated: { playwright: { current: '1.66.1', wanted: '1.66.1', latest: '1.67.0' } },
    },
    {},
  );
  assert.equal(r.status, 1, r.out);
  assert.match(r.stdout, /playwright: 1\.66\.1 -> latest 1\.67\.0/);
  assert.match(r.stdout, /1 minor\/patch update, 0 deprecated, 0 major updates/);
});

test('works without node_modules by reading current versions from package-lock.json', () => {
  const r = runCheck(
    {
      dependencies: { axios: '^1.6.5', express: '^4.18.2' },
      locked: {
        axios: { version: '1.22.0' },
        express: { version: '4.22.3' },
      },
      // Without node_modules, npm outdated omits `current` and lists every dependency.
      outdated: {
        axios: { wanted: '1.22.0', latest: '1.22.0' },
        express: { wanted: '4.22.3', latest: '5.3.0' },
      },
    },
    {},
  );
  assert.equal(r.status, 0, r.out);
  assert.doesNotMatch(r.stdout, /axios/);
  assert.match(r.stdout, /express: 4\.22\.3 -> latest 5\.3\.0/);
  assert.match(r.stdout, /0 minor\/patch updates, 0 deprecated, 1 major update/);
});

test('deprecated packages from both lockfile and live registry fail and are deduplicated', () => {
  const r = runCheck(
    {
      dependencies: { 'old-direct': '^1.0.0', 'both-places': '^2.0.0' },
      locked: {
        'old-direct': { version: '1.0.0' },
        'both-places': { version: '2.0.0', deprecated: 'Old lockfile message' },
        'node_modules/old-direct/node_modules/nested-dep': { version: '0.4.0', deprecated: 'No longer maintained' },
      },
      deprecated: {
        'old-direct@1.0.0': 'Use new-direct instead',
        'both-places@2.0.0': 'Updated registry deprecation notice',
      },
    },
    {},
  );
  assert.equal(r.status, 1, r.out);
  assert.match(r.stdout, /old-direct@1\.0\.0.*Use new-direct instead/);
  assert.match(r.stdout, /both-places@2\.0\.0.*Updated registry deprecation notice/);
  assert.doesNotMatch(r.stdout, /Old lockfile message/);
  assert.match(r.stdout, /nested-dep@0\.4\.0.*transitive.*No longer maintained/);
  assert.match(r.stdout, /0 minor\/patch updates, 3 deprecated, 0 major updates/);
});

test('--report-only exits 0 when stale or deprecated packages exist, but still fails on npm errors', () => {
  const stale = runCheck(
    {
      devDependencies: { tsx: '^4.7.0' },
      locked: { tsx: { version: '4.21.0' } },
      outdated: { tsx: { current: '4.21.0', wanted: '4.23.16', latest: '4.23.16' } },
    },
    {},
    ['--report-only'],
  );
  assert.equal(stale.status, 0, stale.out);
  assert.match(stale.stdout, /1 minor\/patch update/);

  const broken = runCheck(
    { outdated: NO_ANSWER, outdatedStatus: 1 },
    {},
    ['--report-only'],
  );
  assert.equal(broken.status, 1, broken.out);
  assert.match(broken.out, /no answer/i);
});

test('no answer from npm outdated or npm view fails loudly', () => {
  const outdatedErr = runCheck(
    { outdated: NO_ANSWER, outdatedStatus: 1 },
    {},
  );
  assert.equal(outdatedErr.status, 1, outdatedErr.out);
  assert.match(outdatedErr.out, /FAIL \..*no answer/i);

  const uiOutdatedErr = runCheck(
    {},
    { outdatedRaw: 'not json', outdatedStatus: 1 },
  );
  assert.equal(uiOutdatedErr.status, 1, uiOutdatedErr.out);
  assert.match(uiOutdatedErr.out, /FAIL ui.*no answer/i);

  const viewErr = runCheck(
    {
      dependencies: { express: '^4.18.2' },
      locked: { express: { version: '4.22.3' } },
      deprecated: { 'express@4.22.3': NO_ANSWER },
    },
    {},
  );
  assert.equal(viewErr.status, 1, viewErr.out);
  assert.match(viewErr.out, /FAIL \..*no answer/i);
});

test('scoped transitive deprecated package in lockfile is parsed cleanly', () => {
  const r = runCheck(
    {},
    {
      dependencies: { react: '^19.3.1' },
      locked: {
        react: { version: '19.3.1' },
        'node_modules/react/node_modules/@legacy/old-helper': {
          version: '1.2.3',
          deprecated: 'Moved to @modern/helper',
        },
      },
    },
  );
  assert.equal(r.status, 1, r.out);
  assert.match(r.stdout, /@legacy\/old-helper@1\.2\.3 \(transitive, lockfile\): Moved to @modern\/helper/);
  assert.match(r.stdout, /0 minor\/patch updates, 1 deprecated, 0 major updates/);
});

test('missing package-lock.json or unknown CLI argument fails with clear error', () => {
  const dir = mkdtempSync(join(tmpdir(), 'ck-package-staleness-err-'));
  try {
    mkdirSync(join(dir, 'ui'), { recursive: true });
    writeFileSync(join(dir, 'package.json'), '{}');
    const missing = spawnSync(process.execPath, [SCRIPT, '--root', dir], {
      encoding: 'utf8',
      env: { ...process.env, PACKAGE_STALENESS_WAIT_MS: '0' },
    });
    assert.equal(missing.status, 1);
    assert.match(missing.stderr, /FAIL \..*could not read package\.json or package-lock\.json/);

    const badArg = spawnSync(process.execPath, [SCRIPT, '--bogus'], { encoding: 'utf8' });
    assert.equal(badArg.status, 1);
    assert.match(badArg.stderr, /Unknown argument: --bogus/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

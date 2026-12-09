// Where GitHub's test runs go (#765): the ThinkPad's runners when one of them is online, else GitHub's own computers.
// Each test workflow's first job calls scripts/pick-runner.mjs with GitHub's list of the Lair's runners on stdin.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));
const SCRIPT = join(REPO, 'scripts/pick-runner.mjs');

function pick(stdin: string) {
  const r = spawnSync(process.execPath, [SCRIPT], { input: stdin, encoding: 'utf8' });
  return { status: r.status, out: r.stdout.trim() };
}

const runner = (status: string, labels = ['self-hosted', 'Linux', 'X64', 'thinkpad']) =>
  ({ name: 'thinkpad-1', status, busy: false, labels: labels.map(name => ({ name })) });
const list = (...runners: object[]) => JSON.stringify({ total_count: runners.length, runners });

test('a ThinkPad runner online: the ThinkPad', () => {
  assert.deepEqual(pick(list(runner('offline'), runner('online'))), { status: 0, out: 'thinkpad=yes' });
});

test('busy runners still count: the run waits for a free slot there', () => {
  assert.deepEqual(pick(list({ ...runner('online'), busy: true })), { status: 0, out: 'thinkpad=yes' });
});

test('every ThinkPad runner offline: GitHub', () => {
  assert.deepEqual(pick(list(runner('offline'), runner('offline'))), { status: 0, out: 'thinkpad=no' });
});

test('an online runner without the thinkpad label does not count', () => {
  assert.deepEqual(pick(list(runner('online', ['self-hosted', 'Linux']))), { status: 0, out: 'thinkpad=no' });
});

test('no answer, an error or no key: GitHub, never stuck', () => {
  for (const stdin of ['', 'not json', '{"message":"Bad credentials","status":"401"}', 'null']) {
    assert.deepEqual(pick(stdin), { status: 0, out: 'thinkpad=no' }, stdin);
  }
});

test('every test workflow picks first and runs where it was told', () => {
  for (const name of ['ci.yml', 'a4-isolated.yml', 'integration-isolated.yml']) {
    const wf = readFileSync(join(REPO, '.github/workflows', name), 'utf8');
    assert.match(wf, /uses: \.\/\.github\/workflows\/pick-runner\.yml/, name);
    assert.match(wf, /needs: pick/, name);
    assert.match(wf, /runs-on: \$\{\{ needs\.pick\.outputs\.thinkpad == 'yes' && fromJSON\('\["self-hosted","thinkpad"\]'\) \|\| 'ubuntu-24\.04' \}\}/, name);
  }
});

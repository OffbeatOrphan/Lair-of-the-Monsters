// Container smoke-verification script (scripts/verify-container.sh):
// Exercises the script's CLI contract using a stand-in `docker` executable on PATH (no real Docker daemon required).
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));
const SCRIPT = join(REPO, 'scripts/verify-container.sh');

interface FakeDockerOptions {
  inspectFail?: boolean;
  healthBody?: string;
  rootBody?: string;
  containerCrashes?: boolean;
}

function runWithFakeDocker(args: string[], opts: FakeDockerOptions = {}) {
  const tmp = mkdtempSync(join(tmpdir(), 'ck-verify-container-test-'));
  const binDir = join(tmp, 'bin');
  const logFile = join(tmp, 'docker.log');
  const inspectFile = join(tmp, 'inspect.sh');
  const dockerPath = join(binDir, 'docker');
  const fakeScript = `#!/usr/bin/env bash
set -euo pipefail
printf '%s\\n' "$*" >> "${logFile}"
cmd="$1"
shift
case "$cmd" in
  build)
    exit 0
    ;;
  run)
    if [[ " $* " == *" --entrypoint sh "* ]]; then
      printf '%s\\n' "\${!#}" > "${inspectFile}"
      if [[ "\${FAKE_INSPECT_FAIL:-0}" = "1" ]]; then
        echo "FAIL: simulated static check failure" >&2
        exit 1
      fi
      exit 0
    fi
    echo "fake-container-id"
    exit 0
    ;;
  inspect)
    if [[ "\${FAKE_CRASH:-0}" = "1" ]]; then
      echo "false"
    else
      echo "true"
    fi
    exit 0
    ;;
  exec)
    if [[ "$*" == *"http://127.0.0.1:1337/health"* ]]; then
      printf '%s\\n' "\${FAKE_HEALTH_BODY}"
      exit 0
    fi
    if [[ "$*" == *"http://127.0.0.1:1337/"* ]]; then
      printf '%s\\n' "\${FAKE_ROOT_BODY}"
      exit 0
    fi
    exit 0
    ;;
  logs)
    echo "fake container logs"
    exit 0
    ;;
  stop|rm|image)
    exit 0
    ;;
  *)
    echo "unexpected docker subcommand: $cmd" >&2
    exit 2
    ;;
esac
`;
  try {
    spawnSync('mkdir', ['-p', binDir], { stdio: 'ignore' });
    writeFileSync(dockerPath, fakeScript, 'utf8');
    chmodSync(dockerPath, 0o755);

    const r = spawnSync('bash', [SCRIPT, ...args], {
      cwd: REPO,
      encoding: 'utf8',
      env: {
        ...process.env,
        PATH: `${binDir}:${process.env.PATH ?? ''}`,
        TMPDIR: tmp,
        FAKE_INSPECT_FAIL: opts.inspectFail ? '1' : '0',
        FAKE_CRASH: opts.containerCrashes ? '1' : '0',
        FAKE_HEALTH_BODY: opts.healthBody ?? '{"status":"ok","indexers":0,"version":"0.6.0"}',
        FAKE_ROOT_BODY: opts.rootBody ?? '<!doctype html><html lang="en"><body>Codename: Kaiju</body></html>',
      },
    });
    const calls = existsSync(logFile) ? readFileSync(logFile, 'utf8').trim().split('\n').filter(Boolean) : [];
    const inspectBody = existsSync(inspectFile) ? readFileSync(inspectFile, 'utf8') : '';
    return { status: r.status, out: r.stdout, err: r.stderr, calls, inspectBody, tmp };
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
}

test('verify-container.sh builds ephemeral image, verifies contents and endpoints, and cleans up', () => {
  const res = runWithFakeDocker([]);
  assert.equal(res.status, 0, `${res.out}\n${res.err}`);

  const buildCall = res.calls.find(c => c.startsWith('build '));
  assert.ok(buildCall, `expected docker build call:\n${res.calls.join('\n')}`);
  assert.match(buildCall, /-f .*Dockerfile -t codename-kaiju-verify:/);

  for (const needle of [
    'node -v',
    'wget',
    'npm',
    'npx',
    'corepack',
    'yarn',
    'yarnpkg',
    '/usr/local/lib/node_modules/npm',
    '/usr/local/lib/node_modules/corepack',
    '/app/dist',
    '/app/ui/dist',
    '*.map',
    '/app/ui/dist/icon.svg',
    'icon-512.png',
    'favicon.ico',
    'sw.js',
    'nzb_failure_video.mp4',
    'open_title_again_video.mp4',
  ]) {
    assert.ok(res.inspectBody.includes(needle), `static container check must cover ${needle}`);
  }

  const syntax = spawnSync('sh', ['-n'], { input: res.inspectBody, encoding: 'utf8' });
  assert.equal(syntax.status, 0, `inner container sh script must be valid POSIX sh:\n${syntax.stderr}`);

  const runBoot = res.calls.find(c => c.startsWith('run -d --rm '));
  assert.ok(runBoot, `expected ephemeral docker run -d --rm:\n${res.calls.join('\n')}`);
  assert.match(runBoot, /-v .*codename-kaiju-config-.*:\/app\/config/);

  assert.ok(res.calls.some(c => c.includes('http://127.0.0.1:1337/health')), 'must check /health');
  assert.ok(res.calls.some(c => c.includes('http://127.0.0.1:1337/')), 'must check /');
  assert.ok(res.calls.some(c => c.startsWith('stop ')), 'must stop container cleanly');
  assert.ok(res.calls.some(c => c.startsWith('image rm ')), 'must remove ephemeral built image on exit');
});

test('verify-container.sh uses a caller-provided image tag without building or deleting it', () => {
  const res = runWithFakeDocker(['codename-kaiju:custom-tag']);
  assert.equal(res.status, 0, `${res.out}\n${res.err}`);
  assert.ok(!res.calls.some(c => c.startsWith('build ')), 'must not build when tag is given');
  assert.ok(!res.calls.some(c => c.startsWith('image rm ')), 'must not delete caller-provided image');
  assert.ok(res.calls.some(c => c.includes('codename-kaiju:custom-tag')), 'must inspect and run caller image');
});

test('verify-container.sh fails on unhealthy /health JSON and still cleans up ephemeral image', () => {
  const res = runWithFakeDocker([], { healthBody: '{"status":"degraded"}' });
  assert.notEqual(res.status, 0, 'unhealthy /health must fail');
  assert.ok(res.calls.some(c => c.startsWith('image rm ')), 'must still clean up ephemeral built image');
});

test('verify-container.sh fails when / does not return <!doctype html', () => {
  const res = runWithFakeDocker([], { rootBody: 'not html at all' });
  assert.notEqual(res.status, 0, 'non-HTML root response must fail');
  assert.ok(res.calls.some(c => c.startsWith('image rm ')), 'must still clean up ephemeral built image');
});

test('verify-container.sh fails fast when container exits before becoming healthy', () => {
  const res = runWithFakeDocker([], { containerCrashes: true });
  assert.notEqual(res.status, 0, 'crashed container must fail');
  assert.ok(res.calls.some(c => c.startsWith('logs ')), 'must dump container logs on startup crash');
  assert.ok(res.calls.some(c => c.startsWith('image rm ')), 'must still clean up ephemeral built image');
});

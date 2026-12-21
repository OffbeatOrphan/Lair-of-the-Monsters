// The production build and container runtime keep only what the running app serves:
// - The editable vector logo stays in ui/assets/icon.svg, never copied into ui/dist/, while ui/public/ keeps the
//   served runtime assets.
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));

const REQUIRED_PUBLIC_ASSETS = [
  'icon-512.png',
  'favicon.ico',
  'sw.js',
  'nzb_failure_video.mp4',
  'open_title_again_video.mp4',
];

test('editable vector logo lives in ui/assets/icon.svg and not in ui/public/', () => {
  const sourceSvg = join(REPO, 'ui/assets/icon.svg');
  assert.ok(existsSync(sourceSvg), 'ui/assets/icon.svg must exist as the editable vector logo');
  assert.match(readFileSync(sourceSvg, 'utf8'), /<svg\b/);
  assert.ok(!existsSync(join(REPO, 'ui/public/icon.svg')), 'ui/public/icon.svg must be moved out of served public assets');

  for (const asset of REQUIRED_PUBLIC_ASSETS) {
    assert.ok(existsSync(join(REPO, 'ui/public', asset)), `ui/public/${asset} must remain in ui/public/`);
  }
});

test('built ui/dist/ omits icon.svg and keeps all required public assets', () => {
  const uiDist = join(REPO, 'ui/dist');
  assert.ok(existsSync(join(uiDist, 'index.html')), 'ui/dist/index.html missing — run npm run build:ui first');
  assert.ok(!existsSync(join(uiDist, 'icon.svg')), 'ui/dist/ must not ship icon.svg');

  for (const asset of REQUIRED_PUBLIC_ASSETS) {
    assert.ok(existsSync(join(uiDist, asset)), `ui/dist/${asset} must be copied from ui/public/`);
  }
});

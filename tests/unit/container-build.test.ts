// The production build and container runtime keep only what the running app serves:
// - The editable vector logo stays in ui/assets/icon.svg, never copied into ui/dist/, while ui/public/ keeps the
//   served runtime assets.
import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));

function walk(dir: string): string[] {
  if (!existsSync(dir)) return [];
  return readdirSync(dir).flatMap((entry) => {
    const full = join(dir, entry);
    return statSync(full).isDirectory() ? walk(full) : [relative(REPO, full)];
  });
}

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

test('production builds omit .js.map source maps from dist/ and ui/dist/', () => {
  const tsconfig = JSON.parse(readFileSync(join(REPO, 'tsconfig.json'), 'utf8'));
  assert.equal(tsconfig.compilerOptions?.sourceMap, false, 'tsconfig.json must not emit source maps into dist/');

  const viteConfig = readFileSync(join(REPO, 'ui/vite.config.ts'), 'utf8');
  assert.match(viteConfig, /\bsourcemap:\s*false\b/, 'ui/vite.config.ts must disable source maps');

  assert.ok(existsSync(join(REPO, 'dist/server.js')), 'dist/server.js missing — run npm run build first');
  assert.ok(existsSync(join(REPO, 'ui/dist/index.html')), 'ui/dist/index.html missing — run npm run build:ui first');

  const backendMaps = walk(join(REPO, 'dist')).filter((p) => p.endsWith('.map'));
  assert.deepEqual(backendMaps, [], `dist/ must not contain source maps: ${backendMaps.slice(0, 5).join(', ')}`);

  const uiMaps = walk(join(REPO, 'ui/dist')).filter((p) => p.endsWith('.map'));
  assert.deepEqual(uiMaps, [], `ui/dist/ must not contain source maps: ${uiMaps.slice(0, 5).join(', ')}`);
});

test('Dockerfile build stages guarantee no .map files reach Stage 4', () => {
  const dockerfile = readFileSync(join(REPO, 'Dockerfile'), 'utf8');
  const uiStage = /^FROM node:24-alpine AS ui-builder[\s\S]*?(?=^FROM )/m.exec(dockerfile)?.[0] ?? '';
  const backendStage = /^FROM node:24-alpine AS backend-builder[\s\S]*?(?=^FROM )/m.exec(dockerfile)?.[0] ?? '';

  assert.match(uiStage, /find\s+dist\s+-name\s+['"]\*\.map['"]/, 'ui-builder stage must strip any .map files from dist');
  assert.match(backendStage, /find\s+dist\s+-name\s+['"]\*\.map['"]/, 'backend-builder stage must strip any .map files from dist');
});

test('Dockerfile Stage 4 runtime trims npm, corepack, and yarn while keeping node and wget', () => {
  const dockerfile = readFileSync(join(REPO, 'Dockerfile'), 'utf8');
  const runtimeStage = /^FROM node:24-alpine AS runtime[\s\S]*$/m.exec(dockerfile)?.[0] ?? '';
  assert.ok(runtimeStage.length > 0, 'Dockerfile must define a node:24-alpine runtime stage');

  // Join backslash-continued lines so we check the single RUN layer that installs prod deps and trims leftovers.
  const joined = runtimeStage.replace(/\\\r?\n\s*/g, ' ');
  const installLayer = /^RUN\s+npm ci --omit=dev[^\n]*$/m.exec(joined)?.[0] ?? '';
  assert.ok(installLayer.length > 0, 'runtime stage must install production dependencies with npm ci --omit=dev');
  assert.match(installLayer, /npm cache clean --force/);

  for (const trimmed of [
    '/usr/local/lib/node_modules/npm',
    '/usr/local/lib/node_modules/corepack',
    '/usr/local/bin/npm',
    '/usr/local/bin/npx',
    '/usr/local/bin/corepack',
    '/usr/local/bin/yarn',
    '/usr/local/bin/yarnpkg',
    '/opt/yarn*',
    '/root/.npm',
  ]) {
    assert.ok(installLayer.includes(trimmed), `runtime install layer must remove ${trimmed}`);
  }

  assert.doesNotMatch(installLayer, /\/usr\/local\/bin\/node\b|\/usr\/bin\/wget\b|\bwget\b/, 'runtime trim must keep node and wget');
  assert.match(runtimeStage, /^HEALTHCHECK[\s\S]*\bwget\b.*\/health/m, 'HEALTHCHECK must keep using wget');
  assert.match(runtimeStage, /^CMD\s+\["node",\s*"dist\/server\.js"\]$/m, 'runtime CMD must keep running node dist/server.js');
});

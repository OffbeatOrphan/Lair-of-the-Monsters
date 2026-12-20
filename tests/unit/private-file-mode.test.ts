// Private 0o600 file modes across replaceFile and runtime/config writers in src/,
// verifying both newly created files and tightening pre-existing 0o644 files.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { after, mock, test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { replaceFile } from '../../src/utils/replaceFile.ts';
import { startStartupCheck } from '../../src/setup/startupCheck.ts';
import { captureLogs } from './capture-logs.ts';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const REAL_CONFIG_DIR = path.join(repoRoot, 'config');

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-private-mode-'));
const mapPath = (p: fs.PathLike): fs.PathLike => {
  const s = String(p);
  if (s === REAL_CONFIG_DIR) return tmpDir;
  if (s.startsWith(REAL_CONFIG_DIR + path.sep)) return path.join(tmpDir, s.slice(REAL_CONFIG_DIR.length + 1));
  return p;
};

const real = {
  existsSync: fs.existsSync,
  statSync: fs.statSync,
  lstatSync: fs.lstatSync,
  mkdirSync: fs.mkdirSync,
  readFileSync: fs.readFileSync,
  writeFileSync: fs.writeFileSync,
  appendFileSync: fs.appendFileSync,
  chmodSync: fs.chmodSync,
  rmSync: fs.rmSync,
  renameSync: fs.renameSync,
  unlinkSync: fs.unlinkSync,
};

const prevUmask = process.umask(0o022);
mock.method(fs, 'existsSync', (p: fs.PathLike) => real.existsSync(mapPath(p)));
mock.method(fs, 'statSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.statSync as (...a: unknown[]) => fs.Stats)(mapPath(p), ...rest));
mock.method(fs, 'lstatSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.lstatSync as (...a: unknown[]) => fs.Stats)(mapPath(p), ...rest));
mock.method(fs, 'mkdirSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.mkdirSync as (...a: unknown[]) => unknown)(mapPath(p), ...rest));
mock.method(fs, 'readFileSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.readFileSync as (...a: unknown[]) => unknown)(mapPath(p), ...rest));
mock.method(fs, 'writeFileSync', (p: fs.PathLike, data: unknown, ...rest: unknown[]) =>
  (real.writeFileSync as (...a: unknown[]) => void)(mapPath(p), data, ...rest));
mock.method(fs, 'appendFileSync', (p: fs.PathLike, data: unknown, ...rest: unknown[]) =>
  (real.appendFileSync as (...a: unknown[]) => void)(mapPath(p), data, ...rest));
mock.method(fs, 'chmodSync', (p: fs.PathLike, mode: fs.Mode) => real.chmodSync(mapPath(p), mode));
mock.method(fs, 'rmSync', (p: fs.PathLike, ...rest: unknown[]) =>
  (real.rmSync as (...a: unknown[]) => void)(mapPath(p), ...rest));
mock.method(fs, 'renameSync', (from: fs.PathLike, to: fs.PathLike) =>
  real.renameSync(mapPath(from), mapPath(to)));
mock.method(fs, 'unlinkSync', (p: fs.PathLike) => real.unlinkSync(mapPath(p)));

after(() => {
  mock.restoreAll();
  process.umask(prevUmask);
  fs.rmSync(tmpDir, { recursive: true, force: true });
});

const modeOf = (filePath: string) => real.statSync(filePath).mode & 0o777;

test('replaceFile defaults to 0o600 and tightens pre-existing 0o644 files to 0o600', () => {
  const fresh = path.join(tmpDir, 'replace-fresh.json');
  replaceFile(fresh, '{"ok":true}');
  assert.equal(modeOf(fresh), 0o600, 'new file created via replaceFile defaults to 0o600');

  const loose = path.join(tmpDir, 'replace-loose.json');
  real.writeFileSync(loose, '{"old":true}', { mode: 0o644 });
  real.chmodSync(loose, 0o644);
  assert.equal(modeOf(loose), 0o644);

  replaceFile(loose, '{"tight":true}', 0o600);
  assert.equal(modeOf(loose), 0o600, 'existing 0o644 file tightened to 0o600 on overwrite');
});

test('runtime config/state writers create 0o600 files and tighten pre-existing 0o644 files', async () => {
  // plays.json
  const playsPath = path.join(tmpDir, 'plays.json');
  const { pressOf } = await import('../../src/status/plays.ts');
  real.writeFileSync(playsPath, '{"plays":[]}', { mode: 0o644 });
  real.chmodSync(playsPath, 0o644);
  pressOf({ key: 'k1', title: 'Film (2025)', releases: ['Film.2025.1080p'], fresh: true }).played('Film.2025.1080p', 'Idx');
  assert.equal(modeOf(playsPath), 0o600, 'plays.json tightened to 0o600');

  // search-memory.json
  const searchMemoryPath = path.join(tmpDir, 'search-memory.json');
  const { playedFrom } = await import('../../src/play/searchMemory.ts');
  real.writeFileSync(searchMemoryPath, '{}', { mode: 0o644 });
  real.chmodSync(searchMemoryPath, 0o644);
  playedFrom({ show: 'tt1234567', type: 'series' }, { title: 'Show.S01E01', foundBy: ['name:tmdb:season "Alt Show"'] });
  assert.equal(modeOf(searchMemoryPath), 0o600, 'search-memory.json tightened to 0o600');

  // healthy-nzbs.json & dead-nzbs.json
  const readyPath = path.join(tmpDir, 'healthy-nzbs.json');
  const deadPath = path.join(tmpDir, 'dead-nzbs.json');
  const { saveCacheToDisk } = await import('../../src/play/sourceMemory.ts');
  real.writeFileSync(readyPath, '{}', { mode: 0o644 });
  real.chmodSync(readyPath, 0o644);
  real.writeFileSync(deadPath, '{}', { mode: 0o644 });
  real.chmodSync(deadPath, 0o644);
  saveCacheToDisk();
  assert.equal(modeOf(readyPath), 0o600, 'healthy-nzbs.json tightened to 0o600');
  assert.equal(modeOf(deadPath), 0o600, 'dead-nzbs.json tightened to 0o600');

  // regeneration-groups.json
  const regenPath = path.join(tmpDir, 'regeneration-groups.json');
  const { createRegenerationGroup } = await import('../../src/play/regeneration.ts');
  real.writeFileSync(regenPath, '[]', { mode: 0o644 });
  real.chmodSync(regenPath, 0o644);
  createRegenerationGroup('g1', [], { sessionKey: 'k1:movie:tt1234567::', type: 'movie', imdbId: 'tt1234567' });
  assert.equal(modeOf(regenPath), 0o600, 'regeneration-groups.json tightened to 0o600');

  // stream-links.jsonl (both create and append tightening a pre-existing 0o644 file)
  const linksPath = path.join(tmpDir, 'stream-links.jsonl');
  const { linkRefsOf } = await import('../../src/play/streamLinks.ts');
  real.writeFileSync(linksPath, '', { mode: 0o644 });
  real.chmodSync(linksPath, 0o644);
  linkRefsOf([{ nzbUrl: 'https://idx.example/get?id=1', title: 'Film.2025.1080p', indexerName: 'Idx' }]);
  assert.equal(modeOf(linksPath), 0o600, 'stream-links.jsonl tightened to 0o600 on append');

  // playing
  const playingPath = path.join(tmpDir, 'playing');
  const { videoSending } = await import('../../src/play/playingFile.ts');
  real.writeFileSync(playingPath, 'old\n', { mode: 0o644 });
  real.chmodSync(playingPath, 0o644);
  const stopPlaying = videoSending();
  try {
    assert.equal(modeOf(playingPath), 0o600, 'playing file tightened to 0o600');
  } finally {
    stopPlaying();
  }

  // stats.json
  const statsPath = path.join(tmpDir, 'stats.json');
  const { trackQuery } = await import('../../src/statsTracker.ts');
  real.writeFileSync(statsPath, '{}', { mode: 0o644 });
  real.chmodSync(statsPath, 0o644);
  trackQuery('Idx', true, 100, 5);
  assert.equal(modeOf(statsPath), 0o600, 'stats.json tightened to 0o600');

  // startup-check.json
  const startupDir = fs.mkdtempSync(path.join(tmpDir, 'startup-'));
  const startupFile = path.join(startupDir, 'startup-check.json');
  real.writeFileSync(startupFile, '{}', { mode: 0o644 });
  real.chmodSync(startupFile, 0o644);
  await captureLogs(() => startStartupCheck({
    configDir: startupDir,
    version: '0.5.1',
    settingsLost: () => null,
    altmount: async () => ({ ok: true, message: '' }),
    providerLogin: () => null,
    testLogin: async () => ({ ok: true, message: '' }),
  }));
  assert.equal(modeOf(startupFile), 0o600, 'startup-check.json tightened to 0o600');
});

test('every fs.writeFileSync and fs.appendFileSync call in src/ enforces private 0o600 mode', () => {
  const offenders: string[] = [];
  const walk = (dir: string) => {
    for (const entry of real.existsSync(dir) ? fs.readdirSync(dir, { withFileTypes: true }) : []) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.name.endsWith('.ts')) {
        const text = real.readFileSync(full, 'utf8') as string;
        const rel = path.relative(repoRoot, full);
        if (rel === 'src/utils/replaceFile.ts') continue;
        const lines = text.split('\n');
        lines.forEach((line, idx) => {
          if (/\b(?:writeFileSync|appendFileSync)\s*\(/.test(line)) {
            const snippet = lines.slice(idx, idx + 8).join('\n');
            if (!/mode:\s*0o600/.test(snippet)) offenders.push(`${rel}:${idx + 1}: ${line.trim()}`);
          }
        });
      }
    }
  };
  walk(path.join(repoRoot, 'src'));
  assert.deepEqual(offenders, [], `Found file writes without mode 0o600:\n${offenders.join('\n')}`);
});

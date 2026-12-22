// Monthly check for outdated and deprecated packages across the app (.) and settings app (ui/):
//   node scripts/package-staleness.mjs [--report-only] [--root <dir>]
// Queries npm for outdated direct dependencies and live deprecation notices, and also scans both
// lockfiles for deprecated transitive packages. Works with or without node_modules installed.
// Exit 0 when all packages are up to date within their major version and none are deprecated
// (major updates outside package.json ranges are listed for visibility without failing).
// Exit 1 on npm/registry errors, deprecated packages, or minor/patch updates (unless --report-only,
// which still exits 1 on npm/registry errors).
import { execFile } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);

const REPO = fileURLToPath(new URL('..', import.meta.url));
const FOLDERS = [
  { dir: '.', label: '. (app)' },
  { dir: 'ui', label: 'ui (settings app)' },
];
const TRIES = 3;
const CONCURRENCY = 8;
const WAIT_MS = Number(process.env.PACKAGE_STALENESS_WAIT_MS ?? 2_000);

const sleep = ms => (ms > 0 ? new Promise(r => setTimeout(r, ms)) : Promise.resolve());

function readJson(path) {
  try {
    return JSON.parse(readFileSync(path, 'utf8'));
  } catch {
    return null;
  }
}

function majorOf(version) {
  const m = /^(\d+)\./.exec(String(version ?? '').trim());
  return m ? Number(m[1]) : null;
}

function nameFromLockPath(lockPath, info) {
  if (typeof info?.name === 'string' && info.name.trim()) return info.name.trim();
  const idx = lockPath.lastIndexOf('node_modules/');
  return idx === -1 ? lockPath : lockPath.slice(idx + 'node_modules/'.length);
}

function isNpmErrorObject(parsed) {
  return (
    parsed !== null
    && typeof parsed === 'object'
    && !Array.isArray(parsed)
    && parsed.error
    && typeof parsed.error === 'object'
    && !('wanted' in parsed.error)
    && !('latest' in parsed.error)
  );
}

function plural(n, singular, pluralForm = `${singular}s`) {
  return `${n} ${n === 1 ? singular : pluralForm}`;
}

async function runNpm(args, cwd) {
  try {
    const { stdout, stderr } = await execFileAsync('npm', args, {
      cwd,
      encoding: 'utf8',
      maxBuffer: 1 << 28,
    });
    return { status: 0, stdout, stderr };
  } catch (err) {
    return {
      status: typeof err.code === 'number' ? err.code : 1,
      stdout: typeof err.stdout === 'string' ? err.stdout : '',
      stderr: typeof err.stderr === 'string' ? err.stderr : '',
    };
  }
}

async function fetchOutdated(cwd) {
  for (let attempt = 1; attempt <= TRIES; attempt++) {
    const r = await runNpm(['outdated', '--json'], cwd);
    const text = r.stdout.trim();
    if (r.status === 0 && text === '') return {};
    try {
      const parsed = JSON.parse(text);
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed) && !isNpmErrorObject(parsed)) {
        return parsed;
      }
    } catch {
      /* not valid JSON: retry */
    }
    if (attempt < TRIES) await sleep(WAIT_MS);
  }
  return null;
}

async function fetchDeprecated(cwd, spec) {
  for (let attempt = 1; attempt <= TRIES; attempt++) {
    const r = await runNpm(['view', spec, 'deprecated', '--json'], cwd);
    const text = r.stdout.trim();
    if (r.status === 0) {
      if (text === '') return { ok: true, message: null };
      try {
        const parsed = JSON.parse(text);
        if (typeof parsed === 'string') return { ok: true, message: parsed.trim() || null };
        if (Array.isArray(parsed)) {
          const msg = parsed.find(item => typeof item === 'string' && item.trim());
          return { ok: true, message: msg ? msg.trim() : null };
        }
      } catch {
        /* invalid JSON: retry */
      }
    }
    if (attempt < TRIES) await sleep(WAIT_MS);
  }
  return { ok: false, message: null };
}

async function mapConcurrent(items, limit, fn) {
  const results = new Array(items.length);
  let next = 0;
  async function worker() {
    while (next < items.length) {
      const i = next++;
      results[i] = await fn(items[i], i);
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return results;
}

function classifyOutdated(raw, pkgJson, lock) {
  const runtimeDeps = new Set(Object.keys(pkgJson.dependencies ?? {}));
  const devDeps = new Set(Object.keys(pkgJson.devDependencies ?? {}));
  const lockPackages = lock.packages ?? {};
  const minorPatch = [];
  const major = [];

  for (const [name, value] of Object.entries(raw)) {
    const entries = Array.isArray(value) ? value : [value];
    for (const entry of entries) {
      if (!entry || typeof entry !== 'object') continue;
      const locked = lockPackages[`node_modules/${name}`]?.version;
      const current = entry.current ?? locked;
      const wanted = entry.wanted;
      const latest = entry.latest;
      if (!wanted && !latest) continue;
      if (current && current === wanted && current === latest) continue;

      const kind = runtimeDeps.has(name) ? 'runtime' : devDeps.has(name) ? 'dev' : 'other';
      if (!current || (wanted && current !== wanted)) {
        minorPatch.push({ name, current: current ?? 'missing', wanted: wanted ?? latest, latest: latest ?? wanted, kind, mode: 'wanted' });
        continue;
      }

      const curMajor = majorOf(current);
      const latMajor = majorOf(latest);
      if (curMajor !== null && latMajor !== null && curMajor > 0 && curMajor === latMajor) {
        minorPatch.push({ name, current, wanted, latest, kind, mode: 'pinned' });
      } else {
        major.push({ name, current, wanted, latest, kind });
      }
    }
  }

  minorPatch.sort((a, b) => a.name.localeCompare(b.name));
  major.sort((a, b) => a.name.localeCompare(b.name));
  return { minorPatch, major };
}

function collectLockfileDeprecations(pkgJson, lock) {
  const directNames = new Set([
    ...Object.keys(pkgJson.dependencies ?? {}),
    ...Object.keys(pkgJson.devDependencies ?? {}),
  ]);
  const found = new Map();
  for (const [lockPath, info] of Object.entries(lock.packages ?? {})) {
    if (!lockPath || !info || typeof info.deprecated !== 'string') continue;
    const message = info.deprecated.trim();
    if (!message) continue;
    const name = nameFromLockPath(lockPath, info);
    const version = info.version ?? 'unknown';
    const isDirect = lockPath === `node_modules/${name}` && directNames.has(name);
    const key = `${name}@${version}`;
    if (!found.has(key) || isDirect) {
      found.set(key, {
        name,
        version,
        message,
        scope: isDirect ? 'direct' : 'transitive',
        source: 'lockfile',
      });
    }
  }
  return found;
}

async function checkFolder(rootDir, folder) {
  const cwd = join(rootDir, folder.dir);
  const pkgJson = readJson(join(cwd, 'package.json'));
  const lock = readJson(join(cwd, 'package-lock.json'));
  if (!pkgJson || !lock) {
    return { folder, error: `FAIL ${folder.label}: could not read package.json or package-lock.json` };
  }

  const rawOutdated = await fetchOutdated(cwd);
  if (!rawOutdated) {
    return { folder, error: `FAIL ${folder.label}: npm gave no answer about outdated packages` };
  }
  const { minorPatch, major } = classifyOutdated(rawOutdated, pkgJson, lock);

  const deprecatedMap = collectLockfileDeprecations(pkgJson, lock);
  const directSpecs = [];
  const directNames = [
    ...new Set([
      ...Object.keys(pkgJson.dependencies ?? {}),
      ...Object.keys(pkgJson.devDependencies ?? {}),
    ]),
  ].sort();

  for (const name of directNames) {
    const version = lock.packages?.[`node_modules/${name}`]?.version
      ?? readJson(join(cwd, 'node_modules', name, 'package.json'))?.version;
    if (version) directSpecs.push({ name, version, spec: `${name}@${version}` });
  }

  const viewResults = await mapConcurrent(directSpecs, CONCURRENCY, async item => ({
    ...item,
    ...(await fetchDeprecated(cwd, item.spec)),
  }));

  const failedView = viewResults.find(r => !r.ok);
  if (failedView) {
    return {
      folder,
      error: `FAIL ${folder.label}: npm gave no answer about deprecated status for ${failedView.spec}`,
    };
  }

  for (const item of viewResults) {
    if (!item.message) continue;
    deprecatedMap.set(item.spec, {
      name: item.name,
      version: item.version,
      message: item.message,
      scope: 'direct',
      source: 'registry',
    });
  }

  const deprecated = [...deprecatedMap.values()].sort(
    (a, b) => a.name.localeCompare(b.name) || a.version.localeCompare(b.version),
  );

  return { folder, error: null, minorPatch, major, deprecated };
}

function formatFolderLines(result) {
  const lines = [`${result.folder.label}:`];
  if (result.minorPatch.length === 0) {
    lines.push('  Minor/patch updates: none (up to date within major versions).');
  } else {
    lines.push(`  Minor/patch updates (${result.minorPatch.length}):`);
    for (const u of result.minorPatch) {
      const target = u.mode === 'pinned'
        ? `latest ${u.latest} (pinned, ${u.kind})`
        : `wanted ${u.wanted} (latest ${u.latest}, ${u.kind})`;
      lines.push(`    - ${u.name}: ${u.current} -> ${target}`);
    }
  }

  if (result.deprecated.length === 0) {
    lines.push('  Deprecated packages: none.');
  } else {
    lines.push(`  Deprecated packages (${result.deprecated.length}):`);
    for (const d of result.deprecated) {
      lines.push(`    - ${d.name}@${d.version} (${d.scope}, ${d.source}): ${d.message}`);
    }
  }

  if (result.major.length === 0) {
    lines.push('  Major updates (outside package.json range): none.');
  } else {
    lines.push(`  Major updates (outside package.json range, ${result.major.length}):`);
    for (const u of result.major) {
      lines.push(`    - ${u.name}: ${u.current} -> latest ${u.latest} (${u.kind})`);
    }
  }
  return lines;
}

function parseArgs(argv) {
  let rootDir = REPO;
  let reportOnly = false;
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === '--report-only') {
      reportOnly = true;
    } else if (arg === '--root' && i + 1 < argv.length) {
      rootDir = resolve(argv[++i]);
    } else {
      throw new Error(`Unknown argument: ${arg}`);
    }
  }
  return { rootDir, reportOnly };
}

async function main() {
  const { rootDir, reportOnly } = parseArgs(process.argv.slice(2));
  console.log('Package staleness check');
  console.log('');

  let hasError = false;
  let totalMinorPatch = 0;
  let totalDeprecated = 0;
  let totalMajor = 0;

  for (const folder of FOLDERS) {
    const result = await checkFolder(rootDir, folder);
    if (result.error) {
      console.error(result.error);
      hasError = true;
      continue;
    }
    totalMinorPatch += result.minorPatch.length;
    totalDeprecated += result.deprecated.length;
    totalMajor += result.major.length;
    for (const line of formatFolderLines(result)) console.log(line);
    console.log('');
  }

  if (hasError) {
    process.exitCode = 1;
    return;
  }

  console.log(
    `Summary: ${plural(totalMinorPatch, 'minor/patch update')}, ${totalDeprecated} deprecated, ${plural(totalMajor, 'major update')} available.`,
  );
  if (totalMinorPatch > 0 || totalDeprecated > 0) {
    console.log('Action needed: review minor/patch updates and deprecated packages above.');
    process.exitCode = reportOnly ? 0 : 1;
  } else {
    console.log('All packages are up to date within their major versions and none are deprecated.');
    process.exitCode = 0;
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(err => {
    console.error(`FAIL: ${err.message}`);
    process.exitCode = 1;
  });
}

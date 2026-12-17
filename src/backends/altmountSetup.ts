/**
 * Built-in AltMount. With ALTMOUNT_BUILT_IN on, Codename: Kaiju's compose file runs AltMount beside it
 * and Codename: Kaiju sets it up through AltMount's own HTTP API (calls proved against a real v0.4.0):
 * - registers AltMount's only user (`POST /api/auth/register`, public while AltMount has no users) with a password
 *   Codename: Kaiju generates and keeps in config.json (`altmountBuiltIn`);
 * - logs in (`POST /api/auth/login`; the token comes only as a `JWT` cookie) and keeps the user's API key
 *   (`altmountApiKey`), which the stream route checks;
 * - writes AltMount's own settings (import, streaming, segment_cache, health, par2_repair, stremio, sabnzbd,
 *   and system memory_limit_mb), merging each whole section so untouched fields stay intact;
 * - writes the Usenet provider: when the Distributor is in use, AltMount gets only `distributor.altmountDoor()`
 *   (replacing any earlier real provider, never leaving it beside the new one) via `PATCH /api/config/providers`
 *   so `stream_inflight_requests` takes effect; otherwise it writes Codename: Kaiju's real provider as before.
 *   A provider save drops AltMount's connections, so it waits while a video plays.
 * Every step reads first, writes only what differs, and reads back to verify, so a second start changes nothing.
 */

import crypto from 'node:crypto';
import { config, configData, saveConfigFile, appProvider } from '../config/index.js';
import { healthCheckConnectionCap } from '../health/nntpConnection.js';
import { distributor } from '../distributor/index.js';
import { videoPlaying } from '../play/playingFile.js';

const REQUEST_TIMEOUT_MS = 15_000;
const FIRST_RETRY_MS = 1_000;
const MAX_RETRY_MS = 30_000;
const PLAYING_WAIT_MS = 5_000;
/** The plan's connections when Codename: Kaiju's provider names none (the Usenet form shows the same 20). */
export const ALTMOUNT_DEFAULT_CONNECTIONS = 20;

/**
 * AltMount's max_connections when the Distributor is not in use: the plan's connections less what Codename: Kaiju's
 * own checks may hold at once (their cap, 8 unless set), so the two together stay within the plan. Never under 1.
 */
function altmountConnections(plan: number | undefined): number {
  return Math.max(1, (plan && plan > 0 ? plan : ALTMOUNT_DEFAULT_CONNECTIONS) - healthCheckConnectionCap());
}

const USERNAME = 'codename-kaiju';

/** True when Codename: Kaiju owns its AltMount (the compose file sets ALTMOUNT_BUILT_IN). */
export function isAltmountBuiltIn(): boolean {
  const v = (process.env.ALTMOUNT_BUILT_IN ?? '').toLowerCase();
  return v === 'true' || v === '1';
}

const ALTMOUNT_SECTIONS: Record<string, Record<string, boolean | number>> = {
  import: {
    max_processor_workers: 4,
    queue_processing_interval_seconds: 1,
    max_download_prefetch: 10,
    stream_headroom_connections: 0,
    failed_item_retention_hours: 1,
    segment_sample_percentage: 1,
  },
  streaming: {
    max_prefetch: 60,
    read_timeout_seconds: 120,
  },
  segment_cache: {
    enabled: false,
    memory_mb: 256,
    max_size_gb: 10,
    expiry_hours: 24,
  },
  health: {
    enabled: false,
    acceptable_missing_segments_percentage: 0,
  },
  par2_repair: {
    enabled: false,
  },
  stremio: {
    enabled: true,
    nzb_ttl_hours: 1,
  },
  sabnzbd: {
    delete_guard_max_folders: 50,
  },
};
const ALTMOUNT_MEMORY_LIMIT_MB = 0;

interface RealProviderBody {
  host: string; port: number; username: string; password: string; max_connections: number;
  tls: boolean; insecure_tls: boolean; enabled: boolean; is_backup_provider: boolean;
}

interface DistributorProviderBody extends RealProviderBody {
  min_connections_alive: number;
  inflight_requests: number;
  stat_inflight_requests: number;
  stream_inflight_requests: number;
  quota_bytes: number;
  max_article_age_days: number;
}

type BuiltInRecord = NonNullable<typeof configData.altmountBuiltIn> & { settingsSig?: string };

/** Watched fields that trigger AltMount v0.4.0's pool rebuild when changed in PATCH /api/config/providers. */
const WATCHED_VISIBLE_FIELDS = [
  'host', 'port', 'username', 'max_connections', 'min_connections_alive',
  'inflight_requests', 'stat_inflight_requests', 'tls', 'insecure_tls',
  'enabled', 'is_backup_provider', 'quota_bytes',
] as const;

function wantedDistributorProvider(): DistributorProviderBody {
  const door = distributor.altmountDoor();
  return {
    host: door.host,
    port: door.port,
    username: door.username,
    password: door.password,
    max_connections: door.connections,
    min_connections_alive: 2,
    inflight_requests: 10,
    stat_inflight_requests: 100,
    stream_inflight_requests: 10,
    tls: false,
    insecure_tls: false,
    enabled: true,
    is_backup_provider: false,
    quota_bytes: 0,
    max_article_age_days: 0,
  };
}

/** What AltMount should hold when the Distributor is not in use: Codename: Kaiju's provider (`appProvider`), or nothing. */
function wantedRealProvider(): RealProviderBody | null {
  const p = appProvider(configData.healthChecks?.providers ?? []);
  if (!p) return null;
  return {
    host: p.host,
    port: p.port || 563,
    username: p.username ?? '',
    password: p.password ?? '',
    max_connections: altmountConnections(p.connections),
    tls: p.useTLS !== false,
    insecure_tls: configData.healthChecks?.verifyTlsCertificates === false,
    enabled: true,
    is_backup_provider: false,
  };
}

const digest = (x: unknown) => crypto.createHash('sha256').update(JSON.stringify(x)).digest('hex');
const SETTINGS_SIG = digest({ sections: ALTMOUNT_SECTIONS, memory_limit_mb: ALTMOUNT_MEMORY_LIMIT_MB });

/** AltMount v0.4.0 omits `import.failed_item_retention_hours` from GET /api/config JSON. */
function sectionFieldMatches(section: string, key: string, got: unknown, want: boolean | number, settingsRecorded: boolean): boolean {
  if (section === 'import' && key === 'failed_item_retention_hours' && got === undefined) return settingsRecorded;
  if (typeof want === 'boolean') {
    if (want) return got === true;
    return got === false || (got === undefined && settingsRecorded);
  }
  return got === want;
}

function sectionMatches(section: string, current: Record<string, unknown> | undefined, desired: Record<string, boolean | number>, settingsRecorded: boolean): boolean {
  if (!current || typeof current !== 'object') return false;
  return Object.entries(desired).every(([k, want]) => sectionFieldMatches(section, k, current[k], want, settingsRecorded));
}

function memoryLimitMatches(got: unknown): boolean {
  return got === undefined || got === null || got === ALTMOUNT_MEMORY_LIMIT_MB;
}

function providerFieldMatches(key: typeof WATCHED_VISIBLE_FIELDS[number], got: Record<string, unknown>, want: DistributorProviderBody): boolean {
  const actual = got[key];
  const expected = want[key];
  if (typeof expected === 'boolean') return Boolean(actual) === expected;
  if (key === 'quota_bytes') return (actual ?? 0) === expected;
  return actual === expected;
}

function watchedFieldsMatch(got: Record<string, unknown> | undefined, want: DistributorProviderBody): boolean {
  if (!got || typeof got !== 'object') return false;
  return WATCHED_VISIBLE_FIELDS.every((k) => providerFieldMatches(k, got, want));
}

function distributorProviderMatches(got: Record<string, unknown> | undefined, want: DistributorProviderBody): boolean {
  if (!watchedFieldsMatch(got, want)) return false;
  if (got!.stream_inflight_requests !== undefined && got!.stream_inflight_requests !== want.stream_inflight_requests) return false;
  if (got!.max_article_age_days !== undefined && got!.max_article_age_days !== want.max_article_age_days) return false;
  return true;
}

/** A distinct valid inflight_requests value (1..20) used to force AltMount v0.4.0 to rebuild its pool when pairing stream_inflight_requests. */
function nudgeInflight(v: number): number {
  return v < 20 ? v + 1 : 19;
}

function verifyReadback(
  rb: Record<string, any>,
  checkedProvider: { mode: 'distributor'; want: DistributorProviderBody } | { mode: 'real'; id: string; want: RealProviderBody } | null,
): void {
  const errors: string[] = [];
  for (const [section, desired] of Object.entries(ALTMOUNT_SECTIONS)) {
    const got = rb?.[section];
    for (const [k, want] of Object.entries(desired)) {
      const actual = got?.[k];
      if (section === 'import' && k === 'failed_item_retention_hours' && actual === undefined) continue;
      if (typeof want === 'boolean') {
        if (Boolean(actual) !== want) errors.push(`${section}.${k}: got ${JSON.stringify(actual)}, want ${want}`);
      } else if (actual !== want) {
        errors.push(`${section}.${k}: got ${JSON.stringify(actual)}, want ${want}`);
      }
    }
  }
  if (!memoryLimitMatches(rb?.memory_limit_mb)) {
    errors.push(`memory_limit_mb: got ${JSON.stringify(rb?.memory_limit_mb)}, want ${ALTMOUNT_MEMORY_LIMIT_MB}`);
  }
  if (checkedProvider?.mode === 'distributor') {
    const provs = Array.isArray(rb?.providers) ? rb.providers : [];
    if (provs.length !== 1) {
      errors.push(`providers.length: got ${provs.length}, want 1`);
    } else {
      for (const k of WATCHED_VISIBLE_FIELDS) {
        if (!providerFieldMatches(k, provs[0], checkedProvider.want)) {
          errors.push(`provider.${k}: got ${JSON.stringify(provs[0][k])}, want ${JSON.stringify(checkedProvider.want[k])}`);
        }
      }
    }
  } else if (checkedProvider?.mode === 'real') {
    const provs = Array.isArray(rb?.providers) ? rb.providers : [];
    const found = provs.find((p: { id?: string }) => p.id === checkedProvider.id);
    if (!found) {
      errors.push(`provider ${checkedProvider.id} missing after write`);
    } else {
      for (const k of ['host', 'port', 'username', 'max_connections', 'tls', 'insecure_tls', 'enabled', 'is_backup_provider'] as const) {
        const expected = checkedProvider.want[k];
        const actual = found[k];
        if (typeof expected === 'boolean' ? Boolean(actual) !== expected : actual !== expected) {
          errors.push(`provider.${k}: got ${JSON.stringify(actual)}, want ${JSON.stringify(expected)}`);
        }
      }
    }
  }
  if (errors.length > 0) {
    throw new Error(`AltMount config read-back mismatch: ${errors.join('; ')}`);
  }
}

interface Reply { status: number; body: any; cookie?: string }

async function request(base: string, method: string, path: string, opts: { body?: unknown; cookie?: string } = {}): Promise<Reply> {
  const headers: Record<string, string> = {};
  if (opts.body !== undefined) headers['Content-Type'] = 'application/json';
  if (opts.cookie) headers.Cookie = `JWT=${opts.cookie}`;
  let res: Response;
  try {
    res = await fetch(new URL(path, base), { method, headers, body: opts.body === undefined ? undefined : JSON.stringify(opts.body), signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS) });
  } catch (err) {
    throw new Error(`AltMount is not reachable at ${base} (${(err as Error).message})`);
  }
  const text = await res.text().catch(() => '');
  let body: any = null;
  try { body = JSON.parse(text); } catch { /* not JSON */ }
  const cookie = /(?:^|[;,]\s*)JWT=([^;]+)/.exec(res.headers.get('set-cookie') ?? '')?.[1];
  return { status: res.status, body, cookie };
}

const said = (r: Reply) => r.body?.error?.message || r.body?.error?.details || `status ${r.status}`;

function expectOk(r: Reply, what: string): any {
  if (r.status < 200 || r.status >= 300 || r.body?.success === false) throw new Error(`AltMount ${what} failed: ${said(r)}`);
  return r.body?.data;
}

let deferredTimer: NodeJS.Timeout | undefined;

function clearDeferredSave(): void {
  if (!deferredTimer) return;
  clearTimeout(deferredTimer);
  deferredTimer = undefined;
}

function scheduleDeferredSave(): void {
  if (deferredTimer) return;
  deferredTimer = setTimeout(() => {
    deferredTimer = undefined;
    if (videoPlaying()) {
      scheduleDeferredSave();
      return;
    }
    void ensureBuiltInAltmount();
  }, PLAYING_WAIT_MS);
  deferredTimer.unref();
}

/** One full pass: user, key, AltMount settings, provider, read-back verification. Idempotent. */
async function setUpOnce(): Promise<void> {
  const base = config.altmountUrl;
  if (!base) throw new Error('ALTMOUNT_URL is not set');
  let own = configData.altmountBuiltIn as BuiltInRecord | undefined;
  if (!own) {
    // Kept before registering, so a stop between the two cannot lose the password.
    own = { username: USERNAME, password: crypto.randomBytes(24).toString('base64url') };
    configData.altmountBuiltIn = own;
    saveConfigFile(configData);
  }
  const reg = expectOk(await request(base, 'GET', '/api/auth/registration-status'), 'registration check');
  if (reg?.registration_enabled) {
    expectOk(await request(base, 'POST', '/api/auth/register', { body: { username: own.username, password: own.password } }), 'registration');
    console.log('🧩 AltMount: Codename: Kaiju registered its user');
  }
  const login = await request(base, 'POST', '/api/auth/login', { body: { username: own.username, password: own.password } });
  if (login.status === 401) {
    throw new Error('AltMount already has a user Codename: Kaiju did not make, and Codename: Kaiju cannot log in to it. Remove AltMount\'s config volume to let Codename: Kaiju set it up again.');
  }
  const user = expectOk(login, 'login')?.user;
  if (!login.cookie) throw new Error('AltMount login gave no token');
  if (user?.api_key && configData.altmountApiKey !== user.api_key) {
    configData.altmountApiKey = user.api_key;
    saveConfigFile(configData);
    console.log('🧩 AltMount: Codename: Kaiju keeps its API key');
  }
  const cookie = login.cookie;
  const am = expectOk(await request(base, 'GET', '/api/config', { cookie }), 'config read');

  const settingsRecorded = own.settingsSig === SETTINGS_SIG;
  let wroteAnything = false;

  // Merge each managed section onto what AltMount already holds so untouched fields are never dropped.
  for (const [section, desired] of Object.entries(ALTMOUNT_SECTIONS)) {
    const current = am?.[section] && typeof am[section] === 'object' ? am[section] : {};
    if (!sectionMatches(section, am?.[section], desired, settingsRecorded)) {
      const merged = { ...current, ...desired };
      expectOk(await request(base, 'PATCH', `/api/config/${section}`, { cookie, body: { [section]: merged } }), `${section} settings`);
      wroteAnything = true;
      if (section === 'stremio' && am?.stremio?.enabled !== true) {
        console.log('🧩 AltMount: Stremio integration switched on');
      }
    }
  }
  if (!memoryLimitMatches(am?.memory_limit_mb)) {
    expectOk(await request(base, 'PATCH', '/api/config/system', { cookie, body: { memory_limit_mb: ALTMOUNT_MEMORY_LIMIT_MB } }), 'memory limit');
    wroteAnything = true;
  }

  const existingProviders: Record<string, any>[] = Array.isArray(am?.providers) ? am.providers : [];
  let checkedProvider: { mode: 'distributor'; want: DistributorProviderBody } | { mode: 'real'; id: string; want: RealProviderBody } | null = null;
  let newProviderId = own.providerId;
  let newProviderSig = own.providerSig;
  let providerDeferred = false;

  if (distributor.inUse()) {
    const wanted = wantedDistributorProvider();
    const sig = digest(wanted);
    const alreadyCurrent = existingProviders.length === 1
      && own.providerId === existingProviders[0].id
      && own.providerSig === sig
      && distributorProviderMatches(existingProviders[0], wanted);
    if (!alreadyCurrent) {
      if (videoPlaying()) {
        providerDeferred = true;
        scheduleDeferredSave();
        console.log('🧩 AltMount: deferring provider save while a video is playing');
      } else {
        clearDeferredSave();
        let id: string;
        let needNudge: boolean;
        if (existingProviders.length === 0) {
          // POST initializes AltMount's NNTP pool, then PATCH persists and activates stream_inflight_requests.
          const created = expectOk(await request(base, 'POST', '/api/providers', { cookie, body: wanted }), 'provider write');
          if (!created?.id) throw new Error('AltMount provider write returned no id');
          id = created.id;
          needNudge = true;
        } else {
          id = (own.providerId && existingProviders.find((p) => p.id === own.providerId)?.id) ?? existingProviders[0].id;
          needNudge = existingProviders.length === 1 && watchedFieldsMatch(existingProviders[0], wanted);
        }
        const entry = { ...wanted, id };
        if (needNudge) {
          // AltMount v0.4.0 rebuilds its pool for stream_inflight_requests only when a watched field changes with it.
          const nudged = { ...entry, inflight_requests: nudgeInflight(wanted.inflight_requests) };
          expectOk(await request(base, 'PATCH', '/api/config/providers', { cookie, body: { providers: [nudged] } }), 'provider pool rebuild');
        }
        expectOk(await request(base, 'PATCH', '/api/config/providers', { cookie, body: { providers: [entry] } }), 'provider update');
        newProviderId = id;
        newProviderSig = sig;
        checkedProvider = { mode: 'distributor', want: wanted };
        wroteAnything = true;
        console.log(`🧩 AltMount: Distributor provider ${existingProviders.length > 0 ? 'replaced' : 'written'} (${wanted.host}:${wanted.port})`);
      }
    } else {
      clearDeferredSave();
    }
  } else {
    const wanted = wantedRealProvider();
    if (wanted) {
      const sig = digest(wanted);
      const present = existingProviders.some((p) => p.id === own!.providerId);
      if (!present || own.providerSig !== sig) {
        if (videoPlaying()) {
          providerDeferred = true;
          scheduleDeferredSave();
          console.log('🧩 AltMount: deferring provider save while a video is playing');
        } else {
          clearDeferredSave();
          const written = present
            ? expectOk(await request(base, 'PUT', `/api/providers/${encodeURIComponent(own.providerId!)}`, { cookie, body: wanted }), 'provider update')
            : expectOk(await request(base, 'POST', '/api/providers', { cookie, body: wanted }), 'provider write');
          newProviderId = written?.id ?? own.providerId;
          if (!newProviderId) throw new Error('AltMount provider write returned no id');
          newProviderSig = sig;
          checkedProvider = { mode: 'real', id: newProviderId, want: wanted };
          wroteAnything = true;
          console.log(`🧩 AltMount: Usenet provider ${present ? 'updated' : 'written'} (${wanted.host}:${wanted.port})`);
        }
      } else {
        clearDeferredSave();
      }
    } else {
      clearDeferredSave();
    }
  }

  if (wroteAnything) {
    const rb = expectOk(await request(base, 'GET', '/api/config', { cookie }), 'config read-back');
    verifyReadback(rb, checkedProvider);
  }

  let ownChanged = false;
  if (own.settingsSig !== SETTINGS_SIG) {
    own.settingsSig = SETTINGS_SIG;
    ownChanged = true;
  }
  if (!providerDeferred && (own.providerId !== newProviderId || own.providerSig !== newProviderSig)) {
    own.providerId = newProviderId;
    own.providerSig = newProviderSig;
    ownChanged = true;
  }
  if (ownChanged) saveConfigFile(configData);

  console.log('🧩 AltMount is set up (built in)');
}

let chain: Promise<void> = Promise.resolve();
let lastError = '';

/** Runs one pass after any pass already running. Resolves to the pass's error message, or '' when it worked. */
export function ensureBuiltInAltmount(): Promise<string> {
  if (!isAltmountBuiltIn()) return Promise.resolve('');
  const run = chain.then(setUpOnce).then(() => { lastError = ''; return ''; }, (err: Error) => {
    if (err.message !== lastError) console.warn(`⚠️  AltMount setup: ${err.message}`);
    lastError = err.message;
    return err.message;
  });
  chain = run.then(() => {});
  return run;
}

/** The last setup pass's error in words, or '' when it worked (or none has failed). */
export function builtInAltmountError(): string {
  return lastError;
}

/** At startup: set AltMount up, trying again until it answers (compose starts both at once). Never throws. */
export function startBuiltInAltmountSetup(): void {
  if (!isAltmountBuiltIn()) return;
  let wait = FIRST_RETRY_MS;
  const attempt = async () => {
    if (!(await ensureBuiltInAltmount())) return;
    setTimeout(attempt, wait).unref();
    wait = Math.min(MAX_RETRY_MS, wait * 2);
  };
  void attempt();
}

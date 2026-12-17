// Distributor setup: AltMount's provider and settings, deferred provider save while playing,
// upgrading from a real provider, Codename: Kaiju's own NNTP work through ownDoor, Dockerfile, and server wiring.
// Run: node --import tsx --test tests/unit/distributor-setup.test.ts
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import net from 'node:net';
import path from 'node:path';
import { configData, CONFIG_FILE, PLAYING_FILE } from '../../src/config/index.ts';
import { ensureBuiltInAltmount } from '../../src/backends/altmountSetup.ts';
import { grabSourceNzb } from '../../src/backends/sourceNzb.ts';
import { distributor } from '../../src/distributor/index.ts';
import { enabledHealthCheckProviders } from '../../src/play/playTimeCheck.ts';
import { videoSending } from '../../src/play/playingFile.ts';
import { testUsenetLogin } from '../../src/health/usenetLoginTest.ts';
import { cacheNzbContent } from '../../src/health/nzbContentCache.ts';
import { getConnections } from '../../src/status/connections.ts';
import type { UsenetProvider } from '../../src/types.ts';
import { createAltmountSetupFake } from '../integration/parity/fake-altmount-setup.mjs';
import { scrambledRarSet } from '../integration/parity/fake-nntp.mjs';
import { captureLogs } from './capture-logs.ts';

const servers: (http.Server | net.Server)[] = [];
const listenHttp = async (handler: http.RequestListener): Promise<string> => {
  const s = http.createServer(handler);
  await new Promise<void>(r => s.listen(0, '127.0.0.1', () => r()));
  servers.push(s);
  return `http://127.0.0.1:${(s.address() as net.AddressInfo).port}`;
};

interface FakeNntpOptions {
  greeting?: string;
  authPassReply?: string;
  statReply?: string;
  bodyReply?: string;
}

const startFakeNntp = async (opts: FakeNntpOptions = {}) => {
  const seen: string[] = [];
  let connections = 0;
  const s = net.createServer(socket => {
    connections++;
    socket.on('error', () => {});
    socket.write(`${opts.greeting ?? '200 synthetic news ready'}\r\n`);
    let buf = '';
    socket.on('data', chunk => {
      buf += chunk.toString('latin1');
      for (let i = buf.indexOf('\r\n'); i >= 0; i = buf.indexOf('\r\n')) {
        const cmd = buf.slice(0, i);
        buf = buf.slice(i + 2);
        seen.push(cmd);
        if (cmd.startsWith('AUTHINFO USER ')) socket.write('381 pass\r\n');
        else if (cmd.startsWith('AUTHINFO PASS ')) socket.write(`${opts.authPassReply ?? '281 ok'}\r\n`);
        else if (cmd.startsWith('STAT ')) socket.write(`${opts.statReply ?? '430 no such article'}\r\n`);
        else if (cmd.startsWith('BODY ')) socket.write(`${opts.bodyReply ?? '430 no such article'}\r\n`);
        else if (cmd.startsWith('QUIT')) { socket.write('205 bye\r\n'); socket.end(); }
        else socket.write('500 unknown\r\n');
      }
    });
  });
  await new Promise<void>(r => s.listen(0, '127.0.0.1', () => r()));
  servers.push(s);
  return {
    port: (s.address() as net.AddressInfo).port,
    seen,
    get connections() { return connections; },
  };
};

// Keep config writes off disk so parallel unit tests never race on config/config.json.
const origWrite = fs.writeFileSync;
const origRename = fs.renameSync;
const savedConfig = structuredClone(configData);
const savedEnv = {
  ALTMOUNT_BUILT_IN: process.env.ALTMOUNT_BUILT_IN,
  ALTMOUNT_URL: process.env.ALTMOUNT_URL,
};

function stubConfigDisk(t: { mock: typeof import('node:test').mock }) {
  t.mock.method(fs, 'writeFileSync', (p: fs.PathOrFileDescriptor, data: any, ...rest: any[]) => {
    if (typeof p === 'string' && p.startsWith(CONFIG_FILE)) return;
    return (origWrite as any)(p, data, ...rest);
  });
  t.mock.method(fs, 'renameSync', (from: fs.PathLike, to: fs.PathLike) => {
    if (String(to) === CONFIG_FILE) return;
    return origRename(from, to);
  });
}

function resetConfigData(overrides: Partial<typeof configData> = {}) {
  for (const k of Object.keys(configData)) delete (configData as any)[k];
  Object.assign(configData, { indexers: [], ...overrides });
}

after(() => {
  for (const s of servers) s.close();
  for (const k of Object.keys(configData)) delete (configData as any)[k];
  Object.assign(configData, savedConfig);
  if (savedEnv.ALTMOUNT_BUILT_IN === undefined) delete process.env.ALTMOUNT_BUILT_IN;
  else process.env.ALTMOUNT_BUILT_IN = savedEnv.ALTMOUNT_BUILT_IN;
  if (savedEnv.ALTMOUNT_URL === undefined) delete process.env.ALTMOUNT_URL;
  else process.env.ALTMOUNT_URL = savedEnv.ALTMOUNT_URL;
  try { fs.rmSync(PLAYING_FILE, { force: true }); } catch {}
});

test('when distributor.inUse(): writes altmountDoor, all AltMount settings whole, activates stream_inflight_requests, and second pass is a no-op', async t => {
  stubConfigDisk(t);
  const fake = createAltmountSetupFake();
  fake.state.memory_limit_mb = 1024;
  const base = await listenHttp(fake.handler);
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.ALTMOUNT_URL = base;
  resetConfigData();

  t.mock.method(distributor, 'inUse', () => true);
  t.mock.method(distributor, 'altmountDoor', () => ({
    host: 'codename-kaiju', port: 1190, username: 'altmount-door', password: 'door-password-1', connections: 18,
  }));

  let err = '';
  await captureLogs(async () => { err = await ensureBuiltInAltmount(); });
  assert.equal(err, '');

  // Provider: plain NNTP to Distributor door with all required settings.
  assert.equal(fake.state.providers.length, 1);
  const p = fake.state.providers[0];
  assert.deepEqual(
    {
      host: p.host, port: p.port, username: p.username, password: p.password,
      max_connections: p.max_connections, min_connections_alive: p.min_connections_alive,
      inflight_requests: p.inflight_requests, stat_inflight_requests: p.stat_inflight_requests,
      stream_inflight_requests: p.stream_inflight_requests,
      tls: p.tls, insecure_tls: p.insecure_tls, enabled: p.enabled,
      is_backup_provider: p.is_backup_provider, quota_bytes: p.quota_bytes,
      max_article_age_days: p.max_article_age_days,
    },
    {
      host: 'codename-kaiju', port: 1190, username: 'altmount-door', password: 'door-password-1',
      max_connections: 18, min_connections_alive: 2,
      inflight_requests: 10, stat_inflight_requests: 100, stream_inflight_requests: 10,
      tls: false, insecure_tls: false, enabled: true,
      is_backup_provider: false, quota_bytes: 0, max_article_age_days: 0,
    },
  );
  // stream_inflight_requests was paired with a watched field change so AltMount rebuilt its pool with it.
  assert.equal(fake.state.activeStreamInflight, 10);

  // Every AltMount setting matches the contract, and untouched fields in every section were preserved.
  assert.deepEqual(fake.state.import, {
    max_processor_workers: 4, queue_processing_interval_seconds: 1, max_download_prefetch: 10,
    stream_headroom_connections: 0, failed_item_retention_hours: 1, segment_sample_percentage: 1,
    keep_me: 'preserved',
  });
  assert.deepEqual(fake.state.streaming, { max_prefetch: 60, read_timeout_seconds: 120, keep_me: 'preserved' });
  assert.deepEqual(fake.state.segment_cache, { enabled: false, memory_mb: 256, max_size_gb: 10, expiry_hours: 24, keep_me: 'preserved' });
  assert.deepEqual(fake.state.health, { enabled: false, acceptable_missing_segments_percentage: 0, keep_me: 'preserved' });
  assert.deepEqual(fake.state.par2_repair, { enabled: false, keep_me: 'preserved' });
  assert.deepEqual(fake.state.stremio, { enabled: true, nzb_ttl_hours: 1, keep_me: 'preserved' });
  assert.deepEqual(fake.state.sabnzbd, { delete_guard_max_folders: 50, keep_me: 'preserved' });
  assert.equal(fake.state.memory_limit_mb, 0);

  // Second pass reads first and writes nothing.
  const mutationsBefore = fake.mutations.length;
  await captureLogs(async () => { err = await ensureBuiltInAltmount(); });
  assert.equal(err, '');
  assert.deepEqual(fake.mutations.slice(mutationsBefore), []);
});

test('read-back catches a setting AltMount silently failed to apply and does not record settingsSig', async t => {
  stubConfigDisk(t);
  const fake = createAltmountSetupFake();
  const brokenHandler: http.RequestListener = (req, res) => {
    if (req.method === 'PATCH' && req.url === '/api/config/streaming') {
      // Pretend success while silently dropping the change.
      req.resume();
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ data: {}, success: true }));
      return;
    }
    return fake.handler(req, res);
  };
  const base = await listenHttp(brokenHandler);
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.ALTMOUNT_URL = base;
  resetConfigData();
  t.mock.method(distributor, 'inUse', () => false);

  let err = '';
  await captureLogs(async () => { err = await ensureBuiltInAltmount(); });
  assert.match(err, /read-back mismatch/i);
  assert.match(err, /streaming\.max_prefetch/);
  assert.equal((configData.altmountBuiltIn as any)?.settingsSig, undefined);
});

test('updating stream_inflight_requests when watched fields match nudges inflight_requests to trigger pool rebuild', async t => {
  stubConfigDisk(t);
  const fake = createAltmountSetupFake();
  const base = await listenHttp(fake.handler);
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.ALTMOUNT_URL = base;
  resetConfigData();

  t.mock.method(distributor, 'inUse', () => true);
  t.mock.method(distributor, 'altmountDoor', () => ({
    host: 'codename-kaiju', port: 1190, username: 'altmount-door', password: 'door-password-1', connections: 16,
  }));

  await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
  // Simulate AltMount having stream_inflight_requests=1 active while all watched fields already match.
  fake.state.providers[0].stream_inflight_requests = 1;
  fake.state.activeStreamInflight = 1;
  const rebuildsBefore = fake.state.poolRebuilds;
  // Clear providerSig so setup reconciles the provider.
  configData.altmountBuiltIn!.providerSig = 'stale-sig';

  await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
  assert.ok(fake.state.poolRebuilds > rebuildsBefore, 'pool rebuilt even though watched fields matched before');
  assert.equal(fake.state.activeStreamInflight, 10);
  assert.equal(fake.state.providers[0].inflight_requests, 10);
  assert.equal(fake.state.providers[0].stream_inflight_requests, 10);
});

test('upgrading an AltMount that had a real provider replaces it in-place and never leaves it beside the Distributor', async t => {
  stubConfigDisk(t);
  const fake = createAltmountSetupFake();
  // Existing AltMount with a real TLS provider (plus an extra stray entry) before Distributor takeover.
  fake.state.providers.push(
    {
      id: 'provider_real', host: 'news.example.invalid', port: 563, username: 'real-user', password: 'real-password',
      max_connections: 12, tls: true, insecure_tls: false, enabled: true, is_backup_provider: false,
    },
    {
      id: 'provider_extra', host: 'backup.example.invalid', port: 563, username: 'u2', password: 'p2',
      max_connections: 4, tls: true, insecure_tls: false, enabled: true, is_backup_provider: true,
    },
  );
  const base = await listenHttp(fake.handler);
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.ALTMOUNT_URL = base;
  resetConfigData();

  t.mock.method(distributor, 'inUse', () => true);
  t.mock.method(distributor, 'altmountDoor', () => ({
    host: 'codename-kaiju', port: 1190, username: 'altmount-door', password: 'door-password-2', connections: 20,
  }));

  await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
  assert.equal(fake.state.providers.length, 1, 'real provider replaced, never left beside Distributor');
  assert.equal(fake.state.providers[0].id, 'provider_real');
  assert.equal(fake.state.providers[0].host, 'codename-kaiju');
  assert.equal(fake.state.providers[0].port, 1190);
  assert.equal(fake.state.providers[0].tls, false);
  assert.equal(fake.state.activeStreamInflight, 10);
});

test('provider save waits while a film plays and runs automatically once playback ends', async t => {
  stubConfigDisk(t);
  const fake = createAltmountSetupFake();
  let resolveDeferredPatch: (() => void) | undefined;
  const deferredPatched = new Promise<void>(r => { resolveDeferredPatch = r; });
  let watchPatch = false;
  const watchedHandler: http.RequestListener = async (req, res) => {
    await fake.handler(req, res);
    if (watchPatch && req.method === 'PATCH' && req.url === '/api/config/providers') {
      watchPatch = false;
      resolveDeferredPatch?.();
    }
  };
  const base = await listenHttp(watchedHandler);
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.ALTMOUNT_URL = base;
  resetConfigData();

  let conns = 12;
  t.mock.method(distributor, 'inUse', () => true);
  t.mock.method(distributor, 'altmountDoor', () => ({
    host: 'codename-kaiju', port: 1190, username: 'altmount-door', password: 'door-password-1', connections: conns,
  }));

  await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
  assert.equal(fake.state.providers[0].max_connections, 12);

  // Start a playing film and change the door's connection count.
  const stopPlaying = videoSending();
  t.mock.timers.enable({ apis: ['setTimeout'] });
  try {
    conns = 24;
    const mutationsBefore = fake.mutations.length;
    await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
    assert.deepEqual(fake.mutations.slice(mutationsBefore), [], 'no provider mutation while playing');
    assert.equal(fake.state.providers[0].max_connections, 12);

    // Tick while still playing: still no provider mutation.
    t.mock.timers.tick(5_000);
    for (let i = 0; i < 10; i++) await Promise.resolve();
    assert.deepEqual(fake.mutations.slice(mutationsBefore), [], 'stays deferred while still playing');

    // End playback and tick: the deferred timer itself triggers the provider save (no manual ensureBuiltInAltmount call).
    watchPatch = true;
    stopPlaying();
    await captureLogs(async () => {
      t.mock.timers.tick(5_000);
      t.mock.timers.reset();
      await deferredPatched;
    });
    assert.equal(fake.state.providers[0].max_connections, 24);
  } finally {
    stopPlaying();
    t.mock.timers.reset();
  }
});

test('when distributor.inUse() is false: writes real provider as today and still writes AltMount settings idempotently', async t => {
  stubConfigDisk(t);
  const fake = createAltmountSetupFake();
  const base = await listenHttp(fake.handler);
  process.env.ALTMOUNT_BUILT_IN = 'true';
  process.env.ALTMOUNT_URL = base;
  const realProvider: UsenetProvider = {
    id: 'p1', name: 'Synthetic', host: 'news.example.invalid', port: 563, useTLS: true,
    username: 'u', password: 'pw', enabled: true, type: 'pool', connections: 30,
  };
  resetConfigData({ healthChecks: { providers: [realProvider], maxTotalConnections: 8, verifyTlsCertificates: true } });
  t.mock.method(distributor, 'inUse', () => false);

  await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
  assert.equal(fake.state.providers.length, 1);
  assert.equal(fake.state.providers[0].host, 'news.example.invalid');
  assert.equal(fake.state.providers[0].tls, true);
  assert.equal(fake.state.providers[0].max_connections, 22);
  assert.equal(fake.state.import.max_processor_workers, 4);

  const before = fake.mutations.length;
  await captureLogs(async () => { assert.equal(await ensureBuiltInAltmount(), ''); });
  assert.deepEqual(fake.mutations.slice(before), []);
});

test('enabledHealthCheckProviders routes through ownDoor only when distributor.inUse() is true', async t => {
  const real: UsenetProvider = {
    id: 'real-1', name: 'Real News', host: 'news.example.invalid', port: 563, useTLS: true,
    username: 'real-u', password: 'real-p', enabled: true, type: 'pool', connections: 20,
  };
  const off: UsenetProvider = { ...real, id: 'off-1', enabled: false };
  resetConfigData({ healthChecks: { providers: [real, off], maxTotalConnections: 8, verifyTlsCertificates: true } });

  t.mock.method(distributor, 'inUse', () => false);
  assert.deepEqual(enabledHealthCheckProviders(), [real]);

  t.mock.method(distributor, 'inUse', () => true);
  t.mock.method(distributor, 'ownDoor', (p: UsenetProvider) => ({
    ...p, host: '127.0.0.1', port: 1191, useTLS: false, username: 'kaiju-door', password: 'door-secret',
  }));
  const routed = enabledHealthCheckProviders();
  assert.equal(routed.length, 1);
  assert.deepEqual(
    { id: routed[0].id, name: routed[0].name, host: routed[0].host, port: routed[0].port, useTLS: routed[0].useTLS, username: routed[0].username },
    { id: 'real-1', name: 'Real News', host: '127.0.0.1', port: 1191, useTLS: false, username: 'kaiju-door' },
  );
});

test('testUsenetLogin routes saved provider through ownDoor (with STAT check) and tests unsaved credentials directly', async t => {
  const realNntp = await startFakeNntp();
  const doorNntp = await startFakeNntp({ statReply: '430 no such article' });
  const failingDoor = await startFakeNntp({ statReply: '436 temporary failure' });
  const unconfiguredDoor = await startFakeNntp({ authPassReply: '481 not configured yet' });

  const saved: UsenetProvider = {
    id: 'p1', name: 'Real', host: '127.0.0.1', port: realNntp.port, useTLS: false,
    username: 'real-user', password: 'real-password', enabled: true, type: 'pool', connections: 20,
  };
  resetConfigData({ healthChecks: { providers: [saved], maxTotalConnections: 8, verifyTlsCertificates: true } });

  t.mock.method(distributor, 'inUse', () => true);
  let activeDoorPort = doorNntp.port;
  t.mock.method(distributor, 'ownDoor', (p: UsenetProvider) => ({
    ...p, host: '127.0.0.1', port: activeDoorPort, useTLS: false, username: 'kaiju-door', password: 'door-password',
  }));

  // 1. Saved provider goes through ownDoor, never touching realNntp.
  const okRes = await testUsenetLogin({
    host: saved.host, port: saved.port, useTLS: false, username: saved.username, password: saved.password,
  });
  assert.equal(okRes.ok, true, okRes.message);
  assert.equal(realNntp.connections, 0, 'real provider was never contacted directly');
  assert.equal(doorNntp.connections, 1);
  assert.ok(doorNntp.seen.some(c => c.startsWith('AUTHINFO USER kaiju-door')));
  assert.ok(doorNntp.seen.some(c => c.startsWith('STAT <codename-kaiju-no-login-read@invalid>')));

  // 2. When upstream fails behind the door, login test fails (not falsely green on local 281).
  activeDoorPort = failingDoor.port;
  const failRes = await testUsenetLogin({
    host: saved.host, port: saved.port, useTLS: false, username: saved.username, password: saved.password,
  });
  assert.equal(failRes.ok, false);

  // 3. When the door is not configured yet (481), it is not marked rejected (so startup check retries).
  activeDoorPort = unconfiguredDoor.port;
  const waitRes = await testUsenetLogin({
    host: saved.host, port: saved.port, useTLS: false, username: saved.username, password: saved.password,
  });
  assert.equal(waitRes.ok, false);
  assert.notEqual(waitRes.rejected, true);

  // 4. Unsaved new credentials (different password) test the new login directly.
  activeDoorPort = doorNntp.port;
  const newRes = await testUsenetLogin({
    host: saved.host, port: saved.port, useTLS: false, username: saved.username, password: 'brand-new-password',
  });
  assert.equal(newRes.ok, true, newRes.message);
  assert.equal(realNntp.connections, 1, 'unsaved credentials tested directly');
});

test('Status checkProvider and Unscramble (sourceNzb) route through ownDoor when distributor.inUse() is true', async t => {
  const realNntp = await startFakeNntp();
  const doorNntp = await startFakeNntp();

  const saved: UsenetProvider = {
    id: 'p1', name: 'Real', host: '127.0.0.1', port: realNntp.port, useTLS: false,
    username: 'real-user', password: 'real-password', enabled: true, type: 'pool', connections: 20,
  };
  resetConfigData({ healthChecks: { providers: [saved], maxTotalConnections: 8, verifyTlsCertificates: true } });

  t.mock.method(distributor, 'inUse', () => true);
  t.mock.method(distributor, 'ownDoor', (p: UsenetProvider) => ({
    ...p, host: '127.0.0.1', port: doorNntp.port, useTLS: false, username: 'kaiju-door', password: 'door-password',
  }));

  // Status page's provider check uses ownDoor while keeping the real host in detail.
  const conns = await getConnections({ fresh: true });
  assert.equal(conns.provider.tone, 'ok', JSON.stringify(conns.provider));
  assert.equal(conns.provider.detail, saved.host);
  assert.equal(realNntp.connections, 0, 'Status check did not touch real provider directly');
  assert.ok(doorNntp.connections >= 1);

  // Unscramble (src/backends/sourceNzb.ts -> src/archive/unscramble.ts) uses ownDoor too.
  const doorBefore = doorNntp.connections;
  const nzbUrl = 'http://127.0.0.1/scrambled-door-test.nzb';
  const scrambled = scrambledRarSet({ base: 'doortest', parts: 3 });
  cacheNzbContent(nzbUrl, scrambled.nzb);
  await captureLogs(async () => {
    try {
      await grabSourceNzb({ nzbUrl, title: 'Scrambled.Door.Test', contentType: 'movie' });
    } catch {
      // Missing articles (430) throws sourceFailure; we only assert which server Unscramble contacted.
    }
  });
  assert.equal(realNntp.connections, 0, 'Unscramble never contacted the real provider directly');
  assert.ok(doorNntp.connections > doorBefore, 'Unscramble contacted the Distributor ownDoor');
});

test('Dockerfile, .dockerignore, and src/server.ts satisfy image and lifecycle rules', () => {
  const dockerfile = fs.readFileSync(path.resolve('Dockerfile'), 'utf8');
  assert.match(dockerfile, /^FROM --platform=\$BUILDPLATFORM golang:1\.27-alpine AS distributor-builder$/m);
  assert.match(dockerfile, /CGO_ENABLED=0\s+GOOS=\$\{?TARGETOS\}?\s+GOARCH=\$\{?TARGETARCH\}?\s+go build\s+-trimpath\s+-ldflags="-s -w"\s+-o \/app\/kaiju-distributor \.\/cmd\/kaiju-distributor/);
  assert.match(dockerfile, /^COPY --from=distributor-builder \/app\/kaiju-distributor \/app\/kaiju-distributor$/m);

  const dockerignore = fs.readFileSync(path.resolve('.dockerignore'), 'utf8');
  assert.match(dockerignore, /^!distributor\/$/m);

  const server = fs.readFileSync(path.resolve('src/server.ts'), 'utf8');
  const startIdx = server.indexOf('distributor.start()');
  const altmountIdx = server.indexOf('startBuiltInAltmountSetup()');
  assert.ok(startIdx > 0 && altmountIdx > startIdx, 'distributor.start() runs before startBuiltInAltmountSetup()');
  assert.match(server, /distributor\.configure\(\)/);
  assert.match(server, /onProvidersChanged:\s*syncProvider/);
  assert.match(server, /onProviderSaved:\s*syncProvider/);
  assert.match(server, /distributor\.stop\(\)/);
  assert.match(server, /process\.on\('SIGTERM'/);
  assert.match(server, /process\.on\('SIGINT'/);
});

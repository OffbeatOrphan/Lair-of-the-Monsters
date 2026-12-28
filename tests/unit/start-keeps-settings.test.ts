// What a start does to the settings file, through the real server: every setting is kept as it was, and a computer with
// no settings file gets one.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/start-keeps-settings.test.ts
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { provider, startReactorServer } from './reactor-server.ts';

/** Every kind of setting in use, each away from its default. */
const USED = {
  detailedLog: true,
  indexers: [{ name: 'Mine', url: 'http://127.0.0.1:9/api', apiKey: 'synthetic-indexer-key', enabled: true, local: true, pagination: true, maxPages: 3, backup: true,
    caps: { version: 2, movieSearchParams: ['q', 'imdbid'], tvSearchParams: ['q', 'imdbid'] } }],
  healthChecks: { providers: [{ id: 'p', name: 'P', enabled: true, type: 'pool', ...provider }], verifyTlsCertificates: false },
  searchConfig: { tmdbApiKey: 'synthetic-tmdb-key' },
  play: { whenToResolve: 'on-tile-selection', oddNamesLookedUp: 'at-play' },
  entryStyle: 'compact',
  filters: { sortOrder: ['size', 'quality', 'videoTag', 'visualTag', 'audioTag'], enabledPriorities: { resolution: { '480p': false } }, maxStreamsPerResolution: 4 },
  baseUrl: 'http://tv.example:1337',
  approvedAddresses: ['kaiju.example.net'],
  notNowVersion: '0.9.4',
  setupFinished: true,
};
const NUMBERS = { gate_threshold: 900 };
/** Starts with this file and waits until the server is up and the Reactor has its settings. */
async function started(signal: AbortSignal, config: Record<string, unknown> | null) {
  const server = await startReactorServer(signal, { ok: true }, { config });
  await server.says(/Codename: Kaiju is running!/);
  if (config) await server.askedTimes('/v1/config', 1);
  return server;
}

test('a start leaves a settings file as it was', { timeout: 60_000 }, async (t) => {
  const file = { ...USED, distributor: { settings: NUMBERS } };
  const server = await started(t.signal, file);
  try {
    await server.signUp();
    assert.deepEqual({ ...server.saved(), setupFinished: true }, file);
  } finally { await server.stop(); }
});

test('a computer with no settings file gets one', { timeout: 60_000 }, async (t) => {
  const server = await started(t.signal, null);
  try {
    assert.deepEqual(server.saved(), { indexers: [] });
  } finally { await server.stop(); }
});

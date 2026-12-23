// UsenetPage Yamata Reactor rail and tuning model tests:
// - omits stat_inflight (BODY and STAT share piece_inflight) and AltMount-only keys
// - validates the 7 Yamata Reactor tuning settings that do something and builds clean payloads
// - derives every rail state cleanly for active Yamata Reactor and pre-cutover modes
// - ensures zero "Distributor", "AltMount", or "NNTP" leak into Yamata Reactor user-facing text
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import express from 'express';
import { createDistributorSettingsRoutes } from '../../src/routes/distributorSettings.ts';
import { createUsenetProviderRoutes } from '../../src/routes/usenetProvider.ts';
import {
  ALL_YAMATA_NUMERIC_FIELDS,
  HIDDEN_YAMATA_TUNING_KEYS,
  YAMATA_TUNING_DEFAULTS,
  YAMATA_TUNING_GROUPS,
  deriveYamataReactorRailView,
  isYamataReactorBackend,
  parseTuningReply,
  settingsToRestore,
  sanitizeUserFacingReactorText,
  toYamataTuningDraft,
  validateYamataTuningDraft,
} from '../../ui/src/app/usenet/yamataReactorModel.ts';

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
const FORBIDDEN_UI_TERMS = /\b(Distributor|AltMount|NNTP)\b/i;

test('Yamata Reactor tuning exposes only active shared-pool fields and omits stat_inflight', () => {
  const keys = ALL_YAMATA_NUMERIC_FIELDS.map((f) => f.key);
  assert.deepEqual(keys, [
    'piece_inflight',
    'send_threshold',
    'gate_threshold',
    'slow_copy_sec',
    'retry_late_sec',
    'big_hole_pieces',
  ]);
  for (const hidden of HIDDEN_YAMATA_TUNING_KEYS) {
    assert.ok(!keys.includes(hidden as never), `${hidden} must be hidden for Yamata Reactor`);
  }
  // CONTRACT.md: checked and not used.
  for (const unused of ['stat_inflight', 'gate_wait_sec', 'silent_provider_sec'] as const) assert.ok(HIDDEN_YAMATA_TUNING_KEYS.includes(unused));
});

test('validateYamataTuningDraft validates bounds, cross-field egress rule, and excludes hidden keys', () => {
  const validDraft = toYamataTuningDraft({ ...YAMATA_TUNING_DEFAULTS, piece_inflight: 6, check_ahead: false });
  const ok = validateYamataTuningDraft(validDraft);
  assert.deepEqual(ok.errors, {});
  assert.ok(ok.parsed);
  assert.equal(ok.parsed.piece_inflight, 6);
  assert.equal(ok.parsed.check_ahead, false);
  for (const hidden of HIDDEN_YAMATA_TUNING_KEYS) {
    assert.ok(!(hidden in ok.parsed), `payload must not include ${hidden}`);
  }

  const badRange = validateYamataTuningDraft({ ...validDraft, piece_inflight: '99', slow_copy_sec: '0.5' });
  assert.equal(badRange.parsed, undefined);
  assert.match(badRange.errors.piece_inflight ?? '', /between 1 and 20/);
  assert.match(badRange.errors.slow_copy_sec ?? '', /between 1 and 10/);

  const badOrder = validateYamataTuningDraft({ ...validDraft, send_threshold: '900', gate_threshold: '750' });
  assert.equal(badOrder.parsed, undefined);
  assert.match(badOrder.errors.send_threshold ?? '', /750/);
});

test('deriveYamataReactorRailView handles active Yamata Reactor states and metrics', () => {
  assert.equal(isYamataReactorBackend({ ok: true, state: 'Running, built in', backend: 'kaiju' }), true);
  assert.equal(isYamataReactorBackend({ ok: true, state: 'Connected, built in', builtIn: true }), false);

  const ready = deriveYamataReactorRailView({
    engine: {
      ok: true,
      state: 'Running, built in',
      builtIn: true,
      backend: 'kaiju',
      reactor: { configured: true, open: 8, busy: 2, plan: 20, playing: 1, copies: 1 },
    },
    tuningInUse: true,
  });
  assert.equal(ready.tone, 'ok');
  assert.equal(ready.state, 'Running, built in');
  assert.equal(ready.canRetry, false);
  assert.deepEqual(ready.metrics, [
    { label: 'Connections', value: '8 / 20 (2 busy)' },
    { label: 'Playing', value: '1' },
  ]);

  const warn = deriveYamataReactorRailView({
    engine: {
      ok: true,
      state: 'Running, built in',
      backend: 'kaiju',
      reactor: { configured: true, open: 4, plan: 20, loginError: '481 Max connections reached' },
    },
    tuningInUse: true,
  });
  assert.equal(warn.tone, 'warn');
  assert.equal(warn.state, 'Connected in part');
  assert.match(warn.summary, /481 Max connections reached/);
  assert.equal(warn.canRetry, true);

  const down = deriveYamataReactorRailView({
    engine: {
      ok: false,
      state: 'Not answering',
      detail: 'Distributor is not running on NNTP socket',
      backend: 'kaiju',
    },
    tuningInUse: false,
  });
  assert.equal(down.tone, 'danger');
  assert.equal(down.canRetry, true);
  assert.doesNotMatch(down.summary, FORBIDDEN_UI_TERMS);
  assert.match(down.summary, /Yamata Reactor/);
});

test('deriveYamataReactorRailView handles checking, pre-cutover standby/running, and errors', () => {
  const checking = deriveYamataReactorRailView({ engine: null, tuningInUse: null });
  assert.equal(checking.tone, 'checking');

  const standby = deriveYamataReactorRailView({
    engine: { ok: true, state: 'Connected, built in', builtIn: true },
    tuningInUse: false,
  });
  assert.equal(standby.tone, 'off');
  assert.equal(standby.state, 'Standby');
  assert.equal(standby.canRetry, false);

  const running = deriveYamataReactorRailView({
    engine: { ok: true, state: 'Connected, built in', builtIn: true },
    tuningInUse: true,
  });
  assert.equal(running.tone, 'ok');
  assert.equal(running.state, 'Running, built in');

  const failed = deriveYamataReactorRailView({
    engine: { ok: true, state: 'Connected, built in', builtIn: true },
    tuningInUse: null,
    tuningError: 'Could not reach the Distributor',
  });
  assert.equal(failed.tone, 'danger');
  assert.equal(failed.canRetry, true);
  assert.doesNotMatch(failed.summary, FORBIDDEN_UI_TERMS);
});

test('Yamata Reactor user-facing text never exposes Distributor, AltMount, or NNTP', () => {
  assert.equal(
    sanitizeUserFacingReactorText('The Distributor sent NNTP pieces to AltMount.'),
    'The Yamata Reactor sent Usenet pieces to Yamata Reactor.',
  );

  for (const group of YAMATA_TUNING_GROUPS) {
    assert.doesNotMatch(group.title, FORBIDDEN_UI_TERMS, `group title: ${group.title}`);
    if (group.note) assert.doesNotMatch(group.note, FORBIDDEN_UI_TERMS, `group note: ${group.note}`);
    for (const field of group.fields) {
      assert.doesNotMatch(field.label, FORBIDDEN_UI_TERMS, `field label: ${field.label}`);
      assert.doesNotMatch(field.hint(YAMATA_TUNING_DEFAULTS), FORBIDDEN_UI_TERMS, `field hint: ${field.key}`);
    }
  }

  for (const rel of [
    'ui/src/app/usenet/YamataReactorRail.tsx',
    'ui/src/app/usenet/YamataReactorTuning.tsx',
  ]) {
    const src = fs.readFileSync(path.join(repoRoot, rel), 'utf8');
    const withoutComments = src.replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|\s)\/\/.*$/gm, '');
    assert.doesNotMatch(withoutComments, FORBIDDEN_UI_TERMS, `${rel} must not contain Distributor, AltMount, or NNTP in code/JSX`);
  }
});

// ── The page's calls against the real routes ─────────────────────────

type Altmount = Awaited<ReturnType<Parameters<typeof createUsenetProviderRoutes>[0]['altmount']>>;
async function withRoutes(altmount: Altmount, run: (call: (method: string, path: string, body?: unknown) => Promise<any>, saved: () => Record<string, unknown>) => Promise<void>, stored: Record<string, unknown> = {}) {
  let overrides = stored;
  const app = express();
  app.use(express.json());
  app.use('/api/usenet', createUsenetProviderRoutes({ altmount: async () => altmount } as unknown as Parameters<typeof createUsenetProviderRoutes>[0]));
  app.use('/api/distributor-settings', createDistributorSettingsRoutes({ getOverrides: () => overrides, saveOverrides: s => { overrides = s as Record<string, unknown>; }, configure: async () => '', inUse: () => true }));
  const server = http.createServer(app);
  await new Promise<void>(r => server.listen(0, '127.0.0.1', r));
  const base = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  try {
    await run(async (method, at, body) => (await fetch(base + at, { method, headers: { 'Content-Type': 'application/json' }, ...(body ? { body: JSON.stringify(body) } : {}) })).json(), () => overrides);
  } finally {
    server.closeAllConnections();
    server.close();
  }
}
const REACTOR = { builtIn: false, setupError: '', httpStatus: 200, backend: 'kaiju', reactorServes: true } as const;

test('GET /api/usenet/altmount names the Reactor and its health, and the rail turns on with them', async () => {
  await withRoutes({ ...REACTOR, ok: true, message: 'ready', reactor: { configured: true, open: 8, busy: 2, plan: 20, playing: 1, loginError: '' } }, async call => {
    const engine = await call('GET', '/api/usenet/altmount');
    assert.equal(isYamataReactorBackend(engine), true);
    const rail = deriveYamataReactorRailView({ engine, tuningInUse: true });
    assert.deepEqual([rail.tone, rail.state], ['ok', 'Running, built in']);
    assert.deepEqual(rail.metrics, [{ label: 'Connections', value: '8 / 20 (2 busy)' }, { label: 'Playing', value: '1' }]);
  });
  await withRoutes({ ...REACTOR, ok: false, httpStatus: 503, message: 'Yamata Reactor is not answering', reactor: null }, async call => {
    const rail = deriveYamataReactorRailView({ engine: await call('GET', '/api/usenet/altmount'), tuningInUse: true });
    assert.deepEqual([rail.tone, rail.state, rail.canRetry], ['danger', 'Not answering', true]);
    assert.match(rail.summary, /restart Codename: Kaiju/i, 'it says what to do');
  });
  await withRoutes({ builtIn: true, setupError: '', httpStatus: 200, backend: 'altmount', ok: true, message: '' }, async call => {
    assert.deepEqual(await call('GET', '/api/usenet/altmount'), { ok: true, state: 'Connected, built in', builtIn: true, backend: 'altmount' });
  });
});

test('saving the tuning form keeps the saved numbers the form does not show, and Undo brings them all back after a reset', async () => {
  const stored = { kaiju_share_pct: 70, altmount_share_pct: 30, quiet_zone_ms: 200, gate_wait_sec: 3, piece_inflight: 8 };
  await withRoutes({ ...REACTOR, ok: true, message: '' }, async (call, saved) => {
    const before = parseTuningReply(await call('GET', '/api/distributor-settings'));
    const checked = validateYamataTuningDraft({ ...toYamataTuningDraft(before.settings), piece_inflight: '6' });
    const after = parseTuningReply(await call('PUT', '/api/distributor-settings', checked.parsed));
    assert.equal(after.settings.piece_inflight, 6);
    assert.deepEqual(saved(), { ...stored, piece_inflight: 6 });

    await call('DELETE', '/api/distributor-settings');
    assert.deepEqual(saved(), {});
    await call('PUT', '/api/distributor-settings', settingsToRestore(after));
    assert.deepEqual(saved(), { ...stored, piece_inflight: 6 });
  }, stored);
});

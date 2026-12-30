// Pure view-model, field definitions, validation, and text rules for the Yamata Reactor
// rail and tuning controls on the Usenet page. Kept free of React and path aliases so
// both the settings app and Node unit tests import it directly.

import { parseNumbers, type NumericFieldSpec } from './tuningFields.ts';

export type EngineBackendId = 'kaiju';

export interface YamataReactorHealthView {
  configured: boolean;
  open: number;
  busy?: number;
  plan?: number;
  playing?: number;
  copies?: number;
  loginError?: string;
}

export interface UsenetEngineStatus {
  ok: boolean;
  state: string;
  detail?: string;
  backend?: EngineBackendId;
  reactor?: YamataReactorHealthView;
}

export interface YamataTuningSettings {
  piece_inflight: number;
  stat_inflight: number;
  check_ahead_inflight: number;
  gate_threshold: number;
  slow_copy_sec: number;
  retry_late_sec: number;
  check_ahead: boolean;
  big_hole_pieces: number;
}

export type YamataTuningNumericKey = Exclude<keyof YamataTuningSettings, 'check_ahead'>;
export type YamataTuningDraft = Record<YamataTuningNumericKey, string> & { check_ahead: boolean };
export type YamataTuningFieldErrors = Partial<Record<YamataTuningNumericKey, string>>;

export interface YamataTuningState {
  settings: YamataTuningSettings;
  defaults: YamataTuningSettings;
  overrides: Partial<YamataTuningSettings>;
  /** The saved numbers the form does not show, as they came: a save leaves them, an Undo brings them back. */
  unshown: Record<string, unknown>;
  warning?: string;
}

export type YamataNumericFieldSpec = NumericFieldSpec<YamataTuningNumericKey, YamataTuningSettings>;

export interface YamataTuningGroupSpec {
  id: string;
  title: string;
  note?: string;
  fields: readonly YamataNumericFieldSpec[];
}

export interface YamataReactorMetric {
  label: string;
  value: string;
}

export interface YamataReactorRailView {
  tone: 'ok' | 'warn' | 'danger' | 'off' | 'checking';
  state: string;
  summary: string;
  metrics: YamataReactorMetric[];
  canRetry: boolean;
}

/**
 * Saved numbers kept out of the Yamata Reactor tuning form: it checks them and does not use them (CONTRACT.md).
 */
export const HIDDEN_YAMATA_TUNING_KEYS = [
  'gate_wait_sec',
  'silent_provider_sec',
] as const;

export const YAMATA_TUNING_DEFAULTS: Readonly<YamataTuningSettings> = Object.freeze({
  piece_inflight: 4,
  stat_inflight: 10,
  check_ahead_inflight: 500,
  gate_threshold: 750,
  slow_copy_sec: 4.5,
  retry_late_sec: 0.5,
  check_ahead: true,
  big_hole_pieces: 5,
});

export const YAMATA_TUNING_GROUPS: readonly YamataTuningGroupSpec[] = [
  {
    id: 'connections',
    title: 'Shared pool requests',
    fields: [
      {
        key: 'piece_inflight',
        label: 'Piece downloads per connection',
        hint: (d) =>
          `Default: ${d.piece_inflight} (1–20). Pieces asked for at a time on each connection. Higher improves speed on fast providers; lower reduces stalls on stricter providers.`,
        integer: true,
        min: 1,
        max: 20,
        step: 1,
      },
      {
        key: 'stat_inflight',
        label: 'Piece checks per connection',
        hint: (d) =>
          `Default: ${d.stat_inflight} (1–100). Checks whether a piece is there, asked at a time on each connection. Higher checks a release sooner on distant providers; lower is gentler on stricter providers.`,
        integer: true,
        min: 1,
        max: 100,
        step: 1,
      },
      {
        key: 'check_ahead_inflight',
        label: 'Check ahead before you press play',
        hint: (d) =>
          `Default: ${d.check_ahead_inflight} (4–1000). How many pieces of the copy that would play are checked at a time before you press play. Never more than your connections carry: 100 connections with 10 piece checks each allow 500, as half of them are for this. Higher finds missing pieces sooner; lower is gentler on your provider. While you watch it is always 4.`,
        integer: true,
        min: 4,
        max: 1000,
        step: 1,
      },
    ],
  },
  {
    id: 'egress',
    title: 'Egress',
    note: "Every release waits here until enough of its pieces check out. Then it's let out to play.",
    fields: [
      {
        key: 'gate_threshold',
        label: 'Pieces to check before letting it out',
        hint: (d) =>
          `Default: ${d.gate_threshold} (300–2000). Verified pieces needed before it is let out to play. Higher catches more incomplete copies before playback; lower lets playback start sooner.`,
        integer: true,
        min: 300,
        max: 2000,
        step: 1,
      },
    ],
  },
  {
    id: 'timeouts',
    title: 'Timeouts and pacing',
    fields: [
      {
        key: 'slow_copy_sec',
        label: 'Slow copy timeout (seconds)',
        hint: (d) =>
          `Default: ${d.slow_copy_sec} (1–10). Time a copy gets to pass its whole check while you wait, before it gives way to the next one. Higher waits longer for slow providers; lower moves on sooner.`,
        integer: false,
        min: 1,
        max: 10,
        step: 0.1,
      },
      {
        key: 'retry_late_sec',
        label: 'Late check retry (seconds)',
        hint: (d) =>
          `Default: ${d.retry_late_sec} (0.1–10). Wait before asking another connection for a slow piece check. Higher avoids extra retries on high-latency links; lower recovers from a slow connection faster.`,
        integer: false,
        min: 0.1,
        max: 10,
        step: 0.1,
      },
    ],
  },
  {
    id: 'check-ahead',
    title: 'During playback',
    fields: [
      {
        key: 'big_hole_pieces',
        label: 'Big hole threshold (pieces)',
        hint: (d) =>
          `Default: ${d.big_hole_pieces} (1–100). Consecutive missing pieces counted as a big hole while checking ahead. Higher ignores larger gaps; lower flags a copy as broken after fewer missing pieces.`,
        integer: true,
        min: 1,
        max: 100,
        step: 1,
      },
    ],
  },
];

export const ALL_YAMATA_NUMERIC_FIELDS: readonly YamataNumericFieldSpec[] = YAMATA_TUNING_GROUPS.flatMap(
  (group) => group.fields,
);

export function isYamataReactorBackend(status: UsenetEngineStatus | null): boolean {
  return status?.backend === 'kaiju';
}

/** Said when an answer about the engine does not name it: a failed look. */
export const NO_BACKEND_NAMED = 'Codename: Kaiju did not say what streams the videos.';

/** Ensures internal wording never leaks into Yamata Reactor user-facing copy. */
export function sanitizeUserFacingReactorText(text: string): string {
  return text
    .replace(/\bDistributor\b/gi, 'Yamata Reactor')
    .replace(/\bNNTP\b/gi, 'Usenet');
}

export function pickYamataTuning(raw?: Partial<Record<string, unknown>> | null): YamataTuningSettings {
  const num = (key: YamataTuningNumericKey): number => {
    const val = raw?.[key];
    return typeof val === 'number' && Number.isFinite(val) ? val : YAMATA_TUNING_DEFAULTS[key];
  };
  return {
    piece_inflight: num('piece_inflight'),
    stat_inflight: num('stat_inflight'),
    check_ahead_inflight: num('check_ahead_inflight'),
    gate_threshold: num('gate_threshold'),
    slow_copy_sec: num('slow_copy_sec'),
    retry_late_sec: num('retry_late_sec'),
    check_ahead: typeof raw?.check_ahead === 'boolean' ? raw.check_ahead : YAMATA_TUNING_DEFAULTS.check_ahead,
    big_hole_pieces: num('big_hole_pieces'),
  };
}

export function pickYamataOverrides(raw?: Partial<Record<string, unknown>> | null): Partial<YamataTuningSettings> {
  if (!raw || typeof raw !== 'object') return {};
  const out: Partial<YamataTuningSettings> = {};
  for (const field of ALL_YAMATA_NUMERIC_FIELDS) {
    const val = raw[field.key];
    if (typeof val === 'number' && Number.isFinite(val)) out[field.key] = val;
  }
  if (typeof raw.check_ahead === 'boolean') out.check_ahead = raw.check_ahead;
  return out;
}

export interface TuningReply {
  settings?: Partial<Record<string, unknown>>;
  defaults?: Partial<Record<string, unknown>>;
  overrides?: Partial<Record<string, unknown>>;
  warning?: string;
  error?: string;
  message?: string;
}

export function parseTuningReply(body: TuningReply): YamataTuningState {
  const hidden: readonly string[] = HIDDEN_YAMATA_TUNING_KEYS;
  return {
    settings: pickYamataTuning(body.settings),
    defaults: pickYamataTuning(body.defaults),
    overrides: pickYamataOverrides(body.overrides),
    unshown: Object.fromEntries(Object.entries(body.overrides ?? {}).filter(([key]) => hidden.includes(key))),
    warning: body.warning ? sanitizeUserFacingReactorText(body.warning) : undefined,
  };
}

/** What an Undo of a reset saves again: the form's numbers and the ones it does not show. */
export function settingsToRestore(state: YamataTuningState): Record<string, unknown> {
  return { ...state.unshown, ...state.settings };
}

export function toYamataTuningDraft(settings: Partial<YamataTuningSettings>): YamataTuningDraft {
  const merged = pickYamataTuning(settings);
  return {
    piece_inflight: String(merged.piece_inflight),
    stat_inflight: String(merged.stat_inflight),
    check_ahead_inflight: String(merged.check_ahead_inflight),
    gate_threshold: String(merged.gate_threshold),
    slow_copy_sec: String(merged.slow_copy_sec),
    retry_late_sec: String(merged.retry_late_sec),
    check_ahead: merged.check_ahead,
    big_hole_pieces: String(merged.big_hole_pieces),
  };
}

export function validateYamataTuningDraft(draft: YamataTuningDraft): {
  parsed?: YamataTuningSettings;
  errors: YamataTuningFieldErrors;
} {
  const { numbers, errors } = parseNumbers(ALL_YAMATA_NUMERIC_FIELDS, draft);

  if (Object.keys(errors).length > 0) return { errors };

  return {
    errors,
    parsed: { ...(numbers as Record<YamataTuningNumericKey, number>), check_ahead: draft.check_ahead },
  };
}

function reactorMetricsOf(reactor?: YamataReactorHealthView): YamataReactorMetric[] {
  if (!reactor) return [];
  const metrics: YamataReactorMetric[] = [];
  if (typeof reactor.plan === 'number') {
    const busyPart = typeof reactor.busy === 'number' && reactor.busy > 0 ? ` (${reactor.busy} busy)` : '';
    metrics.push({ label: 'Connections', value: `${reactor.open} / ${reactor.plan}${busyPart}` });
  } else if (typeof reactor.open === 'number') {
    metrics.push({ label: 'Connections', value: String(reactor.open) });
  }
  if (typeof reactor.playing === 'number' && reactor.playing > 0) {
    metrics.push({ label: 'Playing', value: String(reactor.playing) });
  }
  return metrics;
}

export function deriveYamataReactorRailView({ engine }: { engine: UsenetEngineStatus | null }): YamataReactorRailView {
  if (engine === null) {
    return {
      tone: 'checking',
      state: 'Checking Yamata Reactor…',
      summary: '',
      metrics: [],
      canRetry: false,
    };
  }

  if (!isYamataReactorBackend(engine)) {
    return {
      tone: 'danger',
      state: 'Status unavailable',
      summary: sanitizeUserFacingReactorText(engine.detail || NO_BACKEND_NAMED),
      metrics: [],
      canRetry: true,
    };
  }

  const metrics = reactorMetricsOf(engine.reactor);
  if (!engine.ok) {
    return {
      tone: 'danger',
      state: sanitizeUserFacingReactorText(engine.state || 'Not answering'),
      summary: sanitizeUserFacingReactorText(
        engine.detail || 'Codename: Kaiju could not reach the Yamata Reactor. Check that it is running, then check again.',
      ),
      metrics,
      canRetry: true,
    };
  }
  if (engine.reactor?.loginError) {
    return {
      tone: 'warn',
      state: 'Connected in part',
      summary: sanitizeUserFacingReactorText(engine.reactor.loginError),
      metrics,
      canRetry: true,
    };
  }
  return {
    tone: 'ok',
    state: sanitizeUserFacingReactorText(engine.state || 'Running, built in'),
    summary: 'Codename: Kaiju runs the Yamata Reactor and gives it your provider; there is nothing to manage.',
    metrics,
    canRetry: false,
  };
}

// Pure view-model, field definitions, validation, and text rules for the Yamata Reactor
// rail and tuning controls on the Usenet page. Kept free of React and path aliases so
// both the settings app and Node unit tests import it directly.

export type EngineBackendId = 'altmount' | 'kaiju';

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
  builtIn?: boolean;
  backend?: EngineBackendId;
  reactor?: YamataReactorHealthView;
}

export interface YamataTuningSettings {
  piece_inflight: number;
  send_threshold: number;
  gate_threshold: number;
  slow_copy_sec: number;
  gate_wait_sec: number;
  retry_late_sec: number;
  silent_provider_sec: number;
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
  inUse: boolean;
  warning?: string;
}

export interface YamataNumericFieldSpec {
  key: YamataTuningNumericKey;
  label: string;
  hint: (defaults: YamataTuningSettings) => string;
  integer: boolean;
  min: number;
  max: number;
  step: number;
}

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
 * Legacy or inactive keys kept out of the Yamata Reactor tuning form:
 * - `stat_inflight`: downloads and checks share `piece_inflight` in the shared pool.
 * - `kaiju_share_pct`, `altmount_share_pct`, `quiet_zone_ms`: unused without a separate sidecar.
 */
export const HIDDEN_YAMATA_TUNING_KEYS = [
  'stat_inflight',
  'kaiju_share_pct',
  'altmount_share_pct',
  'quiet_zone_ms',
] as const;

export const YAMATA_TUNING_DEFAULTS: Readonly<YamataTuningSettings> = Object.freeze({
  piece_inflight: 4,
  send_threshold: 300,
  gate_threshold: 750,
  slow_copy_sec: 4.5,
  gate_wait_sec: 2,
  retry_late_sec: 0.5,
  silent_provider_sec: 2,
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
        label: 'Requests per connection',
        hint: (d) =>
          `Default: ${d.piece_inflight} (1–20). Piece downloads and checks sharing each connection. Higher improves speed on fast providers; lower reduces stalls on stricter providers.`,
        integer: true,
        min: 1,
        max: 20,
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
        key: 'send_threshold',
        label: 'Early check threshold (pieces)',
        hint: (d) =>
          `Default: ${d.send_threshold} (100 up to “Pieces to check before letting it out”). Verified pieces needed before preparing the video. Higher avoids preparing bad copies; lower starts preparing sooner.`,
        integer: true,
        min: 100,
        max: 2000,
        step: 1,
      },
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
          `Default: ${d.slow_copy_sec} (1–10). Time a copy gets to pass the early check before giving way to the next one. Higher waits longer for slow providers; lower moves on sooner.`,
        integer: false,
        min: 1,
        max: 10,
        step: 0.1,
      },
      {
        key: 'gate_wait_sec',
        label: 'Longest time to hold a release (seconds)',
        hint: (d) =>
          `Default: ${d.gate_wait_sec} (1–10). Longest time a release is held while its remaining pieces are checked. Higher gives the full check more time to finish; lower moves to another copy sooner.`,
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
      {
        key: 'silent_provider_sec',
        label: 'Silent provider timeout (seconds)',
        hint: (d) =>
          `Default: ${d.silent_provider_sec} (0.2–30). Wait with no bytes from the provider before trying another connection. Higher tolerates brief pauses; lower triggers a retry sooner.`,
        integer: false,
        min: 0.2,
        max: 30,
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

/** Ensures internal or legacy wording never leaks into Yamata Reactor user-facing copy. */
export function sanitizeUserFacingReactorText(text: string): string {
  return text
    .replace(/\bDistributor\b/gi, 'Yamata Reactor')
    .replace(/\bAltMount\b/gi, 'Yamata Reactor')
    .replace(/\bNNTP\b/gi, 'Usenet');
}

export function pickYamataTuning(raw?: Partial<Record<string, unknown>> | null): YamataTuningSettings {
  const num = (key: YamataTuningNumericKey): number => {
    const val = raw?.[key];
    return typeof val === 'number' && Number.isFinite(val) ? val : YAMATA_TUNING_DEFAULTS[key];
  };
  return {
    piece_inflight: num('piece_inflight'),
    send_threshold: num('send_threshold'),
    gate_threshold: num('gate_threshold'),
    slow_copy_sec: num('slow_copy_sec'),
    gate_wait_sec: num('gate_wait_sec'),
    retry_late_sec: num('retry_late_sec'),
    silent_provider_sec: num('silent_provider_sec'),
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

export function toYamataTuningDraft(settings: Partial<YamataTuningSettings>): YamataTuningDraft {
  const merged = pickYamataTuning(settings);
  return {
    piece_inflight: String(merged.piece_inflight),
    send_threshold: String(merged.send_threshold),
    gate_threshold: String(merged.gate_threshold),
    slow_copy_sec: String(merged.slow_copy_sec),
    gate_wait_sec: String(merged.gate_wait_sec),
    retry_late_sec: String(merged.retry_late_sec),
    silent_provider_sec: String(merged.silent_provider_sec),
    check_ahead: merged.check_ahead,
    big_hole_pieces: String(merged.big_hole_pieces),
  };
}

export function validateYamataTuningDraft(draft: YamataTuningDraft): {
  parsed?: YamataTuningSettings;
  errors: YamataTuningFieldErrors;
} {
  const errors: YamataTuningFieldErrors = {};
  const numbers: Partial<Record<YamataTuningNumericKey, number>> = {};

  for (const spec of ALL_YAMATA_NUMERIC_FIELDS) {
    const raw = draft[spec.key].trim();
    const num = raw === '' ? Number.NaN : Number(raw);
    if (!Number.isFinite(num)) {
      errors[spec.key] = `Enter a ${spec.integer ? 'whole ' : ''}number from ${spec.min} to ${spec.max}.`;
      continue;
    }
    if (spec.integer && !Number.isInteger(num)) {
      errors[spec.key] = `Must be a whole number from ${spec.min} to ${spec.max}.`;
      continue;
    }
    if (num < spec.min || num > spec.max) {
      errors[spec.key] = `Must be between ${spec.min} and ${spec.max}.`;
      continue;
    }
    numbers[spec.key] = num;
  }

  const sendThreshold = numbers.send_threshold;
  const gateThreshold = numbers.gate_threshold;
  if (sendThreshold !== undefined && gateThreshold !== undefined && sendThreshold > gateThreshold) {
    errors.send_threshold = `Cannot exceed “Pieces to check before letting it out” (${gateThreshold}).`;
  }

  if (Object.keys(errors).length > 0) return { errors };

  return {
    errors,
    parsed: {
      piece_inflight: numbers.piece_inflight!,
      send_threshold: numbers.send_threshold!,
      gate_threshold: numbers.gate_threshold!,
      slow_copy_sec: numbers.slow_copy_sec!,
      gate_wait_sec: numbers.gate_wait_sec!,
      retry_late_sec: numbers.retry_late_sec!,
      silent_provider_sec: numbers.silent_provider_sec!,
      check_ahead: draft.check_ahead,
      big_hole_pieces: numbers.big_hole_pieces!,
    },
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

export function deriveYamataReactorRailView(input: {
  engine: UsenetEngineStatus | null;
  tuningInUse: boolean | null;
  tuningError?: string | null;
}): YamataReactorRailView {
  const { engine, tuningInUse, tuningError } = input;

  if (engine === null && tuningInUse === null && !tuningError) {
    return {
      tone: 'checking',
      state: 'Checking Yamata Reactor…',
      summary: '',
      metrics: [],
      canRetry: false,
    };
  }

  if (isYamataReactorBackend(engine)) {
    const metrics = reactorMetricsOf(engine?.reactor);
    if (engine?.ok) {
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
    return {
      tone: 'danger',
      state: sanitizeUserFacingReactorText(engine?.state || 'Not answering'),
      summary: sanitizeUserFacingReactorText(
        engine?.detail || 'Codename: Kaiju could not reach the Yamata Reactor. Check that it is running, then check again.',
      ),
      metrics,
      canRetry: true,
    };
  }

  if (tuningError) {
    return {
      tone: 'danger',
      state: 'Status unavailable',
      summary: sanitizeUserFacingReactorText(tuningError),
      metrics: [],
      canRetry: true,
    };
  }

  if (tuningInUse === null) {
    return {
      tone: 'checking',
      state: 'Checking Yamata Reactor…',
      summary: '',
      metrics: [],
      canRetry: false,
    };
  }

  if (tuningInUse) {
    return {
      tone: 'ok',
      state: 'Running, built in',
      summary: 'Shares your Usenet connections across checking and streaming. Playing always comes first.',
      metrics: [],
      canRetry: false,
    };
  }

  return {
    tone: 'off',
    state: 'Standby',
    summary: 'Built in and ready. Your tuning numbers are saved for when the Yamata Reactor is running.',
    metrics: [],
    canRetry: false,
  };
}

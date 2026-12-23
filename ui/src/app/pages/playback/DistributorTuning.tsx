// The Yamata Reactor section on the Playback page. With the Yamata Reactor as the Backend it is the Usenet page's form: only
// the numbers that do something. With AltMount (BACKEND_ID=altmount) it exposes all 13 Distributor settings, validates
// against the same ranges as distributor/internal/settings/settings.go, and supports saving, resetting to defaults, and
// undoing a reset.
import { useEffect, useState, type FormEvent } from 'react';
import { Button, FormFooter, StateLine, TextField, Toggle, type SaveResult } from '@/components/form';
import { YamataReactorTuningForm, type YamataTuningLoad } from '@/usenet/YamataReactorTuning';
import { parseNumbers, type NumericFieldSpec } from '@/usenet/tuningFields';
import { loadUsenetEngineStatus, loadYamataTuning } from '@/usenet/yamataReactorApi';
import { ALL_YAMATA_NUMERIC_FIELDS, type YamataTuningNumericKey } from '@/usenet/yamataReactorModel';
import {
  loadDistributorSettings,
  resetDistributorSettings,
  saveDistributorSettings,
  type DistributorSettings,
  type DistributorSettingsState,
} from './api';

type NumericKey = Exclude<keyof DistributorSettings, 'check_ahead'>;
type DraftValues = Record<NumericKey, string> & { check_ahead: boolean };
type FieldErrors = Partial<Record<NumericKey, string>>;

type FieldSpec = NumericFieldSpec<NumericKey, DistributorSettings>;
/** A field that reads the same on the Usenet page's form. */
const shared = (key: YamataTuningNumericKey): FieldSpec => ALL_YAMATA_NUMERIC_FIELDS.find((f) => f.key === key)!;

const CONNECTION_FIELDS: readonly FieldSpec[] = [
  {
    key: 'kaiju_share_pct',
    label: 'Codename: Kaiju connection share (%)',
    hint: (d) =>
      `Default: ${d.kaiju_share_pct} (1–99; combined with AltMount ≤ 100%). Higher speeds up checks when both are busy; lower leaves more connections for preparing and playing.`,
    integer: true,
    min: 1,
    max: 99,
    step: 1,
  },
  {
    key: 'altmount_share_pct',
    label: 'AltMount connection share (%)',
    hint: (d) =>
      `Default: ${d.altmount_share_pct} (1–99; combined with Codename: Kaiju ≤ 100%). Higher speeds up preparing and playing when both are busy; lower leaves more connections for checks.`,
    integer: true,
    min: 1,
    max: 99,
    step: 1,
  },
  {
    key: 'piece_inflight',
    label: 'Piece downloads per connection',
    hint: (d) =>
      `Default: ${d.piece_inflight} (1–20). Video pieces downloaded at once on one connection. Higher improves speed on fast providers; lower reduces stalls on stricter providers.`,
    integer: true,
    min: 1,
    max: 20,
    step: 1,
  },
  {
    key: 'stat_inflight',
    label: 'Piece checks per connection',
    hint: (d) =>
      `Default: ${d.stat_inflight} (1–100). Piece checks running at once on one connection. Higher finishes checks faster; lower eases load on providers that throttle bursts.`,
    integer: true,
    min: 1,
    max: 100,
    step: 1,
  },
];

const THRESHOLD_FIELDS: readonly FieldSpec[] = [
  {
    key: 'send_threshold',
    label: 'Send threshold (pieces)',
    hint: (d) =>
      `Default: ${d.send_threshold} (100 up to “Pieces to check before letting it out”). Verified pieces needed before sending a copy to AltMount. Higher avoids preparing bad copies; lower sends copies to AltMount sooner.`,
    integer: true,
    min: 100,
    max: 2000,
    step: 1,
  },
  shared('gate_threshold'),
];

const TIMEOUT_FIELDS: readonly FieldSpec[] = [
  {
    key: 'slow_copy_sec',
    label: 'Slow copy timeout (seconds)',
    hint: (d) =>
      `Default: ${d.slow_copy_sec} (1–10). Time a copy gets to reach the send threshold before giving way to the next one. Higher waits longer for slow providers; lower moves on sooner.`,
    integer: false,
    min: 1,
    max: 10,
    step: 0.1,
  },
  {
    key: 'gate_wait_sec',
    label: 'Longest time to hold a release (seconds)',
    hint: (d) =>
      `Default: ${d.gate_wait_sec} (1–10). Longest time a release is held after AltMount is ready. Higher gives the full check more time to finish; lower moves to another copy sooner.`,
    integer: false,
    min: 1,
    max: 10,
    step: 0.1,
  },
  shared('retry_late_sec'),
  {
    key: 'silent_provider_sec',
    label: 'Silent provider timeout (seconds)',
    hint: (d) =>
      `Default: ${d.silent_provider_sec} (0.2–30). Wait with no bytes from the provider before telling AltMount to try again. Higher tolerates brief pauses; lower triggers a retry sooner.`,
    integer: false,
    min: 0.2,
    max: 30,
    step: 0.1,
  },
  {
    key: 'quiet_zone_ms',
    label: 'Quiet zone (ms)',
    hint: (d) =>
      `Default: ${d.quiet_zone_ms} (0–500). Margin held around AltMount's 2-second attempt window so late replies do not collide with a retry. Higher widens the safety margin; lower sends replies sooner.`,
    integer: true,
    min: 0,
    max: 500,
    step: 1,
  },
];

const BIG_HOLE_FIELD = shared('big_hole_pieces');

const ALL_NUMERIC_FIELDS: readonly FieldSpec[] = [
  ...CONNECTION_FIELDS,
  ...THRESHOLD_FIELDS,
  ...TIMEOUT_FIELDS,
  BIG_HOLE_FIELD,
];

function toDraft(s: DistributorSettings): DraftValues {
  return {
    kaiju_share_pct: String(s.kaiju_share_pct),
    altmount_share_pct: String(s.altmount_share_pct),
    piece_inflight: String(s.piece_inflight),
    stat_inflight: String(s.stat_inflight),
    send_threshold: String(s.send_threshold),
    gate_threshold: String(s.gate_threshold),
    slow_copy_sec: String(s.slow_copy_sec),
    gate_wait_sec: String(s.gate_wait_sec),
    retry_late_sec: String(s.retry_late_sec),
    silent_provider_sec: String(s.silent_provider_sec),
    quiet_zone_ms: String(s.quiet_zone_ms),
    check_ahead: s.check_ahead,
    big_hole_pieces: String(s.big_hole_pieces),
  };
}

function validateDraft(draft: DraftValues): { parsed?: DistributorSettings; errors: FieldErrors } {
  const { numbers, errors } = parseNumbers(ALL_NUMERIC_FIELDS, draft);

  const kaijuShare = numbers.kaiju_share_pct;
  const altmountShare = numbers.altmount_share_pct;
  if (kaijuShare !== undefined && altmountShare !== undefined && kaijuShare + altmountShare > 100) {
    errors.altmount_share_pct = `Must be at most ${100 - kaijuShare}% (combined share cannot exceed 100%).`;
  }

  const sendThreshold = numbers.send_threshold;
  const gateThreshold = numbers.gate_threshold;
  if (sendThreshold !== undefined && gateThreshold !== undefined && sendThreshold > gateThreshold) {
    errors.send_threshold = `Cannot exceed gate threshold (${gateThreshold}).`;
  }

  if (Object.keys(errors).length > 0) return { errors };

  return {
    errors,
    parsed: { ...(numbers as Record<NumericKey, number>), check_ahead: draft.check_ahead },
  };
}

type Load =
  | { phase: 'loading' }
  | { phase: 'failed'; why: string }
  | { phase: 'ready'; state: DistributorSettingsState };

function SectionGroup({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-3 border-t border-border pt-4 first:border-t-0 first:pt-0">
      <h3 className="m-0 text-[13px] font-semibold text-text-muted">{title}</h3>
      {note && <p className="m-0 text-[13px] text-text-muted">{note}</p>}
      {children}
    </div>
  );
}

/** The section, once it is known which Backend runs. */
export function DistributorTuning() {
  const [altmount, setAltmount] = useState(false);
  const [tuning, setTuning] = useState<YamataTuningLoad>({ phase: 'loading' });
  useEffect(() => {
    let live = true;
    const load = async () => {
      const engine = await loadUsenetEngineStatus();
      if (!engine.backend) throw new Error(engine.detail ?? 'Codename: Kaiju did not say what streams the videos.');
      // AltMount's form asks for its numbers itself.
      if (engine.backend === 'altmount') return live && setAltmount(true);
      const state = await loadYamataTuning();
      if (live) setTuning({ phase: 'ready', state });
    };
    load().catch((e: Error) => live && setTuning({ phase: 'failed', why: e.message }));
    return () => {
      live = false;
    };
  }, []);
  if (altmount) return <AltmountTuning />;
  return (
    // The search box lands on the first control in its target, so there is no target before the form is there.
    <div data-search-target={tuning.phase === 'ready' ? 'distributor-tuning' : undefined}>
      <YamataReactorTuningForm
        load={tuning}
        onUpdated={(state) => setTuning({ phase: 'ready', state })}
        activeYamata
      />
    </div>
  );
}

function AltmountTuning() {
  const [load, setLoad] = useState<Load>({ phase: 'loading' });
  const [draft, setDraft] = useState<DraftValues | null>(null);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [result, setResult] = useState<SaveResult>({ phase: 'idle' });
  const [busyText, setBusyText] = useState('Saving…');
  const [undoSettings, setUndoSettings] = useState<DistributorSettings | null>(null);

  useEffect(() => {
    let live = true;
    loadDistributorSettings().then(
      (state) => {
        if (!live) return;
        setLoad({ phase: 'ready', state });
        setDraft(toDraft(state.settings));
      },
      (e: Error) => {
        if (live) setLoad({ phase: 'failed', why: e.message });
      },
    );
    return () => {
      live = false;
    };
  }, []);

  if (load.phase === 'loading') return <p className="m-0 px-4 py-3 text-text-muted">Loading the Yamata Reactor…</p>;
  if (load.phase === 'failed') {
    return (
      <div className="px-4 py-3">
        <StateLine tone="danger">Couldn't load the Yamata Reactor's settings: {load.why}</StateLine>
      </div>
    );
  }
  if (!draft) return null;

  const { defaults, inUse } = load.state;
  const busy = result.phase === 'busy';

  const setNumeric = (key: NumericKey, value: string) => {
    setDraft((prev) => (prev ? { ...prev, [key]: value } : prev));
    setUndoSettings(null);
    if (errors[key]) {
      setErrors((prev) => {
        const next = { ...prev };
        delete next[key];
        return next;
      });
    }
    if (result.phase === 'done') setResult({ phase: 'idle' });
  };

  const renderField = (spec: FieldSpec) => (
    <TextField
      key={spec.key}
      label={spec.label}
      type="number"
      inputMode={spec.integer ? 'numeric' : 'decimal'}
      min={spec.min}
      max={spec.max}
      step={spec.step}
      className="tabular-nums"
      value={draft[spec.key]}
      onChange={(e) => setNumeric(spec.key, e.target.value)}
      hint={spec.hint(defaults)}
      error={errors[spec.key]}
    />
  );

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const checked = validateDraft(draft);
    setErrors(checked.errors);
    if (!checked.parsed) {
      setResult({ phase: 'done', ok: false, text: 'Fix the highlighted values before saving.' });
      return;
    }

    setUndoSettings(null);
    setBusyText('Saving…');
    setResult({ phase: 'busy' });
    try {
      const updated = await saveDistributorSettings(checked.parsed);
      setLoad({ phase: 'ready', state: updated });
      setDraft(toDraft(updated.settings));
      setResult({ phase: 'done', ok: true, text: 'Saved', warning: updated.warning });
    } catch (err) {
      setResult({ phase: 'done', ok: false, text: (err as Error).message });
    }
  };

  const onReset = async () => {
    const previous = Object.keys(load.state.overrides).length > 0 ? load.state.settings : null;
    setErrors({});
    setBusyText('Resetting…');
    setResult({ phase: 'busy' });
    try {
      const updated = await resetDistributorSettings();
      setLoad({ phase: 'ready', state: updated });
      setDraft(toDraft(updated.settings));
      setUndoSettings(previous);
      setResult({ phase: 'done', ok: true, text: 'Reset to defaults', warning: updated.warning });
    } catch (err) {
      setResult({ phase: 'done', ok: false, text: (err as Error).message });
    }
  };

  const onUndo = async () => {
    if (!undoSettings) return;
    setErrors({});
    setBusyText('Restoring…');
    setResult({ phase: 'busy' });
    try {
      const restored = await saveDistributorSettings(undoSettings);
      setLoad({ phase: 'ready', state: restored });
      setDraft(toDraft(restored.settings));
      setUndoSettings(null);
      setResult({ phase: 'done', ok: true, text: 'Restored previous settings', warning: restored.warning });
    } catch (err) {
      setResult({ phase: 'done', ok: false, text: (err as Error).message });
    }
  };

  return (
    <form noValidate data-search-target="distributor-tuning" className="flex flex-col gap-4 p-4" onSubmit={onSubmit}>
      {!inUse && (
        <p className="m-0 text-[13px] text-text-muted">
          Saved for when the built-in Yamata Reactor is running.
        </p>
      )}

      <SectionGroup title="Connection split and requests">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {CONNECTION_FIELDS.map(renderField)}
        </div>
      </SectionGroup>

      <SectionGroup title="Egress" note="Every release waits here until enough of its pieces check out. Then it's let out to play.">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {THRESHOLD_FIELDS.map(renderField)}
        </div>
      </SectionGroup>

      <SectionGroup title="Timeouts and pacing">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {TIMEOUT_FIELDS.map(renderField)}
        </div>
      </SectionGroup>

      <SectionGroup title="Check ahead while playing">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="flex min-w-0 flex-col justify-center">
            <Toggle
              label="Check ahead while playing"
              note={`Default: ${defaults.check_ahead ? 'On' : 'Off'}. Keeps checking upcoming pieces on spare connections while you watch; turn off to reduce background checks during playback.`}
              checked={draft.check_ahead}
              onChange={(checked) => {
                setDraft((prev) => (prev ? { ...prev, check_ahead: checked } : prev));
                setUndoSettings(null);
                if (result.phase === 'done') setResult({ phase: 'idle' });
              }}
            />
          </div>
          {renderField(BIG_HOLE_FIELD)}
        </div>
      </SectionGroup>

      <FormFooter result={result} busyText={busyText}>
        <Button kind="primary" type="submit" disabled={busy}>
          Save
        </Button>
        <Button kind="secondary" type="button" onClick={onReset} disabled={busy}>
          Reset to defaults
        </Button>
        {undoSettings && (
          <Button kind="quiet" type="button" onClick={onUndo} disabled={busy}>
            Undo<span className="sr-only"> reset to defaults</span>
          </Button>
        )}
      </FormFooter>
    </form>
  );
}

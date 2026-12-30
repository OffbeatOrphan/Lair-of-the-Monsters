// Editable raw Yamata Reactor tuning numbers, on the Usenet page and in the Playback page's Yamata Reactor section.
// Omits the saved numbers the Yamata Reactor does not use, so every shown setting takes effect.
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { Block } from '@/components/layout';
import { Button, FormFooter, StateLine, TextField, Toggle, type SaveResult } from '@/components/form';
import { resetYamataTuning, saveYamataTuning } from './yamataReactorApi';
import {
  YAMATA_TUNING_GROUPS,
  forewatchLine,
  longestForewatchLine,
  redraftYamataTuning,
  settingsToRestore,
  toYamataTuningDraft,
  validateYamataTuningDraft,
  type YamataNumericFieldSpec,
  type YamataTuningDraft,
  type YamataTuningFieldErrors,
  type YamataTuningNumericKey,
  type YamataTuningState,
} from './yamataReactorModel';

export type YamataTuningLoad =
  | { phase: 'loading' }
  | { phase: 'failed'; why: string }
  | { phase: 'ready'; state: YamataTuningState };

function SectionGroup({ title, note, searchTarget, children }: { title: string; note?: string; searchTarget?: string; children: ReactNode }) {
  return (
    <div data-search-target={searchTarget} className="flex flex-col gap-3 border-t border-border pt-4 first:border-t-0 first:pt-0">
      <h3 className="m-0 text-[13px] font-semibold text-text-muted">{title}</h3>
      {note && <p className="m-0 text-[13px] text-text-muted">{note}</p>}
      {children}
    </div>
  );
}

interface TuningProps {
  load: YamataTuningLoad;
  /** How many connections playback has (playbackConnections in yamataReactorModel.ts). */
  connections: number | null | undefined;
  onUpdated: (state: YamataTuningState) => void;
}

export function YamataReactorTuning(props: TuningProps) {
  return (
    <Block title="Yamata Reactor tuning" note="Playing always comes first">
      <YamataReactorTuningForm {...props} />
    </Block>
  );
}

/** The form alone, for a page with a section of its own around it. */
export function YamataReactorTuningForm({ load, connections, onUpdated }: TuningProps) {
  const [draft, setDraft] = useState<YamataTuningDraft | null>(() =>
    load.phase === 'ready' ? toYamataTuningDraft(load.state.settings) : null,
  );
  const [errors, setErrors] = useState<YamataTuningFieldErrors>({});
  const [result, setResult] = useState<SaveResult>({ phase: 'idle' });
  const [busyText, setBusyText] = useState('Saving…');
  const [undoSettings, setUndoSettings] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    if (load.phase === 'ready') {
      setDraft((prev) => redraftYamataTuning(prev, load.state.settings));
    }
  }, [load]);

  if (load.phase === 'loading') {
    return (
      <div role="status" className="px-4 py-3">
        <StateLine tone="checking">Loading the Yamata Reactor…</StateLine>
      </div>
    );
  }
  if (load.phase === 'failed') {
    return (
      <div className="px-4 py-3">
        <StateLine tone="danger">Couldn't load the Yamata Reactor's settings: {load.why}</StateLine>
      </div>
    );
  }
  const currentDraft = draft ?? toYamataTuningDraft(load.state.settings);

  const { defaults } = load.state;
  const busy = result.phase === 'busy';

  const setNumeric = (key: YamataTuningNumericKey, value: string) => {
    setDraft((prev) => ({ ...(prev ?? currentDraft), [key]: value }));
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

  const renderField = (spec: YamataNumericFieldSpec) => (
    <TextField
      key={spec.key}
      label={spec.label}
      type="number"
      inputMode={spec.integer ? 'numeric' : 'decimal'}
      min={spec.min}
      max={spec.max}
      step={spec.step}
      className="tabular-nums"
      value={currentDraft[spec.key]}
      onChange={(e) => setNumeric(spec.key, e.target.value)}
      hint={spec.hint(defaults)}
      error={errors[spec.key]}
    />
  );

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const checked = validateYamataTuningDraft(currentDraft);
    setErrors(checked.errors);
    if (!checked.parsed) {
      setResult({ phase: 'done', ok: false, text: 'Fix the highlighted values before saving.' });
      return;
    }

    setUndoSettings(null);
    setBusyText('Saving…');
    setResult({ phase: 'busy' });
    try {
      const updated = await saveYamataTuning(checked.parsed);
      onUpdated(updated);
      setDraft((prev) => redraftYamataTuning(prev, updated.settings));
      setResult({ phase: 'done', ok: true, text: 'Saved', warning: updated.warning });
    } catch (err) {
      setResult({ phase: 'done', ok: false, text: (err as Error).message });
    }
  };

  const onReset = async () => {
    const previous = Object.keys({ ...load.state.overrides, ...load.state.unshown }).length > 0 ? settingsToRestore(load.state) : null;
    setErrors({});
    setBusyText('Resetting…');
    setResult({ phase: 'busy' });
    try {
      const updated = await resetYamataTuning();
      onUpdated(updated);
      setDraft(toYamataTuningDraft(updated.settings));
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
      const restored = await saveYamataTuning(undoSettings);
      onUpdated(restored);
      setDraft(toYamataTuningDraft(restored.settings));
      setUndoSettings(null);
      setResult({ phase: 'done', ok: true, text: 'Restored previous settings', warning: restored.warning });
    } catch (err) {
      setResult({ phase: 'done', ok: false, text: (err as Error).message });
    }
  };

  return (
    <form noValidate className="flex flex-col gap-4 p-4" onSubmit={onSubmit}>
      {YAMATA_TUNING_GROUPS.map(({ id, title, note, onOff, fields }) => (
        <SectionGroup key={id} title={title} note={note} searchTarget={id === 'forewatch' ? id : undefined}>
          {onOff && (
            <Toggle
              label={onOff.label}
              note={onOff.note}
              checked={currentDraft[onOff.key]}
              onChange={(checked) => {
                setDraft((prev) => ({ ...(prev ?? currentDraft), [onOff.key]: checked }));
                setUndoSettings(null);
                if (result.phase === 'done') setResult({ phase: 'idle' });
              }}
            />
          )}
          {(!onOff || currentDraft[onOff.key]) && (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              {fields.map((spec) =>
                spec.key === 'check_ahead_inflight' ? (
                  <div key={spec.key} className="flex min-w-0 flex-col gap-1.5">
                    {renderField(spec)}
                    {/* Its longest words lie unseen in the same place, so nothing moves as the line changes, at any width. */}
                    {connections !== null && (
                      <p
                        aria-live="polite"
                        data-longest={longestForewatchLine(connections)}
                        className="m-0 grid text-[13px] text-text after:invisible after:col-start-1 after:row-start-1 after:content-[attr(data-longest)]"
                      >
                        <span className="col-start-1 row-start-1">{forewatchLine(currentDraft, connections)}</span>
                      </p>
                    )}
                  </div>
                ) : (
                  renderField(spec)
                ),
              )}
            </div>
          )}
        </SectionGroup>
      ))}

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

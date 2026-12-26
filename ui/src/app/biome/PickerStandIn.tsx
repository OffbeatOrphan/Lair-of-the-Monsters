// A plain stand-in for the picker of a Biome's questions: tap to pick, equal at once, languages one below the other.
// It has no order, arrows or dragging, and takes the picker's own props, so the picker takes its place by its import.
import type { Levels } from '@/biome';
import { Tile } from '@/biome/parts';
import type { Choice } from '@/biome/questions';

export interface PickerProps<T extends string> {
  options: Choice<T>[];
  /** Choices kept in a menu of this name until they are picked. */
  more?: { name: string; options: Choice<T>[] };
  /** The answer: null before there is one, `[]` for any. */
  value: Levels<T> | null;
  onChange: (value: Levels<T> | null) => void;
  /** The words of the choice that passes the question; without it there is none. */
  any?: string;
  hint?: string;
  look?: 'tiles' | 'words';
  /** One below the other from the first tap. */
  inOrder?: boolean;
  /** The picks are wanted all together, not one or the other. */
  together?: boolean;
}

export function Picker<T extends string>({ options, more, value, onChange, any, hint, inOrder }: PickerProps<T>) {
  const levels = value ?? [];
  const has = (v: T) => levels.some((l) => l.includes(v));
  const tap = (v: T) => {
    const next = has(v) ? levels.map((l) => l.filter((p) => p !== v)).filter((l) => l.length) : inOrder || !levels.length ? [...levels, [v]] : [[...levels.flat(), v]];
    onChange(next.length ? next : null);
  };
  const extra = more?.options ?? [];
  const isAny = value !== null && !value.length;
  return (
    <div className="flex flex-col gap-3">
      {hint && <p className="m-0 text-text-muted">{hint}</p>}
      <div role="group" aria-label="To pick" className="grid grid-cols-2 gap-2 max-[620px]:grid-cols-1">
        {[...options, ...extra.filter((c) => has(c.value))].map((c) => (
          <Tile key={c.value} name={c.name} about={c.about} on={has(c.value)} onPress={() => tap(c.value)} />
        ))}
        {any && <Tile name={any} on={isAny} onPress={() => onChange(isAny ? null : [])} />}
        {more && (
          <select
            aria-label={more.name}
            value=""
            onChange={(e) => tap(e.target.value as T)}
            className="min-h-12 max-w-full cursor-pointer rounded-sm border border-border-strong bg-surface px-3 text-text"
          >
            <option value="">{more.name}</option>
            {extra.filter((c) => !has(c.value)).map((c) => <option key={c.value} value={c.value}>{c.name}</option>)}
          </select>
        )}
      </div>
    </div>
  );
}

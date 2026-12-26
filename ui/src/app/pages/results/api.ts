// The Results settings over the settings API: saved with PUT /api/settings { filters },
// through the app's one API helper (lib/api.ts: the login's token, and a 401 signs the page out).
import { api } from '@/lib/api';

/** What the page edits, under the server's names (src/config/resultsSettings.ts). */
export interface ResultsSettings {
  /** What to prefer, in order: quality (resolution), videoTag (source), size, visualTag (HDR), audioTag (audio). */
  sortOrder: string[];
  /** The resolutions set to false are hidden. */
  enabledPriorities: { resolution: Record<string, boolean> };
  /** Entries per resolution; absent for no limit. */
  maxStreamsPerResolution?: number;
}

export const PREFER_DEFAULT = ['quality', 'videoTag', 'size', 'visualTag', 'audioTag'];

/** The saved settings as the page shows them (a config that never set them gets the defaults). */
export function fromConfig(f: Partial<ResultsSettings> | undefined): ResultsSettings {
  const order = Array.isArray(f?.sortOrder) ? f.sortOrder.filter((k) => PREFER_DEFAULT.includes(k)) : [];
  const out: ResultsSettings = {
    sortOrder: [...new Set([...order, ...PREFER_DEFAULT])],
    enabledPriorities: { resolution: { ...(f?.enabledPriorities?.resolution ?? {}) } },
  };
  if (typeof f?.maxStreamsPerResolution === 'number') out.maxStreamsPerResolution = f.maxStreamsPerResolution;
  return out;
}

type Answer = { filters?: Partial<ResultsSettings>; error?: string; message?: string };

/** The answer's settings, or its words when Codename: Kaiju refused or didn't answer. */
function settingsOf(r: { status: number; body: Answer }): ResultsSettings {
  if (r.status === 200) return fromConfig(r.body.filters);
  throw new Error(r.status === 401 ? 'You are signed out. Sign in again, then save.' : (r.body.error ?? r.body.message ?? `Codename: Kaiju answered ${r.status}.`));
}

export async function saveResults(filters: ResultsSettings): Promise<ResultsSettings> {
  return settingsOf(await api<Answer>('/api/settings', { method: 'PUT', body: { filters } }));
}

// API calls for the Usenet page's Yamata Reactor rail and tuning form.
import { api } from '@/lib/api';
import {
  pickYamataOverrides,
  pickYamataTuning,
  sanitizeUserFacingReactorText,
  type EngineBackendId,
  type UsenetEngineStatus,
  type YamataReactorHealthView,
  type YamataTuningSettings,
  type YamataTuningState,
} from './yamataReactorModel';

type EngineReply = {
  ok?: boolean;
  state?: string;
  detail?: string;
  builtIn?: boolean;
  backend?: EngineBackendId;
  reactor?: YamataReactorHealthView;
  message?: string;
  error?: string;
};

type TuningReply = {
  settings?: Partial<Record<string, unknown>>;
  defaults?: Partial<Record<string, unknown>>;
  overrides?: Partial<Record<string, unknown>>;
  inUse?: boolean;
  warning?: string;
  error?: string;
  message?: string;
};

const tuningWhy = (status: number, body: TuningReply) =>
  status === 401
    ? 'You are signed out. Sign in again, then try saving.'
    : sanitizeUserFacingReactorText(body.error ?? body.message ?? `Codename: Kaiju answered ${status}.`);

function parseTuningReply(body: TuningReply): YamataTuningState {
  return {
    settings: pickYamataTuning(body.settings),
    defaults: pickYamataTuning(body.defaults),
    overrides: pickYamataOverrides(body.overrides),
    inUse: body.inUse === true,
    warning: body.warning ? sanitizeUserFacingReactorText(body.warning) : undefined,
  };
}

export async function loadUsenetEngineStatus(): Promise<UsenetEngineStatus> {
  const r = await api<EngineReply>('/api/usenet/altmount');
  if (r.status !== 200 || typeof r.body?.state !== 'string') {
    return {
      ok: false,
      state: 'Unknown',
      detail: r.body?.message ?? r.body?.error ?? `Codename: Kaiju answered ${r.status}.`,
    };
  }
  return {
    ok: r.body.ok === true,
    state: r.body.state,
    detail: r.body.detail,
    builtIn: r.body.builtIn,
    backend: r.body.backend,
    reactor: r.body.reactor,
  };
}

export async function loadYamataTuning(): Promise<YamataTuningState> {
  const r = await api<TuningReply>('/api/distributor-settings');
  if (r.status !== 200 || !r.body?.settings || !r.body?.defaults) {
    throw new Error(tuningWhy(r.status, r.body ?? {}));
  }
  return parseTuningReply(r.body);
}

export async function saveYamataTuning(settings: YamataTuningSettings): Promise<YamataTuningState> {
  const r = await api<TuningReply>('/api/distributor-settings', { method: 'PUT', body: settings });
  if (r.status !== 200 || !r.body?.settings || !r.body?.defaults) {
    throw new Error(tuningWhy(r.status, r.body ?? {}));
  }
  return parseTuningReply(r.body);
}

export async function resetYamataTuning(): Promise<YamataTuningState> {
  const r = await api<TuningReply>('/api/distributor-settings', { method: 'DELETE' });
  if (r.status !== 200 || !r.body?.settings || !r.body?.defaults) {
    throw new Error(tuningWhy(r.status, r.body ?? {}));
  }
  return parseTuningReply(r.body);
}

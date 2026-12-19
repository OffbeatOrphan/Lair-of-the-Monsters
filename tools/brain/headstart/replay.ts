/**
 * The replay of a recorded Head start (#1035): one title's recorded copies, hunted again under another rule for which
 * copies are tried first. Virtual time: an event queue (an NZB fetched, a check done, Sources joining the list, an NZB
 * asked for NZB_WAIT_MS ago) drives the app's own Walk (src/play/walk.ts) with the app's own functions for the order
 * and the late Sources. No timer, no network, no file.
 *
 * - A rule only changes the order copies stand in, and how many are tried at once. Who is handed over is the Walk's.
 * - Every NZB and every check takes its recorded time. Side by side they would slow each other down; the replay does not
 *   model that, so its times are an estimate.
 * - A maybe recorded is tried, held and proved sure as the Walk has it; a rule never moves one.
 * - A copy the recording does not hold is UNKNOWN: passed by and counted (`unknown_wanted`, `unknown_maybes`), never failed.
 *   From then on the replay may differ from the app's hunt, so headstart_judge.py judges no rule by such a title.
 * - The copies a rule learns from are the setting-up half's only: `learn` sees what it is given, and the command line
 *   gives it that half.
 *
 * Command line (headstart_judge.py): `{"setup":[titles],"judge":[titles]}` on stdin, `{"learned","results"}` on stdout,
 * its last line (the app's modules may print before it).
 */

import { fileURLToPath } from 'node:url';
import { Walk, NZB_WAIT_MS, type WalkDecision, type WalkEvent } from '../../../src/play/walk.js';
import { isGemini } from '../../../src/play/gemini.js';
import { mergeLate, placeLate, placesOf } from '../../../src/play/lateSources.js';
import { nzbOrder } from '../../../src/play/releaseGrab.js';
import { sourcesOf } from '../../../src/play/sourceMemory.js';
import { sureFirst } from '../../../src/parsers/searchFlow.js';
import { parseMetadata } from '../../../src/parsers/metadataParsers.js';
import { RESOLUTIONS } from '../../../src/config/resultsSettings.js';
import type { RegenerationCandidate, ReleaseSource } from '../../../src/play/types.js';

// ── The recording ─────────────────────────────────────────────────────

/** What an indexer says of a copy before its NZB is fetched. `also_on`: the other indexers with the same upload. */
export interface Clues { age_days?: number | null; group?: string | null; files?: number | null; size?: number | null; also_on?: string[] }

/** One recorded copy. `fault`: gone (the link), bad (the upload's NZB), slow (the app's own download limit). */
export interface RecordedCopy {
  indexer: string;
  title: string;
  clues: Clues;
  grab: { ms: number; ok: boolean; fault?: 'gone' | 'bad' | 'slow'; reason?: string };
  check: null | {
    ms: number; verdict: 'healthy' | 'blocked' | 'error';
    episode_only?: boolean; source_only?: boolean; sure?: boolean; length?: number | null; reason?: string;
  };
}

/** One title's line of recording.jsonl. A candidate's links are source ids (`<indexer>/<n>`), the keys of `copies`. */
export interface TitleLine {
  id: string;
  type: 'movie' | 'series';
  kind: string;
  indexers: string[];
  first_answerer: string | null;
  download_ms: Record<string, number>;
  in_flight: number;
  length?: number | null;
  /** What the hunt got: the list, the looks after it, the whole list. One entry: the list waited for everyone. */
  lists: { what: 'list' | 'look' | 'whole'; at: number; candidates: RegenerationCandidate[] }[];
  /** What the search said of every copy listed, maybes too, recorded or not. */
  clues?: Record<string, Clues>;
  copies: Record<string, RecordedCopy>;
}

// ── The rules ─────────────────────────────────────────────────────────

export const RULES = ['today', 'seat', 'seat+record', 'seat+clues', 'seat+record+clues'] as const;
export type Rule = (typeof RULES)[number];

/** What the rules with a score go by, learned from the setting-up half: `ms[rule][feature]`, lower is better. */
export interface Learned {
  titles: number;
  copies: number;
  /** The mean time of one more try: an NZB and its check. */
  try_ms: number;
  /** Where the clues' bins end: the setting-up half's quartiles. */
  bins: { age: number[]; files: number[]; size: { movie: number[]; series: number[] } };
  /** The release groups seen GROUP_SEEN times or more. */
  groups: string[];
  ms: Partial<Record<Rule, Record<string, number>>>;
}

/** A release group seen less often counts as "another group". */
const GROUP_SEEN = 3;
/** How many copies' worth of "no difference" a feature must outweigh before it counts in full. */
const RIDGE = 5;

const usesRecord = (rule: Rule): boolean => rule.includes('record');
const usesClues = (rule: Rule): boolean => rule.includes('clues');

// ── The replay of one title ───────────────────────────────────────────

export interface Replay {
  /** From the Head start's beginning to the first copy a check found healthy: the test's clock. */
  first_healthy_ms: number | null;
  /** To the first copy the Walk handed over to be played: `pick`. */
  handed_over_ms: number | null;
  /** `resolution_rank`: its place in the app's list of resolutions, best first. */
  pick: { id: string; title: string; indexer: string; resolution: string; resolution_rank: number } | null;
  /** Grabs the Walk began until then. */
  tried: number;
  /** Sure copies the rule wanted before the first healthy one that the recording does not hold (a Release whose recorded
   *  Sources all failed while it has another is one of them). */
  unknown_wanted: number;
  /** The same of the maybes: each would have held one of the early tries. */
  unknown_maybes: number;
  /** Grabs that took a Release's recorded Source where the app would have begun with one not recorded. */
  other_source_used: number;
}

const resolutionOf = (title: string): string => parseMetadata(title).resolution;
const indexersOf = (c: RegenerationCandidate): string[] => sourcesOf(c).map(s => s.indexerName ?? '');

/** Hunt a recorded title again under `rule`. `learned`: for the rules with a score (learn). */
export function replayTitle(title: TitleLine, rule: Rule, learned?: Learned): Replay {
  const lists = structuredClone(title.lists);
  const result: Replay = { first_healthy_ms: null, handed_over_ms: null, pick: null, tried: 0, unknown_wanted: 0, unknown_maybes: 0, other_source_used: 0 };

  // The clock: what happens next, the earliest first, what was asked for first when two fall together.
  let now = 0;
  let asked = 0;
  let queue: { at: number; n: number; run: () => void }[] = [];
  const later = (ms: number, run: () => void) => { const e = { at: now + ms, n: asked++, run }; queue.push(e); return e; };
  const drop = (e: unknown) => { queue = queue.filter(x => x !== e); };

  // What the recording knows of a Source, and the marks the app would have made of it in this hunt (sourceMemory.ts).
  const recorded = (id: string): RecordedCopy | undefined => {
    const copy = title.copies[id];
    return copy && (!copy.grab.ok || copy.check) ? copy : undefined;
  };
  const aloneDead = new Set<string>(); // one indexer's Source: its link gone, or a hole in its NZB
  const releaseDead = new Set<string>(); // the upload's fault: on every Source of the Release
  const isDead = (id: string) => aloneDead.has(id) || releaseDead.has(id);
  const releaseIsDead = (c: RegenerationCandidate) => sourcesOf(c).some(s => releaseDead.has(s.nzbUrl)) || sourcesOf(c).every(s => isDead(s.nzbUrl));
  const isUnknown = (c: RegenerationCandidate) => !sourcesOf(c).some(s => recorded(s.nzbUrl));
  const passedBy = (c: RegenerationCandidate) => releaseIsDead(c) || isUnknown(c);
  /** The app would pass it by as well: dead, or every indexer that has it refused. */
  const isOut = (c: RegenerationCandidate) => releaseIsDead(c) || indexersOf(c).every(i => walk.skips(i));
  const inNzbOrder = (c: RegenerationCandidate) => nzbOrder<RegenerationCandidate | ReleaseSource>(sourcesOf(c),
    { downloadMs: indexer => title.download_ms[indexer], listed: title.indexers });

  // Unknown copies the hunt wanted, until the first healthy one.
  const wanted = new Set<RegenerationCandidate>();
  const want = (c: RegenerationCandidate) => {
    if (result.first_healthy_ms !== null || wanted.has(c)) return;
    wanted.add(c);
    if (c.flow === 'maybe') result.unknown_maybes++; else result.unknown_wanted++;
  };

  const list = sureFirst(lists[0].candidates);
  let natural = [...list]; // the order without the rule's moves
  let open = lists.length > 1;
  const inFlight = Math.max(1, title.in_flight);
  let seatKept = rule !== 'today' && inFlight > 1;

  const walk: Walk = new Walk({
    size: list.length,
    get inFlight() { return seatKept ? inFlight - 1 : inFlight; },
    isDead: index => passedBy(list[index]),
    indexersOf: index => indexersOf(list[index]),
    hits: new Map(),
    open,
    isMaybe: index => list[index].flow === 'maybe',
    isGemini: (ready, above) => isGemini(list[ready], list[above]),
    isListedLast: index => list[index].listedLast === true,
    ...(title.length ? { length: title.length } : {}),
  });

  const fetched = new Map<number, RegenerationCandidate | ReleaseSource>(); // the Source a Release's NZB came from
  const grabbedOf = new Map<number, number>(); // how many Sources the Release had when last grabbed
  let over = false;

  let noted = 0; // the list's places looked at for unknown copies the Walk passed by
  const decide = (decisions: WalkDecision[]) => {
    for (; noted < walk.reached; noted++) if (isUnknown(list[noted]) && !isOut(list[noted])) want(list[noted]);
    for (const d of decisions) {
      if (over) return;
      if (d.type === 'grab') grab(d.index);
      else if (d.type === 'check') check(d.index);
      else if (d.type === 'markDead') for (const s of sourcesOf(list[d.index])) releaseDead.add(s.nzbUrl);
      else if (d.type === 'settleNone') over = true;
      else if (d.type === 'prepare') {
        over = true;
        const s = fetched.get(d.index)!, name = list[d.index].title, resolution = resolutionOf(name);
        result.handed_over_ms = now;
        result.pick = { id: s.nzbUrl, title: name, indexer: s.indexerName ?? '', resolution, resolution_rank: RESOLUTIONS.indexOf(resolution) };
      }
    }
  };
  const post = (event: WalkEvent) => {
    if (over) return;
    if (event.type === 'checked' && event.verdict === 'healthy') result.first_healthy_ms ??= now;
    decide(walk.on(event));
    trySeat();
  };

  /** A Release's NZB, as grabRelease (releaseGrab.ts) fetches it, from its recorded Sources only. */
  const grab = (index: number): void => {
    const c = list[index];
    result.tried++;
    grabbedOf.set(index, sourcesOf(c).length);
    const slow = later(NZB_WAIT_MS, () => post({ type: 'slow', index }));
    const order = inNzbOrder(c);
    const refused: string[] = [];
    let failed = false, skipped = false, unknown = false, begun = false;
    const fail = (badNzb: boolean) => {
      drop(slow);
      if (unknown && !badNzb) want(c); // a Source not recorded may have had it
      const bad = badNzb || (failed && refused.length === 0 && !skipped && !unknown);
      post({ type: 'grabFailed', index, badSource: bad, refused, linkGone: bad && !badNzb });
    };
    const from = (n: number): void => {
      for (; n < order.length; n++) {
        const s = order[n];
        if ((order.length > 1 && isDead(s.nzbUrl)) || walk.skips(s.indexerName ?? '')) { skipped = true; continue; }
        const copy = recorded(s.nzbUrl);
        if (!copy) { unknown = true; continue; }
        if (!begun && unknown) result.other_source_used++;
        begun = true;
        later(copy.grab.ms, () => {
          if (copy.grab.ok) {
            drop(slow);
            fetched.set(index, s);
            post({ type: 'grabbed', index, refused });
            return;
          }
          if (copy.grab.fault === 'bad') { fail(true); return; } // the upload's own: no other indexer is asked
          failed = true;
          if (copy.grab.fault === 'slow') refused.push(s.indexerName ?? '');
          else aloneDead.add(s.nzbUrl);
          from(n + 1);
        });
        return;
      }
      fail(false);
    };
    later(0, () => from(0));
  };

  const check = (index: number): void => {
    const c = list[index], s = fetched.get(index)!;
    const said = recorded(s.nzbUrl)!.check!;
    later(said.ms, () => {
      if (said.sure) c.flow = 'sure';
      let alone: { left?: string[] } = {};
      if (said.source_only) {
        aloneDead.add(s.nzbUrl);
        alone = { left: sourcesOf(c).filter(x => !isDead(x.nzbUrl)).map(x => x.indexerName ?? '') };
      }
      post({ type: 'checked', index, verdict: said.verdict, episodeOnly: said.episode_only === true,
        ...(said.sure ? { sure: true } : {}), ...(said.length ? { length: said.length } : {}), ...alone });
    });
  };

  // ── The rule's order ──

  const scores = learned?.ms[rule];
  const scoreOf = (c: RegenerationCandidate): number => {
    const order = inNzbOrder(c);
    const s = order.find(x => recorded(x.nzbUrl)) ?? order[0];
    const clues = title.clues?.[s.nzbUrl] ?? recorded(s.nzbUrl)?.clues ?? { size: c.size };
    return featuresOf(rule, title.type, s.indexerName ?? '', clues, new Set(indexersOf(c)).size, learned!)
      .reduce((sum, f) => sum + (scores![f] ?? 0), 0);
  };
  /** Copies a rule may change places: sure, not a pack listed last, of one known resolution. */
  const sameRun = (a: RegenerationCandidate, b: RegenerationCandidate): boolean => {
    const resolution = resolutionOf(a.title);
    return a.flow !== 'maybe' && b.flow !== 'maybe' && !a.listedLast && !b.listedLast && resolution !== 'Unknown' && resolution === resolutionOf(b.title);
  };
  /** The copies not reached, in the order the rule gives them: by score within each run of equal resolution. */
  const arrange = (): void => {
    const reached = new Set(list.slice(0, walk.reached));
    const rest = natural.filter(c => !reached.has(c));
    if (scores) {
      for (let a = 0, b; a < rest.length; a = b) {
        for (b = a + 1; b < rest.length && sameRun(rest[a], rest[b]);) b++;
        const run = rest.slice(a, b).map(c => ({ c, score: scoreOf(c) })).sort((x, y) => x.score - y.score);
        rest.splice(a, b - a, ...run.map(x => x.c));
      }
    }
    list.splice(walk.reached, list.length, ...rest);
  };

  /** The indexer that has every copy tried so far: the first answerer when it is one, else the one the first copy's NZB
   *  comes from. Undefined: two indexers' copies are being tried already. */
  const leadOf = (tried: RegenerationCandidate[]): string | undefined => {
    const all = (indexer: string) => tried.every(c => indexersOf(c).includes(indexer));
    if (title.first_answerer !== null && all(title.first_answerer)) return title.first_answerer;
    return tried.length === 0 ? undefined : inNzbOrder(tried[0]).map(s => s.indexerName ?? '').find(all);
  };
  /**
   * The kept seat: the last of the early tries stays shut until a sure copy that the indexer of the others does not have
   * is there, which then takes it, put before copies of its own resolution only. It is given back when another indexer's
   * copy is being tried already, or the list is whole and has none.
   */
  const trySeat = (): void => {
    if (!seatKept || taking || over) return;
    const tried = walk.snapshot().map(m => list[m.index]);
    const lead = leadOf(tried);
    let give = !open || (tried.length > 0 && lead === undefined);
    if (lead !== undefined) {
      let next = walk.reached;
      while (next < list.length && passedBy(list[next])) next++;
      for (let i = walk.reached; i < list.length && list[i].flow !== 'maybe'; i++) {
        const c = list[i];
        if (i > next && !sameRun(list[next], c)) break;
        if (indexersOf(c).includes(lead) || isOut(c)) continue;
        if (isUnknown(c)) { want(c); continue; }
        list.splice(i, 1);
        list.splice(next, 0, c);
        give = true;
        break;
      }
    }
    if (!give) return;
    seatKept = false;
    post({ type: 'more', at: walk.reached, count: 0 }); // the seat is open: the Walk fills it
  };

  // ── Late Sources, as playEntry.ts takes them ──

  let taking = false;
  const takeLate = (whole: RegenerationCandidate[]): void => {
    if (over) return;
    taking = true;
    const ordered = sureFirst(whole);
    const place = placesOf(ordered);
    const fresh = mergeLate(list, ordered);
    for (const [index, of] of grabbedOf) if (sourcesOf(list[index]).length > of) post({ type: 'joined', index });
    if (rule === 'today') {
      placeLate(list, fresh, place, () => walk.reached, (at, late) => {
        list.splice(at, 0, ...late);
        post({ type: 'more', at, count: late.length });
      });
    } else {
      // Put in by the list's own order, then the rule's, then told to the Walk at once.
      const reached = new Set(list.slice(0, walk.reached));
      natural = [...reached, ...natural.filter(c => !reached.has(c))];
      placeLate(natural, fresh, place, () => walk.reached, (at, late) => { natural.splice(at, 0, ...late); });
      arrange();
      post({ type: 'more', at: walk.reached, count: fresh.length });
    }
    taking = false;
    trySeat();
  };

  for (const [i, l] of lists.entries()) {
    if (i > 0) later(l.at, () => {
      takeLate(l.candidates);
      if (l.what === 'whole') { open = false; post({ type: 'closed' }); }
    });
  }
  arrange();
  decide(walk.start());
  trySeat();
  while (!over && queue.length > 0) {
    const e = queue.reduce((a, b) => (b.at < a.at || (b.at === a.at && b.n < a.n) ? b : a));
    drop(e);
    now = e.at;
    e.run();
  }
  return result;
}

// ── What the rules learn ──────────────────────────────────────────────

const quartiles = (values: number[]): number[] => {
  const v = [...values].sort((a, b) => a - b);
  return v.length === 0 ? [] : [0.25, 0.5, 0.75].map(q => v[Math.floor(q * (v.length - 1))]);
};
const known = (v: number | null | undefined): v is number => typeof v === 'number' && Number.isFinite(v);

/** A value's bin, in words: `age up to 30 days`, `age over 900 days`. A clue the indexer did not give is its own bin. */
function binOf(name: string, value: number | null | undefined, ends: number[], words: (v: number) => string): string {
  if (!known(value) || ends.length === 0) return `${name} not given`;
  const i = ends.findIndex(end => value <= end);
  return i < 0 ? `${name} over ${words(ends[ends.length - 1])}` : i === 0 ? `${name} up to ${words(ends[0])}` : `${name} ${words(ends[i - 1])} to ${words(ends[i])}`;
}

const kindOf = (type: TitleLine['type']): string => (type === 'movie' ? 'films' : 'episodes');
const indexerFeatures = (type: TitleLine['type'], indexer: string): string[] => [`${indexer}, ${kindOf(type)}`];
function clueFeatures(type: TitleLine['type'], clues: Clues, indexers: number, { bins, groups }: Pick<Learned, 'bins' | 'groups'>): string[] {
  return [
    binOf('age', clues.age_days, bins.age, v => `${Math.round(v)} days`),
    binOf('files', clues.files, bins.files, v => String(v)),
    binOf(`size (${kindOf(type)})`, clues.size, bins.size[type], v => `${(v / 1e9).toFixed(1)} GB`),
    !clues.group ? 'group not given' : groups.includes(clues.group) ? `group ${clues.group}` : 'another group',
    indexers >= 3 ? 'on 3 indexers or more' : indexers === 2 ? 'on 2 indexers' : 'on 1 indexer',
  ];
}
/** What a rule sees of a copy. `indexers`: how many have the same upload. */
function featuresOf(rule: Rule, type: TitleLine['type'], indexer: string, clues: Clues, indexers: number, learned: Pick<Learned, 'bins' | 'groups'>): string[] {
  return [...(usesRecord(rule) ? indexerFeatures(type, indexer) : []), ...(usesClues(rule) ? clueFeatures(type, clues, indexers, learned) : [])];
}

/** One line of a fit: what was seen, on which title, what it cost. */
interface Row { title: string; features: string[]; ms: number }

/**
 * A ridge fit of `ms` on the features, each title's own mean taken out of both sides first: copies are compared with
 * the others of their title only, so a slow title says nothing of its indexers. Each feature's ms.
 */
function fit(rows: Row[]): Map<string, number> {
  const names = [...new Set(rows.flatMap(r => r.features))];
  const at = new Map(names.map((f, i) => [f, i]));
  const p = names.length;
  const A = names.map((_, i) => names.map((__, j) => (i === j ? RIDGE : 0)));
  const b = names.map(() => 0);
  for (const id of new Set(rows.map(r => r.title))) {
    const mine = rows.filter(r => r.title === id);
    const x = mine.map(r => { const v = new Array<number>(p).fill(0); for (const f of r.features) v[at.get(f)!] = 1; return v; });
    const mean = names.map((_, j) => x.reduce((s, v) => s + v[j], 0) / mine.length);
    const meanMs = mine.reduce((s, r) => s + r.ms, 0) / mine.length;
    mine.forEach((r, k) => {
      const v = x[k].map((e, j) => e - mean[j]);
      for (let i = 0; i < p; i++) {
        if (v[i] === 0) continue;
        b[i] += v[i] * (r.ms - meanMs);
        for (let j = 0; j < p; j++) A[i][j] += v[i] * v[j];
      }
    });
  }
  // Gauss without pivoting: the ridge keeps the matrix positive definite.
  for (let i = 0; i < p; i++) {
    for (let k = i + 1; k < p; k++) {
      const f = A[k][i] / A[i][i];
      if (f === 0) continue;
      for (let j = i; j < p; j++) A[k][j] -= f * A[i][j];
      b[k] -= f * b[i];
    }
  }
  const w = new Array<number>(p).fill(0);
  for (let i = p - 1; i >= 0; i--) w[i] = (b[i] - w.reduce((s, e, j) => (j > i ? s + A[i][j] * e : s), 0)) / A[i][i];
  return new Map(names.map((f, i) => [f, w[i]]));
}

/**
 * What the recorded copies of these titles (the setting-up half) teach the rules with a score: three fits, added.
 * - The NZB's time, on what the rule may see.
 * - One more try (try_ms) when the copy failed by the indexer's fault (its link gone, too slow, a hole in its NZB), on
 *   the indexer alone.
 * - The check's time, and one more try when the copy failed by its own fault, on the copy's clues alone. A copy whose
 *   NZB never came by the indexer's fault, or whose check could not answer, says nothing here.
 */
export function learn(titles: TitleLine[]): Learned {
  const copies = titles.flatMap(t => Object.entries(t.copies).map(([id, copy]) => ({ t, id, copy })));
  const ages = copies.map(c => c.copy.clues.age_days).filter(known);
  const files = copies.map(c => c.copy.clues.files).filter(known);
  const sizes = (type: TitleLine['type']) => copies.filter(c => c.t.type === type).map(c => c.copy.clues.size).filter(known);
  // A release counts once for its group, on however many indexers it is.
  const releases = new Map(copies.map(({ t, copy }) => [`${t.id} ${copy.title}`, copy.clues.group]));
  const seen = new Map<string, number>();
  for (const group of releases.values()) if (group) seen.set(group, (seen.get(group) ?? 0) + 1);
  const facts = {
    bins: { age: quartiles(ages), files: quartiles(files), size: { movie: quartiles(sizes('movie')), series: quartiles(sizes('series')) } },
    groups: [...seen].filter(([, times]) => times >= GROUP_SEEN).map(([group]) => group).sort(),
  };
  const tryMs = copies.length === 0 ? 0 : copies.reduce((s, { copy }) => s + copy.grab.ms + (copy.check?.ms ?? 0), 0) / copies.length;

  const nzb: { t: TitleLine; copy: RecordedCopy; ms: number }[] = [];
  const byIndexer: Row[] = [];
  const byCopy: Row[] = [];
  for (const { t, copy } of copies) {
    nzb.push({ t, copy, ms: copy.grab.ms });
    const indexers = fault(copy) === 'indexer';
    byIndexer.push({ title: t.id, features: indexerFeatures(t.type, copy.indexer), ms: indexers ? tryMs : 0 });
    if (copy.grab.fault === 'gone' || copy.grab.fault === 'slow' || copy.check?.verdict === 'error') continue;
    byCopy.push({ title: t.id, features: clueFeatures(t.type, copy.clues, 1 + (copy.clues.also_on?.length ?? 0), facts),
      ms: (copy.check?.ms ?? 0) + (fault(copy) === 'copy' ? tryMs : 0) });
  }
  const indexerFit = fit(byIndexer), copyFit = fit(byCopy);
  const ms: Learned['ms'] = {};
  for (const rule of RULES) {
    if (!usesRecord(rule) && !usesClues(rule)) continue;
    const sum: Record<string, number> = {};
    const time = fit(nzb.map(({ t, copy, ms: cost }) => ({ title: t.id, ms: cost,
      features: featuresOf(rule, t.type, copy.indexer, copy.clues, 1 + (copy.clues.also_on?.length ?? 0), facts) })));
    for (const part of [time, ...(usesRecord(rule) ? [indexerFit] : []), ...(usesClues(rule) ? [copyFit] : [])]) {
      for (const [feature, cost] of part) sum[feature] = (sum[feature] ?? 0) + cost;
    }
    ms[rule] = Object.fromEntries(Object.entries(sum).map(([f, cost]) => [f, Math.round(cost)]));
  }
  return { titles: titles.length, copies: copies.length, try_ms: Math.round(tryMs), ...facts, ms };
}

/** Whose fault a failed copy is: the indexer's (its link gone, too slow, a hole in its NZB) or the copy's. Nobody's when
 *  it is healthy or the check could not answer. */
function fault(copy: RecordedCopy): 'indexer' | 'copy' | undefined {
  if (!copy.grab.ok) return copy.grab.fault === 'bad' ? 'copy' : 'indexer';
  if (copy.check?.verdict !== 'blocked') return undefined;
  return copy.check.source_only ? 'indexer' : 'copy';
}

// ── The command line ──────────────────────────────────────────────────

/** Every title of both halves under every rule; the rules learn from the setting-up half alone. */
export function replayAll({ setup, judge }: { setup: TitleLine[]; judge: TitleLine[] }) {
  const learned = learn(setup);
  const results = ([['setup', setup], ['judge', judge]] as const).flatMap(([half, titles]) => titles.flatMap(t =>
    RULES.map(rule => ({ id: t.id, kind: t.kind, type: t.type, half, rule, ...replayTitle(t, rule, learned) }))));
  return { learned, results };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  let text = '';
  for await (const chunk of process.stdin.setEncoding('utf8')) text += chunk;
  process.stdout.write(`\n${JSON.stringify(replayAll(JSON.parse(text)))}\n`, () => process.exit(0));
}

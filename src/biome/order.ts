// The order of a Biome: what is known of the releases and a person's answers in, the list out, with what never plays
// left out. Pure, and the one home of that order: every list, Pulse Hunt and the choice of a backup ask here.
// A page may use it too, so it keeps to picks.ts's rule: nothing from outside src/biome/, no Node, ES2020.

import type { BiomePicks, Color, Levels, ReleaseFacts, Sharpness, Source } from './picks.js';

/** A release as the order sees it. */
export interface ListedRelease {
  /** Its name, only to settle a tie: between releases that are alike in every step, the order still has to be one. */
  name: string;
  /** In bytes, one film's or one episode's: a season pack's by its size per episode. 0 when nobody knows it. */
  size: number;
  facts: ReleaseFacts;
}

/** What the order has to know of the title that is asked for. */
export interface TitleToOrder {
  /** Its ISO code; missing when nobody knows it. */
  originalLanguage?: string;
  /** How long the film or the episode is; missing when nobody knows it, and then no size is over the limit. */
  minutes?: number;
}

/** A dub that doesn't say in what language, and a release in none of the wanted ones: after every level. */
const DUB_IN_WHAT = 80, NOT_WANTED = 90;

/** How far down the wanted languages a release is; 0 is the best. */
function languageStep(facts: ReleaseFacts, picks: BiomePicks, original: string | undefined): number {
  const dubbed = picks.foreign === 'dubbed';
  // With the original nobody knows, the person's own languages are all there is to go by.
  const own = original === undefined ? [] : [[original]];
  const wanted: string[][] = dubbed ? [...picks.languages, ...own]
    : [...own, ...picks.languages.map((level) => level.filter((l) => l !== original)).filter((level) => level.length)];
  if (!facts.languages.length) {
    if (facts.severalLanguages) return dubbed && !(original && wanted[0].includes(original)) ? 0.5 : 0;
    if (facts.dubbed) return DUB_IN_WHAT;
    if (original === undefined) return dubbed ? wanted.length : 0;
    return wanted.findIndex((level) => level.includes(original));
  }
  const at = wanted.findIndex((level) => level.some((l) => facts.languages.includes(l)));
  if (facts.severalLanguages && !dubbed) return 0;
  return at < 0 ? NOT_WANTED : at;
}

/** Whether the person said never to play this one: a last resort that is switched off, or a dub (a release without the
 *  original language, when that is wanted and dubs are off). */
export function neverPlays(facts: ReleaseFacts, picks: BiomePicks, title: TitleToOrder): boolean {
  if (lastResortsOf(facts, picks).some((key) => !picks.lastResort[key])) return true;
  if (picks.foreign === 'dubbed' || picks.dubs) return false;
  // Without the original, a language in the name proves nothing: only a name that says "dubbed" does.
  if (title.originalLanguage === undefined) return facts.dubbed && !facts.severalLanguages;
  return languageStep(facts, picks, title.originalLanguage) > 0;
}

const lastResortsOf = (facts: ReleaseFacts, picks: BiomePicks) =>
  (Object.keys(picks.lastResort) as (keyof BiomePicks['lastResort'])[]).filter((key) => facts[key]);

/** The three a person can hold on to, in the order they count otherwise. */
const HELD = ['sharpness', 'source', 'color'] as const;
type Held = (typeof HELD)[number];
/** What a level can hold: the picks, and for the sharpness also what nobody can pick. `lower` is all below 720p. */
export interface Closest { sharpness: Sharpness | '1440p' | 'lower'; source: Source; color: Color }

/** From each first pick, what comes closest to it. */
const CLOSEST: { [K in Held]: Record<string, Closest[K][]> } = {
  sharpness: {
    '4k': ['1440p', '1080p', '720p', 'lower'],
    '1080p': ['1440p', '4k', '720p', 'lower'],
    '720p': ['1080p', 'lower', '1440p', '4k'],
  },
  source: { remux: ['bluray', 'web'], bluray: ['remux', 'web'], web: ['bluray', 'remux'] },
  color: { dvHdr: ['hdr', 'sdr', 'dv'], dv: ['dvHdr', 'hdr', 'sdr'], hdr: ['dvHdr', 'sdr', 'dv'], sdr: ['hdr', 'dvHdr', 'dv'] },
};

/** The levels a person picked, then what they did not pick, the closest to their first pick first; [] for "any". */
export function closestFirst<K extends Held>(question: K, picked: BiomePicks[K]): Levels<Closest[K]> {
  const levels = picked as Levels<Closest[K]>;
  if (!levels.length) return [];
  const all = levels.flat();
  return [...levels, ...CLOSEST[question][levels[0][0]].filter((v) => !all.includes(v)).map((v) => [v])];
}

/** The name reader's word as the order's: a height it has no word for (810p) is the one it is closest to. */
function sharpnessOf(word: string): string {
  if (word === '4k' || word === '1440p' || word === 'Unknown') return word;
  const height = parseInt(word, 10);
  return !height ? 'Unknown' : height >= 1800 ? '4k' : height >= 1000 ? '1080p' : height >= 650 ? '720p' : 'lower';
}

const valueOf = (question: Held, facts: ReleaseFacts): string => (question === 'sharpness' ? sharpnessOf(facts.sharpness) : facts[question]);

/** The level a value is on; after all of them when it is on none. */
function levelOf(levels: readonly (readonly string[])[], value: string | undefined): number {
  const at = levels.findIndex((level) => value !== undefined && level.includes(value));
  return at < 0 ? levels.length : at;
}

/** How many steps a release is away from the best level, for "the closest to all of it": 1440p is half a step, so what
 *  comes after it is not a step further for it. */
function stepsAway(levels: readonly (readonly string[])[], value: string): number {
  const at = levelOf(levels, value);
  if (at === levels.length) return at;
  const before = levels.slice(0, at).filter((level) => !level.includes('1440p')).length;
  return value === '1440p' ? before - 0.5 : before;
}

/** The best first, for a question nobody answered. A sharpness the name does not say is likelier to be a fair one. */
const SHARPEST = ['4k', '1440p', '1080p', '720p', 'Unknown', 'lower'], BEST_SOURCE = ['remux', 'bluray', 'web', 'other'];

/** Sizes within 10% of each other count as the same. In fixed steps of 10%, so that two releases keep their order
 *  whatever else is in the list; two that are closer than that can still be on either side of a step. */
const sizeStep = (size: number): number => (size > 0 ? Math.round(Math.log(size) / Math.log(1.1)) : 0);

/** Where a release stands in each step of the order, the first step first; lower is better. The size is the last. */
function stepsOf({ facts, size }: ListedRelease, picks: BiomePicks, title: TitleToOrder): number[] {
  const { languages, holdOn, maxGbPerHour } = picks;
  const over = maxGbPerHour !== null && !!title.minutes && size / 1e9 / (title.minutes / 60) > maxGbPerHour;
  const held = [...HELD].sort((a, b) => Number(b === holdOn) - Number(a === holdOn))
    .map((question) => ({ levels: closestFirst(question, picks[question]) as string[][], value: valueOf(question, facts) }));
  const foreign = !languages.flat().some((l) => l === title.originalLanguage);
  const nothingPicked = ![...HELD, 'extras' as const].some((question) => picks[question].length);
  return [
    languageStep(facts, picks, title.originalLanguage),
    // Its colors come out wrong on a screen without Dolby Vision.
    Number(facts.color === 'dv' && !picks.color.flat().includes('dv')),
    lastResortsOf(facts, picks).length,
    Number(over),
    holdOn === 'best' ? held.reduce((sum, { levels, value }) => sum + stepsAway(levels, value), 0) : 0,
    ...held.map(({ levels, value }) => levelOf(levels, value)),
    facts.source === 'web' ? levelOf(picks.service, facts.service) : 0,
    ...picks.extras.map((level) => level.filter((extra) => !facts[extra]).length),
    foreign ? Math.min(...facts.subtitles.map((l) => levelOf(languages, l)), languages.length) : 0,
    picks.sharpness.length ? 0 : SHARPEST.indexOf(sharpnessOf(facts.sharpness)),
    nothingPicked ? BEST_SOURCE.indexOf(facts.source) : 0,
    over ? sizeStep(size) : -sizeStep(size),
  ];
}

/** The first step that tells two releases apart decides; 0 when none does. */
function compareSteps(a: number[], b: number[]): number {
  const i = a.findIndex((step, n) => step !== b[n]);
  return i < 0 ? 0 : a[i] - b[i];
}

/** The releases in the Biome's order, the best first, without those that never play. */
export function inOrder<T extends ListedRelease>(releases: T[], picks: BiomePicks, title: TitleToOrder): T[] {
  return releases.filter((r) => !neverPlays(r.facts, picks, title))
    .map((release) => ({ release, steps: stepsOf(release, picks, title) }))
    .sort((a, b) => compareSteps(a.steps, b.steps) || (a.release.name < b.release.name ? -1 : a.release.name > b.release.name ? 1 : 0)
      || b.release.size - a.release.size)
    .map(({ release }) => release);
}

/** Whether `ready` may go before `above`, a release it is not listed before: it may play, and no step of the order puts it
 *  on a lower level. The size is not looked at. */
export function noWorse(ready: ListedRelease, above: ListedRelease, picks: BiomePicks, title: TitleToOrder): boolean {
  const steps = (release: ListedRelease) => stepsOf(release, picks, title).slice(0, -1);
  return !neverPlays(ready.facts, picks, title) && compareSteps(steps(ready), steps(above)) <= 0;
}

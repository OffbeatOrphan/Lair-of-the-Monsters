// The order of a Biome: what is known of the releases and a person's answers in, the list out, with what never plays
// left out. Pure, and the one home of that order: every list, Pulse Hunt and the choice of a backup ask here.
// A page may use it too, so it keeps to picks.ts's rule: nothing from outside src/biome/, no Node, ES2020.

import type { BiomePicks, ReleaseFacts } from './picks.js';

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

/** Whether the person said never to play this one. */
export function neverPlays(facts: ReleaseFacts, picks: BiomePicks, title: TitleToOrder): boolean {
  if (picks.foreign === 'dubbed' || picks.dubs) return false;
  // Without the original, a language in the name proves nothing: only a name that says "dubbed" does.
  if (title.originalLanguage === undefined) return facts.dubbed && !facts.severalLanguages;
  return languageStep(facts, picks, title.originalLanguage) > 0;
}

/** Sizes within 10% of each other count as the same. In fixed steps of 10%, so that two releases keep their order
 *  whatever else is in the list; two that are closer than that can still be on either side of a step. */
const sizeStep = (size: number): number => (size > 0 ? Math.round(Math.log(size) / Math.log(1.1)) : 0);

/** Where a release stands in each step of the order, the first step first; lower is better. */
function stepsOf(release: ListedRelease, picks: BiomePicks, title: TitleToOrder): number[] {
  return [
    languageStep(release.facts, picks, title.originalLanguage),
    -sizeStep(release.size),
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

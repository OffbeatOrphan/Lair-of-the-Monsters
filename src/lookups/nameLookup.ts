/**
 * The name lookup (#746): what TMDB and TVDB (Cinemeta when no key is set) say of an odd name, a name an ID search
 * found under a title that fits none of the title's names.
 *
 * - **another**: the name is exactly another title's main or original name (a film's year at most one off), and no
 *   service gives it for the title asked for: the Source is dropped.
 * - **asked**: a service gives the name for the title asked for: the Source is sure.
 * - **unsure**: neither, or no answer in time: it plays last, with a mark.
 */

/** How long a title's list waits for its odd names' answers: the owner's 2 s (2026-12-09, on #746). An answer that comes
 *  later is kept for the title's next list. */
export const TITLE_LOOKUP_CAP_MS = 2000;

/** An odd name to look up: the name before the year (a film) or the episode marker (a show), and the title asked for
 *  with the names Codename: Kaiju knows it by. */
export interface NameQuery {
  name: string;
  kind: 'movie' | 'series';
  /** A film's year as the release names it: another film counts only when its year is at most one off. */
  year?: number;
  asked: { imdbId: string; names: string[] };
}

/** What the lookup says of an odd name: whose name it is, and which service said so. */
export type NameAnswer =
  | { verdict: 'another'; other: string; service: string }
  | { verdict: 'asked'; name: string; service: string }
  | { verdict: 'unsure' };

/** The name lookup at its boundary: the real one asks the services; a test hands in a stand-in. */
export interface NameLookup {
  lookUp(query: NameQuery): Promise<NameAnswer>;
}

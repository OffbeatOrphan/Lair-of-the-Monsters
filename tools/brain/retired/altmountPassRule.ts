/**
 * Codename: Kaiju's own episode rule from before 0.9.0, word for word from `src/health/altmountPassRule.ts` as it stood
 * when the Yamata Reactor took AltMount's place (#1314). The app has none of it. Clues run it (`kaijuflow_code.call`) on
 * the evidence of plays AltMount made, to say what its matcher and that build's check read in a file name; it changes
 * no more. The Reactor's own rule is `distributor/crates/reactor/src/names.rs`.
 */

/*
 * AltMount v0.4.0's Stremio episode matcher (`stremioEpisodeSelector.matches`,
 * internal/api/nzb_stremio_handlers.go), ported to say whether AltMount can pick
 * the asked episode's file out of a pack. It reads an explicit SxxEyy marker or
 * NxNN; with neither, a season token plus an episode token. A name that gives the
 * episode as SSEE / SSEEE with no E (`The.Wire.S0407...mkv`) is read as season 40
 * with no episode, so the file is never served. Reported upstream as kipsilabs/altmount#1096: this refusal is lifted only
 * when a later AltMount is seen reading SSEE: what AltMount streams changes only
 * on evidence.
 */
const SEASON_EPISODE = /s0*(\d{1,2})((?:[ ._-]*e0*\d{1,3})+)/gi;
const EPISODE_ONLY = /e0*(\d{1,3})/gi;
const X_EPISODE = /(?:^|[^0-9])0*(\d{1,2})x0*(\d{1,3})(?:[^0-9]|$)/gi;
const SEASON_CONTEXT = /\b(?:season|series|s)[ ._-]*0*(\d{1,2})/gi;
const EPISODE_CONTEXT = /\b(?:episode|ep|e)[ ._-]*0*(\d{1,3})/gi;

/** True when AltMount v0.4.0's matcher picks this file name for season `season`, episode `episode`. */
export function altMountReadsEpisode(name: string, season: number, episode: number): boolean {
  let explicit = false;
  for (const m of name.matchAll(SEASON_EPISODE)) {
    explicit = true;
    if (Number(m[1]) !== season) continue;
    if ([...m[2].matchAll(EPISODE_ONLY)].some(e => Number(e[1]) === episode)) return true;
  }
  for (const m of name.matchAll(X_EPISODE)) {
    explicit = true;
    if (Number(m[1]) === season && Number(m[2]) === episode) return true;
  }
  // An explicit marker is trusted alone, as AltMount does.
  if (explicit) return false;
  if (![...name.matchAll(SEASON_CONTEXT)].some(m => Number(m[1]) === season)) return false;
  return [...name.matchAll(EPISODE_CONTEXT)].some(m => Number(m[1]) === episode);
}

const two = (n: number) => String(n).padStart(2, '0');

/** The episodes ([season, episode]) a file name gives in a form AltMount v0.4.0's matcher reads: SxxEyy (with its
 *  chained episodes, S01E01E02) and NxNN. */
function episodesAltMountReads(name: string): [number, number][] {
  const out: [number, number][] = [];
  for (const m of name.matchAll(SEASON_EPISODE)) for (const e of m[2].matchAll(EPISODE_ONLY)) out.push([Number(m[1]), Number(e[1])]);
  for (const m of name.matchAll(X_EPISODE)) out.push([Number(m[1]), Number(m[2])]);
  return out;
}

/** A folder that holds extras, not episodes: `Extras/...`, `Featurettes/...`. */
const EXTRAS_FOLDER = /^(?:extras?|bonus|featurettes?|trailers?|deleted[ ._-]scenes|behind[ ._-]the[ ._-]scenes)$/i;
/** A file named as an opening or ending without credits: `NCOP`, `NCED2`, `NC OP`, `Creditless`. */
const EXTRA_MARK = /(?:^|[^a-z0-9])(?:nc[ ._-]?(?:op|ed)\d*|creditless)(?![a-z])/i;

/** True when the video file (its path in the release) is named as an extra: marked NCOP / NCED / Creditless, or
 *  in an extras folder, and naming no episode AltMount's matcher reads. */
function isExtra(path: string): boolean {
  if (episodesAltMountReads(path).length > 0) return false;
  const parts = path.split(/[\\/]/);
  const name = parts.pop()!;
  return EXTRA_MARK.test(name) || parts.some(folder => EXTRAS_FOLDER.test(folder));
}

/**
 * Which rule refused a release for an episode: a pack of two or more videos naming other episodes of the season,
 * a single video naming other episodes, or videos that are all extras. The log tells the rules apart
 * by it.
 */
export type LackedBy = 'pack-of-other-episodes' | 'file-of-other-episodes' | 'extras';

/**
 * Why the asked episode is not in this release (`names`: its video files, loose in the NZB or inside its
 * archive when the list read is the whole release's, `listsWholeRelease`), and which rule says so, or null: AltMount would import it and its matcher find no file for the episode.
 * Refused only on clear evidence:
 * - its files, even a single one, name episodes of the asked season in a form AltMount reads (SxxEyy, NxNN) and none
 *   is the asked one: a pack of S01E01 to S01E08 for S01E71 of another show of the same name; a season with one file
 *   `S01E01-E10` (AltMount reads E01 and E10) for S01E04;
 * - every one is an extra (`isExtra`): a season of only `Extras/... NCED` and `... NCOP` for S01E41.
 * Files with no episode marker that are not extras (obfuscated names), or naming only other seasons, pass as before.
 */
export function whyReleaseLacksEpisode(names: string[], season: number, episode: number): { reason: string; by: LackedBy } | null {
  if (names.length === 0 || names.some(n => altMountReadsEpisode(n, season, episode))) return null;
  const one = names.length === 1;
  const lacks = `No file of the pack is S${two(season)}E${two(episode)}`;
  if (names.every(isExtra)) {
    const all = one ? 'its one video is an extra' : `its ${names.length} videos are all extras`;
    return { reason: `${lacks}: ${all} (${names.join(', ')})`, by: 'extras' };
  }
  const named = names.flatMap(episodesAltMountReads).filter(([s]) => s === season).map(([, e]) => e);
  if (named.length === 0) return null;
  const sorted = [...new Set(named)].sort((a, b) => a - b);
  const span = sorted.length === 1 ? `S${two(season)}E${two(sorted[0])}` : `S${two(season)}E${two(sorted[0])} to S${two(season)}E${two(sorted.at(-1)!)}`;
  return one
    ? { reason: `${lacks}: its file names ${span}`, by: 'file-of-other-episodes' }
    : { reason: `${lacks}: its files name ${span}`, by: 'pack-of-other-episodes' };
}

/**
 * NZB holes: an article the NZB leaves out of a file the video needs, or whole volumes of its RAR set (#1048). The Health
 * check samples only articles the NZB lists, so it cannot see one that is not listed; AltMount then refuses the Source,
 * or fills the gap in a file.
 *
 * A hole is a number missing between 1 and the highest one listed for that file. Never the subject's count
 * (`yEnc (1/293)`) nor the post's (`[25/51]`): posters write wrong ones, and such Sources play.
 *
 * A RAR set lacks a volume when one is missing, by the volumes' names, below the highest one listed (`missingVolume`).
 *
 * The dead mark it leads to is for good, so whatever cannot be judged has no hole:
 * - a file with a number under 1 (numbers from 0, or a segment without one), with a number twice, or named more than once
 *   in the NZB;
 * - an archive whose names do not say it is one RAR or 7z set (`isOneSet`): number-named and random names, where a par2
 *   file can be among them, and two archives of one stem (`film.rar` beside `film.part01.rar`);
 * - an NZB with several videos or archive sets, unless each one the video can come from has a hole (`choicesFor`);
 * - a video or an archive beside other files half its size or more (not par2): the video can be in those;
 * - for a missing volume: a lone volume, a 7z set, and an NZB with a subject that quotes no file name.
 */

import type { NzbFile } from './types.js';
import { extractFilename, postedBytes, quotedFilename } from './fileClassifier.js';
import { archivePartsOf, archiveSets, type ArchiveSet, type PartNaming } from './archiveGrouper.js';

/** What the NZB leaves out: an article (its number, and the file's name), or whole volumes of a RAR set (no `article`;
 *  `file` is the lowest one's name). */
export interface NzbHole { article?: number; file: string }

const nameOf = (file: NzbFile): string => extractFilename(file.subject).toLowerCase();

/** The lowest article number the NZB leaves out of a file; undefined with none, or when its numbers can't be judged. */
function leftOut(file: NzbFile): number | undefined {
  const numbers = file.segments.map(s => s.number).sort((a, b) => a - b);
  if (numbers.some((n, i) => n < 1 || n === numbers[i - 1])) return undefined;
  const at = numbers.findIndex((n, i) => n !== i + 1);
  return at < 0 ? undefined : at + 1;
}

/** One way the NZB can hold the video: a video file, or an archive set's volumes. `names` tell its
 *  episode; `judged`: its names say what it is; `missingVolume`: the lowest volume its NZB leaves out. */
interface Choice { files: NzbFile[]; names: string[]; judged: boolean; missingVolume?: string }

/** A name that gives one episode alone, as SxxEyy: not a range or a chain (`S05E12-E14`, `S05E12E13`, `S05E12-14`). */
const ONE_EPISODE = /(?<![a-z0-9])s\d{1,2}[ ._-]?e\d{1,3}(?!\d)(?![^a-z0-9]*(?:to|and)?[^a-z0-9]*e\d)(?![ ._]?-[ ._]?\d{1,3}(?!\d))/gi;

/**
 * The choices the asked episode's video can come from: those named for it, when each other one is named for one other
 * episode (a pack with a file or a set an episode). Else every one: a name that says less can be the episode's own, and
 * the one named for it an extra.
 */
function choicesFor(all: Choice[], episodePattern?: string): Choice[] {
  if (!episodePattern) return all;
  const asked = new RegExp(episodePattern, 'i');
  const wanted = all.filter(c => c.names.some(n => asked.test(n)));
  const others = all.filter(c => !wanted.includes(c));
  const anotherEpisodes = (c: Choice) => c.names.every(n => n.match(ONE_EPISODE)?.length === 1);
  return wanted.length > 0 && others.every(anotherEpisodes) ? wanted : all;
}

/** The worst hole (a missing volume, then the lowest article: one at a volume's start) when every choice of the asked episode's has one.
 *  `episodeOnly`: the NZB has other choices, for other episodes. */
function holeInEvery(all: Choice[], files: NzbFile[], episodePattern?: string): (NzbHole & { episodeOnly: boolean }) | undefined {
  const choices = choicesFor(all, episodePattern);
  const unknown = files.filter(f => !all.some(c => c.files.includes(f)) && !nameOf(f).endsWith('.par2'));
  if (postedBytes(unknown) * 2 >= postedBytes(choices.flatMap(c => c.files))) return undefined;
  const named = new Map<string, number>();
  for (const f of files) named.set(nameOf(f), (named.get(nameOf(f)) ?? 0) + 1);
  const holes = choices.map((choice): NzbHole[] => choice.missingVolume !== undefined ? [{ file: choice.missingVolume }] : (choice.judged ? choice.files : []).flatMap(f => {
    const article = named.get(nameOf(f)) === 1 ? leftOut(f) : undefined;
    return article === undefined ? [] : [{ article, file: extractFilename(f.subject) }];
  }));
  if (holes.length === 0 || holes.some(h => h.length === 0)) return undefined;
  return { ...holes.flat().reduce((a, b) => ((b.article ?? 0) < (a.article ?? 0) ? b : a)), episodeOnly: choices.length < all.length };
}

/** The hole in the NZB's plain video. `names`: the names AltMount gets the files by, where the episode is read. */
export function holeInVideo(videoFiles: NzbFile[], names: string[], files: NzbFile[], episodePattern?: string) {
  return holeInEvery(videoFiles.map((f, i) => ({ files: [f], names: [names[i]], judged: true })), files, episodePattern);
}

/** How a RAR or 7z set's files are named, when they are all named one way and no place in the set is taken twice. */
function namingOf(set: ArchiveSet): PartNaming | undefined {
  if (set.random) return undefined;
  const parts = archivePartsOf(set.files);
  const naming = parts[0]?.naming;
  return (naming === 'part.rar' || naming === 'rar' || naming === '7z')
    && parts.every(p => p?.naming === naming)
    && new Set(parts.map(p => p!.order)).size === parts.length ? naming : undefined;
}

/** Whether the files are one RAR or 7z set by their names: a lone `.7z`, or a set named one way, an old-style one with
 *  its `.rar`. */
function isOneSet(set: ArchiveSet): boolean {
  if (!set.random && set.files.length === 1 && nameOf(set.files[0]).endsWith('.7z')) return true;
  const naming = namingOf(set);
  return naming !== undefined && (naming !== 'rar' || archivePartsOf(set.files).some(p => p!.order === 0));
}

/**
 * The name of the lowest volume the NZB leaves out of a RAR set: a place with none between the set's first (`.rar`, or
 * `.part1.rar`) and the highest one listed. Volumes missing after that one can't be seen. One volume alone says nothing
 * of a set. A `.sNN` is not looked at: past `.r99` it is a volume, but a season's name (`Show.S01`) ends so too.
 */
function missingVolume(set: ArchiveSet): string | undefined {
  const naming = namingOf(set);
  if (naming !== 'rar' && naming !== 'part.rar') return undefined;
  const parts = archivePartsOf(set.files);
  const volumes = set.files.map((f, i) => ({ name: extractFilename(f.subject), ...parts[i]! }))
    .filter(v => !/\.s\d{2}$/i.test(v.name)).sort((a, b) => a.order - b.order);
  if (volumes.length < 2) return undefined;
  const first = naming === 'rar' ? 0 : Math.min(1, volumes[0].order); // some number their parts from 0
  const at = volumes.findIndex((v, i) => v.order !== first + i);
  if (at < 0) return undefined;
  const order = first + at;
  const beside = volumes[Math.max(0, at - 1)]; // its number is as wide as the one before it
  const stem = beside.name.slice(0, beside.set.length);
  const numbered = (n: number) => String(n).padStart(/(\d+)(?:\.rar)?$/i.exec(beside.name.slice(beside.set.length))?.[1].length ?? 2, '0');
  if (naming === 'part.rar') return `${stem}.part${numbered(order)}.rar`;
  return order === 0 ? `${stem}.rar` : `${stem}.r${numbered(order - 1)}`;
}

/** The hole in the volumes of the archive set the video is in, or the volumes left out of it. Any volume's counts: which
 *  ones hold the video is not known. A file whose subject quotes no name can be any volume, so none is then missing. */
export function holeInArchive(archiveFiles: NzbFile[], files: NzbFile[], episodePattern?: string) {
  const allNamed = files.every(f => quotedFilename(f.subject) !== undefined);
  const choices = archiveSets(archiveFiles).map(s => ({
    files: s.files, names: s.files.map(nameOf), judged: isOneSet(s), missingVolume: allNamed ? missingVolume(s) : undefined,
  }));
  return holeInEvery(choices, files, episodePattern);
}

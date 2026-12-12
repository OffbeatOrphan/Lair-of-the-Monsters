/**
 * NZB holes: an article the NZB leaves out of a file the video needs (#872). The Health check samples only articles
 * the NZB lists, so it cannot see one that is not listed; AltMount then refuses the Source, or fills the gap.
 *
 * A hole is a number missing between 1 and the highest one listed for that file. Never the subject's count
 * (`yEnc (1/293)`) nor the post's (`[25/51]`): posters write wrong ones, and such Sources play.
 *
 * The dead mark it leads to is for good, so whatever cannot be judged has no hole: a file with a number under 1 (numbers
 * from 0, or a segment without one), with a number twice, or named more than once in the NZB; an archive part whose name
 * does not say RAR or 7z (number-named and random names: a par2 file can be among them); and an NZB with several videos or
 * archive sets, unless each one the video can come from has a hole.
 */

import type { NzbFile } from './types.js';
import { extractFilename, postedBytes } from './fileClassifier.js';
import { archiveSets } from './archiveGrouper.js';

/** An article the NZB leaves out: its number, and the file's name. */
export interface NzbHole { article: number; file: string }

const nameOf = (file: NzbFile): string => extractFilename(file.subject).toLowerCase();

/** The lowest article number the NZB leaves out of a file; undefined with none, or when its numbers can't be judged. */
function leftOut(file: NzbFile): number | undefined {
  const numbers = file.segments.map(s => s.number).sort((a, b) => a - b);
  if (numbers.some((n, i) => n < 1 || n === numbers[i - 1])) return undefined;
  const at = numbers.findIndex((n, i) => n !== i + 1);
  return at < 0 ? undefined : at + 1;
}

/** The hole with the lowest number (one at a volume's start is the worst) when every one of `choices`, the files the
 *  video can come from, has one. */
function holeInEvery(choices: NzbFile[][], files: NzbFile[]): NzbHole | undefined {
  const named = new Map<string, number>();
  for (const f of files) named.set(nameOf(f), (named.get(nameOf(f)) ?? 0) + 1);
  const holes = choices.map(choice => choice.flatMap(f => {
    const article = named.get(nameOf(f)) === 1 ? leftOut(f) : undefined;
    return article === undefined ? [] : [{ article, file: extractFilename(f.subject) }];
  }));
  if (holes.length === 0 || holes.some(h => h.length === 0)) return undefined;
  return holes.flat().reduce((a, b) => (b.article < a.article ? b : a));
}

/**
 * The hole in the NZB's plain video: in each of `choices` (the asked episode's files, or every video file). None beside
 * archives half the videos' size or more: the video can be in them.
 */
export function holeInVideo(choices: NzbFile[], videoFiles: NzbFile[], archiveFiles: NzbFile[], files: NzbFile[]): NzbHole | undefined {
  if (postedBytes(archiveFiles) * 2 >= postedBytes(videoFiles)) return undefined;
  return holeInEvery(choices.map(f => [f]), files);
}

/** A name that says its archive is RAR or 7z, and one of such a set's volumes (`.r00` and `.s00` go with a `.rar`). */
const RAR_OR_7Z = /\.(?:rar|7z|7z\.\d{3})$/;
const VOLUME = /\.(?:rar|[rs]\d{2,3}|7z|7z\.\d{3})$/;

/**
 * The hole in the volumes of the archive set the video is in: the set named for the asked episode (`episodePattern`),
 * then `episodeOnly` when the NZB has other sets, or else every set.
 */
export function holeInArchive(archiveFiles: NzbFile[], files: NzbFile[], episodePattern?: string): (NzbHole & { episodeOnly: boolean }) | undefined {
  const sets = archiveSets(archiveFiles);
  const wanted = episodePattern ? sets.filter(s => s.files.some(f => new RegExp(episodePattern, 'i').test(nameOf(f)))) : [];
  const choices = wanted.length > 0 ? wanted : sets;
  const hole = holeInEvery(choices.map(s => (!s.random && s.files.some(f => RAR_OR_7Z.test(nameOf(f))) ? s.files.filter(f => VOLUME.test(nameOf(f))) : [])), files);
  return hole && { ...hole, episodeOnly: choices.length < sets.length };
}

/**
 * NZB cleanup before AltMount receives it, plus the piece lists the Distributor needs.
 *
 * Pure and synchronous (no network, no clock): strips noise files, rewrites obfuscated
 * single-video subjects, renames SSEE episode packs via `episodeRename`, trims confirmed-missing
 * past-end segments (leaving unknown ones in `extras`), flags unpadded scrambled parts as dead,
 * computes a content-based `nameTag`, and lists the film's `pieces` and AltMount v0.4.0's
 * prepare `firstPieces`. Untouched parts of the NZB stay byte for byte.
 */

import { createHash } from 'node:crypto';
import { VIDEO_EXTENSIONS, extractFilename, videoFilesOf } from '../health/fileClassifier.js';
import { archivePartOf, archiveSets } from '../health/archiveGrouper.js';
import { altMountEpisodeNames, altMountReadsEpisode, whyAltMountCannotFindEpisode } from '../health/altmountPassRule.js';
import { xmlEscape, xmlUnescape } from '../archive/unscramble.js';
import { renameEpisodeFiles } from '../archive/episodeRename.js';

export interface CleanedNzb {
  nzb: string;
  nameTag: string;
  pieces: string[];
  extras: string[];
  firstPieces: string[];
  notes: string[];
  dead?: string;
}

export interface CleanNzbAbout {
  title: string;
  season?: number;
  episode?: number;
  pieceMissing?: (messageId: string) => boolean | undefined;
}

type FileRole = 'media' | 'volume' | 'par2' | 'nfo' | 'sample' | 'other';

interface ScannedFile {
  blockStart: number;
  blockEnd: number;
  bodyStart: number;
  bodyEnd: number;
  hasSkipBlocks: boolean;
  subjectStart: number;
  subjectEnd: number;
  subjectQuote: '"' | "'";
  rawSubject: string;
  subject: string;
  filename: string;
  msgIds: string[];
  segBytes: number[];
  segNumbers: number[];
  totalBytes: number;
  role: FileRole;
}

interface TextEdit {
  start: number;
  end: number;
  replacement: string;
}

const NOISE_EXTENSIONS = [
  '.nfo', '.sfv', '.srr', '.srs', '.nzb', '.txt',
  '.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp',
  '.srt', '.sub', '.idx',
];

const VIDEO_EXT_SET = new Set(VIDEO_EXTENSIONS);
const SAMPLE_RE = /(?:^|[._\-\s])sample(?:[._\-\s]|$)/i;
const ARCHIVE_RE = /\.(?:rar|r\d{2,3}|7z(?:\.\d{3})?|zip(?:\.\d{3})?|part\d+\.rar)$/i;
const SCRAMBLED_PART_RE = /^(.+)\.(\d{2,3})$/;
const UNPADDED_PART_RE = /^(.+)\.(\d{1,4})$/;
const UNPADDED_EXCLUDED_STEM = /\.(?:7z|zip|rar|tar)$/i;
const OLD_RAR_TAIL_RE = /^(.+)\.([s-z])(\d{2})$/;
const SIDE_ARCHIVE_RE = /(?:^|[ ._-])(?:subs?|vobsubs?|subtitles?|proof|sample)(?:\.(?:7z|zip|rar))?$/i;
const EXTENSIONLESS_SUBJ_RE = /^([^\s"\[]+?)\s+\[\d+\/\d+\]\s+"([^"]+)"(.*)$/;
const SUBJECT_YENC_COUNT_RE = /\byEnc\b[^()]*\((\d+)\/(\d+)\)/i;
const SUBJECT_TRAIL_COUNT_RE = /\((\d+)\/(\d+)\)\s*$/;

/** A video named "sample" that is at least half the size of the film (or median episode) is the title itself, not a clip. */
const SAMPLE_TITLE_RATIO = 0.5;
/** A small side archive (Subs.rar, Proof.rar) below this fraction of the main film is not part of the film's pieces. */
const SIDE_ARCHIVE_RATIO = 1 / 20;
/** A segment strictly shorter than this fraction of a uniform full-chunk prefix marks the real end of a yEnc file. */
const SHORT_END_RATIO = 0.85;
/** Full chunks before a short end segment stay within this band around the first segment's encoded size. */
const UNIFORM_MIN_RATIO = 0.85;
const UNIFORM_MAX_RATIO = 1.15;

export function cleanNzb(nzb: string, about: CleanNzbAbout): CleanedNzb {
  const files = scanNzbFiles(nzb);
  classifyAllFiles(files, about.title);

  const dead = findUnpaddedScrambledReason(files);
  if (dead) {
    return {
      nzb,
      nameTag: computeNameTag(files, null),
      pieces: [],
      extras: [],
      firstPieces: [],
      notes: [],
      dead,
    };
  }

  const notes: string[] = [];
  const edits: TextEdit[] = [];

  // 1. Strip noise <file> entries (.par2, .nfo/pictures/text, real samples) when at least one film file exists.
  const hasFilm = files.some(f => f.role === 'media' || f.role === 'volume');
  const keptFiles: ScannedFile[] = [];
  let removedPar2 = 0;
  let removedNfo = 0;
  let removedSample = 0;
  if (hasFilm) {
    for (const f of files) {
      if (f.role === 'par2' || f.role === 'nfo' || f.role === 'sample') {
        const [start, end] = expandOwnLine(nzb, f.blockStart, f.blockEnd);
        edits.push({ start, end, replacement: '' });
        if (f.role === 'par2') removedPar2++;
        else if (f.role === 'nfo') removedNfo++;
        else removedSample++;
      } else {
        keptFiles.push(f);
      }
    }
  } else {
    keptFiles.push(...files);
  }
  const removedTotal = removedPar2 + removedNfo + removedSample;
  if (removedTotal > 0) {
    const parts: string[] = [];
    if (removedPar2 > 0) parts.push(`${removedPar2} par2`);
    if (removedNfo > 0) parts.push(`${removedNfo} metadata/text`);
    if (removedSample > 0) parts.push(`${removedSample} sample`);
    notes.push(`Removed ${removedTotal} noise file${removedTotal === 1 ? '' : 's'} (${parts.join(', ')})`);
  }

  // 2. Rewrite obfuscated single-video subjects (`Release-AsRequested [1/1] "6WMC.mkv"`).
  // Track per-file subject replacements so a file that also trims past-end segments gets one combined edit.
  const pendingSubject = new Map<ScannedFile, string>();
  const filmFilesAll = keptFiles.filter(f => f.role === 'media' || f.role === 'volume');
  if (filmFilesAll.length === 1) {
    const only = filmFilesAll[0];
    const rewritten = rewriteExtensionlessSubjectText(only.subject);
    if (rewritten) {
      pendingSubject.set(only, rewritten.subject);
      only.subject = rewritten.subject;
      only.filename = rewritten.newName;
      notes.push(`Rewrote obfuscated subject filename to ${rewritten.newName}`);
    }
  }

  // 3. Determine whether loose video episode renaming (S0407 -> S04E07) is needed before selecting active episode.
  const { filmFiles, isLoosePack } = selectFilmFiles(keptFiles);
  let needLooseRename = false;
  let renamedNames: string[] | undefined;
  if (isLoosePack && about.season !== undefined && about.episode !== undefined) {
    const looseVideos = keptFiles.filter(f => f.role === 'media');
    const names = looseVideos.map(f => f.filename);
    if (whyAltMountCannotFindEpisode(names, about.season, about.episode)) {
      needLooseRename = true;
      renamedNames = altMountEpisodeNames(names, about.season, about.episode);
      for (let i = 0; i < looseVideos.length; i++) {
        looseVideos[i].filename = renamedNames[i];
      }
    }
  }

  // Re-select active film files now that any loose SSEE filenames are normalized.
  const activeFiles = orderActiveFiles(selectActiveFiles(keptFiles, filmFiles, about));

  // 4. Detect past-end extras on active film files; trim confirmed-missing ones, list kept unknown ones in `extras`.
  const keptExtras: string[] = [];
  let trimmedIds: Set<string> | null = null;
  const activePiecesByFile = new Map<ScannedFile, string[]>();
  let totalTrimmed = 0;

  for (const f of activeFiles) {
    const extraStart = findPastEndExtraStart(f);
    if (extraStart < 0) {
      activePiecesByFile.set(f, f.msgIds);
      continue;
    }

    const n = f.msgIds.length;
    const verdicts: Array<boolean | undefined> = [];
    for (let i = extraStart; i < n; i++) {
      verdicts.push(about.pieceMissing ? about.pieceMissing(f.msgIds[i]) : undefined);
    }

    // Only trim a contiguous confirmed-missing suffix from the end so we never punch a hole before a kept segment.
    let trimFrom = n;
    for (let i = n - 1; i >= extraStart; i--) {
      if (verdicts[i - extraStart] === true) {
        trimFrom = i;
      } else {
        break;
      }
    }

    const fileTrimmed = n - trimFrom;
    if (fileTrimmed > 0) {
      totalTrimmed += fileTrimmed;
      const toRemove = new Set<string>();
      trimmedIds ??= new Set<string>();
      for (let i = trimFrom; i < n; i++) {
        const mid = f.msgIds[i];
        toRemove.add(mid);
        trimmedIds.add(mid);
      }
      for (const span of findSegmentSpans(nzb, f.bodyStart, f.bodyEnd, f.hasSkipBlocks, toRemove)) {
        const [start, end] = expandOwnLine(nzb, span.start, span.end);
        edits.push({ start, end, replacement: '' });
      }
      const remaining = trimFrom;
      const baseSubject = pendingSubject.get(f) ?? f.subject;
      const updatedSubject = updateSubjectSegmentCount(baseSubject, remaining);
      if (updatedSubject !== baseSubject) {
        pendingSubject.set(f, updatedSubject);
        f.subject = updatedSubject;
      }
    }

    const realPieces: string[] = f.msgIds.slice(0, extraStart);
    for (let i = extraStart; i < trimFrom; i++) {
      const verdict = verdicts[i - extraStart];
      const mid = f.msgIds[i];
      if (verdict === false) {
        realPieces.push(mid);
      } else {
        keptExtras.push(mid);
      }
    }
    activePiecesByFile.set(f, realPieces);
  }

  if (totalTrimmed > 0) {
    notes.push(`Trimmed ${totalTrimmed} missing past-end segment${totalTrimmed === 1 ? '' : 's'}`);
  }

  // Commit per-file subject replacements cleanly.
  for (const [f, newSubject] of pendingSubject) {
    if (f.subjectStart >= 0 && f.subjectEnd >= f.subjectStart) {
      edits.push({
        start: f.subjectStart,
        end: f.subjectEnd,
        replacement: escapeAttr(newSubject, f.subjectQuote),
      });
    }
  }

  let outNzb = applyEdits(nzb, edits);

  // 5. Apply loose-pack SSEE -> SxxEyy episode rename via existing `renameEpisodeFiles` when needed.
  if (needLooseRename && about.season !== undefined && about.episode !== undefined) {
    const res = renameEpisodeFiles(outNzb, about.season, about.episode, about.title);
    if (res.renamed > 0) {
      outNzb = res.nzb;
      notes.push(`Renamed ${res.renamed} episode file${res.renamed === 1 ? '' : 's'} to SxxEyy`);
    } else if (renamedNames) {
      // Fallback when subjects used single quotes or multiple quoted tokens that `renameEpisodeFiles` skipped.
      const rescan = scanNzbFiles(outNzb);
      const looseVideos = rescan.filter(f => {
        const r = classifySingleFile(f.filename);
        return r === 'media' || r === 'sample';
      });
      const fallbackNames = altMountEpisodeNames(looseVideos.map(f => f.filename), about.season, about.episode);
      const fallbackEdits: TextEdit[] = [];
      for (let i = 0; i < looseVideos.length; i++) {
        if (fallbackNames[i] === looseVideos[i].filename) continue;
        const f = looseVideos[i];
        const nextSubj = f.subject.replace(f.filename, fallbackNames[i]);
        fallbackEdits.push({
          start: f.subjectStart,
          end: f.subjectEnd,
          replacement: escapeAttr(nextSubj, f.subjectQuote),
        });
      }
      if (fallbackEdits.length > 0) {
        outNzb = applyEdits(outNzb, fallbackEdits);
        notes.push(`Renamed ${fallbackEdits.length} episode file${fallbackEdits.length === 1 ? '' : 's'} to SxxEyy`);
      }
    }
  }

  // Build final piece list (pre-sized to avoid repeated array growth on large NZBs).
  let totalPieceCount = 0;
  for (const f of activeFiles) {
    totalPieceCount += activePiecesByFile.get(f)?.length ?? 0;
  }
  const pieces = new Array<string>(totalPieceCount);
  let pIdx = 0;
  for (const f of activeFiles) {
    const list = activePiecesByFile.get(f);
    if (list) {
      for (let i = 0; i < list.length; i++) pieces[pIdx++] = list[i];
    }
  }

  const firstPieces = computeFirstPieces(activeFiles, activePiecesByFile);
  const nameTag = computeNameTag(keptFiles, trimmedIds);

  return {
    nzb: outNzb,
    nameTag,
    pieces,
    extras: keptExtras,
    firstPieces,
    notes,
  };
}

/**
 * Single-pass NZB scanner that skips XML comments and CDATA, handles quoted `>` in attributes,
 * single or double quotes, self-closing `<file/>`, and one-line NZBs without regex backtracking.
 */
function scanNzbFiles(nzb: string): ScannedFile[] {
  const files: ScannedFile[] = [];
  const len = nzb.length;
  const hasComments = nzb.includes('<!--');
  const hasCdata = nzb.includes('<![CDATA[');
  const hasUpperSeg = nzb.includes('<S');
  let nextComment = hasComments ? nzb.indexOf('<!--') : -1;
  let nextCdata = hasCdata ? nzb.indexOf('<![CDATA[') : -1;
  let nextAmp = nzb.indexOf('&');
  let pos = 0;

  while (pos < len) {
    const lt = nzb.indexOf('<', pos);
    if (lt < 0) break;

    const c1 = nzb.charCodeAt(lt + 1);
    if (c1 === 33 /* ! */) {
      if (hasComments && nzb.startsWith('<!--', lt)) {
        const end = nzb.indexOf('-->', lt + 4);
        pos = end < 0 ? len : end + 3;
        continue;
      }
      if (hasCdata && nzb.startsWith('<![CDATA[', lt)) {
        const end = nzb.indexOf(']]>', lt + 9);
        pos = end < 0 ? len : end + 3;
        continue;
      }
      pos = lt + 2;
      continue;
    }

    if ((c1 === 102 /* f */ || c1 === 70 /* F */) && isTagName(nzb, lt + 1, 'file')) {
      const openEnd = findTagClose(nzb, lt + 5);
      if (openEnd < 0) break;

      const selfClosing = nzb.charCodeAt(openEnd - 1) === 47; /* / */
      const subjAttr = readAttribute(nzb, lt + 5, selfClosing ? openEnd - 1 : openEnd, 'subject');
      const rawSubject = subjAttr ? nzb.slice(subjAttr.valStart, subjAttr.valEnd) : '';
      const subject = rawSubject.includes('&') ? xmlUnescape(rawSubject) : rawSubject;
      const filename = extractSubjectFilename(subject);

      let blockEnd = openEnd + 1;
      let bodyStart = openEnd + 1;
      let bodyEnd = openEnd + 1;
      let bodyHasSkip = false;
      let msgIds: string[] = [];
      let segBytes: number[] = [];
      let segNumbers: number[] = [];
      let totalBytes = 0;

      if (!selfClosing) {
        if (nextComment >= 0 && nextComment < bodyStart) nextComment = nzb.indexOf('<!--', bodyStart);
        if (nextCdata >= 0 && nextCdata < bodyStart) nextCdata = nzb.indexOf('<![CDATA[', bodyStart);
        const closeTag = findClosingFileTag(nzb, bodyStart, nextComment, nextCdata);
        if (closeTag.start < 0) {
          pos = openEnd + 1;
          continue;
        }
        bodyEnd = closeTag.start;
        blockEnd = closeTag.end;
        bodyHasSkip =
          (nextComment >= 0 && nextComment < bodyEnd) ||
          (nextCdata >= 0 && nextCdata < bodyEnd);
        if (nextAmp >= 0 && nextAmp < bodyStart) nextAmp = nzb.indexOf('&', bodyStart);
        const bodyHasAmp = nextAmp >= 0 && nextAmp < bodyEnd;
        const scanned = scanSegments(nzb, bodyStart, bodyEnd, bodyHasSkip, bodyHasAmp, hasUpperSeg);
        msgIds = scanned.msgIds;
        segBytes = scanned.segBytes;
        segNumbers = scanned.segNumbers;
        totalBytes = scanned.totalBytes;
        if (bodyHasAmp) nextAmp = nzb.indexOf('&', blockEnd);
      }

      files.push({
        blockStart: lt,
        blockEnd,
        bodyStart,
        bodyEnd,
        hasSkipBlocks: bodyHasSkip,
        subjectStart: subjAttr ? subjAttr.valStart : -1,
        subjectEnd: subjAttr ? subjAttr.valEnd : -1,
        subjectQuote: subjAttr ? subjAttr.quote : '"',
        rawSubject,
        subject,
        filename,
        msgIds,
        segBytes,
        segNumbers,
        totalBytes,
        role: classifySingleFile(filename),
      });

      pos = blockEnd;
      continue;
    }

    pos = lt + 1;
  }

  return files;
}

function isTagName(xml: string, start: number, lowerName: string): boolean {
  const n = lowerName.length;
  if (start + n >= xml.length) return false;
  for (let i = 0; i < n; i++) {
    const ch = xml.charCodeAt(start + i);
    const lower = ch >= 65 && ch <= 90 ? ch + 32 : ch;
    if (lower !== lowerName.charCodeAt(i)) return false;
  }
  const next = xml.charCodeAt(start + n);
  return next === 32 || next === 9 || next === 10 || next === 13 || next === 62 /* > */ || next === 47 /* / */;
}

/** Find the closing `>` of an opening XML tag, ignoring `>` inside single- or double-quoted attributes. */
function findTagClose(xml: string, start: number): number {
  const len = xml.length;
  let quote = 0;
  for (let i = start; i < len; i++) {
    const ch = xml.charCodeAt(i);
    if (quote !== 0) {
      if (ch === quote) quote = 0;
    } else if (ch === 34 /* " */ || ch === 39 /* ' */) {
      quote = ch;
    } else if (ch === 62 /* > */) {
      return i;
    }
  }
  return -1;
}

function readAttribute(
  xml: string,
  start: number,
  end: number,
  lowerAttrName: string,
): { valStart: number; valEnd: number; quote: '"' | "'" } | null {
  const targetLen = lowerAttrName.length;
  let i = start;
  while (i < end) {
    while (i < end && isXmlSpace(xml.charCodeAt(i))) i++;
    if (i >= end) break;
    const nameStart = i;
    while (i < end) {
      const ch = xml.charCodeAt(i);
      if (isXmlSpace(ch) || ch === 61 /* = */ || ch === 62 || ch === 47) break;
      i++;
    }
    const nameLen = i - nameStart;
    let matches = nameLen === targetLen;
    if (matches) {
      for (let k = 0; k < targetLen; k++) {
        const ch = xml.charCodeAt(nameStart + k);
        const lower = ch >= 65 && ch <= 90 ? ch + 32 : ch;
        if (lower !== lowerAttrName.charCodeAt(k)) {
          matches = false;
          break;
        }
      }
    }

    while (i < end && isXmlSpace(xml.charCodeAt(i))) i++;
    if (i >= end || xml.charCodeAt(i) !== 61 /* = */) continue;
    i++;
    while (i < end && isXmlSpace(xml.charCodeAt(i))) i++;
    if (i >= end) break;
    const q = xml.charCodeAt(i);
    if (q !== 34 && q !== 39) continue;
    const valStart = i + 1;
    const valEnd = xml.indexOf(q === 34 ? '"' : "'", valStart);
    if (valEnd < 0 || valEnd > end) break;
    if (matches) {
      return { valStart, valEnd, quote: q === 34 ? '"' : "'" };
    }
    i = valEnd + 1;
  }
  return null;
}

function isXmlSpace(ch: number): boolean {
  return ch === 32 || ch === 9 || ch === 10 || ch === 13;
}

/** Find matching `</file>` tag starting from `bodyStart`, skipping XML comments and CDATA if present. */
function findClosingFileTag(
  xml: string,
  bodyStart: number,
  nextComment: number,
  nextCdata: number,
): { start: number; end: number } {
  const fastClose = xml.indexOf('</file>', bodyStart);
  if (fastClose >= 0) {
    if ((nextComment < 0 || nextComment > fastClose) && (nextCdata < 0 || nextCdata > fastClose)) {
      return { start: fastClose, end: fastClose + 7 };
    }
  }

  let pos = bodyStart;
  const len = xml.length;
  while (pos < len) {
    const lt = xml.indexOf('<', pos);
    if (lt < 0) break;
    const c1 = xml.charCodeAt(lt + 1);
    if (c1 === 33) {
      if (xml.startsWith('<!--', lt)) {
        const end = xml.indexOf('-->', lt + 4);
        pos = end < 0 ? len : end + 3;
        continue;
      }
      if (xml.startsWith('<![CDATA[', lt)) {
        const end = xml.indexOf(']]>', lt + 9);
        pos = end < 0 ? len : end + 3;
        continue;
      }
    } else if (c1 === 47 /* / */ && isTagName(xml, lt + 2, 'file')) {
      const gt = xml.indexOf('>', lt + 6);
      if (gt < 0) break;
      return { start: lt, end: gt + 1 };
    }
    pos = lt + 1;
  }
  return { start: -1, end: -1 };
}

/**
 * Single-pass scanner for `<segment bytes="..." number="...">id</segment>` into parallel primitive arrays.
 */
function scanSegments(
  nzb: string,
  bodyStart: number,
  bodyEnd: number,
  hasSkipBlocks: boolean,
  hasAmp: boolean,
  hasUpperSeg: boolean,
): { msgIds: string[]; segBytes: number[]; segNumbers: number[]; totalBytes: number } {
  const msgIds: string[] = [];
  const segBytes: number[] = [];
  const segNumbers: number[] = [];
  let totalBytes = 0;
  let prevNum = -Infinity;
  let outOfOrder = false;

  const fastTagSearch = !hasSkipBlocks && !hasUpperSeg;
  let pos = bodyStart;
  while (pos < bodyEnd) {
    let lt: number;
    if (fastTagSearch) {
      lt = nzb.indexOf('<segment', pos);
      if (lt < 0 || lt >= bodyEnd) break;
      const after = nzb.charCodeAt(lt + 8);
      if (!isXmlSpace(after) && after !== 62 && after !== 47) {
        pos = lt + 8;
        continue;
      }
    } else {
      lt = nzb.indexOf('<', pos);
      if (lt < 0 || lt >= bodyEnd) break;
      const c1 = nzb.charCodeAt(lt + 1);
      if (hasSkipBlocks && c1 === 33) {
        if (nzb.startsWith('<!--', lt)) {
          const end = nzb.indexOf('-->', lt + 4);
          pos = end < 0 ? bodyEnd : end + 3;
          continue;
        }
        if (nzb.startsWith('<![CDATA[', lt)) {
          const end = nzb.indexOf(']]>', lt + 9);
          pos = end < 0 ? bodyEnd : end + 3;
          continue;
        }
      }
      if ((c1 !== 115 && c1 !== 83) || !isTagName(nzb, lt + 1, 'segment')) {
        pos = lt + 1;
        continue;
      }
    }

    const parsed = parseSegmentOpenTag(nzb, lt + 8, bodyEnd);
    if (parsed.openEnd < 0) break;
    if (parsed.selfClosing) {
      pos = parsed.openEnd + 1;
      continue;
    }

    let closeStart = nzb.indexOf('</segment>', parsed.openEnd + 1);
    let closeEnd = closeStart + 10;
    if (closeStart < 0 || closeStart >= bodyEnd) {
      const found = findClosingSegmentTag(nzb, parsed.openEnd + 1, bodyEnd);
      if (found.start < 0) break;
      closeStart = found.start;
      closeEnd = found.end;
    }

    const messageId = extractMessageId(nzb, parsed.openEnd + 1, closeStart, hasAmp);
    if (messageId.length > 0) {
      if (parsed.number < prevNum) outOfOrder = true;
      prevNum = parsed.number;
      totalBytes += parsed.bytes;
      msgIds.push(messageId);
      segBytes.push(parsed.bytes);
      segNumbers.push(parsed.number);
    }
    pos = closeEnd;
  }

  if (outOfOrder) {
    const idx = Array.from({ length: msgIds.length }, (_, k) => k);
    idx.sort((a, b) => segNumbers[a] - segNumbers[b]);
    const sortedIds = new Array<string>(idx.length);
    const sortedBytes = new Array<number>(idx.length);
    const sortedNums = new Array<number>(idx.length);
    for (let k = 0; k < idx.length; k++) {
      const j = idx[k];
      sortedIds[k] = msgIds[j];
      sortedBytes[k] = segBytes[j];
      sortedNums[k] = segNumbers[j];
    }
    return { msgIds: sortedIds, segBytes: sortedBytes, segNumbers: sortedNums, totalBytes };
  }

  return { msgIds, segBytes, segNumbers, totalBytes };
}

/** Parse `<segment ...>` attributes (`bytes`, `number`) and locate its closing `>` in one pass. */
function parseSegmentOpenTag(
  xml: string,
  start: number,
  limit: number,
): { openEnd: number; selfClosing: boolean; bytes: number; number: number } {
  let bytes = 0;
  let number = 0;
  let i = start;
  while (i < limit) {
    const ch = xml.charCodeAt(i);
    if (ch === 62 /* > */) {
      return { openEnd: i, selfClosing: i > start && xml.charCodeAt(i - 1) === 47, bytes, number };
    }
    if (isXmlSpace(ch) || ch === 47) {
      i++;
      continue;
    }
    const nameStart = i;
    while (i < limit) {
      const nc = xml.charCodeAt(i);
      if (nc === 61 || isXmlSpace(nc) || nc === 62 || nc === 47) break;
      i++;
    }
    const nameLen = i - nameStart;
    while (i < limit && isXmlSpace(xml.charCodeAt(i))) i++;
    if (i >= limit || xml.charCodeAt(i) !== 61) continue;
    i++;
    while (i < limit && isXmlSpace(xml.charCodeAt(i))) i++;
    if (i >= limit) break;
    const q = xml.charCodeAt(i);
    if (q !== 34 && q !== 39) continue;
    const valStart = i + 1;
    const valEnd = xml.indexOf(q === 34 ? '"' : "'", valStart);
    if (valEnd < 0 || valEnd >= limit) break;
    if (nameLen === 5 && matchesLower(xml, nameStart, 'bytes')) {
      bytes = parseNonNegInt(xml, valStart, valEnd);
    } else if (nameLen === 6 && matchesLower(xml, nameStart, 'number')) {
      number = parseNonNegInt(xml, valStart, valEnd);
    }
    i = valEnd + 1;
  }
  return { openEnd: -1, selfClosing: false, bytes: 0, number: 0 };
}

function extractMessageId(nzb: string, start: number, end: number, checkEntities: boolean): string {
  let s = start;
  let e = end;
  while (s < e && isXmlSpace(nzb.charCodeAt(s))) s++;
  while (e > s && isXmlSpace(nzb.charCodeAt(e - 1))) e--;
  if (e <= s) return '';
  let id = nzb.slice(s, e);
  if (checkEntities && id.includes('&')) {
    id = xmlUnescape(id).trim();
  }
  if (id.length > 0) {
    const first = id.charCodeAt(0);
    const last = id.charCodeAt(id.length - 1);
    if (first === 60 /* < */ && last === 62 /* > */) {
      id = id.slice(1, -1);
    } else if (first === 60) {
      id = id.slice(1);
    } else if (last === 62) {
      id = id.slice(0, -1);
    }
  }
  return id;
}

/** Locate exact `<segment ...>...</segment>` ranges for a specific set of Message-IDs being trimmed from one file. */
function findSegmentSpans(
  nzb: string,
  bodyStart: number,
  bodyEnd: number,
  hasSkipBlocks: boolean,
  targetIds: Set<string>,
): Array<{ start: number; end: number }> {
  const spans: Array<{ start: number; end: number }> = [];
  let pos = bodyStart;
  while (pos < bodyEnd) {
    const lt = nzb.indexOf('<', pos);
    if (lt < 0 || lt >= bodyEnd) break;
    const c1 = nzb.charCodeAt(lt + 1);
    if (hasSkipBlocks && c1 === 33) {
      if (nzb.startsWith('<!--', lt)) {
        const end = nzb.indexOf('-->', lt + 4);
        pos = end < 0 ? bodyEnd : end + 3;
        continue;
      }
      if (nzb.startsWith('<![CDATA[', lt)) {
        const end = nzb.indexOf(']]>', lt + 9);
        pos = end < 0 ? bodyEnd : end + 3;
        continue;
      }
    }
    if ((c1 === 115 || c1 === 83) && isTagName(nzb, lt + 1, 'segment')) {
      const openEnd = findTagClose(nzb, lt + 8);
      if (openEnd < 0 || openEnd >= bodyEnd) break;
      if (nzb.charCodeAt(openEnd - 1) === 47) {
        pos = openEnd + 1;
        continue;
      }
      let closeStart = nzb.indexOf('</segment>', openEnd + 1);
      let closeEnd = closeStart + 10;
      if (closeStart < 0 || closeStart >= bodyEnd) {
        const found = findClosingSegmentTag(nzb, openEnd + 1, bodyEnd);
        if (found.start < 0) break;
        closeStart = found.start;
        closeEnd = found.end;
      }
      const id = extractMessageId(nzb, openEnd + 1, closeStart, true);
      if (targetIds.has(id)) {
        spans.push({ start: lt, end: closeEnd });
      }
      pos = closeEnd;
      continue;
    }
    pos = lt + 1;
  }
  return spans;
}

function findClosingSegmentTag(xml: string, start: number, limit: number): { start: number; end: number } {
  let pos = start;
  while (pos < limit) {
    const lt = xml.indexOf('<', pos);
    if (lt < 0 || lt >= limit) break;
    if (xml.charCodeAt(lt + 1) === 47 && isTagName(xml, lt + 2, 'segment')) {
      const gt = xml.indexOf('>', lt + 9);
      if (gt < 0 || gt >= limit) break;
      return { start: lt, end: gt + 1 };
    }
    pos = lt + 1;
  }
  return { start: -1, end: -1 };
}

function matchesLower(s: string, start: number, lower: string): boolean {
  for (let i = 0; i < lower.length; i++) {
    const ch = s.charCodeAt(start + i);
    const lc = ch >= 65 && ch <= 90 ? ch + 32 : ch;
    if (lc !== lower.charCodeAt(i)) return false;
  }
  return true;
}

function parseNonNegInt(s: string, start: number, end: number): number {
  let val = 0;
  for (let i = start; i < end; i++) {
    const d = s.charCodeAt(i) - 48;
    if (d < 0 || d > 9) return val;
    val = val * 10 + d;
  }
  return val;
}

/**
 * Extract the filename from a decoded NZB subject, extending `fileClassifier.extractFilename` for
 * multiple quoted tokens (`"Release" [1/5] - "film.mkv"`), nested brackets with empty quotes
 * (`[newz[NZB].nfo]-[4/13] - ""`), and unquoted subjects with `yEnc <size> (1/N)`.
 */
function extractSubjectFilename(subject: string): string {
  const quoted: string[] = [];
  for (const m of subject.matchAll(/"([^"]+)"/g)) {
    const t = m[1].trim();
    if (t) quoted.push(t);
  }
  if (quoted.length > 0) {
    for (let i = quoted.length - 1; i >= 0; i--) {
      if (classifySingleFile(quoted[i]) !== 'other') return quoted[i];
    }
    return quoted[0];
  }

  const bracketed: string[] = [];
  for (const m of subject.matchAll(/\[((?:[^[\]]|\[[^[\]]*\])+)\]-\[\d+\/\d+\]/g)) {
    bracketed.push(m[1].trim());
  }
  if (bracketed.length > 0) {
    const last = bracketed[bracketed.length - 1];
    if (classifySingleFile(last) !== 'other' || subject.includes('""')) {
      return last;
    }
  }

  const beforeYenc = subject.trim().replace(/\s+yEnc\b.*$/is, '').trim();
  const afterCounter = beforeYenc.replace(/^(?:[\[(]\d+\/\d+[\])]\s*(?:-\s+)?)+/, '').trim();
  const tagCounter = afterCounter.match(/^\[[^\]]+\]\s*-\s*\[\d+\/\d+\]\s*-\s*(.+)$/);
  if (tagCounter && tagCounter[1].trim()) {
    return tagCounter[1].trim();
  }
  return afterCounter || extractFilename(subject);
}

function hasVideoExt(filename: string): boolean {
  const dot = filename.lastIndexOf('.');
  if (dot < 0) return false;
  return VIDEO_EXT_SET.has(filename.slice(dot).toLowerCase());
}

function classifySingleFile(filename: string): FileRole {
  const lower = filename.toLowerCase();
  if (lower.endsWith('.par2') || lower.endsWith('.par')) return 'par2';
  if (NOISE_EXTENSIONS.some(ext => lower.endsWith(ext))) return 'nfo';
  if (hasVideoExt(filename)) {
    return SAMPLE_RE.test(filename) ? 'sample' : 'media';
  }
  if (ARCHIVE_RE.test(filename) || SCRAMBLED_PART_RE.test(filename)) {
    return 'volume';
  }
  return 'other';
}

/** Settle file roles using release-wide context (old RAR .s00+ after .r99, hidden-name films, and "Sample" titles). */
function classifyAllFiles(files: ScannedFile[], title: string): void {
  const lowerNames = new Set(files.map(f => f.filename.toLowerCase()));

  for (const f of files) {
    if (f.role === 'other') {
      const m = OLD_RAR_TAIL_RE.exec(f.filename.toLowerCase());
      if (m && lowerNames.has(`${m[1]}.r99`)) {
        f.role = 'volume';
      }
    }
  }

  let otherBytes = 0;
  let mediaBytes = 0;
  let volumeBytes = 0;
  for (const f of files) {
    if (f.role === 'other') otherBytes += f.totalBytes;
    else if (f.role === 'media') mediaBytes += f.totalBytes;
    else if (f.role === 'volume') volumeBytes += f.totalBytes;
  }

  if (otherBytes > mediaBytes + volumeBytes && mediaBytes + volumeBytes > 0) {
    for (const f of files) {
      if (f.role === 'other' && f.msgIds.length > 0) {
        f.role = 'media';
      }
    }
  }

  const videoCandidates = files.filter(f => f.role === 'media' || f.role === 'sample');
  if (videoCandidates.some(f => f.role === 'sample')) {
    const keptByClassifier = new Set(
      videoFilesOf(
        files.map(f => ({ file: f, subject: `"${f.filename}"`, segments: [{ bytes: f.totalBytes }] })),
        title,
      ).map(x => x.file),
    );
    const mediaSizes = files.filter(f => f.role === 'media').map(f => f.totalBytes).sort((a, b) => a - b);
    const medianMedia = mediaSizes.length > 0 ? mediaSizes[Math.floor(mediaSizes.length / 2)] : 0;
    const filmRef = Math.max(medianMedia, volumeBytes);
    for (const f of videoCandidates) {
      if (f.role === 'sample') {
        if (keptByClassifier.has(f) || (filmRef > 0 && f.totalBytes >= filmRef * SAMPLE_TITLE_RATIO)) {
          f.role = 'media';
        }
      }
    }
  }

  if (!files.some(f => f.role === 'media' || f.role === 'volume')) {
    const samples = files.filter(f => f.role === 'sample');
    if (samples.length > 0) {
      const largest = samples.reduce((a, b) => (b.totalBytes > a.totalBytes ? b : a));
      largest.role = 'media';
    }
  }

  if (!files.some(f => f.role === 'media' || f.role === 'volume')) {
    for (const f of files) {
      if (f.role === 'other' && f.msgIds.length > 0) {
        f.role = 'media';
      }
    }
  }
}

/**
 * Detect scrambled number-named part sets where any part is numbered with a single digit (.1 to .9).
 * Requires at least two parts sharing a stem (so a lone name ending in `.1` like `Film.DD5.1` is ignored),
 * and excludes split archive stems (`.7z`, `.zip`, `.rar`, `.tar`).
 */
function findUnpaddedScrambledReason(files: ScannedFile[]): string | undefined {
  const groups = new Map<string, string[]>();
  for (const f of files) {
    const m = UNPADDED_PART_RE.exec(f.filename);
    if (!m) continue;
    const stem = m[1];
    if (UNPADDED_EXCLUDED_STEM.test(stem)) continue;
    const key = stem.toLowerCase();
    const list = groups.get(key);
    if (list) list.push(m[2]);
    else groups.set(key, [m[2]]);
  }
  for (const nums of groups.values()) {
    if (nums.length >= 2 && nums.some(n => n.length === 1)) {
      return 'Scrambled archive parts numbered .1 to .9: volume order cannot be determined';
    }
  }
  return undefined;
}

/**
 * Rewrite an obfuscated single-video subject such as `Some.Release-AsRequested [1/1] "6WMC.mkv" yEnc (1/4)`
 * so its quoted filename becomes `"Some.Release-AsRequested.mkv"`.
 */
function rewriteExtensionlessSubjectText(subject: string): { subject: string; newName: string } | null {
  const m = EXTENSIONLESS_SUBJ_RE.exec(subject);
  if (!m) return null;
  const relPrefix = m[1];
  const quoted = m[2];
  const qLower = quoted.toLowerCase();
  const matchedExt = VIDEO_EXTENSIONS.find(ext => qLower.endsWith(ext));
  if (!matchedExt) return null;

  const relLower = relPrefix.toLowerCase();
  if (VIDEO_EXTENSIONS.some(ext => relLower.endsWith(ext))) return null;

  const qStem = quoted.slice(0, -matchedExt.length);
  if (qStem.length >= relPrefix.length || qLower.includes(relLower)) return null;

  const origExt = quoted.slice(-matchedExt.length);
  const newName = `${relPrefix}${origExt}`;
  const updated = subject.replace(`"${quoted}"`, `"${newName}"`);
  return { subject: updated, newName };
}

/**
 * Select the film's own files from the kept files (excluding small side archives like `Subs.rar` or `Proof.rar`),
 * and note whether the release is a pack of loose video files.
 */
function selectFilmFiles(keptFiles: ScannedFile[]): { filmFiles: ScannedFile[]; isLoosePack: boolean } {
  const media = keptFiles.filter(f => f.role === 'media');
  const volumes = keptFiles.filter(f => f.role === 'volume');

  let keptVolumes = volumes;
  if (volumes.length > 0) {
    // Pass a single summary segment per file so `archiveSets` computes byte totals in O(files).
    const wrapped = volumes.map(f => ({
      file: f,
      subject: `"${f.filename}"`,
      segments: [{ messageId: '', bytes: f.totalBytes, number: 1 }],
    }));
    const sets = archiveSets(wrapped);
    const inSets = new Set(sets.flatMap(s => s.files.map(w => (w as unknown as { file: ScannedFile }).file)));
    keptVolumes = volumes.filter(f => inSets.has(f));

    const sideVols = keptVolumes.filter(f => SIDE_ARCHIVE_RE.test(f.filename));
    const nonSideVols = keptVolumes.filter(f => !SIDE_ARCHIVE_RE.test(f.filename));
    if (sideVols.length > 0) {
      const otherBytes =
        media.reduce((s, f) => s + f.totalBytes, 0) +
        nonSideVols.reduce((s, f) => s + f.totalBytes, 0);
      const sideBytes = sideVols.reduce((s, f) => s + f.totalBytes, 0);
      if (otherBytes > 0 && sideBytes < otherBytes * SIDE_ARCHIVE_RATIO) {
        keptVolumes = nonSideVols;
      }
    }
  }

  const keptSet = new Set<ScannedFile>([...media, ...keptVolumes]);
  const filmFiles = keptFiles.filter(f => keptSet.has(f));
  const isLoosePack = media.length >= 2 && keptVolumes.length === 0;
  return { filmFiles, isLoosePack };
}

/**
 * Narrow loose video packs to the wanted episode's file when `season` and `episode` are specified;
 * whole-season archives keep all of their volumes.
 */
function selectActiveFiles(keptFiles: ScannedFile[], filmFiles: ScannedFile[], about: CleanNzbAbout): ScannedFile[] {
  const media = filmFiles.filter(f => f.role === 'media');
  const volumes = filmFiles.filter(f => f.role === 'volume');
  if (
    about.season !== undefined &&
    about.episode !== undefined &&
    media.length >= 2 &&
    volumes.length === 0
  ) {
    const wanted = media.filter(f => altMountReadsEpisode(f.filename, about.season!, about.episode!));
    if (wanted.length > 0) return wanted;
  }
  return filmFiles.length > 0 ? filmFiles : keptFiles.filter(f => f.msgIds.length > 0);
}

/** Order archive volumes in playback/part order using `archivePartOf`, preserving NZB order for loose videos and ties. */
function orderActiveFiles(activeFiles: ScannedFile[]): ScannedFile[] {
  if (activeFiles.length <= 1) return activeFiles;
  const hasVolumes = activeFiles.some(f => f.role === 'volume');
  if (!hasVolumes) return activeFiles;

  return activeFiles
    .map((file, idx) => ({ file, idx, order: volumeSortOrder(file.filename) }))
    .sort((a, b) => {
      if (a.order !== null && b.order !== null && a.order !== b.order) return a.order - b.order;
      return a.idx - b.idx;
    })
    .map(x => x.file);
}

function volumeSortOrder(filename: string): number | null {
  const lower = filename.toLowerCase();
  const part = archivePartOf(lower);
  if (part) return part.order;
  const tail = OLD_RAR_TAIL_RE.exec(lower);
  if (tail) {
    return (tail[2].charCodeAt(0) - 'r'.charCodeAt(0)) * 100 + parseInt(tail[3], 10) + 1;
  }
  return null;
}

/**
 * Find the index in `file.msgIds` (sorted by `number`) where trailing past-end extra segments begin, or -1.
 *
 * Two NZB-visible signals:
 * 1. Segments whose `number` exceeds the subject's declared segment count `(1/N)` (ignoring bogus `(1/1)` on >2 segments).
 * 2. Segments listed after a genuinely short final-piece segment (`bytes < 0.85 * chunkBytes`) that follows a uniform full-chunk prefix.
 */
function findPastEndExtraStart(file: ScannedFile): number {
  const segNumbers = file.segNumbers;
  const segBytes = file.segBytes;
  const len = segNumbers.length;
  if (len < 2) return -1;

  let start = -1;

  const declared = subjectSegmentCount(file.subject);
  if (declared !== null && !(declared === 1 && len > 2)) {
    for (let i = 0; i < len; i++) {
      if (segNumbers[i] > declared) {
        if (i > 0) start = i;
        break;
      }
    }
  }

  if (len >= 3) {
    const firstBytes = segBytes[0];
    if (firstBytes > 0) {
      const minUniform = firstBytes * UNIFORM_MIN_RATIO;
      const maxUniform = firstBytes * UNIFORM_MAX_RATIO;
      const shortLimit = firstBytes * SHORT_END_RATIO;
      for (let i = 1; i < len - 1; i++) {
        const b = segBytes[i];
        if (b > 0 && b < shortLimit) {
          const afterShort = i + 1;
          if (start < 0 || afterShort < start) start = afterShort;
          break;
        }
        if (b < minUniform || b > maxUniform) {
          break;
        }
      }
    }
  }

  return start;
}

function subjectSegmentCount(subject: string): number | null {
  const m = SUBJECT_YENC_COUNT_RE.exec(subject) ?? SUBJECT_TRAIL_COUNT_RE.exec(subject);
  if (!m) return null;
  const total = parseInt(m[2], 10);
  return Number.isFinite(total) && total > 0 ? total : null;
}

/** Update the subject's segment counter `(a/N)` (after `yEnc`, or at the end) to match `remaining` segments. */
function updateSubjectSegmentCount(subject: string, remaining: number): string {
  const yencMatch = SUBJECT_YENC_COUNT_RE.exec(subject);
  if (yencMatch) {
    const oldTotal = parseInt(yencMatch[2], 10);
    if (oldTotal === remaining) return subject;
    const replacement = yencMatch[0].replace(`(${yencMatch[1]}/${yencMatch[2]})`, `(${yencMatch[1]}/${remaining})`);
    return subject.slice(0, yencMatch.index) + replacement + subject.slice(yencMatch.index + yencMatch[0].length);
  }
  const trailMatch = SUBJECT_TRAIL_COUNT_RE.exec(subject);
  if (trailMatch) {
    const oldTotal = parseInt(trailMatch[2], 10);
    if (oldTotal === remaining) return subject;
    return subject.slice(0, trailMatch.index) + `(${trailMatch[1]}/${remaining})` + subject.slice(trailMatch.index + trailMatch[0].length);
  }
  return subject;
}

/**
 * Build `firstPieces`: the first piece of every volume or file of the film, plus what AltMount v0.4.0
 * reads besides to prepare it:
 * - RAR set: part 1's second piece and the last part's last piece
 * - Plain video: the second piece and the last piece
 * - 7z: part 1's second piece, and every other part's last piece (for a single `.7z`, its own last piece)
 */
function computeFirstPieces(
  activeFiles: ScannedFile[],
  piecesByFile: Map<ScannedFile, string[]>,
): string[] {
  const result: string[] = [];
  const seen = new Set<string>();
  const add = (id: string | undefined) => {
    if (id && !seen.has(id)) {
      seen.add(id);
      result.push(id);
    }
  };

  const nonEmpty = activeFiles.filter(f => (piecesByFile.get(f)?.length ?? 0) > 0);
  if (nonEmpty.length === 0) return result;

  const volumes = nonEmpty.filter(f => f.role === 'volume');
  const media = nonEmpty.filter(f => f.role !== 'volume');

  for (const f of media) {
    const ps = piecesByFile.get(f)!;
    add(ps[0]);
    add(ps[1]);
    add(ps[ps.length - 1]);
  }

  if (volumes.length > 0) {
    const groups = groupVolumesInOrder(volumes);
    for (const group of groups) {
      const is7z = group.every(f => isSevenZipName(f.filename));
      for (let i = 0; i < group.length; i++) {
        const ps = piecesByFile.get(group[i])!;
        add(ps[0]);
        if (i === 0) add(ps[1]);
        if (is7z) {
          if (group.length === 1 || i > 0) add(ps[ps.length - 1]);
        } else if (i === group.length - 1) {
          add(ps[ps.length - 1]);
        }
      }
    }
  }

  return result;
}

function isSevenZipName(filename: string): boolean {
  const lower = filename.toLowerCase();
  return lower.endsWith('.7z') || /\.7z\.\d{3}$/.test(lower);
}

function groupVolumesInOrder(volumes: ScannedFile[]): ScannedFile[][] {
  const bySet = new Map<string, ScannedFile[]>();
  for (const f of volumes) {
    const lower = f.filename.toLowerCase();
    const part = archivePartOf(lower);
    const tail = !part ? OLD_RAR_TAIL_RE.exec(lower) : null;
    const key = part ? part.set : tail ? tail[1] : lower;
    const list = bySet.get(key);
    if (list) list.push(f);
    else bySet.set(key, [f]);
  }
  return [...bySet.values()];
}

/**
 * Short order-independent content tag derived from every kept film piece in the NZB.
 * Uses a 128-bit commutative multiset accumulator (four 32-bit mixed FNV/Murmur lanes summed mod 2^32,
 * finalized with SHA-1) so 200k+ pieces hash in a few milliseconds without sorting or joining megabytes.
 */
function computeNameTag(keptFiles: ScannedFile[], trimmedIds: Set<string> | null): string {
  const sources = keptFiles.some(f => f.role === 'media' || f.role === 'volume')
    ? keptFiles.filter(f => f.role === 'media' || f.role === 'volume')
    : keptFiles;

  let acc0 = 0;
  let acc1 = 0;
  let acc2 = 0;
  let acc3 = 0;
  let count = 0;

  for (let fi = 0; fi < sources.length; fi++) {
    const ids = sources[fi].msgIds;
    for (let si = 0; si < ids.length; si++) {
      const id = ids[si];
      if (trimmedIds !== null && trimmedIds.has(id)) continue;
      count++;
      let h1 = 0x811c9dc5 | 0;
      let h2 = 0x9e3779b9 | 0;
      for (let c = 0; c < id.length; c++) {
        const ch = id.charCodeAt(c);
        h1 = Math.imul(h1 ^ ch, 0x01000193);
        h2 = Math.imul(h2 ^ (ch + c), 0x85ebca6b);
      }
      // Finalize avalanche per piece so distinct strings never cancel cleanly.
      h1 ^= h1 >>> 16;
      h1 = Math.imul(h1, 0x85ebca6b);
      h1 ^= h1 >>> 13;
      h2 ^= h2 >>> 15;
      h2 = Math.imul(h2, 0xc2b2ae35);
      h2 ^= h2 >>> 16;

      acc0 = (acc0 + h1) | 0;
      acc1 = (acc1 + h2) | 0;
      acc2 ^= h1;
      acc3 = (acc3 + Math.imul(h1 ^ 0x27d4eb2d, h2 | 1)) | 0;
    }
  }

  const buf = Buffer.allocUnsafe(20);
  buf.writeInt32LE(acc0, 0);
  buf.writeInt32LE(acc1, 4);
  buf.writeInt32LE(acc2, 8);
  buf.writeInt32LE(acc3, 12);
  buf.writeInt32LE(count, 16);
  return `kj-${createHash('sha1').update(buf).digest('hex').slice(0, 8)}`;
}

/**
 * If `[start, end]` is the only non-whitespace content on its line, expand to cover leading horizontal
 * whitespace and the trailing newline so deleting the block leaves no blank line. On a one-line NZB
 * (or when other tags sit on the same line), return `[start, end]` unchanged.
 */
function expandOwnLine(text: string, start: number, end: number): [number, number] {
  let lineStart = start;
  while (lineStart > 0) {
    const ch = text.charCodeAt(lineStart - 1);
    if (ch === 32 || ch === 9) lineStart--;
    else break;
  }
  const atLineStart = lineStart === 0 || text.charCodeAt(lineStart - 1) === 10 || text.charCodeAt(lineStart - 1) === 13;
  if (!atLineStart) return [start, end];

  let lineEnd = end;
  while (lineEnd < text.length) {
    const ch = text.charCodeAt(lineEnd);
    if (ch === 32 || ch === 9) lineEnd++;
    else break;
  }
  if (lineEnd < text.length) {
    if (text.charCodeAt(lineEnd) === 13 && text.charCodeAt(lineEnd + 1) === 10) {
      return [lineStart, lineEnd + 2];
    }
    if (text.charCodeAt(lineEnd) === 10) {
      return [lineStart, lineEnd + 1];
    }
  }
  return [start, end];
}

function escapeAttr(value: string, quote: '"' | "'"): string {
  if (quote === "'") {
    return value.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/'/g, '&apos;');
  }
  return xmlEscape(value);
}

/** Apply non-overlapping text edits in a single linear pass; returns the original string when empty. */
function applyEdits(text: string, edits: TextEdit[]): string {
  if (edits.length === 0) return text;
  edits.sort((a, b) => a.start - b.start);
  const chunks: string[] = [];
  let cursor = 0;
  for (const edit of edits) {
    if (edit.start < cursor) continue;
    if (edit.start > cursor) chunks.push(text.slice(cursor, edit.start));
    if (edit.replacement) chunks.push(edit.replacement);
    cursor = edit.end;
  }
  if (cursor < text.length) chunks.push(text.slice(cursor));
  return chunks.join('');
}

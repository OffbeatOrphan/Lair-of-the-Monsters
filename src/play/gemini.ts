/**
 * Gemini (GLOSSARY: Gemini; #658): a ready Source no worse than one above it in the list, which the Hunt plays without
 * waiting for the one above. The six things it goes by are all here, "for now" (owner, 2026-12-06: the Wayfinder on
 * sorting may change them), read with the sort's parsers and its HDR and audio order. A maybe is never a sure Source's
 * Gemini: the Walk sees to that (walk.ts, waitsFor).
 */

import { parseMetadata, visualTagFilterKey } from '../parsers/metadataParsers.js';
import { visualRank, audioRank } from '../addon/sort.js';
import type { RegenerationCandidate } from './types.js';

/** At least this part of the size of the one above. */
const GEMINI_SIZE = 0.75;

/** Kinds of picture, not steps of HDR, though the sort ranks them with it: only the same is as good. */
const OTHER_PICTURE = ['3D', 'AI'];

/** A season pack by its size per episode; unknown (a pack whose season's episodes nobody counted): no Gemini. */
const sizeOf = (c: RegenerationCandidate): number | undefined => (c.isSeasonPack ? c.episodeSize : c.size) || undefined;

function hdrAsGood(ready: string, above: string): boolean {
  if (ready === above) return true;
  return !OTHER_PICTURE.includes(ready) && !OTHER_PICTURE.includes(above) && visualRank(ready) <= visualRank(above);
}

export function isGemini(ready: RegenerationCandidate, above: RegenerationCandidate): boolean {
  const r = parseMetadata(ready.title), a = parseMetadata(above.title);
  const size = sizeOf(ready), sizeAbove = sizeOf(above);
  return r.resolution === a.resolution
    && r.source === a.source
    && hdrAsGood(visualTagFilterKey(r.visualTag), visualTagFilterKey(a.visualTag)) && audioRank(r.audioTag) <= audioRank(a.audioTag)
    && r.edition === a.edition
    // No foreign dub: no other language named (read as English), or the same as the one above. A `GERMAN.DL` or
    // `MULTi` name holds the original too, but often plays the dub first.
    && (r.language === 'English' || r.language === a.language)
    && size !== undefined && sizeAbove !== undefined && size >= GEMINI_SIZE * sizeAbove;
}

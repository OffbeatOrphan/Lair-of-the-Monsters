/**
 * Language helpers shared across indexer XML parsing, release merging, deduplication, and title lookups.
 */

import { isoLanguage } from '../biome/languageCode.js';

/** Split a single Newznab language/subs attribute value into trimmed non-empty entries. */
export function splitIndexerLanguages(value: string): string[] {
  return value.split(/[,;]/).map(part => part.trim()).filter(Boolean);
}

/**
 * Combine indexer-reported language lists (audio or subtitle), preserving first-seen order and
 * removing empty entries and case-insensitive duplicates. Returns undefined when empty.
 */
export function mergeLanguageLists(...lists: (readonly string[] | undefined)[]): string[] | undefined {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const list of lists) {
    if (!Array.isArray(list)) continue;
    for (const raw of list) {
      if (typeof raw !== 'string') continue;
      const value = raw.trim();
      if (!value) continue;
      const key = value.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(value);
    }
  }
  return out.length > 0 ? out : undefined;
}

/** What an indexer says of the languages in a release: the spoken ones and the subtitles', in its own words. */
export interface SaidLanguages { indexerLanguages?: string[]; indexerSubtitles?: string[] }

/** What was said of the languages of one release found more than once, both lists merged; a list nobody gave has no key. */
export function mergeSaidLanguages(...found: SaidLanguages[]): SaidLanguages {
  const indexerLanguages = mergeLanguageLists(...found.map(r => r.indexerLanguages));
  const indexerSubtitles = mergeLanguageLists(...found.map(r => r.indexerSubtitles));
  return { ...(indexerLanguages ? { indexerLanguages } : {}), ...(indexerSubtitles ? { indexerSubtitles } : {}) };
}

/**
 * A title's original language as TMDB ('en', 'cn') or TVDB ('eng', 'jpn') writes it, as the one code its copies'
 * languages are compared with (`isoLanguage`). Its place is left out, but for Latin American Spanish. Undefined when
 * absent, undetermined or unknown.
 */
export function normalizeOriginalLanguage(code: unknown): string | undefined {
  if (typeof code !== 'string') return undefined;
  const raw = code.trim().toLowerCase();
  if (raw === 'cn') return 'zh'; // TMDB's own code for Cantonese
  return isoLanguage(raw === 'es-419' ? raw : raw.split(/[-_]/)[0]);
}

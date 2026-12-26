/**
 * Language helpers shared across indexer XML parsing, release merging, deduplication, and title lookups.
 */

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

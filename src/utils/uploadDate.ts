/**
 * Upload date helpers shared across release merging, deduplication, list ordering, and late Sources.
 * A Release found on several indexers takes the oldest valid date across its Sources, so the order
 * never depends on which indexer answered first.
 */

/** Parse an indexer's pubDate string to epoch milliseconds; undefined when missing or unreadable. */
export function parsePostedAt(pubDate: string | undefined): number | undefined {
  if (typeof pubDate !== 'string' || !pubDate.trim()) return undefined;
  const ms = Date.parse(pubDate);
  return Number.isFinite(ms) ? ms : undefined;
}

/** The oldest valid epoch timestamp among the inputs; undefined when none is valid. */
export function oldestPostedAt(...times: (number | undefined)[]): number | undefined {
  let oldest: number | undefined;
  for (const t of times) {
    if (typeof t !== 'number' || !Number.isFinite(t)) continue;
    if (oldest === undefined || t < oldest) oldest = t;
  }
  return oldest;
}

/** The single upload date of a Release: the oldest valid date across its Sources (or its own pubDate/postedAt). */
export function releasePostedAt(r: {
  pubDate?: string;
  postedAt?: number;
  sources?: readonly { pubDate?: string; postedAt?: number }[];
}): number | undefined {
  const fromSources = r.sources?.length
    ? oldestPostedAt(...r.sources.map(s => (typeof s.postedAt === 'number' && Number.isFinite(s.postedAt) ? s.postedAt : parsePostedAt(s.pubDate))))
    : undefined;
  const own = typeof r.postedAt === 'number' && Number.isFinite(r.postedAt) ? r.postedAt : parsePostedAt(r.pubDate);
  return oldestPostedAt(fromSources, own);
}

/** Pick the pubDate string with the oldest valid date; undefined when neither is valid. */
export function oldestPubDate(a: string | undefined, b: string | undefined): string | undefined {
  const ta = parsePostedAt(a), tb = parsePostedAt(b);
  if (ta === undefined) return tb === undefined ? undefined : b;
  if (tb === undefined) return a;
  return ta <= tb ? a : b;
}

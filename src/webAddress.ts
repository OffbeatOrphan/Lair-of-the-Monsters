/**
 * The one check of a web address the app is told to fetch: it must be http or https. Every place that takes such an
 * address from the settings (or follows one an indexer hands over, or a redirect's next hop) asks here.
 */

/** The address as a URL when it is a web address (http or https), else null. */
export function webAddressOf(address: unknown): URL | null {
  if (typeof address !== 'string') return null;
  try {
    const u = new URL(address);
    return u.protocol === 'http:' || u.protocol === 'https:' ? u : null;
  } catch {
    return null;
  }
}

/** The address as a URL; throws, in words, when it is not a web address. */
export function requireWebAddress(address: string): URL {
  const u = webAddressOf(address);
  if (!u) throw new Error('The address must be a web address starting with http or https');
  return u;
}

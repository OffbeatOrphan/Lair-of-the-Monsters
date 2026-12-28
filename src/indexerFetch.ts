/**
 * Every request to an indexer: straight to it (never through a proxy, even one named in HTTP_PROXY: `proxy: false`), to
 * a web address only (http or https, the first address and every redirect), following at most MAX_REDIRECTS redirects,
 * and reading at most a set size (src/limits.ts). An NZB grab, a health check's NZB and the settings' test search use
 * fetchFromIndexer; the searches and the capabilities use axios with indexerAxiosOptions.
 *
 * Each request says whether its indexer is local (`local`: the owner added it at an address on this computer or the
 * home network, src/indexers/indexerPlace.ts). A request that does not say, or says it is not, is never followed to a
 * local address, at the first address or at a redirect: a host written as an IP address is checked as it is read, and a
 * name by the addresses it has as the connection is made (src/localAddress.ts). A local indexer goes wherever it says.
 */

import zlib from 'node:zlib';
import type { Readable } from 'node:stream';
import axios from 'axios';
import { BodyTooLargeError, limits } from './limits.js';
import { LocalAddressError, publicOnly, requirePublicHost } from './localAddress.js';
import { requireWebAddress } from './webAddress.js';

/** Redirects followed; the next one is not. */
export const MAX_REDIRECTS = 5;

const REDIRECT_STATUSES = new Set([301, 302, 303, 307, 308]);

export type IndexerFetchOptions = {
  headers?: Record<string, string>;
  method?: string;
  signal?: AbortSignal;
  /** Bytes read at most (after unpacking a compressed answer); past it the read throws BodyTooLargeError. */
  maxBytes?: number;
  /** The indexer is one the owner added at a local address: it may be followed to local addresses. */
  local?: boolean;
};

export type IndexerAnswer = {
  ok: boolean;
  status: number;
  statusText: string;
  text: () => Promise<string>;
  json: () => Promise<any>;
  headers: Map<string, string>;
};

/** The stream that unpacks an answer sent with this Content-Encoding; undefined when it is sent as it is. */
function unpackerFor(encoding: string): NodeJS.ReadWriteStream | undefined {
  if (encoding === 'gzip' || encoding === 'x-gzip') return zlib.createGunzip();
  if (encoding === 'deflate') return zlib.createInflate();
  if (encoding === 'br') return zlib.createBrotliDecompress();
  return undefined;
}

/** The body of an answer as text, read chunk by chunk and cut off at `maxBytes`. */
async function readTextUpTo(body: Readable, headers: Map<string, string>, maxBytes: number | undefined, signal?: AbortSignal): Promise<string> {
  // A declared length counts the bytes as sent, which for a compressed answer is fewer than are read: only an
  // uncompressed answer is refused by its declared length before reading.
  const encoding = (headers.get('content-encoding') ?? '').trim().toLowerCase();
  const declared = Number(headers.get('content-length'));
  if (maxBytes !== undefined && !encoding && headers.has('content-length') && Number.isFinite(declared) && declared > maxBytes) {
    body.destroy();
    throw new BodyTooLargeError(maxBytes);
  }
  const unpacker = unpackerFor(encoding);
  if (unpacker) body.once('error', err => (unpacker as unknown as Readable).destroy(err));
  const stream = unpacker ? body.pipe(unpacker) : body;
  const chunks: Uint8Array[] = [];
  let received = 0;
  try {
    for await (const chunk of stream as AsyncIterable<Uint8Array>) {
      received += chunk.length;
      if (maxBytes !== undefined && received > maxBytes) throw new BodyTooLargeError(maxBytes);
      chunks.push(chunk);
    }
  } catch (err) {
    body.destroy();
    if (!(err instanceof BodyTooLargeError) && signal?.aborted) throw signal.reason;
    throw err;
  }
  return Buffer.concat(chunks).toString('utf-8');
}

/** A request's failure as the callers know it: the stop's own reason, the refusal of a local address, or
 *  `fetch failed` with what went wrong on the way as its cause. */
function failureOf(err: unknown, signal?: AbortSignal): unknown {
  if (signal?.aborted) return signal.reason;
  const cause = (err as { cause?: unknown })?.cause ?? err;
  if (cause instanceof LocalAddressError) return cause;
  return new TypeError('fetch failed', { cause });
}

/**
 * A GET (or `method`) to an indexer, straight to it. A redirect past the MAX_REDIRECTS-th is not followed: its own
 * answer is returned, not ok. A stop (`signal`) rejects with the stop's reason. The body is read as soon as the answer
 * begins, up to `maxBytes`, whether or not it is asked for, so no connection is left waiting to be read.
 */
export async function fetchFromIndexer(url: string, options: IndexerFetchOptions = {}): Promise<IndexerAnswer> {
  const { maxBytes, headers, method, signal, local = false } = options;
  let current = requireWebAddress(url);
  for (let redirects = 0; ; redirects++) {
    if (!local) requirePublicHost(current);
    const res = await axios.request<Readable>({
      url: current.href,
      method: method ?? 'GET',
      headers: { Accept: '*/*', 'Accept-Encoding': 'gzip, deflate, br', ...headers },
      signal,
      responseType: 'stream',
      decompress: false,
      maxRedirects: 0,
      maxContentLength: -1,
      validateStatus: () => true,
      proxy: false,
      ...(local ? {} : publicOnly),
    }).catch((err: unknown) => { throw failureOf(err, signal); });
    const headersMap = new Map<string, string>();
    for (const [k, v] of Object.entries(res.headers)) headersMap.set(k.toLowerCase(), Array.isArray(v) ? v.join(', ') : String(v));
    const location = headersMap.get('location');
    const ok = res.status >= 200 && res.status < 300;
    if (REDIRECT_STATUSES.has(res.status) && location) {
      res.data.destroy();
      if (redirects >= MAX_REDIRECTS) {
        return { ok, status: res.status, statusText: res.statusText, text: async () => '', json: async () => ({}), headers: headersMap };
      }
      current = requireWebAddress(new URL(location, current).toString());
      console.log(`  ↪️  Redirect ${res.status} → ${current}`);
      continue;
    }
    const body = readTextUpTo(res.data, headersMap, maxBytes, signal);
    body.catch(() => {}); // told to whoever reads it
    return { ok, status: res.status, statusText: res.statusText, text: () => body, json: async () => JSON.parse(await body), headers: headersMap };
  }
}

/**
 * The options every axios request to an indexer carries: straight to it (`proxy: false` keeps HTTP_PROXY out), at
 * most MAX_REDIRECTS redirects, each to a web address, and at most `limits.indexerAnswerBytes` read. Unless the indexer
 * is `local`, no address on the way may be a local one. Throws, in words, when `url` is not a web address, or is a
 * local one that it may not be.
 */
export function indexerAxiosOptions(url: string, local = false) {
  const first = requireWebAddress(url);
  if (!local) requirePublicHost(first);
  return {
    proxy: false as const,
    maxRedirects: MAX_REDIRECTS,
    maxContentLength: limits.indexerAnswerBytes,
    beforeRedirect: (redirect: { protocol?: string; href?: string }) => {
      const to = requireWebAddress(redirect.href ?? `${redirect.protocol}//`);
      if (!local) requirePublicHost(to);
    },
    ...(local ? {} : publicOnly),
  };
}

/** An axios failure in words when one of these limits caused it (an answer past the size limit, a redirect past the
 *  redirect limit, or to an address that is not a web address or is a local one it may not be); undefined for any other. */
export function indexerLimitWords(error: { message?: string; code?: string; cause?: unknown }): string | undefined {
  if (/maxContentLength/.test(error?.message ?? '')) return `the indexer's answer is larger than the ${limits.indexerAnswerBytes}-byte limit`;
  if (error?.code === 'ERR_FR_TOO_MANY_REDIRECTS') return `the indexer sent more than ${MAX_REDIRECTS} redirects`;
  if (error?.code === 'ERR_FR_REDIRECTION_FAILURE') {
    return `the indexer's redirect was not followed: ${(error.cause as Error | undefined)?.message ?? error.message}`;
  }
  if (error?.code === 'ERR_LOCAL_ADDRESS' && error.message) return error.message;
  return undefined;
}

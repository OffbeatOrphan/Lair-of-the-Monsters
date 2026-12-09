/**
 * NZB Parser
 *
 * Downloads NZB files and parses their XML content.
 * Extracts file lists, segment information, and optional passwords
 * from NZB metadata, URL patterns, and query parameters.
 */

import { parseStringPromise } from 'xml2js';
import { proxyFetch, verifyProxyCircuit, ProxyCircuitAbortError } from '../proxy.js';
import type { NzbFile, NzbParseResult, NzbPassword } from './types.js';
import { cacheNzbContent, getCachedNzbContent } from './nzbContentCache.js';

/** Thrown when proxy IP changed between search and grab — grab must be skipped */
export class CircuitChangedError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'CircuitChangedError';
  }
}

/**
 * Download and parse an NZB file.
 * Extracts file list and optional password from NZB metadata.
 * `searchExitIp` is the proxy exit IP that was live when this candidate's
 * search ran. verifyProxyCircuit compares against it to detect search/grab
 * IP mismatch.
 */
export async function downloadAndParseNzb(nzbUrl: string, userAgent: string, indexerName?: string, searchExitIp?: string): Promise<NzbParseResult> {
  // Use cached NZB XML if available (populated by walkGrab or a prior health check)
  let nzbXml = getCachedNzbContent(nzbUrl);

  if (!nzbXml) {
    // Circuit verification: if the circuit changed since search, skip this
    // health check entirely rather than hitting the indexer with a mismatched IP.
    // Throws a tagged error so callers can distinguish it from real failures.
    try {
      await verifyProxyCircuit(nzbUrl, 'health-check', indexerName, searchExitIp);
    } catch (err) {
      if (err instanceof ProxyCircuitAbortError) {
        console.warn(`🔒 [health-check] Skipping health check: ${err.message} (${new URL(nzbUrl).hostname})`);
        throw new CircuitChangedError(err.message);
      }
      throw err;
    }
    const response = await proxyFetch(nzbUrl, {
      headers: { 'User-Agent': userAgent }
    }, indexerName);

    if (!response.ok) {
      throw new Error(`Failed to download NZB: ${response.status}`);
    }

    nzbXml = await response.text();
    // Cache raw NZB XML so other consumers can reuse it without re-downloading
    cacheNzbContent(nzbUrl, nzbXml);
  }
  const parsed = await parseStringPromise(nzbXml);

  // Extract password from NZB <head> metadata
  let password: NzbPassword | undefined;
  const ownPassword = nzbOwnPassword(parsed.nzb?.head?.[0]?.meta);
  if (ownPassword) {
    password = { value: ownPassword, from: 'nzb' };
    console.log(`  [health-check] NZB contains password metadata`);
  }

  // Check URL for password patterns: {{password}} or password=xxx
  if (!password) {
    const braceMatch = nzbUrl.match(/\{\{(.+?)\}\}/);
    if (braceMatch) {
      password = { value: braceMatch[1], from: 'url' };
      console.log(`  [health-check] NZB URL contains password pattern`);
    } else {
      try {
        const urlObj = new URL(nzbUrl);
        const urlPassword = urlObj.searchParams.get('password');
        if (urlPassword) {
          password = { value: urlPassword, from: 'url' };
          console.log(`  [health-check] NZB URL contains password parameter`);
        }
      } catch { /* ignore invalid URLs */ }
    }
  }

  const files: NzbFile[] = [];

  if (parsed.nzb?.file) {
    for (const file of parsed.nzb.file) {
      const subject = file.$.subject || '';
      const segments: Array<{ messageId: string; bytes: number; number: number }> = [];

      if (file.segments?.[0]?.segment) {
        for (const seg of file.segments[0].segment) {
          segments.push({
            messageId: seg._,
            bytes: parseInt(seg.$.bytes) || 0,
            number: parseInt(seg.$.number) || 0
          });
        }
      }

      // In segment-number order, whatever order the NZB lists them in: the archive header is the first segment.
      segments.sort((a, b) => a.number - b.number);
      files.push({ subject, segments });
    }
  }

  return { files, password };
}

/** What Go's strings.TrimSpace cuts off both ends (unicode.IsSpace is Unicode's White_Space): AltMount trims the
 *  NZB's password so. */
const SPACE_AT_ENDS = /^\p{White_Space}+|\p{White_Space}+$/gu;

/** The meta types AltMount v0.4.0 takes a password from, compared as Go's strings.EqualFold does (parser.go,
 *  extractNzbPassword). Of these letters only "s" folds to one outside ASCII (U+017F ſ); JavaScript lower-cases no
 *  other letter outside ASCII to one of them. */
const PASSWORD_TYPES = new Set(['password', 'pass', 'pwd', 'password_hash']);
const isPasswordType = (type: unknown) => typeof type === 'string' && PASSWORD_TYPES.has(type.replaceAll('ſ', 's').toLowerCase());

/**
 * The password of the NZB's own metadata, as AltMount v0.4.0 reads it (parser.go, extractNzbPassword): its NZB library
 * (javi11/nzbparser) keeps each meta by its type attribute, the last of a type winning; a password type's value has the
 * spaces around it cut off, and one empty after that is none.
 */
function nzbOwnPassword(headMeta: unknown): string | undefined {
  if (!Array.isArray(headMeta)) return undefined;
  let value: string | undefined;
  for (const meta of headMeta) {
    if (isPasswordType(meta.$?.type)) value = meta._ ?? '';
  }
  return value?.replace(SPACE_AT_ENDS, '') || undefined;
}

/**
 * The one User-Agent Codename Kaiju sends (#334): its own name and Version (src/version.ts) on every request it makes (indexers, NZB grabs,
 * AltMount, the rest). The env var KAIJUFLOW_USER_AGENT replaces it. There is no setting.
 */
import { KAIJUFLOW_VERSION } from './version.js';

/** Codename Kaiju's own User-Agent. */
export const DEFAULT_USER_AGENT = `Codename-Kaiju/${KAIJUFLOW_VERSION}`;

/** The User-Agent of every request Codename Kaiju makes, read afresh so the env override always applies. */
export function userAgent(): string {
  return process.env.KAIJUFLOW_USER_AGENT || DEFAULT_USER_AGENT;
}

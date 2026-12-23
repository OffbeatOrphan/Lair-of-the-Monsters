/**
 * What the Backend can do beyond the core prepare/probe/stream path. Callers
 * ask backendCapabilities() instead of assuming, so a capability is turned on
 * or off only in src/backends/.
 */

import { activeBackendId } from './types.js';

export interface BackendCapabilities {
  /** Can run the Play entry (play-time grab, parallel health checks, hand-off): the Play-time check's engine. */
  readonly playEntry: boolean;
  /** Serves media directly over a Unix domain socket (`/v1/stream/{fileId}`) rather than an HTTP WebDAV URL. */
  readonly socketStream?: boolean;
}

export const ALTMOUNT_CAPABILITIES: BackendCapabilities = { playEntry: true };
export const KAIJU_CAPABILITIES: BackendCapabilities = { playEntry: true, socketStream: true };

/** Capabilities of the active Backend. */
export function backendCapabilities(): BackendCapabilities {
  return activeBackendId() === 'kaiju' ? KAIJU_CAPABILITIES : ALTMOUNT_CAPABILITIES;
}

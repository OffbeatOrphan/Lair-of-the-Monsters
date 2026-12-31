/**
 * The line: a request to a saved indexer waits here for its turn, after the Cooldown let it by and before it is sent
 * (door.ts). It gives a turn at once for now.
 */
import type { RequestFor, RequestKind } from './door.js';

export interface TurnAsked {
  indexer: string;
  kind: RequestKind;
  for: RequestFor;
  /** How long the request may take once it is sent (ms). */
  timeoutMs: number;
  /** The caller no longer waits for the request. */
  stop?: AbortSignal;
}

/** In an object, so that a test can put another in its place. */
export const line = {
  /** Resolves when the request may be sent, with the `done` the door calls once when its answer was read or it failed. */
  async waitForTurn(_asked: TurnAsked): Promise<() => void> {
    return () => {};
  },
};

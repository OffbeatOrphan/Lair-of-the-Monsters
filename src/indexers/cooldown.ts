/**
 * The Cooldown: whether an indexer may be asked now, and what its answers say about that. The door (door.ts) asks
 * `mayAsk` before every request to a saved indexer and tells `answered` every answer to one. It lets everything
 * through for now.
 */
import type { RequestKind } from './door.js';
import type { IndexerReply } from './reply.js';

/** `why`, in words, is the failure the caller gets when the request may not go. */
export type MayAsk = { go: true } | { go: false; why: string };

/** In an object, so that a test can put another in its place. */
export const cooldown = {
  mayAsk(_indexer: string, _kind: RequestKind): MayAsk {
    return { go: true };
  },
  /** Every answer, good ones too. `sentAt`: when its request was sent (ms), as several can be under way at a refusal. */
  answered(_indexer: string, _kind: RequestKind, _reply: IndexerReply, _sentAt: number): void {},
};

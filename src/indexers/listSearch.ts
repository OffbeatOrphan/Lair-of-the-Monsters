/**
 * One list's search as its searchers share it (UsenetSearcher): its number, by which the newest list goes first in an
 * indexer's line; whether it was stopped, as nobody waits for it any more; and whether a request of it was never sent.
 * Such a list lacks an indexer for no fault of the indexer's, so it is shown and not kept.
 */
import { AsyncResource } from 'node:async_hooks';
import { line } from './line.js';

/** How many lists were searched for since the start. */
let lists = 0;

export class ListSearch {
  /** A request got no turn in an indexer's line in time, or was dropped as the list was stopped. */
  unasked = false;
  private dropped = false;

  /** `number`: the newest list has the highest; the later ask of its backups keeps the list's own. */
  constructor(private readonly stop?: AbortSignal, readonly number = ++lists) {}

  /**
   * What stops a request of this indexer. A stopped list drops only what may have to wait in a line; without Rate limits
   * its searches go on, and it is kept for the next opening. Once one was dropped it can't be kept, so nothing more is
   * asked for it.
   */
  stopFor(indexer: string): AbortSignal | undefined {
    return this.dropped || line.mayWait(indexer) ? this.stop : undefined;
  }

  /** Whether this request failed because the list was stopped; it is noted. */
  droppedBy(error: unknown): boolean {
    if (!this.stop?.aborted || error !== this.stop.reason) return false;
    this.dropped = this.unasked = true;
    return true;
  }

  /** The list was stopped and lacks what it did not ask for: nothing more is worth asking. */
  get over(): boolean { return this.dropped; }
}

/** The searches of some indexers that are still out, and which of them only wait for their turn in a line. */
export class StillOut {
  private out = 0;
  private inLine = 0;
  private onlyWaitsSince?: number;
  private onlyWaited = 0;
  private looks = false;
  private readonly tell?: () => void;

  /** `onlyLineLeft` is called when every search that was sent is answered and what is left only waits for its turn. */
  constructor(onlyLineLeft?: () => void) {
    this.tell = onlyLineLeft && AsyncResource.bind(onlyLineLeft);
  }

  /** Counts `work` as out until it settles; it says when it begins and ends to wait in a line. */
  async during<T>(work: (inLine: (waits: boolean) => void) => Promise<T>): Promise<T> {
    let waiting = false;
    const inLine = (waits: boolean) => {
      if (waits === waiting) return;
      waiting = waits;
      this.inLine += waits ? 1 : -1;
      this.changed();
    };
    this.out++;
    this.changed();
    try {
      return await work(inLine);
    } finally {
      inLine(false);
      this.out--;
      this.changed();
    }
  }

  /** How long (ms) something was out and all of it only waited in a line. */
  get waitedMs(): number {
    return this.onlyWaited + (this.onlyWaitsSince === undefined ? 0 : Date.now() - this.onlyWaitsSince);
  }

  private get onlyWaits(): boolean { return this.out > 0 && this.out === this.inLine; }

  private changed(): void {
    if (this.onlyWaits) this.onlyWaitsSince ??= Date.now();
    else {
      this.onlyWaited = this.waitedMs;
      this.onlyWaitsSince = undefined;
    }
    if (!this.tell || this.looks) return;
    this.looks = true;
    // Looked at once what follows an answer has run: it may ask the next page, or by another name.
    setImmediate(() => { this.looks = false; if (this.onlyWaits) this.tell!(); });
  }
}

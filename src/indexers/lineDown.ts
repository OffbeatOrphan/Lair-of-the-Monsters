/**
 * Whether the line is down, or one indexer alone (#1387). An NZB grab that got no answer says neither: during a short
 * drop every indexer fails the same way, and a Walk that crossed each one off would end seconds before the line is back.
 *
 * So the switched-on indexers are looked at: a bare connection to each, with nothing asked, which counts against no
 * allowance. One of them can be reached: the line is up, and the indexer that failed is itself at fault. None can: the
 * line is down, and the grab waits for it, for a while. The indexers at home and those on the internet are looked at
 * apart, as a line that drops takes only the second kind away.
 */

import net from 'node:net';
import { getIndexers } from '../config/index.js';
import { publicLookup, requirePublicHost } from '../localAddress.js';
import { indexerIsLocal } from './indexerPlace.js';

/** In an object, so that a test can shorten them. */
export const lineTimes = {
  /** The longest a dropped line is waited for, from when it was first seen down: a drop takes 15 to 30 s. */
  longestMs: 45_000,
  nextLookMs: 2_000,
  connectMs: 3_000,
};

/** A line not looked at for this long has a new outage when it is down, not the old one still. */
const SAME_OUTAGE_MS = 60_000;

/** Since when each line is down, and when that was last seen: one wait for all the grabs of an outage. */
const outages = new Map<'home' | 'internet', { since: number; seenAt: number }>();

/** Whether a connection to the address can be made now. An indexer on the internet is never followed to a local address. */
function canConnect(address: string, local: boolean): Promise<boolean> {
  return new Promise(resolve => {
    let socket: net.Socket | undefined;
    const say = (yes: boolean) => { clearTimeout(limit); socket?.destroy(); resolve(yes); };
    const limit = setTimeout(() => say(false), lineTimes.connectMs);
    try {
      const url = new URL(address);
      if (!local) requirePublicHost(url);
      const port = Number(url.port) || (url.protocol === 'https:' ? 443 : 80);
      socket = net.connect({ host: url.hostname.replace(/^\[|\]$/g, ''), port, ...(local ? {} : { lookup: publicLookup }) });
      socket.once('connect', () => say(true));
      socket.once('error', () => say(false));
    } catch {
      say(false);
    }
  });
}

/** `there`: a connection to the indexer can be made. `waited`: the line was down, and is back. */
export interface Reached { there: boolean; waited: boolean }

/**
 * Whether the indexer behind `link` (an NZB's address), which gave a grab no answer, can be reached. While no
 * switched-on indexer can be, it waits, until one can be, the line was down for the longest time, or `stop`.
 */
export async function reachIndexer(link: string, local: boolean, stop?: AbortSignal): Promise<Reached> {
  const line = local ? 'home' : 'internet';
  const switchedOn = getIndexers().filter(i => i.enabled);
  const places = await Promise.all(switchedOn.map(indexerIsLocal));
  const others = switchedOn.filter((_, i) => places[i] === local).map(i => i.url);
  for (let waited = false; ; waited = true) {
    const [there, ...rest] = await Promise.all([link, ...others].map(address => canConnect(address, local)));
    if (there || rest.includes(true)) {
      if (outages.delete(line) && waited) console.log('🌐 The line is back: the indexers can be reached again');
      return { there, waited };
    }
    const now = Date.now();
    let outage = outages.get(line);
    if (!outage || now - outage.seenAt > SAME_OUTAGE_MS) {
      outages.set(line, outage = { since: now, seenAt: now });
      console.warn('🌐 No switched-on indexer can be reached: the line seems down, its return is waited for');
    }
    outage.seenAt = now;
    if (stop?.aborted || now - outage.since + lineTimes.nextLookMs > lineTimes.longestMs) return { there: false, waited };
    await new Promise<void>(resolve => {
      const done = () => { clearTimeout(timer); stop?.removeEventListener('abort', done); resolve(); };
      const timer = setTimeout(done, lineTimes.nextLookMs);
      stop?.addEventListener('abort', done, { once: true });
    });
  }
}

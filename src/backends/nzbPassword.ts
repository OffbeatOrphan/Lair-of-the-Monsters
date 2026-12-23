/**
 * The password of an encrypted release, for the Yamata Reactor: from the NZB itself, the release's name or the NZB's
 * address, which the Reactor never sees. A line that repeats an address goes through `withoutPassword`.
 */

import { parseString } from 'xml2js';
import { keepOutOfLog } from '../utils/appLog.js';

/** The meta types a password is given as: those the Reactor reads itself (nzb.rs). */
const PASSWORD_TYPES = new Set(['password', 'pass', 'pwd', 'password_hash']);

/** The password in the NZB's own head; none when two differ, as which one is right is not known. */
function passwordInNzb(nzb: string): string | undefined {
  // Only the head is parsed: an NZB lists tens of thousands of articles after it.
  const start = nzb.search(/<head[\s>]/i);
  const end = start < 0 ? -1 : nzb.indexOf('</head>', start);
  if (end < 0) return undefined;
  let metas: unknown;
  parseString(nzb.slice(start, end + '</head>'.length), { async: false }, (err, parsed) => { if (!err) metas = parsed?.head?.meta; });
  if (!Array.isArray(metas)) return undefined;
  const words = metas
    .filter(m => PASSWORD_TYPES.has(String(m?.$?.type).toLowerCase()))
    .map(m => String(m._ ?? '').trim())
    .filter(Boolean);
  return new Set(words).size === 1 ? words[0] : undefined;
}

/** Where the first `{{…}}` stands in a name or an address, its braces maybe encoded, and what is in it as written. */
function braces(text: string): { start: number; end: number; inside: string } | undefined {
  const open = /(?:\{|%7B){2}/i.exec(text);
  if (!open) return undefined;
  const from = open.index + open[0].length;
  const close = /(?:\}|%7D){2}/i.exec(text.slice(from));
  if (!close) return undefined;
  return { start: open.index, end: from + close.index + close[0].length, inside: text.slice(from, from + close.index) };
}

/** Where an address's query begins. Some indexers begin it with `&`. */
const queryStart = (address: string): number => address.search(/[?&]/);

function passwordInBraces(address: string): string | undefined {
  const found = braces(address);
  if (!found) return undefined;
  const query = queryStart(address);
  const written = query >= 0 && query < found.start ? found.inside.replaceAll('+', ' ') : found.inside;
  try { return decodeURIComponent(written); } catch { return written; }
}

function passwordInQuery(address: string): string | undefined {
  const query = queryStart(address);
  return query < 0 ? undefined : new URLSearchParams(address.slice(query + 1).split('#')[0]).get('password') ?? undefined;
}

/** The password for a release: the NZB's own, else `{{…}}` in its name, else in the NZB's address, else the address's
 *  `password=`. An empty one is none. */
export function passwordOf(source: { nzbUrl: string; title: string }, nzb: string): string | undefined {
  return passwordInNzb(nzb) || braces(source.title)?.inside || passwordInBraces(source.nzbUrl) || passwordInQuery(source.nzbUrl) || undefined;
}

/** An address with its password taken out, as a line may carry it. */
export function withoutPassword(address: string): string {
  const found = braces(address);
  const shown = found ? `${address.slice(0, found.start)}{{***}}${address.slice(found.end)}` : address;
  return shown.replace(/([?&]password=)[^&#]*/gi, '$1***');
}

/** The passwords in braces of the names and addresses grabbed, with their braces: the word alone is often the release's
 *  own name, by which lines are read. */
const bracedPasswords = new Set<string>();
keepOutOfLog(() => ({ secrets: [...bracedPasswords] }));

/** Keep a `{{…}}` password out of the app's log from here on, wherever the release's name or its address is repeated: a
 *  redirect's line, a step line, the Reactor's own. */
export function hideBracedPasswords(source: { nzbUrl: string; title: string }): void {
  for (const text of [source.title, source.nzbUrl]) {
    const found = braces(text);
    if (!found?.inside) continue;
    bracedPasswords.add(text.slice(found.start, found.end));
    bracedPasswords.add(`{{${text === source.nzbUrl ? passwordInBraces(text) : found.inside}}}`);
  }
}

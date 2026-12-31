/**
 * What an indexer answered, as the Cooldown is told it, and the one log line an answer other than a success leaves:
 * the indexer, the kind of request, the status, how long it asks to be left alone, its protection's request number
 * and its own words. The words may repeat what was sent, so every key, password and login of the request is taken out here (one that is
 * not saved yet is unknown to the app's log), and its names are handed to the log to hide (src/utils/appLog.ts).
 */
import { parseNewznabErrorTag } from '../parsers/newznabError.js';
import { alone, formsOf, HIDDEN, named, urlSecrets } from '../utils/appLog.js';

/** How much of a body is looked at for what the indexer says. */
export const REPLY_START = 16 * 1024;
/** The most of an indexer's words a line shows. */
const WORDS_SHOWN = 200;

export interface IndexerReply {
  status: number;
  /** Names in lower case. */
  headers: Map<string, string>;
  /** The start of the body, at most REPLY_START. */
  body: string;
  /** A Newznab error, sent with any status. */
  error?: { code?: string; description?: string };
}

export const isSuccess = (status: number) => status >= 200 && status < 300;

export function replyOf(status: number, headers: Map<string, string>, whole: string): IndexerReply {
  const body = whole.slice(0, REPLY_START);
  const at = body.search(/<error(?=\s|\/|>)/i);
  // In a good answer an `<error` after the list, the capabilities or the NZB began is part of a text in it.
  const isError = at >= 0 && !(isSuccess(status) && /<(?:rss|caps|nzb)\b/i.test(body.slice(0, at)));
  const error = isError ? parseNewznabErrorTag(body) : null;
  return { status, headers, body, ...(error ? { error } : {}) };
}

/** A request's fields that say nothing of who asks or for what. */
const PLAIN_FIELDS = new Set(['t', 'extended', 'cat', 'limit', 'offset', 'season', 'ep', 'o']);
/** Those that name a title. */
const NAME_FIELDS = new Set(['q', 'imdbid', 'tmdbid', 'tvdbid', 'tvmazeid', 'rid', 'traktid']);
/** A path's piece this long can be a key: some indexers write it there. */
const KEY_IN_PATH = 16;

/** The request's own secrets out of `text`, and its names as the log may show them. */
function withoutWhatWasSent(text: string, url: string, params: Record<string, unknown>): string {
  // Some indexers begin the query with `&`.
  const at = url.search(/[?&]/);
  const address = at < 0 ? url : url.slice(0, at);
  const sent = [...new URLSearchParams(at < 0 ? '' : url.slice(at + 1)), ...Object.entries(params).map(([k, v]) => [k, String(v)])];
  const login = urlSecrets(address);
  const secrets = [...login.secrets, ...login.usernames, ...address.split('/').slice(3).filter(piece => piece.length >= KEY_IN_PATH)];
  let out = text;
  for (const [field, value] of sent) {
    if (NAME_FIELDS.has(field.toLowerCase())) {
      const shown = named(value);
      if (value.length >= 3 && shown !== value) out = out.replace(new RegExp(alone(value), 'giu'), () => shown);
    } else if (!PLAIN_FIELDS.has(field.toLowerCase())) secrets.push(value);
  }
  const forms = [...new Set(secrets.filter(s => s.length >= 3).flatMap(formsOf))].sort((a, b) => b.length - a.length);
  for (const form of forms) out = out.replace(new RegExp(alone(form), 'gu'), HIDDEN);
  return out;
}

export const unescapeXml = (s: string) => s.replace(/&quot;/g, '"').replace(/&(?:apos|#0?39);/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&amp;/g, '&');

/** What the indexer said in words: its error's text, a page's title, or an answer in plain text. */
export function wordsOf(reply: IndexerReply): string {
  if (reply.error) return reply.error.description ?? '';
  if (/^\s*</.test(reply.body)) return /<title>([^<]*)/i.exec(reply.body)?.[1] ?? '';
  return reply.body;
}

/** Logs an answer that is no success; a success leaves nothing. `indexer`: its name, none when it is not saved yet. */
export function logRefusal(reply: IndexerReply, asked: { indexer?: string; kind: string; url: string; params?: Record<string, unknown>; names?: string[] }): void {
  if (isSuccess(reply.status) && !reply.error) return;
  for (const name of asked.names ?? []) named(name);
  // Cut only once it is clean: half a key would not be known as one.
  const clean = (text: string, most: number) => withoutWhatWasSent(unescapeXml(text), asked.url, asked.params ?? {}).replace(/[\s\p{Cc}]+/gu, ' ').trim().slice(0, most);
  const header = (name: string) => {
    const value = reply.headers.get(name.toLowerCase());
    return value ? [`${name} ${clean(value, 64)}`] : [];
  };
  const words = clean(wordsOf(reply), WORDS_SHOWN);
  const said = [`status ${reply.status}`, ...header('Retry-After'), ...header('cf-ray'),
    ...(reply.error ? [`error ${reply.error.code ?? 'without a code'}`] : []), ...(words ? [`"${words}"`] : [])];
  const who = asked.indexer === undefined ? 'An indexer not saved yet' : String(asked.indexer).replace(/\s+/g, ' ');
  console.warn(`🚧 ${who} answered a ${asked.kind} request with ${said.join(', ')}`);
}

/**
 * KaijuFlow's side of an update (#578, spec #574, ADR 0017). Update now leaves one line in `update-request`, in
 * KaijuFlow's settings folder; the Kaiju Version Helper, outside Docker, does the work and tells how it goes in
 * `update-result.json`:
 *
 *   { "state": "updating" | "going back" | "updated" | "went back" | "nothing changed", "from": "0.1.1", "to": "0.1.2",
 *     "failed": "<plain words>", "again": true or false, "clickedAt": <the request file's time>, "at": <when told> }
 *
 * The result is data from outside KaijuFlow: one of another form counts as none, and its words are only shown as text.
 * KaijuFlow keeps the click in `update-click.json`, its own file, as an update restarts it. A result is the click's when
 * it names the request file's time.
 */

import fs from 'node:fs';
import path from 'node:path';
import { isVersion, readJson } from './newestVersion.js';

const REQUEST_FILE = 'update-request';
const RESULT_FILE = 'update-result.json';
const CLICK_FILE = 'update-click.json';
const LOOK_MS = 5000;
/** The result names a request's time in whole seconds. */
const SAME_MS = 2000;

const FINAL = ['updated', 'went back', 'nothing changed'];
const STATES = ['updating', 'going back', ...FINAL];

interface Result {
  state: string;
  from: string | null;
  to: string;
  failed: string;
  again: boolean;
  clickedAt: number;
  at: string;
}

interface Click {
  to: string;
  /** Not ended yet. */
  open: boolean;
  /** The request file's time. */
  asked: number;
}

/** The page's word on an update: under way, or how it ended and not put away yet. */
export interface UpdateView {
  phase: 'working' | 'done';
  ok?: boolean;
  words: string;
  /** What failed, in the helper's words. */
  failed?: string;
}

/** How the last update went, for the Account page. */
export interface LastUpdate {
  at: string;
  ok: boolean;
  words: string;
  failed: string;
}

export class Updating {
  private click: Click | null;
  /** The result last put away with Close. */
  private seen: unknown;

  constructor(private readonly configDir: string) {
    const kept = readJson(this.file(CLICK_FILE));
    const c = kept.click as Click | undefined;
    this.click = c && isVersion(c.to) && Number.isFinite(c.asked) ? c : null;
    this.seen = kept.seen;
  }

  start(): void {
    setInterval(() => this.look(), LOOK_MS).unref();
  }

  /** Leaves the request to update; throws when the settings folder cannot be written. */
  updateTo(version: string): void {
    this.ask(`update to ${version}`, { to: version, open: true });
  }

  /** An update is under way: no other is started. */
  underWay(): boolean {
    return this.view()?.phase === 'working';
  }

  view(): UpdateView | null {
    this.look();
    const r = this.result();
    if (this.click?.open) return this.working(this.click.to);
    if (!r) return null;
    if (!FINAL.includes(r.state)) return this.working(r.to);
    return this.seen === key(r) ? null : { phase: 'done', ...ended(r) };
  }

  last(): LastUpdate | null {
    const r = this.result();
    return r && FINAL.includes(r.state) ? { at: r.at, ...ended(r) } : null;
  }

  /** Close: the result is not shown again on every page. */
  close(): void {
    const r = this.result();
    if (this.underWay() || !r) return;
    this.keep(this.click, key(r));
  }

  private working(to: string): UpdateView {
    return { phase: 'working', words: `Updating to ${to}: KaijuFlow will be back in about a minute.` };
  }

  /** The click ends with the result that answers it. */
  private look(): void {
    const c = this.click;
    const r = this.result();
    if (!c?.open || !r || !FINAL.includes(r.state) || Math.abs(r.clickedAt - c.asked) >= SAME_MS) return;
    this.click = { ...c, open: false };
    try {
      this.keep(this.click, this.seen);
    } catch (e) {
      console.warn(`⚠️  Could not write ${CLICK_FILE}: ${(e as Error).message}`);
    }
  }

  /** Writes the request whole or not at all. The click is kept first, with the request file's time. */
  private ask(words: string, click: Omit<Click, 'asked'>): void {
    const part = this.file(`.${REQUEST_FILE}.part`);
    fs.writeFileSync(part, words + '\n');
    const before = this.click;
    this.keep({ ...click, asked: fs.statSync(part).mtimeMs }, this.seen);
    try {
      fs.renameSync(part, this.file(REQUEST_FILE));
    } catch (e) {
      this.keep(before, this.seen);
      throw e;
    }
  }

  private keep(click: Click | null, seen: unknown): void {
    const part = this.file(`.${CLICK_FILE}.part`);
    fs.writeFileSync(part, JSON.stringify({ click, seen }) + '\n');
    fs.renameSync(part, this.file(CLICK_FILE));
    this.click = click;
    this.seen = seen;
  }

  private file(name: string): string {
    return path.join(this.configDir, name);
  }

  private result(): Result | null {
    const { state, from, to, failed, again, clickedAt, at } = readJson(this.file(RESULT_FILE));
    const clicked = typeof clickedAt === 'string' ? Date.parse(clickedAt) : NaN;
    if (typeof state !== 'string' || !STATES.includes(state) || !isVersion(to) || Number.isNaN(clicked)) return null;
    return { state, from: isVersion(from) ? from : null, to, failed: typeof failed === 'string' ? failed.slice(0, 1000) : '',
      again: again === true, clickedAt: clicked, at: typeof at === 'string' ? at : '' };
  }
}

/** One ending, also when the helper writes it twice. */
const key = (r: Result) => [r.clickedAt, r.again, r.from, r.to, r.state].join(' ');

function ended(r: Result): { ok: boolean; words: string; failed: string } {
  if (r.state === 'updated') return { ok: true, words: `KaijuFlow was updated to ${r.to}. Your settings are kept.`, failed: '' };
  const words = r.state === 'went back'
    ? `The update to ${r.to} didn't work, so KaijuFlow went back${r.from ? ` to ${r.from}` : ''}. Your settings are kept.`
    : `The update to ${r.to} didn't work. Nothing was changed.`;
  return { ok: false, words, failed: r.failed };
}

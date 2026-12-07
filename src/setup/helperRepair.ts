/**
 * KaijuFlow repairs the Kaiju Version Helper (#704, spec #574, ADR 0017), with no button. The helper renews
 * `helper-alive` in KaijuFlow's settings folder every minute; only the file's time counts. KaijuFlow looks once a
 * minute, and after DEAD_LOOKS looks with the same time (so only while KaijuFlow ran and the laptop was awake) it
 * fetches the newest Version's helper and leaves it in `new-helper/`. The rescue program on the laptop checks the
 * owner's signature and swaps it in (installer/rescue.py); nothing here is trusted by it. At most one helper is left a
 * day; a fetch that failed is tried again after an hour. When the helper still does not answer, the settings pages
 * show one line to paste in a terminal. Without `helper-alive` (development, the test copies, 0.1.0) nothing happens.
 *
 * Which Version: the published Release with the highest number, never older than the one that runs. A Version takes
 * Versions no longer marked a pre-release; a Test Version takes any. A Release without a signature is passed over.
 */

import fs from 'node:fs';
import path from 'node:path';

const ALIVE_FILE = 'helper-alive';
const NEWEST_FILE = 'newest-version.json';
const NEW_HELPER = 'new-helper';
/** When a helper was last fetched, or tried to be: { at, left, tag? }. */
const STATE_FILE = 'helper-repair.json';
const LOOK_MS = 60_000;
const DEAD_LOOKS = 10;
const HOUR_MS = 3_600_000;

const RELEASES_LIST = 'https://api.github.com/repos/ReyesPascal/KaijuFlow/releases';
/** The helper's three files, with the most bytes each may have (as installer/rescue.py's LIMITS). */
const FILES = { 'kaijuflow.py': 5 << 20, 'kaijuflow-version.json': 64 << 10, 'kaijuflow-version.json.sig': 4 << 10 };
const LIST_BYTES = 10 << 20;

const words = (err: unknown) => (err instanceof Error ? err.message : String(err));

/** A Version's number as parts to compare by, a Test Version before its Version; null for anything else. */
function numberParts(n: string): number[] | null {
  const m = /^(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:-test\.(\d{1,6}))?$/.exec(n);
  return m && [Number(m[1]), Number(m[2]), Number(m[3]), m[4] === undefined ? Infinity : Number(m[4])];
}

function compareParts(a: number[], b: number[]): number {
  const i = a.findIndex((x, k) => x !== b[k]);
  return i < 0 ? 0 : a[i] > b[i] ? 1 : -1;
}

/** A small JSON object in the settings folder, as data from outside; {} for anything else. */
function readJson(file: string): Record<string, unknown> {
  try {
    const st = fs.lstatSync(file);
    const raw: unknown = st.isFile() && st.size <= 1 << 20 ? JSON.parse(fs.readFileSync(file, 'utf8')) : null;
    return raw && typeof raw === 'object' && !Array.isArray(raw) ? raw as Record<string, unknown> : {};
  } catch {
    return {};
  }
}

async function download(url: string, most: number): Promise<Buffer> {
  const r = await fetch(url, { signal: AbortSignal.timeout(60_000) });
  if (!r.ok || !r.body) throw new Error(`${url} answered ${r.status}`);
  const parts: Uint8Array[] = [];
  let size = 0;
  for await (const part of r.body) {
    size += part.length;
    if (size > most) throw new Error(`${url} is too big`);
    parts.push(part);
  }
  return Buffer.concat(parts);
}

export class HelperRepair {
  private lastAlive: number | null = null;
  private quietLooks = 0;
  private looksSinceTry = Infinity;
  private looking = false;
  private broken = false;
  /** STATE_FILE's content, kept here too: a settings folder that cannot be written never makes the fetches more. */
  private tried: Record<string, unknown>;

  constructor(private readonly configDir: string, private readonly version: string) {
    this.tried = readJson(this.file(STATE_FILE));
  }

  start(): void {
    const look = () => { void this.look().catch(err => console.warn(`⚠️  The helper's repair: ${words(err)}`)); };
    look();
    setInterval(look, LOOK_MS).unref();
  }

  /** The line to paste in a terminal, once a fetched helper did not help; null while nothing is wrong. */
  line(): string | null {
    return this.broken ? this.repairLine() : null;
  }

  /** The newest Version's program with `repair <tag>`. Built only from a checked tag and repo name: it runs with sudo. */
  repairLine(): string {
    const { tag } = this.tried;
    const known = typeof tag === 'string' && tag.startsWith('v') && numberParts(tag.slice(1)) ? tag : `v${this.version}`;
    const repo = /^https:\/\/api\.github\.com\/repos\/([A-Za-z0-9-]+\/[A-Za-z0-9_.-]+)\/releases$/.exec(this.place())?.[1] ?? 'ReyesPascal/KaijuFlow';
    const url = `https://github.com/${repo}/releases/download/${known}/kaijuflow.py`;
    return `python3 -c "import urllib.request; urllib.request.urlretrieve('${url}', 'kaijuflow.py')" && sudo python3 -I kaijuflow.py repair ${known}`;
  }

  /** Fetches the newest Version's helper and leaves it for the rescue program; returns its tag. */
  async fetchFreshHelper(): Promise<string> {
    const { tag, urls } = await this.newest();
    const part = this.file(`.${NEW_HELPER}.part`);
    fs.rmSync(part, { recursive: true, force: true });
    try {
      fs.mkdirSync(part);
      for (const [name, most] of Object.entries(FILES)) fs.writeFileSync(path.join(part, name), await download(urls[name], most));
      fs.rmSync(this.file(NEW_HELPER), { recursive: true, force: true });
      fs.renameSync(part, this.file(NEW_HELPER));
    } finally {
      fs.rmSync(part, { recursive: true, force: true });
    }
    return tag;
  }

  private file(name: string): string {
    return path.join(this.configDir, name);
  }

  /** Where the Releases list is, as the helper last wrote it. */
  private place(): string {
    const { place } = readJson(this.file(NEWEST_FILE));
    return typeof place === 'string' && /^https?:\/\//.test(place) ? place : RELEASES_LIST;
  }

  private async look(): Promise<void> {
    if (this.looking) return; // a fetch is still under way
    let alive: number;
    try {
      alive = fs.lstatSync(this.file(ALIVE_FILE)).mtimeMs;
    } catch {
      this.broken = false;
      return;
    }
    this.looksSinceTry++;
    if (alive !== this.lastAlive) {
      this.lastAlive = alive;
      this.quietLooks = 0;
      this.broken = false;
      return;
    }
    if (++this.quietLooks < DEAD_LOOKS) return;
    const age = Date.now() - Number(this.tried.at);
    if (age >= 0 && age < (this.tried.left === true ? 24 : 1) * HOUR_MS) {
      if (this.looksSinceTry >= DEAD_LOOKS) this.broken = true;
      return;
    }
    this.looking = true;
    this.looksSinceTry = 0;
    this.tried = { ...this.tried, at: Date.now(), left: false };
    try {
      const tag = await this.fetchFreshHelper();
      this.tried = { ...this.tried, left: true, tag };
      console.log(`🛟 The Kaiju Version Helper does not answer: left ${tag}'s for the rescue program`);
    } catch (err) {
      console.warn(`⚠️  The Kaiju Version Helper does not answer, and a fresh one could not be fetched: ${words(err)}`);
    } finally {
      this.looking = false;
    }
    fs.writeFileSync(this.file(STATE_FILE), JSON.stringify(this.tried) + '\n');
  }

  private async newest(): Promise<{ tag: string; urls: Record<string, string> }> {
    const list: unknown = JSON.parse((await download(this.place(), LIST_BYTES)).toString('utf8'));
    const own = numberParts(this.version);
    if (!Array.isArray(list) || !own) throw new Error('the Releases list could not be read');
    const test = this.version.includes('-test.');
    let best: { tag: string; parts: number[]; urls: Record<string, string> } | null = null;
    for (const r of list) {
      const tag: unknown = r?.tag_name;
      const parts = typeof tag === 'string' && tag.startsWith('v') ? numberParts(tag.slice(1)) : null;
      if (!parts || r.draft || (!test && (r.prerelease || parts[3] !== Infinity)) || compareParts(parts, own) < 0) continue;
      const assets: { name?: unknown; browser_download_url?: unknown }[] = Array.isArray(r.assets) ? r.assets : [];
      const urls = Object.fromEntries(assets.filter(a => a && Object.hasOwn(FILES, String(a.name))).map(a => [a.name, String(a.browser_download_url)]));
      if (Object.keys(urls).length < Object.keys(FILES).length) continue;
      if (!best || compareParts(parts, best.parts) > 0) best = { tag: tag as string, parts, urls };
    }
    if (!best) throw new Error('no signed Version in the Releases list is as new as this one');
    return best;
  }
}

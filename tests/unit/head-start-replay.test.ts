// The replay of a recorded Head start (#1035, tools/brain/headstart/replay.ts). Two parts:
// - The replay of today's rule picks the copy the app's own hunt picks: each case is hunted by the app
//   (playEntryFromCandidates) over loopback stand-ins (an indexer, a news server, AltMount) that answer after the
//   recorded times, then replayed.
// - The rules, the copies the recording does not hold, and what the rules learn, on made-up recordings.
// Run: node --import tsx --test tests/unit/head-start-replay.test.ts
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { config, configData } from '../../src/config/index.ts';
import { playEntryFromCandidates, getSessionHunt } from '../../src/play/playEntry.ts';
import { makePlayContext } from '../../src/play/playContext.ts';
import { recentNzbDownloadMs } from '../../src/statsTracker.ts';
import type { RegenerationCandidate } from '../../src/play/types.ts';
import { createFakeAltmount, LOGIN } from '../integration/parity/fake-altmount.mjs';
import { useFakeNews } from '../integration/parity/fake-nntp.mjs';
import { captureLogs } from './capture-logs.ts';
import { replayTitle, type RecordedCopy, type TitleLine } from '../../tools/brain/headstart/replay.ts';

// ── A made-up recording ───────────────────────────────────────────────

/** One copy of a case: its release name, its NZB's time (and fault), its check's time and verdict. */
interface Copy {
  release: string;
  grab?: number; fault?: 'gone' | 'bad' | 'slow';
  check?: number; verdict?: 'healthy' | 'blocked'; hole?: boolean;
  clues?: RecordedCopy['clues'];
  /** Not in the recording. */
  unrecorded?: boolean;
}
type Copies = Record<string, Copy>;
const indexerOf = (id: string) => id.split('/')[0];

/** A Release of the list from its Sources' ids, in search order. */
function release(copies: Copies, ids: string[], size: number, link: (id: string) => string, marks: Partial<RegenerationCandidate> = {}): RegenerationCandidate {
  const sources = ids.map(id => ({ nzbUrl: link(id), title: copies[id].release, indexerName: indexerOf(id), size }));
  return { ...sources[0], flow: 'sure', sources, ...marks };
}
const recordingOf = (copies: Copies): TitleLine['copies'] => Object.fromEntries(Object.entries(copies).filter(([, c]) => !c.unrecorded).map(([id, c]) => [id, {
  indexer: indexerOf(id), title: c.release, clues: c.clues ?? {},
  grab: c.fault ? { ms: c.grab ?? 100, ok: false, fault: c.fault } : { ms: c.grab ?? 100, ok: true },
  check: c.fault ? null : { ms: c.check ?? 100, verdict: c.hole ? 'blocked' : c.verdict ?? 'healthy', ...(c.hole ? { source_only: true } : {}) },
}]));

/** Each look: when it came, and its Releases (each by its Sources' ids) in the sort's order. */
type Looks = [at: number, releases: (string | string[])[]][];
interface Case { copies: Copies; looks: Looks; firstAnswerer?: string | null; inFlight?: number; sizes?: Record<string, number>; marks?: Record<string, Partial<RegenerationCandidate>> }

/** Every copy too small to be the Gemini of one above it, unless the case says its size. */
function listsOf(c: Case, link: (id: string) => string): TitleLine['lists'] {
  const order = [...new Set(c.looks.flatMap(([, releases]) => releases.map(r => [r].flat()[0])))];
  const size = (id: string) => c.sizes?.[id] ?? Math.round(40e9 * 0.7 ** order.indexOf(id));
  return c.looks.map(([at, releases], i) => ({
    what: i === 0 ? 'list' : i === c.looks.length - 1 ? 'whole' : 'look', at,
    candidates: releases.map(r => { const ids = [r].flat(); return release(c.copies, ids, size(ids[0]), link, c.marks?.[ids[0]]); }),
  }));
}
const titleOf = (c: Case, extra: Partial<TitleLine> = {}): TitleLine => ({
  id: 'tt1', type: 'movie', kind: 'popular-film', indexers: [...new Set(Object.keys(c.copies).map(indexerOf))],
  first_answerer: c.firstAnswerer ?? null, download_ms: {}, in_flight: c.inFlight ?? 3, length: null,
  lists: listsOf(c, id => id), copies: recordingOf(c.copies), ...extra,
});

// ── The app's own hunt over stand-ins ─────────────────────────────────

const servers: http.Server[] = [];
const listen = async (handler: http.RequestListener) => {
  const s = http.createServer(handler);
  await new Promise<void>(r => s.listen(0, '127.0.0.1', () => r()));
  servers.push(s);
  return `http://127.0.0.1:${(s.address() as AddressInfo).port}`;
};
const altmount = await createFakeAltmount(listen);
altmount.configure(configData);
configData.altmountBuiltIn = { ...LOGIN };
const news = await useFakeNews(configData, config);
altmount.useNews(news);
/** The stand-in indexers: each link answers after its time, as its copy's recording says. */
const links = new Map<string, { ms: number; status: number; body: string }>();
const indexer = await listen((req, res) => {
  const link = links.get(req.url!)!;
  setTimeout(() => { res.writeHead(link.status, { 'Content-Type': 'application/x-nzb' }); res.end(link.body); }, link.ms);
});
after(async () => { for (const s of servers) { s.closeAllConnections(); s.close(); } await news.close(); });

let n = 0;
const run = Math.random().toString(36).slice(2, 8); // the Source memory outlives a test run

/** The copy the app's own hunt plays, as `<source id>`, and the replay's of the same recording under today's rule. */
async function both(c: Case) {
  const title = `${run}${++n}`;
  const tagOf = (release: string) => `${title}-${release.replace(/\W/g, '')}`;
  for (const [id, copy] of Object.entries(c.copies)) {
    const tag = tagOf(copy.release);
    const from = altmount.addMovie(tag, copy.release, Buffer.from('synthetic video bytes'), { dead: copy.verdict === 'blocked' });
    let nzb = await fetch(from, { headers: { 'x-fake-copy': '1' } }).then(r => r.text());
    if (copy.hole) nzb = nzb.replace(/<segment [^>]*number="2">[^<]*<\/segment>/, ''); // the NZB leaves out an article
    news.slow(`${tag}-s1@`, (copy.check ?? 100) / 2); // the check asks for the first article twice
    links.set(`/${title}/${id}`, { ms: copy.grab ?? 100, ...(copy.fault === 'gone' ? { status: 404, body: '' } : copy.fault === 'bad' ? { status: 200, body: 'no NZB' } : { status: 200, body: nzb }) });
  }
  const line = titleOf(c);
  configData.indexers = line.indexers.map(name => ({ name, url: indexer, apiKey: 'synthetic', enabled: true })) as typeof configData.indexers;
  line.download_ms = Object.fromEntries(line.indexers.flatMap(i => { const ms = recentNzbDownloadMs(i); return ms === undefined ? [] : [[i, ms]]; }));
  const link = (id: string) => `${indexer}/${title}/${id}`;
  const lists = listsOf(c, link);
  const at = (ms: number, candidates: RegenerationCandidate[]) => new Promise<RegenerationCandidate[]>(r => setTimeout(() => r(candidates), ms));
  const play = makePlayContext({ manifestKey: 'test', type: 'movie', imdbId: `tt${title}` });
  const settings = { ...config.play!, candidateCount: line.in_flight, healthCheckIndexers: undefined } as unknown as Parameters<typeof playEntryFromCandidates>[2];
  const whole = lists.length > 1 ? at(lists.at(-1)!.at, lists.at(-1)!.candidates) : undefined;
  const logs = await captureLogs(() => playEntryFromCandidates(play, lists[0].candidates, settings, whole, lists.slice(1, -1).map(l => at(l.at, l.candidates))));
  const played = getSessionHunt(play.sessionKey)?.source.nzbUrl;
  return { app: played?.slice(`${indexer}/${title}/`.length), logs, replay: replayTitle(line, 'today') };
}

const CASES: Record<string, Case & { plays: string }> = {
  'the first copy is healthy': {
    copies: { 'A1/1': { release: 'Film.2026.1080p.WEB-DL-ONE', grab: 120 }, 'A1/2': { release: 'Film.2026.1080p.WEB-DL-TWO', grab: 10, check: 10 } },
    looks: [[0, ['A1/1', 'A1/2']]], plays: 'A1/1',
  },
  'the first fails, the next plays': {
    copies: { 'A2/1': { release: 'Film.2026.1080p.WEB-DL-ONE', verdict: 'blocked' }, 'A2/2': { release: 'Film.2026.1080p.WEB-DL-TWO', fault: 'bad' }, 'A2/3': { release: 'Film.2026.1080p.WEB-DL-THREE' } },
    looks: [[0, ['A2/1', 'A2/2', 'A2/3']]], inFlight: 2, plays: 'A2/3',
  },
  'a late copy that sorts above those not reached is tried before them': {
    copies: {
      'A3/1': { release: 'Film.2026.1080p.WEB-DL-ONE', grab: 150, verdict: 'blocked' }, 'A3/2': { release: 'Film.2026.1080p.WEB-DL-TWO', grab: 150, verdict: 'blocked' },
      'A3/3': { release: 'Film.2026.1080p.WEB-DL-THREE' }, 'B3/1': { release: 'Film.2026.2160p.WEB-DL-LATE' },
    },
    looks: [[0, ['A3/1', 'A3/2', 'A3/3']], [60, ['B3/1', 'A3/1', 'A3/2', 'A3/3']]], inFlight: 2, plays: 'B3/1',
  },
  'a ready copy waits for one still checked above it': {
    copies: { 'A4/1': { release: 'Film.2026.2160p.WEB-DL-ONE', grab: 200, check: 200 }, 'A4/2': { release: 'Film.2026.1080p.WEB-DL-TWO', grab: 20, check: 20 } },
    looks: [[0, ['A4/1', 'A4/2']]], plays: 'A4/1',
  },
  'the Gemini of the one above does not wait': {
    copies: { 'A5/1': { release: 'Film.2026.1080p.WEB-DL.H264-ONE', grab: 200, check: 200 }, 'A5/2': { release: 'Film.2026.1080p.WEB-DL.H264-TWO', grab: 20, check: 20 } },
    looks: [[0, ['A5/1', 'A5/2']]], sizes: { 'A5/1': 10e9, 'A5/2': 9e9 }, plays: 'A5/2',
  },
  'a Release whose first indexer\'s link is gone comes from the next': {
    copies: { 'A6/1': { release: 'Film.2026.1080p.WEB-DL-ONE', fault: 'gone' }, 'B6/1': { release: 'Film.2026.1080p.WEB-DL-ONE' }, 'A6/2': { release: 'Film.2026.1080p.WEB-DL-TWO', grab: 20, check: 20 } },
    looks: [[0, [['A6/1', 'B6/1'], 'A6/2']]], plays: 'B6/1',
  },
  'a hole in one indexer\'s NZB: the Release comes from the other': {
    copies: { 'A7/1': { release: 'Film.2026.1080p.WEB-DL-ONE', hole: true, check: 0 }, 'B7/1': { release: 'Film.2026.1080p.WEB-DL-ONE', check: 0 }, 'A7/2': { release: 'Film.2026.1080p.WEB-DL-TWO', grab: 20, check: 20 } },
    looks: [[0, [['A7/1', 'B7/1'], 'A7/2']]], plays: 'B7/1',
  },
  'every copy failed, a late one plays': {
    copies: { 'A8/1': { release: 'Film.2026.1080p.WEB-DL-ONE', grab: 20, fault: 'gone' }, 'B8/1': { release: 'Film.2026.1080p.WEB-DL-ONE', grab: 20 } },
    looks: [[0, ['A8/1']], [150, [['A8/1', 'B8/1']]], [250, [['A8/1', 'B8/1']]]], plays: 'B8/1',
  },
};
for (const [name, c] of Object.entries(CASES)) {
  test(`today's replay picks the copy the app's hunt picks: ${name}`, async () => {
    const { app, logs, replay } = await both(c);
    assert.equal(app, c.plays, logs);
    assert.equal(replay.pick?.id, app);
    assert.equal(replay.unknown_wanted, 0);
  });
}

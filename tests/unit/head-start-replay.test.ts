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
import { learn, replayAll, replayTitle, RULES, type Learned, type RecordedCopy, type Rule, type TitleLine } from '../../tools/brain/headstart/replay.ts';

// ── A made-up recording ───────────────────────────────────────────────

/** One copy of a case: its release name, its NZB's time (and fault), its check's time and verdict. */
interface Copy {
  release: string;
  grab?: number; fault?: 'gone' | 'bad' | 'slow';
  check?: number; verdict?: 'healthy' | 'blocked'; hole?: boolean;
  clues?: RecordedCopy['clues'];
  /** The video file its NZB names, which fits the title asked for (TITLE): a maybe is sure once checked. */
  video?: string;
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
  check: c.fault ? null : { ms: c.check ?? 100, verdict: c.hole ? 'blocked' : c.verdict ?? 'healthy', ...(c.hole ? { source_only: true } : {}), ...(c.video ? { sure: true } : {}) },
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

/** The title every case asks for. */
const TITLE = { type: 'movie' as const, name: 'Film', year: '2026' };
let n = 0;
const run = Math.random().toString(36).slice(2, 8); // the Source memory outlives a test run

/** The copy the app's own hunt plays, as `<source id>`, and the replay's of the same recording under today's rule. */
async function both(c: Case) {
  const title = `${run}${++n}`;
  const tagOf = (release: string) => `${title}-${release.replace(/\W/g, '')}`;
  for (const [id, copy] of Object.entries(c.copies)) {
    const tag = tagOf(copy.release);
    const from = altmount.addMovie(tag, copy.release, Buffer.from('synthetic video bytes'), { dead: copy.verdict === 'blocked', file: copy.video ?? `${n}.mkv` });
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
  const play = makePlayContext({ manifestKey: 'test', type: 'movie', imdbId: `tt${title}`, flow: TITLE });
  const settings = { ...config.play!, candidateCount: line.in_flight, healthCheckIndexers: undefined } as unknown as Parameters<typeof playEntryFromCandidates>[2];
  const whole = lists.length > 1 ? at(lists.at(-1)!.at, lists.at(-1)!.candidates) : undefined;
  const logs = await captureLogs(() => playEntryFromCandidates(play, lists[0].candidates, settings, whole, lists.slice(1, -1).map(l => at(l.at, l.candidates))));
  const played = getSessionHunt(play.sessionKey)?.source.nzbUrl;
  return { app: played?.slice(`${indexer}/${title}/`.length), logs, replay: replayTitle(line, 'today') };
}

const maybe = { flow: 'maybe' as const };
/** One sure copy and two slow maybes fill the tries; then a sure copy comes, and its quick Gemini. `maybes`: what the recording has of them. */
const slowMaybes = (i: number, maybes: Partial<Copy> = {}): Case => ({
  copies: {
    [`A${i}/1`]: { release: 'Film.2026.2160p.WEB-DL.H265-ONE', grab: 200, check: 200, verdict: 'blocked' },
    [`A${i}/2`]: { release: 'Films.2160p.WEB-DL.H265-TWO', grab: 2500, ...maybes }, [`A${i}/3`]: { release: 'Films.2160p.WEB-DL.H265-THREE', grab: 2500, ...maybes },
    [`B${i}/1`]: { release: 'Film.2026.2160p.WEB-DL.H265-FOUR', grab: 400, check: 400 }, [`B${i}/2`]: { release: 'Film.2026.2160p.WEB-DL.H265-FIVE', grab: 20, check: 20 },
  },
  looks: [[0, [`A${i}/1`, `A${i}/2`, `A${i}/3`]], [60, [`A${i}/1`, `B${i}/1`, `B${i}/2`, `A${i}/2`, `A${i}/3`]]],
  sizes: { [`B${i}/1`]: 10e9, [`B${i}/2`]: 9e9 }, marks: { [`A${i}/2`]: maybe, [`A${i}/3`]: maybe },
});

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
  'maybes hold the early tries a late sure copy would have taken': { ...slowMaybes(9), plays: 'B9/1' },
  'a healthy maybe waits for the whole list, and a late sure copy goes first': {
    copies: { 'A10/1': { release: 'Films.1080p.WEB-DL-ONE', grab: 20, check: 20 }, 'B10/1': { release: 'Film.2026.1080p.WEB-DL-TWO' } },
    looks: [[0, ['A10/1']], [300, ['A10/1', 'B10/1']]], marks: { 'A10/1': maybe }, plays: 'B10/1',
  },
  'a maybe its check made sure waits for nobody': {
    copies: { 'A11/1': { release: 'Films.1080p.WEB-DL-ONE', grab: 20, check: 20, video: 'Film.2026.1080p.WEB-DL-ONE.mkv' }, 'B11/1': { release: 'Film.2026.1080p.WEB-DL-TWO' } },
    looks: [[0, ['A11/1']], [300, ['A11/1', 'B11/1']]], marks: { 'A11/1': maybe }, plays: 'A11/1',
  },
  'no sure copy is healthy: a maybe plays': {
    copies: { 'A12/1': { release: 'Film.2026.1080p.WEB-DL-ONE', verdict: 'blocked' }, 'A12/2': { release: 'Films.1080p.WEB-DL-TWO', grab: 20, check: 20 } },
    looks: [[0, ['A12/1', 'A12/2']]], marks: { 'A12/2': maybe }, plays: 'A12/2',
  },
  'a copy not recorded that nobody reaches changes nothing': {
    copies: { 'A13/1': { release: 'Film.2026.1080p.WEB-DL-ONE' }, 'A13/2': { release: 'Film.2026.1080p.WEB-DL-TWO' }, 'A13/3': { release: 'Film.2026.1080p.WEB-DL-THREE', unrecorded: true } },
    looks: [[0, ['A13/1', 'A13/2', 'A13/3']]], inFlight: 2, plays: 'A13/1',
  },
  'the NZB above is not here after 15 s (in real time)': {
    copies: { 'A14/1': { release: 'Film.2026.2160p.WEB-DL-ONE', grab: 16_000 }, 'B14/1': { release: 'Film.2026.1080p.WEB-DL-TWO' } },
    looks: [[0, ['A14/1', 'B14/1']]], plays: 'B14/1',
  },
};
for (const [name, c] of Object.entries(CASES)) {
  test(`today's replay picks the copy the app's hunt picks: ${name}`, async () => {
    const { app, logs, replay } = await both(c);
    assert.equal(app, c.plays, logs);
    assert.equal(replay.pick?.id, app);
    assert.deepEqual([replay.unknown_wanted, replay.unknown_maybes], [0, 0], 'a title to judge by');
  });
}

test('the same maybes not recorded: the replay may pick another copy than the app, and says which title not to judge by', async () => {
  const { app, logs, replay } = await both(slowMaybes(15, { unrecorded: true }));
  assert.equal(app, 'B15/1', logs);
  assert.deepEqual([replay.pick?.id, replay.unknown_wanted, replay.unknown_maybes], ['B15/2', 0, 2]);
});

// ── What the recording does not hold ──────────────────────────────────

const film = (name: string, resolution = '1080p') => `Film.2026.${resolution}.WEB-DL-${name}`;
/** The recording's copies, 100 ms for each NZB and each check unless said, named by their ids. */
const copiesOf = (spec: Record<string, Partial<Copy> & { resolution?: string }>): Copies =>
  Object.fromEntries(Object.entries(spec).map(([id, c]) => [id, { release: film(id.replace('/', ''), c.resolution), ...c }]));
const bad = { verdict: 'blocked' as const };

test('a copy the recording does not hold is passed by and counted, never failed', () => {
  const copies = copiesOf({ 'A/1': { unrecorded: true }, 'A/2': bad, 'A/3': {}, 'A/4': { unrecorded: true } });
  const replay = replayTitle(titleOf({ copies, looks: [[0, ['A/1', 'A/2', 'A/3', 'A/4']]], inFlight: 1 }), 'today');
  assert.deepEqual(replay, {
    first_healthy_ms: 400, handed_over_ms: 400, tried: 2, unknown_wanted: 1, unknown_maybes: 0, other_source_used: 0,
    pick: { id: 'A/3', title: film('A3'), indexer: 'A', resolution: '1080p', resolution_rank: 2 },
  }, 'A/4, below the healthy one, was never wanted');
});

test('a maybe the recording does not hold is counted apart', () => {
  const copies = copiesOf({ 'A/1': {}, 'A/2': { unrecorded: true } });
  const replay = replayTitle(titleOf({ copies, looks: [[0, ['A/1', 'A/2']]], marks: { 'A/2': { flow: 'maybe' } } }), 'today');
  assert.deepEqual([replay.pick?.id, replay.unknown_wanted, replay.unknown_maybes], ['A/1', 0, 1]);
});

test('a copy not recorded of an indexer that refused is passed by in the app too: nobody wanted it', () => {
  const copies = copiesOf({ 'A/1': { grab: 30_000, fault: 'slow' }, 'A/2': { unrecorded: true }, 'B/1': {} });
  const title = titleOf({ copies, looks: [[0, ['A/1', 'A/2', 'B/1']]], inFlight: 1 });
  assert.deepEqual([replayTitle(title, 'today').pick?.id, replayTitle(title, 'today').unknown_wanted], ['B/1', 0]);
});

test('a Release whose first Source is not recorded comes from its recorded one, and is counted', () => {
  const copies = copiesOf({ 'A/1': { unrecorded: true }, 'B/1': {} });
  const replay = replayTitle(titleOf({ copies, looks: [[0, [['A/1', 'B/1']]]] }), 'today');
  assert.deepEqual([replay.pick?.id, replay.other_source_used, replay.unknown_wanted], ['B/1', 1, 0]);
});

test('a Release whose recorded Source failed while another is not recorded is a copy not known, not a bad one', () => {
  const copies = copiesOf({ 'A/1': { fault: 'gone' }, 'B/1': { unrecorded: true }, 'A/2': {} });
  const replay = replayTitle(titleOf({ copies, looks: [[0, [['A/1', 'B/1'], 'A/2']]] }), 'today');
  assert.deepEqual([replay.pick?.id, replay.unknown_wanted], ['A/2', 1]);
});

test('no recorded copy is healthy: no clock, no copy', () => {
  const replay = replayTitle(titleOf({ copies: copiesOf({ 'A/1': bad, 'A/2': { fault: 'bad' } }), looks: [[0, ['A/1', 'A/2']]] }), 'today');
  assert.deepEqual([replay.first_healthy_ms, replay.handed_over_ms, replay.pick, replay.tried], [null, null, null, 2]);
});

test('the NZB of a Release is fetched from the indexer with the fastest recent downloads', () => {
  const title = titleOf({ copies: copiesOf({ 'A/1': {}, 'B/1': {} }), looks: [[0, [['A/1', 'B/1']]]] }, { download_ms: { A: 900, B: 300 } });
  assert.equal(replayTitle(title, 'today').pick?.id, 'B/1');
});

test('a ready copy waits 15 s for the NZB above it, and an indexer too slow is asked no more', () => {
  const copies = copiesOf({ 'A/1': { grab: 30_000, fault: 'slow' }, 'A/2': {}, 'B/1': {} });
  const replay = replayTitle(titleOf({ copies, looks: [[0, ['A/1', 'B/1', 'A/2']]], inFlight: 2 }), 'today');
  assert.deepEqual([replay.pick?.id, replay.first_healthy_ms, replay.handed_over_ms], ['B/1', 200, 15_000]);
  const only = replayTitle(titleOf({ copies: { 'A/1': copies['A/1'], 'A/2': copies['A/2'], 'B/1': copies['B/1'] }, looks: [[0, ['A/1', 'A/2', 'B/1']]], inFlight: 1 }), 'today');
  assert.deepEqual([only.pick?.id, only.first_healthy_ms, only.tried], ['B/1', 30_200, 2], 'A/2 is passed by: A refused');
});

// ── The kept seat ─────────────────────────────────────────────────────

const replayOf = (c: Case, rule: Rule, learned?: Learned) => replayTitle(titleOf(c), rule, learned);

test('the third try is kept for another indexer\'s copy: taken when it comes, the best sorted one', () => {
  const c: Case = {
    copies: copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': bad, 'A/4': bad, 'A/5': bad, 'A/6': bad, 'B/1': {}, 'B/2': {} }), firstAnswerer: 'A',
    looks: [[0, ['A/1', 'A/2', 'A/3', 'A/4', 'A/5', 'A/6']], [100, ['A/1', 'A/2', 'A/3', 'A/4', 'A/5', 'A/6', 'B/1', 'B/2']], [5000, ['A/1', 'A/2', 'A/3', 'A/4', 'A/5', 'A/6', 'B/1', 'B/2']]],
  };
  const today = replayOf(c, 'today'), seat = replayOf(c, 'seat');
  assert.deepEqual([today.pick?.id, today.first_healthy_ms], ['B/1', 600], 'after A\'s six');
  assert.deepEqual([seat.pick?.id, seat.first_healthy_ms], ['B/1', 300], 'at the look, beside A\'s two');
});

test('the kept seat is not for a Release the first answerer has too', () => {
  const c: Case = {
    copies: copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': bad, 'B/3': bad, 'B/1': {} }), firstAnswerer: 'A',
    looks: [[0, ['A/1', 'A/2', ['A/3', 'B/3'], 'B/1']]],
  };
  assert.equal(replayOf(c, 'seat').first_healthy_ms, 200);
  assert.equal(replayOf(c, 'today').first_healthy_ms, 400);
});

test('the kept seat is given back once the list is whole and no other indexer has a copy', () => {
  const c: Case = {
    copies: copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': {} }), firstAnswerer: 'A',
    looks: [[0, ['A/1', 'A/2', 'A/3']], [50, ['A/1', 'A/2', 'A/3']], [150, ['A/1', 'A/2', 'A/3']]],
  };
  assert.equal(replayOf(c, 'today').first_healthy_ms, 200);
  assert.equal(replayOf(c, 'seat').first_healthy_ms, 350, 'shut until 150');
});

test('no first answerer: the third try goes to the best copy the indexer of the two does not have', () => {
  const c: Case = { copies: copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': bad, 'B/1': {} }), looks: [[0, ['A/1', 'A/2', 'A/3', 'B/1']]] };
  assert.equal(replayOf(c, 'today').first_healthy_ms, 400);
  assert.equal(replayOf(c, 'seat').first_healthy_ms, 200);
});

test('two indexers\' copies are tried already: the third try goes in list order', () => {
  const c: Case = { copies: copiesOf({ 'A/1': bad, 'B/1': bad, 'A/2': {}, 'C/1': { check: 500 } }), looks: [[0, ['A/1', 'B/1', 'A/2', 'C/1']]] };
  assert.deepEqual([replayOf(c, 'seat').pick?.id, replayOf(c, 'seat').first_healthy_ms], ['A/2', 200]);
});

test('once the kept seat was used, all goes on in list order', () => {
  const c: Case = { copies: copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': {}, 'B/1': bad, 'B/2': {} }), firstAnswerer: 'A', looks: [[0, ['A/1', 'A/2', 'A/3', 'B/1', 'B/2']]] };
  assert.equal(replayOf(c, 'seat').pick?.id, 'A/3');
});

test('the kept seat wanted a copy not recorded: counted, and the next one takes it', () => {
  const c: Case = { copies: copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': bad, 'B/1': { unrecorded: true }, 'B/2': {} }), looks: [[0, ['A/1', 'A/2', 'A/3', 'B/1', 'B/2']]] };
  const seat = replayOf(c, 'seat');
  assert.deepEqual([seat.pick?.id, seat.first_healthy_ms, seat.unknown_wanted], ['B/2', 200, 1]);
});

test('the kept seat never goes to a lower resolution than the copy it would go before', () => {
  const c: Case = {
    copies: copiesOf({ 'A/1': { ...bad, resolution: '2160p' }, 'A/2': { ...bad, resolution: '2160p' }, 'A/3': { resolution: '2160p', grab: 300 }, 'B/1': {} }),
    looks: [[0, ['A/1', 'A/2', 'A/3', 'B/1']]],
  };
  const seat = replayOf(c, 'seat');
  assert.deepEqual([seat.pick?.id, seat.first_healthy_ms], [replayOf(c, 'today').pick?.id, 400], 'A/3 took the seat given back; B/1 came in as A/1 failed');
});

test('two maybes of the first answerer are tried beside its sure copy: the kept seat waits for another indexer\'s sure one', () => {
  const c: Case = {
    copies: copiesOf({ 'A/1': bad, 'A/2': { grab: 2500 }, 'A/3': { grab: 2500 }, 'B/1': {} }), firstAnswerer: 'A', marks: { 'A/2': maybe, 'A/3': maybe },
    looks: [[0, ['A/1', 'A/2', 'A/3']], [50, ['A/1', 'B/1', 'A/2', 'A/3']]],
  };
  assert.deepEqual([replayOf(c, 'today').pick?.id, replayOf(c, 'today').first_healthy_ms], ['B/1', 400], 'once A/1 failed');
  assert.deepEqual([replayOf(c, 'seat').pick?.id, replayOf(c, 'seat').first_healthy_ms], ['B/1', 250], 'at the look');
});

// ── The rules with a score ────────────────────────────────────────────

/** What a rule learned, by hand. */
const scored = (ms: Record<string, number>): Learned => ({ titles: 0, copies: 0, try_ms: 0, bins: { age: [], files: [], size: { movie: [], series: [] } }, groups: ['GOOD'],
  ms: { 'seat+record': ms, 'seat+clues': ms, 'seat+record+clues': ms } });

test('the copies not reached stand by score within their resolution; maybes and packs listed last keep their places', () => {
  const copies = copiesOf({ 'A/1': { resolution: '2160p', check: 500 }, 'A/2': { ...bad }, 'A/3': { ...bad }, 'B/1': {}, 'B/2': {} });
  const c: Case = { copies, looks: [[0, ['A/1', 'A/2', 'A/3', 'B/1', 'B/2']]], inFlight: 1, marks: { 'B/2': { listedLast: true } } };
  const ms = { 'B, films': -1000 };
  assert.equal(replayOf(c, 'seat+record', scored(ms)).pick?.id, 'A/1', 'the 2160p one stays first, however B scores');
  copies['A/1'].verdict = 'blocked';
  assert.deepEqual([replayOf(c, 'seat+record', scored(ms)).pick?.id, replayOf(c, 'seat+record', scored(ms)).tried], ['B/1', 2]);
  assert.equal(replayOf(c, 'seat', scored(ms)).tried, 4, 'the seat alone looks at no score');
  copies['B/1'].verdict = 'blocked';
  assert.deepEqual([replayOf(c, 'seat+record', scored(ms)).pick?.id, replayOf(c, 'seat+record', scored(ms)).tried], ['B/2', 5], 'the pack listed last stays last');
});

test('the kept seat goes to the best scored other copy', () => {
  const copies = copiesOf({ 'A/1': bad, 'A/2': bad, 'A/3': bad, 'B/1': bad, 'C/1': {} });
  const c: Case = { copies, looks: [[0, ['A/1', 'A/2', 'A/3', 'B/1', 'C/1']]] };
  assert.equal(replayOf(c, 'seat').first_healthy_ms, 400);
  assert.equal(replayOf(c, 'seat+record', scored({ 'A, films': -9, 'C, films': -5 })).first_healthy_ms, 200);
  copies['C/1'].clues = { group: 'GOOD' };
  assert.equal(replayOf(c, 'seat+clues', scored({ 'group not given': -1, 'group GOOD': -5 })).pick?.id, 'C/1');
});

test('a copy listed but not recorded stands by its own clues too: wanted, passed by, counted', () => {
  const copies = copiesOf({ 'A/1': bad, 'A/2': {}, 'A/3': { unrecorded: true } });
  const c: Case = { copies, looks: [[0, ['A/1', 'A/2', 'A/3']]], inFlight: 1 };
  const score = scored({ 'group GOOD': -5 });
  assert.equal(replayOf(c, 'seat+clues', score).unknown_wanted, 0);
  const got = replayTitle(titleOf(c, { clues: { 'A/3': { group: 'GOOD' } } }), 'seat+clues', score);
  assert.deepEqual([got.unknown_wanted, got.pick?.id], [1, 'A/2']);
});

test('a late copy joins by its score, behind the copies already tried', () => {
  const copies = copiesOf({ 'A/1': { ...bad, grab: 300 }, 'A/2': bad, 'A/3': bad, 'B/1': bad, 'C/1': {} });
  const all = ['A/1', 'A/2', 'A/3', 'B/1', 'C/1'];
  const c: Case = { copies, inFlight: 1, looks: [[0, ['A/1', 'A/2', 'A/3']], [100, all], [200, all]] };
  const replay = replayOf(c, 'seat+record', scored({ 'C, films': -5 }));
  assert.deepEqual([replay.pick?.id, replay.tried], ['C/1', 2]);
});

// ── What the rules learn ──────────────────────────────────────────────

/** A setting-up title: A is quick, B slow with gone links, a GOOD release healthy and a POOR one blocked. */
const lesson = (i: number): TitleLine => ({ ...titleOf({
  copies: {
    'A/1': { release: `${film('GOOD')}`, grab: 300, check: 400, clues: { group: 'GOOD', age_days: 10, files: 40, size: 5e9 } },
    'A/2': { release: `${film('POOR')}`, grab: 300, check: 400, ...bad, clues: { group: 'POOR', age_days: 900, files: 1, size: 9e9 } },
    'B/1': { release: `${film('GOOD')}`, grab: 1500, check: 400, clues: { group: 'GOOD', age_days: 10, files: 40, size: 5e9, also_on: ['A'] } },
    'B/2': { release: `${film('OTHER')}`, grab: 1500, fault: 'gone', clues: {} },
  }, looks: [[0, ['A/1', 'A/2', 'B/1', 'B/2']]],
}), id: `tt${i}` });

test('the rules learn the quicker indexer and the better copies, in ms, within each title', () => {
  const learned = learn([1, 2, 3, 4, 5, 6, 7, 8].map(lesson));
  assert.deepEqual([learned.titles, learned.copies, learned.try_ms, learned.groups], [8, 32, 1200, ['GOOD', 'OTHER', 'POOR'].filter(g => g !== 'OTHER')]);
  const record = learned.ms['seat+record']!, clues = learned.ms['seat+clues']!;
  assert.ok(record['A, films'] < record['B, films'] - 1000, JSON.stringify(record));
  assert.ok(clues['group GOOD'] < clues['group POOR'], JSON.stringify(clues));
  assert.ok(!Object.keys(record).some(f => f.startsWith('group')) && !Object.keys(clues).some(f => f.startsWith('A, ')), 'each rule sees its own features only');
  assert.ok('B, films' in learned.ms['seat+record+clues']! && 'group not given' in learned.ms['seat+record+clues']!);
  assert.equal(learned.ms.today, undefined);
});

test('a title where everything is slow says nothing of its indexer', () => {
  const slow = (i: number): TitleLine => ({ ...titleOf({ copies: copiesOf({ 'C/1': { grab: 9000 }, 'C/2': { grab: 9000 } }), looks: [[0, ['C/1', 'C/2']]] }), id: `slow${i}` });
  assert.equal(learn([slow(1), slow(2)]).ms['seat+record']!['C, films'], 0);
});

test('only the setting-up half teaches the rules, and both halves are replayed under every rule', () => {
  const setup = [1, 2, 3].map(lesson);
  const one = replayAll({ setup, judge: [lesson(8)] });
  const other = replayAll({ setup, judge: [{ ...lesson(9), copies: recordingOf(copiesOf({ 'A/1': bad, 'A/2': { grab: 1 }, 'B/1': { grab: 1 }, 'B/2': { grab: 1 } })) }] });
  assert.deepEqual(other.learned, one.learned);
  assert.deepEqual(one.learned, learn(setup));
  assert.equal(one.results.length, 4 * RULES.length);
  assert.deepEqual(one.results.filter(r => r.half === 'judge').map(r => r.rule), [...RULES]);
});

test('nothing recorded to learn from: every rule still replays', () => {
  const { results } = replayAll({ setup: [], judge: [lesson(1)] });
  assert.ok(results.every(r => r.pick?.id === 'A/1'));
});

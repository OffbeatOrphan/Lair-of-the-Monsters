// Odd names suite (#746): the name lookup's two settings, through a Player's list and a press of Pulse Hunt, in the
// play-time world (parity/play-time-world.mjs). An odd name is an ID search's find whose name fits none of the
// title's names; the fake TVDB (with its key set) is the lookup's one service. The Playback setting
// `play.oddNamesLookedUp`: before the list (the default) or at play.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import http from 'node:http';
import { createPlayTimeWorld, PLAY_TIME_BOUNDARIES } from './parity/play-time-world.mjs';
import { assertBytes } from './parity/bytes.mjs';
const root = process.env.A4_APP_ROOT, output = process.env.INTEGRATION_RESULTS;
assert.ok(root && output && fs.existsSync(root + '/../app-import.started'));
assert.match(root, /codename-kaiju-a4-[^/]+\/positive\/work$/);
assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
const report = { id: 'INT-ODD-NAMES-001', backend: 'altmount', boundaries: PLAY_TIME_BOUNDARIES };
const servers = [];
const listen = async handler => { const s = http.createServer(handler); await new Promise(r => s.listen(0, '127.0.0.1', r)); servers.push(s); return 'http://127.0.0.1:' + s.address().port; };

const mediaFor = tag => Buffer.from(`Codename: Kaiju odd-name bytes for ${tag}: 0123456789abcdefghijklmnopqrstuvwxyz`);
let nextShow = 409201;

/** Run `fn` with the fake TVDB's key set and odd names looked up `when` (the Playback setting), then put both back. */
async function withSetting(w, when, fn) {
  const saved = { search: w.configData.searchConfig, play: w.configData.play };
  w.configData.searchConfig = { ...saved.search, tvdbApiKey: w.tvdb.key };
  w.configData.play = { ...saved.play, oddNamesLookedUp: when };
  try { return await fn(); } finally { w.configData.searchConfig = saved.search; w.configData.play = saved.play; }
}

/** Run fn(lines) and collect what Codename: Kaiju logs meanwhile. */
async function withLogs(fn) {
  const lines = [];
  const saved = console.log;
  console.log = (...a) => { lines.push(a.map(x => (typeof x === 'string' ? x : JSON.stringify(x))).join(' ')); };
  try { return { result: await fn(lines), lines }; } finally { console.log = saved; }
}

async function play(url, timeoutMs = 30000) {
  const res = await fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
  return { status: res.status, headers: res.headers, body: Buffer.from(await res.arrayBuffer()) };
}

const isPlayEntry = s => String(s.url).includes('/play/stream/play-entry');
const entryTitle = s => JSON.parse(Buffer.from(new URL(s.url).searchParams.get('t'), 'base64url').toString()).title;

/** A new show named `name`, known to Cinemeta and TVDB, with episode S01E02; each spec a healthy episode Source the
 *  indexer finds by the show's ID: { tag, title }, or by the episode's name query with `byName` (an ID find the loose
 *  rule fits is sure, so a maybe is a name search's). Returns { id (the episode's), show, sources: [{ tag, title, media }] }. */
function offerShow(w, name, specs) {
  const show = `tt0${nextShow++}`;
  const episodes = [{ season: 1, episode: 2, aired: '2026-03-02' }];
  w.cinemeta.addShow(show, { name, year: '2026', episodes });
  w.tvdb.addShow(show, name, episodes);
  const sources = specs.map((spec, i) => {
    const media = mediaFor(spec.tag);
    const link = w.backend.addSeries(spec.tag, spec.title, [{ season: 1, episode: 2, media }], { dead: spec.dead });
    return { ...spec, media, link, size: (900 - i * 50) * 1024 ** 2 };
  });
  const item = ({ title, link, size }) => ({ title, link, size });
  w.indexer.offer(show, sources.filter(s => !s.byName).map(item));
  const named = sources.filter(s => s.byName).map(item);
  if (named.length) w.indexer.offerByName(`${name} S01E02`, named);
  return { id: `${show}:1:2`, show, sources };
}

const grabbed = (w, tag) => w.backend.grabs.filter(g => g.tag === tag).length;

/** Run `fn` with the hunt checking one Source at a time (PLAY_CANDIDATE_COUNT, a tuning number: the dev switch on). */
async function oneAtATime(w, fn) {
  const saved = { dev: w.configData.devDiagnostics, env: process.env.PLAY_CANDIDATE_COUNT };
  w.configData.devDiagnostics = true;
  process.env.PLAY_CANDIDATE_COUNT = '1';
  try { return await fn(); } finally {
    w.configData.devDiagnostics = saved.dev;
    if (saved.env === undefined) delete process.env.PLAY_CANDIDATE_COUNT; else process.env.PLAY_CANDIDATE_COUNT = saved.env;
  }
}

/** The failure video: a long video/mp4, much bigger than the synthetic media. */
function assertFailureVideo(r) {
  assert.equal(r.status, 200);
  assert.equal(r.headers.get('content-type'), 'video/mp4', 'the player gets the failure video');
  assert.ok(r.body.length > 10_000, 'the failure video, not a Source');
}

const scenarios = [
  {
    name: "before the list: Casualty's case, only another show's episode, leaves the list empty, so nothing plays",
    run: w => withSetting(w, 'before-list', async () => {
      const { id, sources: [other] } = offerShow(w, 'Codename Kaiju Ward', [{ tag: 'ward1900s', title: 'Codename.Kaiju.Ward.1900s.S01E02.WEBRip.x264-ION10' }]);
      w.tvdb.addNamesake('Codename Kaiju Ward 1900s', '2008');
      const { result: streams, lines } = await withLogs(() => w.list('series', id));
      assert.deepEqual(streams.map(s => s.name), [], 'no entry, Pulse Hunt neither: nothing to press');
      assert.ok(lines.some(l => l.includes(other.title) && l.includes('"Codename Kaiju Ward 1900s" (TVDB)')), 'the list says why');
      assert.equal(grabbed(w, other.tag), 0);
    }),
  },
  {
    name: "at play: Casualty's case lists the other show's episode at once, marked, and a press skips it: nothing plays",
    run: w => withSetting(w, 'at-play', async () => {
      const { id, sources: [other] } = offerShow(w, 'Codename Kaiju Clinic', [{ tag: 'clinic1900s', title: 'Codename.Kaiju.Clinic.1900s.S01E02.WEBRip.x264-ION10' }]);
      w.tvdb.addNamesake('Codename Kaiju Clinic 1900s', '2008');
      const searched = w.tvdb.searched.length;
      const streams = await w.list('series', id);
      assert.ok(!w.tvdb.searched.slice(searched).includes('Codename Kaiju Clinic 1900s'), 'the list does not look the odd name up');
      const entry = streams.find(s => !isPlayEntry(s));
      assert.equal(entryTitle(entry), other.title, 'the list shows it');
      assert.equal(entry.title.split('\n')[0], 'CAUTION: Possible Imposter Title', 'with the mark');
      const { result: r, lines } = await withLogs(() => play(streams.find(isPlayEntry).url));
      assertFailureVideo(r);
      assert.equal(grabbed(w, other.tag), 0, 'its NZB is never fetched');
      assert.ok(lines.some(l => l.includes('skipped') && l.includes('"Codename Kaiju Clinic 1900s" (TVDB)')), `the hunt says why: ${lines.filter(l => l.includes('1900s')).join('\n')}`);
    }),
  },
  {
    name: 'at play: an odd name TVDB gives for the show is tried as a sure Source, before a healthy maybe above it',
    run: w => withSetting(w, 'at-play', async () => {
      const { id, sources: [maybe, odd] } = offerShow(w, 'Codename Kaiju Harbor', [
        { tag: 'harbormaybe', title: 'Codename Kaiju Harbor 1080p S01E02 WEB-DL', byName: true },
        { tag: 'harborodd', title: 'Kaiju.Hafen.S01E02.German.1080p.WEB.H264-CKODD' },
      ]);
      w.tvdb.addTranslation(id.split(':')[0], 'deu', 'Kaiju Hafen');
      const streams = await w.list('series', id);
      const marks = Object.fromEntries(streams.filter(s => !isPlayEntry(s)).map(s => [entryTitle(s), s.title.split('\n')[0]]));
      assert.equal(marks[odd.title], 'CAUTION: Possible Imposter Title', 'unconfirmed in the list');
      assert.ok(maybe.title in marks, `the maybe is listed: ${JSON.stringify(marks)}`);
      assert.notEqual(marks[maybe.title], 'CAUTION: Possible Imposter Title', 'the maybe fits the show: no mark');
      const { result: r, lines } = await withLogs(() => play(streams.find(isPlayEntry).url));
      assert.equal(r.status, 200);
      assertBytes(r.body, odd.media, 'the confirmed odd name plays, as a sure Source would');
      assert.ok(lines.some(l => l.includes('TVDB gives its name, "Kaiju Hafen", for the title')), 'the hunt says why it is sure');
    }),
  },
  {
    name: 'at play: an odd name no service places is tried, last, and plays when nothing else does',
    run: w => withSetting(w, 'at-play', async () => {
      const { id, sources: [odd] } = offerShow(w, 'Codename Kaiju Pier', [{ tag: 'pierodd', title: 'Kaiju.Mole.S01E02.1080p.WEB.H264-CKPIER' }]);
      const streams = await w.list('series', id);
      const { result: r, lines } = await withLogs(() => play(streams.find(isPlayEntry).url));
      assert.equal(r.status, 200);
      assertBytes(r.body, odd.media, 'it plays');
      assert.ok(lines.some(l => l.includes(odd.title) && l.includes('stays unsure')), 'the hunt says it stays unsure');
    }),
  },
  {
    name: "at play: with TVDB held past the title's 2 s the hunt waits no longer, and the odd name is tried as unsure",
    run: w => withSetting(w, 'at-play', async () => {
      const { id, sources: [odd] } = offerShow(w, 'Codename Kaiju Quay', [{ tag: 'quayodd', title: 'Kaiju.Kai.S01E02.1080p.WEB.H264-CKQUAY' }]);
      const streams = await w.list('series', id);
      w.tvdb.holdSearch(5000);
      try {
        const at = Date.now();
        const { result: r, lines } = await withLogs(() => play(streams.find(isPlayEntry).url));
        const ms = Date.now() - at;
        assert.equal(r.status, 200);
        assertBytes(r.body, odd.media, 'it plays');
        assert.ok(ms < 4500, `the press waited ${ms} ms: the lookup gave up at the title's 2 s, not TVDB's 5 s`);
        assert.ok(lines.some(l => l.includes(odd.title) && l.includes('stays unsure')), 'the hunt says it stays unsure');
      } finally { w.tvdb.holdSearch(0); }
    }),
  },
  {
    // Review spec 1: each odd name's lookup has its own 2 s. The first odd name's check takes 2.5 s (its articles
    // slowed, then missing), so the second, another show's, is reached after it: it is still looked up, and skipped.
    name: "at play: an odd name reached more than 2 s after the hunt's first lookup is still looked up, and skipped",
    run: w => withSetting(w, 'at-play', () => oneAtATime(w, async () => {
      const { id, sources: [slow, other] } = offerShow(w, 'Codename Kaiju Ward Two', [
        { tag: 'wardtwoslow', title: 'Kaiju.Ward.Mystery.S01E02.1080p.WEB.H264-CKSLOW', dead: true },
        { tag: 'wardtwo1900s', title: 'Codename.Kaiju.Ward.Two.1900s.S01E02.WEBRip.x264-ION10' },
      ]);
      w.tvdb.addNamesake('Codename Kaiju Ward Two 1900s', '2008');
      w.news.slow('wardtwoslow-', 2500);
      try {
        const streams = await w.list('series', id);
        const { result: r, lines } = await withLogs(() => play(streams.find(isPlayEntry).url));
        assertFailureVideo(r);
        assert.equal(grabbed(w, other.tag), 0, 'the other show\'s episode is never grabbed');
        assert.ok(grabbed(w, slow.tag) >= 1, 'the first odd name was tried');
        assert.ok(lines.some(l => l.includes('skipped') && l.includes('"Codename Kaiju Ward Two 1900s" (TVDB)')), 'the hunt says why');
      } finally { w.news.slow('wardtwoslow-', 0); }
    })),
  },
  {
    // Review spec 6: before the list, an answer that comes after the list's 2 s still reaches the hunt, which looks the
    // unsure name up again (the lookup remembers the request under way): another show's episode is skipped.
    name: "before the list: an answer that comes after the list's 2 s reaches the hunt, which skips another show's episode",
    run: w => withSetting(w, 'before-list', async () => {
      const { id, sources: [other] } = offerShow(w, 'Codename Kaiju Late Ward', [{ tag: 'lateward1900s', title: 'Codename.Kaiju.Late.Ward.1900s.S01E02.WEBRip.x264-ION10' }]);
      w.tvdb.addNamesake('Codename Kaiju Late Ward 1900s', '2008');
      w.tvdb.holdSearch(3000);
      try {
        const { result: r, lines } = await withLogs(async () => {
          const streams = await w.list('series', id);
          assert.equal(entryTitle(streams.find(s => !isPlayEntry(s))), other.title, 'no answer in the list\'s 2 s: listed, unsure');
          return play(streams.find(isPlayEntry).url);
        });
        assertFailureVideo(r);
        assert.equal(grabbed(w, other.tag), 0, 'never grabbed');
        assert.ok(lines.some(l => l.includes('skipped') && l.includes('"Codename Kaiju Late Ward 1900s" (TVDB)')), 'the hunt says why');
      } finally { w.tvdb.holdSearch(0); }
    }),
  },
  {
    // Review spec 2: a clicked list entry that fails walks on down the list; at play, the other show's episode below it
    // is looked up before it is tried, and skipped.
    name: "at play: a clicked entry that fails walks on, and skips another show's episode below it: nothing plays",
    run: w => withSetting(w, 'at-play', async () => {
      const { id, sources: [right, other] } = offerShow(w, 'Codename Kaiju Pick Ward', [
        { tag: 'pickright', title: 'Codename.Kaiju.Pick.Ward.S01E02.1080p.WEB.H264-CKRIGHT', dead: true },
        { tag: 'pick1900s', title: 'Codename.Kaiju.Pick.Ward.1900s.S01E02.WEBRip.x264-ION10' },
      ]);
      w.tvdb.addNamesake('Codename Kaiju Pick Ward 1900s', '2008');
      const streams = await w.list('series', id);
      const entry = streams.find(s => !isPlayEntry(s) && entryTitle(s) === right.title);
      const { result: r, lines } = await withLogs(() => play(entry.url));
      assertFailureVideo(r);
      assert.equal(grabbed(w, other.tag), 0, 'the other show\'s episode is never grabbed');
      assert.ok(lines.some(l => l.includes('Skipped') && l.includes('"Codename Kaiju Pick Ward 1900s" (TVDB)')), `the walk says why: ${lines.filter(l => l.includes('1900s')).join('\n')}`);
    }),
  },
  {
    // Review spec 2: at play, a click on the other show's episode itself is looked up before it is tried.
    name: "at play: a click on another show's episode itself is looked up first, and skipped: nothing plays",
    run: w => withSetting(w, 'at-play', async () => {
      const { id, sources: [other] } = offerShow(w, 'Codename Kaiju Click Ward', [{ tag: 'click1900s', title: 'Codename.Kaiju.Click.Ward.1900s.S01E02.WEBRip.x264-ION10' }]);
      w.tvdb.addNamesake('Codename Kaiju Click Ward 1900s', '2008');
      const streams = await w.list('series', id);
      const entry = streams.find(s => !isPlayEntry(s));
      const { result: r } = await withLogs(() => play(entry.url));
      assertFailureVideo(r);
      assert.equal(grabbed(w, other.tag), 0, 'never grabbed');
    }),
  },
];

try {
  const w = await createPlayTimeWorld({ root, listen });
  const results = [];
  for (const s of scenarios) {
    try { results.push({ name: s.name, status: 'pass', seen: await s.run(w) }); } catch (e) { results.push({ name: s.name, status: 'fail', error: String(e?.stack || e) }); }
  }
  Object.assign(report, { status: results.every(r => r.status === 'pass') ? 'pass' : 'fail', results });
} catch (e) { Object.assign(report, { status: 'fail', error: String(e?.stack || e) }); }
fs.writeFileSync(output, JSON.stringify(report, null, 2));
console.log('INTEGRATION RESULT', JSON.stringify(report));
for (const s of servers) s.closeAllConnections();
process.exit(report.status === 'pass' ? 0 : 1);

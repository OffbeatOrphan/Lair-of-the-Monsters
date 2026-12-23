// A play with the Yamata Reactor as the Backend, from a press to its video: the Reactor's own prepare is the
// Play-time check, and the Go Distributor, whose program is in the image too, is never asked.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/kaiju-play.test.ts
import { after, test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import { redirectConfigDir } from './redirect-config.ts';
import { captureLogs } from './capture-logs.ts';
import { badSource, standInReactor, until, type PrepareAnswer } from './stand-in-reactor.ts';

redirectConfigDir('ck-kaiju-play-');
process.env.BACKEND_ID = 'kaiju';
// As today's image has it: the Go program is there and AltMount is built in.
process.env.ALTMOUNT_BUILT_IN = 'true';
process.env.KAIJU_DISTRIBUTOR_BIN = process.execPath;
const { createKaijuBackend, setKaijuBackendForTests } = await import('../../src/backends/index.ts');
const { distributor } = await import('../../src/distributor/index.ts');
const { config, configData } = await import('../../src/config/index.ts');
const { enabledHealthCheckProviders } = await import('../../src/play/playTimeCheck.ts');
const { prepareStream } = await import('../../src/play/streamHandler.ts');
const { getSessionPromise, playEntryFromCandidates } = await import('../../src/play/playEntry.ts');
const { makePlayContext } = await import('../../src/play/playContext.ts');
const { recall } = await import('../../src/play/sourceMemory.ts');
const { parseStepLine } = await import('../../src/utils/stepTiming.ts');

configData.healthChecks = { providers: [{ id: 'p', name: 'P', host: '127.0.0.1', port: 9, useTLS: false, username: 'u', password: 'p', enabled: true, type: 'pool', connections: 10 }] } as typeof configData.healthChecks;

const indexer = http.createServer((req, res) => {
  res.end(`<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><file poster="p" date="1" subject="&quot;a.mkv&quot; yEnc (1/1)"><groups><group>g</group></groups><segments><segment bytes="100" number="1">${req.url?.slice(1)}@x</segment></segments></file></nzb>`);
});
await new Promise<void>(done => indexer.listen(0, '127.0.0.1', done));
const nzbUrl = (id: string) => `http://127.0.0.1:${(indexer.address() as AddressInfo).port}/${id}.nzb`;

const answers = new Map<string, PrepareAnswer>();
const reactor = await standInReactor(asked => answers.get(asked.release.title) ?? {});
setKaijuBackendForTests(createKaijuBackend({ socketPath: reactor.socketPath, getProviders: () => [] }));
after(() => { reactor.close(); indexer.close(); });

const film = (title: string, answer: PrepareAnswer = {}) => { answers.set(title, answer); return { nzbUrl: nzbUrl(title), title, indexerName: 'I' }; };
const preparesOf = (title: string) => reactor.prepares.filter(p => p.release.title === title);
const steps = (logs: string, step: string) => logs.split('\n').map(parseStepLine).filter(r => r?.step === step).map(r => r as Record<string, unknown>);

test('the Go Distributor is not in use, and no health-check connection is opened beside the Reactor\'s', () => {
  assert.equal(distributor.inUse(), false);
  assert.deepEqual(enabledHealthCheckProviders(), []);
});

test('a clicked Source plays: the Reactor\'s prepare is its check, and the hand-off finds it made', async () => {
  const source = film('Clicked.Film.2024', { archiveKind: 'rar' });
  let video: Awaited<ReturnType<typeof prepareStream>> | undefined;
  const logs = await captureLogs(async () => { video = await prepareStream(source); });
  assert.match(video!.videoPath, /^f-/);
  assert.deepEqual(preparesOf(source.title).map(p => p.libraryHit), [false, true]);
  const checks = steps(logs, 'play_check');
  assert.equal(checks.length, 1);
  assert.deepEqual([checks[0].ok, checks[0].status, checks[0].archive_kind, checks[0].gate_ms], [true, 'verified_stored', 'rar', 20], 'the check\'s line has the numbers of the real work');
  const waits = steps(logs, 'import_wait');
  assert.equal(waits.length, 1, 'one import_wait line a play');
  assert.deepEqual([waits[0].archive_kind, waits[0].library_hit, waits[0].gate_ms], ['rar', true, undefined]);
});

test('a Source the Reactor calls bad is dead, how far is the Reactor\'s word, and one it could not judge is not', async () => {
  const failure = (source: ReturnType<typeof film>) => prepareStream(source).then(() => assert.fail('it played'), (e: Error & { isBadSource?: boolean; isEpisodeSpecific?: boolean }) => e);
  const dead = await failure(film('Dead.Film.2024', badSource('missing_articles')));
  assert.deepEqual([dead.isBadSource, dead.isEpisodeSpecific], [true, false]);
  const episode = await failure(film('Pack.S01', badSource('no_episode', { episodeOnly: true })));
  assert.deepEqual([episode.isBadSource, episode.isEpisodeSpecific], [true, true]);
  const alone = await failure(film('Holed.Film.2024', badSource('nzb_hole', { sourceOnly: true, hole: { file: 'a.r03' } })));
  assert.equal(alone.name, 'SourceOnlyError', 'one indexer\'s NZB alone');
  const busy = await failure(film('Busy.Film.2024', { status: 503, body: { error: 'busy', isBadSource: false, sourceOnly: false, episodeOnly: false, reason: 'busy' } }));
  assert.notEqual(busy.isBadSource, true);
});

test('a press of the Play entry plays, and the checks it no longer needs stop in the Reactor', async () => {
  const dead = film('Entry.Dead.2024', badSource('missing_articles'));
  const good = film('Entry.Good.2024', { durationSec: 6000 });
  const slow = film('Entry.Slow.2024', 'never');
  const play = makePlayContext({ manifestKey: 'test', type: 'movie', imdbId: 'tt9000001' });
  const logs = await captureLogs(async () => {
    const settings = { ...(config.play as unknown as Parameters<typeof playEntryFromCandidates>[2]), candidateCount: 3 };
    const ended = playEntryFromCandidates(play, [dead, good, slow].map(s => ({ ...s, size: 1000 })) as Parameters<typeof playEntryFromCandidates>[1], settings);
    const video = await getSessionPromise(play.sessionKey)!;
    await ended;
    assert.equal(video.offered?.[0], 'Entry.Good.2024.mkv');
    await until(() => reactor.cancelled.length > 0, 'the check still under way is stopped');
  });
  assert.deepEqual(reactor.cancelled, preparesOf(slow.title).map(p => p.jobId));
  assert.equal(steps(logs, 'play_check').some(s => s.title === slow.title), false, 'a check that was stopped answered nothing: no line');
  assert.ok(recall(dead, play).dead);
  assert.equal(recall(slow, play).dead, undefined);
});

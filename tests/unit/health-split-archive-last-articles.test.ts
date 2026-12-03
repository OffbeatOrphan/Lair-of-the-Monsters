// #599: a split archive whose part has lost its last article is blocked by the
// Health check. AltMount sizes every part of a split archive by its last article
// (`failed to fetch last segment yEnc part size`), and a part it cannot size is
// dropped, so the archive cannot be opened whole (Monty Python, 2026-12-03: a
// 353-part FraMeSToR 7z, `.7z.063`'s last article gone, refused at import after
// the 3-article sample had passed it). So the check STATs every part's last
// article, besides the first articles of up to 7 parts.
// Goes through the health-check pipeline the Play-time check calls, on real
// stored archives (tests/fixtures/archives/make.sh) and the fake news server.
// Run: npm run test:unit
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { configData } from '../../src/config/index.ts';
import { performHealthCheck } from '../../src/health/index.ts';
import { checkSource } from '../../src/play/playTimeCheck.ts';
import { captureLogs } from './capture-logs.ts';
import { archiveFixture, nzbWithNews, type F } from './health-nzb.ts';

const savedHealthChecks = configData.healthChecks;
after(() => { configData.healthChecks = savedHealthChecks; });

/** Health-check one NZB as the Play-time check does. */
async function check(files: F[], gone: Array<[string, number]> = []) {
  const { url, provider, state } = await nzbWithNews([...files, { name: 'Movie.par2' }], { gone });
  const result = await performHealthCheck(url, [provider], 'test-agent', { archiveInspection: true, sampleCount: 3 });
  return { result, stats: state.stats };
}

/** A fixture posted under `name`, cut into three articles. */
const fx = (fixture: string, name = fixture): F => ({ name, segs: 3, data: archiveFixture(fixture) });
// The part that loses its last article: a middle one of the RAR5 set; the last one of the 7z, because these 7z
// volumes are 1 KB, so reading the 7z's end header goes through every earlier part and already finds a gap there (a
// real split 7z of 60 GB reads only its last part's tail, which is how Monty Python's `.7z.063` got past).
const sets: Array<[string, F[], number]> = [
  ['a stored 7z split in volumes', [1, 2, 3, 4].map(i => fx(`stored-split.7z.00${i}`)), 3],
  ['a stored RAR5 set', [1, 2, 3, 4].map(i => fx(`rar5-stored.part${i}.rar`)), 2],
];

for (const [what, files, part] of sets) {
  test(`${what} whose part has lost its last article is blocked`, async () => {
    const { result } = await check(files, [[files[part].name, 3]]);
    assert.equal(result.status, 'blocked', result.message);
    assert.equal(result.playable, false);
  });

  test(`${what} that is whole is still verified as a stored archive`, async () => {
    const { result } = await check(files);
    assert.equal(result.status, 'verified_stored', result.message);
  });
}

// The first articles of up to 7 parts are sampled, not 3 (#599): with 3, a 4-part set's last part was never asked.
test('a stored RAR5 set whose fourth part has lost its first article is blocked', async () => {
  const files = [1, 2, 3, 4].map(i => fx(`rar5-stored.part${i}.rar`));
  const { result } = await check(files, [[files[3].name, 1]]);
  assert.equal(result.status, 'blocked', result.message);
});

// The same through the Play-time check's own call (checkSource), its fake news server the one health-check provider.
test('the Play-time check blocks a split 7z whose last part has lost its last article, and passes it whole', async () => {
  const files = [1, 2, 3, 4].map(i => fx(`stored-split.7z.00${i}`));
  const play = async (gone: Array<[string, number]>) => {
    const { url, provider } = await nzbWithNews([...files, { name: 'Movie.par2' }], { gone });
    configData.healthChecks = { ...savedHealthChecks, providers: [provider] } as typeof savedHealthChecks;
    let result!: Awaited<ReturnType<typeof checkSource>>;
    await captureLogs(async () => { result = await checkSource({ nzbUrl: url, title: 'Movie', indexerName: 'Parity' }); });
    return result;
  };
  assert.equal((await play([[files[3].name, 3]])).status, 'blocked');
  assert.equal((await play([])).status, 'verified_stored');
});

// #599: a split archive whose part has lost its last article is blocked by the
// Health check. AltMount sizes every part of a split archive by its last article
// (`failed to fetch last segment yEnc part size`), and a part it cannot size is
// dropped, so the archive cannot be opened whole (Monty Python, 2026-12-03: a
// 353-part FraMeSToR 7z, `.7z.063`'s last article gone, refused at import after
// the 3-article sample had passed it). So the Health check STATs every last
// article of the set it reads, besides the first articles of up to 7 parts.
// Goes through the Health check's pipeline (performHealthCheck) and its call
// before a play (checkSource), on real stored archives
// (tests/fixtures/archives/make.sh) and the fake news server.
// Run: npm run test:unit
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import { configData } from '../../src/config/index.ts';
import { performHealthCheck } from '../../src/health/index.ts';
import { checkSource } from '../../src/play/playTimeCheck.ts';
import { captureLogs } from './capture-logs.ts';
import { archiveFixture, nzbWithNews, type F, type MissingArticle } from './health-nzb.ts';

const savedHealthChecks = configData.healthChecks;
after(() => { configData.healthChecks = savedHealthChecks; });

/** The NZB of `files` (and a par2 file), with its fake news server. */
const posted = (files: F[], missingArticles: MissingArticle[] = []) =>
  nzbWithNews([...files, { name: 'Movie.par2' }], { missingArticles });

/** The Health check's pipeline on one NZB. */
async function check(files: F[], missingArticles: MissingArticle[] = []) {
  const { url, provider } = await posted(files, missingArticles);
  return performHealthCheck(url, [provider], 'test-agent', { archiveInspection: true, sampleCount: 3 });
}

/** A fixture posted under `name`, cut into three articles. */
const fx = (fixture: string, name = fixture): F => ({ name, segs: 3, data: archiveFixture(fixture) });
const sevenZip = () => [1, 2, 3, 4].map(i => fx(`stored-split.7z.00${i}`));
const rar5 = (name = (i: number) => `rar5-stored.part${i}.rar`) => [1, 2, 3, 4].map(i => fx(`rar5-stored.part${i}.rar`, name(i)));
/** Its last article (the third) of the set's part `i` (from 0). */
const lastOf = (files: F[], i: number): MissingArticle => ({ file: files[i].name, segment: 3 });

// The part that loses its last article: a middle one of the RAR5 set; the last one of the 7z, because these 7z
// volumes are 1 KB, so reading the 7z's end header goes through every earlier part and already finds a gap there (a
// real split 7z of 60 GB reads only its last part's tail, which is how Monty Python's `.7z.063` got past).
for (const [what, files, part] of [['a stored 7z split in volumes', sevenZip(), 3], ['a stored RAR5 set', rar5(), 2]] as const) {
  test(`${what} whose part has lost its last article is blocked`, async () => {
    const result = await check(files, [lastOf(files, part)]);
    assert.equal(result.status, 'blocked', result.message);
    assert.equal(result.playable, false);
  });

  test(`${what} that is whole is still verified as a stored archive`, async () => {
    const result = await check(files);
    assert.equal(result.status, 'verified_stored', result.message);
  });
}

// The first articles of up to 7 parts are sampled, not 3 (#599): with 3, a 4-part set's last part was never asked.
test('a stored RAR5 set whose fourth part has lost its first article is blocked', async () => {
  const files = rar5();
  const result = await check(files, [{ file: files[3].name, segment: 1 }]);
  assert.equal(result.status, 'blocked', result.message);
});

// Only the set the Health check reads is asked about: another set of the NZB (a pack's other episode, here larger)
// whose part has lost its last article does not block it.
test("another, larger set's part that has lost its last article does not block the set the Health check reads", async () => {
  const checked = rar5(i => `Show.S01E01.part${i}.rar`);
  const other = [1, 2, 3, 4, 4].map((v, i) => fx(`rar5-stored.part${v}.rar`, `Show.S01E02.part${i + 1}.rar`));
  const result = await check([...checked, ...other], [lastOf(other, 2)]);
  assert.equal(result.status, 'verified_stored', result.message);
});

// The same through the Health check's call before a play (checkSource), its fake news server the one provider.
test('the Health check before a play blocks a split 7z whose last part has lost its last article, and passes it whole', async () => {
  const files = sevenZip();
  const play = async (missingArticles: MissingArticle[]) => {
    const { url, provider } = await posted(files, missingArticles);
    configData.healthChecks = { ...savedHealthChecks, providers: [provider] } as typeof savedHealthChecks;
    let result!: Awaited<ReturnType<typeof checkSource>>;
    await captureLogs(async () => { result = await checkSource({ nzbUrl: url, title: 'Movie', indexerName: 'Parity' }); });
    return result;
  };
  assert.equal((await play([lastOf(files, 3)])).status, 'blocked');
  assert.equal((await play([])).status, 'verified_stored');
});

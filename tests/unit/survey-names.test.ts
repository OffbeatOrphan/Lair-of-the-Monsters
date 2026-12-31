// By which names a Survey asks (src/survey/surveyList.ts): the main one first, and the title's other names only when no
// indexer had anything sure, each once.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/survey-names.test.ts
import './own-config.ts';
import { test, after } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { configData } from '../../src/config/index.ts';
import type { SearchContext } from '../../src/addon/searchOrchestrator.ts';
import type { OtherNames } from '../../src/anime/otherNames.ts';
import { clearKeptSearches } from '../../src/indexers/searchCache.ts';
import { surveyTitle } from '../../src/survey/surveyList.ts';

let log: string[] = [];
let has: { at: string; by: string; release: string } | undefined;
const server = http.createServer((req, res) => {
  const u = new URL(req.url!, 'http://x'), at = u.pathname.split('/')[1], by = u.searchParams.get('q') ?? 'ID';
  log.push(`${at}: ${by}`);
  const found = has?.at === at && has.by === by ? `<item><title>${has.release}</title><link>http://x/${at}.nzb</link><size>4000000000</size></item>` : '';
  res.end(`<rss><channel>${found}</channel></rss>`);
});
await new Promise<void>(r => server.listen(0, '127.0.0.1', () => r()));
const base = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
after(() => { server.closeAllConnections(); server.close(); });
configData.indexers = ['Main', 'Spare'].map((name, i) => ({ name, url: `${base}/${name}`, apiKey: 'k', enabled: true, local: true, backup: i === 1 })) as never;

const names = (...list: [string, 'asked' | 'short' | 'proof'][]): OtherNames => ({ atOnce: true, list: list.map(([name, ask]) => ({ name, ask, from: 'tmdb' as const })) });
const film = { type: 'movie', imdbId: 'kitsu:1', title: 'Quokka Returns', year: '2023' } as unknown as SearchContext;
async function asks(ctx: SearchContext, found?: typeof has) {
  log = []; has = found;
  clearKeptSearches();
  const { found: came } = await surveyTitle(ctx, { holdsSure: f => f.length > 0 });
  return { log, came: came.length };
}

test('a title found on the first try is asked by no other name', async () => {
  const r = await asks({ ...film, otherNames: names(['Quokkan Paluu', 'asked']) }, { at: 'Main', by: 'Quokka Returns 2023', release: 'Quokka.Returns.2023.1080p.WEB-DL-GRP' });
  assert.deepEqual(r, { log: ['Main: Quokka Returns 2023'], came: 1 });
});

test('the other names come after every indexer had the main one, each spelling once, until the first find', async () => {
  const otherNames = names(['Quokkan Paluu', 'asked'], ['Quokka returns', 'asked'], ['QuokkaR', 'short'], ['Only Proof', 'proof']);
  const main = ['Main: Quokka Returns 2023', 'Spare: Quokka Returns 2023'];
  assert.deepEqual((await asks({ ...film, otherNames })).log,
    [...main, 'Main: Quokkan Paluu 2023', 'Main: QuokkaR 2023', 'Spare: Quokkan Paluu 2023', 'Spare: QuokkaR 2023']);
  assert.deepEqual(await asks({ ...film, otherNames }, { at: 'Main', by: 'Quokkan Paluu 2023', release: 'Quokkan.Paluu.2023.1080p.WEB-DL-GRP' }),
    { log: [...main, 'Main: Quokkan Paluu 2023'], came: 1 });
});

test('a show: a season by each name, a short name by the air date, and not again', async () => {
  const show = { type: 'series', imdbId: 'kitsu:2', title: 'Late Quokka', season: 2, episode: 3, episodeAired: '2026-02-03' } as unknown as SearchContext;
  const { log: asked } = await asks({ ...show, otherNames: names(['Quokkan Ilta', 'asked'], ['Quokka', 'short'], ['LateQ', 'short']) });
  assert.deepEqual(asked.filter(l => l.startsWith('Main')),
    ['Main: Late Quokka S02', 'Main: Quokka 2026.02.03', 'Main: Quokkan Ilta S02', 'Main: LateQ 2026.02.03']);
});

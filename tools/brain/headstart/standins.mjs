// The stand-in world of the Head start recorder (#1035), on loopback: four fake indexers, fake TMDB, Cinemeta and AniList,
// and a fake news server. Started by standins.py with its settings as one argument (JSON):
//   keys       {slug: the key it asks for}      tmdbKey
//   delays     {slug: ms before each answer}
//   limit      {slug, search | download: n}     its n-th such request gets "limit reached", once
//   error      {slug, search: n}                its n-th search gets HTTP 500, once
//   page       {slug, search | download: n}     its first n such requests get a web page with status 200
//   alone      [n, ...]                          the n-th titles searched for are on one indexer only
//   uploads    n (4; at most 10)                 how many uploads of a title each indexer has
//   maybes     n (0)                             so many of an indexer's uploads are maybes (below)
//   newsDown   n                                the news server refuses the first n logins
//   today      YYYY-MM-DD                        the day the daily shows' episodes lead up to
// Prints one line, {indexers: {slug: port}, hosts: {host: port}, news: port}, and ends when its stdin does.
// GET /_seen on an indexer tells what it was asked: {searches, downloads, titles}.
//
// The titles are made up: CATALOG of them per kind of draw.py, TMDB id and IMDb id from the kind and the number. Each
// indexer has `uploads` uploads of a title, one of them the same upload on all four; what is wrong with an upload goes by its
// number (faultOf): most are healthy, some have a password, a piece missing on the news server, a hole in one indexer's
// NZB, an NZB that is no XML, or a link that is gone.
//
// A maybe's name has its tags before the year or the episode, or no year, and only a search by name finds it (one found by
// ID too would be sure). Each indexer's last `maybes` uploads are maybes. Of a third of the titles the first indexer knows no
// ID, lacks the shared upload and has one sure upload, the rest maybes: a list it sends out has maybes among its first
// tries. Half of the maybes hold a video whose name does fit: their check makes them sure.
import fs from 'node:fs';
import http from 'node:http';
import { startFakeNntp } from '../../../tests/integration/parity/fake-nntp.mjs';

const set = JSON.parse(process.argv[2]);
const CATALOG = 60, PAGE = 20;
const OWN = (set.uploads ?? 4) - 1; // of a title's uploads on an indexer, those only it has
const FIRST = ['Amber', 'Bitter', 'Copper', 'Distant', 'Eastern', 'Fallen', 'Golden', 'Hollow', 'Iron', 'Jagged', 'Kindred', 'Lonely', 'Marble', 'Northern', 'Outer', 'Paper', 'Quiet', 'Rusty', 'Silver', 'Twisted'];
const SECOND = ['Harbor', 'Meadow', 'Lantern', 'Orchard', 'Compass', 'Bridge', 'Canyon', 'Feather', 'Garden', 'Island', 'Mirror', 'Window', 'Valley', 'Saddle', 'Ribbon', 'Pebble', 'Thunder', 'Whistle', 'Anchor', 'Blanket', 'Candle', 'Dagger', 'Engine', 'Forest'];
const KINDS = [
  { kind: 'popular-film', year: 2024 }, { kind: 'popular-episode', year: 2021, tv: true }, { kind: 'rare-film', year: 1991 },
  { kind: 'rare-episode', year: 1999, tv: true }, { kind: 'foreign', year: 2019 }, { kind: 'anime', year: 2022, tv: true },
  { kind: 'remake', year: 2018 }, { kind: 'daily', year: 2020, tv: true },
];
const titles = KINDS.flatMap((k, i) => [...Array(CATALOG).keys()].map(n => {
  const at = i * CATALOG + n, id = (i + 1) * 1000 + n;
  const name = `${FIRST[at % 20]} ${SECOND[Math.floor(at / 20)]}`;
  return { ...k, id, imdb: `tt9${String(id).padStart(6, '0')}`, name, date: `${k.year}-03-0${1 + (n % 9)}`, episodes: k.kind === 'daily' ? 150 : 10 };
}));
const byId = new Map(titles.map(t => [t.id, t])), byImdb = new Map(titles.map(t => [t.imdb, t]));
const day = back => new Date(Date.parse(set.today) - back * 86_400_000).toISOString().slice(0, 10);
const airDate = (t, e) => (t.kind === 'daily' ? day(t.episodes - e) : `${t.year}-04-${String(e).padStart(2, '0')}`);

const listen = handler => new Promise(done => {
  const s = http.createServer(handler);
  s.listen(0, '127.0.0.1', () => done(s.address().port));
});
const json = (res, status, body) => { res.writeHead(status, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(body)); };

// ---------------------------------------------------------------------------------------------- TMDB, Cinemeta, AniList

const listed = t => (t.tv
  ? { id: t.id, name: t.name, original_name: t.name, first_air_date: t.date, genre_ids: t.kind === 'anime' ? [16] : [], original_language: t.kind === 'anime' ? 'ja' : 'en', origin_country: [t.kind === 'anime' ? 'JP' : 'US'] }
  : { id: t.id, title: t.name, original_title: t.kind === 'foreign' ? `Le ${t.name}` : t.name, release_date: t.date, vote_count: 900, genre_ids: [], original_language: t.kind === 'foreign' ? 'fr' : 'en' });
const seasonOf = t => ({ season_number: 1, episode_count: t.episodes, air_date: airDate(t, 1) });
const episodeOf = (t, e) => ({ season_number: 1, episode_number: e, name: `Part ${e}`, air_date: airDate(t, e), runtime: 45 });
const PARTS = { alternative_titles: t => (t.tv ? { results: [] } : { titles: [] }), translations: () => ({ translations: [] }), release_dates: () => ({ results: [] }), external_ids: t => ({ imdb_id: t.imdb }) };

function kindOfList(path, q) {
  if (path === '/movie/popular') return 'popular-film';
  if (path === '/tv/popular') return 'popular-episode';
  if (path === '/discover/movie') return q.get('with_original_language') ? 'foreign' : q.get('primary_release_date.lte') || q.get('vote_count.lte') ? 'rare-film' : 'remake';
  if (path === '/discover/tv') return q.get('with_genres') === '16' ? 'anime' : q.get('with_genres') === '10767' ? 'daily' : 'rare-episode';
  return undefined;
}

function tmdb(req, res) {
  const u = new URL(req.url, 'http://tmdb'), q = u.searchParams, path = u.pathname.replace(/^\/3/, '');
  if (q.get('api_key') !== set.tmdbKey) return json(res, 401, { status_code: 7 });
  const kind = kindOfList(path, q);
  if (kind) {
    const page = Number(q.get('page') ?? 1), of = titles.filter(t => t.kind === kind);
    return json(res, 200, { page, total_pages: CATALOG / PAGE, results: of.slice((page - 1) * PAGE, page * PAGE).map(listed) });
  }
  const find = /^\/find\/(tt\d+)$/.exec(path);
  if (find) {
    const t = byImdb.get(find[1]);
    return json(res, 200, { movie_results: t && !t.tv ? [listed(t)] : [], tv_results: t?.tv ? [listed(t)] : [] });
  }
  const search = /^\/search\/(movie|tv)$/.exec(path);
  if (search) {
    const of = titles.filter(t => !!t.tv === (search[1] === 'tv') && t.name.toLowerCase() === (q.get('query') ?? '').toLowerCase());
    const older = of.filter(t => t.kind === 'remake').map(t => ({ ...listed(t), id: t.id + 500_000, release_date: '1974-05-01' }));
    return json(res, 200, { results: [...of.map(listed), ...older] });
  }
  const m = /^\/(movie|tv)\/(\d+)(?:\/(.+))?$/.exec(path), t = m && byId.get(Number(m[2]));
  if (!t || !!t.tv !== (m[1] === 'tv')) return json(res, 404, { status_code: 34 });
  if (!m[3]) {
    const more = Object.fromEntries((q.get('append_to_response') ?? '').split(',').filter(p => PARTS[p]).map(p => [p, PARTS[p](t)]));
    return json(res, 200, { ...listed(t), ...(t.tv ? { seasons: [seasonOf(t)], episode_run_time: [45] } : { runtime: 100, imdb_id: t.imdb }), ...more });
  }
  if (PARTS[m[3]]) return json(res, 200, { id: t.id, ...PARTS[m[3]](t) });
  const s = /^season\/1(?:\/episode\/(\d+))?$/.exec(m[3]);
  if (!s || Number(s[1] ?? 1) > t.episodes) return json(res, 404, { status_code: 34 });
  return json(res, 200, s[1] ? episodeOf(t, Number(s[1])) : { ...seasonOf(t), episodes: [...Array(t.episodes).keys()].map(i => episodeOf(t, i + 1)) });
}

function cinemeta(req, res) {
  const m = /^\/meta\/(movie|series)\/(tt\d+)\.json$/.exec(new URL(req.url, 'http://cinemeta').pathname), t = m && byImdb.get(m[2]);
  if (!t) return json(res, 404, {});
  return json(res, 200, { meta: {
    id: t.imdb, imdb_id: t.imdb, type: m[1], name: t.name, year: String(t.year), releaseInfo: String(t.year), country: t.kind === 'anime' ? 'Japan' : 'United States',
    genres: t.kind === 'anime' ? ['Animation'] : ['Drama'], runtime: '100 min',
    ...(t.tv ? { videos: [...Array(t.episodes).keys()].map(i => ({ id: `${t.imdb}:1:${i + 1}`, season: 1, episode: i + 1, number: i + 1, name: `Part ${i + 1}`, released: `${airDate(t, i + 1)}T00:00:00.000Z` })) } : {}),
  } });
}

// ---------------------------------------------------------------------------------------------- the copies

const news = await startFakeNntp();
if (set.newsDown) news.answerLogins(...Array(set.newsDown).fill('481 Authentication failed'));
const encrypted = fs.readFileSync(new URL('../../../tests/fixtures/archives/rar5-encrypted.rar', import.meta.url));
const GROUPS = ['NTb', 'FLUX', 'SPARKS', 'AMIABLE', 'CtrlHD', 'TEPES', 'playWEB', 'DON', 'EbP', 'HONE', 'KOGi', 'EDITH', 'SMURF'];
const SLUGS = Object.keys(set.keys);
const FAULTS = ['healthy', 'password', 'healthy', 'missing', 'healthy', 'gone', 'healthy', 'hole', 'broken'];
/** What is wrong with a title's upload `n` (0: the one every indexer has, healthy). */
const faultOf = (t, n) => (n === 0 ? 'healthy' : FAULTS[(t.id + n) % FAULTS.length]);

/** The upload with this place on an indexer: 0 is on every indexer, the others on this one. */
const uploadOf = (place, i) => (i === 0 ? 0 : place * OWN + i);
/** Whether the first indexer knows the title by its name alone, with one sure upload of it. */
const unknownToFirst = t => set.maybes > 0 && t.id % 3 === 0;
const isMaybe = (t, n) => {
  if (!set.maybes || n === 0) return false;
  const place = Math.floor((n - 1) / OWN), i = (n - 1) % OWN + 1;
  return place === 0 && unknownToFirst(t) ? i > 1 : i > OWN - set.maybes;
};

const sureName = (t, episode, n) => `${t.name.replace(/ /g, '.')}.${t.tv ? `S01E${String(episode).padStart(2, '0')}` : t.year}.${tagsOf(n)}-${GROUPS[n % GROUPS.length]}`;
const tagsOf = n => `${n % 3 === 0 ? '2160p' : '1080p'}.WEB-DL.DDP5.1.H.264`;
const nameOf = (t, episode, n) => (isMaybe(t, n)
  ? `${t.name.replace(/ /g, '.')}.${tagsOf(n)}${t.tv ? `.S01E${String(episode).padStart(2, '0')}` : ''}-${GROUPS[n % GROUPS.length]}` : sureName(t, episode, n));

function nzbOf(t, episode, n, fault) {
  const name = nameOf(t, episode, n), id = k => `${t.imdb}-${episode ?? 0}-${n}-${k}@standin`;
  const file = fault === 'password' ? `${name}.rar` : `${n % 2 ? name : sureName(t, episode, n)}.mkv`;
  const ids = fault === 'password' ? [1] : [1, 2, 3];
  for (const k of ids) news.articles.set(id(k), fault === 'password' ? encrypted : Buffer.alloc(200, 0x41 + k));
  if (fault === 'missing') news.articles.delete(id(2));
  const listedIds = fault === 'hole' ? [1, 3] : ids;
  return `<?xml version="1.0" encoding="UTF-8"?>\n<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb"><head><meta type="name">${name}</meta></head>\n` +
    `<file poster="p@standin" date="1700000000" subject="[1/1] - &quot;${file}&quot; yEnc (1/${ids.length})"><groups><group>alt.binaries.standin</group></groups>` +
    `<segments>${listedIds.map(k => `<segment bytes="750000" number="${k}">${id(k)}</segment>`).join('')}</segments>${fault === 'broken' ? '' : '</file>'}</nzb>\n`;
}

// ---------------------------------------------------------------------------------------------- the indexers

const LIMIT = '<?xml version="1.0" encoding="UTF-8"?>\n<error code="500" description="Request limit reached"/>';
const PAGE_DOWN = '<html><body>Down for maintenance</body></html>';
const order = []; // the titles in the order they were first searched for

function indexer(slug, place) {
  const seen = { searches: 0, downloads: 0, titles: [] };
  const limited = what => set.limit?.slug === slug && set.limit[what] === seen[what === 'search' ? 'searches' : 'downloads'];
  const paged = what => set.page?.slug === slug && seen[what === 'search' ? 'searches' : 'downloads'] <= (set.page[what] ?? 0);
  let port;
  const answer = (req, res) => {
    const u = new URL(req.url, 'http://indexer'), q = u.searchParams;
    if (u.pathname === '/_seen') return json(res, 200, { ...seen, order });
    if (q.get('apikey') !== set.keys[slug]) { res.end('<error code="100" description="Incorrect user credentials"/>'); return undefined; }
    const xml = body => { res.writeHead(200, { 'Content-Type': 'application/xml' }); res.end(body); };
    const grab = /^\/getnzb\/(\d+)-(\d+)-(\d+)$/.exec(u.pathname);
    if (grab) {
      seen.downloads++;
      if (limited('download')) return xml(LIMIT);
      if (paged('download')) return xml(PAGE_DOWN);
      const t = byId.get(Number(grab[1])), n = Number(grab[3]), fault = faultOf(t, n);
      if (fault === 'gone') { res.writeHead(404); res.end('gone'); return undefined; }
      return xml(nzbOf(t, Number(grab[2]), n, fault));
    }
    if (q.get('t') === 'caps') return xml('<caps><searching><movie-search available="yes" supportedParams="q,imdbid"/><tv-search available="yes" supportedParams="q,imdbid,season,ep"/></searching></caps>');
    seen.searches++;
    if (limited('search')) return xml(LIMIT);
    if (paged('search')) return xml(PAGE_DOWN);
    if (set.error?.slug === slug && set.error.search === seen.searches) { res.writeHead(500); res.end('oops'); return undefined; }
    const asked = q.get('q')?.toLowerCase();
    const t = q.get('imdbid') ? byImdb.get(`tt${q.get('imdbid').replace(/^tt/, '')}`) : titles.find(o => asked?.startsWith(o.name.toLowerCase()));
    if (t && !order.includes(t.imdb)) order.push(t.imdb);
    const episode = Number(q.get('ep') ?? /S01E(\d+)/i.exec(q.get('q') ?? '')?.[1] ?? 0);
    const byName = !q.get('imdbid'), alone = place === 0 && t && unknownToFirst(t);
    const has = !t || Number(q.get('offset') ?? 0) > 0 || (t.tv && !episode) || (set.alone?.includes(order.indexOf(t.imdb) + 1) && place > 0) || (alone && !byName) ? []
      : [...Array(OWN + 1).keys()].slice(alone ? 1 : 0).map(i => uploadOf(place, i)).filter(n => byName || !isMaybe(t, n));
    const items = has.map(n => `<item><title>${nameOf(t, episode, n)}</title><link>http://127.0.0.1:${port}/getnzb/${t.id}-${episode}-${n}?apikey=${set.keys[slug]}</link>` +
      `<pubDate>${new Date(Date.parse(set.today) - (n + 3) * 86_400_000).toUTCString()}</pubDate><newznab:attr name="size" value="${(t.tv ? 2 : 8) * 1e9 + (n || 4 * OWN + 2) * 5e7}"/>` +
      `<newznab:attr name="category" value="${t.tv ? 5040 : 2040}"/>${n % 2 ? '<newznab:attr name="files" value="60"/>' : ''}</item>`).join('');
    return xml(`<rss version="2.0" xmlns:newznab="http://www.newznab.com/DTD/2010/feeds/attributes/"><channel><newznab:response offset="0" total="${has.length}"/>${items}</channel></rss>`);
  };
  return listen((req, res) => setTimeout(() => answer(req, res), set.delays?.[slug] ?? 0)).then(p => (port = p));
}

const indexers = Object.fromEntries(await Promise.all(SLUGS.map(async (slug, i) => [slug, await indexer(slug, i)])));
const hosts = {
  'api.themoviedb.org': await listen(tmdb), 'v3-cinemeta.strem.io': await listen(cinemeta),
  'graphql.anilist.co': await listen((req, res) => { req.resume(); json(res, 200, { data: { Page: { media: [] }, Media: null } }); }),
};
process.stdin.on('end', () => process.exit(0)).resume();
console.log(JSON.stringify({ indexers, hosts, news: news.port }));

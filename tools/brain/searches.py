"""Each title's searches in a check (#420, spec #425; closes #418): its distinct sure Sources and the queries it asked.

A title's **sure Sources** are counted once per (indexer, release, size) across every way that indexer was asked, from
KaijuFlow's `search` lines (dev switch on); a Source sure by one way and maybe by another is sure. The before/after
summaries read this count from the report instead of working it out again (#418: the largest `sure` of any one way,
summed, was no floor).

A title's **queries** are what the stand-in sent the indexers for it, one row per indexer and query (its pages
together), with how many results each answer held, or what stopped it, and the way the query belongs to: from the check's
request log (#426, answers/requests.jsonl, which names each request's title), or for an older check from the stand-in's
log (the requests sent while the visit was in progress) and its stored answers. A query that answered nothing has no search line (src/addon/kaijuSearch.ts writes one per way that found
something), so this table is the only place it shows. The way is read from the query: an ID parameter is `id:<kind>`;
a name is matched to the ways the title's search lines name (the visit's `ways`), else the main name is `name:main`,
a season pack `name`, and another name whose origin no line gives is `name "<name>"`.

A check's ending stores both in raw.json (`sure_sources`, `queries`); `read_check` reads a check folder as recorded, and
for a folder written before #420 works them out from its logs (KaijuFlow's, its split lines read whole, #419; the
stand-in's) and its evidence folders.

  python3 -I tools/brain/searches.py <check folder> [...] [--json]

prints the section for check folders (one from before #420 too, whose report.md has none); --json gives each title's
`label`, `sure`, `maybe`, `sure_sources` and `queries`, keyed by folder name, for the before/after summaries.
"""
import argparse
import glob
import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import indexer_standin  # noqa: E402
import searchrecord  # noqa: E402

SINCE_S = 1  # a visit's lines are read from 1 s before it started, as the check reads them (brainrun.collect_check_visit)


def sure_sources(lines):
    """{indexer: {'sure': n, 'maybe': n}} over one title's `search` lines: each distinct (release, size) of an indexer
    once, sure when any way found it sure, else maybe; a dropped result is not a Source. Indexers in the lines' order."""
    sure, maybe, asked = {}, {}, []
    for s in lines:
        if s.get('step') != 'search' or not s.get('source'):
            continue
        asked.append(s['source'])  # an indexer whose every way found nothing has 0
        for r in s.get('results') or []:
            key = (r.get('release'), r.get('size'))
            if r.get('flow') == 'sure':
                sure.setdefault(s['source'], set()).add(key)
            elif r.get('flow') == 'maybe':
                maybe.setdefault(s['source'], set()).add(key)
    out = {}
    for source in dict.fromkeys(asked):
        mine = sure.get(source, set())
        out[source] = {'sure': len(mine), 'maybe': len(maybe.get(source, set()) - mine)}
    return out


def title_sources(steps, vid, since):
    """sure_sources of one visit's `search` lines among KaijuFlow's `steps` (its id `vid` as their `ref`, from `since`, an
    ISO time, on), as the check stores it in the visit (`sure_sources`): None when there is no search line (the dev switch
    off), so 'not known' is told apart from 0."""
    return sure_sources(title_lines(steps, vid, br.parse_ts(since).timestamp())) or None


def title_lines(lines, vid, lo):
    """The `search` lines among `lines` of the visit of id `vid` from `lo` (epoch seconds) on."""
    out = []
    for s in lines:
        if s.get('step') != 'search' or s.get('ref') != vid:
            continue
        try:
            if br.parse_ts(s['t']).timestamp() < lo:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        out.append(s)
    return out


def _recorded_lines(folder):
    """KaijuFlow's step lines a check folder kept: from its logs/kaijuflow-test.log (every visit's, a line Docker split
    read whole, #419), else from its evidence folders' steps.jsonl."""
    try:
        with open(os.path.join(folder, 'logs', 'kaijuflow-test.log'), errors='replace') as f:
            return br.read_step_lines(f.read())[0]
    except OSError:
        return _evidence_lines(folder)


def _evidence_lines(folder):
    out = []
    for path in sorted(glob.glob(os.path.join(folder, 'evidence', '*', 'steps.jsonl'))):
        with open(path, errors='replace') as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
    return out


# --------------------------------------------------------------------------- the queries asked

REQUEST_RE = re.compile(r'^(RECORD|HIT|ERROR|MISS) (\S+) api (.*?)(?: -> (\d+)(?: \d+ bytes)?)?(?: wait_ms=\d+)? from=\S+ t=(\d+)$')
LIMIT_RE = re.compile(r'^LIMIT_REACHED indexer=(\S+) at=\S+ status=(\S+) api (.*?) from=\S+ t=(\d+)$')
# the parameters that do not tell one query from another: the kind of search, its category, extras and the page
NOT_QUERY = {'t', 'cat', 'extended', 'offset', 'limit', 'o', 'attrs', 'maxage', 'apikey'}
ID_WAYS = {'imdbid': 'id:imdb', 'tmdbid': 'id:tmdb', 'tvdbid': 'id:tvdb', 'tvmazeid': 'id:tvmaze'}
WAY_RE = re.compile(r'^(?:name|memory):[^:" ]+(?::([a-z]+))?(?: "(.*)")?$')
NUMBERING = {'season': 'season', 'absolute': 'number', 'own': 'number', 'date': 'date'}  # how a query writes each


def params(request):
    """[(key, value)] of a stand-in request as it logs it (`cat=2000&q=Tom & Jerry 1992&t=search`): a value may hold `&`."""
    return [tuple(p.split('=', 1)) for p in re.split(r'&(?=[A-Za-z_]+=)', request) if '=' in p]


def request_lines(lines):
    """Every search request among the stand-in's log lines: {'slug', 'request', 'kind', 'status', 't'} (`kind` RECORD,
    HIT, ERROR, MISS or LIMIT; `status` the HTTP status when the line gives one). NZB grabs are left out."""
    out = []
    for line in lines:
        line = line.strip()
        m = REQUEST_RE.match(line)
        if m:
            kind, slug, request, status, t = m.groups()
        else:
            m = LIMIT_RE.match(line)
            if not m:
                continue
            kind, (slug, status, request, t) = 'LIMIT', m.groups()
        if dict(params(request)).get('t') == 'get':
            continue
        out.append({'slug': slug, 'request': request, 'kind': kind, 'status': status, 't': int(t)})
    return out


def stored_answers(list_dirs):
    """{(slug, request): result count} over stand-in lists (each `<list>/<slug>/<sha256>.meta.json` and `.body`): the
    check's own store, or an evidence folder's `answers`. The count is the stand-in's (indexer_standin.result_count)."""
    out = {}
    for d in list_dirs:
        for meta_path in glob.glob(os.path.join(d, '*', '*.meta.json')):
            meta = br.read_json(meta_path) or {}
            request = str(meta.get('request') or '')
            if not request.startswith('api '):
                continue
            try:
                with open(meta_path[:-len('.meta.json')] + '.body', 'rb') as f:
                    out[(os.path.basename(os.path.dirname(meta_path)), request[4:])] = indexer_standin.result_count(f.read())
            except OSError:
                continue
    return out


def _key(name):
    """A name as a query and a way can both write it: accents and apostrophes gone, lower case, words only
    (`Le Fabuleux Destin d'Amélie` and `Le Fabuleux Destin dAmelie` are one name)."""
    text = unicodedata.normalize('NFKD', str(name or '')).encode('ascii', 'ignore').decode().lower()
    return ' '.join(re.findall(r'[a-z0-9]+', re.sub(r"['’`]", '', text)))


def split_query(q, film):
    """(name, numbering) of a name query: a film's year comes off; an episode's `S01E02` is `season`, `S01` a season
    pack (`pack`), a date `date`, a bare number or `E12` `number` (counted straight through, or its own cour's)."""
    if film:
        m = re.match(r'^(.*\S) (?:19|20)\d\d$', q)
        return (m.group(1) if m else q), None
    for pattern, numbering in ((r'^(.*\S) S\d+E\d+$', 'season'), (r'^(.*\S) S\d+$', 'pack'),
                               (r'^(.*\S) \d{4}[ .-]\d\d[ .-]\d\d$', 'date'), (r'^(.*\S) E?\d+$', 'number')):
        m = re.match(pattern, q)
        if m:
            return m.group(1), numbering
    return q, None


def way_of(request, visit):
    """The way a query belongs to (the module's docstring)."""
    p = dict(params(request))
    for param, way in ID_WAYS.items():
        if p.get(param):
            return way
    title = visit.get('title') or []
    film = (title[0] if title else '') == 'movie'
    main = visit.get('label') or (title[2] if len(title) > 2 else '')
    if not film:  # an episode's label is its show's name and `S23E24`
        main = re.sub(r' S\d+E\d+$', '', main)
    name, numbering = split_query(p.get('q', ''), film)
    if numbering == 'pack':
        return 'name'
    fits = []
    for way in visit.get('ways') or {}:
        m = WAY_RE.match(way)
        if m and _key(m.group(2) or main) == _key(name) and NUMBERING.get(m.group(1)) == numbering:
            fits.append(way)
    if fits:
        return ' or '.join(sorted(fits))
    if _key(name) == _key(main):
        return 'name:main' + {'season': ':season', 'date': ':date', 'number': ':absolute'}.get(numbering, '')
    return f'name "{name}"'


def query_text(request):
    """The query as the table shows it: what tells it from another (`q=Your Name. 2016`, `imdbid=5311514`)."""
    return '&'.join(f'{k}={v}' for k, v in params(request) if k not in NOT_QUERY)


def _page_result(r, answers):
    if r['kind'] == 'LIMIT':
        return 'limit reached'
    if r['kind'] == 'ERROR':
        return f"error HTTP {r['status']}"
    if r['kind'] == 'MISS':
        return 'not recorded'
    return answers.get((r['slug'], r['request']), 'not kept')


def _rows(visit, asked, names):
    """One visit's query rows from what it asked, [(slug, request, page result)] in order (_page_result, _logged_result):
    one row per indexer and query, its pages together (a page asked twice counts once, its last answer kept)."""
    groups = {}
    for slug, request, result in asked:
        mine = groups.setdefault((slug, query_text(request)), {'pages': {}, 'request': request})
        mine['pages'][dict(params(request)).get('offset') or '0'] = result
    rows = []
    for (slug, text), g in groups.items():
        results = list(g['pages'].values())
        counted = [x for x in results if isinstance(x, int)]
        others = [x for x in results if not isinstance(x, int)]
        answered = (sum(counted) if not others else
                    '; '.join(([str(sum(counted))] if counted else []) + sorted(set(others))))
        rows.append({'indexer': names.get(slug, slug), 'query': text, 'pages': len(results), 'answered': answered,
                     'way': way_of(g['request'], visit)})
    return sorted(rows, key=lambda row: row['indexer'].lower())  # stable: as asked within an indexer


def queries(visits, lines, answers, names=None):
    """Give every visit (that has a `t_start`) its `queries` from the stand-in's log: its search requests (request_lines)
    sent while it was the visit in progress, one row per indexer and query, {'indexer', 'query', 'pages', 'answered',
    'way'}; `answered` the results its pages' stored answers held (stored_answers), or what stopped a page (`not kept`,
    `error HTTP 500`, `limit reached`, `not recorded`). `names`: {slug: the indexer's name}. Rows by indexer, then as
    asked. For a check from before #426's request log."""
    names = names or {}
    marked = sorted((v for v in visits if v.get('t_start')), key=lambda v: br.parse_ts(v['t_start']))
    starts = [br.parse_ts(v['t_start']).timestamp() * 1000 for v in marked]
    asked = {id(v): [] for v in marked}
    for r in sorted(request_lines(lines), key=lambda r: r['t']):
        current = [v for v, start in zip(marked, starts) if start <= r['t']]
        if current:
            asked[id(current[-1])].append((r['slug'], r['request'], _page_result(r, answers)))
    for v in marked:
        v['queries'] = _rows(v, asked[id(v)], names)


def _logged_result(r):
    """What one page of the request log (#426: indexer_standin.request_line) got back, as the table says it."""
    if r.get('limit'):
        return 'limit reached'
    if r.get('timeout'):
        return 'timed out'
    if r.get('newznab_error'):
        return f"newznab error {r['newznab_error'].get('code') or '(no code)'}"
    if not 200 <= (r.get('status') or 0) < 300:
        return f"error HTTP {r.get('status')}"
    return r['results'] if isinstance(r.get('results'), int) else 'not kept'


def logged_queries(visits, log, names=None):
    """Give every visit its `queries` (as queries does) from the check's request log (#426, answers/requests.jsonl): each
    search request with the title it was asked for (`title`, the visit's id), what it got back and its result count. A
    request asked for a viewer's step between plays (a full check's browse) belongs to no visit."""
    names = names or {}
    for v in visits:
        vid = (v.get('title') or [None, v.get('id')])[1]
        v['queries'] = _rows(v, [(r['indexer'], r['query'], _logged_result(r)) for r in log
                                 if r.get('kind') == 'search' and r.get('title') == vid], names)


def _evidence_answers(folder):
    return sorted(glob.glob(os.path.join(folder, 'evidence', '*', 'answers')))


def _names(visits):
    """{slug: the indexer's name} from the visits' `sure_sources` and `indexer_page` steps (`NinjaCentral`)."""
    out = {}
    for v in visits:
        sources = [*(v.get('sure_sources') or {}), *(s.get('source') for s in v.get('steps') or [] if s.get('source'))]
        for source in sources:
            out.setdefault(re.sub(r'[^a-z0-9]', '', source.lower()), source)
    return out


def add_queries(visits, run_dir, list_dirs):
    """Give a check's visits their `queries`: from its request log when it kept one (#426, answers/requests.jsonl), else
    from its stand-in log (logs/standin.log) and stored answers (`list_dirs`: the store's list folder while it is still
    there, or evidence folders' answers/)."""
    log = searchrecord.read_requests(os.path.join(run_dir, searchrecord.ANSWERS, searchrecord.REQUESTS))
    if log:
        return logged_queries(visits, log, _names(visits))
    try:
        with open(os.path.join(run_dir, 'logs', 'standin.log'), errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    queries(visits, lines, stored_answers([d for d in list_dirs if d]), _names(visits))


def read_check(folder):
    """A check folder as this module reads it: its meta.json, with the visits of its raw.json. A visit stored before #420
    gets its `sure_sources` from the folder's search lines (_recorded_lines; None when there are none: the dev switch
    off), and its `queries` from its request log (#426) or logs/standin.log and the evidence folders' stored answers."""
    check = dict(br.read_json(os.path.join(folder, 'meta.json')) or {})
    check['visits'] = [dict(v) for v in (br.read_json(os.path.join(folder, 'raw.json')) or {}).get('visits') or []]
    lines = _recorded_lines(folder)
    for v in check['visits']:
        if 'sure_sources' not in v:
            v['sure_sources'] = sure_sources(title_lines(lines, v.get('id'), br.parse_ts(v['t_start']).timestamp() - SINCE_S)) or None
    old = [v for v in check['visits'] if 'queries' not in v]
    if old:
        add_queries(old, folder, _evidence_answers(folder))
    return check


def _by_indexer(counts, field):
    parts = sorted(((n[field], source) for source, n in counts.items() if n[field]), key=lambda x: (-x[0], x[1]))
    total = sum(n for n, _ in parts)
    return f"{total} ({', '.join(f'{source} {n}' for n, source in parts)})" if parts else '0'


CACHED_LIST = 'no search lines: its list came from the cache, so no search ran'
NOT_ENDED = 'no search lines: the search had not ended when its lines were read'


def why_no_search_lines(visit):
    """Why one visit holds no search line (#416). KaijuFlow writes them only with the dev switch on, and only once a
    title's whole search has ended, which can be after its `played` line when the list went out before a slower indexer
    had answered (#301). A list from the cache ran no search; with the switch on (a step line of the visit says
    `"dev": true`) the search had not ended when the check read the log; with no such line, the switch was off."""
    steps = visit.get('steps') or []
    if any(s.get('step') == 'list' and s.get('cache') == 'hit' for s in steps):
        return CACHED_LIST
    if any(s.get('dev') is True for s in steps):
        return NOT_ENDED
    return 'no search lines: the dev switch was off'


def sure_line(counts, unread=0, why=None):
    """`Sure Sources: 168 (NinjaCentral 104, DrunkenSlug 64); maybe: 18 (...).`, the most first; or why not known. With
    `unread`, the visit's step lines that could not be read (#419: `unread_steps`), it says the count may be short. `why`:
    the visit's own reason it has no search line (why_no_search_lines); the dev switch is blamed only when it says so."""
    if counts is None:
        if why in (CACHED_LIST, NOT_ENDED):
            return f'Sure Sources: not known ({why}).'
        return 'Sure Sources: not known (no search lines kept for this play: the dev switch was off, or it passed in a check from before #420).'
    short = f" {br.plural(unread, 'step line')} could not be read, so the count may be short (#419)." if unread else ''
    return f"Sure Sources: {_by_indexer(counts, 'sure')}; maybe: {_by_indexer(counts, 'maybe')}.{short}"


QUERY_HEADS = ('Indexer', 'Query', 'Pages', 'Answered', 'Way')


def _cell(x):
    return str(x).replace('|', '\\|')


def query_lines(rows):
    """The table of one title's queries, or that the stand-in sent none for it."""
    if not rows:
        return ['No query: the stand-in sent no search for this title (its list came from the cache, or no indexer was asked).']
    out = ['| ' + ' | '.join(QUERY_HEADS) + ' |', '|' + '---|' * len(QUERY_HEADS)]
    return out + ['| ' + ' | '.join(_cell(r[k]) for k in ('indexer', 'query', 'pages', 'answered', 'way')) + ' |' for r in rows]


def report_lines(check):
    """The report's section: per title, its sure Sources and the queries asked."""
    out = ['## Sources and queries', '']
    for v in check.get('visits') or []:
        out += [f"### {v.get('label')}", '', sure_line(v.get('sure_sources'), v.get('unread_steps') or 0, why_no_search_lines(v)), ''] + query_lines(v.get('queries')) + ['']
    return out


def title_json(v):
    """One visit as --json gives it: its label, its sure and maybe totals (None when not known), per indexer, and queries."""
    counts = v.get('sure_sources')
    total = (lambda field: sum(n[field] for n in counts.values())) if counts is not None else (lambda field: None)
    return {'label': v.get('label'), 'id': v.get('id'), 'sure': total('sure'), 'maybe': total('maybe'),
            'sure_sources': counts, 'queries': v.get('queries') or []}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Each title's distinct sure Sources and the queries it asked, in check folders.")
    ap.add_argument('folders', nargs='+', help='check folders (~/kaijuflow-notes/brain-runs/<folder>)')
    ap.add_argument('--json', action='store_true', help='JSON keyed by folder name, for the before/after summaries')
    args = ap.parse_args(argv)
    checks = {}
    for folder in args.folders:
        if not os.path.exists(os.path.join(folder, 'raw.json')):
            print(f'{folder} is not a check folder: it has no raw.json.')
            return 2
        checks[os.path.basename(os.path.normpath(folder))] = read_check(folder)
    if args.json:
        print(json.dumps({name: [title_json(v) for v in c['visits']] for name, c in checks.items()}, indent=1, ensure_ascii=False))
    else:
        for name, c in checks.items():
            print('\n'.join([f'# {name}', ''] + report_lines(c)))
    return 0


if __name__ == '__main__':
    sys.exit(main())

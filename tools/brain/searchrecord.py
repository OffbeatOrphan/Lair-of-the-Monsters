"""What every check keeps of its searches (#426, spec #425), so Hollywood can judge any recipe later without one search:

- `answers/<indexer>/<key>.body.gz` and `.meta.json` (and `indexer.json`): every search answer the stand-in stored, in its
  store's layout, compressed; no NZB;
- `answers/requests.jsonl`: every request the stand-in sent (indexer_standin.request_line), with the title it was asked
  for and its way as KaijuFlow's found-by names it (`way`, null when it cannot be told);
- `search-record.json`: the versions the check ran on and each played title's search (title_record).

Read by the check's ending (keep), before the check's store is deleted. formats.md, "Check folder".
"""
import gzip
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import indexer_standin  # noqa: E402

FORMAT = 1
ANSWERS = 'answers'
REQUESTS = 'requests.jsonl'
RECORD = 'search-record.json'
ID_WAYS = {'imdbid': 'id:imdb', 'tmdbid': 'id:tmdb', 'tvdbid': 'id:tvdb', 'tvmazeid': 'id:tvmaze', 'rid': 'id:tvrage',
           'traktid': 'id:trakt'}
WAY = re.compile(r'^(name|memory):([^:\s"]+)(?::([a-z]+))?(?: "(.*)")?$')
SEASON = re.compile(r'\s+S\d{1,4}(?:E\d{1,4})?$', re.I)
DATE = re.compile(r'\s+\d{4}[ .-]\d{2}[ .-]\d{2}$')
ABSOLUTE = re.compile(r'\s+E?\d{1,5}$', re.I)
YEAR = re.compile(r'\s+(?:19|20)\d\d$')
SHORT_FILM_MIN = 40  # minutes: a film this long or shorter is a short film (spec #425)
TMDB_DAILY = ('Talk', 'News')  # TMDB genres and types of a daily soup's shows ("Talk Show" as a type)


# --------------------------------------------------------------------------- soups

def soup_of(facts):
    """(soup, candidate soup or None) of a title from its TMDB facts (tmdb_facts), or None with no facts. Spec #425's seven
    soups: anime series, anime film (Japanese animation, the draw's anime), daily soup (a talk or news show), foreign
    series, foreign film (an original language other than English), series, film. The candidate soups sit inside their
    parent: mini-series (TMDB type Miniseries), animated film (Animation, not anime), short film (40 minutes or less)."""
    if not facts:
        return None
    film = facts.get('type') == 'movie'
    genres, tmdb_type = facts.get('genres') or [], facts.get('tmdb_type') or ''
    anime = 'Animation' in genres and facts.get('original_language') == 'ja'
    if anime:
        soup = 'anime film' if film else 'anime series'
    elif not film and (any(g in genres for g in TMDB_DAILY) or tmdb_type in ('Talk Show', 'News')):
        soup = 'daily soup'
    else:
        soup = ('foreign ' if facts.get('original_language') not in (None, 'en') else '') + ('film' if film else 'series')
    candidate = None
    if not film and tmdb_type == 'Miniseries':
        candidate = 'mini-series'
    elif film and 'Animation' in genres and not anime:
        candidate = 'animated film'
    elif film and facts.get('runtime') and facts['runtime'] <= SHORT_FILM_MIN:
        candidate = 'short film'
    return soup, candidate


def tmdb_facts(get, title):
    """What TMDB says of a title (an episode's show) that its soup is read from: `type` (movie, series), `tmdb`,
    `original_language`, `origin_country`, `genres` (names), `runtime` (minutes; an episode's typical one) and `tmdb_type`
    (a show's: Scripted, Miniseries, Talk Show, News, ...). `get(path)` -> (status, JSON), as pool.tmdb_getter gives it.
    None when TMDB does not know the title; pool.TmdbError when it did not answer."""
    import pool  # noqa: PLC0415  (its HTTP is only needed here)

    def answer(path):
        status, data = get(path)
        if status != 200:
            raise pool.TmdbError(f'TMDB answered HTTP {status} to {path.split("?")[0]}')
        return data or {}
    what = 'movie' if title[0] == 'movie' else 'tv'
    hits = answer(f"/find/{title[1].split(':')[0]}?external_source=imdb_id").get(f'{what}_results') or []
    if not hits:
        return None
    d = answer(f"/{what}/{hits[0]['id']}")
    runtime = d.get('runtime') if what == 'movie' else next(iter(d.get('episode_run_time') or []), None)
    return {'type': 'movie' if what == 'movie' else 'series', 'tmdb': d.get('id', hits[0]['id']),
            'original_language': d.get('original_language'), 'origin_country': list(d.get('origin_country') or []),
            'genres': [g.get('name') for g in d.get('genres') or []], 'runtime': runtime,
            'tmdb_type': d.get('type') if what == 'tv' else None}


# --------------------------------------------------------------------------- ways

def norm(name):
    return re.sub(r'[\W_]+', '', str(name).casefold())


def numbering_of(query, film):
    """(the name a name query asked, its numbering: season, date, absolute or None for a film)."""
    if not film:
        for numbering, pat in (('season', SEASON), ('date', DATE), ('absolute', ABSOLUTE)):
            m = pat.search(query)
            if m:
                return query[:m.start()], numbering
    return query, None


def known_ways(lines):
    """[(way, from, numbering, name)] of the name and Search memory ways a title's `search` lines name: an other name's
    from its quotes, the main name's from the line's `title`."""
    out = []
    for s in lines:
        m = WAY.match(s.get('way') or '')
        if not m:
            continue
        name = m.group(4) if m.group(4) is not None else (s.get('title') if m.group(2) == 'main' else None)
        entry = (s['way'], m.group(2), m.group(3), name)
        if name and entry not in out:
            out.append(entry)
    return out


def way_of(params, lines, title):
    """The way a search request was asked by, as KaijuFlow's found-by names it: an ID way by its parameter; a name way by
    its query, when one of the title's `search` lines names that name and numbering (or it is the main name); else None."""
    for param, way in ID_WAYS.items():
        if params.get(param):
            return way
    query = params.get('q')
    if not query:
        return None
    film = title[0] == 'movie'
    name, numbering = numbering_of(query, film)
    if params.get('season') or params.get('ep'):
        numbering = 'season'
    ways = known_ways(lines)
    for candidates in ([name], [YEAR.sub('', name)] if film else []):
        for way, _, num, known in ways:
            if any(norm(known) == norm(c) for c in candidates) and (num or None) == numbering:
                return way
    main = next((s.get('title') for s in lines if s.get('title')), None)
    if main and norm(main) in (norm(name), norm(YEAR.sub('', name)) if film else None):
        return 'name:main' + (f':{numbering}' if numbering else '')
    return None


# --------------------------------------------------------------------------- one title

def search_lines(steps, vid):
    return [s for s in steps if s.get('step') == 'search' and s.get('ref') == vid]


def title_record(visit, steps, requests, facts):
    """One played title's search, from KaijuFlow's step lines of its visit (`steps`, the dev switch's), the requests asked
    for it (`requests`, the request log's lines with `params`) and its TMDB facts (None when TMDB could not say)."""
    title, vid = visit['title'], visit['title'][1]
    lines = search_lines(steps, vid)
    soup = soup_of(facts)
    ids, names, numbering = {}, [], []

    def add_name(name, origin):
        if name and all(norm(n['name']) != norm(name) for n in names):
            names.append({'name': name, 'from': origin})
    add_name(next((s.get('title') for s in lines if s.get('title')), None), 'main')
    for _, origin, _, name in known_ways(lines):
        add_name(name, origin)
    for r in requests:
        p = r['params']
        for param, way in ID_WAYS.items():
            if p.get(param) and p[param] not in ids.setdefault(way[3:], []):
                ids[way[3:]].append(p[param])
        if p.get('q'):
            name, num = numbering_of(p['q'], title[0] == 'movie')
            add_name(name, None)
            if num and {'numbering': num, 'asked': p['q'][len(name):].strip()} not in numbering:
                numbering.append({'numbering': num, 'asked': p['q'][len(name):].strip()})
        if p.get('season') or p.get('ep'):
            asked = f"S{int(p.get('season') or 0):02d}" + (f"E{int(p['ep']):02d}" if p.get('ep') else '')
            if {'numbering': 'season', 'asked': asked} not in numbering:
                numbering.append({'numbering': 'season', 'asked': asked})
    ids = {k: v for k, v in ids.items() if v}
    sources = []
    for s in lines:
        for r in s.get('results') or []:
            if not r.get('release') or r.get('flow') == 'dropped':
                continue
            found = next((x for x in sources if x['release'] == r['release'] and x['size'] == r.get('size')), None)
            if found is None:
                found = {'release': r['release'], 'size': r.get('size'), 'flow': r.get('flow'), 'proof': r.get('proof'),
                         'found_by': []}
                sources.append(found)
            by = {'indexer': s.get('source'), 'way': s.get('way')}
            if by not in found['found_by']:
                found['found_by'].append(by)
    listed = next((s for s in steps if s.get('step') == 'list' and s.get('ref') == vid), None)
    tried = [{'step': s['step'], 'release': s.get('title'), 'source': s.get('source'), 'ok': s.get('ok'),
              'status': s.get('status')}
             for s in steps if s.get('step') in ('play_check', 'played', 'play_failed') and s.get('ref') in (None, vid)]
    return {'label': visit.get('label', title[2]), 'id': vid, 'type': title[0], 'kind': title[3] if len(title) > 3 else None,
            'role': visit.get('role'), 'soup': soup[0] if soup else None, 'candidate': soup[1] if soup else None,
            'facts': facts, 'ids': ids, 'names': names, 'numbering': numbering,
            'not_waited_for': (listed or {}).get('not_waited_for') or [], 'sources': sources, 'tried': tried}


# --------------------------------------------------------------------------- versions

def caps_of(settings):
    """{indexer name: {'caps': {...}}} from KaijuFlow's flattened settings (`indexers[<name>].caps.<field>[<i>]`)."""
    out = {}
    for key, value in sorted(((settings or {}).get('kaijuflow') or {}).items(), key=lambda kv: _key_order(kv[0])):
        m = re.match(r'^indexers\[([^\]]+)\]\.caps\.([^.\[]+)(?:\[(\d+)\])?$', key)
        if not m:
            continue
        caps = out.setdefault(m.group(1), {'caps': {}})['caps']
        if m.group(3) is None:
            caps[m.group(2)] = value
        else:
            caps.setdefault(m.group(2), []).append(value)
    return out


def _key_order(key):
    return [int(p) if p.isdigit() else p for p in re.split(r'(\d+)', key)]


def search_flow_version(repo, commit):
    """Search Flow's rule version at a KaijuFlow commit: the git blob of src/parsers/searchFlow.ts there, which changes
    exactly when its rules do; None when the commit or the file is not in `repo`."""
    if not commit:
        return None
    try:
        r = subprocess.run(['git', '-C', repo, 'rev-parse', '--verify', '--quiet', f'{commit}:src/parsers/searchFlow.ts'],
                           capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() or None


# --------------------------------------------------------------------------- the check's ending

def folder_bytes(path):
    return sum(os.path.getsize(os.path.join(root, n)) for root, _, files in os.walk(path) for n in files)


def owner_of(asked_ms, windows):
    """The title id whose window (start ms, id) a request asked at `asked_ms` falls in: the last that started by then."""
    owner = None
    for start, vid in windows:
        if start <= asked_ms:
            owner = vid
    return owner


def keep_answers(store_list, run_dir):
    """Every search answer of the check's store (its list folder) into answers/, compressed; NZBs left out. The count."""
    kept = 0
    if not store_list or not os.path.isdir(store_list):
        return kept
    for slug in sorted(os.listdir(store_list)):
        src = os.path.join(store_list, slug)
        if not os.path.isdir(src):
            continue
        dst = os.path.join(run_dir, ANSWERS, slug)
        for name in sorted(os.listdir(src)):
            if name == indexer_standin.SETTINGS_FILE:
                os.makedirs(dst, exist_ok=True)
                shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))
            if not name.endswith('.meta.json'):
                continue
            request = str((br.read_json(os.path.join(src, name)) or {}).get('request', ''))
            if not request.startswith('api ') or query_params(request[4:]).get('t') == 'get':  # an NZB: not kept
                continue
            body = os.path.join(src, name[:-len('.meta.json')] + '.body')
            with open(body, 'rb') as f:
                data = gzip.compress(f.read(), mtime=0)
            os.makedirs(dst, exist_ok=True)
            with open(os.path.join(dst, name[:-len('.meta.json')] + '.body.gz'), 'wb') as f:
                f.write(data)
            shutil.copyfile(os.path.join(src, name), os.path.join(dst, name))
            kept += 1
    return kept


def query_params(query):
    """{parameter: value} of a query as the stand-in shows it (`k=v&k=v`, values not encoded)."""
    return dict(kv.split('=', 1) if '=' in kv else (kv, '') for kv in query.split('&') if kv)


def read_requests(path):
    out = []
    try:
        with open(path) as f:
            for line in f:
                if line.strip():
                    out.append(json.loads(line))
    except (OSError, ValueError):
        pass
    return out


def keep(check, io, steps_of):
    """What the check keeps of its searches, written into its folder (the module's docstring): {'answers', 'requests'},
    the counts. `steps_of(i)` gives visit i's parsed step lines. Called by the check's ending, the store still open."""
    run_dir = check['dir']
    store_list = io.check_answers()
    kept = keep_answers(store_list, run_dir)
    requests = read_requests(os.path.join(os.path.dirname(store_list), indexer_standin.REQUEST_LOG)) if store_list else []
    visits = check.get('visits') or []
    windows = sorted([(br.parse_ts(v['t_start']).timestamp() * 1000, v['title'][1]) for v in visits]
                     + [(br.parse_ts(s['t_start']).timestamp() * 1000, s['id']) for s in check.get('viewer') or []
                        if s.get('t_start')])
    steps = [steps_of(i) for i in range(len(visits))]
    by_id = {v['title'][1]: (v, steps[i]) for i, v in enumerate(visits)}
    out = []
    for r in requests:
        vid = owner_of(r.get('asked_ms') or 0, windows)
        visit, lines = by_id.get(vid, ({'title': [None, vid, None]}, []))
        params = query_params(r['query']) if r['kind'] == 'search' else {}
        way = way_of(params, search_lines(lines, vid), visit['title']) if r['kind'] == 'search' else None
        out.append({**r, 'title': vid, 'way': way, 'params': params})
    if requests:
        os.makedirs(os.path.join(run_dir, ANSWERS), exist_ok=True)
        with open(os.path.join(run_dir, ANSWERS, REQUESTS), 'w') as f:
            for r in out:
                f.write(json.dumps({k: v for k, v in r.items() if k != 'params'}, ensure_ascii=False) + '\n')
    titles = []
    for i, v in enumerate(visits):
        try:
            facts, error = io.title_facts(v['title']), None
        except Exception as e:  # noqa: BLE001  (TMDB down: the title's soup is not known, the record goes on)
            facts, error = None, br.scrub_text(f'{type(e).__name__}: {e}')
        rec = title_record(v, steps[i], [r for r in out if r['title'] == v['title'][1] and r['kind'] == 'search'], facts)
        if error:
            rec['facts_error'] = error
        titles.append(rec)
    try:
        settings = io.snapshot()
    except Exception:  # noqa: BLE001  (the caps then come from the settings read at the start)
        settings = check.get('settings')
    record = {'format': FORMAT, 'check': check.get('folder'),
              'versions': {'commit': check.get('commit'), 'head': check.get('head'),
                           'search_flow': io.search_flow_version(check.get('commit')),
                           'search_memory': io.search_memory(), 'indexers': caps_of(settings)},
              'titles': titles}
    with open(os.path.join(run_dir, RECORD), 'w') as f:
        json.dump(record, f, indent=1, ensure_ascii=False)
    return {'answers': kept, 'requests': len(requests)}


def report_lines(check):
    """The report's lines on what the check kept and its size (#426)."""
    kept, size = check.get('kept') or {}, check.get('size') or {}
    if check.get('kept_error'):
        return ['## Kept for Hollywood', '', f"The search answers could not be kept: {check['kept_error']}."]
    return ['## Kept for Hollywood', '',
            f"Search answers kept: {kept.get('answers', 0)} ({kept.get('requests', 0)} requests logged), "
            f"{_mb(size.get('answers', 0))}; the check folder {_mb(size.get('folder', 0))}."]


def _mb(n):
    return f'{n / 1e6:.1f} MB'

"""Indexer stand-in (#59): records newznab answers once per title list and replays them byte-identical to every side
(untouched, see below).

URL shape for a side: http://<host>:1340/<indexer-slug>/api?...  (any dummy API key). Search answers have their NZB
links rewritten to http://<host>:1340/<slug>/nzb/<token>, so a side never contacts the real indexer.

  record: python3 -I tools/brain/indexer_standin.py --mode record --config <indexers.json> --store <dir> --list <name>
  replay: python3 -I tools/brain/indexer_standin.py --mode replay --config <indexers.json> --store <dir> --list <name>

Config (outside the repo, holds the real keys): {"indexers": {"<slug>": {"url": "https://indexer.example", "apikey": "..."}}}
Store layout: <store>/<list>/<slug>/<sha256>.body + .meta.json. Switch list while running: GET /_standin/list?name=X.
Status: GET /_standin/status. A "limit reached" answer while recording writes <store>/LIMIT_REACHED.json, logs a
LIMIT_REACHED line ("LIMIT_REACHED indexer=<slug> at=.. status=.. <request> from=.. t=..", counted by the allowance), shows in /_standin/status, is NOT stored, and makes the process exit with status 3 when stopped.
No real indexer is contacted in replay mode; a request the recording lacks gets 503 "not recorded" (a refusal, not a 404,
so KaijuFlow never marks a Source dead for a gap in a Recording: ADR 0004) and a MISS line.
Indexer time (#73): each stored answer keeps the milliseconds the real indexer took ("ms" in .meta.json). Replay waits that
long before answering (search answers and NZB files) unless --no-wait; every served stored answer logs
"HIT <slug> <request> wait_ms=<n> from=<ip> t=<epoch ms>" (n is 0 when the wait is off, in record mode, or the recording has
no time). Every request line (HIT, MISS, RECORD, ERROR) ends with from=<client address> t=<epoch ms the answer was sent>, so the
runner can tell which side asked and when.
What is stored (record mode): HTTP 2xx answers that are not a newznab error, plus 404 and 410 (an NZB that is gone stays gone).
Every other answer (5xx, network error, other 4xx, a newznab error that is not a limit) is passed on, not stored, and logged as
"ERROR <slug> <request> -> <status>"; asking again later fetches it. Two identical requests together reach the indexer once.
The dropped-parameter setting of an indexer is fixed once the list holds answers for it (setting_conflicts).
Dropped parameters (#73): an indexer entry may carry "drop_params": ["o"]; those query parameters are removed before the
request is looked up or forwarded (for an indexer whose JSON answers the AltMount addon cannot read: o=json, as the owner's live proxy does). The list is saved as
<store>/<list>/<slug>/indexer.json (no key in it) and replay reads it from there, so replay needs no key file.
Pace: an indexer entry may carry "pace_s": <seconds> (testbed.py indexer pace). In record mode that indexer is then asked
one request at a time, searches and NZBs alike, in the order they came, with that many seconds of rest from the end of one
answer to the start of the next request (State.turn; anything but a number from 0 to PACE_MAX_S is no pace). A stored answer and the other indexers wait for nothing.
Request log (#426): in record mode every request writes one JSON line to <store>/requests.jsonl (request_line: the
indexer, search or nzb, the query without the key, its offset, when it was asked and answered, the status, the newznab
error, whether the indexer timed out or said its limit was reached, whether it reached the indexer and so counted against
its daily limit, and how many results a search answer held), so an error is told apart from an answer that found nothing.
Untouched answers (#185): every answer goes out as the indexer sent it (only its links point back at the stand-in), with
no trimming and no filter: KaijuFlow's own filters choose, as at home. A search for a later page (offset > 0) is a request
like any other: asked of the indexer when recording, stored, and replayed. tools/brain/archive/rules-retired.md, "What a run is".
"""
import argparse, contextlib, signal, base64, hashlib, html, http.server, json, os, re, sys, threading, time, urllib.error, urllib.request
from urllib.parse import urlparse, parse_qsl, quote

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
from common import DEFAULT_TEST_DIR  # noqa: E402

KEY_PARAM = 'apikey'
SAFE = re.compile(r'^[A-Za-z0-9._-]+$')
LIMIT_EXIT = 3
SETTINGS_FILE = 'indexer.json'  # per indexer inside a recording: {"drop_params": [...]}; holds no key
HOST_MARK = b'@@STANDIN@@'  # stored in place of the stand-in's own address in rewritten links
REQUEST_LOG = 'requests.jsonl'  # in record mode, in the store: one JSON line per request (#426)
INDEXER_TIMEOUT_S = 60  # how long a request waits for the real indexer
PACE_MAX_S = 60  # the longest rest an indexer's pace may ask for


def pace_of(ix):
    """The seconds of rest an indexer's key file entry asks for, or 0 (no pace) when it holds no number from 0 to PACE_MAX_S."""
    pace = ix.get('pace_s')
    return pace if type(pace) in (int, float) and 0 < pace <= PACE_MAX_S else 0


def is_limit(status, body):
    """True when an indexer answer says its request/grab limit is reached (HTTP 429, or a newznab <error> about it)."""
    if status == 429:
        return True
    if len(body) > 4096:
        return False
    if body.lstrip()[:1] == b'{':
        return _json_limit(body)
    m = re.search(rb'<error\b[^>]*>', body)
    if not m:
        return False
    tag = m.group(0).lower()
    code = re.search(rb'code="(\d+)"', tag)
    return bool(code and code.group(1) in (b'429', b'500')) or b'limit' in tag


def _json_limit(body):
    """newznab JSON error: {"error": {"@attributes": {"code": "500", "description": "..."}}} (or without @attributes)."""
    try:
        err = json.loads(body).get('error')
    except (ValueError, AttributeError):
        return False
    if isinstance(err, dict):
        err = err.get('@attributes', err)
    if not isinstance(err, dict):
        return isinstance(err, str) and 'limit' in err.lower()
    return str(err.get('code')) in ('429', '500') or 'limit' in json.dumps(err).lower()


def has_error(body):
    """True when a small answer is a newznab error (XML <error .../> or JSON {"error": ...})."""
    if len(body) > 4096:
        return False
    if body.lstrip()[:1] == b'{':
        try:
            return 'error' in json.loads(body)
        except (ValueError, TypeError):
            return False
    return re.search(rb'<error\b', body) is not None


def worth_storing(status, body):
    """2xx that is not a newznab error, or 404/410 (an NZB that is gone stays gone)."""
    if status in (404, 410):
        return True
    return 200 <= status < 300 and not has_error(body)


def scrub(body, key):
    """Defence in depth: no occurrence of the real key (plain, URL-encoded or JSON-escaped) leaves the stand-in."""
    escaped = json.dumps(key)[1:-1]
    for form in {key, quote(key), quote(key, safe=''), escaped, escaped.replace('/', '\\/')}:
        if form:
            body = body.replace(form.encode(), b'***')
    return body


class Turn:
    """One request's turn at an indexer with a pace: when its answer ended, and the sign that it did."""
    def __init__(self):
        self.ended, self.done = None, threading.Event()


class State:
    def __init__(self, cfg, store, mode, listname, wait=True):
        self.cfg, self.store, self.mode, self.listname, self.wait = cfg, store, mode, listname, wait
        self.limit_reached = None
        self.errors = 0
        self.log_lines = []
        self.lock = threading.Lock()
        self.request_locks = {}
        self.nzb_titles = {}  # indexer slug -> {link token: release title}, built on the first missed NZB
        self.clock = time.time  # seconds since the epoch: every time the stand-in writes
        self.ticks, self.sleep = time.monotonic, time.sleep  # what the pace is kept by
        self.turns = {}  # slug of an indexer with a pace -> the last Turn in its queue
        self.request_log = os.path.join(store, REQUEST_LOG) if mode == 'record' else None

    def now_ms(self):
        return int(self.clock() * 1000)

    def note(self, line):
        """One request's line in the request log (record mode only)."""
        if not self.request_log:
            return
        with self.lock:
            os.makedirs(self.store, exist_ok=True)
            with open(self.request_log, 'a') as f:
                f.write(json.dumps(line, ensure_ascii=False) + '\n')

    def log(self, line):
        with self.lock:
            self.log_lines.append(line)
        print(line, file=sys.stderr, flush=True)

    def request_lock(self, path):
        with self.lock:
            return self.request_locks.setdefault(path, threading.Lock())

    @contextlib.contextmanager
    def turn(self, slug, pace_s):
        """Holds a request to the real indexer until the one before it was answered and `pace_s` seconds passed since. No
        pace: at once."""
        if not pace_s:
            yield
            return
        mine = Turn()
        with self.lock:
            before, self.turns[slug] = self.turns.get(slug), mine
        try:
            if before:
                before.done.wait()
                rest = before.ended + pace_s - self.ticks()
                if rest > 0:
                    self.sleep(rest)
            yield
        finally:
            mine.ended = self.ticks()
            mine.done.set()

    def drop_params(self, slug):
        """Request parameters to remove for this indexer: from the key file when recording (and saved next to the
        recorded answers), from the recording itself when replaying. A recording without the file drops nothing."""
        d = os.path.join(self.store, self.listname, slug)
        saved = os.path.join(d, SETTINGS_FILE)
        if self.mode == 'record':
            want = list(self.cfg['indexers'].get(slug, {}).get('drop_params') or [])
            if want and not os.path.exists(saved):  # fixed once answers exist: make_server refuses a different setting
                os.makedirs(d, exist_ok=True)
                wr(saved, json.dumps({'drop_params': want}))
            return want
        try:
            return list(json.loads(rd(saved)).get('drop_params') or [])
        except (OSError, ValueError):
            return []

    def path(self, slug, key):
        d = os.path.join(self.store, self.listname, slug)
        return d, os.path.join(d, key)

    def nzb_title(self, slug, token):
        """The release title the stored search answers give for an NZB link token, or '' (#229: a missed NZB is named by
        its release). Built once per indexer from the stored answers, which a replay never changes."""
        with self.lock:
            if slug not in self.nzb_titles:
                self.nzb_titles[slug] = nzb_titles(os.path.join(self.store, self.listname, slug))
            return self.nzb_titles[slug].get(token, '')


TITLE_OR_LINK = re.compile(rb'<title>(.*?)</title>|"title"\s*:\s*"((?:[^"\\]|\\.)*)"|' + re.escape(HOST_MARK) + rb'/nzb/([A-Za-z0-9_-]+)')


def nzb_titles(d):
    """{link token: release title} over the stored search answers in an indexer's folder: each link takes the last title
    before it, as an item's title comes before its link in Newznab XML and JSON answers."""
    out = {}
    try:
        names = sorted(f for f in os.listdir(d) if f.endswith('.body'))
    except OSError:
        return out
    for name in names:
        try:
            body = rd(os.path.join(d, name), 'rb')
        except OSError:
            continue
        title = ''
        for m in TITLE_OR_LINK.finditer(body):
            if m.group(3):
                out.setdefault(m.group(3).decode(), title)
            else:
                title = html.unescape((m.group(1) or m.group(2) or b'').decode('utf-8', 'replace')).replace('\\/', '/')
    return out


def setting_conflicts(cfg, store, listname):
    """Plain sentences for every indexer whose dropped-parameter setting in the key file differs from the one the list's
    answers were recorded with (the setting is fixed once a list holds answers for that indexer)."""
    out = []
    for slug, ix in sorted((cfg.get('indexers') or {}).items()):
        d = os.path.join(store, listname, slug)
        if not os.path.isdir(d) or not any(f.endswith('.body') for f in os.listdir(d)):
            continue
        try:
            saved = list(json.loads(rd(os.path.join(d, SETTINGS_FILE))).get('drop_params') or [])
        except (OSError, ValueError):
            saved = []
        want = list(ix.get('drop_params') or [])
        if saved != want:
            out.append(f"The key file's dropped-parameter setting for {slug} differs from the one list '{listname}' was recorded with "
                       f"({', '.join(saved) or 'none'} instead of {', '.join(want) or 'none'}): use a new list name, or put the old setting back.")
    return out


def rd(path, mode='r'):
    with open(path, mode) as f:
        return f.read()


def wr(path, data):
    with open(path, 'wb' if isinstance(data, bytes) else 'w') as f:
        f.write(data)


def cache_key(kind, items):
    return hashlib.sha256((kind + '\n' + '\n'.join(f'{k}={v}' for k, v in items)).encode()).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    @property
    def st(self):
        return self.server.state

    def reply(self, status, ctype, body):
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.asked_ms, self.items = self.st.now_ms(), None  # items: an api request's parameters, the key left out
        u = urlparse(self.path)
        parts = u.path.strip('/').split('/')
        q = parse_qsl(u.query, keep_blank_values=True)
        st = self.st
        if parts[0] == '_standin':
            if parts[1:] == ['status']:
                return self.reply(200, 'application/json', json.dumps(
                    {'mode': st.mode, 'list': st.listname, 'wait': st.wait, 'limit_reached': st.limit_reached}).encode())
            if parts[1:] == ['list']:
                name = dict(q).get('name', '')
                if not SAFE.match(name):
                    return self.reply(400, 'text/plain', b'bad list name')
                st.listname = name
                st.log(f'LIST {name}')
                return self.reply(200, 'text/plain', b'ok')
            return self.reply(404, 'text/plain', b'unknown')
        slug = parts[0]
        if not SAFE.match(slug) or (st.mode == 'record' and slug not in st.cfg['indexers']):
            return self.reply(404, 'text/plain', b'unknown indexer')
        host = self.headers.get('Host') or f'127.0.0.1:{self.server.server_port}'
        base = f'http://{host}/{slug}'
        if len(parts) == 3 and parts[1] == 'nzb':
            token = parts[2]
            key = cache_key('nzb', [('token', token)])

            def real_url(ix):
                """The decoded link, or None when it does not lead to the configured indexer's own host."""
                raw = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4)).decode()
                if not on_own_host(raw, ix):
                    return None
                return raw.replace('{KEY}', ix['apikey'])
            shown = f'nzb {key[:12]}'  # the key, not the token: every token starts with the same base64 of 'https://'
            if st.mode == 'replay' and not os.path.exists(st.path(slug, key)[1] + '.body'):
                shown += ' ' + (st.nzb_title(slug, token) or '(no title in the stored answers)')
            return self.serve(slug, key, shown, real_url, base, rewrite=False)
        if len(parts) == 2 and parts[1] == 'api':
            drop = set(st.drop_params(slug))
            items = sorted((k, v) for k, v in q if k != KEY_PARAM and k not in drop)
            key = cache_key('api', items)
            shown = '&'.join(f'{k}={v}' for k, v in items)
            self.items = items

            def real_url(ix):
                return ix['url'].rstrip('/') + '/api?' + '&'.join(
                    f'{quote(k)}={quote(v)}' for k, v in items + [(KEY_PARAM, ix['apikey'])])
            return self.serve(slug, key, 'api ' + shown, real_url, base, rewrite=dict(items).get('t') != 'get')
        return self.reply(404, 'text/plain', b'unknown path')

    def who(self):
        """' from=<client address> t=<epoch ms now>': appended to every request line, at the moment the answer is sent."""
        return f' from={self.client_address[0]} t={self.st.now_ms()}'

    def note(self, slug, shown, status, body, counted, timeout=False, limit=False):
        """The request's line in the request log, written once its answer was sent."""
        self.st.note(request_line(slug, self.items, shown, status, body, counted, timeout, limit, self.asked_ms,
                                  self.st.now_ms(), self.client_address[0]))

    def serve(self, slug, key, shown, real_url, base, rewrite):
        st = self.st
        d, p = st.path(slug, key)
        if st.mode == 'record':  # two identical requests together: the second waits and is served the stored answer
            with st.request_lock(p):
                return self.serve_one(slug, shown, real_url, base, rewrite, d, p)
        return self.serve_one(slug, shown, real_url, base, rewrite, d, p)

    def answer(self, status, ctype, body, base):
        """A stored answer as the side gets it: as the indexer sent it, its links pointing at the stand-in."""
        return self.reply(status, ctype, body.replace(HOST_MARK, base.encode()))

    def serve_one(self, slug, shown, real_url, base, rewrite, d, p):
        st = self.st
        if os.path.exists(p + '.body'):
            body = rd(p + '.body', 'rb')
            meta = json.loads(rd(p + '.meta.json'))
            waited = round(meta.get('ms', 0)) if st.mode == 'replay' and st.wait else 0
            if waited:
                time.sleep(waited / 1000)
            st.log(f'HIT {slug} {shown} wait_ms={waited}{self.who()}')
            self.answer(meta['status'], meta['content_type'], body, base)
            return self.note(slug, shown, meta['status'], body, counted=False)
        if st.mode == 'replay':
            st.log(f'MISS {slug} {shown}{self.who()}')  # a refusal, so a gap in a Recording never marks a Source dead (ADR 0004)
            return self.reply(503, 'text/plain', b'not recorded')
        ix = st.cfg['indexers'][slug]
        url = real_url(ix)
        if url is None:
            st.log(f'REFUSED {slug} {shown} (token leads to another host){self.who()}')
            self.reply(403, 'text/plain', b'refused')
            return self.note(slug, shown, 403, b'refused', counted=False)
        with st.turn(slug, pace_of(ix)):
            began = time.monotonic()
            status, ctype, body, timed_out = fetch_real_timed(url)
            took_ms = round((time.monotonic() - began) * 1000)
        if is_limit(status, body):
            info = {'indexer': slug, 'time': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'status': status,
                    'answer': scrub(body[:300], ix['apikey']).decode('utf-8', 'replace'), 'request': shown}
            st.limit_reached = info
            os.makedirs(st.store, exist_ok=True)
            wr(os.path.join(st.store, 'LIMIT_REACHED.json'), json.dumps(info))
            st.log(f'LIMIT_REACHED indexer={slug} at={info["time"]} status={status} {shown}{self.who()}')  # counted (#322)
            self.reply(status, ctype, scrub(body, ix['apikey']))
            return self.note(slug, shown, status, scrub(body, ix['apikey']), counted=True, limit=True)
        if not worth_storing(status, body):  # passed on to the side, not stored: a top-up asks again
            st.errors += 1
            st.log(f'ERROR {slug} {shown} -> {status}{self.who()}')
            self.reply(status, ctype, scrub(body, ix['apikey']))
            return self.note(slug, shown, status, scrub(body, ix['apikey']), counted=True, timeout=timed_out)
        if rewrite:
            body = rewrite_links(body, ix, slug)
        body = scrub(body, ix['apikey'])
        os.makedirs(d, exist_ok=True)
        wr(p + '.body', body)
        wr(p + '.meta.json', json.dumps({'status': status, 'content_type': ctype, 'request': shown, 'ms': took_ms}))
        st.log(f'RECORD {slug} {shown} -> {status} {len(body)} bytes{self.who()}')
        self.answer(status, ctype, body, base)
        self.note(slug, shown, status, body, counted=True)


def own_hosts(ix):
    """The hosts that are the indexer's own: its key file url's host and, for an `api.` host, its bare sibling
    (DrunkenSlug: searches on api.drunkenslug.com, NZB links on drunkenslug.com; Drill-down 2026-12-01T040000Z)."""
    host = urlparse(ix['url']).netloc
    return [host] + ([host[len('api.'):]] if host.startswith('api.') else [])


def on_own_host(url, ix):
    """Whether `url` leads to the indexer's own host, by its key file url's scheme: only there may its key go."""
    a, b = urlparse(url), urlparse(ix['url'])
    return a.scheme == b.scheme and a.netloc in own_hosts(ix)


def rewrite_links(body, ix, slug):
    """Point every link on the real indexer's own hosts to the stand-in; the key becomes {KEY} inside the token."""
    o = urlparse(ix['url'])
    hosts = b'|'.join(re.escape(h).encode() for h in own_hosts(ix))
    # '/' may be JSON-escaped as '\/' in o=json answers; the rewritten link is plain (still valid JSON)
    pat = re.compile(re.escape(o.scheme).encode() + rb':(?:\\?/){2}(?:' + hosts + rb')(?![\w.-])[^\s"\'<>]*')

    def sub(m):
        real = m.group(0).decode().replace('\\/', '/').replace('\\u0026', '&').replace('&amp;', '&').replace(ix['apikey'], '{KEY}').replace(quote(ix['apikey']), '{KEY}')
        token = base64.urlsafe_b64encode(real.encode()).decode().rstrip('=')
        return HOST_MARK + b'/nzb/' + token.encode()  # HOST_MARK becomes http://<host>:<port>/<slug> when served
    return pat.sub(sub, body)


def fetch_real(url):
    return fetch_real_timed(url)[:3]


def fetch_real_timed(url):
    """(status, content type, body, timed out) of one request to the real indexer, waiting INDEXER_TIMEOUT_S at most."""
    req = urllib.request.Request(url, headers={'User-Agent': 'kaijuflow-indexer-standin'})
    try:
        with urllib.request.urlopen(req, timeout=INDEXER_TIMEOUT_S) as r:
            return r.status, r.headers.get('Content-Type', 'application/octet-stream'), r.read(), False
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.headers.get('Content-Type', 'text/plain'), e.read(), False
    except (OSError, ValueError) as e:  # network trouble (URLError and timeouts are OSErrors): an error answer, not a crash
        timed_out = isinstance(e, TimeoutError) or isinstance(getattr(e, 'reason', None), TimeoutError)
        return 502, 'text/plain', b'indexer not reachable', timed_out


def newznab_error(body):
    """{'code', 'description'} of a newznab error answer (XML <error .../> or JSON {"error": ...}), else None."""
    if not has_error(body):
        return None
    if body.lstrip()[:1] == b'{':
        err = json.loads(body).get('error')
        err = err.get('@attributes', err) if isinstance(err, dict) else {'description': err}
        return {'code': str(err.get('code')) if err.get('code') is not None else None, 'description': err.get('description')}
    tag = re.search(rb'<error\b[^>]*>', body).group(0).decode('utf-8', 'replace')
    attr = dict(re.findall(r'(\w+)="([^"]*)"', tag))
    return {'code': attr.get('code'), 'description': html.unescape(attr['description']) if 'description' in attr else None}


def result_count(body):
    """How many results a search answer holds (its items, XML or JSON), or None when it is no search answer."""
    if body.lstrip()[:1] == b'{':
        try:
            data = json.loads(body)
        except ValueError:
            return None
        found = data.get('item', (data.get('channel') or {}).get('item') if isinstance(data.get('channel'), dict) else None)
        return len(found) if isinstance(found, list) else (1 if isinstance(found, dict) else 0)
    if not re.search(rb'<(rss|channel)\b', body):
        return None
    return len(re.findall(rb'<item[\s>]', body))


def request_line(slug, items, shown, status, body, counted, timeout, limit, asked_ms, answered_ms, client):
    """One request in the request log: `items` an api request's parameters without the key (None for an NZB link), `shown`
    what the log lines show (`api <query>`, `nzb <key>`). An api request for an NZB (t=get) is an nzb request too."""
    params = dict(items or [])
    search = items is not None and params.get('t') != 'get'
    try:
        offset = int(params.get('offset') or 0)
    except ValueError:
        offset = None
    ok = 200 <= status < 300
    return {'indexer': slug, 'kind': 'search' if search else 'nzb', 'query': shown.partition(' ')[2],
            'offset': offset if search else None,
            'asked_ms': asked_ms, 'answered_ms': answered_ms, 'status': status,
            'newznab_error': newznab_error(body) if search else None, 'timeout': timeout, 'limit': limit, 'counted': counted,
            'results': result_count(body) if search and ok and not has_error(body) else None, 'from': client}


def make_server(cfg, store, mode, listname, port=1340, bind='0.0.0.0', wait=True):
    if mode not in ('record', 'replay') or not SAFE.match(listname):
        raise ValueError('mode must be record or replay; list name letters, digits, . _ -')
    if mode == 'record':
        problems = setting_conflicts(cfg, store, listname)
        if problems:
            raise ValueError(' '.join(problems))
    srv = http.server.ThreadingHTTPServer((bind, port), Handler)
    srv.state = State(cfg, store, mode, listname, wait)
    return srv


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--mode', required=True, choices=['record', 'replay'])
    ap.add_argument('--config', default=os.path.join(DEFAULT_TEST_DIR, 'indexers.json'))
    ap.add_argument('--store', required=True)
    ap.add_argument('--list', required=True, dest='listname')
    ap.add_argument('--port', type=int, default=1340)
    ap.add_argument('--bind', default='0.0.0.0')
    ap.add_argument('--no-wait', action='store_true', help='replay at once instead of waiting the recorded indexer time')
    a = ap.parse_args()
    cfg = json.loads(rd(a.config)) if a.mode == 'record' else {'indexers': {}}
    try:
        srv = make_server(cfg, a.store, a.mode, a.listname, a.port, a.bind, wait=not a.no_wait)
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    print(f'stand-in {a.mode} list={a.listname} on {a.bind}:{a.port}', file=sys.stderr, flush=True)
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=srv.shutdown).start())
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    sys.exit(LIMIT_EXIT if srv.state.limit_reached else 0)


if __name__ == '__main__':
    main()

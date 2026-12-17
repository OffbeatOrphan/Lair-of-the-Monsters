"""The recorder of the recorded Head start test (#1035): for each drawn title, when the indexers' copies came and how the first
ones of each fared (in the order the app's hunt would try them, maybes too), kept so that several rules can be replayed on the same titles.

`record(cfg, io)` does it all and can be stopped (Ctrl-C, SIGTERM, a crash) and started again at any time: it goes on where it
was. cfg: {'test_dir', 'runs_root', 'name', 'kinds' (KINDS), 'depth' (DEPTH), 'key_file',
'ledger', 'private_dir'}, the last five optional.
Everything it writes is in `<runs root>/<name>/`: recording.jsonl (a line per finished title), titles.json (the titles and
where each stands), logs/standin.log (the requests, as allowance.py counts them) and downloads.json (the app's own counts of
its NZB downloads, so the next start knows how fast each indexer is). None of them ever holds a key or a link.

It does not use the test copy: each title is recorded by headstart/record.ts in a private copy of the app's code, which a
folder only its owner can read holds for the run. The test copy's settings are read, never written: the private copy's have
the recording's indexers on, none a backup, at this recorder's own indexer stand-in. So there is no switch to put back.

Nothing is kept to spare: it asks until an indexer's day is used up by the count or the indexer says so, then everything
pauses until that one has room again. A refusal pauses it too. Neither is ever a failed copy: the title under way is dropped
and done again from its start. A limit never costs a title. One refused TRIES times for another reason goes to the end of the
list, has one more turn there, and is swapped only when that one ends so too. Format of the recording: docs/formats.md.
"""
import contextlib
import datetime
import fcntl
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import allowance  # noqa: E402
import board_words  # noqa: E402
import brainreport as br  # noqa: E402
import checkwatch  # noqa: E402
import draw  # noqa: E402
import indexer_standin  # noqa: E402
import pool  # noqa: E402
import testbed  # noqa: E402
from kaijuflow_code import REPO  # noqa: E402

RECORD_TS = os.path.join(HERE, 'headstart', 'record.ts')
INDEXERS = ('althub', 'ninjacentral', 'nzbgeek', 'drunkenslug')  # as the key file calls them
# How many copies of each indexer are fetched and checked; the one place it is set. A recording keeps the numbers it began with.
DEPTH = {'althub': 3, 'ninjacentral': 3, 'nzbgeek': 3, 'drunkenslug': 1}  # DrunkenSlug allows 100 downloads a day
KINDS = {'popular-film': 20, 'rare-film': 10, 'foreign': 3, 'remake': 2, 'popular-episode': 25, 'rare-episode': 15,
         'anime': 15, 'daily': 10}
MOST_SEARCHES = {'movie': 11, 'series': 16}  # an indexer's searches for one title, the most seen so far (#1035)
ROOM_SEARCHES = max(MOST_SEARCHES.values())
REFUSED_PAUSE_S = 600
LIMIT_PAUSE_S = 3600  # when the indexer said its limit was reached before the count did
TRIES = 3  # of a title that somebody refused, in one turn; it has two turns before it is swapped
MOST_SWAPS = 10  # in a row, the titles put at the end of the list too: then something is wrong, and drawing on would only spend titles and requests
CHILD_LIMIT_S = 1800  # one title's recording; far over what its waits can add up to
SETTLE_S = indexer_standin.INDEXER_TIMEOUT_S + 5
HOME_PREFIX = 'kaiju-head-start-'
SAFE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*$')
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Refused(Exception):
    """The one sentence that says why the recording could not start or go on."""


class Stopped(BaseException):
    """Ctrl-C or SIGTERM."""


class RealIO:
    """What the recorder reaches outside itself; a test hands in its own."""
    http = staticmethod(pool.real_http)
    node_args = ()  # more arguments for node, before the recorder's
    child_env = {}

    def __init__(self, rng=None):
        self.rng = rng or random.Random()

    def time(self):
        return time.time()

    def sleep(self, seconds):
        time.sleep(seconds)

    def say(self, line):
        print(line, flush=True)

    def everyday(self, since, slugs):
        """What the everyday app asked of the indexers since then, as the status board counts it: (requests, None) or (None, why)."""
        import everydayuse
        return everydayuse.read_use(everydayuse.docker, since, slugs)

    def check_running(self):
        return any(checkwatch.CHECK_CMD.search(c) for _, c in checkwatch.processes())


def depths_of(cfg):
    return {s: (cfg.get('depth') or DEPTH)[s] for s in INDEXERS}


# --------------------------------------------------------------------------- one at a time


@contextlib.contextmanager
def _the_runs_root(root):
    """The runs root for this recording alone; the system lets go of it however the recorder ends."""
    fd = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused('Another Head start recording is running: only one can run at a time.') from None
        yield
    finally:
        os.close(fd)


def running(runs_root):
    """Whether a recording runs now, a paused one too (a check's preflight asks)."""
    try:
        with _the_runs_root(runs_root):
            return False
    except FileNotFoundError:
        return False
    except Refused:
        return True


# --------------------------------------------------------------------------- the private copy of the app


def _left_over(folder):
    """Whether a private folder's recorder is gone: it holds its folder's lock as long as it lives."""
    try:
        with open(os.path.join(folder, '.lock')) as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    except FileNotFoundError:  # killed as it was made, or being made right now
        return time.time() - os.stat(folder).st_mtime > 60


def private_parent(cfg):
    return cfg.get('private_dir') or os.environ.get('XDG_RUNTIME_DIR') or tempfile.gettempdir()


@contextlib.contextmanager
def _private_home(parent, test_dir):
    """The private copy of the app's code, without its settings (they hold the Usenet login: `write_settings`). Removed at
    the end; one that a killed recorder left is removed here."""
    for name in os.listdir(parent):
        folder = os.path.join(parent, name)
        if name.startswith(HOME_PREFIX) and os.path.isdir(folder) and os.stat(folder).st_uid == os.getuid() and _left_over(folder):
            shutil.rmtree(folder, ignore_errors=True)
    home = tempfile.mkdtemp(prefix=HOME_PREFIX, dir=parent)  # 0700
    try:
        with open(os.path.join(home, '.lock'), 'w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            shutil.copytree(os.path.join(REPO, 'src'), os.path.join(home, 'src'))
            shutil.copy(os.path.join(REPO, 'package.json'), home)
            os.symlink(os.path.join(REPO, 'node_modules'), os.path.join(home, 'node_modules'))
            os.mkdir(os.path.join(home, 'config'))
            lists = os.path.join(test_dir, 'config', 'anime-db')  # public lists; without them the first title downloads them
            if os.path.isdir(lists):
                shutil.copytree(lists, os.path.join(home, 'config', 'anime-db'))
            yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


def _write_private(path, text):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
        f.write(text)


def app_settings(test_dir, origin):
    """(the private copy's settings, {slug: the app's name for it}): the test copy's, its indexers the recording's alone, all on,
    none a backup, at the stand-in `origin`."""
    data = br.read_json(os.path.join(test_dir, testbed.JSON_CONFIGS['kaijuflow']))
    if not isinstance(data, dict):
        raise Refused("The settings of Codename: Kaiju's test copy can't be read, so nothing can be recorded as it would search.")
    rows, names = [], {}
    for row in data.get('indexers') or []:
        slug = testbed.standin_slug(row.get('url') or '')
        known = next((s for s in INDEXERS if s in (allowance.norm(slug or ''), allowance.norm(row.get('name') or ''))), None)
        if known is None or known in names:
            continue
        names[known] = row['name']
        rows.append({**row, 'url': f'{origin}/{known}/api', 'apiKey': testbed.STANDIN_API_KEY, 'enabled': True, 'backup': False})
    missing = [s for s in INDEXERS if s not in names]
    if missing:
        raise Refused(f"Codename: Kaiju's test copy lacks {_and(missing)}: the recording needs all {len(INDEXERS)} indexers.")
    return {**data, 'indexers': rows}, names


def read_keys(path):
    """{slug: {'url', 'apikey', 'drop_params'}} of the recording's indexers, from the key file."""
    found = {allowance.norm(n): v for n, v in ((br.read_json(path) or {}).get('indexers') or {}).items() if isinstance(v, dict)}
    missing = [s for s in INDEXERS if not (found.get(s) or {}).get('url') or not found[s].get('apikey')]
    if missing:
        raise Refused(f'The key file {path} has no address or key for {_and(missing)}: add each with {allowance.add_command()}.')
    return {s: {k: found[s][k] for k in ('url', 'apikey', 'drop_params') if k in found[s]} for s in INDEXERS}


def _and(names):
    names = list(names)
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# --------------------------------------------------------------------------- what may be kept


def unclean(text, secrets):
    """Why a text may not go into the recording's folder, or None: a link, or one of the secret values."""
    if 'http' in text.lower():
        return 'it held a link'
    return 'it held a key' if any(form in text for s in secrets for form in (s, json.dumps(s, ensure_ascii=False)[1:-1])) else None


def plain_reason(text, secrets):
    """Why a title was swapped, as it may be kept: the reason, or that it may not be."""
    why = unclean(text, secrets)
    return f'the reason is not kept: {why}' if why else text


def secrets_of(cfg, keys):
    """Every secret value the recorder comes near; not the word the stand-in is given for a key, nor a value too short to be
    told from a title's own letters."""
    values = {*testbed.secret_values(cfg['test_dir']), *(k['apikey'] for k in keys.values())}
    return sorted(v for v in values if len(v) >= 4 and v != testbed.STANDIN_API_KEY)


# --------------------------------------------------------------------------- the indexers


class Standin:
    """The indexer stand-in, recording, on a free port of this machine alone: a new list per try of a title, so each try asks
    the indexers again, and its lines in the recording's logs/standin.log."""

    def __init__(self, keys, store, log, clock):
        self.store, self.log, self.lines, self.active, self.lock = store, log, [], 0, threading.Lock()
        self.srv = srv = indexer_standin.make_server({'indexers': keys}, store, 'record', 'start', port=0, bind='127.0.0.1')
        self.state = srv.state
        self.state.clock, self.state.log = clock, self._line
        # A title's searches come all at once, and Python lets five wait: the rest would come a second late, and be timed so.
        srv.socket.listen(128)
        srv.handle_error = lambda *a: None  # an app that stopped waiting closed its connection
        serve = srv.process_request_thread

        def counted(*a):
            with self.lock:
                self.active += 1
            try:
                serve(*a)
            finally:
                with self.lock:
                    self.active -= 1
        srv.process_request_thread = counted
        self.origin = f'http://127.0.0.1:{srv.server_port}'
        threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True).start()

    def _line(self, line):
        with self.lock:
            self.lines.append(line)
            with open(self.log, 'a') as f:
                f.write(line + '\n')

    def new_list(self, name):
        shutil.rmtree(self.store, ignore_errors=True)
        with self.lock:
            self.lines.clear()
        self.state.listname, self.state.limit_reached = name, None

    def settle(self, timeout=SETTLE_S):
        """Waits until no request is under way any more; False when one still is."""
        end = time.monotonic() + timeout
        while self.active and time.monotonic() < end:
            time.sleep(0.02)
        return not self.active

    def seen(self):
        with self.lock:
            return list(self.lines)

    def searches(self):
        """The request log's lines of the searches; what an indexer can do (t=caps) is none. `results`: how many a search
        gave, None when its answer was no search answer."""
        try:
            with open(os.path.join(self.store, indexer_standin.REQUEST_LOG)) as f:
                rows = [json.loads(line) for line in f]
        except FileNotFoundError:
            return []
        return [r for r in rows if r['kind'] == 'search' and 't=caps' not in r['query'].split('&')]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


ERROR_LINE = re.compile(r'ERROR (\S+) api .*-> (\d+) from=')
NZB_LINE = re.compile(r'(RECORD|ERROR) (\S+) nzb (\S+) ')


class Allowance:
    """What is left of each indexer's day: allowance.py's count with the everyday app's requests."""

    def __init__(self, cfg, io):
        self.cfg, self.io, self.told, self.depths = cfg, io, None, depths_of(cfg)
        limits, problem = allowance.load_limits(allowance.limits_path(cfg))
        missing = [] if problem else [s for s in INDEXERS if s not in limits]
        if problem or missing:
            raise Refused(problem or f'The key file has no daily limits for {_and(missing)}: add them with {allowance.add_command()}.')
        self.limits = {s: limits[s] for s in INDEXERS}
        none = [self.limits[s]['name'] for s in INDEXERS if min(self.limits[s][k] for k in allowance.KINDS) < 1]
        if none:
            raise Refused(f'The key file allows {_and(none)} no search or no download a day, so nothing can be recorded.')
        self.requests = []

    def now(self):
        return datetime.datetime.fromtimestamp(self.io.time(), datetime.timezone.utc)

    def read(self):
        """Counts again; returns {slug: {'search': left, 'download': left}}."""
        now = self.now()
        more, why = self.io.everyday(min(allowance.last_reset(lim, now) for lim in self.limits.values()), self.limits)
        if why and why != self.told:
            self.io.say(f"The everyday app's own requests are not counted: {why}. A limit can come sooner than the count says.")
        self.told = why
        self.requests = allowance.standin_requests(self.cfg['runs_root']) + (more or [])
        used = allowance.usage(self.limits, self.requests, now)
        return {s: {k: lim[k] - used[s]['standin'][k] for k in allowance.KINDS} for s, lim in self.limits.items()}

    def room_at(self, slug):
        """When this indexer has room for a whole title again, by the last count."""
        lim, now = self.limits[slug], self.now()
        since = allowance.last_reset(lim, now)
        if lim['reset'] != allowance.ROLLING:
            # last_reset of a moment past the next one: the same clock time a day on, whatever the clocks do that night
            return allowance.last_reset(lim, since + datetime.timedelta(hours=26)) + datetime.timedelta(minutes=1)
        at = now
        for kind, need in (('search', ROOM_SEARCHES), ('download', self.depths[slug])):
            when = sorted(w for s, k, w in self.requests if s == slug and k == kind and since <= w <= now)
            over = len(when) - max(0, lim[kind] - need)  # so many of the oldest have to turn a day old
            if over > 0:
                at = max(at, when[over - 1] + datetime.timedelta(hours=24, seconds=1))
        return at


# --------------------------------------------------------------------------- the recording's folder


class Folder:
    """`<runs root>/<name>/`: the recording and its place."""

    def __init__(self, root, name, secrets):
        self.dir, self.secrets = os.path.join(root, name), secrets
        self.recording, self.place, self.downloads = (os.path.join(self.dir, n) for n in ('recording.jsonl', 'titles.json', 'downloads.json'))
        self.log = os.path.join(self.dir, 'logs', 'standin.log')

    def open(self):
        """(the titles as they stand, how many of each kind there are to be, how many copies of each indexer), ([], None, None)
        for a new recording. A half-written last line is dropped: its title is done again."""
        os.makedirs(os.path.dirname(self.log), exist_ok=True)
        done = set()
        if os.path.exists(self.recording):
            with open(self.recording, 'r+b') as f:
                whole = f.read()
                whole = whole[:whole.rfind(b'\n') + 1]
                f.truncate(len(whole))
            done = {json.loads(line)['id'] for line in whole.splitlines()}
        place = br.read_json(self.place) or {}
        titles = place.get('titles') or []
        for t in titles:
            if t['id'] in done:
                t['state'] = 'done'
        return titles, place.get('kinds'), place.get('depths')

    def save(self, titles, kinds, depths):
        pool.write_json(self.place, f'{{"v": 1,\n "kinds": {json.dumps(kinds)},\n "depths": {json.dumps(depths)},\n "titles": {pool.dump_lines(titles)}}}\n')

    def add(self, line):
        """Writes a finished title's line; returns why not when it may not be kept."""
        text = json.dumps(line, ensure_ascii=False)
        why = unclean(text, self.secrets)
        if not why:
            with open(self.recording, 'a') as f:
                f.write(text + '\n')
                f.flush()
                os.fsync(f.fileno())
        return why


def new_titles(cfg, io, kinds, name):
    """Titles of these kinds never played before, as the recording keeps them; the ledger has them first (draw.py)."""
    now = datetime.datetime.fromtimestamp(io.time(), datetime.timezone.utc)
    ledger = cfg.get('ledger') or os.path.join(cfg['runs_root'], 'titles-played.json')
    try:
        drawn = draw.draw(pool.tmdb_getter(cfg['test_dir'], io.http), draw.read_ledger(ledger), kinds, io.rng, now.date().isoformat())
    except (draw.Refused, pool.TmdbError) as e:
        raise Refused(str(e)) from None
    draw.add_to_ledger(ledger, drawn, f'head start recording {name}', now.isoformat(timespec='seconds'))
    return [{'type': t, 'id': tid, 'label': label, 'kind': kind, 'date': date, 'state': 'waiting'} for t, tid, label, kind, date in drawn]


# --------------------------------------------------------------------------- the recording


class Recorder:
    def __init__(self, cfg, io, folder, home, standin, allowances, names):
        self.cfg, self.io, self.folder, self.home, self.standin, self.allowances, self.names = cfg, io, folder, home, standin, allowances, names
        self.titles, self.kinds, self.depths, self.child = [], {}, depths_of(cfg), None
        self.tried, self.swaps_in_a_row, self.refused_before = 0, 0, False

    # ----------------------------------------------------------------- the titles

    def run(self):
        self.titles, kinds, depths = self.folder.open()
        if depths and depths != self.depths:
            say = lambda d: _and(f'{self.names[s]} {d[s]}' for s in INDEXERS)  # noqa: E731
            raise Refused(f'This recording began with {say(depths)} copies a title, and the setting is now {say(self.depths)}: '
                          'it cannot change halfway. Start a recording with another name, or put DEPTH back (headstart_record.py).')
        self.kinds = kinds or self.cfg.get('kinds') or KINDS
        if not self.titles:
            self.io.say(f'Drawing {self.total()} titles.')
            self.titles = new_titles(self.cfg, self.io, self.kinds, self.cfg['name'])
            self.io.rng.shuffle(self.titles)  # the kinds mixed, so an early look at the recording has some of each
        self.save()
        while True:
            self.refill()
            title = next((t for t in self.titles if t['state'] == 'waiting'), None)
            if title is None:
                return
            self.record_title(title)

    def save(self):
        self.folder.save(self.titles, self.kinds, self.depths)

    def count(self, state):
        return sum(t['state'] == state for t in self.titles)

    def total(self):
        return sum(self.kinds.values())

    def record_title(self, title):
        """One turn of the title: records it, swaps it, or puts it at the end of the list, through every pause on the way."""
        refused, silent = 0, []
        while True:
            self.wait_for_room()
            self.io.say(f"Title {self.count('done') + 1} of {self.total()}: {title['label']} ({title['kind']}).")
            stuck = [silent[0]] if len(silent) == TRIES - 1 and silent[0] and len(set(silent)) == 1 else []
            what, got = self.try_once(title, stuck)
            if what == 'line':
                why = self.folder.add(got)
                if why:
                    return self.swap(title, f'its line was not written: {why}')
                title['state'] = 'done'
                self.save()
                self.keep_downloads()
                self.swaps_in_a_row, self.refused_before = 0, False
                checks = [c['check'] for c in got['copies'].values()]
                healthy = sum(bool(c) and c['verdict'] == 'healthy' for c in checks)
                return self.io.say(f'  Recorded: {len(checks)} copies, {healthy} healthy.')
            if what == 'swap':
                return self.swap(title, got)
            if what == 'limit':
                self.wait_for_limit(*got)
                continue
            refused += 1
            silent.append(got.get('copy'))
            self.pause(f"{got['why']} (try {refused} of {TRIES})", self.io.time() + (LIMIT_PAUSE_S if self.refused_before else REFUSED_PAUSE_S))
            if refused == TRIES:
                # The trouble is no hiccup: the next title waits longer between its tries.
                self.refused_before = True
                return self.swap(title, f"refused {TRIES} times, twice over: {got['why']}") if title.get('put_last') else self.put_last(title, got['why'])

    def put_last(self, title, why):
        """A title refused TRIES times: at the end of the list it has one more turn."""
        title['put_last'] = why = plain_reason(why, self.folder.secrets)
        self.titles.remove(title)
        self.titles.append(title)
        self.gave_up(f'Put at the end of the list, for one more turn: {why}', why)

    def swap(self, title, why):
        why = plain_reason(why, self.folder.secrets)
        title.update(state='swapped', why=why)
        self.gave_up(f"Swapped for another {title['kind']} title: {why}", why)

    def gave_up(self, what, why):
        self.swaps_in_a_row += 1
        self.save()
        self.io.say(f'  {what}.')
        if self.swaps_in_a_row >= MOST_SWAPS:
            raise Refused(f'{MOST_SWAPS} titles in a row could not be recorded, the last because {why}: something is wrong, so it stopped. '
                          'What is recorded is kept; the same command goes on.')

    def refill(self):
        """Draws a title for each swapped one, of its kind."""
        for tried in range(1, TRIES + 1):
            short = {k: n - sum(t['kind'] == k and t['state'] != 'swapped' for t in self.titles) for k, n in self.kinds.items()}
            short = {k: n for k, n in short.items() if n > 0}
            if not short:
                return
            try:
                self.titles += new_titles(self.cfg, self.io, short, self.cfg['name'])
                return self.save()
            except Refused as e:
                if tried == TRIES:
                    raise
                self.pause(str(e).rstrip('.'), self.io.time() + REFUSED_PAUSE_S)

    # ----------------------------------------------------------------- the pauses

    def pause(self, why, until):
        at = datetime.datetime.fromtimestamp(until, datetime.timezone.utc).isoformat()
        self.io.say(f'  Paused: {why}. It goes on by itself on {board_words.day_clock(at)} US Central.')
        self.io.sleep(max(0, until - self.io.time()))

    def wait_for_room(self):
        """Goes on while every indexer has a search and a download left; otherwise waits for each that has not."""
        while True:
            left = self.allowances.read()
            out = [(s, k) for s in INDEXERS for k in allowance.KINDS if left[s][k] < 1]
            if not out:
                return
            why = _and(f"{self.names[s]}'s {allowance.KIND_NAMES[k]} of the day are used up" for s, k in out)
            self.pause(why, max(self.allowances.room_at(s) for s, _ in out).timestamp())

    def wait_for_limit(self, slug, kind, said):
        """An indexer's limit came while a title was recorded: by the count, or because the indexer said so."""
        name, what = self.names[slug], allowance.KIND_NAMES[kind]
        if self.allowances.read()[slug][kind] < 1:
            return self.pause(f"{name}'s {what} of the day are used up; the title is done again from its start", self.allowances.room_at(slug).timestamp())
        if said:
            self.pause(f'{name} says its limit is reached, before the count of its {what} does; the title is done again from its start',
                       self.io.time() + LIMIT_PAUSE_S)
        return None

    # ----------------------------------------------------------------- one try of one title

    def trouble(self, left):
        """What ends a try at once: ('limit', (slug, kind, whether the indexer said so)), ('refused', {'why'}) or None."""
        said = self.standin.state.limit_reached
        if said:
            return 'limit', (said['indexer'], 'download' if said['request'].startswith('nzb') else 'search', True)
        lines = self.standin.seen()
        for slug, kind, _ in allowance.requests_of(lines):
            left[slug][kind] -= 1
            if left[slug][kind] < 0:
                return 'limit', (slug, kind, False)
        failed = next((m for m in map(ERROR_LINE.match, lines) if m), None)
        if failed:
            how = {'502': 'did not answer a search', '200': 'answered a search with an error'}.get(failed[2], f'answered a search with HTTP {failed[2]}')
            return 'refused', {'why': f'{self.names[failed[1]]} {how}'}
        return None

    def try_once(self, title, stuck):
        """('line', the title's line), ('swap', why), ('limit', …) or ('refused', {'why', 'copy'}): the last two leave nothing behind."""
        self.tried += 1
        self.standin.new_list(f'try-{self.tried}')
        left = self.allowances.read()
        fresh = lambda: {s: dict(k) for s, k in left.items()}  # noqa: E731
        self.restore_downloads()
        result = os.path.join(self.home, 'result.json')
        with contextlib.suppress(FileNotFoundError):
            os.remove(result)
        self.start_child({'title': {k: title[k] for k in ('type', 'id')}, 'depths': {name: self.depths[s] for s, name in self.names.items()},
                          'seed': self.io.rng.getrandbits(32), 'clockOffsetMs': round((self.io.time() - time.time()) * 1000),
                          'standin': self.standin.origin, 'stuck': stuck})
        stop, end = None, time.monotonic() + CHILD_LIMIT_S
        while self.child.poll() is None and not stop:
            stop = self.trouble(fresh()) or (('refused', {'why': f'its recording took over {CHILD_LIMIT_S // 60} minutes'}) if time.monotonic() > end else None)
            time.sleep(0.05)
        self.stop_child()
        settled = self.standin.settle()
        stop = self.trouble(fresh()) or stop
        if stop:
            return stop
        got = br.read_json(result) or {'crash': 'it ended without an answer'}
        if 'swap' in got or 'line' in got:
            why = self.no_turn()
            if why:
                return 'refused', {'why': why}
        if 'swap' in got:
            return 'swap', got['swap']
        if 'line' not in got:
            return 'refused', {'why': got.get('refused') or f"the recorder's own program failed: {got.get('crash')}", 'copy': got.get('copy')}
        for x in got['slow']:
            why = self.not_slow(got['line']['copies'][x['id']]['indexer'], x['token'], settled)
            if why:
                return 'refused', {'why': why}
        return 'line', self.line_of(title, got)

    def no_turn(self):
        """Why a title may not count, or None: an indexer that was not searched, or whose answer was no search answer (a web
        page, an HTTP 404). The app reads such an answer as no results."""
        rows = self.standin.searches()
        for slug, name in self.names.items():
            mine = [r for r in rows if r['indexer'] == slug]
            no = next((r for r in mine if r['results'] is None), None)
            if no:
                return f'{name} answered a search with ' + ('something that is no search answer' if no['status'] == 200 else f"HTTP {no['status']}")
            if not mine:
                return f'{name} was not searched'
        return None

    def not_slow(self, name, token, settled):
        """Why a download over the app's 30 s limit is a refusal, or None when the indexer was sending it all along. `token`:
        its link's, whose key every line of the stand-in about it holds."""
        key = indexer_standin.cache_key('nzb', [('token', token)])[:12]
        for m in filter(None, map(NZB_LINE.match, self.standin.seen())):
            if self.names[m[2]] == name and m[3] == key:
                return None if m[1] == 'RECORD' else f'{name} did not answer a download'
        return None if not settled else f'{name} did not answer a download'

    def line_of(self, title, got):
        arrivals = [{'indexer': self.names[r['indexer']], 'ms': r['answered_ms'] - got['asked'], 'results': r['results']}
                    for r in self.standin.searches() if r['asked_ms'] >= got['asked']]
        line = got['line']
        return {'v': 1, **{k: title[k] for k in ('id', 'type', 'label', 'kind', 'date')},
                'recorded_at': datetime.datetime.fromtimestamp(self.io.time(), datetime.timezone.utc).isoformat(timespec='seconds'),
                'indexers': list(self.names.values()), **{k: line[k] for k in ('first_answerer', 'download_ms', 'in_flight', 'length')},
                'arrivals': sorted(arrivals, key=lambda a: a['ms']), **{k: line[k] for k in ('list_ms', 'lists', 'clues', 'copies')}}

    # ----------------------------------------------------------------- its program

    def start_child(self, job):
        env = {k: os.environ[k] for k in ('PATH', 'HOME', 'LANG', 'TMPDIR') if k in os.environ}
        self.child = subprocess.Popen(['node', *self.io.node_args, '--import', 'tsx', RECORD_TS, self.home], cwd=self.home,
                                      env={**env, **self.io.child_env}, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, text=True)
        with contextlib.suppress(BrokenPipeError):
            self.child.stdin.write(json.dumps(job) + '\n')
            self.child.stdin.flush()  # and left open: the child ends when it closes

    def stop_child(self):
        if self.child:
            self.child.kill()
            self.child.wait()
            with contextlib.suppress(BrokenPipeError):
                self.child.stdin.close()
            self.child = None

    # The app's counts of its NZB downloads live through the titles and a restart; a try that was dropped leaves none.

    def restore_downloads(self):
        stats = os.path.join(self.home, 'config', 'stats.json')
        if os.path.exists(self.folder.downloads):
            shutil.copy(self.folder.downloads, stats)
        else:
            with contextlib.suppress(FileNotFoundError):
                os.remove(stats)

    def keep_downloads(self):
        text = testbed._read_text(os.path.join(self.home, 'config', 'stats.json'))
        if text and not unclean(text, self.folder.secrets):
            pool.write_json(self.folder.downloads, text)


def _on_signal(*_):
    for s in SIGNALS:
        signal.signal(s, signal.SIG_IGN)  # a second one must not cut the tidying short
    raise Stopped


@contextlib.contextmanager
def _signals():
    if threading.current_thread() is not threading.main_thread():
        yield
        return
    old = {s: signal.signal(s, _on_signal) for s in SIGNALS}
    try:
        yield
    finally:
        for s, h in old.items():
            signal.signal(s, h)


def record(cfg, io=None):
    """Records until every title is done, and returns 'done'; 'stopped' after Ctrl-C or SIGTERM. Refused, with the sentence
    to show, when it cannot start or go on. The same call goes on where the last one ended."""
    io, name = io or RealIO(), cfg['name']
    if not SAFE_NAME.match(name) or checkwatch.FOLDER_START.match(name):
        raise Refused(f"{name!r} is no name for a recording: letters, digits, dots and dashes, and not a check folder's.")
    if not os.path.isdir(os.path.join(REPO, 'node_modules')):
        raise Refused(f'{REPO} has no node_modules: run npm ci there first.')
    keys = read_keys(allowance.limits_path(cfg))
    os.makedirs(cfg['runs_root'], exist_ok=True)
    try:
        with _signals(), _the_runs_root(cfg['runs_root']):
            if io.check_running():
                raise Refused('A real-use check is running: the recording uses the same indexers and Usenet login, so it waits for the check to end.')
            folder, allowances = Folder(cfg['runs_root'], name, secrets_of(cfg, keys)), Allowance(cfg, io)
            with _private_home(private_parent(cfg), cfg['test_dir']) as home:
                os.makedirs(os.path.dirname(folder.log), exist_ok=True)
                standin = Standin(keys, os.path.join(home, 'standin'), folder.log, io.time)
                recorder = None
                try:
                    settings, names = app_settings(cfg['test_dir'], standin.origin)
                    _write_private(os.path.join(home, 'config', 'config.json'), json.dumps(settings))
                    recorder = Recorder(cfg, io, folder, home, standin, allowances, names)
                    recorder.run()
                    io.say(f"Done: {recorder.count('done')} titles recorded, {recorder.count('swapped')} swapped, in {folder.dir}.")
                    return 'done'
                finally:
                    if recorder:
                        recorder.stop_child()
                    standin.close()
    except Stopped:
        io.say('Stopped. What is recorded is kept; the title under way is done again. The same command goes on.')
        return 'stopped'


def forecast(limits, kinds=None, depths=None):
    """How long a recording takes by the indexers' daily limits (allowance.load_limits), before swaps and refusals: {'titles', 'days',
    'by': {slug: {'search': needed, 'download': needed, 'days'}}, 'tight': (slug, kind)}. `days` counts whole allowances used."""
    kinds, depths = kinds or KINDS, depths or DEPTH
    films = sum(n for k, n in kinds.items() if draw.KINDS[k].title_type == 'movie')
    titles = sum(kinds.values())
    searches = films * MOST_SEARCHES['movie'] + (titles - films) * MOST_SEARCHES['series']
    by, share = {}, {}
    for slug in INDEXERS:
        need = {'search': searches, 'download': titles * depths[slug]}
        share.update({(slug, k): need[k] / limits[slug][k] for k in allowance.KINDS})
        by[slug] = {**need, 'days': round(max(share[slug, k] for k in allowance.KINDS), 2)}
    tight = max(share, key=share.get)
    return {'titles': titles, 'days': round(share[tight], 2), 'by': by, 'tight': tight}

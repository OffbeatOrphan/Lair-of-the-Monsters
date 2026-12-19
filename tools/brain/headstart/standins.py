"""The stand-in world of the Head start recorder (#1035), for its tests and a dry run: everything the recorder reaches, on this
machine alone (standins.mjs), in a folder of its own. Nothing of it can ask the internet anything.

    with standins.world(folder, kinds={...}, limit={...}, error={...}, alone=[...]) as w:
        headstart_record.record(w.cfg, w.io)

The clock is shortened: a pause moves it on and takes no time.
"""
import contextlib
import datetime
import json
import os
import random
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import allowance  # noqa: E402
import headstart_record  # noqa: E402
import pool  # noqa: E402

NAMES = {'althub': 'altHUB', 'ninjacentral': 'NinjaCentral', 'nzbgeek': 'NZBGeek', 'drunkenslug': 'DrunkenSlug'}
KEYS = {slug: f'{slug}-synthetic-key-{n}7f3a' for n, slug in enumerate(NAMES)}
TMDB_KEY = 'synthetic-tmdb-key'
NEWS_PASSWORD = 'synthetic-news-password'
DELAYS = {'althub': 20, 'ninjacentral': 60, 'nzbgeek': 130, 'drunkenslug': 90}  # ms
LIMITS = {'althub': (5000, 1000), 'ninjacentral': (2000, 450), 'nzbgeek': (5000, 1000), 'drunkenslug': (1000, 100)}
ANIME_LISTS = ('fribb', 'manami', 'kitsu-imdb', 'anitrakt-movies', 'anitrakt-tv', 'anime-lists')


class WorldIO(headstart_record.RealIO):
    """The recorder's way out, in the world: its clock jumps over each pause, and it keeps what was said."""

    def __init__(self, hosts, strays, seed=1, say=None, everyday=None):
        super().__init__(random.Random(seed))
        self.ahead, self.said, self.pauses, self.tell, self.used = 0.0, [], [], say, everyday or (lambda since: [])
        self.tmdb = hosts['api.themoviedb.org']
        self.node_args = ('--import', os.path.join(HERE, 'standins_loopback.mjs'))
        self.child_env = {'STANDIN_HOSTS': json.dumps(hosts), 'STANDIN_STRAYS': strays}

    def time(self):
        return time.time() + self.ahead

    def sleep(self, seconds):
        self.pauses.append(seconds)
        self.ahead += seconds

    def say(self, line):
        self.said.append(line)
        if self.tell:
            self.tell(line)

    def http(self, url, headers):
        return pool.real_http(url.replace('https://api.themoviedb.org', f'http://127.0.0.1:{self.tmdb}'), headers)

    def everyday(self, since, slugs):
        return self.used(since), None

    def check_running(self):
        return False


class World:
    def __init__(self, cfg, io, ports, strays):
        self.cfg, self.io, self.ports, self._strays = cfg, io, ports, strays
        self.folder = os.path.join(cfg['runs_root'], cfg['name'])

    def seen(self, slug):
        """What a fake indexer was asked: {'searches', 'downloads', 'order' (the titles, as first searched for)}."""
        with urllib.request.urlopen(f"http://127.0.0.1:{self.ports['indexers'][slug]}/_seen", timeout=5) as r:
            return json.loads(r.read())

    def strays(self):
        """The hosts off this machine the recorder's child tried to reach."""
        try:
            with open(self._strays) as f:
                return f.read().split()
        except FileNotFoundError:
            return []

    def lines(self):
        """The recording so far."""
        try:
            with open(os.path.join(self.folder, 'recording.jsonl')) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def titles(self):
        with open(os.path.join(self.folder, 'titles.json')) as f:
            return json.load(f)['titles']


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(data, f, indent=2)


def test_copy(news):
    """A test copy's settings as the recorder finds them: DrunkenSlug a backup, another indexer beside the four."""
    caps = {'version': 2, 'movieSearchParams': ['q', 'imdbid'], 'tvSearchParams': ['q', 'imdbid', 'season', 'ep']}
    row = {'apiKey': 'stand-in', 'enabled': True, 'caps': caps, 'timeoutEnabled': True, 'timeout': 10}
    return {
        'indexers': [*({**row, 'name': name, 'url': f'http://host.docker.internal:1340/{slug}/api', 'backup': slug == 'drunkenslug'}
                       for slug, name in NAMES.items()), {**row, 'name': 'Another', 'url': 'http://host.docker.internal:1340/another/api'}],
        'searchConfig': {'tmdbApiKey': TMDB_KEY},
        'healthChecks': {'enabled': True, 'providers': [{
            'id': 'news', 'name': 'News', 'host': '127.0.0.1', 'port': news, 'useTLS': False, 'username': 'reader',
            'password': NEWS_PASSWORD, 'enabled': True, 'type': 'pool', 'connections': 20}]},
    }


@contextlib.contextmanager
def world(folder, kinds, name='recording', limit=None, error=None, page=None, alone=(), delays=None, limits=None, seed=1, say=None, everyday=None,
          news_down=0, uploads=4, maybes=0):
    """Starts the world in `folder` (made when missing) and gives its World: `cfg` and `io` for record(). What the indexers have:
    `uploads` n of a title each, `maybes` n of them. What goes wrong: `limit` {'slug', 'search' or 'download': n}, `error`
    {'slug', 'search': n}, `alone` [n, ...] and `news_down` n. All as standins.mjs says."""
    test_dir, strays = os.path.join(folder, 'test-copy'), os.path.join(folder, 'strays')
    private = os.path.join(folder, 'private')
    os.makedirs(private, exist_ok=True)
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    settings = {'keys': KEYS, 'tmdbKey': TMDB_KEY, 'delays': {**DELAYS, **(delays or {})}, 'limit': limit, 'error': error, 'page': page,
                'alone': list(alone), 'today': today, 'newsDown': news_down, 'uploads': uploads, 'maybes': maybes}
    proc = subprocess.Popen(['node', os.path.join(HERE, 'standins.mjs'), json.dumps(settings)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)
    try:
        ports = json.loads(proc.stdout.readline())
        _write(os.path.join(test_dir, 'config', 'config.json'), test_copy(ports['news']))
        for n in ANIME_LISTS:
            _write(os.path.join(test_dir, 'config', 'anime-db', f'{n}.json'), [])
        per_day = {**LIMITS, **(limits or {})}
        _write(os.path.join(test_dir, 'indexers.json'), {'indexers': {
            slug: {'url': f"http://127.0.0.1:{ports['indexers'][slug]}", 'apikey': KEYS[slug], 'search_per_day': per_day[slug][0],
                   'download_per_day': per_day[slug][1], 'reset': allowance.ROLLING} for slug in NAMES}})
        cfg = {'test_dir': test_dir, 'runs_root': os.path.join(folder, 'runs'), 'name': name, 'kinds': dict(kinds), 'private_dir': private}
        yield World(cfg, WorldIO(ports['hosts'], strays, seed, say, everyday), ports, strays)
    finally:
        proc.stdin.close()
        proc.wait(10)
        proc.stdout.close()

"""Shared pieces of the Brain tools: the ten titles, the timed HTTP read and a Stream play.

Change the title list here only.
The scripts run under `python3 -I`, which leaves the script's folder off sys.path; each one adds it before importing.
"""
import hashlib, os, re, time, urllib.request, urllib.error

DEFAULT_TEST_DIR = os.path.expanduser('~/kaijuflow-test')  # config folders with secrets; outside the repo (env TEST_DIR overrides in the tools)
LISTS = ('easy', 'hard')  # the lists of a tagged title list (#165), in the order the report and the pool show them
FAILURE_SIZE = 1242455  # KaijuFlow's failure video, served when a Source cannot play
OPEN_AGAIN_SIZE = 1002874  # its video for a link from before an update or no longer known: "open the title again" (#1126)
NOTICES = {FAILURE_SIZE: 'failure video', OPEN_AGAIN_SIZE: 'open the title again video'}  # served in place of the title's video
TITLES = [
    ('movie', 'tt1375666', 'Inception'), ('movie', 'tt0816692', 'Interstellar'),
    ('movie', 'tt15398776', 'Oppenheimer'), ('movie', 'tt0133093', 'The Matrix'),
    ('movie', 'tt1160419', 'Dune'), ('movie', 'tt0468569', 'The Dark Knight'),
    ('movie', 'tt0110912', 'Pulp Fiction'), ('series', 'tt0903747:1:1', 'Breaking Bad S01E01'),
    ('series', 'tt7366338:1:2', 'Chernobyl S01E02'), ('series', 'tt0944947:2:3', 'Game of Thrones S02E03'),
]


def session_key_title_part(title_type, vid):
    """The title's part of KaijuFlow's session key, `:<type>:<imdb id>:<season>:<episode>` (season and episode empty for
    a film): the key is `<manifest key>:<type>:<imdb id>:<season>:<episode>` (src/play/playContext.ts, sessionKeyOf)."""
    imdb, season, episode = (vid.split(':') + ['', ''])[:3]
    return f':{title_type}:{imdb}:{season}:{episode}'


def get(url, rng=None, timeout=330, limit=70000):
    """status, headers, body, timings {ready, first_byte (when a body is read), total} in seconds.

    status is None on a network error, with the message in headers['error']. limit=0 reads the whole body.
    """
    req = urllib.request.Request(url, headers={'Range': f'bytes={rng}'} if rng else {})
    t = time.time()
    timings = {}
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            timings['ready'] = time.time() - t
            first = r.read(1) if limit else b''
            if limit:
                timings['first_byte'] = time.time() - t
            body = first + (r.read(limit - 1) if limit else r.read())
            timings['total'] = time.time() - t
            return r.status, dict(r.headers), body, timings
    except urllib.error.HTTPError as e:
        timings.setdefault('ready', time.time() - t)
        return e.code, dict(e.headers), b'', timings
    except Exception as e:  # noqa: BLE001
        timings.setdefault('ready', time.time() - t)
        return None, {'error': str(e)}, b'', timings


def total_size(st, h):
    """Full file size from a 206 Content-Range, else Content-Length."""
    if st == 206:
        return int((h.get('Content-Range') or h.get('content-range') or '/0').split('/')[-1] or 0)
    return int(h.get('Content-Length') or h.get('content-length') or 0)


def finish(started):
    """The last log line of a run; a log without it is an unfinished run."""
    print(f'done in {time.time() - started:.1f} s', flush=True)


LISTED_SIZE_RE = re.compile(r'💾\s*(\d+(?:\.\d+)?\s?[KMGT]?B)\b')  # the size a side's list text states, after the disk sign


def listed_size(text):
    """The size a Stream's list text states ('95.01 GB'), or None."""
    found = LISTED_SIZE_RE.search(text or '')
    return found.group(1) if found else None


def play_stream(stream, timeout=120, measure=lambda body: None):
    """One 64 KiB read at the start of a Stream: does it play, and how fast (waited on for `timeout` seconds). `title`
    keeps the first 140 characters of the Stream's list text; `listed_size` is read from the whole text first, so a long
    release name cannot cut it off. `length_s` is what `measure` reads of the video's length in those first bytes (a
    check's, videolength.seconds, #611; passed in, as the integration suites borrow this file alone)."""
    text = ' '.join((stream.get('name', '') + ' ' + stream.get('title', '')).split())
    url = stream.get('url', '')
    if not url:
        return {'plays': False, 'note': 'no url (external player stream?)'}
    st, h, body, t = get(url, '0-65535', timeout=timeout, limit=65536)
    size = total_size(st, h)
    ctype = (h.get('Content-Type') or h.get('content-type') or '').split(';')[0]
    ok = st in (200, 206) and len(body) >= 1024 and size not in NOTICES
    note = None
    if size in NOTICES:
        note = NOTICES[size]
    elif st is None:
        note = h.get('error', 'network error')[:120]
    elif st not in (200, 206):
        note = f'HTTP {st}'
    elif len(body) < 1024:
        note = f'{len(body)} bytes'
    return {'plays': ok, 'status': st, 'ready_s': round(t['ready'], 2), 'first_byte_s': round(t.get('first_byte', t['ready']), 2),
            'total_s': round(t.get('total', t['ready']), 2), 'size': size, 'ctype': ctype, 'note': note,
            'sha': hashlib.sha256(body).hexdigest()[:16] if ok else None, 'length_s': measure(body) if ok else None,
            'title': text[:140], 'listed_size': listed_size(text)}


def seek_reads(url, size):
    """Seconds to the first byte of a 64 KiB read at each percent of the file, None when the read failed."""
    out = {}
    for pct in (50, 90):
        off = size * pct // 100
        st, h, body, t = get(url, f'{off}-{off + 65535}', timeout=120, limit=65536)
        out[str(pct)] = round(t.get('first_byte', t['ready']), 2) if st in (200, 206) and body else None
    return out


PACE_MAX_S = 60  # the longest rest an indexer's pace may ask for


def pace_of(ix):
    """The seconds of rest an indexer's key file entry asks for, or 0 (no pace) when it holds no number from 0 to PACE_MAX_S."""
    pace = ix.get('pace_s')
    return pace if type(pace) in (int, float) and 0 < pace <= PACE_MAX_S else 0

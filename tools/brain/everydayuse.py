"""What the everyday KaijuFlow (compose project `kaijuflow`, ADR 0016) used of the indexers (#650, spec #647), for the
status board's allowance. Read from its log in Docker (`docker ps -a`, `docker logs`): nothing is asked of it or of an
indexer, and it is never stopped.

Its log has one line per request it sends while searching and playing, in a release too: the step line `indexer_page`
for each page of a search (src/utils/stepTiming.ts), and "Downloading NZB from indexer: <address>" for each download
(src/backends/nzbGrab.ts; a cached NZB writes none). Not in it by indexer, so not counted: the settings app's own
tests of an indexer (a caps request or one test search).
Its stats.json is no use here: it counts a title's search as one, however many requests that took.
A download's address holds the indexer's key: no line of the log is kept, shown or put in an error.
"""
import datetime
import json
import re
import subprocess
from urllib.parse import urlsplit

import allowance
import brainrun

SERVICE = 'com.docker.compose.service'
APP = 'kaijuflow'  # KaijuFlow's own service in the project; the other is AltMount's, which asks no indexer
STEP = '[KF-STEP] '
DOWNLOAD = re.compile(r'Downloading NZB from indexer: (\S+)')


def docker(argv, timeout=60):
    """One docker command that only reads, as the board runs it."""
    return subprocess.run(argv, capture_output=True, text=True, errors='replace', timeout=timeout, check=False)


def _at(line):
    """A log line's time, from Docker's --timestamps; None when it has none."""
    try:
        return datetime.datetime.strptime(line[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def _request(line):
    """(indexer's name or its address's parts, kind) of a log line that is a request to an indexer, else None."""
    if STEP in line:
        if '"indexer_page"' not in line:
            return None
        step = json.loads(line.split(STEP, 1)[1])
        return ([step.get('source')], 'search') if step.get('step') == 'indexer_page' else None
    m = DOWNLOAD.search(line)
    return ((urlsplit(m.group(1)).hostname or '').split('.'), 'download') if m else None


def read_use(command, since, slugs):
    """([(slug, kind, when)] of every request the everyday KaijuFlow sent since `since`, None), as allowance.requests_in
    gives the stand-in's; or (None, why that is not known, as the end of a sentence about it). `slugs`: the key file's
    indexers (allowance.norm), matched by the indexer's name there or a part of a download's address. Stopped now, its
    log still says what it used."""
    try:
        r = command(['docker', 'ps', '-a', '--filter', f'label={brainrun.COMPOSE_PROJECT}={brainrun.EVERYDAY_PROJECT}',
                     '--format', '{{.Names}}\\t{{.Label "%s"}}\\t{{.Label "%s"}}' % (brainrun.COMPOSE_PROJECT, SERVICE)])
        if r.returncode != 0:
            return None, "Docker can't be read"
        rows = [ln.split('\t') for ln in r.stdout.splitlines()]
        names = [p[0] for p in rows if p[1:] == [brainrun.EVERYDAY_PROJECT, APP]]
        if not names:
            return None, 'Docker has no log of it'
        out = []
        for name in names:
            r = command(['docker', 'logs', '--timestamps', name])
            if r.returncode != 0:
                return None, "its log can't be read"
            streams = [s.splitlines() for s in (r.stdout, r.stderr)]
            first = [at for s in streams if s for at in [_at(s[0])] if at]
            if not first or min(first) > since:
                return None, "its log doesn't go back far enough"
            for line in streams[0]:
                at = _at(line)
                if at is None or at < since:
                    continue
                got = _request(line)
                if got is None:
                    continue
                slug = next((s for s in map(allowance.norm, got[0]) if s in slugs), None)
                if slug is None:
                    return None, 'it used an indexer the key file has no limits for'
                out.append((slug, got[1], at))
        return out, None
    except (OSError, subprocess.SubprocessError):
        return None, "Docker can't be read"
    except ValueError:  # a line cut short; never said with its text
        return None, "its log can't be read"

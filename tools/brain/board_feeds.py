"""The status board's freshness part (#501, #511): a feed the board cannot read keeps its last facts and the section
showing them says so in one line, with since when ("Couldn't read GitHub since 8:14 PM"); the board fixes what it can
by itself and notes it; a fix only the owner can make goes to the strip; an unknown cause starts one cheap fixing agent.

- **Keeper** runs every read of the Gatherer (statusboard.Gatherer): each feed by name ('GitHub', 'herdr', ...).
  A read that fails raises Unread (the Gatherer then keeps that feed's last facts) and is recorded with since when.
- **The board's own fix**: on the first failure of a run of failures it restarts its reader (the Gatherer's `restart`,
  for GitHub forgetting what it had cached) and reads once more; a read that works then is noted on the page for an
  hour (FIXED_SHOWN). herdr's fix is reading it again.
- **The owner's fix**: GitHub's login running out (LOGIN) sets the feed's `owner_fix`, which the strip shows
  (board_asks.waits): "Type `! gh auth login` in a session." Nothing else is tried.
- **Not the board's**: GitHub's own trouble (OUTSIDE: its 5xx answers, its rate limit, no network) is said and waited
  out; no fix, no agent.
- **An unknown cause** that lasts AGENT_AFTER starts one Sonnet agent through `kf-agent` (kf_agent), its brief limited
  to the board's reading code and logs, at most once per problem in AGENT_EVERY, recorded in the board's own state
  (FIXES, a JSON file outside both repos), so a restarted board does not start another.

Snapshot fact: `feeds` ({name: Feed}, board_snapshot.py). The `errors` fact keeps the other problems a part
reports itself (a check folder half written, two maps labelled current), said once under the strip.
"""
import datetime
import json
import os
import re
import subprocess

from board_words import CENTRAL, clock, e, iso, say, when
from kf_state import NOTES, REPO_DIR

FIXES = os.path.expanduser('~/.local/state/kf-statusboard/fixes.json')  # the board's own state: fixing agents started
LOGS = os.path.dirname(FIXES)
FIXED_SHOWN = 3600  # seconds a fix the board made stays noted on the page
AGENT_AFTER = 300  # seconds an unknown cause lasts before an agent starts (a passing glitch spends no usage)
AGENT_EVERY = 24 * 3600  # at most one fixing agent per problem in this many seconds (#501: once a problem a day)
OWNER_LOGIN = 'Type `! gh auth login` in a session.'
LOGIN = re.compile(r'gh auth login|HTTP 401|bad credentials|not logged in|authentication (failed|required)', re.I)
OUTSIDE = re.compile(r'HTTP 5\d\d|rate limit|could not resolve host|network is unreachable|no route to host|error connecting to|check your internet connection', re.I)


class Unread(Exception):
    """A feed could not be read; what it said is in the Keeper's facts."""


def _feed(name):
    return {'name': name, 'ok': True, 'read_at': None, 'since': None, 'error': '', 'owner_fix': None, 'fixed': None,
            'agent': None}


def problem_key(name, error):
    """One problem: a feed and what it said, numbers left out (a time or a line number does not make a new one)."""
    return f'{name}: ' + re.sub(r'\d+', '#', error)[:160]


def _slug(name):
    return re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')


class Keeper:
    """Each feed's freshness, the fix the board makes itself, and the fixing agent (module docstring). `state` is the
    board's own state file (None: kept in memory only); `start_agent(problem)` starts one fixing agent and returns one
    line saying what it did (None: no agent is started)."""

    def __init__(self, clock, state=None, start_agent=None):
        self.clock, self.state, self.start_agent = clock, state, start_agent
        self.feeds, self.fixed_at, self.tried = {}, {}, set()
        self.memory = {}

    def read(self, name, read, restart=None, fix=None, plain=()):
        """read() as it answers, or Unread. `restart` readies the board's reader to try again; `fix` says that fix on
        the page; an error of a `plain` type is said by its words alone (else with its type's name)."""
        now = self.clock()

        def said(ex):
            return str(ex) if isinstance(ex, plain) else f'{type(ex).__name__}: {ex}'
        try:
            got = read()
        except Exception as ex:  # noqa: BLE001  (one feed that cannot be read must not stop the board)
            error = said(ex)
            if self._mine(error) and name not in self.tried:
                self.tried.add(name)
                try:
                    if restart:
                        restart()
                    got = read()
                except Exception as ex2:  # noqa: BLE001
                    error = said(ex2)
                else:
                    self._ok(name, now, f'{fix or f"read {name} again"} at {clock(iso(now))} (it had said: {error})')
                    return got
            self._failed(name, now, error)
            raise Unread(error) from None
        self._ok(name, now)
        return got

    @staticmethod
    def _mine(error):
        return not LOGIN.search(error) and not OUTSIDE.search(error)

    def _ok(self, name, now, fixed=None):
        s = self.feeds.setdefault(name, _feed(name))
        s.update(ok=True, read_at=iso(now), since=None, error='', owner_fix=None, agent=None)
        self.tried.discard(name)
        if fixed:
            s['fixed'], self.fixed_at[name] = fixed, now
        elif s['fixed'] and now - self.fixed_at.get(name, now) > FIXED_SHOWN:
            s['fixed'] = None

    def _failed(self, name, now, error):
        s = self.feeds.setdefault(name, _feed(name))
        if s['ok']:
            s['since'] = iso(now)
        s.update(ok=False, error=error, fixed=None, owner_fix=OWNER_LOGIN if LOGIN.search(error) else None)
        if self._mine(error) and now - when(s['since']).timestamp() >= AGENT_AFTER:
            self._agent(s, now)

    def _agent(self, s, now):
        if not self.start_agent:
            return
        key = problem_key(s['name'], s['error'])
        state = self._load()
        rec = state.get(key)
        if rec and now - when(rec['at']).timestamp() < AGENT_EVERY:
            s['agent'] = rec
            return
        day = datetime.datetime.fromtimestamp(now, CENTRAL).strftime('%m%d')
        rec = {'name': f'board-fix-{_slug(s["name"])}-{day}', 'at': iso(now), 'said': '', 'started': False}
        state[key] = rec
        self._save(state, now)  # recorded before it starts, so a starter that dies half-way is not run again
        try:
            rec['said'] = self.start_agent({'feed': s['name'], 'error': s['error'], 'since': s['since'],
                                            'agent': rec['name']}) or 'started it'
            rec['started'] = True
        except Exception as ex:  # noqa: BLE001  (a starter that fails is said, and not run again that day)
            rec['said'] = str(ex) if isinstance(ex, NotStarted) else f'{type(ex).__name__}: {ex}'
        self._save(state, now)
        s['agent'] = dict(rec)

    def _load(self):
        if not self.state:
            return self.memory
        try:
            with open(self.state) as f:
                got = json.load(f)
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self, state, now):
        state = {k: v for k, v in state.items() if now - when(v['at']).timestamp() < 2 * AGENT_EVERY}
        if not self.state:
            self.memory = state
            return
        os.makedirs(os.path.dirname(self.state), exist_ok=True)
        tmp = self.state + '.tmp'
        with open(tmp, 'w') as f:
            json.dump(state, f, indent=1, sort_keys=True)
        os.replace(tmp, self.state)

    def fact(self):
        """The `feeds` fact: {name: Feed} (board_snapshot.py)."""
        now = self.clock()
        out = {}
        for name, s in self.feeds.items():
            s = dict(s)
            if s['fixed'] and now - self.fixed_at.get(name, now) > FIXED_SHOWN:
                s['fixed'] = None
            out[name] = s
        return out


BRIEF = (
    "You are the status board's fixing agent (#511), a cheap one-off: the board cannot read {feed} since {since}: "
    "{error}. Its cause is not one the board knows. The board is tools/brain/statusboard.py and its parts "
    "tools/brain/board_*.py (their tests: tools/brain/test_statusboard.py and tools/brain/test_board_*.py), served by "
    "the systemd user service kf-statusboard from {repo}. Work only on the board's reading code and its logs "
    "(`journalctl --user -u kf-statusboard --since -1d`); touch nothing else: never restart, stop or move the "
    "service, never run brainrun.py, testbed.py or docker, never change settings. Find the cause. If it is in the "
    "board's reading code, fix it in a new worktree on a new branch from origin/main, a red test first, run "
    "`npm run check:brain`, push the branch and open a draft PR (never merge it). If the cause is outside the board, "
    "say what it is and what would fix it. Report: {report}. From your first step keep {progress} beside it, "
    "updated after each step (what is done, what is next). End the report with one line, written after the push: "
    "`DONE <branch> <sha>` (the pushed head) or `BLOCKED: <why>`.")


class NotStarted(Exception):
    """kf-agent could not start the fixing agent; its words say why."""


WORKSPACE = 'KaijuFlow'  # the owner's herdr workspace, where kf-agent puts the fixing agent (the service is outside herdr)
START_WAIT = 120  # seconds kf_agent waits for kf-agent's answer (kf-agent itself waits about 35 s for the first turn)


KF_AGENT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kf-agent')  # this checkout's, not PATH's


def kf_agent(problem, run=subprocess.run, logs=LOGS, repo=REPO_DIR, notes=NOTES, kf_agent=KF_AGENT, env=None):
    """Start one Sonnet agent through `kf-agent` on a problem (Keeper's start_agent): its brief limited to the board's
    reading code and logs, put in the owner's herdr workspace (WORKSPACE) from outside herdr. Waits for kf-agent's
    answer (its words go to `logs`) and returns one line saying where it started; NotStarted says why it did not."""
    name = problem['agent']
    report = os.path.join(notes, 'board-fixes', f'{name}.md')
    brief = BRIEF.format(feed=problem['feed'], since=clock(problem['since']), error=problem['error'], repo=repo,
                         report=report, progress=report[:-3] + '-progress.md')
    os.makedirs(logs, exist_ok=True)
    cmd = [kf_agent, name, '--workspace', WORKSPACE, '--cwd', repo, '--model', 'sonnet', '--effort', 'medium',
           '--report', report, brief]
    try:
        done = run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=START_WAIT, env=env)
    except subprocess.TimeoutExpired:
        raise NotStarted(f'kf-agent did not answer in {START_WAIT} s') from None
    except OSError as ex:
        raise NotStarted(f'could not run kf-agent: {ex}') from None
    with open(os.path.join(logs, f'{name}.log'), 'w') as log:
        log.write((done.stdout or '') + (done.stderr or ''))
    words = (done.stderr or done.stdout or '').strip().splitlines()
    if done.returncode != 0:
        raise NotStarted(words[-1] if words else f'kf-agent stopped with {done.returncode}')
    pane = re.search(r'in pane (\S+)', done.stdout or '')
    return f'started it in herdr pane {pane.group(1) if pane else "?"}; its report: {report}'


# ---------------------------------------------------------------------------------------------------------- the page

def _line(s):
    if not s.get('ok'):
        had = f'Showing what it said at {clock(s["read_at"])}.' if s.get('read_at') else 'Nothing read yet.'
        words = f"Couldn't read {e(s['name'])} since {e(clock(s['since']))}: {e(s['error'])}. {had}"
        if s.get('owner_fix'):
            words += ' ' + say(s['owner_fix'])
        a = s.get('agent')
        if a and a.get('started') is False:
            words += f' The board could not start a fixing agent at {e(clock(a["at"]))}: {e(a["said"])}.'
        elif a:
            words += (f' Its cause is not one the board knows: a fixing agent, {e(a["name"])}, was started at '
                      f'{e(clock(a["at"]))} ({e(a["said"])}).')
        return f'<p class="stale" data-feed="{e(s["name"])}">{words}</p>'
    if s.get('fixed'):
        return f'<p class="fixed" data-feed="{e(s["name"])}">Fixed by the board: {e(s["fixed"])}.</p>'
    return ''


def said(snap, names, html):
    """A section's HTML with one line for each of its feeds (by name) not read, or lately fixed, put after its first
    heading (else first inside it)."""
    srcs = snap.get('feeds') or {}
    lines = ''.join(_line(srcs[n]) for n in names if n in srcs)
    if not lines:
        return html
    at = html.find('</h2>')
    if at >= 0:
        at += len('</h2>')
    elif (k := html.find('class="kicker"')) >= 0:  # the prototype's small card headings (#512's port)
        at = html.find('</div>', k) + len('</div>')
    else:
        at = html.find('>') + 1
    return html[:at] + lines + html[at:]


def errors_html(snap):
    lines = ''.join(f'<p>{e(x)}</p>' for x in snap.get('errors') or [])
    return f'<div class="errors">{lines}</div>' if lines else ''


CSS = '''
.errors{border-left:4px solid var(--red);padding:6px 12px;margin:12px 0;background:var(--panel)}.errors p{margin:2px 0}
.stale{border-left:4px solid var(--red);padding:4px 12px;margin:6px 0 12px;background:var(--panel)}
.fixed{color:var(--muted);margin:4px 0 10px}
'''

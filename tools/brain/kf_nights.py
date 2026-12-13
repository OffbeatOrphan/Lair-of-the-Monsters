"""kf-nights (#797, #773 point 5): quiet hours. At night the test machine runs main's tests again and again, to catch a test
that fails now and then before it holds up a merge.

    kf-nights              one look, every 5 minutes from the user timer kf-nights.timer: while it is night and the test
                           machine answers, run main's tests round and round until it is not night
    kf-nights --rounds N   stop after N rounds (a round: each test once), the night or not

Night: nobody has used the Dell (its keyboard, mouse) for KF_NIGHTS_IDLE_H hours (4, the owner's, 2026-12-09);
it ends as soon as someone uses it again, and its runs then stop at once. Its idle time is GNOME's own (Mutter's IdleMonitor:
the time since the last keyboard or mouse input to the desktop session), asked over the user's session bus. Not read: not
night. A night's runs stop once that has not been read, or the test machine has not answered, for 5 minutes
(KF_NIGHTS_NO_ANSWER_S): the ThinkPad's SSH refuses the Dell for 15 s to 10 minutes after bursts of connections that end
before they log in (OpenSSH's PerSourcePenalties), and a night is not ended for that.

A night runs `npm run check`, `npm run test:a4` and `npm run test:integration` on origin/main's newest commit (fetched
before each run), each through `kf-remote-test --if-free` (the test machine only; kept results are never read), at most
two at once, the test machine's other slots left free; a run that finds no free slot waits and tries again.

Every run's result goes to the night's log, ~/.local/share/kf-run/nights/<night>.log (tab-separated: start, seconds, exit
code, commit, command, the kept output or -); a failed run's output is kept in nights/<night>/. The night's summary,
nights/<night>-summary.md, is written after each run: a test that failed on a commit where it also passed is flaky. A night
with a fail is told by one `kf-alert` line with the summary's path, once, as soon as someone is at the Dell (its own idle
time under 5 minutes; told at once when that cannot be read). A night with no fail says nothing.

Turned off by KF_NIGHTS=0 or the file ~/.local/share/kf-run/nights.off.
"""
import argparse
import collections
import datetime
import fcntl
import glob
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import kf_merge  # noqa: E402

HOME = os.path.expanduser('~')
RUN_DIR = f'{HOME}/.local/share/kf-run'
OFF = f'{RUN_DIR}/nights.off'
NIGHTS = os.environ.get('KF_NIGHTS_DIR') or f'{RUN_DIR}/nights'
REPO = os.environ.get('KF_NIGHTS_REPO') or f'{HOME}/code/KaijuFlow'  # where main is fetched and sent from
TESTS = tuple(f'npm run {t}' for t in kf_merge.TESTS)  # main's tests: kf-merge's own list
AT_ONCE = 2  # of the test machine's slots
IDLE_H = float(os.environ.get('KF_NIGHTS_IDLE_H') or 4)
POLL_S = float(os.environ.get('KF_NIGHTS_POLL_S') or 60)  # a night's look at the Dell's idle time; a wait for a free slot
SUMMARY_LOCK = threading.Lock()  # a run's end and a look to tell both write the summary
SOMEONE_HERE_S = 300  # the Dell used in the last 5 minutes: someone is here to be told
# A night's runs stop when the Dell's idle time has not been read, or the test machine has not answered, this long.
NO_ANSWER_S = float(os.environ.get('KF_NIGHTS_NO_ANSWER_S') or 300)
CLOCK = os.environ.get('KF_NIGHTS_CLOCK')  # for test_kf_nights.py: a file whose number is the clock those 5 minutes are counted on
SAME_NIGHT_S = 600  # two looks that put the Dell's last use this close together see the same night
NO_SLOT, NO_ANSWER = 73, 75  # kf-remote-test: no run, so no result
NOT_FINISHED = (70, 255)  # kf-remote-test: the test machine could not finish the run; logged, not a result of the test
# The Dell's keyboard-and-mouse idle time, in ms ("t <ms>"), from GNOME's own idle monitor.
IDLE_READ = ['busctl', '--user', 'call', 'org.gnome.Mutter.IdleMonitor', '/org/gnome/Mutter/IdleMonitor/Core',
             'org.gnome.Mutter.IdleMonitor', 'GetIdletime']


def say(text):
    print(f'kf-nights: {text}', flush=True)


def idle_s():
    """Seconds since the Dell's keyboard or mouse was last used; None when it cannot be read."""
    try:
        out = subprocess.run(IDLE_READ, capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    m = re.fullmatch(r't (\d+)\s*', out)
    return int(m[1]) / 1000 if m else None


def someone_here():
    idle = idle_s()
    return idle is None or idle < SOMEONE_HERE_S


def off():
    return os.environ.get('KF_NIGHTS') == '0' or os.path.exists(OFF)


def write(path, text):
    tmp = f'{path}.tmp'
    with open(tmp, 'w') as f:
        f.write(text)
    os.replace(tmp, path)


# The night: nights/current.json holds its name and the Dell's last use before it.

def current():
    try:
        with open(f'{NIGHTS}/current.json') as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None


def the_night(idle):
    """The night's name: this one's, when the Dell's last use is the one it began after, else a new night's."""
    last_use = time.time() - idle
    now = current()
    if now and abs(now['last_use'] - last_use) <= SAME_NIGHT_S:
        return now['night']
    name = base = datetime.datetime.now().strftime('%Y-%m-%d-%H%M%S')
    n = 1
    while os.path.exists(f'{NIGHTS}/{name}.log'):
        n += 1
        name = f'{base}-{n}'
    write(f'{NIGHTS}/current.json', json.dumps({'night': name, 'last_use': last_use}) + '\n')
    open(f'{NIGHTS}/{name}.log', 'a').close()
    say(f'night {name} begins: the Dell unused for {idle / 3600:.1f} hours')
    return name


def end_night():
    now = current()
    if now:
        os.remove(f'{NIGHTS}/current.json')
        say(f'the night is over (night {now["night"]}): someone used the Dell')


# The night's log and summary.

def results(night):
    """(commit, command) -> {'passed': n, 'failed': [kept output], 'unfinished': [(code, kept output)]}, in log order."""
    out = collections.OrderedDict()
    try:
        with open(f'{NIGHTS}/{night}.log') as f:
            lines = f.read().splitlines()
    except FileNotFoundError:
        return out
    for line in lines:
        start, seconds, code, sha, command, kept = line.split('\t')
        r = out.setdefault((sha, command), {'passed': 0, 'failed': [], 'unfinished': [], 'first': start, 'last': start})
        r['last'] = start
        if code == '0':
            r['passed'] += 1
        elif int(code) in NOT_FINISHED:
            r['unfinished'].append((code, kept))
        else:
            r['failed'].append(kept)
    return out


def summarise(night):
    """Writes the night's summary; returns (flaky, failing every time)."""
    with SUMMARY_LOCK:
        return _summarise(night)


def _summarise(night):
    rs = results(night)
    flaky = [(k, r) for k, r in rs.items() if r['failed'] and r['passed']]
    failing = [(k, r) for k, r in rs.items() if r['failed'] and not r['passed']]
    unfinished = [(k, r) for k, r in rs.items() if r['unfinished']]
    n = sum(r['passed'] + len(r['failed']) for r in rs.values())
    starts = sorted(s for r in rs.values() for s in (r['first'], r['last']))
    commits = list(dict.fromkeys(sha for sha, _ in rs))

    def failed(entries):
        return [f'- `{cmd}` on {sha[:9]}: failed {len(r["failed"])} of {r["passed"] + len(r["failed"])}. Output: '
                + ', '.join(r['failed']) for (sha, cmd), r in entries] or ['None.']

    lines = [f'# Night {night}: main\'s tests on the test machine (#797)', '',
             f'{n} results on {len(commits)} commit(s) of main'
             + (f', from {starts[0]} to {starts[-1]} (UTC, run starts)' if starts else '')
             + f'. Every run: {NIGHTS}/{night}.log', '',
             '## Flaky: failed on a commit where it also passed', '', *failed(flaky), '',
             '## Failed every time on a commit', '', *failed(failing), '',
             '## Not finished by the test machine', '',
             *([f'- `{cmd}` on {sha[:9]}: ' + ', '.join(f'exit {c}, output {p}' for c, p in r['unfinished'])
                for (sha, cmd), r in unfinished] or ['None.']), '',
             '## Every commit', '']
    for sha in commits:
        lines.append(f'- {sha[:9]}: ' + '; '.join(f'`{cmd}` {r["passed"]} passed, {len(r["failed"])} failed'
                                                  for (s, cmd), r in rs.items() if s == sha))
    write(f'{NIGHTS}/{night}-summary.md', '\n'.join(lines) + '\n')
    return flaky, failing


def tell():
    """A night with a fail not yet told: one kf-alert line with its summary, once someone is here."""
    due = []
    for log in sorted(glob.glob(f'{NIGHTS}/*.log'))[-7:]:
        night = os.path.basename(log)[:-len('.log')]
        if os.path.exists(f'{NIGHTS}/{night}.told'):
            continue
        flaky, failing = summarise(night)
        if flaky or failing:
            due.append((night, len(flaky), len(failing)))
    if not due or not someone_here():
        return
    for night, flaky, failing in due:
        summary = f'{NIGHTS}/{night}-summary.md'
        subprocess.run(['kf-alert', f'Night tests of main: {flaky} flaky, {failing} failing every time. Summary: {summary}'],
                       stdin=subprocess.DEVNULL)
        open(f'{NIGHTS}/{night}.told', 'w').close()
        say(f'told: {summary}')


# The runs.

def main_sha():
    subprocess.run(['git', '-C', REPO, 'fetch', '-q', 'origin', 'main'], stdin=subprocess.DEVNULL, timeout=120)
    sha = subprocess.run(['git', '-C', REPO, 'rev-parse', '--verify', '-q', 'origin/main^{commit}'],
                         capture_output=True, text=True).stdout.strip()
    return sha or None


class Night:
    def __init__(self, night, rounds):
        self.night, self.rounds = night, rounds
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.started = {t: 0 for t in TESTS}
        self.running = set()
        self.silent_since = None  # the first of the test machine's no-answers since it last answered
        self.why = None
        os.makedirs(f'{NIGHTS}/{night}', exist_ok=True)

    def end(self, why):
        if not self.stop.is_set():
            self.why = why
            self.stop.set()

    def take(self):
        """The next test: of those not running now, the one run least, in TESTS' order. None: wait. False: all done."""
        with self.lock:
            if self.rounds is not None and all(n >= self.rounds for n in self.started.values()):
                return False
            free = [t for t in TESTS if t not in self.running and (self.rounds is None or self.started[t] < self.rounds)]
            if not free:
                return None
            t = min(free, key=lambda t: self.started[t])
            self.started[t] += 1
            self.running.add(t)
            return t

    def worker(self):
        while not self.stop.is_set():
            t = self.take()
            if t is False:
                return
            if t is None:
                self.stop.wait(min(POLL_S, 1))
                continue
            try:
                code = self.run(t)
            except Exception as e:  # noqa: BLE001 -- said, and the night stops, rather than a worker gone unseen
                self.end(f'{t}: {e!r}')
                raise
            finally:
                with self.lock:
                    self.running.discard(t)
            if code in (NO_SLOT, NO_ANSWER):
                with self.lock:
                    self.started[t] -= 1
                    if code == NO_SLOT:
                        self.silent_since = None
                    elif self.silent_since is None:
                        self.silent_since = monotonic()
                    silent = self.silent_since is not None and monotonic() - self.silent_since >= NO_ANSWER_S
                if silent:
                    self.end('the test machine does not answer')
                else:
                    self.stop.wait(POLL_S)
            elif code is not None:
                with self.lock:
                    self.silent_since = None

    def run(self, t):
        sha = main_sha()
        if not sha:
            self.end('no origin/main')
            return None
        fd, out = tempfile.mkstemp(prefix='.run-', suffix='.out', dir=f'{NIGHTS}/{self.night}')
        start = time.time()
        # Kept results are never read: the run goes to kf-remote-test itself (KF_RESULTS=0 too, should that ever read one).
        with os.fdopen(fd, 'w') as f:
            p = subprocess.Popen(['kf-remote-test', '--if-free', sha, '--', t], cwd=REPO, stdout=f, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, env=dict(os.environ, KF_RESULTS='0'), start_new_session=True)
        while p.poll() is None:
            if self.stop.wait(0.2):
                stop(p)
                os.remove(out)
                return None
        code = p.returncode
        if code in (NO_SLOT, NO_ANSWER):
            os.remove(out)
            return code
        kept = '-'
        if code != 0:
            kept = f'{NIGHTS}/{self.night}/{time.strftime("%H%M%S")}-{sha[:9]}-{t.split()[-1].replace(":", "-")}.out'
            os.replace(out, kept)
        else:
            os.remove(out)
        with self.lock:
            with open(f'{NIGHTS}/{self.night}.log', 'a') as log:
                log.write('\t'.join((datetime.datetime.fromtimestamp(start, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                                     str(round(time.time() - start)), str(code), sha, t, kept)) + '\n')
            summarise(self.night)
        say(f'{t} on {sha[:9]}: exit {code}' + ('' if kept == '-' else f', output kept: {kept}'))
        return code


def monotonic():
    """The clock a silence is counted on: time.monotonic(), or the test's (KF_NIGHTS_CLOCK)."""
    if not CLOCK:
        return time.monotonic()
    with open(CLOCK) as f:
        return float(f.read())


def stop(p):
    """Stops a run: its kf-remote-test and ssh go, and the test machine stops the run when the connection ends."""
    for sig, wait in ((signal.SIGTERM, 15), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            return
        try:
            p.wait(wait)
            return
        except subprocess.TimeoutExpired:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog='kf-nights', description=__doc__.split('\n\n')[0])
    ap.add_argument('--rounds', type=int, help='stop after this many rounds')
    args = ap.parse_args(argv)
    if off():
        say('turned off (KF_NIGHTS=0 or nights.off)')
        return 0
    os.makedirs(NIGHTS, exist_ok=True)
    lock = open(f'{NIGHTS}/.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0  # a night already runs, and tells
    tell()
    idle = idle_s()
    if idle is None:
        say("the Dell's idle time cannot be read: not night")
        return 0
    if idle < IDLE_H * 3600:
        end_night()
        return 0
    if subprocess.run(['kf-remote-test', '--state'], capture_output=True, stdin=subprocess.DEVNULL).returncode != 0:
        say('night, but the test machine does not answer')
        return 0
    night = Night(the_night(idle), args.rounds)
    signal.signal(signal.SIGTERM, lambda *_: night.end('stopped'))
    workers = [threading.Thread(target=night.worker, daemon=True) for _ in range(AT_ONCE)]
    for w in workers:
        w.start()
    answered = monotonic()
    while any(w.is_alive() for w in workers):
        workers[0].join(POLL_S) if workers[0].is_alive() else workers[-1].join(POLL_S)
        if not any(w.is_alive() for w in workers) or night.stop.is_set():
            continue
        if off():
            night.end('turned off')
            continue
        idle = idle_s()
        if idle is None:
            if monotonic() - answered >= NO_ANSWER_S:
                night.end("the Dell's idle time cannot be read")
            continue
        answered = monotonic()
        if idle < IDLE_H * 3600:
            night.end('someone used the Dell')
            end_night()
        tell()
    say(f'stopped: {night.why}' if night.why else f'{args.rounds} round(s) done')
    tell()
    return 0


if __name__ == '__main__':
    sys.exit(main())

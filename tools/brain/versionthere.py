"""The blank machine's test on the ThinkPad (#1301, spec #1273): what is sent there, and the two programs that run there around the steps
(versionsteps.py). versiontest.py, on the Dell, sends it, hears it and keeps the record. No checkout there is used.

What goes there is `job`: PROGRAM, the plan with its files, which are public or about to be, and the fingerprints of the machine's own
files. No key, no password and no setting of the owner's. START puts it in a folder of its own and starts `there`: two programs, and each
turns the machine off when the other ends in any way:
- the outer one keeps the turn of the live checks (turns.py) until the machine is off, and hears the Dell: a byte every BEAT. No byte for
  SILENCE, or the connection closed, and it ends the inner one and turns the machine off, by force after STOPPING;
- the inner one runs the steps.
What they say goes back as lines of JSON: ["ready"] or ["cannot", why], then ["say", words], ["log", words] and ["tell", state, step,
seconds, mark], at the end ["done", mark] or ["stop", why, what that leaves, step], and last ["off", whether no machine of this run is
on]. The mark is the fingerprint of the job as it was read there.
"""
import base64
import contextlib
import fcntl
import glob
import hashlib
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off
import checkwatch  # noqa: E402
import turns  # noqa: E402
import versionsteps  # noqa: E402
from versionsteps import MACHINE, MINUTE, UNIT, NotPassed  # noqa: E402

PROGRAM = ('versionthere.py', 'versionsteps.py', versionsteps.INSIDE, 'turns.py', 'checkwatch.py')
JOB = 'job.json'
SILENCE = float(os.environ.get('KF_STAND_IN_SILENCE', 60))  # seconds without a byte from the Dell: it is gone
BEAT = SILENCE / 12
STOPPING = 1.25 * MINUTE  # for the machine to shut down; its own run-inner gives it 60 seconds, then switches it off
LONGEST_TURN = 120 * MINUTE  # for a live check to end, as long as batchcheck.py waits
KVM = os.environ.get('KF_STAND_IN_KVM', '/dev/kvm')

# The machine's folder there. SAME is byte for byte as on the Dell: the scripts, the filter that keeps the machine out of the home network,
# Ubuntu's fingerprints of the base disk (`reset` holds the disk against them before each step), the unpacked QEMU. OWN is there too, and
# may be another.
SAME = ('start', 'stop', 'reset', 'run-inner', 'ssh', 'filter/filter.so', 'base/SHA256SUMS', 'seed/meta-data', 'qemu/usr')
OWN = ('login_key', 'password', 'seed/user-data', 'base/*.img', 'overlay/', 'log/')
RUN = ('start', 'stop', 'reset', 'run-inner', 'ssh', 'qemu/usr/bin/qemu-system-x86_64', 'qemu/usr/bin/qemu-img')

# What `python3 -I -c` runs there: it reads the job (12 digits, how long it is, then the job itself) and starts `there` from it.
START = """
import json, os, signal, sys, tempfile
def get(n):
    got = b''
    while len(got) < n:
        more = os.read(0, n - len(got))
        if not more:
            sys.exit('the job did not arrive whole')
        got += more
    return got
signal.alarm(120)
job = get(int(get(12)))
signal.alarm(0)
os.umask(0o077)
folder = tempfile.mkdtemp(prefix='kf-versiontest-')
for name, text in [*json.loads(job)['program'].items(), ('job.json', job.decode())]:
    with open(os.path.join(folder, name), 'w') as f:
        f.write(text)
os.execv(sys.executable, [sys.executable, '-I', os.path.join(folder, 'versionthere.py'), 'there'])
"""


# --- What it gets
def job(plan, passed, batches):
    """All that the ThinkPad gets for `plan`, as bytes. `batches`: where the live checks' turn is kept, from its home folder."""
    program = {}
    for name in PROGRAM:
        with open(os.path.join(HERE, name), encoding='utf-8') as f:
            program[name] = f.read()
    steps = [{'name': s.name, 'kind': s.kind, 'files': {path: base64.b64encode(data).decode() for path, data in s.files.items()}} for s in plan.steps]
    return json.dumps({'program': program, 'run': os.urandom(16).hex(), 'plan': {**vars(plan), 'steps': steps}, 'passed': list(passed),
                       'same': fingerprints(), 'batches': batches}).encode()


def plan_of(job):
    steps = [versionsteps.Step(s['name'], s['kind'], {path: base64.b64decode(data) for path, data in s['files'].items()}) for s in job['plan']['steps']]
    return versionsteps.Plan(**{**job['plan'], 'steps': tuple(steps)})


def mark(job):
    return hashlib.sha256(job).hexdigest()


# --- Whether the machine there may be started
def at(name):
    return os.path.join(MACHINE, name)


def fingerprints():
    """{path: its fingerprint} of this computer's SAME. OSError when one of them is not there."""
    found = {}
    for name in SAME:
        files = [os.path.join(folder, f) for folder, _, names in os.walk(at(name)) for f in names] if os.path.isdir(at(name)) else [at(name)]
        for path in files:
            if os.path.exists(path) or path == at(name):  # a link in QEMU's folder may lead to a package that is not unpacked
                with open(path, 'rb') as f:
                    found[os.path.relpath(path, MACHINE)] = hashlib.file_digest(f, 'sha256').hexdigest()
    return found


def not_ready(same):
    """Why the machine here may not be started, None when it may. `same`: the Dell's `fingerprints`. It is told on the Dell."""
    wrong = [f'{name} is missing' for name in same if not os.path.exists(at(name))]
    wrong += [f'{name} is missing' for name in OWN if not glob.glob(at(name))]
    if not wrong:
        here = fingerprints()
        wrong = [f'{name} is not the one of this computer' for name in same if here.get(name) != same[name]]
        wrong += [f'{name} may not be run' for name in RUN if not os.access(at(name), os.X_OK)]
        if os.stat(at('login_key')).st_mode & 0o077:
            wrong.append('login_key can be read by others')
    if wrong:
        more = f' and {len(wrong) - 3} more' if len(wrong) > 3 else ''
        return f"the blank machine there is not set up as here (~/kf-test-machine): {', '.join(wrong[:3])}{more}"
    if not os.access(KVM, os.R_OK | os.W_OK):
        return f'the user there may not use {KVM}, which the blank machine needs'
    if systemctl('show', '--property=Version').returncode:
        return "the user's systemd there does not answer, and the blank machine runs under it"
    return None


# --- The machine turned off, whatever happened to who turned it on
def systemctl(*argv):
    return subprocess.run(['systemctl', '--user', *argv], stdin=subprocess.DEVNULL, capture_output=True, text=True)


def is_off():
    """Whether no machine is on, or still going off."""
    r = systemctl('show', '--property=ActiveState', '--value', UNIT)
    return r.returncode == 0 and r.stdout.strip() in ('inactive', 'failed')


def turn_off():
    """Whether the machine is off, after `stop` or, when that takes longer than STOPPING, by force."""
    if is_off():
        return True
    with contextlib.suppress(OSError, subprocess.TimeoutExpired):
        subprocess.run([at('stop')], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=STOPPING)
    for _ in range(20):
        if is_off():
            return True
        systemctl('kill', '--signal=KILL', UNIT)
        time.sleep(0.5)
    return is_off()


# --- The two programs
class Gone(BaseException):
    """The Dell is gone, or wants this to end."""


class Words:
    """What is said to the Dell. Nothing here fails when nobody hears it: the machine is still to be turned off."""

    def __init__(self, marked):
        self.marked, self.half = marked, ''

    def send(self, *what):
        data = json.dumps(what).encode() + b'\n'
        with contextlib.suppress(OSError):
            while data:
                data = data[os.write(1, data):]

    def write(self, text):  # as sys.stdout
        *lines, self.half = (self.half + text).split('\n')
        for line in lines:
            self.send('say', line)

    def flush(self):
        pass

    @contextlib.contextmanager
    def log(self, step):
        """`step`'s log, for run_steps to write to."""
        class Log:
            write = staticmethod(lambda text: self.send('log', text))
        yield Log

    def tell(self, state, step, seconds=None):
        self.send('tell', state, step.name, seconds, self.marked)


class Dell:
    """The Dell as the outer program hears it."""

    def __init__(self):
        self.heard = time.monotonic()

    def wait(self, seconds):
        """Lets that time go by; Gone as soon as the Dell is."""
        until = time.monotonic() + seconds
        while True:
            left = min(until, self.heard + SILENCE) - time.monotonic()
            if select.select([0], [], [], max(0, left))[0]:
                if not os.read(0, 65536):
                    raise Gone
                self.heard = time.monotonic()
            elif time.monotonic() >= self.heard + SILENCE:
                raise Gone
            if time.monotonic() >= until:
                return


def take_turn(folder, who, wait):
    """The live checks' turn here, waited for with `wait(seconds)`; why it waits is said at once and every half minute."""
    said = None

    def pause():
        nonlocal said
        if said is None or time.monotonic() >= said + MINUTE / 2:
            said = time.monotonic()
            holds = turns.holder(os.path.join(folder, turns.LIVE))
            print(f"Waiting: the ThinkPad is busy, and the two never run at once ({'a live check' if holds.startswith(who) else holds})", flush=True)
        wait(MINUTE / 12)
    lock, _ = turns.take(folder, who, checkwatch.processes, LONGEST_TURN, LONGEST_TURN, pause)
    if not lock:
        raise NotPassed('The ThinkPad was still busy after two hours, so the test did not go on.', after='What passed before is kept.')
    return lock


def inner(plan, passed, words, folder, who, lock, outer_lives, is_ours):
    """Runs the steps, under the outer program's `lock`. `outer_lives` reads as closed once that program is gone."""
    alone, mine = [], []

    def ends(*_):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        sys.exit(1)

    def watch():
        os.read(outer_lives, 1)
        alone.append(True)
        os.kill(os.getpid(), signal.SIGTERM)

    def ours():
        mine.append(True)
        os.write(is_ours, b'x')

    def give_way():
        """The lock is one lock, though both programs have it open: let go here, it is free."""
        print('A live check waits for this test, and the machine does not start meanwhile: the check goes first.', flush=True)
        fcntl.flock(lock, fcntl.LOCK_UN)
        time.sleep(MINUTE / 6)  # longer than batchcheck.py's pause between two looks
        while True:
            take_turn(folder, who, time.sleep).close()
            with contextlib.suppress(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return

    signal.signal(signal.SIGTERM, ends)
    threading.Thread(target=watch, daemon=True).start()
    try:
        versionsteps.run_steps(plan, passed, words.log, words.tell, give_way, ours)
        end = ('done', words.marked)
    except NotPassed as e:
        end = ('stop', str(e), e.after, e.step)
    except BaseException as e:
        end = ('stop', f'The test broke off on the ThinkPad ({type(e).__name__}: {e}).', 'What passed before is kept.', None)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if mine:
        turn_off()
    words.send(*end)
    if alone:
        shutil.rmtree(HERE, ignore_errors=True)


def outer(job, words):
    plan, dell = plan_of(job), Dell()
    folder, who = os.path.join(os.path.expanduser('~'), job['batches']), f"the blank machine's test of {plan.number} (versiontest.py)"
    words.tell('waiting for a live check', next(s for s in plan.steps if s.name not in job['passed']))
    lock = take_turn(folder, who, dell.wait)
    outer_lives, held = os.pipe()
    ours, is_ours = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.setpgid(0, 0)
            os.close(held)
            inner(plan, job['passed'], words, folder, who, lock, outer_lives, is_ours)
        finally:
            os._exit(0)
    try:
        with contextlib.suppress(OSError):
            os.setpgid(pid, pid)  # whichever of the two comes first
        os.close(outer_lives)
        os.close(is_ours)
        while not os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
            dell.wait(MINUTE / 120)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        os.killpg(pid, signal.SIGKILL)  # the inner one and what it started; it is not reaped yet, so the number is still its own
        os.waitpid(pid, 0)
        off = turn_off() if os.read(ours, 1) else True
        lock.close()
        shutil.rmtree(HERE, ignore_errors=True)
        os.set_blocking(1, False)  # a dead line takes nothing more
        words.send('off', off)


def there():
    def ends(*_):
        raise Gone
    with open(os.path.join(HERE, JOB), 'rb') as f:
        data = f.read()
    job = json.loads(data)
    signal.signal(signal.SIGTERM, ends)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    with contextlib.suppress(OSError):
        os.setsid()  # the end of the connection ends no program here by itself
    os.environ.setdefault('XDG_RUNTIME_DIR', f'/run/user/{os.getuid()}')  # `systemctl --user` looks there
    words = sys.stdout = sys.stderr = Words(mark(data))
    try:
        why = not_ready(job['same'])
        if why:
            words.send('cannot', why)
            return 0
        words.send('ready')
        outer(job, words)
    except Gone:
        return 1
    except NotPassed as e:
        words.send('stop', str(e), e.after, None)
        words.send('off', True)
    finally:
        shutil.rmtree(HERE, ignore_errors=True)
    return 0


if __name__ == '__main__':
    if sys.argv[1:] != ['there'] or not os.path.exists(os.path.join(HERE, JOB)):
        sys.exit('versiontest.py starts this, on the ThinkPad: python3 -I tools/brain/versiontest.py <number>')
    sys.exit(there())

"""The steps of the blank machine's test (#707, #1301): what runs beside the blank test machine (~/kf-test-machine), here or on the
ThinkPad (versionthere.py). versiontest.py makes the plan, starts this and keeps the record. Nothing here needs a key, a file of the
owner's or another file of this repo but versiontest_inside.py.
"""
import contextlib
import dataclasses
import fcntl
import io
import os
import select
import subprocess
import sys
import tarfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MACHINE = os.path.expanduser('~/kf-test-machine')
INSIDE = 'versiontest_inside.py'
FOLDER = 'versiontest'  # in the machine's home folder
MINUTE = float(os.environ.get('KF_STAND_IN_MINUTE', 60))  # seconds
MEMINFO = os.environ.get('KF_STAND_IN_MEMINFO', '/proc/meminfo')
MIN_MEMORY_MIB = 6144  # 6 GB, matching ~/kf-test-machine/start
START_LOW_MEMORY = 'not started: under 6 GB of memory available'  # ~/kf-test-machine/start
START_CHECK_PLAYS = 'not started: a check is playing'  # the same
UNIT = 'kf-test-machine'  # the machine's, in the user's systemd


class NotPassed(Exception):
    """The steps stop here; the message says why, `after` what that leaves, `step` the step whose log says more."""

    def __init__(self, message, after='Nothing was changed.', step=None):
        super().__init__(message)
        self.after, self.step = after, step


@dataclasses.dataclass(frozen=True)
class Step:
    name: str  # as the record has it
    kind: str  # 'update' or 'failure', versiontest_inside.py's word
    files: dict  # {path: bytes}, all that the blank machine gets


@dataclasses.dataclass(frozen=True)
class Plan:
    number: str
    version_file: str  # its fingerprint: what a pass is a pass of
    rehearsal: bool
    steps: tuple


# --- The blank machine, by its own commands
def stream_output(proc, label, on_line=None, started=None):
    """Stream `proc.stdout` line by line as it comes, printing a heartbeat every 30 s (MINUTE / 2) of silence."""
    interval = MINUTE / 2
    started = time.monotonic() if started is None else started
    last_output = time.monotonic()
    fd = proc.stdout.fileno()
    buf = b''
    lines = []

    def emit(raw_line):
        nonlocal last_output
        line = raw_line.decode('utf-8', errors='replace')
        lines.append(line)
        last_output = time.monotonic()
        if on_line is not None:
            on_line(line)
        else:
            print('  ' + line, end='', flush=True)

    try:
        while True:
            wait_for = max(0.0, last_output + interval - time.monotonic())
            ready, _, _ = select.select([fd], [], [], wait_for)
            if ready:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                buf += chunk
                while b'\n' in buf:
                    raw_line, buf = buf.split(b'\n', 1)
                    emit(raw_line + b'\n')
            else:
                elapsed = int(time.monotonic() - started)
                print(f'  still running: {label} ({elapsed}s)', flush=True)
                last_output = time.monotonic()
    except BaseException:
        proc.terminate()
        raise
    if buf:
        emit(buf + (b'\n' if not buf.endswith(b'\n') else b''))
    return ''.join(lines)


def machine(*argv):
    with subprocess.Popen([os.path.join(MACHINE, argv[0]), *argv[1:]], stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        out = stream_output(p, f"the blank machine's `{argv[0]}`")
        code = p.wait()
    if code != 0:
        raise NotPassed(f"The blank machine's `{argv[0]}` says: {out.strip()}")


def machine_is_on():
    return subprocess.run(['systemctl', '--user', '-q', 'is-active', UNIT]).returncode == 0


def available_memory_mib():
    with open(MEMINFO, encoding='utf-8') as f:
        for line in f:
            if line.startswith('MemAvailable:'):
                return int(line.split()[1]) // 1024
    raise NotPassed(f'Could not read available memory from {MEMINFO}.')


def memory_timeout_error():
    free = available_memory_mib()
    if free < MIN_MEMORY_MIB:
        missing = MIN_MEMORY_MIB - free
        return NotPassed(
            f'Not enough memory after 10 minutes: {free} MiB ({free / 1024:.1f} GB) free, '
            f'{missing} MiB ({missing / 1024:.1f} GB) missing (needs 6 GB). Close something and run the same line again.')
    return NotPassed(
        'Not enough memory after 10 minutes: the blank machine kept refusing under 6 GB of memory available. '
        'Close something and run the same line again.')


def wait_for_memory(deadline=None, next_say=None):
    """Wait until `deadline` (default 10 minutes) for 6 GB of available memory, reporting free and missing at once and every 30s."""
    free = available_memory_mib()
    if free >= MIN_MEMORY_MIB:
        return next_say
    now = time.monotonic()
    if deadline is None:
        deadline = now + 10 * MINUTE
    if next_say is None:
        next_say = now
    while True:
        free = available_memory_mib()
        if free >= MIN_MEMORY_MIB:
            return next_say
        missing = MIN_MEMORY_MIB - free
        now = time.monotonic()
        if now >= deadline:
            raise memory_timeout_error()
        if now >= next_say:
            print(
                f'Waiting for memory: {free} MiB ({free / 1024:.1f} GB) free, '
                f'{missing} MiB ({missing / 1024:.1f} GB) missing (needs 6 GB)...',
                flush=True)
            next_say = now + MINUTE / 2
        time.sleep(min(MINUTE / 12, max(0.0, min(next_say, deadline) - time.monotonic())))


@contextlib.contextmanager
def the_machine():
    """The machine for this run alone."""
    try:
        fd = os.open(MACHINE, os.O_RDONLY)
    except FileNotFoundError:
        raise NotPassed(f'The blank test machine is not on this computer ({MACHINE}).') from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    except BlockingIOError:
        raise NotPassed('Another run of this test uses the blank machine.') from None
    finally:
        os.close(fd)


def send(files):
    """Puts {path: bytes} in the machine's FOLDER, with the program for it, in place of what was there."""
    with open(os.path.join(HERE, INSIDE), 'rb') as f:
        files = {INSIDE: f.read(), **files}
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode='w') as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o644
            tar.addfile(info, io.BytesIO(data))
    r = subprocess.run([os.path.join(MACHINE, 'ssh'), f'rm -rf {FOLDER} && mkdir {FOLDER} && tar -x -C {FOLDER}'],
                       input=packed.getvalue(), capture_output=True)
    if r.returncode != 0:
        raise NotPassed(f'The files could not be put on the blank machine: {r.stderr.decode(errors="replace").strip()}')


def inside(words, log, label='the blank machine test'):
    """Runs the program on the machine as root: its exit code. What it says goes to `log`, and shown up to a "---" line."""
    with open(os.path.join(MACHINE, 'password')) as f:
        password = (f.read().strip() + '\n').encode('utf-8')  # sudo's, on the machine
    with subprocess.Popen([os.path.join(MACHINE, 'ssh'), f'sudo -S /usr/bin/python3 -I {FOLDER}/{INSIDE} {words}'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as p:
        with contextlib.suppress(BrokenPipeError):
            p.stdin.write(password)
            p.stdin.close()
        show = True

        def on_line(line):
            nonlocal show
            log.write(line)
            show = show and not line.startswith('---')
            if show:
                print('  ' + line, end='', flush=True)

        stream_output(p, label, on_line=on_line)
        return p.wait()


# --- The steps
def run_steps(plan, passed, open_log, tell, give_way=None, ours=lambda: None):
    """Run each step of `plan` that is not in `passed`, on a blank machine of its own; NotPassed at the first that does not pass. What a
    step says goes to `open_log(step)`. How far it is goes to `tell(state, step, seconds=None)`, state 'waiting for memory',
    'running', 'passed' (which took `seconds`), 'failed' or 'stopped'. `ours` is called once the machine is this run's. `give_way`, for
    who keeps the live checks' turn, lets the check go first that waits for it and so keeps the machine from starting."""
    with the_machine():
        if machine_is_on():
            raise NotPassed('The blank machine is on, so someone may be using it. Turn it off first: ~/kf-test-machine/stop')
        ours()
        blank = False
        for step in plan.steps:
            if step.name in passed:
                continue
            print(f'Codename: Kaiju {plan.number}: {step.name}', flush=True)
            began = time.monotonic()
            attempted_start = False
            try:
                deadline, next_say = began + 10 * MINUTE, None
                while True:
                    tell('waiting for memory', step)
                    next_say = wait_for_memory(deadline, next_say)
                    tell('running', step)
                    if not blank:
                        machine('reset')
                        blank = True
                    attempted_start = True
                    try:
                        machine('start')
                    except NotPassed as start_err:
                        if give_way and START_CHECK_PLAYS in str(start_err):
                            attempted_start = False
                            tell('waiting for a live check', step)
                            give_way()
                            deadline, next_say = time.monotonic() + 10 * MINUTE, None
                            continue
                        if START_LOW_MEMORY not in str(start_err):
                            raise
                        attempted_start = False
                        now = time.monotonic()
                        if now >= deadline:
                            raise memory_timeout_error() from None
                        if next_say is None or now >= next_say:
                            free = available_memory_mib()
                            missing = max(0, MIN_MEMORY_MIB - free)
                            print(
                                f'Waiting for memory: {free} MiB ({free / 1024:.1f} GB) free, '
                                f'{missing} MiB ({missing / 1024:.1f} GB) missing (needs 6 GB)...',
                                flush=True)
                            next_say = now + MINUTE / 2
                        time.sleep(min(MINUTE / 12, max(0.0, deadline - time.monotonic())))
                        continue
                    blank = False
                    break
                send(step.files)
                with open_log(step) as log:
                    code = inside(f'{step.kind} {FOLDER}/plan.json', log, label=step.name)
                if code != 0:
                    raise NotPassed(f'Codename: Kaiju {plan.number} did not pass: {step.name}. Do not publish it.',
                                    after='The machine is off, its disk kept until the next run.', step=step.name)
            except BaseException as e:
                tell('failed' if isinstance(e, NotPassed) else 'stopped', step)
                if attempted_start:
                    try:
                        machine('stop')
                    except NotPassed as stop_err:
                        print(f'The blank machine may still be on. {stop_err}', file=sys.stderr)
                raise
            tell('passed', step, round(time.monotonic() - began, 2))
            print(f'Passed: {step.name}', flush=True)
            machine('reset')
            blank = True

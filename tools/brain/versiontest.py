"""The test before every publish (#707, spec #574, ADR 0017): a Version that the owner signed is tried on the blank test machine. Only
when that passed does the owner's `finish` (release.py) put the signature on the draft. Installed copies take no Version without it.

    python3 -I tools/brain/versiontest.py 0.1.2                             the whole test, after the owner's `sign`
    python3 -I tools/brain/versiontest.py rehearse 0.1.2                    rehearse on a published Version (leaves no pass record)
    python3 -I tools/brain/versiontest.py stand-in 0.1.2 [unsigned|changed] only the stand-in for the Releases list, on the
                                                                            machine while it is on (#582)

A session runs it (#1287). It takes no key of the owner's, drops one it is given, and never puts a signature on: it reads what `sign`
saved here (`signversion.saved`), which must fit the signed Version file, and the older Version, which is public. Each step starts on
a blank machine (~/kf-test-machine), with those exact files and the signature given to it as a published Release (versiontest_inside.py):
- the update from the newest published Version that has the Updater. With none, as for 0.1.1, from the newest Test Version
  before it; a Test Version is tried from that one too;
- a forced failure, from that same Version: it must go back by itself with the settings kept.
A passed step is kept with the signature, for that exact Version file, so a run that was stopped goes on where it was. After a
step that did not pass the machine is off with its disk kept, and the step's log says what happened. The machine does not start while a
live check plays. The first and the last line stop in an old or changed folder (freshfolder.py).
In three parts, for #1301: the plan (`make_plan`), the steps on the machine (`run_steps`), the record (`Keeper`).

`stand-in` gives the machine a Release's files: `unsigned` leaves the signature out, `changed` changes one letter of the Version file
after it was signed. A draft's needs the owner's key, so only the owner types that.
"""
import contextlib
import dataclasses
import datetime
import fcntl
import io
import json
import os
import re
import select
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off
import signversion  # noqa: E402  what the owner signed, and the record of what passed
import versionfile  # noqa: E402
from signversion import Stop, gh  # noqa: E402

MACHINE = os.path.expanduser('~/kf-test-machine')
INSIDE = 'versiontest_inside.py'
FOLDER = 'versiontest'  # in the machine's home folder
MINUTE = float(os.environ.get('KF_STAND_IN_MINUTE', 60))  # seconds
MEMINFO = os.environ.get('KF_STAND_IN_MEMINFO', '/proc/meminfo')
MIN_MEMORY_MIB = 6144  # 6 GB, matching ~/kf-test-machine/start
START_LOW_MEMORY = 'not started: under 6 GB of memory available'  # ~/kf-test-machine/start
PROGRESS_FILE = 'progress.json'  # beside tested.json: step, start and last duration
DURATIONS_FILE = os.path.join(signversion.SIGNED_FOLDER, 'versiontest-durations.json')
USAGE = __doc__.split('\n\n')[1]


def order(number):
    """A number to sort by: a Test Version comes before its Version."""
    base, test = versionfile.NUMBER.match(number).groups()
    return [int(p) for p in base.split('.')], int(test.rpartition('.')[2]) if test else float('inf')


def older_versions(number):
    """{number: its Version file, read} of the newest published Version to update from."""
    releases = json.loads(gh('release', 'list', '--limit', '1000', '--json', 'tagName,isDraft'))
    numbers = [r['tagName'][1:] for r in releases if not r['isDraft'] and versionfile.number_of_tag(r['tagName'])]
    numbers = sorted((n for n in numbers if order(n) < order(number)), key=order)

    def newest_with_updater(some):
        for n in reversed(some):
            v = signversion.version_file(n)[1]
            if 'rescue' in v:
                return {n: v}
        return {}
    found = {} if signversion.is_test(number) else newest_with_updater([n for n in numbers if not signversion.is_test(n)])
    found = found or newest_with_updater([n for n in numbers if signversion.is_test(n)])
    if not found:
        raise Stop(f'There is no published Version or Test Version with the Updater before {number}, so nothing to update from.')
    return found


def release_file(number, name):
    """The bytes of a file on Version `number`'s Release."""
    with tempfile.TemporaryDirectory(prefix='versiontest-') as folder:
        gh('release', 'download', versionfile.tag(number), '--pattern', name, '--dir', folder)
        with open(os.path.join(folder, name), 'rb') as f:
            return f.read()


def part(number, version, name):
    """A file of PARTS, held against the Version file."""
    data = release_file(number, versionfile.PARTS[name])
    if version.get(name) != versionfile.fingerprint(data):
        raise Stop(f"Codename: Kaiju {number}'s {versionfile.PARTS[name]} is not the one its Version file names.")
    return data


def on_github(number, version):
    """(the title and notes, {name: bytes} of the files its Version file names) of Version `number`'s Release, as `signversion.saved` has them of a signed draft."""
    about = json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'name,body'))
    return about, {file: part(number, version, name) for name, file in versionfile.PARTS.items()}


def served(number, data, signature, about, parts):
    """{path: bytes} for the stand-in: Version `number`'s Release."""
    files = {'.about.json': json.dumps(about).encode(), versionfile.FILE: data, signversion.SIGNATURE_FILE: signature,
             **{file: parts[file] for file in versionfile.PARTS.values()}}
    return {f'releases/{versionfile.tag(number)}/{name}': content for name, content in files.items() if content is not None}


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
        raise Stop(f"The blank machine's `{argv[0]}` says: {out.strip()}")


def machine_is_on():
    return subprocess.run(['systemctl', '--user', '-q', 'is-active', 'kf-test-machine']).returncode == 0


def available_memory_mib():
    with open(MEMINFO, encoding='utf-8') as f:
        for line in f:
            if line.startswith('MemAvailable:'):
                return int(line.split()[1]) // 1024
    raise Stop(f'Could not read available memory from {MEMINFO}.')


def memory_timeout_error():
    free = available_memory_mib()
    if free < MIN_MEMORY_MIB:
        missing = MIN_MEMORY_MIB - free
        return Stop(
            f'Not enough memory after 10 minutes: {free} MiB ({free / 1024:.1f} GB) free, '
            f'{missing} MiB ({missing / 1024:.1f} GB) missing (needs 6 GB). Close something and run the same line again.')
    return Stop(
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
        raise Stop(f'The blank test machine is not on this computer ({MACHINE}).') from None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    except BlockingIOError:
        raise Stop('Another run of this test uses the blank machine.') from None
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
        raise Stop(f'The files could not be put on the blank machine: {r.stderr.decode(errors="replace").strip()}')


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


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def read_json_dict(path):
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_json_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
    os.replace(path + '.new', path)


def load_last_durations():
    return read_json_dict(DURATIONS_FILE)


def save_last_duration(kind, seconds):
    durations = load_last_durations()
    durations[kind] = round(seconds, 2)
    write_json_atomic(DURATIONS_FILE, durations)


# --- 1. The plan: all that the steps need, from what was saved and the public older Version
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


def make_plan(number, data, version, signature, about, parts, rehearsal=False):
    """The Plan for the Version whose Version file is `data`, saying `version`."""
    release, steps = served(number, data, signature, about, parts), []
    for old, says in older_versions(number).items():
        files = {**release, 'plan.json': json.dumps({'older': says, 'new': version}).encode(), versionfile.PARTS['helper']: part(old, says, 'helper')}
        steps += [Step(signversion.UPDATE + old, 'update', files), Step(signversion.FAILURE + old, 'failure', files)]
    return Plan(number, versionfile.fingerprint(data), rehearsal, tuple(steps))


# --- 2. The steps, on the blank machine. This part needs the Plan and the machine, no key and no file of the owner's (#1301)
def run_steps(plan, passed, log_dir, tell):
    """Run each step of `plan` that is not in `passed`, on a blank machine of its own; Stop at the first that does not pass. What a
    step says goes to a file in `log_dir`. How far it is goes to `tell(state, step, seconds=None)`, state 'waiting for memory',
    'running', 'passed' (which took `seconds`), 'failed' or 'stopped'."""
    with the_machine():
        if machine_is_on():
            raise Stop('The blank machine is on, so someone may be using it. Turn it off first: ~/kf-test-machine/stop')
        blank = False
        for step in plan.steps:
            if step.name in passed:
                print(f'Passed before: {step.name}', flush=True)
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
                    except Stop as start_err:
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
                os.makedirs(log_dir, exist_ok=True)
                log_path = os.path.join(log_dir, re.sub(r'[^\w.-]+', '-', step.name) + '.log')
                with open(log_path, 'w') as log:
                    code = inside(f'{step.kind} {FOLDER}/plan.json', log, label=step.name)
                if code != 0:
                    raise Stop(f'Codename: Kaiju {plan.number} did not pass: {step.name}. Do not publish it.\nWhat happened: {log_path}',
                               after='The machine is off, its disk kept until the next run.')
            except BaseException as e:
                tell('failed' if isinstance(e, Stop) else 'stopped', step)
                if attempted_start:
                    try:
                        machine('stop')
                    except Stop as stop_err:
                        print(f'The blank machine may still be on. {stop_err}', file=sys.stderr)
                raise
            tell('passed', step, round(time.monotonic() - began, 2))
            print(f'Passed: {step.name}', flush=True)
            machine('reset')
            blank = True


# --- 3. The record of what passed, and the progress file beside it
class Keeper:
    """Writes down what run_steps tells: the progress file in `folder`, and for the real test the record the owner's `finish` asks for."""

    def __init__(self, plan, folder, record=None):
        self.plan, self.record = plan, record  # None: a rehearsal, which leaves none
        self.passed = record['passed'] if record else []
        self.path = os.path.join(folder, PROGRESS_FILE)
        was = read_json_dict(self.path)
        if plan.rehearsal or was.get('versionFile') != plan.version_file:
            was = {}
        durations = was.get('durations')
        self.progress = {
            'version': plan.number, 'versionFile': plan.version_file, 'rehearsal': plan.rehearsal, 'status': 'running',
            'step': was.get('step'), 'kind': was.get('kind'), 'phase': 'starting', 'startedAt': now_iso(),
            'stepStartedAt': was.get('stepStartedAt'), 'updatedAt': now_iso(), 'lastDurationSeconds': None,
            'passed': list(self.passed), 'durations': durations if isinstance(durations, dict) else {}}
        self.running = None

    def save(self, **updates):
        self.progress.update(updates, updatedAt=now_iso(), passed=list(self.passed))
        write_json_atomic(self.path, self.progress)

    def keep_record(self):
        if self.record is not None:
            write_json_atomic(signversion.kept(self.plan.number, signversion.TESTED_FILE), self.record)

    def tell(self, state, step, seconds=None):
        if step is not self.running:
            self.running = step
            if self.record and self.record['done']:  # a step more than when it passed, from a newer Version: not whole any more
                self.record['done'] = False
                self.keep_record()
            self.save(step=step.name, kind=step.kind, stepStartedAt=now_iso(), lastDurationSeconds=load_last_durations().get(step.kind))
        if state == 'passed':
            save_last_duration(step.kind, seconds)
            self.passed.append(step.name)
            self.keep_record()
            self.progress['durations'][step.name] = seconds
            self.save(phase=state, lastDurationSeconds=seconds)
        else:
            self.save(phase=state, status=state if state in ('failed', 'stopped') else 'running')

    def done(self):
        """Every step passed: only now is the record whole."""
        if self.record is not None:
            self.record['done'] = True
        self.keep_record()
        self.save(status='done', phase='done')


def without_key():
    """The owner's key is for the app's repo: nothing here needs it, so no program started from here gets it (#1287)."""
    for name in ('GH_TOKEN', 'GITHUB_TOKEN'):
        os.environ.pop(name, None)


def test_version(number):
    without_key()
    data, version, signature, about, files = signversion.saved(number)
    plan = make_plan(number, data, version, signature, about, files)
    folder = os.path.dirname(signversion.kept(number, PROGRESS_FILE))
    keeper = Keeper(plan, folder, signversion.tested(number, data))
    run_steps(plan, keeper.passed, folder, keeper.tell)
    keeper.done()
    print(f'\nCodename: Kaiju {number} passed on the blank machine.\nNext: the owner types, in the session: ! {signversion.FINISH} {number}')


def rehearse_version(number):
    without_key()
    if json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'isDraft'))['isDraft']:
        raise Stop(f'Codename: Kaiju {number} is still a draft; a rehearsal uses a published Version.')
    data, version = signversion.version_file(number)
    signature = release_file(number, signversion.SIGNATURE_FILE)
    if not signversion.rescue.signed(data, signature):
        raise Stop(f"Codename: Kaiju {number}'s published signature is not valid for its Version file.")
    plan = make_plan(number, data, version, signature, *on_github(number, version), rehearsal=True)
    folder = os.path.join(signversion.SIGNED_FOLDER, 'rehearsal', versionfile.tag(number))
    keeper = Keeper(plan, folder)
    run_steps(plan, keeper.passed, folder, keeper.tell)
    keeper.done()
    print(f'\nRehearsal of Codename: Kaiju {number} passed (from {plan.steps[-1].name.removeprefix(signversion.FAILURE)}). No pass record was written.')


def stand_in(number, how):
    data, version = signversion.version_file(number)
    signature = signversion.kept_signature(number, data)
    if how == 'changed':  # one letter of the commit: still a Version file in the right form
        letter = version['commit'][:1].encode()
        data = data.replace(version['commit'].encode(), (b'b' if letter == b'a' else b'a') + version['commit'][1:].encode())
    files = served(number, data, None if how == 'unsigned' else signature, *on_github(number, version))
    with the_machine():
        if not machine_is_on():
            raise Stop('The blank machine is off. Turn it on first: ~/kf-test-machine/start --wait')
        send(files)
        if inside('stand-in', io.StringIO()) != 0:
            raise Stop('The stand-in did not start on the blank machine.', after='')


def main(argv):
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so that the machine is turned off
    numbers = [a.removeprefix('v') for a in argv]
    try:
        if len(argv) == 1 and versionfile.NUMBER.match(numbers[0]):
            signversion.fresh_folder()
            test_version(numbers[0])
        elif len(argv) == 2 and argv[0] == 'rehearse' and versionfile.NUMBER.match(numbers[1]):
            rehearse_version(numbers[1])
        elif len(argv) in (2, 3) and argv[0] == 'stand-in' and versionfile.NUMBER.match(numbers[1]) and \
                argv[2:] in ([], ['unsigned'], ['changed']):
            signversion.fresh_folder()
            stand_in(numbers[1], *(argv[2:] or ['signed']))
        else:
            print(USAGE, file=sys.stderr)
            return 2
    except KeyboardInterrupt:
        print('\nStopped. What passed so far is kept.', file=sys.stderr)
        return 1
    except Stop as e:
        print(f'\n{e}\n{e.after}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

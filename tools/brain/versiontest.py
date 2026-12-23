"""The test before every publish (#707, spec #574, ADR 0017): a Version's draft is tried on the blank test machine, and only
when that passed does the owner's signature go on the draft. Installed copies take no Version without it.

    ck-owner python3 -I tools/brain/versiontest.py 0.1.2                    the whole test, then the signature
    python3 -I tools/brain/versiontest.py rehearse 0.1.2                    rehearse on a published Version (leaves no pass record)
    python3 -I tools/brain/versiontest.py stand-in 0.1.2 [unsigned|changed] only the stand-in for the Releases list, on the
                                                                            machine while it is on (#582)

The owner types it, in a terminal window of their own, after signing the draft (`signversion.py`): only their GitHub key (`ck-owner`)
sees a draft and can put the signature on it. Each step starts on a blank machine (~/kf-test-machine), with the draft's
exact files and the signature given to it as a published Release (versiontest_inside.py):
- the update from the newest published Version that has the Updater. With none, as for 0.1.1, from the newest Test Version
  before it; a Test Version is tried from that one too;
- a forced failure, from that same Version: it must go back by itself with the settings kept.
A passed step is kept with the signature, for that exact Version file, so a run that was stopped goes on where it was. After a
step that did not pass the machine is off with its disk kept, and the step's log says what happened. Both lines stop in an old or
changed folder (freshfolder.py).

`stand-in` gives the machine a Release's files, draft or published: `unsigned` leaves the signature out, `changed` changes one
letter of the Version file after it was signed.
"""
import contextlib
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
import signversion  # noqa: E402  the signature, the record of what passed, and the hold (`attach`)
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


def is_test(number):
    return bool(versionfile.NUMBER.match(number).group(2))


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
    found = {} if is_test(number) else newest_with_updater([n for n in numbers if not is_test(n)])
    found = found or newest_with_updater([n for n in numbers if is_test(n)])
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


def served(number, data, version, signature):
    """{path: bytes} for the stand-in: Version `number`'s Release."""
    about = gh('release', 'view', versionfile.tag(number), '--json', 'name,body').encode()
    files = {'.about.json': about, versionfile.FILE: data, signversion.SIGNATURE_FILE: signature,
             **{file: part(number, version, name) for name, file in versionfile.PARTS.items()}}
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


# --- The two commands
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


def keep_record(number, record):
    write_json_atomic(signversion.kept(number, signversion.TESTED_FILE), record)


def run_steps(number, version, release, older, record, log_dir, save_record, rehearsal=False):
    steps = [('update', n, f'the update from {n}') for n in older]
    steps.append(('failure', list(older)[-1], f'the forced failure from {list(older)[-1]}'))
    progress_path = os.path.join(log_dir, PROGRESS_FILE)
    prev = read_json_dict(progress_path)
    same_prev = not rehearsal and prev.get('versionFile') == record['versionFile']
    prev_durations = prev.get('durations', {}) if same_prev else {}
    progress = {
        'version': number,
        'versionFile': record['versionFile'],
        'rehearsal': rehearsal,
        'status': 'running',
        'step': prev.get('step') if same_prev else None,
        'kind': prev.get('kind') if same_prev else None,
        'phase': 'starting',
        'startedAt': now_iso(),
        'stepStartedAt': prev.get('stepStartedAt') if same_prev else None,
        'updatedAt': now_iso(),
        'lastDurationSeconds': None,
        'passed': list(record['passed']),
        'durations': dict(prev_durations) if isinstance(prev_durations, dict) else {},
    }

    def save_progress(**updates):
        progress.update(updates, updatedAt=now_iso())
        write_json_atomic(progress_path, progress)

    with the_machine():
        if machine_is_on():
            raise Stop('The blank machine is on, so someone may be using it. Turn it off first: ~/kf-test-machine/stop')
        blank = False
        for kind, old, step in steps:
            if step in record['passed']:
                print(f'Passed before: {step}', flush=True)
                continue
            print(f'Codename: Kaiju {number}: {step}', flush=True)
            step_t0 = time.monotonic()
            deadline = step_t0 + 10 * MINUTE
            next_say = None
            save_progress(
                status='running', step=step, kind=kind, phase='waiting for memory',
                stepStartedAt=now_iso(), lastDurationSeconds=load_last_durations().get(kind),
                passed=list(record['passed']),
            )
            plan = json.dumps({'older': older[old], 'new': version}).encode()
            files = {**release, 'plan.json': plan, versionfile.PARTS['helper']: part(old, older[old], 'helper')}
            os.makedirs(log_dir, exist_ok=True)
            log_path = os.path.join(log_dir, re.sub(r'[^\w.-]+', '-', step) + '.log')
            attempted_start = False
            try:
                while True:
                    save_progress(phase='waiting for memory')
                    next_say = wait_for_memory(deadline, next_say)
                    save_progress(phase='running')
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
                send(files)
                with open(log_path, 'w') as log:
                    code = inside(f'{kind} {FOLDER}/plan.json', log, label=step)
                if code != 0:
                    raise Stop(f'Codename: Kaiju {number} did not pass: {step}. Do not publish it.\nWhat happened: {log_path}',
                               after="The signature stays here. The machine is off, its disk kept until the next run.")
            except BaseException as e:
                state = 'failed' if isinstance(e, Stop) else 'stopped'
                save_progress(status=state, phase=state)
                if attempted_start:
                    try:
                        machine('stop')
                    except Stop as stop_err:
                        print(f'The blank machine may still be on. {stop_err}', file=sys.stderr)
                raise
            elapsed = round(time.monotonic() - step_t0, 2)
            save_last_duration(kind, elapsed)
            record['passed'].append(step)
            save_record(record)
            progress['durations'][step] = elapsed
            save_progress(passed=list(record['passed']), lastDurationSeconds=elapsed, phase='passed')
            print(f'Passed: {step}', flush=True)
            machine('reset')
            blank = True
    save_record({**record, 'done': True})
    save_progress(status='done', phase='done', passed=list(record['passed']))


def test_version(number):
    data, version = signversion.draft_version_file(number)
    release = served(number, data, version, signversion.kept_signature(number, data))
    older = older_versions(number)
    record = signversion.tested(number, data)
    log_dir = os.path.dirname(signversion.kept(number, PROGRESS_FILE))
    run_steps(number, version, release, older, record, log_dir, lambda rec: keep_record(number, rec), rehearsal=False)
    if is_test(number):
        print(f'\nCodename: Kaiju {number} passed. A Test Version has its signature already.')
        return
    try:
        signversion.attach(number)
    except Stop as e:
        raise Stop(str(e), after='It passed, but the signature is not on the draft. Run the same line again.') from None
    print(f"\nCodename: Kaiju {number} passed, and the owner's signature is on its draft. The owner can publish it.")


def rehearse_version(number):
    if json.loads(gh('release', 'view', versionfile.tag(number), '--json', 'isDraft'))['isDraft']:
        raise Stop(f'Codename: Kaiju {number} is still a draft; a rehearsal uses a published Version.')
    data, version = signversion.version_file(number)
    signature = release_file(number, signversion.SIGNATURE_FILE)
    if not signversion.rescue.signed(data, signature):
        raise Stop(f"Codename: Kaiju {number}'s published signature is not valid for its Version file.")
    release = served(number, data, version, signature)
    older = older_versions(number)
    record = {'versionFile': versionfile.fingerprint(data), 'passed': [], 'done': False}
    log_dir = os.path.join(signversion.SIGNED_FOLDER, 'rehearsal', versionfile.tag(number))
    run_steps(number, version, release, older, record, log_dir, lambda _rec: None, rehearsal=True)
    print(f'\nRehearsal of Codename: Kaiju {number} passed (from {list(older)[-1]}). No pass record was written.')


def stand_in(number, how):
    data, version = signversion.version_file(number)
    signature = signversion.kept_signature(number, data)
    if how == 'changed':  # one letter of the commit: still a Version file in the right form
        letter = version['commit'][:1].encode()
        data = data.replace(version['commit'].encode(), (b'b' if letter == b'a' else b'a') + version['commit'][1:].encode())
    files = served(number, data, version, None if how == 'unsigned' else signature)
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

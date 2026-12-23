"""The test before every publish (#707, spec #574, ADR 0017): a Version that the owner signed is tried on the blank test machine. Only
when that passed does the owner's `finish` (release.py) put the signature on the draft. Installed copies take no Version without it.

    python3 -I tools/brain/versiontest.py 0.1.2                             the whole test, after the owner's `sign`
    python3 -I tools/brain/versiontest.py rehearse 0.1.2                    rehearse on a published Version (leaves no pass record)
    python3 -I tools/brain/versiontest.py stand-in 0.1.2 [unsigned|changed] only the stand-in for the Releases list, on the
                                                                            machine while it is on (#582)

A session runs it (#1287). It takes no key of the owner's, drops one it is given, and never puts a signature on: it reads what `sign`
saved here (`signversion.saved`), which must fit the signed Version file, and the older Version, which is public. Each step starts on
a blank machine (~/kf-test-machine, on the ThinkPad), with those exact files and the signature given to it as a published Release (versiontest_inside.py):
- the update from the newest published Version that has the Updater. With none, as for 0.1.1, from the newest Test Version
  before it; a Test Version is tried from that one too;
- a forced failure, from that same Version: it must go back by itself with the settings kept.
A passed step is kept with the signature, for that exact Version file, so a run that was stopped goes on where it was. After a
step that did not pass the machine is off with its disk kept, and the step's log says what happened. The machine does not start while a
live check plays. The first and the last line stop in an old or changed folder (freshfolder.py).
The plan (`make_plan`) and the record (`Keeper`) are made here, on the Dell; the steps run on the ThinkPad (#1301; versionthere.py), which has
the memory, and never beside a live check there. It says so in its first line. Where the ThinkPad cannot start them (off, out of reach, its
machine not whole), it says why and runs them here. A lost connection, a run that is stopped or an answer it cannot read is no pass, and
the machine there turns itself off within 3 minutes; the same line again goes on where it was.

`stand-in` gives the machine a Release's files: `unsigned` leaves the signature out, `changed` changes one letter of the Version file
after it was signed. A draft's needs the owner's key, so only the owner types that.
"""
import contextlib
import datetime
import io
import json
import os
import re
import select
import shlex
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off
import batchgo  # noqa: E402  where the live checks' turn is kept
import signversion  # noqa: E402  what the owner signed, and the record of what passed
import thinkpad  # noqa: E402
import versionfile  # noqa: E402
import versionsteps  # noqa: E402  the steps, and the blank machine
import versionthere  # noqa: E402  the same on the ThinkPad
from signversion import Stop, gh, release_file  # noqa: E402
from versionsteps import MINUTE, Plan, Step  # noqa: E402

THINKPAD, THIS_COMPUTER = 'the ThinkPad', 'this computer'
KEPT = 'What passed before is kept: the same line again goes on where it was.'
TURNS_ITSELF_OFF = 'The blank machine there turns itself off within 3 minutes.'  # versionthere.py: SILENCE, STOPPING and the force after it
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
def make_plan(number, data, version, signature, about, parts, rehearsal=False):
    """The Plan for the Version whose Version file is `data`, saying `version`."""
    release, steps = served(number, data, signature, about, parts), []
    for old, says in older_versions(number).items():
        files = {**release, 'plan.json': json.dumps({'older': says, 'new': version}).encode(), versionfile.PARTS['helper']: part(old, says, 'helper')}
        steps += [Step(signversion.UPDATE + old, 'update', files), Step(signversion.FAILURE + old, 'failure', files)]
    return Plan(number, versionfile.fingerprint(data), rehearsal, tuple(steps))


# --- 2. The steps, beside the blank machine (versionsteps.py)
def log_path(folder, step):
    return os.path.join(folder, re.sub(r'[^\w.-]+', '-', step) + '.log')


@contextlib.contextmanager
def told_as_a_stop(folder=''):
    """What stops the steps, as this program says it; the step's log is in `folder`."""
    try:
        yield
    except versionsteps.NotPassed as e:
        raise Stop(str(e) + (f'\nWhat happened: {log_path(folder, e.step)}' if e.step else ''), after=e.after) from None


class Cannot(Exception):
    """The ThinkPad did not start the steps, and will not; the words say why."""


class OnTheThinkPad:
    """The steps of `plan` run there (versionthere.py says how, and what comes back). A step passed once all of its lines were heard, in
    order, for exactly this plan; the whole only when the last lines say so too, and that no machine is left on."""

    def __init__(self, plan, keeper, open_log, pad):
        self.plan, self.keeper, self.open_log, self.pad = plan, keeper, open_log, pad
        self.left = [s for s in plan.steps if s.name not in keeper.passed]
        try:
            job = versionthere.job(plan, keeper.passed, os.path.relpath(batchgo.BATCHES, os.path.expanduser('~')))
        except OSError as e:
            raise Cannot(f"this computer's own blank machine is not whole, so the one there cannot be held against it ({e})") from None
        self.mark = versionthere.mark(job)
        self.out = bytearray(b'%012d' % len(job) + job)  # what is still to be sent
        self.half = b''  # a line that is not whole yet
        self.step = self.state = self.log = None  # the last step it told of
        self.ready = self.done = False
        self.cannot = self.stop = self.off = None

    def run(self):
        """Returns when all passed; Cannot when it could not be started there, Stop for any other end."""
        with tempfile.TemporaryFile() as err:
            self.p = self.pad.open(f'python3 -I -c {shlex.quote(versionthere.START)}', err)
            try:
                os.set_blocking(self.p.stdin.fileno(), False)
                try:
                    self.listen()
                except BaseException:
                    self.tell_stopped()
                    self.hang_up()
                    raise
                with contextlib.suppress(subprocess.TimeoutExpired):
                    self.p.wait(10)
                err.seek(0)
                self.judge(self.pad.nameless((err.read().decode(errors='replace').strip().splitlines() or ['it gave no reason'])[-1]))
            finally:
                for f in filter(None, (self.p.stdin, self.p.stdout, self.log)):
                    f.close()
                if self.p.poll() is None:
                    self.p.kill()  # only the connection: what runs there turns itself off without it
                    self.p.wait()

    def listen(self, longest=None):
        """Until the ThinkPad has said all. With `longest`, for so many seconds at most, and only to hear that its machine is off."""
        began = heard = beat = time.monotonic()
        out, back = self.p.stdin, self.p.stdout
        while True:
            now = time.monotonic()
            if longest is not None and (now > began + longest or self.off is not None):
                return
            if now > heard + 3 * MINUTE:
                raise self.lost('it said nothing for 3 minutes') if self.ready else Cannot('it did not answer within 3 minutes')
            if not self.out and now > beat + versionthere.BEAT:
                self.out += b'.'
                beat = now
            can_read, can_write, _ = select.select([back], [out] if self.out and not out.closed else [], [], versionthere.BEAT / 5)
            if can_write:
                try:
                    del self.out[:os.write(out.fileno(), self.out[:65536])]
                except BlockingIOError:
                    pass
                except BrokenPipeError:  # what it said until then is still to be heard
                    out.close()
            if can_read:
                data = os.read(back.fileno(), 65536)
                if not data:
                    return
                heard = now
                *lines, self.half = (self.half + data).split(b'\n')
                for line in lines:
                    self.hear(line, only_off=longest is not None)

    def hear(self, line, only_off):
        try:
            kind, *what = json.loads(line)
            hears = getattr(self, f'on_{kind}', None)
            if not hears:
                raise ValueError(kind)
            if kind == 'off' or not only_off:
                hears(*what)
        except (ValueError, TypeError):
            if self.ready and not only_off:  # before that, a login may say something of its own
                raise Stop(f'The ThinkPad gave an answer that this computer cannot read, so {self.not_passed()}: {line[:200].decode(errors="replace")}',
                           after=KEPT) from None

    def on_ready(self):
        self.ready = True
        print(f"The blank machine's test of Codename: Kaiju {self.plan.number} runs on the ThinkPad.", flush=True)
        self.keeper.on(THINKPAD)

    def on_cannot(self, why):
        self.cannot = why

    def on_say(self, words):
        print(words, flush=True)

    def on_log(self, words):
        if self.state != 'running':
            raise ValueError('log')
        if not self.log:
            self.log = self.open_log(self.step)
        self.log.write(words)

    def on_tell(self, state, name, seconds, mark):
        self.same_plan(mark)
        step = self.left[0] if self.left else None
        if not step or name != step.name or state == 'passed' and (self.state != 'running' or not isinstance(seconds, (int, float))):
            raise ValueError(state)
        self.step, self.state = step, state
        self.keeper.tell(state, step, seconds)
        if state == 'passed':
            self.left.pop(0)
            if self.log:
                self.log.close()
                self.log = None

    def on_stop(self, why, after, step):
        self.stop = Stop(why + (f'\nWhat happened: {self.log.name}' if step and self.log else ''), after=after)

    def on_done(self, mark):
        self.same_plan(mark)
        if self.left:
            raise ValueError('done')
        self.done = True

    def on_off(self, off):
        self.off = off is True

    def same_plan(self, mark):
        if mark != self.mark:
            raise Stop(f'The ThinkPad answered for another plan than this one, so {self.not_passed()}.', after=KEPT)

    def not_passed(self):
        return f'Codename: Kaiju {self.plan.number} has not passed: do not publish it'

    def lost(self, why):
        return Stop(f'The test on the ThinkPad broke off ({why}), so {self.not_passed()}.\n{TURNS_ITSELF_OFF}', after=KEPT)

    def tell_stopped(self):
        if self.step and self.state not in ('passed', 'failed', 'stopped'):
            self.state = 'stopped'
            self.keeper.tell('stopped', self.step)

    def hang_up(self):
        """Ends the test there, and waits to hear that its machine is off."""
        self.p.stdin.close()
        if self.ready:
            print('\nStopping: the blank machine on the ThinkPad is turned off.', flush=True)
            self.listen(longest=2.5 * MINUTE)
            print('It is off.' if self.off else TURNS_ITSELF_OFF, flush=True)

    def judge(self, last_words):
        """After its last line: returns only when all passed."""
        if not self.ready:
            raise Cannot(self.cannot or f'it could not be reached ({last_words})')
        if self.done and self.off and self.p.returncode == 0:
            return
        self.tell_stopped()
        stop = self.stop
        if not stop:
            if self.off is not False:
                raise self.lost(last_words)
            stop = Stop(f'The steps on the ThinkPad ended, but {self.not_passed()}.', after=KEPT)
        if not self.off:
            stop.after += '\nThe blank machine on the ThinkPad may still be on. There: ~/kf-test-machine/stop'
        raise stop


def run(plan, keeper, folder):
    """Each step of `plan` that has not passed yet, on the ThinkPad, or here when that cannot start it; Stop at the first that does not
    pass. What was started there and did not pass is never tried again here by itself."""
    def open_log(step):
        os.makedirs(folder, exist_ok=True)
        return open(log_path(folder, step.name), 'w')
    before = [s.name for s in plan.steps if s.name in keeper.passed]
    if before:
        print(*(f'Passed before: {name}' for name in before), sep='\n', flush=True)
    if len(before) == len(plan.steps):
        return
    pad = None
    try:
        pad = thinkpad.ThinkPad()
        OnTheThinkPad(plan, keeper, open_log, pad).run()
    except (Cannot, thinkpad.Trouble) as e:
        if pad and pad.here:
            raise Stop(f"The ThinkPad cannot run the blank machine's test: {e}.") from None
        print(f"The ThinkPad cannot run the blank machine's test: {e}.\nSo it runs on this computer.", flush=True)
        keeper.on(THIS_COMPUTER)
        with told_as_a_stop(folder):
            versionsteps.run_steps(plan, keeper.passed, open_log, keeper.tell)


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
            'version': plan.number, 'versionFile': plan.version_file, 'rehearsal': plan.rehearsal, 'computer': THIS_COMPUTER, 'status': 'running',
            'step': was.get('step'), 'kind': was.get('kind'), 'phase': 'starting', 'startedAt': now_iso(),
            'stepStartedAt': was.get('stepStartedAt'), 'updatedAt': now_iso(), 'lastDurationSeconds': None,
            'passed': list(self.passed), 'durations': durations if isinstance(durations, dict) else {}}
        self.running = None

    def save(self, **updates):
        self.progress.update(updates, updatedAt=now_iso(), passed=list(self.passed))
        write_json_atomic(self.path, self.progress)

    def on(self, computer):
        """`computer` runs the steps."""
        self.save(computer=computer)

    def took(self, step):
        """What the time such a step took is kept under: each computer has its own."""
        return step.kind if self.progress['computer'] == THIS_COMPUTER else f"{step.kind}, {self.progress['computer']}"

    def keep_record(self):
        if self.record is not None:
            write_json_atomic(signversion.kept(self.plan.number, signversion.TESTED_FILE), self.record)

    def tell(self, state, step, seconds=None):
        if step is not self.running:
            self.running = step
            if self.record and self.record['done']:  # a step more than when it passed, from a newer Version: not whole any more
                self.record['done'] = False
                self.keep_record()
            self.save(step=step.name, kind=step.kind, stepStartedAt=now_iso(), lastDurationSeconds=load_last_durations().get(self.took(step)))
        if state == 'passed':
            save_last_duration(self.took(step), seconds)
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
    run(plan, keeper, folder)
    keeper.done()
    print(f'\nCodename: Kaiju {number} passed on the blank machine.\nNext: the owner types, in a terminal window of their own: {signversion.FINISH} {number}')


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
    run(plan, keeper, folder)
    keeper.done()
    print(f'\nRehearsal of Codename: Kaiju {number} passed (from {plan.steps[-1].name.removeprefix(signversion.FAILURE)}). No pass record was written.')


def stand_in(number, how):
    data, version = signversion.version_file(number)
    signature = signversion.kept_signature(number, data)
    if how == 'changed':  # one letter of the commit: still a Version file in the right form
        letter = version['commit'][:1].encode()
        data = data.replace(version['commit'].encode(), (b'b' if letter == b'a' else b'a') + version['commit'][1:].encode())
    files = served(number, data, None if how == 'unsigned' else signature, *on_github(number, version))
    with told_as_a_stop(), versionsteps.the_machine():
        if not versionsteps.machine_is_on():
            raise Stop('The blank machine is off. Turn it on first: ~/kf-test-machine/start --wait')
        versionsteps.send(files)
        if versionsteps.inside('stand-in', io.StringIO()) != 0:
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

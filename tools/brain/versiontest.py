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
import datetime
import io
import json
import os
import re
import signal
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off
import signversion  # noqa: E402  what the owner signed, and the record of what passed
import versionfile  # noqa: E402
import versionsteps  # noqa: E402  the steps, and the blank machine
from signversion import Stop, gh, release_file  # noqa: E402
from versionsteps import Plan, Step  # noqa: E402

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


def run(plan, keeper, folder):
    """Each step of `plan` that has not passed yet; Stop at the first that does not pass."""
    def open_log(step):
        os.makedirs(folder, exist_ok=True)
        return open(log_path(folder, step.name), 'w')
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
    run(plan, keeper, folder)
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

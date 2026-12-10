"""Testing starts before anyone asks (#796, #773 point 4): a builder's new commit is tested on the test machine at once, so
its answer is often kept (kf_results.py, #793) by the time the builder or kf-merge asks.

    kf_pretest.py tick                                  each minute, from the user timer kf-pretest.timer
    kf_pretest.py run <fd> <worktree> <commit> <command>   one run in the background, started by `tick`

`tick` looks at each worktree of the Lair (`git worktree list` of REPO). One on a branch, with nothing uncommitted, whose
newest commit it has not seen, gets that commit's tests: the ones kf-merge would run (its TESTS, without test:integration
when scripts/big-test.mjs says so), on the commit kf-merge would test, the branch merged with origin/main's newest.
`run` sends one test to the test machine (`kf-remote-test --if-free`) and keeps its answer as kf-suite-lock does, so that
kf-suite-lock and kf-merge read it. Everything it does goes to LOG. KF_PRETEST=0, or the file pretest.off or remote.off
in kf_results.STATE, and it starts nothing; KF_PRETEST_REPO=<checkout> looks at another repo's worktrees instead.
"""
import fcntl
import json
import os
import signal
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import kf_merge  # noqa: E402
import kf_results  # noqa: E402

REPO = os.environ.get('KF_PRETEST_REPO') or os.path.expanduser('~/code/KaijuFlow')  # the Lair; another for a trial
STATE = os.path.join(kf_results.STATE, 'pretest')
LOG = os.path.join(kf_results.STATE, 'pretest.log')
NOT_RUN = (2, 70, 73, 75, 255)  # kf-remote-test's codes for a run that did not start there, or whose end is unknown
LEAVE_FREE = 1  # the test machine's slots left free for runs someone asked for
OFF = ('pretest.off', 'remote.off')  # in kf_results.STATE: either file, or KF_PRETEST=0, and it starts nothing
START_S = 30  # a run's wait to start in its scope
TRIES = 3  # a test that could not start there this often (npm ci failed in the VM, a lost connection) is given up


def git(folder, *args):
    return kf_results.git(folder, *args)


def log(line):
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a') as f:
        f.write(f'{kf_results.iso(time.time())} {line}\n')


def load():
    try:
        with open(os.path.join(STATE, 'state.json')) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save(state):
    os.makedirs(STATE, exist_ok=True)
    new = os.path.join(STATE, 'state.json.new')
    with open(new, 'w') as f:
        json.dump(state, f, indent=1)
    os.replace(new, os.path.join(STATE, 'state.json'))


def worktrees():
    """(folder, branch, newest commit) of each worktree of REPO on a branch."""
    found, here = [], {}
    merging = os.path.join(os.path.dirname(os.path.realpath(REPO)), 'KF-merge') + os.sep  # kf-merge's own folders
    for line in (git(REPO, 'worktree', 'list', '--porcelain') or '').splitlines() + ['']:
        if not line:
            folder = os.path.realpath(here.get('worktree', REPO))
            if (here.get('branch', '').startswith('refs/heads/') and folder != os.path.realpath(REPO)
                    and not folder.startswith(merging)):
                found.append((here['worktree'], here['branch'][len('refs/heads/'):], here['HEAD']))
            here = {}
        else:
            word, _, rest = line.partition(' ')
            here[word] = rest
    return found


def running(run):
    """Whether a run started by `tick` still goes: its lock is held."""
    try:
        with open(run['lock']) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
    except FileNotFoundError:
        return False


def launch(state, folder, commit, tree, command):
    """Starts one run in the background, in a scope of its own, holding its lock until it ends."""
    os.makedirs(os.path.join(STATE, 'runs'), exist_ok=True)
    fd, lock = tempfile.mkstemp(prefix='run-', suffix='.lock', dir=os.path.join(STATE, 'runs'))
    fcntl.flock(fd, fcntl.LOCK_EX)
    name = os.path.basename(lock)[:-len('.lock')]
    child = subprocess.Popen(['systemd-run', '--user', '--scope', '-q', '--collect', f'--unit=kf-pretest-{name[4:]}',
                              sys.executable, '-I', os.path.abspath(__file__), 'run', str(fd), folder, commit, command],
                             cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             pass_fds=(fd,), start_new_session=True)
    os.close(fd)
    state['runs'][name] = {'worktree': folder, 'commit': commit, 'tree': tree, 'command': command, 'pid': child.pid,
                           'lock': lock}
    # Not before the run has started, and so is in its own scope: the timer's service ends with this look, and all still
    # in its own scope with it.
    end = time.time() + START_S
    while not os.path.getsize(lock) and child.poll() is None and time.time() < end:
        time.sleep(0.05)
    if not os.path.getsize(lock):
        log(f'{folder}: {command} on {commit[:7]} did not start here (systemd-run: {child.poll()})')
        return
    log(f'{folder}: {command} on {commit[:7]} sent to the test machine')


def stop(run):
    """Stops a run going on an older commit: its whole session (kf-remote-test and its ssh; the VM stops it in turn)."""
    try:
        os.killpg(run['pid'], signal.SIGTERM)
    except ProcessLookupError:
        return
    log(f"{run['worktree']}: a newer commit with other files, so its {run['command']} on {run['commit'][:7]} is stopped")


def busy():
    """Why the test machine cannot take a run now and still leave LEAVE_FREE slots, as kf-suite-lock judges it; '' when it can."""
    said = subprocess.run([os.path.join(HERE, 'kf-suite-lock'), '--remote-busy', str(LEAVE_FREE + 1)], capture_output=True,
                          text=True, errors='replace', stdin=subprocess.DEVNULL)
    return said.stdout.strip() if said.returncode else ''


def target(branch, head, base):
    """The commit kf-merge would test, the branch merged with main's newest, and how it was made: (sha, words)."""
    if subprocess.run(['git', 'merge-base', '--is-ancestor', base, head], capture_output=True).returncode == 0:
        return head, 'which holds main'
    merged = subprocess.run(['git', 'merge-tree', '--write-tree', '--no-messages', base, head], capture_output=True, text=True)
    tree = merged.stdout.split('\n', 1)[0].strip()
    if merged.returncode != 0 or not tree:
        return head, f'as it is, since it does not merge with main {base[:7]} cleanly'
    commit = git(REPO, 'commit-tree', tree, '-p', base, '-p', head, '-m', f'kf-pretest: {branch} merged with main')
    return (commit, f'its merge with main {base[:7]}') if commit else (head, 'as it is, since its merge could not be made')


def ended(state, run):
    """A run's end: one that could not start there (but for all slots taken meanwhile) counts as a try of its test."""
    try:
        with open(f"{run['lock']}.end") as f:
            end = f.read().strip()
    except FileNotFoundError:
        end = 'unknown'  # it was killed before it could say
    for path in (run['lock'], f"{run['lock']}.end"):
        if os.path.exists(path):
            os.remove(path)
    known = state['worktrees'].get(run['worktree'])
    if end == 'stopped' or end == '73' or not known or known['tree'] != run['tree']:
        return
    if end == 'unknown' or int(end) < 0 or int(end) in NOT_RUN:
        tries = known.setdefault('tries', {})
        tries[run['command']] = tries.get(run['command'], 0) + 1
        if tries[run['command']] == TRIES:
            log(f"{run['worktree']}: {run['command']} on {run['commit'][:7]} could not run there {TRIES} times, so it is given up")


def tick():
    """One look, unless it is turned off or another look is going."""
    if os.environ.get('KF_PRETEST', '1') == '0' or any(os.path.exists(os.path.join(kf_results.STATE, off)) for off in OFF):
        return 0
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, 'tick.lock'), 'w') as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        return look()


def look():
    state = load()
    first = state is None  # the commits already there when it first looks are taken as seen, not tested
    state = state or {'worktrees': {}, 'runs': {}}
    os.chdir(REPO)
    subprocess.run(['git', 'fetch', '-q', '--no-write-fetch-head', 'origin', 'main'], capture_output=True, timeout=60)
    base = git(REPO, 'rev-parse', 'refs/remotes/origin/main')
    for name, run in list(state['runs'].items()):
        if not running(run):
            ended(state, run)
            del state['runs'][name]
    for folder, branch, head in worktrees():
        known = state['worktrees'].get(folder)
        if known and known['head'] == head:
            continue
        if first:
            state['worktrees'][folder] = {'head': head, 'branch': branch, 'commit': head, 'tree': None, 'since': time.time(),
                                          'commands': []}
            continue
        if not os.path.isdir(folder) or git(folder, 'status', '--porcelain') != '':
            continue  # looked at again once all of it is committed
        if subprocess.run(['git', 'merge-base', '--is-ancestor', head, base], capture_output=True).returncode == 0:
            state['worktrees'][folder] = {'head': head, 'branch': branch, 'commit': head, 'tree': None, 'since': time.time(),
                                          'commands': []}
            continue  # main holds it already
        commit, how = target(branch, head, base)
        tree = git(REPO, 'rev-parse', f'{commit}^{{tree}}')
        for run in state['runs'].values():  # a run on other files is of an older commit; one on the same files goes on
            if run['worktree'] == folder and run['tree'] != tree and running(run):
                stop(run)
        tests = kf_merge.tests_for(base, commit)
        state['worktrees'][folder] = {'head': head, 'branch': branch, 'commit': commit, 'tree': tree, 'since': time.time(),
                                      'commands': [f'npm run {t}' for t in tests]}
        log(f'{folder}: {branch} at {head[:7]}: {", ".join(tests)} to test on {commit[:7]}, {how}')
    if first:
        log(f"first look: the newest commits of {len(state['worktrees'])} worktrees are taken as seen; from now on each new one is tested")
    waiting = []
    for folder, known in state['worktrees'].items():
        for command in known['commands']:
            if any((r['tree'], r['command']) == (known['tree'], command) for r in state['runs'].values()):
                continue  # going already, for these files
            if known.get('tries', {}).get(command, 0) >= TRIES:
                continue
            if known['tree'] and not kf_results.kept(known['tree'], command):
                waiting.append((known['since'], folder, known['commit'], known['tree'], command))
    if waiting:
        why = busy()
        if why and why.split(':')[0] != state.get('busy'):  # once while it stays busy for one reason; its numbers move
            log(f'the test machine is busy ({why}), so nothing starts')
        state['busy'] = why.split(':')[0]
        if not why:
            _, folder, commit, tree, command = sorted(waiting, key=lambda w: -w[0])[0]
            launch(state, folder, commit, tree, command)
    save(state)
    return 0


def run(fd, folder, commit, command):
    """One test on the test machine; its answer kept unless it did not start there or was stopped. Its end (its code, or
    `stopped`) is left beside its lock, for the next `tick`, and the lock let go before the last line is logged."""
    stopped = []
    signal.signal(signal.SIGTERM, lambda *_: stopped.append(1))
    lock = os.readlink(f'/proc/self/fd/{fd}')
    os.write(fd, f'{os.getpid()}\n'.encode())  # started: `launch` waits for it
    here = folder if os.path.isdir(folder) else REPO  # a worktree removed meanwhile: the repo has the same commits
    os.makedirs(kf_results.RESULTS, exist_ok=True)
    out_fd, out = tempfile.mkstemp(prefix='.out-', dir=kf_results.RESULTS)
    start = int(time.time())
    with os.fdopen(out_fd, 'wb') as f:
        code = subprocess.run(['kf-remote-test', '--if-free', commit, '--', command], cwd=here, stdin=subprocess.DEVNULL,
                              stdout=f, stderr=subprocess.STDOUT).returncode
    took = int(time.time()) - start
    if stopped or code < 0 or code in NOT_RUN:
        os.remove(out)
        said = 'stopped' if stopped else f'did not run there ({code})'
    else:
        kept = kf_results.keep('remote', start, took, code, commit, out, command, folder=here)
        said = ('passed' if code == 0 else f'failed ({code})') + f' in {took} s; {kept}'
    with open(f'{lock}.end', 'w') as f:
        f.write('stopped' if stopped else str(code))
    os.close(fd)
    log(f'{folder}: {command} on {commit[:7]} {said}')
    return 0


def main(argv):
    if argv == ['tick']:
        return tick()
    if len(argv) == 5 and argv[0] == 'run':
        return run(int(argv[1]), *argv[2:])
    print(__doc__.split('\n\n')[1], file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

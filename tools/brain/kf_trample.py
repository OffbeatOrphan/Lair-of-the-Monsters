"""Trample (#840): finished pull requests wait in a line until the owner says go; then the whole line is tested at once,
on the test machine only, and every change that passed is merged. Off by default; with it off, kf-merge is unchanged.

    kf-merge trample           off: turns it on. On: what is waiting, and every test slot on both machines
    kf-merge trample go        tests the whole line and merges in order each change that passed (in the background)
    kf-merge trample off       turns it off; what is waiting is merged the usual way, one at a time (in the background)
    kf-merge trample silent    no pop-ups (the sidebar line stays)
    kf-merge trample stomp     the pop-ups again
    kf-merge <pr>              while it is on: the pull request joins the line (exit 3), once kf-merge's own look at it
                               (kf_merge.ready) finds nothing against it

Each time a change joins or leaves the line, the line in herdr's sidebar says how many wait ("⏸ 3 waiting to merge",
the token `trample` on the pane that turned it on; gone when the line is empty), and a quiet pop-up says which change
(no sound; it goes away by itself), unless `silent`. The state is STATE; its edits take turns by LOCK.
"""
import concurrent.futures
import fcntl
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import kf_merge  # noqa: E402
import kf_results  # noqa: E402
import needscheck  # noqa: E402
import prwatch  # noqa: E402

# KF_TRAMPLE_STATE=<file>: another line, for a trial: only a kf-merge run with it set sees that line, so that a trial never
# holds anyone else's pull request (one merge at a time still: merge.lock is the same).
STATE = os.environ.get('KF_TRAMPLE_STATE') or os.path.join(kf_merge.STATE, 'trample.json')
LOCK = STATE + '.lock'
POPUP_MS = 8000  # how long a pop-up shows before it goes by itself
WAITING = 3  # kf-merge's exit code for a pull request that joined the line
LOGS = os.path.join(kf_merge.STATE, 'trample')  # what each test of the last go printed: <pr>-<test>.log
GO = STATE + '.go'  # while go runs: its pid and its tests not yet sent to the test machine
NOT_RUN = (2, 70, 73, 75, 255)  # kf-remote-test's codes for a run that did not start there, or whose end is unknown


def load():
    """The state: on, silent, the sidebar's pane, the line (oldest first)."""
    try:
        with open(STATE) as f:
            state = json.load(f)
    except FileNotFoundError:
        state = {}
    return {'on': False, 'silent': False, 'pane': None, 'line': [], **state}


def save(state):
    new = STATE + '.new'
    with open(new, 'w') as f:
        json.dump(state, f, indent=1)
    os.replace(new, STATE)


class Edit:
    """The state, read and written back under LOCK: `with Edit() as state: ...`."""
    def __enter__(self):
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        self.lock = open(LOCK, 'w')
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.state = load()
        return self.state

    def __exit__(self, kind, *_):
        try:
            if kind is None:
                save(self.state)
        finally:
            self.lock.close()


def on():
    return load()['on']


def tell(state, what):
    """The owner's sidebar line says how many wait, and a quiet pop-up says `what` (unless silent). Neither may stop
    the work: a herdr or desktop that does not answer is let be."""
    n = len(state['line'])
    pane = state['pane'] or os.environ.get('HERDR_PANE_ID')
    if pane:
        token = ['--token', f'trample=⏸ {n} waiting to merge'] if n else ['--clear-token', 'trample']
        quietly(['herdr', 'pane', 'report-metadata', pane, '--source', 'kf-trample', *token])
    if not state['silent']:
        quietly(['notify-send', '-u', 'low', '-e', '-t', str(POPUP_MS), '-h', 'boolean:suppress-sound:true',
                 '-a', 'Codename: Kaiju', f'Trample: {what}', f'{n} waiting to merge' if n else 'nothing waiting to merge'])


def quietly(command):
    try:
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def join(pr):
    """kf-merge <pr> while trample is on: (its exit code, what it says)."""
    answer = kf_merge.ready(pr)
    with Edit() as state:
        if any(w['pr'] == pr for w in state['line']):
            return WAITING, f"PR #{pr} WAITING TO MERGE: it is already in trample's line ({len(state['line'])} waiting)"
        state['line'].append({'pr': pr, 'title': answer['title'], 'joined': time.strftime('%Y-%m-%dT%H:%M:%S')})
        tell(state, f"#{pr} joined the line: {answer['title']}")
        n = len(state['line'])
    return WAITING, (f'PR #{pr} WAITING TO MERGE: trample is on, so it joins the line ({n} waiting); '
                     'the owner\'s go (kf-merge trample go) tests the whole line and merges it')


def line_words(state):
    return '\n'.join(f"  {i}. #{w['pr']} {w['title']} (since {w['joined']})" for i, w in enumerate(state['line'], 1)) or '  (empty)'


def turn_on():
    with Edit() as state:
        if state['on']:
            return 0, status(state)
        state['on'] = True
        state['pane'] = os.environ.get('HERDR_PANE_ID') or state['pane']
    return 0, ('Trample is on: kf-merge <pr> now puts the pull request in a line; `kf-merge trample go` tests the whole '
               'line and merges each change that passed; `kf-merge trample off` merges what waits the usual way.')


def status(state):
    return (f"Trample is on{' (silent)' if state['silent'] else ''}. Waiting to merge, in order:\n{line_words(state)}\n"
            + test_machine() + '\n' + this_computer())


def held_by(note):
    """A slot's or a waiting run's note, in words: who, the command, the commit, for how long."""
    start, commit, who, command = (note.rstrip('\n').split('\t') + ['', '', '', ''])[:4]
    dirty = ' (with uncommitted changes)' if commit.endswith('+dirty') else ''
    on = f' on {commit[:7]}{dirty}' if commit and commit != '-' else ''
    took = f', for {max(0, int(time.time()) - int(start)) // 60} min' if start.isdecimal() else ''
    return f'{who}: {command}{on}{took}'


def slot_lines(slots, waiting):
    """[(free, note or None)] and [notes] as lines under a machine's heading."""
    lines = [f'  {i}. ' + ('free' if free else held_by(note) if note else 'in use (by a run that left no note)')
             for i, (free, note) in enumerate(slots, 1)]
    return '\n'.join(lines + [f'  waiting for a slot: {held_by(note)}' for note in waiting])


def test_machine():
    """The test machine's slots, as the kf-remote-test beside this file says them: the copy whose slots it counts, and one
    that knows --slots, whatever older copy is on PATH (a worktree's trample before it is on main)."""
    try:
        done = subprocess.run([os.path.join(HERE, 'kf-remote-test'), '--slots'], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        done = None
    if not done or done.returncode:
        return 'The test machine (the ThinkPad): it does not answer' + go_waiting()
    slots, waiting = [], []
    for line in done.stdout.splitlines():
        kind, _, rest = line.partition('\t')
        if kind == 'slot':
            name, state, *note = rest.split('\t', 2)
            slots.append((state == 'free', note[0] if note else None))
        elif kind == 'waiting':
            waiting.append(rest)
    return f'The test machine (the ThinkPad), {len(slots)} slots:\n' + slot_lines(slots, waiting) + go_waiting()


def this_computer():
    """This computer's slots, as kf-suite-lock (beside this file) names them: each lock tried, and the notes it leaves."""
    names = slot_names('kf-suite-lock')
    slots = []
    for name in names:
        path = os.path.join(kf_merge.STATE, name)
        with open(path, 'a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                free = True
            except BlockingIOError:
                free = False
        slots.append((free, None if free else read(path + '.now')))
    waiting = []
    folder = os.path.join(kf_merge.STATE, 'waiting')
    for pid in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if pid.isdecimal() and os.path.exists(f'/proc/{pid}'):
            note = read(os.path.join(folder, pid))
            if note:
                waiting.append(note)
    return f'This computer (the Dell), {len(slots)} slots:\n' + slot_lines(slots, waiting)


def read(path):
    try:
        with open(path) as f:
            return f.read().strip() or None
    except OSError:
        return None


def loudness(silent):
    with Edit() as state:
        state['silent'] = silent
    return 0, 'Trample: no pop-ups (the sidebar line stays).' if silent else 'Trample: pop-ups on again.'


def slot_names(tool):
    """The slots' lock files, as `tool` (kf-suite-lock or kf-remote-test, beside this file) names them; it asks nothing."""
    return subprocess.run([os.path.join(HERE, tool), '--slot-names'], capture_output=True, text=True, check=True,
                          timeout=20, stdin=subprocess.DEVNULL).stdout.split()


def remote_slots():
    """How many slots the test machine has."""
    return len(slot_names('kf-remote-test'))


class Stop(Exception):
    """go cannot go on; the line stays as it is. Why, as the end of a sentence."""


def say(line):
    print(line, flush=True)


def leave(prs, what):
    """`prs` leave the line, and the owner is told `what`."""
    with Edit() as state:
        state['line'] = [w for w in state['line'] if w['pr'] not in prs]
        tell(state, what)


def stack(base, prs, folder):
    """Main's `base` with each of `prs` merged on the one before, in `folder`: [(pr, its newest commit, the commit
    before, the merge commit)], and those that cannot be in it: {pr: why}."""
    kf_merge.git('fetch', '-q', 'origin', kf_merge.MAIN, *(f'refs/pull/{pr}/head' for pr in prs))
    kf_merge.git('worktree', 'add', '-q', '--detach', folder, base)
    stacked, out, before = [], {}, base
    for pr in prs:
        try:
            answer = kf_merge.ready(pr)
        except kf_merge.CannotTell as e:
            raise Stop(f'#{pr}: {e}') from e
        except kf_merge.NotMerged as e:
            out[pr] = str(e)
            continue
        except needscheck.Moved:
            answer = kf_merge.ready(pr)
        head = answer['headRefOid']
        kf_merge.git('fetch', '-q', 'origin', f'refs/pull/{pr}/head')
        if subprocess.run(['git', 'merge-base', '--is-ancestor', head, base], capture_output=True).returncode == 0:
            out[pr] = 'main already holds its newest commit'
            continue
        text = f"Merge pull request #{pr} from {answer['headRefName']}\n\n{answer['title']}"
        done = subprocess.run(['git', 'merge', '-q', '--no-ff', '-m', text, head], cwd=folder, capture_output=True, text=True, errors='replace')
        if done.returncode:
            subprocess.run(['git', 'merge', '--abort'], cwd=folder, capture_output=True)
            out[pr] = (f'it does not merge with main and the changes ahead of it: {(done.stdout + done.stderr).strip()}\n'
                       'Merge main into its branch, fix the clash and push.')
            continue
        commit = kf_merge.git('rev-parse', 'HEAD', cwd=folder)
        stacked.append((pr, head, before, commit))
        before = commit
    return stacked, out


def tested(pr, commit, test, folder):
    """One test of `pr`'s merge commit on the test machine, waiting for a slot there: True (passed), False (failed) or
    None (it did not run there, or its end is unknown), and the words."""
    command = f'npm run {test}'
    log = os.path.join(LOGS, f"{pr}-{test.replace(':', '-')}.log")
    said = kf_results.answer(folder, command, commit, proved=True)
    if said:
        with open(log, 'w') as f:
            f.write(said + '\n')
        return True, said
    os.makedirs(kf_results.RESULTS, exist_ok=True)
    fd, out = tempfile.mkstemp(prefix='.out-', dir=kf_results.RESULTS)
    start = int(time.time())
    with os.fdopen(fd, 'wb') as f:
        code = subprocess.run(['kf-remote-test', commit, '--', command], cwd=folder, stdin=subprocess.DEVNULL, stdout=f,
                              stderr=subprocess.STDOUT, env={**os.environ, 'KF_RUN_FOR': f'trample #{pr}'}).returncode
    shutil.copyfile(out, log)
    if code < 0 or code in NOT_RUN:
        os.remove(out)
        return None, f'{command} did not run on the test machine (exit {code}; {log})'
    kf_results.keep('remote', start, int(time.time()) - start, code, commit, out, command, folder=folder)
    return code == 0, f'{command} passed' if code == 0 else f'{command} failed (exit {code}; {log})'


def test_all(stacked, folder):
    """Every test of every stacked change, front of the line first, as many at once as the test machine has slots:
    {pr: (True | False | None, why)}, None when a test did not run. One that did not pass stops the tests not yet
    started behind it: they are done again in the next round."""
    order = [pr for pr, *_ in stacked]
    answers = {pr: [] for pr in order}
    jobs = [(pr, commit, test) for pr, head, before, commit in stacked for test in kf_merge.tests_for(before, commit)]
    queued, turn = [f'#{pr} npm run {test}' for pr, commit, test in jobs], threading.Lock()

    def sent(pr, commit, test):
        with turn:
            queued.remove(f'#{pr} npm run {test}')
            write_go(queued)
        return tested(pr, commit, test, folder)

    write_go(queued)
    with concurrent.futures.ThreadPoolExecutor(remote_slots()) as pool:
        running = {pool.submit(sent, pr, commit, test): pr for pr, commit, test in jobs}
        for done in concurrent.futures.as_completed(running):
            if done.cancelled():
                continue
            pr = running[done]
            answers[pr].append(done.result())
            if answers[pr][-1][0] is not True:
                for future, behind in running.items():
                    if order.index(behind) > order.index(pr):
                        future.cancel()
    result = {}
    for pr, got in answers.items():
        if not got:  # every test cancelled behind a change that did not pass: not run, so no pass
            result[pr] = (None, 'none of its tests ran, as a change ahead of it did not pass')
            continue
        worst = False if any(ok is False for ok, _ in got) else None if any(ok is None for ok, _ in got) else True
        result[pr] = (worst, '; '.join(why for ok, why in got if ok is worst) if worst is not True else '')
    return result


def write_go(queued):
    new = GO + '.new'
    with open(new, 'w') as f:
        json.dump({'pid': os.getpid(), 'queued': queued}, f)
    os.replace(new, GO)


def go_waiting():
    """The line under the test machine's slots for go's tests not yet sent there; '' when go is not running."""
    try:
        with open(GO) as f:
            got = json.load(f)
    except (OSError, ValueError):
        return ''
    if not os.path.exists(f"/proc/{got.get('pid')}") or not got.get('queued'):
        return ''
    return f"\n  trample's go, not yet sent: {', '.join(got['queued'])}"


def a_round(prs, folder):
    """Tests `prs` on main's newest and merges the front of the line that passed: (merged, left out {pr: why}, why go
    stops or None). A pull request in neither waits for the next round."""
    base = kf_merge.main_now()
    kf_merge.remove(folder)
    try:
        stacked, out = stack(base, prs, folder)
        for pr, why in out.items():
            say(f'PR #{pr} LEFT OUT: {why}')
        if out:
            leave(set(out), ', '.join(f'#{pr} left out' for pr in out))
        if not stacked:
            return [], out, None
        say(f"Testing {len(stacked)} on the test machine: " + ', '.join(f'#{pr} at {commit[:7]}' for pr, h, b, commit in stacked)
            + f" (main's {base[:7]} and the ones ahead of each)")
        result = test_all(stacked, folder)
        if kf_merge.main_now() != base:
            say("Main changed during the tests, so they no longer count: the line is tested again on main's newest")
            return [], out, None
        front, stop = [], None
        for pr, head, before, commit in stacked:
            ok, why = result[pr]
            if ok is None:
                stop = f'#{pr}: {why}'
                break
            if ok is False:
                out[pr] = why
                break
            try:
                now = kf_merge.ready(pr)['headRefOid']
            except kf_merge.CannotTell:
                raise
            except kf_merge.NotMerged as e:
                out[pr] = f'after its tests: {e}'
                break
            except needscheck.Moved as e:
                now = str(e)
            if now != head:
                say(f'PR #{pr}: it got a new commit after its tests, so it is tested again')
                break
            front.append((pr, commit))
        if front:
            # No force: git refuses it when main moved in this very moment, and the round is done again.
            if subprocess.run(['git', 'push', '-q', 'origin', f'{front[-1][1]}:{kf_merge.MAIN}'], capture_output=True).returncode:
                say('Main changed as the line was pushed: the line is tested again on main\'s newest')
                return [], out, None
            for pr, commit in front:
                say(f'PR #{pr} MERGED at {commit[:7]}: its tests passed on that commit')
            leave({pr for pr, _ in front}, ', '.join(f'#{pr}' for pr, _ in front) + ' merged')
        failed = [pr for pr, *_ in stacked if pr in out]
        for pr in failed:
            say(f'PR #{pr} LEFT OUT: {out[pr]}')
            leave({pr}, f'#{pr} left out: {out[pr][:60]}')
        return [pr for pr, _ in front], out, stop
    finally:
        kf_merge.remove(folder)


def go():
    """The owner's go: the whole line, round after round until each change is merged or left out."""
    if not on():
        return 1, 'Trample is off: there is no line to test (kf-merge trample turns it on).'
    with kf_merge.held():
        prs = [w['pr'] for w in load()['line']]
        if not prs:
            return 0, 'Nothing waits to merge.'
        say(f"Trample: testing the line, {', '.join(f'#{pr}' for pr in prs)}, on the test machine only")
        shutil.rmtree(LOGS, ignore_errors=True)
        os.makedirs(LOGS)
        home = os.path.join(os.path.dirname(os.path.dirname(kf_merge.git('rev-parse', '--path-format=absolute', '--git-common-dir'))), 'KF-merge')
        folder = os.path.join(home, 'trample')
        merged, out = [], {}
        try:
            while prs:
                done, left, stop = a_round(prs, folder)
                merged += done
                out.update(left)
                prs = [pr for pr in prs if pr not in done and pr not in left]
                if stop:
                    return 1, (f"Trample stopped: {stop}. Merged: {', '.join(f'#{p}' for p in merged) or 'none'}; "
                               f"still waiting: {', '.join(f'#{p}' for p in prs)}")
        except Stop as e:
            return 2, f"Trample stopped: {e}. Merged: {', '.join(f'#{p}' for p in merged) or 'none'}; the rest still wait"
        except (kf_merge.NotMerged, needscheck.Moved, prwatch.GhError, OSError, ValueError, KeyError, TypeError) as e:
            return 2, f"Trample stopped: cannot tell: {e}. Merged: {', '.join(f'#{p}' for p in merged) or 'none'}; the rest still wait"
        finally:
            if os.path.exists(GO):
                os.remove(GO)
            if os.path.isdir(home) and not os.listdir(home):
                os.rmdir(home)
    left = ''.join(f'\n  #{pr}: {why}' for pr, why in out.items())
    return (1 if out else 0), (f"Trample: merged {', '.join(f'#{p}' for p in merged) or 'none'}"
                               + (f'; left out:{left}' if out else ''))


def turn_off():
    """Off at once, so that no more join; then, once a go running now has ended, what still waits is merged the usual
    way, one at a time, each leaving the line as it is done (merged or not)."""
    with Edit() as state:
        state['on'] = False
        waiting = [w['pr'] for w in state['line']]
    say('Trample is off: kf-merge merges at once again.' + (f" Merging what waits, one at a time: {', '.join(f'#{p}' for p in waiting)}" if waiting else ''))
    worst = 0
    with kf_merge.held():
        for pr in [w['pr'] for w in load()['line']]:
            code, words = kf_merge.merged_words(pr)
            say(words)
            worst = max(worst, code)
            leave({pr}, f'#{pr} merged' if code == 0 else f'#{pr} not merged: {words.split(": ", 1)[-1][:60]}')
    return worst, 'Trample is off; its line is empty.'


def main(argv):
    """kf-merge trample [word]: (exit code, what to say)."""
    if argv == ['off']:
        return turn_off()
    if argv == []:
        return turn_on()
    if argv == ['go']:
        return go()
    if argv in (['silent'], ['stomp']):
        return loudness(argv == ['silent'])
    return 2, 'Usage: kf-merge trample [go | off | silent | stomp]'

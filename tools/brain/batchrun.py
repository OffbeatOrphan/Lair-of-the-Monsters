"""One live check for one pull request, started from afar and never two at once (#1180). prwatch.py asks for it on the ThinkPad.

    python3 -I tools/brain/batchrun.py start --pr N           starts `run`, cut loose from this shell; prints {"job", "log"}
    python3 -I tools/brain/batchrun.py job ID                 how that run stands, as one line of JSON
    python3 -I tools/brain/batchrun.py run --pr N --job ID    what `start` starts; not for use by hand

`start` first brings this checkout to GitHub's main, unless a live check runs. From a commit that is not in main it does so only when
a branch on GitHub holds that commit at that moment and no other run waits; `tell` then names the commit it left (#1207). It refuses,
changes nothing and says what to run: on a branch, with changed files, with a commit that only this machine has, during a rebase, a merge
or a bisect, when somebody worked in it while GitHub was asked, or when git would overwrite a file it does not track. Starting twice is harmless: the second run waits, then shares the first one's result.

`run` waits its turn (batchcheck.turn: one live check at a time), brings the notes up to date and looks afresh. It plays the
batch (batchcheck.py) that holds PR N, unless N waits for no check, is not ready, is a draft, does not go into main, or failed
a check before. A check of N's very commit that ended after this run was asked for is shared, never played again. Another
change that failed before, or that goes into another branch, is left out. When anything cannot be told, nothing is played.

The everyday Codename: Kaiju's containers are written down before the play. One that does not run after it is started again, also
when the run itself was killed (the power went, say): the next `start`, `run` or `job` does it then, unless a check plays. Only those
written down are started, and once.

`job` prints the run's record (~/kaijuflow-notes/batches/runs/<id>.json): job, pr, asked, `state` (waiting, running, ended, or
died: no process holds it any more and it wrote no end), `plays` (true: it died, the everyday
Codename: Kaiju is stopped, and a check still plays, so it cannot be started yet), `everyday` (the containers written down, until they
are known to run again), `everyday_line` (what to say of them, None when they came back by themselves), `tell` (more sentences for the
owner: notes that did not reach GitHub, titles not played, an earlier run that left the app stopped, a commit `start` left) and, once ended, `ended`: {at,
code, line (how it ended), folder}. landing.py puts all of these in its last line. The code:

    0    PR N was cleared, or waited for no check. Never a pass by itself: needscheck.py alone says what is cleared
    1    refused: nothing was played, the line says why (a preflight's refusal too)
    2    GitHub, git, Docker or the check gave no answer
    4    the check failed, or the title PR N fixes
    5    it was played, and showed nothing of PR N
    130  the check was stopped; any other code is the check's own (RUNBOOK.md)

Exit codes: `job` 0, or 1 for a run nobody knows; `start` 0, 1 refused, 2 no answer; `run` its own code.
"""
import argparse
import dataclasses
import json
import os
import shlex
import signal
import subprocess
import sys
import time
import traceback
from typing import Callable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import batchcheck  # noqa: E402
import batchgo  # noqa: E402
import brain_state as kf_state  # noqa: E402
import brainrun  # noqa: E402
import checkkinds  # noqa: E402
import checkwatch  # noqa: E402
import needscheck  # noqa: E402
import prwatch  # noqa: E402
import thinkpad  # noqa: E402
import turns  # noqa: E402
from batchcheck import Refused  # noqa: E402

LONGEST = '3h'  # for a whole run: `timeout` then asks it to stop, and the check starts the everyday Codename: Kaiju again
NO_ANSWER = (prwatch.GhError, prwatch.GitError, brainrun.EverydayUnknown, subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError)


def docker(argv, timeout=60):
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def spawn(argv, cwd, log, lock):
    """Starts `argv` cut loose from this shell, so a lost connection never reaches it. It holds `lock` until it ends."""
    with open(log, 'ab') as out:
        return subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, pass_fds=(lock.fileno(),))


@dataclasses.dataclass
class World:
    """Everything a run reaches outside itself; the tests' stand-ins."""
    run_gh: Callable = prwatch.gh
    repo: str = needscheck.REPO
    runs_root: str = needscheck.RUNS
    batches: str = batchgo.BATCHES
    play: Callable = batchcheck.run_check
    clock: Callable = time.time
    sleep: Callable = time.sleep
    processes: Callable = checkwatch.processes
    docker: Callable = docker
    freshen: Callable = thinkpad.freshen
    backup: Callable = thinkpad.backup
    spawn: Callable = spawn

    @property
    def jobs(self):
        return os.path.join(self.batches, 'runs')

    def lock_of(self, job):
        return kf_state.path_of(self.jobs, job)[:-len('.json')] + '.lock'

    def read(self, job):
        return kf_state.read(self.jobs, job) or {}

    def save(self, job, /, **more):
        kf_state.write(self.jobs, job, {**self.read(job), **more})


def bring_back(names, w):
    """(whether the everyday Codename: Kaiju's containers `names` run, what to say about it or None), those that did not started again."""
    try:
        missing = sorted(set(names) - set(brainrun.everyday_containers(w.docker)))
    except NO_ANSWER:
        missing = names  # starting one that runs changes nothing
    if not missing:
        return True, None
    error = brainrun.docker_verb('start', missing, w.docker)
    if error:
        return False, (f"The everyday Codename: Kaiju is STOPPED on the ThinkPad and did not start again (docker: {error}). To start it, run there: "
                       f"docker start {' '.join(missing)}")
    return True, f"The everyday Codename: Kaiju had not started again by itself after a check, and was started ({', '.join(missing)})."


def all_jobs(w):
    return [name[:-len('.json')] for name in sorted(os.listdir(w.jobs)) if name.endswith('.json')] if os.path.isdir(w.jobs) else []


def lives(job, w):
    """Whether a process still holds that run, waiting for its turn or playing."""
    if w.read(job).get('ended'):
        return False
    lock = turns.grab(w.lock_of(job))
    if lock:
        lock.close()
    return not lock


def after_killed_runs(w):
    """Starts the everyday Codename: Kaiju's containers again that a killed run left stopped, and only those it had written down. Only for who
    has the turn. (What to say where it was started, where it is still stopped)."""
    started, stopped = [], []
    for job in all_jobs(w):
        left = w.read(job).get('everyday')
        lock = left and turns.grab(w.lock_of(job))
        if lock:
            with lock:
                ok, line = bring_back(left, w)
                w.save(job, everyday=None if ok else left, everyday_line=line)
                (started if ok else stopped).extend(filter(None, [line]))
    return started, stopped


def after_killed_checks(w):
    """Writes down the failed quick check of a batch whose own run was killed before it could."""
    for batch in batchcheck.all_batches(w.batches):
        if not batch.get('used') or batch.get('ended') or batch.get('result') is not None:
            continue
        for name in needscheck.br.run_folders(w.runs_root):
            folder = os.path.join(w.runs_root, name)
            meta = brainrun.br.read_json(os.path.join(folder, 'meta.json')) or {}
            if (meta.get('head'), meta.get('kind'), meta.get('status'), meta.get('verdict')) == (batch['commit'], checkkinds.QUICK, 'ok', 'fail'):
                line = f"The quick check of {batchcheck.prs(batch['changes'])} failed: {batchcheck.what_failed(folder, [])} ({folder})."
                batchgo.write({**batch, 'go': None, 'result': 4, 'folder': folder, 'ended': {'at': w.clock(), 'code': 4, 'line': line}}, w.batches)


def failed_before(change, failed, repo):
    """The check folder of a failed batch that held this change at the same code; or that its own title failed; else None."""
    if change['why'].startswith(needscheck.TITLE_FAILED):
        return change['why']
    ours = batchcheck.pairs([change], repo) if failed else set()
    return next((f"it failed a quick check ({b['folder']})" for b in reversed(failed) if batchcheck.pairs(b['changes']) & ours), None)


def outcome(pr, sha, batch, w):
    """How the ended check of a batch leaves PR `pr` at `sha`: (code, line, folder, what the owner must know besides)."""
    ended = batch['ended']
    return 0 if needscheck.standing(sha, w.runs_root, w.repo)[0] else ended['code'] or 5, ended['line'], batch.get('folder'), ended.get('tell') or []


def one_check(pr, job, asked, w, lock):
    """The check PR `pr` waits for, played or shared, as `outcome` gives it. Refused when it may not be played."""
    git = batchcheck.Git(w.repo)
    for _ in range(3):
        ready, later = prwatch.waiting(w.run_gh, w.runs_root, w.repo)
        mine = next((c for c in ready + later if c['pr'] == pr), None)
        shared = [(b, c['sha']) for b in batchcheck.all_batches(w.batches) for c in b['changes']
                  if c['pr'] == pr and (not mine or c['sha'] == mine['sha']) and (b.get('ended') or {}).get('at', 0) >= asked]
        if shared:
            batch, sha = max(shared, key=lambda s: s[0]['ended']['at'])
            got = outcome(pr, sha, batch, w)
            if mine or got[0] == 0:
                return got
        if not mine:
            return 0, f'PR #{pr} is not on the list of changes that wait for a quick check, so nothing was played.', None, []
        failed = batchcheck.failed_batches(w.batches)
        why = (mine['not_yet'] or (mine['draft'] and 'it is a draft') or (mine['base'] != 'main' and f"it goes into {mine['base']}, not main")
               or failed_before(mine, failed, w.repo))
        if why:
            raise Refused(f'PR #{pr} was not played: {why}.')
        others = [c for c in ready if c is not mine]
        elsewhere = [dict(c, not_yet=f"it goes into {c['base']}, not main") for c in others if c['base'] != 'main']
        without = [c['pr'] for c in others + later if failed_before(c, failed, w.repo)]
        names = brainrun.everyday_containers(w.docker)
        batch, left = batchcheck.gather(git, [mine] + [c for c in others if c['base'] == 'main'], later + elsewhere, w.run_gh, w.batches, w.clock(), without)
        if not batch or pr not in [c['pr'] for c in batch['changes']]:
            raise Refused(f"PR #{pr} was not played: {next((why for c, why in left if c['pr'] == pr), 'it is in no batch')}.")
        w.save(job, everyday=names, everyday_line=None, batch=batch['id'])
        try:
            batchcheck.check(batch['id'], w.run_gh, git, w.runs_root, w.batches, w.play, w.clock, lock)
        except batchcheck.Changed as e:
            print(f'{e}\nLooking again.', flush=True)
            continue
        finally:
            ok, said = bring_back(names, w)
            w.save(job, everyday=None if ok else names, everyday_line=said)
        return outcome(pr, mine['sha'], batchgo.read(batch['commit'], w.batches), w)
    raise Refused(f'PR #{pr} was not played: the waiting changes changed at every look.')


def run(pr, job, w):
    record, code, line, folder = w.read(job), 2, 'The run broke off before its end.', None
    tell = record.get('tell') or []
    try:
        with batchcheck.turn(w.batches, w.sleep, w.clock, w.processes, f'the check for PR #{pr} (batchrun.py)') as lock:
            w.save(job, state='running')
            started, stopped = after_killed_runs(w)
            tell += started + stopped
            error = w.freshen()
            if error:
                raise Refused(f'PR #{pr} was not played: the notes could not be brought up to date ({error}), and old ones repeat titles.')
            after_killed_checks(w)
            code, line, folder, more = one_check(pr, job, record['asked'], w, lock)
            tell += more
            if folder and (error := w.backup()):
                tell.append(f'The notes of this check did not reach GitHub from the ThinkPad ({error}): run tools/brain/backup.sh there.')
    except Refused as e:
        code, line = 1, str(e)
    except NO_ANSWER as e:
        code, line = 2, f'The live check could not be finished: {kf_state.in_words(e)}'
        traceback.print_exc()  # for the log
    finally:
        w.save(job, state='ended', tell=tell, ended={'at': w.clock(), 'code': code, 'line': line, 'folder': folder})
        print(*filter(None, [line, *tell, w.read(job).get('everyday_line')]), sep='\n', flush=True)
    return code


def how_it_stands(git):
    """What `to_main` must find unchanged right before it moves: (the branch or '', the changed files, the commit, whether a bisect is under way)."""
    return (git.out('symbolic-ref', '-q', '--short', 'HEAD', codes=(0, 1)), git.out('status', '--porcelain', '--untracked-files=no'),
            git.out('rev-parse', 'HEAD'), git.run('bisect', 'log', codes=(0, 1)).returncode == 0)


def zero_byte_git_files(repo):
    """Returns sorted paths of any 0-byte files under the repo's .git/refs or .git/objects (left by an unclean reboot)."""
    r = subprocess.run(['git', '-C', repo, 'rev-parse', '--git-common-dir'], capture_output=True, text=True, timeout=30)
    if r.returncode != 0 or not r.stdout.strip():
        return []
    common = r.stdout.strip()
    if not os.path.isabs(common):
        common = os.path.normpath(os.path.join(repo, common))
    bad = []
    for sub in ('refs', 'objects'):
        root = os.path.join(common, sub)
        if not os.path.isdir(root):
            continue
        for dirpath, _, filenames in os.walk(root):
            for name in filenames:
                p = os.path.join(dirpath, name)
                try:
                    if os.path.isfile(p) and os.path.getsize(p) == 0:
                        bad.append(p)
                except OSError:
                    pass
    return sorted(bad)


def to_main(w):
    """Brings the checkout to GitHub's main where nothing can be lost by it: what to say of a commit it left that is not in main, or
    None. Otherwise Refused, with nothing changed, and the words say what to run. It never forces, resets, cleans or stashes."""
    bad = zero_byte_git_files(w.repo)
    if bad:
        shown = ', '.join(bad[:5]) + (f' (+{len(bad) - 5} more)' if len(bad) > 5 else '')
        raise Refused(f'{w.repo} has {len(bad)} corrupted 0-byte git file(s) (likely from an unclean reboot): {shown}. '
                      f'Remove the 0-byte file(s) and run `git -C {shlex.quote(w.repo)} fetch --all` before trying again.')
    git = batchcheck.Git(w.repo)
    at = f'git -C {shlex.quote(w.repo)}'
    by_hand = f'{at} fetch origin main && {at} switch --no-overwrite-ignore --detach FETCH_HEAD'
    found = branch, changed, here, bisects = how_it_stands(git)
    if bisects:  # `switch` refuses during a rebase or a merge by itself, not during this
        raise Refused(f'In {w.repo} a git bisect is under way, so it is in use: nothing was started. When nobody needs it, run there and ask again '
                      f'(it ends the bisect and moves nothing): {at} bisect reset HEAD')
    if branch:
        raise Refused(f'{w.repo} is on the branch {branch}, so it is in use: nothing was started. When nobody needs it there, run there and ask '
                      f'again (the branch stays): {by_hand}')
    if changed:
        raise Refused(f'{w.repo} has changed files: nothing was started. When nobody works on them, run there and ask again (a local branch '
                      f"keeps them): {at} switch -c '<new name>' && {at} commit -a -m '<what it is>' && {by_hand}")
    main, left = git.fetch([]), None
    if not git.holds(main, here):
        job = next((job for job in all_jobs(w) if lives(job, w)), None)
        if job:
            raise Refused(f'{w.repo} is at {here[:7]}, which is not in main, and another run uses it: nothing was started. Ask again when that '
                          f'run has ended; run in that checkout, this says how it stands: python3 -I tools/brain/batchrun.py job {job}')
        branch = git.branch_with(here)
        if not branch:
            raise Refused(f'{w.repo} is at {here[:7]}, which is not in main and on no branch on GitHub: nothing was started. Run there and ask '
                          f"again (a local branch keeps the commit): {at} branch '<new name>' {here} && {by_hand}")
        left = f"The ThinkPad's checkout was at {here[:7]}, which is on the branch {branch} on GitHub, and was moved to main."
    if how_it_stands(git) != found:
        raise Refused(f'{w.repo} changed while GitHub was asked, so somebody works in it: nothing was started. Ask again when they are done; '
                      f'this shows how it stands: {at} status')
    if here != main:
        try:  # `checkout` would move during a rebase too, and both overwrite ignored files unless told not to
            git.run('switch', '-q', '--no-overwrite-ignore', '--detach', main)
        except prwatch.GitError as e:
            raise Refused(f"{w.repo} is at {here[:7]}, and git did not move it to main: nothing was started. {' '.join(str(e).split())} "
                          f'Settle that there and ask again; this shows how it stands: {at} status') from e
    return left


def start(pr, w):
    os.makedirs(w.jobs, exist_ok=True)
    with turns.grab(os.path.join(w.batches, 'start.lock'), wait=True):  # two at once: one moves the checkout, then the other looks
        turn, _ = turns.take(w.batches, 'batchrun.py, which only looks', w.processes)
        tell = []
        if turn:
            with turn:
                started, stopped = after_killed_runs(w)  # first: the everyday app does not wait for a check that can start
                try:
                    tell = [*started, *filter(None, [to_main(w)])]
                except BaseException:
                    print(*started, *stopped, sep='\n')
                    raise
        job = f"{time.strftime('%Y-%m-%dT%H%M%SZ', time.gmtime(w.clock()))}-pr{pr}-{os.getpid()}"
        log = w.lock_of(job)[:-len('.lock')] + '.log'
        with turns.grab(w.lock_of(job)) as lock:
            w.save(job, job=job, pr=pr, asked=w.clock(), state='waiting', log=log, tell=tell)
            w.spawn(['timeout', LONGEST, sys.executable, '-I', os.path.join(w.repo, 'tools', 'brain', 'batchrun.py'), 'run', '--pr', str(pr), '--job', job], w.repo, log, lock)
    print(json.dumps({'job': job, 'log': log}))
    return 0


def show(job, w):
    record = kf_state.read(w.jobs, job)
    if not record:
        print(json.dumps({'job': job, 'state': 'unknown'}))
        return 1
    lock = turns.grab(w.lock_of(job))
    if lock:  # nobody runs it
        lock.close()
        record = kf_state.read(w.jobs, job) or record
        plays = False
        if record.get('everyday'):
            turn, plays = turns.take(w.batches, 'batchrun.py, which only looks', w.processes)
            if turn:
                with turn:
                    after_killed_runs(w)
                    record = w.read(job) or record
        if not record.get('ended'):
            record = dict(record, state='died', **({'plays': True} if plays else {}))
    print(json.dumps(record))
    return 0


def main(argv, w=None):
    ap = argparse.ArgumentParser(prog='batchrun.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    for cmd in ('start', 'run', 'job'):
        p = sub.add_parser(cmd)
        if cmd != 'job':
            p.add_argument('--pr', type=int, required=True)
        if cmd != 'start':
            p.add_argument(*(['--job'] if cmd == 'run' else ['job']), **({'required': True} if cmd == 'run' else {}))
    a = ap.parse_args(argv)
    w = w or World()
    if a.cmd == 'run':
        return run(a.pr, a.job, w)
    if a.cmd == 'job':
        return show(a.job, w)
    try:
        return start(a.pr, w)
    except Refused as e:
        print(e)
        return 1
    except NO_ANSWER as e:
        print(f'The live check could not be started: {kf_state.in_words(e)}')
        return 2


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # `timeout`: the run still writes its end
    sys.exit(main(sys.argv[1:]))

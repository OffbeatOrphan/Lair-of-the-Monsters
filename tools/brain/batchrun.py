"""One live check for one pull request, started from afar and never two at once (#1180). prwatch.py asks for it on the ThinkPad.

    python3 -I tools/brain/batchrun.py start --pr N           starts `run`, cut loose from this shell; prints {"job", "log"}
    python3 -I tools/brain/batchrun.py job ID                 how that run stands, as one line of JSON
    python3 -I tools/brain/batchrun.py run --pr N --job ID    what `start` starts; not for use by hand

`start` first brings this checkout to GitHub's main, unless a live check runs. It refuses on a branch, with changed files or
with a commit that is not in main. Starting twice is harmless: the second run waits, then shares the first one's result.

`run` waits its turn (batchcheck.turn: one live check at a time), brings the notes up to date and looks afresh. It plays the
batch (batchcheck.py) that holds PR N, unless N waits for no check, is not ready, is a draft, does not go into main, or failed
a check before. A check of N's very commit that ended after this run was asked for is shared, never played again. Another
change that failed before, or that goes into another branch, is left out. When anything cannot be told, nothing is played.

The everyday KaijuFlow's containers are written down before the play. One that does not run after it is started again, also
when the run itself was killed: the next `run`, or `job`, does it then.

`job` prints the run's record (~/kaijuflow-notes/batches/runs/<id>.json): job, pr, asked, `state` (waiting, running, ended, or
died: no process holds it any more and it wrote no end) and, once ended, `ended`: {at, code, line, folder}. The code:

    0    PR N was cleared, or waited for no check. Never a pass by itself: needscheck.py alone says what is cleared
    1    refused: nothing was played, the line says why (a preflight's refusal too)
    2    GitHub, git, Docker or the check gave no answer
    4    the check failed, or the title PR N fixes
    5    it was played, and showed nothing of PR N
    130  the check was stopped; any other code is the check's own (RUNBOOK.md)

Exit codes: `job` 0, or 1 for a run nobody knows; `start` 0, 1 refused, 2 no answer; `run` its own code.
"""
import argparse
import contextlib
import dataclasses
import json
import os
import signal
import subprocess
import sys
import time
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

LONGEST = '3h'  # for a whole run: `timeout` then asks it to stop, and the check starts the everyday KaijuFlow again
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

    def save(self, job, /, **more):
        kf_state.write(self.jobs, job, {**(kf_state.read(self.jobs, job) or {}), **more})


def bring_back(names, w):
    """(whether the everyday KaijuFlow's containers `names` run, what to say about it or None), those that did not started again."""
    try:
        missing = sorted(set(names) - set(brainrun.everyday_containers(w.docker)))
    except NO_ANSWER:
        missing = names  # starting one that runs changes nothing
    if not missing:
        return True, None
    error = brainrun.docker_verb('start', missing, w.docker)
    if error:
        return False, f"The everyday Codename: Kaiju is STOPPED and did not start again (docker: {error}): docker start {' '.join(missing)}"
    return True, f"The everyday Codename: Kaiju had not started again by itself, and was started ({', '.join(missing)})."


def after_killed_runs(w):
    """Starts the everyday KaijuFlow again where a killed run left it stopped. Only for who has the turn."""
    for name in sorted(os.listdir(w.jobs)) if os.path.isdir(w.jobs) else []:
        job = name[:-len('.json')]
        left = (kf_state.read(w.jobs, job) or {}).get('everyday') if name.endswith('.json') else None
        lock = left and turns.grab(w.lock_of(job))
        if lock:
            with lock:
                ok, line = bring_back(left, w)
                w.save(job, everyday=None if ok else left, everyday_line=line)
                if line:
                    print(line, flush=True)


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
    """How the ended check of a batch leaves PR `pr` at `sha`: (code, line, folder)."""
    ended = batch['ended']
    cleared = needscheck.covered(sha, w.runs_root, w.repo) and not needscheck.failed_title(sha, w.runs_root, w.repo)
    return 0 if cleared else ended['code'] or 5, ended['line'], batch.get('folder')


def one_check(pr, job, asked, w, lock):
    """The check PR `pr` waits for, played or shared: (code, line, folder). Refused when it may not be played."""
    git = batchcheck.Git(w.repo)
    for _ in range(3):
        ready, later = prwatch.waiting(w.run_gh, w.runs_root, w.repo)
        mine = next((c for c in ready + later if c['pr'] == pr), None)
        if not mine:
            return 0, f'PR #{pr} is not on the list of changes that wait for a quick check, so nothing was played.', None
        shared = [b for b in batchcheck.all_batches(w.batches) if (pr, mine['sha']) in batchcheck.pairs(b['changes']) and (b.get('ended') or {}).get('at', 0) >= asked]
        if shared:
            return outcome(pr, mine['sha'], max(shared, key=lambda b: b['ended']['at']), w)
        failed = batchcheck.failed_batches(w.batches)
        why = (mine['not_yet'] or (mine['draft'] and 'it is a draft') or mine['held'] or (mine['base'] != 'main' and f"it goes into {mine['base']}, not main")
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
        w.save(job, everyday=names, batch=batch['id'])
        ok, said = False, None
        try:
            batchcheck.check(batch['id'], w.run_gh, git, w.runs_root, w.batches, w.play, w.clock, lock)
        except batchcheck.Changed as e:
            print(f'{e}\nLooking again.', flush=True)
            continue
        finally:
            ok, said = bring_back(names, w)
            w.save(job, everyday=None if ok else names)
            if said:
                print(said, flush=True)
                w.save(job, everyday_line=said)
        code, line, folder = outcome(pr, mine['sha'], batchgo.read(batch['commit'], w.batches), w)
        error = w.backup()
        return code, ' '.join(filter(None, [line, error and f'The notes did not reach GitHub: {error}'])), folder
    raise Refused(f'PR #{pr} was not played: the waiting changes changed at every look.')


def run(pr, job, w):
    asked, code, line, folder = kf_state.read(w.jobs, job)['asked'], 2, 'The run broke off before its end.', None
    try:
        with batchcheck.turn(w.batches, w.sleep, w.clock, w.processes, f'the check for PR #{pr} (batchrun.py)') as lock:
            w.save(job, state='running')
            after_killed_runs(w)
            error = w.freshen()
            if error:
                raise Refused(f'PR #{pr} was not played: the notes could not be brought up to date ({error}), and old ones repeat titles.')
            after_killed_checks(w)
            code, line, folder = one_check(pr, job, asked, w, lock)
    except Refused as e:
        code, line = 1, str(e)
    except NO_ANSWER as e:
        code, line = 2, f'Could not finish: {type(e).__name__}: {e}'
    finally:
        said = (kf_state.read(w.jobs, job) or {}).get('everyday_line')
        line = ' '.join(filter(None, [line, said]))
        w.save(job, state='ended', ended={'at': w.clock(), 'code': code, 'line': line, 'folder': folder})
        print(line, flush=True)
    return code


def to_main(git):
    """Brings the checkout, on no branch and with nothing changed, to GitHub's main."""
    if git.run('symbolic-ref', '-q', 'HEAD', codes=(0, 1)).returncode == 0:
        raise Refused(f'{git.repo} is on a branch, so it is in use: nothing was started.')
    if git.out('status', '--porcelain', '--untracked-files=no'):
        raise Refused(f'{git.repo} has changed files: nothing was started.')
    main, here = git.fetch([]), git.out('rev-parse', 'HEAD')
    if not git.holds(main, here):
        raise Refused(f'{git.repo} is at {here[:7]}, which is not in main: nothing was started.')
    if here != main:
        git.run('checkout', '-q', '--detach', main)


def start(pr, w):
    os.makedirs(w.jobs, exist_ok=True)
    with turns.grab(os.path.join(w.batches, 'start.lock'), wait=True):  # two at once: one moves the checkout, then the other looks
        turn = turns.grab(os.path.join(w.batches, turns.LIVE), who='batchrun.py, which only looks')
        if turn:
            with turn:
                if not turns.checks(w.processes):
                    to_main(batchcheck.Git(w.repo))
        job = f"{time.strftime('%Y-%m-%dT%H%M%SZ', time.gmtime(w.clock()))}-pr{pr}-{os.getpid()}"
        log = w.lock_of(job)[:-len('.lock')] + '.log'
        with turns.grab(w.lock_of(job)) as lock:
            w.save(job, job=job, pr=pr, asked=w.clock(), state='waiting', log=log)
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
        if record.get('everyday'):
            turn = turns.grab(os.path.join(w.batches, turns.LIVE), who='batchrun.py, which only looks')
            if turn:
                with turn, contextlib.redirect_stdout(sys.stderr):
                    if not turns.checks(w.processes):
                        after_killed_runs(w)
                        record = kf_state.read(w.jobs, job) or record
        if not record.get('ended'):
            record = dict(record, state='died')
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
        print(f'Could not start: {type(e).__name__}: {e}')
        return 2


if __name__ == '__main__':
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # `timeout`: the run still writes its end
    sys.exit(main(sys.argv[1:]))

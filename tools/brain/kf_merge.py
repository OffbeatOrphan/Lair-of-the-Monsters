"""kf-merge (#756): the way onto main once the repo is private, where GitHub's free lock on main is not there.

    kf-merge <pr>     from a checkout of the repo, with the shell's background mode: it takes as long as the slowest test
    kf-merge trample [go | off | silent | stomp]   trample (#840): a line of pull requests tested at once on the owner's
                      go (kf_trample.py has the usage); while it is on, kf-merge <pr> puts the pull request in its line

It merges the pull request's newest commit with main's newest here, runs every test on that merge commit (TESTS, each in
a clean folder of its own, so that they can run at once, and in a slot of kf-suite-lock), and pushes that very commit to
main. A change to only notes, rules or our own tools skips test:integration, by the list GitHub's Big app test goes by
(scripts/big-test.mjs, as main has it); a change it does not place gets every test. A change to only pages that no test
but the upstream guard and `npm run check:brain` read (ONLY_THE_RULES_CHECK_READS: rules.md, the agents' pages, #790) runs only that. GitHub then shows the pull request as merged. One kf-merge runs at a time; the next one waits.

    PR #12 MERGED at b025f27: ...        exit 0
    PR #12 NOT MERGED: ...               exit 1: a test failed, something changed after its tests (the pull request, main or
                                         the tested files), it clashes with main, is a draft, is not for main, or needs a
                                         quick check first (needscheck.py), or something of Power Test's is missing
    PR #12 WAITING TO MERGE: ...         exit 3: trample is on, so it joined trample's line (kf_trample.py)
    PR #12 NOT MERGED: cannot tell ...   exit 2: GitHub or git did not answer, or the repo is public (main has its lock there:
                                         prwatch.py and `gh pr merge`)

A test that passed on the same files (kf_results.py, #793: a branch's commit that is the merge's files, or
an earlier kf-merge's) is not run again, nor are its packages installed: its kept answer is said instead
(KF_RESULTS=0 runs every test). Only a pass whose run is proved to have had the commit's packages counts (kf_results'
`proved`: the test machine's, or one in a folder whose packages say they were installed from its lock files, as kf-merge's
own say after its `npm ci`; #773's review). Its runs are labelled `merging #<pr>` (KF_RUN_LABEL, read by kf-suite-lock, kf-remote-test and kf_results), so
that every slot running one says which pull request it merges. What each test printed is kept until the next kf-merge, in LOGS. The guard refuses the other ways onto main
(mainguard.py).
"""
import concurrent.futures
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import common  # noqa: E402
import kf_results  # noqa: E402
import needscheck  # noqa: E402
import prwatch  # noqa: E402

TESTS = ('check', 'test:a4', 'test:integration')  # npm run <test>; with no suite named, test:integration runs them all
RULES_ONLY = ('check:upstream', 'check:brain')  # the upstream guard (no build: it finds no built files) and the brain tools' tests, the rules check among them
# The pages no test reads but RULES_ONLY's: here, as the app's copy of scripts/big-test.mjs names none of the Lair's.
# Known limit (#790's review): nothing stops a later test outside tools/brain from reading one of them; add it here then.
ONLY_THE_RULES_CHECK_READS = re.compile(r'(CLAUDE|GLOSSARY)\.md|(docs/agents|docs/adr|tools/brain/docs)/[^/]+\.md')
STATE = os.path.expanduser('~/.local/share/kf-run')
LOGS = os.path.join(STATE, 'merge')
MAIN = 'refs/heads/main'
FIELDS = 'state,isDraft,baseRefName,headRefName,headRefOid,title'


class NotMerged(Exception):
    """Why, as the end of a sentence."""
    code = 1


class CannotTell(NotMerged):
    code = 2


def git(*args, cwd=None):
    """stdout of git; CannotTell when it fails."""
    done = subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, errors='replace')
    if done.returncode:
        raise CannotTell(f'cannot tell: git {args[0]} failed: {(done.stderr or done.stdout).strip()}')
    return done.stdout.strip()


def ask(*args):
    return json.loads(prwatch.gh(list(args)))


def main_now():
    """main's newest commit on GitHub."""
    line = git('ls-remote', 'origin', MAIN).split()
    if not line:
        raise CannotTell('cannot tell: origin has no main')
    return line[0]


def ready(pr):
    """GitHub's answer about a pull request that may be tested."""
    if ask('repo', 'view', '--json', 'isPrivate')['isPrivate'] is not True:
        raise CannotTell(f'the repo is public, so main has its lock on GitHub: wait for GREEN (prwatch.py {pr}), then gh pr merge {pr} --merge --match-head-commit <that commit, whole>')
    answer = ask('pr', 'view', str(pr), '--json', FIELDS)
    if answer['state'] != 'OPEN':
        raise NotMerged(f"it is {answer['state'].lower()}, not open")
    if answer['isDraft']:
        raise NotMerged('it is a draft')
    if answer['baseRefName'] != 'main':
        raise NotMerged(f"it is for {answer['baseRefName']}, and kf-merge merges into main only")
    why = needscheck.needs(pr, answer['headRefOid'], prwatch.gh)
    if why:
        raise NotMerged(f'it needs a quick check first at {answer["headRefOid"][:7]}: {why}')
    return {**answer, 'mark': power_test(pr, answer['headRefOid'])}


def power_test(pr, sha):
    """Stops a pull request that Power Test (#885) does not let in at `sha`; else its mark ("without Power Test") or ''."""
    if not common.power_test_on():
        return ''
    import powergate  # only now: broken, it stops nothing while Power Test is off
    got = powergate.pull_request(pr, sha)
    if got.code:
        raise (CannotTell if got.code == 2 else NotMerged)(got.words)
    return got.mark


def merge_text(pr, answer):
    """The merge commit's message. Power Test's mark stands in it for good."""
    return f"Merge pull request #{pr} from {answer['headRefName']}\n\n{answer['title']}" + (f"\n\n{answer['mark']}" if answer['mark'] else '')


def remove(folder):
    """A test's folder, and git's note of it. Only ever one this tool made: they all lie in its own KF-merge."""
    subprocess.run(['git', 'worktree', 'remove', '--force', folder], capture_output=True)
    shutil.rmtree(folder, ignore_errors=True)
    subprocess.run(['git', 'worktree', 'prune'], capture_output=True)


def merged(pr, answer, base, folder):
    """The commit that merges the pull request's newest commit into `base`, made in `folder`."""
    head = answer['headRefOid']
    git('fetch', '-q', 'origin', MAIN, f'refs/pull/{pr}/head')
    git('worktree', 'add', '-q', '--detach', folder, base)
    if subprocess.run(['git', 'merge-base', '--is-ancestor', head, base], capture_output=True).returncode == 0:
        raise NotMerged('main already holds its newest commit')
    done = subprocess.run(['git', 'merge', '-q', '--no-ff', '-m', merge_text(pr, answer), head], cwd=folder, capture_output=True, text=True, errors='replace')
    if done.returncode:
        raise NotMerged(f'it does not merge with main: {(done.stdout + done.stderr).strip()}\nMerge main into its branch, fix the clash and push.')
    return git('rev-parse', 'HEAD', cwd=folder)


def tests_for(base, commit):
    """The tests that `commit` needs. The short path's pages are this file's list; for the rest, main's own copy of
    scripts/big-test.mjs says it, so a change to that list never excuses itself."""
    diff = subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', base, commit, '--'], capture_output=True)
    paths = [p for p in diff.stdout.decode(errors='replace').split('\0') if p]
    if not diff.returncode and paths and all(ONLY_THE_RULES_CHECK_READS.fullmatch(p) for p in paths):
        return RULES_ONLY
    script = subprocess.run(['git', 'show', f'{base}:scripts/big-test.mjs'], capture_output=True)
    says = subprocess.run(['node', '--input-type=module', '-', 'needed', base, commit], input=script.stdout, capture_output=True) if not script.returncode else script
    return tuple(t for t in TESTS if t != 'test:integration') if (says.returncode, says.stdout.strip()) == (0, b'no') else TESTS


def failed(test, commit, folder, pr):
    """Runs one test of pull request `pr` in `folder`, on `commit`: why it does not count as passed, or None."""
    log = os.path.join(LOGS, test.replace(':', '-') + '.log')
    said = kf_results.answer(folder, f'npm run {test}', proved=True)
    if said:
        with open(log, 'w') as out:
            out.write(said + '\n')
        print(said, flush=True)
        return None
    with open(log, 'w') as out:
        ui = [] if test in RULES_ONLY else [('npm --prefix ui ci', ['npm', '--prefix', 'ui', 'ci'], 'ui')]  # the rules check reads no UI
        for what, command, sub in (('npm ci', ['npm', 'ci'], ''), *ui,
                                   (f'npm run {test}', [os.path.join(HERE, 'kf-suite-lock'), f'npm run {test}'], None)):
            code = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                  env={**os.environ, 'KF_RESULTS_PROVED': '1'}).returncode
            if code:
                return f"{what} failed (exit {code}; {log})"
            if sub is not None:
                kf_results.installed(folder, sub)
    if git('rev-parse', 'HEAD', cwd=folder) != commit or git('status', '--porcelain', cwd=folder):
        return f'npm run {test} passed, but its folder no longer holds just the tested commit ({log})'
    return None


def merge(pr):
    """Tests and merges: (the commit now on main, the tests it passed, Power Test's mark or '')."""
    answer, base = ready(pr), main_now()
    os.environ['KF_RUN_LABEL'] = f'merging #{pr}'  # its test runs' label, and its kept answers' in the log
    home = os.path.join(os.path.dirname(os.path.dirname(git('rev-parse', '--path-format=absolute', '--git-common-dir'))), 'KF-merge')
    folders = {test: os.path.join(home, test.replace(':', '-')) for test in TESTS + RULES_ONLY}
    try:
        for folder in folders.values():  # left by a kf-merge that was killed
            remove(folder)
        commit = merged(pr, answer, base, folders[TESTS[0]])
        tests = tests_for(base, commit)
        for test in tests:
            if test != TESTS[0]:  # the merge's own folder
                git('worktree', 'add', '-q', '--detach', folders[test], commit)
        print(f"PR #{pr}: testing {commit[:7]}, its commit {answer['headRefOid'][:7]} merged with main's {base[:7]}"
              + ('' if tests == TESTS else '; only npm run check:upstream and check:brain, as it changes only pages no other test reads' if tests == RULES_ONLY
                 else '; test:integration is skipped, as it changes only notes, rules or our own tools'), flush=True)
        shutil.rmtree(LOGS, ignore_errors=True)
        os.makedirs(LOGS)
        with concurrent.futures.ThreadPoolExecutor(len(tests)) as pool:
            why = [w for w in pool.map(lambda test: failed(test, commit, folders[test], pr), tests) if w]
        if why:
            raise NotMerged('; '.join(why))
        now = ready(pr)['headRefOid']
        if now != answer['headRefOid']:
            raise NotMerged(f"it changed after its tests: {answer['headRefOid'][:7]} was tested, {now[:7]} is its newest commit")
        if main_now() != base:
            raise NotMerged('main changed after the tests; run kf-merge again')
        # No force: git refuses it when main moved in this very moment.
        git('push', '-q', 'origin', f'{commit}:{MAIN}')
        return commit, tests, answer['mark']
    finally:
        for folder in folders.values():
            remove(folder)
        if os.path.isdir(home) and not os.listdir(home):
            os.rmdir(home)


def answered(pr, work):
    """`work()`'s (exit code, words), or kf-merge's NOT MERGED line when it stops."""
    try:
        return work()
    except NotMerged as e:
        return e.code, f'PR #{pr} NOT MERGED: {e}'
    except needscheck.Moved as e:
        return 1, f'PR #{pr} NOT MERGED: it got a new commit meanwhile ({str(e)[:7]}); run kf-merge again'
    except (prwatch.GhError, OSError, ValueError, KeyError, TypeError) as e:
        return 2, f'PR #{pr} NOT MERGED: cannot tell: {e}'


def held():
    """merge.lock, held: one merge (or trample's go) at a time; the next one waits."""
    os.makedirs(STATE, exist_ok=True)
    lock = open(os.path.join(STATE, 'merge.lock'), 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print('kf-merge: another merge is running, waiting for it', flush=True)
        fcntl.flock(lock, fcntl.LOCK_EX)
    return lock


def merged_words(pr):
    """Tests and merges `pr` the usual way: (exit code, words)."""
    def work():
        commit, tests, mark = merge(pr)
        return 0, f"PR #{pr} MERGED at {commit[:7]}: {', '.join(f'npm run {t}' for t in tests)} passed on that commit{f' ({mark})' if mark else ''}"
    return answered(pr, work)


def main(argv):
    import kf_trample  # it imports this file
    if argv[:1] == ['trample']:
        code, words = kf_trample.main(argv[1:])
        print(words, flush=True)
        return code
    if len(argv) != 1 or not argv[0].isdecimal():
        print('Usage: kf-merge <pr number> | kf-merge trample [go | off | silent | stomp]', file=sys.stderr)
        return 2
    pr = int(argv[0])
    if kf_trample.on():
        code, words = answered(pr, lambda: kf_trample.join(pr))
    else:
        with held():
            code, words = merged_words(pr)
    print(words, flush=True)
    return code

if __name__ == '__main__':
    import kf_merge  # the one copy kf_trample imports too, so that its NotMerged is this one's
    sys.exit(kf_merge.main(sys.argv[1:]))

"""The kept answers of the test runs (#793): a test run's result is kept by the files it tested, so that a later run of
the same files reads the answer instead of running again.

    kf_results.py keep <where> <start> <took> <code> <commit> <output> -- <command>   from the tested folder
    kf_results.py read -- <command>                                                   from the folder to test
    kf_results.py prune                                    once a day: deletes the output copies past KEEP_OUTPUT_DAYS

The files are the tested commit's tree (`git rev-parse <commit>^{tree}`): a merge commit with the same files as a
branch's tested commit is the same test. With the command (the integration suites named sorted) it is the key.
`keep` writes one line per result (pass or fail, when, where, which commit, how long) and moves the run's output there,
gzipped. `read` answers only from a pass, and only when the newest result of the key is one: a fail always runs again.
It prints one line, leaves a `read` line in suite-runs.log (kf-suite-lock's log, its folder labelled by KF_RUN_LABEL as
kf-suite-lock's lines are; kf-wait-agent counts it as a pass of the commit it names) and exits 0; else it exits 1. KF_RESULTS=0, or anything uncommitted in the folder, and it exits 1.
kf-suite-lock keeps and reads only a suite known to need nothing but the commit (its ONLY_THE_COMMIT); kf-merge reads.

The packages (#773's review): node_modules is not in the commit, so each result also says whether its run is proved to
have had the packages the commit's lock files name (`proved`): one on the test machine (it installs again whenever they
change), or one in a folder whose node_modules and ui/node_modules each hold INSTALLED, the lock file's hash written right
after its install (`installed`; kf-merge writes it after its own `npm ci`), that matches. kf-merge and trample read only
those (`proved`, or KF_RESULTS_PROVED=1 for the kf-suite-lock they run); a builder's own run reads any pass.

Kept in RESULTS: a folder per tree, in it per command `<key>.tsv` (its results) and one `<key>-<start>-<pid>.gz` per run.
`prune` (#805; the user timer kf-results-prune.timer, daily) deletes a run's output copy once its start is KEEP_OUTPUT_DAYS
old; its result line stays, so a pass is still read, its answer saying the output copy is gone.
"""
import gzip
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time

STATE = os.path.expanduser('~/.local/share/kf-run')
RESULTS = os.path.join(STATE, 'results')
RUNS = os.path.join(STATE, 'suite-runs.log')
FIELDS = ('start', 'code', 'where', 'commit', 'took', 'folder', 'output', 'command', 'packages')
KEEP_OUTPUT_DAYS = 30  # the owner's number (#805): a run's output copy is deleted after this many days
WHERE = {'local': 'on this computer', 'remote': 'on the test machine', 'split': 'split between the test machine and this computer',
         'split-there': 'split in two, both halves on the test machine'}
THERE = ('remote', 'split-there')  # where a run's packages are the commit's: the test machine installs whenever they change
INSTALLED = '.kf-installed'  # in node_modules and ui/node_modules: the hash of the lock file they were installed from


def git(folder, *args):
    """stdout of git, or None when it fails."""
    done = subprocess.run(['git', '--no-optional-locks', *args], cwd=folder, capture_output=True, text=True, errors='replace')
    return done.stdout.strip() if done.returncode == 0 else None


def key(command):
    """The command as the key has it: one line, the integration suites named sorted."""
    words = command.split()
    if '--' in words:
        at = words.index('--')
        words = words[:at + 1] + sorted(words[at + 1:])
    return ' '.join(words)


def place(tree, command):
    """The kept results of a tree and command: (its folder, the file name's start)."""
    return os.path.join(RESULTS, tree), hashlib.sha256(key(command).encode()).hexdigest()[:16]


def iso(epoch):
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(int(epoch)))


def lock_hash(folder, sub=''):
    """The hash of `sub`/package-lock.json in `folder`; 'none' when there is none."""
    try:
        with open(os.path.join(folder or '.', sub, 'package-lock.json'), 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return 'none'


def installed(folder, sub=''):
    """Says, in `sub`/node_modules of `folder`, that it was just installed from its lock file as it is now."""
    os.makedirs(os.path.join(folder, sub, 'node_modules'), exist_ok=True)  # a lock file with no packages makes none
    with open(os.path.join(folder, sub, 'node_modules', INSTALLED), 'w') as f:
        f.write(lock_hash(folder, sub) + '\n')


def packages(folder, where):
    """'proved' when a run `where` in `folder` had the packages its lock files name, else '-'."""
    def holds(sub):
        try:
            with open(os.path.join(folder or '.', sub, 'node_modules', INSTALLED)) as f:
                return f.read().strip() == lock_hash(folder, sub)
        except OSError:
            return False
    ui = lock_hash(folder, 'ui') == 'none' or holds('ui')
    return 'proved' if where in THERE or (holds('') and ui) else '-'


def keep(where, start, took, code, commit, output, command, folder=None):
    """Keeps one run's result; `output` (a file of what it printed) is moved into the store, gzipped."""
    tree = git(folder, 'rev-parse', f'{commit}^{{tree}}')
    if not tree:
        return None
    home, name = place(tree, command)
    os.makedirs(home, exist_ok=True)
    kept = os.path.join(home, f'{name}-{int(start)}-{os.getpid()}.gz')
    with open(output, 'rb') as src, gzip.open(kept, 'wb') as dst:
        shutil.copyfileobj(src, dst)
    os.remove(output)
    row = (iso(start), str(code), where, commit, str(took), os.path.abspath(folder or '.'), kept, key(command), packages(folder, where))
    with open(os.path.join(home, f'{name}.tsv'), 'a') as f:
        f.write('\t'.join(v.replace('\t', ' ').replace('\n', ' ') for v in row) + '\n')
    return kept


def tested(folder):
    """(the commit, its files) when nothing is uncommitted in `folder`, else None."""
    if git(folder, 'status', '--porcelain') != '':
        return None
    commit, tree = git(folder, 'rev-parse', 'HEAD'), git(folder, 'rev-parse', 'HEAD^{tree}')
    return (commit, tree) if commit and tree else None


def kept(tree, command):
    """The newest result of the tree and command, pass or fail, as a dict; None when it was never kept."""
    home, name = place(tree, command)
    try:
        with open(os.path.join(home, f'{name}.tsv')) as f:
            rows = [dict(zip(FIELDS, line.rstrip('\n').split('\t'))) for line in f if line.strip()]
    except FileNotFoundError:
        return None
    rows = [r for r in rows if r.get('command') == key(command)]  # a hash's twin is no answer
    return rows[-1] if rows else None


def kept_pass(tree, command):
    """The newest result of the tree and command, as a dict, when it is a pass."""
    got = kept(tree, command)
    return got if got and got['code'] == '0' else None


def answer(folder, command, commit=None, files=None, why='the same files', proved=False):
    """The line that answers `command` in `folder` (or on its repo's `commit`) from a kept pass, with a `read` line left in
    suite-runs.log; else None. `proved` (or KF_RESULTS_PROVED=1): only a pass whose run had the commit's packages.
    `files` is the tree whose pass answers when it is not the folder's own: cleancopy.py's (#824), once it found that every
    file the test reads is the same there; `why` says so in the line."""
    if os.environ.get('KF_RESULTS', '1') == '0':
        return None
    now = (commit, git(folder, 'rev-parse', f'{commit}^{{tree}}')) if commit else tested(folder)
    if not (now and now[1]):
        return None
    got = kept_pass(files or now[1], command)
    if not got or (proved or os.environ.get('KF_RESULTS_PROVED') == '1') and got.get('packages') != 'proved':
        return None
    one_line = command.replace('\n', '; ').replace('\t', ' ')
    label = os.environ.get('KF_RUN_LABEL')  # after the folder, as kf-suite-lock's lines have it
    os.makedirs(STATE, exist_ok=True)
    with open(RUNS, 'a') as f:
        f.write('\t'.join((iso(time.time()), 'read', '-', '-', '0', '-', '-', '0', os.path.abspath(folder) + (f' ({label})' if label else ''), one_line, '?',
                           'read', now[0])) + '\n')
    output = (f"its output: {got['output']}" if os.path.exists(got['output'])
              else f'its output copy was deleted after {KEEP_OUTPUT_DAYS} days')
    return (f"{key(command)} passed on {got['commit'][:7]} at {got['start']} {WHERE.get(got['where'], got['where'])}, "
            f"in {got['took']} s; {output} ({why}, so not run again; KF_RESULTS=0 runs it)")


def prune():
    """Deletes the output copies of runs that started KEEP_OUTPUT_DAYS or more ago; returns how many."""
    before = time.time() - KEEP_OUTPUT_DAYS * 24 * 3600
    gone = 0
    for home, _, names in os.walk(RESULTS):
        for name in names:
            started = re.fullmatch(r'[0-9a-f]+-(\d+)-\d+\.gz', name)
            if started and int(started[1]) <= before:
                os.remove(os.path.join(home, name))
                gone += 1
    return gone


def main(argv):
    if len(argv) >= 9 and argv[0] == 'keep' and argv[7] == '--':
        where, start, took, code, commit, output = argv[1:7]
        keep(where, start, took, code, commit, output, ' '.join(argv[8:]))
        return 0
    if len(argv) >= 3 and argv[:2] == ['read', '--']:
        said = answer('.', ' '.join(argv[2:]))
        if said:
            print(f'kf-suite-lock: {said}', flush=True)
        return 0 if said else 1
    if argv == ['prune']:
        gone = prune()
        if gone:
            print(f"kf_results: {gone} output {'copy' if gone == 1 else 'copies'} older than {KEEP_OUTPUT_DAYS} days deleted")
        return 0
    print(__doc__.split('\n\n')[1], file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

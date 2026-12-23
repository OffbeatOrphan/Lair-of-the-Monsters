"""The proof of the app's clean copy (#1282): the copy passed on GitHub, in the Lair, every test the app's public repo runs on a
pull request, before anything of it goes there (rules.md, "A copy is proven in the Lair first").

    python3 -I tools/brain/copyproof.py ask --folder F     is the copy made in folder F proven?
    python3 -I tools/brain/copyproof.py ask --commit C     is the copy that commit C of this repo gives?
    python3 -I tools/brain/copyproof.py ask --tree T       are the files of Git tree T?
    python3 -I tools/brain/copyproof.py make F [--tree T]  the workflow's own: makes the copy of HEAD in F, new or empty, and
                                                           prints its tree; stops when that is not T

ask: exit 0 yes, 1 no, 3 still running, 2 cannot tell (GitHub does not answer, or answers what does not hold together), which is
never yes. Another tool calls `ask(tree)`, which gives (YES, NO, RUNNING or CANNOT_TELL, why), and goes on with YES only.
make: exit 0 made, 2 not made. It does not ask freshfolder.py, as cleancopy.py's own command does: a Version's branch always differs
from main by its notes, and this copy is only tested, never sent. Nor does ask, which only reads.

.github/workflows/clean-copy-proof.yml makes the proof: on a push to a Version's branch (`release-0.9.0`), or by hand
(`gh workflow run clean-copy-proof.yml --ref <branch>`). It names the copy's Git tree in the names of its jobs, in the last one
only when every part passed. The tree is the files alone: the commit holds the time and the parent too, so it is another each
time. Of the runs on the same files the newest decides, a stopped one left out. Reading the names takes a key with "Actions: read".

A run counts only when what made and judged it was main's own: on the run's commit the workflow file and the whole folder tools/
are, by Git's own fingerprint, what they were on the commit of main that the branch was made from (or last took in). So a Version's
branch still counts after main moved on, whatever changed there; a branch with a change of its own in either does not count until
that change is in main. An older main's workflow is no weaker for its copy: the copy holds the app's own workflows, and on each
commit of main the two are held together (test_copyproof.py). A run made before main had the workflow does not count either: merge
main into the branch and push it.
"""
import argparse
import json
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off
import cleancopy  # noqa: E402
import prwatch  # noqa: E402

LAIR = 'OffbeatOrphan/Lair-of-the-Monsters'
WORKFLOW = 'clean-copy-proof.yml'
EVENTS = ('push', 'workflow_dispatch')  # never a pull request's: its branch may hold another workflow
YES, NO, RUNNING, CANNOT_TELL = 'Yes', 'No', 'Still running', 'Cannot tell'
EXITS = {YES: 0, NO: 1, CANNOT_TELL: 2, RUNNING: 3}
SAID = re.compile(r'(The copy is|Proven copy) ([0-9a-f]{40})')  # the names of the workflow's jobs `named` and `proof`
PAGE = 100  # GitHub's most in one answer


def tree_of(folder, commit='HEAD'):
    """The Git tree of a made copy: its files, without the commit's time and parent."""
    return cleancopy.git(folder, 'rev-parse', '--verify', f'{commit}^{{tree}}').decode().strip()


def tree_at(commit):
    """The tree of the copy that `commit` of this repo gives."""
    with tempfile.TemporaryDirectory(prefix='kf-copyproof-') as top:
        folder = os.path.join(top, 'copy')
        cleancopy.make('0.0.0', commit, folder)  # the number is only in the commit's text
        return tree_of(folder)


def make(folder, tree=None):
    """The copy of HEAD in `folder`, new or empty; its tree. Stop, with nothing put there, when that is not `tree`."""
    folder = os.path.abspath(folder)
    if os.path.lexists(folder) and (not os.path.isdir(folder) or os.listdir(folder)):
        raise cleancopy.Stop(f'{folder} is not empty')
    with tempfile.TemporaryDirectory(prefix='kf-copyproof-') as top:
        made = os.path.join(top, 'copy')
        cleancopy.make('0.0.0', folder=made)
        got = tree_of(made)
        if tree is not None and got != tree:
            raise cleancopy.Stop(f'the copy made here is {got}, not the {tree} that is being proven')
        os.makedirs(folder, exist_ok=True)
        for name in os.listdir(made):
            shutil.move(os.path.join(made, name), folder)
    return got


def listed(path, key):
    """(the entries GitHub lists, whether these are all of them)."""
    answer = json.loads(prwatch.gh(['api', f'repos/{LAIR}/actions/{path}?per_page={PAGE}']))
    return answer[key], answer['total_count'] <= len(answer[key])


def mains_own(commit):
    """Whether the workflow and the tools on this commit of the Lair are those of main where the commit's branch left it."""
    def get(path):
        return json.loads(prwatch.gh(['api', f'repos/{LAIR}/{path}']))

    def at(sha):
        found = []
        for folder, name in (('', 'tools'), ('/.github/workflows', WORKFLOW)):
            there = {e['name']: e['sha'] for e in get(f'contents{folder}?ref={sha}')}
            if not there:
                raise ValueError(f'an empty folder on {sha[:10]}')
            found.append(there.get(name))
        return found
    right = at(get(f'compare/main...{commit}?per_page=1')['merge_base_commit']['sha'])
    return None not in right and at(commit) == right


def judge(run, jobs, tree):
    """The answer of a run that named the copy asked for; None when it was stopped."""
    url = run['html_url']
    if run['status'] != 'completed':
        return RUNNING, url
    if run['conclusion'] == 'cancelled':
        return None
    bad = [j['name'] for j in jobs if j['conclusion'] != 'success' and j['name'] != f'Proven copy {tree}']
    if run['conclusion'] != 'success':
        return NO, f"not passed: {', '.join(bad) or run['conclusion']} ({url})"
    if bad or not any(j['name'] == f'Proven copy {tree}' and j['conclusion'] == 'success' for j in jobs):
        return CANNOT_TELL, f'GitHub says the run passed, but not that every part of it did ({url})'
    return YES, url


def _ask(tree):
    if not re.fullmatch('[0-9a-f]{40}', tree):
        return CANNOT_TELL, f'{tree!r} is no Git tree'
    runs, all_runs = listed(f'workflows/{WORKFLOW}/runs', 'workflow_runs')
    young = stopped = other = None
    for run in sorted(runs, key=lambda r: r['run_started_at'] or r['created_at'], reverse=True):
        if run['event'] not in EVENTS or run['head_repository']['full_name'] != LAIR:
            continue
        jobs, all_jobs = listed(f"runs/{run['id']}/jobs", 'jobs')
        if not all_jobs:
            return CANNOT_TELL, f"not all of the run's jobs were read ({run['html_url']})"
        trees = {said[2] for said in (SAID.fullmatch(j['name']) for j in jobs) if said}
        if not trees and run['status'] != 'completed':
            young = young or run['html_url']
        if tree not in trees:
            continue
        if not mains_own(run['head_sha']):
            other = other or run['html_url']
            continue
        found = judge(run, jobs, tree)
        if found and not (found[0] == NO and young):
            return found
        if found:
            break
        stopped = stopped or run['html_url']
    if young:
        return CANNOT_TELL, f'a run has only just started and has not said which copy it proves: ask again in a minute ({young})'
    if not all_runs:
        return CANNOT_TELL, f'no run of the newest {len(runs)} is on these files, and older ones were not read'
    if stopped:
        return NO, f'the run on these files was stopped ({stopped})'
    if other:
        return NO, f"the run on these files does not count: its workflow or its tools were not main's own ({other})"
    return NO, 'no run was on exactly these files'


def ask(tree):
    """Whether the copy whose Git tree is `tree` is proven: (YES, NO, RUNNING or CANNOT_TELL, why). It never raises for what
    GitHub answers, or that it does not: that is CANNOT_TELL."""
    try:
        return _ask(tree)
    except prwatch.GhError as e:
        return CANNOT_TELL, f'GitHub did not answer: {e}'
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        return CANNOT_TELL, f'GitHub answered something else than was asked: {type(e).__name__} {e}'


def main(argv=None):
    ap = argparse.ArgumentParser(prog='copyproof.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='do', required=True)
    asking = sub.add_parser('ask').add_mutually_exclusive_group(required=True)
    asking.add_argument('--folder')
    asking.add_argument('--commit')
    asking.add_argument('--tree')
    making = sub.add_parser('make')
    making.add_argument('folder')
    making.add_argument('--tree')
    a = ap.parse_args(argv)
    if a.do == 'make':
        try:
            print(make(a.folder, a.tree))
        except (cleancopy.Stop, OSError) as e:
            print(f'copyproof: {e}', file=sys.stderr)
            return 2
        return 0
    try:
        tree = a.tree or (tree_of(os.path.expanduser(a.folder)) if a.folder else tree_at(a.commit))
    except (cleancopy.Stop, OSError) as e:
        answer, why = CANNOT_TELL, str(e)
    else:
        answer, why = ask(tree)
        why = f'the copy {tree[:10]}: {why}'
    print(f'{answer}: {why}')
    return EXITS[answer]


if __name__ == '__main__':
    sys.exit(main())

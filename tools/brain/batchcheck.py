"""One question to the owner, and on their go one quick check, for every change that waits for one (#667, spec #664).

    python3 -I tools/brain/batchcheck.py ask [--without PR] [--with PR] [--say PR=WORDS] [--title PR=tt123[:S01E02]] [--cause WORDS]
    python3 -I tools/brain/batchcheck.py check <batch> --owner-said "<the owner's words>"

`ask` works out the waiting changes afresh (prwatch.waiting), merges those that are ready with GitHub's main into a
temporary copy, and prints the question for the chat with the lines that put it in herdr's sidebar and on the board. It
stops and plays nothing. Changes that do not merge together are named and left out; so are drafts (`--with` adds one).
A change that failed a quick check in a batch, at the same commit, is asked about again only without one of the others it
failed with, to find the suspect; else `--cause` must say why they failed, for the suspect left alone too.

`check` takes the batch the owner answered, the newest one asked. If any of its changes was pushed to, closed, merged or
cleared since, it needs a new question and a new go; a change that came after the question waits for the next. So it does
when the go was not used within batchgo.GO_LASTS of its first try. Then the
copy's own brainrun.py plays it, in a checkout of its own that is removed after, with the go open (batchgo.py): one stop of
the everyday KaijuFlow for the quick check and, after a pass, one for each title a change fixes (a Drill-down). That play is the fix's
proof (rules.md, "A fix is proved by a drill-down"); the title is not played again after the merge.

The copy is a commit on no branch, made without a checkout and never pushed; refs/kf-batch/<commit> keeps it, since
needscheck.py reads from it which changes a passed check held. Nothing here says what is cleared: needscheck.py does.

Exit codes of `check`: the check's own (RUNBOOK.md), a title's when only that did not pass; 1 refused; 2 also when GitHub or
git gave no answer.
"""
import argparse
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import apprepo  # noqa: E402
import batchgo  # noqa: E402
import brainrun  # noqa: E402
import kf_state  # noqa: E402
import needscheck  # noqa: E402
import prwatch  # noqa: E402
from board_words import purpose  # noqa: E402

REFS = 'refs/kf-batch/'
TOOL = 'python3 -I tools/brain/batchcheck.py'
DRILL = re.compile(r'brainrun\.py drill (--title tt\d+(?: --(?:episode S\d+E\d+|entry [\w-]+|full)\b)*)')
TITLE = re.compile(r'(\d+)=(tt\d+)(?::(S\d+E\d+))?')


BRAINRUN = os.path.join('tools', 'brain', 'brainrun.py')


class Refused(Exception):
    pass


class Git:
    """The lead's checkout: only its objects, what a fetch of main moves, refs/kf-batch/ and the copy's own worktree are written."""

    def __init__(self, repo):
        self.repo = repo

    def run(self, *args, codes=(0,), env=None):
        r = subprocess.run(['git', '-C', self.repo, *args], capture_output=True, text=True, timeout=300, env=env)
        if r.returncode not in codes:
            raise prwatch.GitError(f"git {args[0]}: {(r.stderr or r.stdout).strip() or r.returncode}")
        return r

    def out(self, *args, **kw):
        return self.run(*args, **kw).stdout.strip()

    def fetch(self, shas):
        """GitHub's main now, with the commits `shas` fetched too."""
        self.run('fetch', '-q', '--no-tags', 'origin', 'refs/heads/main', *shas)
        return self.out('rev-parse', 'FETCH_HEAD')

    def holds(self, commit, sha):
        return self.run('merge-base', '--is-ancestor', sha, commit, codes=(0, 1)).returncode == 0

    def commits(self, sha, *without):
        return set(self.out('rev-list', sha, '--not', *without).split())

    def merge(self, copy, sha, at):
        """A commit on no branch that merges `sha` into `copy`; None when they clash."""
        r = self.run('merge-tree', '--write-tree', copy, sha, codes=(0, 1))
        if r.returncode:
            return None
        who = {f'GIT_{w}_{k}': v for w in ('AUTHOR', 'COMMITTER') for k, v in (('NAME', 'batchcheck'), ('EMAIL', 'batchcheck@localhost'), ('DATE', f'@{int(at)} +0000'))}
        return self.out('commit-tree', r.stdout.split()[0], '-p', copy, '-p', sha, '-m', 'Temporary copy for a quick check: never push or merge it (#667)',
                        env={**os.environ, **who})


def named(c):
    return f"{c['words']} (PR #{c['pr']})"


def newest(batches):
    """The batch asked about last, None when there is none."""
    return max(all_batches(batches), key=lambda b: b['asked'], default=None)


def all_batches(batches):
    names = sorted(os.listdir(batches)) if os.path.isdir(batches) else []
    return [batchgo.read(n[:-5], batches) for n in names if n.endswith('.json')]


def make_copy(git, ready, later, without, with_, at):
    """(the copy's commit, the changes in it, [(change, why it is left out)])."""
    every = ready + later
    main = git.fetch([c['sha'] for c in every])
    # a left-out change's own commits: not main's, nor those of a waiting change it is itself built on
    own = {w['pr']: git.commits(w['sha'], main, *[o['sha'] for o in every if o is not w and o['sha'] != w['sha'] and git.holds(w['sha'], o['sha'])])
           for w in every if w['pr'] in without}
    left, copy, merged = {c['pr']: c['not_yet'] for c in later}, main, []
    for c in ready:
        has = [pr for pr, commits in own.items() if pr != c['pr'] and commits & git.commits(c['sha'], main)]
        if c['pr'] in without:
            left[c['pr']] = 'left out of this check on purpose'
        elif c['draft'] and c['pr'] not in with_:
            left[c['pr']] = 'a draft, still being built'
        elif has:
            left[c['pr']] = f'it holds PR #{has[0]}, which is left out'
        elif not git.holds(copy, c['sha']):
            new = git.merge(copy, c['sha'], at)
            if new:
                copy = new
                merged.append(c)
                continue
            clash = [f"PR #{m['pr']}" for m in merged if not git.merge(m['sha'], c['sha'], at)]
            left[c['pr']] = ('it does not merge together with ' + (' and '.join(clash) or 'main and the others') if git.merge(main, c['sha'], at)
                             else 'it clashes with main')
    inside = [c for c in every if copy != main and git.holds(copy, c['sha'])]  # one built into another is in the copy too
    return copy, sorted(inside, key=lambda c: c['pr']), [(c, left[c['pr']]) for c in every if c not in inside]


def describe(change, say, run_gh):
    """The change with `words` (what it does, in plain words) and `titles`, the Drill-downs its tickets name."""
    pr = json.loads(run_gh(['pr', 'view', str(change['pr']), '--json', 'title,body,closingIssuesReferences']))
    words = say.get(change['pr']) or purpose(pr['body']) or pr['title']
    titles = []
    for n in sorted(set(apprepo.tickets_of(pr))):
        issue = json.loads(run_gh(['issue', 'view', str(n), '--json', 'title,body']))
        titles += [{'argv': shlex.split(d), 'words': f"{issue['title']} (#{n})"} for d in dict.fromkeys(DRILL.findall(issue['body'] or ''))]
    return dict(change, words=' '.join(words.split()).rstrip('.'), titles=titles)


def pairs(batch):
    return {(c['pr'], c['sha']) for c in batch['changes']}


def question(batch, left):
    """The question as the owner reads it in the chat."""
    n = len(batch['changes'])
    lines = [f"{n} change{'s wait' if n > 1 else ' waits'} for a quick check before going in:", *[f'- {named(c)}' for c in batch['changes']]]
    if batch['cause'] and batch['failed']:
        lines.append(f"{' and '.join(f'PR #{n}' for n in batch['failed'])} failed a quick check before. Why: {batch['cause']}")
    lines.append(f"May I stop your everyday KaijuFlow for about 80 seconds, to play 5 new titles with {'all of them together' if n > 1 else 'it'}?")
    if batch['titles']:
        lines.append('If that passes, it stops once more for each title a change fixes (about 45 seconds, or about 4 minutes for one that '
                     'has to be watched):')
        lines += [f"- {t['words']}" for t in batch['titles']]
    if left:
        lines += ['Waiting too, but not in this check:', *[f'- {named(c)}: {why}' for c, why in left]]
    return lines + ['A pass lets them in; a fail lets none in until we know why. No answer: they wait, and everything else still goes in.',
                    'Say `go` to start it.']


def ask(a, run_gh, git, runs_root, batches, clock):
    ready, later = prwatch.waiting(run_gh, runs_root, git.repo)
    unknown = [n for n in [*a.without, *a.with_, *a.say, *(n for n, _ in a.title)] if n not in [c['pr'] for c in ready + later]]
    if unknown:
        raise Refused(f'PR #{unknown[0]} is not waiting for a quick check ({TOOL} ask without it, or see prwatch.py --waiting).')
    at = clock()
    copy, inside, left = make_copy(git, ready, later, set(a.without), set(a.with_), at)
    inside = [describe(c, a.say, run_gh) for c in inside]
    left = [(describe(c, a.say, run_gh), why) for c, why in left]
    if not inside:
        print('\n'.join(['No change is ready for a quick check, so there is nothing to ask.', *[f'- {named(c)}: {why}' for c, why in left]]))
        return 0
    titles = []
    for c in inside:
        for t in c['titles'] + [{'argv': argv, 'words': f"{' '.join(argv[1::2])} (PR #{n})"} for n, argv in a.title if n == c['pr']]:
            same = next((x for x in titles if x['argv'] == t['argv']), None)
            if not same:
                titles.append(same := dict(t, fixes=[]))
            same['fixes'].append({'pr': c['pr'], 'sha': c['sha']})
    batch = {'id': copy[:7], 'commit': copy, 'asked': at, 'changes': inside, 'titles': titles, 'cause': a.cause, 'go': None, 'used': False}
    out = {(c['pr'], c['sha']) for c, _ in left}
    held = [b for b in all_batches(batches) if b.get('result') == 4 and pairs(b) & pairs(batch) and not pairs(b) & out]
    batch['failed'] = sorted({pr for b in held for pr, _ in pairs(b) & pairs(batch)})
    if held and not a.cause:
        raise Refused(f"{' and '.join(f'PR #{n}' for n in batch['failed'])} failed a quick check ({held[-1]['folder']}), and none goes in until the "
                      f'cause is known. Leave the suspect out ({TOOL} ask --without <PR>), or, when the cause is known, say it: --cause "<why>".')
    git.run('update-ref', REFS + copy, copy)
    batchgo.write(batch, batches)
    doing = 'may I stop your everyday KaijuFlow for about 80 seconds' + (' (and once more for each title a change fixes)' if titles else '') + \
        ', to check these waiting changes together: ' + '; '.join(named(c) for c in inside)
    print('\n'.join([f'Batch {batch["id"]}. Put this in the chat:', '', *question(batch, left), '', 'Beside it (add your own --ticket and --next):',
                     '  kf-ask ' + shlex.quote('May I stop KaijuFlow for a quick check?'),
                     '  ' + shlex.join(['kf-now', doing, '--waits-on', 'owner', '--how', 'Say `go` in the lead session.']),
                     'Only once the owner says go to this question:', f'  {TOOL} check {batch["id"]} --owner-said "<the owner\'s words>"']))
    return 0


def run_check(argv, cwd, env):
    """Runs a check, passing its lines on: (exit code, its folder or None). A stop signal (Ctrl-C, `timeout`) reaches the check
    by itself, which then ends its record and starts the everyday KaijuFlow again: this waits for that."""
    earlier = {s: signal.signal(s, lambda *_: None) for s in (signal.SIGINT, signal.SIGTERM)}  # not SIG_IGN: the check would inherit it
    try:
        folder = None
        with subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as p:
            for line in p.stdout:
                print(line, end='', flush=True)
                if line.startswith('Folder: '):
                    folder = line[len('Folder: '):].strip()
        return p.returncode, folder
    finally:
        for s, h in earlier.items():
            signal.signal(s, h)


def title_line(title, folder):
    """What a title's play that passed proves, and what is left to do."""
    marks = ((brainrun.br.read_json(os.path.join(folder, 'diagnosis.json')) or {}).get('drill') or {}).get('marks') or []
    if any(m.get('would') == 'reopened' or m.get('unwatched') for m in marks):
        return f"The title of a fix played, but that proves nothing (why: {folder}/report.md): {title['words']}"
    prs = ' and '.join(f"PR #{f['pr']}" for f in title['fixes'])
    return f"The title of a fix played, and is not played again: {title['words']}." + (
        f' Once {prs} is in main with no new commit, in a new worktree of main: python3 -I tools/brain/diagnosis.py record {folder}' if marks else '')


def check(a, run_gh, git, runs_root, batches, play, clock):
    batch = newest(batches)
    if not batch or batch['id'] != a.batch:
        raise Refused(f"Batch {a.batch} is not the newest question ({batch['id'] if batch else 'none was asked'}), and a go counts only for that one.")
    if batch['used']:
        raise Refused(f'The go for batch {a.batch} was used: ask again ({TOOL} ask), since the owner is asked before every stop.')
    if batchgo.ran_out(batch, clock()):
        raise Refused(f'The go for batch {a.batch} ran out, unused for over an hour. Nothing was stopped; ask again ({TOOL} ask).')
    if not batch.get('said_at'):
        batch = dict(batch, said=a.owner_said, said_at=clock())
        batchgo.write(batch, batches)
    ready, later = prwatch.waiting(run_gh, runs_root, git.repo)
    now = {c['pr']: c['sha'] for c in ready + later}
    changed = [c for c in batch['changes'] if now.get(c['pr']) != c['sha']]
    if changed:
        raise Refused('The batch changed since the question, so the go no longer counts: ' + ', '.join(
            f"PR #{c['pr']} {'got a new push' if c['pr'] in now else 'no longer waits'}" for c in changed) + f'. Nothing was stopped; ask again ({TOOL} ask).')
    where = os.path.join(os.path.dirname(git.repo), f"KF-wt-batch-{batch['id']}")
    # with one repo the batch's own tools play it; with two (apprepo.py), the workshop's do
    script, agents = (os.path.join(apprepo.WORKSHOP, BRAINRUN), apprepo.WORKSHOP) if len(apprepo.REPOS) > 1 else (BRAINRUN, git.repo)
    env = {**os.environ, 'KF_APP': where, brainrun.AGENT_DIR: agents}

    def run(*args):
        return play([sys.executable, '-I', script, *args, '--rebuild-image', brainrun.EVERYDAY_FLAG], where, env)

    def save(**more):
        batchgo.write({**batchgo.read(batch['commit'], batches), **more}, batches)
    git.run('worktree', 'add', '-q', '--detach', where, batch['commit'])
    modules, failed, good = os.path.join(where, 'node_modules'), [], []
    try:
        if os.path.isdir(os.path.join(git.repo, 'node_modules')):  # Diagnosis runs KaijuFlow's own code (kaijuflow_code.py)
            os.symlink(os.path.join(git.repo, 'node_modules'), modules)
        save(said=a.owner_said, go={'said': a.owner_said, 'at': kf_state.iso(clock()), 'stops': 1 + len(batch['titles'])})
        code, folder = run('check', '--quick')
        if folder:
            save(used=True, result=code, folder=folder)
        if code == 0:
            for t in batch['titles']:
                if failed and failed[-1][1] != 4:  # stopped, a limit, a refusal: the everyday KaijuFlow is not stopped again
                    failed.append((t, failed[-1][1], 'it was not played'))
                    continue
                got, its = run('drill', *t['argv'])
                (failed if got else good).append((t, got, its))
    finally:
        save(go=None)
        if os.path.islink(modules):
            os.remove(modules)
        git.run('worktree', 'remove', '--force', where)
    print()
    if code == 0:
        unfixed = [c for c in batch['changes'] if needscheck.failed_title(c['sha'], runs_root, git.repo)]
        cleared = [c for c in batch['changes'] if c not in unfixed and needscheck.covered(c['sha'], runs_root, git.repo)]
        waits = [c for c in batch['changes'] if c not in cleared + unfixed]
        if cleared:
            print('Passed. These can go in now, once prwatch.py says GREEN:', *[f'- {named(c)}' for c in cleared], sep='\n')
        if waits:
            print('These still wait, since the check showed nothing of them:', *[f'- {named(c)}' for c in waits], sep='\n')
        if unfixed:
            print('These still wait, until the title they fix passes or they change:', *[f'- {named(c)}' for c in unfixed], sep='\n')
        for t, _, its in good:
            print(title_line(t, its))
        for t, _, its in failed:
            print(f"The title of a fix did not pass, so it proves nothing: {t['words']}, {t['argv'][1]}. Look at it before that change goes in: {its or 'the lines above'}")
        return failed[0][1] if failed else 0
    if code == 4:
        print(f'Failed: none of these changes can go in until the cause is known ({folder}/report.md).')
        if len(batch['changes']) > 1:
            print('To check the others without the suspect, ask the owner again with the one line that leaves it out:')
            print(*[f"  {TOOL} ask --without {c['pr']}    # {c['words']}" for c in batch['changes']], sep='\n')
    else:
        again = batchgo.read(batch['commit'], batches)['used']
        print('No verdict: every change still waits. ' + (f'The go is used, so ask again: {TOOL} ask' if again else
              'Nothing was stopped, so the same go still counts for an hour after its first try: fix what the lines above say and run this command again.'))
    return code


def parse(argv):
    ap = argparse.ArgumentParser(prog='batchcheck.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    q = sub.add_parser('ask', help='the question for the owner, about every change that waits')
    q.add_argument('--without', type=int, action='append', default=[], metavar='PR', help='leave this change out (the suspect after a fail)')
    q.add_argument('--with', dest='with_', type=int, action='append', default=[], metavar='PR', help='take this draft in')
    q.add_argument('--say', action='append', default=[], metavar='PR=WORDS', help='what a change does, in plainer words than its PR')
    q.add_argument('--title', action='append', default=[], metavar='PR=tt123[:S01E02]', help='a title that change fixes, when its ticket names no drill-down')
    q.add_argument('--cause', help='why changes of this batch failed a quick check before, once it is known')
    c = sub.add_parser('check', help="on the owner's go: play the batch")
    c.add_argument('batch', help='the batch the owner said go to')
    c.add_argument('--owner-said', required=True, help="the owner's own words")
    a = ap.parse_args(argv)
    if a.cmd == 'check':
        if not a.owner_said.strip():
            ap.error("--owner-said needs the owner's words: without a go nothing is stopped")
        return a
    try:
        a.say = {int(n): w for n, w in (s.split('=', 1) for s in a.say)}
        a.title = [(int(m[1]), ['--title', m[2], *(['--episode', m[3]] if m[3] else [])]) for m in map(TITLE.fullmatch, a.title)]
    except (ValueError, TypeError):
        ap.error('--say takes PR=WORDS, and --title a PR and an IMDb id: 12=tt123 or 12=tt123:S01E02')
    return a


def main(argv, run_gh=prwatch.gh, repo=needscheck.REPO, runs_root=needscheck.RUNS, batches=batchgo.BATCHES, play=run_check, clock=time.time):
    a = parse(argv)
    try:
        if a.cmd == 'ask':
            return ask(a, run_gh, Git(repo), runs_root, batches, clock)
        return check(a, run_gh, Git(repo), runs_root, batches, play, clock)
    except Refused as e:
        print(e)
        return 1
    except (prwatch.GhError, prwatch.GitError, subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError) as e:
        print(f'Could not finish: {type(e).__name__}: {e}')
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

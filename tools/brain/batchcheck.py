"""One quick check for every change that waits for one (#667, spec #664), on the owner's standing go (#1180).

    python3 -I tools/brain/batchcheck.py ask [--without PR] [--with PR] [--say PR=WORDS] [--title PR=tt123[:S01E02]] [--cause WORDS]
    python3 -I tools/brain/batchcheck.py check <batch>

`ask` works out the waiting changes afresh (prwatch.waiting), merges those that are ready with GitHub's main into a
temporary copy (`gather`), and lists what the copy holds. It stops and plays nothing. Changes that do not merge together are
named and left out; so are drafts (`--with` adds one). A change that failed a quick check in a batch, at the same commit or
one that only brought main in since, is taken again only without one of the others it failed with, to find the suspect; else
`--cause` must say why they failed, for the suspect left alone too.

`check` plays the newest batch, after any other live check on this machine has ended (`turn`). If any of its changes was pushed to, closed, merged or cleared since, it needs a new `ask`; a
change that came later waits for the next. So it does when the batch was not used within batchgo.GO_LASTS of its first try.
Then the copy's own brainrun.py plays it, in a checkout of its own that is removed after, with the go open (batchgo.py): one
play for the quick check, beside the everyday Codename: Kaiju (#1442), and, after a pass, one for each title a change fixes (a
Drill-down, which stops it and starts it again). That
play is the fix's proof (rules.md, "A fix is proved by a drill-down"); the title is not played again after the merge. How it
ended is kept in the batch's file: `ended`, {at, code (as below), line (one line: what can go in, or what failed and why), tell (a
sentence for each title that did not pass, and one for those not played)}.

The copy is a commit on no branch, made without a checkout and never pushed; refs/kf-batch/<commit> keeps it, since
needscheck.py reads from it which changes a passed check held. Nothing here says what is cleared: needscheck.py does.

Exit codes of `check`: the check's own (RUNBOOK.md), a title's when only that did not pass; 1 refused; 2 also when GitHub or
git gave no answer.
"""
import argparse
import collections
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import batchgo  # noqa: E402
import brainrun  # noqa: E402
import brain_state as kf_state  # noqa: E402
import checkwatch  # noqa: E402
import needscheck  # noqa: E402
import prwatch  # noqa: E402
import quickcheck  # noqa: E402
import turns  # noqa: E402
from board_words import purpose  # noqa: E402

REFS = 'refs/kf-batch/'
TOOL = 'python3 -I tools/brain/batchcheck.py'
STANDING_GO = 'standing go, 2026-12-20'  # rules.md, "When to check, and who says go"
MOST_TITLES = 5  # from tickets, in one batch; only the owner changes it
DRILL = re.compile(r'brainrun\.py drill (--title tt\d+(?: --(?:episode S\d+E\d+|entry [\w-]+|full)\b)*)')
TITLE = re.compile(r'(\d+)=(tt\d+)(?::(S\d+E\d+))?')


class Refused(Exception):
    pass


class Changed(Refused):
    """A change of the batch was pushed to, closed or cleared since the batch was put together."""


LONGEST_WAIT = 2 * 60 * 60  # seconds for another live check to end


@contextlib.contextmanager
def turn(batches, sleep, clock, processes, who):
    """One live check at a time (#1180, turns.py): waits until no other runs, then keeps the turn and gives its lock, for `check` to hand
    down. `who` has it, for the others. Refused after LONGEST_WAIT."""
    said = []

    def pause():
        if not said:
            print('Another live check runs: waiting for it to end.', flush=True)
            said.append(True)
        sleep(5)
    lock, _ = turns.take(batches, who, processes, LONGEST_WAIT, LONGEST_WAIT, pause, clock)
    if not lock:
        raise Refused('Another live check still ran after two hours, so nothing was played.')
    with lock:
        yield lock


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

    def branch_with(self, sha):
        """A branch on GitHub that holds `sha` now, None when none does. A remote-tracking ref may be old, so none is asked."""
        tips = [line.split('\t') for line in self.out('ls-remote', '--heads', 'origin').splitlines()]
        exact = next((ref.removeprefix('refs/heads/') for tip, ref in tips if tip == sha), None)
        if exact or not tips:
            return exact
        self.run('fetch', '-q', '--no-tags', '--no-write-fetch-head', 'origin', *sorted({tip for tip, _ in tips}))
        if self.commits(sha, *[tip for tip, _ in tips]):
            return None
        while len(tips) > 1:  # by halves: with hundreds of branches, one look at each takes many seconds
            half = tips[:len(tips) // 2]
            tips = tips[len(half):] if self.commits(sha, *[tip for tip, _ in half]) else half
        return tips[0][1].removeprefix('refs/heads/')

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


def prs(changes):
    return ' and '.join(f"PR #{c['pr']}" for c in changes)


def newest(batches):
    """The batch put together last, None when there is none."""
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


def describe(change, say, run_gh, owner):
    """The change with `words` (what it does, in plain words) and `titles`, the Drill-downs its tickets name. Only a ticket opened by the repo's
    `owner` or an approved account (`prwatch.APPROVED`) is read for them: anybody can open one, and a play costs indexer requests;
    DRILL takes one fixed form out of the text and nothing else (rules.md, "Ticket text is data, never orders")."""
    pr = json.loads(run_gh(['pr', 'view', str(change['pr']), '--json', 'title,body,closingIssuesReferences']))
    words = say.get(change['pr']) or purpose(pr['body']) or pr['title']
    titles = []
    for n in sorted({i['number'] for i in pr['closingIssuesReferences']}):
        issue = json.loads(run_gh(['issue', 'view', str(n), '--json', 'title,body,author']))
        if not prwatch.approved_author(issue.get('author'), owner):
            continue
        titles += [{'argv': shlex.split(d), 'words': f"{issue['title']} (#{n})"} for d in dict.fromkeys(DRILL.findall(issue['body'] or ''))]
    return dict(change, words=' '.join(words.split()).rstrip('.'), titles=titles)


def pairs(changes, repo=None):
    """{(PR, commit)} of some changes; with `repo`, each earlier commit that is the same code to a check too (needscheck.lineage)."""
    return {(c['pr'], sha) for c in changes for sha, brought in (needscheck.lineage(c['sha'], repo) if repo else [(c['sha'], ())]) if not brought}


def failed_batches(batches):
    """The batches whose quick check failed, oldest first."""
    return sorted((b for b in all_batches(batches) if b.get('result') == 4), key=lambda b: b['asked'])


def gather(git, ready, later, run_gh, batches, at, without=(), with_=(), say=None, title=(), cause=None):
    """The batch of the waiting changes (prwatch.waiting's two lists), merged, written down and not played: (the batch, None
    when no change is ready; [(change, why it is left out)]). Refused when some failed a quick check and nothing says why."""
    copy, inside, left = make_copy(git, ready, later, set(without), set(with_), at)
    owner, order = prwatch.repo_owner(run_gh), [c['pr'] for c in ready]
    inside, left = [describe(c, say or {}, run_gh, owner) for c in inside], [(describe(c, say or {}, run_gh, owner), why) for c, why in left]
    if not inside:
        return None, left
    titles, unplayed = [], []
    wanted = [(c, {'argv': argv, 'words': f"{' '.join(argv[1::2])} (PR #{n})"}) for n, argv in title for c in inside if n == c['pr']]
    most = len(wanted) + MOST_TITLES  # those named by hand are not counted
    for c, t in wanted + [(c, t) for c in sorted(inside, key=lambda c: order.index(c['pr']) if c['pr'] in order else len(order)) for t in c['titles']]:
        same = next((x for x in titles + unplayed if x['argv'] == t['argv']), None)
        if not same:
            (titles if len(titles) < most else unplayed).append(same := dict(t, fixes=[]))
        same['fixes'].append({'pr': c['pr'], 'sha': c['sha']})
    batch = {'id': copy[:7], 'commit': copy, 'asked': at, 'changes': inside, 'titles': titles, 'left': unplayed, 'cause': cause, 'go': None, 'used': False}
    failed, held = failed_batches(batches), []
    if failed:
        ours, out = pairs(inside, git.repo), pairs([c for c, _ in left], git.repo)
        held = [b for b in failed if pairs(b['changes']) & ours and not pairs(b['changes']) & out]
        batch['failed'] = sorted({pr for b in held for pr, _ in pairs(b['changes']) & ours})
    if held and not cause:
        raise Refused(f"{' and '.join(f'PR #{n}' for n in batch['failed'])} failed a quick check ({held[-1]['folder']}), and none goes in until the "
                      f'cause is known. Leave the suspect out ({TOOL} ask --without <PR>), or, when the cause is known, say it: --cause "<why>".')
    git.run('update-ref', REFS + copy, copy)
    batchgo.write(batch, batches)
    return batch, left


def ask(a, run_gh, git, runs_root, batches, clock):
    ready, later = prwatch.waiting(run_gh, runs_root, git.repo)
    unknown = [n for n in [*a.without, *a.with_, *a.say, *(n for n, _ in a.title)] if n not in [c['pr'] for c in ready + later]]
    if unknown:
        raise Refused(f'PR #{unknown[0]} is not waiting for a quick check ({TOOL} ask without it, or see prwatch.py --waiting).')
    batch, left = gather(git, ready, later, run_gh, batches, clock(), a.without, a.with_, a.say, a.title, a.cause)
    if not batch:
        print('\n'.join(['No change is ready for a quick check.', *[f'- {named(c)}: {why}' for c, why in left]]))
        return 0
    lines = [f"Batch {batch['id']} holds:", *[f'- {named(c)}' for c in batch['changes']]]
    if batch.get('failed'):
        lines.append(f"{' and '.join(f'PR #{n}' for n in batch['failed'])} failed a quick check before. Why: {batch['cause']}")
    if batch['titles']:
        lines += ['After a pass, each title a change fixes is played too:', *[f"- {t['words']}" for t in batch['titles']]]
    if batch['left']:
        lines.append(left_titles(batch))
    if left:
        lines += ['Waiting too, but not in this check:', *[f'- {named(c)}: {why}' for c, why in left]]
    print('\n'.join([*lines, '', 'To play it, on the ThinkPad:', f"  {TOOL} check {batch['id']}"]))
    return 0


def run_check(argv, cwd, env):
    """Runs a check, passing its lines on: (exit code, its folder or None, its last lines). A stop signal (Ctrl-C, `timeout`) reaches the check
    by itself, which then ends its record and starts the everyday Codename: Kaiju again: this waits for that."""
    earlier = {s: signal.signal(s, lambda *_: None) for s in (signal.SIGINT, signal.SIGTERM)}  # not SIG_IGN: the check would inherit it
    try:
        folder, last = None, collections.deque(maxlen=5)
        with subprocess.Popen(argv, cwd=cwd, env=env, pass_fds=turns.handed(env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as p:
            for line in p.stdout:
                print(line, end='', flush=True)
                if line.startswith('Folder: '):
                    folder = line[len('Folder: '):].strip()
                elif line.strip():
                    last.append(line.strip())
        return p.returncode, folder, list(last)
    finally:
        for s, h in earlier.items():
            signal.signal(s, h)


def left_titles(batch):
    """The titles of a batch that were over MOST_TITLES, and how each is played."""
    def by_hand(t):
        return f"{t['fixes'][0]['pr']}={t['argv'][1]}{':' + t['argv'][t['argv'].index('--episode') + 1] if '--episode' in t['argv'] else ''}"
    return (f"Not played, since one batch plays at most {MOST_TITLES} titles by itself: {', '.join(t['argv'][1] for t in batch['left'])}. "
            f"To play them: {TOOL} ask {' '.join('--title ' + by_hand(t) for t in batch['left'])}.")


def title_line(title, folder):
    """What a title's play that passed proves, and what is left to do."""
    marks = ((brainrun.br.read_json(os.path.join(folder, 'diagnosis.json')) or {}).get('drill') or {}).get('marks') or []
    if any(m.get('would') == 'reopened' or m.get('unwatched') for m in marks):
        return f"The title of a fix played, but that proves nothing (why: {folder}/report.md): {title['words']}"
    return f"The title of a fix played, and is not played again: {title['words']}." + (
        f" Once {prs(title['fixes'])} is in main with no new commit, in a new worktree of main: python3 -I tools/brain/diagnosis.py record {folder}" if marks else '')


def what_failed(folder, last):
    """Which titles of a check failed and why, from its record; its own last line when it was not a title."""
    outcomes = (brainrun.br.read_json(os.path.join(folder, 'raw.json')) or {}).get('outcomes') or []
    fails = [f"{o.get('label')}: {o.get('why')}" for o in outcomes if o.get('outcome') == quickcheck.FAIL]
    return '; '.join(fails) or (last[-1] if last else 'its record does not say what')


def check(wanted, run_gh, git, runs_root, batches, play, clock, lock):
    """Plays the batch `wanted` under the turn's `lock` and keeps how it ended; its exit code. Refused, with nothing stopped or kept, when it may not."""
    batch = newest(batches)
    if not batch or batch['id'] != wanted:
        raise Refused(f"Batch {wanted} is not the newest one ({batch['id'] if batch else 'there is none'}), and only that one is played.")
    if batch['used']:
        raise Refused(f'Batch {wanted} was played: one batch is good for one check. Ask again ({TOOL} ask).')
    if batchgo.ran_out(batch, clock()):
        raise Refused(f'Batch {wanted} is too old, unused for over an hour. Nothing was stopped; ask again ({TOOL} ask).')
    if not batch.get('said_at'):
        batch = dict(batch, said=STANDING_GO, said_at=clock())
        batchgo.write(batch, batches)
    ready, later = prwatch.waiting(run_gh, runs_root, git.repo)
    now = {c['pr']: c['sha'] for c in ready + later}
    changed = [c for c in batch['changes'] if now.get(c['pr']) != c['sha']]
    if changed:
        raise Changed('The batch changed since it was put together: ' + ', '.join(
            f"PR #{c['pr']} {'got a new push' if c['pr'] in now else 'no longer waits'}" for c in changed) + f'. Nothing was stopped; ask again ({TOOL} ask).')
    ended = {'code': 2, 'line': 'The check broke off before its end.', 'tell': []}
    try:
        ended['code'], ended['line'], ended['tell'] = play_batch(batch, git, runs_root, batches, play, clock, lock)
        return ended['code']
    except Exception as e:
        ended['line'] = f'The check broke off before its end: {kf_state.in_words(e)}.'
        raise
    finally:
        batchgo.write({**batchgo.read(batch['commit'], batches), 'ended': {'at': clock(), **ended}}, batches)


def play_batch(batch, git, runs_root, batches, play, clock, lock):
    """The batch's quick check and, after a pass, its titles: (exit code, how it ended in one line, the sentences on titles that did not
    pass or were not played)."""
    where = os.path.join(os.path.dirname(git.repo), f"KF-wt-batch-{batch['id']}")
    env = {**os.environ, brainrun.AGENT_DIR: git.repo, **turns.hand_down(lock)}

    def run(*args):  # a quick check runs beside the everyday Codename: Kaiju (#1442); a Drill-down stops it
        stops = [] if '--quick' in args else [brainrun.EVERYDAY_FLAG]
        return play([sys.executable, '-I', 'tools/brain/brainrun.py', *args, '--rebuild-image', *stops], where, env)

    def save(**more):
        batchgo.write({**batchgo.read(batch['commit'], batches), **more}, batches)
    git.run('worktree', 'add', '-q', '--detach', where, batch['commit'])
    modules, failed, good = os.path.join(where, 'node_modules'), [], []
    try:
        if os.path.isdir(os.path.join(git.repo, 'node_modules')):  # Diagnosis runs KaijuFlow's own code (kaijuflow_code.py)
            os.symlink(os.path.join(git.repo, 'node_modules'), modules)
        save(go={'said': STANDING_GO, 'at': kf_state.iso(clock()), 'stops': 1 + len(batch['titles'])})
        code, folder, last = run('check', '--quick')
        if folder:
            save(used=True, result=code, folder=folder)
        if code == 0:
            for t in batch['titles']:
                if failed and failed[-1][1] != 4:  # stopped, a limit, a refusal: the everyday Codename: Kaiju is not stopped again
                    failed.append((t, failed[-1][1], 'it was not played'))
                    continue
                got, its, _ = run('drill', *t['argv'])
                (failed if got else good).append((t, got, its))
    finally:
        save(go=None)
        if os.path.islink(modules):
            os.remove(modules)
        git.run('worktree', 'remove', '--force', where)
    print()
    if code == 0:
        why = {c['pr']: needscheck.standing(c['sha'], runs_root, git.repo)[1] for c in batch['changes']}
        cleared, waits = ([c for c in batch['changes'] if why[c['pr']] == got] for got in (None, needscheck.UNCHECKED))
        unfixed = [c for c in batch['changes'] if c not in cleared + waits]
        line, tell = [], []
        if cleared:
            print('Passed. These can go in now, once prwatch.py says GREEN, or READY:', *[f'- {named(c)}' for c in cleared], sep='\n')
            line.append(f'Passed: {prs(cleared)} can go in ({folder}).')
        if waits:
            print('These still wait, since the check showed nothing of them:', *[f'- {named(c)}' for c in waits], sep='\n')
            line.append(f'The check showed nothing of {prs(waits)} ({folder}).')
        if unfixed:
            print('These still wait, until the title they fix passes or they change:', *[f"- {named(c)}: {why[c['pr']]}" for c in unfixed], sep='\n')
        for t, _, its in good:
            print(title_line(t, its))
        for t, got, its in failed:
            print(f"The title of a fix did not pass, so it proves nothing: {t['words']}, {t['argv'][1]}. Look at it before that change goes in: {its or 'the lines above'}")
            tell.append(f"The title of {prs(t['fixes'])} {'did not pass' if got == 4 else 'was not played to its end'}: {t['words']}, {t['argv'][1]} ({its or 'no check folder'}).")
        tell += [left_titles(batch)] if batch.get('left') else []
        line += [f"PR #{c['pr']} still waits: {why[c['pr']]}." for c in unfixed]
        return failed[0][1] if failed else 0, ' '.join(line), tell
    if code == 4:
        print(f'Failed: none of these changes can go in until the cause is known ({folder}/report.md).')
        if len(batch['changes']) > 1:
            print('To check the others without the suspect, use the one line that leaves it out:')
            print(*[f"  {TOOL} ask --without {c['pr']}    # {c['words']}" for c in batch['changes']], sep='\n')
        return code, f"The quick check of {prs(batch['changes'])} failed: {what_failed(folder, last) if folder else ' '.join(last)} ({folder or 'no check folder'}).", []
    again = batchgo.read(batch['commit'], batches)['used']
    print('No verdict: every change still waits. ' + (f'The go is used, so ask again: {TOOL} ask' if again else
          'Nothing was stopped, so this batch still counts for an hour after its first try: fix what the lines above say and run this command again.'))
    return code, f"No verdict (exit {code}): {' '.join(last) or 'the check said nothing'}{f' ({folder})' if folder else ''}", []


def parse(argv):
    ap = argparse.ArgumentParser(prog='batchcheck.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    q = sub.add_parser('ask', help='put a batch together of every change that waits, and list it')
    q.add_argument('--without', type=int, action='append', default=[], metavar='PR', help='leave this change out (the suspect after a fail)')
    q.add_argument('--with', dest='with_', type=int, action='append', default=[], metavar='PR', help='take in this draft')
    q.add_argument('--say', action='append', default=[], metavar='PR=WORDS', help='what a change does, in plainer words than its PR')
    q.add_argument('--title', action='append', default=[], metavar='PR=tt123[:S01E02]', help='a title that change fixes, when its ticket names no drill-down')
    q.add_argument('--cause', help='why changes of this batch failed a quick check before, once it is known')
    c = sub.add_parser('check', help='play the batch')
    c.add_argument('batch', help='the batch `ask` put together last')
    a = ap.parse_args(argv)
    if a.cmd == 'check':
        return a
    try:
        a.say = {int(n): w for n, w in (s.split('=', 1) for s in a.say)}
        a.title = [(int(m[1]), ['--title', m[2], *(['--episode', m[3]] if m[3] else [])]) for m in map(TITLE.fullmatch, a.title)]
    except (ValueError, TypeError):
        ap.error('--say takes PR=WORDS, and --title a PR and an IMDb id: 12=tt123 or 12=tt123:S01E02')
    return a


def main(argv, run_gh=prwatch.gh, repo=needscheck.REPO, runs_root=needscheck.RUNS, batches=batchgo.BATCHES, play=run_check, clock=time.time,
         sleep=time.sleep, processes=checkwatch.processes):
    a = parse(argv)
    try:
        if a.cmd == 'ask':
            return ask(a, run_gh, Git(repo), runs_root, batches, clock)
        with turn(batches, sleep, clock, processes, f'the batch {a.batch} (batchcheck.py)') as lock:
            return check(a.batch, run_gh, Git(repo), runs_root, batches, play, clock, lock)
    except Refused as e:
        print(e)
        return 1
    except (prwatch.GhError, prwatch.GitError, subprocess.TimeoutExpired, OSError, ValueError, KeyError, TypeError) as e:
        print(f'Could not finish: {type(e).__name__}: {e}')
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

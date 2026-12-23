"""What prwatch.py does by itself once a pull request's tests are judged (#1180): brings it up to date with main, has its live check
played on the ThinkPad, and merges it. rules.md: "PRs merge one at a time, and some only by the owner's click".

It acts only on an open pull request to main, not a draft, from the owner or an approved account, in this very repo while that is public. One only
the owner's click merges is brought up to date and checked too, and then left to that click. RED, CONFLICT and any answer it does not know stop it. The order, each round afresh:

1. Behind main: `gh pr update-branch`, then the new commit is watched.
2. Needs a quick check: one is started on the ThinkPad (thinkpad.py, batchrun.py), at most one for a commit and MOST_CHECKS in all.
   Its record only says when to look again: needscheck.py alone says that the commit is cleared.
3. GREEN under the gate: one more look at the pull request, and it is merged, with `--match-head-commit` on the commit judged.
   Refused since something moved: round again.

With `--no-quick-check` (`quick_check` False, #1246: only when the owner waived the quick check) step 2 never comes: the verdicts never ask
for a quick check, and nothing is played on the ThinkPad. Steps 1 and 3, HELD, LOCK and `--match-head-commit` stay as they are; the
last line of a merge, and the reason of a HELD that a live check would have cleared, say that the quick check was skipped.

Two locks, never held together by one who waits: LOCK (this machine's watchers) is held from a fresh verdict to the merge, the
tests of an updated branch included, and is let go before a live check is asked for. The live check's own lock (turns.LIVE, on the
ThinkPad) is taken there by batchrun.py, which never asks for LOCK. Both end with the process that holds them.

The last line is for the owner, in plain words (`Landing.outcome`). It says "merged into main" only when GitHub shows it there at the
commit judged, "was not merged" only when GitHub shows it open or closed, and else that it is not known, and how to see. After each
of these, a merge too, it tells what batchrun.py's record wants told, that the everyday app is stopped or may be (`Landing.besides`),
and the live check's folder. Exit codes: 0 merged, already merged, or GREEN and left alone (the last line says
which); 5 also when its check did not clear it; 8 also when main moved at every round; 2 also when GitHub refused or gave no
answer, or it was merged somewhere else; 3 also when its turn never came; else prwatch.py's own.
"""
import contextlib
import json
import os
import subprocess

import batchgo
import brain_state as kf_state
import needscheck
import prwatch
import thinkpad
import turns

LOCK = 'landing.lock'  # in the batches' folder
GO_ON = {0: 'GREEN', 5: 'needs a check', 7: 'HELD', 8: 'BEHIND'}  # the verdicts that have a next step; every other one is a stop
STOPS = {1: ('a test failed', 'fix it and push'), 3: ('its tests did not end in time', 'look at them on GitHub, then start prwatch.py again'),
         4: ('it clashes with main', 'the owner is told, and nobody guesses past it'), 6: ('its test results cannot be read', 'the owner looks on GitHub')}
ROUNDS, MOST_CHECKS = 10, 3
LOOKS = 6  # at what GitHub shows, 5 seconds apart, after a merge and for the last line
LONGEST_TURN = 2 * 3600  # seconds to wait for another watcher
NEW_HEAD = 180  # for an updated branch to show its new commit
LOST, NEVER_REACHED = 30 * 60, 5 * 60  # without an answer from the ThinkPad: once a check was started, and before
ERRORS = (prwatch.GhError, prwatch.GitError, needscheck.Moved, subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError, AttributeError)


class Stop(Exception):
    """The end: (exit code, why it was not merged or '', what is next or '', the facts this comes from: None to ask GitHub for them)."""


def land(pr, seen, again, run_gh, sleep, clock, repo, runs_root=needscheck.RUNS, batches=batchgo.BATCHES, pad=thinkpad.ThinkPad, freshen=thinkpad.freshen,
         quick_check=True):
    """`seen`: prwatch.watch's verdict; `again()` takes a fresh one of the newest commit, judged with the same `quick_check`. Prints the
    last line; the exit code."""
    landing = Landing(pr, again, run_gh, sleep, clock, repo, runs_root, batches, pad, freshen, quick_check)
    try:
        landing.run(seen)
    except Stop as e:
        end = e.args
    except Exception as e:  # noqa: BLE001  # whatever it was, the owner gets a last line
        landing.say(f'for who repairs this: {type(e).__name__}: {e}')
        end = 2, f'no clear answer ({kf_state.in_words(e)})', f'start prwatch.py {pr} again', None
    code, line = landing.outcome(*end)
    line = ' '.join([line, *landing.besides()])
    if landing.folder and os.path.basename(landing.folder) not in line:
        line += f' Its live check: {landing.folder}'
    print(kf_state.ERROR_NAME.sub('an error', ' '.join(line.split())), flush=True)
    return code


def over(record):
    """Whether nothing of the live check that `record` tells of plays any more."""
    return record.get('state') in ('ended', 'died') and not record.get('plays')


class Landing:
    def __init__(self, pr, again, run_gh, sleep, clock, repo, runs_root, batches, pad, freshen, quick_check=True):
        self.runs_root, self.pr, self.again, self.run_gh, self.sleep, self.clock, self.repo = runs_root, pr, again, run_gh, sleep, clock, repo
        self.batches, self.pad, self.freshen, self.quick_check = batches, pad, freshen, quick_check
        self.rounds, self.checked = 0, {}  # {commit: how its check ended}
        self.folder = None  # the newest live check's, for the last line
        self.ready = None  # the newest commit whose tests passed
        self.job, self.record = None, None  # the live check asked for last and the newest answer about it; {}: asked for, no answer yet
        self.tell = []  # what the newest live check that is over wants told (batchrun.py)

    def say(self, words):
        print(f'PR #{self.pr}: {words}', flush=True)

    def stop(self, code, why, then, got=None):
        raise Stop(code, why.rstrip('.'), then, got)

    def outcome(self, code, why, then, got):
        """(exit code, the last line): whether it was merged is said only as GitHub shows it, in `got` or else now."""
        got = got or self.look()
        base, head, state = got.get('baseRefName'), (got.get('headRefOid') or '').lower(), got.get('state')
        if state == 'MERGED':
            right = base == 'main' and head == self.ready
            line = (f"PR #{self.pr} is merged into main, at {head[:7]}, the commit whose tests passed."
                    f"{'' if self.quick_check else f' Its quick check was skipped ({prwatch.NO_QUICK}).'}" if right
                    else f'PR #{self.pr} was merged into main at {head[:7]}, a commit this watcher did not find ready.' if base == 'main'
                    else f'PR #{self.pr} was merged into {base}, not main, at {head[:7]}.')
            return 0 if right and not why else code, line + (f' Before that: {why}.' if why else '') + (f' Next: {then}.' if then and not right else '')
        if state in ('OPEN', 'CLOSED'):
            return code, f'PR #{self.pr} was not merged: {why}. Next: {then}.'
        return code or 2, (f'It is not known whether PR #{self.pr} was merged: {why}. To see: gh pr view {self.pr} --json state,baseRefName,headRefOid. '
                           f'Next: {then}.')

    def besides(self):
        """The sentences the owner must be told whatever came of the pull request. The everyday app may be stopped from the moment a live
        check is asked for until a record shows that it is over and that the app runs again."""
        r = self.record
        if r is None or over(r) and (r.get('everyday_line') or not r.get('everyday')):
            return [*self.tell, *filter(None, [r and r.get('everyday_line')])]
        then = (f'run there, in the checkout that plays: python3 -I tools/brain/batchrun.py job {self.job}. It starts the app again if that check '
                'died and left it stopped, and says how the check stands.' if self.job
                else f'start prwatch.py {self.pr} again: that has the app started again if a check died and left it stopped.')
        return [*self.tell, f'The everyday Codename: Kaiju may be stopped on the ThinkPad. Once the ThinkPad answers, {then}']

    def look(self):
        """The pull request's facts, asked for up to LOOKS times; {} when GitHub gives none."""
        for n in range(LOOKS):
            if n:
                self.sleep(5)
            with contextlib.suppress(*ERRORS):
                return dict(self.facts())
        return {}

    def run(self, seen):
        self.go_on(seen)
        self.mine(seen[0])
        while True:
            with self.turn():
                sha = self.to_the_merge()
            self.live_check(sha)  # LOCK is let go first

    @contextlib.contextmanager
    def turn(self):
        path, began, said = os.path.join(self.batches, LOCK), self.clock(), False
        while not (lock := turns.grab(path, who=f'PR #{self.pr}')):
            if self.clock() - began >= LONGEST_TURN:
                self.stop(3, f'another watcher ({turns.holder(path)}) still had the turn after two hours', f'start prwatch.py {self.pr} again')
            if not said:
                self.say(f'waiting for its turn, since pull requests go in one at a time ({turns.holder(path)})')
                said = True
            self.sleep(5)
        with lock:
            yield

    def go_on(self, seen):
        """Stops at every verdict that has no next step."""
        code, sha, line = seen
        if code not in GO_ON or not sha:
            why, then = STOPS.get(code, ('there is no clear verdict', f'start prwatch.py {self.pr} again'))
            (self.trouble if code in (1, 4) else self.stop)(code or 2, f"{why} ({line.split(': ', 1)[-1]})", then)
        self.ready = sha

    def trouble(self, code, why, then):
        """A clash with main, a failed test or a failed live check. The one place that says whom it stops: only this pull request's own
        watcher, and the others go on (#1180)."""
        self.stop(code, why, then)

    def facts(self):
        return json.loads(self.run_gh(['pr', 'view', str(self.pr), '--json', 'state,isDraft,baseRefName,headRefOid,author,isCrossRepository']))

    def mine(self, code):
        """The pull request's facts now; stops, with the verdict's own `code`, when it is not one to act on."""
        hub = json.loads(self.run_gh(['repo', 'view', '--json', 'nameWithOwner,isPrivate']))
        origin = subprocess.run(['git', '-C', self.repo, 'remote', 'get-url', 'origin'], capture_output=True, text=True, timeout=30).stdout.strip()
        name = '/'.join(origin.removesuffix('/').removesuffix('.git').replace(':', '/').split('/')[-2:]).lower()
        owner = prwatch.repo_owner(self.run_gh)
        got = self.facts()  # the last thing asked, since a merge may follow
        if got['state'] == 'MERGED':
            self.stop(code, 'its live check is still owed' if code == 5 else '', '', got)
        if name != hub['nameWithOwner'].lower():
            self.stop(code, f"it is in {hub['nameWithOwner']}, and only {name}'s go in by themselves", 'merge it there by hand', got)
        if hub['isPrivate'] is not False:
            self.stop(code, 'the repo is private, so GitHub tests nothing there', 'the owner decides', got)
        if got['state'] != 'OPEN':
            self.stop(code, f"it is {got['state'].lower()}", 'open it again if it is still wanted', got)
        if not prwatch.is_owners(got, owner):
            self.stop(7, 'it is not from the owner or an approved account, from a branch of this repo', 'leave it alone; the owner looks at it', got)
        if got['isDraft'] is not False:
            self.stop(code, 'it is a draft', f'gh pr ready {self.pr} once it is built and had its review, then start prwatch.py {self.pr} again', got)
        if got['baseRefName'] != 'main':
            self.stop(code, f"it goes into {got['baseRefName']}, not main", 'its lead merges it there', got)
        return got

    def to_the_merge(self):
        """Under LOCK, from a fresh verdict each round: merges it (Stop), or gives the commit that needs a live check first."""
        code = 8
        while self.rounds < ROUNDS:
            self.rounds += 1
            seen = self.again()
            self.go_on(seen)
            code, sha, _ = seen
            try:
                n, held = prwatch.behind(sha, self.run_gh), prwatch.owners_only(self.pr, sha, self.run_gh)
            except needscheck.Moved:
                continue  # pushed to since the verdict
            if self.mine(code)['headRefOid'].lower() != sha:  # right before any step
                continue
            if n:
                self.update(sha, n)
            elif code == 5:
                return sha
            elif held:
                self.stop(7, f'{held}. It is up to date with main, its tests passed, and {self.checked_how(sha)}', 'the owner clicks')
            elif code == 0:
                self.merge(sha)
            self.sleep(5)
        self.stop(code or 8, f'main or its branch moved at each of {ROUNDS} looks', f'start prwatch.py {self.pr} again when main is quiet')

    def checked_how(self, sha):
        files, whole = needscheck.changed_files(self.pr, sha, self.run_gh)
        if whole and not any(map(needscheck.counts, files)):
            return 'it needed no live check'
        if not self.quick_check:
            return f'its quick check was skipped ({prwatch.NO_QUICK})'
        folder, why = needscheck.standing(sha, self.runs_root, self.repo)
        return f'its live check passed ({folder})' if folder else f'a live check is still owed ({why})'

    def update(self, sha, n):
        self.say(f"main has {n} commit{'s' if n != 1 else ''} it does not hold: bringing it up to date")
        error, began = None, self.clock()
        try:
            self.run_gh(['pr', 'update-branch', str(self.pr)])
        except prwatch.GhError as e:
            error = e
        while self.facts()['headRefOid'].lower() == sha:
            if error or self.clock() - began >= NEW_HEAD:
                self.stop(2, f"its branch could not be brought up to date ({error or 'no new commit came'})", f'start prwatch.py {self.pr} again')
            self.sleep(5)

    def merge(self, sha):
        """Merges exactly `sha`. Returns when GitHub refused since main or the branch moved."""
        error, got = None, {}
        try:
            self.run_gh(['pr', 'merge', str(self.pr), '--merge', '--match-head-commit', sha])
        except prwatch.GhError as e:
            error = e
        for n in range(LOOKS):  # an answer that was lost says nothing of the merge itself
            if n:
                self.sleep(5)
            got = {}
            with contextlib.suppress(*ERRORS):
                got = self.facts()
                if got['state'] == 'MERGED':
                    self.stop(2, '', 'the owner is told where it went', got)
                if got['state'] == 'OPEN' and error and (got['headRefOid'].lower() != sha or prwatch.behind(sha, self.run_gh)):
                    self.say('something moved right before the merge, so nothing was merged: looking again')
                    return
        if error and got:
            self.stop(2, f'GitHub did not merge it ({error})', 'the owner is told what GitHub said', got)
        self.stop(2, f"GitHub was asked to merge it at {sha[:7]}, and does not show what came of it{f' ({error})' if error else ''}",
                  f'start prwatch.py {self.pr} again when GitHub answers', {'state': None})

    def live_check(self, sha):
        """Has `sha` checked on the ThinkPad and brings the result here. Returns when a fresh verdict is due."""
        again = f'start prwatch.py {self.pr} again'
        if sha in self.checked:
            self.stop(5, f'its live check ended, but nothing here shows that it cleared {sha[:7]} ({self.checked[sha]})', 'look at the check folder')
        if len(self.checked) >= MOST_CHECKS:
            self.stop(5, f'{MOST_CHECKS} live checks were played and it changed each time', again)
        earlier = self.job, self.record
        try:
            pad = self.pad()
            self.job, self.record = None, {}
            self.job = self.reach(lambda: pad.start(self.pr), NEVER_REACHED, 'no live check is known to have started')
            self.say(f'{sha[:7]} needs a live check: asked for on the ThinkPad ({self.job})')
            record = self.until_ended(pad)
        except thinkpad.NotStarted as e:
            self.job, self.record = earlier
            self.stop(5, f'its live check was not started ({e})', f'{again} once that is settled')
        except thinkpad.Trouble as e:
            self.stop(5, f'no result came of its live check ({e})', again)
        self.tell = record.get('tell') or []
        ended = record.get('ended') or {'code': None, 'line': 'its live check on the ThinkPad broke off with no result'}
        line = str(ended['line']).strip()
        if ended.get('folder'):  # the notes bring it to the same place on this machine
            self.folder = os.path.join(self.runs_root, os.path.basename(ended['folder']))
        missing = pad.fetch_copies(self.repo) or self.freshen()
        if ended['code'] == 4:
            self.trouble(5, line, 'find out why before it is checked again')
        if ended['code'] != 0:
            self.stop(5, line, {1: f'{again} once that is settled', 2: again, 130: again, None: again}.get(ended['code'], 'find out why before it is checked again'))
        if missing:
            self.stop(5, f'its live check ended ({line}), but the result did not reach this machine ({missing})', again)
        self.checked[sha] = line
        self.say(line)

    def until_ended(self, pad):
        now, since = None, 0
        while True:  # a run there ends by itself after 3 h
            self.record = record = self.reach(lambda: pad.job(self.job), LOST, 'the check may still play there')
            state, before = record.get('state'), now
            now = f'{state}, but its check still plays' if record.get('plays') else state
            if now != before:
                since = self.clock()
                self.say(f'the live check: {now}')
            if state not in ('waiting', 'running', 'ended', 'died'):
                raise thinkpad.Trouble(f'the ThinkPad says {state} of {self.job}')
            if state == 'ended' or over(record) and (not record.get('everyday') or self.clock() - since >= LOST):
                return record  # a run that died with the everyday app stopped: each look has it started again
            self.sleep(30)

    def reach(self, ask, longest, meanwhile):
        """What `ask` gives, asked again while the ThinkPad does not answer."""
        began, said = self.clock(), False
        while True:
            try:
                return ask()
            except thinkpad.NoAnswer as e:
                if self.clock() - began >= longest:
                    self.stop(5, f'the ThinkPad gave no answer for {longest // 60} minutes ({e}); {meanwhile}', f'start prwatch.py {self.pr} again')
                if not said:
                    self.say(f'the ThinkPad does not answer ({e}): asking again')
                    said = True
                self.sleep(30)

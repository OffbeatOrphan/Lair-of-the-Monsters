"""Tests for landing.py (#1180): what the watcher does by itself after its verdict, asked for through prwatch.main as the command is.
GitHub, the clock and the ThinkPad are stand-ins; the lock is real, in a throwaway folder. Nothing is merged or played.
    python3 -I -m unittest discover -s tools/brain -p 'test_landing.py'
"""
import contextlib
import functools
import io
import json
import os
import pickle
import shutil
import subprocess
import sys
import unittest
from unittest import mock

import landing
import needscheck
import prwatch
import test_needscheck
import thinkpad
import turns
from test_needscheck import FAILED, RUNNING


class Hub(test_needscheck.Hub):
    """GitHub that also updates a branch (`updated`: the new heads, in turn) and merges, only at the commit it is told. `did`: both, in
    order. `before_merge`: what happens right before a merge arrives. `calls`: all it was asked; `at`: {a call's number: what happens right
    before its answer}; `down`: how many of the next calls get no answer; `silent`: it takes a merge and goes on showing the PR open."""

    def __init__(self):
        super().__init__()
        self.behind, self.did, self.updated, self.before_merge, self.refuses, self.name = {}, [], [], None, None, 'Owner/Kaiju'
        self.calls, self.at, self.down, self.silent, self.asked = [], {}, 0, False, []

    def __call__(self, args):
        self.at.get(len(self.calls), lambda: None)()
        self.calls.append(args[:2])
        self.asked.append(list(args))
        if self.down:
            self.down -= 1
            raise prwatch.GhError('HTTP 502')
        if args[:2] == ['repo', 'view'] and 'nameWithOwner' in args[-1]:
            return json.dumps({'nameWithOwner': self.name, 'isPrivate': self.private})
        if args[0] == 'api' and '/compare/main...' in args[1]:
            return json.dumps({'behind_by': self.behind.get(args[1].rsplit('...', 1)[1], 0)})
        if args[:2] == ['pr', 'update-branch']:
            self.did.append('update')
            if not self.updated:
                raise prwatch.GhError('GitHub says no')
            self.prs[int(args[2])].update(headRefOid=self.updated.pop(0))
            return ''
        if args[:2] == ['pr', 'merge']:
            if self.before_merge:
                self.before_merge()
            pr, sha = self.prs[int(args[2])], args[args.index('--match-head-commit') + 1]
            assert '--merge' in args and not {'--auto', '--admin'} & set(args), args
            if self.refuses or pr['headRefOid'] != sha or self.behind.get(sha):
                raise prwatch.GhError(self.refuses or 'Head branch was modified')
            self.did.append(sha)
            pr['state'] = 'OPEN' if self.silent else 'MERGED'
            return ''
        return super().__call__(args)


class Pad:
    """The ThinkPad: `jobs` are the records it gives in turn (an exception is raised), the last one again and again."""

    def __init__(self, *jobs):
        self.jobs, self.started, self.start_error, self.copies, self.on_job = list(jobs), [], None, None, lambda: None

    def start(self, pr):
        if self.start_error:
            raise self.start_error
        self.started.append(pr)
        return f'j-{len(self.started)}'

    def job(self, job):
        self.on_job()
        got = self.jobs.pop(0) if len(self.jobs) > 1 else self.jobs[0]
        if isinstance(got, Exception):
            raise got
        return {'job': job, **got}

    def fetch_copies(self, repo):
        return self.copies


def ended(code=0, line='Passed: PR #1 can go in.', **more):
    return {'state': 'ended', 'ended': {'at': 1, 'code': code, 'line': line, 'folder': '/on/the/thinkpad/2026-12-20T000000Z-quick-check'}, **more}


class Case(test_needscheck.Case):
    def setUp(self):
        super().setUp()
        self.hub, self.pad, self.now = Hub(), Pad(ended()), 0.0
        self.batches = os.path.join(os.path.dirname(self.repo), 'batches')
        self.git('remote', 'add', 'origin', 'https://github.com/Owner/Kaiju.git')
        self.sha, self.freshened, self.on_sleep = self.branch('b1', 'docs/a.md'), [], lambda: None
        self.hub.pr(1, self.sha, 'docs/a.md')
        self.freshen = lambda: self.freshened.append(1)

    def playing(self):
        """PR #1 changes playing, so it needs a live check."""
        self.sha = self.branch('p1', 'src/play/1.ts')
        self.hub.pr(1, self.sha, 'src/play/1.ts')

    def land(self, *argv):
        out = io.StringIO()

        def sleep(s):
            self.now += s
            self.on_sleep()
        with contextlib.redirect_stdout(out):
            code = prwatch.main([str(a) for a in argv or (1,)], run_gh=self.hub, sleep=sleep, clock=lambda: self.now, run_git=lambda args: 'elsewhere',
                                runs_root=self.runs, repo=self.repo,
                                land=functools.partial(landing.land, batches=self.batches, pad=lambda: self.pad, freshen=lambda: self.freshen()))
        self.out = out.getvalue()
        return code, self.out.splitlines()[-1]

    def assert_nothing_done(self, code, *words):
        got, line = self.land()
        self.assertEqual((got, self.hub.did, self.pad.started), (code, [], []), self.out)
        self.assertIn('was not merged', line)
        for w in words:
            self.assertIn(w, line)


class MergeTest(Case):
    def test_green_is_merged_at_the_commit_judged(self):
        code, line = self.land()
        self.assertEqual((code, self.hub.did), (0, [self.sha]))
        self.assertEqual(line, f'PR #1 is merged into main, at {self.sha[:7]}, the commit whose tests passed.')

    def test_a_look_never_acts_and_neither_does_only_watching(self):
        for path, behind in (('docs/a.md', 0), ('docs/a.md', 2), ('src/play/1.ts', 0)):
            self.hub.pr(1, self.sha, path)
            self.hub.behind[self.sha], self.hub.updated = behind, ['b' * 40]
            for argv in ((1, '--now'), (1, '--watch'), ('--watch', 1, '--sha', self.sha), (1, '--watch', '--now'), ('--waiting',)):
                with self.subTest(argv, path=path, behind=behind):
                    self.land(*argv)
                    self.assertEqual((self.hub.did, self.pad.started), ([], []))

    def test_only_watching_waits_for_the_tests(self):
        self.hub.prs[1]['statusCheckRollup'] = RUNNING
        self.on_sleep = lambda: self.hub.prs[1].update(statusCheckRollup=test_needscheck.PASSED)
        self.assertEqual(self.land(1, '--watch'), (0, f'PR #1 GREEN at {self.sha[:7]}'))
        self.assertEqual(self.hub.did, [])

    def test_behind_says_what_the_watcher_does_and_names_a_command_only_to_who_just_looks(self):
        self.hub.behind[self.sha], self.hub.updated = 1, ['b' * 40]
        for argv in ((1, '--now'), (1, '--watch')):
            self.assertIn('python3 -I tools/brain/prwatch.py 1 brings it up to date', self.land(*argv)[1])
        self.land()
        line = next(x for x in self.out.splitlines() if 'BEHIND' in x)
        self.assertIn('this watcher brings it up to date', line)
        self.assertNotIn('prwatch.py', line)
        self.hub.prs[1].update(headRefOid=self.sha, state='OPEN', isDraft=True)
        self.land()
        self.assertIn('a draft is left as it is', next(x for x in self.out.splitlines() if 'BEHIND' in x))
        self.assertNotIn('update-branch', self.out)

    def test_behind_main_is_updated_and_only_the_new_commit_merged(self):
        self.hub.behind[self.sha], self.hub.updated = 2, ['b' * 40]
        self.assertEqual(self.land()[0], 0)
        self.assertEqual(self.hub.did, ['update', 'b' * 40])

    def test_an_updated_commit_whose_tests_fail_is_not_merged(self):
        self.hub.behind[self.sha], self.hub.updated = 1, ['b' * 40]
        self.on_sleep = lambda: self.hub.prs[1].update(statusCheckRollup=FAILED)
        self.assertEqual((self.land()[0], self.hub.did), (1, ['update']))

    def test_a_push_right_before_the_merge_is_judged_first(self):
        def push():
            self.hub.before_merge = None
            self.hub.prs[1].update(headRefOid='c' * 40, statusCheckRollup=RUNNING)
            self.on_sleep = lambda: self.hub.prs[1].update(statusCheckRollup=FAILED)
        self.hub.before_merge = push
        self.assertEqual((self.land()[0], self.hub.did), (1, []))

    def test_main_that_moves_at_every_round_ends_it(self):
        self.hub.updated = [f'{n:040x}' for n in range(1, 50)]
        self.hub.behind = {sha: 1 for sha in (self.sha, *self.hub.updated)}
        code, line = self.land()
        self.assertEqual((code, self.hub.did), (8, ['update'] * landing.ROUNDS))
        self.assertIn('moved at each of', line)

    def test_a_refusal_and_an_update_that_fails_say_githubs_words(self):
        self.hub.refuses = 'a review is needed'
        code, line = self.land()
        self.assertEqual((code, self.hub.did), (2, []))
        self.assertIn('a review is needed', line)
        self.hub.behind[self.sha] = 1
        self.assertIn('GitHub says no', self.land()[1])

    def test_a_merge_whose_answer_was_lost_is_known(self):
        def lost():
            self.hub.prs[1]['state'] = 'MERGED'
            raise prwatch.GhError('timed out')
        self.hub.before_merge = lost
        self.assertIn('is merged into main', self.land()[1])

    def test_the_last_look_comes_right_before_the_merge(self):
        """A draft again, another base, closed or a new push, at any moment up to and with the last look: nothing is merged."""
        self.land()
        merge = self.hub.calls.index(['pr', 'merge'])
        for more in ({'isDraft': True}, {'baseRefName': 'spec-1'}, {'state': 'CLOSED'}, {'headRefOid': 'c' * 40, 'statusCheckRollup': FAILED}):
            for n in range(merge):
                with self.subTest(more, before_call=n):
                    self.hub.pr(1, self.sha, 'docs/a.md')
                    self.hub.did, self.hub.calls, self.hub.at = [], [], {n: lambda: self.hub.prs[1].update(more)}
                    _, line = self.land()
                    self.assertEqual(self.hub.did, [], line)
                    self.assertIn('was not merged', line)

    def test_retargeted_at_the_very_merge_says_where_it_went(self):
        self.hub.before_merge = lambda: self.hub.prs[1].update(baseRefName='spec-1')
        code, line = self.land()
        self.assertEqual((code, self.hub.did), (2, [self.sha]))
        self.assertIn('PR #1 was merged into spec-1, not main', line)
        self.assertNotIn('merged into main', line)

    def test_merged_by_another_at_a_commit_not_judged_is_not_said_to_be_the_one_judged(self):
        def other():
            self.hub.prs[1].update(state='MERGED', headRefOid='c' * 40)
            raise prwatch.GhError('it is merged already')
        self.hub.before_merge = other
        code, line = self.land()
        self.assertEqual(code, 2)
        self.assertIn('was merged into main at ccccccc, a commit this watcher did not find ready', line)

    def test_what_github_does_not_show_after_the_merge_is_not_known(self):
        for down, refuses, silent, code in ((1, None, False, 0), (4, None, False, 0), (99, None, False, 2), (99, 'a review is needed', False, 2), (0, None, True, 2)):
            with self.subTest(down=down, refuses=refuses, silent=silent):
                self.hub.pr(1, self.sha, 'docs/a.md')
                self.hub.refuses, self.hub.silent, self.hub.down = refuses, silent, 0
                self.hub.before_merge = lambda: setattr(self.hub, 'down', down)
                got, line = self.land()
                self.assertEqual(got, code, line)
                self.assertNotIn('was not merged', line)
                if code:
                    self.assertIn('It is not known whether PR #1 was merged', line)
                    self.assertIn('gh pr view 1 --json state,baseRefName,headRefOid', line)
                    self.assertNotIn('merged into main', line)
                else:
                    self.assertIn('is merged into main', line)

    def test_whatever_ends_it_the_last_line_says_what_github_shows_then(self):
        self.hub.prs[1]['statusCheckRollup'] = FAILED
        judged = len(self.hub.calls)
        self.land()
        last = len(self.hub.calls) - judged - 1  # the look that the last line is made from
        for change, words, not_words in ((lambda: self.hub.prs[1].update(state='MERGED'), 'was merged into main at', 'was not merged'),
                                         (lambda: setattr(self.hub, 'down', 99), 'It is not known whether PR #1 was merged', 'was not merged')):
            self.hub.pr(1, self.sha, 'docs/a.md', statusCheckRollup=FAILED)
            self.hub.calls, self.hub.at = [], {last: change}
            code, line = self.land()
            self.assertEqual(code, 1)
            self.assertIn(words, line)
            self.assertIn('a test failed', line)
            self.assertNotIn(not_words, line)


class CommandTest(Case):
    """The command as an agent types it, as a process of its own: a copy of it in a throwaway repo, a home folder of its own, and a `gh`
    first on PATH that answers as Hub does and keeps what it did. `land` taken out of prwatch.py's last line fails it."""
    GH = """#!{python}
import pickle, sys
sys.path.insert(0, {here!r})
import prwatch, test_landing
with open({kept!r}, 'rb') as f:
    hub = pickle.load(f)
try:
    print(hub(sys.argv[1:]))
except prwatch.GhError as e:
    sys.exit(str(e))
finally:
    with open({kept!r}, 'wb') as f:
        pickle.dump(hub, f)
"""

    def setUp(self):
        super().setUp()
        here, self.top = os.path.dirname(os.path.abspath(__file__)), os.path.dirname(self.repo)
        self.kept, tools, programs = os.path.join(self.top, 'hub'), os.path.join(self.repo, 'tools', 'brain'), os.path.join(self.top, 'bin')
        shutil.copytree(here, tools, ignore=lambda folder, names: [n for n in names if not n.endswith('.py') or n.startswith('test_')])
        steps = os.path.join('tests', 'integration', 'parity')
        os.makedirs(os.path.join(self.repo, steps))
        shutil.copy(os.path.join(here, '..', '..', steps, 'steplines.py'), os.path.join(self.repo, steps))
        os.makedirs(programs)
        with open(os.path.join(programs, 'gh'), 'w') as f:
            f.write(self.GH.format(python=sys.executable, here=here, kept=self.kept))
        os.chmod(f.name, 0o755)
        self.command = [sys.executable, '-I', os.path.join(tools, 'prwatch.py'), '1', '--interval', '0.01']
        self.env = {**os.environ, 'HOME': self.top, 'PATH': programs + os.pathsep + os.environ['PATH']}

    def typed(self, *more):
        """(exit code, last line, what GitHub was made to do) of the command with `more`."""
        with open(self.kept, 'wb') as f:
            pickle.dump(self.hub, f)
        r = subprocess.run([*self.command, *more], capture_output=True, text=True, timeout=60, cwd=self.top, env=self.env)
        with open(self.kept, 'rb') as f:
            return r.returncode, (r.stdout.splitlines() or [r.stderr])[-1], pickle.load(f).did

    def test_it_merges_and_only_looking_or_watching_does_not(self):
        for more in (['--now'], ['--watch']):
            self.assertEqual(self.typed(*more), (0, f'PR #1 GREEN at {self.sha[:7]}', []))
        self.assertEqual(self.typed(), (0, f'PR #1 is merged into main, at {self.sha[:7]}, the commit whose tests passed.', [self.sha]))

    def test_no_quick_check_is_taken_as_typed(self):
        code, line, did = self.typed('--no-quick-check')
        self.assertEqual((code, did), (0, [self.sha]), line)
        self.assertEqual(line, f'PR #1 is merged into main, at {self.sha[:7]}, the commit whose tests passed. Its quick check was skipped (--no-quick-check).')

    def test_it_leaves_a_strangers_and_the_owners_click_alone(self):
        for more, files in (({'author': {'login': 'someone'}}, ['docs/a.md']), ({}, ['CLAUDE.md']),
                            ({'author': {'login': 'offbeatorphan-bot'}, 'isCrossRepository': True}, ['docs/a.md']),
                            ({'author': {'is_bot': True, 'login': 'offbeatorphan-bot'}}, ['docs/a.md']),
                            ({'author': {'login': 'offbeatorphan-bot'}}, ['CLAUDE.md'])):
            self.hub.pr(1, self.sha, *files, **more)
            for argv in ([], ['--watch'], ['--now']):
                with self.subTest(files, more=more, argv=argv):
                    code, line, did = self.typed(*argv)
                    self.assertEqual((code, did), (7, []), line)
                    self.assertIn('was not merged' if not argv else 'HELD', line)

    def test_agents_account_pr_is_updated_checked_and_merged_like_the_owners(self):
        new = self.branch('p1', 'src/play/1.ts')
        self.hub.pr(1, self.sha, 'src/play/1.ts', author={'login': 'offbeatorphan-bot'})
        self.hub.behind[self.sha], self.hub.updated = 2, [new]
        self.freshen = lambda: self.check(new) and None
        code, line = self.land()
        self.assertEqual((code, self.hub.did, self.pad.started), (0, ['update', new], [1]), line)
        self.assertIn('is merged into main', line)


class LeftAloneTest(Case):
    def test_what_it_never_acts_on(self):
        for more, codes, words in (({'isDraft': True}, (0, 8, 5, 5), 'it is a draft'), ({'baseRefName': 'spec-1'}, (0, 0, 5, 5), 'it goes into spec-1'),
                                   ({'author': {'login': 'someone'}}, (7,) * 4, 'the owner'), ({'isCrossRepository': True}, (7,) * 4, 'the owner'),
                                   ({'statusCheckRollup': FAILED}, (1,) * 4, 'a test failed (Small tests)'),
                                   ({'mergeable': 'CONFLICTING'}, (4,) * 4, 'clashes with main'), ({'state': 'CLOSED'}, (0, 0, 5, 5), 'it is closed')):
            for code, path, n in zip(codes, ('docs/a.md', 'docs/a.md', 'src/play/1.ts', 'src/play/1.ts'), (0, 3, 0, 3)):  # n commits behind main
                with self.subTest(more, path=path, behind=n):
                    self.hub.behind[self.sha] = n
                    self.hub.pr(1, self.sha, path, **more)
                    self.assert_nothing_done(code, words)

    def test_what_changes_while_it_waits_for_its_turn_stops_it_too(self):
        """After the first look: a draft again, another base, closed, or a file only the owner's click merges."""
        for path in ('docs/a.md', 'src/play/1.ts'):
            for more, words in (({'isDraft': True}, 'it is a draft'), ({'baseRefName': 'spec-1'}, 'it goes into spec-1'), ({'state': 'CLOSED'}, 'it is closed'),
                                ({'isCrossRepository': True}, 'not from the owner or an approved account'), ({'files': ('CLAUDE.md',)}, "only the owner's own click")):
                with self.subTest(more, path=path):
                    self.hub.pr(1, self.sha, path)
                    other = turns.grab(os.path.join(self.batches, landing.LOCK))

                    def change():
                        self.hub.prs[1].update(more)
                        other.close()
                    self.on_sleep = change
                    _, line = self.land()
                    self.assertEqual((self.hub.did, self.pad.started), ([], []), self.out)
                    self.assertIn(words, line)

    def test_a_draft_goes_in_once_it_is_built_and_reviewed(self):
        self.hub.prs[1]['isDraft'] = True
        self.assertIn('once it is built and had its review', self.land()[1])

    def test_one_the_owner_clicks_is_updated_and_checked_and_then_left_to_the_owner(self):
        for files, behind, check in ((('CLAUDE.md',), 0, 'it needed no live check'), (('CLAUDE.md',), 3, 'it needed no live check'),
                                     (('.github/workflows/a.yml', 'src/play/1.ts'), 0, 'its live check passed'), (('.claude/a', 'src/play/1.ts'), 3, 'its live check passed')):
            with self.subTest(files, behind=behind):
                self.setUp()
                new = self.branch('p1', 'src/play/1.ts')
                self.hub.pr(1, self.sha if behind else new, *files)
                self.hub.behind[self.sha], self.hub.updated = behind, [new]
                self.freshen = lambda: self.check(new) and None
                code, line = self.land()
                self.assertEqual((code, self.hub.did, len(self.pad.started)), (7, ['update'] * bool(behind), len(files) - 1), self.out)
                for words in ('was not merged', files[0], "only the owner's own click", 'up to date with main', check, 'Next: the owner clicks'):
                    self.assertIn(words, line)

    def test_one_the_owner_clicks_whose_check_did_not_pass_gives_no_click(self):
        self.hub.pr(1, self.sha, 'CLAUDE.md', 'src/play/1.ts')
        self.pad = Pad(ended(4, 'The quick check failed.'))
        code, line = self.land()
        self.assertEqual((code, self.hub.did), (5, []))
        self.assertNotIn('clicks', line)

    def test_another_or_a_private_repo_and_an_answer_nobody_knows(self):
        self.hub.name = 'Owner/Other'
        self.assert_nothing_done(0, 'Owner/Other')
        self.hub.name, self.hub.private = 'Owner/Kaiju', True
        self.assert_nothing_done(0, 'private')
        self.hub.private, self.hub.files_error = False, None
        self.hub.prs[1]['isDraft'] = None
        self.assert_nothing_done(0, 'draft')

    def test_one_already_merged_is_said(self):
        self.hub.prs[1]['state'] = 'MERGED'
        self.assertEqual(self.land(), (0, f'PR #1 is merged into main, at {self.sha[:7]}, the commit whose tests passed.'))
        self.hub.prs[1]['baseRefName'] = 'spec-1'
        self.assertEqual(self.land()[1], f'PR #1 was merged into spec-1, not main, at {self.sha[:7]}.')
        self.playing()
        self.hub.prs[1]['state'] = 'MERGED'  # by somebody who did not wait for its live check
        code, line = self.land()
        self.assertEqual((code, self.hub.did, self.pad.started), (5, [], []))
        self.assertIn('its live check is still owed', line)


class NoQuickCheckTest(Case):
    """`--no-quick-check`, for a run the owner waived the quick check of: it skips only the live check. The branch is still brought up to
    date, every required test must pass, HELD still waits for the owner, and merges still go one at a time at the commit judged."""
    FLAG = '--no-quick-check'

    def setUp(self):
        super().setUp()
        self.playing()  # it changes playing, so without the flag it needs a live check
        self.waived = mock.patch.object(needscheck, 'needs', side_effect=AssertionError('the quick check gate was asked'))
        self.waived.start()
        self.addCleanup(self.waived.stop)

    def test_without_the_flag_a_live_check_is_still_asked_for(self):
        self.waived.stop()
        self.pad = Pad(ended(4, 'The quick check failed.'))
        code, line = self.land()
        self.assertEqual((code, self.hub.did, self.pad.started), (5, [], [1]), self.out)
        self.assertNotIn('skipped', self.out)

    def test_green_is_merged_with_no_live_check_and_says_it_was_skipped(self):
        code, line = self.land(1, self.FLAG)
        self.assertEqual((code, self.hub.did, self.pad.started), (0, [self.sha], []), self.out)
        self.assertTrue(line.startswith(f'PR #1 is merged into main, at {self.sha[:7]}, the commit whose tests passed.'), line)
        self.assertIn('quick check was skipped (--no-quick-check)', line)

    def test_behind_main_is_still_updated_and_its_new_commit_must_pass(self):
        self.hub.behind[self.sha], self.hub.updated = 2, ['b' * 40]
        self.assertEqual((self.land(1, self.FLAG)[0], self.hub.did, self.pad.started), (0, ['update', 'b' * 40], []), self.out)
        self.hub.pr(1, self.sha, 'src/play/1.ts')
        self.hub.behind[self.sha], self.hub.updated, self.hub.did = 1, ['c' * 40], []
        self.on_sleep = lambda: self.hub.prs[1].update(statusCheckRollup=FAILED)
        self.assertEqual((self.land(1, self.FLAG)[0], self.hub.did, self.pad.started), (1, ['update'], []), self.out)

    def test_failed_or_running_tests_are_never_merged(self):
        self.hub.prs[1]['statusCheckRollup'] = FAILED
        code, line = self.land(1, self.FLAG)
        self.assertEqual((code, self.hub.did, self.pad.started), (1, [], []), self.out)
        self.assertNotIn('skipped', line)  # it stopped before any quick check
        self.hub.prs[1].update(statusCheckRollup=test_needscheck.PASSED, mergeable='CONFLICTING')
        self.assertNotIn('skipped', self.land(1, self.FLAG)[1])
        self.hub.prs[1].update(statusCheckRollup=RUNNING, mergeable='MERGEABLE')
        self.assertEqual((self.land(1, self.FLAG, '--timeout', 30)[0], self.hub.did, self.pad.started), (3, [], []), self.out)

    def test_held_still_waits_for_the_owners_click(self):
        for files, more, words in ((('CLAUDE.md', 'src/play/1.ts'), {}, "only the owner's own click"),
                                   (('.github/workflows/a.yml',), {}, "only the owner's own click"),
                                   (('src/play/1.ts',), {'author': {'login': 'someone'}}, 'not from the owner or an approved account')):
            with self.subTest(files, **more):
                self.hub.pr(1, self.sha, *files, **more)
                code, line = self.land(1, self.FLAG)
                self.assertEqual((code, self.hub.did, self.pad.started), (7, [], []), self.out)
                self.assertIn(words, line)
        self.hub.pr(1, self.sha, 'CLAUDE.md', 'src/play/1.ts')
        self.assertEqual(self.land(1, self.FLAG)[1].lower().count('quick check was skipped'), 1, self.out)
        self.hub.pr(1, self.sha, 'CLAUDE.md')
        line = self.land(1, self.FLAG)[1]
        self.assertIn('it needed no live check', line)
        self.assertNotIn('skipped', line)

    def test_it_waits_its_turn_and_merges_under_the_lock_at_the_commit_judged(self):
        path, seen = os.path.join(self.batches, landing.LOCK), []
        other = turns.grab(path)
        self.on_sleep = other.close

        def look():
            lock = turns.grab(path)
            seen.append(bool(lock))
            if lock:
                lock.close()
        self.hub.before_merge = look
        code, _ = self.land(1, self.FLAG)
        self.assertEqual((code, self.hub.did, seen), (0, [self.sha], [False]), self.out)
        self.assertIn('waiting for its turn', self.out)
        merge = next(c for c in self.hub.asked if c[:2] == ['pr', 'merge'])
        self.assertEqual(merge[merge.index('--match-head-commit') + 1], self.sha)


class LiveCheckTest(Case):
    def setUp(self):
        super().setUp()
        self.playing()

    def cleared(self):
        self.check(self.sha, stamp=f'2026-12-20T0000{len(self.freshened):02d}Z')
        self.freshened.append(1)

    def test_a_pass_brought_here_merges_it(self):
        self.pad.jobs = [{'state': 'waiting'}, {'state': 'running'}, thinkpad.NoAnswer('lost'), ended()]
        self.freshen = self.cleared
        self.assertEqual((self.land()[0], self.hub.did, self.pad.started), (0, [self.sha], [1]), self.out)

    def test_the_branch_is_brought_up_to_date_before_the_check(self):
        new = self.branch('p2', 'src/play/2.ts')
        self.hub.behind[self.sha], self.hub.updated, old = 1, [new], self.pad.start
        self.pad.start = lambda pr: self.hub.did.append('check') or old(pr)
        self.sha, self.freshen = new, self.cleared
        self.assertEqual((self.land()[0], self.hub.did), (0, ['update', 'check', new]), self.out)

    def test_the_watchers_lock_is_free_during_the_check_and_held_at_the_merge(self):
        seen, path = [], os.path.join(self.batches, landing.LOCK)

        def look():
            lock = turns.grab(path)
            seen.append(bool(lock))
            if lock:
                lock.close()
        self.pad.on_job = self.hub.before_merge = look
        self.freshen = self.cleared
        self.land()
        self.assertEqual(seen, [True, False])

    def test_no_result_is_never_a_pass(self):
        for jobs, words in (([ended(4, 'The quick check of PR #1 failed: The Witcher.')], 'The Witcher'), ([ended(1, 'The allowance is used up.')], 'allowance'),
                            ([ended(5)], 'can go in'), ([ended(130, 'stopped')], 'stopped'), ([ended(None, 'x')], 'x'), ([{'state': 'died'}], 'no result'),
                            ([{'state': 'unknown'}], 'unknown'), ([{'state': None}], 'None'), ([ended()], 'nothing here shows'),
                            ([thinkpad.NoAnswer('no route')], 'gave no answer for 30 minutes'), ([thinkpad.Trouble('garbage')], 'garbage')):
            with self.subTest(words):
                self.pad = Pad(*jobs)
                code, line = self.land()
                self.assertEqual((code, self.hub.did, self.pad.started), (5, [], [1]), self.out)
                self.assertIn(words, line)

    def test_the_last_line_names_the_checks_folder_after_a_pass_and_a_fail(self):
        folder = os.path.join(self.runs, '2026-12-20T000000Z-quick-check')  # where the notes bring it on this machine
        self.pad = Pad(ended(4, f'The quick check of PR #1 failed: The Witcher (/on/the/thinkpad/{os.path.basename(folder)}).'))
        self.assertEqual(self.land()[1].count(os.path.basename(folder)), 1)
        self.pad = Pad(ended(5))
        self.assertIn(f'Its live check: {folder}', self.land()[1])
        self.pad, self.freshen = Pad(ended()), self.cleared
        line = self.land()[1]
        self.assertIn('is merged into main', line)
        self.assertIn(f'Its live check: {folder}', line)

    def test_the_next_step_after_a_fail_is_not_the_one_after_a_refusal(self):
        for code, next_step in ((4, 'Next: find out why before it is checked again.'), (1, 'Next: start prwatch.py 1 again once that is settled.'),
                                (2, 'Next: start prwatch.py 1 again.'), (130, 'Next: start prwatch.py 1 again.')):
            with self.subTest(code=code):
                self.pad = Pad(ended(code, 'Some words.'))
                self.assertIn(next_step, self.land()[1])
        self.pad = Pad({'state': 'died'})
        self.assertIn('Next: start prwatch.py 1 again.', self.land()[1])

    def test_a_branch_that_changes_at_every_check_ends_it(self):
        shas = [self.sha, *(self.branch(f'q{n}', f'src/play/q{n}.ts') for n in range(9))]

        def result():
            self.sha = shas[len(self.freshened)]
            self.cleared()
            self.hub.prs[1].update(headRefOid=shas[len(self.freshened)])
        self.freshen = result
        code, line = self.land()
        self.assertEqual((code, self.hub.did, len(self.pad.started)), (5, [], landing.MOST_CHECKS), self.out)
        self.assertIn('changed each time', line)

    def test_a_check_that_outlives_its_run_is_waited_for(self):
        plays = {'state': 'died', 'everyday': ['kaiju-app'], 'plays': True}
        self.pad = Pad(*[plays] * 100, {'state': 'died', 'everyday': None, 'everyday_line': 'It was started again.'})
        line = self.land()[1]
        self.assertIn('It was started again.', line)
        self.assertNotIn('docker start', line)
        self.assertIn('its check still plays', self.out)

    def test_a_check_that_cannot_start_or_whose_result_does_not_come_is_said(self):
        for error, words in ((thinkpad.NotStarted('it is on a branch'), 'on a branch'), (thinkpad.NoAnswer('no route'), 'no live check is known to have started')):
            self.pad.start_error = error
            self.assertIn(words, self.land()[1])
        self.pad.start_error, self.pad.copies = None, 'no such folder'
        self.assertIn('did not reach this machine (no such folder)', self.land()[1])
        self.assertEqual(self.hub.did, [])

    def test_the_everyday_app_left_stopped_is_asked_about_again_and_said(self):
        self.pad = Pad({'state': 'died', 'everyday': ['kaiju-app']}, {'state': 'died', 'everyday': None, 'everyday_line': 'It was started again.'})
        self.assertIn('It was started again.', self.land()[1])
        self.pad = Pad({'state': 'died', **self.STOPPED})
        self.assertIn(self.STOPPED['everyday_line'], self.land()[1])

    STOPPED = {'everyday': ['kaiju-app'], 'everyday_line': 'The app does not run: docker start kaiju-app'}
    MAY = 'The everyday Codename: Kaiju may be stopped on the ThinkPad'

    def test_the_everyday_app_is_in_every_last_line_until_its_check_is_known_to_be_over(self):
        lost, runs = thinkpad.NoAnswer('no route'), {'state': 'running', 'everyday': ['kaiju-app'], 'everyday_line': 'It was started again.'}
        for jobs in ([lost], [{'state': 'waiting'}, lost], [runs, lost], [{'state': 'running'}, thinkpad.Trouble('garbage')], [{'state': 'unknown'}],
                     [{'state': 'died', 'everyday': ['kaiju-app']}], [{'state': 'running'}, KeyError('x')]):
            with self.subTest(jobs):
                self.pad = Pad(*jobs)
                line = self.land()[1]
                self.assertIn(self.MAY, line)
                self.assertIn('python3 -I tools/brain/batchrun.py job j-1', line)
                self.assertNotIn('It was started again.', line)  # of an earlier stop
        for error, may in ((lost, True), (thinkpad.Trouble('garbage'), True), (thinkpad.NotStarted('it is on a branch'), False)):
            with self.subTest(error):
                self.pad.start_error = error
                line = self.land()[1]
                self.assertEqual(self.MAY in line, may, line)
                self.assertNotIn('batchrun.py job', line)
        self.pad = Pad(ended(4, 'It failed.'))
        self.assertNotIn('ThinkPad', self.land()[1])

    def test_what_the_owner_must_know_is_said_after_a_merge_a_fail_and_no_answer_alike(self):
        tell = ['The notes did not reach GitHub.', 'A title was not played.']

        def merged_by_hand():
            self.hub.prs[1]['state'] = 'MERGED'
        for code, at_the_end, words in ((0, self.cleared, 'is merged into main'), (4, lambda: None, 'was not merged'), (4, merged_by_hand, 'is merged into main'),
                                        (4, lambda: setattr(self.hub, 'down', 99), 'It is not known whether')):
            with self.subTest(code=code, words=words):
                self.hub.prs[1]['state'], self.hub.down = 'OPEN', 0
                self.pad, self.freshen = Pad(ended(code, 'How it ended.', tell=tell, **self.STOPPED)), at_the_end
                line = self.land()[1]
                for part in (words, *tell, self.STOPPED['everyday_line']):
                    self.assertEqual(line.count(part), 1, line)
                for f in os.listdir(self.runs):  # cleared no more
                    shutil.rmtree(os.path.join(self.runs, f))

    def test_no_last_line_names_an_error_of_pythons(self):
        for error in (KeyError('state'), json.JSONDecodeError('x', 'y', 0), subprocess.TimeoutExpired(['git', 'fetch'], 60), OSError(28, 'No space left on device'),
                      thinkpad.Trouble("KeyError: 'state'"), prwatch.GhError('HTTP 502')):
            for pad in (Pad(error), Pad(ended(4, f'It failed: {type(error).__name__}: {error}'))):
                with self.subTest(error, jobs=pad.jobs):
                    self.pad = pad
                    line = self.land()[1]
                    self.assertIn('was not merged', line)
                    self.assertNotRegex(line, r'[A-Za-z](Error|Expired|Exception)')

    def test_a_new_push_during_the_check_is_checked_itself(self):
        new = self.branch('p2', 'src/play/2.ts')
        shas = [self.sha, new]

        def result():
            self.sha = shas[len(self.freshened)]
            self.cleared()
            self.hub.prs[1].update(headRefOid=new)
        self.freshen = result
        self.assertEqual((self.land()[0], self.hub.did, len(self.pad.started)), (0, [new], 2), self.out)


class TurnTest(Case):
    def test_a_watcher_waits_for_its_turn_and_says_so_once(self):
        other = turns.grab(os.path.join(self.batches, landing.LOCK), who='PR #7')
        self.on_sleep = lambda: other.close() if self.now > 60 else self.assertEqual(self.hub.did, [])
        self.assertEqual((self.land()[0], self.hub.did), (0, [self.sha]))
        self.assertEqual(self.out.count('waiting for its turn'), 1)
        self.assertIn('PR #7, process', self.out)

    def test_one_that_never_comes_ends_it(self):
        with turns.grab(os.path.join(self.batches, landing.LOCK)):
            self.assert_nothing_done(3, 'another watcher')


if __name__ == '__main__':
    unittest.main()

"""Tests for landing.py (#1180): what the watcher does by itself after its verdict, asked for through prwatch.main as the command is.
GitHub, the clock and the ThinkPad are stand-ins; the lock is real, in a throwaway folder. Nothing is merged or played.
    python3 -I -m unittest discover -s tools/brain -p 'test_landing.py'
"""
import contextlib
import functools
import io
import json
import os
import unittest

import landing
import prwatch
import test_needscheck
import thinkpad
import turns
from test_needscheck import FAILED, RUNNING


class Hub(test_needscheck.Hub):
    """GitHub that also updates a branch (`updated`: the new heads, in turn) and merges, only at the commit it is told. `did`: both, in
    order. `before_merge`: what happens right before a merge arrives."""

    def __init__(self):
        super().__init__()
        self.behind, self.did, self.updated, self.before_merge, self.refuses, self.name = {}, [], [], lambda: None, None, 'Owner/Kaiju'

    def __call__(self, args):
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
            self.before_merge()
            pr, sha = self.prs[int(args[2])], args[args.index('--match-head-commit') + 1]
            assert '--merge' in args and not {'--auto', '--admin'} & set(args), args
            if self.refuses or pr['headRefOid'] != sha or self.behind.get(sha):
                raise prwatch.GhError(self.refuses or 'Head branch was modified')
            self.did.append(sha)
            pr['state'] = 'MERGED'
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
    return {'state': 'ended', 'ended': {'at': 1, 'code': code, 'line': line, 'folder': None}, **more}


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

    def test_a_look_never_acts(self):
        self.land(1, '--now')
        self.land('--waiting')
        self.assertEqual((self.hub.did, self.pad.started), ([], []))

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
            self.hub.before_merge = lambda: None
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


class LeftAloneTest(Case):
    def test_what_it_never_acts_on(self):
        for more, code, words in (({'isDraft': True}, 0, 'it is a draft'), ({'baseRefName': 'spec-1'}, 0, 'it goes into spec-1'),
                                  ({'author': {'login': 'someone'}}, 7, 'not an'), ({'isCrossRepository': True}, 7, "not an"),
                                  ({'statusCheckRollup': FAILED}, 1, 'a test failed (Small tests)'), ({'mergeable': 'CONFLICTING'}, 4, 'clashes with main'),
                                  ({'state': 'CLOSED'}, 0, 'it is closed')):
            for path in ('docs/a.md', 'src/play/1.ts'):  # a live check is due too, with the second
                for n in (0, 3):  # and behind main
                    with self.subTest(more, path=path, behind=n):
                        self.hub.behind[self.sha] = n
                        self.hub.pr(1, self.sha, path, **more)
                        self.assert_nothing_done(self.watch(1)[0] if code == 0 else code, words if code != 7 else 'the owner')
                        self.assertEqual(self.hub.did, [])

    def watch(self, n):
        with contextlib.redirect_stdout(io.StringIO()):
            return prwatch.main([str(n)], run_gh=self.hub, sleep=lambda s: None, clock=lambda: 0, run_git=lambda a: 'x', runs_root=self.runs, repo=self.repo, gate=True), ''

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
        self.assertEqual(self.land(), (0, 'PR #1 is merged already; nothing is left to do.'))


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

    def test_a_check_that_cannot_start_or_whose_result_does_not_come_is_said(self):
        for error, words in ((thinkpad.Trouble('it is on a branch'), 'on a branch'), (thinkpad.NoAnswer('no route'), 'no live check is known to have started')):
            self.pad.start_error = error
            self.assertIn(words, self.land()[1])
        self.pad.start_error, self.pad.copies = None, 'no such folder'
        self.assertIn('did not reach this machine (no such folder)', self.land()[1])
        self.assertEqual(self.hub.did, [])

    def test_the_everyday_app_left_stopped_is_asked_about_again_and_said(self):
        self.pad = Pad({'state': 'died', 'everyday': ['kaiju-app']}, {'state': 'died', 'everyday': None, 'everyday_line': 'It was started again.'})
        self.assertIn('It was started again.', self.land()[1])
        self.pad = Pad({'state': 'died', 'everyday': ['kaiju-app']})
        self.assertIn('docker start kaiju-app', self.land()[1])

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

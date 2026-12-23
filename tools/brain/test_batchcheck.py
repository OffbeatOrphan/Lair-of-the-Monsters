"""Tests for one check of the whole waiting batch (#667) on the standing go (#1180): batchcheck.py (the list, the temporary copy,
the check) and batchgo.py (the go, asked for by brainrun.py at the very stop of the everyday KaijuFlow).

Git is real, in throwaway repos with a throwaway remote; GitHub, Docker and the check itself are stand-ins.
    python3 -I -m unittest discover -s tools/brain -p 'test_batchcheck.py'
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import batchcheck
import batchgo
import brainrun
import test_needscheck
from test_everyday import EverydayCheckWorld
from test_quickcheck import check_cfg, run_check
from test_settings import make_copies, tempdir


class GoAtTheStopTest(unittest.TestCase):
    """A check run from a batch's copy stops the everyday KaijuFlow only while that batch's go is open."""

    def setUp(self):
        self.batches = tempdir(self)
        self.cfg = dict(check_cfg(self), stop_everyday=True, test_dir=make_copies(self))

    def run_on_copy(self, batch=None):
        world = EverydayCheckWorld(self.cfg)
        world.setup.cfg['batches'] = self.batches
        self.copy = world.setup.git_info()[0]
        if batch is not None:
            batchgo.write(dict(batch, commit=self.copy), self.batches)
        code, out = run_check(self.cfg, world)
        return code, out, world.docker.verbs('stop', 'start')

    def test_a_copy_played_by_hand_stops_nothing(self):
        for go in (None, {'said': 'go', 'stops': 0}):
            with self.subTest(go=go):
                code, out, docker = self.run_on_copy({'id': 'abc', 'go': go})
                self.assertEqual((code, docker), (1, []), out)
                self.assertIn('the standing go opens it only through batchcheck.py', out)
                self.assertNotIn("the owner", out)

    def test_an_open_go_is_used_up_by_the_stop(self):
        code, out, docker = self.run_on_copy({'id': 'abc', 'go': {'said': 'go', 'stops': 1}})
        self.assertEqual(code, 0, out)
        self.assertEqual([c[1] for c in docker], ['stop', 'start'])
        batch = batchgo.read(self.copy, self.batches)
        self.assertEqual((batch['go']['stops'], batch['used']), (0, True))

    def test_a_batch_file_that_cannot_be_read_stops_nothing(self):
        world = EverydayCheckWorld(self.cfg)
        with open(batchgo.path(world.setup.git_info()[0], self.batches), 'w') as f:
            f.write('{')
        code, out, docker = self.run_on_copy()
        self.assertEqual((code, docker), (1, []), out)

    def test_a_check_that_is_no_batch_goes_by_the_owners_word_as_before(self):
        code, out, docker = self.run_on_copy()
        self.assertEqual(code, 0, out)
        self.assertEqual([c[1] for c in docker], ['stop', 'start'])


class Hub(test_needscheck.Hub):
    """test_needscheck's GitHub, with each PR's text and closing tickets, and the tickets (`issues`: {number: (title, body)})."""

    def __init__(self):
        super().__init__()
        self.issues, self.by = {}, {}  # `by`: who opened a ticket, when not the owner

    def pr(self, n, sha, *files, body='', closes=(), **more):
        super().pr(n, sha, *files, body=body, closingIssuesReferences=[{'number': c} for c in closes], **more)

    def __call__(self, args):
        if args[:2] == ['issue', 'view']:
            title, body = self.issues[int(args[2])]
            who = self.by.get(int(args[2]), 'Owner')
            author = who if isinstance(who, dict) or who is None else {'is_bot': False, 'login': who}
            return json.dumps({'title': title, 'body': body, 'author': author})
        return super().__call__(args)


class Case(test_needscheck.Case):
    """`repo` is GitHub's side, with the PRs' branches; `lead` is the lead's checkout, a clone made before them."""

    def setUp(self):
        super().setUp()
        self.hub = Hub()
        self.tmp = os.path.dirname(self.repo)
        self.lead, self.batches = os.path.join(self.tmp, 'lead'), os.path.join(self.tmp, 'batches')
        subprocess.run(['git', 'clone', '-q', self.repo, self.lead], check=True)
        self.now, self.played, self.running, self.while_waiting = [1000.0], [], [], lambda: None
        self.result = lambda argv, cwd: 'pass'

    def sleep(self, s):
        self.now[0] += s
        self.while_waiting()

    def in_lead(self, *args, ok=True):
        r = subprocess.run(['git', '-C', self.lead, *args], capture_output=True, text=True)
        if ok is not None:
            self.assertEqual(r.returncode == 0, ok, r.stderr)
        return r.stdout.strip()

    def change(self, n, path=None, text='changed', base='main', **more):
        """PR `n`, one commit that writes `path`; its sha."""
        path = path or f'src/play/f{n}.ts'
        sha = self.branch(f'b{n}-{len(self.git("branch").splitlines())}', path, text, base)
        self.hub.pr(n, sha, path, **more)
        self.git('switch', '-q', 'main')
        return sha

    def play(self, argv, cwd, env):
        """The check, stood in (its exit code, folder and last lines): it uses the go as brainrun.py's stop does, and writes its folder as brainrun.py does."""
        with mock.patch.object(batchgo, 'time', mock.Mock(time=lambda: self.now[0]), create=True):
            refused = batchgo.use(subprocess.check_output(['git', '-C', cwd, 'rev-parse', 'HEAD'], text=True).strip(), self.batches)
        self.played.append({'argv': argv, 'cwd': cwd, 'env': env, 'refused': refused})
        got = self.result(argv, cwd)
        if refused or got == 'refused':
            return 1, None, ['The indexer gave no answer.']
        head = subprocess.check_output(['git', '-C', cwd, 'rev-parse', 'HEAD'], text=True).strip()
        kind = 'drill-down' if 'drill' in argv else 'quick check'
        status = 'ok' if got in ('pass', 'fail') else got
        imdb = argv[argv.index('--title') + 1] if 'drill' in argv else None
        episode = argv[argv.index('--episode') + 1] if '--episode' in argv else None
        folder = self.check(head, stamp=f'2026-12-06T2000{len(self.played):02d}Z', kind=kind, status=status,
                            verdict=got if status == 'ok' else None, titles=[['series', imdb + ':1:1' * bool(episode), 'The Witcher', kind, None]] if imdb else [])
        with open(os.path.join(folder, batchgo.PLAYED), 'w') as f:
            json.dump(batchgo.played(head, (imdb, episode), self.batches), f)
        return {'pass': 0, 'fail': 4, 'null': 2, 'stopped': 130}[got], folder, [f'The headline: {got}.']

    def run_tool(self, *argv):
        out = io.StringIO()
        self.now[0] += 60
        with contextlib.redirect_stdout(out):
            code = batchcheck.main([str(a) for a in argv], run_gh=self.hub, repo=self.lead, runs_root=self.runs,
                                   batches=self.batches, play=self.play, clock=lambda: self.now[0], sleep=self.sleep,
                                   processes=lambda: self.running)
        self.out = out.getvalue()
        return code

    def ask(self, *argv):
        self.assertEqual(self.run_tool('ask', *argv), 0, self.out)
        return batchcheck.newest(self.batches)

    def go(self, batch):
        return self.run_tool('check', batch['id'])

    def ended(self, batch):
        return batchgo.read(batch['commit'], self.batches).get('ended')

    def in_batch(self, batch):
        return [c['pr'] for c in batch['changes']]

    def holds(self, batch, sha):
        return subprocess.run(['git', '-C', self.lead, 'merge-base', '--is-ancestor', sha, batch['commit']]).returncode == 0

    def waiting(self):
        """The PRs that still need a quick check, as prwatch.py works them out."""
        return [c['pr'] for part in batchcheck.prwatch.waiting(self.hub, self.runs, self.lead) for c in part]


class AskTest(Case):
    def test_one_list_names_every_waiting_change_in_plain_words_and_asks_nobody(self):
        self.change(1, body='Best no longer stops after one bad Source. More text.')
        self.change(2, title='Search asks once')
        self.change(3, checks=test_needscheck.RUNNING, title='Slow one')
        batch = self.ask()
        self.assertEqual(self.in_batch(batch), [1, 2])
        for words in ('Best no longer stops after one bad Source', 'Search asks once', 'PR #1', 'PR #2', 'Slow one',
                      'its tests are still running'):
            self.assertIn(words, self.out)
        for words in ('?', 'owner', '`go`'):
            self.assertNotIn(words, self.out)
        self.assertEqual(self.played, [])  # asking stops and plays nothing
        self.assertIsNone(batch['go'])

    def test_the_lead_can_put_a_change_in_plainer_words(self):
        self.change(1, title='refactor walk.ts')
        self.ask('--say', '1=Best starts sooner')
        self.assertIn('Best starts sooner (PR #1)', self.out)
        self.assertNotIn('refactor', self.out)

    def test_the_list_gives_the_check_command(self):
        self.change(1, title="Best's `Walk` costs $HOME")
        self.change(2, title='Search asks once')
        self.ask()
        for words in ('Best\'s `Walk` costs $HOME (PR #1)', 'Search asks once (PR #2)', 'batchcheck.py check ' + batchcheck.newest(self.batches)['id']):
            self.assertIn(words, self.out)

    def test_nothing_ready_asks_nothing(self):
        self.change(3, checks=test_needscheck.FAILED)
        self.assertIsNone(self.ask())
        self.assertIn('No change is ready for a quick check', self.out)
        self.assertNotIn('batchcheck.py check ', self.out)

    def test_a_list_that_cannot_be_worked_out_asks_nothing(self):
        self.change(1)
        self.hub.files_error = batchcheck.prwatch.GhError('no network')
        self.assertEqual(self.run_tool('ask'), 2)
        self.assertIsNone(batchcheck.newest(self.batches))

    def test_a_pr_whose_checks_the_key_may_not_read_is_named_and_the_others_are_asked(self):  # #810: ask failed whole
        for private in (True, False):
            with self.subTest(private=private):
                self.hub.private = private
                self.change(1, title='Search asks once', checks=[] if private else test_needscheck.PASSED)
                self.change(2, title='Old tests', checks=test_needscheck.REFUSED)
                for argv in ((), ('--with', 2)):
                    self.assertEqual(self.in_batch(self.ask(*argv)), [1])
                    self.assertIn('- Old tests (PR #2): this key may not read its check results on GitHub', self.out.splitlines())

    def test_a_draft_is_named_and_left_out_unless_the_lead_adds_it(self):
        self.change(1)
        self.change(2, isDraft=True)
        self.assertEqual(self.in_batch(self.ask()), [1])
        self.assertIn('Change 2 (PR #2): a draft', self.out)
        self.assertEqual(self.in_batch(self.ask('--with', 2)), [1, 2])


class CopyTest(Case):
    def test_the_copy_holds_main_and_every_change_and_touches_no_branch(self):
        a, b = self.change(1), self.change(2)
        main = self.commit('src/new.ts', 'newer main')  # pushed after the lead's last fetch
        theirs, ours = self.git('for-each-ref'), self.in_lead('for-each-ref', 'refs/heads')
        head = self.in_lead('rev-parse', 'HEAD')
        batch = self.ask()
        self.assertTrue(all(self.holds(batch, sha) for sha in (a, b, main)))
        self.assertEqual(self.go(batch), 0, self.out)
        self.assertEqual(self.git('for-each-ref'), theirs)  # GitHub's side: nothing was pushed
        self.assertEqual(self.in_lead('for-each-ref', 'refs/heads'), ours)
        self.assertEqual(self.in_lead('rev-parse', 'HEAD'), head)
        self.assertEqual(self.in_lead('status', '--porcelain'), '')
        self.assertEqual(self.in_lead('for-each-ref', '--contains', batch['commit'], '--format=%(refname)'),
                         batchcheck.REFS + batch['commit'])  # kept from git's cleaning, as no branch

    def test_changes_that_clash_are_named_and_the_rest_is_still_checked(self):
        a = self.change(1, 'src/same.ts', 'one way')
        b = self.change(2, 'src/same.ts', 'another way')
        c = self.change(3)
        batch = self.ask()
        self.assertEqual(self.in_batch(batch), [1, 3])
        self.assertEqual([self.holds(batch, x) for x in (a, b, c)], [True, False, True])
        self.assertIn('Change 2 (PR #2): it does not merge together with PR #1', self.out)
        self.go(batch)
        self.assertEqual(self.waiting(), [2])

    def test_a_change_that_holds_the_one_left_out_is_left_out_too(self):
        a = self.change(1)
        b = self.change(2, base=a)
        c = self.change(3)
        batch = self.ask('--without', 1)
        self.assertEqual(self.in_batch(batch), [3])
        self.assertEqual([self.holds(batch, x) for x in (a, b, c)], [False, False, True])
        self.assertIn('Change 2 (PR #2): it holds PR #1', self.out)

    def test_nor_is_one_built_on_an_older_commit_of_it_but_a_sister_of_it_is_checked(self):
        under = self.change(1)
        old = self.change(2, base=under)
        older = self.change(3, base=old)
        self.change(2, text='newer', path='src/play/more.ts', base=old)  # PR #2, the suspect, got a commit since
        self.change(4, base=under)  # on the same PR #1 as the suspect, with nothing of the suspect's
        batch = self.ask('--without', 2)
        self.assertEqual(self.in_batch(batch), [1, 4])
        self.assertFalse(self.holds(batch, old) or self.holds(batch, older))

    def test_a_change_inside_another_is_named_as_part_of_the_batch(self):
        a = self.change(1, isDraft=True)
        self.change(2, base=a)
        self.assertEqual(self.in_batch(self.ask()), [1, 2])

    def test_a_number_that_does_not_wait_is_refused(self):
        self.change(1)
        for flag in ('--without', '--with'):
            self.assertEqual(self.run_tool('ask', flag, 9), 1)
            self.assertIn('PR #9', self.out)

    def test_the_batch_takes_only_the_owners_own_pull_requests(self):
        self.change(1)
        theirs = [self.change(2, author={'login': 'someone'}, title='Their words'), self.change(3, isCrossRepository=True, title='Their words')]
        self.hub.pr(4, self.hub.prs[1]['headRefOid'], 'src/play/f1.ts', isCrossRepository=True, title='Their words')  # on the owner's very commit
        batch = self.ask()
        self.assertEqual(self.in_batch(batch), [1])
        self.assertNotIn('Their words', self.out)
        for sha in theirs:  # not even fetched
            self.in_lead('cat-file', '-e', sha, ok=False)
        for flag in ('--with', '--without'):
            self.assertEqual(self.run_tool('ask', flag, 2), 1)
        self.hub.prs[1].update(author={'login': 'someone'})
        self.assertEqual(self.go(batch), 1)
        self.assertEqual(self.played, [])


class CheckTest(Case):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.change(1), self.change(2)

    def test_on_go_one_quick_check_plays_the_copy_from_a_clean_checkout(self):
        seen = {}

        def look(argv, cwd):
            seen['head'] = subprocess.check_output(['git', '-C', cwd, 'rev-parse', 'HEAD'], text=True).strip()
            seen['dirty'] = subprocess.check_output(['git', '-C', cwd, 'status', '--porcelain'], text=True)
            seen['branch'] = subprocess.check_output(['git', '-C', cwd, 'branch', '--show-current'], text=True)
            return 'pass'
        self.result = look
        batch = self.ask()
        self.assertEqual(self.go(batch), 0, self.out)
        [played] = self.played
        self.assertIsNone(played['refused'])
        self.assertEqual(played['argv'][1:], ['-I', 'tools/brain/brainrun.py', 'check', '--quick', '--rebuild-image',
                                              brainrun.EVERYDAY_FLAG])
        self.assertEqual(seen, {'head': batch['commit'], 'dirty': '', 'branch': ''})
        self.assertEqual(played['env'][brainrun.AGENT_DIR], self.lead)  # a diagnosing agent never works in the copy
        self.assertFalse(os.path.exists(played['cwd']))
        self.assertEqual(batchgo.read(batch['commit'], self.batches)['said'], batchcheck.STANDING_GO)

    def test_a_pass_clears_exactly_the_changes_in_the_copy(self):
        batch = self.ask()
        self.change(3)  # came after the question: not in the copy
        self.assertEqual(self.go(batch), 0, self.out)
        self.assertEqual(self.waiting(), [3])
        self.assertIn('PR #1', self.out)
        self.assertNotIn('PR #3', self.out)

    def test_a_fail_clears_none_and_says_how_to_check_the_others(self):
        self.result = lambda argv, cwd: 'fail'
        self.assertEqual(self.go(self.ask()), 4)
        self.assertEqual(self.waiting(), [1, 2])
        self.assertIn('none of these changes can go in', self.out)
        for n in (1, 2):
            self.assertIn(f'batchcheck.py ask --without {n}', self.out)

    def test_a_check_with_no_verdict_clears_none(self):
        for got, code in (('null', 2), ('stopped', 130)):
            self.result = lambda argv, cwd, got=got: got
            self.assertEqual(self.go(self.ask()), code)
            self.assertEqual(self.waiting(), [1, 2])
            self.assertNotIn('can go in now', self.out)

    def test_a_failed_batch_is_asked_again_only_with_its_cause(self):
        self.result = lambda argv, cwd: 'fail'
        self.go(self.ask())
        self.change(3)
        self.assertEqual(self.run_tool('ask'), 1)  # a new change beside them changes nothing
        self.assertIn('--cause', self.out)
        self.assertEqual(self.in_batch(self.ask('--without', 1)), [2, 3])
        self.ask('--cause', 'the indexer was down')
        self.assertIn('the indexer was down', self.out)

    def test_the_suspect_left_out_is_not_let_in_alone_before_the_cause_is_known(self):
        self.result = lambda argv, cwd: 'fail'
        self.go(self.ask())
        self.result = lambda argv, cwd: 'pass'
        self.go(self.ask('--without', 1))
        self.assertEqual(self.waiting(), [1])
        self.change(3)
        for argv in ((), ('--without', 3)):  # beside a new change, and alone
            self.assertEqual(self.run_tool('ask', *argv), 1, self.out)
            self.assertIn('PR #1', self.out)
            self.assertIn('--cause', self.out)
        self.assertEqual(self.in_batch(self.ask('--without', 1)), [3])
        self.ask('--cause', 'the indexer was down')
        self.assertRegex(self.out, r'PR #1 .*failed a quick check before. Why: the indexer was down')
        self.change(1, text='repaired')
        self.assertEqual(self.in_batch(self.ask()), [1, 3])

    def test_the_others_are_held_too_once_the_suspect_is_closed_or_changed_and_no_cause_is_said(self):
        self.result = lambda argv, cwd: 'fail'
        self.go(self.ask())
        self.change(1, text='another try')
        self.assertEqual(self.run_tool('ask'), 1)
        self.assertEqual(self.in_batch(self.ask('--without', 2)), [1])
        self.ask('--cause', 'PR #1 asked twice; repaired')

    def test_a_changed_batch_is_not_played(self):
        def push():
            self.change(2, text='again')

        def close():
            del self.hub.prs[2]

        def cleared():
            self.check(self.b)
        for what in (push, close, cleared):
            with self.subTest(what=what.__name__):
                self.hub.pr(2, self.b, 'src/play/f2.ts')
                batch = self.ask()
                what()
                self.assertEqual(self.go(batch), 1)
                self.assertIn('PR #2', self.out)
                self.assertIn('ask again', self.out)
                self.assertEqual(self.played, [])
                self.assertIsNone(self.ended(batch))

    def test_a_go_is_for_the_newest_list_only(self):
        first = self.ask('--without', 2)
        self.ask()
        self.assertEqual(self.go(first), 1)
        self.assertEqual(self.played, [])

    def test_a_go_is_good_for_one_check(self):
        batch = self.ask()
        self.result = lambda argv, cwd: 'stopped'
        self.go(batch)
        self.assertEqual(self.go(batch), 1)
        self.assertEqual(len(self.played), 1)

    def test_a_check_refused_before_the_stop_keeps_the_go(self):
        batch, real = self.ask(), self.play
        self.play = lambda argv, cwd, env: (1, None, [])  # an image that does not build, say: nothing was stopped
        self.assertEqual(self.go(batch), 1)
        self.assertIsNone(batchgo.read(batch['commit'], self.batches)['go'])  # closed all the same
        self.play = real
        self.assertEqual(self.go(batch), 0, self.out)

    def test_an_unused_go_runs_out_after_an_hour(self):
        real, refuses = self.play, lambda argv, cwd, env: (1, None, [])
        for minutes, code in ((55, 0), (61, 1)):
            with self.subTest(minutes):
                batch = self.ask()
                self.play = refuses
                self.assertEqual(self.go(batch), 1)
                self.play = real
                self.now[0] += (minutes - 1) * 60
                self.assertEqual(self.go(batch), code, self.out)
                self.change(1, text='again')
        self.assertIn('ask again', self.out)
        self.assertEqual(len(self.played), 1)

    def test_a_go_runs_out_too_when_github_gave_no_answer_the_first_time_or_a_crash_left_it_open(self):
        batch = self.ask()
        self.hub.files_error = batchcheck.prwatch.GhError('no network')
        self.assertEqual(self.go(batch), 2)
        self.hub.files_error = None
        self.now[0] += 3600
        self.assertEqual(self.go(batch), 1)
        batch = self.ask()
        batchgo.write({**batch, 'said_at': self.now[0], 'go': {'said': 'go', 'stops': 1}}, self.batches)
        self.now[0] += 3601
        with mock.patch.object(batchgo, 'time', mock.Mock(time=lambda: self.now[0]), create=True):
            self.assertIn('is too old', batchgo.use(batch['commit'], self.batches) or '')

    def test_a_failed_change_is_known_again_after_main_is_merged_into_it(self):
        self.result = lambda argv, cwd: 'fail'
        self.go(self.ask('--without', 2))
        self.commit('docs/a.md', 'main')
        self.git('switch', '-q', '--detach', self.a)
        self.git('merge', '-q', '--no-ff', '-m', 'Merge main', 'main')
        self.hub.pr(1, self.git('rev-parse', 'HEAD'), 'src/play/f1.ts')
        self.git('switch', '-q', 'main')
        self.assertEqual(self.run_tool('ask'), 1, self.out)
        self.assertIn('PR #1', self.out)
        self.assertIn('--cause', self.out)

    def test_the_batch_keeps_how_its_check_ended(self):
        for got, code, words in (('pass', 0, 'PR #1 and PR #2 can go in'), ('stopped', 130, 'The headline: stopped.'), ('refused', 1, 'The indexer gave no answer.')):
            with self.subTest(got):
                self.result = lambda argv, cwd, got=got: got
                batch = self.ask()
                self.assertIsNone(self.ended(batch))
                self.assertEqual(self.go(batch), code)
                ended = self.ended(batch)
                self.assertEqual((ended['code'], ended['at']), (code, self.now[0]))
                self.assertIn(words, ended['line'])
                self.change(1, text=got)
                self.change(2, text=got)

    def test_a_fail_names_the_titles_that_failed_and_why(self):
        real = self.play

        def play(argv, cwd, env):
            code, folder, last = real(argv, cwd, env)
            with open(os.path.join(folder, 'raw.json'), 'w') as f:
                json.dump({'outcomes': outcomes}, f)
            return code, folder, last
        self.play, self.result = play, lambda argv, cwd: 'fail'
        outcomes = [{'outcome': 'played', 'label': 'Heat', 'why': None}, {'outcome': 'fail', 'label': 'Clue', 'why': 'no video came'}]
        batch = self.ask()
        self.assertEqual(self.go(batch), 4)
        line = self.ended(batch)['line']
        self.assertIn('Clue: no video came', line)
        self.assertNotIn('Heat', line)
        self.change(1, text='again')
        self.change(2, text='again')
        outcomes = outcomes[:1]  # every title played and another part of the check failed: its own headline says which
        batch = self.ask()
        self.assertEqual(self.go(batch), 4)
        self.assertIn('The headline: fail.', self.ended(batch)['line'])

    def test_a_check_that_breaks_off_is_never_kept_as_a_pass(self):
        def broken(argv, cwd, env):
            raise OSError('no python')
        batch, self.play = self.ask(), broken
        self.assertEqual(self.go(batch), 2)
        self.assertEqual(self.ended(batch)['code'], 2)
        self.assertIn('no python', self.ended(batch)['line'])
        self.assertEqual(self.waiting(), [1, 2])

    def test_after_the_check_the_go_is_closed(self):
        batch = self.ask()
        self.go(batch)
        self.assertIsNotNone(batchgo.use(batch['commit'], self.batches))


class TitleTest(Case):
    DRILL = 'Then: `python3 -I tools/brain/brainrun.py drill --title tt5180504 --episode S01E01 --full`.'

    def setUp(self):
        super().setUp()
        self.hub.issues[45] = ('The Witcher starts with a sample', self.DRILL)
        self.change(1, closes=[45])
        self.change(2)

    def test_only_the_owners_tickets_name_titles_and_one_batch_plays_five(self):
        self.hub.issues[45] = ('Theirs', '\n'.join(f'brainrun.py drill --title tt9{n}' for n in range(25)))
        self.hub.issues[46] = ('Ours', '\n'.join(f'brainrun.py drill --title tt1{n}' for n in range(7)))
        self.hub.by[45] = 'someone'
        self.change(1, closes=[45, 46])
        batch = self.ask('--title', '1=tt5')
        self.assertEqual([t['argv'][1] for t in batch['titles']], ['tt5', 'tt10', 'tt11', 'tt12', 'tt13', 'tt14'])
        self.go(batch)
        self.assertEqual((len(self.played), self.waiting()), (7, [1]))
        for words in ('tt15', 'tt16', '--title 1=tt15'):
            self.assertIn(words, ' '.join(self.ended(batch)['tell']))
        self.assertNotIn('tt9', str(self.ended(batch)) + self.out)

    def test_approved_account_tickets_name_drill_titles_too(self):
        self.hub.issues[45] = ('Agents ticket', 'brainrun.py drill --title tt2222222')
        self.hub.issues[46] = ('Strangers ticket', 'brainrun.py drill --title tt9999999')
        self.hub.issues[47] = ('Bot ticket', 'brainrun.py drill --title tt8888888')
        self.hub.issues[48] = ('App prefix ticket', 'brainrun.py drill --title tt7777777')
        self.hub.by[45] = 'offbeatorphan-bot'
        self.hub.by[46] = 'stranger'
        self.hub.by[47] = {'is_bot': True, 'login': 'offbeatorphan-bot'}
        self.hub.by[48] = {'is_bot': False, 'login': 'app/offbeatorphan-bot'}
        self.change(1, closes=[45, 46, 47, 48])
        batch = self.ask()
        self.assertEqual([t['argv'][1] for t in batch['titles']], ['tt2222222'])

    def test_what_can_go_in_is_said_by_needscheck_alone(self):
        fix = self.change(1)  # not setUp's commit, unless both were made in the same second
        self.result = lambda argv, cwd: 'fail' if 'drill' in argv else 'pass'
        self.go(self.ask('--title', '1=tt5180504'))
        self.commit('docs/a.md', 'a')
        self.git('switch', '-q', '-c', 'b1-with-main', fix)
        self.git('merge', '-q', '--no-ff', '-m', 'Merge', 'main')
        self.hub.prs[1]['headRefOid'] = self.git('rev-parse', 'HEAD')
        self.change(2)
        batch = self.ask()  # names no title this time
        self.assertEqual(self.go(batch), 0)
        self.assertEqual(self.waiting(), [1])
        self.assertIn('Passed: PR #2 can go in', self.ended(batch)['line'])
        self.assertIn('PR #1 still waits', self.ended(batch)['line'])

    def test_a_fix_waits_while_its_title_plays_and_when_it_could_not_be_played(self):
        self.hub.issues[45] = ('A title', self.DRILL)
        self.change(1, closes=[45])
        self.change(2)
        seen = []
        self.result = lambda argv, cwd: seen.append(self.waiting()) or 'refused' if 'drill' in argv else 'pass'
        batch = self.ask()
        self.assertEqual(self.go(batch), 1)
        self.assertEqual((seen, self.waiting()), ([[1]], [1]))
        self.assertIn('Passed: PR #2 can go in', self.ended(batch)['line'])
        self.assertIn('was not played to its end', self.ended(batch)['line'])
        self.result = lambda argv, cwd: 'pass'
        self.assertEqual(self.go(self.ask()), 0)  # unlike one that failed, it is simply played again
        self.assertEqual(self.waiting(), [])

    def test_a_fix_for_one_title_gets_that_title_played_on_the_same_go(self):
        batch = self.ask()
        self.assertIn('The Witcher starts with a sample', self.out)
        self.assertEqual(self.go(batch), 0, self.out)
        self.assertEqual([p['refused'] for p in self.played], [None, None])
        self.assertEqual(self.played[1]['argv'][3:], ['drill', '--title', 'tt5180504', '--episode', 'S01E01', '--full',
                                                      '--rebuild-image', brainrun.EVERYDAY_FLAG])
        self.assertEqual(self.waiting(), [])

    def test_the_title_goes_with_its_change(self):
        self.assertEqual(self.ask('--without', 1)['titles'], [])

    def test_the_lead_can_name_a_title(self):
        batch = self.ask('--without', 1, '--title', '2=tt0111161', '--title', '2=tt0903747:S02E03', '--title', '1=tt0000001')
        self.assertEqual([t['argv'] for t in batch['titles']], [['--title', 'tt0111161'], ['--title', 'tt0903747', '--episode', 'S02E03']])
        self.assertEqual([t['fixes'] for t in batch['titles']], [[{'pr': 2, 'sha': self.hub.prs[2]['headRefOid']}]] * 2)

    def test_a_title_two_changes_fix_is_played_once_for_both(self):
        self.change(3, closes=[45])
        [title] = self.ask()['titles']
        self.assertEqual([f['pr'] for f in title['fixes']], [1, 3])

    def marked(self, **mark):
        """The batch played, its title's Drill-down marking the Casebook so."""
        real = self.play

        def play(argv, cwd, env):
            code, folder, last = real(argv, cwd, env)
            if 'drill' in argv:
                with open(os.path.join(folder, 'diagnosis.json'), 'w') as f:
                    json.dump({'drill': {'marks': [mark]}}, f)
            return code, folder, last
        self.play = play
        self.assertEqual(self.go(self.ask()), 0, self.out)
        return self.out

    def test_a_title_that_played_is_proved_and_the_log_says_how_to_record_it(self):
        out = self.marked(entry='x', result='proved fixed', would=None)
        self.assertIn('not played again', out)
        self.assertRegex(out, r'PR #1 .*in main')
        self.assertRegex(out, r'diagnosis\.py record \S+drill-down')

    def test_a_title_that_played_with_a_failure_on_the_way_proves_nothing(self):
        for mark in ({'result': 'not marked', 'would': 'reopened'}, {'result': 'not marked', 'would': 'proved fixed', 'unwatched': True}):
            with self.subTest(mark=mark):
                self.setUp()
                out = self.marked(entry='x', **mark)
                self.assertIn('proves nothing', out)
                self.assertNotIn('not played again', out)

    def test_after_a_fail_no_title_is_played(self):
        self.result = lambda argv, cwd: 'fail'
        self.go(self.ask())
        self.assertEqual(len(self.played), 1)

    def test_once_a_titles_play_is_stopped_nothing_stops_the_everyday_kaijuflow_again(self):
        for got in ('stopped', 'null'):
            with self.subTest(got=got):
                self.played, self.hub.issues[45] = [], ('Two', self.DRILL + ' brainrun.py drill --title tt0111161')
                for n in (1, 2):
                    self.change(n, text=got, closes=[45])
                self.result = lambda argv, cwd, got=got: got if 'drill' in argv else 'pass'
                batch = self.ask()
                self.assertEqual(len(batch['titles']), 2)
                self.go(batch)
                self.assertEqual(len(self.played), 2)
                self.assertIn('tt0111161', self.out)  # the one not played is said
                for f in os.listdir(self.runs):
                    os.rename(os.path.join(self.runs, f), os.path.join(self.tmp, got + f))

    def test_a_title_that_fails_is_said(self):
        self.result = lambda argv, cwd: 'fail' if 'drill' in argv else 'pass'
        batch = self.ask()
        self.assertEqual(self.go(batch), 4)
        self.assertEqual(self.ended(batch)['code'], 4)
        self.assertIn('The Witcher starts with a sample', self.ended(batch)['tell'][0])
        self.assertIn('The Witcher starts with a sample', self.out)
        self.assertIn('did not pass', self.out)
        self.assertIn('proves nothing', self.out)
        self.assertNotIn('diagnosis.py record', self.out)

    def test_a_fix_whose_own_title_failed_is_not_ready_until_that_title_passes(self):
        self.result = lambda argv, cwd: 'fail' if 'drill' in argv else 'pass'
        self.go(self.ask())
        ready, rest = self.out.split('Passed. These can go in now')[1].split('These still wait', 1)
        self.assertIn('PR #2', ready)
        self.assertNotIn('PR #1', ready)
        self.assertIn('PR #1', rest)
        self.assertEqual(self.waiting(), [1])
        self.assertIn('tt5180504', batchcheck.prwatch.waiting(self.hub, self.runs, self.lead)[0][0]['why'])
        repo, self.repo = self.repo, self.lead
        code, line = self.watch(1)
        self.repo = repo
        self.assertEqual(code, 5)
        self.assertIn('the title it fixes failed', line)
        self.assertNotIn('no passed quick check', line)
        self.result = lambda argv, cwd: 'pass'
        self.assertEqual(self.go(self.ask()), 0, self.out)
        self.assertEqual(self.waiting(), [])

    def test_or_until_the_fix_changes(self):
        self.result = lambda argv, cwd: 'fail' if 'drill' in argv else 'pass'
        self.go(self.ask())
        self.change(1, text='repaired', closes=[45])
        self.check(self.hub.prs[1]['headRefOid'], stamp='2026-12-06T210000Z')
        self.in_lead('fetch', '-q', 'origin')
        self.assertEqual(self.waiting(), [])

    def test_a_title_stopped_or_passed_elsewhere_still_waits_for_its_play(self):
        self.result = lambda argv, cwd: 'stopped' if 'drill' in argv else 'pass'
        self.go(self.ask())
        self.assertEqual(self.waiting(), [1])
        self.change(1, text='again', closes=[45])
        self.result = lambda argv, cwd: 'fail' if 'drill' in argv else 'pass'
        self.go(self.ask())
        head, title = self.in_lead('rev-parse', 'HEAD'), [['series', 'tt5180504:1:1', 'x', 'drill-down', None]]
        self.check(head, stamp='2026-12-06T210000Z', kind='drill-down', titles=title)  # on code without the fix
        self.check(batchcheck.newest(self.batches)['commit'], stamp='2026-12-06T210100Z', kind='drill-down', titles=[['movie', 'tt1', 'x', 'x', None]])
        self.assertEqual(self.waiting(), [1])
        self.check(batchcheck.newest(self.batches)['commit'], stamp='2026-12-06T210200Z', kind='drill-down', titles=title)  # run by hand
        self.assertEqual(self.waiting(), [])


class DiagnosingAgentTest(unittest.TestCase):
    def test_it_works_in_the_leads_checkout_never_in_a_batchs_copy(self):
        io_ = brainrun.RealIO.__new__(brainrun.RealIO)
        for env, cwd in (({brainrun.AGENT_DIR: '/the/leads/checkout'}, '/the/leads/checkout'), ({}, brainrun.caselog.REPO)):
            with self.subTest(env), mock.patch.dict(os.environ, env), mock.patch.object(brainrun.caselog, 'start_agent') as start:
                if not env:
                    os.environ.pop(brainrun.AGENT_DIR, None)
                io_.start_diagnosing_agent('/cases', ['x'], '/runs/check')
                start.assert_called_once_with('/cases', ['x'], '/runs/check', cwd=cwd)


class RunTest(unittest.TestCase):
    """The real start of the check, on a stand-in script."""

    def run_script(self, text):
        folder = tempdir(self)
        with open(os.path.join(folder, 'x.py'), 'w') as f:
            f.write(text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            return batchcheck.run_check([sys.executable, 'x.py'], folder, dict(os.environ)), out.getvalue()

    def test_its_lines_are_passed_on_and_its_folder_is_read(self):
        (code, folder, last), out = self.run_script("print('Pass: 0 fails')\nprint('Folder: /runs/x')\nraise SystemExit(4)")
        self.assertEqual((code, folder, last), (4, '/runs/x', ['Pass: 0 fails']))
        self.assertIn('Pass: 0 fails', out)

    def test_a_stop_signal_leaves_the_check_time_to_start_the_everyday_kaijuflow_again(self):
        text = ('import os, signal, time\nsignal.signal(signal.SIGTERM, lambda *a: None)\nos.kill(os.getppid(), signal.SIGTERM)\n'
                "time.sleep(0.3)\nprint('started again', flush=True)\nraise SystemExit(130)")
        began = time.monotonic()
        (code, *_), out = self.run_script(text)
        self.assertEqual(code, 130)
        self.assertIn('started again', out)
        self.assertGreaterEqual(time.monotonic() - began, 0.3)

    def test_the_check_itself_can_still_be_stopped(self):
        _, out = self.run_script('import signal\nprint(signal.getsignal(signal.SIGTERM) == signal.SIG_DFL, '
                                      'signal.getsignal(signal.SIGINT) == signal.default_int_handler)')
        self.assertIn('True True', out)


if __name__ == '__main__':
    unittest.main()

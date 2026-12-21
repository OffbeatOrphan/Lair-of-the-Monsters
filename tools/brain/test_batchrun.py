"""Tests for batchrun.py (#1180): one live check for one pull request, started from afar, never two at once, and the everyday
KaijuFlow running again after it. Git is real, in throwaway repos; GitHub, Docker, the notes and the check are stand-ins.
    python3 -I -m unittest discover -s tools/brain -p 'test_batchrun.py'
"""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest

import batchcheck
import batchgo
import batchrun
import test_batchcheck
import test_needscheck
import turns
from test_settings import tempdir

APP = ['kaiju-app', 'kaiju-altmount']


class Docker:
    """The everyday Codename: Kaiju's containers: `running` of APP. `error`: Docker's answer to every command."""

    def __init__(self):
        self.running, self.error, self.calls = list(APP), None, []

    def __call__(self, argv, timeout=60):
        self.calls.append(argv)
        if self.error:
            return subprocess.CompletedProcess(argv, 1, '', self.error)
        if argv[1] == 'start':
            self.running += [n for n in argv[2:] if n not in self.running]
            return subprocess.CompletedProcess(argv, 0, '', '')
        project = argv[argv.index('--filter') + 1].rsplit('=', 1)[1]
        rows = [f'{n}\t{project}' for n in self.running] if project == 'codename-kaiju' else []
        return subprocess.CompletedProcess(argv, 0, '\n'.join(rows), '')


class Case(test_batchcheck.Case):
    def setUp(self):
        super().setUp()
        self.docker, self.spawned, self.notes_error, self.saved = Docker(), [], None, []
        self.in_lead('switch', '-q', '--detach')  # as the ThinkPad's checkout is
        self.world = batchrun.World(run_gh=self.hub, repo=self.lead, runs_root=self.runs, batches=self.batches, clock=lambda: self.now[0],
                                    play=lambda *a: self.play(*a), sleep=self.sleep, processes=lambda: self.running, docker=self.docker,
                                    freshen=lambda: self.notes_error, backup=lambda: self.saved.append(len(self.played)),
                                    spawn=lambda *a: self.spawned.append(a))

    def tool(self, *argv):
        out = io.StringIO()
        self.now[0] += 1
        with contextlib.redirect_stdout(out):
            code = batchrun.main([str(a) for a in argv], self.world)
        self.out = out.getvalue()
        return code

    def start(self, n=1):
        self.assertEqual(self.tool('start', '--pr', n), 0, self.out)
        job = json.loads(self.out)['job']
        self.now[0] += 1  # a job's name is its second
        return job

    def job(self, job):
        self.assertEqual(self.tool('job', job), 0)
        return json.loads(self.out)

    def check_for(self, n=1, job=None):
        """Started and run to its end: how it ended."""
        job = job or self.start(n)
        code = self.tool('run', '--pr', n, '--job', job)
        record = self.job(job)
        self.assertEqual((record['state'], record['ended']['code']), ('ended', code))
        return record['ended']

    def assert_refused(self, words, n=1):
        ended = self.check_for(n)
        self.assertEqual((ended['code'], self.played), (1, []), ended)
        self.assertIn(words, ended['line'])


class RunTest(Case):
    def test_a_change_only_the_owner_clicks_is_played_like_any_other(self):
        self.change(1)
        self.hub.prs[1]['files'] = ('src/play/f1.ts', '.claude/settings.json')
        self.change(2)
        self.assertEqual(self.check_for(2)['code'], 0)
        self.assertEqual((self.in_batch(batchcheck.newest(self.batches)), self.waiting()), ([1, 2], []))

    def test_a_pass_clears_the_change_and_saves_the_notes(self):
        self.change(1)
        self.change(2)
        ended = self.check_for(1)
        self.assertEqual(ended['code'], 0, ended)
        self.assertIn('PR #1 and PR #2 can go in', ended['line'])
        self.assertEqual((self.waiting(), self.saved), ([], [1]))
        self.assertEqual(self.docker.running, APP)

    def test_what_the_owner_must_know_besides_stands_apart_from_how_it_ended(self):
        """Notes that did not reach GitHub and titles not played: after a pass, and for who shares the result."""
        self.hub.issues[45] = ('A title', '\n'.join(f'brainrun.py drill --title tt{n}' for n in range(1, batchcheck.MOST_TITLES + 2)))
        self.change(1)
        self.change(2, closes=[45])
        self.world.backup = lambda: 'no network'
        first, second = self.start(1), self.start(1)
        for job in (first, second):
            ended = self.check_for(1, job)
            self.assertEqual((ended['code'], bool(ended['folder'])), (0, True), ended)
            tell = ' '.join(self.job(job)['tell'])
            for words in ('did not reach GitHub from the ThinkPad (no network)', f'--title 2=tt{batchcheck.MOST_TITLES + 1}'):
                self.assertIn(words, tell)
                self.assertNotIn(words, ended['line'])
        self.assertEqual(len(self.played), 1 + batchcheck.MOST_TITLES)

    def test_a_run_that_breaks_off_names_no_error_of_pythons(self):
        self.change(1)
        for error, words in ((KeyError('state'), 'could not be read'), (subprocess.TimeoutExpired(['docker', 'ps'], 60), 'docker gave no answer within 60 seconds'),
                             (OSError(28, 'No space left on device', '/x'), 'No space left on device'), (json.JSONDecodeError('x', 'y', 0), 'could not be read')):
            with self.subTest(words):
                self.change(1, text=repr(error))

                def play(*a, error=error):
                    raise error
                self.play = play
                ended = self.check_for()
                self.assertEqual(ended['code'], 2)
                self.assertIn(words, ended['line'])
                self.assertNotRegex(ended['line'], r'Error|Expired|Exception')

    def test_a_fail_names_the_change_and_is_not_played_again(self):
        self.change(1)
        self.result = lambda argv, cwd: 'fail'
        self.assertEqual(self.check_for()['code'], 4)
        ended = self.check_for()
        self.assertEqual((ended['code'], len(self.played)), (1, 1))
        self.assertIn('it failed a quick check', ended['line'])

    def test_a_refusal_before_the_play_is_said(self):
        self.change(1)
        self.result = lambda argv, cwd: 'refused'
        ended = self.check_for()
        self.assertEqual(ended['code'], 1)
        self.assertIn('The indexer gave no answer.', ended['line'])
        self.assertEqual(self.waiting(), [1])

    def test_what_is_not_ready_is_not_played(self):
        for more, words in ((dict(checks=test_needscheck.RUNNING), 'still running'), (dict(checks=test_needscheck.FAILED), 'tests failed'),
                            (dict(isDraft=True), 'a draft'), (dict(mergeable='CONFLICTING'), 'clashes'), (dict(baseRefName='other'), 'goes into other')):
            with self.subTest(words):
                self.change(1, **more)
                self.assert_refused(words)

    def test_one_that_is_not_the_owners_own_is_never_played(self):
        self.change(2)
        for more in (dict(author={'login': 'someone'}), dict(isCrossRepository=True)):
            self.change(1, title='Their words', **more)
            ended = self.check_for(1)
            self.assertEqual(self.played, [])
            self.assertNotIn('Their words', ended['line'] + self.out)
        self.assertEqual(self.check_for(2)['code'], 0)
        self.assertEqual(self.in_batch(batchcheck.newest(self.batches)), [2])

    def test_nothing_is_played_when_something_cannot_be_told(self):
        self.change(1)
        self.notes_error = 'no network'
        self.assert_refused('no network')
        self.notes_error, self.docker.error = None, 'Docker is down'
        ended = self.check_for()
        self.assertEqual((ended['code'], self.played), (2, []))
        self.docker.error, self.hub.files_error = None, batchcheck.prwatch.GhError('HTTP 502')
        ended = self.check_for()
        self.assertEqual((ended['code'], self.played), (2, []))
        self.assertIn('HTTP 502', ended['line'])

    def test_others_that_failed_or_go_elsewhere_are_left_out(self):
        self.change(1)
        self.result = lambda argv, cwd: 'fail'
        self.check_for(1)
        self.result = lambda argv, cwd: 'pass'
        self.change(2)
        self.change(3, baseRefName='other')
        self.assertEqual(self.check_for(2)['code'], 0)
        self.assertEqual(self.in_batch(batchcheck.newest(self.batches)), [2])

    def test_the_change_asked_about_goes_in_before_one_it_clashes_with(self):
        self.change(1, 'src/same.ts', 'one way')
        self.change(2, 'src/same.ts', 'another way')
        self.assertEqual(self.check_for(2)['code'], 0)
        self.assertEqual(self.in_batch(batchcheck.newest(self.batches)), [2])

    def test_its_own_title_that_failed_is_its_fail_and_another_changes_is_not(self):
        self.hub.issues[45] = ('A title', test_batchcheck.TitleTest.DRILL)
        self.change(1, closes=[45])
        self.change(2)
        self.result = lambda argv, cwd: 'fail' if 'drill' in argv else 'pass'
        first, second = self.start(1), self.start(2)
        self.assertEqual(self.check_for(1, first)['code'], 4)
        self.assertEqual(self.check_for(2, second)['code'], 0)
        self.assertEqual(self.check_for(1)['code'], 1)  # asked anew: not played again

    def test_a_push_to_another_change_during_the_look_is_looked_at_again(self):
        self.change(1)
        self.change(2)
        real, pushed = self.world.docker, []

        def docker(argv, timeout=60):
            self.now[0] += 1
            if not pushed:
                pushed.append(self.change(2, text='again'))
            return real(argv, timeout)
        self.world.docker = docker
        self.assertEqual(self.check_for(1)['code'], 0)
        self.assertEqual(len(self.played), 1)
        self.assertTrue(self.holds(batchcheck.newest(self.batches), pushed[0]))


class TurnTest(Case):
    def test_two_asked_for_at_once_play_one_check(self):
        self.change(1)
        for got, code in (('pass', 0), ('stopped', 130), ('refused', 1), ('fail', 4)):
            with self.subTest(got):
                before, self.result = len(self.played), lambda argv, cwd, got=got: got
                self.change(1, text=got)
                first, second = self.start(), self.start()
                self.assertEqual([self.check_for(1, job)['code'] for job in (first, second)], [code, code])
                self.assertEqual(len(self.played), before + 1)

    def test_a_check_started_by_hand_is_waited_for(self):
        self.change(1)
        for tool in (lambda: self.check_for()['code'], lambda: self.go(self.ask())):
            self.change(1, text=str(self.now))
            self.running, began, before = [('7', '/usr/bin/python3 -I tools/brain/brainrun.py check --full')], self.now[0], len(self.played)

            def end():
                self.assertEqual(len(self.played), before)
                if self.now[0] > began + 60:
                    self.running = []
            ran = []
            self.while_waiting, self.result = end, lambda argv, cwd: ran.append(list(self.running)) or 'pass'
            self.assertEqual(tool(), 0, self.out)
            self.assertEqual(ran, [[]])  # what still ran when it was played
            self.assertEqual(len(self.played), before + 1)

    def test_the_turn_is_one_for_all(self):
        self.change(1)
        batch = self.ask()
        with turns.grab(os.path.join(self.batches, turns.LIVE)):
            self.assertEqual(self.go(batch), 1)
            self.assert_refused('two hours')

    def test_nobody_else_gets_the_turn_during_the_play(self):
        self.change(1)
        seen = []
        self.result = lambda argv, cwd: seen.append(turns.grab(os.path.join(self.batches, turns.LIVE))) or 'pass'
        self.check_for()
        self.assertEqual(seen, [None])


class EverydayTest(Case):
    def setUp(self):
        super().setUp()
        self.change(1)

    def stops_it(self, *leaves):
        """The check stops the everyday Codename: Kaiju and leaves only `leaves` running."""
        real = self.play

        def play(*a):
            self.docker.running = list(leaves)
            return real(*a)
        self.play = play

    def test_left_stopped_it_is_started_again_whatever_the_check_said(self):
        for got in ('pass', 'fail', 'stopped', 'refused'):
            with self.subTest(got):
                self.docker.running = list(APP)
                self.stops_it(APP[0])
                self.result = lambda argv, cwd, got=got: got
                self.change(1, text=got)
                job = self.start()
                self.check_for(1, job)
                self.assertEqual(sorted(self.docker.running), sorted(APP))
                self.assertIn('had not started again by itself', self.job(job)['everyday_line'])

    def test_one_that_does_not_start_is_said_after_a_pass_too(self):
        real = self.play

        def play(*a):
            got = real(*a)
            self.docker.error = 'no space left'
            return got
        self.play = play
        job = self.start()
        ended = self.check_for(1, job)
        self.assertEqual(ended['code'], 0)
        record = self.job(job)
        self.assertEqual(sorted(record['everyday']), sorted(APP))
        self.assertIn('is STOPPED on the ThinkPad', record['everyday_line'])
        self.assertIn('is STOPPED on the ThinkPad', self.world.read(job)['everyday_line'])
        self.docker.error, self.docker.running = None, []
        record = self.job(job)  # the next look tries again, and says so in place of it
        self.assertIsNone(record['everyday'])
        self.assertNotIn('STOPPED', json.dumps(record))
        self.assertEqual(sorted(self.docker.running), sorted(APP))

    def test_a_check_that_breaks_off_brings_it_back(self):
        def play(*a):
            self.docker.running = []
            raise OSError('gone')
        self.play = play
        self.assertEqual(self.check_for()['code'], 2)
        self.assertEqual(sorted(self.docker.running), sorted(APP))

    def test_one_that_did_not_run_before_is_left_alone(self):
        self.docker.running = []
        self.assertEqual(self.check_for()['code'], 0)
        self.assertEqual(self.docker.running, [])

    def test_a_killed_run_is_said_to_have_died_and_the_app_comes_back(self):
        job = self.start()
        self.world.save(job, state='running', everyday=APP)  # as it stood when it was killed
        self.docker.running = []
        self.running = [('7', 'python3 -I tools/brain/brainrun.py check --quick')]  # its check still plays
        record = self.job(job)
        self.assertEqual((record['state'], record['plays'], self.docker.running), ('died', True, []))
        self.running = []
        record = self.job(job)
        self.assertEqual((record['state'], 'plays' in record), ('died', False))
        self.assertEqual(sorted(self.docker.running), sorted(APP))

    def test_a_run_killed_together_with_its_check_is_seen_at_the_next_question(self):
        job = self.start()
        self.world.save(job, state='running', everyday=APP)
        self.docker.running = []
        code = ('import subprocess, sys, time\nsys.path.insert(0, sys.argv[1])\nimport turns\nrun, live = turns.grab(sys.argv[2]), turns.grab(sys.argv[3])\n'
                'subprocess.Popen(["sleep", "60"], pass_fds=(live.fileno(),))\nprint("plays", flush=True)\ntime.sleep(60)')
        child = subprocess.Popen([sys.executable, '-I', '-c', code, os.path.dirname(os.path.abspath(__file__)), self.world.lock_of(job),
                                  os.path.join(self.batches, turns.LIVE)], stdout=subprocess.PIPE, text=True, start_new_session=True)
        self.addCleanup(child.stdout.close)
        try:
            self.assertEqual(child.stdout.readline(), 'plays\n')
            self.assertEqual((self.job(job)['state'], self.docker.running), ('running', []))
        finally:
            os.killpg(child.pid, signal.SIGKILL)  # both at once, as when the power goes; only this test's own two
            child.wait(20)
        for _ in range(100):  # until the system has closed the check's lock too
            if self.job(job)['state'] == 'died' and self.docker.running:
                break
            time.sleep(0.05)
        self.assertEqual(sorted(self.docker.running), sorted(APP))

    def test_asked_to_stop_it_still_writes_its_end(self):
        """The real `run`, waiting for its turn in a home folder of its own, gets the signal `timeout` sends after LONGEST."""
        home, here = tempdir(self), os.path.dirname(os.path.abspath(__file__))
        world = batchrun.World(batches=os.path.join(home, 'kaijuflow-notes', 'batches'))
        world.save('a', job='a', pr=1, asked=1, state='waiting')
        with turns.grab(os.path.join(world.batches, turns.LIVE), who='this test'):
            child = subprocess.Popen([sys.executable, '-I', os.path.join(here, 'batchrun.py'), 'run', '--pr', '1', '--job', 'a'], cwd=home,
                                     env={**os.environ, 'HOME': home}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.addCleanup(child.stdout.close)
            self.assertIn('waiting for it to end', child.stdout.readline())
            child.terminate()
            self.assertEqual(child.wait(20), 143)
        self.assertEqual(batchrun.kf_state.read(world.jobs, 'a')['ended']['code'], 2)

    def dead_run(self, names):
        """A run that died (the power went, say) after it had written down that `names` ran, and stopped them."""
        job = self.start()
        self.world.save(job, state='running', everyday=names)
        self.docker.running = []
        self.now[0] += 1
        return job

    def test_the_next_start_brings_back_only_what_a_dead_run_left_stopped(self):
        dead = self.dead_run(APP[:1])  # the other one did not run before it
        self.running = [('7', 'python3 -I tools/brain/brainrun.py check --quick')]
        self.start()  # a check plays: not now
        self.assertEqual(self.docker.running, [])
        self.running, self.docker.calls = [], []
        job = self.start()  # prints one line of JSON, as ever
        self.assertEqual(self.docker.running, APP[:1])
        self.assertEqual([c for c in self.docker.calls if c[1] == 'start'], [['docker', 'start', APP[0]]])
        self.assertIsNone(self.world.read(dead)['everyday'])
        self.assertIn('had not started again by itself', ' '.join(self.world.read(job)['tell']))
        self.docker.running = []  # stopped by the owner since: nothing starts it
        self.start()
        self.assertEqual(self.docker.running, [])

    def test_a_start_that_refuses_brings_it_back_too_or_says_that_it_is_stopped(self):
        for error, left, words in ((None, APP, 'was started'), ('no space left', [], 'To start it, run there: docker start kaiju-app kaiju-altmount')):
            with self.subTest(error=error):
                self.in_lead('switch', '-q', '--detach')
                self.dead_run(APP)
                self.in_lead('switch', '-q', '-C', 'work')
                self.docker.error = error
                self.assertEqual(self.tool('start', '--pr', 1), 1)
                self.assertIn('is on the branch work', self.out)
                self.assertIn(words, self.out)
                self.assertEqual(sorted(self.docker.running), sorted(left))

    def test_a_run_says_that_an_earlier_one_left_it_stopped(self):
        self.docker.error = None
        self.dead_run(APP)
        real = self.docker

        def docker(argv, timeout=60):  # one that answers, and cannot start them
            return subprocess.CompletedProcess(argv, 1, '', 'no space left') if argv[1] == 'start' else real(argv, timeout)
        self.world.docker = docker
        job = self.start()
        self.check_for(1, job)
        self.assertIn('is STOPPED on the ThinkPad', ' '.join(self.world.read(job)['tell']))

    def test_or_by_the_next_run(self):
        self.world.save(self.start(), state='running', everyday=APP)
        self.docker.running = []
        self.assertEqual(self.check_for()['code'], 0)
        self.assertEqual(sorted(self.docker.running), sorted(APP))

    def test_a_fail_whose_run_was_killed_is_still_a_fail(self):
        job, batch = self.start(), self.ask()
        batchgo.write(dict(batch, used=True), self.batches)
        self.check(batch['commit'], verdict='fail')
        ended = self.check_for(1, job)
        self.assertEqual((ended['code'], self.played), (4, []), ended)


class StartTest(Case):
    def test_it_brings_the_checkout_to_main_and_starts_a_run(self):
        self.change(1)
        main = self.commit('src/new.ts', 'newer')
        job = self.start()
        self.assertEqual(self.in_lead('rev-parse', 'HEAD'), main)
        [(argv, cwd, log, _)] = self.spawned
        self.assertEqual(argv[0], 'timeout')
        self.assertEqual(argv[3:], ['-I', os.path.join(self.lead, 'tools/brain/batchrun.py'), 'run', '--pr', '1', '--job', job])
        self.assertEqual(cwd, self.lead)

    def on_a_branch_commit(self, then='', new='src/new.ts'):
        """The checkout on the commit of PR #1's branch, as a check by hand leaves it, with main moved on by the file `new`; `then`: a later
        commit on that branch, which the checkout has never seen. (The commit, its branch, main)."""
        sha = self.change(1)
        branch = self.git('branch', '--format=%(refname:short)', '--contains', sha)
        self.in_lead('fetch', '-q', 'origin', sha)
        self.in_lead('switch', '-q', '--detach', sha)
        if then:
            self.git('switch', '-q', branch)
            self.commit('src/then.ts', then)
            self.git('switch', '-q', 'main')
        return sha, branch, self.commit(new, f'newer {sha}')

    def test_a_commit_that_is_on_a_branch_on_github_is_left_for_main(self):
        for then in ('', 'pushed since'):
            with self.subTest(then=then):
                sha, branch, main = self.on_a_branch_commit(then)
                self.in_lead('branch', '-f', 'keep', sha)
                job = self.start()  # prints one line of JSON, as ever
                self.assertEqual((self.in_lead('rev-parse', 'HEAD'), self.in_lead('branch', '--show-current')), (main, ''))
                self.assertEqual(self.in_lead('rev-parse', 'keep'), sha)
                [line] = self.world.read(job)['tell']
                self.assertIn(f'was at {sha[:7]}, which is on the branch {branch} on GitHub', line)

    def write(self, path, text='mine'):
        with open(os.path.join(self.lead, path), 'w') as f:
            f.write(text)

    def assert_left_alone(self, *words):
        """`start` refuses with `words`, and the checkout, its branches and its files are as they were."""
        def stands():
            return [self.in_lead(*a) for a in (('rev-parse', 'HEAD'), ('status', '--porcelain', '--branch', '--ignored'), ('diff', 'HEAD'),
                                               ('for-each-ref', 'refs/heads'), ('stash', 'list'))]
        before = stands()
        self.assertEqual(self.tool('start', '--pr', 1), 1, self.out)
        self.assertEqual((self.spawned, stands()), ([], before))
        for word in ('nothing was started', *words):
            self.assertIn(word, self.out)

    def printed_line(self):
        """What a refusal says to run, run as it stands there."""
        line = self.out[self.out.index('git -C'):].strip().replace('<new name>', f'kept-{self.now[0]}').replace('<what it is>', 'mine')
        env = {**os.environ, **{f'GIT_{w}_{k}': 't@t' for w in ('AUTHOR', 'COMMITTER') for k in ('NAME', 'EMAIL')}}
        return subprocess.run(['sh', '-ec', line], capture_output=True, text=True, env=env)

    def to_main_by_hand(self):
        """The printed line, and the next start then goes on."""
        done = self.printed_line()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.start()
        self.spawned.clear()

    def test_a_checkout_on_a_branch_is_left_alone(self):
        sha, _, main = self.on_a_branch_commit()
        self.in_lead('switch', '-q', '-c', 'work')
        self.assert_left_alone('is on the branch work')
        self.to_main_by_hand()
        self.assertEqual((self.in_lead('rev-parse', 'work'), self.in_lead('rev-parse', 'HEAD')), (sha, main))

    def test_changed_files_are_left_alone(self):
        _, _, main = self.on_a_branch_commit()
        self.write('src/server.ts')
        self.assert_left_alone('has changed files')
        self.to_main_by_hand()
        self.assertEqual(self.in_lead('rev-parse', 'HEAD'), main)
        self.assertIn('+mine', self.in_lead('log', '-p', '--branches'))

    def test_a_commit_that_is_on_no_branch_on_github_now_is_left_alone(self):
        def own():
            self.in_lead('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'mine')

        def own_on_a_local_branch():
            own()
            self.in_lead('branch', 'mine')

        def deleted_on_github():
            _, branch, _ = self.on_a_branch_commit()
            self.in_lead('fetch', '-q', 'origin')  # its remote-tracking ref stays
            self.git('branch', '-q', '-D', branch)
            self.assertIn(f'origin/{branch}', self.in_lead('branch', '-r', '--contains', 'HEAD'))
        for what in (own, own_on_a_local_branch, deleted_on_github):
            with self.subTest(what.__name__):
                what()
                sha = self.in_lead('rev-parse', 'HEAD')
                self.assert_left_alone(f'is at {sha[:7]}', 'on no branch on GitHub')
                self.to_main_by_hand()
                self.assertTrue(self.in_lead('branch', '--contains', sha))

    def test_a_file_git_does_not_track_is_never_overwritten(self, exclude=''):
        self.on_a_branch_commit()
        self.write('.git/info/exclude', exclude)
        self.write('src/new.ts')  # main has one too
        self.assert_left_alone('src/new.ts', 'status')
        with open(os.path.join(self.lead, 'src/new.ts')) as f:
            self.assertEqual(f.read(), 'mine')

    def test_nor_is_one_that_git_ignores(self):
        self.test_a_file_git_does_not_track_is_never_overwritten('src/new.ts')

    def test_the_printed_line_overwrites_no_ignored_file_either(self):
        def on_a_branch():
            self.in_lead('switch', '-q', '-c', 'work')

        def changed():
            self.write('src/server.ts')

        def own():
            self.in_lead('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'mine')
        for what in (on_a_branch, changed, own):
            with self.subTest(what.__name__):
                new = f'src/{what.__name__}.ts'
                self.on_a_branch_commit(new=new)
                what()
                self.write('.git/info/exclude', new)
                self.write(new, 'only here')
                self.assert_left_alone()
                done = self.printed_line()
                with open(os.path.join(self.lead, new)) as f:
                    self.assertEqual(f.read(), 'only here')
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(new, done.stderr)
                os.remove(os.path.join(self.lead, new))

    def while_github_is_asked(self, act):
        """The shell line `act` is run in the checkout when `start` asks GitHub for its branches: its second question, after main."""
        script, count = os.path.join(self.tmp, 'upload-pack'), os.path.join(self.tmp, 'asked')
        with open(script, 'w') as f:
            f.write(f"""#!/bin/sh
echo >> '{count}'
if [ "$(wc -l < '{count}')" = 2 ]; then (unset $(git rev-parse --local-env-vars); cd '{self.lead}' && {act}) >&2; fi
exec git-upload-pack "$@"
""")
        os.chmod(script, 0o755)
        if os.path.exists(count):
            os.remove(count)
        self.in_lead('config', 'remote.origin.uploadpack', script)

    def test_work_done_while_github_is_asked_is_left_alone(self):
        commit = 'git -c user.name=t -c user.email=t@t commit -q --allow-empty -m mine'
        for act, words in ((commit, 'mine'), ('git switch -q -c work', 'HEAD -> work'), ('echo mine > src/server.ts', '')):
            with self.subTest(act):
                self.in_lead('config', '--unset', 'remote.origin.uploadpack', ok=None)
                sha, _, _ = self.on_a_branch_commit(new=f'src/new{len(act)}.ts')
                self.while_github_is_asked(act)
                self.assertEqual(self.tool('start', '--pr', 1), 1, self.out)
                self.assertIn('changed while GitHub was asked', self.out)
                self.assertEqual(self.spawned, [])
                self.assertIn(words, self.in_lead('log', '-1', '--format=%s %D'))
                self.assertEqual(self.in_lead('rev-parse', 'HEAD~1' if act == commit else 'HEAD'), sha)
                self.assertEqual(self.in_lead('status', '--porcelain'), 'M src/server.ts' if 'echo' in act else '')

    def test_a_bisect_under_way_is_left_alone(self):
        self.on_a_branch_commit()
        for n in range(4):
            self.commit('src/more.ts', str(n))
        self.in_lead('fetch', '-q', 'origin')
        self.in_lead('bisect', 'start', 'origin/main', 'origin/main~4')
        at = self.in_lead('rev-parse', 'HEAD')
        self.assert_left_alone('git bisect is under way')
        done = self.printed_line()
        self.assertEqual((done.returncode, self.in_lead('rev-parse', 'HEAD')), (0, at), done.stderr)
        self.start()
        self.assertEqual(self.in_lead('rev-parse', 'HEAD'), self.git('rev-parse', 'main'))

    def test_a_rebase_under_way_is_left_alone(self):
        self.on_a_branch_commit()
        self.in_lead('-c', 'user.name=t', '-c', 'user.email=t@t', 'rebase', '-q', '--exec', 'false', 'HEAD~1', ok=False)
        self.assert_left_alone('rebas')
        self.in_lead('rebase', '--abort')

    def test_an_unmerged_commit_stays_while_another_run_waits(self):
        self.change(1)
        job = self.start()
        self.spawned.clear()
        _, _, main = self.on_a_branch_commit()
        with turns.grab(self.world.lock_of(job)):  # as that run does, from its start to its end
            self.assert_left_alone(job)
        self.start()
        self.assertEqual(self.in_lead('rev-parse', 'HEAD'), main)

    def test_while_a_check_runs_the_checkout_stays_and_the_run_waits(self):
        head = self.in_lead('rev-parse', 'HEAD')
        self.commit('src/new.ts', 'newer')
        with turns.grab(os.path.join(self.batches, turns.LIVE)):
            self.start()
        self.running = [('7', 'python3 -I tools/brain/brainrun.py drill --title tt1')]
        self.start()
        self.assertEqual((self.in_lead('rev-parse', 'HEAD'), len(self.spawned)), (head, 2))
        sha, _, _ = self.on_a_branch_commit()
        self.start()
        self.assertEqual((self.in_lead('rev-parse', 'HEAD'), len(self.spawned)), (sha, 3))

    def test_no_network_starts_nothing(self):
        sha, _, _ = self.on_a_branch_commit()
        self.in_lead('remote', 'set-url', 'origin', os.path.join(self.tmp, 'gone'))
        self.assertEqual(self.tool('start', '--pr', 1), 2)
        self.assertEqual((self.spawned, self.in_lead('rev-parse', 'HEAD')), ([], sha))

    def test_an_unknown_job_is_no_answer_about_a_check(self):
        self.assertEqual(self.tool('job', 'nothing'), 1)
        self.assertEqual(json.loads(self.out)['state'], 'unknown')

    def test_refuses_corrupted_zero_byte_git_file(self):
        bad = os.path.join(self.lead, '.git', 'refs', 'tmp', 'broken-ref')
        os.makedirs(os.path.dirname(bad), exist_ok=True)
        open(bad, 'w').close()
        self.assertEqual(self.tool('start', '--pr', 1), 1)
        self.assertIn('0-byte git file', self.out)
        self.assertEqual(self.spawned, [])
        os.remove(bad)

    def test_the_real_start_outlives_its_shell_and_holds_its_lock(self):
        folder = tempdir(self)
        world = batchrun.World(batches=folder, docker=self.docker, processes=lambda: [])
        go = os.path.join(folder, 'go')
        with turns.grab(world.lock_of('a')) as lock:
            world.save('a', job='a', pr=1, asked=1, state='waiting')
            child = batchrun.spawn([sys.executable, '-I', '-c', f'import os, time\nwhile not os.path.exists({go!r}): time.sleep(0.05)\nprint("done", os.getsid(0) == os.getpid())'],
                           folder, os.path.join(folder, 'log'), lock)

        def state():
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                batchrun.main(['job', 'a'], world)
            return json.loads(out.getvalue())['state']
        self.assertEqual(state(), 'waiting')
        open(go, 'w').close()
        child.wait(20)
        self.assertEqual(state(), 'died')
        with open(os.path.join(folder, 'log')) as f:
            self.assertEqual(f.read(), 'done True\n')


if __name__ == '__main__':
    unittest.main()

"""Tests for turns.py (#1180): one live check at a time on this machine, one started by hand too, and a killed run that blocks nobody.
The locks are real, in throwaway folders; the checks are stand-in processes.
    python3 -I -m unittest discover -s tools/brain -p 'test_turns.py'
"""
import contextlib
import io
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import batchcheck
import batchgo
import brainrun
import turns
from test_quickcheck import CheckWorld, check_cfg, run_check
from test_settings import make_copies, tempdir

TOOLS = os.path.dirname(os.path.abspath(__file__))
PLAYS = f"""import os, sys, time
sys.path.insert(0, {TOOLS!r})
import turns
lock, other = turns.live_play(sys.argv[1], 'the stand-in', os.environ, lambda: [], sleep=lambda s: time.sleep(0.01), clock=iter(range(0, 1000, 3)).__next__)
print('plays' if lock else other, flush=True)
"""


class Case(unittest.TestCase):
    def setUp(self):
        self.batches = tempdir(self)
        self.lock = os.path.join(self.batches, turns.LIVE)

    def script(self, more=''):
        path = os.path.join(tempdir(self), 'x.py')
        with open(path, 'w') as f:
            f.write(PLAYS + more)
        return [sys.executable, path, self.batches]

    def free(self):
        lock = turns.grab(self.lock)
        if lock:
            lock.close()
        return bool(lock)


class HandedDownTest(Case):
    def test_a_check_its_batch_started_plays_under_the_batchs_lock(self):
        with turns.grab(self.lock, who='the batch') as lock, contextlib.redirect_stdout(io.StringIO()) as out:
            for _ in range(2):  # the quick check, then a title
                batchcheck.run_check(self.script(), self.batches, {**os.environ, **turns.hand_down(lock)})
            self.assertFalse(self.free())
        self.assertEqual(out.getvalue(), 'plays\nplays\n')
        self.assertTrue(self.free())

    def test_one_with_only_the_word_of_its_environment_does_not(self):
        with turns.grab(self.lock, who='the batch') as lock:
            for fd in (lock.fileno(), 0, 'x', 99999):
                with self.subTest(fd):
                    got = subprocess.run(self.script(), env={**os.environ, turns.HANDED: str(fd)}, capture_output=True, text=True, stdin=subprocess.DEVNULL)
                    self.assertTrue(got.stdout.startswith('the batch, process '), got)

    def test_the_lock_outlives_a_killed_batch_until_its_check_ends_and_no_longer(self):
        with turns.grab(self.lock) as lock:
            env = {**os.environ, **turns.hand_down(lock)}
            check = subprocess.Popen(self.script('import subprocess\nsubprocess.Popen(["sleep", "30"])\ntime.sleep(60)\n'), env=env, pass_fds=turns.handed(env),
                                     stdout=subprocess.PIPE, text=True)
            self.addCleanup(check.stdout.close)
            self.assertEqual(check.stdout.readline(), 'plays\n')
        self.assertFalse(self.free())  # the batch is gone, its check still plays
        time.sleep(0.3)  # the sleeper, an agent say, has started by now
        check.kill()
        check.wait()
        self.assertTrue(self.free())


class ByHandTest(Case):
    def setUp(self):
        super().setUp()
        self.running = []
        for patch in (mock.patch.object(batchgo, 'BATCHES', self.batches), mock.patch.object(brainrun, 'processes', lambda: self.running),
                      mock.patch.object(brainrun.RealIO, 'sleep', lambda io_, s: time.sleep(0.01)), mock.patch.object(turns, 'A_MOMENT', 0.05),
                      mock.patch.object(turns, 'LEAVING', 0.1), mock.patch.object(brainrun, 'checked', self.preflight)):
            patch.start()
            self.addCleanup(patch.stop)
        self.started = []

    def preflight(self, *_):
        self.started.append(self.free())
        return ['the preflight of this test']

    def command(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = brainrun.main([*argv, '--test-dir', make_copies(self), '--runs-root', tempdir(self)])
        return code, out.getvalue()

    COMMANDS = (['check', '--quick'], ['check', '--full'], ['drill', '--title', 'tt0000001'])

    def test_it_refuses_while_another_plays_and_says_which_and_what_to_do(self):
        with turns.grab(self.lock, who='the check for PR #12 (batchrun.py)'):
            for argv in self.COMMANDS:
                with self.subTest(argv):
                    code, out = self.command(*argv)
                    self.assertEqual((code, self.started), (1, []))
                    for words in ('the check for PR #12 (batchrun.py), process', 'nothing was stopped or played', 'Wait until that one has ended'):
                        self.assertIn(words, out)

    def test_it_holds_the_lock_from_before_its_preflight(self):
        for argv in self.COMMANDS:
            with self.subTest(argv):
                self.started.clear()
                self.command(*argv)
                self.assertEqual(self.started, [False])
                self.assertTrue(self.free())

    def test_it_refuses_while_a_check_from_before_the_lock_runs(self):
        self.running = [('7', 'python3 -I tools/brain/brainrun.py drill --title tt5180504')]
        code, out = self.command('check', '--quick')
        self.assertEqual((code, self.started), (1, []))
        self.assertIn('drill --title tt5180504', out)
        self.assertTrue(self.free())

    def test_one_that_only_looked_is_waited_for(self):
        lock = turns.grab(self.lock)
        with mock.patch.object(turns, 'A_MOMENT', 60), mock.patch.object(brainrun.RealIO, 'sleep', lambda io_, s: lock.close()):
            self.command('check', '--quick')
        self.assertEqual(self.started, [False])

    def test_the_preflight_alone_needs_no_turn(self):
        with turns.grab(self.lock):
            self.command('preflight')
        self.assertEqual(self.started, [False])


class PlayTest(Case):
    def test_a_refused_check_touches_nothing(self):
        world = CheckWorld()
        world.take_turn = lambda: 'Another live check runs.'
        code, out = run_check(check_cfg(self), world)
        self.assertEqual((code, out.strip(), world.calls), (1, 'Another live check runs.', []))

    def test_the_help_of_a_full_check_asks_for_no_go_of_its_own(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            brainrun.main(['--help'])
        words = ' '.join(out.getvalue().split())
        self.assertNotIn('go each time', words)
        self.assertIn('by the standing go every live check has', words)


if __name__ == '__main__':
    unittest.main()

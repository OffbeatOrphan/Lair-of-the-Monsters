"""Tests for the guard's part that keeps agents off Power Test's switch (switchguard.py, #885), through guard.py; the main cases
are the Tester's H3 and B9 in test_powertest.py.
    python3 -I -m unittest discover -s tools/brain -p 'test_switchguard.py'
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import guard  # noqa: E402
import switchguard  # noqa: E402


class SwitchGuardTest(unittest.TestCase):
    def judge(self, command):
        return guard.refusal('Bash', {'command': command}, tempfile.gettempdir())

    def test_the_owners_words_typed_for_them_are_refused(self):
        for command in ('sh tools/brain/powertest off', 'sudo powertest off', 'bash -c "powertest off"', 'timeout 9 powertest off', 'env A=1 powertest on',
                        'claude -p "/powertest off"', 'kf-agent x --job read "/powertest off"', "herdr pane run p3 'cd /tmp && powertest off'",
                        'tmux send-keys -t 3 /powertest Space off Enter', "python3 -c 'import powerswitch as p; p.turn(False)'",
                        "python3 -Ic 'import powerswitch; print(powerswitch.state()); powerswitch.turn(False)'"):
            with self.subTest(command):
                self.assertEqual(self.judge(command), switchguard.REFUSE)

    def test_asking_and_mentioning_pass(self):
        for command in ('powertest | tail -1', 'powertest 2>&1', 'cat tools/brain/powerswitch.py', 'ruff check tools/brain/powerswitch.py tools/brain/guard.py',
                        'git diff tools/brain/powertest tools/brain/README.md', "python3 -c 'from powerswitch import state, was_off; print(state())'",
                        'python3 -I tools/brain/powertest.py gate "{}"', "herdr agent prompt lead-7 'Power Test is off; the owner typed /powertest off'"):
            with self.subTest(command):
                self.assertIsNone(self.judge(command))


if __name__ == '__main__':
    unittest.main()

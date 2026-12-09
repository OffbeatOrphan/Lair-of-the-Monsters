"""Tests for stopguard.py, the guard's part that lets an agent stop only its own work (#822), through guard.py's seam.

Every PID a test names is a real process: its own children, started here, stand for the session's own work; a sibling, the
test's own parent and PID 1 stand for another's. Nothing but the test's own children is ever stopped.

    python3 -I -m unittest discover -s tools/brain -p 'test_stopguard.py'
"""
import os
import subprocess
import unittest

import guard
import stopguard
from test_guard import GuardCase

HERE = os.path.dirname(os.path.abspath(__file__))


class StopCase(GuardCase):
    """The test process stands for the session's Claude process: what it starts is the session's own."""

    def setUp(self):
        super().setUp()
        self.own = stopguard.Own(root=os.getpid(), session='lead-session')

    def child(self, *command):
        """A real process of the session's own (a child of the test), stopped and reaped when the test ends."""
        p = subprocess.Popen(list(command) or ['sleep', '60'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        return p

    def bash(self, command):
        return guard.refusal('Bash', {'command': command}, HERE, own=self.own)

    def assertRefused(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                refused = self.bash(command)
                self.assertIsNotNone(refused)
                self.assertIn('own', refused)

    def assertPasses(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))


class ByNameTest(StopCase):
    def test_the_line_that_stopped_every_sessions_check_on_2026_12_09_is_refused(self):
        self.assertRefused("""pkill -f 'kf-suite-lock npm run check' -u "$(id -u)\"""")


if __name__ == '__main__':
    unittest.main()

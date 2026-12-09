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

    def test_every_stop_by_name_is_refused(self):
        self.assertRefused('pkill -f kf-merge', 'pkill -9 node', 'killall node', 'killall5 -15', 'skill -KILL -u brain',
                           'snice +5 -u brain', '/usr/bin/pkill node', 'busybox pkill node', 'pkill --signal TERM -x sleep')

    def test_through_every_wrapper_and_shell_the_guard_reads(self):
        self.assertRefused('sudo pkill node', 'env X=1 pkill node', 'timeout 5 pkill node', 'nohup killall node &',
                           'command pkill node', 'exec pkill node', 'setsid pkill node', 'nice -n 5 pkill node',
                           'echo node | xargs pkill', 'echo node | xargs -I{} pkill -f {}', 'find . -exec pkill {} \\;',
                           "bash -c 'pkill node'", "timeout 5 bash -c 'pkill node'", "sudo -u brain sh -lc 'killall node'",
                           "eval 'pkill node'", 'eval pkill node', 'kf-suite-lock "pkill -f vitest"', "env -S 'pkill node'",
                           '"pk"ill node', '\\pkill node', 'p=pkill; $p node', 'ls && pkill node', '(pkill node)',
                           'x=$(pkill node)', 'echo `pkill node`', "watch -n 1 'pkill node'", 'if true; then pkill node; fi',
                           'bash <<EOF\npkill node\nEOF', "bash <<< 'pkill node'", "echo 'pkill node' | bash",
                           "echo 'pkill node' | sh -s", "flock /tmp/x.lock pkill node", "$(echo pkill) node")

    def test_reading_processes_passes(self):
        self.assertPasses('ps aux', 'ps -ef | grep kf-suite-lock', 'pgrep -f kf-suite-lock', 'pgrep -a node', 'top -bn1',
                          'htop --version', 'pstree -p', 'pidof node', 'cat /proc/1/stat', 'grep -n pkill tools/brain/guard.py',
                          'git commit -m "never pkill or killall"', 'echo "kill it with pkill"', 'man pkill', 'pkill --help',
                          'killall --version', 'which pkill', 'command -v pkill', 'type kill', "rg 'kill \\$' tools")


if __name__ == '__main__':
    unittest.main()

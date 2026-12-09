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


class ByNumberTest(StopCase):
    """`kill <pid>` passes only when every PID it names descends from the session's Claude process, read from /proc."""

    def setUp(self):
        super().setUp()
        claude = subprocess.Popen(['bash', '-c', 'sleep 60 & echo $!; wait'], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  text=True)
        self.addCleanup(claude.wait)
        self.addCleanup(claude.stdout.close)
        self.addCleanup(claude.kill)
        self.claude, self.its_child = claude.pid, int(claude.stdout.readline())
        self.addCleanup(lambda: subprocess.run(['kill', str(self.its_child)], stderr=subprocess.DEVNULL))
        self.sibling = self.child().pid  # the test's child too, beside that Claude, not under it
        self.own = stopguard.Own(root=self.claude, session='lead-session')

    def test_kill_of_the_sessions_own_process_passes(self):
        pid = self.its_child
        self.assertPasses(f'kill {pid}', f'kill -9 {pid}', f'kill -s TERM {pid}', f'kill -TERM {pid}', f'kill -SIGKILL {pid}',
                          f'kill -n 9 {pid}', f'kill -- {pid}', f'kill -9 -- {pid}', f'/bin/kill {pid}', f'/usr/bin/kill -s KILL {pid}',
                          f'timeout 5 kill {pid}', f"bash -c 'kill {pid}'", f'p={pid}; kill $p', f'kill "{pid}" {pid}',
                          f'sleep 9; kill {pid} 2>/dev/null || true')

    def test_kill_of_a_sibling_another_sessions_or_a_gone_process_is_refused(self):
        gone = subprocess.Popen(['true'])
        gone.wait()
        self.assertRefused(f'kill {self.sibling}', f'kill -9 {self.sibling}', f'kill {self.its_child} {self.sibling}',
                           f'kill {self.claude}', f'kill {os.getpid()}', 'kill 1', f'kill {gone.pid}', f'p={self.sibling}; kill $p',
                           f"bash -c 'kill -9 {self.sibling}'", f'sudo kill {self.sibling}', 'kill 99999999')

    def test_with_no_claude_process_found_no_pid_is_its_own(self):
        self.own = stopguard.Own(root=None)
        self.assertRefused(f'kill {self.its_child}')

    def test_every_process_group_and_kill_0_is_refused(self):
        self.assertRefused('kill -1', 'kill -- -1', 'kill -9 -1', 'kill -s KILL -1', f'kill -- -{self.its_child}',
                           f'kill -9 -{self.its_child}', f'kill -TERM -- -{self.claude}', 'kill 0', 'kill -9 0', 'kill')

    def test_a_pid_only_known_when_it_runs_is_refused(self):
        self.assertRefused('kill $(pgrep -f vitest)', 'kill -9 `pgrep node`', 'kill $PID', 'kill "$pid"', 'kill $(cat run.pid)',
                           'pgrep -f vitest | xargs kill', 'pgrep node | xargs -r kill -9', 'xargs kill < pids.txt',
                           'xargs -I{} kill {} < pids', 'pid=$(pgrep node); kill $pid', 'kill node', 'kill -9 %$x',
                           'for p in $(pgrep node); do kill $p; done', 'kill ${PIDS[@]}', 'kill {1..9}', 'kill 12*')

    def test_job_specs_and_the_last_background_job_are_its_own(self):
        self.assertPasses('kill %1', 'kill -9 %2', 'kill %%', 'kill %+', 'kill %-', 'sleep 60 & kill $!', 'kill "$!"', 'kill ${!}',
                          'npm test & p=$!; sleep 5; kill $p', 'kill -l', 'kill -L', 'kill -l 9', 'kill --help')


if __name__ == '__main__':
    unittest.main()

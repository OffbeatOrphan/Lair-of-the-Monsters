"""Tests for ownerallow.py, the owner's Allow answers (owner, 2026-12-09), through guard.py's seam: an Allow lets that exact
command through once, from that agent's session only, within 10 minutes; the allowance is believed only while the window's
process that made it holds it. A made-up /proc stands for that process; the allowance place is a temporary folder.

    python3 -I -m unittest discover -s tools/brain -p 'test_ownerallow.py'
"""
import json
import os
import unittest
import unittest.mock

import guard
import ownerallow
import stopguard
from test_guard import GuardCase

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW = 4242  # the window's process on the made-up /proc
STARTED = 987654  # its start, in clock ticks since boot (stat's 22nd field)


def stat(pid, name, parent, started=STARTED):
    rest = ['S', str(parent)] + ['0'] * 17 + [str(started)] + ['0'] * 10  # fields 3 to 52: the state, the parent, ..., the start (22)
    return f'{pid} ({name}) {" ".join(rest)}\n'


class AllowCase(GuardCase):
    COMMAND = 'docker stop kaijuflow-test'

    def setUp(self):
        super().setUp()
        self.place = os.path.join(self.home, 'allowance-place')
        self.proc = os.path.join(self.home, 'proc')
        self.now = [1_800_000_000.0]
        for patch in (unittest.mock.patch.object(ownerallow, 'PLACE', self.place),
                      unittest.mock.patch.object(ownerallow, 'LOG', os.path.join(self.home, 'ask-allow.log')),
                      unittest.mock.patch.object(ownerallow, 'PROC', self.proc),
                      unittest.mock.patch.object(ownerallow, 'now', lambda: self.now[0])):
            patch.start()
            self.addCleanup(patch.stop)
        self.process(1, 'systemd', 0, ['/sbin/init'])
        self.window()
        self.own = stopguard.Own(root=None, session='agent-session')

    def process(self, pid, name, parent, cmdline, environ=('HOME=/home/brain',), started=STARTED):
        """A process on the made-up /proc."""
        folder = os.path.join(self.proc, str(pid))
        os.makedirs(folder, exist_ok=True)
        for file, text in (('stat', stat(pid, name, parent, started)), ('comm', name + '\n'), ('cmdline', '\0'.join(cmdline) + '\0'),
                           ('environ', '\0'.join(environ) + '\0')):
            with open(os.path.join(folder, file), 'w') as f:
                f.write(text)

    def window(self, pid=WINDOW, parent=1, cmdline=None, environ=('HOME=/home/brain', 'DISPLAY=:0'), started=STARTED, name='python3'):
        """The window's process as systemd starts it: `python3 -I .../tools/brain/askallow.py window <id>`."""
        self.process(pid, name, parent, cmdline or ['/usr/bin/python3', '-I', '/home/brain/code/KaijuFlow/tools/brain/askallow.py',
                                                     'window', 'r1'], environ, started)

    def allow(self, session='agent-session', command=COMMAND, pid=WINDOW):
        """What the window does when the owner presses Allow."""
        return ownerallow.grant('r1', session, command, pid=pid)

    def bash(self, command=COMMAND, session='agent-session'):
        return guard.refusal('Bash', {'command': command}, HERE, own=stopguard.Own(root=None, session=session))

    def assertAsks(self, command=COMMAND, session='agent-session'):
        refused = self.bash(command, session)
        self.assertIsNotNone(refused)
        self.assertIn('kf-ask-allow', refused)

    def logged(self):
        with open(ownerallow.LOG) as f:
            return [json.loads(line) for line in f]


class AllowTest(AllowCase):
    def test_without_an_allow_the_command_asks(self):
        self.assertAsks()

    def test_an_allow_lets_the_exact_command_through_once_from_that_session(self):
        self.allow()
        self.assertIsNone(self.bash())
        self.assertAsks()  # used

    def test_not_for_another_session_nor_another_command(self):
        self.allow()
        self.assertAsks(session='other-session')
        self.assertAsks('docker stop kaijuflow-test ')
        self.assertAsks('docker stop codename-kaiju-codename-kaiju-1')
        self.assertIsNone(self.bash())  # still there for its own

    def test_not_after_10_minutes(self):
        self.allow()
        self.now[0] += 10 * 60 + 1
        self.assertAsks()

    def test_within_10_minutes(self):
        self.allow()
        self.now[0] += 10 * 60 - 1
        self.assertIsNone(self.bash())

    def test_an_allow_never_lets_another_refusal_through(self):
        self.allow(command='docker stop x; pkill node')
        self.assertIn("another session's program", self.bash('docker stop x; pkill node'))
        self.assertEqual(len(os.listdir(os.path.join(self.place, 'allowed'))), 1)  # not used up

    def test_a_command_with_nothing_to_ask_leaves_the_allowance(self):
        self.allow(command='ls')
        self.assertIsNone(self.bash('ls'))
        self.assertEqual(len(os.listdir(os.path.join(self.place, 'allowed'))), 1)

    def test_its_use_is_logged(self):
        self.allow()
        self.bash()
        self.assertEqual([(e['event'], e['session'], e['command']) for e in self.logged()],
                         [('allowed', 'agent-session', self.COMMAND), ('used', 'agent-session', self.COMMAND)])


class MadeByTheWindowTest(AllowCase):
    """An allowance is believed only while the window's process that made it holds it: started by systemd, not by an agent."""

    def test_not_once_its_window_is_gone(self):
        self.allow()
        os.rename(os.path.join(self.proc, str(WINDOW)), os.path.join(self.proc, 'gone'))
        self.assertAsks()

    def test_not_from_another_program(self):
        self.allow()
        self.window(cmdline=['/usr/bin/python3', '-c', 'import time; time.sleep(600)', 'askallow.py', 'window'])
        self.assertAsks()

    def test_not_from_a_program_an_agent_started(self):
        self.allow()
        self.window(environ=('HOME=/home/brain', 'CLAUDE_CODE_SESSION_ID=agent-session'))
        self.assertAsks()
        self.process(5000, 'claude', 1, ['claude'])
        self.window(parent=5000)
        self.assertAsks()

    def test_not_when_its_process_number_now_belongs_to_another(self):
        self.allow()
        self.window(started=STARTED + 1)
        self.assertAsks()

    def test_a_file_written_by_hand_is_not_believed(self):
        os.makedirs(os.path.join(self.place, 'allowed'))
        with open(os.path.join(self.place, 'allowed', 'x.json'), 'w') as f:
            json.dump({'session': 'agent-session', 'command': self.COMMAND, 'made': self.now[0], 'pid': 1, 'started': STARTED}, f)
        self.assertAsks()


class AgentsCannotWriteItTest(AllowCase):
    """The allowance place is written by the window's process only: an agent's write to it is refused, in any tool."""

    def setUp(self):
        super().setUp()
        self.real = unittest.mock.patch.object(ownerallow, 'PLACE', ownerallow.PLACE_AS_WRITTEN)  # the place as agents would name it
        self.real.start()
        self.addCleanup(self.real.stop)

    def assertRefusedHere(self, *commands):
        for command in commands:
            with self.subTest(command=command):
                refused = self.bash(command)
                self.assertIsNotNone(refused)
                self.assertIn("Only the owner's window writes there", refused)

    def test_a_bash_call_that_names_the_place_or_runs_the_window_is_refused(self):
        self.assertRefusedHere('echo {} > ~/.local/share/kf-run/owner-allowed/allowed/x.json',
                               'cp x.json "$HOME/.local/share/kf-run/owner-allowed/allowed/"', 'rm -rf ~/.local/share/kf-run/owner-allowed',
                               'cd ~/.local/share/kf-run && mkdir -p owner-allowed/allowed', 'ls ~/.local/share/kf-run/owner-allowed',
                               'python3 -I tools/brain/askallow.py window r1', "systemd-run --user python3 -I '/x/askallow.py' window r1",
                               'f=owner-allowed; touch ~/.local/share/kf-run/$f/allowed/x')
        self.assertIsNone(self.bash('kf-ask-allow "Stop the test copy to rebuild its image" -- ls'))
        for command in ('cat ~/.local/share/kf-run/ask-allow.log', 'grep -n window tools/brain/askallow.py', 'ls ~/.local/share/kf-run/',
                        "python3 -I -m unittest discover -s tools/brain -p 'test_askallow.py'"):
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))

    def test_an_edit_or_write_in_the_place_is_refused(self):
        inside = os.path.join(ownerallow.place('allowed'), 'x.json')
        for tool, field in (('Write', 'file_path'), ('Edit', 'file_path'), ('MultiEdit', 'file_path'), ('NotebookEdit', 'notebook_path')):
            with self.subTest(tool=tool):
                self.assertIn("Only the owner's window writes there", guard.refusal(tool, {field: inside}, HERE))
                self.assertIsNone(guard.refusal(tool, {field: os.path.join(self.home, 'notes.md')}, HERE))

    def test_through_a_link_too(self):
        os.makedirs(ownerallow.place('allowed'))
        link = os.path.join(self.home, 'link')
        os.symlink(ownerallow.place('allowed'), link)
        self.assertIn("Only the owner's window writes there", guard.refusal('Write', {'file_path': os.path.join(link, 'x.json')}, HERE))


if __name__ == '__main__':
    unittest.main()

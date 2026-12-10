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
SCRIPT = os.path.join(HERE, 'askallow.py')  # the window's program, in this repo
PLACE = ownerallow.PLACE  # as written, before a test puts it in a temporary folder (in a temporary HOME here too)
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
        self.own = stopguard.Own(root=None, session='agent-session')

    def process(self, pid, name, parent, cmdline, environ=('HOME=/home/brain',), started=STARTED):
        """A process on the made-up /proc."""
        folder = os.path.join(self.proc, str(pid))
        os.makedirs(os.path.join(folder, 'fd'), exist_ok=True)
        for file, text in (('stat', stat(pid, name, parent, started)), ('comm', name + '\n'), ('cmdline', '\0'.join(cmdline) + '\0'),
                           ('environ', '\0'.join(environ) + '\0')):
            with open(os.path.join(folder, file), 'w') as f:
                f.write(text)

    def window(self, request, pid=WINDOW, parent=1, cmdline=None, environ=('HOME=/home/brain', 'DISPLAY=:0'), started=STARTED,
               name='python3', exe='/usr/bin/python3.14', unit=None):
        """The window's process for the request `request` as systemd starts it: `/usr/bin/python3 -I <this repo's
        tools/brain/askallow.py> window <request>`, in its own unit."""
        self.process(pid, name, parent, cmdline or ['/usr/bin/python3', '-I', SCRIPT, 'window', request], environ, started)
        folder = os.path.join(self.proc, str(pid))
        for file in ('exe', 'cgroup'):
            if os.path.lexists(os.path.join(folder, file)):
                os.remove(os.path.join(folder, file))
        os.symlink(exe, os.path.join(folder, 'exe'))
        with open(os.path.join(folder, 'cgroup'), 'w') as f:
            f.write(f'0::/user.slice/user-1000.slice/user@1000.service/app.slice/{unit or "kf-ask-allow-" + request + ".service"}\n')

    def request(self, session='agent-session', command=COMMAND, cwd=HERE, env=None):
        """What kf-ask-allow asks: the session, the exact command, its folder and the variables that change what it reaches."""
        env = ownerallow.reach(os.environ) if env is None else env
        return {'id': ownerallow.request_id(session, command, cwd, env), 'session': session, 'command': command, 'cwd': cwd, 'env': env}

    def allow(self, session='agent-session', command=COMMAND, cwd=HERE, env=None, pid=WINDOW, **window):
        """What the window does when the owner presses Allow: it writes the Allow and holds it open. Returns its path."""
        request = self.request(session, command, cwd, env)
        self.window(request['id'], pid=pid, **window)
        path, held = ownerallow.grant(request, pid=pid)
        self.addCleanup(held.close)
        os.symlink(path, os.path.join(self.proc, str(pid), 'fd', str(held.fileno())))
        return path

    def bash(self, command=COMMAND, session='agent-session', cwd=HERE):
        return guard.refusal('Bash', {'command': command}, cwd, own=stopguard.Own(root=None, session=session))

    def assertAsks(self, command=COMMAND, session='agent-session', cwd=HERE):
        refused = self.bash(command, session, cwd)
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
        rid = self.request()['id']
        self.allow(cmdline=['/usr/bin/python3', '-c', 'import time; time.sleep(600)', SCRIPT, 'window', rid])
        self.assertAsks()

    def test_not_from_a_program_an_agent_started(self):
        self.allow(environ=('HOME=/home/brain', 'CLAUDE_CODE_SESSION_ID=agent-session'))
        self.assertAsks()
        self.process(5000, 'claude', 1, ['claude'])
        self.allow(parent=5000)
        self.assertAsks()

    def test_not_when_its_process_number_now_belongs_to_another(self):
        self.allow()
        self.window(self.request()['id'], started=STARTED + 1)
        self.assertAsks()

    def test_a_file_written_by_hand_is_not_believed(self):
        os.makedirs(os.path.join(self.place, 'allowed'))
        with open(os.path.join(self.place, 'allowed', 'x.json'), 'w') as f:
            json.dump({'session': 'agent-session', 'command': self.COMMAND, 'made': self.now[0], 'pid': 1, 'started': STARTED}, f)
        self.assertAsks()

    def forge(self, request, pid=WINDOW):
        """An agent's own Allow file, naming the window's process `pid` as it is now (review of the Allow window, finding 1)."""
        os.makedirs(os.path.join(self.place, 'allowed'), exist_ok=True)
        path = os.path.join(self.place, 'allowed', request['id'] + '.json')
        with open(path, 'w') as f:
            json.dump({**request, 'request': request['id'], 'made': self.now[0], 'pid': pid, 'started': STARTED}, f)
        return path

    def test_not_from_a_window_the_owner_has_not_answered(self):
        request = self.request()
        self.window(request['id'])  # the agent's own question, still waiting for the owner's click
        self.forge(request)
        self.assertAsks()

    def test_not_from_the_window_of_another_request(self):
        self.window(self.request(command='docker stop kaijuflow-test-2')['id'])
        self.forge(self.request())
        self.assertAsks()

    def test_not_once_the_allow_is_changed_after_the_owners_click(self):
        path = self.allow()
        with open(path) as f:
            allowance = json.load(f)
        with open(path, 'w') as f:  # the same file, so the window still holds it
            json.dump({**allowance, 'command': 'docker stop codename-kaiju'}, f)
        self.assertAsks('docker stop codename-kaiju')

    def test_not_once_the_allow_is_changed_to_another_request_sealed_to_match(self):
        path = self.allow()
        other = self.request(command='docker stop codename-kaiju')
        with open(path) as f:
            allowance = json.load(f)
        with open(path, 'w') as f:
            json.dump({**allowance, **other, 'request': other['id']}, f)
        self.assertAsks('docker stop codename-kaiju')

    def test_not_from_a_copy_of_the_window_outside_this_repo(self):
        rid = self.request()['id']
        self.allow(cmdline=['/usr/bin/python3', '-I', os.path.join(self.home, 'x', 'askallow.py'), 'window', rid])
        self.assertAsks()

    def test_not_from_a_window_outside_its_own_unit(self):
        self.allow(unit='app-gnome-herdr-7347.scope')  # an agent's own `setsid python3 ...`
        self.assertAsks()

    def test_not_from_python_outside_the_system_or_run_without_minus_I(self):
        self.allow(exe=os.path.join(self.home, 'bin', 'python3'))
        self.assertAsks()
        self.allow(cmdline=['/usr/bin/python3', SCRIPT, 'window', self.request()['id']])
        self.assertAsks()


class BoundToWhereItRunsTest(AllowCase):
    """An Allow is for the command run where the owner was told it runs: the same folder and the same variables that change
    what it reaches (review of the Allow window, finding 3)."""

    def test_not_from_another_folder(self):
        self.allow(command='docker compose down', cwd=self.home)  # asked from one folder ...
        self.assertAsks('docker compose down', cwd=HERE)  # ... run from another
        self.assertIsNone(self.bash('docker compose down', cwd=self.home))

    def test_not_under_other_variables(self):
        with unittest.mock.patch.dict(os.environ, {'COMPOSE_PROJECT_NAME': 'kaijuflow-test'}):
            self.allow(command='docker compose down')
        self.assertAsks('docker compose down')
        with unittest.mock.patch.dict(os.environ, {'COMPOSE_PROJECT_NAME': 'kaijuflow-test'}):
            self.assertIsNone(self.bash('docker compose down'))


class AgentsCannotWriteItTest(AllowCase):
    """The allowance place is written by the window's process only: an agent's write to it is refused, in any tool."""

    def setUp(self):
        super().setUp()
        self.real = unittest.mock.patch.object(ownerallow, 'PLACE', PLACE)  # the place as agents would name it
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

    def test_as_the_shell_reads_quotes_braces_and_globs(self):
        """Review of the Allow window, finding 2: each of these passed."""
        os.makedirs(ownerallow.place('allowed'))
        self.assertRefusedHere("printf '{}' > ~/.local/share/kf-run/owner-allow?d/allowed/z.json",
                               "printf '{}' > ~/.local/share/kf-run/owner-allowe''d/allowed/z.json",
                               'cd ~/.local/share/kf-run && mkdir -p owner-allowe"d"/allowed',
                               "touch ~/.local/share/kf-run/owner-allow{e,}d/allowed/z.json",
                               "touch ~/.local/share/kf-run/own[e]r-allowed/allowed/z.json",
                               'touch ~/.local/share/kf-run/*/allowed/z.json', 'touch "$HOME"/.local/share/kf-*/o*/allowed/z.json',
                               "setsid -f python3 /tmp/x/askallow.p''y window r1", "setsid -f python3 /tmp/x/askallow.py 'win'dow r1",
                               'setsid -f python3 /tmp/x/askallow.p? window r1', 'python3 -I /tmp/x/askallow.py win\\dow r1')
        for command in ('ls ~/.local/share/kf-run/*.log', 'ls *', "python3 -I -m unittest discover -s tools/brain -p 'test_*.py'",
                        'rm -f /tmp/x/*.json'):
            with self.subTest(command=command):
                self.assertIsNone(self.bash(command))

    def test_the_place_is_named_by_its_own_setting(self):
        """Review of the Allow window, standards finding 3: a renamed place is still refused."""
        renamed = os.path.join(os.path.dirname(ownerallow.PLACE), 'owner-allows')
        with unittest.mock.patch.object(ownerallow, 'PLACE', renamed):
            self.assertRefusedHere(f'echo {{}} > {renamed}/allowed/x.json', f'echo {{}} > {renamed.replace("allows", "allow?")}/allowed/x.json')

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

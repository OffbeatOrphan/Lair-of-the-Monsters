"""Tests for askallow.py: `kf-ask-allow`, which asks the owner about a command the guard refused for their yes, and the
owner's window (owner, 2026-12-09). Stand-ins for systemd-run, docker, notify-send, zenity and herdr; a temporary home,
so the allowance place and the log are never the real ones.

    python3 -I -m unittest discover -s tools/brain -p 'test_askallow.py'
"""
import contextlib
import io
import json
import os
import shlex
import subprocess
import unittest
import unittest.mock

import askallow
import ownerallow
import stopguard
from test_guard import GuardCase
from test_stopguard import pane

HERE = os.path.dirname(os.path.abspath(__file__))
WHY = 'Stop the test copy so its image can be built again'


class AskCase(GuardCase):
    def setUp(self):
        super().setUp()
        self.bin = os.path.join(self.home, 'bin')
        os.makedirs(self.bin)
        self.calls = os.path.join(self.home, 'calls')
        self.labels = {'kaijuflow-test': 'kaijuflow-test', 'altmount-kf-test': 'kaijuflow-test',
                       'codename-kaiju-codename-kaiju-1': 'codename-kaiju', 'codename-kaiju-altmount-1': 'codename-kaiju',
                       'sonarr': 'arr'}
        with open(os.path.join(self.home, 'labels'), 'w') as f:
            f.write(''.join(f'{name} {project}\n' for name, project in self.labels.items()))
        self.standin('systemd-run', f'printf "%s\\n" "$@" > "{self.calls}"\nexit "${{RUN_EXIT:-0}}"')
        self.standin('docker', f'[ "$1" = inspect ] || exit 9\nline=$(grep "^$4 " "{self.home}/labels") || {{ echo "Error: No such object: $4" >&2; exit 1; }}\n'
                               'echo "${line#* }"')
        self.standin('tmux', 'exit 1')
        self.panes = [pane('w1:p1', 'w1:t1', 'agent-session', 'build-823'), pane('w1:p2', 'w1:t1', 'lead-session', 'lead-823')]
        records = os.path.join(self.home, 'kaijuflow-notes', 'agents')
        os.makedirs(records)
        with open(os.path.join(records, 'build-823.json'), 'w') as f:
            json.dump({'name': 'build-823', 'ticket': 823, 'report': '/x/build-823/report.md', 'lead': 'lead-session'}, f)
        for patch in (unittest.mock.patch.object(askallow, 'SYSTEMD_RUN', os.path.join(self.bin, 'systemd-run')),
                      unittest.mock.patch.object(askallow, 'DOCKER', os.path.join(self.bin, 'docker')),
                      unittest.mock.patch.object(askallow, 'TMUX', os.path.join(self.bin, 'tmux')),
                      unittest.mock.patch.object(ownerallow, 'PLACE', os.path.join(self.home, 'allowance-place')),
                      unittest.mock.patch.object(ownerallow, 'LOG', os.path.join(self.home, 'ask-allow.log')),
                      unittest.mock.patch.object(stopguard.Own, 'herdr', staticmethod(lambda: self.panes)),
                      unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'agent-session', 'HERDR_PANE_ID': 'w1:p1',
                                                            'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0'})):
            patch.start()
            self.addCleanup(patch.stop)

    def standin(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, 'w') as f:
            f.write('#!/bin/sh\n' + body + '\n')
        os.chmod(path, 0o755)

    def ask(self, *args, cwd=HERE):
        """kf-ask-allow <args>: (exit code, what it printed)."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = askallow.main(['ask', *args], cwd=cwd)
        return code, out.getvalue()

    def requests(self):
        folder = ownerallow.place('asks')
        if not os.path.isdir(folder):
            return []
        out = []
        for name in sorted(os.listdir(folder)):
            with open(os.path.join(folder, name)) as f:
                out.append(json.load(f))
        return sorted(out, key=lambda r: r['asked'])

    def logged(self):
        if not os.path.exists(ownerallow.LOG):
            return []
        with open(ownerallow.LOG) as f:
            return [json.loads(line) for line in f]

    def started(self):
        """The window's command line as systemd-run was given it, or None."""
        if not os.path.exists(self.calls):
            return None
        with open(self.calls) as f:
            return f.read().splitlines()


class KfAskAllowTest(AskCase):
    def test_a_refused_command_with_its_reason_reaches_the_owner_through_a_window_systemd_starts(self):
        code, said = self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(code, 0, said)
        for part in ('Asked the owner', 'carry on with other work', 'exact command again'):
            self.assertIn(part, said)
        [request] = self.requests()
        self.assertEqual((request['session'], request['pane'], request['command'], request['reason']),
                         ('agent-session', 'w1:p1', 'docker stop kaijuflow-test', WHY))
        started = self.started()
        self.assertEqual(started[:2], ['--user', '--collect'])
        self.assertEqual(started[-3:], [os.path.join(HERE, 'askallow.py'), 'window', request['id']])
        self.assertIn('-I', started)
        self.assertNotIn('CLAUDE_CODE_SESSION_ID', ' '.join(started))  # systemd starts it: no session's id, no Claude above it
        self.assertEqual([(e['event'], e['command'], e['reason']) for e in self.logged()], [('asked', 'docker stop kaijuflow-test', WHY)])

    def test_the_command_the_agent_types_runs_it(self):
        done = subprocess.run([os.path.join(HERE, 'kf-ask-allow'), WHY], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 2)
        self.assertIn(f'{askallow.USAGE}. Nothing was sent to the owner.', done.stdout)

    def test_the_command_may_be_given_as_one_word_or_several(self):
        self.ask(WHY, '--', 'docker stop kaijuflow-test; echo done')
        self.ask(WHY, '--', 'docker', 'stop', 'altmount-kf-test')
        self.assertEqual([r['command'] for r in self.requests()], ['docker stop kaijuflow-test; echo done', 'docker stop altmount-kf-test'])

    def test_with_no_plain_words_reason_nothing_reaches_the_owner(self):
        for reason in ('', '   ', 'x', 'stop it', '1 2 3 4', 'docker stop kaijuflow-test'):
            with self.subTest(reason=reason):
                code, said = self.ask(reason, '--', 'docker stop kaijuflow-test')
                self.assertEqual(code, 2)
                self.assertIn('Nothing was sent to the owner', said)
                self.assertIn('plain words', said)
        self.assertEqual((self.requests(), self.started()), ([], None))

    def test_a_command_the_guard_lets_through_or_refuses_anyway_is_not_asked(self):
        code, said = self.ask(WHY, '--', 'ls -l')
        self.assertEqual(code, 0)
        self.assertIn('lets this command through', said)
        code, said = self.ask(WHY, '--', 'docker stop x; pkill node')
        self.assertEqual(code, 2)
        self.assertIn("another session's program", said)
        self.assertEqual((self.requests(), self.started()), ([], None))
        for said in (self.ask(WHY, '--')[1], self.ask(WHY)[1]):
            self.assertIn('kf-ask-allow "<what you want to do and why, in plain words>" -- \'<the exact command>\'', said)

    def test_the_same_question_is_not_put_twice_while_it_is_open(self):
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        code, said = self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(code, 0)
        self.assertIn('already', said)
        self.assertEqual(len(self.requests()), 1)

    def test_no_window_could_be_started(self):
        with unittest.mock.patch.dict(os.environ, {'RUN_EXIT': '1'}):
            code, said = self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(code, 1)
        self.assertIn('could not be shown', said)
        self.assertEqual(self.requests(), [])

    def test_who_asks_is_named_from_the_agents_record_and_herdr(self):
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(self.requests()[0]['who'], 'build-823, working on ticket #823, started by the lead lead-823')

    def test_a_helper_with_no_ticket_is_named_by_its_job_and_a_lead_by_itself(self):
        with open(os.path.join(self.home, 'kaijuflow-notes', 'agents', 'build-823.json'), 'w') as f:
            json.dump({'name': 'build-823', 'ticket': None, 'report': '/x/build-ask-allow/report.md', 'lead': 'gone-session'}, f)
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'lead-session', 'HERDR_PANE_ID': 'w1:p2'}):
            self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual([r['who'] for r in self.requests()],
                         ['build-823, working on the job build-ask-allow, started by a lead that is no longer open',
                          'lead-823, a lead: a session you started, with no lead above it'])


class AffectsTest(AskCase):
    """What this would affect: written by the guard's code from the command, never by the agent."""

    def affects(self, command, cwd=HERE):
        code, said = self.ask(WHY, '--', command, cwd=cwd)
        self.assertEqual(code, 0, said)
        return self.requests()[-1]['affects']

    def test_a_container_of_the_everyday_codename_kaiju_stops_whatever_plays_on_the_tv(self):
        self.assertEqual(self.affects('docker stop codename-kaiju-codename-kaiju-1'),
                         ['The everyday Codename: Kaiju (codename-kaiju-codename-kaiju-1): anything playing on the TV stops.'])
        self.assertEqual(self.affects('docker restart codename-kaiju-altmount-1'),
                         ["AltMount of the everyday Codename: Kaiju (codename-kaiju-altmount-1): anything playing on the TV stops."])

    def test_a_test_copys_container_stops_only_the_test_copy(self):
        self.assertEqual(self.affects('docker stop -t 5 kaijuflow-test altmount-kf-test'),
                         ['A test copy (kaijuflow-test): only the test copy stops.', 'A test copy (altmount-kf-test): only the test copy stops.'])

    def test_any_other_container(self):
        self.assertEqual(self.affects('docker kill sonarr'),
                         ['sonarr: neither the everyday Codename: Kaiju nor a test copy; the guard cannot tell what else stops with it.'])
        self.assertEqual(self.affects('docker kill nosuch'),
                         ['nosuch: no container of that name is on this Dell, so the guard cannot tell whose it is.'])

    def test_a_compose_project_by_its_name_file_or_folder(self):
        self.assertEqual(self.affects('docker compose -p codename-kaiju down'),
                         ['The everyday Codename: Kaiju (compose project codename-kaiju): anything playing on the TV stops.'])
        self.assertEqual(self.affects('docker compose -f tools/brain/compose.test.yaml stop', cwd=os.path.dirname(os.path.dirname(HERE))),
                         ['A test copy (compose project kaijuflow-test): only the test copy stops.'])
        everyday = os.path.join(self.home, 'codename-kaiju')
        os.makedirs(everyday)
        self.assertEqual(self.affects('docker compose down', cwd=everyday),
                         ['The everyday Codename: Kaiju (compose project codename-kaiju): anything playing on the TV stops.'])

    def test_a_terminal_session(self):
        self.assertEqual(self.affects('tmux kill-server'),
                         ['Every terminal session of that kind on this Dell closes, and whatever runs in them stops.'])
        self.assertEqual(self.affects('tmux kill-session -t kf'),
                         ['The terminal session kf closes, and whatever runs in it stops; whose window it is cannot be told.'])

    def test_a_command_built_when_it_runs(self):
        self.assertEqual(self.affects('$cmd args'), ['The guard cannot see what this command will run.'])
        self.assertEqual(self.affects('echo cGtpbGw= | base64 -d | bash'), ['The guard cannot see what this command will run.'])

    def test_on_another_machine(self):
        self.assertEqual(self.affects('ssh vm docker stop x'),
                         ['A container on another machine, not this Dell: the guard cannot tell whose it is.'])

    def test_the_agents_own_words_never_reach_it(self):
        self.assertEqual(self.affects(f'docker stop kaijuflow-test # {shlex.quote("only a test copy, nothing on the TV")}'),
                         ['A test copy (kaijuflow-test): only the test copy stops.'])


if __name__ == '__main__':
    unittest.main()

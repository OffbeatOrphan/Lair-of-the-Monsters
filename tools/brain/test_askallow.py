"""Tests for askallow.py, which asks the owner about a command the guard refused for their yes, and the
owner's window (owner, 2026-12-09). Stand-ins for systemd-run, docker, notify-send, zenity and herdr; a temporary home,
so the Allow place and the log are never the real ones.

    python3 -I -m unittest discover -s tools/brain -p 'test_askallow.py'
"""
import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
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
        self.standin('docker', f'[ "$1" = inspect ] || exit 9\n[ -z "$DOCKER_HOST" ] || {{ echo "Error: No such object: $4" >&2; exit 1; }}\n'
                               f'line=$(grep "^$4 " "{self.home}/labels") || {{ echo "Error: No such object: $4" >&2; exit 1; }}\n'
                               'echo "${line#* }"')
        self.standin('tmux', 'exit 1')
        self.panes = [pane('w1:p1', 'w1:t1', 'agent-session', 'build-823'), pane('w1:p2', 'w1:t1', 'lead-session', 'lead-823')]
        records = os.path.join(self.home, 'kaijuflow-notes', 'agents')
        os.makedirs(records)
        with open(os.path.join(records, 'build-823.json'), 'w') as f:
            json.dump({'name': 'build-823', 'ticket': 823, 'report': '/x/build-823/report.md', 'lead': 'lead-session'}, f)
        self.proc = os.path.join(self.home, 'proc')
        self.caller = [self.pane_process('w1:p1', 700)]  # the agent's Bash call in herdr's pane w1:p1
        for patch in (unittest.mock.patch.object(askallow, 'SYSTEMD_RUN', os.path.join(self.bin, 'systemd-run')),
                      unittest.mock.patch.object(askallow, 'DOCKER', os.path.join(self.bin, 'docker')),
                      unittest.mock.patch.object(askallow, 'TMUX', os.path.join(self.bin, 'tmux')),
                      unittest.mock.patch.object(askallow, 'PROC', self.proc),
                      unittest.mock.patch.object(askallow, 'caller', lambda: self.caller[0]),
                      unittest.mock.patch.object(ownerallow, 'PLACE', os.path.join(self.home, 'allow-place')),
                      unittest.mock.patch.object(ownerallow, 'LOG', os.path.join(self.home, 'ask-allow.log')),
                      unittest.mock.patch.object(stopguard.Own, 'herdr', staticmethod(lambda: self.panes)),
                      unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'agent-session', 'HERDR_PANE_ID': 'w1:p1',
                                                            'DISPLAY': ':0', 'WAYLAND_DISPLAY': 'wayland-0'})):
            patch.start()
            self.addCleanup(patch.stop)

        # The owner's window: herdr's panes, the notification, the window itself and the clock.
        self.state = os.path.join(self.home, 'herdr-state')
        os.makedirs(self.state)
        self.pane_is(session='agent-session', status='idle', typed='')
        self.shown = os.path.join(self.home, 'shown')
        self.standin('herdr', HERDR, os.path.join(self.home, '.local', 'bin'))  # the owner's herdr
        self.standin('notify-send', f'printf "%s\\n" "$@" >> "{self.shown}.notice"\necho 7\na=$(cat "{self.home}/notice")\n'
                                    f'[ "$a" = wait ] && exec sleep 30\n[ "$a" = open ] && echo open\n'
                                    f'[ "$a" = broken ] && {{ echo "this desktop shows no notices" >&2; exit 1; }}\nexit 0')
        self.standin('zenity', f'printf "%s\\n" "$@" >> "{self.shown}"\nif [ "$1" = --entry ]; then cat "{self.home}/words"; exit 0; fi\n'
                               f'a=$(cat "{self.home}/answer")\n[ "$a" = suggest ] && {{ echo "Suggest another way…"; exit 1; }}\nexit "$a"')
        self.standin('gdbus', f'printf "%s\\n" "$@" >> "{self.home}/closed"')
        self.clock = [ownerallow.now()]
        self.asked_files = []  # the asks/ files, in the order self.ask made them
        self.ticks = []  # what happens as time passes: (at, function)
        for patch in (unittest.mock.patch.object(askallow, 'NOTIFY', os.path.join(self.bin, 'notify-send')),
                      unittest.mock.patch.object(askallow, 'ZENITY', os.path.join(self.bin, 'zenity')),
                      unittest.mock.patch.object(askallow, 'GDBUS', os.path.join(self.bin, 'gdbus')),
                      unittest.mock.patch.object(ownerallow, 'now', lambda: self.clock[0]),
                      unittest.mock.patch.object(askallow, 'sleep', self.sleep),
                      unittest.mock.patch.dict(os.environ, {'HERDR_STATE': self.state})):
            patch.start()
            self.addCleanup(patch.stop)
        self.owner('open', '0')

    def pane_is(self, **state):
        for name, value in state.items():
            with open(os.path.join(self.state, name), 'w') as f:
                f.write(value)

    def owner(self, notice, answer, words=''):
        for name, value in (('notice', notice), ('answer', answer), ('words', words)):
            with open(os.path.join(self.home, name), 'w') as f:
                f.write(value + '\n')

    def sleep(self, seconds):
        self.clock[0] += seconds
        while self.ticks and self.ticks[0][0] <= self.clock[0]:
            self.ticks.pop(0)[1]()

    def window(self, request=None):
        return askallow.main(['window', (request or self.request)['id']])

    def shown_to_owner(self, request=None):
        """The window's text for the request (the last asked), as the owner reads it; the owner gives no answer."""
        self.owner('open', '5')
        if os.path.exists(self.shown):
            os.remove(self.shown)
        self.window(request or self.requests()[-1])
        return self.text()

    def text(self):
        with open(self.shown) as f:
            words = f.read().split('\n--')
        return next(w for w in words if w.startswith('text='))[len('text='):]

    def sent(self):
        path = os.path.join(self.state, 'sent')
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def allows(self):
        folder = ownerallow.place('allowed')
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def events(self):
        return [e['event'] for e in self.logged()]

    def process(self, pid, name, parent, exe='/usr/bin/bash', environ=()):
        """A process on the made-up /proc."""
        folder = os.path.join(self.proc, str(pid))
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, 'stat'), 'w') as f:
            f.write(f'{pid} ({name}) S {parent} ' + ' '.join(['0'] * 48) + '\n')
        with open(os.path.join(folder, 'environ'), 'w') as f:
            f.write(''.join(v + '\0' for v in environ))
        os.symlink(exe, os.path.join(folder, 'exe'))

    def pane_process(self, pane_id, pid):
        """The processes from herdr down to a Bash call in its pane `pane_id`: herdr, the pane's shell (herdr gives it the pane's
        id), Claude, the Bash call. Returns the Bash call's PID."""
        if not os.path.exists(os.path.join(self.proc, '500')):
            self.process(500, 'herdr', 1, exe=os.path.join(self.home, '.local', 'bin', 'herdr'))
        self.process(pid, 'bash', 500, environ=(f'HERDR_PANE_ID={pane_id}',))
        self.process(pid + 1, 'claude', pid, exe='/home/brain/.local/share/claude/versions/2.1.341', environ=(f'HERDR_PANE_ID={pane_id}',))
        self.process(pid + 2, 'bash', pid + 1, environ=(f'HERDR_PANE_ID={pane_id}',))
        return pid + 2

    def standin(self, name, body, folder=None):
        os.makedirs(folder or self.bin, exist_ok=True)
        path = os.path.join(folder or self.bin, name)
        with open(path, 'w') as f:
            f.write('#!/bin/sh\n' + body + '\n')
        os.chmod(path, 0o755)

    def ask(self, *args, cwd=HERE):
        """askallow.py ask <args>: (exit code, what it printed)."""
        before = set(self.request_files())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = askallow.main(['ask', *args], cwd=cwd)
        self.asked_files += sorted(set(self.request_files()) - before)
        return code, out.getvalue()

    def request_files(self):
        folder = ownerallow.place('asks')
        return sorted(os.listdir(folder)) if os.path.isdir(folder) else []

    def requests(self):
        """The open requests, in the order they were asked. Under the test's fixed clock several share a second, and a
        file's name ends with a hash of the folder it was asked from, so neither the time nor the name gives that order (#855)."""
        def order(name):
            return self.asked_files.index(name) if name in self.asked_files else len(self.asked_files)
        out = []
        for name in sorted(self.request_files(), key=order):
            with open(os.path.join(ownerallow.place('asks'), name)) as f:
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

    def test_the_window_it_starts_is_the_one_the_guard_believes(self):
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        started = self.started()
        [request] = self.requests()
        self.assertEqual(ownerallow.window_request(started[started.index(sys.executable):]), request['id'])
        self.assertIn(f'--unit=kf-ask-allow-{request["id"]}.service', started)
        self.assertTrue(ownerallow.sealed(request))
        self.assertTrue(os.path.isabs(askallow.NOTIFY) and os.path.isabs(askallow.ZENITY))  # never a stand-in an agent puts on PATH

    def test_a_request_is_for_its_folder_and_the_variables_that_change_what_it_reaches(self):
        with unittest.mock.patch.dict(os.environ, {'COMPOSE_PROJECT_NAME': 'kaijuflow-test'}):
            self.ask(WHY, '--', 'docker compose down', cwd=self.home)
        [request] = self.requests()
        self.assertEqual((request['cwd'], request['env']), (self.home, {'COMPOSE_PROJECT_NAME': 'kaijuflow-test'}))

    def test_the_readme_says_how_long_the_window_can_last(self):
        """Standards review of the Allow window, finding 2: after Refuse or a suggestion the answer waits for the agent's empty
        input line, so the window's unit lasts longest then: the notification, the window, the owner's words, the wait."""
        longest = askallow.NOTICE_SECONDS + askallow.WINDOW_SECONDS + max(ownerallow.ALLOWED_SECONDS,
                                                                          askallow.WINDOW_SECONDS + askallow.TELL_SECONDS)
        hours, minutes = divmod(longest // 60, 60)
        with open(os.path.join(HERE, 'README.md'), encoding='utf-8') as f:
            row = next(line for line in f if line.startswith('| `askallow.py'))
        self.assertIn(f'up to about {hours} h {minutes} min', row)

    def test_the_rules_name_what_enforces_them(self):
        """Standards review of the Allow window, finding 1: the rules name the Allow's code, and every tool the hook runs on."""
        with open(os.path.join(HERE, 'docs', 'rules.md'), encoding='utf-8') as f:
            rules = f.read()
        with open(os.path.join(os.path.dirname(os.path.dirname(HERE)), '.claude', 'settings.json'), encoding='utf-8') as f:
            tools = [m['matcher'] for m in json.load(f)['hooks']['PreToolUse']]

        def enforced_by(rule):
            section = rules.split(f'\n### {rule}\n', 1)[1].split('\n### ', 1)[0]
            return next(line for line in section.splitlines() if line.startswith('- **Enforced by:**'))
        for name in ('ownerallow.py', 'askallow.py', 'test_ownerallow.py', 'test_askallow.py'):
            self.assertIn(name, enforced_by('An agent stops only its own work'))
        for tool in tools:
            self.assertIn(tool, enforced_by('The guard'))

    def test_the_command_the_agent_types_runs_it(self):
        done = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'askallow.py'), 'ask', WHY], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 2)
        self.assertIn(f'{askallow.USAGE}. Nothing was sent to the owner.', done.stdout)

    def test_the_command_may_be_given_as_one_word_or_several(self):
        # From the repo's folder wherever it sits (#855): a request's file is named by a hash that holds the folder.
        for folder in (HERE, '/', '/tmp', '/usr', '/var', '/etc', '/opt', '/srv'):
            with self.subTest(folder=folder):
                shutil.rmtree(ownerallow.place('asks'), ignore_errors=True)
                self.ask(WHY, '--', 'docker stop kaijuflow-test; echo done', cwd=folder)
                self.ask(WHY, '--', 'docker', 'stop', 'altmount-kf-test', cwd=folder)
                self.assertEqual([r['command'] for r in self.requests()],
                                 ['docker stop kaijuflow-test; echo done', 'docker stop altmount-kf-test'])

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
            self.assertIn('python3 -I tools/brain/askallow.py ask "<what you want to do and why, in plain words>" -- \'<the exact command>\'', said)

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

    def who(self, request=None):
        """The window's Who line."""
        lines = self.shown_to_owner(request).split('\n')
        return lines[lines.index('Who') + 1]

    def test_who_asks_is_named_from_the_agents_record_and_herdr(self):
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(self.who(), 'build-823, working on ticket #823, started by the lead lead-823')

    def test_a_helper_with_no_ticket_is_named_by_its_job_and_a_lead_by_itself(self):
        with open(os.path.join(self.home, 'kaijuflow-notes', 'agents', 'build-823.json'), 'w') as f:
            json.dump({'name': 'build-823', 'ticket': None, 'report': '/x/build-ask-allow/report.md', 'lead': 'gone-session'}, f)
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(self.who(), 'build-823, working on the job build-ask-allow, started by a lead that is no longer open')
        self.caller[0] = self.pane_process('w1:p2', 800)
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'lead-session', 'HERDR_PANE_ID': 'w1:p2'}):
            self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(self.who(), 'lead-823, a lead: a session you started, with no lead above it')

    def test_another_agents_session_and_pane_given_in_the_variables_are_not_believed(self):
        """Review of the Allow window, finding 5: the pane is the one herdr started the call in, its session herdr's."""
        with unittest.mock.patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'lead-session', 'HERDR_PANE_ID': 'w1:p2'}):
            code, said = self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(code, 2)
        self.assertIn('Nothing was sent to the owner', said)
        self.assertEqual((self.requests(), self.started()), ([], None))

    def test_outside_a_pane_herdr_started_nothing_is_sent(self):
        self.process(900, 'bash', 1, environ=('HERDR_PANE_ID=w1:p1',))  # `setsid env HERDR_PANE_ID=w1:p1 ...`: systemd above it
        self.caller[0] = 900
        code, said = self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertEqual(code, 2)
        self.assertIn('Nothing was sent to the owner', said)
        self.assertEqual((self.requests(), self.started()), ([], None))

    def test_what_the_window_shows_is_worked_out_by_the_window_not_taken_from_the_request(self):
        """Review of the Allow window, finding 4: Who and What this would affect come from the window's own reading."""
        self.ask(WHY, '--', 'docker stop codename-kaiju-codename-kaiju-1')
        [request] = self.requests()
        with open(ownerallow.place('asks', request['id'] + '.json'), 'w') as f:
            json.dump({**request, 'who': 'the owner', 'affects': ['Nothing at all.']}, f)
        text = self.shown_to_owner(request)
        self.assertIn('build-823, working on ticket #823', text)
        self.assertIn('anything playing on the TV stops', text)
        self.assertNotIn('Nothing at all', text)

    def test_the_window_takes_nothing_from_the_agents_environment(self):
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.assertFalse([w for w in self.started() if w.startswith('--setenv')])
        self.assertTrue(all(os.path.isabs(os.path.expanduser(p)) for p in (askallow.SYSTEMD_RUN, askallow.DOCKER, askallow.TMUX, askallow.HERDR)))


class AffectsTest(AskCase):
    """What this would affect: written by the guard's code from the command, never by the agent."""

    def affects(self, command, cwd=HERE):
        code, said = self.ask(WHY, '--', command, cwd=cwd)
        self.assertEqual(code, 0, said)
        return self.affects_shown()

    def affects_shown(self):
        lines = self.shown_to_owner().split('\n')
        at = lines.index('What this would affect (the guard wrote this, not the agent)') + 1
        return [line[2:] for line in lines[at:lines.index('', at)]]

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
                         ["The everyday Codename: Kaiju (all of codename-kaiju's containers): anything playing on the TV stops."])
        self.assertEqual(self.affects('docker compose -f tools/brain/compose.test.yaml stop', cwd=os.path.dirname(os.path.dirname(HERE))),
                         ["A test copy (all of kaijuflow-test's containers): only the test copy stops."])
        everyday = os.path.join(self.home, 'codename-kaiju')
        os.makedirs(everyday)
        self.assertEqual(self.affects('docker compose down', cwd=everyday),
                         ["The everyday Codename: Kaiju (all of codename-kaiju's containers): anything playing on the TV stops."])

    def test_a_compose_project_under_the_variables_it_was_asked_with(self):
        everyday = os.path.join(self.home, 'codename-kaiju')
        os.makedirs(everyday)
        with unittest.mock.patch.dict(os.environ, {'COMPOSE_PROJECT_NAME': 'kaijuflow-test'}):
            self.ask(WHY, '--', 'docker compose down', cwd=everyday)
        self.assertEqual(self.affects_shown(), ["A test copy (all of kaijuflow-test's containers): only the test copy stops."])
        with unittest.mock.patch.dict(os.environ, {'COMPOSE_PROJECT_NAME': 'kaijuflow-test'}):  # the window's own: not the request's
            self.ask(WHY, '--', 'docker compose stop', cwd=everyday)
            os.environ['COMPOSE_PROJECT_NAME'] = 'codename-kaiju'
            self.assertEqual(self.affects_shown(), ["A test copy (all of kaijuflow-test's containers): only the test copy stops."])

    def test_a_container_is_looked_up_under_the_variables_it_was_asked_with(self):
        with unittest.mock.patch.dict(os.environ, {'DOCKER_HOST': 'tcp://elsewhere:2375'}):
            self.ask(WHY, '--', 'docker stop sonarr')
        self.assertEqual(self.affects_shown(), ['sonarr: no container of that name is on this Dell, so the guard cannot tell whose it is.'])
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        with unittest.mock.patch.dict(os.environ, {'DOCKER_HOST': 'tcp://elsewhere:2375'}):  # the window's own: not the request's
            self.assertEqual(self.affects_shown(), ['A test copy (kaijuflow-test): only the test copy stops.'])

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


RULE = '─' * 40
HERDR = f'''d="$HERDR_STATE"
case "$1 $2" in
"pane get") printf '{{"result":{{"pane":{{"agent_session":{{"value":"%s"}},"agent_status":"%s","scroll":{{"offset_from_bottom":0}}}}}}}}\\n' "$(cat "$d/session")" "$(cat "$d/status")";;
"pane read") printf 'output\\n{RULE}\\n\\342\\235\\257 %s\\n{RULE}\\n  ? for shortcuts\\n' "$(cat "$d/typed")";;
"pane send-text") printf '%s' "$4" >> "$d/typed";;
"pane send-keys") shift 3; for k in "$@"; do [ "$k" = enter ] && {{ cat "$d/typed" >> "$d/sent"; echo >> "$d/sent"; : > "$d/typed"; }}; done;;
*) exit 1;;
esac'''


class WindowTest(AskCase):
    """The owner's window, as systemd runs it: a notification, then one window with Allow, Refuse and Suggest another way..."""

    def setUp(self):
        super().setUp()
        self.ask(WHY, '--', 'docker stop kaijuflow-test')
        self.request = self.requests()[0]

    def test_the_window_shows_who_what_and_why_what_it_would_affect_and_the_exact_command_in_plain_words(self):
        self.window()
        with open(self.shown) as f:
            shown = f.read()
        for part in ('--question', '--ok-label=Allow', '--cancel-label=Refuse', '--extra-button=Suggest another way…', '--default-cancel',
                     '--no-markup'):
            self.assertIn(part, shown)
        text = self.text()
        self.assertEqual(text, '\n'.join((
            'An agent asks to run a command that the guard stopped.', '',
            'Who', 'build-823, working on ticket #823, started by the lead lead-823', '',
            'What it wants to do, in its own words', WHY, '',
            'What this would affect (the guard wrote this, not the agent)', '- A test copy (kaijuflow-test): only the test copy stops.', '',
            'The exact command', 'docker stop kaijuflow-test', '',
            'Allow lets this exact command run once, from this agent only, within the next 10 minutes. Refuse, or no answer, lets '
            'nothing through.')))
        for tool in ('herdr', 'kf-', 'zenity', 'systemd', 'session', 'pane', 'hook'):
            self.assertNotIn(tool, text)

    def test_a_notice_that_cannot_be_shown_is_written_down_with_its_reason(self):
        self.owner('broken', '0')
        self.window()
        self.assertEqual((self.allows(), self.events()[-1]), ([], 'not shown'))
        with open(ownerallow.LOG) as f:
            self.assertIn('this desktop shows no notices', f.read())
        self.assertEqual(self.requests(), [])

    def test_allow_lets_the_exact_command_through_for_that_session_and_tells_the_agent(self):
        self.assertEqual(self.window(), 0)
        self.assertEqual(self.sent(), ['From the owner: Allow (docker stop kaijuflow-test). Run that exact command again now: it '
                                       'passes once, within 10 minutes.'])
        self.assertEqual(self.events(), ['asked', 'allowed', 'not used'])  # held for 10 minutes, then taken away
        self.assertEqual(self.allows(), [])
        self.assertEqual(self.requests(), [])

    def test_while_the_window_holds_the_allow_it_is_there_and_once_used_the_window_ends(self):
        seen = []
        self.ticks = [(self.clock[0] + 60, lambda: seen.append(self.allows())),
                      (self.clock[0] + 120, lambda: os.remove(ownerallow.place('allowed', self.allows()[0])))]
        self.window()
        self.assertEqual(seen, [[self.request['id'] + '.json']])
        self.assertEqual(self.events(), ['asked', 'allowed'])  # the guard logs its use
        self.assertLess(self.clock[0], self.request['asked'] + 300)

    def test_the_window_holds_the_allow_open_while_it_may_be_used(self):
        seen = []

        def look():
            [name] = self.allows()
            path = os.path.realpath(ownerallow.place('allowed', name))
            seen.append(any(os.path.realpath(os.path.join('/proc/self/fd', fd)) == path for fd in os.listdir('/proc/self/fd')))
        self.ticks = [(self.clock[0] + 60, look)]
        self.window()
        self.assertEqual(seen, [True])
        self.assertEqual(self.allows(), [])

    def test_a_request_changed_after_it_was_asked_is_not_shown(self):
        path = ownerallow.place('asks', self.request['id'] + '.json')
        with open(path, 'w') as f:
            json.dump({**self.request, 'command': 'docker stop codename-kaiju'}, f)
        self.window()
        self.assertFalse(os.path.exists(self.shown))
        self.assertEqual((self.allows(), self.events()[-1]), ([], 'not shown'))

    def test_refuse_lets_nothing_through_and_tells_the_agent(self):
        self.owner('open', '1')
        self.window()
        self.assertEqual(self.allows(), [])
        self.assertEqual(self.events(), ['asked', 'refused'])
        self.assertEqual(self.sent(), ['From the owner: Refuse (docker stop kaijuflow-test). Do not run it another way; carry on with '
                                       'other work.'])

    def test_no_answer_lets_nothing_through(self):
        for notice, answer in (('open', '5'), ('dismissed', '0'), ('open', '-1')):
            with self.subTest(notice=notice, answer=answer):
                self.owner(notice, answer)
                self.window()
                self.assertEqual(self.allows(), [])
                self.assertEqual(self.events()[-1], 'no answer')
                self.assertEqual(self.sent(), [])

    def test_a_notification_never_clicked_ends_with_no_answer(self):
        self.owner('wait', '0')
        with unittest.mock.patch.object(askallow, 'NOTICE_SECONDS', 1):
            self.window()
        self.assertEqual((self.allows(), self.events()[-1]), ([], 'no answer'))
        with open(os.path.join(self.home, 'closed')) as f:
            self.assertIn('org.freedesktop.Notifications.CloseNotification', f.read())

    def test_suggest_another_way_sends_the_owners_words_to_the_agent_and_lets_nothing_through(self):
        self.owner('open', 'suggest', "Use the test copy's own stop instead, and tell your lead")
        self.window()
        self.assertEqual(self.allows(), [])
        self.assertEqual(self.sent(), ["From the owner, instead of docker stop kaijuflow-test: Use the test copy's own stop instead, "
                                       'and tell your lead'])
        self.assertEqual(self.events(), ['asked', 'suggested'])
        self.assertEqual(self.logged()[-1]['words'], "Use the test copy's own stop instead, and tell your lead")

    def test_the_owners_words_wait_while_the_agent_works_or_its_input_line_holds_text(self):
        self.owner('open', 'suggest', 'Ask your lead first')
        self.pane_is(status='working', typed='half a message')
        self.ticks = [(self.clock[0] + 60, lambda: self.pane_is(status='idle')),
                      (self.clock[0] + 600, lambda: self.pane_is(typed=''))]
        self.window()
        self.assertEqual(self.sent(), ['From the owner, instead of docker stop kaijuflow-test: Ask your lead first'])
        self.assertGreaterEqual(self.clock[0], self.request['asked'] + 600)

    def test_the_owners_words_never_go_to_another_agent_in_that_pane(self):
        self.owner('open', 'suggest', 'Ask your lead first')
        self.pane_is(session='another-session')
        self.window()
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.events()[-1], 'not told')

    def test_suggest_with_no_words_lets_nothing_through(self):
        self.owner('open', 'suggest', '')
        self.window()
        self.assertEqual((self.allows(), self.sent(), self.events()[-1]), ([], [], 'no answer'))


if __name__ == '__main__':
    unittest.main()

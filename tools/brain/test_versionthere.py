"""Tests for the blank machine's test on the ThinkPad (#1301, spec #1273): `versiontest.py <number>` with a ThinkPad to reach.

The ThinkPad is a folder: a home of its own with a blank machine of its own (test_versiontest.py's stand-ins), and an `ssh` that starts
the line it is given there, passes on what goes to and fro, and loses the connection when a file says so. What reaches it, the line, the
environment and every byte, is kept. No test reaches the real ThinkPad, and no machine is started.
    python3 -I -m unittest discover -s tools/brain -p 'test_versionthere.py'
"""
import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import unittest

import test_versiontest as on_the_dell
import turns
from test_versiontest import MACHINE, versionfile

# The real ssh ends with 255 when it cannot connect or lost the connection, else with the program's own code. The program there does not
# end with it: it sees its input close, or, where the line went dead, nothing at all.
SSH = '''#!/usr/bin/python3 -I
import os, select, subprocess, sys, time
top = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pad = top + '/thinkpad'
with open(top + '/ssh-asked', 'a') as f:
    print(sys.argv[1:], dict(os.environ), file=f)
if os.path.exists(top + '/off'):
    print('ssh: connect to host 10.0.0.9 port 22: No route to host', file=sys.stderr)
    sys.exit(255)
line = ' '.join(sys.argv[sys.argv.index('me@10.0.0.9') + 1:])
def setting(name, usual):
    return open(f'{top}/{name}').read() if os.path.exists(f'{top}/{name}') else usual
env = {'HOME': pad + '/home', 'T': pad, 'PATH': pad + '/bin:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'TMPDIR': pad + '/tmp',
       'KF_STAND_IN_MEMINFO': pad + '/meminfo', 'KF_STAND_IN_KVM': pad + '/kvm', 'KF_STAND_IN_MINUTE': setting('minute', '3'),
       'KF_STAND_IN_SILENCE': setting('silence', '20')}
there = subprocess.Popen(['sh', '-c', line], env=env, cwd=pad + '/home', stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
to, back, open_ = there.stdin.fileno(), there.stdout.fileno(), [0, there.stdout.fileno()]
sent = open(top + '/sent', 'ab', 0)
def lost():
    print('Connection to 10.0.0.9 closed by remote host.', file=sys.stderr, flush=True)
    os._exit(255)
while True:
    if os.path.exists(top + '/cut'):  # the connection is closed at both ends
        lost()
    if os.path.exists(top + '/dead'):  # nothing comes through any more, and only this end knows
        if os.fork() == 0:
            for fd in (0, 1, 2):
                os.close(fd)
            time.sleep(60)
            os._exit(0)
        lost()
    for fd in select.select(open_, [], [], 0.05)[0]:
        data = os.read(fd, 65536)
        if fd == back:
            if not data:
                sys.exit(there.wait())
            for old, new in (line.split(' -> ') for line in setting('change', '').splitlines()):
                data = data.replace(old.encode(), new.encode())
            os.write(1, data)
        elif data:
            sent.write(data)
            try:
                os.write(to, data)
            except BrokenPipeError:
                pass
        else:
            open_.remove(0)
            there.stdin.close()
'''
# Read on systemd 259: `show` answers for a unit that is not there too ("inactive"), and `kill` without --kill-whom reaches all of it.
SYSTEMCTL = '''#!/bin/sh
[ "$1" = --user ] && shift
case "$*" in
  "-q is-active kf-test-machine") [ -e $T/on ];;
  "show --property=Version") echo Version=259;;
  "show --property=ActiveState --value kf-test-machine") [ -e $T/on ] && echo active || echo inactive;;
  "kill --signal=KILL kf-test-machine") echo killed >> $T/calls; rm -f $T/on;;
  *) echo "not known: $*" >&2; exit 1;;
esac
'''
WHOLE = ('run-inner', 'filter/filter.so', 'base/SHA256SUMS', 'seed/meta-data', 'qemu/usr/bin/qemu-system-x86_64', 'qemu/usr/bin/qemu-img')
ITS_OWN = ('login_key', 'seed/user-data', 'base/ubuntu.img')
PAUSE = 'echo "paused-here"\nwhile [ ! -e $T/go ]; do sleep 0.02; done\n'


class ThinkPadCase(on_the_dell.VersionTestCase):
    def setUp(self):
        super().setUp()
        for folder in ('thinkpad/home/kf-test-machine', 'thinkpad/bin', 'thinkpad/inside', 'thinkpad/tmp', 'home/.config/codename-kaiju'):
            os.makedirs(self.path(folder))
        os.symlink(self.path('releases'), self.path('thinkpad/releases'))  # the older Version's program reads its own there
        for top in ('home/kf-test-machine', 'thinkpad/home/kf-test-machine'):
            for name in (*WHOLE, *ITS_OWN, 'overlay/x', 'log/x'):
                os.makedirs(os.path.dirname(self.path(f'{top}/{name}')), exist_ok=True)
                self.write(f'{top}/{name}', name if name in WHOLE else f'{top}: {name}')
            os.chmod(self.path(f'{top}/login_key'), 0o600)
        for folder, programs in (('thinkpad/home/kf-test-machine', MACHINE), ('thinkpad/inside', on_the_dell.INSIDE)):
            for name, text in programs.items():
                self.write(f'{folder}/{name}', text)
        self.write('bin/ssh', SSH)
        self.write('thinkpad/bin/systemctl', SYSTEMCTL)
        self.write('thinkpad/kvm', '')
        self.write('thinkpad/meminfo', 'MemAvailable:    8388608 kB\n')
        self.write('meminfo', 'MemAvailable:    8388608 kB\n')
        self.write('home/.config/codename-kaiju/thinkpad.json', json.dumps(
            {'login': 'me@10.0.0.9', 'key': '~/.ssh/k', 'hostname': 'no computer of this name', 'checkout': 'kf'}))
        os.chmod(self.path('home/.config/codename-kaiju/thinkpad.json'), 0o600)
        self.release('0.1.1')
        self.signed_draft('0.1.2')

    def script(self, name, text):
        """A script of the machine's, changed on both computers: one that is another there is refused."""
        for top in ('home', 'thinkpad/home'):
            self.write(f'{top}/kf-test-machine/{name}', text)

    def read(self, name):
        try:
            with open(self.path(name), errors='replace') as f:
                return f.read()
        except FileNotFoundError:
            return ''

    def there(self):
        """The ThinkPad's machine's calls, in order."""
        return [line for line in self.read('thinkpad/calls').splitlines() if line.startswith(('start', 'stop', 'reset', 'killed'))]

    def progress(self):
        with open(os.path.join(self.kept('0.1.2'), 'progress.json')) as f:
            return json.load(f)

    def tool(self, *args):
        """`versiontest.py <args>` under way, its words to be read line by line."""
        p = subprocess.Popen([sys.executable, '-I', self.path('repo/tools/brain/versiontest.py'), *args], env={**self.env, 'GH_TOKEN': 'the owners'},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL, process_group=0)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        return p

    def until(self, p, words):
        said = ''
        for line in p.stdout:
            said += line
            if words in line:
                return said
        self.fail(f'it never said {words!r}:\n{said}')

    def rest(self, p):
        """(exit code, what it still said)"""
        said = p.stdout.read()
        self.assertNotIn('Traceback', said)
        return p.wait(timeout=30), said

    def soon(self, look, seconds=20):
        until = time.monotonic() + seconds
        while not look():
            self.assertLess(time.monotonic(), until, f'not in {seconds} seconds')
            time.sleep(0.05)

    def turn(self):
        """The one lock of every live check on the ThinkPad, as a check takes it: None while another has it."""
        return turns.grab(self.path(f'thinkpad/home/kaijuflow-notes/batches/{turns.LIVE}'), who='a live check of this test')

    def all_over_there(self):
        """The machine there is off, nothing of the test runs or is left there, and a live check may play."""
        self.soon(lambda: not os.path.exists(self.path('thinkpad/on')) and not os.listdir(self.path('thinkpad/tmp')))
        self.soon(lambda: not self.programs_there())
        lock = self.turn()
        self.assertTrue(lock)
        lock.close()

    def programs_there(self):
        """{'outer' or 'inner': pid} of the two that run the steps there."""
        found = {}
        for pid in filter(str.isdigit, os.listdir('/proc')):
            with contextlib.suppress(OSError):
                with open(f'/proc/{pid}/cmdline') as f:
                    if self.path('thinkpad/tmp') not in f.read():
                        continue
                with open(f'/proc/{pid}/stat') as f:
                    state, parent = f.read().rpartition(')')[2].split()[:2]
                if state != 'Z':
                    found[int(pid)] = int(parent)
        return {'inner' if parent in found else 'outer': pid for pid, parent in found.items()}


class WholeTest(ThinkPadCase):
    def test_the_whole_test_runs_there_and_its_record_is_written_here(self):
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        self.assertIn('runs on the ThinkPad', said)
        self.assertEqual([line for line in said.splitlines() if line.startswith('Passed')],
                         ['Passed: the update from 0.1.1', 'Passed: the forced failure from 0.1.1'])
        self.assertEqual(self.there(), ['reset', 'start'] * 2 + ['reset'])
        self.assertEqual(self.calls('start', 'stop', 'reset'), [])
        self.assertTrue(self.holds('0.1.2'), said)
        progress = self.progress()
        self.assertEqual((progress['status'], progress['computer'], progress['passed']),
                         ('done', 'the ThinkPad', ['the update from 0.1.1', 'the forced failure from 0.1.1']))
        self.assertIn('went back', self.read(os.path.join(self.kept('0.1.2'), 'the-forced-failure-from-0.1.1.log')))
        self.assertFalse(os.path.exists(self.path('thinkpad/home/.local')))
        self.all_over_there()
        self.assertNotIn('10.0.0.9', said)

    def test_no_key_password_or_setting_of_this_computer_goes_along(self):
        self.write('home/.local/share/kaijuflow-signed/a-key', 'the signing key')
        self.assertEqual(self.run_tool('0.1.2', env={'SOME_PASSWORD': 'hush', 'SSH_AUTH_SOCK': '/the/agent'})[0], 0)
        asked, sent = self.read('ssh-asked'), self.read('sent')
        self.assertIn('rescue.py', sent)
        self.assertIn('ForwardAgent=no', asked)
        for secret in ('the owners', 'GH_TOKEN', 'GITHUB_TOKEN', 'hush', 'the signing key', "the machine's password", 'kf-test-machine: login_key',
                       'kf-test-machine: seed/user-data', self.home):
            self.assertNotIn(secret, sent)
            if secret != self.home:
                self.assertNotIn(secret, asked)


class WayOutTest(ThinkPadCase):
    """Where the ThinkPad cannot start it, it says why and goes on on the Dell."""

    def goes_on_here(self, *words):
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        for w in (*words, 'So it runs on this computer'):
            self.assertIn(w, said)
        self.assertNotIn('10.0.0.9', said)
        self.assertEqual(self.there(), [])
        self.assertEqual(self.calls('start', 'stop', 'reset'), ['reset', 'start'] * 2 + ['reset'])
        self.assertTrue(self.holds('0.1.2'))
        self.assertEqual(self.progress()['computer'], 'this computer')

    def test_off_or_out_of_reach(self):
        self.write('off', '')
        self.goes_on_here('No route to host')

    def test_no_settings_to_reach_it(self):
        os.remove(self.path('home/.config/codename-kaiju/thinkpad.json'))
        self.goes_on_here('does not say how to reach the ThinkPad')

    def test_no_machine_there(self):
        shutil.rmtree(self.path('thinkpad/home/kf-test-machine'))
        self.goes_on_here('is not set up', 'start is missing')

    def test_a_machine_that_is_not_whole_is_never_started(self):
        top = 'thinkpad/home/kf-test-machine'

        def change(name, text='another'):
            return lambda: self.write(f'{top}/{name}', text)
        for words, spoil in (
                ('filter/filter.so is not the one of this computer', change('filter/filter.so')),
                ('run-inner is not the one of this computer', change('run-inner')),
                ('base/SHA256SUMS is not the one of this computer', change('base/SHA256SUMS')),
                ('qemu/usr/bin/qemu-img is missing', lambda: os.remove(self.path(f'{top}/qemu/usr/bin/qemu-img'))),
                ('password is missing', lambda: os.remove(self.path(f'{top}/password'))),
                ('seed/user-data is missing', lambda: os.remove(self.path(f'{top}/seed/user-data'))),
                ('base/*.img is missing', lambda: os.remove(self.path(f'{top}/base/ubuntu.img'))),
                ('overlay/ is missing', lambda: shutil.rmtree(self.path(f'{top}/overlay'))),
                ('login_key can be read by others', lambda: os.chmod(self.path(f'{top}/login_key'), 0o644)),
                ('stop may not be run', lambda: os.chmod(self.path(f'{top}/stop'), 0o644)),
                ('may not use', lambda: os.remove(self.path('thinkpad/kvm'))),
                ('systemd', change('../../bin/systemctl', '#!/bin/sh\nexit 1\n'))):
            with self.subTest(words):
                kept = self.path('kept')
                shutil.copytree(self.path('thinkpad'), kept, symlinks=True)
                spoil()
                p = self.tool('0.1.2')
                said = self.until(p, 'So it runs on this computer')
                p.terminate()
                self.assertIn(words, said + self.rest(p)[1])
                self.assertEqual(self.there(), [])
                shutil.rmtree(self.path('thinkpad'))
                os.rename(kept, self.path('thinkpad'))


class NotPassedTest(ThinkPadCase):
    """What the Dell did not hear whole is no pass, and no machine is left on there."""

    def pause_in(self, step):
        """The machine there waits in its start for `go`: in step 1 or 2."""
        self.script('start', MACHINE['start'].replace(
            '; echo on\n', f'; [ $(grep -c ^start $T/calls) = {step} ] || {{ echo on; exit; }}\n{PAUSE}echo on\n'))

    def not_passed(self, said, *words):
        for w in words:
            self.assertIn(w, said)
        self.assertNotIn('10.0.0.9', said)
        self.assertFalse(self.holds('0.1.2'), said)
        self.all_over_there()

    def test_a_step_that_does_not_pass_there(self):
        self.write('thinkpad/fault', 'settings not put back')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 1, said)
        log = os.path.join(self.kept('0.1.2'), 'the-forced-failure-from-0.1.1.log')
        self.not_passed(said, 'a settings folder was not kept', 'did not pass: the forced failure from 0.1.1. Do not publish it.', f'What happened: {log}')
        self.assertIn('what the laptop logged', self.read(log))
        self.assertEqual(self.there()[-1], 'stop')  # its disk kept
        self.assertEqual(self.progress()['status'], 'failed')
        self.assertEqual(self.calls('start', 'stop', 'reset'), [])  # never tried again here

    def test_a_connection_that_closes(self):
        self.pause_in(2)
        p = self.tool('0.1.2')
        self.until(p, 'paused-here')
        self.assertTrue(os.path.exists(self.path('thinkpad/on')))
        self.write('cut', '')
        code, said = self.rest(p)
        self.assertEqual(code, 1, said)
        self.not_passed(said, 'not passed', 'turns itself off')
        self.assertEqual(self.progress()['status'], 'stopped')
        # the same line again goes on where it was
        os.remove(self.path('cut'))
        self.script('start', MACHINE['start'])
        os.remove(self.path('thinkpad/calls'))
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        self.assertIn('Passed before: the update from 0.1.1', said)
        self.assertEqual(self.there(), ['reset', 'start', 'reset'])
        self.assertTrue(self.holds('0.1.2'))

    def test_a_line_that_goes_dead_unseen(self):
        self.write('silence', '2')
        self.pause_in(1)
        p = self.tool('0.1.2')
        self.until(p, 'paused-here')
        self.write('dead', '')
        code, said = self.rest(p)
        self.assertEqual(code, 1, said)
        self.assertTrue(os.path.exists(self.path('thinkpad/on')))
        self.not_passed(said, 'not passed')

    def test_the_dell_stopped_in_each_way(self):
        self.pause_in(1)
        for how in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
            with self.subTest(how):
                p = self.tool('0.1.2')
                self.until(p, 'paused-here')
                if how == signal.SIGINT:
                    os.killpg(p.pid, how)  # as a terminal gives Ctrl+C: to all that was started from it
                else:
                    p.send_signal(how)
                code, said = self.rest(p)
                self.assertNotEqual(code, 0)
                if how != signal.SIGKILL:
                    self.assertFalse(os.path.exists(self.path('thinkpad/on')), said)  # it waited to hear so
                    self.assertIn('is off', said)
                    self.assertEqual(self.progress()['status'], 'stopped')
                self.not_passed(said)
                os.remove(self.path('thinkpad/calls'))

    def test_either_program_there_killed(self):
        self.pause_in(1)
        for which in ('inner', 'outer'):
            with self.subTest(which):
                p = self.tool('0.1.2')
                self.until(p, 'paused-here')
                os.kill(self.programs_there()[which], signal.SIGKILL)
                code, said = self.rest(p)
                self.assertEqual(code, 1, said)
                self.soon(lambda: not os.path.exists(self.path('thinkpad/on')))
                self.assertFalse(self.holds('0.1.2'))
                self.soon(lambda: not self.programs_there())
                shutil.rmtree(self.path('thinkpad/tmp'))
                os.mkdir(self.path('thinkpad/tmp'))
                os.remove(self.path('thinkpad/calls'))
        self.all_over_there()

    def test_a_machine_that_does_not_stop_when_asked_is_switched_off(self):
        self.write('minute', '0.8')
        self.script('stop', '#!/bin/sh\necho stop >> $T/calls\nexec sleep 30\n')
        self.pause_in(1)
        p = self.tool('0.1.2')
        self.until(p, 'paused-here')
        self.write('cut', '')
        self.rest(p)
        self.soon(lambda: 'killed' in self.there())
        self.not_passed('')

    def test_an_answer_it_cannot_read(self):
        step = 'the forced failure from 0.1.1'
        for words, change in (('cannot read', '["tell", "passed" -> ["tell", "pas'),
                              ('cannot read', f'["tell", "running", "{step}" -> ["say", "running", "{step}"'),
                              ('cannot read', '["tell", "passed", "the update from 0.1.1" -> ["tell", "passed", "the update from 0.1.0"'),
                              ('another plan', '["done", " -> ["done", "0'),
                              ('may still be on', '["off", true] -> ["off", false]'),
                              ('broke off', '["done", -> ["say",')):
            with self.subTest(change):
                self.write('change', change)
                shutil.rmtree(self.kept('0.1.2'))
                self.signed_draft('0.1.2')
                code, said = self.run_tool('0.1.2')
                self.assertEqual(code, 1, said)
                self.not_passed(said, words)

    def test_a_machine_somebody_uses_there_is_left_alone(self):
        self.write('thinkpad/on', '')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 1, said)
        self.assertIn('someone may be using it', said)
        self.assertEqual(self.there(), [])
        self.assertTrue(os.path.exists(self.path('thinkpad/on')))


class TurnTest(ThinkPadCase):
    """Never beside a live check there, whichever starts first."""

    def test_a_check_that_plays_is_waited_for_and_one_started_meanwhile_waits(self):
        check = self.turn()
        p = self.tool('0.1.2')
        said = self.until(p, 'a live check of this test')
        self.assertIn('Waiting', said)
        self.assertEqual(self.there(), [])
        self.assertEqual(self.progress()['phase'], 'waiting for a live check')
        self.script('start', MACHINE['start'].replace('; echo on\n', f'\n{PAUSE}echo on\n'))
        check.close()
        self.until(p, 'paused-here')
        self.assertIsNone(self.turn())
        self.assertIn("the blank machine's test of 0.1.2", turns.holder(self.path(f'thinkpad/home/kaijuflow-notes/batches/{turns.LIVE}')))
        self.write('thinkpad/go', '')
        self.assertEqual(self.rest(p)[0], 0)
        self.all_over_there()

    def test_stopped_while_it_waits(self):
        check = self.turn()
        p = self.tool('0.1.2')
        self.until(p, 'a live check of this test')
        p.terminate()
        self.assertEqual(self.rest(p)[0], 1)
        self.soon(lambda: not self.programs_there())
        check.close()
        self.assertEqual(self.there(), [])
        self.all_over_there()

    def test_a_check_that_waits_and_so_keeps_the_machine_from_starting_goes_first(self):
        """`start` there refuses while a batchcheck.py started by hand is there, and that one waits for this test's turn."""
        self.write('thinkpad/check-plays', '')
        p = self.tool('0.1.2')
        self.until(p, 'goes first')
        taken = []
        self.soon(lambda: taken.append(self.turn()) or taken[-1])
        self.assertEqual([c for c in self.there() if c != 'reset'], ['start'])
        os.remove(self.path('thinkpad/check-plays'))
        taken[-1].close()
        code, said = self.rest(p)
        self.assertEqual(code, 0, said)
        self.assertTrue(self.holds('0.1.2'))
        self.all_over_there()


class RehearsalTest(ThinkPadCase):
    def test_it_rehearses_there_and_it_still_counts_for_nothing(self):
        folder = self.release('0.1.3')
        with open(os.path.join(folder, versionfile.FILE), 'rb') as f:
            signature = self.key.sign(f.read())
        with open(os.path.join(folder, versionfile.FILE + '.sig'), 'wb') as f:
            f.write(signature)
        code, said = self.run_tool('rehearse', '0.1.3')
        self.assertEqual(code, 0, said)
        self.assertIn('runs on the ThinkPad', said)
        self.assertIn('No pass record was written', said)
        self.assertEqual(self.there(), ['reset', 'start'] * 2 + ['reset'])
        self.assertFalse(os.path.exists(self.kept('0.1.3')))


if __name__ == '__main__':
    unittest.main()

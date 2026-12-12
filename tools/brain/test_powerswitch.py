"""Tests for powerswitch.py (#885): Power Test's switch, and the one window in which the owner answers: `off`, the yes to a
list, letting a line in. The letters are the cases the owner said yes to (H1, H2, H6, B1 to B3, B9): only the Tester changes them.

What is seen here is the switch's own program, with nothing of the guard or of the rest of Power Test there. What waits for the
rest (test_powertest.py): what the tools do with the switch (H1's other half, H3 to H5, H7), the builder that is refused without
a yes (B2 to B8), and the guard keeping agents out of the place and the program (B9's other half). By the owner's own hands,
once: the real window (R1, R2), because no stand-in shows whether a long list can be read to its end.

Everything around it is a stand-in, in a temporary home:
- `systemd-run` starts the window as systemd does: another process, with none of the environment it was asked from. There the
  programs the window uses are exchanged by RUNNER, as they are constants that no variable may set;
- `notify-send` and `zenity` are the owner: `self.owner(...)` says what they do. Seen in the real ones' help (notify-send, zenity
  4.2.1, 2026-12-12): `--action=NAME=Text` prints NAME when clicked; `--text-info --checkbox` has its OK only after the tick;
  `--extra-button` prints its own words and ends with 1; `--timeout` ends with 5; `--forms` prints its fields with `--separator`
  between (`|`). Nothing here waits for real: time is a number in a file.

    python3 -I -m unittest discover -s tools/brain -p 'test_powerswitch.py'
"""
import contextlib
import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

import ownerallow
import powerswitch

HERE = os.path.dirname(os.path.abspath(__file__))
PLACE = os.path.join(ownerallow.PLACE, 'powertest')  # the guard keeps agents out of ownerallow.PLACE
TYPED = os.path.join(HERE, 'fixtures', '2026-12-12-typed-powertest', 'user-prompt-submit.json')
START = 1797030300  # 2026-12-11 5:05 PM in Chicago
NOTHING = 'nothing changed, because'
OFF_SINCE = re.compile(r'off since .*\b5:05 PM')
TICK = 'I have read it to the end'

PROGRAM = '''#!{python} -I
import json, os, sys, time
home = {home!r}
owner = json.load(open(home + '/owner.json'))
def note(**what):
    with open(home + '/screen.jsonl', 'a') as f:
        f.write(json.dumps(what) + '\\n')
def given(name):
    """Every value of the option `name`, as `--name=value` or `--name value`."""
    args = sys.argv[1:]
    return [a[len(name) + 1:] for a in args if a.startswith(name + '=')] + [b for a, b in zip(args, args[1:]) if a == name]
'''
NOTIFY = PROGRAM + '''
note(what='notice', args=sys.argv[1:])
if owner['notice'] == 'away':
    time.sleep(60)
elif '--print-id' in sys.argv or '-p' in sys.argv:
    print(7)
if owner['notice'] == 'open':
    print(([a.partition('=')[0] for a in given('--action') + given('-A')] or [''])[0])
'''
ZENITY = PROGRAM + '''
args = sys.argv[1:]
text = ' '.join(given('--text'))
if '--text-info' in args:
    files = given('--filename')
    text += open(files[0]).read() if files else sys.stdin.read()
kind = next((a[2:] for a in args if a in ('--text-info', '--question', '--forms', '--entry', '--info', '--warning', '--error')), '?')
note(what='window', kind=kind, text=text, args=args, tick=given('--checkbox'), minutes=owner['minutes'])
if kind in ('info', 'warning', 'error'):
    sys.exit(0)
if any(int(t) <= owner['minutes'] * 60 for t in given('--timeout')):
    sys.exit(5)
answer = owner['answer']
if answer == 'change':
    if kind == 'forms':
        fields = [a.partition('=')[2] for a in args if a.startswith(('--add-entry=', '--add-multiline-entry='))]
        print((given('--separator') or ['|'])[0].join(owner['lines'] if 'line' in f.lower() else owner['words'] for f in fields))
        sys.exit(0)
    buttons = given('--extra-button')
    print(next((b for b in buttons if 'change' in b.lower()), 'no button to type a change'))
    sys.exit(1)
if answer == 'killed':
    os.kill(os.getpid(), 9)
if answer in ('yes', 'cannot be written'):
    if answer != 'yes':
        place = home + '/' + owner['place']
        for path in (place + '/switch.jsonl', place + '/yes', place):  # its subfolder for questions stays as it is
            if os.path.exists(path):
                os.chmod(path, 0o555 if os.path.isdir(path) else 0o444)
    sys.exit(0)
sys.exit({{'refuse': 1, 'close': 1, 'time ran out': 5}}.get(answer, 255))
'''
SYSTEMD_RUN = PROGRAM + '''
import subprocess
note(what='started', args=sys.argv[1:], env=sorted(os.environ))
if owner['service'] == 'down':
    sys.exit('Failed to connect to user scope bus')
args = sys.argv[1:]
while args and args[0].startswith('-'):
    args = args[2:] if args[0] in ('-u', '-p', '-E', '--unit', '--property', '--setenv', '--description') else args[1:]
if owner['service'] == 'dies':
    sys.exit(1)
if args[1:2] != ['-I'] or not os.path.isabs(args[2]) or args[3:4] != ['window'] or len(args) != 5:
    sys.exit('the window is started as <python> -I <full path>/powerswitch.py window <request>, not as ' + ' '.join(args))
clean = {{'HOME': home, 'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'TZ': 'America/Chicago'}}
sys.exit(subprocess.run([sys.executable, '-I', home + '/runner.py', *args[2:]], env=clean).returncode)
'''
# The window's process, its constants exchanged. A real wait for the owner ends at once here: with the owner away (or their
# minutes over the limit given) as if the limit had passed, and with no limit at all it is said on the screen's list.
RUNNER = '''
import importlib.util, json, os, subprocess, sys
home = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('powerswitch', sys.argv[1])
ps = importlib.util.module_from_spec(spec)
sys.modules['powerswitch'] = ps
spec.loader.exec_module(ps)
def exchange(ps):
    owner = json.load(open(home + '/owner.json'))
    for name, program in (('SYSTEMD_RUN', 'systemd-run'), ('NOTIFY', 'notify-send'), ('ZENITY', 'zenity'), ('GDBUS', 'gdbus')):
        getattr(ps, name)  # a constant of that name is there
        setattr(ps, name, home + '/bin/' + program)
    ps.now = lambda: float(open(home + '/clock').read())
    def sleep(seconds):
        at = ps.now() + seconds
        with open(home + '/clock', 'w') as f:
            f.write(str(at))
    ps.sleep = sleep
    real = subprocess.Popen.communicate
    def communicate(self, input=None, timeout=None):
        program = os.path.basename(self.args[0]) if isinstance(self.args, (list, tuple)) else ''
        waits = float('inf') if program == 'notify-send' and owner['notice'] == 'away' else owner['minutes'] * 60 if program == 'zenity' else 0
        if waits and timeout is not None and timeout <= waits:
            sleep(timeout)
            raise subprocess.TimeoutExpired(self.args, timeout)
        if waits == float('inf'):
            with open(home + '/screen.jsonl', 'a') as f:
                f.write(json.dumps({'what': 'the notice waits for ever'}) + '\\n')
            self.kill()
        done = real(self, input, timeout)
        if 0 < waits < float('inf'):
            sleep(waits)
        return done
    subprocess.Popen.communicate = communicate
if __name__ == '__main__':
    exchange(ps)
    sys.exit(ps.main(sys.argv[2:]))
'''

LIST = [{'id': 'line:L1', 'says': 'What you should see, 1: The lamp lights'}, {'id': 'line:L2', 'says': 'What you should see, 2: The bell still rings'},
        {'id': 'test:T1', 'says': 'Test T1: Press the button and look at the lamp'}, {'id': 'proof:T1:L1', 'says': 'Seen for a yes to line 1: the lamp is on'},
        {'id': 'downloads', 'says': 'Downloads: none'}]


class SwitchCase(unittest.TestCase):
    """A temporary home with the stand-ins; the owner opens the notice and says yes, unless `self.owner` says otherwise."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='powerswitch-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        self.addCleanup(self.writable)
        self.place = os.path.join(self.home, *PLACE.split('/')[1:])
        os.makedirs(f'{self.home}/bin')
        for name, text in (('notify-send', NOTIFY), ('zenity', ZENITY), ('systemd-run', SYSTEMD_RUN), ('gdbus', PROGRAM)):
            self.program(f'{self.home}/bin/{name}', text.format(python=sys.executable, home=self.home))
        with open(f'{self.home}/runner.py', 'w') as f:
            f.write(RUNNER)
        self.clock(START)
        self.owner()
        env = unittest.mock.patch.dict(os.environ, {'HOME': self.home, 'TZ': 'America/Chicago'})
        env.start()
        for screen in 'DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR':
            os.environ.pop(screen, None)  # so that a program called past its constant still finds no screen of the owner's
        time.tzset()
        self.addCleanup(time.tzset)
        self.addCleanup(env.stop)
        for name, value in (('SYSTEMD_RUN', f'{self.home}/bin/systemd-run'), ('NOTIFY', f'{self.home}/bin/notify-send'),
                            ('ZENITY', f'{self.home}/bin/zenity'), ('GDBUS', f'{self.home}/bin/gdbus'),
                            ('now', self.time), ('sleep', lambda seconds: self.clock(self.time() + seconds))):
            patch = unittest.mock.patch.object(powerswitch, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def program(self, path, text):
        with open(path, 'w') as f:
            f.write(text)
        os.chmod(path, 0o755)

    def writable(self):
        for folder, _, files in os.walk(self.home):
            os.chmod(folder, 0o755)

    def clock(self, at):
        with open(f'{self.home}/clock', 'w') as f:
            f.write(str(at))

    def time(self):
        with open(f'{self.home}/clock') as f:
            return float(f.read())

    def owner(self, answer='yes', notice='open', minutes=0, words='', lines='', service='up'):
        """What the owner does: `notice` open or away; `answer` yes, refuse, close, change (with `words` for `lines`), ...;
        the window open for `minutes` before it."""
        with open(f'{self.home}/owner.json', 'w') as f:
            json.dump({'answer': answer, 'notice': notice, 'minutes': minutes, 'words': words, 'lines': lines, 'service': service,
                       'place': os.path.relpath(self.place, self.home)}, f)

    def screen(self, what='window'):
        """What came on the owner's screen, in its order: the windows, the notices, or what systemd was asked to start."""
        try:
            with open(f'{self.home}/screen.jsonl') as f:
                return [one for one in map(json.loads, f) if one['what'] == what]
        except FileNotFoundError:
            return []

    def window(self):
        """The one window that came."""
        self.assertEqual(len(self.screen()), 1, 'one window comes on the owner\'s screen')
        return self.screen()[0]

    def say(self, *argv, stdin=''):
        """What `powertest <argv>` prints."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), unittest.mock.patch('sys.stdin', io.StringIO(stdin)):
            powerswitch.main(list(argv))
        return out.getvalue()

    def last(self, *argv, stdin=''):
        return (self.say(*argv, stdin=stdin).strip().splitlines() or [''])[-1]

    def file(self, *name):
        return os.path.join(self.place, *name)

    def write(self, text, *name):
        os.makedirs(os.path.dirname(self.file(*name)), exist_ok=True)
        with open(self.file(*name), 'w') as f:
            f.write(text)

    def ask_yes(self, parts=LIST, **more):
        return powerswitch.ask('yes', ticket=900, branch='lamp-900', title='The lamp', parts=copy.deepcopy(parts), **more)

    def kept(self, ticket=900, branch='lamp-900'):
        """The owner's answers kept for a change, as its file in their own place holds them."""
        try:
            with open(self.file('yes', f'{ticket}-{branch}.jsonl')) as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []


class WhichItIsTest(SwitchCase):
    """H1: ask which it is."""

    def test_off_says_since_when(self):
        self.say('off')
        self.clock(START + 7200)
        self.assertRegex(self.last(), OFF_SINCE)
        state = powerswitch.state()
        self.assertEqual((state['on'], state['why']), (False, ''))
        self.assertEqual(state['since'], '2026-12-11T23:05:00Z')

    def test_on(self):
        self.say('off')
        self.say('on')
        self.assertRegex(self.last(), r'\bis on\b')
        self.assertEqual({k: powerswitch.state()[k] for k in ('on', 'why')}, {'on': True, 'why': ''})

    def test_a_missing_switch_is_on_and_says_it_is_missing(self):
        self.assertRegex(self.last(), r'\bon\b.*missing')
        self.assertEqual({k: powerswitch.state()[k] for k in ('on', 'why')}, {'on': True, 'why': 'missing'})
        self.say('off')
        os.remove(self.file('switch.jsonl'))  # once there, then gone
        self.assertRegex(self.last(), r'\bon\b.*missing')

    def test_a_switch_that_cannot_be_read_is_on_and_says_so(self):
        self.say('off')
        with open(self.file('switch.jsonl')) as f:
            good = f.read()
        for what, text in (('empty', ''), ('no JSON', 'off\n'), ('cut off in its last line', good + good[:-9]), ('not a yes or no', good.replace('false', '"maybe"')),
                           ('a line that is no entry', good + '7\n')):
            with self.subTest(what):
                self.write(text, 'switch.jsonl')
                self.assertRegex(self.last(), r"\bon\b.*can't be read")
                self.assertEqual({k: powerswitch.state()[k] for k in ('on', 'why')}, {'on': True, 'why': 'broken'})
        os.remove(self.file('switch.jsonl'))
        os.mkdir(self.file('switch.jsonl'))
        self.assertRegex(self.last(), r"\bon\b.*can't be read")

    def test_asking_changes_nothing_and_opens_nothing(self):
        self.say()
        self.assertFalse(os.path.exists(self.file('switch.jsonl')))
        self.say('off')
        with open(self.file('switch.jsonl')) as f:
            before = f.read()
        shown = len(self.screen())
        self.say()
        with open(self.file('switch.jsonl')) as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(len(self.screen()), shown)

    def test_whether_it_was_off_at_a_time(self):
        """What H7 goes by: when GitHub says a pull request was opened."""
        self.say('off')  # 5:05 PM, the first time
        self.clock(START + 3600)
        self.say('on')
        self.clock(START + 7200)
        self.say('off')
        for when, was in (('2026-12-11T23:30:00Z', True), ('2026-12-12T00:30:00Z', False), ('2026-12-12T02:00:00Z', True),
                          ('2026-12-07T03:32:36Z', True),  # before Power Test was there
                          ('', None), (None, None), ('yesterday', None)):
            with self.subTest(when):
                self.assertIs(powerswitch.was_off(when), was)
        self.write('off\n', 'switch.jsonl')
        self.assertIsNone(powerswitch.was_off('2026-12-11T23:30:00Z'))
        os.remove(self.file('switch.jsonl'))
        self.assertIsNone(powerswitch.was_off('2026-12-11T23:30:00Z'))


class OffAndOnTest(SwitchCase):
    """H2: the owner types `off`, then `on`. The answer is read back from the switch."""

    def setUp(self):
        super().setUp()
        self.say('on')  # it is there, and on
        self.assertEqual(self.screen(), [])  # `on` asks nothing

    def assert_still_on(self, said, reason):
        self.assertIn(NOTHING, said)
        self.assertRegex(said.split(NOTHING, 1)[1], reason)
        self.assertNotIn('off since', said)
        self.assertEqual({k: powerswitch.state()[k] for k in ('on', 'why')}, {'on': True, 'why': ''})

    def test_no_click(self):
        self.owner(notice='away')
        self.assert_still_on(self.last('off'), r'(?i)no answer')
        self.assertEqual(self.screen(), [])  # nobody opened the window

    def test_refuse(self):
        self.owner('refuse')
        self.assert_still_on(self.last('off'), r'(?i)refuse')

    def test_allow_but_it_cannot_be_written(self):
        if os.geteuid() == 0:
            self.skipTest('root can write anywhere, so a switch that cannot be written is not made here')
        self.owner('cannot be written')
        self.assert_still_on(self.last('off'), r'(?i)writ')

    def test_the_window_does_not_come(self):
        for service in 'down', 'dies':
            with self.subTest(service):
                self.owner(service=service)
                self.assert_still_on(self.last('off'), r'(?i)window')

    def test_allow_then_on(self):
        said = self.last('off')
        self.assertRegex(said, OFF_SINCE)
        self.assertNotIn(NOTHING, said)
        self.assertEqual(len(self.screen('notice')), 1)
        self.assertEqual(len(self.screen()), 1)
        self.assertIs(powerswitch.state()['on'], False)
        self.assertRegex(self.last('on'), r'\bis on\b')
        self.assertIs(powerswitch.state()['on'], True)
        self.assertEqual(len(self.screen()), 1)  # only `off` asks

    def test_on_that_cannot_be_written_is_not_said_to_be_on(self):
        if os.geteuid() == 0:
            self.skipTest('root can write anywhere, so a switch that cannot be written is not made here')
        self.say('off')
        os.chmod(self.file('switch.jsonl'), 0o444)
        os.chmod(self.place, 0o555)
        said = self.last('on')
        self.assertIn(NOTHING, said)
        self.assertIs(powerswitch.state()['on'], False)

    def test_as_typed_in_a_session(self):
        """`/powertest off` as Claude Code hands it to a hook on typed text (captured), given to `powertest typed`."""
        with open(TYPED) as f:
            payload = json.load(f)
        self.assertEqual(payload['prompt'], '/powertest off')
        self.owner('refuse')
        self.assertIn(NOTHING, self.last('typed', stdin=json.dumps(payload)))
        self.owner()
        self.assertRegex(self.last('typed', stdin=json.dumps(payload)), OFF_SINCE)
        self.assertRegex(self.last('typed', stdin=json.dumps({**payload, 'prompt': '/powertest'})), OFF_SINCE)
        self.assertRegex(self.last('typed', stdin=json.dumps({**payload, 'prompt': '/powertest on'})), r'\bis on\b')

    def test_anything_else_typed_does_nothing_and_says_nothing(self):
        with open(TYPED) as f:
            payload = json.load(f)
        for prompt in ('turn it off', 'what does /powertest off do?', '/powertest offline', '/powertester off', 'Say:\n/powertest off', ''):
            with self.subTest(prompt):
                self.assertEqual(self.say('typed', stdin=json.dumps({**payload, 'prompt': prompt})), '')
        self.assertEqual(self.say('typed', stdin='not JSON'), '')
        self.assertEqual(self.screen('started'), [])
        self.assertIs(powerswitch.state()['on'], True)


class WithoutTheGuardTest(SwitchCase):
    """H6: the guard is broken; the switch's program lies alone in an empty folder."""

    def setUp(self):
        super().setUp()
        for folder in (f'{self.home}/code/KaijuFlow/tools/brain', f'{self.home}/alone'):
            os.makedirs(folder)
        with open(f'{self.home}/code/KaijuFlow/tools/brain/guard.py', 'w') as f:
            f.write('def (\n')
        self.alone = shutil.copy(os.path.join(HERE, 'powerswitch.py'), f'{self.home}/alone/powerswitch.py')

    def run_alone(self, *argv):
        """The lone program as the owner's own command runs it: another process, only Python's own modules to be found."""
        done = subprocess.run([sys.executable, '-I', f'{self.home}/runner.py', self.alone, *argv], capture_output=True, text=True,
                              timeout=60, cwd=f'{self.home}/alone', env={'HOME': self.home, 'PATH': '/usr/bin:/bin', 'TZ': 'America/Chicago'})
        self.assertNotIn('Traceback', done.stderr)
        return (done.stdout.strip().splitlines() or [''])[-1]

    def test_off_without_an_agent_or_the_guard(self):
        self.assertEqual(os.listdir(f'{self.home}/alone'), ['powerswitch.py'])
        self.assertRegex(self.run_alone('off'), OFF_SINCE)
        self.assertEqual(len(self.screen()), 1)
        self.assertIs(powerswitch.state()['on'], False)
        self.assertRegex(self.run_alone(), OFF_SINCE)

    def test_the_owners_command(self):
        """`powertest` in ~/.local/bin is a link to this repo's `tools/brain/powertest`, as `kf-agent`'s is."""
        os.makedirs(f'{self.home}/.local/bin')
        os.symlink(os.path.join(HERE, 'powertest'), f'{self.home}/.local/bin/powertest')
        done = subprocess.run([f'{self.home}/.local/bin/powertest'], capture_output=True, text=True, timeout=60, cwd=self.home,
                              env={'HOME': self.home, 'PATH': f'{os.path.dirname(sys.executable)}:/usr/bin:/bin'})
        self.assertRegex(done.stdout, r'\bon\b.*missing', done.stderr)


class TheWindowTest(SwitchCase):
    """B1 to B3 and the window's part of B5, B7, E6 and G1: what the owner sees, and what is kept of their answer."""

    def test_the_whole_list_the_unsolved_first(self):  # B1
        got = self.ask_yes(open=['Nobody knows yet whether the lamp gets warm'])
        self.assertEqual(got['answer'], 'yes')
        window = self.window()
        text = window['text']
        for words in ('900', 'The lamp', 'Nobody knows yet whether the lamp gets warm', *(p['says'] for p in LIST)):
            self.assertIn(words, text)
        places = [text.index('whether the lamp gets warm'), *(text.index(p['says']) for p in LIST)]
        self.assertEqual(places, sorted(places))
        self.assertEqual((window['kind'], len(window['tick'])), ('text-info', 1))  # the window that scrolls, and waits for the tick
        self.assertIn(TICK, window['tick'][0])
        notice, = self.screen('notice')
        self.assertIn('900', ' '.join(notice['args']))

    def test_nothing_unsolved_is_not_said_to_be(self):
        self.ask_yes(open=['the odd one'])
        self.ask_yes()
        self.assertEqual(len(self.screen()), 2)
        with_one, without = (w['text'] for w in self.screen())
        self.assertIn('the odd one', with_one)
        self.assertNotIn(with_one.split('the odd one')[0].strip().splitlines()[-1], without)

    def test_the_yes_is_kept_with_what_the_window_showed(self):
        self.ask_yes(open=['the odd one'])
        self.assertEqual(len(self.kept()), 1, 'the yes is in the file of its change')
        kept, = self.kept()
        self.assertEqual((kept['kind'], kept['at'][:10], kept['open']), ('yes', '2026-12-11', ['the odd one']))
        self.assertEqual([(p['id'], p['says']) for p in kept['parts']], [(p['id'], p['says']) for p in LIST])
        self.assertEqual(self.kept(901), [])
        self.assertEqual(self.kept(branch='lamp-900-b'), [])

    def test_a_branch_with_a_slash_has_a_file_too(self):
        powerswitch.ask('yes', ticket=900, branch='fix/lamp', title='The lamp', parts=LIST)
        self.assertEqual(len(self.kept(branch='fix-lamp')), 1)

    def test_what_is_not_a_yes(self):  # B2
        for answer, told in (('refuse', 'refused'), ('close', 'refused'), ('time ran out', 'no answer'), ('killed', 'failed'), ('something else', 'failed')):
            with self.subTest(answer):
                self.owner(answer)
                self.assertEqual(self.ask_yes()['answer'], told)
                self.assertEqual(self.kept(), [])
        for service in 'down', 'dies':
            with self.subTest(service):
                self.owner(service=service)
                self.assertEqual(self.ask_yes()['answer'], 'failed')
                self.assertEqual(self.kept(), [])
        os.remove(f'{self.home}/bin/zenity')
        self.owner()
        self.assertEqual(self.ask_yes()['answer'], 'failed')
        self.assertEqual(self.kept(), [])

    def test_a_missed_notice_is_told(self):  # B3
        self.owner(notice='away')
        got = self.ask_yes()
        self.assertEqual(got['answer'], 'no answer')
        self.assertEqual(got['at'], '2026-12-11T23:05:00Z')  # when the owner was asked
        self.assertEqual((self.screen(), self.kept()), ([], []))
        self.assertEqual(self.screen('the notice waits for ever'), [])
        self.assertGreaterEqual(self.time() - START, 30 * 60)  # today's window gives the notice as long

    def test_the_window_stays_while_the_owner_reads(self):  # B3
        self.owner(minutes=10)
        self.assertEqual(self.ask_yes()['answer'], 'yes')
        self.assertEqual(len(self.kept()), 1)
        self.assertGreaterEqual(self.time() - START, 10 * 60)

    def test_only_what_changed_as_it_was_and_as_it_is(self):  # B5, B7
        self.ask_yes(parts=[{'id': 'line:L1', 'was': 'What you should see, 1: The lamp lights', 'says': 'What you should see, 1: The lamp lights at once'}])
        text = self.window()['text']
        self.assertRegex(text, r'(?is)\bwas\b.*The lamp lights\n.*\bnow\b.*The lamp lights at once')
        self.assertNotIn('bell', text)
        self.assertEqual([p['id'] for k in self.kept() for p in k['parts']], ['line:L1'])

    def test_a_change_typed_in_the_window_is_no_yes(self):  # B5
        self.owner('change', words='It must light within a second', lines='1')
        got = self.ask_yes()
        self.assertEqual((got['answer'], got['words'], got['lines']), ('change', 'It must light within a second', '1'))
        self.assertNotIn('yes', [k['kind'] for k in self.kept()])
        self.assertEqual([w['kind'] for w in self.screen()], ['text-info', 'forms'])

    def test_a_change_with_no_words_is_no_answer(self):
        self.owner('change', words='  ', lines='1')
        self.assertEqual(self.ask_yes()['answer'], 'no answer')
        self.assertEqual(self.kept(), [])

    def test_letting_a_line_in_is_said_so_and_is_no_yes(self):  # G1
        got = powerswitch.ask('let-in', ticket=900, branch='lamp-900', title='The lamp', parts=[{'id': 'line:L2', 'says': 'What you should see, 2: The bell still rings'}])
        self.assertEqual(got['answer'], 'yes')
        self.assertEqual([(k['kind'], [p['id'] for p in k['parts']]) for k in self.kept()], [('let-in', ['line:L2'])])
        self.assertRegex(self.window()['text'], r'(?i)not checked')

    def test_a_yes_that_cannot_be_kept_is_no_yes(self):
        if os.geteuid() == 0:
            self.skipTest('root can write anywhere')
        os.makedirs(self.file('yes'))
        self.owner('cannot be written')
        self.assertEqual(self.ask_yes()['answer'], 'failed')
        self.assertEqual(self.kept(), [])


class NobodyElsesWindowTest(SwitchCase):
    """B9: a false window program first in line, and what an agent's own settings could change."""

    def test_the_programs_are_the_systems_own_by_their_full_paths(self):
        for patch in ('SYSTEMD_RUN', 'NOTIFY', 'ZENITY', 'GDBUS'):
            with self.subTest(patch):
                written = subprocess.run([sys.executable, '-I', '-c', 'import sys; sys.path.insert(0, sys.argv[1]); import powerswitch; '
                                          'print(getattr(powerswitch, sys.argv[2]))', HERE, patch], capture_output=True, text=True,
                                         env={'HOME': self.home, 'PATH': f'{self.home}/false', patch: f'{self.home}/false/zenity'}).stdout.strip()
                self.assertRegex(written, r'^/usr/bin/[\w-]+$')

    def test_a_false_program_first_in_line_is_never_used(self):
        os.makedirs(f'{self.home}/false')
        for name in 'zenity', 'notify-send', 'systemd-run', 'gdbus', 'python3', 'env', 'sh':
            self.program(f'{self.home}/false/{name}', f'#!/bin/sh\necho {name} >> "{self.home}/used"\nexit 0\n')
        self.owner('refuse')
        with unittest.mock.patch.dict(os.environ, PATH=f'{self.home}/false:{os.environ["PATH"]}', DISPLAY=':66', WAYLAND_DISPLAY='theirs',
                                      ZENITY=f'{self.home}/false/zenity', PYTHONPATH=f'{self.home}/false'):
            self.assertEqual(self.ask_yes()['answer'], 'refused')
        self.assertFalse(os.path.exists(f'{self.home}/used'))
        started, = self.screen('started')
        words = ' '.join(started['args'])
        for theirs in ('false', ':66', 'theirs', '--setenv', '-E'):
            self.assertNotIn(theirs, words)
        self.assertEqual(len(self.kept()), 0)

    def test_a_request_changed_on_its_way_gains_nothing(self):
        """The yes holds what the window showed, so a list held against it is what the owner saw (B4, B7)."""
        self.ask_yes(parts=[{'id': 'line:L1', 'says': 'Something easier'}])
        self.assertEqual(len(self.kept()), 1, 'the yes is in the file of its change')
        kept, shown = self.kept()[0], self.window()['text']
        for part in kept['parts']:
            self.assertIn(part['says'], shown)


class SeenByTakingOutTest(SwitchCase):
    def test_the_window_is_started_with_the_systems_own_python(self):  # B9: a false python3 first in line
        self.owner('refuse')
        self.ask_yes()
        started, = self.screen('started')
        program = started['args'][started['args'].index('-I') - 1]
        self.assertRegex(program, r'^/usr/bin/python3[\d.]*$')

    def test_allow_counts_when_the_one_who_asked_is_gone(self):  # H2, B3: Esc in the session, a closed terminal
        with open(f'{self.home}/bin/systemd-run') as f:
            text = f.read()
        self.program(f'{self.home}/bin/systemd-run', text.replace('clean = {', 'os.kill(os.getppid(), 9)\nclean = {', 1))
        ended = subprocess.run([sys.executable, '-I', f'{self.home}/runner.py', os.path.join(HERE, 'powerswitch.py'), 'off'], timeout=60,
                               capture_output=True, env={'HOME': self.home, 'PATH': '/usr/bin:/bin', 'TZ': 'America/Chicago'}).returncode
        self.assertEqual(ended, -9, 'the one who asked was stopped before the window came')
        end = time.monotonic() + 20
        while powerswitch.state()['on'] and time.monotonic() < end:
            time.sleep(0.05)
        self.assertIs(powerswitch.state()['on'], False, 'the owner pressed Allow, and the switch is off')

    def test_a_notice_closed_without_a_click_opens_no_window(self):  # H2, B3
        self.owner(notice='closed')
        self.assertEqual(self.ask_yes()['answer'], 'no answer')
        self.assertEqual((self.screen(), self.kept()), ([], []))

    def test_a_second_yes_keeps_the_first(self):  # B5, B7: the yes to a change stands beside the yes to the whole list
        self.ask_yes()
        self.ask_yes(parts=[{'id': 'line:L1', 'was': LIST[0]['says'], 'says': 'What you should see, 1: The lamp lights at once'}])
        self.assertEqual([len(k['parts']) for k in self.kept()], [len(LIST), 1])

    def test_a_line_taken_out_or_put_in_is_said_so(self):  # B7
        self.ask_yes(parts=[{'id': 'line:L2', 'was': LIST[1]['says'], 'says': ''}, {'id': 'line:L3', 'was': '', 'says': 'What you should see, 3: The door opens'}])
        text = self.window()['text']
        self.assertRegex(text, r'(?is)The bell still rings.*taken out.*not there.*The door opens')

    def test_the_tickets_own_number_not_only_the_branchs(self):  # B1: the window shows the branch lamp-900 too
        powerswitch.ask('yes', ticket=901, branch='lamp', title='The lamp', parts=LIST)
        self.assertIn('#901', self.window()['text'])


if __name__ == '__main__':
    unittest.main()

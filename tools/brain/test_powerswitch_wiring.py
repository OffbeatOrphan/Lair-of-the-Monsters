"""Tests for how the owner's typed `/powertest` reaches the switch (#885), and that each way it can break leaves them able to
turn it off. The switch and its window themselves: test_powerswitch.py, whose stand-ins these use (no window comes, and the
home is a temporary one). Nothing here sends `off` through the hook to the real program: that one would ask the real systemd.

    python3 -I -m unittest discover -s tools/brain -p 'test_powerswitch_wiring.py'
"""
import errno
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
import unittest.mock

import powerswitch
from test_powerswitch import HERE, OFF_SINCE, START, TYPED, SwitchCase

SETTINGS = os.path.join(HERE, '..', '..', '.claude', 'settings.json')
OFF = '{"at": "2026-12-11T20:00:00Z", "on": false}\n'
ON = '{"at": "2026-12-11T23:05:00Z", "on": true}\n'  # 5:05 PM
ASKED = '2026-12-11T23:30:00Z'  # 5:30 PM, when it was on


class BrokenSwitchTest(SwitchCase):
    """`off` works whatever state the switch's file is in."""

    def test_off_mends_a_switch_that_cannot_be_read(self):
        for what, text in (('empty', ''), ('no JSON', 'off\n'), ('cut off', OFF + OFF[:-9]), ('not text', OFF + '\udcff\n')):
            with self.subTest(what):
                os.makedirs(self.place, exist_ok=True)
                with open(self.file('switch.jsonl'), 'w', encoding='utf-8', errors='surrogateescape') as f:
                    f.write(text)
                self.assertEqual(powerswitch.state()['why'], 'broken')
                self.assertRegex(self.last('off'), OFF_SINCE)

    def test_off_mends_a_folder_or_a_locked_file_in_its_place(self):
        os.makedirs(self.file('switch.jsonl', 'x'))
        self.assertRegex(self.last('off'), OFF_SINCE)
        self.say('on')
        os.chmod(self.file('switch.jsonl'), 0)
        if os.geteuid() != 0:
            self.assertEqual(powerswitch.state()['why'], 'broken')
        self.assertRegex(self.last('off'), OFF_SINCE)

    def test_what_could_be_read_is_kept_and_the_broken_file_too(self):
        broken = OFF + '{"at": "2026-12-11T21:0'  # what was cut off can't be told: from there on it counts as on
        self.write(broken, 'switch.jsonl')
        self.say('off')
        self.assertIs(powerswitch.was_off('2026-12-11T22:00:00Z'), False)
        self.assertIs(powerswitch.was_off('2026-12-11T23:30:00Z'), True)
        aside, = [n for n in os.listdir(self.place) if n.startswith('switch.jsonl.')]
        with open(self.file(aside)) as f:
            self.assertEqual(f.read(), broken)

    def test_off_when_it_is_off_asks_nothing_and_keeps_since_when(self):
        self.say('off')
        self.clock(START + 7200)
        self.assertRegex(self.last('off'), OFF_SINCE)
        self.assertEqual(len(self.screen()), 1)


class ByHandTest(SwitchCase):
    """When no window can come, the switch says what the owner types instead, and that works."""

    def by_hand(self):
        said = self.say('off')
        self.assertIn('nothing changed, because', said.splitlines()[-1])
        line, = [one for one in said.splitlines() if one.startswith('mkdir ')]
        subprocess.run(['/bin/sh', '-c', line], check=True, timeout=30, env={'HOME': self.home, 'PATH': '/usr/bin:/bin'})
        self.assertRegex(self.last(), OFF_SINCE)

    def test_the_window_program_is_missing(self):
        os.remove(f'{self.home}/bin/zenity')
        for what, text in (('no switch', None), ('on', OFF.replace('false', 'true')), ('cut off', OFF[:-9])):
            with self.subTest(what):
                if text:
                    self.write(text, 'switch.jsonl')
                self.by_hand()

    def test_the_place_cannot_be_written(self):
        if os.geteuid() == 0:
            self.skipTest('root can write anywhere')
        self.say('on')
        os.makedirs(self.file('asks'))
        os.chmod(self.file('switch.jsonl'), 0o444)
        for folder in self.file('asks'), self.place:
            os.chmod(folder, 0o555)
        self.assertRegex(self.last('off'), r'could not be written \(Permission denied: .*powertest')
        self.by_hand()

    def test_a_refusal_says_nothing_of_it(self):
        self.owner('refuse')
        self.assertEqual(len(self.say('off').splitlines()), 1)

    def test_no_screen_is_not_called_a_refusal(self):
        """zenity 4.2.1 with no screen to reach, seen on 2026-12-11: these words, and it ends with 1 as a refusal does."""
        self.program(f'{self.home}/bin/zenity', '#!/bin/sh\necho "(zenity:7): Gtk-WARNING **: Failed to open display" >&2\nexit 1\n')
        self.assertRegex(self.last('off'), 'because the window did not come')
        self.assertEqual(self.ask_yes()['answer'], 'failed')


class MendedSwitchTest(SwitchCase):
    """A mended switch doesn't forget that it was on: what can't be read counts as on, however it is turned (H7)."""

    LOST = (('empty', ''), ('its only line cut off', ON[:-9]), ('a line cut off after a good one', ON + OFF[:-9]),
            ('off, on, then a line cut off', OFF + ON + OFF[:-9]), ('the first line lost', 'x\n' + ON.replace('23:05', '23:45')),
            ('locked', ON), ('a folder', None))

    def turn(self, way):
        """Turns it the `way` the owner would; the program is the same each time, and the clock too."""
        if way != 'by hand':
            return self.say(way)
        os.rename(f'{self.home}/bin/zenity', f'{self.home}/bin/gone')
        said = self.say('off')
        os.rename(f'{self.home}/bin/gone', f'{self.home}/bin/zenity')
        line, = [one for one in said.splitlines() if one.startswith('mkdir ')]
        done = subprocess.run(['/bin/sh', '-c', line], capture_output=True, text=True, timeout=30,
                              env={'HOME': self.home, 'PATH': '/usr/bin:/bin'})
        self.assertEqual((done.returncode, done.stderr), (0, ''), line)

    def lost(self, what, text):
        self.writable()
        shutil.rmtree(self.place, True)
        if text is None:
            os.makedirs(self.file('switch.jsonl', 'x'))
        else:
            self.write(text, 'switch.jsonl')
        if what == 'locked':
            os.chmod(self.file('switch.jsonl'), 0)

    def test_the_time_it_was_on_stays_on(self):
        if os.geteuid() == 0:
            self.skipTest('root can read anything, so a locked switch is not made here')
        self.clock(START + 7200)
        for what, text in self.LOST:
            held = {}
            for way in 'off', 'on', 'by hand':
                with self.subTest(what, way=way):
                    self.lost(what, text)
                    self.assertEqual(powerswitch.state()['why'], 'broken')
                    self.turn(way)
                    self.assertEqual({k: powerswitch.state()[k] for k in ('on', 'why')}, {'on': way == 'on', 'why': ''})
                    self.assertIs(powerswitch.was_off(ASKED), False)
                    self.assertIs(powerswitch.was_off('2026-12-12T02:00:00Z'), way != 'on')
                    with open(self.file('switch.jsonl')) as f:
                        held[way] = f.read()
                    aside, = [n for n in os.listdir(self.place) if n.startswith('switch.jsonl.')]
                    if text is not None:
                        os.chmod(self.file(aside), 0o600)
                        with open(self.file(aside)) as f:
                            self.assertEqual(f.read(), text)
            with self.subTest(what, way='by hand as by the window'):
                self.assertEqual(held.get('by hand'), held.get('off'))

    def test_a_missing_switch_stays_one_that_was_not_there_yet(self):
        for way in 'off', 'by hand':
            with self.subTest(way):
                shutil.rmtree(self.place, True)
                self.turn(way)
                self.assertIs(powerswitch.was_off('2026-12-11T22:00:00Z'), True)

    def test_by_hand_keeps_the_lines_of_a_good_switch(self):
        self.write(OFF + ON, 'switch.jsonl')
        self.turn('by hand')
        with open(self.file('switch.jsonl')) as f:
            self.assertEqual(f.read(), OFF + ON + OFF.replace('20:00', '23:05'))

    def test_a_full_disk_loses_nothing(self):
        broken = OFF + ON + OFF[:-9]
        self.write(broken, 'switch.jsonl')
        with unittest.mock.patch.object(os, 'fsync', side_effect=OSError(errno.ENOSPC, 'No space left on device')):
            self.assertRegex(self.last('on'), 'nothing changed, because .*No space left')
        self.assertEqual(os.listdir(self.place), ['switch.jsonl'])
        with open(self.file('switch.jsonl')) as f:
            self.assertEqual(f.read(), broken)
        self.clock(START + 7200)
        self.say('off')
        self.assertIs(powerswitch.was_off(ASKED), False)

    def test_by_hand_on_a_full_disk_loses_nothing(self):
        """A shell that may write no byte (`ulimit -f 0`) fails as on a full disk: the file is made, its words are not."""
        broken = OFF + ON + OFF[:-9]
        self.write(broken, 'switch.jsonl')
        os.remove(f'{self.home}/bin/zenity')
        line, = [one for one in self.say('off').splitlines() if one.startswith('mkdir ')]
        done = subprocess.run(['/bin/sh', '-c', f"trap '' XFSZ; ulimit -f 0; {line}"], capture_output=True, text=True, timeout=30,
                              env={'HOME': self.home, 'PATH': '/usr/bin:/bin'})
        self.assertNotEqual(done.returncode, 0)
        with open(self.file('switch.jsonl')) as f:
            self.assertEqual(f.read(), broken)


class KeptYesTest(SwitchCase):
    """A yes holds what the window showed, and the window shows what the yes is for."""

    def test_only_what_the_window_showed(self):
        self.ask_yes(parts=[{'id': 'line:L1', 'says': 'The lamp lights', 'was': 'The lamp glows', 'see': 'HIDDEN'}])
        kept, = self.kept()
        self.assertNotIn('HIDDEN', self.window()['text'])
        self.assertEqual(kept['parts'], [{'id': 'line:L1', 'says': 'The lamp lights', 'was': 'The lamp glows'}])

    def test_whose_yes_it_is(self):
        powerswitch.ask('yes', ticket=900, branch='fix/lamp', title='The lamp', parts=[{'id': 'line:L1', 'says': 'It lights'}])
        kept, = self.kept(branch='fix-lamp')
        self.assertEqual((kept['ticket'], kept['branch'], kept['title']), (900, 'fix/lamp', 'The lamp'))
        self.assertIn('fix/lamp', self.window()['text'])

    def test_no_window_for_a_list_with_nothing_to_read(self):
        good = {'id': 'line:L1', 'says': 'It lights'}
        for kind in 'yes', 'let-in':
            for what, parts in (('no parts', []), ('no id', [good, {'says': 'It rings'}]), ('an empty id', [{'id': ' ', 'says': 'x'}]),
                                ('no words', [good, {'id': 'line:L2'}]), ('empty words', [{'id': 'line:L2', 'says': ' '}]),
                                ('empty, as before', [{'id': 'line:L2', 'says': '', 'was': ''}])):
                with self.subTest(what, kind=kind):
                    got = powerswitch.ask(kind, ticket=900, branch='lamp-900', title='The lamp', parts=parts)
                    self.assertEqual(got['answer'], 'failed')
                    self.assertRegex(got['why'], 'list|part')
                    self.assertEqual((self.screen('notice'), self.screen(), self.kept()), ([], [], []))

    def test_a_change_typed_late_is_waited_for(self):
        """The notice just in time, then the list and the form each open for almost as long as they may be."""
        self.owner('change', words='Sooner', lines='1', minutes=powerswitch.LIST_SECONDS // 60 - 5)
        with unittest.mock.patch.object(subprocess, 'run', wraps=subprocess.run) as run:
            self.assertEqual(self.ask_yes()['answer'], 'change')
        waits, = [call.kwargs['timeout'] for call in run.call_args_list if call.args[0][0] == powerswitch.SYSTEMD_RUN]
        self.assertGreater(waits, powerswitch.NOTICE_SECONDS + self.time() - START)


class GoodVersionTest(SwitchCase):
    """powerswitch.py itself is broken by a bad change: the line in the README runs a version known to be good, from git."""

    LINE = re.compile(r'`(d=\$\(mktemp -d\) && git -C ~/code/KaijuFlow show ([0-9a-f]{12}):tools/brain/powerswitch\.py [^`]*)`')

    def line(self, *page):
        with open(os.path.join(HERE, *page)) as f:
            (line, commit), = self.LINE.findall(f.read())
        return line, commit

    def test_the_line_turns_it_off_from_another_place(self):
        line, commit = self.line('README.md')
        self.assertEqual(self.line('skills', 'powertest', 'SKILL.md'), (line, commit))
        repo = os.path.dirname(os.path.dirname(HERE))
        os.makedirs(f'{self.home}/code')
        os.symlink(repo, f'{self.home}/code/KaijuFlow')
        # python3 by its bare name, so that the stand-in runs it and no real window can come
        self.assertIn(' && python3 -I "$d/', line)
        self.program(f'{self.home}/bin/python3', f'#!/bin/sh\n[ "$1" = -I ] && shift && exec {sys.executable} -I {self.home}/runner.py "$@"\n')
        if subprocess.run(['git', '-C', repo, 'cat-file', '-e', f'{commit}^{{commit}}'], capture_output=True).returncode:
            self.program(f'{self.home}/bin/git', f'#!/bin/sh\n[ "$3 $4" = "show {commit}:tools/brain/powerswitch.py" ] && '
                         f'cat {HERE}/powerswitch.py\n')  # GitHub's tests have the newest commit only
        done = subprocess.run(['/bin/sh', '-c', line], capture_output=True, text=True, timeout=60, cwd=self.home,
                              env={'HOME': self.home, 'TMPDIR': self.home, 'PATH': f'{self.home}/bin:/usr/bin:/bin', 'TZ': 'America/Chicago'})
        self.assertRegex(done.stdout, OFF_SINCE, done.stderr)
        self.assertEqual(len(self.screen()), 1)
        self.assertIs(powerswitch.state()['on'], False)


class AloneTest(SwitchCase):
    def test_broken_files_of_ours_beside_it(self):
        """`python3 -I` finds none of them, whatever they are called."""
        os.makedirs(f'{self.home}/beside')
        for name in 'powerswitch.py', 'powertest':
            shutil.copy(os.path.join(HERE, name), f'{self.home}/beside/{name}')
        for name in 'json', 'subprocess', 'datetime', 'guard', 'powertest':
            with open(f'{self.home}/beside/{name}.py', 'w') as f:
                f.write('def (\n')
        done = subprocess.run([f'{self.home}/beside/powertest', 'on'], capture_output=True, text=True, timeout=60,
                              cwd=f'{self.home}/beside', env={'HOME': self.home, 'PATH': '/usr/bin:/bin'})
        self.assertRegex(done.stdout, r'\bis on\b', done.stderr)


class HookTest(SwitchCase):
    """The hook's command as `.claude/settings.json` has it, run by a shell as Claude Code runs it."""

    def setUp(self):
        super().setUp()
        with open(SETTINGS) as f:
            (entry,), = [one['hooks'] for one in json.load(f)['hooks']['UserPromptSubmit']]
        self.hook = entry
        with open(TYPED) as f:
            self.payload = json.load(f)
        self.home = os.path.join(self.home, 'a home')  # a space: the command quotes its paths
        self.main = f'{self.home}/code/KaijuFlow/tools/brain'
        self.project = f'{self.home}/code/KF wt 1'
        os.makedirs(f'{self.project}/tools/brain')

    def put(self, folder, text=None):
        """The switch's command in `folder`: a stand-in that does `text`, else this repo's own."""
        os.makedirs(folder, exist_ok=True)
        if text is None:
            os.symlink(os.path.join(HERE, 'powertest'), f'{folder}/powertest')
        else:
            self.program(f'{folder}/powertest', '#!/bin/sh\n' + text)

    def type(self, prompt):
        return subprocess.run(['/bin/sh', '-c', self.hook['command']], input=json.dumps({**self.payload, 'prompt': prompt}),
                              capture_output=True, text=True, timeout=60, cwd=self.project,
                              env={'HOME': self.home, 'PATH': '/usr/bin:/bin', 'CLAUDE_PROJECT_DIR': self.project})

    def test_the_owner_is_shown_what_the_switch_says_and_no_turn_starts(self):
        self.put(self.main)
        for prompt, said in (('/powertest', 'Power Test is on: its switch is missing.'), ('/powertest on', 'Power Test is on.')):
            with self.subTest(prompt):
                done = self.type(prompt)
                self.assertEqual(done.returncode, 0)
                self.assertEqual(json.loads(done.stdout), {
                    'decision': 'block', 'reason': said,
                    'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'suppressOriginalPrompt': True}})

    def test_every_other_message_goes_through(self):
        self.put(self.main)
        for prompt in 'Turn it off?', 'What does /powertest off do?', '/powertest offf':
            with self.subTest(prompt):
                done = self.type(prompt)
                self.assertEqual((done.returncode, done.stdout), (0, ''))

    def test_a_message_goes_through_when_the_switch_is_missing_or_broken(self):
        for what, text in (('missing', None), ('it would stop the message', 'exit 2'), ('it breaks', 'echo no >&2; exit 1')):
            with self.subTest(what):
                if text:
                    self.put(self.main, text)
                done = self.type('/powertest off')
                self.assertEqual((done.returncode, done.stdout), (0, ''))

    def test_a_program_gone_from_beside_the_command(self):
        """python3 ends with 2 when it can't open its file, and 2 would stop every message."""
        self.put(self.main, 'exec python3 -I "$(dirname "$0")/powerswitch.py" "$@"')
        done = self.type('Good morning')
        self.assertEqual((done.returncode, done.stdout), (0, ''))

    def test_the_main_folders_first_else_the_projects(self):
        tell = 'echo "{} $*"; cat >/dev/null'
        self.put(f'{self.project}/tools/brain', tell.format('project'))
        self.assertEqual(self.type('x').stdout, 'project typed\n')
        self.put(self.main, tell.format('main'))
        self.assertEqual(self.type('x').stdout, 'main typed\n')

    def test_it_waits_longer_than_the_notice_and_the_window(self):
        self.assertEqual(self.hook['type'], 'command')
        self.assertNotIn('onFailure', self.hook)  # a hook out of time lets the message go on
        self.assertGreater(self.hook['timeout'], powerswitch.NOTICE_SECONDS + powerswitch.OFF_SECONDS + 60)


class SkillTest(unittest.TestCase):
    def test_only_the_owner_can_call_it(self):
        with open(os.path.join(HERE, 'skills', 'powertest', 'SKILL.md')) as f:
            head = f.read().split('---')[1]
        self.assertRegex(head, re.compile(r'^name: powertest$', re.M))
        self.assertRegex(head, re.compile(r'^disable-model-invocation: true$', re.M))


if __name__ == '__main__':
    unittest.main()

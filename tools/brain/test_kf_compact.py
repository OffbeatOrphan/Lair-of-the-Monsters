"""Tests for kf_compact.py (`kf-compact`, #672): the safe compact of a lead session.

The screens in fixtures/2026-12-06-input-line/ are real ones: `herdr pane read <pane> --source visible --ansi` of a
throwaway Claude Code 2.1.337 session, 2026-12-06.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_compact.py'
"""
import datetime
import io
import json
import os
import shutil
import stat
import subprocess
import tempfile
import time
import unittest
import unittest.mock

import kf_compact
import session_page

SCREENS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-06-input-line')


def screen(name):
    with open(os.path.join(SCREENS, name + '.ansi'), newline='') as f:
        return f.read()


class InputLine(unittest.TestCase):
    def test_empty_and_a_grey_suggestion_are_empty(self):
        for name in ('empty-after', 'idle-bg', 'compacting'):
            self.assertEqual(kf_compact.input_rows(screen(name)), [''], name)

    def test_typed_text_is_seen_whole(self):
        self.assertEqual(kf_compact.input_rows(screen('typed')), ['hello there'])
        self.assertEqual(kf_compact.input_rows(screen('slash')), ['/compact'])
        self.assertEqual(kf_compact.input_rows(screen('inside')), [' hel/compactlo'])  # its leading space counts
        self.assertEqual(kf_compact.input_rows(screen('two-lines')), ['/compact', 'second linehello there'])
        self.assertEqual(len(kf_compact.input_rows(screen('wrapped'))), 2)

    def test_shell_mode_is_not_empty(self):
        self.assertEqual(kf_compact.input_rows(screen('bang')), ['!hello there'])

    def test_a_screen_without_an_input_line_is_not_an_empty_one(self):
        for text in (screen('cut-off'), '', 'some output\r\n', '─' * 40 + '\r\n', '─' * 40 + '\r\n  Do you want to go on?\r\n' + '─' * 40):
            self.assertIsNone(kf_compact.input_rows(text), text)


NOTE = """# Lead #664

## Owner's decisions
- "teal, never green" (owner, 2026-12-06)

## Done
#665

## Next
merge #668

## Open questions
none
"""
TOLD = 'kf-close-panes: fix-812 has words for the owner. Run `kf-close-panes --for-owner fix-812` and tell the owner in full.'
RULE = '─' * 60
HINT = '  <optional custom summarization instructions>'  # what Claude Code shows after a cancelled /compact
GIT = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.com', 'GIT_COMMITTER_NAME': 't',
       'GIT_COMMITTER_EMAIL': 't@example.com', 'GIT_CONFIG_GLOBAL': '/dev/null'}


class World:
    """A made-up herdr with one Claude Code pane, and a clock `sleep` moves on. It does what the real ones were seen to do
    on 2026-12-06: a cancelled /compact comes back into the input line, text typed during a compact stays there, a
    compact writes a compact_boundary into the same transcript, `done` and `idle` both mean the turn has ended."""

    def __init__(self, transcript):
        self.transcript, self.line, self.status, self.time = transcript, '', 'done', 0.0
        self.sent, self.events, self.tokens, self.offset, self.box = [], [], {}, 0, True
        self.compact = 'works'
        self.on_text = lambda: None  # the owner, right after kf-compact's text went in
        self.cursor, self.fits, self.gone = 0, 170, False

    def sleep(self, seconds):
        self.time += seconds
        for event in [e for e in self.events if e[0] <= self.time]:
            self.events.remove(event)
            event[1]()

    def later(self, seconds, what):
        self.events.append((self.time + seconds, what))

    def type(self, text):
        self.line = self.line[:self.cursor] + text + self.line[self.cursor:]
        self.cursor += len(text)

    def entry(self, **fields):
        at = datetime.datetime.fromtimestamp(time.time() + self.time, datetime.timezone.utc).isoformat().replace('+00:00', 'Z')
        with open(self.transcript, 'a') as f:
            f.write(json.dumps({'timestamp': at, **fields}) + '\n')

    def says(self, text):
        self.entry(type='user', message={'role': 'user', 'content': text})

    def enter(self):
        line, self.line, self.cursor = self.line, '', 0
        self.sent.append(line)
        if line != '/compact':
            return self.says(line)
        self.status = 'working'

        def end():
            self.status = 'done'
            if self.compact == 'works':
                self.entry(type='system', subtype='compact_boundary', content='Conversation compacted')
            elif self.compact == 'cancelled':
                self.line = '/compact '
            else:
                self.entry(type='system', subtype='local_command', commandRun={'command': 'compact', 'args': ''},
                           content=f'<local-command-stdout>{self.compact}</local-command-stdout>')
        self.later(30, end)

    def herdr(self, *args):
        if self.gone:
            raise kf_compact.Refused('session', 'the pane is gone')
        if args[:2] == ('pane', 'get'):
            return json.dumps({'result': {'pane': {
                'pane_id': 'w7:p1', 'agent_status': self.status, 'tokens': self.tokens, 'agent_session': {'value': 'sid-1'},
                'scroll': {'offset_from_bottom': self.offset}}}})
        if args[:2] == ('pane', 'read'):
            shown = self.line.rstrip(' ') + HINT if self.line == '/compact ' else self.line
            if self.box and len(shown) > self.fits:  # a small pane shows only the end of a long text, under another rule
                return f'output\r\n─── ↑ 1 more {RULE}\r\n  {shown[-self.fits:]}\r\n{RULE}\r\n  footer'
            return f'output\r\n{RULE}\r\n❯\xa0{shown}\r\n{RULE}\r\n  footer' if self.box else 'a menu'
        if args[:2] == ('pane', 'send-text'):
            self.type(args[3])
            self.on_text()
        elif args[:2] == ('pane', 'send-keys'):
            for key in args[3:]:
                if key == 'enter':
                    self.enter()
                elif key == 'backspace':
                    self.line = self.line[:max(self.cursor - 1, 0)] + self.line[self.cursor:]
                    self.cursor = max(self.cursor - 1, 0)
                else:
                    self.cursor = {'ctrl+a': 0, 'ctrl+e': len(self.line), 'right': self.cursor + 1}[key]
        else:
            raise AssertionError(args)
        return ''


class Case(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix='kf-compact-'))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.keep = os.path.join(self.home, 'kept')
        self.notes = os.path.join(self.home, 'notes')
        self.repo = os.path.join(self.home, 'repo')
        self.proc = os.path.join(self.home, 'proc')
        self.process('1', 'init')
        project = os.path.join(self.home, '.claude', 'projects', 'p')
        os.makedirs(os.path.join(project, 'sid-1', 'tool-results'))
        with open(os.path.join(project, 'sid-1', 'tool-results', 'big.txt'), 'w') as f:
            f.write('a long output')
        self.world = World(os.path.join(project, 'sid-1.jsonl'))
        self.world.says('make it teal, never green')
        env = {**GIT, 'HOME': self.home, 'HERDR_PANE_ID': 'w7:p1', 'CLAUDE_CODE_SESSION_ID': 'sid-1'}
        for patch in (unittest.mock.patch.dict(os.environ, env),
                      unittest.mock.patch.multiple(kf_compact, KEEP=self.keep, REPO=self.repo, PROC=self.proc,
                                                   herdr=self.world.herdr, sleep=self.world.sleep,
                                                   clock=lambda: self.world.time, now=lambda: time.time() + self.world.time,
                                                   launch=self.launch)):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop('KF_AGENT', None)  # these tests may themselves run in an agent kf-agent started
        self.launched = []
        self.git(self.home, 'init', '-q', '-b', 'main', self.repo)
        self.git(self.home, 'init', '-q', '--bare', '-b', 'main', 'origin.git')
        self.git(self.home, 'clone', '-q', 'origin.git', 'notes')
        self.save(NOTE)

    def launch(self, folder, lock):
        self.launched.append(folder)

    def git(self, cwd, *args):
        subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)

    def process(self, pid, *argv):
        os.makedirs(os.path.join(self.proc, pid), exist_ok=True)
        with open(os.path.join(self.proc, pid, 'cmdline'), 'w') as f:
            f.write('\0'.join(argv) + '\0')

    def save(self, text, push=True):
        path = os.path.join(self.notes, 'leads', '664.md')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        if push:
            self.git(self.notes, 'add', '-A')
            self.git(self.notes, 'commit', '-q', '--allow-empty', '-m', 'note')
            self.git(self.notes, 'push', '-q', 'origin', 'HEAD:main')
        return path

    def run_it(self):
        """(exit code, what it printed on stderr) of `kf-compact 664`."""
        with unittest.mock.patch('sys.stderr') as err, unittest.mock.patch('sys.stdout'):
            code = kf_compact.main(['664', '--notes', self.notes])
        return code, ''.join(c.args[0] for c in err.write.call_args_list)

    def worker(self):
        self.assertEqual(self.run_it()[0], 0)
        kf_compact.worker(self.launched[-1])
        with open(os.path.join(self.launched[-1], 'state.json')) as f:
            return json.load(f)


class Refuses(Case):
    def refused(self, code, words):
        got, said = self.run_it()
        self.assertEqual((got, self.launched, self.world.sent, self.world.time < 60), (code, [], [], True), said)
        self.assertIn(words, said)

    def test_each_reason_has_its_own_code(self):
        self.assertEqual(len(set(kf_compact.CODES.values())), len(kf_compact.CODES))

    def test_a_helper(self):
        os.environ['KF_AGENT'] = 'b664-672'
        self.refused(11, 'helper')

    def test_another_sessions_pane(self):
        os.environ['CLAUDE_CODE_SESSION_ID'] = 'sid-2'
        self.refused(10, 'pane')

    def test_outside_herdr(self):
        del os.environ['HERDR_PANE_ID']
        self.refused(10, 'herdr')

    def test_no_lead_file(self):
        os.remove(self.save(NOTE))
        self.refused(12, '664.md')

    def test_a_lead_file_without_its_decisions(self):
        self.save(NOTE.replace("## Owner's decisions", '## Colours'))
        self.refused(12, "Owner's decisions")

    def test_an_empty_part(self):
        self.save(NOTE.replace('merge #668\n', ''))
        self.refused(12, 'Next')

    def test_the_owner_spoke_after_the_notes_were_written(self):
        old = os.path.getmtime(os.path.join(self.notes, 'leads', '664.md')) - 60
        os.utime(os.path.join(self.notes, 'leads', '664.md'), (old, old))
        self.refused(12, 'older than the last message')

    def test_its_own_messages_do_not_make_the_notes_old(self):
        for text in ('kf-compact: no compact: x', TOLD):  # another tool's too (#674)
            kf_compact.type_in(kf_compact.this_session(self.notes), text)
        self.world.sent.clear()
        self.assertEqual(self.run_it()[0], 0)

    def test_a_tools_message_with_words_of_the_owners_in_it_is_the_owners(self):
        kf_compact.type_in(kf_compact.this_session(self.notes), TOLD)
        self.world.sent.clear()
        for text in (TOLD + ' no, make it blue', TOLD.replace('Run', 'no, blue. Run'), 'kf-compact: no compact: make it blue. Say so, ask any open question again, carry on.'):
            with self.subTest(text):
                self.save(NOTE)
                self.world.says(text)
                self.refused(12, 'older than the last message')
                self.assertEqual(kf_compact.messages(self.world.transcript)[-1][1], text)

    def test_notes_not_pushed(self):
        self.save(NOTE + 'more', push=False)
        self.refused(13, 'not pushed')
        self.git(self.notes, 'commit', '-q', '-a', '-m', 'only here')
        self.refused(13, 'not pushed')

    def test_origin_does_not_answer(self):
        shutil.rmtree(os.path.join(self.home, 'origin.git'))
        self.refused(19, 'fetch')

    def test_a_live_check_or_drill_down(self):
        for kind in ('check', 'drill'):
            self.process('77', 'python3', '-I', 'tools/brain/brainrun.py', kind, '--quick')
            self.refused(14, kind)

    def test_a_batch_between_two_of_its_plays(self):
        self.process('77', 'python3', '-I', 'tools/brain/batchcheck.py', 'check', 'b1', '--owner-said', 'go')  # (#667)
        self.refused(14, 'batch')

    def test_processes_that_cannot_be_read(self):
        shutil.rmtree(self.proc)
        self.refused(19, 'processes')

    def test_a_merge_running(self):
        for argv in (('gh', 'pr', 'merge', '675', '--merge'), ('/usr/bin/git', '-C', '/x', 'merge', 'b664-665'),
                     ('python3', '-I', '/x/tools/brain/kf_merge.py', '675')):
            self.process('78', *argv)
            self.refused(15, 'merge')

    def test_a_command_that_only_names_a_merge_or_check(self):
        self.process('78', 'bash', '-c', 'echo gh pr merge; echo brainrun.py check')
        self.process('79', 'git', 'merge-base', 'a', 'b')
        self.assertEqual(self.run_it()[0], 0)

    def test_a_merge_left_half_done_in_a_worktree(self):
        where = os.path.join(self.repo, '.git', 'worktrees', 'KF-wt-664')
        os.makedirs(where)
        open(os.path.join(where, 'MERGE_HEAD'), 'w').close()
        self.refused(15, 'KF-wt-664')

    def test_an_open_question(self):
        self.world.tokens = {'ask': '❓ go?'}
        self.refused(16, 'question')

    def test_a_session_that_says_it_waits_on_the_owner(self):
        os.makedirs(os.path.join(self.notes, 'now'))
        with open(os.path.join(self.notes, 'now', 'w7_p1.json'), 'w') as f:
            json.dump({'session': 'w7:p1', 'waits_on': 'owner', 'paused': None}, f)
        self.refused(16, 'waits on the owner')

    def test_a_question_box_on_the_screen(self):
        self.world.status = 'blocked'
        self.refused(16, 'question')

    def test_typed_text(self):
        self.world.type('wait, I want')
        self.refused(17, 'typed')
        self.assertEqual(self.world.line, 'wait, I want')

    def test_no_input_line_to_see(self):
        self.world.box = False
        self.refused(18, 'input line')

    def test_a_screen_scrolled_up(self):
        self.world.offset = 5
        self.refused(18, 'scrolled')

    def test_one_already_on_its_way(self):
        held = []
        with unittest.mock.patch.object(kf_compact, 'launch', lambda folder, lock: held.append(os.dup(lock))):
            self.assertEqual(self.run_it()[0], 0)
            self.assertEqual(self.run_it()[0], 20)
        os.close(held[0])
        self.assertEqual(self.run_it()[0], 0)

    def test_a_copy_that_would_land_in_a_repo(self):
        with unittest.mock.patch.object(kf_compact, 'KEEP', os.path.join(self.notes, 'kept')):
            self.refused(19, 'git')


class Compacts(Case):
    def test_keeps_a_copy_compacts_and_tells_the_session_to_carry_on(self):
        state = self.worker()
        self.assertEqual(state['state'], 'compacted')
        self.assertEqual(self.world.sent[0], '/compact')
        self.assertEqual(len(self.world.sent), 2)
        self.assertRegex(self.world.sent[1], '^kf-compact: compacted.*leads/664.md')

    def test_its_messages_are_short_enough_for_a_small_pane(self):
        self.world.compact = 'x' * 500
        self.worker()
        self.assertLessEqual(len(self.world.sent[-1]), 170)
        kf_compact.note_state(self.launched[-1], ask_again=True)
        kf_compact.worker(self.launched[-1])
        self.assertIn('your question again', self.world.sent[-1])
        self.assertLessEqual(len(self.world.sent[-1]), 170)

    def test_a_message_the_pane_cannot_show_whole_is_taken_out_again(self):
        self.world.fits = 30
        state = self.worker()
        self.assertEqual((state['state'], state['told'], self.world.sent, self.world.line), ('compacted', False, ['/compact'], ''))
        self.assertLess(self.world.time, 400)  # it does not go on typing and wiping for an hour

    def test_the_copy_is_whole_and_only_the_owner_can_read_it(self):
        os.umask(os.umask(0))  # whatever the umask is
        folder = self.worker()['folder']
        with open(os.path.join(folder, 'conversation.jsonl')) as f:
            self.assertIn('make it teal, never green', f.read())
        with open(os.path.join(folder, 'conversation', 'tool-results', 'big.txt')) as f:
            self.assertEqual(f.read(), 'a long output')
        with open(os.path.join(folder, 'owner.md')) as f:
            self.assertIn('make it teal, never green', f.read())
        for where, folders, files in os.walk(self.keep):
            self.assertEqual(stat.S_IMODE(os.stat(where).st_mode), 0o700, where)
            for name in files:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(where, name)).st_mode), 0o600, name)

    def test_waits_for_the_turn_to_end(self):
        self.world.status = 'working'
        self.world.later(100, lambda: setattr(self.world, 'status', 'done'))
        self.assertEqual(self.worker()['state'], 'compacted')
        self.assertGreater(self.world.time, 100)

    def failed(self, state, words):
        self.assertEqual(state['state'], 'failed')
        self.assertIn(words, state['why'])
        self.assertRegex(self.world.sent[-1], f'^kf-compact: no compact: .*{words}')

    def test_a_turn_that_does_not_end(self):
        self.world.status = 'working'
        self.world.later(1200, lambda: setattr(self.world, 'status', 'done'))
        self.failed(self.worker(), 'turn did not end')
        self.assertNotIn('/compact', self.world.sent)

    def test_the_owner_speaks_before_the_turn_ends(self):
        self.world.status = 'working'

        def speaks():
            self.world.says('no, make it green')
            path = os.path.join(self.notes, 'leads', '664.md')
            os.utime(path, (os.path.getmtime(path) - 60,) * 2)
            self.world.status = 'done'
        self.world.later(50, speaks)
        self.failed(self.worker(), 'older than the last message')
        self.assertNotIn('/compact', self.world.sent)

    def test_the_owner_starts_typing_after_the_turn(self):
        self.world.status = 'working'

        def types():
            self.world.status = 'done'
            self.world.type('one more thing')
        self.world.later(50, types)
        self.world.later(300, lambda: (setattr(self.world, 'line', ''), setattr(self.world, 'cursor', 0)))
        self.failed(self.worker(), 'typed')
        self.assertEqual(len(self.world.sent), 1)  # told only once the line was free

    def test_the_owner_types_at_the_very_same_moment(self):
        for where in (0, 8):  # before kf-compact's text, or after it
            with self.subTest(where):
                self.world.sent, self.world.line, self.world.cursor = [], '', 0

                def types():
                    self.world.on_text = lambda: None
                    self.world.cursor = where
                    self.world.type('hello')
                    self.world.later(120, lambda: lines.append(self.world.line))
                    self.world.later(121, lambda: (setattr(self.world, 'line', ''), setattr(self.world, 'cursor', 0)))
                lines, self.world.on_text = [], types
                state = self.worker()
                self.assertEqual(lines, ['hello'])  # theirs whole, kf-compact's taken out, nothing sent
                self.failed(state, 'typed')
                self.assertEqual(len(self.world.sent), 1)

    def test_a_cancelled_compact_leaves_nothing_in_the_line(self):
        self.world.compact = 'cancelled'
        self.failed(self.worker(), 'stopped')
        self.assertEqual((self.world.line, len(self.world.sent)), ('', 2))

    def test_claude_code_says_why_not(self):
        self.world.compact = 'Not enough messages to compact.'
        self.failed(self.worker(), 'Not enough messages to compact')

    def test_text_typed_during_the_compact_is_left_alone(self):
        typed = []
        self.world.status = 'working'
        self.world.later(10, lambda: setattr(self.world, 'status', 'done'))
        self.world.later(30, lambda: self.world.type('next, the'))
        self.world.later(200, lambda: (typed.append(self.world.line), self.world.enter()))  # they send it themselves
        self.assertEqual(self.worker()['state'], 'compacted')
        self.assertEqual((typed, self.world.sent), (['next, the'], ['/compact', 'next, the']))

    def test_no_compact_without_the_copy(self):
        with unittest.mock.patch.object(kf_compact.shutil, 'copyfile', side_effect=OSError('disk full')):
            self.failed(self.worker(), 'disk full')
        self.assertNotIn('/compact', self.world.sent)


class WaitsForTheOwner(Case):
    """A big lead with a question open: after 50 minutes without an answer it is told to save the question, compact and
    ask it again (#673)."""

    def setUp(self):
        super().setUp()
        self.world.tokens = {'ask': '❓ teal or blue?'}
        self.big()

    def big(self, tokens=120_000):
        self.world.entry(type='assistant', message={'usage': {'input_tokens': tokens},
                                                    'content': [{'type': 'text', 'text': 'Should the lamp be teal or blue?'}]})

    def wait(self):
        kf_compact.waiter(kf_compact.this_session(self.notes))
        return self.world.sent

    def gone_after(self, minutes):
        """The pane is closed then, which ends the wait."""
        self.world.later(minutes * 60, lambda: setattr(self.world, 'gone', True))

    def note(self, question='teal or blue?'):
        path = self.save(NOTE.replace('none\n', question + '\n'))
        os.utime(path, (time.time() + self.world.time + 5,) * 2)

    def test_after_50_minutes_the_session_is_told_once(self):
        sent = self.wait()
        self.assertEqual(len(sent), 1)
        self.assertRegex(sent[0], '^kf-compact: .*50 minutes.*--ask-again')
        self.assertLessEqual(len(sent[0]), 170)
        self.assertTrue(50 * 60 <= self.world.time < 53 * 60, self.world.time)
        self.big()
        self.gone_after(200)
        self.assertEqual(len(self.wait()), 1)  # not again before the owner has spoken

    def runs(self, command):
        self.world.entry(type='assistant', message={'content': [{'type': 'tool_use', 'name': 'Bash', 'input': {'command': command}}]})

    def works_on(self, minutes):
        """A turn every five minutes, until then."""
        for at in range(5, minutes, 5):
            self.world.later(at * 60, self.big)

    def test_after_50_minutes_the_session_is_told_while_it_works_on_too(self):
        self.works_on(200)
        self.assertRegex(self.wait()[0], '50 minutes')
        self.assertTrue(50 * 60 <= self.world.time < 53 * 60, self.world.time)

    def test_the_50_minutes_count_from_the_question(self):
        for at, command in ((5, 'kf-ask "Ship it?"'), (10, 'kf-ask clear; kf-now "the lamp" --waits-on agent'),  # it answered that itself
                            (30, 'cd /x && kf-ask "Teal or blue?"'), (31, 'kf-now "the lamp" --waits-on owner'), (40, 'grep kf-ask notes')):
            self.world.later(at * 60, lambda command=command: self.runs(command))
        self.wait()
        self.assertTrue(80 * 60 <= self.world.time < 83 * 60, self.world.time)

    def test_a_word_of_the_owners_starts_the_50_minutes_again(self):
        self.runs('kf-ask "Teal or blue?"')
        self.world.later(30 * 60, lambda: self.world.says('what is blue?'))
        self.wait()
        self.assertTrue(80 * 60 <= self.world.time < 83 * 60, self.world.time)

    def test_a_session_that_works_on_and_is_still_big_is_told_again_after_another_50_minutes(self):
        self.wait()
        told = self.world.time
        self.works_on(200)
        self.assertEqual(len(self.wait()), 2)
        self.assertTrue(50 * 60 <= self.world.time - told < 58 * 60, self.world.time - told)

    def test_another_tools_message_after_it_does_not_stop_the_compact(self):
        self.wait()
        self.note()
        kf_compact.type_in(kf_compact.this_session(self.notes), TOLD)
        self.assertEqual(self.again(), (0, ''))

    def test_the_words_handed_back_are_those_of_the_last_question(self):
        self.wait()
        self.world.says('teal')
        self.world.entry(type='assistant', message={'usage': {'input_tokens': 120_000}, 'content': [{'type': 'text', 'text': 'And the switch, left or right?'}]})
        self.wait()
        self.note()
        self.assertEqual(self.again(), (0, ''))
        kf_compact.worker(self.launched[-1])
        back = kf_compact.hand_back('sid-1')
        self.assertIn('left or right?', back)
        self.assertNotIn('Should the lamp', back)

    def test_an_answered_question_or_a_small_session_is_left_alone(self):
        self.gone_after(200)
        self.world.later(60, self.world.tokens.clear)
        self.assertEqual(self.wait(), [])

    def test_a_session_compacted_meanwhile_ends_the_wait(self):
        self.world.later(60, lambda: self.world.entry(type='system', subtype='compact_boundary'))
        self.assertEqual(self.wait(), [])
        self.assertLess(self.world.time, 60 * 60)

    def test_it_waits_on_while_a_check_runs_or_the_owner_types(self):
        self.process('77', 'python3', '-I', 'tools/brain/brainrun.py', 'check', '--quick')
        self.world.later(70 * 60, lambda: (shutil.rmtree(os.path.join(self.proc, '77')), self.world.type('hm, t')))
        seen = []
        self.world.later(90 * 60, lambda: (seen.append(self.world.line), setattr(self.world, 'line', ''), setattr(self.world, 'cursor', 0)))
        self.assertEqual(len(self.wait()), 1)
        self.assertEqual(seen, ['hm, t'])
        self.assertGreater(self.world.time, 90 * 60)

    def test_a_question_box_or_a_pause_of_the_owners_is_left_alone(self):
        self.gone_after(200)
        self.world.status = 'blocked'
        self.assertEqual(self.wait(), [])
        self.world.status, self.world.gone = 'done', False
        os.makedirs(os.path.join(self.notes, 'now'))
        with open(os.path.join(self.notes, 'now', 'w7_p1.json'), 'w') as f:
            json.dump({'session': 'w7:p1', 'waits_on': None, 'paused': 'the review'}, f)
        self.gone_after(200)
        self.assertEqual(self.wait(), [])

    def test_one_wait_a_session(self):
        s = kf_compact.this_session(self.notes)
        with kf_compact.locked(kf_compact.home_of(s), 'wait.lock'):
            self.assertEqual(self.wait(), [])
        self.assertLess(self.world.time, 60)

    def again(self):
        with unittest.mock.patch('sys.stderr') as err, unittest.mock.patch('sys.stdout'):
            code = kf_compact.main(['664', '--ask-again', '--notes', self.notes])
        return code, ''.join(c.args[0] for c in err.write.call_args_list)

    def test_it_compacts_and_has_the_same_question_put_again(self):
        self.wait()
        self.note()
        self.assertEqual(self.again(), (0, ''))
        kf_compact.worker(self.launched[-1])
        self.assertEqual(self.world.sent[1], '/compact')
        self.assertRegex(self.world.sent[2], '^kf-compact: compacted.*question.*again.*start nothing that waits on it')
        self.assertLessEqual(len(self.world.sent[2]), 170)
        back = kf_compact.hand_back('sid-1')
        self.assertIn('Should the lamp be teal or blue?', back)  # word for word, whatever the lead file made of it
        self.assertIn('not answered', back)

    def test_no_compact_still_has_the_question_put_again_and_nothing_started(self):
        self.wait()
        self.note()
        self.world.compact = 'cancelled'
        self.again()
        kf_compact.worker(self.launched[-1])
        self.assertRegex(self.world.sent[-1], '^kf-compact: no compact.*question again.*start nothing that waits on it')
        self.assertNotIn('carry on', self.world.sent[-1])

    def test_ask_again_is_only_for_the_50_minutes(self):
        self.note()
        code, said = self.again()
        self.assertEqual(code, 16)
        self.assertIn('50 minutes', said)

    def test_an_answer_meanwhile_stops_it(self):
        self.wait()
        self.world.says('teal')
        self.note()
        self.assertEqual(self.again()[0], 16)

    def test_the_question_must_be_in_the_lead_file_first(self):
        self.wait()
        self.assertEqual(self.again()[0], 12)  # written before the wait
        self.note('none')
        self.assertEqual(self.again()[0], 12)
        self.note('- None.')
        self.assertEqual(self.again()[0], 12)

    def test_a_question_box_still_holds_it_back(self):
        self.wait()
        self.note()
        self.world.status = 'blocked'
        self.assertEqual(self.again()[0], 16)


class HandsBack(Case):
    def page(self, sid='sid-1', source='compact'):
        payload = {'session_id': sid, 'source': source, 'cwd': '/x'}
        with unittest.mock.patch('sys.stdout') as out, unittest.mock.patch('sys.stdin', io.StringIO(json.dumps(payload))):
            session_page.main()
        said = ''.join(c.args[0] for c in out.write.call_args_list)
        return said and json.loads(said)['hookSpecificOutput']['additionalContext']

    def test_the_start_hook_gives_a_compacted_session_its_notes_and_the_copys_path(self):
        self.run_it()
        folder = self.launched[-1]
        kf_compact.note_state(folder, state='compacting')
        page = self.page()
        self.assertIn('"teal, never green"', page)
        self.assertIn(folder, page)
        self.assertEqual(self.page(), '')  # once

    def test_nothing_for_another_session_or_a_compact_that_is_not_ours(self):
        self.run_it()
        self.assertEqual(self.page(), '')  # only waiting
        kf_compact.note_state(self.launched[-1], state='compacting')
        self.assertEqual(self.page(sid='sid-2'), '')
        kf_compact.note_state(self.launched[-1], state='failed')
        self.assertEqual(self.page(), '')


if __name__ == '__main__':
    unittest.main()

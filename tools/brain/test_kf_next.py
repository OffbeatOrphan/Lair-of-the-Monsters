"""Tests for `kf-next`, the handoff to a fresh session (#669): a handoff note over its limit stops it with the fix named,
and the new lead starts without the web page tools. The real command runs against a made-up herdr and a temporary HOME
with a real checkout and real notes, each with its own origin. No herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_next.py'
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
# Seen on the real herdr, 2026-12-06: `pane split` answers with its pane, `agent prompt --wait` with a result once the
# turn started; what follows `--` in `agent start` reaches claude as it is (JSON too: a trial session had no page tools).
HERDR = '''#!/usr/bin/env python3
import json, os, sys
with open(os.environ['HOME'] + '/herdr.log', 'a') as f:
    f.write(json.dumps(sys.argv[1:]) + '\\n')
home = os.environ['HOME']
typed = open(home + '/typed').read() if os.path.exists(home + '/typed') else ''
if sys.argv[1:3] == ['pane', 'read']:
    sys.exit(print('output', '\u2500' * 40, '\u276f\xa0' + typed, '\u2500' * 40, '  footer', sep='\\r\\n'))
if sys.argv[1:3] == ['pane', 'get']:
    tokens = {'ask': '? go'} if os.path.exists(home + '/question') else {}
    sys.exit(print(json.dumps({'result': {'pane': {'pane_id': 'p1', 'agent_status': open(home + '/status').read() if os.path.exists(home + '/status') else 'done', 'tokens': tokens,
                                                   'agent_session': {'value': 'sid-1'}, 'scroll': {'offset_from_bottom': 0}}}})))
print(json.dumps({'result': {'pane': {'pane_id': 'p2'}}}))
'''
INDEX = '''# Handoff

## Goal
The lamp works.

## Next command (one line per open lead)
- **#812, the token bucket** (after #900): `/mattpocock-skills:implement-spec #812 (resume from the handoff note)`: `leads/812.md`.
- **#830, the owner tries the lamps**: `work on #830`: `leads/820.md`.

## Done
- nothing yet
'''


class KfNext(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='kf-next-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        self.env = dict(os.environ, HOME=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', HERDR_ENV='1', HERDR_PANE_ID='p1',
                        GIT_CONFIG_GLOBAL='/dev/null', **{f'GIT_{who}_{what}': 'test@example.invalid'
                                                          for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        self.env.pop('CLAUDE_CODE_SESSION_ID', None)
        os.chmod(self.write('bin/herdr', HERDR), 0o755)
        for folder in ('code/KaijuFlow', 'kaijuflow-notes'):
            origin = f'{self.home}/origins/{folder}'
            subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', origin], check=True)
            subprocess.run(['git', 'clone', '-q', origin, f'{self.home}/{folder}'], check=True, capture_output=True)
        self.note()

    def write(self, rel, text):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
        return path

    def note(self, index=INDEX, **leads):
        """The handoff note, committed and pushed; leads by number: lead_812='...'."""
        self.write('kaijuflow-notes/NEXT_SESSION.md', index)
        for name, text in {'lead_812': '# Lead #812\n', 'lead_820': '# Lead #820\n', **leads}.items():
            self.write(f'kaijuflow-notes/leads/{name[5:]}.md', text)
        for args in (['add', '-A'], ['commit', '-q', '--allow-empty', '-m', 'note'], ['push', '-q', 'origin', 'HEAD:main']):
            subprocess.run(['git', '-C', f'{self.home}/kaijuflow-notes', *args], env=self.env, check=True, capture_output=True)

    def run_it(self, *argv):
        return subprocess.run([os.path.join(HERE, 'kf-next'), '--stay', *argv], env=self.env, capture_output=True, text=True, timeout=60)

    def calls(self):
        try:
            with open(f'{self.home}/herdr.log') as f:
                return [json.loads(line) for line in f]
        except FileNotFoundError:
            return []

    def refused(self, *argv):
        done = self.run_it(*argv)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertEqual(self.calls(), [])  # no pane, no session
        return done.stderr

    def starts(self, *argv):
        done = self.run_it(*argv)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stderr

    def test_an_index_over_its_limit_stops_it_and_names_what_to_trim_then_passes_once_trimmed(self):
        self.note(INDEX + '- an old lamp, long lit\n' * 200)
        said = self.refused('work on #830')
        size = len(INDEX) + 24 * 200
        self.assertIn(f'NEXT_SESSION.md is {size:,} characters, over its limit of 4,000: cut {size - 4000:,}', said)
        self.assertIn('Biggest parts: Done (4,8', said)
        self.assertIn('/kf-prune-note', said)
        self.note()
        self.assertEqual(self.starts('work on #830'), '')

    def test_exactly_at_the_limit_passes_and_characters_are_counted_not_bytes(self):
        self.note(INDEX + 'é' * (4000 - len(INDEX)), lead_820='é' * 4000)
        self.assertEqual(self.starts('work on #830'), '')

    def test_the_tasks_own_lead_file_over_its_limit_stops_it(self):
        self.note(lead_820='# Lead\n' + 'x' * 4000)
        for task in (['work on #830'],  # its line in the index names leads/820.md
                     ['#820 again'], ['carry on (leads/820.md)'], ['--raw', '/x #830 (resume from the handoff note)']):
            with self.subTest(task):
                self.assertIn('leads/820.md is 4,007 characters, over its limit of 4,000: cut 7', self.refused(*task))

    def test_another_leads_file_only_warns_since_no_session_may_trim_it(self):
        self.note(lead_820='x' * 4001)
        for task in ('/mattpocock-skills:implement-spec #812 (resume from the handoff note)', 'work on #900', 'the lamps (leads/812.md)'):
            with self.subTest(task):
                self.assertIn("warning: leads/820.md is 4,001 characters", self.starts(task))

    def test_a_task_that_names_no_lead_is_held_to_every_file_and_told_how_to_name_its_own(self):
        self.note(lead_820='x' * 4001)
        said = self.refused('carry on with the lamps')
        self.assertIn('leads/820.md is 4,001 characters', said)
        self.assertIn('name your own in the task', said)

    def test_the_new_lead_starts_without_the_web_page_tools(self):
        self.starts('work on #830')
        start = next(c for c in self.calls() if c[:2] == ['agent', 'start'])
        claude = start[start.index('--') + 1:]
        self.assertEqual(json.loads(claude[claude.index('--settings') + 1]), {'enableArtifact': False})

    def test_the_new_lead_is_sent_to_its_lead_file_not_to_the_index_its_page_gave_it(self):
        self.starts('work on #830')
        line = next(c for c in self.calls() if c[:2] == ['agent', 'prompt'])[3]
        self.assertTrue(line.startswith('Codename: Kaiju task: work on #830. '), line)
        self.assertIn('read only your own lead file', line)
        self.assertIn('no start page: ~/kaijuflow-notes/NEXT_SESSION.md first', line)

    def test_a_note_not_pushed_still_stops_it(self):
        self.write('kaijuflow-notes/leads/820.md', 'changed')
        self.assertIn('not committed and pushed', self.refused('work on #830'))

    def notes_git(self, *args):
        return subprocess.run(['git', '-C', f'{self.home}/kaijuflow-notes', *args], env=self.env, check=True, capture_output=True, text=True).stdout

    def test_another_leads_unsaved_file_never_stops_it_and_is_not_saved_for_them(self):
        self.write('kaijuflow-notes/leads/820.md', 'half writ')
        self.write('kaijuflow-notes/leads/840.md', 'a new lead')
        said = self.starts('work on #812 (leads/812.md)')
        self.assertIn("warning: leads/820.md is not committed and pushed", said)
        self.assertEqual(self.notes_git('status', '--porcelain'), ' M leads/820.md\n?? leads/840.md\n')

    def test_your_own_lead_file_or_the_index_not_saved_stops_it(self):
        def commit():
            self.notes_git('commit', '-qam', 'only here')
        for name, then in (('leads/812.md', None), ('leads/812.md', commit), ('NEXT_SESSION.md', None), ('leads/850.md', None)):
            with self.subTest(name, committed=bool(then)):
                self.write(f'kaijuflow-notes/{name}', INDEX + 'x')
                if then:
                    then()
                task = 'the lamp (leads/850.md)' if '850' in name else 'the lamp (leads/812.md)'
                self.assertIn(f'kf-next: {name} is not committed and pushed', self.refused(task))
                self.note()
        os.remove(f'{self.home}/kaijuflow-notes/leads/812.md')  # its removal counts too
        self.assertIn('leads/812.md is not committed and pushed', self.refused('the lamp (leads/812.md)'))

    def test_a_task_that_names_no_lead_is_held_to_every_unsaved_file(self):
        self.write('kaijuflow-notes/leads/820.md', 'half writ')
        self.assertIn('name your own in the task', self.refused('carry on with the lamps'))

    def in_a_session(self):
        """kf-next runs in a Claude Code session, as a lead's does, and closes its pane after a second; it looks at the turn's end
        every 0.1 s instead of every 2 s."""
        self.env.update(CLAUDE_CODE_SESSION_ID='sid-1', KF_NEXT_CLOSE_AFTER='1', KF_PROC=os.path.join(self.home, 'proc'), KF_TURN_LOOK='0.1')
        self.write('proc/1/cmdline', 'init\0')
        self.env.pop('HERDR_BIN_PATH', None)
        self.says('carry on', '2026-12-06T10:00:00Z')

    def says(self, text, at):
        self.entry(type='user', timestamp=at, message={'content': text})

    def entry(self, **entry):
        path = os.path.join(self.home, '.claude/projects/p/sid-1.jsonl')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a') as f:
            f.write(json.dumps(entry) + '\n')

    def closing(self):
        done = subprocess.run([os.path.join(HERE, 'kf-next'), 'work on #830'], env=self.env, capture_output=True, text=True, timeout=60)
        self.looked = self.looks()  # what kf-next itself asked herdr: the closer it leaves behind asks after this
        return done

    def closed(self, seconds=20):
        end = time.time() + seconds
        while time.time() < end:
            if ['pane', 'close', 'p1'] in self.calls():
                return True
            time.sleep(0.1)
        return False

    def running_here(self):
        """Whether a program started with this test's HOME still runs: the closer kf-next left behind, or what it started."""
        here = f'HOME={self.home}\0'.encode()
        for pid in filter(str.isdigit, os.listdir('/proc')):
            try:
                with open(f'/proc/{pid}/environ', 'rb') as f:
                    if b'\0' + here in b'\0' + f.read():
                        return True
            except OSError:
                pass
        return False

    def stays_open(self):
        """Whether the pane is still open once the closer has ended, having looked at the turn's end."""
        end = time.time() + 60
        while self.running_here():
            self.assertLess(time.time(), end, 'the closer did not end within a minute')
            time.sleep(0.05)
        self.assertGreaterEqual(self.looks(), self.looked + 2, 'the closer ended before its two looks at the turn')
        return ['pane', 'close', 'p1'] not in self.calls()

    def looks(self):
        return sum(c[:2] == ['pane', 'get'] for c in self.calls())

    def test_it_closes_its_own_pane_once_the_new_session_runs(self):
        self.in_a_session()
        self.assertEqual(self.closing().returncode, 0)
        self.assertTrue(self.closed())

    def test_typed_text_or_an_open_question_stops_it(self):
        self.in_a_session()
        for name, words in (('typed', 'something is typed'), ('question', 'a question to the owner is open')):
            path = self.write(name, 'wait, I want')
            done = self.closing()
            self.assertEqual(done.returncode, 1)
            self.assertIn(words, done.stderr)
            self.assertFalse([c for c in self.calls() if c[:2] in (['pane', 'split'], ['agent', 'start'])])
            os.remove(path)

    def test_a_live_check_stops_it(self):
        self.in_a_session()
        self.write('proc/7/cmdline', 'python3\0-I\0tools/brain/brainrun.py\0check\0--quick\0')
        done = self.closing()
        self.assertEqual(done.returncode, 1)
        self.assertIn('a live check is running', done.stderr)

    def test_a_pane_the_owner_types_in_meanwhile_stays_open(self):
        self.in_a_session()
        self.env['KF_NEXT_CLOSE_AFTER'] = '2'
        self.assertEqual(self.closing().returncode, 0)
        self.write('typed', 'one more thing')
        self.assertTrue(self.stays_open())

    def test_a_pane_the_owner_spoke_in_meanwhile_stays_open(self):
        self.in_a_session()
        self.env['KF_NEXT_CLOSE_AFTER'] = '2'
        self.assertEqual(self.closing().returncode, 0)
        self.says('one more thing', '2099-01-01T00:00:00Z')
        self.assertTrue(self.stays_open())

    def test_a_message_queued_while_the_old_lead_still_answers_keeps_its_pane_open(self):
        for operation, at in (({'type': 'queue-operation', 'operation': 'enqueue', 'content': 'wait, one more thing'}, '2099-01-01T00:00:00Z'),
                              # queued just before kf-next ran and given after it: it keeps the time it was typed at
                              ({'type': 'attachment', 'attachment': {'type': 'queued_command', 'prompt': 'wait, one more thing'}}, '2026-12-06T10:00:01Z')):
            with self.subTest(operation['type']):
                self.in_a_session()
                self.env['KF_NEXT_CLOSE_AFTER'] = '2'
                self.assertEqual(self.closing().returncode, 0)
                self.entry(type='user', timestamp='2099-01-01T00:00:00Z', message={'content': [{'type': 'tool_result', 'content': 'kf-next: running'}]})
                self.entry(**operation, timestamp=at)
                self.assertTrue(self.stays_open())
                os.remove(os.path.join(self.home, '.claude/projects/p/sid-1.jsonl'))

    def test_the_pane_closes_only_once_the_old_leads_turn_has_ended(self):
        self.in_a_session()
        status = self.write('status', 'working')
        self.assertEqual(self.closing().returncode, 0)
        self.entry(type='queue-operation', operation='enqueue', content='<task-notification>a wait ended', timestamp='2099-01-01T00:00:00Z')
        end = time.time() + 60
        while self.looks() < self.looked + 3:  # the closer has seen the turn still going three times
            self.assertLess(time.time(), end, 'the closer did not look at the turn')
            time.sleep(0.05)
        self.assertNotIn(['pane', 'close', 'p1'], self.calls())
        os.remove(status)
        self.assertTrue(self.closed())

    def test_help_prints_the_whole_head_comment(self):
        done = self.run_it('--help')
        self.assertIn('On any failure the calling pane stays open', done.stdout)
        self.assertNotIn('set -uo pipefail', done.stdout)


if __name__ == '__main__':
    unittest.main()

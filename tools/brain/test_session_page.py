"""Tests for session_page.py, the hook that hands a lead session one short page at its start (#663).

Each test runs the hook as Claude Code does, as its own process with the SessionStart payload on stdin (fields seen in a
live run of 2.1.337, 2026-12-06: session_id, transcript_path, cwd, hook_event_name, source). HOME is a temporary folder
with a small handoff note, a real git checkout with a real origin, and a made-up gh and herdr first on PATH.

    python3 -I -m unittest discover -s tools/brain -p 'test_session_page.py'
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'session_page.py')
INDEX = '''# Handoff

## Goal
**The lamp works** (owner, 2026-12-01). The owner sets the next Milestone.

## Next command (one line per open lead: its task, then its file)
- **#812, the token bucket** (building): `/mattpocock-skills:implement-spec #812 (resume from the handoff note)`: `leads/812.md`.
- **#820, which lamps**: `work on #820`:
  `leads/820.md`.
- **Reminder for the owner, never started by a session**: the lamp shop.

## Done
- **#700**, long done: `leads/700.md`.
'''
TODO = '''# For the owner

## To do: a word or a few minutes

**By 8 December: sign in again.** It ends soon.

1. **#599's fix** (a damaged archive), not merged: test it first.
2. *(Joined with 1.)*

## To grill

5. **Sorting the lamps: its own session.** Bring:
   - pick 5: the lamp watcher
'''
GH = '''#!/bin/sh
[ -z "$FAKE_SLOW" ] || sleep 30
[ -z "$FAKE_OFFLINE" ] || { echo "error connecting to api.github.com" >&2; exit 1; }
cat "$HOME/maps.json"
'''
HERDR = '''#!/bin/sh
[ "$1 $2" = "agent list" ] || exit 2
echo '{"id": "cli:agent:list", "result": {"agents": [{"agent": "claude", "name": "kf-live", "pane_id": "w7:pB1"}, {"agent": "claude", "pane_id": "w7:pAR", "terminal_title_stripped": "The lamp window"}]}}'
'''


def git(cwd, *args):
    subprocess.run(['git', '-C', cwd, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], check=True, capture_output=True)


class PageCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='session-page-home-')
        self.addCleanup(shutil.rmtree, self.home, True)
        self.lead = os.path.join(self.home, 'code', 'KaijuFlow')
        self.notes = os.path.join(self.home, 'kaijuflow-notes')
        self.write('kaijuflow-notes/NEXT_SESSION.md', INDEX)
        self.write('kaijuflow-notes/owner-todo.md', TODO)
        self.write('maps.json', json.dumps([{'number': 800, 'title': 'Map: the Road to the lamp', 'body': '## Done list\n\n- [ ] Lit\n', 'labels': []}]))
        for name, text in (('gh', GH), ('herdr', HERDR)):
            os.chmod(self.write(f'bin/{name}', text), 0o755)
        self.origin = os.path.join(self.home, 'origin')
        subprocess.run(['git', 'init', '-q', '-b', 'main', self.origin], check=True)
        git(self.origin, 'commit', '-q', '--allow-empty', '-m', 'one')
        subprocess.run(['git', 'clone', '-q', self.origin, self.lead], check=True)

    def write(self, rel, text):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def hook(self, stdin=None, env=None, **fields):
        """What the hook prints; it always exits 0 and writes nothing on stderr."""
        payload = {'session_id': 's1', 'transcript_path': '', 'cwd': self.lead, 'hook_event_name': 'SessionStart',
                   'source': 'startup', **fields}
        clean = {k: v for k, v in os.environ.items() if k not in ('KF_AGENT', 'HERDR_BIN_PATH')}
        done = subprocess.run([sys.executable, '-I', HOOK], input=json.dumps(payload) if stdin is None else stdin, text=True,
                              capture_output=True, timeout=25,
                              env={**clean, 'HOME': self.home, 'PATH': f"{self.home}/bin:{os.environ['PATH']}", **(env or {})})
        self.assertEqual((done.returncode, done.stderr), (0, ''))
        return done.stdout

    def page(self, **kw):
        out = json.loads(self.hook(**kw))
        self.assertEqual(out['hookSpecificOutput']['hookEventName'], 'SessionStart')
        return out['hookSpecificOutput']['additionalContext']


class WhatItSaysTest(PageCase):
    def test_the_milestone_and_the_goal(self):
        page = self.page()
        self.assertIn('Milestone: #800 Map: the Road to the lamp', page)
        self.assertIn('The lamp works (owner, 2026-12-01).', page)

    def test_it_says_the_index_need_not_be_read_too(self):
        self.assertIn('This page is the handoff note\'s index in short: do not read NEXT_SESSION.md as well', self.page())

    def test_whether_the_milestone_is_finished_or_still_has_no_done_list(self):
        for labels, body, said in (
                (['milestone:current', 'milestone:finished'], '## Done list\n\n- [x] Lit\n  Proof: seen\n',
                 '#800 Map: the Road to the lamp: finished, the owner sets the next one with `/milestone`\n'),
                (['milestone:current'], None, '#800 Map: the Road to the lamp: no Done list yet (approved, being written; if that was cut off, the owner types `/milestone`)\n'),
                (['milestone:current'], '## Done list\n\n- [ ] Lit\n', '#800 Map: the Road to the lamp\n')):
            with self.subTest(said):
                self.write('maps.json', json.dumps([{'number': 800, 'title': 'Map: the Road to the lamp', 'body': body,
                                                     'labels': [{'name': x} for x in labels]}]))
                self.assertIn('Milestone: ' + said, self.page())

    def test_a_lead_paused_with_its_milestone_is_no_open_lead_and_its_command_is_not_given(self):
        self.write('kaijuflow-notes/NEXT_SESSION.md', INDEX.replace('- **#820, which lamps**', '- **Paused with the lamp: #820, which lamps**').replace(
            '- **Reminder', '- **Paused with the lamp: the order after #812**: #830, then #831.\n- **Reminder'))
        page = self.page()
        self.assertIn('Paused with their Milestone, start none of them (only the owner goes back, with `/milestone`): #820, '
                      'which lamps; the order after #812\n', page)
        for words in ('work on #820', 'leads/820.md', '#830'):
            self.assertNotIn(words, page)
        self.assertIn('leads/812.md', page)

    def test_many_paused_leads_stay_under_3000_characters(self):
        page = self.leads(*(f'**Paused with the lamp: #{n}, {"a long name " * 9}**: `work on #{n}`: `leads/{n}.md`.' for n in range(900, 960)),
                          '**#812**: `work on #812`: `leads/812.md`.')
        self.assertIn('`work on #812`', page)
        self.assertIn('Paused with their Milestone', page)

    def test_no_milestone_set(self):
        self.write('maps.json', '[]')
        self.assertIn('Milestone: none is set (only the owner sets one, with `/milestone`)', self.page())

    def test_each_open_lead_has_its_next_command_and_its_file(self):
        page = self.page()
        self.assertIn('- #812, the token bucket (building): `/mattpocock-skills:implement-spec #812 (resume from the handoff '
                      'note)`: `leads/812.md`.\n', page)
        self.assertIn('- #820, which lamps: `work on #820`: `leads/820.md`.\n', page)
        self.assertNotIn('#700', page)

    def test_what_waits_on_the_owner(self):
        for name, waits in (('kf-live', 'owner'), ('kf-gone', 'owner'), ('w7:pAR', 'owner')):  # w7:pAR: opened by hand, no name (#656)
            self.write(f'kaijuflow-notes/now/{name}.json', json.dumps(
                {'session': name, 'at': '2026-12-06T20:00:00Z', 'doing': f'{name} asks about lamps', 'waits_on': waits,
                 'how': 'Say `go`.', 'paused': None}))
        waits = self.page().split('Waits on the owner')[1]
        for words in ('kf-live: kf-live asks about lamps. Say `go`.', '"The lamp window": w7:pAR asks about lamps.', 'Reminder for the owner, never started by a session: the lamp shop.',
                      'By 8 December: sign in again.', "#599's fix", 'Sorting the lamps'):
            self.assertIn(words, waits)
        for words in ('kf-gone', 'Joined with', 'pick 5'):
            self.assertNotIn(words, waits)

    def test_how_far_the_checkout_is_behind_main(self):
        self.assertIn('Checkout: on main, up to date with origin/main', self.page())
        git(self.origin, 'commit', '-q', '--allow-empty', '-m', 'two')
        git(self.origin, 'commit', '-q', '--allow-empty', '-m', 'three')
        self.assertIn('Checkout: on main, 2 commits behind origin/main', self.page())

    def test_another_branch_and_uncommitted_changes(self):
        git(self.lead, 'switch', '-q', '-c', 'lamps')
        self.write('code/KaijuFlow/a.txt', 'a')
        git(self.lead, 'add', 'a.txt')
        self.assertIn('Checkout: on lamps, up to date with origin/main, 1 uncommitted file', self.page())

    def test_it_stays_under_3000_characters_and_keeps_every_lead(self):
        leads = ''.join(f'- **#{n}, a lead**: `work on #{n}` {"and its long story " * 40}: `leads/{n}.md`.\n' for n in range(900, 908))
        self.write('kaijuflow-notes/NEXT_SESSION.md', f'## Goal\n{"a goal " * 300}\n\n## Next command\n{leads}')
        self.write('kaijuflow-notes/owner-todo.md', ''.join(f'{n}. **Thing {n}** {"to do " * 80}\n' for n in range(1, 60)))
        page = self.page()
        self.assertLess(len(page), 3000)
        for n in range(900, 908):
            self.assertIn(f'work on #{n}', page)
            self.assertIn(f'leads/{n}.md', page)
        self.assertIn('more in ~/kaijuflow-notes/owner-todo.md', page)
        self.assertIn('Checkout: on main', page)

    def test_a_long_to_do_list_does_not_cut_what_the_index_says_to_type(self):
        reminder = f'- **Reminder for the owner** ({"why " * 60}): `grill me on owner-todo.md`.\n'
        self.write('kaijuflow-notes/NEXT_SESSION.md', INDEX.replace('## Done', reminder + '\n## Done'))
        self.write('kaijuflow-notes/owner-todo.md', ''.join(f'{n}. **Thing {n}** {"to do " * 80}\n' for n in range(1, 12)))
        page = self.page()
        self.assertIn('`grill me on owner-todo.md`.', page)
        self.assertIn('Thing 11', page)

    def leads(self, *lines):
        self.write('kaijuflow-notes/NEXT_SESSION.md', '## Next command\n' + ''.join(f'- {x}\n' for x in lines))
        page = self.page()
        self.assertLess(len(page), 3000)
        return page

    def test_a_next_command_is_never_cut_in_the_middle(self):
        command = '`/mattpocock-skills:implement-spec #%d (resume from the handoff note, then the second wave)`'
        page = self.leads(*(f'**#{n}, `/lamps` and the rest** ({"the owner said go; " * 12}building): {command % n}: `leads/{n}.md`.'
                            for n in range(900, 909)))
        for n in range(900, 909):
            self.assertIn(command % n, page)
            self.assertIn(f'`leads/{n}.md`', page)
        self.assertNotIn('left out', page)

    def test_a_line_there_is_no_room_for_is_left_out_whole_and_counted(self):
        command = '`work on #%d ' + 'and the next lamp ' * 20 + 'to its end`'
        page = self.leads(*(f'**#{n}**: {command % n}: `leads/{n}.md`.' for n in range(900, 912)),
                          f'**Reminder**: `grill me on {"lamps " * 600}`.', '**#950**: say go, in plain words: `leads/950.md`.')
        listed = [n for n in range(900, 912) if f'#{n}' in page]
        self.assertTrue(listed)
        for n in listed:
            self.assertIn(command % n, page)
        self.assertIn(f'- {12 - len(listed)} left out whole, no room: read ~/kaijuflow-notes/NEXT_SESSION.md', page)
        self.assertIn('- 1 left out whole, no room', page.split('Waits on the owner')[1])
        self.assertIn('- #950: say go, in plain words: `leads/950.md`.', page)


class NeverInTheWayTest(PageCase):
    def test_offline_it_says_so_and_still_gives_the_note(self):
        shutil.rmtree(self.origin)
        page = self.page(env={'FAKE_OFFLINE': '1'})
        self.assertIn('Milestone: GitHub did not answer (offline?)', page)
        self.assertIn('as of the last fetch: origin did not answer', page)
        self.assertIn('leads/812.md', page)

    def test_a_github_that_hangs_holds_the_start_a_few_seconds_at_most(self):
        began = time.monotonic()
        page = self.page(env={'FAKE_SLOW': '1'})
        self.assertLess(time.monotonic() - began, 8)  # the registered timeout is 10 s
        self.assertIn('GitHub did not answer', page)

    def test_no_note_says_so(self):
        shutil.rmtree(self.notes)
        page = self.page()
        self.assertIn('NEXT_SESSION.md could not be read', page)
        self.assertIn('Checkout: on main', page)

    def test_nothing_for_a_helper_another_folder_or_a_session_carried_on(self):
        self.assertEqual(self.hook(env={'KF_AGENT': 'build-812'}), '')
        for cwd in (self.lead + '/tools', os.path.join(self.home, 'code', 'KF-wt-812'), ''):
            self.assertEqual(self.hook(cwd=cwd), '', cwd)
        for source in ('resume', 'compact'):  # it has its page, or the summary of it
            self.assertEqual(self.hook(source=source), '', source)
        self.assertNotEqual(self.hook(source='clear'), '')

    def test_a_bad_payload_never_fails_a_start(self):
        for stdin in ('not json', '[]', ''):
            self.assertEqual(self.hook(stdin=stdin), '')


if __name__ == '__main__':
    unittest.main()

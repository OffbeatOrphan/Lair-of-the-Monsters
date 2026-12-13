"""Tests for `kf-close-panes` (#674): a finished helper's pane closes at once when its work is merged, its lead is done with it
and what it has for the owner is passed on; any other pane stays open. The real command runs against a made-up herdr (its answers' layout: herdr on Brain, 2026-12-06), sample
transcripts, a real process for each pane and a real git repo whose "GitHub" is a folder. No herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_close_panes.py'
"""
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid

import kf_agent_record
import kf_now
import kf_state

HERE = os.path.dirname(os.path.abspath(__file__))
SID, LEAD = str(uuid.uuid4()), str(uuid.uuid4())  # their own each run: processes are found by them, another suite's running at the same time too (#688)
RULE = '─' * 60
MIN = 60
HERDR = '''#!/usr/bin/env python3
import json, os, sys
home = os.environ['HOME']
with open(home + '/herdr.json') as f:
    panes = json.load(f)
what, arg = sys.argv[1:3], sys.argv[3:]
def say(**result):
    print(json.dumps({'result': result}))
def fail(code):
    print(json.dumps({'error': {'code': code}}), file=sys.stderr)
    sys.exit(1)
if what == ['tab', 'get']:
    say(tab={'pane_count': len([p for p in panes if p['tab_id'] == arg[0]])})
elif what == ['agent', 'list']:
    say(agents=panes)
elif what == ['agent', 'get']:
    found = [p for p in panes if p['name'] == arg[0]]
    say(agent=found[0]) if found else fail('agent_not_found')
else:
    pane = next((p for p in panes if p['pane_id'] in arg), None) or fail('pane_not_found')
    if what == ['pane', 'get']:
        say(pane={k: v for k, v in pane.items() if k != 'name'})
    elif what == ['pane', 'process-info']:
        say(process_info={'foreground_processes': [{'name': 'claude', 'pid': pane['pid'], 'argv': pane['argv']}]})
    elif what == ['pane', 'read']:
        looks = pane['screens']
        print(looks[0])
        if looks[1:]:
            looks.pop(0)
    elif what == ['pane', 'send-text'] and pane.get('tiny'):  # it shows only the end of a long text, under another rule
        pane['typed'], pane['empty'], rule = arg[1], pane['screens'], chr(0x2500) * 60
        pane['screens'] = [chr(0x2500) * 3 + ' ' + chr(0x2191) + ' 1 more ' + rule + '\\r\\n  ' + arg[1][-30:] + '\\r\\n' + rule]
        with open(home + '/tries', 'a') as f:
            print(pane['pane_id'], file=f)
    elif what == ['pane', 'send-keys'] and pane.get('tiny'):
        assert arg[1:] == ['backspace'] * len(pane['typed']), arg
        pane['screens'] = pane['empty']
    elif what == ['pane', 'send-text']:
        pane['typed'], pane['screens'] = arg[1], [shown.replace(chr(160), chr(160) + arg[1]) for shown in pane['screens']]
    elif what == ['pane', 'send-keys']:
        assert arg[1:] == ['enter'], arg
        with open(home + '/sent', 'a') as f:
            print(pane['pane_id'], pane['typed'], file=f)
    elif what == ['pane', 'move']:  # a pane of a tab not on screen gets its new size only with the next split or close
        assert arg[1:] == ['--new-tab', '--label', pane['name'], '--no-focus'], arg
        pane['tab_id'] = 'new'
    elif what == ['pane', 'split']:
        assert pane['tab_id'] == 'new' and '--no-focus' in arg, arg
        panes.append({'name': None, 'pane_id': 'w7:spare', 'tab_id': 'new'})
        say(pane=panes[-1])
    elif what == ['pane', 'close']:
        panes.remove(pane)
        if pane['pane_id'] == 'w7:spare':
            big = next(p for p in panes if p['tab_id'] == 'new')
            big['scroll']['viewport_rows'], big['screens'] = 44, big['big']
    with open(home + '/herdr.json', 'w') as f:
        json.dump(panes, f)
'''


GH = '''#!/usr/bin/env python3
import os, sys
assert sys.argv[1:8] == ['pr', 'list', '--state', 'open', '--base', 'main', '--limit'], sys.argv
print(open(os.environ['HOME'] + '/prs.json').read())
'''


def screen(typed=''):
    return f'DONE\r\n{RULE}\r\n❯\xa0{typed}\r\n{RULE}\r\n  footer'


class Case(unittest.TestCase):
    """A builder, fix-812, whose work was merged into main 40 minutes ago, 50 minutes after it finished; its lead has ended a
    turn since."""

    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix='kf-close-panes-'))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.env = dict(os.environ, HOME=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', KF_CLOSE_PAUSE='0', KF_TYPE_PAUSE='0',
                        GIT_CONFIG_GLOBAL='/dev/null', **{f'GIT_{who}_{what}': 'test@example.invalid'
                                                          for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        for name in ('CLAUDE_CODE_SESSION_ID', 'HERDR_BIN_PATH', 'KF_AGENT'):
            self.env.pop(name, None)
        for name, text in (('bin/herdr', HERDR), ('bin/gh', GH), ('.local/bin/kf-alert', '#!/bin/sh\necho "$@" >> ~/alerts\n')):
            os.chmod(self.write(name, text), 0o755)
        self.prs()
        self.notes = f'{self.home}/kaijuflow-notes'
        self.report = f'{self.notes}/fix-812/report.md'
        self.wt, self.lantern = f'{self.home}/code/wt-812', f'{self.home}/code/lantern'
        self.github()
        self.panes = []
        self.pane('fix-812', SID, self.wt)
        self.pane('lead', LEAD, self.lantern, kf_agent=False)
        self.lead((30, 'end', ''))
        self.talk()
        self.record()
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n')

    def write(self, path, text, ago=0):
        path = os.path.join(self.home, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        os.utime(path, (time.time() - ago,) * 2)
        return path

    # --- git and its GitHub

    def git(self, *argv, cwd=None, ago=90 * MIN):
        at = f'{int(time.time() - ago)} +0000'
        return subprocess.run(['git', *argv], cwd=cwd or self.wt, check=True, capture_output=True, text=True,
                              env=dict(self.env, GIT_COMMITTER_DATE=at, GIT_AUTHOR_DATE=at)).stdout.strip()

    def github(self):
        self.git('init', '-q', '--bare', '-b', 'main', f'{self.home}/github.git', cwd=self.home)
        self.git('init', '-q', '-b', 'main', self.lantern, cwd=self.home)
        self.git('remote', 'add', 'origin', f'{self.home}/github.git', cwd=self.lantern)
        self.write(f'{self.lantern}/package.json', '{"scripts": {}}')
        self.git('add', '-A', cwd=self.lantern)
        self.git('commit', '-q', '-m', 'start', cwd=self.lantern, ago=300 * MIN)
        self.git('push', '-q', 'origin', 'main', cwd=self.lantern)
        self.git('worktree', 'add', '-q', '-b', 'fix-812', self.wt, cwd=self.lantern)
        self.sha = self.commit()
        self.merge(ago=40 * MIN)

    def commit(self, push=True):
        self.git('commit', '-q', '--allow-empty', '-m', 'work')
        if push:
            self.git('push', '-q', 'origin', 'HEAD')
        return self.git('rev-parse', 'HEAD')

    def merge(self, branch='fix-812', into='main', ago=40 * MIN):
        """What a merge on GitHub does: only GitHub's side moves."""
        there = tempfile.mkdtemp(dir=self.home)
        self.git('clone', '-q', f'{self.home}/github.git', there, cwd=self.home)
        self.git('switch', '-q', *([into] if into == 'main' else ['-c', into]), cwd=there)
        self.git('merge', '-q', '--no-ff', '-m', f'Merge {branch}', f'origin/{branch}', cwd=there, ago=ago)
        self.git('push', '-q', 'origin', into, cwd=there)

    def unmerge(self):
        """GitHub's main as it was before the work came in."""
        self.git('push', '-q', '-f', 'origin', 'main', cwd=self.lantern)

    def prs(self, **heads):
        """The open PRs into main: each branch with the ticket its PR closes."""
        self.write('prs.json', json.dumps([{'headRefName': head.replace('_', '-'), 'closingIssuesReferences': [{'number': n}]}
                                           for head, n in heads.items()]))

    # --- herdr and the session

    def pane(self, name, sid, cwd, kf_agent=True, **facts):
        p = subprocess.Popen(['sleep', '60'], env={'PATH': os.environ['PATH'], **({'KF_AGENT': name} if kf_agent else {})})
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.panes.append({'name': name, 'agent': 'claude', 'pane_id': f'w7:p{len(self.panes)}', 'agent_status': 'done',
                           'agent_session': {'value': sid}, 'cwd': cwd, 'focused': False,
                           'tab_id': 'w7:t1', 'scroll': {'offset_from_bottom': 0, 'viewport_rows': 18},
                           'pid': p.pid, 'argv': ['claude', '--model', 'opus', '--effort', 'high'], 'screens': [screen()], **facts})

    def talk(self, *entries, prompt='Fix it. End with `DONE <branch> <sha>`.', sid=SID):
        """The session's transcript: its prompt 120 minutes ago, its last message 90 minutes ago, then `entries`."""
        lines = [{'type': who, 'timestamp': kf_state.iso(time.time() - ago * MIN),
                  'message': {'content': text if who == 'user' else [{'type': 'text', 'text': text}]}}
                 for ago, who, text in [(120, 'user', prompt), (90, 'assistant', 'All done.'), *entries]]
        self.write(f'.claude/projects/-wt/{sid}.jsonl', ''.join(json.dumps(x) + '\n' for x in lines), ago=50 * MIN)

    def lead(self, *entries):
        """The lead's transcript, as (minutes ago, who, text): 'end' is a turn's end, 'tool' what a command printed."""
        kinds = {'end': lambda _: {'type': 'system', 'subtype': 'turn_duration'},
                 'user': lambda text: {'type': 'user', 'message': {'content': text}},
                 'tool': lambda text: {'type': 'user', 'message': {'content': [{'type': 'tool_result', 'content': text}]}},
                 'asked': lambda text: {'type': 'assistant', 'message': {'content': [{'type': 'tool_use', 'input': {'command': text}}]}}}
        self.write(f'.claude/projects/-lead/{LEAD}.jsonl', ''.join(json.dumps(
            {**kinds[who](text), 'timestamp': kf_state.iso(time.time() - ago * MIN)}) + '\n' for ago, who, text in entries))

    def there(self, name):
        """What a stand-in wrote down."""
        try:
            with open(f'{self.home}/{name}') as f:
                return f.read()
        except FileNotFoundError:
            return ''

    def record(self, name='fix-812', **facts):
        kf_agent_record.write(self.notes, {'name': name, 'ticket': 812, 'report': self.report, 'cwd': self.wt,
                                           'started': kf_state.iso(time.time() - 120 * MIN), 'lead': LEAD, **facts})

    def say(self, text, ago=90 * MIN):
        self.write(self.report, text, ago)

    # --- the command

    def run_it(self, *argv):
        """The panes it closed."""
        with open(f'{self.home}/herdr.json', 'w') as f:
            json.dump(self.panes, f)
        done = subprocess.run([f'{HERE}/kf-close-panes', '--repo', self.lantern, *argv], env=self.env, cwd=self.home,
                              capture_output=True, text=True, timeout=30)
        self.out = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, self.out)
        with open(f'{self.home}/herdr.json') as f:
            left = [p['name'] for p in json.load(f)]
        return [p['name'] for p in self.panes if p['name'] not in left]

    def closes(self):
        self.assertEqual(self.run_it(), ['fix-812'], self.out)

    def stays(self, why):
        self.assertEqual(self.run_it(), [], self.out)
        self.assertIn(why, self.out)


class Builder(Case):
    def test_its_pane_closes_at_once_when_its_lead_ends_a_turn_after_the_merge(self):
        self.unmerge()
        self.merge(ago=20)
        self.stays('its lead has not ended a turn since')
        self.lead((0, 'end', ''))
        self.closes()

    def test_a_wait_on_it_after_its_pane_closed_still_finds_it_finished(self):  # a new lead's, after a handoff
        self.closes()
        done = subprocess.run([f'{HERE}/kf-wait-agent', 'fix-812', '--now'], env=self.env, cwd=self.home, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('FINISHED AND CHECKED', done.stdout)

    def test_merged_but_its_lead_is_still_in_the_turn_that_may_send_it_on(self):  # #671's second part, 2026-12-06
        self.lead((41, 'end', ''), (39, 'user', 'merged'), (38, 'asked', 'herdr agent prompt fix-812 "Part 2"'))
        self.stays('its lead has not ended a turn since')

    def test_its_report_or_last_message_is_newer_than_its_leads_last_turn(self):
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n', ago=10 * MIN)
        self.stays('its lead has not ended a turn since')
        self.say(f'Built it.\n\nDONE fix-812 {self.sha}\n')
        self.talk((5, 'assistant', 'One more thing.'))
        self.stays('its lead has not ended a turn since')

    def test_its_lead_is_gone_or_no_session_started_it(self):
        self.lead((41, 'end', ''))
        self.panes.pop()
        self.closes()
        self.record(lead=None)
        self.closes()

    def test_a_record_from_before_674(self):
        kf_agent_record.write(self.notes, {'name': 'fix-812', 'ticket': 812, 'report': self.report, 'cwd': self.wt,
                                           'started': kf_state.iso(time.time() - 120 * MIN)})
        self.stays('cannot tell who its lead is')

    def test_merged_into_its_specs_integration_branch(self):
        self.unmerge()
        self.merge(into='lamps-800')
        self.stays('not merged yet')  # no PR says that branch is its spec's
        self.prs(lamps_800=813)
        self.stays('not merged yet')  # another ticket's
        self.prs(lamps_800=812)
        self.closes()

    def test_a_merge_made_here_counts_from_its_push(self):  # the lead tests it first, and ends turns meanwhile
        self.unmerge()
        self.git('switch', '-q', '-c', 'lamps-800', 'main', cwd=self.lantern)
        self.git('merge', '-q', '--no-ff', '-m', 'Merge #812', 'fix-812', cwd=self.lantern, ago=40 * MIN)
        self.prs(lamps_800=812)
        self.stays('not merged yet')
        self.git('push', '-q', 'origin', 'lamps-800', cwd=self.lantern, ago=10 * MIN)
        self.stays('its lead has not ended a turn since')
        self.lead((0, 'end', ''))
        self.closes()

    def test_its_own_branch_with_an_open_pr_is_not_merged(self):
        self.unmerge()
        self.prs(fix_812=812)
        self.stays('not merged yet')

    def test_github_does_not_say_which_prs_are_open(self):
        self.unmerge()
        self.write('bin/gh', '#!/bin/sh\nexit 1\n')
        self.stays('GitHub did not say which PRs are open')

    def test_its_branch_and_worktree_tidied_after_the_merge(self):
        self.git('worktree', 'remove', self.wt, cwd=self.lantern)
        self.git('branch', '-D', 'fix-812', cwd=self.lantern)
        self.git('push', '-q', 'origin', ':fix-812', cwd=self.lantern)
        self.closes()


class ForTheOwner(Case):
    """No pane stays open to be read: what it has for the owner reaches them another way first."""
    WORDS = 'The lamp is teal now.\n\n- Keep it teal, or blue?'

    def setUp(self):
        super().setUp()
        self.has(self.WORDS)

    def has(self, words):
        self.say(f'Built it.\n\n## For the owner\n{words}\n\nDONE fix-812 {self.sha}\n')

    def log(self):
        return self.there('.local/share/kf-run/closed-panes.log')

    def test_its_lead_was_given_it_and_ended_a_turn(self):
        self.lead((50, 'tool', '--- report\n   12\tThe lamp is teal now.\n   13\t\n   14\t- Keep it teal, or blue?\n'), (30, 'end', ''))
        self.closes()
        self.assertIn('given to its lead', self.log())
        self.assertEqual(self.there('sent') + self.there('alerts'), '')

    def test_given_in_the_turn_still_going(self):
        self.lead((30, 'end', ''), (1, 'tool', self.WORDS))
        self.assertEqual(self.run_it(), [], self.out)

    def test_a_lead_not_given_all_of_it_is_told_once(self):
        self.lead((50, 'tool', 'The lamp is teal now.'), (49, 'asked', self.WORDS), (30, 'end', ''))
        self.stays('told its lead')
        self.assertEqual(self.there('sent'), 'w7:p1 kf-close-panes: fix-812 has words for the owner. Run `kf-close-panes '
                                             '--for-owner fix-812` and tell the owner in full.\n')
        told = (9, 'user', self.there('sent')[6:])
        for entries in ((told,), (told, (8, 'end', '')), ((12, *told[1:]),)):
            self.lead((30, 'end', ''), *entries)
            self.stays('has been told')
        self.assertEqual(self.there('sent').count('\n'), 1)
        self.lead((30, 'end', ''), (12, *told[1:]), (11, 'end', ''))  # it did something else
        self.stays('told its lead')
        self.assertEqual(self.there('sent').count('\n'), 2)
        self.lead((12, *told[1:]), (11, 'tool', self.WORDS), (10, 'end', ''))
        self.closes()

    def test_a_lead_at_work_or_with_text_typed_is_told_later(self):
        self.panes[1]['agent_status'] = 'working'
        self.assertEqual(self.run_it(), [], self.out)
        self.panes[1].update(agent_status='idle', screens=[screen('wait, one m')])
        self.assertEqual(self.run_it(), [], self.out)
        self.assertEqual(self.there('sent'), '')

    def test_a_lead_that_waits_on_the_owner_or_has_them_in_its_pane_is_told_later(self):
        def now(session='lead', **facts):
            kf_now.write(self.notes, session, {'session': session, 'waits_on': None, 'paused': None, **facts})
        pane = dict(self.panes[1])
        for why, change in (('question', lambda: self.panes[1].update(tokens={'ask': '❓ go?'})),
                            ('waits on the owner', lambda: now(waits_on='owner')),
                            ('paused', lambda: now(paused='the lamp')),
                            ('paused', lambda: now('w7:p1', paused='the lamp')),  # filed before it had a name
                            ('the owner is in its lead', lambda: self.panes[1].update(focused=True))):
            with self.subTest(why):
                change()
                self.stays(why)
                self.assertEqual(self.there('sent'), '')
                self.panes[1] = dict(pane)
                shutil.rmtree(f'{self.notes}/now', ignore_errors=True)
        self.stays('told its lead')

    def test_a_lead_whose_compact_is_on_its_way_is_told_later(self):
        lock = self.write(f'.local/share/kf-run/compacts/{LEAD}/lock', '')
        with open(lock) as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            self.stays('a compact of this session is already on its way')
        self.assertEqual(self.there('sent'), '')
        self.stays('told its lead')

    def test_a_lead_pane_too_small_for_the_message_is_tried_once_and_the_words_go_on_the_board(self):
        self.panes[1]['tiny'] = True
        self.stays('on the status board')
        self.assertEqual([x['text'] for x in self.left()], [self.WORDS])
        self.assertEqual(self.there('alerts').count('\n'), 1)
        self.run_it('--read', 'fix-812')
        self.closes()
        self.assertTrue(self.left()[0]['read'])  # what the owner has read does not come back
        self.assertEqual((self.there('tries'), self.there('sent'), self.there('alerts').count('\n')), ('w7:p1\n', '', 1))
        self.assertIn('on the status board', self.log())

    def test_what_its_lead_is_told_to_run_prints_it_whole(self):
        self.panes[0]['tokens'] = {'ask': '❓ a brass foot?'}
        self.talk((80, 'assistant', 'Which shade?\n- dark\n- light'))
        self.run_it('--for-owner', 'fix-812')
        self.assertEqual(self.out, f'{self.WORDS}\n\nWhich shade?\n- dark\n- light\n\n❓ a brass foot?\n')

    def test_a_question_in_its_last_message_or_red_line_is_passed_on_too(self):
        self.has('Nothing.')
        self.closes()
        self.panes[0]['tokens'] = {'ask': '❓ teal or blue?'}
        self.stays('told its lead')
        self.panes[0]['tokens'] = {}
        self.talk((80, 'assistant', 'Which one?\n- teal\n- blue'))
        self.stays('told its lead')

    def left(self):
        """What the status board reads."""
        folder = f'{self.notes}/for-owner'
        return [kf_state.read(folder, f[:-5]) for f in sorted(os.listdir(folder)) if f.endswith('.json')] if os.path.isdir(folder) else []

    def test_with_its_lead_gone_it_goes_on_the_status_board(self):
        self.panes.pop()
        self.closes()
        self.assertEqual([(x['name'], x['ticket'], x['text'], x['read']) for x in self.left()], [('fix-812', 812, self.WORDS, None)])
        self.assertEqual(self.there('alerts'), 'A finished helper left you a question on the status board: fix-812.\n')
        self.assertIn('on the status board', self.log())
        self.run_it('--read', 'fix-812')
        self.assertTrue(self.left()[0]['read'])

    def test_no_voice_for_what_asks_nothing(self):
        self.panes.pop()
        self.has('The lamp is teal now.')
        self.closes()
        self.assertEqual((len(self.left()), self.there('alerts')), (1, ''))

    def test_the_lead_that_took_over_was_given_it(self):
        self.lead((50, 'tool', self.WORDS), (30, 'end', ''))
        self.record(lead=str(uuid.uuid4()))
        self.write(f'.claude/projects/-lead/{kf_agent_record.read(self.notes, "fix-812")["lead"]}.jsonl', '')
        self.closes()
        self.assertEqual(self.left(), [])

    def test_not_on_the_board_it_stays_open(self):
        self.panes.pop()
        self.write(f'{self.notes}/for-owner', 'in the way')
        self.stays('cannot tell')
        self.assertEqual(self.there('alerts'), '')

    def test_dry_tells_nobody(self):
        self.assertEqual(self.run_it('--dry'), [])
        self.panes.pop()
        self.assertEqual(self.run_it('--dry'), [])
        self.assertEqual((self.left(), self.there('sent'), self.there('alerts')), ([], '', ''))


class StaysOpen(Case):
    """What must never be closed."""

    def test_at_work_at_a_question_or_unknown(self):
        for status in ('working', 'blocked', 'unknown', None):
            with self.subTest(status):
                self.panes[0]['agent_status'] = status
                self.stays('herdr says it is')

    def test_a_command_it_started_still_runs(self):
        p = subprocess.Popen(['sleep', '61'], env=dict(self.env, CLAUDE_CODE_SESSION_ID=SID))
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.stays('still running: sleep 61')

    def test_a_prompt_after_its_report(self):
        self.talk((60, 'user', 'And the other lamp?'), (59, 'assistant', 'Looking.'))
        self.stays('older than its last prompt')

    def test_sent_back_for_repairs_with_another_report(self):
        self.talk((60, 'user', f'Repair it. Report: {self.notes}/fix-812/fix.md. End with `DONE <branch> <sha>`.'), (59, 'assistant', 'On it.'))
        self.stays('fix.md')
        self.write(f'{self.notes}/fix-812/fix.md', f'DONE fix-812 {self.sha}\n', ago=58 * MIN)
        self.closes()

    def test_no_report_or_one_that_says_blocked(self):
        self.say('BLOCKED: teal or blue?\n')
        self.stays('teal or blue?')
        os.remove(self.report)
        self.stays('no finished report')
        self.record(report=None)
        self.stays('no report')

    def test_work_not_committed(self):
        self.write(f'{self.wt}/new.ts', 'x')
        self.stays('not committed')

    def test_work_not_committed_on_another_branch(self):  # its own branch is merged and gone
        self.git('switch', '-q', '-c', 'next-813')
        self.git('branch', '-D', 'fix-812')
        self.write(f'{self.wt}/new.ts', 'x')
        self.stays('not committed')

    def test_a_commit_not_pushed(self):
        self.commit(push=False)
        self.stays('another commit')

    def test_a_commit_not_pushed_on_another_branch(self):
        self.git('switch', '-q', '-c', 'next-813')
        self.commit(push=False)
        self.stays('not pushed')

    def test_a_commit_not_pushed_on_its_branch_that_is_checked_out_nowhere(self):
        self.commit(push=False)
        self.git('switch', '-q', '--detach', self.sha)
        self.stays('newer work')

    def test_a_newer_commit_only_in_an_integration_branch(self):
        self.commit()
        self.merge(into='lamps-800')
        self.stays('newer work')
        self.git('worktree', 'remove', self.wt, cwd=self.lantern)
        self.git('branch', '-D', 'fix-812', cwd=self.lantern)
        self.stays('newer work')  # GitHub's copy of the branch has it

    def test_github_does_not_answer(self):
        self.git('remote', 'set-url', 'origin', f'{self.home}/gone.git')
        self.stays('GitHub')

    def test_text_in_its_input_line(self):
        for typed in ('wait, one m', '[Image #1]'):
            with self.subTest(typed):
                self.panes[0]['screens'] = [screen(typed)]
                self.stays('typed in the input line')

    def test_text_typed_between_the_two_looks(self):
        self.panes[0]['screens'] = [screen(), screen('w')]
        self.stays('typed in the input line')

    def test_an_input_line_that_cannot_be_seen(self):
        for shown in ('DONE', f'{RULE}\r\n Trust this folder?\r\n{RULE}', f'─── ↑ 3 more {RULE}\r\n❯\xa0\r\n{RULE}'):
            with self.subTest(shown):
                self.panes[0]['screens'] = [shown]
                self.stays('cannot be seen')
        self.panes[0].update(screens=[screen()], scroll={'offset_from_bottom': 4, 'viewport_rows': 18})
        self.stays('cannot be seen')

    def test_the_pane_the_owner_is_in(self):
        self.panes[0]['focused'] = True
        self.stays('the owner is in it')

    def test_a_lead_or_the_owners_own_pane(self):
        self.panes[0]['name'] = None
        self.stays('not a helper')
        self.panes[0]['name'] = 'kf-1206-162052'  # kf-next's: no kf-agent record
        self.stays('not a helper')

    def test_a_session_under_a_helpers_name_that_kf_agent_did_not_start(self):
        self.panes = []
        self.pane('fix-812', SID, self.wt, kf_agent=False)
        self.stays('not a helper')

    def test_a_helper_that_leads(self):
        for session in ('w7:p0', 'fix-812'):  # kf-now files it under the pane's id when it knows no name (#656)
            with self.subTest(session):
                path = kf_state.write(f'{self.notes}/now', session, {'session': session, 'doing': 'x'})
                self.stays('not a helper')
                os.remove(path)

    def test_another_session_in_the_pane_by_now(self):
        self.panes[0]['agent_session'] = {'value': None}
        self.stays('cannot tell')

    def test_something_unforeseen_leaves_it_open_and_the_next_one_is_looked_at(self):
        self.pane('odd-813', SID, self.wt)
        self.panes.reverse()
        self.write(f'{self.notes}/agents/odd-813.json', '["odd"]')
        self.closes()
        self.assertIn('odd-813: stays open: cannot tell', self.out)

    def test_herdr_is_not_running(self):
        self.write('bin/herdr', '#!/bin/sh\necho no server >&2; exit 1\n')
        done = subprocess.run([f'{HERE}/kf-close-panes'], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stderr), (1, 'kf-close-panes: herdr agent list failed: no server\n'))

    def test_dry_closes_nothing(self):
        self.assertEqual(self.run_it('--dry'), [])
        self.assertIn('fix-812: would close', self.out)


class TooSmall(Case):
    """In a stack of panes the lower ones are 2 rows high: no input line shows. One that may close by everything else gets a
    tab of its own, where it does."""

    def setUp(self):
        super().setUp()
        self.panes[0].update(scroll={'offset_from_bottom': 0, 'viewport_rows': 2}, screens=['◐ medium'], big=[screen()])

    def tab(self):
        with open(f'{self.home}/herdr.json') as f:
            return json.load(f)[0]['tab_id']

    def test_it_closes_once_its_input_line_is_seen_to_be_empty(self):
        self.closes()

    def test_text_in_its_input_line(self):
        self.panes[0]['big'] = [screen('half a thou')]
        self.stays('typed in the input line')
        self.assertEqual(self.tab(), 'new')

    def test_one_that_stays_open_anyway_is_not_moved(self):
        self.unmerge()
        self.stays('not merged yet')
        self.assertEqual(self.tab(), 'w7:t1')

    def test_dry_moves_nothing(self):
        self.assertEqual(self.run_it('--dry'), [])
        self.assertIn('would close', self.out)
        self.assertEqual(self.tab(), 'w7:t1')

    def test_alone_in_its_tab_there_is_no_more_room(self):
        self.panes.pop()
        self.stays('cannot be seen')
        self.assertEqual(self.tab(), 'w7:t1')


class NoCommit(Case):
    """A reviewer or a researcher: no work of its own. Its kf-agent record has the commit its folder was at and the session
    that started it."""

    def setUp(self):
        super().setUp()
        self.talk(prompt='Review it. End with `DONE review-spec`.')
        self.say('All good.\n\nDONE review-spec\n')
        self.record(commit=self.sha)

    def test_closes_when_the_work_it_looked_at_is_merged(self):
        self.closes()
        self.unmerge()
        self.merge(ago=10 * MIN)
        self.stays('its lead has not ended a turn since')

    def test_the_work_it_looked_at_is_in_the_integration_branch(self):
        self.unmerge()
        self.merge(into='lamps-800')
        self.prs(lamps_800=812)
        self.closes()

    def test_one_that_looked_at_the_integration_branch_itself_waits_for_main(self):
        self.unmerge()
        self.prs(fix_812=812)
        self.stays('not merged yet')

    def test_the_work_is_not_merged_yet(self):
        self.unmerge()
        self.merge(into='lamps-800')
        self.stays('not merged yet')

    def test_started_on_main_itself_it_belongs_to_no_merge(self):
        start = self.git('rev-parse', 'main', cwd=self.lantern)  # main has moved on since
        self.record(commit=start, lead=LEAD)
        self.stays('not known to have handed off')
        self.record(commit=self.sha, lead=LEAD, started=kf_state.iso(time.time() - 35 * MIN))  # merged before it started
        self.stays('not known to have handed off')

    def test_closes_at_the_handoff(self):
        self.record(commit=self.git('rev-parse', 'main', cwd=self.lantern))
        self.stays('not known to have handed off')
        self.panes.pop()
        self.closes()

    def test_a_handoff_it_cannot_be_sure_of(self):
        self.record(commit=None)
        self.panes[1]['agent_session'] = None  # herdr does not know whose session that is: it may be the lead
        self.stays('not known to have handed off')
        self.panes.pop()
        os.remove(f'{self.home}/.claude/projects/-lead/{LEAD}.jsonl')
        self.stays('not known to have handed off')

    def test_a_handoff_does_not_close_a_builder(self):
        self.talk()
        self.say(f'DONE fix-812 {self.sha}\n')
        self.unmerge()
        self.merge(into='lamps-800')
        self.panes.pop()
        self.stays('not merged yet')

    def test_kf_agents_record_has_both(self):
        subprocess.run(['python3', '-I', f'{HERE}/kf_agent_record.py', 'fix-812', '--cwd', self.wt], check=True, text=True,
                       input=f'Report: {self.report}', env=dict(self.env, HERDR_ENV='1', CLAUDE_CODE_SESSION_ID=LEAD))
        got = kf_agent_record.read(self.notes, 'fix-812')
        self.assertEqual((got['commit'], got['lead']), (self.sha, LEAD))
        subprocess.run(['python3', '-I', f'{HERE}/kf_agent_record.py', 'fix-812', '--cwd', self.home], check=True, text=True,
                       input='', env=dict(self.env, HERDR_ENV='', CLAUDE_CODE_SESSION_ID=LEAD))  # no repo, outside herdr
        got = kf_agent_record.read(self.notes, 'fix-812')
        self.assertEqual((got['commit'], got['lead']), (None, None))


class BringBack(Case):
    def test_the_log_says_how(self):
        self.panes[0]['argv'] += ['--resume', 'an-older-id', '--tools', 'Bash,Read']
        self.closes()
        with open(f'{self.home}/.local/share/kf-run/closed-panes.log') as f:
            said = f.read()
        self.assertIn(f'--cwd {self.wt} --env KF_AGENT=fix-812', said)
        self.assertIn(f'herdr agent start fix-812 --kind claude --pane "$p" -- --model opus --effort high --tools Bash,Read --resume {SID}\n', said)
        self.assertNotIn('an-older-id', said)

    def test_its_commands_give_it_a_tab_of_its_own_in_the_agents_workspace(self):
        self.closes()
        commands = self.there('.local/share/kf-run/closed-panes.log').split('\n', 1)[1]
        for spaces, made in (([{'label': 'agents', 'workspace_id': 'w8'}], 'tab create --workspace w8'), ([], 'workspace create')):
            with self.subTest(made):
                os.chmod(self.write('bin/herdr', f'''#!/bin/sh
echo "$@" >> ~/did
case "$1 $2" in
  "workspace list") echo '{json.dumps({'result': {'workspaces': spaces}})}';;
  *create) echo '{{"result": {{"root_pane": {{"pane_id": "w8:p9"}}}}}}';;
esac
'''), 0o755)
                subprocess.run(['bash', '-c', commands], env=self.env, check=True, timeout=30)
                _, create, start = self.there('did').splitlines()
                label = 'fix-812' if spaces else 'agents'
                self.assertEqual(create, f'{made} --label {label} --cwd {self.wt} --env KF_AGENT=fix-812 --no-focus')
                self.assertEqual(start, f'agent start fix-812 --kind claude --pane w8:p9 -- --model opus --effort high --resume {SID}')
                os.remove(f'{self.home}/did')

    def test_the_log_names_the_folder_of_a_worktree_tidied_away(self):
        self.git('worktree', 'remove', self.wt, cwd=self.lantern)
        self.panes[0]['cwd'] = self.panes[0]['foreground_cwd'] = f'{self.wt} (deleted)'  # what herdr says then (2026-12-06)
        self.closes()
        with open(f'{self.home}/.local/share/kf-run/closed-panes.log') as f:
            self.assertIn(f'mkdir -p {self.wt}; ', f.read())

    def test_a_log_that_cannot_be_written_closes_nothing(self):
        self.write('.local/share/kf-run/closed-panes.log/x', '')
        self.stays('cannot tell')


if __name__ == '__main__':
    unittest.main()

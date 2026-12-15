"""Tests for the status board's Agent activity part (#501, #509): `kf-agent`'s record (kf_agent_record.py, written by
the real `kf-agent` against a fake herdr) and board_agents.py, which joins herdr's agents with their records, reports
and progress files. Sample files only: no herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_agents.py'
"""
import json
import os
import tempfile
import textwrap
import unittest

import board_agents as ba
import board_now
import brain_state

kw = ba

HERE = os.path.dirname(os.path.abspath(__file__))

FAKE_HERDR = textwrap.dedent('''\
    #!/usr/bin/env python3
    """A made-up herdr for kf-agent's test: logs each call and answers as herdr does. Seen on the real one, 2026-12-06:
    `tab create` and `workspace create` both take --env KEY=VALUE and --no-focus, and answer with the new tab and its
    root_pane; a new workspace's first tab is called 1 until `tab rename`."""
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ['FAKE_HERDR_LOG'], 'a') as f:
        f.write(json.dumps(args) + '\\n')
    say = lambda d: print(json.dumps({'result': d}))
    if args[:2] == ['agent', 'get']:
        sys.exit(1)  # no agent by that name yet
    elif os.environ.get('FAKE_HERDR_DOWN'):
        sys.exit(1)
    elif args[:2] == ['workspace', 'list']:
        with open(os.environ['FAKE_HERDR_LOG']) as f:
            gone = os.environ.get('FAKE_HERDR_SPACE_GOES') and '"tab", "create"' in f.read()
        made = not gone and os.path.exists(os.environ['FAKE_HERDR_LOG'] + '.agents') or not (gone or os.environ.get('FAKE_HERDR_NO_AGENTS'))
        say({'workspaces': [{'workspace_id': 'w9', 'label': 'KaijuFlow', 'focused': True}]
             + ([{'workspace_id': 'w1', 'label': 'agents'}] if made else [])})
    elif args[:2] == ['workspace', 'create']:
        open(os.environ['FAKE_HERDR_LOG'] + '.agents', 'w').close()
        say({'workspace': {'workspace_id': 'w1'}, 'tab': {'tab_id': 't4'}, 'root_pane': {'pane_id': 'p4', 'tab_id': 't4'}})
    elif args[:2] == ['tab', 'create'] and os.environ.get('FAKE_HERDR_SPACE_GOES'):
        sys.exit(1)  # its last pane closed since `workspace list`
    elif args[:2] == ['tab', 'create']:
        say({'tab': {'tab_id': 't3'}, 'root_pane': {'pane_id': 'p3', 'tab_id': 't3'}})
    elif args[:2] in (['tab', 'rename'], ['agent', 'start'], ['agent', 'prompt']):
        say({})
    else:
        sys.exit(2)
''')


class Ctx:
    """What the Gatherer gives a part (statusboard.Gatherer), for one part alone."""

    def __init__(self, listing, notes, worktrees, clock=1796264040.0, last=None, check=None):
        self.list_agents, self.notes, self.clock = (lambda: listing), notes, (lambda: clock)
        self.list_worktrees, self.last, self.check_agent = (lambda: worktrees), last or {}, check
        self.transcripts = os.path.join(os.path.dirname(notes), 'projects')


def herdr(name, status, cwd, title=''):
    return {'name': name, 'agent_status': status, 'cwd': cwd, 'terminal_title_stripped': title}


class ActivityFromRecords(unittest.TestCase):
    """The board reads each agent's progress and DONE from the report path its record names, never from its name."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = self.dir.name
        self.notes = os.path.join(d, 'notes')
        self.wt = os.path.join(d, 'code', 'wt-812')
        self.main = os.path.join(d, 'code', 'lantern')
        for p in (self.notes, self.wt, self.main, os.path.join(d, 'code', 'other-project')):
            os.makedirs(p)
        build = os.path.join(self.notes, 'build-800')
        os.makedirs(build)
        self.write(build, 'report-812-progress.md', '# Progress\n\n- slice 1 done\n- **Slice 2 of 4**: the refill test passes\n')
        self.write(build, 'report-801.md', 'Built the cache.\n\nDONE board-801 abc1234\n\n')
        self.write(build, 'report-801-progress.md', '- all slices green\n')
        self.write(self.notes, 'review-831-progress.md', '- an old review of another PR\n')  # same name, no record
        for name, ticket, report, cwd in (
                ('build-812', 812, os.path.join(build, 'report-812.md'), self.wt),
                ('build-801', 801, os.path.join(build, 'report-801.md'), self.wt)):
            brain_state.write_agent_record(self.notes, {'name': name, 'ticket': ticket, 'report': report, 'cwd': cwd,
                                                        'started': '2026-12-03T01:00:00Z'})
        self.listing = {'result': {'agents': [
            herdr('build-812', 'working', self.wt, 'Building #812: the token bucket'),
            herdr('review-831', 'blocked', os.path.join(self.main, 'tools'), 'Reviewing PR #831'),
            herdr('build-801', 'done', self.wt, 'Building #801'),
            herdr('notes-tidy', 'idle', self.notes, 'Tidying the notes'),
            herdr('other-1', 'working', os.path.join(d, 'code', 'other-project'), 'Something else'),
            herdr('lead-7', 'working', self.main, 'Leading #800')]}}
        self.lead = {board_now: ({'now': {'session': 'lead-7', 'doing': 'Leading'}}, 0)}

    def tearDown(self):
        self.dir.cleanup()

    @staticmethod
    def write(folder, name, text):
        with open(os.path.join(folder, name), 'w') as f:
            f.write(text)

    answer = (kw.FINISHED, ['board-801 abc1234 is on GitHub'])  # kf-wait-agent's, for an idle agent with a report

    def ctx(self):
        return Ctx(self.listing, self.notes, {self.main: 'main', self.wt: 'board-812'}, last=self.lead,
                   check=lambda a, report: self.answer)

    def gather(self):
        return ba.gather(self.ctx())['agents']

    def test_each_agent_its_status_and_progress(self):
        got = {a['name']: a for a in self.gather()}
        self.assertEqual(list(got), ['build-812', 'review-831', 'build-801', 'notes-tidy', 'lead-7'])
        self.assertEqual(got['build-812']['status'], 'working')
        self.assertEqual(got['build-812']['ticket'], 812)
        self.assertEqual(got['build-812']['progress']['last'], 'Slice 2 of 4: the refill test passes')
        self.assertEqual(got['review-831']['status'], 'asking')  # herdr's blocked
        self.assertIsNone(got['review-831']['progress'])  # its name matches a progress file, but no record names it
        self.assertEqual(got['build-801']['status'], 'finished')  # kf-wait-agent says so
        self.assertEqual((got['build-801']['commit'], got['build-812']['commit']), ('abc1234', None))  # its report's DONE line (#656)
        self.assertEqual((got['build-812']['branch'], got['review-831']['branch']), ('board-812', 'main'))
        self.assertEqual(got['build-801']['report'], os.path.join(self.notes, 'build-800', 'report-801.md'))
        self.assertEqual(got['notes-tidy']['status'], 'idle')

    def prompted(self, name, *prompts):
        """The agent's transcript: (ISO time, who, text) entries, added to what is there."""
        path = os.path.join(self.dir.name, 'projects', '-code-wt', f'{name}.jsonl')
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a') as f:
            for at, who, text in prompts:
                content = text if who == 'user' else [{'type': 'tool_result', 'content': text}]
                f.write(json.dumps({'type': 'user', 'timestamp': at, 'message': {'content': content}}) + '\n')
        next(a for a in self.listing['result']['agents'] if a['name'] == name)['agent_session'] = {'value': name}

    def test_an_agent_doing_repairs_shows_its_newest_progress(self):
        # #651: guard-615 showed "52 min ago: All done" while it wrote fixup-progress.md, the report its next prompt named
        build = os.path.join(self.notes, 'build-800')
        os.utime(os.path.join(build, 'report-801-progress.md'), (1000, 1000))
        self.prompted('build-801', ('2026-12-03T01:00:20Z', 'user', f'Build it. Report: {build}/report-801.md'))

        def last():
            return {a['name']: a for a in self.gather()}['build-801']['progress']['last']
        self.assertEqual(last(), 'all slices green')
        for name in ('fixup', 'review-spec'):  # a reviewer's, in the same folder: only a tool's result names it
            self.write(build, f'{name}-progress.md', f'- {name}: reading\n')
        os.utime(os.path.join(build, 'fixup-progress.md'), (2000, 2000))
        self.prompted('build-801', ('2026-12-03T01:40:00Z', 'tool', f'Report: {build}/review-spec.md'))
        self.assertEqual(last(), 'all slices green')
        self.prompted('build-801', ('2026-12-03T01:50:00Z', 'user', f'Repair it. Report: `{build}/fixup.md`, last line DONE'))
        self.assertEqual(last(), 'fixup: reading')
        os.utime(os.path.join(build, 'report-801-progress.md'), (3000, 3000))  # it went on in its first file
        self.assertEqual(last(), 'all slices green')

    def test_repairs_are_judged_by_the_report_they_were_asked_for(self):
        build = os.path.join(self.notes, 'build-800')
        self.prompted('build-801', ('2026-12-03T01:00:20Z', 'user', f'Build it. Report: {build}/other.md'))
        asked = []
        ctx = self.ctx()
        ctx.check_agent = lambda a, report: asked.append(os.path.basename(report)) or self.answer
        ba.gather(ctx)  # its start: what kf-agent recorded (--report) stands
        self.prompted('build-801', ('2026-12-03T01:50:00Z', 'user', f'Repair it. Report: {build}/fixup.md'))
        ba.gather(ctx)
        self.assertEqual(asked, ['report-801.md', 'fixup.md'])

    def test_another_projects_session_is_left_out(self):
        self.assertNotIn('other-1', [a['name'] for a in self.gather()])

    def test_the_word_done_is_not_believed(self):
        # #620: build-801's report ends in DONE; what the board says is what kf-wait-agent (#607) found
        for answer, status, words in (
                ((kw.MISSING, ['board-801 is not on GitHub', 'x']), 'missing', 'says finished, but something is missing'),
                ((kw.STOPPED, ['API Error: connection lost']), 'stopped', 'stopped'),
                ((kw.QUIET, ['last sign of life 61 min ago']), 'quiet', 'is quiet too long'),
                ((kw.WORKING, ['between turns']), 'working', 'working'), (None, 'checking', 'being checked')):
            with self.subTest(status):
                self.answer = answer
                got = {a['name']: a for a in self.gather()}['build-801']
                self.assertEqual(got['status'], status)
                html = ba.section({'agents': [got], 'taken': '2026-12-03T02:14:00Z'})
                self.assertIn(f'>{words}</td>', html)

    def test_the_tools_reasons_are_said_in_plain_words(self):
        for answer, reason, words in (
                (kw.MISSING, 'board-801 is not on GitHub', 'its work is not all on GitHub'),
                (kw.MISSING, "GitHub's board-801 is at 1234567, not abc1234", 'its work is not all on GitHub'),
                (kw.MISSING, 'not committed: a.py, b.py and 3 more', 'some of its work is not committed'),
                (kw.MISSING, 'no recorded run of npm run check on 9ba6120', 'its tests have not passed on its last commit'),
                (kw.MISSING, 'its tests failed on GitHub on 9ba6120: Small tests', 'its tests failed on GitHub'),
                (kw.MISSING, 'no pull request to main has 9ba6120, so GitHub does not test it: open a draft one', 'GitHub is not testing its last commit'),
                (kw.MISSING, 'PR #77 clashes with main, so GitHub does not test 9ba6120: merge main in and push', 'GitHub is not testing its last commit'),
                (kw.MISSING, 'PR #77 is at c0ffee1 on GitHub, not 9ba6120 (just pushed? look again in a moment)', 'GitHub is not testing its last commit'),
                (kw.MISSING, 'its brief does not say how to end, so I cannot tell whether it had work to commit (--review: it had '
                             'none)', 'the board cannot tell if all its work is done'),
                (kw.MISSING, 'its report does not end with a DONE line (`DONE <name>`)', 'its report is not finished'),
                (kw.STOPPED, 'BLOCKED: which of the two?', 'it has a question for the lead'),
                (kw.STOPPED, 'API Error: Connection lost. (83 min ago)', 'an error or a usage limit'),
                (kw.STOPPED, "cannot tell: OSError('x')", 'the board cannot tell if all its work is done'),
                (kw.QUIET, 'last sign of life 65 min ago', 'last sign of life 65 min ago')):
            self.answer = (answer, [reason])
            got = {a['name']: a for a in self.gather()}['build-801']
            self.assertEqual(got['why'], words, reason)
            self.assertIn(words, ba.section({'agents': [got], 'taken': '2026-12-03T02:14:00Z'}))
        self.assertRegex(' '.join(ba.CSS.split()), r'table\.agents td:first-child\{white-space:nowrap')  # a name stays whole

    def test_an_agent_herdr_sees_working_or_asking_is_not_asked_about(self):
        asked = []
        ctx = self.ctx()
        ctx.check_agent = lambda a, report: asked.append(a['name']) or self.answer
        ba.gather(ctx)
        self.assertEqual(asked, ['build-801'])

    def test_every_lead_has_a_row_with_what_it_says(self):
        self.listing['result']['agents'].append(herdr('lead-8', 'idle', self.main, 'Leading #801'))
        leads = [{'session': 'lead-7', 'doing': 'Testing the button', 'ticket': 800, 'at': '2026-12-03T02:14:00Z'},
                 {'session': 'lead-8', 'doing': 'Merging the cache', 'ticket': 801, 'at': '2026-12-03T01:14:00Z'}]
        self.lead = {board_now: ({'now': leads[0], 'leads': leads}, 0)}
        got = {a['name']: a for a in self.gather()}
        self.assertEqual((got['lead-7']['status'], got['lead-7']['doing']), ('working', 'Testing the button'))  # the newest too
        self.assertEqual((got['lead-8']['status'], got['lead-8']['ticket']), ('leading', None))  # board_who reads its now-file
        html = ba.section({'agents': [got['lead-8']], 'taken': '2026-12-03T02:14:00Z'})
        self.assertIn('Merging the cache<span class="hint">Said 1 h ago</span>', html)
        self.assertIn('<td class="st-working">leads</td>', html)

    def test_a_ticket_comes_from_the_record_never_from_the_terminal_title(self):
        # #512 review, Spec 9 (stories 43, 47): an idle session titled "#274" is not working on #274
        got = {a['name']: a for a in self.gather()}
        self.assertIsNone(got['review-831']['ticket'])  # titled "Reviewing PR #831", no record
        self.listing['result']['agents'].append(herdr('notes-274', 'idle', self.notes, '#274'))
        got = {a['name']: a for a in self.gather()}
        self.assertIsNone(got['notes-274']['ticket'])

    def test_the_page_from_the_records(self):
        snap = dict(ba.gather(self.ctx()), taken='2026-12-03T02:14:00Z')
        html = ba.section(snap)
        for said in ('build-812', 'Building #812: the token bucket', 'Slice 2 of 4: the refill test passes', 'working',
                     'review-831', 'asking you', 'build-801', 'finished'):
            self.assertIn(said, html)
        self.assertNotIn('other-1', html)
        self.assertNotIn('an old review', html)

    def test_an_idle_session_not_building_is_left_out_of_the_table(self):
        # #512, item 8: notes-tidy is idle and has no record (no report: not building); it stays in the snapshot,
        # where the main quest reads which session sits on a step, but not in Agent activity
        snap = dict(ba.gather(self.ctx()), taken='2026-12-03T02:14:00Z')
        self.assertIn('notes-tidy', [a['name'] for a in snap['agents']])
        self.assertNotIn('notes-tidy', ba.section(snap))
        idle_builder = dict(snap['agents'][0], status='idle')  # has a report: building, between steps
        self.assertIn('build-812', ba.section(dict(snap, agents=[idle_builder])))

    def test_the_table_has_each_agents_icon_and_status_colour(self):
        snap = dict(ba.gather(self.ctx()), taken='2026-12-03T02:14:00Z')
        html = ba.section(snap)
        self.assertIn('<td class="st-working">working</td>', html)
        self.assertIn('<td class="st-you">asking you</td>', html)
        self.assertIn('<td class="st-done">finished</td>', html)
        self.assertIn('<span class="seat sm"><svg class="ic sm"', html)

    def test_worktrees_from_git_porcelain(self):
        listing = 'worktree /code/lantern\nHEAD 1\nbranch refs/heads/main\n\nworktree /code/wt-812\nHEAD 2\ndetached\n\n'
        self.assertEqual(ba.worktrees_from(listing), {'/code/lantern': 'main', '/code/wt-812': None})

    def test_a_folder_is_kaijuflows_only_inside_one_of_its_folders(self):
        dirs = ['/code/lantern', '/notes']
        self.assertTrue(ba.is_kaijuflow('/code/lantern/tools/brain', dirs))
        self.assertTrue(ba.is_kaijuflow('/notes', dirs))
        self.assertFalse(ba.is_kaijuflow('/code/lantern-other', dirs))
        self.assertFalse(ba.is_kaijuflow('', dirs))


class CheckerTest(unittest.TestCase):
    """The board reads every 10 s; kf-wait-agent's look takes up to a second an agent (git asks GitHub), so it is asked
    only when something changed, and off the board's own thread."""

    def setUp(self):
        self.asked, self.now, self.answers = [], 1000.0, [(kw.MISSING, ['not pushed'])]
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.report = os.path.join(self.dir.name, 'report.md')
        self.write('DONE x abc1234', 1)

    def write(self, text, mtime):
        with open(self.report, 'w') as f:
            f.write(text)
        os.utime(self.report, (mtime, mtime))

    def checker(self, **more):
        def look(name, report, parts, review, since, known):
            self.asked.append((name, report))
            got = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(got, Exception):
                raise got
            return got
        return ba.Checker(look=look, clock=lambda: self.now, transcripts=self.dir.name, **more)

    AGENT = {'name': 'b', 'agent_status': 'done', 'agent_session': {'value': 'sid'}}

    def test_asked_again_only_when_something_changed_or_after_two_minutes(self):
        self.answers = [(kw.MISSING, ['not pushed']), (kw.FINISHED, ['pushed'])]
        check = self.checker(wait=True)
        self.assertEqual(check(self.AGENT, self.report), (kw.MISSING, ['not pushed']))
        self.now += 60
        self.assertEqual(check(self.AGENT, self.report)[0], kw.MISSING)
        self.assertEqual(len(self.asked), 1)
        self.now += 61
        self.assertEqual(check(self.AGENT, self.report)[0], kw.FINISHED)
        self.now += 9999
        check(self.AGENT, self.report)
        self.assertEqual(len(self.asked), 2)  # finished work stays finished: its branch may be merged and gone since
        self.write('DONE x def5678', 2)
        check(self.AGENT, self.report)
        self.assertEqual(len(self.asked), 3)

    def test_finished_work_github_still_tests_is_asked_about_again(self):
        self.answers = [(kw.FINISHED, [f'x abc1234 is on GitHub, and {kw.STILL_TESTED}']), (kw.MISSING, ['its tests failed on GitHub on abc1234: Small tests'])]
        check = self.checker(wait=True)
        self.assertEqual(check(self.AGENT, self.report)[0], kw.FINISHED)
        self.now += 121
        self.assertEqual(check(self.AGENT, self.report)[0], kw.MISSING)

    def test_a_new_turn_is_asked_about_again(self):
        self.answers = [(kw.FINISHED, ['pushed'])]
        check = self.checker(wait=True)
        os.makedirs(os.path.join(self.dir.name, 'p'))
        for turn in (1, 2):
            path = os.path.join(self.dir.name, 'p', 'sid.jsonl')
            with open(path, 'w') as f:
                f.write('{}')
            os.utime(path, (turn, turn))
            check(self.AGENT, self.report)
        self.assertEqual(len(self.asked), 2)

    def test_the_board_does_not_wait_for_the_answer(self):
        import threading
        gate, done = threading.Event(), threading.Event()

        def look(*args):
            gate.wait(10)
            done.set()
            return kw.FINISHED, ['pushed']
        check = ba.Checker(look=look, clock=lambda: self.now, transcripts=self.dir.name)
        self.assertIsNone(check(self.AGENT, self.report))
        self.assertIsNone(check(self.AGENT, self.report))
        gate.set()
        self.assertTrue(done.wait(10))
        check.queue.join()
        self.assertEqual(check(self.AGENT, self.report), (kw.FINISHED, ['pushed']))

    def test_a_look_that_fails_is_said_not_taken_as_finished(self):
        self.answers = [OSError('herdr is away')]
        answer, why = self.checker(wait=True)(self.AGENT, self.report)
        self.assertEqual(answer, kw.STOPPED)
        self.assertIn('cannot tell', why[0])

    def test_it_runs_the_default_look(self):
        self.write('Read it.\n\nDONE review-x', 1)
        answer, why = ba.Checker(transcripts=self.dir.name, wait=True)(dict(self.AGENT, agent_session=None), self.report)
        self.assertEqual(answer, kw.FINISHED)
        self.assertIn('DONE', why[0])

    def test_the_boards_service_uses_default_look(self):
        import statusboard as sb
        self.assertIs(sb.service_gatherer().check_agent.look, ba.default_look)


if __name__ == '__main__':
    unittest.main()

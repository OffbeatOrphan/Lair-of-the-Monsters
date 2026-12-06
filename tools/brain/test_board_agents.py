"""Tests for the status board's Agent activity part (#501, #509): `kf-agent`'s record (kf_agent_record.py, written by
the real `kf-agent` against a fake herdr) and board_agents.py, which joins herdr's agents with their records, reports
and progress files. Sample files only: no herdr, no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_agents.py'
"""
import concurrent.futures
import json
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest

import board_agents as ba
import board_now
import kf_agent_record as rec

HERE = os.path.dirname(os.path.abspath(__file__))

FAKE_HERDR = textwrap.dedent('''\
    #!/usr/bin/env python3
    """A made-up herdr for kf-agent's test: logs each call and answers as herdr does. Seen on the real one, 2026-12-06:
    `pane split` and `tab create` both take --env KEY=VALUE (split's was read back in the new pane's shell); `tab create`
    answers with its root_pane, `pane split` with its pane."""
    import json, os, sys
    args = sys.argv[1:]
    with open(os.environ['FAKE_HERDR_LOG'], 'a') as f:
        f.write(json.dumps(args) + '\\n')
    say = lambda d: print(json.dumps({'result': d}))
    if args[:2] == ['agent', 'get']:
        sys.exit(1)  # no agent by that name yet
    elif args[:2] == ['pane', 'current']:  # outside herdr: the focused pane, here in another workspace
        say({'pane': {'pane_id': 'p1', 'workspace_id': 'w1' if os.environ.get('HERDR_ENV') == '1' else 'w9'}})
    elif args[:2] == ['workspace', 'list']:
        say({'workspaces': [{'workspace_id': 'w9', 'label': 'Notes', 'focused': True}]
             + ([] if os.environ.get('FAKE_HERDR_NO_KAIJUFLOW') else [{'workspace_id': 'w1', 'label': 'KaijuFlow'}])})
    elif args[:2] == ['tab', 'list'] and os.environ.get('FAKE_HERDR_NO_TAB'):
        say({'tabs': []})
    elif args[:2] == ['tab', 'create']:
        say({'root_pane': {'pane_id': 'p4'}})
    elif args[:2] == ['tab', 'list']:
        say({'tabs': [{'tab_id': 't9', 'label': 'agents', 'workspace_id': 'w9'},
                      {'tab_id': 't1', 'label': 'agents', 'workspace_id': 'w1'}]})
    elif args[:2] == ['pane', 'list']:
        say({'panes': [{'pane_id': 'p8', 'tab_id': 't9'}, {'pane_id': 'p2', 'tab_id': 't1'}]})
    elif args[:2] == ['pane', 'split']:
        say({'pane': {'pane_id': 'p3'}})
    elif args[:2] in (['agent', 'start'], ['agent', 'prompt']):
        say({})
    else:
        sys.exit(2)
''')


class KfAgentRecord(unittest.TestCase):
    """`kf-agent` records each agent's name, ticket and report path when it starts one (#509)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.home = self.dir.name
        self.bin = os.path.join(self.home, 'bin')
        os.makedirs(self.bin)
        herdr = os.path.join(self.bin, 'herdr')
        with open(herdr, 'w') as f:
            f.write(FAKE_HERDR)
        os.chmod(herdr, os.stat(herdr).st_mode | stat.S_IXUSR)
        self.wt = os.path.join(self.home, 'code', 'wt-812')
        os.makedirs(self.wt)
        self.notes = os.path.join(self.home, 'kaijuflow-notes')

    def tearDown(self):
        self.dir.cleanup()

    def kf_agent(self, *argv, **more):
        env = dict(os.environ, HOME=self.home, HERDR_ENV='1', PATH=f'{self.bin}:{os.environ["PATH"]}',
                   FAKE_HERDR_LOG=os.path.join(self.home, 'herdr.log'), **more)
        return subprocess.run([os.path.join(HERE, 'kf-agent'), *argv], env=env, capture_output=True, text=True,
                              timeout=60)

    def test_the_brief_names_the_ticket_and_the_report(self):
        done = self.kf_agent('build-812', '--cwd', self.wt, 'You are the builder of ticket #812 (spec #800). '
                             'Report: ~/kaijuflow-notes/build-800/report-812.md (progress file beside it).')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('build-812 is working in pane p3', done.stdout)
        self.assertEqual(rec.read(self.notes, 'build-812'), {
            'name': 'build-812', 'ticket': 812, 'report': os.path.join(self.notes, 'build-800', 'report-812.md'),
            'cwd': os.path.realpath(self.wt), 'started': rec.read(self.notes, 'build-812')['started']})
        with open(os.path.join(self.notes, 'agents', '.gitignore')) as f:
            self.assertEqual(f.read(), '*\n')  # live state, never committed to the notes

    def test_ticket_and_report_given_outright_win(self):
        done = self.kf_agent('review-831', '--cwd', self.wt, '--ticket', '831', '--report', '/elsewhere/review.md',
                             'Review ticket #9. Report: /notes/r.md')
        self.assertEqual(done.returncode, 0, done.stderr)
        got = rec.read(self.notes, 'review-831')
        self.assertEqual((got['ticket'], got['report']), (831, '/elsewhere/review.md'))

    def test_watch_names_the_report(self):
        self.assertEqual(rec.from_prompt('Fix it.', watch='/n/report-9.md'), {'ticket': None, 'report': '/n/report-9.md'})

    def test_a_brief_without_them_records_none(self):
        self.assertEqual(rec.from_prompt('Look at the lamp tests and tell me what you find.'),
                         {'ticket': None, 'report': None})

    def test_an_agent_that_does_not_start_leaves_no_record(self):
        done = self.kf_agent('build-812', '--cwd', os.path.join(self.home, 'nowhere'), 'Ticket: #812')
        self.assertEqual(done.returncode, 1)
        self.assertIsNone(rec.read(self.notes, 'build-812'))

    def test_the_agents_pane_says_kf_agent_started_it(self):
        # ctx_nudge.py reminds only a lead: a session without KF_AGENT
        for tab, more in ('split', {}), ('create', {'FAKE_HERDR_NO_TAB': '1'}):
            with self.subTest(tab):
                done = self.kf_agent('look-812', '--cwd', self.wt, 'Look.', **more)
                self.assertEqual(done.returncode, 0, done.stderr)
                with open(os.path.join(self.home, 'herdr.log')) as f:
                    made = [c for c in map(json.loads, f) if c[1] == tab][-1]
                self.assertEqual(made[made.index('--env') + 1], 'KF_AGENT=look-812')

    def worktree(self, npm='#!/bin/sh\necho "$PWD: npm $*" >> "$HOME/npm.log"\n'):
        """self.wt as a new KaijuFlow worktree, and a made-up npm."""
        os.makedirs(os.path.join(self.wt, 'ui'))
        for rel, text in ('package.json', '{\n  "name": "kaijuflow"\n}\n'), ('ui/package-lock.json', '{}'):
            with open(os.path.join(self.wt, rel), 'w') as f:
                f.write(text)
        with open(os.path.join(self.bin, 'npm'), 'w') as f:
            f.write(npm)
        os.chmod(os.path.join(self.bin, 'npm'), 0o755)

    def installs(self):
        try:
            with open(os.path.join(self.home, 'npm.log')) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def test_a_new_worktree_gets_its_packages(self):
        self.worktree()
        self.assertEqual(self.kf_agent('build-812', '--cwd', self.wt, 'Build.').returncode, 0)
        self.assertEqual(self.installs(), [f'{os.path.realpath(self.wt)}: npm {what}' for what in ('ci', '--prefix ui ci')])

    def has_packages(self, *folders):
        for rel in folders:
            os.makedirs(os.path.join(self.wt, rel))
            with open(os.path.join(self.wt, rel, '.package-lock.json'), 'w') as f:  # npm writes this file last
                f.write('{}')

    def test_a_worktree_with_its_packages_is_left_alone(self):
        self.worktree()
        self.has_packages('node_modules', 'ui/node_modules')
        self.assertEqual(self.kf_agent('build-812', '--cwd', self.wt, 'Build.').returncode, 0)
        self.assertEqual(self.installs(), [])

    def test_only_the_folder_without_packages_gets_them(self):
        # npm ci deletes node_modules first, under any agent already working there
        self.worktree()
        self.has_packages('node_modules')
        self.assertEqual(self.kf_agent('build-812', '--cwd', self.wt, 'Build.').returncode, 0)
        self.assertEqual(self.installs(), [f'{os.path.realpath(self.wt)}: npm --prefix ui ci'])

    def test_two_agents_started_together_install_once(self):
        self.worktree(npm='''#!/bin/sh
            echo "$PWD: npm $*" >> "$HOME/npm.log"
            sleep 1
            [ "$1" = ci ] && d=node_modules || d=ui/node_modules
            mkdir -p $d; echo '{}' > $d/.package-lock.json
            ''')
        with concurrent.futures.ThreadPoolExecutor() as pool:
            both = [pool.submit(self.kf_agent, name, '--cwd', self.wt, 'Review.') for name in ('rev-spec', 'rev-standards')]
        self.assertEqual([b.result().returncode for b in both], [0, 0])
        self.assertEqual(len(self.installs()), 2, self.installs())  # the root's and ui/'s, each once

    def test_another_folder_gets_no_packages(self):
        self.worktree()
        with open(os.path.join(self.wt, 'package.json'), 'w') as f:
            f.write('{\n  "name": "other"\n}\n')
        self.assertEqual(self.kf_agent('build-812', '--cwd', self.wt, 'Build.').returncode, 0)
        self.assertEqual(self.installs(), [])

    def test_a_failed_install_is_said_and_the_agent_starts(self):
        self.worktree(npm='#!/bin/sh\nexit 1\n')
        done = self.kf_agent('build-812', '--cwd', self.wt, 'Build.')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('npm ci', done.stderr)


class Ctx:
    """What the Gatherer gives a part (statusboard.Gatherer), for one part alone."""

    def __init__(self, listing, notes, worktrees, clock=1796264040.0, last=None):
        self.list_agents, self.notes, self.clock = (lambda: listing), notes, (lambda: clock)
        self.list_worktrees, self.last = (lambda: worktrees), last or {}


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
            rec.write(self.notes, {'name': name, 'ticket': ticket, 'report': report, 'cwd': cwd,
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

    def gather(self):
        return ba.gather(Ctx(self.listing, self.notes, [self.main, self.wt], last=self.lead))['agents']

    def test_each_agent_its_status_and_progress(self):
        got = {a['name']: a for a in self.gather()}
        self.assertEqual(list(got), ['build-812', 'review-831', 'build-801', 'notes-tidy'])
        self.assertEqual(got['build-812']['status'], 'working')
        self.assertEqual(got['build-812']['ticket'], 812)
        self.assertEqual(got['build-812']['progress']['last'], 'Slice 2 of 4: the refill test passes')
        self.assertEqual(got['review-831']['status'], 'asking')  # herdr's blocked
        self.assertIsNone(got['review-831']['progress'])  # its name matches a progress file, but no record names it
        self.assertEqual(got['build-801']['status'], 'finished')  # its report says DONE
        self.assertEqual(got['build-801']['report'], os.path.join(self.notes, 'build-800', 'report-801.md'))
        self.assertEqual(got['notes-tidy']['status'], 'idle')

    def test_another_projects_session_and_the_lead_are_left_out(self):
        names = [a['name'] for a in self.gather()]
        self.assertNotIn('other-1', names)
        self.assertNotIn('lead-7', names)  # no "this session" row: the objective already says it

    def test_a_report_not_yet_done_is_not_finished(self):
        self.write(os.path.join(self.notes, 'build-800'), 'report-801.md', 'Half way.\nDONE is the last line, later.\n')
        got = {a['name']: a for a in self.gather()}
        self.assertEqual(got['build-801']['status'], 'idle')

    def test_a_done_line_without_a_sha_is_finished_too(self):
        # #512 review, Spec 8 (story 44: "finished (its report says DONE)"): a review's and an owner fix's DONE
        for last in ('DONE review-spec', 'DONE owner-2', 'DONE board-fix-the-prs-1202 abc1234'):
            self.write(os.path.join(self.notes, 'build-800'), 'report-801.md', f'Reviewed.\n\n{last}\n')
            got = {a['name']: a for a in self.gather()}
            self.assertEqual(got['build-801']['status'], 'finished', last)

    def test_a_ticket_comes_from_the_record_never_from_the_terminal_title(self):
        # #512 review, Spec 9 (stories 43, 47): an idle session titled "#274" is not working on #274
        got = {a['name']: a for a in self.gather()}
        self.assertIsNone(got['review-831']['ticket'])  # titled "Reviewing PR #831", no record
        self.listing['result']['agents'].append(herdr('notes-274', 'idle', self.notes, '#274'))
        got = {a['name']: a for a in self.gather()}
        self.assertIsNone(got['notes-274']['ticket'])

    def test_the_page_from_the_records(self):
        snap = dict(ba.gather(Ctx(self.listing, self.notes, [self.main, self.wt], last=self.lead)), taken='2026-12-03T02:14:00Z')
        html = ba.section(snap)
        for said in ('build-812', 'Building #812: the token bucket', 'Slice 2 of 4: the refill test passes', 'working',
                     'review-831', 'asking you', 'build-801', 'finished'):
            self.assertIn(said, html)
        self.assertNotIn('other-1', html)
        self.assertNotIn('an old review', html)

    def test_an_idle_session_not_building_is_left_out_of_the_table(self):
        # #512, item 8: notes-tidy is idle and has no record (no report: not building); it stays in the snapshot,
        # where the main quest reads which session sits on a step, but not in Agent activity
        snap = dict(ba.gather(Ctx(self.listing, self.notes, [self.main, self.wt], last=self.lead)), taken='2026-12-03T02:14:00Z')
        self.assertIn('notes-tidy', [a['name'] for a in snap['agents']])
        self.assertNotIn('notes-tidy', ba.section(snap))
        idle_builder = dict(snap['agents'][0], status='idle')  # has a report: building, between steps
        self.assertIn('build-812', ba.section(dict(snap, agents=[idle_builder])))

    def test_the_table_has_each_agents_icon_and_status_colour(self):
        snap = dict(ba.gather(Ctx(self.listing, self.notes, [self.main, self.wt], last=self.lead)), taken='2026-12-03T02:14:00Z')
        html = ba.section(snap)
        self.assertIn('<td class="st-working">working</td>', html)
        self.assertIn('<td class="st-you">asking you</td>', html)
        self.assertIn('<td class="st-done">finished</td>', html)
        self.assertIn('<span class="seat sm"><svg class="ic sm"', html)

    def test_worktrees_from_git_porcelain(self):
        listing = 'worktree /code/lantern\nHEAD 1\nbranch refs/heads/main\n\nworktree /code/wt-812\nHEAD 2\ndetached\n\n'
        self.assertEqual(ba.worktrees_from(listing), ['/code/lantern', '/code/wt-812'])

    def test_a_folder_is_kaijuflows_only_inside_one_of_its_folders(self):
        dirs = ['/code/lantern', '/notes']
        self.assertTrue(ba.is_kaijuflow('/code/lantern/tools/brain', dirs))
        self.assertTrue(ba.is_kaijuflow('/notes', dirs))
        self.assertFalse(ba.is_kaijuflow('/code/lantern-other', dirs))
        self.assertFalse(ba.is_kaijuflow('', dirs))


if __name__ == '__main__':
    unittest.main()

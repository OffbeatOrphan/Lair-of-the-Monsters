"""Tests for board_now.py, the status board's now-file part (#501, #505): the current objective, from the lead
session's now-file, else from the paths.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_now.py'
"""
import contextlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import board_asks as ba
import board_now as bn
import board_samples as s
import kf_now
import statusboard as sb
from test_board_who import SPEC, Board, agent, lead, open_node
from test_statusboard import FakeGh, section, text_of

T0 = 1796264040.0  # 2026-12-03T02:14:00Z, 8:14 PM US Central


def agents(*names):
    """herdr's agent list holding these sessions."""
    return {'result': {'agents': [{'name': n, 'agent_status': 'working', 'cwd': '/x', 'terminal_title_stripped': ''}
                                  for n in names]}}


class NowFiles(unittest.TestCase):
    """`kf-now` writes the lead session's now-file in the notes; the gatherer reads the newest live one back."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.notes = self.dir.name
        self.clock = [T0]
        self.listing = agents('lead-7')
        self.gh_calls = []

    def tearDown(self):
        self.dir.cleanup()

    def kf_now(self, *argv, session='lead-7'):
        self.out = io.StringIO()
        with contextlib.redirect_stdout(self.out):
            return kf_now.main(list(argv), notes=self.notes, session=session, clock=lambda: self.clock[0], run_gh=self.gh)

    issue = {'state': 'OPEN', 'assignees': []}  # the ticket as `gh issue view --json` gives it

    def gh(self, *args):
        """A made-up gh: the ticket's state and holders, and an edit that claims it."""
        self.gh_calls.append(args)
        if isinstance(self.issue, Exception):
            raise self.issue
        return json.dumps(self.issue) if args[1] == 'view' else ''

    def snap(self):
        return self.gatherer()()

    def gatherer(self):
        return sb.Gatherer(run_gh=FakeGh(), clock=lambda: self.clock[0],
                           list_agents=lambda: self.listing, notes=self.notes, runs=os.path.join(self.notes, 'runs'),
                           proc=os.path.join(self.notes, 'proc'), test_dir=os.path.join(self.notes, 'td'),
                           parts=(bn,))

    def test_written_then_read_back(self):
        self.assertEqual(self.kf_now('Building the token bucket', '--ticket', '812', '--next', 'review it',
                                     '--waits-on', 'agent', '--story', 'The cache merged.',
                                     '--how', 'Wait for the builder; then say `go`.'), 0)
        self.assertEqual(self.snap()['now'], {
            'session': 'lead-7', 'at': '2026-12-03T02:14:00Z', 'doing': 'Building the token bucket', 'ticket': 812,
            'next': 'review it', 'waits_on': 'agent', 'story': 'The cache merged.',
            'how': 'Wait for the builder; then say `go`.', 'paused': None})

    def test_a_pause_keeps_the_state_until_the_next_step_and_clear_ends_the_lead(self):
        self.kf_now('Reviewing #812', '--ticket', '812', '--story', 'It was built.', '--how', 'Nothing to type.')
        self.clock[0] += 60
        self.kf_now('pause', 'the review of #812')
        now = self.snap()['now']
        self.assertEqual((now['doing'], now['ticket'], now['story'], now['paused'], now['at']),
                         ('Reviewing #812', 812, 'It was built.', 'the review of #812', '2026-12-03T02:15:00Z'))
        self.assertIn('the review of #812: paused by you: say go to carry on', text_of(sb.page(self.snap())))
        self.clock[0] += 60
        self.kf_now('Reviewing #812 again', '--ticket', '812')  # the owner said go: the next step ends the pause
        self.assertIsNone(self.snap()['now']['paused'])
        self.kf_now('clear')
        self.assertIsNone(self.snap()['now'])
        self.assertEqual(os.listdir(kf_now.folder(self.notes)), ['.gitignore'])

    CLAIM = ('issue', 'edit', '812', '--add-assignee', '@me')

    def test_naming_a_ticket_claims_it_once(self):
        # #620: #274 was claimed only after the owner saw it orange on the board (the Beta retro, C1)
        self.kf_now('Building', '--ticket', '812')
        self.assertIn(self.CLAIM, self.gh_calls)
        self.assertIn('claimed #812', self.out.getvalue())
        calls = len(self.gh_calls)
        self.kf_now('Still building', '--ticket', '812')
        self.kf_now('pause', 'the build')
        self.kf_now('Building again', '--ticket', '812')
        self.assertEqual(len(self.gh_calls), calls)  # GitHub is asked once a ticket, not at every step

    def test_it_never_claims_a_ticket_held_closed_or_waiting_on_the_owner(self):
        for issue, argv, said in (
                ({'state': 'OPEN', 'assignees': [{'login': 'someone'}]}, (), ''),
                ({'state': 'CLOSED', 'assignees': []}, (), '#812 is closed'),
                ({'state': 'OPEN', 'assignees': []}, ('--waits-on', 'owner'), '')):  # the owner starts it later
            with self.subTest(issue=issue, argv=argv):
                self.issue, self.gh_calls = issue, []
                self.kf_now('clear')
                self.assertEqual(self.kf_now('A step', '--ticket', '812', *argv), 0)
                self.assertNotIn(self.CLAIM, self.gh_calls)
                self.assertIn(said, self.out.getvalue())
        self.kf_now('It was started', '--ticket', '812')
        self.assertIn(self.CLAIM, self.gh_calls)

    def test_github_away_keeps_the_now_file_and_tries_again_at_the_next_step(self):
        self.issue = OSError('no network')
        self.assertEqual(self.kf_now('Building', '--ticket', '812'), 0)
        self.assertIn('could not claim #812: no network', self.out.getvalue())
        self.assertEqual(self.snap()['now']['ticket'], 812)
        self.issue = {'state': 'OPEN', 'assignees': []}
        self.kf_now('Building', '--ticket', '812')
        self.assertIn(self.CLAIM, self.gh_calls)

    def test_now_files_stay_out_of_the_notes_git(self):
        self.kf_now('A step')
        with open(os.path.join(kf_now.folder(self.notes), '.gitignore')) as f:
            self.assertEqual(f.read(), '*\n')

    def test_the_newest_now_file_from_a_live_session_leads(self):
        self.listing = agents('lead-7', 'lead-8')
        self.kf_now('Older step', session='lead-7')
        self.clock[0] += 60
        self.kf_now('Newer step', session='lead-8')
        self.clock[0] += 60
        self.kf_now('Newest, but its session is gone', session='lead-9')
        self.assertEqual(self.snap()['now']['session'], 'lead-8')
        self.listing = agents('lead-7')
        self.assertEqual(self.snap()['now']['doing'], 'Older step')
        self.listing = agents()
        snap = self.snap()
        self.assertIsNone(snap['now'])
        self.assertEqual(snap['errors'], [])

    def test_sessions_with_no_name_lead_under_the_title_the_owner_sees(self):  # #656: opened by hand, filed under the pane's id
        self.listing = {'result': {'agents': [s.herdr_agent('w7:pAR', title='Issue #812'), s.herdr_agent('w7:pAX', title='The lamp shop'),
                                              s.herdr_agent('w7:pAY', 'lead-8')]}}
        self.kf_now('The lamp shop opens', session='w7:pAX')
        self.kf_now('Its name came later', session='w7:pAY')
        self.clock[0] += 60
        self.kf_now('You try it', '--ticket', '812', '--waits-on', 'owner', '--how', 'Say `go`.', session='w7:pAR')
        snap = sb.Gatherer(run_gh=FakeGh(), clock=lambda: self.clock[0], list_agents=lambda: self.listing,
                           notes=self.notes, runs=os.path.join(self.notes, 'runs'), proc=os.path.join(self.notes, 'proc'),
                           test_dir=os.path.join(self.notes, 'td'), list_worktrees=lambda: {'/x': 'main'})()
        page = sb.page(snap)
        self.assertEqual([n['session'] for n in snap['leads']], ['w7:pAR', 'w7:pAX', 'lead-8'])
        self.assertIn('Current objective #812 The token bucket You try it', text_of(section(page, 'quest')))
        self.assertIn('Also going on The lamp shop opens', text_of(section(page, 'quest')))
        self.assertIn('The lead session "Issue #812" waits on you: You try it', text_of(section(page, 'waits')))
        rows = text_of(section(page, 'agents'))
        self.assertIn('"Issue #812" You try it', rows)  # the newest lead too
        for x in snap['agents']:
            x['status'] = 'asking'
        waits = text_of(section(sb.page(snap), 'waits'))
        self.assertNotIn('Agent "Issue #812" is asking you', waits)  # a lead that waits on the owner is said once
        self.assertIn('Agent lead-8 is asking you', waits)
        self.assertIn('"The lamp shop" The lamp shop opens', rows)
        self.assertIn('lead-8 Its name came later', rows)
        self.assertNotIn('w7:p', text_of(page))

    def test_a_session_named_since_its_last_kf_now_keeps_one_now_file(self):  # #656 review: the old one would come back to life
        self.listing = {'result': {'agents': [s.herdr_agent('w7:pAR', 'side-quests')]}}

        def named(*argv):
            with mock.patch.dict(os.environ, HERDR_PANE_ID='w7:pAR'), mock.patch.object(kf_now, 'herdr_session', lambda: 'side-quests'):
                self.kf_now(*argv, session=None)
        for argv, left in ((('pause', 'the build'), 'Building'), (('The next step',), 'The next step'), (('clear',), None)):
            with self.subTest(argv):
                self.kf_now('Building', '--ticket', '812', session='w7:pAR')
                self.clock[0] += 60
                named(*argv)
                self.assertIsNone(kf_now.read(self.notes, 'w7:pAR'))
                self.assertEqual((self.snap()['now'] or {}).get('doing'), left)
        self.kf_now('Another pane', session='w7:pAR')
        named('clear', '--session', 'lead-8')  # another session's: this pane's stays
        self.assertEqual(self.snap()['now']['doing'], 'Another pane')

    def test_with_herdr_unreadable_the_last_lead_stays_and_herdr_is_said_once_elsewhere(self):
        self.kf_now('A step')
        g = self.gatherer()
        self.assertEqual(g()['now']['doing'], 'A step')
        self.listing = None
        snap = g()
        self.assertEqual((snap['now']['doing'], snap['errors']), ('A step', []))

    def test_the_whole_board_shows_the_leads_objective_and_strip(self):
        self.kf_now('Waiting on your go for the review', '--ticket', '812', '--waits-on', 'owner',
                    '--story', 'The token bucket was built.', '--how', 'Say `go` in the lead session.')
        snap = sb.Gatherer(run_gh=FakeGh(), clock=lambda: self.clock[0], list_agents=lambda: self.listing,
                           notes=self.notes, runs=os.path.join(self.notes, 'runs'), proc=os.path.join(self.notes, 'proc'),
                           test_dir=os.path.join(self.notes, 'td'), list_worktrees=dict)()  # every part, as the service runs it
        self.assertEqual(snap['errors'], [])
        page = sb.page(snap)
        self.assertIn('Current objective #812 The token bucket Waiting on your go for the review How you got here: The token bucket was '
                      'built. What to do: Say go in the lead session.', text_of(section(page, 'quest')))
        self.assertNotIn('No session is leading', text_of(page))
        self.assertIn('<code>go</code>', section(page, 'quest'))
        self.assertTrue(text_of(sb.board_html(snap)).startswith('Waits on you: The lead session waits on you: Waiting on your go'))

    def test_a_now_file_that_cannot_be_read_is_said_and_skipped(self):
        self.kf_now('A good step')
        with open(os.path.join(kf_now.folder(self.notes), 'lead-x.json'), 'w') as f:
            f.write('{not json')
        snap = self.snap()
        self.assertEqual(snap['now']['doing'], 'A good step')
        self.assertEqual(len(snap['errors']), 1)
        self.assertTrue(snap['errors'][0].startswith('The now-file lead-x.json: could not read ('), snap['errors'])

    def test_with_no_live_now_file_the_page_shows_the_paths_objective(self):
        self.listing = agents()
        self.kf_now('A step of a session now gone')
        quest = s.snapshot(now=self.snap()['now'])
        self.assertNotIn('No session is leading', text_of(sb.page(quest)))  # review-owner-2-1: bookkeeping, not the owner's
        self.assertIn('work on #820', text_of(bn.objective_html(quest)))  # the paths' objective

    def test_a_bad_ticket_or_wait_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for argv in (('Doing', '--ticket', 'soon'), ('Doing', '--waits-on', 'someone'), ('pause',), ('',)):
                with self.assertRaises(SystemExit, msg=argv):
                    self.kf_now(*argv)
        self.assertEqual(self.kf_now('Doing', '--ticket', '#505', '--waits-on', '#274'), 0)
        now = self.snap()['now']
        self.assertEqual((now['ticket'], now['waits_on']), (505, 274))

    def test_the_kf_now_command_writes_in_the_owners_notes(self):
        cmd = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'kf-now')
        bin_ = os.path.join(self.notes, 'bin')
        os.makedirs(bin_)
        with open(os.path.join(bin_, 'gh'), 'w') as f:  # never the real tracker
            f.write('#!/bin/sh\n[ "$2" = view ] && echo \'{"state": "OPEN", "assignees": []}\' || echo "$@" > "$HOME/claimed"\n')
        os.chmod(os.path.join(bin_, 'gh'), 0o755)
        env = dict(os.environ, HOME=self.notes, PATH=bin_ + os.pathsep + os.environ['PATH'])
        env.pop('HERDR_PANE_ID', None)
        done = subprocess.run([cmd, 'Building #505', '--ticket', '505', '--session', 'lead-7'], env=env,
                              capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout), (0, 'kf-now: lead-7: Building #505\nkf-now: claimed #505\n'), done.stderr)
        with open(os.path.join(self.notes, 'claimed')) as f:
            self.assertEqual(f.read(), 'issue edit 505 --add-assignee @me\n')
        self.notes = os.path.join(self.notes, 'kaijuflow-notes')
        self.assertEqual(self.snap()['now']['ticket'], 505)
        done = subprocess.run([cmd, 'Building #505'], env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 2)  # outside herdr with no --session: says so
        self.assertIn('no session name', done.stderr)


class Objective(unittest.TestCase):
    def test_the_lead_sessions_now_file_wins_over_the_paths(self):
        o = bn.objective(s.snapshot())
        self.assertEqual((o['number'], o['title'], o['needs_owner'], o['lead']['session']),
                         (812, 'The token bucket', False, 'lead-7'))
        box = text_of(bn.objective_html(s.snapshot()))
        self.assertIn('Current objective #812 The token bucket Building the token bucket. Next: review the token bucket; it '
                      'waits on an agent. How you got here: The cache layer '
                      'merged this morning, so the token bucket could start. What to do: Wait for the builder', box)
        self.assertNotIn('No session is leading', box)

    def test_the_lead_says_what_comes_next_and_who_that_waits_on(self):
        # #512 review, Spec 4 (#501 story 46): kf-now's --next and --waits-on, under what it is doing
        box = text_of(bn.objective_html(s.snapshot()))
        self.assertIn('Building the token bucket. Next: review the token bucket; it waits on an agent. How you got here', box)
        for waits, said in (('owner', 'Next: review the token bucket; it waits on you.'),
                            (813, 'Next: review the token bucket; it waits on #813 Retry on a busy answer.'),
                            (None, 'Next: review the token bucket. How')):
            self.assertIn(said, text_of(bn.objective_html(s.snapshot(now=dict(s.NOW, waits_on=waits)))))
        box = text_of(bn.objective_html(s.snapshot(now=dict(s.NOW, next='', waits_on=None))))
        self.assertNotIn('Next:', box)

    def test_with_no_lead_the_paths_objective(self):
        o = bn.objective(s.snapshot(now=None))
        self.assertEqual((o['number'], o['needs_owner'], o['how']), (820, True, 'Type in a new session: `work on #820` (a grilling)'))
        html = bn.objective_html(s.snapshot(now=None))
        self.assertIn('<code>work on #820</code>', html)
        self.assertNotIn('No session is leading', text_of(html))  # review-owner-2-1

    def test_with_no_lead_the_box_says_the_steps_state_and_what_comes_next(self):
        quest = dict(s.QUEST, objective=s.PATH_1['items'][1]['items'][0])  # #812, being worked on; #813 behind it
        box = text_of(bn.objective_html(s.snapshot(now=None, quest=quest)))
        self.assertIn('Current objective #812 The token bucket Being worked on. After it: #813 Retry on a busy answer. '
                      'How you got here: The cache merged, so it could start. What to do: An agent does it.', box)

    def test_a_now_file_naming_no_ticket_leaves_the_objective_to_the_paths(self):
        # review-all-1 fix 1: a lead whose now-file names no ticket names no objective (spec #501, Main quest)
        now = dict(s.NOW, ticket=None, story='', how='', doing='Grilling an ADR: round 1 asked')
        o = bn.objective(s.snapshot(now=now))
        self.assertEqual(o['number'], 820)
        box = text_of(bn.objective_html(s.snapshot(now=now)))
        self.assertIn('Current objective #820 Which lamps the release needs', box)
        self.assertIn('How you got here: Opened from the map. What to do: Type in a new session: work on #820 (a grilling)', box)
        self.assertNotIn('No session is leading', box)  # a session leads; it is just not on a step

    def test_a_step_needing_the_owner_waits_on_them_while_the_lead_is_on_no_ticket(self):
        now = dict(s.NOW, ticket=None, story='', how='', doing='Grilling an ADR: round 1 asked')
        self.assertIn('#820 Which lamps the release needs', [w['what'] for w in ba.waits(s.snapshot(now=now, agents=[]))])

    def test_with_no_story_the_box_says_how_you_got_here_from_the_paths(self):
        # review-all-2 fix 1: the done steps above it on its path, and what waits on it, numbers ascending
        quest = s.snapshot()['quest']
        st = quest['paths'][0]['items'][1]['items'][0]  # #812, behind #801 (done); #813 waits on it
        st['story'] = ''
        box = text_of(bn.objective_html(s.snapshot(now=None, quest=dict(quest, objective=st))))
        self.assertIn('How you got here: #801 is done; #813 waits on it.', box)
        quest['paths'][1]['items'][0]['story'] = ''  # #820: nothing done above it; the lamp fixes wait on it
        box = text_of(bn.objective_html(s.snapshot(now=None, quest=dict(quest, objective=quest['paths'][1]['items'][0]))))
        self.assertIn('How you got here: the lamp fixes the release needs waits on it.', box)

    def test_owner_2_a_done_waiter_is_not_next_and_does_not_wait(self):
        quest = s.snapshot()['quest']
        st = quest['paths'][0]['items'][1]['items'][0]  # #812; behind its barrier #813, then a new #814
        st['story'] = ''
        barrier = quest['paths'][0]['items'][1]['items'][1]
        barrier['items'] = [s.step(813, 'Retry on a busy answer', 'done', waits_on=[(812, 'The token bucket')]),
                            s.step(814, 'Back off', 'held', waits_on=[(812, 'The token bucket')])]
        box = text_of(bn.objective_html(s.snapshot(now=None, quest=dict(quest, objective=st))))
        self.assertIn('After it: #814 Back off.', box)
        self.assertIn('How you got here: #801 and #813 are done; #814 waits on it.', box)

    def test_a_lead_waiting_on_the_owner_or_a_pause_needs_the_owner(self):
        self.assertTrue(bn.objective(s.snapshot(now=s.NOW_WAITS))['needs_owner'])
        self.assertTrue(bn.objective(s.snapshot(now=s.NOW_PAUSED))['needs_owner'])

    def test_a_pause_is_said_in_the_box(self):
        box = text_of(bn.objective_html(s.snapshot(now=s.NOW_PAUSED)))
        self.assertIn('Paused by you: the review of #812. Say go to carry on.', box)
        self.assertNotIn('Paused', text_of(bn.objective_html(s.snapshot())))

    def test_the_strip_only_when_the_lead_waits_on_the_owner_or_a_pause_is_set(self):
        def strip(now):
            m = re.search(r'<div class="strip".*?</div>', sb.page(s.snapshot(now=now, agents=[])), re.S)
            return text_of(m.group(0)) if m else None
        self.assertIsNone(strip(s.NOW))  # waits on an agent: nothing waits on the owner
        self.assertIsNone(strip(dict(s.NOW, waits_on=274)))
        self.assertEqual(strip(s.NOW_WAITS), 'Waits on you: The lead session waits on you: Building the token bucket. '
                                             'Say go in the lead session to start the review.')
        self.assertEqual(strip(s.NOW_PAUSED), 'Waits on you: the review of #812: paused by you: say go to carry on. '
                                              'Say go in the lead session.')

    def test_nothing_to_lead(self):
        self.assertIsNone(bn.objective(s.snapshot(now=None, quest=s.NO_MILESTONE)))
        empty = text_of(bn.objective_html(s.snapshot(now=None, quest=None)))
        self.assertEqual(empty, 'Current objective Not known yet.')  # the tracker not read
        self.assertEqual(text_of(bn.objective_html(s.snapshot(now=None, quest=s.NO_MILESTONE))), 'Current objective No step is open.')
        self.assertNotIn('No session is leading', empty)


class OnAndOffTheRoad(unittest.TestCase):
    """#649: the current objective is always a step of the Road; a lead on anything else is in Also going on."""

    STEPS = [SPEC, s.issue_node(461, 'Packs', labels=['ready-for-agent'])]
    OPEN = [open_node(535, 530), open_node(595, 646, title='The lamp retro (#590)')]

    def objective(self, *leads, **more):
        page = Board(self.STEPS, self.OPEN, leads=list(leads), **more).page
        return text_of(re.search(r'<div class="objective[^>]*data-state="objective".*?<!--objective-->', page, re.S).group(0))

    def test_a_lead_on_a_step_or_on_a_ticket_under_it_makes_that_step_the_objective(self):
        for ticket in (530, 535):
            self.assertTrue(self.objective(lead('lead-7', ticket)).startswith(
                'Current objective #530 Stream stored sets Building the token bucket'), ticket)

    def test_a_lead_off_the_road_leaves_the_objective_to_the_road(self):
        box = self.objective(lead('lead-7', 595))
        self.assertTrue(box.startswith('Current objective #461 Packs Free to start.'), box)
        self.assertNotIn('595', box)

    def test_one_of_each_the_lead_on_the_road_wins_though_older(self):
        for newer in (595, None):
            self.assertIn('#530 Stream stored sets', self.objective(lead('lead-9', newer), lead('lead-8', 530)))

    def test_the_path_of_the_objective_comes_first(self):
        steps = [s.issue_node(400, 'Older', labels=['ready-for-agent']), *self.STEPS]
        b = Board(steps, self.OPEN, leads=[lead('lead-9', 595), lead('lead-8', 535)])
        self.assertEqual(b.quest['paths'][0]['items'][0]['number'], 530)

    def also(self, leads=(), **more):
        """The words of Also going on; None when it is not drawn."""
        self.page = Board(self.STEPS, self.OPEN, leads=list(leads), **more).page
        m = re.search(r'<div class="objective second".*?<!--also-->', self.page, re.S)
        return text_of(m.group(0)) if m else None

    def test_a_lead_off_the_road_is_also_going_on_by_its_tickets_title(self):
        self.assertEqual(self.also([dict(lead('lead-7', 595), doing='Finishing its last fixes')]),
                         'Also going on The lamp retro (#595) Finishing its last fixes. Nothing to type.')
        self.assertIn(f'<a href="{s.url(595)}"', self.page)

    def test_nothing_off_the_road_and_it_is_not_drawn(self):
        self.assertIsNone(self.also())
        self.assertIsNone(self.also([lead('lead-7', 530), lead('lead-8', 461)], agents=[agent('b', 535)]))
        self.assertIsNone(self.also(agents=[agent('b', 595, 'finished'), agent('c', None), agent('d', 999)]))  # 999: not known

    def test_one_of_each_shows_only_the_one_off_the_road(self):
        box = self.also([lead('lead-9', 595), lead('lead-8', 535)])
        self.assertIn('The lamp retro (#595)', box)
        self.assertNotIn('Stream stored sets', box)

    def test_a_lead_on_no_ticket_or_one_not_open_is_named_by_what_it_does(self):
        self.assertEqual(self.also([dict(lead('l', None), doing='Grilling an ADR', how='')]), 'Also going on Grilling an ADR Nothing to type.')
        self.assertEqual(self.also([dict(lead('l', 77), doing='Closing up', how='')]), 'Also going on Closing up (#77) Nothing to type.')

    def test_a_lead_that_waits_on_the_owner_or_is_paused_says_so(self):
        box = self.also([dict(lead('l', 595), doing='Merging', waits_on='owner', how='Say `go` in this session.')])
        self.assertIn('Merging. It waits on you: see Waits on you.', box)  # the words to type are said once, there
        self.assertNotIn('Say go', box)
        self.assertIn('Say go in this session.', text_of(section(self.page, 'waits')))
        self.assertIn('Paused by you: the merge. Say go to carry on.', self.also([dict(lead('l', 595), paused='the merge')]))

    def test_agents_off_the_road_are_one_piece_of_work_a_spec(self):
        more = [*self.OPEN, open_node(700, 646, ['spec'], title='Spec: say your lamp shades, and more (2026-12-06)'), open_node(701, 700, title='Red shades'),
                open_node(702, 700), open_node(396, labels=['side-quest'], title='Cyan lamps')]
        team = [agent('a', 701), agent('b', 702)]

        def also(leads=(), agents=()):
            m = re.search(r'<div class="objective second".*?<!--also-->', Board(self.STEPS, more, leads=leads, agents=agents).page, re.S)
            return text_of(m.group(0))
        self.assertEqual(also(agents=team), 'Also going on Say your lamp shades, and more (#700) 2 agents are on it; nothing to type.')
        self.assertEqual(also(agents=team[:1]), 'Also going on Red shades (#701) An agent is on it; nothing to type.')
        self.assertEqual(also([dict(lead('l', 700), doing='Building')], team), 'Also going on Say your lamp shades, and more (#700) Building. Nothing to type.')
        self.assertEqual(also(agents=[agent('c', 396, 'asking')]),
                         'Also going on A side quest: Cyan lamps (#396) An agent is on it and asks you: see Waits on you.')

    def test_a_lead_with_a_row_in_agent_activity_is_one_piece_of_work(self):
        box = self.also([lead('new', 530), lead('old', 595)], agents=[agent('old', 595, 'leading')])
        self.assertEqual(box.count('#595'), 1)

    def test_with_no_milestone_a_lead_is_still_shown(self):
        page = sb.page(s.snapshot(now=dict(s.NOW, ticket=None, doing='Planning the lamps', how=''), quest=s.NO_MILESTONE, agents=[]))
        self.assertIn('Also going on Planning the lamps', text_of(section(page, 'quest')))

    def test_the_three_boxes_are_side_by_side_under_the_name_waits_on_you_once(self):
        # the prototype's mix: one row, Current objective, Also going on (when there is any), Waits on you
        for leads, want in (([lead('l', 595)], ['Current objective', 'Also going on', 'Waits on you']),
                            ([], ['Current objective', 'Waits on you'])):
            page = Board(self.STEPS, self.OPEN, leads=leads).page
            row = re.search(r'<div class="duo">(.*?)</div><!--duo-->', section(page, 'quest'), re.S)
            self.assertEqual(re.findall(r'class="kicker">([^<]+)<', row.group(1)), want)
            self.assertEqual(page.count('id="waits"'), 1)
            self.assertLess(page.index('class="qname"'), row.start() + page.index('id="quest"'))
            self.assertLess(page.index('<!--duo-->'), page.index('<div class="paths"'))
        self.assertIn('repeat(auto-fit,minmax(min(100%,280px),1fr))', page)


if __name__ == '__main__':
    unittest.main()

"""Tests for board_who.py, the status board's one answer to who is on a ticket or PR (#620, with #538 and #588): through
the parts that ask it (board_quest, board_asks) and the page they draw.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_who.py'
"""
import copy
import json
import os
import re
import types
import unittest
import unittest.mock

import board_agents
import board_asks as ba
import board_now
import board_quest as bq
import board_samples as s
import board_snapshot as bs
import board_who as bw
import statusboard as sb
from test_board_quest import find
from test_board_quest_page import step_words
from test_statusboard import text_of


def open_node(number, parent=None, labels=(), assignees=(), blocked_by=(), since=None, title=None):
    """An open issue as board_who.graphql's flat list gives it."""
    return {'number': number, 'title': title or f'Ticket {number}', 'url': s.url(number),
            'parent': {'number': parent} if parent else None, 'labels': {'nodes': [{'name': n} for n in labels]},
            'assignees': {'nodes': [{'login': a} for a in assignees]},
            'blockedBy': {'nodes': [{'number': n, 'title': t, 'state': st} for n, t, st in blocked_by]},
            'timelineItems': {'nodes': [{'createdAt': since}] if since else []}}


def agent(name, ticket=None, status='working', branch=None, report='/notes/r.md', why=''):
    return {'name': name, 'ticket': ticket, 'doing': 'Building', 'status': status, 'report': report, 'progress': None,
            'cwd': '/code/wt', 'branch': branch, 'why': why}


def lead(session, ticket, **more):
    return dict(s.NOW, session=session, ticket=ticket, how='Nothing to type.', **more)


class Board:
    """The quest and asks parts run as the gatherer runs them, on one made-up tracker answer."""

    def __init__(self, subs, open_issues=(), leads=(), agents=(), prs=(), side=(), maps=(), done=(), run_gh=None, landed=None, **of_map):
        node = dict(s.MAP_NODE, **{'body': '', 'subIssues': {'nodes': subs}, **of_map})
        self.ctx = types.SimpleNamespace(
            tracker={'quest': {'issues': {'nodes': [node]}},
                     'open': {'issues': {'pageInfo': {'hasNextPage': False}, 'nodes': list(open_issues)}},
                     'asks': {'pullRequests': {'nodes': list(prs)}, 'chores': {'nodes': []}, 'sideQuests': {'nodes': list(side)},
                              'milestones': {'nodes': list(maps) or s.MILESTONE_NODES}, 'doneSideQuests': {'nodes': list(done)}}},
            read_at=1.0, repo='o/r', kept={}, run_gh=run_gh, landed=landed,
            last={board_now: ({'now': leads[0] if leads else None, 'leads': list(leads)}, 1.0),
                  board_agents: ({'agents': list(agents)}, 1.0)})
        got = bq.gather(self.ctx)
        self.quest, self.ctx.last[bq] = got['quest'], (got, 1.0)
        self.snap = s.snapshot(quest=self.quest, now=leads[0] if leads else None, leads=list(leads), agents=list(agents),
                               feeds={}, **ba.gather(self.ctx))
        self.page = sb.page(self.snap)

    def step(self, n):
        return find(self.quest, n)

    def box(self, name):
        return text_of(re.search(rf'<section id="{name}".*?</section>', self.page, re.S).group(0))

    def fixes(self):
        """The stuck PRs' box, drawn only while there is one ('' without); the Side quests box never holds one (#711)."""
        assert 'PR #' not in self.box('side'), self.box('side')
        return self.box('fixes') if '<section id="fixes"' in self.page else ''


SPEC = s.issue_node(530, 'Stream stored sets', labels=['spec'], body='Stored sets play.')


class Steps(unittest.TestCase):
    """A step is worked on while someone works on it or on a ticket under it (#538)."""

    def test_agents_on_a_specs_tickets_make_the_spec_worked_on_and_are_named(self):
        b = Board([SPEC], [open_node(535, 530), open_node(537, 530)], agents=[agent('b530-535', 535), agent('b530-537', 537)])
        self.assertEqual(b.step(530)['state'], bs.WORKING)
        self.assertEqual(step_words(b.page, 530), '#530 Stream stored sets Stored sets play. ▸ On it: b530-535 (#535) and '
                                                  'b530-537 (#537).')

    def test_a_finished_agent_on_a_ticket_under_it_does_not_hold_the_spec(self):
        b = Board([SPEC], [open_node(535, 530)], agents=[agent('b530-535', 535, 'finished')])
        self.assertEqual(b.step(530)['state'], bs.FREE)

    def test_every_live_lead_counts_not_only_the_newest(self):
        steps = [SPEC, s.issue_node(467, 'Two leads', labels=['ready-for-agent'])]
        b = Board(steps, leads=[lead('lead-9', 530), lead('lead-8', 467)])
        self.assertEqual((b.step(530)['state'], b.step(467)['state']), (bs.WORKING, bs.WORKING))

    def test_an_agent_with_no_ticket_counts_through_nothing_but_its_record(self):
        b = Board([SPEC], agents=[agent('look', None)])
        self.assertEqual(b.step(530)['state'], bs.FREE)

    def test_the_real_mix_of_december_3(self):
        """Five leads, a spec with tickets under it, a claimed ticket and a PR being fixed (the Beta retro, B6)."""
        steps = [SPEC, s.issue_node(467, 'Two NZBs', labels=['ready-for-agent'], assignees=['lamplighter']),
                 s.issue_node(565, 'The installer', labels=['spec']), s.issue_node(574, 'The updater', labels=['spec']),
                 s.issue_node(461, 'Packs', labels=['ready-for-agent'])]
        leads = [lead('l5', 574), lead('l4', 565), lead('l3', None), lead('l2', 533), lead('l1', 587)]
        prs = [s.pr_node(dict(s.PRS[0], number=586, head='updater-574', closes=[{'number': 574, 'title': 'The updater'}])),
               s.pr_node(dict(s.PRS[0], number=90, head='nobody', closes=[]))]
        b = Board(steps, [open_node(535, 530)], leads, [agent('b530-535', 535)], prs)
        self.assertEqual({n: b.step(n)['state'] for n in (530, 467, 565, 574, 461)},
                         {530: bs.WORKING, 467: bs.CLAIMED, 565: bs.WORKING, 574: bs.WORKING, 461: bs.FREE})
        self.assertNotIn('fix PR #586', b.fixes())
        self.assertIn('Say: fix PR #90', b.fixes())


class Claimed(unittest.TestCase):
    """"Claimed, waiting" looks different from "being worked on", and says what it waits on and since when."""

    def claimed(self, blocked_by=(), agents=(), labels=('ready-for-agent',), **more):
        node = s.issue_node(812, 'The token bucket', labels=labels, assignees=['lamplighter'], blocked_by=blocked_by)
        return Board([node], [open_node(812, 800, labels, ['lamplighter'], since='2026-12-03T17:09:00Z')], agents=agents, **more)

    def test_with_no_one_on_it_it_says_so_and_what_to_type(self):
        b = self.claimed()
        self.assertEqual(b.step(812)['state'], bs.CLAIMED)
        self.assertEqual(step_words(b.page, 812), '#812 The token bucket claimed, waiting since Dec 3, 11:09 AM ▸ No session is on '
                                                  'it now. Type in a new session: work on #812')

    def test_it_has_its_own_icon_and_class(self):
        page = self.claimed().page
        self.assertIn('<li class="step claimed" data-state="claimed" data-number="812"', page)
        icons = {name: re.sub(r'\s', '', svg) for name, svg in __import__('board_quest_page').ICON.items()}
        self.assertEqual(len(set(icons.values())), len(bs.STATES) - 1)  # next in line, a side quest's, has this hourglass too (#656)

    def test_behind_an_open_blocker_it_names_the_blocker(self):
        b = self.claimed(blocked_by=[s.issue_node(801, 'A cache')])
        self.assertIn('▸ Waits on #801 A cache.', step_words(b.page, 812))

    def test_an_agent_that_stopped_is_named_with_why(self):
        b = self.claimed(agents=[agent('build-812', 812, 'stopped', why='an error or a usage limit')])
        self.assertEqual(b.step(812)['state'], bs.CLAIMED)
        self.assertIn('▸ build-812 stopped: an error or a usage limit. Type in a new session: work on #812', step_words(b.page, 812))

    def test_an_agent_that_only_says_finished_is_not_believed(self):
        b = self.claimed(agents=[agent('build-812', 812, 'missing', why='its work is not all on GitHub')])
        self.assertIn('build-812 says finished, but something is missing: its work is not all on GitHub. Type in a new session: work on #812', step_words(b.page, 812))

    def test_a_worked_on_step_beats_a_claim(self):
        self.assertEqual(self.claimed(agents=[agent('build-812', 812)]).step(812)['state'], bs.WORKING)

    def test_a_claimed_ticket_under_a_spec_marks_the_spec_claimed(self):
        self.assertEqual(Board([SPEC], [open_node(535, 530, assignees=['x'])]).step(530)['state'], bs.CLAIMED)


class StuckPrs(unittest.TestCase):
    """A stuck PR someone is on is being fixed, by whom, with nothing to say and never called stuck (#588, #711)."""

    def pr(self, **more):
        return s.pr_node(dict(s.PRS[0], number=586, head='updater-574', ci='SUCCESS',
                              closes=[{'number': 574, 'title': 'The updater'}], **more))

    def side(self, **more):
        return Board([SPEC], prs=[self.pr()], **more).fixes()

    def test_by_a_leads_ticket_an_agents_ticket_one_under_it_or_the_branch(self):
        on = 'PR #586 Wicks: merge the two lists Being fixed by '
        self.assertIn(on + 'lead-7.', self.side(leads=[lead('lead-7', 574)]))
        self.assertIn(on + 'a1.', self.side(agents=[agent('a1', 574)]))
        self.assertIn(on + 'a2 (#577).', self.side(agents=[agent('a2', 577)], open_issues=[open_node(577, 574)]))
        self.assertIn(on + 'a3.', self.side(agents=[agent('a3', None, branch='updater-574')]))
        self.assertNotRegex(self.side(leads=[lead('lead-7', 574)]), '[Ss]tuck|conflicts|Say: fix PR')
        self.assertIn(on + 'lead-8.', self.side(leads=[lead('lead-8', None, next='push updater-574, watch it')]))
        self.assertNotIn('Being fixed', self.side(leads=[lead('lead-8', None, next='push updater-574-old')]))

    def test_with_no_one_on_it_it_reads_as_before(self):
        for agents in ([], [agent('a3', 574, 'finished', branch='updater-574')], [agent('a4', 574, 'stopped')]):
            self.assertIn('Stuck: it conflicts with main. No one is on it. An agent does it. Say: fix PR #586',
                          self.side(agents=agents))

    NO_ONE = 'Stuck: it conflicts with main. No one is on it.'

    def test_by_the_ticket_its_title_names_or_its_own_number(self):  # #711 review: PRs titled "(#656)" close nothing
        node = self.pr()
        node.update(title='Wicks (#574)', closingIssuesReferences={'nodes': []})
        for more in ({'leads': [lead('a1', 574)]}, {'agents': [agent('a1', 574)]}, {'agents': [agent('a1', 586)]}, {'leads': [lead('a1', 586)]}):
            self.assertIn('Being fixed by a1.', Board([SPEC], prs=[node], **more).fixes())

    def test_a_reviewer_fixes_nothing(self):
        for name in ('rev574-spec', 'review-586'):
            for status in ('working', 'asking', 'idle'):
                self.assertIn(self.NO_ONE, self.side(agents=[agent(name, 574, status, branch='updater-574')]))

    def test_one_that_waits_on_the_owner_is_not_fixing_it(self):
        for more in ({'agents': [agent('a1', 574, 'asking')]}, {'leads': [lead('a1', 574, waits_on='owner')]}, {'leads': [lead('a1', 574, paused='The lamps')]}):
            box = self.side(**more)
            self.assertIn('Stuck: it conflicts with main. On it, but waiting on you: a1.', box)
            self.assertNotIn('Say: fix PR', box)
        self.assertIn('Being fixed by a2.', self.side(agents=[agent('a1', 574, 'asking'), agent('a2', 574)]))

    def test_one_that_went_quiet_or_left_something_is_said(self):
        for status, words in (('quiet', 'a1 is quiet too long.'), ('missing', 'a1 says finished, but something is missing.'), ('idle', 'a1 was on it and is idle.')):
            self.assertIn('Stuck: it conflicts with main. ' + words, self.side(agents=[agent('a1', 574, status)]))

    def test_with_the_sessions_not_read_it_does_not_say_no_one(self):
        for leads, agents in ((None, ()), ((), None)):
            got, = ba.read_stuck_prs(s.GRAPHQL['data']['asks'], s.PRS, leads, agents)
            self.assertEqual((got['words'], got['say']), ('Stuck: it conflicts with main and its checks failed. Who is on it could not be read.', ''))

    def checks(self, *runs, ci='FAILURE', mergeable='MERGEABLE'):
        """One check suite with these attempts, as GitHub lists them (fixtures/2026-12-03-rerun-check)."""
        node = self.pr(mergeable=mergeable)
        node['commits']['nodes'][0]['commit'] = {'statusCheckRollup': {'state': ci}, 'checkSuites': {'nodes': [{'checkRuns': {'nodes': [
            {'name': n, 'status': st, 'conclusion': c, 'startedAt': f'2026-12-03T15:0{i}:00Z'} for i, (n, st, c) in enumerate(runs)]}}]}}
        return Board([SPEC], prs=[node]).fixes()

    def test_the_real_answer_of_a_rerun(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-03-rerun-check', 'commit.json')) as f:
            commit = json.load(f)
        node = self.pr(mergeable='MERGEABLE')
        node['commits']['nodes'][0]['commit'] = commit
        self.assertNotIn('#586', Board([SPEC], prs=[node]).fixes())  # run again and passed
        newest = commit['checkSuites']['nodes'][2]['checkRuns']['nodes'][0]
        for status, started in (('IN_PROGRESS', newest['startedAt']), ('QUEUED', None)):  # as it was while it ran
            newest.update(status=status, conclusion=None, startedAt=started)
            commit['statusCheckRollup']['state'] = 'PENDING'
            self.assertIn('lists GitHub is running its checks again.', Board([SPEC], prs=[node]).fixes())
        self.assertIn('checkRuns(first:50,filterBy:{checkType:ALL})', ba.graphql('o/r'))

    def test_a_check_suite_the_token_cannot_read_is_left_out(self):
        """GitHub answers null for a suite a fine-grained token may not read (with an error beside the data)."""
        node = self.pr(mergeable='MERGEABLE')
        node['commits']['nodes'][0]['commit'] = {'statusCheckRollup': {'state': 'FAILURE'}, 'checkSuites': {'nodes': [None, None]}}
        self.assertIn('its checks failed', Board([SPEC], prs=[node]).fixes())

    def test_gh_exiting_1_with_data_and_errors_still_gives_the_data(self):
        answer = json.dumps({'data': {'asks': {}}, 'errors': [{'message': 'Resource not accessible by personal access token'}]})
        done = types.SimpleNamespace(returncode=1, stdout=answer, stderr='gh: Resource not accessible by personal access token')
        with unittest.mock.patch.object(sb.subprocess, 'run', return_value=done):
            self.assertEqual(json.loads(sb.gh(['api', 'graphql']))['data'], {'asks': {}})
        done = types.SimpleNamespace(returncode=1, stdout='', stderr='gh: HTTP 401')
        with unittest.mock.patch.object(sb.subprocess, 'run', return_value=done):
            with self.assertRaises(sb.GhError):
                sb.gh(['api', 'graphql'])

    def test_the_same_check_of_another_workflow_run_is_no_rerun(self):
        node = self.pr(mergeable='MERGEABLE')
        runs = [{'name': 'A4 test', 'status': 'COMPLETED', 'conclusion': 'FAILURE', 'startedAt': '1'},
                {'name': 'A4 test', 'status': 'IN_PROGRESS', 'conclusion': None, 'startedAt': '2'}]
        node['commits']['nodes'][0]['commit'] = {'statusCheckRollup': {'state': 'FAILURE'}, 'checkSuites': {
            'nodes': [{'checkRuns': {'nodes': [r]}} for r in runs]}}
        self.assertIn('its checks failed', Board([SPEC], prs=[node]).fixes())

    def test_a_failed_check_running_again_is_said_and_is_not_failed(self):
        for ci in ('FAILURE', 'PENDING'):
            box = self.checks(('A4 test', 'COMPLETED', 'FAILURE'), ('A4 test', 'IN_PROGRESS', None), ci=ci)
            self.assertIn('lists GitHub is running its checks again.', box)
            self.assertNotIn('its checks failed', box)
            self.assertNotIn('Say: fix PR', box)

    def test_whoever_is_on_the_spec_is_on_its_tickets_pr(self):
        node = s.pr_node(dict(s.PRS[0], number=90, closes=[{'number': 575, 'title': 'x'}]))
        for above, on in ((574, True), (800, False), (183, False)):  # a lead on the whole map is on no PR of its own
            b = Board([SPEC], [open_node(575, above), open_node(800, labels=['milestone:current'])], leads=[lead('lead-7', above)], prs=[node])
            self.assertEqual('Being fixed by lead-7.' in b.fixes(), on, above)

    def test_a_lead_in_the_prs_worktree_is_named_once(self):
        row = agent('old', None, 'leading', branch='updater-574')
        for status in ('leading', 'working'):
            self.assertIn('Being fixed by old.', self.side(leads=[lead('old', 574)], agents=[dict(row, status=status)]))

    def test_a_branch_called_a_plain_word_is_not_found_in_prose(self):
        node = s.pr_node(dict(s.PRS[0], number=90, head='docs', closes=[]))
        self.assertIn('Say: fix PR #90', Board([SPEC], leads=[lead('l', None, doing='Writing the docs')], prs=[node]).fixes())

    def test_one_failed_check_not_rerun_is_still_failed(self):
        box = self.checks(('A4 test', 'COMPLETED', 'FAILURE'), ('A4 test', 'QUEUED', None), ('Small tests', 'COMPLETED', 'FAILURE'))
        self.assertIn('its checks failed', box)
        self.assertIn('its checks failed', self.checks(('A4 test', 'COMPLETED', 'FAILURE'), ('Big', 'IN_PROGRESS', None)))

    def test_a_check_that_failed_and_then_passed_is_not_failed(self):
        self.assertNotIn('#586', self.checks(('A4 test', 'COMPLETED', 'FAILURE'), ('A4 test', 'COMPLETED', 'SUCCESS'), ci='SUCCESS'))

    def test_a_conflict_still_needs_someone_while_checks_run_again(self):
        box = self.checks(('A4 test', 'COMPLETED', 'FAILURE'), ('A4 test', 'IN_PROGRESS', None), mergeable='CONFLICTING')
        self.assertIn('Say: fix PR #586', box)

    def test_a_side_quest_someone_is_on_has_nothing_to_say(self):
        side = [s.issue_answer(850, 'Tidy the lamp names', '')]
        self.assertIn('Being worked on: a1.', Board([SPEC], side=side, agents=[agent('a1', 850)]).box('side'))
        self.assertNotIn('in a new session to accept', Board([SPEC], side=side, agents=[agent('a1', 850)]).box('side'))
        self.assertIn('/side-quest 1', Board([SPEC], side=side).box('side'))


class ALeadOffTheRoad(unittest.TestCase):
    """A step that needs the owner stops the Road whatever a lead does elsewhere (#647 review)."""

    def test_only_a_lead_on_the_road_keeps_the_strip_away(self):
        steps = [s.issue_node(820, 'Which lamps', labels=['ready-for-human']), s.issue_node(821, 'Lamp colours', labels=['ready-for-agent'])]
        side = [open_node(850, 646, ['side-quest']), open_node(822, 821)]
        for ticket, needs in ((None, True), (850, True), (821, False), (822, False)):
            with self.subTest(ticket):
                b = Board(steps, side, leads=[lead('lead-9', ticket)])
                self.assertEqual((b.step(820)['state'] == bs.NEEDS_YOU, 'class="strip"' in b.page, 'class="box you"' in b.page), (needs,) * 3)


class OnlyTheOwnerStarts(unittest.TestCase):
    """"Waits on you" shows what only the owner can start, also while a session leads (A1: approved specs sat 4 hours
    while it said "Nothing right now"); the strip keeps to what stops work."""

    STEPS = [s.issue_node(820, 'Which lamps', labels=['wayfinder:grilling']), s.issue_node(574, 'The updater', labels=['spec']),
             s.issue_node(461, 'Packs', labels=['ready-for-agent'])]

    def test_a_grilling_and_a_spec_with_their_words(self):
        b = Board(self.STEPS, [open_node(575, 574)], leads=[lead('lead-7', 461)])
        self.assertEqual(b.box('waits'), 'Waits on you #574 The updater Type in a new session: '
                         '/mattpocock-skills:implement-spec #574 #820 Which lamps Type in a new session: work on #820 (a grilling)')
        self.assertEqual(ba.strip_html(b.snap), '')

    def test_not_what_someone_is_on_or_a_blocker_holds(self):
        held = s.issue_node(821, 'Held', labels=['ready-for-human'], blocked_by=[s.issue_node(461, 'Packs')])
        b = Board([*self.STEPS, held], [open_node(575, 574)], leads=[lead('lead-7', 820)], agents=[agent('b', 575)])
        self.assertEqual(b.box('waits'), 'Waits on you Nothing right now.')

    def test_a_claimed_spec_no_session_is_on_waits_on_the_owner(self):
        spec = s.issue_node(574, 'The updater', labels=['spec'], assignees=['x'])
        self.assertIn('/mattpocock-skills:implement-spec #574', Board([spec], [open_node(575, 574)], leads=[lead('l', 9)]).box('waits'))

    def test_an_owners_ticket_under_a_spec_being_built(self):
        subs = [open_node(582, 574, ['ready-for-human'], title='Proof on the blank machine'),
                open_node(583, 574, ['ready-for-human'], blocked_by=[(582, 'Proof', 'OPEN')])]
        b = Board([self.STEPS[1]], subs, leads=[lead('lead-7', 574)])
        self.assertEqual(b.box('waits'), 'Waits on you #582 Proof on the blank machine Type in a new session: work on #582')

    def test_an_agent_that_left_does_not_hide_it(self):
        # the review of #620: one idle, stopped or wrongly "missing" agent emptied the box
        spec = s.issue_node(574, 'The updater', labels=['spec'], assignees=['x'])
        subs = [open_node(575, 574), open_node(582, 574, ['ready-for-human'], title='Proof')]
        for status, say in (('stopped', '/mattpocock-skills:implement-spec #574'), ('missing', '/mattpocock-skills:implement-spec #574'),
                            ('quiet', '/mattpocock-skills:implement-spec #574'), ('idle', 'Say go in the b574 session')):
            with self.subTest(status):
                box = Board([spec], subs, leads=[lead('l', 9)], agents=[agent('b574', 575, status), agent('p', 582, status)]).box('waits')
                self.assertIn('#574 The updater', box)
                self.assertIn(say, box)
                self.assertIn('#582 Proof', box)

    def test_a_ticket_under_two_steps_is_listed_once(self):
        steps = [s.issue_node(574, 'The updater', labels=['spec']), s.issue_node(580, 'Inside it', labels=['spec'])]
        b = Board(steps, [open_node(580, 574), open_node(582, 580, ['ready-for-human'], title='Proof')], leads=[lead('l', 9)])
        self.assertEqual(b.box('waits').count('#582 Proof'), 1)

    def test_it_stops_no_work_so_the_box_is_not_magenta(self):
        # the owner's box means "work is stopped until the owner acts" (grill-status-board.md, Q3)
        b = Board(self.STEPS, leads=[lead('lead-7', 461)])
        self.assertIn('<section id="waits" class="box">', b.page)
        b = Board(self.STEPS, leads=[lead('lead-7', 461, waits_on='owner')])
        self.assertIn('<section id="waits" class="box you">', b.page)

    def test_with_no_lead_the_objective_is_said_once(self):
        b = Board(self.STEPS[:1])
        self.assertEqual(b.box('waits').count('#820 Which lamps'), 1)
        self.assertIn('#820', ba.strip_html(b.snap))  # as before: nothing else goes on

    def test_every_lead_that_waits_on_the_owner_is_said(self):
        b = Board([SPEC], leads=[lead('lead-9', 530), lead('lead-8', 467, waits_on='owner', doing='Merging')])
        self.assertIn('The lead session lead-8 waits on you: Merging', text_of(ba.strip_html(b.snap)))


class TheRead(unittest.TestCase):
    def test_the_blockers_labels_come_from_the_flat_list_not_a_costly_nested_read(self):
        # 2 maps x 100 steps x 20 blockers x 3 lists each cost 120 of GitHub's points a read, 30 reads an hour (of 5,000)
        self.assertNotRegex(bq.graphql('o/r'), r'blockedBy\(first:20\)\{nodes\{[^}]*(labels|assignees|blockedBy)\(')
        bare = {k: v for k, v in s.issue_node(870, 'The lamp file').items() if k not in ('labels', 'assignees', 'blockedBy')}
        sub = s.issue_node(821, 'Lamp colours', blocked_by=[bare])
        b = Board([sub], [open_node(870, labels=['ready-for-agent'], assignees=['x'])])
        self.assertEqual(b.step(870)['state'], bs.CLAIMED)
        done = dict(bare, state='CLOSED')
        self.assertEqual(Board([s.issue_node(821, 'Lamp colours', blocked_by=[done])]).step(870)['state'], bs.DONE)

    def test_more_open_tickets_than_one_read_holds_is_said(self):
        ctx = copy.copy(Board([SPEC]).ctx)
        ctx.tracker['open']['issues']['pageInfo']['hasNextPage'] = True
        self.assertIn('More than 100 tickets are open', bq.gather(ctx)['errors'][0])

    def test_names(self):
        self.assertEqual(bw.names([], [agent('a', 5)], {5}), 'a')


if __name__ == '__main__':
    unittest.main()

"""Tests for board_who.py, the status board's one answer to who is on a ticket or PR (#620, with #538 and #588): through
the parts that ask it (board_quest, board_asks) and the page they draw.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_who.py'
"""
import copy
import re
import types
import unittest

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

    def __init__(self, subs, open_issues=(), leads=(), agents=(), prs=(), side=()):
        node = dict(s.MAP_NODE, body='', subIssues={'nodes': subs})
        self.ctx = types.SimpleNamespace(
            tracker={'quest': {'issues': {'nodes': [node]}},
                     'open': {'issues': {'pageInfo': {'hasNextPage': False}, 'nodes': list(open_issues)}},
                     'asks': {'pullRequests': {'nodes': list(prs)}, 'chores': {'nodes': []}, 'sideQuests': {'nodes': list(side)}}},
            read_at=1.0, repo='o/r', kept={}, run_gh=None,
            last={board_now: ({'now': leads[0] if leads else None, 'leads': list(leads)}, 1.0),
                  board_agents: ({'agents': list(agents)}, 1.0)})
        self.quest = bq.gather(self.ctx)['quest']
        self.snap = s.snapshot(quest=self.quest, now=leads[0] if leads else None, leads=list(leads), agents=list(agents),
                               feeds={}, **ba.gather(self.ctx))
        self.page = sb.page(self.snap)

    def step(self, n):
        return find(self.quest, n)

    def box(self, name):
        return text_of(re.search(rf'<section id="{name}".*?</section>', self.page, re.S).group(0))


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
        self.assertNotIn('fix PR #586', b.box('side'))
        self.assertIn('Say: fix PR #90', b.box('side'))


class Claimed(unittest.TestCase):
    """"Claimed, waiting" looks different from "being worked on", and says what it waits on and since when."""

    def claimed(self, blocked_by=(), agents=(), labels=('ready-for-agent',), **more):
        node = s.issue_node(812, 'The token bucket', labels=labels, assignees=['lamplighter'], blocked_by=blocked_by)
        return Board([node], [open_node(812, 800, labels, ['lamplighter'], since='2026-12-03T17:09:00Z')], agents=agents, **more)

    def test_with_no_one_on_it_it_says_so_and_what_to_type(self):
        b = self.claimed()
        self.assertEqual(b.step(812)['state'], bs.CLAIMED)
        self.assertEqual(step_words(b.page, 812), '#812 The token bucket claimed, waiting since Dec 3, 11:09 AM ▸ No session is on '
                                                  'it now. Type in a new session: /kf #812')

    def test_it_has_its_own_icon_and_class(self):
        page = self.claimed().page
        self.assertIn('<li class="step claimed" data-state="claimed" data-number="812"', page)
        icons = {name: re.sub(r'\s', '', svg) for name, svg in __import__('board_quest_page').ICON.items()}
        self.assertEqual(len(set(icons.values())), len(bs.STATES))

    def test_behind_an_open_blocker_it_names_the_blocker(self):
        b = self.claimed(blocked_by=[s.issue_node(801, 'A cache')])
        self.assertIn('▸ Waits on #801 A cache.', step_words(b.page, 812))

    def test_an_agent_that_stopped_is_named_with_why(self):
        b = self.claimed(agents=[agent('build-812', 812, 'stopped', why='API Error: connection lost (83 min ago)')])
        self.assertEqual(b.step(812)['state'], bs.CLAIMED)
        self.assertIn('build-812 stopped: API Error: connection lost (83 min ago).', step_words(b.page, 812))

    def test_an_agent_that_only_says_finished_is_not_believed(self):
        b = self.claimed(agents=[agent('build-812', 812, 'missing', why='build-812 is not on GitHub')])
        self.assertIn('build-812 says finished, but something is missing: build-812 is not on GitHub.', step_words(b.page, 812))

    def test_a_worked_on_step_beats_a_claim(self):
        self.assertEqual(self.claimed(agents=[agent('build-812', 812)]).step(812)['state'], bs.WORKING)

    def test_a_claimed_ticket_under_a_spec_marks_the_spec_claimed(self):
        self.assertEqual(Board([SPEC], [open_node(535, 530, assignees=['x'])]).step(530)['state'], bs.CLAIMED)


class StuckPrs(unittest.TestCase):
    """A stuck PR someone is on is drawn as worked on, with who, and nothing to say (#588)."""

    def pr(self, **more):
        return s.pr_node(dict(s.PRS[0], number=586, head='updater-574', ci='SUCCESS',
                              closes=[{'number': 574, 'title': 'The updater'}], **more))

    def side(self, **more):
        return Board([SPEC], prs=[self.pr()], **more).box('side')

    def test_by_a_leads_ticket_an_agents_ticket_one_under_it_or_the_branch(self):
        on = 'Fix PR #586 : it conflicts with main. Being worked on: '
        self.assertIn(on + 'lead-7.', self.side(leads=[lead('lead-7', 574)]))
        self.assertIn(on + 'a1.', self.side(agents=[agent('a1', 574)]))
        self.assertIn(on + 'a2 (#577).', self.side(agents=[agent('a2', 577)], open_issues=[open_node(577, 574)]))
        self.assertIn(on + 'a3.', self.side(agents=[agent('a3', None, branch='updater-574')]))
        self.assertNotIn('Say: fix PR', self.side(leads=[lead('lead-7', 574)]))
        self.assertIn(on + 'lead-8.', self.side(leads=[lead('lead-8', None, next='push updater-574, watch it')]))
        self.assertNotIn('Being worked on', self.side(leads=[lead('lead-8', None, next='push updater-574-old')]))

    def test_with_no_one_on_it_it_reads_as_before(self):
        for agents in ([], [agent('a3', 574, 'finished', branch='updater-574')], [agent('a4', 574, 'stopped')]):
            self.assertIn("Fix PR #586 : it conflicts with main, so it can't merge. An agent does it. Say: fix PR #586",
                          self.side(agents=agents))

    def checks(self, *runs, ci='FAILURE', mergeable='MERGEABLE'):
        node = self.pr(mergeable=mergeable)
        node['commits']['nodes'][0]['commit']['statusCheckRollup'] = {'state': ci, 'contexts': {'nodes': [
            {'name': n, 'status': st, 'conclusion': c, 'startedAt': f'2026-12-03T15:0{i}:00Z'} for i, (n, st, c) in enumerate(runs)]}}
        return Board([SPEC], prs=[node]).box('side')

    def test_a_failed_check_running_again_is_said_and_is_not_failed(self):
        for ci in ('FAILURE', 'PENDING'):
            box = self.checks(('A4 test', 'COMPLETED', 'FAILURE'), ('A4 test', 'IN_PROGRESS', None), ci=ci)
            self.assertIn('Fix PR #586 : its checks are running again.', box)
            self.assertNotIn('its checks failed', box)
            self.assertNotIn('Say: fix PR', box)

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
        side = [dict(s.issue_answer(850, 'Tidy the lamp names', 'Say: `start it`'))]
        self.assertIn('Being worked on: a1.', Board([SPEC], side=side, agents=[agent('a1', 850)]).box('side'))
        self.assertNotIn('start it', Board([SPEC], side=side, agents=[agent('a1', 850)]).box('side'))
        self.assertIn('Claimed, waiting.', Board([SPEC], [open_node(850, assignees=['x'])], side=side).box('side'))
        self.assertIn('start it', Board([SPEC], side=side).box('side'))


class OnlyTheOwnerStarts(unittest.TestCase):
    """"Waits on you" shows what only the owner can start, also while a session leads (A1: approved specs sat 4 hours
    while it said "Nothing right now"); the strip keeps to what stops work."""

    STEPS = [s.issue_node(820, 'Which lamps', labels=['wayfinder:grilling']), s.issue_node(574, 'The updater', labels=['spec']),
             s.issue_node(461, 'Packs', labels=['ready-for-agent'])]

    def test_a_grilling_and_a_spec_with_their_words(self):
        b = Board(self.STEPS, [open_node(575, 574)], leads=[lead('lead-7', 999)])
        self.assertEqual(b.box('waits'), 'Waits on you #574 The updater Type in a new session: '
                         '/mattpocock-skills:implement-spec #574 #820 Which lamps Type in a new session: /kf #820 (a grilling)')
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
        self.assertEqual(b.box('waits'), 'Waits on you #582 Proof on the blank machine Type in a new session: /kf #582')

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

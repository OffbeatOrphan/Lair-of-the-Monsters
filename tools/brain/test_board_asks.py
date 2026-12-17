"""Tests for board_asks.py, the status board's row under the main quest (#501, #510): Waits on you and the strip,
Side quests, When you have a minute; and the open PRs read from the tracker's answer.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_asks.py'
"""
import re
import tempfile
import types
import unittest

import board_asks as ba
import board_now
import board_quest_page as bqp
import board_samples as s
import brain_state as kf_state
from test_board_who import Board, agent, open_node
from test_statusboard import text_of


class WaitsOnYou(unittest.TestCase):
    def test_only_what_stops_work_until_the_owner_acts_first_first(self):
        gh = dict(s.FEEDS['GitHub'], owner_fix='type `! gh auth login`', error='the login ran out')
        snap = s.snapshot(now=dict(s.NOW_WAITS, paused='the review of #812'), feeds={'GitHub': gh})
        self.assertEqual([w['what'] for w in ba.waits(snap)], [
            'GitHub cannot be read: the login ran out', 'the review of #812: paused by you: say go to carry on',
            'The lead session waits on you: Building the token bucket', 'Agent review-831 is asking you: Reviewing PR #831 '
            'a second time'])
        strip = text_of(ba.strip_html(snap))
        self.assertEqual(strip, 'Waits on you: GitHub cannot be read: the login ran out. type ! gh auth login (and 3 more below)')

    def test_an_asking_agent_says_what_to_type_to_answer_it(self):
        # #512 review, Spec 6 (#501 story 32: "saying what and what to type")
        asking = [a for a in s.AGENTS if a['status'] == 'asking']
        strip = text_of(ba.strip_html(s.snapshot(now=None, agents=asking, quest=s.NO_MILESTONE)))
        self.assertEqual(strip, 'Waits on you: Agent review-831 is asking you: Reviewing PR #831 a second time. Type '
                                'herdr agent focus review-831 in a terminal to open its pane, and answer it there.')

    def test_nothing_waits_while_the_lead_waits_on_an_agent_and_no_agent_asks(self):
        working = [a for a in s.AGENTS if a['status'] != 'asking']  # working and finished agents wait on nobody
        snap = s.snapshot(agents=working)  # #820 needs you, but the lead is on #812 and waits on its builder
        self.assertEqual(ba.waits(snap), [])

    def test_no_strip_when_nothing_waits(self):
        snap = s.snapshot(agents=[], quest=s.NO_MILESTONE)
        self.assertEqual(ba.waits(snap), [])
        self.assertEqual(ba.strip_html(snap), '')


class LeftForTheOwner(unittest.TestCase):
    """What a closed helper left for the owner, its lead gone (kf-close-panes, #674)."""
    LEFT = {'name': 'fix-812', 'ticket': 812, 'at': s.NOW['at'], 'text': 'The lamp is teal.\n\n- Keep it <teal>, or blue?', 'read': None}

    def test_the_board_reads_it_from_the_notes_until_it_is_read(self):
        with tempfile.TemporaryDirectory() as notes:
            self.assertEqual(board_now.read_left(notes), [])
            kf_state.write(f'{notes}/for-owner', 'fix-812-a', self.LEFT)
            kf_state.write(f'{notes}/for-owner', 'fix-813-b', dict(self.LEFT, name='fix-813', read=s.NOW['at']))
            with open(f'{notes}/for-owner/odd.json', 'w') as f:
                f.write('[half')
            got = board_now.gather(types.SimpleNamespace(notes=notes, kept={}, list_agents=lambda: {'result': {'agents': []}}))
            self.assertEqual(got['left'], [self.LEFT])

    def test_it_is_shown_whole_with_what_to_say_and_stops_no_work(self):
        snap = s.snapshot(now=None, quest=s.NO_MILESTONE, agents=[], left=[self.LEFT])
        html = ba.waits_html(snap)
        self.assertIn('The lamp is teal.\n\n- Keep it &lt;teal&gt;, or blue?', html)
        self.assertEqual(' '.join(text_of(html).split()), 'Waits on you From fix-812 (#812), a helper that has finished The lamp is teal. '
                         '- Keep it <teal>, or blue? Once read, say in any session, with your answer if it asks something: kf-close-panes --read fix-812')
        self.assertEqual(ba.strip_html(snap), '')


class SideQuestsAndChores(unittest.TestCase):
    IDEAS = 'Type /side-quest to see what fits now, or put your own idea after it.'

    def side(self, *quests):
        return text_of(re.search(r'<section id="side".*?</section>', ba.section(s.snapshot(side_quests=list(quests)))).group(0))

    def test_with_none_to_start_the_box_says_how_to_get_one(self):
        free, done = s.SIDE_QUESTS
        self.assertEqual(self.side(), 'Side quests ' + self.IDEAS)
        self.assertEqual(self.side(done), f'Side quests #851 Spell the wick sizes one way {self.IDEAS}')
        self.assertEqual(self.side(free), 'Side quests Available 1 #850 Tidy the lamp test names Type /side-quest 1 in a new session to accept it.')
        self.assertNotIn('#493', self.side(done) + self.side())

    def test_a_done_side_quest_stays_gold_with_nothing_to_say(self):
        html = ba.section(s.snapshot())
        done = re.search(r'<li class="q" data-done>(.*?)</li>', html).group(1)
        self.assertIn('url(#coin)', done)  # the gold coin
        self.assertEqual(text_of(done), '#851 Spell the wick sizes one way')
        self.assertIn('.compact li[data-done]{color:var(--gold)}', ba.CSS)

    def test_a_stuck_pr_has_a_box_of_its_own_only_while_there_is_one(self):  # #711
        html = ba.section(s.snapshot())
        fixes = re.search(r'<section id="fixes" class="box">.*?</section>', html).group(0)
        self.assertEqual(text_of(fixes), 'Fixes not in yet PR #831 Wicks: merge the two lists Stuck: it conflicts with main and its checks failed. '
                                         'No one is on it. An agent does it. Say: fix PR #831')
        self.assertIn('var(--red)', fixes)
        self.assertNotIn('#831', re.search(r'<section id="side".*?</section>', html).group(0))
        self.assertNotIn('id="fixes"', ba.section(s.snapshot(stuck_prs=[])))

    def test_three_framed_cards_with_small_headings_magenta_only_when_something_waits(self):
        quiet = ba.waits_html(s.snapshot(now=None, quest=s.NO_MILESTONE, agents=[])) + ba.section(s.snapshot(stuck_prs=[]))
        self.assertNotIn('<h2', quiet)
        self.assertEqual(re.findall(r'<section id="(\w+)" class="box"><div class="kicker">([^<]+)</div>', quiet),
                         [('waits', 'Waits on you'), ('side', 'Side quests'), ('chores', 'When you have a minute')])
        self.assertIn('<section id="waits" class="box you">', ba.waits_html(s.snapshot()))  # an agent asks
        self.assertIn('.box.you{border-color:var(--you)', ' '.join(ba.CSS.split()))

    def test_each_box_shows_only_its_facts(self):
        snap = s.snapshot(now=None, quest=s.NO_MILESTONE, agents=[])
        row = ba.waits_html(snap) + ba.section(snap)
        waits = text_of(re.search(r'<section id="waits".*?</section>', row).group(0))
        self.assertEqual(waits, 'Waits on you Nothing right now.')
        side = text_of(re.search(r'<section id="side".*?</section>', row).group(0))
        self.assertNotIn('lamp shop', side)
        self.assertNotIn('#832', text_of(row))  # a draft with pending checks is not stuck
        chores = text_of(re.search(r'<section id="chores".*?</section>', row).group(0))
        self.assertEqual(chores, 'When you have a minute Delete the merged branches Say in any session: delete the 37 merged branches (#860) '
                                 'Answer the lamp shop check-in Say in any session: the lamp shop check-in is fine (#861)')
        self.assertIn('No chore right now.', text_of(ba.section(s.snapshot(chores=[]))))


class OffTheRoad(unittest.TestCase):
    """The Side quests box holds only work off the Road (#653): the board's parts run on one tracker answer."""

    MAPS = [*s.MILESTONE_NODES, s.milestone_node(700, 'spec', 'milestone:paused')]

    def box(self, *above, closes=(574,), title='The updater', subs=(), open_issues=(), maps=MAPS):
        pr = s.pr_node(dict(s.PRS[0], number=586, title=title, head='updater', closes=[
            {'number': n, 'title': 'x', 'parent': s.under(*above)} for n in closes]))
        return Board(list(subs), open_issues, prs=[pr], maps=maps).fixes()

    def test_a_broken_pr_of_the_road_or_of_a_paused_milestone_is_left_out_and_one_off_both_is_in(self):
        for above, shown in (((800,), False), ((530, 800), False), ((700,), False), ((530, 531, 700), False),
                             ((183,), True), ((530, 646, 183), True), ((), True)):
            with self.subTest(above):
                self.assertEqual('Say: fix PR #586' in self.box(*above), shown)

    def test_a_broken_pr_left_over_from_a_finished_milestone_waits_for_the_next_sort(self):  # #652
        self.assertNotIn('#586', self.box(530, 700, maps=[*s.MILESTONE_NODES, s.milestone_node(700, 'milestone:finished')]))

    def test_one_ticket_of_several_on_the_road_is_enough(self):
        node = s.pr_node(dict(s.PRS[0], closes=[{'number': 1, 'title': 'x', 'parent': None}, {'number': 2, 'title': 'x', 'parent': s.under(800)}]))
        self.assertNotIn('#831', Board([], prs=[node], maps=self.MAPS).fixes())

    def test_a_step_drawn_on_the_road_that_is_on_no_map(self):
        step = s.issue_node(821, 'Lamp colours', blocked_by=[s.issue_node(574, 'The lamp file')])
        self.assertNotIn('#586', self.box(183, subs=[step]))  # #574 holds #821, so it is drawn on the Road
        self.assertNotIn('#586', self.box(574, 183, closes=[575], subs=[step]))  # a ticket under it

    def test_a_pr_that_closes_nothing_goes_by_the_tickets_its_title_names(self):
        tickets = [open_node(603, 800), open_node(604, 183)]
        self.assertNotIn('#586', self.box(closes=(), title='Node 24 (#603)', open_issues=tickets))
        self.assertIn('#586', self.box(closes=(), title='Node 24 (#604)', open_issues=tickets))

    def test_the_tickets_above_are_asked_for(self):
        self.assertIn('closingIssuesReferences(first:20){nodes{number title parent{number parent{number', ba.graphql('o/r'))
        self.assertIn('blockedBy(first:20){nodes{number title state parent{number parent{number', ba.graphql('o/r'))
        self.assertIn('milestones: issues(labels:["milestone:current","milestone:paused","milestone:finished"]', ba.graphql('o/r').replace(', ', ','))


class SideQuests(unittest.TestCase):
    """Each side quest by what it is (#653): free, waiting on another, saved, in hand, done."""

    def board(self, *side, **more):
        return Board([], side=side, **more)

    def rows(self, board):
        """Each row of the box, in order: (its icon's state, its words)."""
        box = re.search(r'<section id="side".*?</section>', board.page, re.S).group(0)
        icons = {re.sub(r'\s', '', svg): state for state, svg in bqp.ICON.items()}
        return [(icons[re.sub(r'\s', '', re.search(r'<svg.*?</svg>', row, re.S).group(0))], text_of(row))
                for row in re.findall(r'<li class="q[ "].*?</li>', box, re.S)]

    def test_one_that_waits_on_another_says_so_and_comes_after_it(self):
        chain = [s.issue_answer(852, 'Third', '', blocked_by=[(853, 'Second', 'OPEN')]),
                 s.issue_answer(853, 'Second', '', blocked_by=[(854, 'First', 'OPEN'), (840, 'Old', 'CLOSED')]),
                 s.issue_answer(854, 'First', '', blocked_by=[(840, 'Old', 'CLOSED')]), s.issue_answer(855, 'Alone', '')]
        self.assertEqual(self.rows(self.board(*chain)), [
            ('free', '1 #854 First'), ('free', '2 #855 Alone'), ('held', '#853 Second Waits on #854 First.'),
            ('held', '#852 Third Waits on #853 Second.')])

    PICKED = 'Free work.\r\n\r\nIn line: the owner picked it\r\n\r\nMore words.'

    def test_a_picked_one_behind_a_picked_one_is_next_in_line(self):  # #656: "shouldn't it at least have the hourglass"
        second = s.issue_answer(853, 'Second', self.PICKED, blocked_by=[(854, 'First', 'OPEN')])
        third = s.issue_answer(852, 'Third', self.PICKED, blocked_by=[(853, 'Second', 'OPEN')])
        in_line = [('claimed', '#853 Second Next in line, after #854.'), ('claimed', '#852 Third Next in line, after #853.')]
        for first, agents in ((s.issue_answer(854, 'First', self.PICKED), []),  # picked, about to start
                              (s.issue_answer(854, 'First', '', assignees=['x']), [agent('a1', 854)]),  # started: its mark is off
                              (s.issue_answer(854, 'First', '', assignees=['x']), [])):
            self.assertEqual(self.rows(self.board(second, third, first, agents=agents))[1:], in_line)

    def test_one_that_is_only_blocked_keeps_the_skull(self):
        first, free = s.issue_answer(854, 'First', '', assignees=['x']), s.issue_answer(854, 'First', '')
        saved = s.issue_answer(854, 'First', 'Saved: branch side-854, half is left')
        step, loop = (812, 'The token bucket', 'OPEN'), s.issue_answer(854, 'First', self.PICKED, blocked_by=[(853, 'Second', 'OPEN')])
        for before, body, more in ((first, '', ()),  # not picked
                                   (free, self.PICKED, ()), (saved, self.PICKED, ()),  # what it waits on is not picked, or was stopped
                                   (first, self.PICKED, [step]), (loop, self.PICKED, ())):
            row = dict((w[:4], (st, w)) for st, w in self.rows(self.board(
                before, s.issue_answer(853, 'Second', body, blocked_by=[(854, 'First', 'OPEN'), *more]))))['#853']
            self.assertEqual(row, ('held', '#853 Second Waits on #854 First' + ('; #812 The token bucket.' if more else '.')))

    def test_a_picked_one_that_waits_on_nothing_or_is_in_hand_shows_as_any_other(self):
        self.assertEqual(self.rows(self.board(s.issue_answer(853, 'Second', self.PICKED, blocked_by=[(854, 'First', 'CLOSED')]))),
                         [('free', '#853 Second Say: /side-quest #853')])  # its turn: with the session gone, the owner can go on
        node = s.issue_answer(853, 'Second', self.PICKED, assignees=['x'])
        self.assertEqual(self.rows(self.board(node, agents=[agent('a1', 853)])), [('working', '#853 Second Being worked on: a1.')])

    def test_a_saved_one_picked_again_says_where_it_stands_and_its_place(self):
        first = s.issue_answer(854, 'First', '', assignees=['x'])
        node = s.issue_answer(850, 'Names', 'Saved: branch side-850, the tests are left\n\nIn line: the owner picked it', blocked_by=[(854, 'First', 'OPEN')])
        self.assertEqual(self.rows(self.board(first, node))[1:], [
            ('claimed', '#850 Names Saved: branch side-850, the tests are left. Next in line, after #854.')])

    def test_one_that_waits_on_work_not_in_the_box_says_so_too(self):
        node = s.issue_answer(852, 'Wicks', '', blocked_by=[(812, 'The token bucket (spec #800)', 'OPEN'), (813, 'Retry', 'OPEN')])
        self.assertEqual(self.rows(self.board(node)), [('held', '#852 Wicks Waits on #812 The token bucket; #813 Retry.')])

    def test_a_step_of_a_paused_or_finished_milestone_holds_nothing(self):  # #647 review: it may never close
        paused, finished = s.milestone_node(700, 'milestone:paused'), s.milestone_node(600, 'milestone:finished')
        over = s.milestone_node(800, 'milestone:current', 'milestone:finished')
        free, held = ('free', '1 #852 Wicks'), ('held', '#852 Wicks Waits on #812 The token bucket.')
        for above, maps, row in (((700,), [paused, *s.MILESTONE_NODES], free), ((530, 600), [finished, *s.MILESTONE_NODES], free),
                                 ((800,), [over], free), ((530, 800), [paused, *s.MILESTONE_NODES], held), ((646, 183), [paused], held)):
            with self.subTest(above):
                node = s.issue_answer(852, 'Wicks', '', blocked_by=[(812, 'The token bucket', 'OPEN', *above)])
                self.assertEqual(self.rows(self.board(node, maps=maps)), [row])

    def test_of_two_only_the_current_milestones_step_is_waited_on(self):
        node = s.issue_answer(852, 'Wicks', '', blocked_by=[(701, 'Paused', 'OPEN', 700), (812, 'The token bucket', 'OPEN', 800)])
        self.assertEqual(self.rows(self.board(node, maps=OffTheRoad.MAPS)), [('held', '#852 Wicks Waits on #812 The token bucket.')])

    def test_a_paused_ones_ticket_drawn_on_the_road_still_holds(self):
        step = s.issue_node(821, 'Lamp colours', blocked_by=[s.issue_node(574, 'The lamp file')])
        node = s.issue_answer(852, 'Wicks', '', blocked_by=[(574, 'The lamp file', 'OPEN', 700)])
        self.assertEqual(self.rows(Board([step], side=[node], maps=OffTheRoad.MAPS)), [('held', '#852 Wicks Waits on #574 The lamp file.')])

    def lines(self, box):
        """The Accepted quests as the box draws them: the numbers of each path."""
        out, linked = [], False
        for link, number in re.findall(r'<li class="q( linked)?".*?>#(\d+) ', box.split('>Available<')[0]):
            out = [*out[:-1], [*out[-1], int(number)]] if linked else [*out, [int(number)]]
            linked = bool(link)
        return out

    def test_accepted_is_drawn_as_paths_the_worked_on_ones_first(self):  # #656
        in_order = [s.issue_answer(852, 'Third', self.PICKED, blocked_by=[(853, 'Second', 'OPEN')]),
                    s.issue_answer(853, 'Second', self.PICKED, blocked_by=[(854, 'First', 'OPEN')]), s.issue_answer(854, 'First', '', assignees=['x'])]
        saved, claimed = s.issue_answer(845, 'Saved', 'Saved: branch side-845, half is left'), s.issue_answer(846, 'Claimed', '', assignees=['x'])
        beside = s.issue_answer(860, 'Beside', '', assignees=['x'])
        b = self.board(saved, claimed, *in_order, beside, s.issue_answer(861, 'Free', ''), agents=[agent('a1', 854), agent('a2', 860)])
        side = re.search(r'<section id="side".*?</section>', b.page, re.S).group(0)
        self.assertEqual(self.lines(side), [[854, 853, 852], [860], [845], [846]])
        self.assertIn('1 #861 Free', text_of(side.split('>Available<')[1]))

    def test_side_by_side_ones_have_no_line_between_them(self):  # the owner's own: #643, then #640, then #624 and #451
        def after(n, *by):
            return s.issue_answer(n, 'x', self.PICKED, blocked_by=[(b, 'x', 'OPEN') for b in by])
        b = self.board(after(451, 640), after(624, 640), after(640, 643), s.issue_answer(643, 'x', '', assignees=['x']), agents=[agent('a1', 643)])
        self.assertEqual(self.lines(b.page[b.page.index('id="side"'):]), [[643, 640, 451], [624]])
        self.assertIn('#624 x Next in line, after #640.', b.box('side'))
        two = [s.issue_answer(n, 'x', '', assignees=['x']) for n in (852, 853)]
        b = self.board(*two, after(854, 852, 853), agents=[agent('a1', 852), agent('a2', 853)])
        self.assertEqual(self.lines(b.page[b.page.index('id="side"'):]), [[852], [853, 854]])

    def test_one_started_before_its_turn_says_what_it_comes_after(self):
        first, second = (s.issue_answer(n, 'x', '', assignees=['x'], blocked_by=by) for n, by in ((852, ()), (853, [(852, 'x', 'OPEN')])))
        third = s.issue_answer(854, 'x', '', assignees=['x'], blocked_by=[(852, 'x', 'OPEN')])
        self.assertIn('#854 x Being worked on: a3. After #852.', self.board(
            first, second, third, agents=[agent(f'a{i}', 851 + i) for i in (1, 2, 3)]).box('side'))

    def test_a_claimed_one_that_waits_is_accepted_too(self):  # taken with --anyway, its session gone
        node = s.issue_answer(852, 'Wicks', '', assignees=['x'], blocked_by=[(812, 'The token bucket', 'OPEN')])
        self.assertEqual(self.board(node).box('side').split(' Type ')[0], 'Side quests Accepted #852 Wicks Waits on #812 The token bucket.')

    def test_one_whose_turn_has_come_is_still_accepted_and_one_only_blocked_is_not(self):
        turn, held = s.issue_answer(853, 'Second', self.PICKED), s.issue_answer(852, 'Third', self.PICKED, blocked_by=[(812, 'The token bucket', 'OPEN')])
        box = self.board(turn, held).box('side')
        self.assertEqual(box, 'Side quests Accepted #853 Second Say: /side-quest #853 Available #852 Third Waits on #812 The token bucket.')

    def test_the_words_to_type_name_numbers_that_are_there(self):
        for n, words in ((1, '/side-quest 1 in a new session to accept it.'), (2, '/side-quest 1 2 in a new session to accept some.'),
                         (4, '/side-quest 1 3 in a new session to accept some.')):
            self.assertIn('Type ' + words, self.board(*(s.issue_answer(850 + i, 'x', '') for i in range(n))).box('side'))

    def test_every_quest_is_in_the_box_once_and_an_empty_heading_is_not_drawn(self):
        box = re.search(r'<section id="side".*?</section>', ba.section(s.snapshot(side_quests=s.ALL_SIDE_QUESTS))).group(0)
        self.assertEqual(self.lines(box), [[852, 853], [854], [855]])
        for q in s.ALL_SIDE_QUESTS:
            self.assertEqual(box.count(f'href="{q["url"]}"'), 1)
        done = text_of(ba.section(s.snapshot(side_quests=[s.SIDE_QUESTS[1]])))
        self.assertNotRegex(done, 'Accepted|Available')

    SAVED = 'Tidy the names.\r\n\r\nSaved: branch side-850, the `tests` are left.\r\n\r\nMore words.'

    def test_a_saved_one_says_where_it_stands_and_the_words_that_pick_it_up(self):
        saved = '#850 Names Saved: branch side-850, the tests are left. Pick it up: /side-quest #850'
        node = s.issue_answer(850, 'Names', self.SAVED)
        self.assertEqual(self.rows(self.board(node)), [('free', saved)])
        # the session that saved it is still open, idle or its now-file still on it: the claim is given up, so it is saved
        self.assertEqual(self.rows(self.board(node, agents=[agent('a1', 850)], leads=[dict(s.NOW, ticket=850)])), [('free', saved)])

    def test_a_saved_one_that_waits_says_the_words_for_after(self):
        node = s.issue_answer(850, 'Names', self.SAVED, blocked_by=[(812, 'The token bucket', 'OPEN')])
        self.assertEqual(self.rows(self.board(node)), [('held', '#850 Names Saved: branch side-850, the tests are left. Waits on '
                                                        '#812 The token bucket. Then pick it up: /side-quest #850')])

    def test_picked_up_again_it_is_in_hand_though_its_text_still_says_saved(self):
        node = s.issue_answer(850, 'Names', self.SAVED, assignees=['x'])
        self.assertEqual(self.rows(self.board(node, agents=[agent('a1', 850)])), [('working', '#850 Names Being worked on: a1.')])

    def test_a_claimed_one_with_no_session_on_it_is_never_stuck(self):
        node = s.issue_answer(850, 'Names', '', assignees=['x'])
        free = '#850 Names Claimed, but no session is on it now. Say: /side-quest #850'
        for agents in ([], [agent('a1', 850, 'stopped')], [agent('a1', 850, 'finished')]):
            self.assertEqual(self.rows(self.board(node, agents=agents)), [('claimed', free)])
        self.assertEqual(self.rows(self.board(node, agents=[agent('a1', 850, 'idle')])),
                         [('claimed', '#850 Names Claimed, waiting. Say go in the a1 session, or type /side-quest #850 in a new one.')])

    def test_done_ones_stay_gold_until_the_next_milestone_is_set(self):
        def closed(n, at, **more):
            return s.issue_answer(n, f'Done {n}', '', 'CLOSED', closed_at=at, **more)
        done = [closed(851, '2026-12-02T10:00:00Z', reason='COMPLETED'), closed(852, '2026-11-30T10:00:00Z', reason='COMPLETED'),
                closed(853, '2026-12-02T11:00:00Z', reason='NOT_PLANNED'), closed(854, '2026-12-02T11:00:00Z', reason='DUPLICATE')]
        current = s.milestone_node(800, 'milestone:current', set_at=['2026-11-20T09:00:00Z', '2026-12-01T09:00:00Z'])
        paused = s.milestone_node(700, 'milestone:paused', set_at=['2026-11-28T09:00:00Z'])
        for maps in ([paused, current], [paused, dict(current, labels={'nodes': [{'name': 'milestone:finished'}]})]):
            self.assertEqual(self.rows(self.board(done=done, maps=maps)), [('done', '#851 Done 851')])  # dropped is not done
        later = s.milestone_node(801, 'milestone:current', set_at=['2026-12-03T09:00:00Z'])
        self.assertEqual(self.rows(self.board(done=done, maps=[paused, current, later])), [])

    def test_open_and_done_ones_are_read_apart_so_done_never_push_open_out(self):
        q = ba.graphql('o/r')
        self.assertIn('sideQuests: issues(labels:["side-quest"],states:OPEN,first:100,orderBy:{field:CREATED_AT,direction:ASC})', q)
        self.assertIn('doneSideQuests: issues(labels:["side-quest"],states:CLOSED,first:100,', q)
        self.assertIn('timelineItems(itemTypes:[LABELED_EVENT],last:20)', q)
        node = [s.issue_answer(n, 'x', '', 'CLOSED', closed_at='2026-12-02T10:00:00Z') for n in range(900, 1000)]
        rows = self.rows(self.board(s.issue_answer(850, 'Open', ''), done=node))
        self.assertEqual((rows[0], len(rows)), (('free', '1 #850 Open'), 101))

    def test_a_loop_of_links_hides_none(self):
        loop = [s.issue_answer(852, 'A', '', blocked_by=[(853, 'B', 'OPEN')]), s.issue_answer(853, 'B', '', blocked_by=[(852, 'A', 'OPEN')])]
        self.assertEqual([w for _, w in self.rows(self.board(*loop))], ['#852 A Waits on #853 B.', '#853 B Waits on #852 A.'])

    def test_one_on_the_road_or_on_a_paused_milestone_is_no_side_quest(self):
        maps = OffTheRoad.MAPS
        nodes = [s.issue_answer(852, 'Road', '', above=[800]), s.issue_answer(853, 'Paused', '', above=[530, 700]), s.issue_answer(854, 'Off', '', above=[646, 183])]
        self.assertEqual([w for _, w in self.rows(self.board(*nodes, maps=maps))], ['1 #854 Off'])


class Tracker(unittest.TestCase):
    def test_chores_with_the_last_say_line_of_their_body(self):
        self.assertEqual(ba.read_chores(s.GRAPHQL['data']['asks']), s.CHORES)

    def test_a_chores_words_name_its_number_once(self):
        # #651: two wrong deletions came of words that named no ticket
        for said, words in (('delete the lamp', 'delete the lamp (#862)'), ('do chore #862', 'do chore #862'),
                            ('delete what #8620 made', 'delete what #8620 made (#862)')):
            node = s.issue_answer(862, 'Look at the lamp', f'Say: `{said}`')
            self.assertEqual(ba.read_chores({'chores': {'nodes': [node]}})[0]['say'], words)

    def test_a_chore_with_no_say_line_shows_no_words(self):
        node = s.issue_answer(862, 'Look at the lamp', 'No words here.')
        self.assertEqual(ba.read_chores({'chores': {'nodes': [node]}})[0]['say'], '')

    def test_side_quests_open_issues_then_done_ones_and_stuck_prs_apart(self):
        self.assertEqual(ba.read_side_quests(s.GRAPHQL['data']['asks']), s.SIDE_QUESTS)
        self.assertEqual(ba.read_stuck_prs(s.GRAPHQL['data']['asks'], s.PRS), s.STUCK_PRS)

    def test_a_pr_is_stuck_when_it_conflicts_or_its_checks_failed(self):
        ok = dict(s.PRS[0], mergeable='MERGEABLE', ci='SUCCESS')
        prs = [ok, dict(ok, number=1, ci='FAILURE'), dict(ok, number=2, ci='ERROR', base='lamps'),
               dict(ok, number=3, mergeable='CONFLICTING', base='lamps'), dict(ok, number=4, mergeable='CONFLICTING', ci='FAILURE'),
               dict(ok, number=5, mergeable='UNKNOWN', ci='PENDING'), dict(ok, number=6, ci=None)]
        got = ba.read_stuck_prs(s.GRAPHQL['data']['asks'], prs)
        self.assertEqual([(p['number'], p['words'].removeprefix('Stuck: ').removesuffix('. No one is on it.'), p['say']) for p in got], [
            (1, 'its checks failed', 'fix PR #1'), (2, 'its checks failed', 'fix PR #2'),
            (3, 'it conflicts with lamps', 'fix PR #3'), (4, 'it conflicts with main and its checks failed', 'fix PR #4')])

    def test_the_open_prs_from_the_answer(self):
        prs = ba.read_prs(s.GRAPHQL['data']['asks'])
        self.assertEqual(prs, s.PRS)
        self.assertEqual(ba.graphql('o/r').split('{')[0], 'asks: repository(owner:"o",name:"r")')


if __name__ == '__main__':
    unittest.main()

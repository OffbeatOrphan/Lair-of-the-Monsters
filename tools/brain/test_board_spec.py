"""Tests for a spec's step on the status board opening into its tickets' own paths (#656): read by board_quest.py, drawn by
board_quest_page.py, through the gatherer's parts and the page.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_spec.py'
"""
import json
import re
import unittest

import board_quest as bq
import board_quest_page as bqp
import board_samples as s
import board_snapshot as bs
import statusboard as sb
from test_board_who import Board, agent, lead, open_node
from test_statusboard import text_of

MERGED = [('merged into `wicks-830` at ad91a7e9', 'OWNER')]


def blocker(number, state='OPEN'):
    return {'number': number, 'title': f'Ticket {number}', 'url': s.url(number), 'state': state, 'closedAt': None, 'body': ''}


class Spec(unittest.TestCase):
    """Spec #830 on the Road: #832 to #834 in order, #835 alone."""
    TICKETS = [s.ticket_node(832, 'Cut', blocked_by=[blocker(647, 'CLOSED')], comments=MERGED),
               s.ticket_node(833, 'Dip', blocked_by=[blocker(832)]), s.ticket_node(834, 'Pack', blocked_by=[blocker(833)]),
               s.ticket_node(835, 'Name')]

    def board(self, tickets=None, blocked_by=(), answer=None, others=(), **more):
        self.asked = []
        tickets = self.TICKETS if tickets is None else tickets

        def run_gh(args):
            self.asked.append(args[-1])
            if answer:
                return answer()
            return json.dumps({'data': {'i830': {'issue': {'subIssues': {'nodes': tickets}}}}})
        step = dict(s.issue_node(830, 'Spec: the wicks', labels=['spec'], blocked_by=blocked_by), subIssuesSummary={'total': len(tickets)})
        flat = [open_node(830, 800, ['spec'])] + [open_node(t['number'], 830, ['ready-for-agent']) for t in tickets if t['state'] == 'OPEN']
        return Board([step, *others], flat, run_gh=run_gh, **more)

    def states(self, board):
        return {st['number']: st['state'] for p in board.step(830)['tickets']['paths'] for st in bs.steps(p['items'])}

    def fold(self, board):
        return re.search(r'<details class="mini".*?</details>', board.page, re.S).group(0)


class Read(Spec):
    def test_its_tickets_are_paths_of_their_own_from_their_links(self):
        b = self.board()
        got = b.step(830)['tickets']
        self.assertEqual([(p['n'], [st['number'] for st in bs.steps(p['items'])]) for p in got['paths']], [('a', [832, 833, 834]), ('b', [835])])
        self.assertEqual(self.states(b), {832: bs.DONE, 833: bs.FREE, 834: bs.HELD, 835: bs.FREE})  # #647, closed and outside, is left out
        self.assertEqual((got['built'], got['of']), (1, 4))

    def test_one_call_for_all_specs_once_a_tracker_read(self):
        b = self.board()
        bq.gather(b.ctx)
        self.assertEqual(len(self.asked), 1)
        b.ctx.read_at = 121.0
        bq.gather(b.ctx)
        self.assertEqual(len(self.asked), 2)
        self.assertIn('subIssuesSummary{total}', bq.graphql('o/r'))

    def test_a_spec_that_cannot_be_read_shows_as_before(self):
        def down():
            raise sb.GhError('HTTP 502')
        for answer in (down, lambda: 'not JSON', lambda: json.dumps({'data': {'i830': None}}), lambda: json.dumps({'data': None})):
            b = self.board(answer=answer)
            self.assertNotIn('<details', b.page)
            self.assertIn('#830 Spec: the wicks', text_of(b.page))

    def test_built_is_the_owners_comment_of_its_merge_or_closed(self):
        for said, who, built in (('Merged into `wicks-830` at ad91a7e (check green)', 'OWNER', True), (MERGED[0][0], 'NONE', False),
                                 ('Not yet merged into `wicks-830` at ad91a7e9', 'OWNER', False), ('merged into `wicks-830`', 'OWNER', False)):
            got = self.states(self.board([s.ticket_node(832, 'Cut', comments=[(said, who)])]))
            self.assertEqual(got[832] == bs.DONE, built, said)
        self.assertEqual(self.states(self.board([s.ticket_node(832, 'Cut', 'CLOSED', reason='COMPLETED'), self.TICKETS[3]]))[832], bs.DONE)

    def test_a_dropped_ticket_is_no_part_of_it(self):
        got = self.board([s.ticket_node(832, 'Cut', 'CLOSED', reason='NOT_PLANNED'), self.TICKETS[3]]).step(830)['tickets']
        self.assertEqual((got['built'], got['of'], len(got['paths'])), (0, 1, 1))

    def test_an_agent_at_work_on_a_built_ticket_wins(self):  # #674's second part
        b = self.board(agents=[agent('b830-832b', 832)])
        self.assertEqual((self.states(b)[832], self.states(b)[833], b.step(830)['tickets']['built']), (bs.WORKING, bs.HELD, 0))
        self.assertEqual(self.states(self.board(agents=[agent('b830-832b', 832, 'finished')]))[832], bs.DONE)

    def test_an_open_ticket_outside_the_spec_is_drawn_and_not_counted(self):
        b = self.board([s.ticket_node(835, 'Name', blocked_by=[blocker(870)])])
        self.assertEqual(self.states(b), {870: bs.FREE, 835: bs.HELD})
        self.assertEqual(b.step(830)['tickets']['of'], 1)

    def test_one_that_is_on_the_road_already_is_named_with_its_path_not_drawn_twice(self):
        b = self.board([s.ticket_node(835, 'Name', blocked_by=[blocker(821)])], others=[s.issue_node(821, 'Lamp colours')])
        self.assertEqual(self.states(b), {835: bs.HELD})
        self.assertIn('Also waits on #821 (Path 1).', text_of(self.fold(b)))

    def test_tickets_of_a_spec_that_waits_are_held_too(self):
        b = self.board(blocked_by=[s.issue_node(821, 'Lamp colours')])
        self.assertEqual(self.states(b), {832: bs.DONE, 833: bs.HELD, 834: bs.HELD, 835: bs.HELD})

    def test_a_ticket_never_takes_the_objectives_needs_you(self):
        b = self.board([dict(self.TICKETS[3], labels={'nodes': [{'name': 'ready-for-human'}]})])
        self.assertEqual(self.states(b)[835], bs.FREE)

    def test_left_over_from_a_finished_milestone_none_is_offered(self):
        b = self.board(labels={'nodes': [{'name': 'milestone:current'}, {'name': 'milestone:finished'}]})
        self.assertNotIn('An agent does it', text_of(self.fold(b)))


class Drawn(Spec):
    def test_open_while_someone_is_on_the_spec_or_a_ticket_else_folded(self):
        for more, is_open in (({}, False), ({'leads': [lead('lead-8', 830)]}, True), ({'agents': [agent('a1', 835)]}, True)):
            self.assertEqual(self.fold(self.board(**more)).startswith('<details class="mini" data-fold="830" open>'), is_open)

    def test_the_count_the_paths_and_each_tickets_words_and_icon(self):
        html = bqp.section(s.snapshot(quest=s.SPEC_QUEST))
        fold = re.search(r'<details class="mini".*?</details>', html, re.S).group(0)
        words = text_of(re.sub(r'<div class="tip".*?</div></div>', '', fold))
        self.assertTrue(words.startswith('2 of 4 built Hide the tickets Show the tickets Path 3a #832 Cut the wicks #834 Dip the wicks'), words)
        self.assertIn('Barrier · lifts when #834 Dip the wicks is done #835 Pack the wicks Then: an agent does it.', words)
        self.assertNotIn('Barrier lifted', words)  # picture A: the gold line says it
        self.assertIn(bqp.ICON[bs.WORKING], fold)
        self.assertIn('Waits on: #834 Dip the wicks.', text_of(fold))

    def test_a_built_ticket_says_where_it_goes(self):
        self.assertIn('Built: it goes into KaijuFlow with the rest of #830.', text_of(self.fold(self.board())))
        shut = self.board([s.ticket_node(832, 'Cut', 'CLOSED'), self.TICKETS[3]])
        self.assertNotIn('with the rest of', text_of(self.fold(shut)))


if __name__ == '__main__':
    unittest.main()

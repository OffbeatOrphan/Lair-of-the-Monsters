"""Tests for a spec's step on the status board opening into its tickets, in steps (#656, #767): read by board_quest.py, drawn by
board_quest_page.py, through the gatherer's parts and the page.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_spec.py'
"""
import json
import re
import subprocess
import tempfile
import unittest

import board_quest as bq
import board_quest_page as bqp
import board_samples as s
import board_snapshot as bs
import statusboard as sb
from test_board_quest_page import step_words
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
        return {st['number']: st['state'] for g in board.step(830)['tickets']['steps'] for st in g['items']}

    def drawn(self, board):
        """The steps as the page draws them: [(its heading, its tickets' numbers)]."""
        return [(text_of(head), [int(n) for n in re.findall(r'<li class="step[^>]*data-number="(\d+)"', rows)]) for head, rows in
                re.findall(r'<div class="tn">(.*?)</div><ul class="tpath">(.*?)</ul>', self.fold(board), re.S)]

    def fold(self, board):
        return re.search(r'<details class="mini".*?</details>', board.page, re.S).group(0)


class Read(Spec):
    def test_its_tickets_are_in_steps_from_their_links(self):
        b = self.board()
        self.assertEqual(self.drawn(b), [('Step 1 at the same time', [832, 835]), ('Step 2', [833]), ('Step 3', [834])])
        self.assertEqual(self.states(b), {832: bs.DONE, 833: bs.FREE, 834: bs.HELD, 835: bs.FREE})  # #647, closed and outside, is left out
        self.assertEqual((b.step(830)['tickets']['built'], b.step(830)['tickets']['of']), (1, 4))

    def test_a_step_is_one_more_than_the_highest_it_waits_on_and_each_ticket_says_what_it_waits_on(self):  # #767
        links = {841: [], 842: [841], 843: [], 844: [842, 843], 845: [843]}
        b = self.board([s.ticket_node(n, f'Part {n}', blocked_by=[blocker(x) for x in by]) for n, by in links.items()])
        self.assertEqual(self.drawn(b), [('Step 1 at the same time', [841, 843]), ('Step 2 at the same time', [842, 845]), ('Step 3', [844])])
        self.assertEqual(re.findall(r'After [^<]*', self.fold(b)), ['After #841.', 'After #843.', 'After #842, #843.'])
        self.assertNotRegex(self.fold(b), r'\blinked\b|Path 1')

    def test_steps_keep_their_numbers_as_tickets_close_or_are_dropped(self):
        for reason, first in (('COMPLETED', [('Step 1', [841])]), ('NOT_PLANNED', [])):
            b = self.board([s.ticket_node(841, 'One', 'CLOSED', reason=reason), s.ticket_node(842, 'Two', blocked_by=[blocker(841, 'CLOSED')])])
            self.assertEqual(self.drawn(b), [*first, ('Step 2', [842])])

    def test_many_links_do_not_hang_the_board(self):
        b = self.board([s.ticket_node(n, 'Part', blocked_by=[blocker(x) for x in range(900, n)]) for n in range(900, 940)])
        self.assertEqual(self.drawn(b)[-1], ('Step 40', [939]))

    def test_a_loop_of_links_does_not_hang_the_board(self):
        b = self.board([s.ticket_node(841, 'One', blocked_by=[blocker(842)]), s.ticket_node(842, 'Two', blocked_by=[blocker(841)])])
        self.assertEqual(sorted(n for _, ns in self.drawn(b) for n in ns), [841, 842])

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
                                 ('Not yet merged into `wicks-830` at ad91a7e9', 'OWNER', False), ('The second part merged into `wicks-830` at ad91a7e9', 'OWNER', True), ('merged into `wicks-830`', 'OWNER', False)):
            got = self.states(self.board([s.ticket_node(832, 'Cut', comments=[(said, who)])]))
            self.assertEqual(got[832] == bs.DONE, built, said)
        for comment, built in (((MERGED[0][0], 'COLLABORATOR', 'offbeatorphan-bot'), True),
                               ((MERGED[0][0], 'COLLABORATOR', 'OffbeatOrphan-Bot'), True),
                               ((MERGED[0][0], 'NONE', 'offbeatorphan-bot', 'Bot'), False),
                               ((MERGED[0][0], 'COLLABORATOR', 'offbeatorphan-bot', 'Bot'), False),
                               ((MERGED[0][0], 'COLLABORATOR', 'offbeatorphan-bot', 'Mannequin'), False),
                               ((MERGED[0][0], 'NONE', 'offbeatorphan-bot', 'User'), False),
                               ((MERGED[0][0], 'COLLABORATOR', None), False),
                               ((MERGED[0][0], 'COLLABORATOR', 'stranger'), False),
                               ((MERGED[0][0], 'NONE', 'stranger'), False)):
            got = self.states(self.board([s.ticket_node(832, 'Cut', comments=[comment])]))
            self.assertEqual(got[832] == bs.DONE, built, comment)
        self.assertTrue(any('author{__typename login}' in q for q in self.asked), self.asked)
        self.assertEqual(self.states(self.board([s.ticket_node(832, 'Cut', 'CLOSED', reason='COMPLETED'), self.TICKETS[3]]))[832], bs.DONE)

    def test_a_dropped_ticket_is_no_part_of_it(self):
        got = self.board([s.ticket_node(832, 'Cut', 'CLOSED', reason='NOT_PLANNED'), self.TICKETS[3]]).step(830)['tickets']
        self.assertEqual((got['built'], got['of'], len(got['steps'])), (0, 1, 1))

    def test_an_agent_at_work_on_a_built_ticket_wins(self):  # #674's second part
        b = self.board(agents=[agent('b830-832b', 832)])
        self.assertEqual((self.states(b)[832], self.states(b)[833], b.step(830)['tickets']['built']), (bs.WORKING, bs.HELD, 0))
        self.assertEqual(self.states(self.board(agents=[agent('rev-832', 832, 'finished')]))[832], bs.DONE)  # a reviewer: no commit

    def test_a_second_part_left_unfinished_or_not_merged_is_not_built(self):  # not sure means not built
        for status in ('stopped', 'quiet', 'idle', 'missing'):
            b = self.board(agents=[agent('b830-832b', 832, status)])
            self.assertEqual((self.states(b)[832], b.step(830)['tickets']['built']), (bs.CLAIMED, 0), status)
        second = dict(agent('b830-832b', 832, 'finished'), commit='be5b90f7')
        for landed, state in ((True, bs.DONE), (False, bs.FREE)):
            asked = []
            b = self.board(agents=[second], landed=lambda *a: asked.append(a) or landed)
            self.assertEqual((self.states(b)[832], asked[0]), (state, ('be5b90f7', 'wicks-830')))

    def test_landed_asks_git_and_what_git_does_not_know_is_not_in(self):
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=repo, check=True, capture_output=True,
                                      text=True).stdout.strip()
            git('init', '-q')
            git('commit', '-q', '--allow-empty', '-m', 'in')
            git('update-ref', 'refs/remotes/origin/wicks-830', 'HEAD')
            first = git('rev-parse', 'HEAD')
            git('commit', '-q', '--allow-empty', '-m', 'not in')
            self.assertEqual([bq.landed(c, b, repo) for c, b in ((first, 'wicks-830'), (git('rev-parse', 'HEAD'), 'wicks-830'), ('be5b90f7', 'wicks-830'),
                                                                (first, 'gone'))], [True, False, False, False])

    def test_an_open_ticket_outside_the_spec_is_named_not_drawn(self):  # drawn, its closing would move the steps' numbers (#767)
        b = self.board([s.ticket_node(835, 'Name', blocked_by=[blocker(870)])])
        self.assertEqual((self.states(b), self.drawn(b)), ({835: bs.HELD}, [('Step 1', [835])]))
        self.assertIn('Also waits on #870.', text_of(self.fold(b)))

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


class BeingBuilt(Spec):
    """A session builds the spec (#767): what it has not started yet starts by itself."""

    def build(self, tickets=None, labels=None, assigned=(), blocked_by=(), **more):
        tickets = tickets or self.TICKETS
        flat = [open_node(830, 800, ['spec'])] + [
            open_node(t['number'], 830, (labels or {}).get(t['number'], ['ready-for-agent']), ['me'] if t['number'] in assigned else ()) for t in tickets]
        step = dict(s.issue_node(830, 'Spec: the wicks', labels=['spec'], blocked_by=blocked_by), subIssuesSummary={'total': len(tickets)})
        return Board([step], flat, run_gh=lambda args: json.dumps({'data': {'i830': {'issue': {'subIssues': {'nodes': tickets}}}}}),
                     **{'leads': [lead('lead-8', 830)], **more})

    def test_a_ticket_not_started_starts_by_itself_free_or_held(self):
        for more in ({}, {'leads': [], 'agents': [agent('b830-840', 840)]}):
            b = self.build([*self.TICKETS, s.ticket_node(840, 'Wax')], **more)
            self.assertEqual(step_words(b.page, 835), '#835 Name starts by itself')
            self.assertEqual(step_words(b.page, 834), '#834 Pack starts by itself After #833.')
            self.assertNotIn('free to start', text_of(self.fold(b)))
            self.assertNotIn('work on #', text_of(self.fold(b)))

    def test_with_no_session_on_the_spec_it_is_free_to_start(self):
        self.assertEqual(step_words(self.build(leads=[]).page, 835), '#835 Name free to start ▸ An agent does it.')

    def test_one_with_no_label_starts_by_itself_too(self):
        self.assertNotIn('work on #', text_of(self.fold(self.build(labels={835: [], 834: []}))))

    def test_one_that_needs_the_owner_says_what_to_type_only_at_its_turn(self):
        b = self.build(labels={834: ['ready-for-human'], 835: ['ready-for-human']})
        self.assertEqual(step_words(b.page, 834), '#834 Pack needs you when its turn comes After #833.')
        self.assertNotIn('work on #834', text_of(self.fold(b)))
        self.assertEqual(step_words(b.page, 835), '#835 Name free to start ▸ Type in a new session: work on #835')

    def test_a_claimed_one_is_the_sessions_to_carry_on(self):
        b = self.build(assigned=(834, 835))
        self.assertIn('▸ The session on #830 carries on with it.', step_words(b.page, 835))
        self.assertIn('▸ Waits on #833 Ticket 833.', step_words(b.page, 834))
        for status in ('idle', 'stopped'):  # left before its turn
            b = self.build(assigned=(834,), agents=[agent('b830-834', 834, status)])
            self.assertNotIn('work on #', text_of(self.fold(b)), status)
        for status in ('idle', 'stopped'):  # left at its turn: the session on the spec sees to it
            b = self.build(assigned=(835,), agents=[agent('b830-835', 835, status)])
            self.assertIn('The session on #830 carries on with it.', step_words(b.page, 835))
            self.assertNotIn('work on #', text_of(self.fold(b)), status)

    def test_one_that_needs_the_owner_waits_with_its_spec(self):
        b = self.build(labels={835: ['ready-for-human']}, leads=[], agents=[agent('b830-833', 833)], blocked_by=[s.issue_node(821, 'Lamp colours')])
        self.assertEqual(step_words(b.page, 835), '#835 Name needs you when its turn comes Also waits on #821 (Path 1).')
        self.assertNotIn('work on #', text_of(self.fold(b)))


class Drawn(Spec):
    def test_open_while_someone_is_on_the_spec_or_a_ticket_else_folded(self):
        for more, is_open in (({}, False), ({'leads': [lead('lead-8', 830)]}, True), ({'agents': [agent('a1', 835)]}, True)):
            self.assertEqual(self.fold(self.board(**more)).startswith('<details class="mini" data-fold="830" open>'), is_open)

    def test_the_count_the_steps_and_each_tickets_words_and_icon(self):
        html = bqp.section(s.snapshot(quest=s.SPEC_QUEST))
        fold = re.search(r'<details class="mini".*?</details>', html, re.S).group(0)
        words = text_of(re.sub(r'<div class="tip".*?</div></div>', '', fold))
        self.assertTrue(words.startswith('2 of 5 built Hide the tickets Show the tickets Step 1 at the same time #832 Cut the wicks #833 Name the wicks Step 2 #834 Dip the wicks'), words)
        self.assertIn('#835 Pack the wicks starts by itself After #834. #836 Weigh the wicks starts by itself After #834.', words)
        self.assertNotIn('Barrier', words)  # the icon and "After" say it
        self.assertIn(bqp.ICON[bs.WORKING], fold)
        self.assertIn('Waits on: #834 Dip the wicks.', text_of(fold))

    def test_a_built_ticket_says_where_it_goes(self):
        self.assertIn('Built: it goes into Codename: Kaiju with the rest of #830.', text_of(self.fold(self.board())))
        shut = self.board([s.ticket_node(832, 'Cut', 'CLOSED'), self.TICKETS[3]])
        self.assertNotIn('with the rest of', text_of(self.fold(shut)))


if __name__ == '__main__':
    unittest.main()

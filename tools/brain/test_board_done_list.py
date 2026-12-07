"""Tests for the Done list on the status board (#652): read from the map's text, drawn under the Milestone's name, the owner's
question once it is all met, and a finished Milestone in gold.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_done_list.py'
"""
import re
import unittest

import board_samples as s
from test_board_quest_page import step_words
from test_board_who import Board
from test_statusboard import text_of


def met(line):
    return f'- [x] {line}\n  Proof: the check of 2 December\n'


class DoneList(unittest.TestCase):
    """#652: the Done list under the Milestone's name, from the map's text to the page; with every line met the owner is asked
    by name, and only a map marked finished is drawn as finished."""

    STEPS = [s.issue_node(801, 'A cache', 'CLOSED', closed_at='2026-12-01T15:00:00Z'),
             s.issue_node(802, 'A lamp', 'CLOSED', closed_at='2026-12-01T16:00:00Z')]
    LEFT = s.issue_node(803, 'A wick', labels=['ready-for-human'], body='Wicks are trimmed.')
    FINISHED = {'labels': {'nodes': [{'name': 'milestone:current'}, {'name': 'milestone:finished'}]}}

    def board(self, done, steps=STEPS, day='', **more):
        return Board(steps, body=day + '## Destination\n\nLit.\n\n## Done list\n\n' + done, **more)

    def top(self, b):
        """The row of boxes: its words, and the objective box's HTML."""
        row = re.search(r'<div class="duo">(.*?)</div><!--duo-->', b.page, re.S).group(1)
        return text_of(row).replace(' ,', ','), row.split('<!--objective-->')[0]

    def test_with_no_list_nothing_is_drawn(self):
        self.assertNotIn('class="dl"', Board(self.STEPS).page)
        self.assertNotIn('Done when', text_of(Board(self.STEPS).page))

    def test_no_step_open_and_no_list_says_what_to_type(self):
        self.assertIn('Current objective No step is open, and no Done list says when it is finished. What to do: Type /milestone to write one.',
                      self.top(Board(self.STEPS))[0])

    def test_partly_met_is_a_gold_coin_or_an_empty_ring_a_line_under_the_name(self):
        b = self.board(met('A film never plays as its sample') + '- [x] Ticked by hand\n- [ ] It lists\n')
        dl = re.search(r'<div class="dl">(.*?)</div><!--dl-->', b.page, re.S).group(1)
        self.assertEqual(text_of(dl), 'Done when (1 of 3) A film never plays as its sample Ticked by hand It lists')
        lines = re.findall(r'<li( class="y")?>(.*?)</li>', dl, re.S)
        self.assertEqual([(bool(y), 'url(#coin)' in li, 'class="ring"' in li) for y, li in lines],
                         [(True, True, False), (False, False, True), (False, False, True)])
        self.assertLess(b.page.index('<div class="qname">'), b.page.index('<div class="dl">'))
        self.assertLess(b.page.index('<div class="dl">'), b.page.index('<div class="duo">'))
        self.assertNotIn('finished?', text_of(b.page))

    def test_no_step_open_and_a_line_not_met_says_what_is_missing(self):
        words, _ = self.top(self.board(met('It plays') + '- [ ] It lists\n'))
        self.assertIn('Current objective No step is open. Not met yet: It lists. What to do: Type /milestone to plan what is missing.', words)

    def test_all_met_asks_by_name_and_is_not_finished(self):
        b = self.board(met('It plays') + met('It lists'), title='Map: the Road to the Beta')
        words, box = self.top(b)
        self.assertIn('Done when (2 of 2)', text_of(b.page))
        self.assertIn('Waits on you Is the Beta finished? Every line of its Done list is met. Say yes, the Beta is finished in any '
                      'session, or say what is missing.', words)
        self.assertIn('Current objective Every line of the Done list is met What to do: Say whether the Beta is finished: see Waits on you.', words)
        self.assertIn('<div class="big">Every line of the Done list is met</div>', box)
        self.assertRegex(b.page, r'\.say code\{[^}]*display:inline-block;max-width:100%')  # the words to say stay in one piece
        self.assertNotIn('Milestone finished', words)
        self.assertNotIn('gold', box)
        self.assertNotIn('class="strip"', b.page)  # it stops no work

    def test_all_met_with_a_step_open_still_shows_the_step(self):
        words, _ = self.top(self.board(met('It plays'), [*self.STEPS, self.LEFT]))
        self.assertIn('Current objective #803 A wick', words)
        self.assertIn('Is the Lantern release finished?', words)

    def test_finished_says_so_in_gold_with_what_to_type(self):
        b = self.board(met('It plays'), day='Finished: 2026-12-02\n\n', title='Map: the Road to the Beta', **self.FINISHED)
        words, box = self.top(b)
        self.assertEqual(words, 'Milestone finished The Beta is finished All 2 steps are done. Finished December 2. What to do: Type '
                                '/milestone and what you want next, or /milestone alone for ideas. Waits on you Pick your next '
                                'Milestone Type /milestone and what you want next, or /milestone alone for ideas.')
        self.assertIn('class="objective gold"', box)
        self.assertNotIn('class="strip"', b.page)
        self.assertIn('Done when (1 of 1)', text_of(b.page))
        self.assertEqual(step_words(b.page, 801), '#801 A cache')  # its paths stay

    def test_a_finish_date_nobody_can_read_is_left_out(self):
        words, _ = self.top(self.board(met('It plays'), day='Finished: 2026-13-40\n\n', **self.FINISHED))
        self.assertIn('All 2 steps are done. What to do:', words)

    def test_a_finished_ones_leftovers_wait_for_the_next_sort_and_nobody_is_told_to_start_them(self):
        b = self.board(met('It plays'), [*self.STEPS, self.LEFT], day='Finished: 2026-12-02\n\n', **self.FINISHED)
        words, _ = self.top(b)
        self.assertIn('2 of its 3 steps are done; what is left is for a side quest or a later Milestone. Finished December 2.', words)
        self.assertEqual(step_words(b.page, 803), '#803 A wick Left over: for a side quest or a later Milestone.')
        self.assertNotIn('work on #803', b.page)

    def test_work_still_going_on_a_leftover_is_also_going_on(self):
        now = dict(s.NOW, session='lead-9', ticket=803, doing='Trimming', how='Nothing to type.')
        node = {'number': 803, 'title': 'A wick', 'url': s.url(803), 'parent': {'number': 800}, 'labels': {'nodes': []},
                'assignees': {'nodes': []}, 'blockedBy': {'nodes': []}, 'timelineItems': {'nodes': []}}
        words, _ = self.top(self.board(met('It plays'), [*self.STEPS, self.LEFT], open_issues=[node], leads=[now], **self.FINISHED))
        self.assertIn('Milestone finished The Lantern release is finished', words)
        self.assertIn('Also going on A wick (#803) Trimming. Nothing to type.', words)


if __name__ == '__main__':
    unittest.main()

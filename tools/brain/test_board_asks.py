"""Tests for board_asks.py, the status board's row under the main quest (#501, #510): Waits on you and the strip,
Side quests, When you have a minute; and the open PRs read from the tracker's answer.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_asks.py'
"""
import re
import unittest

import board_asks as ba
import board_samples as s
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


class SideQuestsAndChores(unittest.TestCase):
    SORT = "More once the sort in #493 marks them. Ask 'any good side quests?'"

    def test_until_the_sort_marks_side_quests_the_box_says_so(self):
        only_prs = [q for q in s.SIDE_QUESTS if q['kind'] == 'pr']
        box = text_of(ba.section(s.snapshot(side_quests=only_prs)))
        self.assertIn("Fix PR #831 : it conflicts with main and its checks failed, so it can't merge. An agent does it. Say: fix PR #831 " + self.SORT, box)
        self.assertIn('Side quests ' + self.SORT + ' When you have a minute', text_of(ba.section(s.snapshot(side_quests=[]))))
        self.assertNotIn('#493', text_of(ba.section(s.snapshot())))  # a side-quest issue: the sort has marked them

    def test_owner_2_once_the_sort_is_done_the_line_only_says_ask(self):
        only_prs = [q for q in s.SIDE_QUESTS if q['kind'] == 'pr']
        quest = dict(s.QUEST, paths=[{'n': 1, 'items': [s.step(493, 'Which open work the release needs', 'done')]}])
        box = text_of(ba.section(s.snapshot(side_quests=only_prs, quest=quest)))
        self.assertIn("Ask 'any good side quests?'", box)
        self.assertNotIn('More once the sort', box)

    def test_a_done_side_quest_stays_gold_with_nothing_to_say(self):
        html = ba.section(s.snapshot())
        done = re.search(r'<li class="q" data-done>(.*?)</li>', html).group(1)
        self.assertIn('url(#coin)', done)  # the gold coin
        self.assertEqual(text_of(done), '#851 Spell the wick sizes one way')
        self.assertIn('.compact li[data-done]{color:var(--gold)}', ba.CSS)

    def test_three_framed_cards_with_small_headings_magenta_only_when_something_waits(self):
        quiet = ba.waits_html(s.snapshot(now=None, quest=s.NO_MILESTONE, agents=[])) + ba.section(s.snapshot())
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
        self.assertNotIn('#832', side)  # a draft with pending checks is not stuck
        chores = text_of(re.search(r'<section id="chores".*?</section>', row).group(0))
        self.assertEqual(chores, 'When you have a minute Delete the merged branches Say in any session: delete the 37 merged branches (#860) '
                                 'Answer the lamp shop check-in Say in any session: the lamp shop check-in is fine (#861)')
        self.assertIn('No chore right now.', text_of(ba.section(s.snapshot(chores=[]))))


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

    def test_side_quests_stuck_prs_first_then_open_issues_then_done_ones(self):
        self.assertEqual(ba.read_side_quests(s.GRAPHQL['data']['asks'], s.PRS), s.SIDE_QUESTS)

    def test_a_pr_is_stuck_when_it_conflicts_or_its_checks_failed(self):
        ok = dict(s.PRS[0], mergeable='MERGEABLE', ci='SUCCESS')
        prs = [ok, dict(ok, number=1, ci='FAILURE'), dict(ok, number=2, ci='ERROR', base='lamps'),
               dict(ok, number=3, mergeable='CONFLICTING', base='lamps'), dict(ok, number=4, mergeable='CONFLICTING', ci='FAILURE'),
               dict(ok, number=5, mergeable='UNKNOWN', ci='PENDING'), dict(ok, number=6, ci=None)]
        got = ba.read_side_quests({'sideQuests': {'nodes': []}}, prs)
        self.assertEqual([(q['number'], q['why'], q['say']) for q in got], [
            (1, 'its checks failed', 'fix PR #1'), (2, 'its checks failed', 'fix PR #2'),
            (3, 'it conflicts with lamps', 'fix PR #3'), (4, 'it conflicts with main and its checks failed', 'fix PR #4')])

    def test_a_side_quest_issue_with_no_say_line_says_kf(self):
        node = s.issue_answer(852, 'Sort the wicks', 'Free work.')
        got = ba.read_side_quests({'sideQuests': {'nodes': [node]}}, [])
        self.assertEqual(got[0]['say'], '/kf #852')

    def test_the_open_prs_from_the_answer(self):
        prs = ba.read_prs(s.GRAPHQL['data']['asks'])
        self.assertEqual(prs, s.PRS)
        self.assertEqual(ba.graphql('o/r').split('{')[0], 'asks: repository(owner:"o",name:"r")')


if __name__ == '__main__':
    unittest.main()

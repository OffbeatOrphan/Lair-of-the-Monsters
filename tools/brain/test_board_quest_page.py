"""Tests for board_quest_page.py, the status board's main quest drawing (#501, #507, #512: the prototype's page
ported): the paths side by side in one framed card, each step's words and icon, each barrier's band, the chest and the
tooltips.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_quest_page.py'
"""
import re
import unittest

import board_quest_page as bqp
import board_samples as s
import statusboard as sb
from test_statusboard import text_of

TIP = r'<div class="tip" role="tooltip">(.*?)</div></li>'


def seen(html):
    """The words on the page, tooltips left out."""
    return text_of(re.sub(r'<div class="tip" role="tooltip">.*?</div>(?=</li>)', ' ', html, flags=re.S))


def step_words(html, number):
    """What a step shows on its path (its tooltip left out)."""
    m = re.search(rf'<li class="step[^"]*"[^>]*data-number="{number}"[^>]*>(.*?)</li>', html, re.S)
    return seen(m.group(1) + '</li>').strip() if m else None


def tip_of(html, number):
    m = re.search(rf'<li class="step[^"]*"[^>]*data-number="{number}"[^>]*>.*?{TIP}', html, re.S)
    return text_of(m.group(1)) if m else None


def barrier(html, number):
    m = re.search(rf'<li class="barrier[^"]*" data-holder="{number}">(.*?)</li>', html, re.S)
    return m.group(0) if m else None


class LongWords(unittest.TestCase):
    def test_a_long_word_wraps_inside_its_path(self):
        # #539: a release name has no spaces, so it ran out of its card and over the next path
        name = 'An.Officer.and.a.Spy.2019.2160p.WEB-DL.x265-ROCCaT'
        quest = dict(s.QUEST, paths=[{'n': 1, 'items': [s.step(463, 'A stall', 'working', purpose=f'{name} stalls.')]}])
        page = sb.page(s.snapshot(quest=quest))
        self.assertRegex(page, rf'<div class="path" data-path="1">.*{re.escape(name)}')
        css = ' '.join(page[page.index('<style>'):page.index('</style>')].split())
        self.assertRegex(css, r'\.path\{[^}]*overflow-wrap:anywhere')
        for rule in re.findall(r'\.(?:how|story) code\{[^}]*\}', css):  # a long command wraps too
            self.assertNotIn('nowrap', rule)
            self.assertIn('display:inline-block;max-width:100%', rule)  # a short one stays whole


class TheCard(unittest.TestCase):
    """#512, item 3: the main quest is one framed card: the ribbon, the milestone's name, the objective, the paths as
    framed columns flowing into one gold line that ends at the framed chest."""

    def setUp(self):
        self.html = bqp.section(s.snapshot())
        self.css = ' '.join(bqp.CSS.split())

    def test_one_framed_card_with_the_ribbon_and_the_milestones_name(self):
        self.assertRegex(self.css, r'(^|\})\s*\.quest\{[^}]*border:2px solid var\(--ink\)[^}]*border-radius:16px')
        self.assertTrue(self.html.startswith('<section id="quest" class="quest"><div class="banner"><span>Main quest'))
        self.assertEqual(text_of(re.search(r'<div class="qname">(.*?)</div>', self.html).group(1)), 'The Lantern release')
        self.assertLess(self.html.index('class="objective'), self.html.index('<div class="paths"'))

    def test_paths_are_framed_columns_up_to_four_a_row(self):
        self.assertEqual(re.findall(r'<div class="path" data-path="(\d)"><div class="tn">Path \d</div>', self.html), ['1', '2'])
        self.assertIn('style="--n:2"', self.html)
        five = dict(s.FOUR_PATHS, paths=s.FOUR_PATHS['paths'] + [{'n': 5, 'items': [s.step(870, 'Wick lengths', 'free')]}])
        html = bqp.section(s.snapshot(quest=five))
        self.assertIn('style="--n:4"', html)  # four columns a row; the fifth wraps
        self.assertEqual(re.search(r'<div class="converge"[^>]*>(.*?)</div><!--converge-->', html).group(1).count('<i></i>'), 4)

    def test_the_paths_flow_into_one_gold_line_ending_at_the_framed_chest(self):
        self.assertLess(self.html.index('<div class="paths"'), self.html.index('<div class="converge"'))
        self.assertRegex(self.css, r'\.converge\{[^}]*border-bottom:4px solid #d9a62a')
        reward = re.search(r'<div class="reward" tabindex="0">(.*)</div><!--reward-->', self.html, re.S).group(1)
        self.assertIn('<svg class="ic xl"', reward)
        self.assertEqual(seen(reward.split('<div class="tip"')[0]), 'The Lantern release Every path ends here.')
        self.assertRegex(self.css, r'\.reward\{[^}]*border:2.5px solid #d9a62a')
        self.assertLess(self.html.index('<div class="reward"'), self.html.index('</section><!--quest-->'))

    def test_the_line_runs_icon_centre_to_icon_centre_gold_where_done(self):
        seat = int(re.search(r'\.seat\{[^}]*height:(\d+)px', self.css).group(1))
        line = re.search(r'\.tpath>li::before\{([^}]*)\}', self.css).group(1)
        self.assertIn(f'top:{seat // 2}px', line)
        self.assertIn(f'bottom:-{seat // 2}px', line)
        self.assertIn('.tpath>li:last-child::before{display:none}', self.css)
        self.assertIn('.tpath>li.done::before,.tpath>li.barrier.open::before{background:#d9a62a}', self.css)

    def test_nothing_is_fetched_from_outside_and_nothing_moves(self):
        page = sb.page(s.snapshot(quest=s.FOUR_PATHS))
        for fetch in ('<img', '<link', '@import', 'url(http', 'src=', '<use'):
            self.assertNotIn(fetch, page)
        for still in ('animation', '@keyframes', 'transition', 'fresh', 'data-once'):  # #512, item 12
            self.assertNotIn(still, page)


class Steps(unittest.TestCase):
    """#512, item 4: a few words a step."""

    def setUp(self):
        self.html = bqp.section(s.snapshot())

    def test_steps_behind_a_barrier_come_after_it_on_the_path(self):
        words = seen(self.html.split('<div class="paths"')[1])
        self.assertLess(words.index('#812 The token bucket'), words.index('Barrier · lifts when #812 The token bucket is done'))
        self.assertLess(words.index('Barrier · lifts when #812 The token bucket is done'), words.index('#813 Retry on a busy answer'))
        self.assertLess(words.index('Barrier lifted · #801 A cache for the lookups is done'), words.index('#812 The token bucket'))

    def test_a_done_step_is_its_title_alone(self):
        self.assertEqual(step_words(self.html, 801), '#801 A cache for the lookups')

    def test_a_held_step_is_its_title_and_then(self):
        self.assertEqual(step_words(self.html, 813), '#813 Retry on a busy answer Then: an agent does it.')

    def test_a_step_to_do_says_its_state_and_what_to_do(self):
        self.assertEqual(step_words(self.html, 821), '#821 Lamp colours read from the file free to start ▸ Type in a new '
                                                     'session: work on #821')
        self.assertIn('<code>work on #821</code>', self.html)

    def test_a_piece_is_its_name_and_one_short_line(self):
        self.assertEqual(step_words(self.html, 'none'), 'The lamp fixes the release needs not a ticket yet')
        quest = s.snapshot()['quest']
        quest['paths'][1]['items'][2]['items'][0]['purpose'] = 'Its fails are what get fixed.'
        self.assertEqual(step_words(bqp.section(s.snapshot(quest=quest)), 'none'),
                         'The lamp fixes the release needs Its fails are what get fixed.')

    def test_owner_1_a_step_being_worked_on_shows_its_purpose_not_its_state(self):
        # owner-1 (3A): "being worked on" only repeats the sword
        self.assertEqual(step_words(self.html, 812), '#812 The token bucket Requests wait their turn. ▸ An agent does it.')
        self.assertNotIn('being worked on', seen(self.html.split('<div class="paths"')[1]))

    def test_a_step_waiting_on_another_path_too_says_so_in_one_line(self):
        quest = s.snapshot()['quest']
        held = quest['paths'][0]['items'][1]['items'][1]['items'][0]  # #813, behind #812 on Path 1
        held['waits_on'].append({'number': 820, 'title': 'Which lamps the release needs'})
        self.assertEqual(step_words(bqp.section(s.snapshot(quest=quest)), 813),
                         '#813 Retry on a busy answer Then: an agent does it. Also waits on #820 (Path 2).')

    def test_a_lifted_barrier_stays_above_what_it_held_once_all_is_done(self):
        # owner, grill round 11: "I still want it to stay there"; #512 item 4: only where it held something on that path
        quest = s.snapshot()['quest']
        lifted = quest['paths'][0]['items'][1]
        for st in (lifted['items'][0], lifted['items'][1]['items'][0]):
            st['state'] = 'done'
        lifted['items'][1]['lifted'] = True
        words = seen(bqp.section(s.snapshot(quest=quest)).split('data-path="2"')[0]).split('Path 1')[1]
        self.assertLess(words.index('Barrier lifted · #801'), words.index('#812 The token bucket'))
        self.assertLess(words.index('Barrier lifted · #812'), words.index('#813 Retry on a busy answer'))

    def test_each_state_has_its_own_drawn_icon(self):
        html = bqp.section(s.snapshot(quest=s.FOUR_PATHS))
        drawn = {}
        for state, svg in re.findall(r'<li class="step [a-z]+" data-state="([a-z-]+)"[^>]*><span class="seat">(<svg.*?</svg>)', html, re.S):
            drawn.setdefault(state, svg)
        self.assertEqual(set(drawn), {'done', 'working', 'claimed', 'needs-you', 'held', 'not-a-ticket', 'free', 'stuck'})
        self.assertEqual(len(set(drawn.values())), 8)  # each its own shape
        self.assertIn('url(#coin)', drawn['done'])  # the gold coin
        self.assertIn('stroke-dasharray', drawn['not-a-ticket'])  # the question mark's dotted circle
        self.assertIn('var(--blue)', drawn['working'])
        self.assertIn('var(--you)', drawn['needs-you'])
        self.assertIn('var(--red)', drawn['stuck'])
        self.assertIn('#f6ecd2', drawn['free'])  # the treasure map's paper

    def test_held_back_is_a_skull_and_crossbones_the_padlock_only_on_barriers(self):
        held = bqp.ICON['held']
        self.assertIn('class="skull"', held)
        self.assertIn('class="bones"', held)
        self.assertIn('var(--slate)', held)
        self.assertNotIn('var(--red)', held)  # not stuck's colour
        self.assertIn('viewBox="0 0 24 24"', held)  # the others' size
        self.assertNotIn('<rect', held)  # no padlock body
        self.assertIn('class="lock"', barrier(self.html, 812))


class Barriers(unittest.TestCase):
    """#512, item 10: a slim band across the column: posts at its edges, the chain between them, the lock on the
    path's line; lifted (owner-1), the same band turned gold, the chain whole, the gold lock open and hanging."""

    def setUp(self):
        self.html = bqp.section(s.snapshot())

    def test_a_barrier_is_a_steel_chain_between_two_posts_with_a_padlock_on_the_line(self):
        closed = barrier(self.html, 812)
        self.assertIn('<svg class="chain"', closed)
        self.assertEqual(closed.count('class="post"'), 2)
        self.assertIn('class="lock" transform="translate(30 0)"', closed)  # the line: the seat's centre and the padding
        self.assertIn('url(#steel)', closed)
        self.assertNotIn('goldm', closed)
        self.assertGreater(closed.count('stroke-width="3.8"'), 20)  # a chain of links the whole width
        self.assertEqual(text_of(re.search(r'<div class="gl">(.*?)</div>', closed).group(1)),
                         'Barrier · lifts when #812 The token bucket is done')

    def test_owner_1_the_lifted_barrier_is_the_closed_one_turned_gold_unbroken(self):
        # owner-1: "just turn the chain to gold, the same chain that's already there"
        closed, lifted = bqp.barrier_art(False), bqp.barrier_art(True)
        chain = lambda art: art.split('<g class="lock"')[0]  # noqa: E731
        self.assertEqual(chain(lifted).count('stroke-width="3.8"'), chain(closed).count('stroke-width="3.8"'))
        self.assertEqual(re.findall(r'<rect class="post" x="(-?\d+)"', lifted), re.findall(r'<rect class="post" x="(-?\d+)"', closed))
        self.assertNotIn('url(#steel)', lifted)
        self.assertIn('stroke="url(#goldm)"', chain(lifted))
        self.assertNotIn('rotate(', chain(lifted))

    def test_owner_1_the_lifted_lock_is_gold_open_and_hangs_off_the_chain(self):
        lock = bqp.barrier_art(True).split('<g class="lock"')[1]
        self.assertIn('url(#goldm)', lock)
        self.assertIn('rotate(16 -6 13)', lock)  # turned about the hook on the chain (owner-2)
        self.assertNotIn('v9"', lock)  # the shackle open: no closing leg
        closed = bqp.barrier_art(False).split('<g class="lock"')[1]
        self.assertIn('url(#iron)', closed)
        self.assertIn('v9"', closed)
        self.assertNotIn('rotate(', closed)

    def test_owner_1_the_lifted_rows_words_and_spacing(self):
        css = ' '.join(bqp.CSS.split())
        self.assertIn('.barrier.open .gl{color:var(--gold)}', css)  # under the chain, as the closed one's
        self.assertIn('<g transform="translate(0 14)">', bqp.barrier_art(True))  # the chain mid-box, as the prototype's
        self.assertNotIn('padding-right:44px', css)

    def test_owner_2_closed_and_lifted_rows_are_spaced_the_same(self):
        css = ' '.join(bqp.CSS.split())
        self.assertRegex(css, r'\.tpath>li\.barrier\{[^}]*padding-top:60px')
        self.assertIn('.tpath>li.barrier .gl{padding-top:0;min-height:0}', css)
        self.assertRegex(css, r'\.barrier \.chain\{height:66px\}')
        self.assertNotIn('.tpath>li.barrier.open{padding-top', css)
        self.assertIn('.tpath>li.barrier:not(.open)::before{display:block;top:0;bottom:auto;height:34px;background:var(--rule)}', css)
        for lifted in (False, True):
            self.assertIn('<g transform="translate(0 14)">', bqp.barrier_art(lifted))

    def test_owner_2_the_lifted_lock_reads_as_open(self):
        art = bqp.barrier_art(True)
        lock = art.split('<g class="lock"')[1]
        self.assertLess(art.index('stroke-width="3.8"'), art.index('<g class="lock"'))  # drawn after the chain
        self.assertIn('transform="translate(30 10) rotate(16 -6 13)"', '<g class="lock"' + lock)
        self.assertIn('stroke="#7a5200" stroke-width="5.6"', lock)  # the shackle outlined, as the links
        self.assertIn('stroke="#e8b923" stroke-width="3.6"', lock)  # in solid gold
        self.assertIn('rotate(-30 -6 16)', lock)
        closed = bqp.barrier_art(False).split('<g class="lock"')[1]
        self.assertNotIn('5.6', closed)

    def test_the_path_s_line_passes_behind_a_spec_s_open_tickets(self):
        mini = re.search(r'\.mini\{([^}]*)\}', ' '.join(bqp.CSS.split())).group(1)
        self.assertIn('position:relative;z-index:1', mini)  # the line is z-index 0: it was drawn over the box's words

    def test_the_band_spans_the_column_and_the_path_stops_at_a_closed_one(self):
        css = ' '.join(bqp.CSS.split())
        chain = re.search(r'\.chain\{([^}]*)\}', css).group(1)
        self.assertIn('width:calc(100% + 28px)', chain)
        self.assertIn('.tpath>li.barrier:not(.open)::before{display:block;top:0;bottom:auto;height:34px', css)  # into the lock


class Tooltips(unittest.TestCase):
    """#501, story 29: hovering a step shows, in large plain text, what it is, what it waits on (or what waits on it),
    how it got here and what to do, and nothing more; #512, item 5: small, by the pointer, never across the steps."""

    def setUp(self):
        self.html = bqp.section(s.snapshot())

    def test_a_step_says_what_it_is_what_waits_on_it_how_it_got_here_and_what_to_do(self):
        self.assertEqual(tip_of(self.html, 812), 'Requests wait their turn. Waiting on it: #813 Retry on a busy answer. '
                                                 'How it got here: The cache merged, so it could start. What to do: An agent does it.')

    def test_a_held_step_says_what_it_waits_on_and_what_to_do_once_it_opens(self):
        self.assertEqual(tip_of(self.html, 813), 'A busy answer is asked again later. Waits on: #812 The token bucket. '
                                                 'Once it opens: an agent does it.')

    def test_a_done_step_says_what_it_is_and_how_it_got_here(self):
        self.assertEqual(tip_of(self.html, 801), 'Lookups are kept for a day. How it got here: Grilled on Monday.')

    def test_a_step_with_no_purpose_says_its_title(self):
        self.assertEqual(tip_of(self.html, 'none'), 'The lamp fixes the release needs Waits on: #820 Which lamps the '
                                                    'release needs. Once it opens: the map gets a ticket for it.')

    def test_a_piece_waiting_on_a_step_is_named_without_a_number(self):
        self.assertIn('Waiting on it: The lamp fixes the release needs.', tip_of(self.html, 820))
        self.assertNotIn('#None', self.html)

    def test_several_titles_are_joined_with_semicolons(self):
        quest = s.snapshot()['quest']
        quest['paths'][1]['items'][2]['items'].append(
            s.step(822, 'Lamps, wicks, and oil', 'held', waits_on=[(820, 'Which lamps the release needs')]))
        self.assertIn('Waiting on it: The lamp fixes the release needs; #822 Lamps, wicks, and oil.',
                      tip_of(bqp.section(s.snapshot(quest=quest)), 820))

    def test_the_chest_has_its_tooltip(self):
        # review-all-1 fix 5, as the prototype's reward (page.js 151)
        reward = re.search(r'<div class="reward" tabindex="0">(.*)</div><!--reward-->', self.html, re.S).group(1)
        tip = text_of(re.search(r'<div class="tip" role="tooltip">(.*?)</div>$', reward, re.S).group(1))
        self.assertEqual(tip, 'The reward at the end of every path: The Lantern release. How it got here: When every path '
                              'is done. New paths can appear on the way: once the decisions are made, their building '
                              'steps are added as paths of their own.')
        script = re.findall(r'<script>(.*?)</script>', sb.page(s.snapshot()), re.S)[1]
        self.assertIn("closest('.step,.reward')", script)
        self.assertIn('.step>.tip,.reward>.tip{display:none}', ' '.join(bqp.CSS.split()))

    def test_the_purpose_is_in_the_tooltip_not_on_the_path(self):
        self.assertNotIn('A busy answer is asked again later.', seen(self.html))  # a held step's (a working one shows it)

    def test_the_tip_is_shown_small_by_the_pointer_or_the_focused_step(self):
        page = sb.page(s.snapshot())
        self.assertIn('.step>.tip,.reward>.tip{display:none}', ' '.join(bqp.CSS.split()))
        tip = re.search(r'#tip\{([^}]*)\}', ' '.join(sb.CSS.split())).group(1)
        self.assertIn('position:fixed', tip)
        self.assertIn('max-width:360px', tip)
        self.assertIn('font-size:17px', tip)  # large plain text
        self.assertIn('<div id="tip"></div>', page)
        script = re.findall(r'<script>(.*?)</script>', page, re.S)[1]
        for hook in ("addEventListener('mouseover'", "addEventListener('mousemove'", "addEventListener('focusin'"):
            self.assertIn(hook, script)
        self.assertIn('tabindex="0"', re.search(r'<li class="step[^"]*"[^>]*data-number="813"[^>]*>', self.html).group(0))


if __name__ == '__main__':
    unittest.main()

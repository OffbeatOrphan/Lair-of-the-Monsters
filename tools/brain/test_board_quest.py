"""Tests for board_quest.py, the status board's main quest facts (#501, #506): the milestone map, its paths and
barriers, each step's state and words.

    python3 -I -m unittest discover -s tools/brain -p 'test_board_quest.py'
"""
import copy
import json
import types
import unittest

import board_quest as bq
import board_samples as s
import board_snapshot as bs


def shape(items):
    """A path's items as plain nesting: a step's key, a barrier as ('barrier', holder, lifted, [...])."""
    return [('barrier', it['holder'], it['lifted'], shape(it['items'])) if it['kind'] == 'barrier' else it['key']
            for it in items]


class Paths(unittest.TestCase):
    """Paths from blocking links alone (#501, "Paths"): each connected set is a path; done steps first, then steps
    nothing in the path holds, then each barrier with the steps behind it, nested."""

    def test_a_chain_nests_its_barriers_and_a_done_holder_lifts_its_barrier(self):
        got = bq.paths([1, 2, 3], [(1, 2), (2, 3)], done={1})
        self.assertEqual([shape(p) for p in got], [[1, ('barrier', 1, True, [2, ('barrier', 2, False, [3])])]])

    def test_unlinked_steps_are_paths_of_their_own_lowest_number_first(self):
        got = bq.paths([30, 10, 20], [(20, 21)], done=())
        self.assertEqual([shape(p) for p in got], [[10], [20, ('barrier', 20, False, [21])], [30]])

    def test_a_free_step_is_never_behind_a_barrier(self):
        # 5 holds 6; 7 is linked to the path only by holding 6 too, and waits on nothing: it stays in front
        got = bq.paths([5, 6, 7], [(5, 6), (7, 6)], done=())
        self.assertEqual([shape(p) for p in got], [[5, 7, ('barrier', 7, False, [6])]])

    def test_done_steps_come_first_then_free_ones(self):
        got = bq.paths([4, 2, 3], [(2, 3), (4, 3)], done={4})
        self.assertEqual([shape(p) for p in got], [[4, 2, ('barrier', 2, False, [3])]])

    def test_a_step_held_by_an_open_and_a_done_step_is_behind_the_open_ones_barrier(self):
        got = bq.paths([1, 2, 3, 4], [(1, 2), (2, 4), (3, 4)], done={1, 2})
        self.assertEqual([shape(p) for p in got],
                         [[1, 3, ('barrier', 1, True, [2]), ('barrier', 3, False, [4])]])

    def test_the_path_holding_the_objective_comes_first(self):
        got = bq.paths([1, 2, 9], [(1, 2)], done=(), first=9)
        self.assertEqual([shape(p) for p in got], [[9], [1, ('barrier', 1, False, [2])]])

    def test_four_paths(self):
        got = bq.paths([40, 11, 12, 20, 30, 31], [(11, 12), (30, 31)], done={11})
        self.assertEqual([shape(p) for p in got], [[11, ('barrier', 11, True, [12])], [20],
                                                   [30, ('barrier', 30, False, [31])], [40]])

    def test_a_step_waiting_on_two_paths_sits_on_one_and_does_not_merge_them(self):
        # two chains (1 holds 2; 5 holds 6) and a piece that waits on 2 and 6: the chains stay two paths (#501, story
        # 19: no step "where the paths meet"); the piece sits behind the open holder's barrier, on its path alone
        got = bq.paths([1, 2, 5, 6, 'build order'], [(1, 2), (5, 6), (2, 'build order'), (6, 'build order')],
                       done={1, 5, 6})
        self.assertEqual([shape(p) for p in got], [
            [1, ('barrier', 1, True, [2, ('barrier', 2, False, ['build order'])])],
            [5, ('barrier', 5, True, [6])]])

    def test_a_step_waiting_on_one_track_and_lone_steps_joins_them(self):
        # 3 waits on the chain 1-2 and on 7 and 8, which hold nothing else: one path, as a grilling waits on
        # several look-overs
        got = bq.paths([1, 2, 3, 7, 8], [(1, 2), (2, 3), (7, 3), (8, 3)], done={7, 8})
        self.assertEqual(len(got), 1)

    def test_the_road_to_the_beta_is_two_paths(self):
        # map #484's links as the tracker gives them (2026-12-03), its two pieces too: Path 1 the look-overs and
        # the full check, Path 2 the install pieces; the build order waits on both and joins neither to the other
        links = [(485, 490), (490, 491), (486, 491), (487, 492), (485, 492), (274, 493), (489, 493), (488, 493),
                 (274, 'play fixes'), (491, 'build order'), (492, 'build order'), (493, 'build order')]
        got = bq.paths([485, 486, 487, 488, 489, 490, 491, 492, 493, 'play fixes', 'build order'], links,
                       done={485, 486, 487, 488, 489, 490, 491, 492}, first=274)
        self.assertEqual([sorted(bs_keys(p), key=str) for p in got], [
            [274, 488, 489, 493, 'build order', 'play fixes'], [485, 486, 487, 490, 491, 492]])
        self.assertEqual(shape(got[0]), [488, 489, 274, ('barrier', 274, False, [
            493, 'play fixes', ('barrier', 493, False, ['build order'])])])

    def test_owner_2_a_closed_barrier_sits_above_the_first_step_it_still_holds(self):
        # 1 is open and holds 2 (done) and 3 (open): 2 stays where it is, the barrier comes after it, before 3
        got = bq.paths([1, 2, 3], [(1, 2), (1, 3)], done={2})
        self.assertEqual([shape(p) for p in got], [[1, 2, ('barrier', 1, False, [3])]])

    def test_owner_2_a_closed_barrier_holding_nothing_open_is_not_drawn(self):
        got = bq.paths([1, 2], [(1, 2)], done={2})
        self.assertEqual([shape(p) for p in got], [[1, 2]])

    def test_owner_2_a_step_comes_after_every_step_of_its_path_it_waits_on(self):
        # #484 today: the build order waits on 491 (behind 490, behind 485) and 492 (behind 487), all done
        links = [(485, 490), (490, 491), (486, 491), (487, 492), (485, 492), (491, 'build order'), (492, 'build order')]
        got = bq.paths([485, 486, 487, 490, 491, 492, 'build order'], links, done={485, 486, 487, 490, 491, 492})
        order = bs_keys(got[0])
        self.assertEqual(order[-1], 'build order')
        self.assertGreater(order.index('build order'), order.index(492))
        empty = [b for p in got for b in bs.barriers(p) if not b['items']]
        self.assertEqual(empty, [])  # the barrier it left (491's) holds nothing now: not drawn

    def test_a_piece_sorts_after_tickets_and_a_loop_does_not_hang(self):
        got = bq.paths(['piece 1', 7, 8], [(8, 7), (7, 8)], done=())
        self.assertEqual(len(got), 2)
        self.assertEqual(shape(got[1]), ['piece 1'])
        self.assertEqual(sorted(bs_keys(got[0])), [7, 8])


def bs_keys(items):
    return [it['key'] for it in bs.steps(items)]


def flat(quest):
    """Each path's steps, barriers opened: [[(number or title, state)]]."""
    return [[(st['number'] or st['title'], st['state']) for st in bs.steps(p['items'])] for p in quest['paths']]


def find(quest, key):
    return next(st for p in quest['paths'] for st in bs.steps(p['items']) if (st['number'] or st['title']) == key)


class ReadTheMap(unittest.TestCase):
    """The map labelled `milestone:current`, as the tracker answers, read into the Quest the page draws."""

    def setUp(self):
        self.quest = bq.read_quest([s.MAP_NODE], s.MAP_EXTRA)

    def test_the_milestone_is_named_without_its_map_marks(self):
        self.assertEqual(self.quest['milestone'], s.MILESTONE)

    def test_the_milestone_is_the_destination_not_the_road_to_it(self):
        # the map is "the Road to" the Milestone (GLOSSARY: the Road is the work, the Milestone the destination)
        self.assertEqual(bq.milestone_name('Map: the Road to the Beta (Wayfinder)'), 'The Beta')
        self.assertEqual(bq.milestone_name('Map: The Lantern release (map #800)'), 'The Lantern release')

    def test_steps_are_sub_issues_their_blockers_and_the_pieces_in_their_paths(self):
        self.assertEqual(flat(self.quest), [
            [(820, bs.NEEDS_YOU), ('The lamp fixes the release needs', bs.NOT_A_TICKET)],
            [(801, bs.DONE), (812, bs.FREE), (813, bs.HELD)],
            [(870, bs.FREE), (821, bs.HELD)],
            [(880, bs.FREE), ('The release notes', bs.NOT_A_TICKET)]])
        self.assertEqual([p['n'] for p in self.quest['paths']], [1, 2, 3, 4])

    def test_barriers_name_their_holder_and_a_done_one_is_lifted(self):
        path = self.quest['paths'][1]
        self.assertEqual([(b['holder'], b['lifted'], b['closed_at']) for b in bs.barriers(path['items'])], [
            ({'number': 801, 'title': 'A cache for the lookups'}, True, '2026-12-01T15:00:00Z'),
            ({'number': 812, 'title': 'The token bucket'}, False, None)])

    def test_with_no_lead_the_objective_is_the_first_step_that_needs_the_owner(self):
        o = self.quest['objective']
        self.assertEqual((o['number'], o['state'], o['what_to_do']),
                         (820, bs.NEEDS_YOU, 'Type in a new session: `work on #820` (a grilling)'))

    def test_with_no_owner_step_the_objective_is_the_first_an_agent_can_do(self):
        node = dict(s.MAP_NODE, body='', subIssues={'nodes': s.MAP_NODE['subIssues']['nodes'][:3]})
        quest = bq.read_quest([node], {})
        self.assertEqual((quest['objective']['number'], quest['objective']['state']), (812, bs.FREE))
        self.assertEqual(quest['paths'][0]['items'][0]['number'], 801)

    def test_a_step_not_labelled_for_the_owner_never_needs_the_owner(self):
        # #512 review, Spec 10 (#501 story 7, "a step labelled for the owner"): an untriaged step and an unlabelled
        # one are not the owner's; the first an agent can do is the objective, and nothing says needs you
        steps = [s.issue_node(901, 'Untriaged', labels=['needs-triage']), s.issue_node(902, 'Unlabelled'),
                 s.issue_node(903, 'For an agent', labels=['ready-for-agent'])]
        node = dict(s.MAP_NODE, body='', subIssues={'nodes': steps})
        quest = bq.read_quest([node], {})
        self.assertEqual((quest['objective']['number'], quest['objective']['state']), (903, bs.FREE))
        self.assertEqual({st for p in flat(quest) for _, st in p}, {bs.FREE})
        quest = bq.read_quest([dict(node, subIssues={'nodes': steps[:2]})], {})  # nor an agent's: the first free one
        self.assertEqual((quest['objective']['number'], quest['objective']['state']), (901, bs.FREE))

    def test_with_nothing_free_the_objective_is_the_step_being_worked_on(self):
        # #812 has an agent on it and #813 waits on it: the box is never empty while work exists (#501, story 7)
        node = dict(s.MAP_NODE, body='', subIssues={'nodes': s.MAP_NODE['subIssues']['nodes'][:3]})
        quest = bq.read_quest([node], {}, agents=[{'name': 'build-812', 'ticket': 812, 'status': 'working'}])
        self.assertEqual((quest['objective']['number'], quest['objective']['state']), (812, bs.WORKING))
        quest = bq.read_quest([node], {}, agents=[{'name': 'build-812', 'ticket': 812, 'status': 'idle'}])
        self.assertEqual((quest['objective']['number'], quest['objective']['state']), (812, bs.CLAIMED))

    def test_a_piece_carries_its_one_line_from_the_map(self):
        self.assertEqual(find(self.quest, 'The lamp fixes the release needs')['purpose'],
                         'They hang on what the grilling finds.')
        self.assertEqual(find(self.quest, 'The release notes')['purpose'], 'Written last.')

    def test_no_word_pieces(self):
        # owner, grill round 8: "I don't really like the word pieces"
        self.assertEqual(find(self.quest, 'The release notes')['story'], "On the Lantern release's map (#800), not a ticket yet.")

    def test_how_it_got_here_is_one_short_sentence(self):
        # review-all-1 fix 2: finished prerequisites by number only; no "It holds ..." (the tooltip's "Waiting on it" says it)
        self.assertEqual(find(self.quest, 820)['story'], "On the Lantern release's map (#800).")
        plain = bq.read_quest([dict(s.MAP_NODE, title='Map: the Road to Better search')], s.MAP_EXTRA)
        self.assertEqual(find(plain, 820)['story'], "On Better search's map (#800).")
        self.assertEqual(find(self.quest, 870)['story'], '')  # off the map, holding #821: nothing more to say
        self.assertEqual(bq.after([3, 1, 2]), 'after #1, #2 and #3')  # ascending (review-all-2)

    def test_owner_2_waits_on_lists_only_steps_not_done(self):
        node = dict(s.MAP_NODE, subIssues={'nodes': [dict(n) for n in s.MAP_NODE['subIssues']['nodes']]})
        q = bq.read_quest([node], s.MAP_EXTRA)
        self.assertEqual(find(q, 812)['waits_on'], [])  # its one blocker, #801, is done

    def test_each_step_not_done_says_what_to_do(self):
        q = self.quest
        self.assertEqual(find(q, 812)['what_to_do'], 'An agent does it.')
        # the step's own words: the page says "Then:" for a held one (#512 review: no prefix added here and parsed there)
        self.assertEqual(find(q, 813)['what_to_do'], 'An agent does it.')
        self.assertEqual(find(q, 821)['what_to_do'], 'Say `go` in the lamp session once the file is in.')
        self.assertEqual(find(q, 870)['what_to_do'], 'Type in a new session: `work on #870`')
        self.assertEqual(find(q, 'The lamp fixes the release needs')['what_to_do'],
                         'Type in a new session: `work on #800` to make it a ticket.')
        for p in q['paths']:
            for st in bs.steps(p['items']):
                if st['state'] != bs.DONE:
                    self.assertTrue(st['what_to_do'], st)
                    self.assertFalse(st['what_to_do'].startswith('Then'), st)

    def test_a_held_step_and_a_piece_say_what_they_wait_on(self):
        self.assertEqual(find(self.quest, 813)['waits_on'], [{'number': 812, 'title': 'The token bucket'}])
        self.assertEqual(find(self.quest, 821)['waits_on'], [{'number': 870, 'title': 'The lamp file'}])
        self.assertEqual(find(self.quest, 'The release notes')['waits_on'], [{'number': 880, 'title': 'The release date'}])

    def test_titles_lose_spec_and_map_marks_and_steps_carry_their_purpose_and_story(self):
        st = find(self.quest, 801)
        self.assertEqual((st['title'], st['purpose'], st['closed_at']),
                         ('A cache for the lookups', 'Lookups are kept for a day.', '2026-12-01T15:00:00Z'))
        self.assertEqual(find(self.quest, 812)['story'], "On the Lantern release's map (#800), after #801.")

    def test_a_now_file_or_a_live_agent_makes_a_step_worked_on(self):
        now = dict(s.NOW, ticket=812, how='Wait for the builder.')
        agents = [dict(s.AGENTS[0], ticket=813, status='asking', name='build-813'),
                  dict(s.AGENTS[2], ticket=870, status='finished')]
        q = bq.read_quest([s.MAP_NODE], s.MAP_EXTRA, now=now, agents=agents)
        self.assertEqual((find(q, 812)['state'], find(q, 812)['what_to_do']), (bs.WORKING, 'Wait for the builder.'))
        self.assertEqual((find(q, 813)['state'], find(q, 813)['what_to_do']),
                         (bs.WORKING, 'On it: build-813.'))
        self.assertEqual(find(q, 870)['state'], bs.FREE)  # its agent finished
        self.assertEqual(find(q, 820)['state'], bs.FREE)  # a session leads: the fallback objective is not marked
        self.assertEqual(q['paths'][0]['items'][0]['number'], 801)  # the path holding the lead's ticket first

    def test_a_claimed_step_is_started_held_or_not_and_its_agent_or_lead_says_more(self):
        # #540 (it reverses #506's "never an assignee"): an open assigned step is never free to start
        node = copy.deepcopy(s.MAP_NODE)
        for sub in node['subIssues']['nodes']:
            if sub['number'] in (801, 812, 813):
                sub['assignees'] = {'nodes': [{'login': 'lamplighter'}]}
        now = dict(s.NOW, ticket=812, how='Wait for the builder.')
        q = bq.read_quest([node], s.MAP_EXTRA, now=now, agents=[dict(s.AGENTS[0], ticket=813, name='build-813')])
        self.assertEqual(find(q, 801)['state'], bs.DONE)
        self.assertEqual(find(q, 812)['what_to_do'], 'Wait for the builder.')
        self.assertEqual(find(q, 813)['what_to_do'], 'On it: build-813.')
        q = bq.read_quest([node], s.MAP_EXTRA)
        self.assertEqual((find(q, 813)['state'], find(q, 813)['what_to_do']),
                         (bs.CLAIMED, 'Waits on #812 The token bucket.'))  # held behind #812, claimed all the same (#620)

    def test_a_session_idle_on_a_step_says_to_go_on_in_it(self):
        # #512: Agent activity leaves an idle session out, so the step says where it is and what to do
        agents = [{'name': 'full-813', 'ticket': 813, 'status': 'idle', 'report': None}]
        q = bq.read_quest([s.MAP_NODE], s.MAP_EXTRA, agents=agents)
        self.assertEqual((find(q, 813)['state'], find(q, 813)['what_to_do']),  # nobody works on it: claimed (#620)
                         (bs.CLAIMED, 'Say `go` in the `full-813` session, or type `work on #813` in a new one.'))

    def test_no_map_labelled_means_no_milestone(self):
        self.assertEqual(bq.read_quest([], {}), s.NO_MILESTONE)


class Gather(unittest.TestCase):
    """gather(ctx) reads this part's alias of the tracker's answer; the tickets the pieces wait on that are on no path
    are asked for apart, once per tracker read; the lead's now-file and the agents come from the parts read before."""

    def setUp(self):
        self.asked = []

        def run_gh(args):
            query = next(a[len('query='):] for a in args if a.startswith('query='))
            self.asked.append(query)
            return json.dumps({'data': {'i880': {'issue': s.MAP_EXTRA[880]}}})
        self.ctx = types.SimpleNamespace(tracker={'quest': {'issues': {'nodes': [s.MAP_NODE]}}}, read_at=1.0,
                                         run_gh=run_gh, repo='o/r', kept={}, last={})

    def test_the_query_asks_for_the_labelled_map(self):
        q = bq.graphql('o/r')
        self.assertTrue(q.startswith('quest: repository(owner:"o",name:"r")'), q)
        self.assertIn('issues(labels:["milestone:current"],states:OPEN', q)
        self.assertIn('subIssues(', q)
        self.assertIn('blockedBy(', q)
        self.assertEqual(q.count('{'), q.count('}'))

    def test_pieces_tickets_are_asked_for_once_per_tracker_read(self):
        got = bq.gather(self.ctx)['quest']
        self.assertEqual(find(got, 880)['title'], 'The release date')
        self.assertEqual(len(self.asked), 1)
        self.assertIn('i880: repository(owner:"o",name:"r"){issue(number:880)', self.asked[0])
        bq.gather(self.ctx)
        self.assertEqual(len(self.asked), 1)
        self.ctx.read_at = 121.0
        bq.gather(self.ctx)
        self.assertEqual(len(self.asked), 2)

    def test_the_lead_and_the_agents_read_before_make_steps_worked_on(self):
        import board_agents
        import board_now
        self.ctx.last = {board_now: ({'now': dict(s.NOW, ticket=821)}, 1.0),
                         board_agents: ({'agents': [dict(s.AGENTS[0], ticket=813)]}, 1.0)}
        got = bq.gather(self.ctx)['quest']
        self.assertEqual((find(got, 821)['state'], find(got, 813)['state']), (bs.WORKING, bs.WORKING))

    def test_a_claimed_step_with_no_one_on_it_is_never_free_to_start_on_the_page(self):
        # #540: a claimed (assigned) ticket waiting its turn was shown "free to start", read as nothing happening
        import statusboard as sb
        from test_board_quest_page import step_words
        self.assertIn('assignees(', bq.graphql('o/r'))  # within the tracker's one read
        page = sb.page(s.snapshot(quest=bq.gather(self.ctx)['quest']))
        self.assertEqual(step_words(page, 812), '#812 The token bucket free to start ▸ An agent does it.')
        claimed = copy.deepcopy(s.MAP_NODE)
        claimed['subIssues']['nodes'][1]['assignees'] = {'nodes': [{'login': 'lamplighter'}]}  # #812
        self.ctx.tracker = {'quest': {'issues': {'nodes': [claimed]}}}
        page = sb.page(s.snapshot(quest=bq.gather(self.ctx)['quest']))
        self.assertEqual(step_words(page, 812), '#812 The token bucket claimed, waiting ▸ No session is on it now. Type in '
                                                'a new session: work on #812')
        self.assertIn('<li class="step claimed" data-state="claimed" data-number="812"', page)

    def quest_card(self, *maps):
        """The main quest card the page draws from what the gatherer reads, with no session leading."""
        import statusboard as sb
        self.ctx.tracker = {'quest': {'issues': {'nodes': list(maps)}}}
        page = sb.page(s.snapshot(now=None, leads=[], quest=bq.gather(self.ctx)['quest']))
        return page[page.index('id="quest"'):page.index('<!--quest-->')]

    def test_a_new_milestone_with_no_step_says_its_steps_are_being_put_in(self):
        import milestone
        new = dict(s.issue_node(900, milestone.title_of('brighter lamps'), labels=['spec', 'milestone:current'], body=milestone.BODY),
                   subIssues={'nodes': []})
        planned = self.quest_card(new)
        self.assertIn('>Brighter lamps</a>', planned)
        self.assertIn('You approved this Milestone, and its steps are being put in. Still empty in a few minutes? Type '
                      '<code>/milestone</code>: it carries on.', planned)
        self.assertNotIn('class="paths"', planned)
        new['subIssues']['nodes'] = [s.issue_node(901, 'A step')]
        self.assertNotIn('being put in', self.quest_card(new))

    def test_with_none_set_it_says_milestone(self):
        self.assertIn('No Milestone is set. Type <code>/milestone</code> and what you want next, or <code>/milestone</code> alone for ideas.', self.quest_card())

    def test_not_read_yet_keeps_what_the_snapshot_has(self):
        self.ctx.tracker = None
        self.assertEqual(bq.gather(self.ctx), {})

    def test_two_maps_labelled_say_so_and_show_the_lowest(self):
        other = dict(s.MAP_NODE, number=900, title='Map: Another', subIssues={'nodes': []}, body='')
        self.ctx.tracker = {'quest': {'issues': {'nodes': [other, s.MAP_NODE]}}}
        got = bq.gather(self.ctx)
        self.assertEqual(got['quest']['milestone']['number'], 800)
        self.assertEqual(got['errors'], ['Two maps are labelled milestone:current (#800, #900): showing #800; '
                                         'only the owner moves the label.'])


class PathShape(unittest.TestCase):
    def test_a_paths_steps_and_barriers_in_path_order(self):
        self.assertEqual([st['number'] for st in bs.steps(s.PATH_1['items'])], [801, 812, 813])
        self.assertEqual([(b['holder']['number'], b['lifted']) for b in bs.barriers(s.PATH_1['items'])],
                         [(801, True), (812, False)])


if __name__ == '__main__':
    unittest.main()

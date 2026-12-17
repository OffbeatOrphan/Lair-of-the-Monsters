"""Tests for milestone.py (every tracker write of a Milestone), against a fake gh that holds the tracker: each test looks
at what the tracker holds after. No network.

    python3 -I -m unittest discover -s tools/brain -p 'test_milestone.py'
"""
import contextlib
import copy
import io
import json
import os
import re
import tempfile
import unittest

import board_samples
import frontier
import brain_state as kf_state
import milestone
import statusboard

CURRENT, PAUSED, FINISHED = 'milestone:current', 'milestone:paused', 'milestone:finished'


class Cut(BaseException):
    """The run ends here: a closed terminal, a usage limit, the power."""


class Tracker:
    """A fake gh holding labels and issues. Copied from the real one, 2026-12-06, by reading only (gh 2.106.0 and GitHub's
    schema): `issues(labels: [...])` finds an issue with any of the labels; a label GitHub does not have is null; an issue
    made with a label it lacks gets that label made, with no description; the fields of one mutation run in order, and one
    that fails is null in the answer while the others still run, with gh exiting 1.
    `cut` = (n, 'before' or 'after'): the run ends at its nth write, not sent or sent with its answer lost. `half` = n: of
    the next mutation that moves labels, only the first n fields work."""

    def __init__(self):
        self.labels, self.issues, self.writes, self.cut, self.half = {CURRENT, 'spec', 'side-quest'}, {}, 0, None, None

    def add(self, number, title, labels=(), parent=None, assignees=(), state='OPEN', body=''):
        self.issues[number] = {'title': title, 'labels': set(labels), 'parent': parent, 'assignees': set(assignees),
                               'state': state, 'body': body}
        return self

    def holding(self, label):
        return sorted(n for n, i in self.issues.items() if label in i['labels'])

    def holds(self):
        return copy.deepcopy((self.labels, self.issues))

    def __call__(self, args):
        if args[:2] == ['repo', 'view']:
            return json.dumps({'owner': {'login': 'o'}, 'name': 'r'})
        assert args[0] == 'api', args
        query = next((a[len('query='):] for a in args if a.startswith('query=')), '')
        if '--method' not in args and not query.startswith('mutation'):
            return json.dumps(self.read(args, query))
        self.writes += 1
        if self.cut == (self.writes, 'before'):
            raise Cut
        answer = self.mutate(query) if query else self.post(args)
        if self.cut == (self.writes, 'after'):
            raise Cut
        return json.dumps(answer)

    def node(self, n):
        i = self.issues[n]

        def up(p):
            return None if p is None else {'number': p, 'state': self.issues[p]['state'], 'parent': up(self.issues[p]['parent']),
                                           'title': self.issues[p]['title'],
                                           'labels': {'nodes': [{'name': x} for x in sorted(self.issues[p]['labels'])]}}
        return {'id': f'I{n}', 'number': n, 'title': i['title'], 'state': i['state'], 'body': i['body'],
                'labels': {'nodes': [{'name': x} for x in sorted(i['labels'])]}, 'comments': {'nodes': [{'body': c} for c in i.get('comments', ())]},
                'assignees': {'nodes': [{'id': f'U_{a}', 'login': a} for a in sorted(i['assignees'])]}, 'parent': up(i['parent'])}

    def rest(self, n):
        i = self.issues[n]
        return {'number': n, 'title': i['title'], 'state': i['state'].lower(), 'body': i['body'],
                'labels': [{'name': x} for x in sorted(i['labels'])], 'assignees': [{'login': a} for a in i['assignees']],
                'issue_dependencies_summary': {'blocked_by': 0}}

    def read(self, args, query):
        if 'sideQuests' in query:
            return self.board()
        if 'i880: ' in query:  # the ticket a map piece waits on (board_quest)
            return {'data': {'i880': {'issue': board_samples.MAP_EXTRA[880]}}}
        if query:
            asked = re.search(r'issues\(labels:(\[[^\]]*\])', query)
            wanted = set(json.loads(asked[1])) if asked else None
            found = [self.node(n) for n, i in sorted(self.issues.items(), reverse='direction:DESC' in query)
                     if (i['labels'] & wanted if asked else i['state'] == 'OPEN')]
            ids = {alias: {'id': 'L_' + name} if name in self.labels else None
                   for alias, name in re.findall(r'(\w+):label\(name:"([^"]+)"\)', query)}
            return {'data': {'repository': {'issues': {'nodes': found, 'pageInfo': {'hasNextPage': False, 'endCursor': None}}, **ids}}}
        if 'labels=milestone:current&state=open' in args[1]:
            return [self.rest(n) for n in self.holding(CURRENT) if self.issues[n]['state'] == 'OPEN']
        parent = int(re.search(r'issues/(\d+)/sub_issues', args[1])[1])
        return [self.rest(n) for n, i in sorted(self.issues.items()) if i['parent'] == parent]

    def board(self):
        """The board's own read: the sample tracker with the side quests held here in it."""
        answer = copy.deepcopy(board_samples.GRAPHQL)
        answer['data']['asks']['sideQuests']['nodes'] = [
            board_samples.issue_answer(n, i['title'], i['body'], assignees=sorted(i['assignees']), blocked_by=i.get('blocked_by', ()), above=(484,) if i['parent'] == 484 else ())
            for n, i in self.issues.items() if 'side-quest' in i['labels'] and i['state'] == 'OPEN']
        answer['data']['asks']['milestones']['nodes'] = [board_samples.milestone_node(484, CURRENT)]
        return answer

    def post(self, args):
        assert args[args.index('--method') + 1] == 'POST', args
        fields = [a.split('=', 1) for flag, a in zip(args, args[1:]) if flag == '-f']
        one = dict(fields)
        if 'repos/{owner}/{repo}/labels' in args:
            if one['name'] in self.labels:
                raise milestone.GhError('gh: Validation Failed (HTTP 422)')
            self.labels.add(one['name'])
            return {'node_id': 'L_' + one['name']}
        assert 'repos/{owner}/{repo}/issues' in args, args
        n = max(self.issues, default=0) + 1
        names = {v for k, v in fields if k == 'labels[]'}
        self.labels |= names
        self.add(n, one['title'], names, body=one['body'])
        return {'number': n, 'node_id': f'I{n}'}

    def mutate(self, query):
        fields = re.findall(r'\w+:(\w+)\(input:\{(.*?)\}\)\{clientMutationId\}', query)
        assert fields and len(fields) == query.count('input:'), query
        works = len(fields)
        if self.half is not None and 'LabelsToLabelable' in query:
            works, self.half = self.half, None
        for name, given in fields[:works]:
            issue = self.issues[int(re.search(r'(?:Id|^id):"I(\d+)"', given)[1])]
            ids = re.findall(r'"(?:L|U)_([^"]+)"', given)
            if name == 'addLabelsToLabelable':
                assert set(ids) <= self.labels, ids
                issue['labels'] |= set(ids)
            elif name == 'removeLabelsFromLabelable':
                issue['labels'] -= set(ids)
            elif name == 'removeAssigneesFromAssignable':
                issue['assignees'] -= set(ids)
            elif name == 'reopenIssue':
                issue['state'] = 'OPEN'
            elif name == 'closeIssue':
                issue['state'] = 'CLOSED'
            elif name == 'updateIssue':
                issue['body'] = json.loads(re.search(r'body:(".*")$', given, re.S)[1])
            else:
                raise AssertionError(name)
        if works < len(fields):
            raise milestone.GhError('gh: Something went wrong while executing your query')
        return {'data': {}}


class Milestones(unittest.TestCase):
    def setUp(self):
        self.notes = tempfile.TemporaryDirectory()
        self.addCleanup(self.notes.cleanup)
        self.live = []  # the sessions herdr lists
        self.today = '2026-12-06'
        self.gh = Tracker().add(183, 'Off the Road', ['spec']).add(646, 'Loose tickets', ['spec'], 183)
        self.gh.add(484, 'Map: the Road to the Beta (Wayfinder)', ['spec', 'wayfinder:map', CURRENT], 183)

    def herdr(self):
        if isinstance(self.live, Exception):
            raise self.live
        return {'id': 'cli:agent:list', 'result': {'agents': [
            board_samples.herdr_agent(*n) if isinstance(n, tuple) else board_samples.herdr_agent(n) if ':' in n else board_samples.herdr_agent(f'w7:pB{i}', n) for i, n in enumerate(self.live)]}}

    def gather(self):
        """The board's facts, by its own gatherer."""
        at = {k: os.path.join(self.notes.name, k) for k in ('runs', 'proc', 'test_dir')}
        for k in ('runs', 'proc'):
            os.makedirs(at[k], exist_ok=True)
        return statusboard.Gatherer(run_gh=self.gh, clock=lambda: 1796264040.0, list_agents=self.herdr, list_worktrees=dict, notes=self.notes.name, **at)()

    def run_it(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = milestone.main(list(argv), run_gh=self.gh, list_agents=self.herdr, notes=self.notes.name, today=self.today, gather=self.gather)
        return code, out.getvalue(), err.getvalue()

    def start_list(self):
        """The tickets the session-start list offers, and its warnings."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(frontier.main([], run_gh=self.gh, cases='/nonexistent'), 0)
        return [int(n) for n in re.findall(r'^#(\d+)', out.getvalue(), re.M)], out.getvalue(), err.getvalue()


class Start(Milestones):
    def test_a_run_cut_short_after_a_write_still_tells_the_board(self):
        self.gh.cut = (1, 'after')
        with self.assertRaises(Cut):
            self.run_it('start', 'Better sound')
        self.assertTrue(kf_state.read(os.path.join(self.notes.name, 'board'), 'read-again'))

    def test_a_board_that_cannot_be_told_does_not_fail_the_command(self):
        with open(os.path.join(self.notes.name, 'board'), 'w'):  # a file where the folder goes
            pass
        code, out, err = self.run_it('start', 'Better sound')
        self.assertEqual(code, 0, err)
        self.assertIn('Better sound', out)
        self.assertIn('the board shows it within 2 minutes', err)

    def test_a_name_makes_a_map_that_is_current_and_the_old_one_is_paused_with_its_tickets(self):
        self.gh.add(574, 'The Updater', ['ready-for-agent'], 484, ['ReyesPascal'])
        code, out, _ = self.run_it('start', 'Better search')
        self.assertEqual((code, self.gh.holding(CURRENT), self.gh.holding(PAUSED)), (0, [647], [484]))
        new, old = self.gh.issues[647], self.gh.issues[484]
        self.assertEqual((new['title'], new['labels']), ('Map: the Road to Better search', {'spec', CURRENT}))
        self.assertEqual((old['state'], old['labels']), ('OPEN', {'spec', 'wayfinder:map', PAUSED}))
        self.assertEqual((self.gh.issues[574]['parent'], self.gh.issues[574]['assignees']), (484, {'ReyesPascal'}))
        self.assertEqual(out, 'Current: #647 Better search\nPaused: #484 The Beta\n')

    def test_the_first_milestone_ever(self):
        del self.gh.issues[484]
        self.gh.labels.clear()
        self.assertEqual(self.run_it('start', 'Better search')[0], 0)
        self.assertEqual(self.gh.holding(CURRENT), [647])

    def test_run_twice_the_second_run_writes_nothing(self):
        for again in ('Better search', 'better  search', 'the Better search'):
            with self.subTest(again):
                self.run_it('start', 'Better search')
                held, writes = self.gh.holds(), self.gh.writes
                self.assertEqual(self.run_it('start', again)[:2], (0, 'Current: #647 Better search\nPaused: #484 The Beta\n'))
                self.assertEqual((self.gh.holds(), self.gh.writes), (held, writes))

    def test_a_name_the_board_would_not_show_as_written_is_refused_before_any_write(self):
        for name in ('', '  ', 'Search (fast)', 'Search (map #9)'):
            with self.subTest(name), self.assertRaises(SystemExit) as end:
                self.run_it('start', name)
            self.assertEqual((end.exception.code, self.gh.writes), (2, 0))

    def test_github_failing_is_one_line_and_exit_1(self):
        def down(args):
            raise milestone.GhError('HTTP 502')
        self.gh = down
        self.assertEqual(self.run_it('start', 'Better search'), (1, '', 'milestone.py: HTTP 502\n'))
        self.gh = lambda args: '<html>Service unavailable</html>'
        code, out, err = self.run_it('list')
        self.assertEqual((code, out, len(err.splitlines())), (1, '', 1))


class SideQuests(Milestones):
    """A new Milestone clears the side quests that are only offered (#767)."""

    def setUp(self):
        super().setUp()
        side = ['side-quest', 'ready-for-agent']
        self.gh.add(590, 'Tidy the lamps', side, 646).add(591, 'Wax the wicks', side, 646).add(592, 'Claimed', side, 646, ['me'])
        self.gh.add(593, 'Saved', side, 646, body='Saved: branch side-593, the tests').add(594, 'Picked', side, 646, body='In line: the owner picked it')
        self.gh.add(595, 'An agent is on it', side, 646).add(596, "The Road's own", side, 484).add(597, 'Done', side, 646, state='CLOSED')
        self.live = ['b595']
        kf_state.write_agent_record(self.notes.name, {'name': 'b595', 'ticket': 595, 'cwd': '/code/wt', 'doing': 'Building', 'report': None, 'started': '2026-12-03T02:00:00Z'})

    def test_start_takes_the_label_off_the_offered_ones_alone_and_names_them(self):
        before = self.gh.holds()[1]
        code, out, err = self.run_it('start', 'Better search')
        self.assertEqual((code, err, self.gh.holding('side-quest')), (0, '', [592, 593, 594, 595, 596, 597]))
        self.assertIn('No longer offered as side quests (the tickets stay open): #590 Tidy the lamps; #591 Wax the wicks\n', out)
        for n in (590, 591):
            self.assertEqual(self.gh.issues[n], dict(before[n], labels={'ready-for-agent'}))

    def cleared(self):
        """The side quests `start` took the label off."""
        before = set(self.gh.holding('side-quest'))
        code, _, err = self.run_it('start', 'Better search')
        self.assertEqual((code, err), (0, ''))
        return sorted(before - set(self.gh.holding('side-quest')))

    def test_a_picked_one_that_waits_on_other_work_keeps_it(self):  # the box lists it under Available
        self.gh.issues[594]['blocked_by'] = [(646, 'Loose tickets', 'OPEN')]
        self.assertEqual(self.cleared(), [590, 591])

    def test_one_accepted_then_stopped_keeps_it(self):  # resume.md, "When the Milestone is switched": no claim, work on a branch
        self.gh.issues[590]['body'] = 'Tidy them.\r\n\r\nPicked up: branch side-590, half the tests\r\n'
        self.gh.issues[591]['comments'] = ['On it.', 'Saved: branch side-591 at ad91a7e9, half-done work on wip-side-591; the tests']
        self.assertEqual(self.cleared(), [])

    def test_one_accepted_after_the_boards_read_keeps_it(self):
        read = self.gather

        def then_accepted():
            snap = read()
            self.gh.issues[590]['assignees'] = {'me'}
            self.gh.issues[591]['body'] = 'In line: the owner picked it'
            return snap
        self.gather = then_accepted
        self.assertEqual(self.cleared(), [])

    def test_one_accepted_as_the_label_goes_gets_it_back_and_is_named(self):
        mutate = self.gh.mutate

        def at_once(query):
            if 'L_side-quest' in query and 'removeLabels' in query:
                self.gh.issues[590]['assignees'] = {'me'}
            return mutate(query)
        self.gh.mutate = at_once
        _, out, _ = self.run_it('start', 'Better search')
        self.assertEqual(self.gh.holding('side-quest'), [590, 592, 593, 594, 595, 596, 597])
        self.assertIn('Accepted just now, so still side quests: #590 Tidy the lamps\n', out)

    def test_a_run_that_fails_after_the_labels_are_off_has_named_them(self):
        for fails in ('L_side-quest', 'L_' + CURRENT):  # the answer to that write is lost: the next run finds no label to name
            with self.subTest(fails):
                self.setUp()
                mutate = self.gh.mutate

                def lost(query, mutate=mutate, fails=fails):
                    mutate(query)
                    if fails in query:
                        raise milestone.GhError('HTTP 502')
                self.gh.mutate = lost
                code, out, _ = self.run_it('start', 'Better search')
                self.assertEqual((code, self.gh.holding('side-quest')), (1, [592, 593, 594, 595, 596, 597]))
                self.assertIn('#590 Tidy the lamps; #591 Wax the wicks\n', out)

    def test_back_and_a_start_of_the_current_one_leave_them(self):
        self.run_it('start', 'The Beta')
        self.gh.labels |= {PAUSED}
        self.gh.add(700, 'Map: the Road to Better sound', ['spec', PAUSED])
        self.assertEqual(self.run_it('back', '700')[0], 0)
        self.assertEqual(len(self.gh.holding('side-quest')), 8)

    def test_with_herdr_unreadable_nothing_is_written(self):
        self.live = OSError('no herdr')
        code, _, err = self.run_it('start', 'Better search')
        self.assertEqual((code, self.gh.writes), (1, 0))
        self.assertIn('cannot tell which side quests are only offered, so nothing is changed: could not read herdr', err)


class GoBack(Milestones):
    def setUp(self):
        super().setUp()
        self.gh.labels |= {PAUSED, FINISHED}
        self.gh.issues[484]['labels'] = {'spec', PAUSED}
        self.gh.add(574, 'The Updater', ['spec'], 484, ['ReyesPascal']).add(575, 'Its helper', ['ready-for-agent'], 574, ['ReyesPascal'])
        self.gh.add(573, 'The proof', ['ready-for-agent'], 484, ['ReyesPascal']).add(572, 'Done', [], 484, ['ReyesPascal'], 'CLOSED')
        self.gh.add(590, 'Off the Road', [], 183, ['ReyesPascal'])
        self.gh.add(647, 'Map: the Road to Better search', ['spec', CURRENT]).add(648, 'A step', [], 647, ['ReyesPascal'])

    def claimed(self):
        return sorted(n for n, i in self.gh.issues.items() if i['assignees'])

    def test_a_paused_one_is_current_again_the_other_paused(self):
        for words in ('the Beta', 'beta', 'The Beta', '484', '#484'):
            with self.subTest(words):
                self.gh.issues[484]['labels'], self.gh.issues[647]['labels'] = {'spec', PAUSED}, {'spec', CURRENT}
                self.assertEqual(self.run_it('back', words)[0], 0)
                self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(PAUSED)), ([484], [647]))

    def test_its_open_tickets_at_any_depth_are_free_and_no_others(self):
        out = self.run_it('back', 'the Beta')[1]
        self.assertEqual(self.claimed(), [572, 590, 648])
        self.assertIn('Free to start again: #573, #574, #575\n', out)
        self.assertIn(573, self.start_list()[0])

    def test_a_ticket_a_live_session_is_on_stays_claimed_with_its_spec(self):
        self.live = ['b574-575']
        kf_state.write_agent_record(self.notes.name, {'name': 'b574-575', 'ticket': 575})
        kf_state.write_agent_record(self.notes.name, {'name': 'gone', 'ticket': 573})
        out = self.run_it('back', 'the Beta')[1]
        self.assertEqual(self.claimed(), [572, 574, 575, 590, 648])
        self.assertIn('Still claimed, a live session is on it: #574, #575 (b574-575)\n', out)

    def test_a_lead_on_a_spec_keeps_the_specs_tickets(self):
        self.live = ['lead-574']
        kf_state.write_now(self.notes.name, 'lead-574', {'session': 'lead-574', 'at': '2026-12-06T10:00:00Z', 'ticket': 574})
        self.run_it('back', 'the Beta')
        self.assertEqual(self.claimed(), [572, 574, 575, 590, 648])

    def test_a_ticket_a_live_session_with_no_name_is_on_stays_claimed(self):  # #656: one the owner opened by hand
        self.live = ['w7:pAR', 'b1']
        for pane, ticket in (('w7:pAR', 574), ('w7:pA9', 573)):  # w7:pA9 is closed
            kf_state.write_now(self.notes.name, pane, {'session': pane, 'at': '2026-12-06T10:00:00Z', 'ticket': ticket})
        code, out, _ = self.run_it('back', 'the Beta')
        self.assertEqual((code, self.claimed()), (0, [572, 574, 575, 590, 648]))
        self.assertIn('Still claimed, a live session is on it: #574, #575 ("Work on the lamps")\n', out)

    def test_a_named_session_is_live_by_its_panes_id_too_and_only_its_newer_now_file_counts(self):
        # #656 review: renamed after its last kf-now; or named, but its kf-now could not read herdr and filed under the pane
        def says(session, ticket, at):
            kf_state.write_now(self.notes.name, session, {'session': session, 'at': f'2026-12-06T{at}:00Z', 'ticket': ticket})
        self.live = [('w7:pAR', 'side-quests')]
        for pane, name, kept in (((574, '10:00'), None, [574, 575]), ((574, '10:00'), (573, '09:00'), [574, 575]),
                                 ((573, '09:00'), (574, '10:00'), [574, 575])):
            with self.subTest(pane=pane, name=name):
                self.gh.issues[484]['labels'], self.gh.issues[647]['labels'] = {'spec', PAUSED}, {'spec', CURRENT}
                for n in (573, 574, 575):
                    self.gh.issues[n]['assignees'] = {'ReyesPascal'}
                says('w7:pAR', *pane)
                if name:
                    says('side-quests', *name)
                out = self.run_it('back', 'the Beta')[1]
                self.assertEqual(self.claimed(), [572, *kept, 590, 648])
                self.assertIn('Still claimed, a live session is on it: #574, #575 (side-quests)\n', out)

    def test_a_lead_on_the_map_itself_keeps_no_ticket(self):
        self.live = ['lead']
        kf_state.write_now(self.notes.name, 'lead', {'session': 'lead', 'at': '2026-12-06T10:00:00Z', 'ticket': 484})
        self.run_it('back', 'the Beta')
        self.assertEqual(self.claimed(), [572, 590, 648])

    def test_with_herdr_unreadable_nothing_is_freed_or_switched(self):
        self.live = OSError('herdr: connection refused')
        held = self.gh.holds()
        code, _, err = self.run_it('back', 'the Beta')
        self.assertEqual((code, self.gh.holds()), (1, held))
        self.assertIn('herdr: connection refused', err)

    def test_run_twice_the_second_run_writes_nothing_and_takes_no_claim(self):
        self.run_it('back', 'the Beta')
        self.gh.issues[573]['assignees'] = {'ReyesPascal'}  # started since
        held, writes = self.gh.holds(), self.gh.writes
        self.assertEqual(self.run_it('back', 'the Beta')[0], 0)
        self.assertEqual((self.gh.holds(), self.gh.writes), (held, writes))

    def test_starting_a_paused_one_by_its_name_goes_back_to_it(self):
        self.run_it('start', 'the Beta')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(PAUSED), self.claimed()), ([484], [647], [572, 590, 648]))

    def test_a_paused_one_whose_map_was_closed_is_opened(self):
        self.gh.issues[484]['state'] = 'CLOSED'
        self.run_it('back', 'the Beta')
        self.assertEqual((self.gh.issues[484]['state'], self.gh.holding(CURRENT)), ('OPEN', [484]))

    def test_one_not_known_or_finished_is_refused_with_nothing_written(self):
        self.gh.issues[484]['labels'] = {'spec', FINISHED}
        held = self.gh.holds()
        for words, said in (('the Moon', 'no Milestone is called "the Moon"'), ('#590', 'no Milestone is called "#590"'),
                            ('the Beta', '#484 The Beta is finished')):
            with self.subTest(words):
                code, _, err = self.run_it('back', words)
                self.assertEqual((code, self.gh.holds()), (1, held))
                self.assertIn(said, err)

    def test_two_paused_ones_of_one_name_are_told_apart_by_number(self):
        self.gh.add(700, 'Map: the Beta', [PAUSED])
        held = self.gh.holds()
        code, _, err = self.run_it('back', 'the Beta')
        self.assertEqual((code, self.gh.holds()), (1, held))
        self.assertIn('#700 and #484 are both called that: give the number', err)
        self.run_it('back', '#700')
        self.assertEqual(self.gh.holding(CURRENT), [700])


class List(Milestones):
    def test_current_then_paused_then_finished_with_its_date_and_nothing_written(self):
        self.gh.labels |= {PAUSED, FINISHED}
        self.gh.add(700, 'Map: the Road to Better search', [PAUSED]).add(710, 'Map: the Road to the TV', [PAUSED], state='CLOSED')
        self.gh.add(300, 'Map: the Lantern', [FINISHED], state='CLOSED', body='## Destination\n\nLit.\n\nFinished: 2026-11-20\n')
        held = self.gh.holds()
        self.assertEqual(self.run_it('list'), (0, 'Current: #484 The Beta\nPaused: #710 The TV\nPaused: #700 Better search\n'
                                                  'Finished: #300 The Lantern (2026-11-20)\n', ''))
        self.assertEqual((self.gh.holds(), self.gh.writes), (held, 0))

    def test_a_finished_one_still_on_the_board_is_said_once_as_both(self):
        self.gh.issues[484].update(labels={CURRENT, FINISHED}, body='Finished: 2026-12-06')
        self.assertEqual(self.run_it('list')[1], 'Current, finished: #484 The Beta (2026-12-06)\n')

    def test_none_current_two_current_and_a_closed_current_map_are_said(self):
        self.gh.issues[484]['labels'] = {PAUSED}
        self.assertEqual(self.run_it('list')[1], 'No Milestone is current.\nPaused: #484 The Beta\n')
        self.gh.issues[484].update(labels={CURRENT}, state='CLOSED')
        self.assertEqual(self.run_it('list')[1], 'Current: #484 The Beta (its map is closed, so the board does not show it: '
                                                 '`back 484` opens it)\n')
        self.gh.issues[484]['state'] = 'OPEN'
        self.gh.add(700, 'Map: the TV', [CURRENT])
        self.assertEqual(self.run_it('list')[1], 'Two Milestones are current: `back <n>` with the right one pauses the other.\n'
                                                 'Current: #700 The TV\nCurrent: #484 The Beta\n')


class DoneList(Milestones):
    BODY = '## Destination\n\nThe lamps are lit.\n\n## Not yet specified\n\n- **Notes:** last.\n'

    def setUp(self):
        super().setUp()
        self.gh.issues[484]['body'] = self.BODY

    def test_its_lines_are_written_in_the_current_milestones_map_and_the_rest_of_its_text_is_kept(self):
        code, out, _ = self.run_it('done-list', 'the Beta', 'A film never plays as its sample', 'The list shows within 5 seconds')
        self.assertEqual((code, self.gh.issues[484]['body']), (0, self.BODY + (
            '\n## Done list\n\n- [ ] A film never plays as its sample\n- [ ] The list shows within 5 seconds\n')))
        self.assertIn('Done when (0 of 2):\n  [ ] A film never plays as its sample\n  [ ] The list shows within 5 seconds\n', out)

    def test_a_line_kept_in_a_changed_list_keeps_its_proof_and_the_same_list_writes_nothing(self):
        self.run_it('done-list', 'the Beta', 'It plays', 'It lists')
        self.run_it('tick', 'It plays', '--proof', 'the full check of 5 December')
        self.run_it('done-list', 'the Beta', 'It lists fast', 'It plays')
        held, writes = self.gh.holds(), self.gh.writes
        self.assertEqual(self.gh.issues[484]['body'], self.BODY + (
            '\n## Done list\n\n- [ ] It lists fast\n- [x] It plays\n  Proof: the full check of 5 December\n'))
        self.assertEqual(self.run_it('done-list', 'the Beta', 'It lists fast', 'It plays')[0], 0)
        self.assertEqual((self.gh.holds(), self.gh.writes), (held, writes))

    def test_a_list_in_the_middle_of_a_text_typed_on_github_is_changed_in_its_place(self):
        self.gh.issues[484]['body'] = 'Top “quoted” \\ {x}\r\n\r\n## Done list\r\n\r\n- [ ] It plays\r\n\r\n## Out of scope\r\n\r\n- Candles.\r\n'
        self.run_it('tick', 'it  plays', '--proof', 'your word, 6 December')
        self.assertEqual(self.gh.issues[484]['body'], 'Top “quoted” \\ {x}\r\n\r\n## Done list\r\n\r\n- [x] It plays\r\n  Proof: your word, 6 December\r\n'
                                                      '\r\n## Out of scope\r\n\r\n- Candles.\r\n')

    # text someone wrote around the lines, in every place the review lost it from (#647)
    AROUND = ('Top.\n\n## Done List \n\nThe owner approved these.\n\n* [ ] It plays\n  on the TV\n  - not the phone\n    yet\n- [ ] It lists\n\n'
              '- a plain bullet\n\nA note below.\n\n### Why these\n\nBecause.\n\n# Later\n\n- [ ] not a line of it\n\n  \n')

    def test_a_tick_and_an_untick_change_only_that_line_and_its_proof(self):
        self.gh.issues[484]['body'] = self.AROUND
        self.assertEqual(self.run_it('tick', 'It plays on the TV', '--proof', 'one')[0], 0)
        self.assertEqual(self.gh.issues[484]['body'], self.AROUND.replace('* [ ] It plays\n  on the TV\n', '* [x] It plays\n  on the TV\n  Proof: one\n'))
        self.assertIn('Done when (1 of 2):', self.run_it('list')[1])
        self.assertEqual(self.run_it('untick', 'It plays on the TV')[0], 0)
        self.assertEqual(self.gh.issues[484]['body'], self.AROUND)

    def test_a_changed_list_leaves_the_text_around_its_lines(self):
        self.gh.issues[484]['body'] = self.AROUND
        self.run_it('tick', 'It lists', '--proof', 'one')
        self.assertEqual(self.run_it('done-list', 'the Beta', 'It starts', 'It plays on the TV', 'It sings', 'It lists', 'It ends')[0], 0)
        added = self.AROUND.replace('* [ ] It plays', '- [ ] It starts\n* [ ] It plays').replace(
            '- [ ] It lists\n', '- [ ] It sings\n- [x] It lists\n  Proof: one\n- [ ] It ends\n')
        self.assertEqual(self.gh.issues[484]['body'], added)
        self.assertEqual(self.run_it('done-list', 'the Beta', 'It lists', 'It hums')[0], 0)
        body = self.gh.issues[484]['body']
        self.assertIn('Done when (1 of 2):\n  [x] It lists (proof: one)\n  [ ] It hums\n', self.run_it('list')[1])
        self.assertEqual(re.sub(r'(?m)^[-*] \[[ x]\] It .*\n(  on the TV\n|  Proof: .*\n)*', '', body),
                         re.sub(r'(?m)^[-*] \[[ x]\] It .*\n(  on the TV\n)*', '', self.AROUND))

    def test_a_list_is_written_under_a_heading_that_has_only_words(self):
        self.gh.issues[484]['body'] = 'Top.\n\n## Done list\nTo be written.\n\n## Out of scope\n'
        self.run_it('done-list', 'the Beta', 'It plays')
        self.assertEqual(self.gh.issues[484]['body'], 'Top.\n\n## Done list\n\n- [ ] It plays\n\nTo be written.\n\n## Out of scope\n')
        self.gh.issues[484]['body'] = '## Done list\r\n\r\nTo be written.'
        self.run_it('done-list', 'the Beta', 'It plays')
        self.assertEqual(self.gh.issues[484]['body'], '## Done list\r\n\r\n- [ ] It plays\r\n\r\nTo be written.')

    def test_a_new_list_keeps_the_maps_last_characters(self):
        for body, between in (('Top.  ', '\n\n'), ('Top.\r\n', '\r\n'), ('Top.\n\n\n', ''), ('', '')):
            with self.subTest(body):
                self.gh.issues[484]['body'] = body
                self.run_it('done-list', 'the Beta', 'It plays')
                nl = '\r\n' if '\r' in body else '\n'
                self.assertEqual(self.gh.issues[484]['body'], f'{body}{between}## Done list{nl}{nl}- [ ] It plays{nl}')

    def test_a_line_ticked_by_hand_with_no_proof_can_be_unticked(self):
        self.gh.issues[484]['body'] = '## Done list\n\n- [x] It plays'
        self.run_it('untick', 'It plays')
        self.assertEqual(self.gh.issues[484]['body'], '## Done list\n\n- [ ] It plays')

    def test_a_line_is_ticked_only_with_its_proof(self):
        self.run_it('done-list', 'the Beta', 'It plays', 'It lists')
        held = self.gh.holds()
        for argv in (['tick', 'It plays'], ['tick', 'It plays', '--proof', ' ']):
            with self.subTest(argv), self.assertRaises(SystemExit) as end:
                self.run_it(*argv)
            self.assertEqual((end.exception.code, self.gh.holds()), (2, held))
        code, out, _ = self.run_it('tick', 'It plays', '--proof', 'the full check of 5 December')
        self.assertEqual((code, out), (0, 'Current: #484 The Beta\nDone when (1 of 2):\n'
                                          '  [x] It plays (proof: the full check of 5 December)\n  [ ] It lists\n'))

    def test_a_line_ticked_by_hand_with_no_proof_is_not_met(self):
        self.gh.issues[484]['body'] = '## Done list\n\n- [x] It plays\n'
        self.assertIn('Done when (0 of 1):\n  [ ] It plays\n', self.run_it('list')[1])

    def test_ticking_twice_writes_once_and_keeps_the_first_proof(self):
        self.run_it('done-list', 'the Beta', 'It plays')
        self.run_it('tick', 'It plays', '--proof', 'one')
        held, writes = self.gh.holds(), self.gh.writes
        self.assertEqual(self.run_it('tick', 'It plays', '--proof', 'two')[0], 0)
        self.assertEqual((self.gh.holds(), self.gh.writes), (held, writes))

    def test_a_line_proved_broken_is_open_again_and_the_owner_is_not_asked_whether_it_is_finished(self):
        self.run_it('done-list', 'the Beta', 'It plays', 'It lists')
        for line in ('It plays', 'It lists'):
            self.run_it('tick', line, '--proof', 'the full check of 5 December')
        code, out, _ = self.run_it('untick', 'it plays')
        self.assertEqual((code, out), (0, 'Current: #484 The Beta\nDone when (1 of 2):\n  [ ] It plays\n'
                                          '  [x] It lists (proof: the full check of 5 December)\n'))
        held, writes = self.gh.holds(), self.gh.writes
        self.assertEqual(self.run_it('untick', 'It plays')[0], 0)
        self.assertEqual((self.gh.holds(), self.gh.writes), (held, writes))

    def test_the_last_line_met_says_to_ask_the_owner_by_name_and_finishes_nothing(self):
        self.run_it('done-list', 'the Beta', 'It plays')
        out = self.run_it('tick', 'It plays', '--proof', 'one')[1]
        self.assertIn('Every line is met. Ask the owner: "Is the Beta finished?" Only their yes finishes it.\n', out)
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(FINISHED)), ([484], []))

    def test_what_cannot_be_written_is_refused_with_nothing_written(self):
        self.gh.labels |= {PAUSED}
        self.gh.add(700, 'Map: the TV', [PAUSED])
        self.run_it('done-list', 'the Beta', 'It plays')
        held = self.gh.holds()
        for argv, said in ((['done-list', 'the TV', 'A'], '#700 The TV is paused'), (['done-list', 'the Moon', 'A'], 'no Milestone'),
                           (['done-list', 'the Beta', 'A', ' a '], 'twice'), (['tick', 'It sings', '--proof', 'x'], 'no line "It sings"'),
                           (['untick', 'It sings'], 'no line "It sings"')):
            with self.subTest(argv):
                code, _, err = self.run_it(*argv)
                self.assertEqual((code, self.gh.holds()), (1, held))
                self.assertIn(said, err)


class Finish(Milestones):
    MET = '## Destination\n\nLit.\n\n## Done list\n\n- [x] It plays\n  Proof: the full check of 5 December\n'

    def setUp(self):
        super().setUp()
        self.gh.issues[484]['body'] = self.MET
        self.gh.add(574, 'The Updater', ['ready-for-agent'], 484)

    def test_the_owners_yes_marks_it_finished_with_the_date_and_it_stays_open_and_current(self):
        code, out, _ = self.run_it('finish', 'the Beta')
        self.assertEqual((code, out), (0, 'Current, finished: #484 The Beta (2026-12-06)\nDone when (1 of 1):\n'
                                          '  [x] It plays (proof: the full check of 5 December)\n'))
        beta = self.gh.issues[484]
        self.assertEqual((beta['state'], beta['labels']), ('OPEN', {'spec', 'wayfinder:map', CURRENT, FINISHED}))
        self.assertEqual(beta['body'], 'Finished: 2026-12-06\n\n' + self.MET)
        self.assertEqual((self.gh.issues[574]['parent'], self.gh.issues[574]['state']), (484, 'OPEN'))

    def test_run_twice_even_a_day_later_the_second_run_writes_nothing(self):
        self.run_it('finish', 'the Beta')
        held, writes = self.gh.holds(), self.gh.writes
        self.today = '2026-12-07'
        self.assertEqual(self.run_it('finish', 'the Beta')[0], 0)
        self.run_it('start', 'Better search')
        archived, after = self.gh.holds(), self.gh.writes
        self.assertEqual(self.run_it('finish', '#484')[0], 0)  # archived: finished all the same
        self.assertEqual((self.gh.holds(), self.gh.writes), (archived, after))
        self.assertEqual(held[1][484]['body'], archived[1][484]['body'])
        self.assertGreater(after, writes)

    def test_one_whose_list_is_not_met_or_not_there_or_that_is_paused_is_refused(self):
        for body, labels, said in (('', {CURRENT}, 'has no Done list'), (self.MET + '- [ ] It lists\n', {CURRENT}, 'not met yet: It lists'),
                                   (self.MET, {PAUSED}, 'is paused')):
            with self.subTest(said):
                self.gh.issues[484].update(body=body, labels=labels)
                held = self.gh.holds()
                code, _, err = self.run_it('finish', 'the Beta')
                self.assertEqual((code, self.gh.holds()), (1, held))
                self.assertIn(said, err)

    def test_closing_its_last_ticket_finishes_nothing(self):
        self.gh.issues[574]['state'] = 'CLOSED'
        self.run_it('list')
        self.assertEqual((self.gh.issues[484]['state'], self.gh.holding(FINISHED)), ('OPEN', []))

    def test_a_finished_ones_done_list_is_not_changed(self):
        self.run_it('finish', 'the Beta')
        held = self.gh.holds()
        code, _, err = self.run_it('done-list', 'the Beta', 'It sings')
        self.assertEqual((code, self.gh.holds()), (1, held))
        self.assertIn('is finished', err)

    def test_a_finished_ones_line_is_not_opened_again(self):
        self.run_it('finish', 'the Beta')
        held = self.gh.holds()
        code, _, err = self.run_it('untick', 'It plays')
        self.assertEqual((code, self.gh.holds()), (1, held))
        self.assertIn('#484 The Beta is finished', err)

    def test_setting_the_next_one_archives_it_closed_with_its_date_its_leftovers_under_it(self):
        self.run_it('finish', 'the Beta')
        self.today = '2026-12-09'
        out = self.run_it('start', 'Better search')[1]
        self.assertTrue(out.startswith('Current: #647 Better search\nFinished: #484 The Beta (2026-12-06)\n'), out)
        beta = self.gh.issues[484]
        self.assertEqual((beta['state'], beta['labels']), ('CLOSED', {'spec', 'wayfinder:map', FINISHED}))
        self.assertEqual((self.gh.issues[574]['parent'], self.gh.issues[574]['state']), (484, 'OPEN'))

    def test_going_back_to_a_paused_one_archives_it_too(self):
        self.run_it('finish', 'the Beta')
        self.gh.labels |= {PAUSED}
        self.gh.add(700, 'Map: the TV', [PAUSED])
        self.run_it('back', 'the TV')
        self.assertEqual((self.gh.issues[484]['state'], self.gh.holding(CURRENT), self.gh.holding(PAUSED)), ('CLOSED', [700], []))

    def test_its_name_can_be_used_again(self):
        self.run_it('finish', 'the Beta')
        self.run_it('start', 'the Beta')
        self.run_it('start', 'the Beta')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(FINISHED)), ([647], [484]))


class SessionStart(Milestones):
    """What `frontier.py` offers a new session while a Milestone is paused, and once it is gone back to."""

    def test_nothing_of_a_paused_milestone_is_offered_until_it_is_gone_back_to(self):
        self.gh.add(573, 'The proof', ['ready-for-agent'], 484, ['ReyesPascal']).add(574, 'The Updater', ['spec'], 484)
        self.gh.add(575, 'Its helper', ['ready-for-agent'], 574).add(576, 'Free', ['ready-for-agent'], 484)
        self.assertEqual(self.start_list()[0], [576])
        self.run_it('start', 'Better search')
        self.gh.issues[573]['assignees'] = set()  # its agent finished, saved and gave up the claim
        offered, out, err = self.start_list()
        self.assertEqual((offered, err), ([], ''))
        for n in (484, 573, 574, 575, 576):
            self.assertNotIn(f'#{n}', out)
        self.gh.issues[573]['assignees'] = {'ReyesPascal'}  # a claim nobody gave up
        self.run_it('back', 'the Beta')
        offered, out, err = self.start_list()
        self.assertEqual((offered, err), ([573, 576], ''))
        self.assertNotIn('Better search', out + err)


    def test_a_finished_ones_leftovers_wait_for_the_next_sort_and_are_neither_offered_nor_loose(self):
        self.gh.issues[484]['body'] = Finish.MET
        self.gh.add(573, 'The proof', ['ready-for-agent'], 484).add(574, 'The Updater', ['spec'], 484)
        self.gh.add(575, 'Its helper', ['ready-for-agent'], 574).add(572, 'Done', [], 484, state='CLOSED')
        self.gh.add(571, 'Under a done one', [], 572).add(570, 'A lamp', ['side-quest'], 484).add(590, 'Really loose')
        self.run_it('finish', 'the Beta')
        for archived in (False, True):
            with self.subTest(archived=archived):
                if archived:
                    self.run_it('start', 'Better search')
                offered, out, err = self.start_list()
                said = "Left over from the Beta, which is finished: for a side quest or a later Milestone (only the owner's /side-quest or /milestone moves or starts one):\n"
                self.assertIn(said + '  #570 A lamp\n  #571 Under a done one\n  #573 The proof\n  #574 The Updater\n', out)
                self.assertEqual(offered, [])
                self.assertNotIn('#575', out)  # it comes with its spec
                self.assertIn('Its open specs: #646.', out)  # the finished map is none to build
                self.assertEqual(re.findall(r'#(\d+) ', err.split('lead', 1)[1].split(':', 1)[1]), ['590'])
                self.assertEqual('The Beta is finished' in out, not archived)


class CutShort(Milestones):
    """A run that ends at any write leaves one Milestone current; run again, it ends as if it had never been cut."""

    def cut_everywhere(self, *argv):
        self.gh.writes = 0
        whole, start = copy.deepcopy(self.gh), self.gh
        self.gh = whole
        self.assertEqual(self.run_it(*argv)[0], 0)
        self.assertGreater(whole.writes, 0)
        for cut in [(n, when) for n in range(1, whole.writes + 1) for when in ('before', 'after')]:
            with self.subTest(cut):
                self.gh = copy.deepcopy(start)
                self.gh.cut = cut
                with self.assertRaises(Cut):
                    self.run_it(*argv)
                self.assertEqual(len(self.gh.holding(CURRENT)), 1)
                self.gh.cut = None
                self.assertEqual(self.run_it(*argv)[0], 0)
                self.assertEqual(self.gh.holds(), whole.holds())
        self.gh = whole

    def test_start_with_side_quests_offered(self):
        self.gh.add(590, 'Tidy the lamps', ['side-quest'], 646).add(591, 'Claimed', ['side-quest'], 646, ['me'])
        self.cut_everywhere('start', 'Better search')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding('side-quest')), ([647], [591]))

    def test_start(self):
        self.cut_everywhere('start', 'Better search')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(PAUSED)), ([647], [484]))

    def test_back(self):
        self.gh.labels |= {PAUSED, FINISHED}
        self.gh.issues[484]['labels'] = {'spec', PAUSED}
        self.gh.add(573, 'The proof', [], 484, ['ReyesPascal']).add(647, 'Map: the Road to Better search', ['spec', CURRENT])
        self.cut_everywhere('back', 'the Beta')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(PAUSED), self.gh.issues[573]['assignees']), ([484], [647], set()))

    def test_done_list_tick_and_finish(self):
        self.cut_everywhere('done-list', 'the Beta', 'It plays')
        self.cut_everywhere('tick', 'It plays', '--proof', 'one')
        self.cut_everywhere('finish', 'the Beta')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(FINISHED), self.gh.issues[484]['state']), ([484], [484], 'OPEN'))
        self.cut_everywhere('start', 'Better search')
        self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(PAUSED), self.gh.issues[484]['state']), ([647], [], 'CLOSED'))

    def test_github_doing_half_of_a_finish_or_an_archive_is_put_right_by_the_next_run(self):
        whole = None
        for half in (None, 0, 1, 2, 3):
            with self.subTest(half):
                self.gh.issues = {484: {'title': 'Map: the Beta', 'labels': {CURRENT}, 'parent': None, 'assignees': set(), 'state': 'OPEN',
                                        'body': Finish.MET}}
                for argv in (['finish', 'the Beta'], ['start', 'Better search']):
                    self.gh.half = half
                    self.run_it(*argv)
                    self.assertNotEqual(self.gh.holding(CURRENT), [])
                    self.gh.half = None
                    self.assertEqual(self.run_it(*argv)[0], 0)
                whole = whole or self.gh.holds()
                self.assertEqual(self.gh.holds(), whole)
        self.assertEqual((self.gh.issues[484]['state'], self.gh.issues[484]['labels']), ('CLOSED', {FINISHED}))

    def test_github_gone_at_a_write_says_it_could_not_look_again(self):
        def gone(args, held=self.gh):
            if '--method' in args or any(a.startswith('query=mutation') for a in args):
                gone.down = True
            if getattr(gone, 'down', False):
                raise milestone.GhError('HTTP 502')
            return held(args)
        self.gh = gone
        self.assertEqual(self.run_it('start', 'Better search'), (1, '', 'milestone.py: HTTP 502. GitHub may have done only part of it, and '
                                                                        'what is current cannot be read. Run it again.\n'))

    def test_github_doing_half_a_switch_is_put_right_by_the_next_run(self):
        for half in range(4):
            with self.subTest(half):
                self.gh.issues[484].update(labels={CURRENT}, title='Map: Beta')
                self.gh.issues.pop(647, None)
                self.gh.half = half
                code, _, err = self.run_it('start', 'Better search')
                self.assertNotEqual(self.gh.holding(CURRENT), [])  # never none
                now = {0: '#484 Beta', 1: '#647 Better search and #484 Beta', 2: '#647 Better search and #484 Beta',
                       3: '#647 Better search and #484 Beta'}[half]
                self.assertEqual((code, err), (1, 'milestone.py: gh: Something went wrong while executing your query. GitHub may have '
                                                  f'done only part of it. Current now: {now}. Run it again.\n'))
                self.assertEqual(self.run_it('start', 'Better search')[0], 0)
                self.assertEqual((self.gh.holding(CURRENT), self.gh.holding(PAUSED)), ([647], [484]))


if __name__ == '__main__':
    unittest.main()

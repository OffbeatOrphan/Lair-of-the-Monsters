"""Tests for frontier.py (the map's next tickets, read from the tracker). The gh call is faked; no network.

    python3 -I -m unittest discover -s tools/brain -p 'test_*.py'
"""
import contextlib
import io
import json
import os
import re
import tempfile
import time
import unittest

import frontier
import brain_state as kf_state


def sub_issue(number, state='open', assignees=(), labels=('ready-for-agent',), blocked_by=0, title=None, body=None):
    """One entry as `gh api repos/{owner}/{repo}/issues/<parent>/sub_issues` returns it (the fields the command reads)."""
    return {'number': number, 'title': title or f'Ticket {number}', 'state': state, 'body': body,
            'assignees': [{'login': a} for a in assignees], 'labels': [{'name': n} for n in labels],
            'issue_dependencies_summary': {'blocked_by': blocked_by, 'blocking': 0, 'total_blocked_by': blocked_by,
                                           'total_blocking': 0}}


SAMPLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-11-14', 'gh-sub-issues-58.json')


def open_issue(number, parent=None, labels=(), body='', comments=(), assignees=(), blocked_by=0, title=None):
    """One open issue as the GraphQL answer gives it; `parent` a (number, state, its parent, its labels) chain."""
    def up(chain):
        if chain is None:
            return None
        n, state, above, names = (*chain, *(None, ())[len(chain) - 2:])
        return {'number': n, 'title': f'Ticket {n}', 'state': state, 'labels': {'nodes': [{'name': x} for x in names]}, 'parent': up(above)}
    return {'number': number, 'title': title or f'Ticket {number}', 'body': body, 'labels': {'nodes': [{'name': n} for n in labels]},
            'comments': {'nodes': [{'body': c} for c in comments]}, 'parent': up(parent), 'assignees': {'nodes': [{'id': f'U_{a}'} for a in assignees]},
            'issueDependenciesSummary': {'blockedBy': blocked_by}}


class FakeGh:
    """Answers `gh api` for the sub-issues of the parents it knows, the maps labelled `milestone:current` and the open
    issues (two a page), and refuses anything else, as gh does (a 404 for another issue)."""

    def __init__(self, issues=(), parent=58, milestone=None, road=(), open_issues=()):
        self.subs = {parent: issues}  # a list of entries, or the raw text gh printed
        self.maps = [] if milestone is None else [sub_issue(milestone, title='Map: the Road to the Beta', labels=['spec'])]
        self.open = open_issues  # an iterable, or the error gh fails with
        if milestone is not None:
            self.subs[milestone] = list(road)

    def __call__(self, args):
        if args == ['api', 'repos/{owner}/{repo}/issues?labels=milestone:current&state=open&per_page=100']:
            return json.dumps(self.maps)
        if args[:2] == ['api', 'graphql']:
            if isinstance(self.open, Exception):
                raise self.open
            after = re.search(r'after:"(\d+)"', ' '.join(args))
            at = int(after[1]) if after else 0
            return json.dumps({'data': {'repository': {'issues': {
                'nodes': list(self.open)[at:at + 2],
                'pageInfo': {'hasNextPage': at + 2 < len(self.open), 'endCursor': str(at + 2)}}}}})
        asked = re.fullmatch(r'repos/\{owner\}/\{repo\}/issues/(\d+)/sub_issues\?per_page=100', args[1])
        if not asked or int(asked[1]) not in self.subs:
            raise frontier.GhError('gh: Not Found (HTTP 404)')
        issues = self.subs[int(asked[1])]
        return issues if isinstance(issues, str) else json.dumps(issues)


def run(argv, gh, cases='/nonexistent'):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = frontier.main(argv, run_gh=gh, cases=cases)
    return code, out.getvalue()


def run_with_stderr(argv, gh, cases='/nonexistent'):
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code, out = run(argv, gh, cases)
    return code, out, err.getvalue()


def numbers(output):
    return [int(line.split()[0].lstrip('#')) for line in output.splitlines() if line.startswith('#')]


class FrontierTest(unittest.TestCase):
    def test_reads_a_captured_gh_answer(self):
        """The old map #58's sub-issues as gh printed them on 2026-11-14 (bodies, repository and reactions removed), as #58's."""
        with open(SAMPLE) as f:
            code, out = run(['58'], FakeGh(f.read()))
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            '#119 [bug, ready-for-agent] Unscramble hits its 15 s limit when three large Sources are prepared at once, '
            'and a good Source fails',
            '#120 [bug, ready-for-agent] KaijuFlow lists and verifies disc images (.iso) that the Backend cannot play',
            '#111 [enhancement, ready-for-agent] brainrun: short runs by choosing sides, rounds and titles',
        ])

    def test_prints_open_sub_issues_in_map_order(self):
        gh = FakeGh([sub_issue(119), sub_issue(120), sub_issue(111)])
        code, out = run(['58'], gh)
        self.assertEqual(code, 0)
        self.assertEqual(numbers(out), [119, 120, 111])

    def test_leaves_out_a_closed_sub_issue(self):
        code, out = run(['58'], FakeGh([sub_issue(63, state='closed'), sub_issue(119)]))
        self.assertEqual(numbers(out), [119])

    def test_leaves_out_a_sub_issue_with_an_open_blocker(self):
        code, out = run(['58'], FakeGh([sub_issue(64, blocked_by=2), sub_issue(120)]))
        self.assertEqual(numbers(out), [120])

    def test_leaves_out_an_assigned_sub_issue(self):
        code, out = run(['58'], FakeGh([sub_issue(119, assignees=['ReyesPascal']), sub_issue(111)]))
        self.assertEqual(numbers(out), [111])

    def test_each_line_names_the_labels(self):
        gh = FakeGh([sub_issue(119, labels=['bug', 'ready-for-agent'], title='Unscramble limit'),
                     sub_issue(127, labels=['ready-for-human'], title='New baseline')])
        code, out = run(['58'], gh)
        self.assertEqual(out.splitlines()[:2], ['#119 [bug, ready-for-agent] Unscramble limit',
                                                '#127 [ready-for-human] New baseline'])

    def test_reads_the_parent_given_on_the_command_line(self):
        code, out = run(['125'], FakeGh([sub_issue(130)], parent=125))
        self.assertEqual((code, numbers(out)), (0, [130]))

    def test_says_so_when_nothing_can_start(self):
        code, out = run(['58'], FakeGh([sub_issue(64, blocked_by=2), sub_issue(63, state='closed')]))
        self.assertEqual((code, out), (0, 'Nothing can start: #58 has no open sub-issue without a blocker or an assignee.\n'))

    def test_exits_1_with_gh_message_when_gh_fails(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = run(['999'], FakeGh([sub_issue(119)]))
        self.assertEqual((code, out), (1, ''))
        self.assertIn('HTTP 404', err.getvalue())

    def test_exits_1_with_one_line_when_gh_prints_no_json(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = run(['58'], FakeGh('<html>Service unavailable</html>'))
        self.assertEqual((code, out), (1, ''))
        self.assertEqual(len(err.getvalue().splitlines()), 1)
        self.assertIn('did not print JSON', err.getvalue())

    def test_exits_2_with_one_line_when_the_parent_is_not_a_number(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = run(['abc'], FakeGh([sub_issue(119)]))
        self.assertEqual((code, out), (2, ''))
        self.assertEqual(err.getvalue().splitlines(), ["Usage: frontier.py [parent]: the parent is an issue number, not 'abc'."])


class MilestoneTest(unittest.TestCase):
    """The start list follows the map the owner labelled `milestone:current` (#619), then shows every other ticket (#1023)."""

    def test_the_milestones_tickets_come_first_then_the_work_off_the_road(self):
        gh = FakeGh(milestone=484, road=[sub_issue(573)], open_issues=[
            open_issue(590, labels=['bug']), open_issue(484, labels=['spec', 'milestone:current']), open_issue(573, (484, 'OPEN', None, ['spec', 'milestone:current']))])
        self.assertEqual(run_with_stderr([], gh), (0, '\n'.join([
            'On the Road to the Milestone (#484 Map: the Road to the Beta):', '#573 [ready-for-agent] Ticket 573',
            'Off the Road:', '#590 [bug] Ticket 590', '']), ''))

    def test_a_map_near_githubs_limit_is_said(self):
        full = [sub_issue(n, state='closed') for n in range(1000, 1095)]
        self.assertEqual(run_with_stderr(['58'], FakeGh(full))[2], 'Warning: #58 has 95 sub-issues and GitHub takes 100 at most: leave new tickets '
                                                                   'without a parent (docs/agents/issue-tracker.md).\n')
        self.assertEqual(run_with_stderr(['58'], FakeGh(full[1:]))[2], '')

    def test_a_road_with_only_a_spec_left_names_the_spec(self):
        road = [sub_issue(574, labels=['spec'], assignees=['ReyesPascal']), sub_issue(565, labels=['spec'], state='closed')]
        code, out = run([], FakeGh(milestone=484, road=road))
        self.assertEqual(out.splitlines()[1], 'Nothing can start: #484 has no open sub-issue without a blocker or an '
                                              'assignee. Its open specs: #574.')

    def test_no_milestone_is_said(self):
        self.assertEqual(run([], FakeGh(open_issues=[open_issue(119)])), (0, 'No Milestone is set (only the owner sets one). Off the Road:\n#119 [] Ticket 119\n'))

    def test_a_parent_on_the_command_line_shows_that_parent_alone(self):
        gh = FakeGh([sub_issue(575)], parent=574, milestone=484, road=[sub_issue(573)], open_issues=[open_issue(548)])
        self.assertEqual(run_with_stderr(['574'], gh), (0, '#575 [ready-for-agent] Ticket 575\n', ''))


class OffTheRoadTest(unittest.TestCase):
    """Every open ticket is on the start list, wherever it hangs: 14 were on none, under neither of the two old maps (#1023)."""

    def offered(self, *issues, **more):
        code, out, err = run_with_stderr([], FakeGh(open_issues=issues, **more))
        self.assertEqual((code, err), (0, ''))
        return numbers(out), out

    def test_a_ticket_under_no_map_or_a_closed_one_is_listed_by_number(self):
        self.assertEqual(self.offered(open_issue(1011, (646, 'CLOSED', (183, 'CLOSED', None, ['spec']), ['spec'])), open_issue(730),
                                      open_issue(573, (565, 'CLOSED')))[0], [573, 730, 1011])

    def test_a_blocked_or_claimed_one_is_not(self):
        self.assertEqual(self.offered(open_issue(1020, blocked_by=1), open_issue(1002, assignees=['ReyesPascal']), open_issue(730))[0], [730])

    def test_a_spec_is_named_and_its_tickets_are_not_listed(self):
        got, out = self.offered(open_issue(370, labels=['spec']), open_issue(371, (370, 'OPEN', None, ['spec'])), open_issue(730))
        self.assertEqual(got, [730])
        self.assertTrue(out.endswith('Open specs, each built as one: #370.\n'), out)
        self.assertIn('Nothing can start: no open ticket is without a blocker or an assignee. Open specs: #370.', self.offered(open_issue(370, labels=['spec']))[1])

    def test_what_nobody_starts_is_left_out(self):
        paused, done = (700, 'OPEN', None, ['spec', 'milestone:paused']), (484, 'CLOSED', None, ['spec', 'milestone:finished'])
        self.assertEqual(self.offered(open_issue(528, labels=['idea']), open_issue(1, labels=['chore']), open_issue(3, labels=['wontfix']), open_issue(2, labels=['side-quest']),
                                      open_issue(700, labels=['spec', 'milestone:paused']), open_issue(701, paused), open_issue(702, (703, 'CLOSED', paused)),
                                      open_issue(570, done))[0], [2])

    def test_one_left_deeper_under_the_road_is_on_the_roads_list(self):  # the map's own sub-issues are one level deep
        road = (484, 'OPEN', None, ['spec', 'milestone:current'])
        got, out = self.offered(open_issue(573, (565, 'CLOSED', road, ['spec'])), open_issue(574, (566, 'OPEN', road)), open_issue(575, (567, 'OPEN', road, ['spec'])),
                                open_issue(590, road), open_issue(730), milestone=484, road=[sub_issue(566), sub_issue(567, labels=['spec']), sub_issue(590)])
        self.assertEqual(got, [566, 590, 573, 574, 730])
        self.assertEqual(out.index('Off the Road:') < out.index('#730'), out.index('Off the Road:') > out.index('#574'))

    def test_one_left_under_a_closed_part_of_an_open_spec_is_listed(self):
        self.assertEqual(self.offered(open_issue(573, (565, 'CLOSED', (370, 'OPEN', None, ['spec']))))[0], [573])

    def test_an_idea_on_the_road_is_not_offered(self):
        self.assertEqual(self.offered(milestone=484, road=[sub_issue(565, labels=['idea']), sub_issue(566)])[0], [566])

    def test_a_map_of_questions_and_its_tickets_are_no_work(self):  # a Milestone's plan too big for one sitting
        got, out = self.offered(open_issue(800, labels=['spec', 'wayfinder:map']), open_issue(801, (800, 'OPEN', None, ['spec', 'wayfinder:map'])), open_issue(730))
        self.assertEqual(got, [730])
        self.assertNotIn('800', out)

    def test_a_paused_milestone_five_levels_up_is_seen(self):
        self.assertIn('parent{' * 5, frontier.OPEN_ISSUES.replace(frontier.UP, '').replace(' ', ''))

    def test_github_failing_for_the_open_tickets_is_said(self):
        self.assertEqual(run_with_stderr([], FakeGh(open_issues=frontier.GhError('HTTP 502'))), (1, '', 'Cannot read the open tickets: HTTP 502\n'))

    def test_an_answer_without_the_tickets_is_said(self):  # GraphQL's errors come with exit 0
        self.assertEqual(run_with_stderr([], lambda args: '[]' if 'graphql' not in args else '{"data": null}')[::2],
                         (1, "Cannot read the open tickets: GitHub's answer is not what was asked (TypeError(\"'NoneType' object is not subscriptable\")).\n"))


class PausedCasesTest(unittest.TestCase):
    """A paused Case log nobody holds is said when the owner asks what is next (#619)."""

    def err(self, open_issues, cases='/nonexistent'):
        code, _, err = run_with_stderr([], FakeGh(milestone=484, open_issues=open_issues), cases)
        self.assertEqual(code, 0)
        return err

    def case(self, cid, by='agent', t=None, tickets=(), conclusions=(), occurrences=(1,)):
        """A Case log in the fields frontier.py reads, as caselog.py writes them (format 2)."""
        root = getattr(self, 'root', None) or tempfile.mkdtemp()
        self.root = root
        os.makedirs(os.path.join(root, cid))
        with open(os.path.join(root, cid, 'case.json'), 'w') as f:
            json.dump({'format': 2, 'id': cid, 'occurrences': [{'n': n} for n in occurrences], 'conclusions': list(conclusions),
                       'tickets': [{'ref': r} for r in tickets],
                       'attempts': [{'n': 1, 'by': by, 't': t or kf_state.iso(time.time()),
                                     'next': {'do': 'clue', 'what': 'Build a Clue per cause. Then conclude.'}}]}, f)
        return root

    def test_a_paused_case_with_no_open_ticket_is_named_with_what_comes_next(self):
        root = self.case('nothing-to-play-play-check-05259b79', tickets=['#471'])  # #471 is closed
        self.assertEqual(self.err([], root).splitlines(), [
            'Warning: paused Case logs no open ticket holds (file one, or finish the case; `diagnosis.py case show <id>`):',
            '  nothing-to-play-play-check-05259b79 (next: clue)'])

    def test_an_open_ticket_holds_a_case_by_number_body_or_comment(self):
        for held in ({'number': 471}, {'number': 9, 'body': 'Case log `x-05259b79`.'}, {'number': 9, 'comments': ['see 05259b79']}):
            with self.subTest(held):
                self.root = None
                self.assertEqual(self.err([open_issue(parent=(183, 'OPEN'), **held)], self.case('x-05259b79', tickets=['#471'])), '')

    def edit(self, cid, **fields):
        path = os.path.join(self.root, cid, 'case.json')
        with open(path) as f:
            log = json.load(f)
        with open(path, 'w') as f:
            json.dump(dict(log, **fields), f)

    def test_a_ticket_naming_a_log_merged_into_another_holds_the_one_kept(self):  # #870
        root = self.case('x-05259b79')
        self.edit('x-05259b79', history=[{'n': 1, 'what': 'judged'}, {'n': 2, 'what': 'merged', 'log': 'x-690a4354'}])
        self.assertEqual(self.err([open_issue(9, (183, 'OPEN'), body='Case log `x-690a4354`.')], root), '')

    def test_what_comes_next_is_the_latest_attempt_not_the_last_row(self):  # a merge puts the other log's rows after its own
        root = self.case('x-05259b79')
        self.edit('x-05259b79', attempts=[
            {'n': 1, 'by': 'agent', 't': '2026-12-11T10:00:00.000Z', 'next': {'do': 'ticket', 'what': 'x'}},
            {'n': 2, 'by': 'agent', 't': '2026-12-10T10:00:00.000Z', 'next': {'do': 'clue', 'what': 'x'}}])
        self.assertIn('x-05259b79 (next: ticket)', self.err([], root))

    def test_a_log_whose_causes_are_written_up_but_not_every_failure_explained_says_so(self):
        root = self.case('x-05259b79', conclusions=[{'n': 1, 'result': 'proved', 'occurrences': [1], 'entry': 'x'}], occurrences=(1, 2, 3))
        self.edit('x-05259b79', attempts=[{'n': 1, 'by': 'agent', 't': '2026-12-10T10:00:00.000Z', 'next': None}])
        self.assertIn('x-05259b79 (2 failures under no cause)', self.err([], root))

    def test_one_the_owner_left_on_purpose_is_not_named_and_another_still_is(self):  # #1023: the list stood in the text of a map
        self.root = os.path.join(tempfile.mkdtemp(), 'cases')
        root = self.case('x-05259b79')
        with open(os.path.join(os.path.dirname(root), 'left-on-purpose.md'), 'w') as f:
            f.write('- `x-05259b79`\n')
        self.assertEqual(self.err([], root), '')
        self.case('y-690a4354')
        self.assertEqual(self.err([], root).splitlines()[1:], ['  y-690a4354 (next: clue)'])

    def test_an_idea_holds_no_case(self):
        self.assertIn('x-05259b79', self.err([open_issue(529, labels=['idea'], body='x-05259b79')], self.case('x-05259b79')))

    def test_a_case_an_agent_works_on_now_or_written_up_is_not_loose(self):
        self.case('new-11111111', by='code')
        root = self.case('done-22222222', conclusions=[{'n': 1, 'result': 'proved', 'occurrences': [1], 'entry': 'x'}])
        self.assertEqual(self.err([], root), '')

    def test_a_case_nobody_took_up_for_a_day_is_loose(self):
        self.assertIn('old-33333333', self.err([], self.case('old-33333333', by='code', t='2026-12-01T10:00:00.000Z')))

    def test_a_case_that_cannot_be_read_is_said(self):
        root = self.case('x-05259b79')
        with open(os.path.join(root, 'x-05259b79', 'case.json'), 'w') as f:
            f.write('{')
        self.assertIn('Cannot look for paused Case logs: ', self.err([], root))


class BlockedByInBodyTest(unittest.TestCase):
    """The tracker's blocked-by links are the only source of blockers; a body that repeats them goes stale (#64 did)."""

    def test_warns_about_an_open_sub_issue_whose_body_has_a_blocked_by_section(self):
        body = '## What to build\n\nTune.\n\n## Blocked by\n\n- #63\n'
        code, out, err = run_with_stderr(['58'], FakeGh([sub_issue(64, blocked_by=2, body=body), sub_issue(119)]))
        self.assertEqual((code, numbers(out)), (0, [119]))
        self.assertEqual(err.splitlines(), [
            'Warning: #64\'s body has a "Blocked by" section. The tracker\'s blocked-by links are the only source '
            '(docs/agents/issue-tracker.md); remove the section.'])

    def test_warns_about_a_blocked_by_line(self):
        code, out, err = run_with_stderr(['58'], FakeGh([sub_issue(65, body='Blocked by: #64\n\nMove Sources down.')]))
        self.assertIn('#65', err)

    def test_says_nothing_about_a_closed_sub_issue_or_a_body_that_only_mentions_blocking(self):
        gh = FakeGh([sub_issue(63, state='closed', body='## Blocked by\n\n- #62\n'),
                     sub_issue(119, body='The fix is not blocked by anything; see the blocked-by links.')])
        code, out, err = run_with_stderr(['58'], gh)
        self.assertEqual((code, err), (0, ''))

    def test_the_captured_gh_answer_has_no_bodies_and_no_warning(self):
        with open(SAMPLE) as f:
            code, out, err = run_with_stderr(['58'], FakeGh(f.read()))
        self.assertEqual((code, err), (0, ''))


HUMAN_LINE = "  Run in this session by the runbook (tools/brain/RUNBOOK.md); the owner's go for each live step; never a parallel build."


class ReadyForHumanTest(unittest.TestCase):
    def test_one_line_under_each_ready_for_human_ticket_only(self):
        gh = FakeGh([sub_issue(119), sub_issue(127, labels=['ready-for-human'], title='New baseline'), sub_issue(120)])
        code, out = run(['58'], gh)
        self.assertEqual(out.splitlines(), ['#119 [ready-for-agent] Ticket 119', '#127 [ready-for-human] New baseline', HUMAN_LINE,
                                            '#120 [ready-for-agent] Ticket 120'])

    def test_a_ticket_with_several_labels_still_gets_it_once(self):
        code, out = run(['58'], FakeGh([sub_issue(127, labels=['wayfinder:task', 'ready-for-human'])]))
        self.assertEqual(out.splitlines().count(HUMAN_LINE), 1)


class SpecIssueTest(unittest.TestCase):
    def test_leaves_out_spec_issues(self):
        code, out, err = run_with_stderr(['58'], FakeGh([sub_issue(58, labels=['spec']), sub_issue(119)]))
        self.assertEqual((numbers(out), err), ([119], ''))

    def test_one_warning_names_every_spec_issue_with_a_triage_label(self):
        gh = FakeGh([sub_issue(58, labels=['spec', 'needs-triage']), sub_issue(70, labels=['spec', 'ready-for-agent']),
                     sub_issue(71, labels=['spec']), sub_issue(119)])
        code, out, err = run_with_stderr(['58'], gh)
        self.assertEqual(numbers(out), [119])
        self.assertEqual(err.splitlines(), ['Warning: spec issues #58, #70 carry a triage label (docs/agents/triage-labels.md); '
                                            'a spec is a map, not a ticket: remove the label.'])

    def test_says_nothing_about_a_closed_spec_issue(self):
        code, out, err = run_with_stderr(['58'], FakeGh([sub_issue(58, state='closed', labels=['spec', 'wontfix']), sub_issue(119)]))
        self.assertEqual(err, '')


if __name__ == '__main__':
    unittest.main()

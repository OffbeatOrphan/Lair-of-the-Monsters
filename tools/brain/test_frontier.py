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


def open_issue(number, parent=None, labels=(), body='', comments=()):
    """One open issue as the GraphQL answer gives it; `parent` a (number, state, its parent) chain."""
    def up(chain):
        return None if chain is None else {'number': chain[0], 'title': f'Ticket {chain[0]}', 'state': chain[1], 'labels': {'nodes': []}, 'parent': up(chain[2] if len(chain) > 2 else None)}
    return {'number': number, 'title': f'Ticket {number}', 'body': body, 'labels': {'nodes': [{'name': n} for n in labels]},
            'comments': {'nodes': [{'body': c} for c in comments]}, 'parent': up(parent)}


class FakeGh:
    """Answers `gh api` for the sub-issues of the parents it knows, the maps labelled `milestone:current` and the open
    issues (two a page), and refuses anything else, as gh does (a 404 for another issue)."""

    def __init__(self, issues, parent=frontier.DEFAULT_PARENT, milestone=None, road=(), open_issues=(), loose=()):
        self.subs = {frontier.LOOSE: list(loose), parent: issues}  # a list of entries, or the raw text gh printed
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
        """The old map #58's sub-issues as gh printed them on 2026-11-14 (bodies, repository and reactions removed), served as the default parent's."""
        with open(SAMPLE) as f:
            code, out = run([], FakeGh(f.read()))
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), [
            frontier.NO_MILESTONE,
            '#119 [bug, ready-for-agent] Unscramble hits its 15 s limit when three large Sources are prepared at once, '
            'and a good Source fails',
            '#120 [bug, ready-for-agent] KaijuFlow lists and verifies disc images (.iso) that the Backend cannot play',
            '#111 [enhancement, ready-for-agent] brainrun: short runs by choosing sides, rounds and titles',
        ])

    def test_prints_open_sub_issues_in_map_order(self):
        gh = FakeGh([sub_issue(119), sub_issue(120), sub_issue(111)])
        code, out = run([], gh)
        self.assertEqual(code, 0)
        self.assertEqual(numbers(out), [119, 120, 111])

    def test_leaves_out_a_closed_sub_issue(self):
        code, out = run([], FakeGh([sub_issue(63, state='closed'), sub_issue(119)]))
        self.assertEqual(numbers(out), [119])

    def test_leaves_out_a_sub_issue_with_an_open_blocker(self):
        code, out = run([], FakeGh([sub_issue(64, blocked_by=2), sub_issue(120)]))
        self.assertEqual(numbers(out), [120])

    def test_leaves_out_an_assigned_sub_issue(self):
        code, out = run([], FakeGh([sub_issue(119, assignees=['ReyesPascal']), sub_issue(111)]))
        self.assertEqual(numbers(out), [111])

    def test_each_line_names_the_labels(self):
        gh = FakeGh([sub_issue(119, labels=['bug', 'ready-for-agent'], title='Unscramble limit'),
                     sub_issue(127, labels=['ready-for-human'], title='New baseline')])
        code, out = run([], gh)
        self.assertEqual(out.splitlines()[1:3], ['#119 [bug, ready-for-agent] Unscramble limit',
                                                '#127 [ready-for-human] New baseline'])

    def test_reads_the_parent_given_on_the_command_line(self):
        code, out = run(['125'], FakeGh([sub_issue(130)], parent=125))
        self.assertEqual((code, numbers(out)), (0, [130]))

    def test_says_so_when_nothing_can_start(self):
        code, out = run([], FakeGh([sub_issue(64, blocked_by=2), sub_issue(63, state='closed')]))
        self.assertEqual((code, out), (0, f'{frontier.NO_MILESTONE}\nNothing can start: #{frontier.DEFAULT_PARENT} has no open sub-issue without a blocker or an assignee.\n'))

    def test_exits_1_with_gh_message_when_gh_fails(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = run(['999'], FakeGh([sub_issue(119)]))
        self.assertEqual((code, out), (1, ''))
        self.assertIn('HTTP 404', err.getvalue())

    def test_exits_1_with_one_line_when_gh_prints_no_json(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = run([], FakeGh('<html>Service unavailable</html>'))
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
    """The start list follows the map the owner labelled `milestone:current` (#619: it still read the old map)."""

    def test_the_milestones_tickets_come_first_then_the_work_off_the_road(self):
        code, out = run([], FakeGh([sub_issue(484, labels=['spec']), sub_issue(590)], milestone=484, road=[sub_issue(573)]))
        self.assertEqual((code, out.splitlines()), (0, [
            'On the Road to the Milestone (#484 Map: the Road to the Beta):', '#573 [ready-for-agent] Ticket 573',
            'Off the Road (#183):', '#590 [ready-for-agent] Ticket 590']))

    def test_the_loose_tickets_map_is_listed_and_a_real_specs_tickets_are_not(self):
        # #646 holds what #183 has no room for; #425's tickets are built as one
        gh = FakeGh([sub_issue(425, labels=['spec']), sub_issue(646, labels=['spec'])], loose=[sub_issue(633)])
        gh.subs[425] = [sub_issue(454)]
        self.assertEqual(run([], gh)[1].splitlines()[-2:], ['Off the Road (#646):', '#633 [ready-for-agent] Ticket 633'])

    def test_a_map_near_githubs_limit_is_said(self):
        full = [sub_issue(n, state='closed') for n in range(1000, 1095)]
        _, _, err = run_with_stderr([], FakeGh(full))
        self.assertEqual(err, 'Warning: #183 has 95 sub-issues and GitHub takes 100 at most: put new tickets under another map '
                              '(docs/agents/issue-tracker.md).\n')
        self.assertEqual(run_with_stderr([], FakeGh(full[1:]))[2], '')

    def test_a_road_with_only_a_spec_left_names_the_spec(self):
        road = [sub_issue(574, labels=['spec'], assignees=['ReyesPascal']), sub_issue(565, labels=['spec'], state='closed')]
        code, out = run([], FakeGh([sub_issue(590)], milestone=484, road=road))
        self.assertEqual(out.splitlines()[1], 'Nothing can start: #484 has no open sub-issue without a blocker or an '
                                              'assignee. Its open specs: #574.')

    def test_no_milestone_is_said(self):
        self.assertEqual(numbers(run([], FakeGh([sub_issue(119)]))[1]), [119])
        self.assertIn('No Milestone is set', run([], FakeGh([sub_issue(119)]))[1])

    def test_a_parent_on_the_command_line_shows_that_parent_alone(self):
        gh = FakeGh([sub_issue(575)], parent=574, milestone=484, road=[sub_issue(573)], open_issues=[open_issue(548)])
        self.assertEqual(run_with_stderr(['574'], gh), (0, '#575 [ready-for-agent] Ticket 575\n', ''))


class LooseEndsTest(unittest.TestCase):
    """What no list shows is said when the owner asks what is next (#619)."""

    def err(self, open_issues, cases='/nonexistent'):
        code, _, err = run_with_stderr([], FakeGh([], milestone=484, open_issues=open_issues), cases)
        self.assertEqual(code, 0)
        return err

    def test_an_open_ticket_under_no_map_is_named(self):
        err = self.err([open_issue(183), open_issue(484, (183, 'OPEN')), open_issue(590, (183, 'OPEN')), open_issue(548)])
        self.assertEqual(err.splitlines(), [
            'Warning: open tickets no map leads to, so no list shows them (put each under #484, #183 or #646):',
            '  #548 Ticket 548'])

    def test_a_ticket_left_under_a_closed_spec_is_named_with_it(self):
        self.assertIn('  #573 Ticket 573 (under #565, which is closed)',
                      self.err([open_issue(573, (565, 'CLOSED', (484, 'OPEN')))]))

    def test_a_spec_under_no_map_is_named_once_not_with_each_ticket(self):
        err = self.err([open_issue(370, labels=['spec']), open_issue(371, (370, 'OPEN')), open_issue(372, (370, 'OPEN'))])
        self.assertEqual([ln.split()[0] for ln in err.splitlines()[1:]], ['#370'])

    def test_a_ticket_two_levels_under_the_map_is_not_loose(self):
        self.assertEqual(self.err([open_issue(428, (425, 'OPEN', (183, 'OPEN')))]), '')

    def test_ideas_and_the_boards_own_lists_are_not_loose(self):
        self.assertEqual(self.err([open_issue(528, labels=['idea']), open_issue(1, labels=['chore']),
                                   open_issue(2, labels=['side-quest'])]), '')

    def test_github_failing_for_the_loose_ends_is_said_and_the_list_stays(self):
        code, out, err = run_with_stderr([], FakeGh([sub_issue(590)], open_issues=frontier.GhError('HTTP 502')))
        self.assertEqual((code, numbers(out)), (0, [590]))
        self.assertEqual(err, 'Cannot look for loose ends: HTTP 502\n')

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
        code, out, err = run_with_stderr([], FakeGh([sub_issue(64, blocked_by=2, body=body), sub_issue(119)]))
        self.assertEqual((code, numbers(out)), (0, [119]))
        self.assertEqual(err.splitlines(), [
            'Warning: #64\'s body has a "Blocked by" section. The tracker\'s blocked-by links are the only source '
            '(docs/agents/issue-tracker.md); remove the section.'])

    def test_warns_about_a_blocked_by_line(self):
        code, out, err = run_with_stderr([], FakeGh([sub_issue(65, body='Blocked by: #64\n\nMove Sources down.')]))
        self.assertIn('#65', err)

    def test_says_nothing_about_a_closed_sub_issue_or_a_body_that_only_mentions_blocking(self):
        gh = FakeGh([sub_issue(63, state='closed', body='## Blocked by\n\n- #62\n'),
                     sub_issue(119, body='The fix is not blocked by anything; see the blocked-by links.')])
        code, out, err = run_with_stderr([], gh)
        self.assertEqual((code, err), (0, ''))

    def test_the_captured_gh_answer_has_no_bodies_and_no_warning(self):
        with open(SAMPLE) as f:
            code, out, err = run_with_stderr([], FakeGh(f.read()))
        self.assertEqual((code, err), (0, ''))


HUMAN_LINE = "  Run in this session by the runbook (tools/brain/RUNBOOK.md); the owner's go for each live step; never a parallel build."


class ReadyForHumanTest(unittest.TestCase):
    def test_one_line_under_each_ready_for_human_ticket_only(self):
        gh = FakeGh([sub_issue(119), sub_issue(127, labels=['ready-for-human'], title='New baseline'), sub_issue(120)])
        code, out = run([], gh)
        self.assertEqual(out.splitlines()[1:], ['#119 [ready-for-agent] Ticket 119', '#127 [ready-for-human] New baseline', HUMAN_LINE,
                                            '#120 [ready-for-agent] Ticket 120'])

    def test_a_ticket_with_several_labels_still_gets_it_once(self):
        code, out = run([], FakeGh([sub_issue(127, labels=['wayfinder:task', 'ready-for-human'])]))
        self.assertEqual(out.splitlines().count(HUMAN_LINE), 1)


class SpecIssueTest(unittest.TestCase):
    def test_leaves_out_spec_issues(self):
        code, out, err = run_with_stderr([], FakeGh([sub_issue(58, labels=['spec']), sub_issue(119)]))
        self.assertEqual((numbers(out), err), ([119], ''))

    def test_one_warning_names_every_spec_issue_with_a_triage_label(self):
        gh = FakeGh([sub_issue(58, labels=['spec', 'needs-triage']), sub_issue(70, labels=['spec', 'ready-for-agent']),
                     sub_issue(71, labels=['spec']), sub_issue(119)])
        code, out, err = run_with_stderr([], gh)
        self.assertEqual(numbers(out), [119])
        self.assertEqual(err.splitlines(), ['Warning: spec issues #58, #70 carry a triage label (docs/agents/triage-labels.md); '
                                            'a spec is a map, not a ticket: remove the label.'])

    def test_says_nothing_about_a_closed_spec_issue(self):
        code, out, err = run_with_stderr([], FakeGh([sub_issue(58, state='closed', labels=['spec', 'wontfix']), sub_issue(119)]))
        self.assertEqual(err, '')


if __name__ == '__main__':
    unittest.main()

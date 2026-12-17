"""Tests for sidequest.py (#655): a side quest is looked at, taken and saved against a fake gh that holds the tickets, with
real git repositories in a temporary folder. Each test looks at what the tickets hold after, or at what the board shows of them.

    python3 -I -m unittest discover -s tools/brain -p 'test_sidequest.py'
"""
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from unittest import mock

import board_samples as s
import brain_state as kf_state
import sidequest
import statusboard as sb
from test_statusboard import section, text_of

ME = 'ReyesPascal'
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-09-checks-refused', 'board-pull-requests.json')) as f:
    REFUSED = json.load(f)  # the board's read of the open PRs with the agents' key (#810): each PR's checks and GitHub's errors


class Cut(BaseException):
    """The run ends here: a closed terminal, a usage limit, the power."""


def unread_suites_out(commits):
    """A PR's commits without the check suites GitHub answered null for. Until PR #800 is in, board_asks.rerunning stops at a
    null suite and the board reads no PR; once it is in, this goes and the suites stay as GitHub gave them."""
    return {'nodes': [dict(c, commit=dict(c['commit'], checkSuites={'nodes': [x for x in c['commit']['checkSuites']['nodes'] if x]}))
                      for c in commits['nodes']]}


class Tracker:
    """A fake gh holding the side quests. Copied from the real gh 2.106.0, 2026-12-06: `-f 'assignees[]'` with no value is
    sent as an empty list, beside `body` in the same request (seen on a loopback server); GitHub's "Update an issue" takes
    an empty list as no assignee. `cut`: the run ends right after the next write."""

    def __init__(self):
        self.issues, self.writes, self.cut, self.down, self.maps = {}, 0, False, False, s.MILESTONE_NODES
        self.refused = None  # REFUSED: the open PRs and the errors in the board's answer, as statusboard.gh gives them (#800)

    def add(self, number, title, body='', labels=('side-quest',), **more):
        self.issues[number] = {'title': title, 'body': body, 'labels': list(labels), 'state': 'OPEN', 'assignees': [], **more}

    def __call__(self, args):
        if self.down:
            raise sb.GhError('HTTP 502')
        if args[:2] == ['repo', 'view']:
            return json.dumps({'owner': {'login': 'o'}, 'name': 'r'})
        if '--method' in args:
            return self.patch(args)
        assert args[:2] == ['api', 'graphql'], args
        query = next(a for a in args if a.startswith('query='))
        if 'i880: ' in query:  # the ticket a map piece waits on (board_quest)
            return json.dumps({'data': {'i880': {'issue': s.MAP_EXTRA[880]}}})
        if 'sideQuests' in query:
            return json.dumps(self.board())
        i = self.issues.get(int(next(a for a in args if a.startswith('number='))[len('number='):]))
        return json.dumps({'data': {'viewer': {'login': ME}, 'repository': {'issue': i and {
            'state': i['state'], 'body': i['body'], 'labels': {'nodes': [{'name': x} for x in i['labels']]},
            'assignees': {'nodes': [{'login': a} for a in i['assignees']]}}}}})

    def board(self):
        """The board's own read: the sample tracker with these side quests in it."""
        answer = copy.deepcopy(s.GRAPHQL)
        answer['data']['asks']['milestones']['nodes'] = self.maps
        answer['data']['asks']['sideQuests']['nodes'] = [
            s.issue_answer(n, i['title'], i['body'], assignees=i['assignees'], blocked_by=i.get('blocked_by', ()), above=i.get('above', ()))
            for n, i in self.issues.items() if 'side-quest' in i['labels'] and i['state'] == 'OPEN']
        if self.refused:
            answer['data']['asks']['pullRequests']['nodes'] = [
                dict(s.pr_node(dict(s.PRS[1], number=p['number'], title=f"Change {p['number']}", head=f"b{p['number']}")), commits=unread_suites_out(p['commits']))
                for p in self.refused['pullRequests']]
            answer['errors'] = self.refused['errors']
        return answer

    def patch(self, args):
        assert args[args.index('--method') + 1] == 'PATCH', args
        issue = self.issues[int(re.search(r'issues/(\d+)$', args[3])[1])]
        fields = [a.partition('=')[::2] for flag, a in zip(args, args[1:]) if flag == '-f']
        self.writes += 1
        for key, value in fields:
            if key == 'body':
                issue['body'] = value
        if any(k == 'assignees[]' for k, _ in fields):
            issue['assignees'] = [v for k, v in fields if k == 'assignees[]' and v]
        if self.cut:
            raise Cut
        return '{}'


class SideQuests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.notes, self.tree = os.path.join(tmp.name, 'notes'), os.path.join(tmp.name, 'tree')
        os.makedirs(os.path.join(self.notes, 'runs'))
        os.makedirs(os.path.join(self.notes, 'proc'))
        self.origin = os.path.join(tmp.name, 'origin.git')
        self.git('init', '-q', '--bare', self.origin, cwd=tmp.name)
        self.git('init', '-q', '-b', 'side-850', self.tree, cwd=tmp.name)
        self.git('remote', 'add', 'origin', self.origin)
        self.commit('lamps.txt')
        self.gh, self.live, self.session = Tracker(), ['lead-9'], 'lead-9'
        self.gh.add(850, 'Tidy the lamp names', 'Tidy them.\r\n\r\nMore words.', assignees=[ME])

    def git(self, *args, cwd=None):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=cwd or self.tree, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, name):
        with open(os.path.join(self.tree, name), 'w') as f:
            f.write('x\n')
        self.git('add', name)
        self.git('commit', '-q', '-m', name)

    def pushed(self, branch='side-850'):
        """The commit of a branch at origin, or ''."""
        return self.git('ls-remote', self.origin, f'refs/heads/{branch}').partition('\t')[0]

    def lead(self, session, ticket):
        kf_state.write_now(self.notes, session, {'session': session, 'at': '2026-12-03T02:10:00Z', 'ticket': ticket, 'doing': 'Work',
                                           'next': '', 'how': '', 'story': '', 'waits_on': None, 'paused': None})

    def herdr(self):
        if isinstance(self.live, Exception):
            raise self.live
        return {'id': 'cli:agent:list', 'result': {'agents': [s.herdr_agent(*n, cwd=self.tree) if isinstance(n, tuple) else s.herdr_agent(n, cwd=self.tree) if ':' in n else s.herdr_agent(f'w7:pB{i}', n, cwd=self.tree)
                                                             for i, n in enumerate(self.live)]}}

    def gather(self, run_gh=None):
        return sb.Gatherer(run_gh=run_gh or self.gh, clock=lambda: 1796264040.0, list_agents=self.herdr, list_worktrees=lambda: {self.tree: 'side-850'},
                           test_dir=os.path.join(self.notes, 'td'), notes=self.notes, runs=os.path.join(self.notes, 'runs'),
                           proc=os.path.join(self.notes, 'proc'))()

    def run_it(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sidequest.main(list(argv), run_gh=self.gh, gather=self.gather, notes=self.notes, cwd=self.tree, session=lambda: self.session)
        return code, out.getvalue(), err.getvalue()

    def box(self, name='side'):
        return text_of(section(sb.page(self.gather()), name))


class TheBoardReadsAgain(SideQuests):
    """Each command has the board read GitHub again at once, as milestone.py does (#656: "My sidequest didn't update")."""
    COMMANDS = (('take', '850'), ('save', '850', 'the tests are left'), ('look',))

    def asked(self):
        return kf_state.board_asked(self.notes)

    def test_after_each_command_also_one_cut_short(self):
        for argv in self.COMMANDS:
            with self.subTest(argv):
                self.assertEqual(self.run_it(*argv)[0], 0)
                self.assertTrue(self.asked())
                os.remove(kf_state.path_of(os.path.join(self.notes, 'board'), 'read-again'))
        self.gh.cut = True
        with self.assertRaises(Cut):
            self.run_it('take', '850')
        self.assertTrue(self.asked())

    def test_a_board_that_cannot_be_told_fails_no_command(self):
        with open(os.path.join(self.notes, 'board'), 'w'):  # a file where the folder goes
            pass
        for argv in self.COMMANDS:
            with self.subTest(argv):
                code, out, err = self.run_it(*argv)
                self.assertEqual((code, bool(out)), (0, True))
                self.assertIn('the board shows it within 2 minutes', err)


class Save(SideQuests):
    LEFT = 'the tests are left'

    def test_its_work_is_pushed_its_claim_given_up_and_the_board_says_how_to_pick_it_up(self):
        self.lead('lead-9', 850)
        self.assertEqual(self.run_it('save', '850', self.LEFT)[0], 0)
        self.assertEqual(self.pushed(), self.git('rev-parse', 'HEAD'))
        self.assertEqual(self.gh.issues[850]['assignees'], [])
        self.assertTrue(self.gh.issues[850]['body'].startswith('Tidy them.\r\n\r\nMore words.'))
        self.assertIn('Saved: branch side-850, the tests are left. Pick it up: /side-quest #850', self.box())
        self.assertNotIn('Tidy the lamp names', self.box('quest'))  # not in Also going on

    def test_another_sessions_now_file_stays(self):
        self.lead('lead-9', 850)
        self.lead('lead-7', 812)
        self.run_it('save', '850', self.LEFT)
        self.assertEqual((kf_state.read_now(self.notes, 'lead-9'), kf_state.read_now(self.notes, 'lead-7')['ticket']), (None, 812))

    def test_saved_again_the_newest_words_stand_alone_and_the_same_words_write_nothing(self):
        self.run_it('save', '850', 'the first half is left')
        self.run_it('save', '850', self.LEFT)
        self.assertEqual(re.findall('Saved:.*', self.gh.issues[850]['body']), ['Saved: branch side-850, the tests are left'])
        self.assertEqual((self.run_it('save', '850', self.LEFT)[0], self.gh.writes), (0, 2))

    OWN = 'Saved: the word shows beside the switch.\n\nPicked up: the lamp, by hand.\n\nSaved: branch side-85, an example.'

    def test_the_tickets_own_words_are_not_the_tools(self):
        self.gh.issues[850].update(body=self.OWN, assignees=[])
        self.assertIn('1 #850 Tidy the lamp names Type /side-quest', self.box())  # not saved yet
        self.assertEqual(self.run_it('take', '850')[:2], (0, '#850 Tidy the lamp names is yours.\n'))
        self.assertEqual(self.gh.issues[850]['body'], self.OWN)
        self.run_it('save', '850', self.LEFT)
        self.assertEqual(self.gh.issues[850]['body'], self.OWN + '\n\nSaved: branch side-850, the tests are left')
        self.assertIn('Saved: branch side-850, the tests are left. Pick it up', self.box())

    def test_one_saved_from_a_branch_with_words_is_the_tools_too(self):
        self.git('switch', '-q', '-c', 'side-850-lamps')
        self.run_it('save', '850', self.LEFT)
        self.assertIn('Saved: branch side-850-lamps, the tests are left. Pick it up', self.box())
        self.assertIn('It stands at: branch side-850-lamps, the tests are left', self.run_it('take', '850')[1])

    def test_an_edit_made_to_the_ticket_during_the_push_is_kept(self):
        real = sidequest.git

        def slow(cwd, *args):
            if args[0] == 'push':
                self.gh.issues[850]['body'] = 'Tidy them all.'
            return real(cwd, *args)
        with mock.patch.object(sidequest, 'git', slow):
            self.assertEqual(self.run_it('save', '850', self.LEFT)[0], 0)
        self.assertEqual(self.gh.issues[850]['body'], 'Tidy them all.\n\nSaved: branch side-850, the tests are left')

    def test_cut_short_after_the_ticket_is_written_the_next_run_ends_it(self):
        self.lead('lead-9', 850)
        self.gh.cut = True
        with self.assertRaises(Cut):
            self.run_it('save', '850', self.LEFT)
        self.assertIn('Pick it up: /side-quest #850', self.box())
        self.gh.cut = False
        self.run_it('save', '850', self.LEFT)
        self.assertIsNone(kf_state.read_now(self.notes, 'lead-9'))

    def refused(self, said, *argv):
        self.lead('lead-9', 850)
        held = copy.deepcopy(self.gh.issues)
        code, _, err = self.run_it(*(argv or ('save', '850', self.LEFT)))
        self.assertEqual((code, self.gh.issues, len(err.splitlines())), (1, held, 1))
        self.assertIn(said, err)
        self.assertEqual(kf_state.read_now(self.notes, 'lead-9')['ticket'], 850)

    def test_work_not_committed_is_refused(self):
        with open(os.path.join(self.tree, 'new.txt'), 'w') as f:
            f.write('x\n')
        self.refused('commit it first')
        self.assertEqual(self.pushed(), '')

    def test_another_works_branch_is_never_pushed(self):
        for branch in ('main', 'side-85', 'side-8501', 'b647-655'):
            with self.subTest(branch):
                self.git('switch', '-q', '-C', branch)
                self.refused("run it in #850's worktree")
                self.assertEqual(self.pushed(branch), '')
        self.git('switch', '-q', '--detach')
        self.refused("run it in #850's worktree")

    def test_a_push_that_fails_gives_up_no_claim(self):
        self.git('remote', 'set-url', 'origin', self.origin + '-gone')
        self.refused('could not push side-850')

    def test_a_ticket_the_box_would_not_show_is_refused(self):
        self.gh.add(851, 'A step', labels=['ready-for-agent'])
        self.gh.add(852, 'Done', state='CLOSED')
        for n, said in ((851, '#851 is not labelled side-quest'), (852, '#852 is closed'), (853, 'there is no ticket #853')):
            with self.subTest(n):
                self.git('switch', '-q', '-C', f'side-{n}')
                self.refused(said, 'save', str(n), self.LEFT)

    def test_github_down_is_one_line_and_exit_1(self):
        self.gh.down = True
        self.refused('HTTP 502')

    def test_saying_nothing_of_what_is_left_is_refused(self):
        with self.assertRaises(SystemExit):
            self.run_it('save', '850', ' ')


class Take(SideQuests):
    SAVED = 'Tidy them.\r\n\r\nSaved: branch side-850, the tests are left\r\n\r\nMore words.'

    def setUp(self):
        super().setUp()
        self.gh.issues[850].update(assignees=[], body=self.SAVED)

    def test_a_saved_one_is_claimed_and_says_where_its_work_is(self):
        code, out, _ = self.run_it('take', '#850')
        self.assertEqual((code, self.gh.issues[850]['assignees']), (0, [ME]))
        self.assertIn('branch side-850, the tests are left', out)
        self.lead('lead-9', 850)
        self.assertIn('#850 Tidy the lamp names Being worked on: lead-9.', self.box())
        self.gh.issues[850]['assignees'] = []  # given up by hand since: it is not shown as saved
        self.assertNotIn('Saved:', self.box())

    def test_cut_short_after_the_claim_the_next_run_still_says_where_its_work_is(self):
        self.gh.cut = True
        with self.assertRaises(Cut):
            self.run_it('take', '850')
        self.gh.cut = False
        self.assertIn('/side-quest #850', self.box())  # claimed, with no session on it: never stuck
        self.assertIn('branch side-850, the tests are left', self.run_it('take', '850')[1])
        self.assertEqual(self.gh.writes, 1)

    def test_saved_after_being_picked_up_its_text_says_it_once(self):
        self.run_it('take', '850')
        self.run_it('save', '850', 'one test is left')
        self.assertEqual(self.gh.issues[850]['body'].split(), 'Tidy them. More words. Saved: branch side-850, one test is left'.split())

    def test_one_never_started_is_claimed_with_its_text_as_it_was(self):
        self.gh.issues[850]['body'] = 'Tidy them.'
        self.assertEqual(self.run_it('take', '850')[:2], (0, '#850 Tidy the lamp names is yours.\n'))
        self.assertEqual((self.gh.issues[850]['assignees'], self.gh.issues[850]['body']), ([ME], 'Tidy them.'))

    def test_this_sessions_own_is_taken_again(self):
        self.lead('lead-9', 850)
        self.assertEqual(self.run_it('take', '850')[0], 0)

    def refused(self, said, number='850'):
        held = copy.deepcopy(self.gh.issues)
        code, _, err = self.run_it('take', number)
        self.assertEqual((code, self.gh.issues, len(err.splitlines())), (1, held, 1))
        self.assertIn(said, err)

    def test_one_another_session_is_on_is_refused(self):
        self.gh.issues[850].update(assignees=[ME], body='')
        self.live.append('lead-7')
        self.lead('lead-7', 850)
        self.refused('Being worked on: lead-7')

    def test_a_session_with_no_name_holds_its_quest_and_takes_it_again(self):  # #656: one the owner opened by hand
        self.gh.issues[850].update(assignees=[ME], body='')
        self.live = ['lead-9', 'w7:pAR']
        self.lead('w7:pAR', 850)
        self.assertIn('#850 Tidy the lamp names Being worked on: "Work on the lamps".', self.box())
        self.assertIn('w7:pAR on #850: Work', self.run_it('look')[1])
        self.refused('Being worked on: "Work on the lamps"')
        self.session = 'w7:pAR'
        self.assertEqual(self.run_it('take', '850')[0], 0)
        self.run_it('save', '850', 'the tests are left')
        self.assertIsNone(kf_state.read_now(self.notes, 'w7:pAR'))

    def test_a_session_named_since_it_took_its_quest_takes_it_again(self):
        self.gh.issues[850].update(assignees=[ME], body='')
        self.live, self.session = [('w7:pAR', 'side-quests')], 'side-quests'
        self.lead('w7:pAR', 850)
        self.assertIn('Being worked on: side-quests.', self.box())
        self.assertEqual(self.run_it('take', '850')[0], 0)

    def test_one_that_waits_on_another_is_refused_saved_or_not(self):
        self.gh.issues[850]['blocked_by'] = [(851, 'First', 'OPEN')]
        self.refused('Waits on #851 First')
        self.gh.issues[850]['body'] = ''
        self.refused('Waits on #851 First')

    def test_on_the_owners_word_one_that_waits_is_taken_anyway(self):  # #647 review: the step may never close
        self.gh.issues[850]['blocked_by'] = [(812, 'The token bucket', 'OPEN', 800)]
        self.refused('Waits on #812 The token bucket. Start it only on the owner\'s word: take 850 --anyway')
        code, out, _ = self.run_it('take', '850', '--anyway')
        self.assertEqual((code, self.gh.issues[850]['assignees']), (0, [ME]))
        self.assertIn('branch side-850, the tests are left', out)
        self.lead('lead-9', 850)
        self.assertIn('#850 Tidy the lamp names Being worked on: lead-9.', self.box())

    def test_anyway_takes_none_another_session_is_on_and_none_of_the_road(self):
        self.gh.issues[850].update(assignees=[ME], blocked_by=[(812, 'The token bucket', 'OPEN', 800)])
        self.gh.add(853, 'A step', above=[800])
        self.live.append('lead-7')
        self.lead('lead-7', 850)
        for number, said in (('850', 'Being worked on: lead-7'), ('853', 'not in the Side quests box')):
            held = copy.deepcopy(self.gh.issues)
            code, _, err = self.run_it('take', number, '--anyway')
            self.assertEqual((code, self.gh.issues), (1, held))
            self.assertIn(said, err)

    def test_one_behind_a_paused_milestones_step_is_taken(self):
        self.gh.maps = [*s.MILESTONE_NODES, s.milestone_node(700, 'milestone:paused')]
        self.gh.issues[850]['blocked_by'] = [(701, 'A paused step', 'OPEN', 700)]
        self.assertEqual(self.run_it('take', '850')[0], 0)

    def test_a_ticket_of_the_road_or_one_not_in_the_box_is_refused(self):
        self.gh.add(853, 'A step', above=[800])
        self.refused('#853 is not in the Side quests box', '853')
        self.refused('#899 is not in the Side quests box', '899')

    def test_with_herdr_or_github_unreadable_nothing_is_claimed(self):
        self.live = OSError('herdr: connection refused')
        self.refused('herdr')
        self.live, self.gh.down = [], True
        self.refused('GitHub')


class Pick(SideQuests):
    """The owner picked several to run in a row: those whose turn comes later are marked in their text (#656)."""
    IN_LINE = 'Tidy them.\r\n\r\nMore words.\n\nIn line: the owner picked it'

    def setUp(self):
        super().setUp()
        self.gh.issues[850].update(assignees=[], blocked_by=[(854, 'First', 'OPEN')])
        self.gh.add(854, 'First')

    def test_it_is_in_line_unclaimed_and_the_owner_is_told_to_start_nothing(self):
        self.gh.issues[854]['assignees'] = [ME]
        self.assertEqual(self.run_it('pick', '850')[0], 0)
        self.assertEqual((self.gh.issues[850]['assignees'], self.gh.issues[850]['body']), ([], self.IN_LINE))
        self.assertIn('#850 Tidy the lamp names Next in line, after #854.', self.box())
        self.assertNotIn('/side-quest #850', self.box())
        self.assertIn('#850 Tidy the lamp names [next in line] Next in line, after #854.', self.run_it('look')[1])
        self.assertEqual((self.run_it('pick', '850')[0], self.gh.writes), (0, 1))  # again: nothing to write

    def test_a_claim_made_meanwhile_is_kept(self):
        real = sidequest.read

        def then_claimed(number, run_gh):
            got = real(number, run_gh)
            self.gh.issues[number]['assignees'] = [ME]
            return got
        with mock.patch.object(sidequest, 'read', then_claimed):
            self.run_it('pick', '850')
        self.assertEqual(self.gh.issues[850]['assignees'], [ME])

    def test_it_ends_when_the_quest_starts_is_saved_or_is_dropped(self):
        for argv in (('take', '850', '--anyway'), ('save', '850', 'half is left'), ('unpick', '850')):
            with self.subTest(argv):
                self.gh.issues[850].update(body=self.IN_LINE, assignees=[])
                self.assertEqual(self.run_it(*argv)[0], 0)
                self.assertNotIn('In line', self.gh.issues[850]['body'])
                self.assertTrue(self.gh.issues[850]['body'].startswith('Tidy them.\r\n\r\nMore words.'))

    def test_unpick_with_one_refused_changes_none(self):
        self.gh.issues[850]['body'] = self.IN_LINE
        self.gh.add(852, 'Done', state='CLOSED')
        held = copy.deepcopy(self.gh.issues)
        code, _, err = self.run_it('unpick', '850', '852')
        self.assertEqual((code, self.gh.issues), (1, held))
        self.assertIn('#852 is closed', err)

    def test_it_is_taken_out_of_turn_only_on_the_owners_word(self):
        self.run_it('pick', '854', '850')
        held = copy.deepcopy(self.gh.issues)
        code, _, err = self.run_it('take', '850')
        self.assertEqual((code, self.gh.issues), (1, held))
        self.assertIn('Next in line, after #854. Start it only on the owner\'s word: take 850 --anyway', err)

    def test_one_started_or_not_a_side_quest_is_refused_and_none_is_marked(self):
        self.gh.add(851, 'A step', labels=['ready-for-agent'])
        self.gh.add(852, 'Started', assignees=[ME])
        for n, said in ((851, '#851 is not labelled side-quest'), (852, '#852 is started already')):
            held = copy.deepcopy(self.gh.issues)
            code, _, err = self.run_it('pick', '850', str(n))
            self.assertEqual((code, self.gh.issues), (1, held))
            self.assertIn(said, err)


class Look(SideQuests):
    """What a clash with the Road is judged from (story 34), in one read."""

    def look(self, **facts):
        with mock.patch.object(self, 'gather', lambda run_gh=None: s.snapshot(**facts)):
            code, out, err = self.run_it('look')
        self.assertEqual((code, err, self.gh.writes), (0, '', 0))
        return out

    def test_the_road_its_open_steps_and_what_each_needs(self):
        self.gh.add(851, 'Second', blocked_by=[(850, 'Tidy the lamp names', 'OPEN')])
        out = self.run_it('look')[1]
        self.assertIn('The Road to The Lantern release (#800), open steps:\n', out)
        self.assertRegex(out, r'#820 Which lamps the release needs \[[a-z ]+\].*\(a grilling\)')  # an open decision
        self.assertIn('The lamp fixes the release needs [not a ticket yet] Waits on #820', out)
        self.assertNotIn('#801', out)  # done
        self.assertIn('#851 Second [held back] Waits on #850 Tidy the lamp names.', out)

    def test_who_is_at_work_and_the_open_prs_with_their_branches(self):
        out = self.look()
        self.assertIn('lead-7 on #812: Building the token bucket', out)
        for a in s.AGENTS:
            self.assertEqual(f"{a['name']} on " in out, a['status'] in ('working', 'asking', 'checking', 'leading'), a)
        for p in s.PRS:
            self.assertIn(f"#{p['number']} {p['title']} ({p['head']} into {p['base']})", out)

    def test_a_stuck_pr_is_apart_from_the_side_quests_with_no_number(self):  # #711
        stuck, quests = self.look().split('PRs off the Road that cannot merge yet:\n')[1].split('Side quests:\n')
        self.assertIn('  #831 Wicks: merge the two lists. Stuck: it conflicts with main and its checks failed. No one is on it.\n', stuck)
        self.assertNotIn('#831', quests)
        self.assertIn('  1. #850 ', quests)
        self.assertIn('No PR off the Road is stuck.', self.look(stuck_prs=[]))

    def test_a_running_check_and_the_allowance(self):
        out = self.look()
        self.assertIn('A check is running.', out)
        for r in s.ALLOWANCE['rows']:
            self.assertIn(f"{r['name']}: {r['search']['left']} of {r['search']['limit']} searches left, "
                          f"{r['download']['left']} of {r['download']['limit']} downloads left", out)
        self.assertIn('No check is running.', self.look(check=None))
        self.assertIn('not known: no key file', self.look(allowance=dict(s.ALLOWANCE, problem='no key file', rows=[])))
        self.assertIn('not known', self.look(allowance=None))
        unknown = dict(s.ALLOWANCE, everyday={'why': 'its log is gone', 'search': None, 'download': None})
        self.assertIn("The everyday Codename: Kaiju's use is not counted", self.look(allowance=unknown))

    def test_each_number_is_the_one_in_the_box(self):  # #656: the owner types it
        for n, more in ((850, {}), (852, {'blocked_by': [(812, 'The token bucket', 'OPEN')]}), (854, {'assignees': [ME]}), (856, {})):
            self.gh.add(n, f'Quest {n}', **more)
        said = re.findall(r'^  (\d+)\. #(\d+) ', self.run_it('look')[1], re.M)
        self.assertEqual(said[-1][1], '856')
        self.assertEqual(said, re.findall(r'(?<=\s)(\d) #(\d+)', self.box().split('Available')[1].split('Type /side-quest')[0]))

    def test_every_open_pr_is_listed_and_one_whose_checks_the_key_may_not_read_says_so(self):  # #810
        self.gh.refused = REFUSED
        code, out, err = self.run_it('look')
        self.assertEqual((code, err), (0, ''))
        prs = re.findall(r'^  #(\d+) Change \d+ \(b\d+ into main\)(.*)$', out.split('Open PRs:\n')[1], re.M)
        self.assertEqual(sorted(prs), sorted([('715', ', its checks cannot be read with this key')]
                                             + [(str(n), '') for n in (800, 807, 808, 809, 811)]))  # a suite refused, but no checks

    def test_no_milestone_is_said(self):
        self.assertIn('No Milestone is set.', self.look(quest=s.NO_MILESTONE))

    def test_what_could_not_be_read_is_said_first_and_is_never_an_empty_road(self):
        self.gh.down = True
        out = self.run_it('look')[1]
        self.assertTrue(out.startswith('Could not be read, so a clash there cannot be ruled out: GitHub (HTTP 502)'), out)
        self.assertIn('The Road is not known.', out)


if __name__ == '__main__':
    unittest.main()

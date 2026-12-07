"""The brain tools with the app in a repo of its own (#718): tickets are asked of the workshop's repo, pull requests and
Releases of the app's, whichever folder the tool is run from; a commit, a worktree or a half-done merge is looked for in both.

Every tool runs for real in a new process with KF_APP naming a made-up app, and a stand-in `gh` that says where it was run
(gh takes its repo from that folder)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import apprepo
import board_asks
import board_samples as samples
import board_who
import statusboard

HERE = os.path.dirname(os.path.abspath(__file__))


class TwoReposCase(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix='kf-two-repos-'))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.app = os.path.join(self.top, 'app')
        # the real app's Python files, in a repo that is not this one
        for folder in ('release', 'installer', 'tests/integration/parity'):
            os.makedirs(os.path.join(self.app, folder))
        for path in ('release/versionfile.py', 'tests/integration/parity/steplines.py'):
            shutil.copy(os.path.join(apprepo.APP, path), os.path.join(self.app, path))
        self.git(self.app, 'init', '-q', '-b', 'main')
        self.git(self.app, 'add', '-A')
        self.git(self.app, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-qm', 'the app')
        self.commit = self.git(self.app, 'rev-parse', 'HEAD')
        os.makedirs(os.path.join(self.top, 'bin'))
        with open(os.path.join(self.top, 'bin', 'gh'), 'w') as f:
            f.write('#!/bin/sh\npwd -P\n')
        os.chmod(os.path.join(self.top, 'bin', 'gh'), 0o755)

    def git(self, cwd, *args):
        return subprocess.run(['git', *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()

    def run_code(self, code, app=None):
        r = subprocess.run([sys.executable, '-I', '-c', f'import sys; sys.path.insert(0, {HERE!r})\n{code}'], capture_output=True, text=True,
                           cwd=self.top, env={**os.environ, 'KF_APP': app or self.app, 'PATH': f"{self.top}/bin:{os.environ['PATH']}"})
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()


class WhereGhIsAskedTest(TwoReposCase):
    def test_tickets_in_the_workshop_pull_requests_and_releases_in_the_app(self):
        workshop, app = os.path.realpath(apprepo.WORKSHOP), self.app
        for code, where in (("import frontier; print(frontier.gh(['api', 'x']))", workshop),
                            ("import statusboard; print(statusboard.gh(['api', 'x']))", workshop),
                            ("import kf_now; print(kf_now.gh('issue', 'view', '5'))", workshop),
                            ("import fixing; print(fixing.GitHub()._gh('issue', 'list'))", workshop),
                            ("import prwatch; print(prwatch.gh(['issue', 'view', '5']))", workshop),
                            ("import prwatch; print(prwatch.gh(['pr', 'view', '5']))", app),
                            ("import prwatch; print(prwatch.gh(['api', 'repos/{owner}/{repo}/pulls/5/files']))", app),
                            ("import brainrun; print(brainrun.RealIO({}).command(['gh', 'release', 'view', 'v0.1.0']).stdout)", app)):
            with self.subTest(code):
                self.assertEqual(self.run_code(code), where)


    def test_the_real_board_names_both_repos(self):
        with open(os.path.join(self.top, 'bin', 'gh'), 'w') as f:
            f.write('#!/bin/sh\n[ "$1" = repo ] && { printf \'{"owner":{"login":"o"},"name":"%s"}\' "$(basename "$(pwd -P)")"; exit; }\n'
                    f'echo "$*" > {self.top}/asked; echo \'{{"data": {{}}}}\'\n')
        self.assertEqual(self.run_code('import statusboard; g = statusboard.Gatherer(notes="/no/notes"); g._tracker(); print(g.repo, g.app)'),
                         f'o/{os.path.basename(os.path.realpath(apprepo.WORKSHOP))} o/app')
        with open(os.path.join(self.top, 'asked')) as f:
            self.assertIn('prs: repository(owner:"o",name:"app")', f.read())


class BothReposTest(TwoReposCase):
    def test_a_commit_is_looked_for_in_both(self):
        here = self.git(apprepo.WORKSHOP, 'rev-parse', 'HEAD')
        code = 'import kf_state; print(*map(kf_state.repo_holding, {}))'
        self.assertEqual(self.run_code(code.format((self.commit, here, 'f' * 40))).split(), [self.app, apprepo.WORKSHOP, apprepo.WORKSHOP])

    def test_a_merged_commit_of_the_app_counts_as_landed(self):
        self.git(self.app, 'update-ref', 'refs/remotes/origin/wicks-830', self.commit)
        self.assertEqual(self.run_code(f"import board_quest; print(board_quest.landed({self.commit!r}, 'wicks-830'))"), 'True')

    def test_the_board_knows_the_worktrees_of_both(self):
        trees = self.run_code('import board_agents; print(*board_agents.worktrees(), sep="\\n")').splitlines()
        self.assertIn(self.app, trees)
        self.assertIn(os.path.realpath(apprepo.WORKSHOP), trees)

    def test_a_half_done_merge_in_the_app_is_seen(self):
        code = 'import kf_compact; print(*kf_compact.checkouts({"notes": "/the/notes"}))'
        self.assertEqual(self.run_code(code).split(), [apprepo.WORKSHOP, self.app, '/the/notes'])


class TicketsOfAPullRequestTest(unittest.TestCase):
    """A pull request in the public app cannot link a ticket of the private workshop: a line in its text names it."""

    def test_the_line_in_its_text(self):
        for body, numbers in (('Plays sooner.\n\nWorkshop ticket: 575\n', [575]), ('Workshop tickets: 575, 576', [575, 576]),
                              ('workshop ticket: 575\r\nmore', [575]), ('Closes #575', []), ('the Workshop ticket: 5 is done', []), (None, [])):
            with self.subTest(body):
                self.assertEqual(apprepo.tickets_named(body), numbers)

    def test_with_one_repo_githubs_own_links_count(self):
        pr = {'body': 'Workshop ticket: 575', 'closingIssuesReferences': [{'number': 7}]}
        self.assertEqual(apprepo.tickets_of(pr, ['/one']), [7])
        self.assertEqual(apprepo.tickets_of(pr, ['/one', '/two']), [575])


class BoardTest(unittest.TestCase):
    def test_the_boards_one_query_asks_each_repo_for_its_own(self):
        asked = []

        def run_gh(args):
            asked.append(args[-1])
            pr = samples.pr_node(dict(samples.PRS[0], number=12, closes=[{'number': 3, 'title': "the app's own 3"}]))
            return json.dumps({'data': {'asks': {'chores': {'nodes': []}},
                                        'open': {'issues': {'pageInfo': {}, 'nodes': [{'number': 575, 'title': 'The wicks'}]}},
                                        'prs': {'pullRequests': {'nodes': [dict(pr, body='Workshop tickets: 575, 576')]}}}})
        got = statusboard.read_tracker('o/workshop', run_gh, (board_asks, board_who), app='o/app')
        self.assertEqual(len(asked), 1)
        workshop, app = asked[0].split('prs: repository(owner:"o",name:"app")')
        self.assertNotIn('pullRequests', workshop)
        self.assertIn('pullRequests', app)
        self.assertEqual([c['number'] for c in board_asks.read_prs(got['asks'])[0]['closes']], [575, 576])
        self.assertEqual(board_asks.read_prs(got['asks'])[0]['closes'][0]['title'], 'The wicks')

    def test_one_repo_is_asked_as_before(self):
        self.assertEqual(statusboard.tracker_query('o/r', app='o/r'), statusboard.tracker_query('o/r'))
        self.assertNotIn('prs:', statusboard.tracker_query('o/r'))

"""release.py, the owner's commands (#1285): each line is run as the owner types it, in a stand-in home. A local bare repo stands in
for the app's public repo, reached through the clone's real pre-push hook, and a `gh` for GitHub: it keeps what it is told in a
file and writes down each call. Nothing leaves this machine.
    python3 -I -m unittest discover -s tools/brain -p 'test_release.py'
"""
import contextlib
import io
import json
import os
import re
import sys
import threading
import time
from unittest import mock

import apppush
import cleancopy
import copyproof
import freshfolder
import lookout
import release
from test_copyproof import of_main
from test_apppush import OLD, TOOL, PushCase
from test_freshfolder import NOT_WHOLE, up_to_date
from test_lookout import GitHub

REPO, BRANCH = release.REPO, 'version-0.9.0'
OWNERS = 'ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py'
LAIR_RUNS = f'repos/{copyproof.LAIR}/actions'

# Read on gh 2.106.0 (2026-12-22): `gh api --help`, `gh pr create --help`, `gh pr close --help`, `gh run rerun --help`,
# and read-only `gh api repos/.../compare/main...HEAD --jq .status` (identical/behind/ahead/diverged) and `branches/main`.
# Prints GitHub's JSON (or `--jq .status`), or its error on stderr and exits 1. `state.json` is GitHub; branches are asked of the bare repo.
GH = '''#!{python}
import json, os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:]
with open(here + '/calls', 'a') as f:
    f.write(json.dumps([bool(os.environ.get('GH_TOKEN')), *args]) + '\\n')
s = json.load(open(here + '/state.json'))
def no(why):
    print(why, file=sys.stderr)
    sys.exit(1)
def git(*a):
    return subprocess.run(['git', '-C', s['public'], *a], capture_output=True, text=True)
if any(' '.join(args).startswith(b) for b in s['broken']):
    no(s['broken'][next(b for b in s['broken'] if ' '.join(args).startswith(b))])
heads = dict(reversed(line.split()) for line in git('for-each-ref', '--format=%(objectname) %(refname:short)', 'refs/heads').stdout.splitlines())
for p in s['pulls']:  # a branch that is gone closes its pull request
    if p['state'] == 'open' and p['head']['ref'] in heads:
        p['head']['sha'] = heads[p['head']['ref']]
    elif p['state'] == 'open' and s['closes']:
        p['state'] = 'closed'
if args[0] == 'api':
    path = args[1]
    if path in s['answers']:
        out = s['answers'][path]
    elif path.startswith('repos/{repo}/pulls?head=OffbeatOrphan:'):
        out = [p for p in s['pulls'] if 'head=OffbeatOrphan:' + p['head']['ref'] + '&' in path]
    elif path.startswith('repos/{repo}/releases'):
        out = s['releases']
    elif path.startswith('repos/{repo}/actions/runs?head_sha='):
        found = [r for r in s['runs'] if 'head_sha=' + r['head_sha'] + '&' in path]
        out = {{'total_count': len(found), 'workflow_runs': found}}
    elif path == 'repos/{repo}/branches/main' and s['required'] is not None:
        out = {{'name': 'main', 'protection': {{'enabled': True, 'required_status_checks': {{'enforcement_level': 'everyone', 'contexts': s['required']}}}}}}
    elif path.startswith('repos/{repo}/commits/') and '/check-runs?' in path:
        found = [c for c in s['checks'] if '/' + c['head_sha'] + '/' in path or c.get('everywhere')]
        out = {{'total_count': len(found) + s['unnamed'], 'check_runs': found}}
    elif path.startswith('repos/{repo}/compare/main...') and args[2:] == ['--jq', '.status']:
        sha = path.partition('...')[2]
        held = git('merge-base', '--is-ancestor', sha, 'main').returncode
        if held > 1:
            no('gh: Not Found (HTTP 404)')
        ahead = git('merge-base', '--is-ancestor', 'main', sha).returncode
        print('identical' if sha == heads['main'] else 'behind' if held == 0 else 'ahead' if ahead == 0 else 'diverged')
        sys.exit(0)
    else:
        no('gh: Not Found (HTTP 404)')
    print(json.dumps(out))
elif not os.environ.get('GH_TOKEN'):
    no('GraphQL: Resource not accessible by personal access token')
elif args[:2] == ['pr', 'create']:
    of = dict(zip(args[2::2], args[3::2]))
    if of.get('-R') != '{repo}':
        no('unknown repo')
    if of['--head'] not in heads:
        no('pull request create failed: Head sha can\\'t be blank')
    s['pulls'].append({{'number': 40 + len(s['pulls']), 'state': 'open', 'merged_at': None, 'title': of['--title'], 'head': {{'ref': of['--head'], 'sha': heads[of['--head']]}}}})
elif args[:2] == ['pr', 'close'] and args[3:] == ['-R', '{repo}']:
    next(p for p in s['pulls'] if str(p['number']) == args[2])['state'] = 'closed'
elif args[:2] == ['run', 'rerun'] and args[3:] == ['--failed', '-R', '{repo}']:
    next(r for r in s['runs'] if str(r['id']) == args[2]).update(status='queued', conclusion=None)
else:
    no('unknown command')
json.dump(s, open(here + '/state.json', 'w'))
if s['lost'] and ' '.join(args).startswith(s['lost']):
    no('error connecting to api.github.com')
'''


class ReleaseCase(PushCase):
    def setUp(self):
        super().setUp()
        self.public = f'{self.top}/github/{REPO}.git'
        self.git('init', '-q', '--bare', '-b', 'main', self.public, cwd=self.top)
        self.git('remote', 'set-url', 'origin', self.public)
        self.git('commit', '-q', '--amend', '-m', 'Codename: Kaiju 0.8.0')
        self.main = self.git('rev-parse', 'HEAD')
        self.patch(apppush, 'FIRST_COMMIT', None)  # as before the real first push; the hook's own process gets it from a stand-in
        with open(f'{self.top}/door.py', 'w') as f:
            f.write(f'import sys\nsys.path.insert(0, {os.path.dirname(TOOL)!r})\nimport apppush\napppush.FIRST_COMMIT = None\nsys.exit(apppush.main(sys.argv[1:]))\n')
        self.patch(apppush, 'TOOL', f'{self.top}/door.py')
        apppush.install(self.app)
        self.git('push', '-q', 'origin', 'main')
        self.copy = self.make_copy()
        self.lair = f'{self.top}/lair'
        os.makedirs(f'{self.lair}/tools')
        up_to_date(self.lair)
        self.patch(release, 'HERE', f'{self.lair}/tools')
        self.patch(release, 'PAUSE', 0)
        self.bin = f'{self.top}/bin'
        os.makedirs(self.bin)
        with open(f'{self.bin}/gh', 'w') as f:
            f.write(GH.format(python=sys.executable, repo=REPO))
        os.chmod(f'{self.bin}/gh', 0o755)
        os.environ.update(PATH=f"{self.bin}:{os.environ['PATH']}", GH_TOKEN='the owners')
        self.save({'public': self.public, 'pulls': [], 'runs': [], 'releases': [], 'answers': {}, 'broken': {}, 'closes': True, 'lost': '',
                   'required': ['Small tests', 'A4 test'], 'checks': [], 'unnamed': 0})
        self.proven(self.copy)

    def patch(self, *args):
        self.enterContext(mock.patch.object(*args))

    def make_copy(self, words='An app, better.\n', number='0.9.0', name=None):
        """The clean copy as cleancopy.py leaves it: one commit on what was pushed."""
        self.git('reset', '-q', '--hard', 'refs/remotes/origin/main')
        os.makedirs(f'{self.app}/release/notes', exist_ok=True)
        for path, text in (('package.json', json.dumps({'version': number.partition('-')[0]})), (f"release/notes/{number.partition('-')[0]}.md", 'New.\n')):
            with open(f'{self.app}/{path}', 'w') as f:
                f.write(text)
        return self.commit(name or f'Codename: Kaiju {number}', words)

    def state(self):
        with open(f'{self.bin}/state.json') as f:
            return json.load(f)

    def save(self, state):
        with open(f'{self.bin}/state.json', 'w') as f:
            json.dump(state, f)

    def github(self, **more):
        self.save({**self.state(), **more})

    def proven(self, commit, conclusion='success', status='completed'):
        tree = self.git('rev-parse', f'{commit}^{{tree}}')
        ended = conclusion if status == 'completed' else None
        run = {'id': 1, 'event': 'push', 'status': status, 'conclusion': ended, 'run_started_at': '2026-12-22T10:00:00Z', 'html_url': 'https://x/1', 'head_sha': 'e' * 40,
               'head_repository': {'full_name': copyproof.LAIR}}
        jobs = [{'name': f'The copy is {tree}', 'conclusion': 'success'}, {'name': f'Proven copy {tree}', 'conclusion': ended}]
        self.github(answers={f'{LAIR_RUNS}/workflows/{copyproof.WORKFLOW}/runs?per_page=100': {'total_count': 1, 'workflow_runs': [run]},
                             f'{LAIR_RUNS}/runs/1/jobs?per_page=100': {'total_count': 2, 'jobs': jobs}, **of_main('e' * 40)})

    def ran(self, commit, *conclusions):
        """GitHub's tests on `commit`, one workflow each; None: still running."""
        self.github(runs=[{'id': 70 + i, 'workflow_id': i, 'event': 'pull_request', 'head_sha': commit, 'status': 'completed' if c else 'in_progress', 'conclusion': c}
                          for i, c in enumerate(conclusions)])

    def calls(self, *start):
        """What `gh` was told so far that begins like `start`, each as (with the owner's key?, its words)."""
        if not os.path.exists(f'{self.bin}/calls'):
            return []
        with open(f'{self.bin}/calls') as f:
            return [c for c in map(json.loads, f) if c[1:1 + len(start)] == list(start)]

    def changes(self):
        return [c[1:] for c in self.calls() if c[1] != 'api']

    def type(self, *line):
        """The line, as typed: (exit code, what the owner sees)."""
        out = io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                code = release.main(list(line))
            except SystemExit as e:
                code = e.code
        said = out.getvalue()
        if code != 2:
            self.assertTrue(said.splitlines()[-1].startswith('Next: '), said)
        self.assertNotIn('Traceback', said)
        self.assertNotRegex(said, NOT_WHOLE)
        return code, said

    def does(self, *line):
        code, said = self.type(*line)
        self.assertEqual(code, 0, said)
        return said

    def stops(self, why, *line):
        """It stops with this reason, and nothing was sent."""
        before, told = self.there(), self.changes()
        code, said = self.type(*line)
        self.assertEqual(code, 1, said)
        self.assertRegex(said, why)
        self.assertIn('Nothing was changed.', said)
        self.assertEqual((self.there(), self.changes()), (before, told), said)
        return said

    def branches(self):
        return dict(reversed(row.split()) for row in self.git('for-each-ref', '--format=%(objectname) %(refname:short)', cwd=self.public).splitlines())


class OpenTest(ReleaseCase):
    def test_the_copy_goes_to_its_branch_with_a_pull_request_after_the_plan(self):
        said = self.does('open', '0.9.0')
        self.assertEqual(self.branches(), {'main': self.main, BRANCH: self.copy})
        self.assertEqual(self.changes(), [['pr', 'create', '-R', REPO, '--base', 'main', '--head', BRANCH, '--title', 'Codename: Kaiju 0.9.0', '--body', 'Codename: Kaiju 0.9.0']])
        order = [said.index(w) for w in ('The plan:', '  1. The copy goes to', '  2. Its pull request', '1. Done:', '2. Done:', 'Next: GitHub tests it')]
        self.assertEqual(order, sorted(order), said)
        self.assertIn(f'{OWNERS} withdraw 0.9.0', said)

    def test_it_works_from_any_folder(self):
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir('/')
        self.assertIn(f'{OWNERS} ship 0.9.0', self.does('open', '0.9.0'))
        self.assertEqual(self.branches()[BRANCH], self.copy)

    def test_the_lair_is_asked_without_the_owners_key_and_the_app_with_it(self):
        self.does('open', '0.9.0')
        self.assertEqual({(key, REPO in ' '.join(words)) for key, *words in self.calls()}, {(False, False), (True, True)})

    def test_a_copy_that_is_not_proven_stops(self):
        for how, why in (({'conclusion': 'failure'}, 'did not pass its tests in the Lair'), ({'status': 'in_progress'}, 'still running')):
            self.proven(self.copy, **how)
            self.stops(why, 'open', '0.9.0')
        self.proven(self.main)  # other files than these
        self.stops('did not pass its tests in the Lair', 'open', '0.9.0')
        self.github(answers={})
        self.stops('cannot tell whether this copy passed', 'open', '0.9.0')

    def test_a_copy_that_is_not_clean_stops(self):
        for words in (f'Was {OLD}.\n', '[there](not-here.md)\n'):
            self.proven(self.make_copy(words))
            self.stops('The copy is not clean:\n  .*README.md:1', 'open', '0.9.0')

    def test_a_copy_that_is_not_the_version_named_stops(self):
        self.stops('is "Codename: Kaiju 0.9.0", not Codename: Kaiju 0.9.1', 'open', '0.9.1')
        self.proven(self.make_copy(number='0.9.1', name='Codename: Kaiju 0.9.0'))
        self.stops('the number there is 0.9.1, not 0.9.0', 'open', '0.9.0')

    def test_a_folder_that_is_not_as_the_copy_was_made_stops(self):
        with open(f'{self.app}/mine', 'w') as f:
            f.write('x')
        self.stops('has changes of its own', 'open', '0.9.0')
        os.remove(f'{self.app}/mine')
        self.commit('Codename: Kaiju 0.9.0', 'More.\n')
        self.stops('not pushed and not a copy made here', 'open', '0.9.0')

    def test_a_copy_on_an_old_main_stops(self):
        side = f'{self.top}/side'
        self.git('clone', '-q', self.public, side, cwd=self.top)
        self.git('-C', side, *(w for k, v in zip(('user.name', 'user.email'), cleancopy.cleansearch.STAND_IN) for w in ('-c', f'{k}={v}')), 'commit', '-q', '--allow-empty', '-m', 'x')
        self.git('-C', side, 'push', '-q', 'origin', 'main')
        self.stops('has to be made again', 'open', '0.9.0')

    def test_what_is_in_main_or_published_is_not_opened(self):
        self.github(releases=[{'tag_name': 'v0.9.0', 'draft': False}])
        self.stops('is published', 'open', '0.9.0')
        self.github(releases=[{'tag_name': 'v0.9.0', 'draft': True}])  # a candidate that failed: its number is still free
        self.does('open', '0.9.0')
        self.git('push', '-q', 'origin', 'main')
        self.stops('in the public main already', 'open', '0.9.0')

    def test_without_the_key_or_a_real_number_it_stops(self):
        os.environ['GH_TOKEN'] = ''
        self.assertIn(f'{OWNERS} open 0.9.0', self.stops('needs your key', 'open', '0.9.0'))
        for number in ('main', '0.9', '0.9.0:main', '../main'):
            self.assertEqual(self.type('open', number)[0], 2)

    def test_from_an_old_or_changed_folder_it_stops_before_anything_is_asked(self):
        with open(f'{self.lair}/tools/x.py', 'w') as f:
            f.write('changed\n')
        self.stops('This folder has changes of its own', 'open', '0.9.0')
        self.stops('This folder has changes of its own', 'withdraw', '0.9.0')
        self.assertEqual(self.calls(), [])

    def test_a_door_that_is_gone_changed_or_passed_over_stops(self):
        hook = f'{self.app}/.git/hooks/pre-push'
        with open(hook, 'a') as f:
            f.write('exit 0\n')
        self.stops('check before every push is not in place', 'open', '0.9.0')
        os.remove(hook)
        self.stops('check before every push is not in place', 'open', '0.9.0')
        apppush.install(self.app)
        self.git('config', 'core.hooksPath', '/nowhere')
        self.stops('check before every push is not in place', 'open', '0.9.0')

    def test_a_clone_that_sends_elsewhere_stops(self):
        self.git('remote', 'set-url', '--add', '--push', 'origin', f'{self.top}/public.git')
        self.stops('does not send to', 'open', '0.9.0')

    def test_door_1_runs_and_its_no_is_shown(self):
        with open(f'{self.top}/door.py', 'w') as f:
            f.write("import sys\nsys.exit('Nothing was pushed (door 1)')\n")
        self.stops(r'Nothing was pushed \(door 1\)', 'open', '0.9.0')

    def test_no_tag_goes_along(self):
        self.git('tag', '-a', 'v0.9.0', '-m', 'x')
        self.git('config', 'push.followTags', 'true')
        self.does('open', '0.9.0')
        self.assertEqual(self.branches(), {'main': self.main, BRANCH: self.copy})


class OpenAgainTest(ReleaseCase):
    def setUp(self):
        super().setUp()
        self.does('open', '0.9.0')
        self.told = len(self.changes())

    def more(self):
        return self.changes()[self.told:]

    def test_on_the_same_copy_only_the_failed_tests_start_again(self):
        self.ran(self.copy, 'success', 'failure', None, 'cancelled')
        said = self.does('open', '0.9.0')
        self.assertEqual(self.more(), [['run', 'rerun', '71', '--failed', '-R', REPO], ['run', 'rerun', '73', '--failed', '-R', REPO]])
        self.assertIn('1. Already so:', said)
        self.does('open', '0.9.0')  # they run now
        self.assertEqual(len(self.more()), 2)

    def test_a_failure_that_a_newer_run_of_the_same_test_took_over_is_left(self):
        self.ran(self.copy, 'failure', 'success')
        runs = self.state()['runs']
        self.github(runs=[*runs, {**runs[0], 'id': 90, 'conclusion': 'success'}])
        self.assertIn("GitHub's tests all passed", self.does('open', '0.9.0'))
        self.assertEqual(self.more(), [])

    def test_with_all_tests_passed_it_says_so_and_does_nothing(self):
        self.ran(self.copy, 'success', 'skipped')
        said = self.does('open', '0.9.0')
        self.assertIn('All of it is done already', said)
        self.assertRegex(said.splitlines()[-1], r'^Next: .*puts 0\.9\.0 in main: .*release\.py ship 0\.9\.0$')
        self.assertEqual(self.more(), [])

    def test_a_new_copy_takes_the_old_ones_place_on_the_branch_alone(self):
        self.ran(self.copy, 'failure')
        new = self.make_copy('An app, fixed.\n')
        self.proven(new)
        self.assertIn(f'takes the place of the old one ({self.copy[:10]})', self.does('open', '0.9.0'))
        self.assertEqual(self.branches(), {'main': self.main, BRANCH: new})
        self.assertEqual(self.more(), [])  # the pull request takes it, and its tests start by themselves

    def test_a_branch_that_moved_meanwhile_is_not_replaced(self):
        self.proven(self.make_copy('An app, fixed.\n'))
        look = release.check_clean

        def moved(job):
            look(job)
            self.git('update-ref', f'refs/heads/{BRANCH}', self.main, cwd=self.public)
        self.patch(release, 'check_clean', moved)
        code, said = self.type('open', '0.9.0')
        self.assertEqual((code, self.branches()[BRANCH]), (1, self.main), said)

    def test_after_withdraw_it_opens_a_new_pull_request(self):
        self.does('withdraw', '0.9.0')
        self.ran(self.copy, 'failure')
        self.does('open', '0.9.0')
        self.assertEqual([p['state'] for p in self.state()['pulls']], ['closed', 'open'])
        self.assertNotIn('rerun', str(self.more()))


class StopHalfWayTest(ReleaseCase):
    def test_after_a_stop_at_the_pull_request_the_same_line_goes_on(self):
        self.github(broken={'pr create': 'HTTP 502: Bad Gateway'})
        code, said = self.type('open', '0.9.0')
        self.assertEqual(code, 1)
        self.assertRegex(said, r'Bad Gateway[\s\S]*Done:\n  The copy goes to[^\n]*\nNot done:\n  Its pull request')
        self.assertNotIn('Nothing was changed', said)
        self.github(broken={})
        self.assertRegex(self.does('open', '0.9.0'), r'1\. Already so[\s\S]*2\. Done')
        self.assertEqual((self.branches()[BRANCH], len(self.state()['pulls'])), (self.copy, 1))

    def test_an_answer_that_was_lost_is_told_as_done_and_not_done_twice(self):
        self.github(lost='pr create')
        self.assertRegex(self.type('open', '0.9.0')[1], r'Done:\n  The copy[^\n]*\n  Its pull request')
        self.github(lost='')
        self.does('open', '0.9.0')
        self.assertEqual(len(self.state()['pulls']), 1)

    def test_a_step_that_cannot_be_looked_at_after_it_failed_is_told_as_not_known(self):
        self.github(broken={'pr create': 'HTTP 502'})
        real, asked = release.pulls, []

        def pulls(job):
            asked.append(1)
            if self.changes():
                raise release.Stop('GitHub gave no answer')
            return real(job)
        self.patch(release, 'pulls', pulls)
        self.assertRegex(self.type('open', '0.9.0')[1], r'Not known whether this was done:\n  Its pull request')

    def test_a_key_that_may_not_do_it_says_what_the_key_needs(self):
        self.github(broken={'pr create': 'GraphQL: Resource not accessible by personal access token (createPullRequest)'})
        self.assertIn('"Pull requests: read and write"', self.type('open', '0.9.0')[1].splitlines()[-1])

    def test_ctrl_c_at_the_plan_changes_nothing(self):
        self.enterContext(mock.patch.object(release, 'pause', side_effect=KeyboardInterrupt))
        self.assertIn('The plan:', self.stops('You stopped it', 'open', '0.9.0'))

    def test_an_answer_that_is_no_answer_stops(self):
        path = f'repos/{REPO}/pulls?head=OffbeatOrphan:{BRANCH}&base=main&state=all&per_page=100'
        self.github(answers={path: {'message': 'x'}})
        self.stops('something else than was asked', 'withdraw', '0.9.0')


class WithdrawTest(ReleaseCase):
    def test_the_branch_goes_the_pull_request_closes_and_what_stays_is_named(self):
        for closes in (True, False):  # GitHub closes it by itself, or not yet
            with self.subTest(closes=closes):
                self.does('open', '0.9.0')
                self.github(closes=closes)
                said = self.does('withdraw', '0.9.0')
                self.assertEqual(self.branches(), {'main': self.main})
                n = self.state()['pulls'][-1]['number']
                self.assertEqual({p['state'] for p in self.state()['pulls']} - {'closed'} if not closes else set(), set())
                self.assertEqual(['pr', 'close', str(n), '-R', REPO] in self.changes(), not closes)
                for page in (f'{release.PAGE}/pull/{n} ', f'{release.PAGE}/commit/{self.copy}', 'support.github.com'):
                    self.assertIn(page, said)
                self.assertIn('All of it is done already', self.does('withdraw', '0.9.0'))

    def test_once_it_is_in_main_it_stops(self):
        self.does('open', '0.9.0')
        self.git('push', '-q', 'origin', 'main')  # as ship does, stopped before the branch went
        self.stops('in the public main already', 'withdraw', '0.9.0')
        self.git('push', '-q', 'origin', f':{BRANCH}')
        self.stops('in the public main already', 'withdraw', '0.9.0')

    def test_one_that_went_in_by_githubs_button_as_another_commit_stops(self):
        self.does('open', '0.9.0')
        self.github(pulls=[{**self.state()['pulls'][0], 'state': 'closed', 'merged_at': '2026-12-22T11:00:00Z'}])
        self.git('push', '-q', 'origin', f':{BRANCH}')
        self.stops('in the public main already', 'withdraw', '0.9.0')

    def test_a_second_copy_of_a_number_whose_first_is_in_main_can_go(self):
        self.does('open', '0.9.0')
        self.git('push', '-q', 'origin', 'main', f':{BRANCH}')
        self.github(pulls=[{**self.state()['pulls'][0], 'state': 'closed', 'merged_at': '2026-12-22T11:00:00Z'}])
        self.stops('in the public main already', 'withdraw', '0.9.0')
        first, new = self.copy, self.make_copy('An app, fixed.\n')
        self.proven(new)
        self.does('open', '0.9.0')
        self.does('withdraw', '0.9.0')
        self.assertEqual(self.branches(), {'main': first})

    def test_with_nothing_there_or_no_answer_it_stops(self):
        self.stops('nothing to take back', 'withdraw', '0.9.0')
        self.does('open', '0.9.0')
        self.github(broken={f'api repos/{REPO}/compare': 'HTTP 502'})
        self.stops('HTTP 502', 'withdraw', '0.9.0')

    def test_another_versions_branch_stays(self):
        self.git('push', '-q', 'origin', f'main:refs/heads/{BRANCH}-test.1')
        self.does('open', '0.9.0')
        self.does('withdraw', '0.9.0')
        self.assertEqual(self.branches(), {'main': self.main, f'{BRANCH}-test.1': self.copy})


class ShipCase(ReleaseCase):
    """0.9.0 is open, its tests passed, and what a stranger sees is clean. The lookout is the real one, asked of the same bare repo and
    of a stand-in for GitHub's pages (test_lookout.py)."""

    def setUp(self):
        super().setUp()
        self.does('open', '0.9.0')
        self.told = len(self.changes())
        self.checked('Small tests', 'A4 test')
        self.pages = GitHub()
        threading.Thread(target=self.pages.serve_forever, daemon=True).start()
        self.addCleanup(self.pages.server_close)
        self.addCleanup(self.pages.shutdown)
        self.patch(lookout, 'API', self.pages.url)
        self.patch(lookout, 'GIT', self.public)
        self.patch(lookout, 'FOLDER', self.lair)
        self.tag = 'refs/tags/v0.9.0'

    def checked(self, *names, more=(), **how):
        """GitHub's checks on the copy, passed when `how` does not say otherwise; `more` are kept from before."""
        self.github(checks=[*more, *({'id': 500 + len(more) + i, 'name': n, 'head_sha': self.copy, 'status': 'completed', 'conclusion': 'success',
                                      'app': {'slug': 'github-actions'}, **how} for i, n in enumerate(names))])

    def looked(self, **how):
        """The lookout's kept answer: whole, clean and of now, when `how` does not say otherwise."""
        path = os.path.expanduser(lookout.STATE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            json.dump({'refs': lookout.refs(), 'looked': time.time() - 60, 'finds': [], 'known': [], 'tries': 0, 'why': '', 'right_folder': True, **how}, f)

    def pr_text(self, text):
        self.pages.pages[f'/repos/{REPO}/labels'] = [{'name': text}]

    def tags(self):
        """(in the owner's clone, on GitHub)"""
        return tuple(self.git('for-each-ref', '--format=%(objectname)', self.tag, cwd=c) for c in (self.app, self.public))

    def shipped(self, commit=None):
        commit = commit or self.copy
        self.assertEqual((self.branches(), self.tags()), ({'main': commit, 'v0.9.0': commit}, (commit, commit)))


class ShipTest(ShipCase):
    def test_the_copy_goes_to_main_then_the_branch_goes_then_the_tag(self):
        pushes = []
        real = release.git
        self.patch(release, 'git', lambda job, *args: (pushes.append(args) if args[0] == 'push' else None, real(job, *args))[1])
        said = self.does('ship', '0.9.0')
        self.shipped()
        self.assertEqual([p[-1] for p in pushes], [f'{self.copy}:refs/heads/main', f':refs/heads/{BRANCH}', f'{self.copy}:{self.tag}'])
        self.assertFalse([w for w in pushes[0] if 'force' in w or w.startswith(('-f', '+'))])
        self.assertEqual(self.changes()[self.told:], [])  # never GitHub's merge button
        self.assertIn('about a minute and a half', said)
        self.assertRegex(said.splitlines()[-1], rf'^Next: the AI waits for it, then gives you this line: {re.escape(OWNERS)} sign 0\.9\.0$')

    def test_a_required_check_that_did_not_pass_on_this_very_commit_stops(self):
        self.looked()
        one = self.state()['checks'][:1]
        for why, how in (('did not pass.*A4 test', {'conclusion': 'failure'}), ('did not pass.*A4 test', {'conclusion': 'skipped'}),
                         ('still running.*A4 test', {'status': 'in_progress', 'conclusion': None}),
                         ('are not there.*A4 test', {'head_sha': self.main}), ('are not there.*A4 test', {'head_sha': self.main, 'everywhere': True}),
                         ('are not there.*A4 test', {'app': {'slug': 'another'}})):
            with self.subTest(how):
                self.checked('A4 test', more=one, **how)
                self.stops(why, 'ship', '0.9.0')
        self.checked('Small tests')
        self.stops('are not there.*A4 test', 'ship', '0.9.0')

    def test_the_newest_run_of_a_check_counts(self):
        self.looked()
        passed = self.state()['checks']
        self.checked('A4 test', more=passed, conclusion='failure')
        self.github(checks=self.state()['checks'][::-1])  # in whatever order GitHub names them
        self.stops('did not pass.*A4 test', 'ship', '0.9.0')
        self.checked('A4 test', more=self.state()['checks'][::-1])
        self.does('ship', '0.9.0')

    def test_a_check_that_main_does_not_require_does_not_count(self):
        self.checked('Another', more=self.state()['checks'], conclusion='failure')
        self.does('ship', '0.9.0')

    def test_when_the_lock_or_the_checks_cannot_be_read_it_stops(self):
        self.looked()
        for how in ({'required': None}, {'required': []}, {'required': ['Small tests', 'A4 test'], 'unnamed': 1}):
            with self.subTest(how):
                self.github(**how)
                self.stops('Stopped: ', 'ship', '0.9.0')

    def test_a_copy_that_is_not_open_or_not_the_open_one_stops(self):
        self.looked()
        self.stops('not Codename: Kaiju 0.9.1', 'ship', '0.9.1')
        self.git('update-ref', f'refs/heads/{BRANCH}', self.main, cwd=self.public)
        self.stops('another copy', 'ship', '0.9.0')
        self.git('update-ref', '-d', f'refs/heads/{BRANCH}', cwd=self.public)
        self.assertIn('release.py open 0.9.0', self.stops('is not open', 'ship', '0.9.0').splitlines()[-1])

    def test_a_main_that_moved_stops_and_is_never_forced(self):
        other = self.git('commit-tree', f'{self.main}^{{tree}}', '-p', self.main, '-m', 'x')
        self.git('push', '-q', '--no-verify', 'origin', f'{other}:refs/heads/main')
        self.stops('made again', 'ship', '0.9.0')
        self.git('update-ref', 'refs/heads/main', self.main, cwd=self.public)
        self.looked()
        kept = lookout.kept

        def moved(longest):
            answer = kept(longest)
            self.git('update-ref', 'refs/heads/main', other, cwd=self.public)
            return answer
        self.patch(lookout, 'kept', moved)
        code, said = self.type('ship', '0.9.0')
        self.assertEqual((code, self.branches(), self.tags()), (1, {'main': other, BRANCH: self.copy}, ('', '')), said)
        self.assertIn('Nothing was changed', said)


class ShipLookTest(ShipCase):
    def test_a_kept_answer_of_now_is_enough(self):
        self.looked()
        self.does('ship', '0.9.0')
        self.assertEqual(self.pages.asked, [])
        self.shipped()

    def test_a_kept_answer_counts_for_15_minutes(self):
        self.pr_text(OLD)  # written since, without a push
        self.looked(looked=time.time() - 14 * 60)
        self.does('ship', '0.9.0', '--practice')
        self.assertEqual(self.pages.asked, [])
        self.looked(looked=time.time() - 16 * 60)
        self.stops('The lookout found', 'ship', '0.9.0')
        self.assertTrue(self.pages.asked)

    def test_a_kept_find_of_now_stops(self):
        self.looked(finds=['a word'])
        self.assertIn('a word', self.stops('The lookout found', 'ship', '0.9.0'))
        self.assertEqual(self.pages.asked, [])

    def test_an_answer_that_is_not_whole_or_not_of_now_is_not_taken_and_it_looks_itself(self):
        for how in ({'refs': 'of before'}, {'right_folder': False}, {'refs': None}, {'looked': time.time() - 25 * 3600}, {'looked': time.time() + 3600}, {'tries': 1},
                    {'finds': None}, {'looked': None}):
            with self.subTest(how):
                self.looked(**how)
                self.pages.asked.clear()
                self.does('ship', '0.9.0', '--practice')
                self.assertTrue(self.pages.asked)
        self.pr_text(OLD)
        self.stops('The lookout found', 'ship', '0.9.0', '--practice')
        self.stops('The lookout found', 'ship', '0.9.0')

    def test_with_no_answer_kept_it_looks_and_goes_on_without_the_owners_key(self):
        seen = []
        look = lookout.look
        self.patch(lookout, 'look', lambda: (seen.append([k for k in release.KEYS if k in os.environ]), look())[1])
        self.does('ship', '0.9.0')
        self.assertEqual((seen, self.pages.logins), ([[]], []))
        self.shipped()

    def test_a_look_that_cannot_tell_stops(self):
        self.pages.down[f'/repos/{REPO}/labels'] = 503
        self.stops('cannot tell whether', 'ship', '0.9.0')
        self.stops('cannot tell whether', 'ship', '0.9.0', '--practice')

    def test_a_push_during_the_look_stops(self):
        look = lookout.look

        def pushed():
            answer = look()
            self.git('update-ref', 'refs/heads/side', self.main, cwd=self.public)
            return answer
        self.patch(lookout, 'look', pushed)
        code, said = self.type('ship', '0.9.0')
        self.assertEqual((code, self.branches()['main'], self.tags()), (1, self.main, ('', '')), said)


class ShipTagTest(ShipCase):
    def second(self):
        """0.9.0 was shipped and its draft failed: a new copy of it is open, with its tests passed."""
        self.does('ship', '0.9.0')
        first, self.copy = self.copy, self.make_copy('An app, fixed.\n')
        self.proven(self.copy)
        self.does('open', '0.9.0')
        self.checked('Small tests', 'A4 test')
        return first

    def test_a_drafts_tag_moves_to_the_new_copy(self):
        first = self.second()
        self.github(releases=[{'tag_name': 'v0.9.0', 'draft': True}])
        self.assertEqual(self.tags(), (first, first))
        self.assertIn(f'from {first[:10]}', self.does('ship', '0.9.0'))
        self.shipped()

    def test_a_published_versions_tag_never_moves(self):
        self.second()
        for releases in ([{'tag_name': 'v0.9.0', 'draft': False}], [{'tag_name': 'v0.9.0'}], {'message': 'x'}, [{'tag_name': f'v0.0.{i}', 'draft': False} for i in range(100)]):
            self.github(releases=releases)
            self.stops('Stopped: ', 'ship', '0.9.0')

    def test_one_published_while_it_ran_keeps_its_tag(self):
        first = self.second()
        real = release.heads

        def heads(job):
            now = real(job)
            if now['main'] == self.copy:
                self.github(releases=[{'tag_name': 'v0.9.0', 'draft': False}])
            return now
        self.patch(release, 'heads', heads)
        code, said = self.type('ship', '0.9.0')
        self.assertEqual((code, self.tags()), (1, (first, first)), said)
        self.assertRegex(said, r'is published[\s\S]*Not done:\n  The tag')

    def test_a_tag_that_github_refuses_is_not_put_in_the_clone_either(self):
        with open(f'{self.public}/hooks/update', 'w') as f:
            f.write('#!/bin/sh\ncase "$1" in refs/tags/*) exit 1;; esac\n')
        os.chmod(f'{self.public}/hooks/update', 0o755)
        code, said = self.type('ship', '0.9.0')
        self.assertEqual((code, self.tags()), (1, ('', '')), said)
        self.assertRegex(said, r'Not done:\n  The tag')

    def test_the_owners_key_asks_for_the_releases(self):
        self.does('ship', '0.9.0')
        self.assertEqual({c[0] for c in self.calls('api', f'repos/{REPO}/releases?per_page=100')}, {True})

    def test_a_tag_in_the_clone_alone_is_put_right(self):
        self.git('update-ref', self.tag, self.main)
        self.does('ship', '0.9.0')
        self.shipped()
        self.git('update-ref', self.tag, self.main)
        self.assertNotIn('starts the build', self.does('ship', '0.9.0'))
        self.shipped()


class ShipAgainTest(ShipCase):
    def test_stopped_after_any_step_the_same_line_does_what_is_left(self):
        real = release.git
        for at in range(3):
            with self.subTest(at):
                pushed = []

                def git(job, *args):
                    if args[0] == 'push':
                        if len(pushed) == at:
                            raise release.Stop('the line broke')
                        pushed.append(args[-1])
                    return real(job, *args)
                with mock.patch.object(release, 'git', git):
                    code, said = self.type('ship', '0.9.0')
                self.assertEqual((code, len(pushed)), (1, at), said)
                self.assertEqual('Nothing was changed' in said, not at)
                # GitHub tests the commit again once it is in main: those runs are no reason to stop half-way
                self.checked('Small tests', 'A4 test', more=self.state()['checks'], **({'status': 'in_progress', 'conclusion': None} if at else {}))
                said = self.does('ship', '0.9.0')
                self.assertEqual(said.count('Already so'), at)
                self.shipped()
                self.assertIn('All of it is done already', self.does('ship', '0.9.0'))
                for ref, sha in (('refs/heads/main', self.main), (f'refs/heads/{BRANCH}', self.copy)):
                    self.git('update-ref', ref, sha, cwd=self.public)
                for clone in (self.app, self.public):
                    self.git('update-ref', '-d', self.tag, cwd=clone)
                self.git('update-ref', 'refs/remotes/origin/main', self.main)
                self.checked('Small tests', 'A4 test')

    def test_half_way_a_find_still_stops_the_tag(self):
        self.git('push', '-q', 'origin', 'main')
        self.pr_text(OLD)
        self.stops('The lookout found', 'ship', '0.9.0')

    def test_practice_checks_all_of_it_and_changes_nothing(self):
        os.environ['GH_TOKEN'] = ''
        before = self.there(), self.tags(), self.state()
        said = self.does('ship', '0.9.0', '--practice')
        self.assertEqual((self.there(), self.tags(), self.state()), before)
        self.assertFalse(os.path.exists(os.path.expanduser(lookout.STATE)))
        self.assertIn('Practice could not check: whether your key may', said)
        self.checked('Small tests')
        self.stops('are not there', 'ship', '0.9.0', '--practice')
        self.checked('Small tests', 'A4 test')
        self.patch(apppush, 'refusals', lambda *a: ['a reason'])
        self.stops('The check before the push says no:\n  a reason', 'ship', '0.9.0', '--practice')


class PracticeTest(ReleaseCase):
    def test_it_needs_no_key_changes_nothing_and_says_what_it_could_not_check(self):
        for word in ('open', 'withdraw'):
            for key in ('', 'the owners'):
                with self.subTest(word, key=key):
                    os.environ['GH_TOKEN'] = key
                    before, told, state = self.there(), self.changes(), self.state()
                    said = self.does(word, '0.9.0', '--practice')
                    self.assertEqual((self.there(), self.changes(), self.state()), (before, told, state))
                    self.assertIn('The plan:', said)
                    self.assertIn('Practice could not check: whether your key may', said)
                    self.assertEqual(said.splitlines()[-1], f'Next: for real, you type in a terminal window of your own: {OWNERS} {word} 0.9.0')
            os.environ['GH_TOKEN'] = 'the owners'
            if word == 'open':
                self.does('open', '0.9.0')
        self.assertEqual({c[0] for c in self.calls('api', f'repos/{REPO}/releases?per_page=100')}, {True, False})  # the key is taken off in practice

    def test_from_a_branch_it_warns_and_goes_on(self):
        with open(f'{self.lair}/tools/x.py', 'w') as f:
            f.write('changed\n')
        said = self.does('open', '0.9.0', '--practice')
        self.assertIn('Warning: for real it would stop here. This folder has changes of its own', said)
        self.assertIn(os.path.expanduser(freshfolder.FOLDER), said)

    def test_what_stops_the_real_one_stops_it_too(self):
        self.proven(self.copy, 'failure')
        self.stops('did not pass its tests', 'open', '0.9.0', '--practice')
        self.proven(self.copy)
        self.patch(apppush, 'refusals', lambda *a: ['a reason'])
        self.stops('The check before the push says no:\n  a reason', 'open', '0.9.0', '--practice')

    def test_every_change_goes_through_the_one_way_that_practice_cannot_pass(self):
        with open(release.__file__) as f:
            text = f.read()
        kinds = r"'push', |'(?:create|close|rerun|update-ref)'|signversion\.(?:sign_version|attach|last_search)\b"
        self.assertEqual(re.findall(rf"^.*(?:{kinds}).*$", text, re.M), re.findall(r"^ +change\(job, (?:g|signing, ).*$", text, re.M))
        ran = []
        with self.assertRaises(AssertionError):
            release.change(release.Job('open', '0.9.0', True), lambda: ran.append(1), may=())
        self.assertEqual(ran, [])
        self.assertEqual(self.type('open', '0.9.0', '--prac')[0], 2)

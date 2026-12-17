"""Tests for the guard's part that keeps other ways off the private repo's main (mainguard.py, #756), through guard.py: real
git checkouts, a made-up gh, nothing pushed.
    python3 -I -m unittest discover -s tools/brain -p 'test_mainguard.py'
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import guard
import mainguard

HERE = os.path.dirname(os.path.abspath(__file__))
GH = '''#!/usr/bin/env python3
import json, os, sys
home = os.environ['STAND_IN']
open(home + '/asked', 'a').write(' '.join(sys.argv[1:]) + '\\n')
say = json.load(open(home + '/github.json')).get(sys.argv[2][len('repos/'):].lower())
if say is None:
    sys.exit('error connecting to api.github.com')
print(json.dumps(say))
'''
OURS, NOTES = 'owner/den', 'owner/notes'


class MainGuardCase(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='mainguard-')
        self.addCleanup(shutil.rmtree, self.home, True)
        os.makedirs(f'{self.home}/bin')
        with open(f'{self.home}/bin/gh', 'w') as f:
            f.write(GH)
        os.chmod(f'{self.home}/bin/gh', 0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(HOME=self.home, STAND_IN=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', GIT_CONFIG_NOSYSTEM='1')
        self.patch(unittest.mock.patch.dict(os.environ, env, clear=True))
        self.ours, self.fix = self.checkout('ours', OURS, 'main'), self.checkout('fix', OURS, 'fix-9')
        self.notes = self.checkout('notes', NOTES, 'main')
        self.patch(unittest.mock.patch.object(mainguard, 'HERE', self.ours))
        self.github(private=True)

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def git(self, *args, cwd=None):
        subprocess.run(['git', *args], cwd=cwd or self.home, check=True, capture_output=True)

    def checkout(self, name, slug, branch):
        folder = f'{self.home}/{name}'
        self.git('init', '-q', '-b', branch, folder)
        self.git('remote', 'add', 'origin', f'https://github.com/{slug}.git', cwd=folder)
        return folder

    def github(self, private, **more):
        """What GitHub says of each repo; one left out gets no answer."""
        with open(f'{self.home}/github.json', 'w') as f:
            json.dump({OURS: {'full_name': 'Owner/Den', 'private': private}, NOTES: {'full_name': 'Owner/Notes', 'private': True},
                       **more}, f)

    def judge(self, command, cwd=None):
        return guard.refusal('Bash', {'command': command}, cwd or self.fix)

    def refuses(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(command):
                self.assertIn('kf-merge', self.judge(command, cwd) or '')

    def allows(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(command):
                self.assertIsNone(self.judge(command, cwd))


PUSHES = ('git push origin main', 'git push origin HEAD:main', 'git push -u origin fix-9:refs/heads/main', 'git push origin fix-9 HEAD:heads/main',
          'git push origin :main', 'git push --delete origin main', 'git push origin -d main', 'git push --all origin', 'git push --branches',
          'git push origin :', "git push origin 'refs/heads/*:refs/heads/*'", 'git push https://github.com/Owner/Den HEAD:main',
          'git push git@github.com:owner/den.git HEAD:main', 'git push --no-verify -o ci.skip origin HEAD:main',
          'git push --repo=origin --all', 'sudo git push origin HEAD:main', 'bash -c "git push origin HEAD:main"',
          'git fetch && git push origin HEAD:main', 'git push ssh://git@github.com/owner/den.git HEAD:main')
GH_WAYS = ('gh pr merge 12 --merge', 'gh pr merge', 'gh pr merge 12 --auto --squash', 'gh pr -R owner/den merge 12', 'gh -R owner/den pr merge 12',
           'gh pr merge https://github.com/owner/den/pull/12 --admin',
           'gh api -X PUT repos/{owner}/{repo}/pulls/12/merge', 'gh api --method=put /repos/owner/den/pulls/12/merge',
           'gh api repos/owner/den/merges -f base=main -f head=fix-9', 'gh api repos/owner/den/merges --input body.json',
           'gh api -XPATCH repos/owner/den/git/refs/heads/main -f sha=abc', 'gh api -X DELETE repos/owner/den/git/refs/heads/main',
           'gh api -X PUT repos/owner/den/contents/a.md -f message=x -f content=eA==',
           'gh api -X PUT repos/owner/den/contents/a.md -f branch=main -f content=eA==',
           'gh api -X PUT https://api.github.com/repos/owner/den/pulls/12/merge',
           "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
           "gh api graphql -f query='mutation { createCommitOnBranch(input: {}) { clientMutationId } }'",
           'gh api -iX PUT repos/owner/den/pulls/12/merge', 'gh api -iXPUT repos/owner/den/pulls/12/merge')  # gh reads -iX as --include -X

TODAY = [way for way in GH_WAYS if 'graphql' not in way]  # a graphql change to code names no repo: always refused, for the app's repo (#753)


class PrivateTest(MainGuardCase):
    def test_a_push_to_main_is_refused(self):
        self.refuses(*PUSHES)

    def test_a_push_of_the_branch_one_is_on_is_refused_on_main(self):
        own = ('git push', 'git push origin', 'git push origin HEAD', 'git push -u origin @')
        self.refuses(*own, cwd=self.ours)
        self.allows(*own)
        self.refuses(f'git -C {self.ours} push', f'cd {self.ours} && git push', 'git -C ../ours push')
        self.allows('git -C ../fix push', cwd=self.ours)

    def test_a_branch_switched_to_on_the_same_line_counts(self):
        self.refuses('git switch main && git merge fix-9 && git push', 'git checkout main; git push origin HEAD', 'git switch -C main && git push')
        self.allows('git switch -c fix-10 && git push -u origin HEAD', 'git switch main && git pull && git checkout fix-9 && git push', cwd=self.ours)
        open(f'{self.ours}/a.md', 'w').close()
        self.refuses('git checkout a.md && git push', 'git checkout fix-9 -- b.md && git push', cwd=self.ours)

    def test_a_branch_that_pushes_to_main_by_its_settings(self):
        self.git('-c', 'user.name=T', '-c', 'user.email=t@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'x', cwd=self.fix)
        self.git('update-ref', 'refs/remotes/origin/main', 'HEAD', cwd=self.fix)
        self.git('config', 'push.default', 'upstream', cwd=self.fix)
        self.git('config', 'branch.fix-9.remote', 'origin', cwd=self.fix)
        self.git('config', 'branch.fix-9.merge', 'refs/heads/main', cwd=self.fix)
        self.refuses('git push', 'git push origin')
        self.allows('git push origin fix-9')

    def test_a_branch_named_by_a_variable_or_an_alias_is_read(self):
        """appguard's reading of the call: a variable set on the line, one only known when it runs, a git alias (#718's review)."""
        self.refuses('b=main; git push origin HEAD:$b', 'b=main && git push origin "HEAD:${b}"', 'git push origin HEAD:${B:-main}',
                     'git push origin HEAD:$(echo main)', 'git push origin HEAD:$B', 'git -c alias.p=push p origin HEAD:main')
        self.refuses('GH_REPO=owner/den gh pr merge 12', 'export GH_REPO=owner/den; gh pr merge 12', 'r=owner/den; gh pr merge 12 -R $r', cwd=self.notes)
        self.git('config', 'alias.up', 'push origin HEAD:main', cwd=self.fix)
        self.refuses('git up')
        with unittest.mock.patch.dict(os.environ, B='fix-9'):
            self.allows('b=fix-9; git push origin HEAD:$b', 'git push origin HEAD:$B', 'git -c alias.p=push p origin fix-9')
        self.allows('GH_REPO=owner/notes gh pr merge 3', cwd=self.notes)

    def test_a_fault_in_appguards_reading_leaves_the_main_guard_on_the_words_as_written(self):
        with unittest.mock.patch('appguard.App.judge', side_effect=KeyError):
            self.refuses('git push origin HEAD:main', 'gh pr merge 12')
            self.allows('git push origin fix-9')

    def test_merges_through_gh_are_refused(self):
        self.refuses(*GH_WAYS)

    def test_an_options_value_is_not_taken_for_the_pull_request(self):
        """From another repo's checkout, where only the address says whose main it is."""
        theirs = 'https://github.com/owner/den/pull/12'
        self.refuses(f'gh pr merge -b "all good" {theirs}', f'gh pr merge --subject Lamp {theirs} --merge',
                     f'gh pr merge --match-head-commit {"a" * 40} {theirs}', f'gh pr merge {theirs} --body --help', cwd=self.notes)
        self.allows(f'gh pr merge --body "{theirs}" 3', cwd=self.notes)

    def test_what_does_not_reach_main_passes(self):
        self.allows('git push -u origin fix-9', 'git push origin HEAD:refs/heads/x', 'git push origin main:copy-of-main', 'git push origin main-2',
                    'git push --dry-run origin HEAD:main', 'git merge main', 'git pull origin main', 'git commit -m "git push origin main"',
                    'gh pr view 12', 'gh pr merge --help', 'gh pr merge 12 --disable-auto', 'gh api repos/owner/den/pulls/12/merge',
                    'gh api repos/owner/den/git/refs/heads/main', 'gh api repos/owner/den/merges -f base=spec-9 -f head=fix-9',
                    'gh api repos/owner/den/contents/a.md', 'gh api -X PUT repos/owner/den/contents/a.md -f branch=fix-9 -f content=eA==',
                    'gh api -X PATCH repos/owner/den/git/refs/heads/fix-9 -f sha=abc', "gh api graphql -f query='{ viewer { login } }'",
                    'gh issue comment 5 --body "then gh pr merge 12"', 'tools/brain/kf-merge 12')

    def test_another_repos_main_is_its_own(self):
        self.allows('git push', 'git push origin main', 'gh pr merge 3 --merge', cwd=self.notes)
        self.allows(f'git -C {self.notes} push origin main', 'gh pr merge 3 -R owner/notes', f'git push {self.home}/standin.git main',
                    'gh api -X PUT repos/owner/notes/pulls/3/merge')
        self.allows('git push origin main', cwd=self.home)  # no checkout at all

    def test_our_repo_under_a_name_it_had_before(self):
        self.github(True, **{'old/name': {'full_name': 'Owner/Den', 'private': True}})
        self.refuses('git push https://github.com/old/name.git HEAD:main', 'gh pr merge 12 -R old/name')

    def test_the_hook_itself_refuses_with_exit_2(self):
        """guard.py as Claude Code runs it, in a checkout whose origin is the private repo."""
        shutil.copytree(HERE, f'{self.ours}/tools/brain', ignore=lambda _, names: [n for n in names if not n.endswith('.py')])
        call = {'tool_name': 'Bash', 'tool_input': {'command': 'git push origin HEAD:main'}, 'cwd': self.fix}
        done = subprocess.run([sys.executable, '-I', f'{self.ours}/tools/brain/guard.py'], input=json.dumps(call), capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn('kf-merge', done.stderr)


class NotPrivateTest(MainGuardCase):
    def test_while_the_repo_is_public_todays_rules_stay(self):
        self.github(private=False)
        self.allows(*PUSHES, *TODAY)

    def test_not_able_to_tell_leaves_todays_rules(self):
        with open(f'{self.home}/github.json', 'w') as f:
            f.write('{}')
        self.allows(*PUSHES, *TODAY)
        os.remove(f'{self.home}/bin/gh')
        with unittest.mock.patch.dict(os.environ, PATH=f'{self.home}/bin:/usr/sbin'):
            self.allows('git push origin HEAD:main')

    def test_github_is_asked_only_about_a_way_onto_main_and_once_a_call(self):
        self.allows('git push -u origin fix-9', 'git status', 'gh pr view 12')
        self.assertFalse(os.path.exists(f'{self.home}/asked'))
        self.github(private=False)
        self.allows('git push origin HEAD:main; git push origin HEAD:main; gh pr merge 12')
        with open(f'{self.home}/asked') as f:
            self.assertEqual(len(f.readlines()), 1)


if __name__ == '__main__':
    unittest.main()

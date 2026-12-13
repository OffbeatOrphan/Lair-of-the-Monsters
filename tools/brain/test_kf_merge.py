"""Tests for kf-merge (#756): real git against a folder that stands in for GitHub, the real kf-suite-lock, made-up gh and npm,
with Power Test off (test_powertest.py has it on).
    python3 -I -m unittest discover -s tools/brain -p 'test_kf_merge.py'
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import ownerallow

HERE = os.path.dirname(os.path.abspath(__file__))
# The PR's newest commit and main's are read from the stand-in GitHub at every look, as the real one would say them.
GH = '''#!/usr/bin/env python3
import json, os, subprocess, sys
home, args = os.environ['HOME'], sys.argv[1:]
if os.path.exists(home + '/gh-down'):
    sys.exit('error connecting to api.github.com')
say = json.load(open(home + '/pr.json'))
head = subprocess.run(['git', '-C', home + '/github.git', 'rev-parse', 'refs/pull/12/head'], capture_output=True, text=True).stdout.strip()
if args[:2] == ['repo', 'view']:
    print(json.dumps({'isPrivate': say['private']}))
elif args[:2] == ['pr', 'view']:
    print(json.dumps(dict(say['pr'], headRefOid=head, changedFiles=len(say['files']))))
elif args[0] == 'api' and '/pulls/12/files' in args[-1]:
    print(json.dumps([[{'filename': f} for f in say['files']]]))
else:
    sys.exit(f'gh stand-in: {args}')
'''
# `npm run <test>` fails where the commit holds a file red-<test>; $HOME/during runs while the tests do. `npm ci` installs
# node_modules from the folder's package-lock.json (its copy, as npm's own node_modules/.package-lock.json).
NPM = '''#!/bin/sh
echo "$(git rev-parse HEAD) $*" >> "$HOME/npm.log"
[ "$1" != ci ] || { rm -rf node_modules; mkdir node_modules; cp package-lock.json node_modules/.package-lock.json 2>/dev/null; }
[ "$1" = run ] || exit 0
[ ! -f "$HOME/during" ] || [ "$2" != test:a4 ] || sh "$HOME/during" || exit 9
[ ! -f "red-$(echo "$2" | tr : -)" ] || { echo "not ok 3 - $2 broke"; exit 1; }
'''
# Every scope's options go to $HOME/scopes, a line each, ending each with |.
SYSTEMD_RUN = '#!/bin/sh\nfor a; do [ "$a" = bash ] && break; printf "%s|" "$a"; done >> "$HOME/scopes"; echo >> "$HOME/scopes"\n' \
              'while [ "$1" != bash ]; do shift; done\nexec "$@"\n'


def switch_off(home):
    """Power Test's switch in the stand-in `home`, off (#885), for tests of what the tools do apart from it: a missing one means on."""
    path = os.path.join(home, *ownerallow.PLACE.split('/')[1:], 'powertest', 'switch.jsonl')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write('{"at": "2026-12-01T00:00:00Z", "on": false}\n')


TESTS = ['run check', 'run test:a4', 'run test:integration']


class MergeTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='kf-merge-')
        self.addCleanup(shutil.rmtree, self.home, True)
        switch_off(self.home)
        os.makedirs(f'{self.home}/bin')
        for name, text in (('gh', GH), ('npm', NPM), ('systemd-run', SYSTEMD_RUN), ('journalctl', '#!/bin/sh\n')):
            with open(f'{self.home}/bin/{name}', 'w') as f:
                f.write(text)
            os.chmod(f'{self.home}/bin/{name}', 0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env = {k: v for k, v in self.env.items() if not k.startswith('KF_')}
        # KF_REMOTE=0: never the real test machine's kf-remote-test (it would try it with no key, then run here).
        # KF_JOURNAL_WAIT=0: the stand-in journalctl has no lines to wait for.
        self.env.update(HOME=self.home, PATH=f'{self.home}/bin:{os.environ["PATH"]}', GIT_CONFIG_NOSYSTEM='1', KF_REMOTE='0', KF_JOURNAL_WAIT='0')
        self.github, self.repo = f'{self.home}/github.git', f'{self.home}/code/app'
        self.git('config', '--global', 'user.name', 'T', cwd=self.home)
        self.git('config', '--global', 'user.email', 't@example.invalid', cwd=self.home)
        self.git('init', '-q', '--bare', '-b', 'main', self.github, cwd=self.home)
        self.git('init', '-q', '-b', 'main', self.repo, cwd=self.home)
        self.git('remote', 'add', 'origin', self.github)
        with open(f'{self.repo}/.gitignore', 'w') as f:
            f.write('node_modules/\nui/node_modules/\n')  # as the app's
        self.main = self.commit('app.txt')
        self.git('push', '-q', 'origin', 'main')
        self.git('switch', '-q', '-c', 'fix-9')
        self.head = self.push_pr('fix.txt')
        self.say = {'private': True, 'files': ['docs/fix.md'],
                    'pr': {'state': 'OPEN', 'isDraft': False, 'baseRefName': 'main', 'headRefName': 'fix-9', 'title': 'Fix the lamp'}}

    def git(self, *args, cwd=None):
        return subprocess.run(['git', *args], cwd=cwd or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name, text='x\n'):
        os.makedirs(os.path.dirname(f'{self.repo}/{name}'), exist_ok=True)
        with open(f'{self.repo}/{name}', 'w') as f:
            f.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', f'Add {name}')
        return self.git('rev-parse', 'HEAD')

    def push_pr(self, name, text='x\n'):
        sha = self.commit(name, text)
        self.git('push', '-q', 'origin', 'HEAD:refs/heads/fix-9', 'HEAD:refs/pull/12/head')
        return sha

    def on_github(self, ref='refs/heads/main'):
        return self.git('rev-parse', ref, cwd=self.github)

    def ran(self):
        try:
            with open(f'{self.home}/npm.log') as f:
                return [line.split(' ', 1) for line in f.read().splitlines()]
        except FileNotFoundError:
            return []

    def during(self, script):
        with open(f'{self.home}/during', 'w') as f:
            f.write(script)

    def merge(self, *args):
        with open(f'{self.home}/pr.json', 'w') as f:
            json.dump(self.say, f)
        done = subprocess.run([f'{HERE}/kf-merge', *(args or ['12'])], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=120)
        self.out = done.stdout + done.stderr
        return done.returncode

    def refused(self, code, *words, tested=False):
        """Not merged, and said why; `tested`: the tests did run."""
        before = self.on_github()
        self.assertEqual(self.merge(), code, self.out)
        self.assertEqual(self.on_github(), before)
        self.assertNotIn('MERGED', self.out.replace('NOT MERGED', ''))
        for word in ('NOT MERGED', *words):
            self.assertIn(word, self.out)
        self.assertEqual(bool(self.ran()), tested, self.ran())
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)

    def test_the_commit_that_passed_every_test_is_the_one_on_main(self):
        self.assertEqual(self.merge(), 0, self.out)
        now = self.on_github()
        self.assertEqual(self.git('rev-list', '--parents', '-n1', now, cwd=self.github).split(), [now, self.main, self.head])
        self.assertEqual(sorted(what for sha, what in self.ran() if what.startswith('run')), TESTS)
        self.assertEqual({sha for sha, what in self.ran()}, {now})
        self.assertIn(f'PR #12 MERGED at {now[:7]}', self.out)
        self.assertIn('Merge pull request #12', self.git('log', '-1', '--format=%s', now, cwd=self.github))
        self.assertEqual(len(self.git('worktree', 'list').splitlines()), 1)  # its folders are gone again

    def with_the_list(self, text=None):
        """main holds scripts/big-test.mjs (the real one, or `text`), and the pull request starts anew from it."""
        if text is None:
            with open(os.path.join(HERE, '..', '..', 'scripts', 'big-test.mjs')) as f:
                text = f.read()
        self.git('switch', '-q', 'main')
        self.main = self.commit('scripts/big-test.mjs', f"{text}\n// {self.git('rev-parse', 'HEAD')}\n")
        self.git('push', '-q', 'origin', 'main')
        self.git('switch', '-q', '-C', 'fix-10')

    def ran_tests(self):
        return sorted(what for sha, what in self.ran() if what.startswith('run'))

    def test_a_change_to_only_notes_rules_or_our_tools_skips_the_integration_run(self):
        self.with_the_list()
        for name in ('docs/a.md', 'tools/brain/README.md', 'tools/brain/draw.py'):
            self.git('fetch', '-q', 'origin')
            self.git('reset', '-q', '--hard', 'origin/main')
            self.git('commit', '-q', '--allow-empty', '-m', 'start')
            sha = self.commit(name)
            self.git('push', '-qf', 'origin', f'{sha}:refs/pull/12/head')
            self.assertEqual(self.merge(), 0, self.out)
            self.assertEqual(self.ran_tests(), TESTS[:2], name)
            self.assertIn('skipped', self.out)
            os.remove(f'{self.home}/npm.log')

    def test_any_other_change_and_one_that_cannot_be_placed_gets_every_test(self):
        cases = ((None, ['docs/a.md', 'src/a.ts']), (None, ['scripts/big-test.mjs']),  # its own new list would say no
                 (None, ['new-folder/a.md']), ('process.exit(1)', ['docs/a.md']), ('console.log("no"); process.exit(1)', ['docs/a.md']),
                 ('console.log("what")', ['docs/a.md']))
        for text, names in cases:
            with self.subTest(text=text, names=names):
                self.with_the_list(text)
                for name in names:
                    sha = self.commit(name, f'console.log("no") // {len(self.ran())} {text}\n')
                self.git('push', '-qf', 'origin', f'{sha}:refs/pull/12/head')
                self.assertEqual(self.merge(), 0, self.out)
                self.assertEqual(self.ran_tests(), TESTS)
                os.remove(f'{self.home}/npm.log')
                self.git('fetch', '-q', 'origin')
                self.git('switch', '-q', 'main')
                self.git('reset', '-q', '--hard', 'origin/main')
                self.git('commit', '-q', '--allow-empty', '-m', 'next')

    def test_a_change_to_only_pages_the_rules_check_reads_runs_only_it(self):  # #790
        self.with_the_list()
        for names, tests in ((['tools/brain/docs/rules.md'], ['run check:rules']),
                             (['docs/agents/testing.md', 'CLAUDE.md', 'GLOSSARY.md', 'docs/adr/0019-a.md'], ['run check:rules']),
                             (['tools/brain/docs/rules.md', 'tools/brain/draw.py'], TESTS[:2]),
                             (['tools/brain/docs/rules.md', 'src/a.ts'], TESTS)):
            with self.subTest(names):
                self.git('fetch', '-q', 'origin')
                self.git('reset', '-q', '--hard', 'origin/main')
                self.git('commit', '-q', '--allow-empty', '-m', 'start')
                for name in names:
                    sha = self.commit(name, f"{names}\n")
                self.git('push', '-qf', 'origin', f'{sha}:refs/pull/12/head')
                self.assertEqual(self.merge(), 0, self.out)
                self.assertEqual(self.ran_tests(), tests)
                ui = [what for sha, what in self.ran() if 'ui' in what.split()]
                self.assertEqual(bool(ui), tests != ['run check:rules'], ui)  # the short path never installs the UI's packages
                os.remove(f'{self.home}/npm.log')
        self.assertIn('MERGED', self.out)

    def test_a_commit_with_a_failing_test_is_not_merged(self):
        for test in ('check', 'test-a4', 'test-integration'):
            with self.subTest(test):
                self.push_pr(f'red-{test}')
                self.refused(1, f"npm run {test.replace('-', ':')} failed", tested=True)
                with open(f'{self.home}/.local/share/kf-run/merge/{test}.log') as f:
                    self.assertIn('broke', f.read())
                self.git('rm', '-q', f'red-{test}')

    def test_a_test_that_fails_only_with_mains_newest_change_stops_it(self):
        self.git('switch', '-q', 'main')
        self.commit('red-check')
        self.git('push', '-q', 'origin', 'main')
        self.refused(1, 'npm run check failed', tested=True)

    def test_its_test_runs_say_which_pull_request_they_merge(self):
        self.assertEqual(self.merge(), 0, self.out)
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log') as f:
            folders = sorted(line.split('\t')[8] for line in f)
        self.assertEqual(folders, [f'{self.home}/code/KF-merge/{t} (merging #12)' for t in ('check', 'test-a4', 'test-integration')])
        with open(f'{self.home}/scopes') as f:
            said = sorted(a.removeprefix('--description=') for line in f for a in line.split('|') if a.startswith('--description='))
        self.assertEqual(said, ['merging #12: npm run check', 'merging #12: npm run test:a4', 'merging #12: npm run test:integration'])

    def test_its_kept_answers_say_which_pull_request_they_merge(self):
        late = self.git('commit-tree', '-p', self.main, '-m', 'late', f'{self.main}^{{tree}}')
        self.during(f'cd {self.repo} && git push -q origin {late}:refs/heads/main')
        self.assertEqual(self.merge(), 1, self.out)  # every test passed, but main changed after them
        self.assertEqual(self.merge(), 0, self.out)  # the same files: every answer is read
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log') as f:
            read = sorted(line.split('\t')[8] for line in f if line.split('\t')[1] == 'read')
        self.assertEqual(read, [f'{self.home}/code/KF-merge/{t} (merging #12)' for t in ('check', 'test-a4', 'test-integration')])

    def test_a_pull_request_changed_after_its_tests_is_not_merged(self):
        self.during(f'cd {self.repo} && echo y > late.txt && git add late.txt && git commit -q -m late && git push -q origin HEAD:refs/pull/12/head')
        self.refused(1, 'changed after its tests', self.head[:7], tested=True)

    def test_main_changed_after_the_tests(self):
        late = self.git('commit-tree', '-p', self.main, '-m', 'late', f'{self.main}^{{tree}}')
        self.during(f'cd {self.repo} && git push -q origin {late}:refs/heads/main')
        self.assertEqual(self.merge(), 1, self.out)
        self.assertEqual(self.on_github(), late)
        self.assertIn('NOT MERGED: main changed after the tests', self.out)

    def test_a_merge_with_the_same_files_as_a_passed_merge_runs_nothing(self):  # #793
        late = self.git('commit-tree', '-p', self.main, '-m', 'late', f'{self.main}^{{tree}}')
        self.during(f'cd {self.repo} && git push -q origin {late}:refs/heads/main')
        self.assertEqual(self.merge(), 1, self.out)  # every test passed, but main changed after them
        self.assertEqual(self.ran_tests(), TESTS)
        os.remove(f'{self.home}/npm.log')
        self.assertEqual(self.merge(), 0, self.out)
        self.assertEqual(self.ran(), [])  # not even its packages were installed
        now = self.on_github()
        self.assertEqual(self.git('rev-list', '--parents', '-n1', now, cwd=self.github).split(), [now, late, self.head])
        for test in TESTS:
            self.assertIn(f'npm {test} passed on ', self.out)
        self.assertIn(f'PR #12 MERGED at {now[:7]}', self.out)

    def test_a_local_pass_with_older_packages_than_the_commits_is_run_again(self):  # #773's review, spec 1
        """A builder merges main's newer lock file into the branch but keeps the packages installed from the older one; a
        pass run in that folder is kept, yet the merge with the same files still installs its packages and tests."""
        for lock in ('{"lock": "old"}', '{"lock": "new"}'):
            self.git('switch', '-q', 'main')
            self.main = self.commit('package-lock.json', lock + '\n')
            self.git('push', '-q', 'origin', 'main')
            self.git('switch', '-q', 'fix-9')
            self.git('merge', '-q', '--no-edit', 'main')
            if lock == '{"lock": "old"}':
                subprocess.run(['npm', 'ci'], cwd=self.repo, env=self.env, check=True)  # the stand-in: node_modules from the older lock
        self.head = self.push_pr('lamp.txt')
        with open(f'{self.repo}/node_modules/.package-lock.json') as f:
            self.assertEqual(f.read(), '{"lock": "old"}\n')
        done = subprocess.run([f'{HERE}/kf-suite-lock', 'npm run check'], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        again = subprocess.run([f'{HERE}/kf-suite-lock', 'npm run check'], cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)
        self.assertIn('npm run check passed on', again.stderr + again.stdout)  # it was kept: the builder's own run reads it
        os.remove(f'{self.home}/npm.log')
        self.assertEqual(self.merge(), 0, self.out)
        now = self.on_github()
        self.assertEqual(self.git('rev-parse', f'{now}^{{tree}}'), self.git('rev-parse', 'HEAD^{tree}'))  # the same files
        self.assertEqual(self.ran_tests(), TESTS)
        self.assertEqual(sorted(what for sha, what in self.ran() if what == 'ci'), ['ci'] * 3)

    def test_its_integration_run_is_split_with_the_test_machine(self):  # #795
        # A free test machine that passes all it runs, its calls written to remote-asked.
        with open(f'{self.home}/bin/kf-remote-test', 'w') as f:
            f.write('#!/bin/sh\necho "$*" >> "$HOME/remote-asked"\n[ "$1" != --state ] && exit 0\n'
                    'echo slots=3 vmcpus=6 vmload=0.20 vmmem=18500 hostload=1.10 hostmem=9000\n')
        os.chmod(f'{self.home}/bin/kf-remote-test', 0o755)
        del self.env['KF_REMOTE']
        for suite in ('alpha', 'beta'):
            self.commit(f'tests/integration/{suite}.mjs')
        self.head = self.push_pr('lamp.txt')
        self.assertEqual(self.merge(), 0, self.out)
        now = self.on_github()
        with open(f'{self.home}/remote-asked') as f:
            there = [line for line in f.read().splitlines() if 'test:integration' in line]
        self.assertEqual(there, [f'--if-free {now} -- npm run test:integration -- alpha'])
        self.assertEqual([what for sha, what in self.ran() if 'test:integration' in what], ['run test:integration -- beta'])
        with open(f'{self.home}/.local/share/kf-run/merge/test-integration.log') as f:
            self.assertIn('npm run test:integration passed: both halves', f.read())

    def test_tested_files_that_changed_meanwhile(self):
        for change in ('echo y >> app.txt', 'echo y > new.txt', 'git commit -q --allow-empty -m other'):
            with self.subTest(change):
                self.during(change)
                self.refused(1, 'no longer holds just the tested commit', tested=True)

    def test_what_is_not_ready_is_not_even_tested(self):
        for change, code, why in (({'isDraft': True}, 1, 'draft'), ({'state': 'MERGED'}, 1, 'merged, not open'),
                                  ({'baseRefName': 'spec-9'}, 1, 'for spec-9')):
            with self.subTest(why):
                was = self.say['pr']
                self.say['pr'] = {**was, **change}
                self.refused(code, why)
                self.say['pr'] = was

    def test_a_change_to_playing_needs_its_quick_check_first(self):
        self.say['files'] = ['src/play/walk.ts']
        self.refused(1, 'needs a quick check first', 'src/play/walk.ts')

    def test_a_clash_with_main(self):
        self.push_pr('app.txt', 'mine\n')
        self.git('switch', '-q', 'main')
        self.commit('app.txt', 'theirs\n')
        self.git('push', '-q', 'origin', 'main')
        self.refused(1, 'does not merge with main', 'app.txt')

    def test_only_for_a_private_repo_and_never_when_github_does_not_answer(self):
        self.say['private'] = False
        self.refused(2, 'public', 'prwatch.py 12')
        open(f'{self.home}/gh-down', 'w').close()
        self.refused(2, 'cannot tell')

    def test_a_killed_merges_folders_are_not_in_the_way(self):
        left = f'{self.home}/code/KF-merge/test-a4'
        self.git('worktree', 'add', '-q', '--detach', left, self.main)
        open(f'{left}/red-test-a4', 'w').close()
        self.assertEqual(self.merge(), 0, self.out)

    def test_no_number_no_merge(self):
        self.assertEqual((self.merge('fix-9'), self.ran()), (2, []))


if __name__ == '__main__':
    unittest.main()

"""Tests for the guard's part that keeps full test runs off the laptops while the repo is public (testguard.py, #878), through
guard.py: real checkouts, a made-up gh, nothing run.

    python3 -I -m unittest discover -s tools/brain -p 'test_testguard.py'
"""
import json
import os
import re
import time
import unittest
import unittest.mock

import board_feeds
import testguard
from test_mainguard import OURS, MainGuardCase


class TestGuardCase(MainGuardCase):
    def setUp(self):
        super().setUp()
        self.write(f'{self.fix}/package.json', '{"name": "codename-kaiju"}')
        self.write(f'{self.fix}/ui/package.json', '{"name": "codename-kaiju-ui"}')
        self.write(f'{self.home}/cat/package.json', '{"name": "the-fetching-cat"}')
        os.makedirs(f'{self.fix}/tools/brain')
        self.github(private=False)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)

    def refuses(self, *commands, cwd=None):
        for command in commands:
            with self.subTest(command):
                self.assertIn('draft pull request', self.judge(command, cwd) or '')

    def asked(self):
        """How often GitHub was asked."""
        try:
            with open(f'{self.home}/asked') as f:
                return len(f.readlines())
        except FileNotFoundError:
            return 0


class FullRunTest(TestGuardCase):
    def test_the_three_full_runs_are_refused_and_the_way_is_named(self):
        self.refuses('npm run check', 'npm run check:brain', 'npm run test:integration')
        said = self.judge('npm run check')
        for words in ("-p 'test_<name>.py'", 'npm run test:integration -- <suite>', 'gh pr create --draft --base main', 'Live tests'):
            self.assertIn(words, said)

    def test_through_the_usual_ways(self):
        self.refuses('kf-suite-lock "npm run check"', 'kf-suite-lock npm run check:brain', "kf-suite-lock 'npm run test:integration' 2>&1 | tail -5",
                     'KF_REMOTE=0 kf-suite-lock "npm run check > /x/check.log 2>&1"', "bash -c 'npm run check'", 'sh -lc "npm run check:brain"',
                     f'npm --prefix {self.fix} run check', f'npm run check --prefix={self.fix}', 'npm run -s check', 'npm -s run check:brain',
                     'npm run --silent test:integration', 'npm run-script check', 'node --run check', 'node --run=check:brain', 'pnpm check',
                     'yarn run check', "npx -c 'npm run check'", 'npm exec -- npm run check', 'timeout 3600 npm run check', 'nohup npm run check &',
                     'time npm run check', 'CI=1 npm run check | tee /x/log', 'npm ci && npm run check && npm run test:a4', 'git push; npm run check',
                     'npm ci --silent && (cd ui && npm ci --silent) && npm run check', f'cd {self.fix} && npm run check',
                     'if npm run check; then echo ok; fi', 'x=$(npm run check 2>&1)', 't=check; npm run $t', 'npm run check -- x',
                     'bash <<EOF\nnpm run check\nEOF', "bash <<< 'npm run check'", "eval 'npm run check'",
                     f'git worktree add {self.home}/new && cd {self.home}/new && npm run check')

    def test_on_the_test_machine(self):
        self.refuses('kf-remote-test origin/main -- npm run check', "kf-remote-test HEAD -- 'npm run test:integration'",
                     'kf-remote-test --if-free HEAD -- npm run check:brain', "ssh vm 'cd slots/kf-remote && npm run check'",
                     'kf-long-test --probe /x HEAD -- npm run check', "kf-long-test --probe /x HEAD -- 'node x.mjs & kill $!; npm run check'",
                     "kf-long-test --probe /x HEAD -- bash -c 'pkill x; npm run check:brain'")
        self.allows('kf-remote-test HEAD -- npm run test:integration -- ui-setup', 'kf-remote-test --state',
                    'kf-remote-test HEAD -- npm run test:a4')

    def test_the_scripts_behind_them(self):
        self.refuses('bash tools/brain/check.sh', './tools/brain/check.sh', 'kf-suite-lock "bash tools/brain/check.sh"', 'bash -x tools/brain/check.sh',
                     'cd tools/brain && ./check.sh', f'sh {self.fix}/tools/brain/check.sh 2>&1', 'source tools/brain/check.sh',
                     'bash -euo pipefail tools/brain/check.sh', 'env -C tools/brain bash check.sh', 'env --chdir=tools/brain ./check.sh',
                     '"$(git rev-parse --show-toplevel)"/tools/brain/check.sh', 'bash tests/integration/run-ci.sh',
                     'npm run build >/dev/null 2>&1 && bash tests/integration/run-ci.sh | tail', 'sudo tests/integration/run-ci.sh ""')
        self.allows('bash tests/integration/run-ci.sh parity-play-time-check', 'bash tests/a4/run-ci.sh', 'bash release/check.sh',
                    'bash -n tools/brain/check.sh', 'cat tools/brain/check.sh', 'shellcheck tools/brain/check.sh', 'bash other/check.sh')

    def test_all_the_brain_tools_tests_at_once(self):
        self.refuses('python3 -I -m unittest discover -s tools/brain', "python3 -I -m unittest discover -s tools/brain -p 'test_*.py'",
                     'python3 -m unittest discover tools/brain', "python3 -m unittest discover tools/brain 'test*.py'",
                     "python3 -Im unittest discover --start-directory=tools/brain --pattern='*.py' -v", 'cd tools/brain && python3 -I -m unittest',
                     'cd tools/brain && python3 -m unittest discover -q', 'python3 -m unittest tools/brain/test_*.py',
                     'kf-suite-lock "python3 -I -m unittest discover -s tools/brain"', 'python3 -m pytest tools/brain', 'pytest -q tools/brain/',
                     f'python3.12 -m unittest discover -s {self.fix}/tools/brain/', 'python3 -W ignore -m unittest discover -s tools/brain',
                     'python3 -X dev -I -m unittest discover -s tools/brain')
        self.allows("python3 -I -m unittest discover -s tools/brain -p 'test_guard.py'", "python3 -I -m unittest discover -s tools/brain -p 'test_kf_*.py'",
                    'python3 -I -m unittest discover -s tools/brain -ptest_guard.py -k test_x', 'python3 -I -m unittest discover -s tools/brain -k test_one_name',
                    'cd tools/brain && python3 -m unittest -q test_apppush test_appguard', "python3 -I -m unittest discover -s release -p 'test_*.py'",
                    'python3 -m unittest tools/brain/test_guard.py', 'python3 -m unittest discover -s installer', 'pytest tools/brain/test_guard.py',
                    'python3 -I tools/brain/test_guard.py', 'python3 -m py_compile tools/brain/*.py')

    def test_a_suite_list_only_known_when_it_runs_names_none(self):
        self.refuses('npm run test:integration -- $(ls tests/integration)', 'npm run test:integration -- ""', 'npm run test:integration --')


class AllowedTest(TestGuardCase):
    def test_quick_tests_lint_and_type_checks(self):
        self.allows('npm run test:integration -- ui-setup', 'kf-suite-lock "npm run test:integration -- ui-setup ui-try"', 'npm run test:integration ui-setup',
                    'for s in ui-setup ui-try; do npm run test:integration -- $s; done', 'npm run test:a4', 'kf-suite-lock "npm run test:a4"',
                    'npm run test:unit', 'npm run build', 'npm run build:ui', 'npm run typecheck:tests', 'npm run check:upstream', 'npm run check:release',
                    'npm --prefix ui run check:colours', 'npm run', 'npm run check --help', 'npm ci && npm --prefix ui ci', 'npx tsc --noEmit -p .',
                    'node --import tsx --test tests/unit/search-flow.test.ts', 'ruff check tools/brain', 'pipx run ruff==0.6.9 check tools/brain',
                    'kf-long-test long-film HEAD', 'kf-long-test --probe /x HEAD -- node --import tsx probe.ts')
        self.assertEqual(self.asked(), 0)  # GitHub is asked only when a full run comes

    def test_every_live_step(self):
        """A full check is a live check of 26 titles, and no test run."""
        self.allows('python3 -I tools/brain/brainrun.py check --full', 'python3 -I tools/brain/brainrun.py check --quick', 'kf-suite-lock "python3 -I tools/brain/brainrun.py check --full"', 'python3 -I tools/brain/brainrun.py preflight',
                    'python3 -I tools/brain/batchcheck.py run', 'python3 -I tools/brain/fullcheck.py', 'python3 -I tools/brain/quickcheck.py 12',
                    'python3 -I tools/brain/drill.py "Pan\'s Labyrinth"', 'python3 -I tools/brain/diagnosis.py check', 'python3 -I tools/brain/testbed.py apply',
                    'python3 -I tools/brain/indexer_standin.py', 'nohup python3 -I tools/brain/brainrun.py check --full > /x/check.log 2>&1 &',
                    "bash -c 'python3 -I tools/brain/brainrun.py check --full'")

    def test_what_the_boards_fixing_agent_is_told_to_run(self):
        commands = re.findall(r'`([^`]+)`', board_feeds.BRIEF)
        self.assertTrue(any('unittest' in c for c in commands), commands)
        self.allows(*[c for c in commands if not c.startswith(('DONE', 'BLOCKED'))])

    def test_our_own_tools(self):
        self.allows('kf-merge 12', 'tools/brain/kf-merge trample go', 'python3 -I tools/brain/cleancopy.py --test', 'kf-wait-agent --check',
                    'kf-suite-lock --slot-names')

    def test_text_that_only_mentions_a_full_run(self):
        self.allows('git commit -m "no more npm run check here; bash tools/brain/check.sh"', "grep -rn 'npm run check' docs", 'echo npm run check',
                    'rg "npm run test:integration" tools/brain/check.sh', "cat > notes.md <<'EOF'\nnpm run check\nEOF",
                    "gh pr create --draft --base main --body \"$(cat <<'EOF'\nnpm run check && npm run check:brain\nEOF\n)\"",
                    "git commit -F - <<'EOF'\nnpm run check\nEOF", 'ls # npm run check', "kf-ask \"shall I run 'npm run check'?\"",
                    "herdr agent prompt w1:p2 'never run npm run check'", "tail -f /x/log | grep 'npm run check'", 'man npm run check',
                    "python3 - <<'EOF'\nprint('npm run check')\nEOF")

    def test_another_projects_npm_run_check(self):
        self.allows('npm run check', cwd=f'{self.home}/cat')
        self.allows(f'cd {self.home}/cat && npm run check', f'npm --prefix {self.home}/cat run check', f'kf-suite-lock "cd {self.home}/cat && npm run check"',
                    f"bash -c 'cd {self.home}/cat; npm run check'")
        self.refuses(f'npm --prefix {self.fix} run check', cwd=f'{self.home}/cat')


class PrivateRepoTest(TestGuardCase):
    def forget(self, ago):
        """The remembered answer made `ago` seconds old."""
        path = os.path.expanduser(testguard.REMEMBERED)
        with open(path) as f:
            kept = json.load(f)
        self.write(path, json.dumps({**kept, 'asked': time.time() - ago}))

    def silent(self):
        self.write(f'{self.home}/github.json', '{}')

    def test_while_the_repo_is_private_full_runs_pass(self):
        self.github(private=True)
        self.allows('npm run check', 'kf-suite-lock "npm run test:integration"', 'bash tools/brain/check.sh')

    def test_a_full_run_passes_when_nobody_can_tell(self):
        self.silent()
        self.allows('npm run check')
        self.github(private=False)  # and "cannot tell" is not remembered
        self.refuses('npm run check')

    # #943: the answer was kept for 3 hours, so for hours after the repo went public or private the guard went by the old one.
    def test_github_is_asked_again_after_ten_minutes(self):
        self.refuses('npm run check', 'npm run check:brain', 'npm run test:integration')
        self.assertEqual(self.asked(), 1)
        self.github(private=True)
        self.forget(9 * 60)
        self.refuses('npm run check')
        self.assertEqual(self.asked(), 1)
        self.forget(11 * 60)
        self.allows('npm run check')
        self.assertEqual(self.asked(), 2)

    def test_the_refusal_says_how_old_its_answer_is(self):
        said = self.judge('npm run check')
        self.assertIn('GitHub said just now that the repo is public; it is asked again after 10 minutes. If it has just gone private, '
                      f'delete {testguard.REMEMBERED} and run it again.', said)
        for ago, words in ((60, '1 minute ago'), (7 * 60 + 30, '7 minutes ago')):
            with self.subTest(words):
                self.forget(ago)
                self.assertIn(f'GitHub said {words} that the repo is public;', self.judge('npm run check'))
        self.silent()
        self.forget(5 * 3600 + 60)  # GitHub does not answer: the older answer still counts
        self.assertIn('GitHub said 5 hours ago that the repo is public;', self.judge('npm run check'))

    def test_an_older_answer_counts_for_a_day_while_github_is_silent(self):
        self.refuses('npm run check')
        self.silent()
        self.forget(20 * 3600)
        self.refuses('npm run check')
        self.forget(30 * 3600)
        self.allows('npm run check')

    def test_a_remembered_answer_that_cannot_be_read_or_is_another_repos_is_asked_anew(self):
        path = os.path.expanduser(testguard.REMEMBERED)
        for text in ('', '[]', '{"private": true}', json.dumps({'repo': 'owner/other', 'private': True, 'asked': time.time()}),
                     json.dumps({'repo': 'owner/den', 'private': True, 'asked': time.time() + 9e6})):
            with self.subTest(text):
                self.write(path, text)
                self.refuses('npm run check')

    # #941: test_kf_wait_agent runs kf-wait-agent from the real checkout, whose address the test machine's slots lack (they
    # are made with `git init`): its test names the repo itself, and GitHub (its stand-in) is asked about that one.
    def test_a_test_names_the_repo_when_the_checkout_has_no_github_address(self):
        self.github(private=True)
        self.git('remote', 'set-url', 'origin', f'{self.home}/elsewhere.git', cwd=self.ours)
        self.assertIsNone(testguard.private(now=True))
        with unittest.mock.patch.dict(os.environ, KF_TEST_REPO=f'https://github.com/{OURS}.git'):
            self.assertIs(testguard.private(now=True), True)
            self.assertEqual(self.asked(), 1)
            self.write(f'{self.home}/github.json', json.dumps({'owner/other': {'full_name': 'Owner/Other', 'private': False}}))
            with unittest.mock.patch.dict(os.environ, KF_TEST_REPO='https://github.com/Owner/Other'):
                self.assertIs(testguard.private(now=True), False)


if __name__ == '__main__':
    unittest.main()

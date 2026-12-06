"""altmountwatch.py (#640) with a fake GitHub: one `chore` issue per new AltMount version, and nothing else changed."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import altmountwatch  # noqa: E402
import board_asks  # noqa: E402

ENV = {'GITHUB_REPOSITORY': 'ReyesPascal/KaijuFlow', 'GITHUB_REPOSITORY_OWNER': 'ReyesPascal'}
COMPOSE = 'services:\n  altmount:\n    image: ghcr.io/kipsilabs/altmount:v0.4.0@sha256:' + 'a' * 64 + '\n'


def release(tag, draft=False, prerelease=False):
    return {'tag_name': tag, 'draft': draft, 'prerelease': prerelease}


# AltMount's real list on 2026-12-06, newest first: v0.2.1 came out after v0.3.2, and `dev` is a pre-release
REAL = [release('v0.4.0'), release('v0.2.1'), release('v0.3.2'), release('v0.3.1'), release('v0.3.0'),
        release('dev', prerelease=True), release('v0.2.0'), release('v0.1.0')]


class FakeGitHub:
    """`gh` as the watcher uses it; a command it does not know fails the test (a pull request or a merge is one)."""

    def __init__(self, releases, fail=None):
        self.releases, self.fail, self.issues = releases, fail, []

    def __call__(self, argv):
        kind = ' '.join(argv[:3])
        if self.fail and kind.startswith(self.fail):
            return subprocess.CompletedProcess(argv, 1, '', 'HTTP 502')
        if argv[:2] == ['gh', 'api']:
            assert '--paginate' in argv and '--slurp' in argv, argv
            assert argv[-1] == 'repos/kipsilabs/altmount/releases', argv
            return subprocess.CompletedProcess(argv, 0, json.dumps([self.releases[:2], self.releases[2:]]), '')
        option = {argv[i]: argv[i + 1] for i in range(3, len(argv) - 1, 2)}
        assert option['--repo'] == 'ReyesPascal/KaijuFlow' and option['--label'] == 'chore', argv
        if kind == 'gh issue list':
            assert option['--state'] == 'all', argv
            return subprocess.CompletedProcess(argv, 0, json.dumps([{'body': i['body']} for i in self.issues]), '')
        if kind == 'gh issue create':
            self.issues.append({'title': option['--title'], 'body': option['--body']})
            return subprocess.CompletedProcess(argv, 0, 'https://github.com/ReyesPascal/KaijuFlow/issues/700\n', '')
        raise AssertionError(f'a command the fake GitHub does not know: {argv}')


class AltMountWatch(unittest.TestCase):
    def watch(self, github, compose=COMPOSE):
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, 'docker-compose.yml'), 'w') as f:
                f.write(compose)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                code = altmountwatch.main(ENV, root, github)
        return code, out.getvalue()

    def test_nothing_newer_tells_nothing(self):
        github = FakeGitHub(REAL)
        self.assertEqual(self.watch(github)[0], 0)
        self.assertEqual(github.issues, [])

    def test_a_new_version_is_told_once_on_the_board_and_by_github(self):
        github = FakeGitHub([release('v0.5.0')] + REAL)
        self.assertEqual(self.watch(github)[0], 0)
        self.assertEqual(self.watch(github)[0], 0)  # the next day
        self.assertEqual([i['title'] for i in github.issues], ['AltMount v0.5.0 is out (KaijuFlow uses v0.4.0)'])
        body = github.issues[0]['body']
        self.assertIn('@ReyesPascal', body)
        self.assertIn('https://github.com/kipsilabs/altmount/releases/tag/v0.5.0', body)
        chore = board_asks.read_chores({'chores': {'nodes': [dict(github.issues[0], number=700, url='u')]}})[0]
        self.assertIn('test KaijuFlow with AltMount v0.5.0', chore['say'])

    def test_a_version_after_one_already_told_is_told_too(self):
        github = FakeGitHub([release('v0.5.0')] + REAL)
        self.watch(github)
        github.releases = [release('v0.5.1')] + github.releases
        self.watch(github)
        self.assertEqual(len(github.issues), 2)
        self.assertIn('v0.5.1', github.issues[1]['title'])

    def test_the_highest_number_is_told_not_the_last_published(self):
        github = FakeGitHub([release('v0.4.1'), release('v0.10.0'), release('v0.9.0')] + REAL)
        self.watch(github)
        self.assertEqual([i['title'] for i in github.issues], ['AltMount v0.10.0 is out (KaijuFlow uses v0.4.0)'])

    def test_drafts_pre_releases_and_other_tags_are_not_versions(self):
        github = FakeGitHub([release('v0.5.0', draft=True), release('v0.6.0', prerelease=True), release('v0.7.0-rc1'),
                             release('v0.8.0\n@someone')] + REAL)
        self.assertEqual(self.watch(github)[0], 0)
        self.assertEqual(github.issues, [])

    def test_what_cannot_be_read_fails_the_run_and_tells_nothing(self):
        for what, github, compose in (('releases', FakeGitHub(REAL, fail='gh api'), COMPOSE),
                                      ('no version', FakeGitHub([release('dev', prerelease=True)]), COMPOSE),
                                      ('told', FakeGitHub([release('v0.5.0')], fail='gh issue list'), COMPOSE),
                                      ('issue', FakeGitHub([release('v0.5.0')], fail='gh issue create'), COMPOSE),
                                      ('pin', FakeGitHub([release('v0.5.0')]), 'services: {}\n')):
            with self.subTest(what):
                code, out = self.watch(github, compose)
                self.assertEqual(code, 1, out)
                self.assertIn('::error::', out)
                self.assertEqual(github.issues, [])

    def test_the_workflow_runs_it_daily_and_may_only_write_issues(self):
        with open(os.path.join(altmountwatch.ROOT, '.github', 'workflows', 'altmount-watch.yml')) as f:
            workflow = f.read()
        self.assertIn('run: python3 tools/brain/altmountwatch.py\n', workflow)
        self.assertRegex(workflow, r"- cron: '\d+ \d+ \* \* \*'")
        self.assertEqual(re.findall(r'^ +([\w-]+): write', workflow, re.M), ['issues'])

    def test_the_repos_own_compose_file_names_its_altmount(self):
        self.assertRegex(altmountwatch.pinned(altmountwatch.ROOT), r'^v\d+\.\d+\.\d+$')


if __name__ == '__main__':
    unittest.main()

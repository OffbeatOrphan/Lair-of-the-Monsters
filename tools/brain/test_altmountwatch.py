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

ENV = {'GITHUB_REPOSITORY': 'OffbeatOrphan/Lair-of-the-Monsters', 'GITHUB_REPOSITORY_OWNER': 'OffbeatOrphan'}
COMPOSE = 'services:\n  altmount:\n    image: ghcr.io/kipsilabs/altmount:v0.4.0@sha256:' + 'a' * 64 + '\n'


def release(tag, draft=False, prerelease=False):
    return {'tag_name': tag, 'draft': draft, 'prerelease': prerelease}


# AltMount's real list on 2026-12-06, newest first, with one of its seven alphas (not marked as pre-releases): v0.2.1
# came out after v0.3.2, and `dev` is a pre-release
REAL = [release('v0.4.0'), release('v0.2.1'), release('v0.3.2'), release('v0.3.1'), release('v0.3.0'),
        release('dev', prerelease=True), release('v0.2.0'), release('v0.1.0'), release('v0.0.1-alpha7')]


class FakeGitHub:
    """`gh` as the watcher uses it; a command it does not know fails the test (a pull request or a merge is one).

    Seen on 2026-12-06 (gh 2.106.0): `gh issue list --label` asks GitHub's search, which can lag, so it is not known here;
    the REST list with `creator=github-actions%5Bbot%5D` gives only the workflow account's issues, whatever their label.
    `strangers`: issues of other accounts, which that list leaves out."""

    def __init__(self, releases, fail=None):
        self.releases, self.fail, self.issues, self.strangers = releases, fail, [], []

    def __call__(self, argv):
        kind = ' '.join(argv[:3]) if argv[1] == 'issue' else 'gh api ' + argv[-1].split('?')[0]
        if kind == self.fail:
            return subprocess.CompletedProcess(argv, 1, '', 'HTTP 502')
        if argv[1] == 'api':
            assert argv[2:4] == ['--paginate', '--slurp'] and len(argv) == 5, argv
            if argv[4] == 'repos/kipsilabs/altmount/releases?per_page=100':
                rows = self.releases
            else:
                path, query = argv[4].split('?')
                assert path == 'repos/OffbeatOrphan/Lair-of-the-Monsters/issues', argv
                assert 'state=all' in query.split('&'), argv
                rows = [{'body': None}] + self.issues
                if 'creator=github-actions%5Bbot%5D' not in query.split('&'):
                    rows += self.strangers
            return subprocess.CompletedProcess(argv, 0, json.dumps([rows[:2], rows[2:]]), '')
        if kind == 'gh issue create':
            option = {argv[i]: argv[i + 1] for i in range(3, len(argv) - 1, 2)}
            assert option['--repo'] == 'OffbeatOrphan/Lair-of-the-Monsters' and option['--label'] == 'chore', argv
            self.issues.append({'title': option['--title'], 'body': option['--body']})
            return subprocess.CompletedProcess(argv, 0, 'https://github.com/OffbeatOrphan/Lair-of-the-Monsters/issues/700\n', '')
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
        self.assertEqual([i['title'] for i in github.issues], ['AltMount v0.5.0 is out (Codename: Kaiju uses v0.4.0)'])
        body = github.issues[0]['body']
        self.assertIn('@OffbeatOrphan', body)
        self.assertIn('https://github.com/kipsilabs/altmount/releases/tag/v0.5.0', body)
        chore = board_asks.read_chores({'chores': {'nodes': [dict(github.issues[0], number=700, url='u')]}})[0]
        self.assertIn('test Codename: Kaiju with AltMount v0.5.0', chore['say'])

    def test_a_version_after_one_already_told_is_told_too(self):
        github = FakeGitHub([release('v0.5.0')] + REAL)
        self.watch(github)
        github.releases = [release('v0.5.1')] + github.releases
        self.watch(github)
        self.assertEqual(len(github.issues), 2)
        self.assertIn('v0.5.1', github.issues[1]['title'])

    def test_a_fix_for_our_line_is_told_after_a_higher_version_was(self):
        github = FakeGitHub([release('v0.5.0')] + REAL)
        self.watch(github)
        github.releases = [release('v0.4.1')] + github.releases
        self.watch(github)
        self.watch(github)
        self.assertEqual([i['title'].split(' is')[0] for i in github.issues], ['AltMount v0.5.0', 'AltMount v0.4.1'])

    def test_versions_go_by_number_and_with_or_without_the_v(self):
        github = FakeGitHub([release('0.10.0'), release('v0.5'), release('v0.3.9')] + REAL)
        self.watch(github)
        self.assertEqual([i['title'].split(' is')[0] for i in github.issues], ['AltMount v0.5', 'AltMount 0.10.0'])

    def test_a_strangers_issue_does_not_silence_a_version(self):
        github = FakeGitHub([release('v0.5.0')] + REAL)
        github.strangers = [{'body': '<!-- altmount-version: v0.5.0 -->'}]
        self.watch(github)
        self.assertEqual(len(github.issues), 1)

    def test_drafts_pre_releases_and_other_tags_are_not_versions(self):
        github = FakeGitHub([release('v0.5.0', draft=True), release('v0.6.0', prerelease=True), release('v0.7.0-rc1'),
                             release('v0.8.0\n@someone')] + REAL)
        self.assertEqual(self.watch(github)[0], 0)
        self.assertEqual(github.issues, [])

    def test_what_cannot_be_read_fails_the_run_and_tells_nothing(self):
        for what, github, compose in (('releases', FakeGitHub(REAL, fail='gh api repos/kipsilabs/altmount/releases'), COMPOSE),
                                      ('no version', FakeGitHub([release('dev', prerelease=True)]), COMPOSE),
                                      ('told', FakeGitHub([release('v0.5.0')], fail='gh api repos/OffbeatOrphan/Lair-of-the-Monsters/issues'), COMPOSE),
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

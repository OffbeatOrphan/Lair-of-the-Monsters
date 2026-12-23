"""Tests for needscheck.py (#666), through prwatch.py, which uses it: a change to playing, Health checks or search is not
ready until a passed quick check held its newest commit. GitHub is faked; the repository is a real throwaway one, and the
check folders are written as brainrun.py writes them (meta.json and raw.json, formats.md "Check folder")."""
import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import batchgo
import brainrun
import checkkinds
import prwatch

PASSED = [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'COMPLETED', 'conclusion': 'SUCCESS'}]
RUNNING = [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'IN_PROGRESS', 'conclusion': ''}]
FAILED = [{'__typename': 'CheckRun', 'name': 'Small tests', 'status': 'COMPLETED', 'conclusion': 'FAILURE'}]
NEEDS = 'needs a quick check first'
REFUSED = 'refused'  # checks the agents' key may not read (#810): `gh pr view` asking for them fails as it did for PR #715
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fixtures', '2026-12-09-checks-refused', 'pr-715-view.err')) as f:
    REFUSAL = f.read().strip()


class Hub:
    """GitHub as gh 2.106 answered on 2026-12-06 (PR #586): `prs` is {number: {sha, files, ...}}. A file is a path, or
    (old path, new path) for a rename."""

    def __init__(self):
        self.prs, self.files_error, self.after_files, self.private = {}, None, None, False

    def pr(self, n, sha, *files, checks=PASSED, **more):
        self.prs[n] = {'headRefOid': sha, 'files': files, 'statusCheckRollup': checks, 'baseRefName': 'main', 'isDraft': False,
                       'headRefName': f'b{n}', 'mergeable': 'MERGEABLE', 'state': 'OPEN', 'title': f'Change {n}',
                       'author': {'is_bot': False, 'login': 'Owner'}, 'isCrossRepository': False, **more}

    def __call__(self, args):
        if args[0] == 'repo':
            return json.dumps({f: {'isPrivate': self.private, 'owner': {'id': 'U_1', 'login': 'Owner'}}[f] for f in args[-1].split(',')})
        if args[0] == 'api' and '/contents/.github/required-checks.txt' in args[1]:  # the checks a PR to main must pass (#939)
            return 'Small tests\n'
        if args[0] == 'api':
            self.assert_whole_list(args)
            if self.files_error:
                raise self.files_error
            n = int(args[-1].split('/pulls/')[1].split('/')[0])
            got = [{'filename': f, 'status': 'modified'} if isinstance(f, str)
                   else {'filename': f[1], 'previous_filename': f[0], 'status': 'renamed'} for f in self.prs[n]['files']]
            if self.after_files:
                self.after_files()
            return json.dumps([got[i:i + 100] for i in range(0, len(got), 100)] or [[]])
        fields = args[args.index('--json') + 1].split(',')
        if args[:2] == ['pr', 'list']:
            limit = int(args[args.index('--limit') + 1]) if '--limit' in args else 30  # gh's own
            return json.dumps([{f: p.get(f, n) for f in fields} for n, p in sorted(self.prs.items(), reverse=True)][:limit])
        p = self.prs[int(args[2])]
        if 'statusCheckRollup' in fields and p['statusCheckRollup'] == REFUSED:
            raise prwatch.GhError(REFUSAL)
        return json.dumps({f: p.get(f, len(p['files'])) if f == 'changedFiles' else p[f] for f in fields})

    def assert_whole_list(self, args):
        assert '--paginate' in args and '--slurp' in args, args  # without them gh gives the first page only


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.runs = os.path.join(tmp.name, 'repo'), os.path.join(tmp.name, 'runs')
        os.makedirs(self.repo)
        os.makedirs(self.runs)
        self.git('init', '-q', '-b', 'main')
        self.main = self.commit('src/server.ts', 'one')
        self.hub = Hub()

    def git(self, *args):
        return subprocess.run(['git', '-C', self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, path, text):
        """A commit on the branch checked out that writes `path`; its full sha."""
        full = os.path.join(self.repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w') as f:
            f.write(text)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', path)
        return self.git('rev-parse', 'HEAD')

    def branch(self, name, path, text='changed', base='main'):
        """A new branch from `base` with one commit that writes `path`; its full sha."""
        self.git('switch', '-q', '-c', name, base)
        return self.commit(path, text)

    def check(self, head, /, stamp='2026-12-06T194733Z', outcomes=('played',) * 5, **meta):
        """A check's folder; by default a quick check that passed on the code of `head`."""
        kind = meta.get('kind', checkkinds.QUICK)
        folder = os.path.join(self.runs, f"{stamp}-{kind.replace(' ', '-')}")
        os.makedirs(folder)
        meta = {'kind': kind, 'status': 'ok', 'verdict': 'pass', 'commit': head, 'head': head, 'dirty': False, 'stopped': None, **meta}
        for name, data in (('meta.json', meta), ('raw.json', {'status': meta['status'], 'visits': [], 'outcomes': [{'outcome': o} for o in outcomes]})):
            with open(os.path.join(folder, name), 'w') as f:
                json.dump(data, f)
        return folder

    def watch(self, *argv):
        """prwatch.py's exit code and its last line."""
        out, t = io.StringIO(), [0.0]

        def sleep(s):
            t[0] += s
        with contextlib.redirect_stdout(out):
            code = prwatch.main([str(a) for a in argv], run_gh=self.hub, sleep=sleep, clock=lambda: t[0],
                                run_git=lambda args: 'elsewhere', runs_root=self.runs, repo=self.repo)
        self.out = out.getvalue()
        return code, self.out.splitlines()[-1]

    def assert_waits(self, n, msg=None):
        for argv in ((n,), (n, '--now')):
            code, line = self.watch(*argv)
            self.assertEqual(code, 5, (msg, line))
            self.assertIn(NEEDS, line, msg)
            self.assertNotIn('GREEN', self.out, msg)

    def assert_green(self, n, msg=None):
        self.assertEqual(self.watch(n), (0, f"PR #{n} GREEN at {self.hub.prs[n]['headRefOid'][:7]}"), msg)


class WaitsTest(Case):
    def test_a_change_to_playing_that_no_check_held_is_never_green(self):
        sha = self.branch('b1', 'src/play/walk.ts')
        self.hub.pr(1, sha, 'src/play/walk.ts', 'docs/a.md')
        self.assert_waits(1)
        self.assertEqual(self.watch(1)[1], f'PR #1 {NEEDS} at {sha[:7]}: its tests passed, but no passed quick check held '
                                           'this commit (it changes src/play/walk.ts)')


class BroughtUpToDateTest(Case):
    """(#1180) Main's lock wants a branch up to date, so a checked change gets main merged in before it goes in."""

    def setUp(self):
        super().setUp()
        self.old = self.branch('b1', 'src/play/1.ts')
        self.check(self.old)
        self.hub_repo, self.repo = self.repo, os.path.join(os.path.dirname(self.repo), 'lead')
        subprocess.run(['git', 'clone', '-q', self.hub_repo, self.repo], check=True)  # the watcher's checkout: it has none of what follows

    def update(self, path, text='main', by_hand=None, other='main'):
        """Main (or `other`) gets a commit that writes `path`, and is merged into the PR's branch on GitHub's side; the new head."""
        mine, self.repo = self.repo, self.hub_repo
        self.git('switch', '-q', *(['main'] if other == 'main' else ['-c', other, 'main']))
        self.commit(path, text)
        self.git('switch', '-q', 'b1')
        self.git('merge', '-q', '--no-ff', '--no-commit', other)
        if by_hand:
            with open(os.path.join(self.repo, by_hand), 'w') as f:
                f.write('by hand')
            self.git('add', '-A')
        self.git('commit', '-q', '-m', 'Merge')
        sha = self.git('rev-parse', 'HEAD')
        self.repo = mine
        self.hub.pr(1, sha, 'src/play/1.ts')
        return sha

    def test_main_brought_in_keeps_a_checked_change_cleared_time_after_time(self):
        for n in (1, 2):
            self.update(f'docs/{n}.md')
            self.assert_green(1)

    def test_a_file_that_counts_from_main_is_checked_again(self):
        self.update('src/server.ts', 'newer')
        self.assert_waits(1)
        self.update('docs/a.md')  # nor does a later harmless one hide it
        self.assert_waits(1)

    def test_a_merge_changed_by_hand_is_checked_again(self):
        for path in ('src/play/1.ts', 'docs/b.md'):
            with self.subTest(path=path):
                self.update(f'docs/{path[:3]}.md', by_hand=path)
                self.assert_waits(1)

    def test_another_branch_brought_in_is_checked_again(self):
        self.update('docs/a.md', other='not-main')
        self.assert_waits(1)

    def test_a_change_never_checked_still_waits(self):
        for f in os.listdir(self.runs):
            os.rename(os.path.join(self.runs, f), os.path.join(self.repo, '..', f))
        self.update('docs/a.md')
        self.assert_waits(1)

    def test_a_fix_whose_title_failed_is_not_let_in_by_bringing_main_in(self):
        folder = self.check(self.old, stamp='2026-12-06T210000Z', kind=checkkinds.DRILL, verdict='fail', titles=[['movie', 'tt1', 'x', 'x', None]])
        with open(os.path.join(folder, 'batch.json'), 'w') as f:
            json.dump({'fixes': [{'pr': 1, 'sha': self.old}]}, f)
        sha = self.update('docs/a.md')
        self.assertIn('the title it fixes failed', self.watch(1)[1])
        self.check(sha, stamp='2026-12-06T220000Z')  # a later quick check of the new commit plays no title of the fix
        self.assertIn('the title it fixes failed', self.watch(1)[1])

    def played_with(self, *shas, stamp='2026-12-07T000000Z'):
        """A passed check of a batch's copy that holds the PR's commit and `shas`; the copy."""
        mine, self.repo = self.repo, self.hub_repo
        self.git('switch', '-q', '--detach', self.old)
        for sha in shas:
            self.git('merge', '-q', '--no-ff', '-m', 'copy', sha)
        copy = self.git('rev-parse', 'HEAD')
        self.repo = mine
        self.git('fetch', '-q', 'origin', copy)
        self.check(copy, stamp=stamp)
        return copy

    def other(self, path='src/play/2.ts', text='two'):
        """Another pull request's one commit, on GitHub's side."""
        mine, self.repo = self.repo, self.hub_repo
        sha = self.branch('b2', path, text)
        self.repo = mine
        return sha

    def on_main(self, *steps):
        """Runs git `steps` on GitHub's main, then merges main into the PR's branch there; the PR's new head."""
        mine, self.repo = self.repo, self.hub_repo
        self.git('switch', '-q', 'main')
        for step in steps:
            step() if callable(step) else self.git(*step)
        self.git('switch', '-q', 'b1')
        self.git('merge', '-q', '--no-ff', '-m', 'Merge', 'main')
        sha = self.git('rev-parse', 'HEAD')
        self.repo = mine
        self.hub.pr(1, sha, 'src/play/1.ts')
        return sha

    GOES_IN = ('merge', '-q', '--no-ff', '-m', 'PR 2', 'b2')

    def test_another_change_of_the_same_check_that_went_in_first_costs_no_new_check(self):
        copy = self.played_with(self.other())
        sha = self.on_main(self.GOES_IN)
        self.assert_green(1)
        self.assertIn('changed after this play', self.went_in(sha))
        with self.assertRaisesRegex(batchgo.NotYet, 'is not in main yet'):  # it is the code that was played
            self.went_in(sha, copy=copy)
        self.on_main(lambda: self.commit('docs/a.md', 'a'))
        self.assert_green(1)

    def test_code_that_was_not_in_the_played_copy_always_costs_a_check(self):
        def by_hand():  # a merge on main that git did not make by itself: its commits were played, what it holds was not
            self.git('merge', '-q', '--no-ff', '--no-commit', 'b2')
            self.commit('src/play/2.ts', 'changed in the merge')

        def pushed():  # another push to the other change, after the check
            self.git('switch', '-q', 'b2')
            self.commit('src/play/2.ts', 'three')
            self.git('switch', '-q', 'main')
        for name, steps in (('squashed', [('merge', '-q', '--squash', 'b2'), ('commit', '-q', '-m', 'squashed')]), ('merged by hand', [by_hand]),
                            ('only its record', [('merge', '-q', '-s', 'ours', '--no-ff', '-m', 'ours', 'b2'), lambda: self.commit('src/x.ts', 'x')]),
                            ('pushed to', [pushed, self.GOES_IN]), ('with another', [self.GOES_IN, lambda: self.commit('src/new.ts', 'new')]),
                            ('a name git quotes', [self.GOES_IN, lambda: self.commit('src/\u00e9 \n.ts', 'new')])):
            with self.subTest(name):
                self.setUp()
                self.played_with(self.other())
                self.on_main(*steps)
                self.assert_waits(1)
                self.on_main(lambda: self.commit('docs/a.md', 'a'))  # nor does a later harmless one hide it
                self.assert_waits(1)

    def test_what_two_checks_held_apart_was_not_played_together(self):
        sha = self.other()
        self.git('fetch', '-q', 'origin', sha)
        self.check(sha, stamp='2026-12-07T000000Z')  # the other change alone; the PR's own check is older
        self.on_main(self.GOES_IN)
        self.assert_waits(1)

    def test_a_merge_of_three_or_of_two_histories_is_checked_again(self):
        mine, self.repo = self.repo, self.hub_repo
        self.branch('x', 'docs/x.md')
        self.git('switch', '-q', 'main')
        self.commit('docs/y.md', 'y')
        self.git('switch', '-q', 'b1')
        self.git('merge', '-q', '-m', 'three', 'main', 'x')
        sha, self.repo = self.git('rev-parse', 'HEAD'), mine
        self.hub.pr(1, sha, 'src/play/1.ts')
        self.assert_waits(1)

    def test_histories_that_cross_hide_no_code_that_was_not_played(self):
        """Main took the checked commit in while the branch took main's: the next merge of main then starts from two points at once."""
        for path, look in (('docs/b.md', self.assert_green), ('src/server.ts', self.assert_waits)):
            with self.subTest(path):
                self.setUp()
                self.update('docs/a.md')
                mine, self.repo = self.repo, self.hub_repo
                self.git('switch', '-q', 'main')
                self.git('merge', '-q', '--no-ff', '-m', 'PR 1 as it was', self.old)
                self.repo = mine
                self.on_main(lambda: self.commit(path, 'new'))
                self.assertEqual(len(self.hub_git('merge-base', '--all', 'b1^1', 'b1^2').split()), 2)
                look(1)
                self.on_main(lambda: self.commit('docs/c.md', 'c'))  # nor does a later harmless one hide it
                look(1)

    def hub_git(self, *args):
        mine, self.repo = self.repo, self.hub_repo
        try:
            return self.git(*args)
        finally:
            self.repo = mine

    def test_a_fix_waits_until_its_own_title_was_played(self):
        folder = self.check(self.old, stamp='2026-12-07T000000Z')
        with open(os.path.join(folder, 'batch.json'), 'w') as f:
            json.dump({'fixes': [], 'titles': [{'title': 'tt1:1:2', 'fixes': [{'pr': 1, 'sha': self.old}]}, {'title': 'tt2', 'fixes': [{'pr': 2, 'sha': 'x'}]}]}, f)
        self.hub.pr(1, self.old, 'src/play/1.ts')
        for new in (lambda: None, lambda: self.update('docs/a.md'),
                    lambda: self.check(self.old, stamp='2026-12-07T000001Z', kind=checkkinds.DRILL, status='stopped', verdict=None, titles=[['series', 'tt1:1:2', 'x', 'x', None]]),
                    lambda: self.check(self.old, stamp='2026-12-07T000002Z', kind=checkkinds.DRILL, titles=[['series', 'tt1:1:3', 'x', 'x', None]]),
                    lambda: self.check(self.old, stamp='2026-12-07T000003Z')):
            new()
            code, line = self.watch(1)
            self.assertEqual(code, 5)
            self.assertIn('the title it fixes was not played to its end: tt1:1:2', line)
        self.check(self.old, stamp='2026-12-07T000004Z', kind=checkkinds.DRILL, titles=[['series', 'tt1:1:2', 'x', 'x', None]])
        self.assert_green(1)

    def test_a_check_whose_batch_could_not_be_read_clears_nothing(self):
        for f in os.listdir(self.runs):
            with open(os.path.join(self.runs, f, 'batch.json'), 'w') as out:
                json.dump({'batch': None, 'fixes': [], 'titles': None}, out)
        self.hub.pr(1, self.old, 'src/play/1.ts')
        self.assert_waits(1)

    def went_in(self, head, state='MERGED', copy=None):
        """Whether the fix played at the old commit is proved, with the PR at `head` (batchgo.went_in); `gh` is a stand-in program."""
        bins = os.path.join(os.path.dirname(self.repo), 'bin')
        os.makedirs(bins, exist_ok=True)
        with open(os.path.join(bins, 'gh'), 'w') as f:
            f.write(f"""#!/bin/sh\necho '{json.dumps({'state': state, 'headRefOid': head})}'\n""")
        os.chmod(f.name, 0o755)
        with mock.patch.dict(os.environ, PATH=f"{bins}:{os.environ['PATH']}"):
            return batchgo.went_in([{'pr': 1, 'sha': self.old}], self.repo, copy)

    def test_a_fix_played_before_main_was_merged_into_it_is_still_proved(self):
        sha = self.update('docs/a.md')
        with self.assertRaisesRegex(batchgo.NotYet, 'not merged yet'):
            self.went_in(sha, 'OPEN')
        self.go_in(sha)
        self.assertIsNone(self.went_in(sha))

    def test_a_fix_changed_since_or_with_new_playing_code_from_main_is_not(self):
        for path, by_hand in (('src/play/2.ts', None), ('docs/a.md', 'src/play/1.ts')):
            with self.subTest(path):
                sha = self.update(path, text=path, by_hand=by_hand)
                self.go_in(sha)
                self.assertIn('changed after this play', self.went_in(sha))

    def test_a_commit_that_cannot_be_fetched_is_asked_about_again(self):
        with self.assertRaisesRegex(batchgo.NotYet, 'could not be fetched'):
            self.went_in('c' * 40)

    def go_in(self, sha):
        subprocess.run(['git', '-C', self.hub_repo, 'switch', '-q', 'main'], check=True)
        subprocess.run(['git', '-C', self.hub_repo, '-c', 'user.name=t', '-c', 'user.email=t@t', 'merge', '-q', '--no-ff', '-m', 'in', sha], check=True)


class ClearedTest(Case):
    def test_one_passed_check_clears_every_pr_it_held_and_a_new_commit_waits_again(self):
        one, two, three = (self.branch(f'b{n}', f'src/play/{n}.ts') for n in (1, 2, 3))
        for n, sha in ((1, one), (2, two), (3, three)):
            self.hub.pr(n, sha, f'src/play/{n}.ts')
        self.git('switch', '-q', '-c', 'together', 'main')
        self.git('merge', '-q', '--no-ff', '-m', 'one', 'b1')
        self.git('merge', '-q', '--no-ff', '-m', 'two', 'b2')
        self.check(self.git('rev-parse', 'HEAD'))
        self.assert_green(1)
        self.assert_green(2)
        self.assert_waits(3)
        self.git('switch', '-q', 'b1')
        self.hub.pr(1, self.commit('docs/a.md', 'a word'), 'src/play/1.ts', 'docs/a.md')
        self.assert_waits(1, 'a new commit')
        self.assert_green(2)

    def test_only_a_quick_check_that_passed_and_showed_a_video_clears(self):
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts')
        for i, (msg, meta) in enumerate((
                ('failed', {'verdict': 'fail'}),
                ('stopped', {'status': 'stopped', 'verdict': None}),
                ('limit reached', {'status': 'null', 'verdict': None}),
                ('a status that is not ok', {'status': 'stopped'}),
                ('a Drill-down plays one title', {'kind': checkkinds.DRILL}),
                ('a full check is not a quick check', {'kind': checkkinds.FULL}),
                ('nothing played', {'outcomes': ('nothing to play',) * 5}))):
            self.check(sha, stamp=f'2026-12-06T1947{i:02}Z', **meta)
            self.assert_waits(1, msg)
        self.check(sha, stamp='2026-12-05T000000Z')  # an earlier pass of the same code: a later fail does not undo it
        self.assert_green(1)

    def test_a_check_before_the_change_does_not_clear_it(self):
        self.check(self.main)
        self.hub.pr(1, self.branch('b1', 'src/play/1.ts'), 'src/play/1.ts')
        self.assert_waits(1)

    def test_the_code_played_is_the_checkouts_when_the_image_holds_the_same_code(self):
        # 2026-12-03T004318Z: the image of 289dbe2 was current at a3b8dff, since only docs and tools changed in between
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts')
        later = self.commit('docs/a.md', 'a word')
        self.check(later, commit=sha)
        self.assert_green(1)
        self.hub.pr(1, later, 'src/play/1.ts', 'docs/a.md')
        self.assert_green(1)

    def test_a_check_whose_image_is_not_the_checkouts_code_does_not_clear(self):
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts')
        for i, (msg, meta) in enumerate((
                ('the image is older', {'commit': self.main}),
                ('the image names no commit', {'commit': None}),
                ('the image names a commit this repository does not have', {'commit': 'c0ffee1' * 5 + 'abcde'}),
                ('uncommitted changes', {'dirty': True}),
                ('not said whether there were', {'dirty': None}),
                ('no checkout', {'head': None}),
                ('a checkout this repository does not have', {'head': 'c0ffee1' * 5 + 'abcde'}))):
            self.check(sha, stamp=f'2026-12-06T1947{i:02}Z', **meta)
            self.assert_waits(1, msg)

    def test_a_new_altmount_is_held_only_by_a_check_run_from_its_checkout(self):
        # docker-compose.yml is not in the image: an image built on the branch is current on main too, where the test
        # copy runs main's AltMount
        sha = self.branch('b1', 'docker-compose.yml')
        self.hub.pr(1, sha, 'docker-compose.yml', 'tools/brain/compose.test.yaml')
        self.check(self.main, commit=sha)
        self.assert_waits(1)

    def test_a_check_on_a_version_held_the_versions_commit_not_the_checkouts(self):
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts')
        self.check(sha, commit=self.main, version={'version': '0.1.0', 'commit': self.main})
        self.assert_waits(1)
        self.check(self.main, stamp='2026-12-07T000000Z', commit=sha, dirty=True, version={'version': '0.2.0', 'commit': sha})
        self.assert_green(1)

    def test_a_folder_that_cannot_be_read_clears_nothing_and_hides_no_other(self):
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts')
        for i, name in enumerate(('meta.json', 'raw.json')):
            folder = self.check(sha, stamp=f'2026-12-07T00000{i}Z')
            with open(os.path.join(folder, name), 'w') as f:
                f.write('{')
        self.assert_waits(1)
        self.check(sha)
        self.assert_green(1)


class FilesTest(Case):
    def test_which_files_need_a_check(self):
        sha = self.branch('b1', 'src/play/1.ts')
        in_image = [{'src': 'src/a.ts'}.get(p, p) for p in brainrun.BUILD_INPUTS if p != 'ui']  # ui: the settings app's pages
        for path in (*in_image, 'docker-compose.yml', 'src/health/a.ts', 'src/addon/kaijuSearch.ts', 'a-new-folder/a.ts', 'new-file.json'):
            self.hub.pr(1, sha, 'docs/a.md', path)
            self.assert_waits(1, path)
        for path in ('docs/adr/0001.md', 'README.md', 'tests/unit/a.test.ts', 'tests/integration/parity/fake-nntp.mjs', 'tools/brain/brainrun.py',
                     'tools/brain/compose.test.yaml', 'tools/audit/validate_index.py', 'ui/src/app/a.tsx', 'installer/kaijuflow.py', 'release/publishversion.py',
                     '.github/workflows/ci.yml', '.claude/settings.json', 'scripts/big-test.mjs', 'LICENSE', 'tsconfig.test.json'):
            self.hub.pr(1, sha, path)
            self.assert_green(1, path)

    def test_code_moved_out_of_src_counts(self):
        self.hub.pr(1, self.branch('b1', 'docs/walk.ts'), ('src/play/walk.ts', 'docs/walk.ts'))
        self.assert_waits(1)

    def test_every_page_of_files_is_read_and_a_list_cut_short_waits(self):
        sha = self.branch('b1', 'src/play/1.ts')
        docs = [f'docs/{i}.md' for i in range(150)]
        self.hub.pr(1, sha, *docs)
        self.assert_green(1)
        self.hub.pr(1, sha, *docs, 'src/play/1.ts')
        self.assert_waits(1)
        self.hub.pr(1, sha, *docs, changedFiles=3200)  # GitHub lists 3000 at most
        self.assert_waits(1)
        self.assertIn('GitHub did not list all its files', self.out)

    def test_files_that_cannot_be_read_are_never_green(self):
        self.hub.pr(1, self.branch('b1', 'docs/a.md'), 'docs/a.md')
        self.hub.files_error = prwatch.GhError('HTTP 502')
        code, line = self.watch(1)
        self.assertEqual(code, 2)
        self.assertIn('HTTP 502', line)

    def test_a_push_while_the_files_are_read_is_looked_at_again(self):
        old = self.branch('b1', 'src/play/1.ts')
        new = self.commit('src/play/2.ts', 'two')

        def push():  # the files GitHub gave may be the old commit's or the new one's
            self.hub.after_files = None
            self.hub.pr(1, new, 'src/play/1.ts', 'src/play/2.ts')
        for argv, code, said in (((1,), 5, f'PR #1 {NEEDS} at {new[:7]}'), ((1, '--now'), 0, 'PR #1 NOT JUDGED')):
            self.hub.pr(1, old, 'docs/a.md')
            self.hub.after_files = push
            got, line = self.watch(*argv)
            self.assertEqual(got, code, line)
            self.assertTrue(line.startswith(said), line)
            self.assertNotIn('GREEN', self.out)


class WaitingTest(Case):
    """`prwatch.py --waiting`, and `prwatch.waiting()` for the batch (#667)."""

    def waiting(self):
        return prwatch.waiting(run_gh=self.hub, runs_root=self.runs, repo=self.repo)

    def test_lists_every_waiting_change_and_apart_those_whose_tests_have_not_passed(self):
        sha = {n: self.branch(f'b{n}', f'src/play/{n}.ts') for n in range(1, 8)}
        for n in sha:
            self.hub.pr(n, sha[n], f'src/play/{n}.ts')
        self.hub.prs[2].update(isDraft=True, mergeable='UNKNOWN')  # GitHub works it out; the batch's own merge will tell
        self.hub.prs[3].update(statusCheckRollup=RUNNING)
        self.hub.prs[4].update(statusCheckRollup=FAILED)
        self.hub.prs[5].update(mergeable='CONFLICTING')
        self.hub.prs[6].update(statusCheckRollup=[])
        self.check(sha[7])
        self.hub.pr(8, self.branch('b8', 'docs/a.md'), 'docs/a.md')
        ready, later = self.waiting()
        self.assertEqual(ready, [
            {'pr': 1, 'title': 'Change 1', 'sha': sha[1], 'branch': 'b1', 'base': 'main', 'draft': False, 'why': 'it changes src/play/1.ts', 'not_yet': None},
            {'pr': 2, 'title': 'Change 2', 'sha': sha[2], 'branch': 'b2', 'base': 'main', 'draft': True, 'why': 'it changes src/play/2.ts', 'not_yet': None}])
        self.assertEqual([(c['pr'], c['not_yet']) for c in later], [
            (3, 'its tests are still running'), (4, 'its tests failed: Small tests'), (5, 'it clashes with main'),
            (6, 'its tests are still running')])
        code, _ = self.watch('--waiting')
        self.assertEqual((code, self.out.splitlines()[:5]), (0, [
            'Needs a quick check first (2):',
            f'  PR #1 at {sha[1][:7]}: Change 1 (it changes src/play/1.ts)',
            f'  PR #2 at {sha[2][:7]} (draft): Change 2 (it changes src/play/2.ts)',
            'Needs one too, but not ready for it (4):',
            f'  PR #3 at {sha[3][:7]}: Change 3 (its tests are still running)']))

    def test_in_a_private_repo_a_change_waits_for_the_check_only(self):  # #757: GitHub runs no tests there
        self.hub.private = True
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts', checks=[])
        self.hub.pr(2, sha, 'src/play/1.ts', checks=[], mergeable='CONFLICTING')
        ready, later = self.waiting()
        self.assertEqual(([c['pr'] for c in ready], [c['not_yet'] for c in later]), ([1], ['it clashes with main']))
        code, line = self.watch(1)
        self.assertEqual((code, line), (5, f'PR #1 {NEEDS} at {sha[:7]}: no passed quick check held this commit (it changes src/play/1.ts)'))
        self.check(sha)
        self.assertIn('READY', self.watch(1)[1])

    def test_checks_the_key_may_not_read_have_not_passed_and_spoil_no_other(self):  # #810
        for private in (True, False):
            with self.subTest(private=private):
                self.hub.private = private
                sha = self.branch(f'b1-{private}', 'src/play/1.ts')
                self.hub.pr(1, sha, 'src/play/1.ts', checks=REFUSED)
                self.hub.pr(2, sha, 'src/play/1.ts', checks=[] if private else PASSED)
                ready, later = self.waiting()
                self.assertEqual(([c['pr'] for c in ready], [(c['pr'], c['not_yet']) for c in later]),
                                 ([2], [(1, 'this key may not read its check results on GitHub')]))
                self.assertEqual(self.watch('--waiting')[0], 0)
                self.assertIn(f'  PR #1 at {sha[:7]}: Change 1 (this key may not read its check results on GitHub)', self.out.splitlines())

    def test_the_list_is_worked_out_fresh_each_time(self):
        sha = self.branch('b1', 'src/play/1.ts')
        self.hub.pr(1, sha, 'src/play/1.ts')
        self.assertEqual([c['pr'] for c in self.waiting()[0]], [1])
        self.check(sha)
        self.assertEqual(self.watch('--waiting'), (0, 'No change needs a quick check.'))
        self.hub.pr(1, self.commit('src/play/1.ts', 'two'), 'src/play/1.ts')
        self.assertEqual([c['pr'] for c in self.waiting()[0]], [1])

    def test_a_rerun_test_github_leaves_out_has_not_passed(self):  # #590
        self.hub.pr(1, self.branch('b1', 'src/play/1.ts'), 'src/play/1.ts', checks=[dict(PASSED[0], name='another')])
        self.assertEqual([(c['pr'], c['not_yet']) for c in self.waiting()[1]], [(1, 'its tests are still running')])

    def test_only_the_owners_own_pull_requests_are_listed(self):
        for n, more in enumerate((dict(author={'login': 'someone'}), dict(isCrossRepository=True), dict(author=None), dict(author={}),
                                  dict(isCrossRepository=None), dict(author={'is_bot': True, 'login': 'app/owner'}),
                                  dict(author={'is_bot': True, 'login': 'offbeatorphan-bot'}),
                                  dict(author={'is_bot': False, 'login': 'app/offbeatorphan-bot'}),
                                  dict(author={'login': 'offbeatorphan-bot'}, isCrossRepository=True)), 3):
            self.hub.pr(n, self.branch(f'b{n}', f'src/play/{n}.ts'), f'src/play/{n}.ts', title=f'Words {n}', **more)
        self.assertEqual(self.waiting(), ([], []))
        self.assertEqual(self.watch('--waiting'), (0, 'No change needs a quick check.'))
        self.hub.pr(1, self.branch('b1', 'src/play/1.ts'), 'src/play/1.ts', author={'login': 'owner'})  # a login has no case
        self.hub.pr(2, self.branch('b2', 'src/play/2.ts'), 'src/play/2.ts', author={'login': 'offbeatorphan-bot'})
        self.assertEqual([c['pr'] for part in self.waiting() for c in part], [1, 2])
        self.watch('--waiting')
        self.assertNotIn('Words', self.out)

    def test_no_list_when_the_owner_is_not_known(self):
        self.hub.pr(1, self.branch('b1', 'src/play/1.ts'), 'src/play/1.ts')
        for owner in ({}, {'owner': None}, {'owner': {'login': ''}}):
            with self.subTest(owner=owner):
                real, self.hub = self.hub, lambda args: json.dumps(owner) if args[-1] == 'owner' else real(args)
                code, line = self.watch('--waiting')
                self.hub = real
                self.assertEqual(code, 2)
                self.assertIn('Cannot tell', line)

    def test_more_prs_than_gh_lists_by_itself(self):
        sha = self.branch('b1', 'src/play/1.ts')
        for n in range(1, 41):
            self.hub.pr(n, sha, 'src/play/1.ts')
        self.assertEqual(len(self.waiting()[0]), 40)

    def test_a_list_that_cannot_be_read_whole_is_an_error_not_a_shorter_list(self):
        self.hub.pr(1, self.branch('b1', 'src/play/1.ts'), 'src/play/1.ts')
        self.hub.files_error = prwatch.GhError('HTTP 502')
        self.assertEqual(self.watch('--waiting'), (2, 'Cannot tell which changes need a quick check: HTTP 502'))

    def test_a_push_during_the_look_lists_the_new_commit(self):
        self.hub.pr(1, self.branch('b1', 'src/play/1.ts'), 'src/play/1.ts')
        new = self.commit('src/play/1.ts', 'two')

        def push():
            self.hub.after_files = None
            self.hub.pr(1, new, 'src/play/1.ts')
        self.hub.after_files = push
        self.assertEqual([c['sha'] for c in self.waiting()[0]], [new])


if __name__ == '__main__':
    unittest.main()

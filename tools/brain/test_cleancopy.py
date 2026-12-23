"""cleancopy.py (#752): the app's clean copy can be made at any commit, one commit per Version, and the search reads what was made."""
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import apppush
import cleancopy
import cleansearch
import plainwords
from test_cleansearch import stand_in_home
from test_freshfolder import clone_of_this_repo, up_to_date


class CopyCase(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-cleancopy-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.app = os.path.join(self.top, 'app')

    def git(self, *args):
        return subprocess.run(['git', '-C', self.app, *args], capture_output=True, text=True, check=True).stdout.strip()


class ThisRepoTest(CopyCase):
    """The repo as it is committed: a new file in neither list, or an edit that no longer fits, fails here and not on the day."""

    def test_the_app_is_made_as_one_commit_of_the_stand_in(self):
        made = cleancopy.make('0.2.0', folder=self.app)
        about, date = self.git('log', '--all', '--format=%H %an <%ae> %cn <%ce> %B%n%ai').split('\n\n')
        self.assertEqual(about, '{0} {1} <{2}> {1} <{2}> Codename: Kaiju 0.2.0'.format(made, *cleansearch.STAND_IN))
        self.assertTrue(date.endswith(' +0000'), date)  # no time zone
        files = self.git('ls-files').splitlines()
        for path in ('LICENSE', 'src/server.ts', 'release/publishversion.py', 'installer/rescue.py', '.github/workflows/publish-version.yml'):
            self.assertIn(path, files)
        self.assertEqual([f for f in files if f.startswith(('tools/', '.claude/', 'docs/adr/', 'docs/agents/')) or f in ('CLAUDE.md', 'GLOSSARY.md')], [])
        self.assertNotIn('.github/workflows/altmount-watch.yml', files)
        self.assertEqual((self.git('status', '--porcelain'), self.git('remote'), os.listdir(os.path.join(self.app, '.git', 'hooks'))), ('', '', ['pre-push']))
        with open(os.path.join(self.app, 'package.json')) as f:
            self.assertNotIn('brain', f.read())
        self.assertEqual(cleancopy.broken_links(self.app), [])
        self.assertTrue(os.access(os.path.join(self.app, 'release', 'check.sh'), os.R_OK))

    def test_the_copy_holds_the_security_page(self):  # #1134: GitHub shows the one it finds first, in .github, the root or docs
        cleancopy.make('0.2.0', folder=self.app)
        self.assertEqual([f for f in self.git('ls-files').splitlines() if os.path.basename(f).upper().startswith('SECURITY.')], ['SECURITY.md'])
        with open(os.path.join(self.app, 'SECURITY.md'), encoding='utf-8') as f:
            page = f.read()
        self.assertIn(f'(https://github.com/{apppush.APP}/security/advisories/new)', page)  # the private form of the app's own repo
        self.assertNotIn('@', page)  # no address, no account name to write to

    def test_the_copys_tests_named_in_reads_read_the_same_files_as_this_repos(self):  # #824: else none is ever taken
        cleancopy.make('0.2.0', folder=self.app)
        lair = subprocess.run(['git', '-C', cleancopy.REPO, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual({test: cleancopy.differs(test, lair, self.app) for test in cleancopy.READS}, dict.fromkeys(cleancopy.READS))

    def test_the_copy_names_neither_the_lairs_tools_nor_the_laptop(self):  # #718's review, #759's second look
        cleancopy.make('0.2.0', folder=self.app)
        naming = subprocess.run(['git', '-C', self.app, 'grep', '-n', '-P', r'(?i:brain tools|brainreport|brainread|tools\\?/brain|brain\.local)|\bBrain\b(?! of a Genius)'],
                                capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(naming, [])


class QuickCopyChecksTest(unittest.TestCase):
    """#1277: a fresh clean copy of this repo passes the quick tests that read the files the copy edits."""

    @classmethod
    def setUpClass(cls):
        cls.top = tempfile.mkdtemp(prefix='kf-cleancopy-quick-')
        cls.app = os.path.join(cls.top, 'app')
        cleancopy.make('0.2.0', folder=cls.app)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.top, True)

    def test_the_copy_passes_the_quick_tests_that_read_its_edited_files(self):
        tsx = pathlib.Path(cleancopy.REPO, 'node_modules', 'tsx', 'dist', 'loader.mjs')
        self.assertTrue(tsx.is_file(), f'missing {tsx}; run npm ci')
        checks = (
            ('workflows', [sys.executable, '-I', '-m', 'unittest', 'discover', '-s', 'release', '-p', 'test_workflows.py']),
            ('upstream-guard', ['node', 'scripts/upstream-guard.mjs']),
            ('edited-script-unit-tests', ['node', '--import', tsx.as_uri(), '--test', '--test-force-exit',
                                          'tests/unit/small-test.test.ts', 'tests/unit/big-test.test.ts',
                                          'tests/unit/upstream-guard.test.ts']),
        )
        for name, cmd in checks:
            with self.subTest(name):
                r = subprocess.run(cmd, cwd=self.app, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_planted_lair_only_workflow_fails_the_copied_workflow_test(self):  # #1272
        cmd = [sys.executable, '-I', '-m', 'unittest', 'discover', '-s', 'release', '-p', 'test_workflows.py']
        wf_test = os.path.join(self.app, 'release', 'test_workflows.py')
        with open(wf_test, encoding='utf-8') as f:
            original = f.read()
        try:
            with self.subTest('omitted_but_expected'):
                self.assertIn("            'ci.yml': read_only,\n", original)
                with open(wf_test, 'w', encoding='utf-8') as f:
                    f.write(original.replace("            'ci.yml': read_only,\n",
                                             "            'ci.yml': read_only,\n            'planted-lair-only.yml': read_only,\n", 1))
                r = subprocess.run(cmd, cwd=self.app, capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('planted-lair-only.yml', r.stdout + r.stderr)
        finally:
            with open(wf_test, 'w', encoding='utf-8') as f:
                f.write(original)
        planted = os.path.join(self.app, '.github', 'workflows', 'planted-lair-only.yml')
        try:
            with self.subTest('unexpected_file_in_copy'):
                with open(planted, 'w', encoding='utf-8') as f:
                    f.write("name: Planted\non:\n  workflow_dispatch:\npermissions:\n  contents: read\njobs:\n  x:\n    runs-on: ubuntu-latest\n    steps:\n      - run: true\n")
                r = subprocess.run(cmd, cwd=self.app, capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('planted-lair-only.yml', r.stdout + r.stderr)
        finally:
            if os.path.exists(planted):
                os.remove(planted)


class LairCase(CopyCase):
    """A small stand-in Lair, with no edits of its own until a test gives it some."""

    def setUp(self):
        super().setUp()
        self.lair = os.path.join(self.top, 'lair')
        self.edits, cleancopy.EDITS = cleancopy.EDITS, ()
        self.addCleanup(setattr, cleancopy, 'EDITS', self.edits)
        os.makedirs(self.lair)
        self.in_lair('init', '-q')

    def in_lair(self, *args):
        return subprocess.run(['git', '-C', self.lair, '-c', 'user.name=x', '-c', 'user.email=x@x', *args], capture_output=True, text=True, check=True).stdout


class FolderTest(LairCase):
    """Copies made from a small stand-in repo, with the lists and edits of its own."""

    def copy(self, version, allow_new=(), **files):
        self.in_lair('rm', '-rq', '--ignore-unmatch', '.')
        os.makedirs(os.path.join(self.lair, 'src'), exist_ok=True)
        for name, text in {'a': 'a', **files}.items():
            with open(os.path.join(self.lair, 'src', name), 'w') as f:
                f.write(text)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '--allow-empty', '-m', 'private words')
        return cleancopy.make(version, folder=self.app, repo=self.lair, allow_new=allow_new)

    def push(self):
        """As the folder is after a push, with no push."""
        self.git('update-ref', 'refs/remotes/origin/main', 'main')

    def test_one_commit_per_version_on_top_of_what_was_pushed(self):
        self.copy('0.2.0-test.1', b='b')
        first = self.copy('0.2.0', b='b')
        self.assertEqual(self.git('rev-list', 'main'), first)  # not pushed yet: the copy before it is gone from the history
        self.push()
        self.copy('0.2.1', allow_new=['src/c'], c='old')
        self.copy('0.2.1', allow_new=['src/c'], c='c')
        self.assertEqual(self.git('log', '--format=%s').splitlines(), ['Codename: Kaiju 0.2.1', 'Codename: Kaiju 0.2.0'])
        self.assertEqual(self.git('rev-parse', 'main^'), first)
        self.assertEqual((sorted(os.listdir(os.path.join(self.app, 'src'))), self.git('status', '--porcelain')), (['a', 'c'], ''))

    def test_a_file_the_public_repo_never_had_stops_the_copy_until_it_is_allowed_by_name(self):
        """#1254: once a copy was pushed, a file that would reach the public repo for the first time is named and nothing is
        made, until the line names it with --allow-new; a file already there, changed or not, needs nothing."""
        self.copy('0.2.0', b='b')
        self.push()
        pushed = self.git('rev-parse', 'main')
        self.copy('0.2.1', b='changed')  # already public
        self.git('reset', '-q', '--hard', pushed)
        for allowed, unnamed in (((), 'src/c, src/d'), (('src/c',), 'src/d'), (('src/d', 'src/e'), 'src/c')):
            with self.subTest(allowed=allowed), self.assertRaises(cleancopy.Stop) as stop:
                self.copy('0.2.1', allow_new=allowed, b='b', c='c', d='d')
            self.assertIn(f'for the first time: {unnamed}', str(stop.exception))
            self.assertIn('--allow-new', str(stop.exception))
            self.assertEqual((self.git('rev-parse', 'main'), self.git('status', '--porcelain')), (pushed, ''))  # nothing made
        self.copy('0.2.1', allow_new=('src/c', 'src/d'), b='b', c='c', d='d')
        self.assertEqual(sorted(os.listdir(os.path.join(self.app, 'src'))), ['a', 'b', 'c', 'd'])

    def test_the_command_names_new_files_and_takes_them_with_allow_new(self):
        self.copy('0.2.0')
        self.push()
        with open(os.path.join(self.lair, 'src', 'new'), 'w') as f:
            f.write('new')
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '-m', 'new')
        up_to_date(self.lair)
        with mock.patch.object(cleancopy, 'REPO', self.lair), mock.patch.object(cleancopy.plainwords, 'finds', lambda *a: []), \
                mock.patch.object(cleancopy, 'not_ready', lambda *a: []):
            for argv, code in ((['0.2.1', '--folder', self.app], 2), (['0.2.1', '--folder', self.app, '--allow-new', 'src/new'], None)):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                    got = cleancopy.main(argv)
                if code is not None:
                    self.assertEqual(got, code, out.getvalue())
                    self.assertIn('for the first time: src/new', out.getvalue())
                else:
                    self.assertIn('Made', out.getvalue())
                    self.assertIn('src/new', self.git('ls-files').splitlines())

    def test_allow_new_given_twice_keeps_both_paths(self):
        self.copy('0.2.0')
        self.push()
        for name in ('new', 'other'):
            with open(os.path.join(self.lair, 'src', name), 'w') as f:
                f.write(name)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '-m', 'two new')
        up_to_date(self.lair)
        out = io.StringIO()
        with mock.patch.object(cleancopy, 'REPO', self.lair), mock.patch.object(cleancopy.plainwords, 'finds', lambda *a: []), \
                mock.patch.object(cleancopy, 'not_ready', lambda *a: []), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            cleancopy.main(['0.2.1', '--folder', self.app, '--allow-new', 'src/new', '--allow-new', 'src/other'])
        self.assertIn('Made', out.getvalue())
        self.assertLessEqual({'src/new', 'src/other'}, set(self.git('ls-files').splitlines()))

    def test_each_copy_puts_the_check_before_a_push_in_place(self):
        """Door 1 (#753): a hook that was changed is made new."""
        hook = os.path.join(self.app, '.git', 'hooks', 'pre-push')
        for version in ('0.2.0', '0.2.1'):
            self.copy(version)
            with open(hook) as f:
                self.assertEqual(f.read(), apppush.hook(self.app))
            self.assertTrue(os.access(hook, os.X_OK))
            with open(hook, 'w') as f:
                f.write('#!/bin/sh\n')

    def test_a_folder_with_anything_else_in_it_is_left_alone(self):
        self.copy('0.2.0')
        with open(os.path.join(self.app, 'mine'), 'w') as f:
            f.write('x')
        with self.assertRaisesRegex(cleancopy.Stop, 'changes of its own'):
            self.copy('0.2.1')
        self.git('add', 'mine')
        self.git('commit', '-q', '-m', 'mine')
        with self.assertRaisesRegex(cleancopy.Stop, 'not a copy made here'):
            self.copy('0.2.1')
        self.assertTrue(os.path.exists(os.path.join(self.app, 'mine')))

    def test_a_folder_in_another_repo_is_refused(self):
        self.copy('0.2.0')
        self.app = os.path.join(self.lair, 'src')
        for folder in (self.app, os.path.join(self.app, 'new')):
            with self.assertRaisesRegex(cleancopy.Stop, 'outside every repo'):
                cleancopy.make('0.2.0', folder=folder, repo=self.lair)

    def test_what_is_no_version_is_refused(self):
        with self.assertRaisesRegex(cleancopy.Stop, 'is no Version'):
            self.copy('the old name')


class DryRunTest(LairCase):
    """#1277: --dry-run reports new files, readiness and edits without changing anything, the copy's folder included."""

    def commit_lair(self, files):
        for name, text in files.items():
            path = os.path.join(self.lair, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '-m', 'files')
        up_to_date(self.lair)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cleancopy, 'REPO', self.lair), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cleancopy.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_dry_run_reports_edits_new_files_and_readiness_without_creating_folder(self):
        cleancopy.EDITS = (('src/a', 'old', 'new'),)
        self.commit_lair({'src/a': 'old\n', 'package.json': '{"version": "0.2.0"}\n', 'release/notes/0.2.0.md': 'Ready.\n'})
        code, out, err = self.run_main(['0.2.0', '--folder', self.app, '--dry-run'])
        self.assertEqual(code, 0, err + out)
        self.assertFalse(os.path.exists(self.app))
        self.assertIn('Edits:', out)
        self.assertIn('fit', out)
        self.assertIn('New files: none', out)
        self.assertIn('Ready:', out)

    def test_dry_run_lists_new_files_and_not_ready_without_touching_existing_folder(self):
        cleancopy.EDITS = (('src/a', 'old', 'new'),)
        self.commit_lair({'src/a': 'old\n', 'package.json': '{"version": "0.2.0"}\n', 'release/notes/0.2.0.md': 'Ready.\n'})
        cleancopy.make('0.2.0', folder=self.app, repo=self.lair)
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        pushed = self.git('rev-parse', 'main')

        self.commit_lair({'src/new1': '1\n', 'src/new2': '2\n'})
        code, out, err = self.run_main(['0.3.0', '--folder', self.app, '--dry-run'])
        self.assertEqual(code, 0, err + out)
        self.assertIn('src/new1', out)
        self.assertIn('src/new2', out)
        self.assertIn('release/notes/0.3.0.md: the notes of this Version are not written', out)
        self.assertIn('package.json: the number there is 0.2.0, not 0.3.0', out)
        self.assertIn('Edits:', out)
        self.assertEqual(self.git('rev-parse', 'main'), pushed)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertFalse(os.path.exists(os.path.join(self.app, 'src', 'new1')))

    def test_dry_run_fails_when_an_edit_no_longer_fits_and_changes_nothing(self):
        cleancopy.EDITS = (('src/a', 'missing', 'new'),)
        self.commit_lair({'src/a': 'old\n', 'package.json': '{"version": "0.2.0"}\n', 'release/notes/0.2.0.md': 'Ready.\n'})
        code, out, err = self.run_main(['0.2.0', '--folder', self.app, '--dry-run'])
        self.assertEqual(code, 2, out + err)
        self.assertIn('src/a no longer holds', err)
        self.assertFalse(os.path.exists(self.app))

    def test_dry_run_cli_against_this_repo_creates_nothing(self):
        lair = os.path.join(self.top, 'clone')
        clone_of_this_repo(lair)
        r = subprocess.run([sys.executable, '-I', os.path.join(lair, 'tools', 'brain', 'cleancopy.py'), '9.9.9', '--folder', self.app, '--dry-run'],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        self.assertFalse(os.path.exists(self.app))
        self.assertIn('Edits:', r.stdout)
        self.assertIn('release/notes/9.9.9.md: the notes of this Version are not written', r.stdout)
        self.assertIn('package.json: the number there is', r.stdout)


class AllowNewFileTest(LairCase):
    """#1277: --allow-new-file reads one path per line, works beside --allow-new, and refuses wildcards or non-new paths."""

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.top, 'home')
        stand_in_home(self.home)
        self.enterContext(mock.patch.dict(os.environ, {'HOME': self.home}))
        self.commit_lair({'src/a': 'a\n', 'package.json': '{"version": "0.2.0"}\n', 'release/notes/0.2.0.md': 'First.\n'})
        cleancopy.make('0.2.0', folder=self.app, repo=self.lair)
        self.git('update-ref', 'refs/remotes/origin/main', 'main')
        self.pushed = self.git('rev-parse', 'main')
        self.commit_lair({'src/b': 'b\n', 'src/c': 'c\n', 'src/d': 'd\n',
                          'package.json': '{"version": "0.2.1"}\n', 'release/notes/0.2.1.md': 'Second.\n'})

    def commit_lair(self, files):
        for name, text in files.items():
            path = os.path.join(self.lair, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as f:
                f.write(text)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '-m', 'files')
        up_to_date(self.lair)

    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cleancopy, 'REPO', self.lair), mock.patch.object(cleancopy.plainwords, 'finds', lambda *a: []), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cleancopy.main(argv)
        return code, out.getvalue(), err.getvalue()

    def write_list(self, name, lines):
        path = os.path.join(self.top, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        return path

    def test_allow_new_file_reads_one_path_per_line_and_works_beside_allow_new(self):
        allow_file = self.write_list('allow.txt', ['# reviewed new files', '', 'src/b', '  src/c  ', 'release/notes/0.2.1.md'])
        code, out, err = self.run_main(['0.2.1', '--folder', self.app, '--allow-new-file', allow_file, '--allow-new', 'src/d'])
        self.assertEqual(code, 0, err + out)
        self.assertIn('Made', out)
        self.assertLessEqual({'src/b', 'src/c', 'src/d', 'release/notes/0.2.1.md'}, set(self.git('ls-files').splitlines()))

    def test_wildcard_is_refused_in_allow_new_and_allow_new_file(self):
        for pattern in ('src/*', 'src/?', 'src/[b-d]'):
            with self.subTest(flag='--allow-new', pattern=pattern):
                code, out, err = self.run_main(['0.2.1', '--folder', self.app, '--allow-new', pattern])
                self.assertEqual(code, 2, out + err)
                self.assertIn('wildcard', err.lower())
                self.assertEqual(self.git('rev-parse', 'main'), self.pushed)
            with self.subTest(flag='--allow-new-file', pattern=pattern):
                allow_file = self.write_list('wild.txt', [pattern])
                code, out, err = self.run_main(['0.2.1', '--folder', self.app, '--allow-new-file', allow_file])
                self.assertEqual(code, 2, out + err)
                self.assertIn('wildcard', err.lower())
                self.assertEqual(self.git('rev-parse', 'main'), self.pushed)

    def test_path_that_is_not_new_is_refused_in_allow_new_and_allow_new_file(self):
        real_new = ['src/b', 'src/c', 'src/d', 'release/notes/0.2.1.md']
        for bad in ('src/a', 'src/does-not-exist'):
            with self.subTest(flag='--allow-new', bad=bad):
                code, out, err = self.run_main(['0.2.1', '--folder', self.app, '--allow-new', *real_new, bad])
                self.assertEqual(code, 2, out + err)
                self.assertIn('not new', err.lower())
                self.assertIn(bad, err)
                self.assertEqual(self.git('rev-parse', 'main'), self.pushed)
            with self.subTest(flag='--allow-new-file', bad=bad):
                allow_file = self.write_list('bad.txt', [*real_new, bad])
                code, out, err = self.run_main(['0.2.1', '--folder', self.app, '--allow-new-file', allow_file])
                self.assertEqual(code, 2, out + err)
                self.assertIn('not new', err.lower())
                self.assertIn(bad, err)
                self.assertEqual(self.git('rev-parse', 'main'), self.pushed)

    def test_missing_allow_new_file_is_refused(self):
        code, out, err = self.run_main(['0.2.1', '--folder', self.app, '--allow-new-file', os.path.join(self.top, 'missing.txt')])
        self.assertEqual(code, 2, out + err)
        self.assertEqual(self.git('rev-parse', 'main'), self.pushed)


class CommandTest(CopyCase):
    def test_a_copy_is_made_and_the_search_of_it_decides_the_exit(self):
        """No Version 9.9.9 is ready, and a missing source of the search is a find, so never exit 0. The copy of this repo holds
        nothing on the word list and no email address (#757): with stand-in private words and keys, as the real ones are looked
        for when a copy is made, what is not ready is all that is found."""
        home = os.path.join(self.top, 'home')
        stand_in_home(home)
        lair = os.path.join(self.top, 'lair')
        clone_of_this_repo(lair)  # as on its own main: the copy is refused from any other folder (#1275)
        run = [sys.executable, '-I', os.path.join(lair, 'tools', 'brain', 'cleancopy.py'), '9.9.9', '--folder', self.app]
        r = subprocess.run(run, capture_output=True, text=True, env={**os.environ, 'HOME': home})
        self.assertIn(f'Made {self.app} from', r.stdout, r.stderr)
        self.assertEqual(r.returncode, 1)
        said = r.stdout.splitlines()
        finds = said[1 + next(n for n, line in enumerate(said) if line.startswith('  its tests:')):]
        self.assertEqual(len(finds), 3, '\n' + r.stdout)
        for words, find in zip(('release/notes/9.9.9.md: the notes of this Version are not written', 'package.json: the number there is', '2 found'), finds):  # #754
            self.assertTrue(find.startswith(words), '\n' + r.stdout)
        os.remove(os.path.join(home, cleansearch.PRIVATE_WORDS[2:]))
        r = subprocess.run(run, capture_output=True, text=True, env={**os.environ, 'HOME': home})
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1]), (1, '3 found'), r.stdout[-300:])
        self.assertIn('The search could not run: the list of private words', r.stdout)

    def test_a_copy_with_its_notes_and_number_is_ready(self):
        """As the publishing workflow asks for them (#754). A Test Version has its Version's."""
        os.makedirs(os.path.join(self.app, 'release', 'notes'))
        for name, text in (('package.json', '{"version": "0.2.0"}'), ('release/notes/0.2.0.md', 'New.\n'), ('release/notes/0.3.0.md', ' \n')):
            with open(os.path.join(self.app, name), 'w') as f:
                f.write(text)
        self.assertEqual(cleancopy.not_ready(self.app, '0.2.0') + cleancopy.not_ready(self.app, '0.2.0-test.1'), [])
        self.assertEqual(len(cleancopy.not_ready(self.app, '0.3.0')), 2)


class TakenTest(LairCase):
    """The copy's tests run directly via npm in the clean copy."""

    PACKAGE = '{"version": "0.2.1", "scripts": {\n"build": "tsc",\n"check": "npm run build && npm run check:brain",\n"check:brain": "x",\n"test:a4": "bash tests/a4/run-ci.sh"}}\n'

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.top, 'home')
        stand_in_home(self.home)
        self.enterContext(mock.patch.object(cleancopy, 'REPO', self.lair))
        self.enterContext(mock.patch.object(cleancopy, 'TESTS', ('test:a4',)))
        self.enterContext(mock.patch.dict(os.environ, {'HOME': self.home}))
        self.ran = []
        self.enterContext(mock.patch.object(cleancopy, 'run', lambda argv, folder: self.ran.append(argv) or 0))
        cleancopy.EDITS = (('package.json', ' && npm run check:brain"', '"'), ('package.json', '"check:brain": "x",\n', ''),
                           ('README.md', ' Our notes.', ''))
        self.lair_files({'package.json': self.PACKAGE, 'README.md': 'The app. Our notes.\n', 'src/a': 'a', 'tests/a4/run-ci.sh': 'true\n',
                         'tools/brain/x.py': 'ours', 'release/notes/0.2.1.md': 'New.\n'})

    def lair_files(self, files):
        for name, text in files.items():
            os.makedirs(os.path.dirname(os.path.join(self.lair, name)), exist_ok=True)
            with open(os.path.join(self.lair, name), 'w') as f:
                f.write(text)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '-m', 'files')
        up_to_date(self.lair)
        return self.in_lair('rev-parse', 'HEAD').strip()

    def copy_tests(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cleancopy.main(['0.2.1', '--test', '--folder', self.app])
        return code, out.getvalue()

    def test_copy_runs_npm_ci_and_tests_directly(self):
        code, said = self.copy_tests()
        self.assertEqual(code, 0, said)
        self.assertEqual(self.ran, [['npm', 'ci'], ['npm', '--prefix', 'ui', 'ci'], ['npm', 'run', 'test:a4']], said)

    def test_with_anything_found_no_test_runs(self):
        cleancopy.EDITS = cleancopy.EDITS[:3] + (('src/a', 'a', 'by Josephine Bloggs'),)
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (1, []), said)
        self.assertIn('Its tests are not run: the copy is made again once nothing is found.', said)

    def test_when_npm_ci_fails_no_test_runs(self):
        self.enterContext(mock.patch.object(cleancopy, 'run', lambda argv, folder: self.ran.append(argv) or (5 if argv[-1] == 'ci' else 0)))
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (1, [['npm', 'ci']]), said)
        self.assertIn('npm ci failed (exit 5)', said)

    def test_tests_that_cannot_run_fail_the_copys_tests(self):
        def cannot(argv, folder):
            raise FileNotFoundError(2, 'No such file or directory', argv[0])
        self.enterContext(mock.patch.object(cleancopy, 'run', cannot))
        code, said = self.copy_tests()
        self.assertEqual(code, 1, said)
        self.assertIn("its tests could not run: [Errno 2] No such file or directory: 'npm'", said)

    def test_a_failed_test_fails_the_copys_tests(self):
        self.enterContext(mock.patch.object(cleancopy, 'run', lambda argv, folder: 3 if 'test:a4' in argv[-1] else 0))
        code, said = self.copy_tests()
        self.assertEqual(code, 1)
        self.assertIn('npm run test:a4 failed (exit 3)', said)


class RunTest(CopyCase):
    def test_run_executes_command_in_folder(self):
        os.makedirs(self.app)
        self.assertEqual(cleancopy.run(['sh', '-c', 'true'], self.app), 0)


class ReadsTest(unittest.TestCase):
    """#824: READS names every file of the repo that a test's runner copies into its sandbox, so a copy whose files differ
    there runs the test. A new line in a runner that copies one more thing fails here until READS names it."""

    BUILT = {'dist': ('src/', 'tsconfig.json'), 'node_modules': ('package-lock.json',), 'ui/dist': ('ui/',)}  # made from these

    def test_every_file_a_runner_copies_is_named_in_reads(self):
        fixtures = os.listdir(os.path.join(cleancopy.REPO, 'tests', 'fixtures'))
        for test, folder in (('test:a4', 'tests/a4'), ('test:integration', 'tests/integration')):
            with self.subTest(test):
                self.assertIn(test, cleancopy.READS)
                paths = cleancopy.READS[test].paths
                text = ''
                for name in ('run-ci.sh', 'in-namespace.sh'):
                    with open(os.path.join(cleancopy.REPO, folder, name)) as f:
                        text += f.read()
                read = {f'{folder}/run-ci.sh'}
                for path in re.findall(r'ROOT"?/([\w./*-]+)', text):
                    if path.endswith('/') or path.endswith('-results.json'):  # a name in a variable (the words below); what it writes
                        continue
                    path = path.partition('*')[0]
                    made = [k for k in self.BUILT if path == k or path.startswith(k + '/')]
                    read.update(self.BUILT[made[0]] if made else (path,))
                read.update(f'tests/fixtures/{name}/' for name in fixtures if re.search(rf'(?<![\w/-]){re.escape(name)}(?![\w-])', text))
                missing = [p for p in sorted(read) if p != 'package.json' and not cleancopy.listed(p, paths) and not cleancopy.listed(p.rstrip('/') + '/', paths)]
                self.assertEqual(missing, [])


class ListsTest(unittest.TestCase):
    def test_a_file_in_neither_list_is_refused(self):
        with self.assertRaisesRegex(cleancopy.Stop, 'new-thing/x is in neither list'):
            cleancopy.in_app('new-thing/x')

    def test_an_edit_that_no_longer_fits_is_refused(self):
        with self.assertRaisesRegex(cleancopy.Stop, 'README.md no longer holds'):
            cleancopy.edited('README.md', b'another page\n')


class PlainWordsTest(unittest.TestCase):
    """What users read holds none of the GLOSSARY's words but the features' names (#1155)."""

    def found(self, path, text):
        words = ''.join(f'**{w}**:\nx\n\n' for w in ('Pulse Hunt', 'Version', 'Title lookup'))
        with tempfile.TemporaryDirectory() as top:
            for name, data in ((path, text), ('GLOSSARY.md', words), ('tools/brain/plain-words.txt', '# names\nPulse Hunt\n')):
                os.makedirs(os.path.dirname(os.path.join(top, name)), exist_ok=True)
                with open(os.path.join(top, name), 'w', encoding='utf-8') as f:
                    f.write(data)
            subprocess.run(['git', '-C', top, 'init', '-q'], check=True)
            subprocess.run(['git', '-C', top, 'add', '-A'], check=True)
            return [(f.split(': ')[0], f.split('"')[1]) for f in plainwords.finds(top, '0.5.0', top)]

    def test_our_own_words_are_found_where_users_read(self):
        for path, text, want in (('release/notes/0.5.0.md', 'One\nTitle lookups wait less.\n', [('release/notes/0.5.0.md:2', 'Title lookups')]),
                                 ('INSTALLATION.md', 'Open the newest Version.', [('INSTALLATION.md:1', 'Version')]),
                                 ('ui/src/app/A.tsx', '// Title lookup\nconst a = <p>A Title lookup</p>;', [('ui/src/app/A.tsx:2', 'Title lookup')]),
                                 ('src/routes/a.ts', "res.json({ message: 'No Title lookup yet' });", [('src/routes/a.ts:1', 'Title lookup')])):
            with self.subTest(path):
                self.assertEqual(self.found(path, text), want)

    def test_feature_names_everyday_words_and_what_nobody_reads_are_fine(self):
        for path, text in (('README.md', 'Pulse Hunt plays. Version 1 is out.\n## Version'), ('release/notes/0.4.0.md', 'A Title lookup'),
                           ('docs/a.md', 'A Title lookup'), ('release/notes/0.5.0.md', 'The wait (called the Title lookup in 0.4.0) is shorter.'),
                           ('src/routes/a.ts', "// A Title lookup\nconst titleLookup = 1; console.log('x');"), ('src/addon/a.ts', "'A Title lookup'")):
            with self.subTest(path):
                self.assertEqual(self.found(path, text), [])

    def test_what_users_read_today_is_plain(self):
        self.assertEqual(plainwords.finds(cleancopy.REPO, json.loads(cleancopy.git(cleancopy.REPO, 'show', 'HEAD:package.json'))['version']), [])

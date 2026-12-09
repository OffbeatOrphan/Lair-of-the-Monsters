"""cleancopy.py (#752): the app's clean copy can be made at any commit, one commit per Version, and the search reads what was made."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import apppush
import cleancopy
import cleansearch
from test_cleansearch import stand_in_home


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

    def test_the_copy_names_the_lairs_tools_only_where_its_code_needs_the_path(self):  # #718's review
        cleancopy.make('0.2.0', folder=self.app)
        naming = subprocess.run(['git', '-C', self.app, 'grep', '-l', '-i', '-E', r'brain tools|brainreport|tools\\?/brain'], capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(naming), ['release/test_publishversion.py', 'scripts/big-test.mjs', 'scripts/upstream-guard.mjs', 'tests/unit/big-test.test.ts'])

    def test_the_copy_holds_nothing_on_the_word_list_and_no_email_address(self):  # #757
        """With stand-in private words and keys: the real ones are looked for when a copy is made."""
        home = os.path.join(self.top, 'home')
        stand_in_home(home)
        cleancopy.make('0.2.0', folder=self.app)
        with mock.patch.dict(os.environ, {'HOME': home}):
            finds = cleansearch.search(cleansearch.Repo(self.app))
        self.assertEqual(finds, [], '\n' + '\n'.join(finds))


class FolderTest(CopyCase):
    """Copies made from a small stand-in repo, with the lists and edits of its own."""

    def setUp(self):
        super().setUp()
        self.lair = os.path.join(self.top, 'lair')
        self.edits, cleancopy.EDITS = cleancopy.EDITS, ()
        self.addCleanup(setattr, cleancopy, 'EDITS', self.edits)
        os.makedirs(self.lair)
        self.in_lair('init', '-q')

    def in_lair(self, *args):
        return subprocess.run(['git', '-C', self.lair, '-c', 'user.name=x', '-c', 'user.email=x@x', *args], capture_output=True, text=True, check=True).stdout

    def copy(self, version, **files):
        self.in_lair('rm', '-rq', '--ignore-unmatch', '.')
        os.makedirs(os.path.join(self.lair, 'src'), exist_ok=True)
        for name, text in {'a': 'a', **files}.items():
            with open(os.path.join(self.lair, 'src', name), 'w') as f:
                f.write(text)
        self.in_lair('add', '-A')
        self.in_lair('commit', '-q', '--allow-empty', '-m', 'private words')
        return cleancopy.make(version, folder=self.app, repo=self.lair)

    def push(self):
        """As the folder is after a push, with no push."""
        self.git('update-ref', 'refs/remotes/origin/main', 'main')

    def test_one_commit_per_version_on_top_of_what_was_pushed(self):
        self.copy('0.2.0-test.1', b='b')
        first = self.copy('0.2.0', b='b')
        self.assertEqual(self.git('rev-list', 'main'), first)  # not pushed yet: the copy before it is gone from the history
        self.push()
        self.copy('0.2.1', c='old')
        self.copy('0.2.1', c='c')
        self.assertEqual(self.git('log', '--format=%s').splitlines(), ['Codename: Kaiju 0.2.1', 'Codename: Kaiju 0.2.0'])
        self.assertEqual(self.git('rev-parse', 'main^'), first)
        self.assertEqual((sorted(os.listdir(os.path.join(self.app, 'src'))), self.git('status', '--porcelain')), (['a', 'c'], ''))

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


class CommandTest(CopyCase):
    def test_a_copy_is_made_and_the_search_of_it_decides_the_exit(self):
        """No Version 9.9.9 is ready, and a missing source of the search is a find, so never exit 0."""
        home = os.path.join(self.top, 'home')
        stand_in_home(home)
        run = [sys.executable, '-I', cleancopy.__file__, '9.9.9', '--folder', self.app]
        r = subprocess.run(run, capture_output=True, text=True, env={**os.environ, 'HOME': home})
        self.assertIn(f'Made {self.app} from', r.stdout, r.stderr)
        self.assertEqual(r.returncode, 1)
        for words in ('release/notes/9.9.9.md: the notes of this Version are not written', 'package.json: the number there is'):  # #754
            self.assertIn(words, r.stdout)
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


class ListsTest(unittest.TestCase):
    def test_a_file_in_neither_list_is_refused(self):
        with self.assertRaisesRegex(cleancopy.Stop, 'new-thing/x is in neither list'):
            cleancopy.in_app('new-thing/x')

    def test_an_edit_that_no_longer_fits_is_refused(self):
        with self.assertRaisesRegex(cleancopy.Stop, 'README.md no longer holds'):
            cleancopy.edited('README.md', b'another page\n')

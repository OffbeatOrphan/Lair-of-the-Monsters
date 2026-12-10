"""cleancopy.py (#752): the app's clean copy can be made at any commit, one commit per Version, and the search reads what was made."""
import contextlib
import io
import os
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
import kf_results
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

    def test_the_copys_tests_named_in_reads_read_the_same_files_as_this_repos(self):  # #824: else none is ever taken
        cleancopy.make('0.2.0', folder=self.app)
        lair = subprocess.run(['git', '-C', cleancopy.REPO, 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual({test: cleancopy.differs(test, lair, self.app) for test in cleancopy.READS}, dict.fromkeys(cleancopy.READS))

    def test_the_copy_names_neither_the_lairs_tools_nor_the_laptop(self):  # #718's review, #759's second look
        cleancopy.make('0.2.0', folder=self.app)
        naming = subprocess.run(['git', '-C', self.app, 'grep', '-n', '-P', r'(?i:brain tools|brainreport|brainread|tools\\?/brain|brain\.local)|\bBrain\b(?! of a Genius)'],
                                capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(naming, [])

    def test_the_copy_holds_nothing_on_the_word_list_and_no_email_address(self):  # #757
        """With stand-in private words and keys: the real ones are looked for when a copy is made."""
        home = os.path.join(self.top, 'home')
        stand_in_home(home)
        cleancopy.make('0.2.0', folder=self.app)
        with mock.patch.dict(os.environ, {'HOME': home}):
            finds = cleansearch.search(cleansearch.Repo(self.app))
        self.assertEqual(finds, [], '\n' + '\n'.join(finds))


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


class TakenTest(LairCase):
    """#824: the copy's test takes a pass of the Lair's commit when every file it reads is the same, and runs otherwise."""

    PACKAGE = '{"version": "0.2.1", "scripts": {\n"build": "tsc",\n"check": "npm run build && npm run check:brain",\n"check:brain": "x",\n"test:a4": "bash tests/a4/run-ci.sh"}}\n'

    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.top, 'home')
        stand_in_home(self.home)
        store = os.path.join(self.top, 'kf-run')
        for name, value in (('STATE', store), ('RESULTS', os.path.join(store, 'results')), ('RUNS', os.path.join(store, 'suite-runs.log'))):
            self.enterContext(mock.patch.object(kf_results, name, value))
        self.enterContext(mock.patch.object(cleancopy, 'REPO', self.lair))
        self.enterContext(mock.patch.object(cleancopy, 'TESTS', ('test:a4',)))
        self.enterContext(mock.patch.dict(os.environ, {'HOME': self.home}))
        os.environ.pop('KF_RESULTS', None)
        self.ran = []
        self.enterContext(mock.patch.object(cleancopy, 'run', lambda argv, folder: self.ran.append(argv) or 0))
        # As the Lair's are: the copy's package.json has other scripts, and the Lair's own files are not in it.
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
        return self.in_lair('rev-parse', 'HEAD').strip()

    def passed(self, commit, test='test:a4', code=0, start=1796845000):
        """As kf-merge's run on main leaves it."""
        out = os.path.join(self.top, 'out')
        with open(out, 'w') as f:
            f.write('all fine\n')
        kf_results.keep('local', start, 12, code, commit, out, f'npm run {test}', folder=self.lair)

    def copy_tests(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cleancopy.main(['0.2.1', '--test', '--folder', self.app])
        return code, out.getvalue()

    def test_the_same_files_as_a_passed_run_run_nothing_and_the_answer_names_it(self):
        lair = self.in_lair('rev-parse', 'HEAD').strip()
        self.passed(lair)
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (0, []), said)
        line = next(line for line in said.splitlines() if 'npm run test:a4' in line)
        for words in (f'passed on {lair[:7]} at 2026-12-09T', 'on this computer, in 12 s',
                      f"the files it reads are the same as at the Lair's {lair[:7]}, so not run again"):
            self.assertIn(words, line)
        with open(kf_results.RUNS) as f:
            self.assertEqual(f.read().split('\t')[-1].strip(), self.git('rev-parse', 'HEAD'))  # a pass of the copy's commit

    def test_one_file_changed_runs_the_test(self):
        for edit in (('src/a', 'a', 'b'), ('package.json', '"build": "tsc"', '"build": "tsc -p other"'),
                     ('tests/a4/run-ci.sh', 'true', 'false')):
            with self.subTest(edit[0]):
                cleancopy.EDITS = cleancopy.EDITS[:3] + (edit,)
                self.passed(self.in_lair('rev-parse', 'HEAD').strip())
                self.ran = []
                code, said = self.copy_tests()
                self.assertEqual(self.ran, [['npm', 'ci'], ['npm', '--prefix', 'ui', 'ci'], [cleancopy.SUITE_LOCK, 'npm run test:a4']], said)
                self.assertIn(f'npm run test:a4 runs here: {edit[0]} is not the same as at the Lair', said)
                self.assertEqual(code, 0)

    def test_a_pass_of_an_earlier_commit_on_main_with_the_same_files_is_taken_and_a_newer_fail_there_runs_it(self):
        tested = self.in_lair('rev-parse', 'HEAD').strip()
        self.passed(tested)
        self.lair_files({'tools/brain/x.py': 'ours, changed'})  # a merge that changes only the Lair's tools: no test:a4 there
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (0, []), said)
        self.assertIn(f"npm run test:a4 passed on {tested[:7]}", said)
        self.assertIn(f"the files it reads are the same as at the Lair's {tested[:7]}, so not run again", said)
        self.passed(self.in_lair('rev-parse', 'HEAD').strip(), code=1, start=1796846000)  # its newest run on these files failed
        code, said = self.copy_tests()
        self.assertEqual(self.ran[-1:], [[cleancopy.SUITE_LOCK, 'npm run test:a4']], said)
        self.assertIn('npm run test:a4 runs here: its newest run on the same files, on the Lair\'s', said)
        self.lair_files({'src/a': 'changed'})  # files no pass was kept for
        self.ran = []
        code, said = self.copy_tests()
        self.assertEqual(self.ran[-1:], [[cleancopy.SUITE_LOCK, 'npm run test:a4']], said)
        self.assertIn('npm run test:a4 runs here: no pass of it is kept for the Lair\'s', said)

    def test_a_later_fail_on_an_older_commit_with_the_same_files_runs_it(self):  # #824's review: newest by when it ran, not by commit
        older = self.in_lair('rev-parse', 'HEAD').strip()
        newer = self.lair_files({'tools/brain/x.py': 'ours, changed'})
        self.passed(newer, start=1796845000)
        self.passed(older, code=1, start=1796846000)  # a re-run there, after the pass
        code, said = self.copy_tests()
        self.assertEqual(self.ran[-1:], [[cleancopy.SUITE_LOCK, 'npm run test:a4']], said)
        self.assertIn(f"npm run test:a4 runs here: its newest run on the same files, on the Lair's {older[:7]}, failed", said)
        self.passed(newer, start=1796847000)  # passed again since
        self.ran = []
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (0, []), said)
        self.assertIn(f"npm run test:a4 passed on {newer[:7]}", said)

    def test_a_script_npm_runs_by_itself_before_or_after_one_it_runs_is_compared_too(self):
        for added in ('"prebuild": "rm -rf src",\n', '"posttest:a4": "x",\n', '"postinstall": "x",\n', '"prepare": "x",\n'):
            with self.subTest(added):
                cleancopy.EDITS = cleancopy.EDITS[:3] + (('package.json', '"build": "tsc",\n', '"build": "tsc",\n' + added),)
                self.passed(self.in_lair('rev-parse', 'HEAD').strip())
                self.ran = []
                code, said = self.copy_tests()
                self.assertEqual(self.ran[-1:], [[cleancopy.SUITE_LOCK, 'npm run test:a4']], said)
                self.assertIn('npm run test:a4 runs here: package.json is not the same', said)

    def test_without_a_pass_or_a_known_list_of_what_it_reads_the_test_runs(self):
        lair = self.in_lair('rev-parse', 'HEAD').strip()
        self.passed(lair, 'check')
        cleancopy.TESTS = ('check', 'test:a4')
        code, said = self.copy_tests()
        self.assertEqual(self.ran, [['npm', 'ci'], ['npm', '--prefix', 'ui', 'ci'], [cleancopy.SUITE_LOCK, 'npm run check'],
                                    [cleancopy.SUITE_LOCK, 'npm run test:a4']], said)
        self.assertIn('npm run check runs here: what it reads is not known', said)
        self.assertIn(f'npm run test:a4 runs here: no pass of it is kept for the Lair\'s {lair[:7]}', said)

    def test_the_integration_suites_take_a_pass_of_the_same_app_suites_and_fixtures_and_run_when_one_differs(self):
        cleancopy.TESTS = ('test:integration',)
        cleancopy.EDITS += (('tests/fixtures/release-rule/README.md', 'shared ', ''),)  # a fixture the suites do not read
        lair = self.lair_files({'ui/src/b.tsx': 'b', 'ui/package-lock.json': '{}', 'tests/integration/try-it.mjs': 'ok',
                                'tests/fixtures/nzbs/n.nzb': 'n', 'tests/fixtures/release-rule/README.md': 'The shared table.\n'})
        self.passed(lair, 'test:integration')
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (0, []), said)
        self.assertIn(f"npm run test:integration passed on {lair[:7]}", said)
        for edit in (('ui/src/b.tsx', 'b', 'c'), ('ui/package-lock.json', '{}', '{ }'), ('tests/integration/try-it.mjs', 'ok', 'no'),
                     ('tests/fixtures/nzbs/n.nzb', 'n', 'm')):
            with self.subTest(edit[0]):
                cleancopy.EDITS = cleancopy.EDITS[:4] + (edit,)
                self.passed(self.in_lair('rev-parse', 'HEAD').strip(), 'test:integration')
                self.ran = []
                code, said = self.copy_tests()
                self.assertEqual(self.ran[-1], [cleancopy.SUITE_LOCK, 'npm run test:integration'], said)
                self.assertIn(f'npm run test:integration runs here: {edit[0]} is not the same as at the Lair', said)

    def test_the_gitignore_the_ui_build_reads_is_the_same_but_for_its_lines_on_the_lairs_tools(self):
        cleancopy.TESTS = ('test:integration',)
        cleancopy.EDITS += (('.gitignore', '# the tools\' logs\n!tools/brain/fixtures/**/*.log\n', ''),)  # as the copy's own edit
        lair = self.lair_files({'.gitignore': 'dist/\n# the tools\' logs\n!tools/brain/fixtures/**/*.log\nui/dist/\n'})
        self.passed(lair, 'test:integration')
        code, said = self.copy_tests()
        self.assertEqual((code, self.ran), (0, []), said)
        cleancopy.EDITS = cleancopy.EDITS[:3] + (('.gitignore', 'ui/dist/\n', ''),)  # the UI's own files: Tailwind looks at them
        self.ran = []
        code, said = self.copy_tests()
        self.assertEqual(self.ran[-1], [cleancopy.SUITE_LOCK, 'npm run test:integration'], said)
        self.assertIn('npm run test:integration runs here: .gitignore is not the same as at the Lair', said)

    def test_a_gitignore_line_on_a_tools_folder_at_any_depth_is_compared(self):  # #824's review: ui/src/**/tools/ is the UI's
        cleancopy.TESTS = ('test:integration',)
        for line in ('tools/', '!tools/', 'tools/ ', '!tools'):
            with self.subTest(line):
                cleancopy.EDITS = cleancopy.EDITS[:3] + (('.gitignore', f'{line}\n', ''),)
                self.passed(self.lair_files({'.gitignore': f'dist/\n{line}\nui/dist/\n'}), 'test:integration')
                self.ran = []
                code, said = self.copy_tests()
                self.assertEqual(self.ran[-1:], [[cleancopy.SUITE_LOCK, 'npm run test:integration']], said)
                self.assertIn('npm run test:integration runs here: .gitignore is not the same as at the Lair', said)

    def test_npms_own_files_at_the_root_are_compared_too(self):  # #824's review: npm ci reads them, and the look-back passes a merge
        self.enterContext(mock.patch.object(cleancopy, 'APP', cleancopy.APP + ('.npmrc', 'npm-shrinkwrap.json')))
        for test in ('test:a4', 'test:integration'):
            for name in ('.npmrc', 'npm-shrinkwrap.json'):
                with self.subTest(test=test, name=name):
                    cleancopy.TESTS = (test,)
                    cleancopy.EDITS = cleancopy.EDITS[:3] + ((name, 'legacy', 'strict'),)
                    self.passed(self.lair_files({name: f'legacy {test}\n'}), test)
                    self.ran = []
                    code, said = self.copy_tests()
                    self.assertEqual(self.ran[-1:], [[cleancopy.SUITE_LOCK, f'npm run {test}']], said)
                    self.assertIn(f'npm run {test} runs here: {name} is not the same as at the Lair', said)

    def test_its_lair_is_the_one_repo_names_when_it_is_asked(self):  # #824's review: not the one named when it was imported
        lair = self.in_lair('rev-parse', 'HEAD').strip()
        self.passed(lair)
        cleancopy.make('0.2.1', folder=self.app)
        self.assertIsNone(cleancopy.differs('test:a4', lair, self.app))
        self.assertIsNone(cleancopy.taken('test:a4', lair, self.app)[1])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cleancopy.copy_tests(self.app), [])

    def test_with_anything_found_no_test_runs(self):  # #824's review: DEVELOPING.md's promise
        cleancopy.EDITS = cleancopy.EDITS[:3] + (('src/a', 'a', 'by Josephine Bloggs'),)  # the stand-in owner's name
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
    def test_the_copys_tests_run_on_this_computer_so_its_commit_is_sent_nowhere(self):  # #824
        """kf-suite-lock sends a commit to the test machine by a push from its folder; from the app's clone only the owner pushes."""
        os.makedirs(self.app)
        with mock.patch.dict(os.environ, {'KF_REMOTE': '1'}):
            self.assertEqual(cleancopy.run(['sh', '-c', 'test "$KF_REMOTE" = 0'], self.app), 0)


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

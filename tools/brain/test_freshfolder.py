"""freshfolder.py (#1275): a release tool started from an old or changed folder stops before it does anything, and names the
folder to use. Each tool runs as a command, in a clone of this repo as it is committed; a folder stands in for GitHub, and a `gh`
that knows no Release writes down that it was asked. The lookout, which only warns: test_lookout.py.
    python3 -I -m unittest discover -s tools/brain -p 'test_freshfolder.py'
"""
import concurrent.futures
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from test_cleansearch import stand_in_home

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
WHO = ('-c', 'user.name=x', '-c', 'user.email=x@x.example')
# A tool's line, and what it says once it is past the check (a copy really made: test_cleancopy.py)
TOOLS = (('cleancopy.py x', 'x is no Version'),
         ('release.py open 0.1.0', 'It needs your key'),
         ('signversion.py search 0.1.0', 'release not found'),
         ('signversion.py 0.1.0', 'only runs in a terminal window of your own'),
         ('versiontest.py 0.1.0', 'is not signed yet'),
         ('versiontest.py stand-in 0.1.0', 'release not found'))


def git(folder, *args):
    return subprocess.run(['git', '-C', folder, *WHO, *args], capture_output=True, text=True, check=True).stdout.strip()


# An owner's line of our own that is not the whole one, which works from any folder (#1288): for the tests of what prints one
NOT_WHOLE = re.compile(r'ck-owner python3 -I (?!~/code/Lair-of-the-Monsters/tools/brain/\w+\.py )|! ck-owner')


def up_to_date(folder):
    """Commits all that is in a test's `folder`, and has the stand-in for GitHub beside it, `<folder>.github`, hold that as its
    main. For the tests of the tools that ask freshfolder.py, too."""
    if not os.path.exists(os.path.join(folder, '.git')):
        git(folder, 'init', '-q')
    if not os.path.exists(folder + '.github'):
        with open(os.path.join(folder, '.git', 'info', 'exclude'), 'w') as f:
            f.write('__pycache__/\n')
        git(folder, 'init', '-q', '--bare', folder + '.github')
        git(folder, 'remote', 'add', 'origin', folder + '.github')
    git(folder, 'add', '-A')
    git(folder, 'commit', '-q', '--allow-empty', '-m', 'files')
    git(folder, 'push', '-q', '--force', 'origin', 'HEAD:refs/heads/main')


def clone_of_this_repo(folder):
    """This repo at HEAD in `folder`, up to date with its stand-in for GitHub."""
    subprocess.run(['git', 'clone', '-q', '--shared', '--no-checkout', REPO, folder], check=True)
    git(folder, 'checkout', '-q', '--detach', git(REPO, 'rev-parse', 'HEAD'))
    subprocess.run(['git', 'clone', '-q', '--shared', '--bare', REPO, folder + '.github'], check=True)  # shared: nothing is packed or sent
    git(folder, 'remote', 'set-url', 'origin', folder + '.github')
    up_to_date(folder)


class FolderCase(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-freshfolder-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home, self.lair, self.github = (os.path.join(self.top, n) for n in ('home', 'lair', 'lair.github'))
        stand_in_home(self.home)
        clone_of_this_repo(self.lair)
        os.makedirs(os.path.join(self.top, 'bin'))
        # Read on gh 2.106.0 (2026-12-22): `gh release view --help` and read-only `gh release view v0.0.0-nonexistent` print
        # "release not found" on stderr and exit 1.
        with open(os.path.join(self.top, 'bin', 'gh'), 'w') as f:
            f.write('#!/bin/sh\necho "$*" >> "$ASKED"\necho "release not found" >&2\nexit 1\n')
        os.chmod(f.name, 0o755)

    def write(self, name, text, folder=None):
        with open(os.path.join(folder or self.lair, name), 'a') as f:
            f.write(text)

    def newer_main(self, name):
        """GitHub's main gets a commit that changes `name`; the folder stays as it was."""
        other = os.path.join(self.top, 'other')
        subprocess.run(['git', 'clone', '-q', '--shared', '-b', 'main', self.github, other], check=True)
        self.write(name, '\n# newer\n', other)
        git(other, 'commit', '-q', '-a', '-m', 'newer')
        git(other, 'push', '-q', 'origin', 'main')

    def there(self):
        return sorted(os.path.join(at, name) for at, _, names in os.walk(self.home) for name in names)

    def run_tool(self, line, **env):
        """(exit code, all it said, whether it asked GitHub about a Release)"""
        asked = tempfile.mktemp(prefix='asked-', dir=self.top)
        tool, *args = line.split()
        r = subprocess.run([sys.executable, '-I', os.path.join(self.lair, 'tools', 'brain', tool), *args], capture_output=True, text=True,
                           start_new_session=True, cwd='/',
                           env={'HOME': self.home, 'PATH': f'{self.top}/bin:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'ASKED': asked, **env})
        return r.returncode, r.stdout + r.stderr, os.path.exists(asked)

    def each(self, **env):
        """What run_tool says of each of TOOLS, run at the same time: [(its line, what it says past the check, the answer)]"""
        with concurrent.futures.ThreadPoolExecutor(len(TOOLS)) as pool:
            return [(*tool, answer) for tool, answer in zip(TOOLS, pool.map(lambda tool: self.run_tool(tool[0], **env), TOOLS))]

    def each_goes_on(self, **env):
        for line, said_after, (_, said, _) in self.each(**env):
            with self.subTest(line):
                self.assertIn(said_after, said)

    def each_stops(self, *why):
        before = self.there()
        for line, _, (code, said, asked) in self.each():
            with self.subTest(line):
                self.assertNotEqual(code, 0, said)
                for words in why:
                    self.assertIn(words, said)
                self.assertNotIn('Traceback', said)
                self.assertFalse(asked, said)
        self.assertEqual(self.there(), before)


class ToolsTest(FolderCase):
    USE = 'code/Lair-of-the-Monsters'

    def test_a_folder_as_on_main_goes_on(self):
        """Also when a hook or `ck-owner` gave git other settings: they are for the app's repo, not for this question."""
        self.each_goes_on(GIT_DIR='/nowhere', GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='url./nowhere.insteadOf', GIT_CONFIG_VALUE_0=self.github)

    def test_an_older_commit_with_the_same_tools_goes_on(self):
        self.newer_main('README.md')
        self.each_goes_on()

    def test_an_older_tool_release_or_installer_file_stops(self):
        for name in ('tools/brain/lookout.py', 'release/versionfile.py', 'installer/rescue.py'):
            shutil.rmtree(os.path.join(self.top, 'other'), True)
            self.newer_main(name)
            self.each_stops(name, f'This folder: {self.lair}\n', self.USE)
            git(self.lair, 'fetch', '-q', 'origin', 'main')
            git(self.lair, 'reset', '-q', '--hard', 'FETCH_HEAD')

    def test_a_change_of_its_own_stops(self):
        for name in ('README.md', 'tools/brain/json.py'):  # one file changed, one that is new
            self.write(name, '\n')
            self.each_stops(name, f'This folder: {self.lair}\n', self.USE)
            git(self.lair, 'clean', '-q', '-f')
            git(self.lair, 'reset', '-q', '--hard')

    def test_a_commit_of_its_own_in_the_tools_stops(self):
        self.write('tools/brain/lookout.py', '# mine\n')
        git(self.lair, 'commit', '-q', '-a', '-m', 'mine')
        self.each_stops('tools/brain/lookout.py', self.USE)

    def test_no_answer_or_no_main_stops_and_says_why(self):
        git(self.github, 'update-ref', '-d', 'refs/heads/main')
        self.each_stops('cannot tell', 'no main')
        shutil.rmtree(self.github)
        self.each_stops('cannot tell', 'did not answer')

    def test_the_folder_to_use_itself_is_told_how_to_get_up_to_date(self):
        self.newer_main('tools/brain/lookout.py')
        os.makedirs(os.path.join(self.home, 'code'))
        os.rename(self.lair, os.path.join(self.home, self.USE))
        self.lair = os.path.join(self.home, self.USE)
        self.assertIn(f'git -C {self.lair} pull', self.run_tool('signversion.py search 0.1.0')[1])


if __name__ == '__main__':
    unittest.main()

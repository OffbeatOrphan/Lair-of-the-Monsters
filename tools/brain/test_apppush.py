"""apppush.py, door 1 (#753): a real `git push` from an app's clone, through its real pre-push hook, to a local bare repo. The words,
the owner and the repos are made up; nothing leaves this machine.
    python3 -I -m unittest discover -s tools/brain -p 'test_apppush.py'
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import apppush
import cleansearch
from test_cleansearch import stand_in_home

TOOL = os.path.abspath(apppush.__file__)  # this checkout's, not the main checkout's
OLD = 'Kaiju' + 'Flow'


class PushCase(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix='kf-apppush-'))
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home, self.app, self.public = f'{self.top}/home', f'{self.top}/home/code/Codename-Kaiju', f'{self.top}/public.git'
        stand_in_home(self.home)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        for patch in (mock.patch.dict(os.environ, {**env, 'HOME': self.home, 'GIT_CONFIG_NOSYSTEM': '1'}, clear=True), mock.patch.object(apppush, 'TOOL', TOOL)):
            patch.start()
            self.addCleanup(patch.stop)
        self.git('init', '-q', '--bare', '-b', 'main', self.public, cwd=self.top)
        os.makedirs(self.app)
        self.git('init', '-q', '-b', 'main', '--template=')
        for key, value in zip(('user.name', 'user.email'), cleansearch.STAND_IN):
            self.git('config', key, value)
        self.git('remote', 'add', 'origin', self.public)
        apppush.install(self.app)
        self.first = self.commit('Codename: Kaiju 0.2.0', 'An app.\n')

    def run_git(self, *args, cwd=None, **env):
        return subprocess.run(['git', *args], cwd=cwd or self.app, capture_output=True, text=True, env={**os.environ, **env})

    def git(self, *args, **more):
        done = self.run_git(*args, **more)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.strip()

    def commit(self, text, words, name='README.md', cwd=None, **env):
        with open(os.path.join(cwd or self.app, name), 'w') as f:
            f.write(words)
        self.git('add', '-A', cwd=cwd)
        self.git('commit', '-q', '--allow-empty', '-m', text, cwd=cwd, **env)
        return self.git('rev-parse', 'HEAD', cwd=cwd)

    def there(self):
        return self.git('for-each-ref', '--format=%(refname) %(objectname)', cwd=self.public)

    def pushed(self, *args, **more):
        self.git('push', *(args or ('origin', 'main')), **more)

    def refused(self, why, *args, **more):
        before = self.there()
        done = self.run_git('push', *(args or ('origin', 'main')), **more)
        self.assertNotEqual(done.returncode, 0, 'it was pushed')
        self.assertIn(why, done.stderr)
        self.assertEqual(self.there(), before)
        return done.stderr


class CleanTest(PushCase):
    def test_a_clean_copy_then_the_next_and_a_tag_are_pushed(self):
        self.pushed()
        second = self.commit('Codename: Kaiju 0.2.1', 'An app, better.\n')
        self.git('tag', 'v0.2.1')
        self.git('tag', '-a', 'v0.2.2', '-m', 'Codename: Kaiju 0.2.2')
        self.pushed()
        self.pushed('origin', 'v0.2.1', 'v0.2.2')
        self.assertIn(f'refs/heads/main {second}', self.there())
        self.assertIn('refs/tags/v0.2.2', self.there())

    def test_taking_a_branch_away_sends_nothing(self):
        self.pushed()
        self.pushed('origin', 'main:side')
        self.pushed('origin', ':side')
        self.assertNotIn('side', self.there())


class WordsTest(PushCase):
    def setUp(self):
        super().setUp()
        self.pushed()

    def test_a_word_in_a_file_or_a_commits_text_is_refused_and_shown(self):
        self.commit('Two', f'{OLD}\n')
        self.assertIn('README.md:1', self.refused('the old app name'))
        self.git('reset', '-q', '--hard', self.first)
        self.commit(f'Not {OLD}', 'x')
        self.refused('the old app name')

    def test_every_new_commit_is_read_not_just_the_last_state(self):
        self.commit('Two', OLD, 'b.md')
        self.git('rm', '-q', 'b.md')
        self.commit('Three', 'An app.\n')
        self.refused('the old app name')

    def test_a_branchs_and_a_tags_name_and_text(self):
        self.refused('the old app name', 'origin', f'main:refs/heads/from-{OLD}')
        self.git('tag', '-a', 'v1', '-m', f'was {OLD}')
        self.refused('the old app name', 'origin', 'v1')

    def test_another_author_is_refused_and_not_shown(self):
        """An address of the owner's that is on no list."""
        self.commit('Two', 'x', GIT_AUTHOR_EMAIL='unlisted@post.example')
        self.assertNotIn('unlisted', self.refused('not by the stand-in author'))
        self.git('reset', '-q', '--hard', self.first)
        self.commit('Two', 'x', GIT_COMMITTER_NAME='Someone')
        self.refused('not by the stand-in author')
        self.git('reset', '-q', '--hard', self.first)
        self.git('tag', '-a', 'v1', '-m', 'One', GIT_COMMITTER_EMAIL='unlisted@post.example')
        self.refused('not by the stand-in author', 'origin', 'v1')

    def test_one_bad_branch_stops_the_good_one_beside_it(self):
        self.commit('Two', 'x')
        self.git('branch', 'bad')
        self.git('switch', '-q', 'bad')
        self.commit('Three', OLD)
        self.refused('the old app name', 'origin', 'main', 'bad')

    def test_a_worktree_of_the_clone_has_the_same_door(self):
        side = f'{self.top}/side'
        self.git('worktree', 'add', '-q', '-b', 'side', side)
        self.commit('Two', OLD, cwd=side)
        self.refused('the old app name', 'origin', 'side', cwd=side)


class OldHistoryTest(PushCase):
    """Clean words, the right author: only where it comes from is wrong."""

    def old(self):
        self.git('switch', '-q', '--orphan', 'old')
        self.commit('An old one', 'x')
        return self.commit('An old two', 'y')

    def test_a_history_of_its_own_is_refused_as_a_whole(self):
        self.pushed()
        self.old()
        self.refused('does not come from', 'origin', 'old')
        self.git('tag', 'v9')
        self.refused('does not come from', 'origin', 'v9')

    def test_old_history_merged_into_the_new_is_refused(self):
        self.pushed()
        self.old()
        self.git('switch', '-q', 'main')
        self.git('merge', '-q', '--allow-unrelated-histories', '-X', 'ours', '-m', 'Two', 'old')
        self.refused('does not come from')

    def test_the_first_push_is_one_commit(self):
        self.old()
        self.refused('one clean copy', 'origin', 'old:main')
        self.refused('one clean copy', 'origin', 'main', 'old')

    def test_the_first_push_goes_to_main(self):
        self.refused('one clean copy', 'origin', 'main:side')

    def test_the_first_commits_number_once_it_is_written_down(self):
        self.pushed()
        self.commit('Two', 'x')
        with mock.patch.object(apppush, 'FIRST_COMMIT', self.first):
            self.assertEqual(apppush.first_commit(self.app, self.first, apppush.APP), self.first)
        with mock.patch.object(apppush, 'FIRST_COMMIT', '1' * 40):
            for main in (self.first, None):  # its main was replaced, or the repo made anew
                with self.assertRaisesRegex(cleansearch.CannotRun, 'first commit'):
                    apppush.first_commit(self.app, main, f'https://github.com/{apppush.APP}.git')


class CannotRunTest(PushCase):
    def test_a_missing_source_or_tool_pushes_nothing(self):
        os.rename(f'{self.home}/{cleansearch.PRIVATE_WORDS[2:]}', f'{self.top}/away')
        self.refused('could not run')
        os.rename(f'{self.top}/away', f'{self.home}/{cleansearch.PRIVATE_WORDS[2:]}')
        with mock.patch.object(apppush, 'TOOL', f'{self.top}/gone.py'):
            apppush.install(self.app)
        self.refused('gone.py')

    def test_a_public_main_this_clone_does_not_know(self):
        self.pushed()
        other = f'{self.top}/other'
        self.git('clone', '-q', self.public, other, cwd=self.top)
        self.commit('Two', 'x', cwd=other, **{f'GIT_{w}_{k}': v for w in ('AUTHOR', 'COMMITTER') for k, v in zip(('NAME', 'EMAIL'), cleansearch.STAND_IN)})
        self.git('push', '-q', 'origin', 'main', cwd=other)
        self.refused('git fetch', 'origin', 'main:side')

    def test_a_shell_with_another_home_or_python_changes_nothing(self):
        """The hook has its own HOME: another one would bring another owner and no keys to look for."""
        other = f'{self.top}/other-home'
        os.makedirs(other)
        self.pushed()
        self.commit('Two', 'By Josephine Bloggs.')
        self.refused('a private name', HOME=other, PYTHONPATH=other, PYTHONSTARTUP='x')


if __name__ == '__main__':
    unittest.main()

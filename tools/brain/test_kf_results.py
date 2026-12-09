"""Tests for the kept answers' store (#793), kf_results.py, through its command line as kf-suite-lock calls it, in a real
git repo. kf-suite-lock's and kf-merge's own tests go through their callers.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_results.py'
"""
import gzip
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class Store(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(('GIT_', 'KF_'))}
        self.env.update(HOME=self.home, GIT_CONFIG_GLOBAL='/dev/null',
                        **{f'GIT_{who}_{what}': 't@example.invalid' for who in ('AUTHOR', 'COMMITTER') for what in ('NAME', 'EMAIL')})
        self.wt = f'{self.home}/wt'
        os.makedirs(self.wt)
        self.git('init', '-q', '-b', 'work')
        self.sha = self.commit('a.txt')

    def git(self, *argv):
        return subprocess.run(['git', *argv], cwd=self.wt, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, name):
        with open(f'{self.wt}/{name}', 'w') as f:
            f.write(name)
        self.git('add', '-A')
        self.git('commit', '-q', '-m', name)
        return self.git('rev-parse', 'HEAD')

    def store(self, *argv, env=None):
        return subprocess.run(['python3', '-I', f'{HERE}/kf_results.py', *argv], cwd=self.wt, env={**self.env, **(env or {})},
                              capture_output=True, text=True)

    def keep(self, code=0, commit=None, command='npm run check', printed='all fine\n', start=1796845000):
        out = f'{self.home}/out'
        with open(out, 'w') as f:
            f.write(printed)
        done = self.store('keep', 'local', str(start), '12', str(code), commit or self.sha, out, '--', command)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(os.path.exists(out))  # moved into the store

    def read(self, command='npm run check', env=None):
        done = self.store('read', '--', command, env=env)
        return done.stdout if done.returncode == 0 else None

    def test_a_kept_pass_is_read_with_its_commit_time_place_and_output(self):
        self.keep()
        said = self.read()
        self.assertTrue(said.startswith(f'kf-suite-lock: npm run check passed on {self.sha[:7]} at 2026-12-09T'), said)
        self.assertIn('on this computer, in 12 s', said)
        with gzip.open(said.split('its output: ')[1].split()[0], 'rt') as f:
            self.assertEqual(f.read(), 'all fine\n')
        with open(f'{self.home}/.local/share/kf-run/suite-runs.log') as f:
            [row] = [line.rstrip('\n').split('\t') for line in f]
        self.assertEqual(row[1:9] + row[9:], ['read', '-', '-', '0', '-', '-', '0', self.wt, 'npm run check', '?', 'read', self.sha])

    def test_nothing_kept_a_fail_or_another_command_is_no_answer(self):
        self.assertIsNone(self.read())
        self.keep(code=1)
        self.assertIsNone(self.read())
        self.keep(command='npm run test:a4')
        self.assertIsNone(self.read())
        self.assertFalse(os.path.exists(f'{self.home}/.local/share/kf-run/suite-runs.log'))  # no answer, no line

    def test_only_the_newest_result_of_the_same_files_counts(self):
        self.keep()
        self.keep(code=1, start=1796845100)
        self.assertIsNone(self.read())
        self.keep(start=1796845200)
        self.assertIsNotNone(self.read())

    def test_the_key_is_the_files_and_command_so_suites_are_sorted_and_commits_alike(self):
        self.keep(command='npm run test:integration -- ui-shell parity-altmount')
        self.git('commit', '-q', '--allow-empty', '-m', 'same files')
        self.assertIn(f'passed on {self.sha[:7]}', self.read('npm run test:integration --  parity-altmount ui-shell'))
        self.commit('b.txt')
        self.assertIsNone(self.read('npm run test:integration -- parity-altmount ui-shell'))

    def test_uncommitted_changes_or_kf_results_0_read_nothing(self):
        self.keep()
        with open(f'{self.wt}/new.ts', 'w') as f:
            f.write('x')
        self.assertIsNone(self.read())
        os.remove(f'{self.wt}/new.ts')
        self.assertIsNone(self.read(env={'KF_RESULTS': '0'}))
        self.assertIsNotNone(self.read())

    def test_a_commit_changed_while_it_ran_is_not_kept(self):
        out = f'{self.home}/out'
        open(out, 'w').close()
        self.store('keep', 'local', '1796845000', '1', '0', f'{self.sha}+dirty', out, '--', 'npm run check')
        self.assertIsNone(self.read())


if __name__ == '__main__':
    unittest.main()

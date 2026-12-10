"""Tests for the kept answers' store (#793), kf_results.py, through its command line as kf-suite-lock calls it, in a real
git repo. kf-suite-lock's and kf-merge's own tests go through their callers.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_results.py'
"""
import gzip
import hashlib
import os
import shutil
import subprocess
import tempfile
import time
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

    def keep(self, code=0, commit=None, command='npm run check', printed='all fine\n', start=1796845000, where='local'):
        out = f'{self.home}/out'
        with open(out, 'w') as f:
            f.write(printed)
        done = self.store('keep', where, str(start), '12', str(code), commit or self.sha, out, '--', command)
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

    def test_only_a_run_proved_to_have_the_commits_packages_answers_kf_merge(self):  # #773's review, spec 1
        """KF_RESULTS_PROVED=1 (kf-merge, trample) reads a pass only when its run had the packages the commit's lock files
        name: the test machine's, or one whose node_modules (and ui/node_modules, when ui/ has a lock file) hold the hash
        of the lock file they were installed from, and it matches."""
        with open(f'{self.wt}/.git/info/exclude', 'a') as f:
            f.write('node_modules/\n')
        os.makedirs(f'{self.wt}/ui')
        self.sha = self.commit('package-lock.json')

        def installed(sub, lock):
            os.makedirs(f'{self.wt}/{sub}node_modules', exist_ok=True)
            with open(f'{self.wt}/{sub}node_modules/.kf-installed', 'w') as f:
                f.write(hashlib.sha256(lock.encode()).hexdigest() + '\n')
        proved = {'KF_RESULTS_PROVED': '1'}
        start = iter(range(1796845000, 1796846000, 10))
        self.keep(start=next(start))  # no node_modules said how it was installed
        self.assertIsNotNone(self.read())  # a builder's own run reads it
        self.assertIsNone(self.read(env=proved))
        installed('', 'an older lock')
        self.keep(start=next(start))
        self.assertIsNone(self.read(env=proved))
        installed('', 'package-lock.json')  # the commit's (commit() writes its name into it)
        self.keep(start=next(start))
        self.assertIsNotNone(self.read(env=proved))
        self.sha = self.commit('ui/package-lock.json')  # ui/ has packages too, but its node_modules says nothing
        self.keep(start=next(start))
        self.assertIsNone(self.read(env=proved))
        installed('ui/', 'ui/package-lock.json')
        self.keep(start=next(start))
        self.assertIsNotNone(self.read(env=proved))
        self.sha = self.commit('b.txt')
        for where in ('local', 'split'):
            self.keep(start=next(start), where=where)
            self.assertIsNotNone(self.read(env=proved), where)
        shutil.rmtree(f'{self.wt}/node_modules')
        for where, answers in (('local', False), ('split', False), ('remote', True), ('split-there', True)):
            self.keep(start=next(start), where=where)
            self.assertEqual(self.read(env=proved) is not None, answers, where)

    def test_a_commit_changed_while_it_ran_is_not_kept(self):
        out = f'{self.home}/out'
        open(out, 'w').close()
        self.store('keep', 'local', '1796845000', '1', '0', f'{self.sha}+dirty', out, '--', 'npm run check')
        self.assertIsNone(self.read())

    # Kept output is deleted after 30 days (#805): once a day `prune` deletes the output copies of results older than
    # that; their result lines stay. The age is the run's start, from now (the store's folder is a stand-in in HOME).

    def kept(self):
        """The kept files under the store, by name."""
        return sorted(name for _, _, names in os.walk(f'{self.home}/.local/share/kf-run/results') for name in names)

    def test_prune_deletes_only_output_copies_older_than_30_days_and_keeps_every_result_line(self):
        day = 24 * 3600
        old, new = int(time.time()) - 30 * day - 3600, int(time.time()) - 30 * day + 3600
        self.keep(start=old, command='npm run test:a4')
        self.keep(start=new)
        before = self.kept()
        self.assertEqual(len([n for n in before if n.endswith('.gz')]), 2)
        done = self.store('prune')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.kept(), [n for n in before if not (n.endswith('.gz') and f'-{old}-' in n)])
        self.assertTrue(any(n.endswith('.gz') and f'-{new}-' in n for n in self.kept()))
        self.assertEqual(len([n for n in self.kept() if n.endswith('.tsv')]), 2)
        self.assertIn('1 output copy older than 30 days deleted', done.stdout)
        self.assertEqual(self.store('prune').stdout, '')  # nothing more to delete, nothing said

    def test_a_pass_whose_output_copy_was_deleted_is_still_read_and_says_so(self):
        self.keep(start=int(time.time()) - 31 * 24 * 3600)
        self.store('prune')
        said = self.read()
        self.assertTrue(said.startswith(f'kf-suite-lock: npm run check passed on {self.sha[:7]} at '), said)
        self.assertIn('its output copy was deleted after 30 days', said)
        self.assertNotIn('.gz', said)

    def test_prune_with_no_store_yet_does_nothing(self):
        done = self.store('prune')
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))
        self.assertFalse(os.path.exists(f'{self.home}/.local/share/kf-run'))


class DailyTimer(unittest.TestCase):
    """The user timer that prunes (tools/brain/systemd/, installed by hand): daily, and it runs this store's prune."""

    def unit(self, name):
        with open(f'{HERE}/systemd/kf-results-prune.{name}') as f:
            return dict(line.split('=', 1) for line in f.read().splitlines() if '=' in line and not line.startswith('#'))

    def test_the_timer_is_daily_and_catches_up_a_missed_day(self):
        timer = self.unit('timer')
        self.assertEqual((timer['OnCalendar'], timer['Persistent'], timer['WantedBy']), ('daily', 'true', 'timers.target'))

    def test_the_service_runs_prune_of_the_main_checkouts_store(self):
        python, isolated, script, *args = self.unit('service')['ExecStart'].split()
        self.assertEqual((python, isolated, script, args),
                         ('/usr/bin/python3', '-I', '%h/code/KaijuFlow/tools/brain/kf_results.py', ['prune']))
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        done = subprocess.run([python, isolated, f'{HERE}/kf_results.py', *args], env={**os.environ, 'HOME': home.name},
                              capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stderr), (0, ''))


if __name__ == '__main__':
    unittest.main()

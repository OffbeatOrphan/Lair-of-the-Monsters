"""Tests for `kf-long-test` (#798): a long test, or a diagnosing agent's probe, runs on the test machine through the real
`kf-remote-test`, against the stand-in VM of `test_kf_remote_test.py`; its output comes back here and is kept.

    python3 -I -m unittest discover -s tools/brain -p 'test_kf_long_test.py'
"""
import glob
import os
import subprocess
import tempfile
import unittest

from test_kf_remote_test import HERE, StandInVM

# node in the stand-in VM: says how it was called and what it found, and exits as $HOME/node-exit says (else 0).
NODE = '''#!/usr/bin/env bash
[ "$1" = --version ] && { echo v24.0.0; exit 0; }
echo "node $* in $(basename "$PWD")"
for a in "$@"; do [ -f "$a" ] && cat "$a"; done
exit "$(cat "$HOME/node-exit" 2>/dev/null || echo 0)"
'''


class LongTest(StandInVM):
    def setUp(self):
        super().setUp()
        os.chmod(self.write('bin/node', NODE), 0o755)
        self.write('code/wt/tests/long/long-film.test.ts', 'the long film\n')
        self.first = self.commit('a long test')
        self.env['KF_LONG_TESTS_DIR'] = f'{self.home}/notes/long-tests'

    def long_test(self, *argv):
        with tempfile.TemporaryFile('w+') as out, tempfile.TemporaryFile('w+') as err:
            code = subprocess.run([f'{HERE}/kf-long-test', *argv], env=self.env, cwd=self.wt, stdout=out, stderr=err,
                                  stdin=subprocess.DEVNULL, timeout=60).returncode
            out.seek(0), err.seek(0)
            return subprocess.CompletedProcess(argv, code, out.read(), err.read())

    def kept(self):
        """The kept output's files, and the text of the one there."""
        [log] = glob.glob(f'{self.home}/notes/long-tests/*.log')
        with open(log) as f:
            return os.path.basename(log), f.read()

    def test_a_long_test_runs_its_commits_file_in_the_vm_and_its_output_is_kept_here(self):
        run = self.long_test('long-film', 'HEAD')
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('node --import tsx --test --test-force-exit tests/long/long-film.test.ts in kf-remote\nthe long film\n',
                      run.stdout)
        name, text = self.kept()
        self.assertRegex(name, rf'^\d{{8}}T\d{{6}}Z-long-film-{self.first[:9]}\.log$')
        self.assertIn(f'# kf-long-test long-film, commit {self.first}', text)
        self.assertIn('the long film\n', text)
        self.assertIn('kf-remote-test: ', text, "kf-remote-test's own lines are kept too")
        self.assertTrue(text.endswith('# exit 0, ' + text.rsplit('# exit 0, ', 1)[1]))
        self.assertIn(f'its output: {self.home}/notes/long-tests/{name}', run.stderr)

    def test_a_failed_long_test_keeps_its_exit_code_and_output(self):
        self.write('vm/node-exit', '1\n')
        run = self.long_test('long-film', 'HEAD')
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertIn('\n# exit 1, ended ', self.kept()[1])

    def test_the_test_machine_off_is_75_and_nothing_runs_here(self):
        os.chmod(self.write('bin/ssh', '#!/bin/sh\nexit 255\n'), 0o755)
        run = self.long_test('long-film', 'HEAD')
        self.assertEqual(run.returncode, 75, run.stderr)
        self.assertNotIn('node ', run.stdout)

    def test_a_name_not_in_the_commit_or_a_wrong_call_is_2_and_runs_nothing(self):
        for argv in (('no-such-test', 'HEAD'), ('long-film', 'no-such-commit'), ('long-film',),
                     ('--probe', self.home, 'HEAD', 'echo')):
            with self.subTest(argv):
                run = self.long_test(*argv)
                self.assertEqual((run.returncode, run.stdout), (2, ''), run.stderr)
        self.assertFalse(os.path.exists(f'{self.vm}/ssh-asked'))

    def test_a_run_ends_well_when_its_script_changes_meanwhile(self):
        """A long run outlasts an edit of kf-long-test made in place (the same file written again, as an editor may)."""
        tools = f'{self.home}/tools'
        os.makedirs(tools)
        for name in ('kf-long-test', 'kf-remote-test'):
            with open(f'{HERE}/{name}') as f, open(f'{tools}/{name}', 'w') as out:
                out.write(f.read())
            os.chmod(f'{tools}/{name}', 0o755)
        self.write('code/wt/tests/long/long-film.test.ts', 'the long film\n')
        self.write('vm/node-exit', '1\n')
        script = f'{tools}/kf-long-test'
        os.chmod(self.write('bin/node', NODE.replace('exit "$(cat', f'{{ echo "# a longer first line"; cat {script}; }} > {script}.new; cat {script}.new > {script}\nexit "$(cat')), 0o755)
        code = subprocess.run([script, 'long-film', 'HEAD'], env=self.env, cwd=self.wt, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60)
        self.assertEqual(code.returncode, 1, code.stdout + code.stderr)
        self.assertIn('\n# exit 1, ended ', self.kept()[1])

    def test_without_arguments_it_lists_the_long_tests(self):
        run = self.long_test()
        self.assertEqual((run.returncode, run.stdout.splitlines()[1:]), (0, ['  long-film']), run.stderr)

    def test_a_probe_folder_runs_in_probe_on_top_of_the_commit_and_nothing_here_changes(self):
        probe = f'{self.home}/research/2026-12-08-tcl'
        self.write('research/2026-12-08-tcl/probe.mjs', 'the probe\n')
        os.chmod(self.write('research/2026-12-08-tcl/run.sh', 'echo "ran $1"; cat ../app.txt; exit 3\n'), 0o755)
        self.write('research/2026-12-08-tcl/sub/data.txt', 'data\n')
        before = [self.git('rev-parse', 'HEAD'), self.git('for-each-ref'), self.git('status', '--porcelain')]
        run = self.long_test('--probe', probe, 'HEAD', '--', './run.sh A && node probe.mjs')
        self.assertEqual(run.returncode, 3, run.stderr)
        self.assertEqual(run.stdout.splitlines()[-2:], ['ran A', 'one'])
        name, text = self.kept()
        self.assertRegex(name, r'-probe-2026-12-08-tcl-[0-9a-f]{9}\.log$')
        self.assertIn('ran A\none\n', text)
        self.assertEqual([self.git('rev-parse', 'HEAD'), self.git('for-each-ref'), self.git('status', '--porcelain')], before)
        files = self.long_test('--probe', probe, 'HEAD', '--', 'ls -R; cat sub/data.txt; node probe.mjs')
        self.assertEqual(files.returncode, 0, files.stderr)
        self.assertIn('data\nnode probe.mjs in probe\nthe probe\n', files.stdout)


if __name__ == '__main__':
    unittest.main()

"""Tests for tools/brain/fast_guard.py (fast local pre-push check)."""
import os
import io
import contextlib
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import fast_guard
from test_cleansearch import stand_in_home


class FastGuardTest(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-fastguard-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.repo = os.path.join(self.top, 'repo')
        self.home = os.path.join(self.top, 'home')
        os.makedirs(os.path.join(self.repo, 'tests', 'integration'))
        os.makedirs(os.path.join(self.repo, 'tests', 'unit'))
        os.makedirs(os.path.join(self.repo, 'tools', 'brain'))
        stand_in_home(self.home)
        self.enterContext(mock.patch.dict(os.environ, {'HOME': self.home}))

    def write(self, rel, text):
        p = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return rel

    def test_catches_mjs_syntax_error_and_cleansearch_ticket_or_adr_leak(self):
        bad_mjs = self.write('tests/integration/ui-broken.mjs', 'assert.equal(a,\nassert.equal(a, b);\n')
        bad_ts = self.write('tests/unit/leak.test.ts', "// See #1214 and ADR 0004\nexport const x = 1;\n")
        failures = fast_guard.run_checks(self.repo, [bad_mjs, bad_ts])
        joined = '\n'.join(failures)
        self.assertIn('node --check', joined)
        self.assertIn('#1214', joined)
        self.assertIn('ADR 0004', joined)

    def test_passes_clean_mjs_and_python_files(self):
        ok_mjs = self.write('tests/integration/ok.mjs', 'const x = 1;\nconsole.log(x);\n')
        ok_py = self.write('tools/brain/ok.py', 'x = 1\n')
        self.assertEqual(fast_guard.run_checks(self.repo, [ok_mjs, ok_py]), [])

    def test_catches_python_syntax_error(self):
        bad_py = self.write('tools/brain/bad.py', 'def broken(:\n    pass\n')
        failures = fast_guard.run_checks(self.repo, [bad_py])
        self.assertEqual(len(failures), 1)
        self.assertIn('py_compile', failures[0])

    def test_catches_python_lint_error_when_ruff_is_available_and_passes_once_clean(self):
        lint_py = self.write('tools/brain/lint_check.py', 'import os\nx = 1\n')
        if shutil.which('ruff'):
            failures = fast_guard.run_checks(self.repo, [lint_py])
            self.assertEqual(len(failures), 1, failures)
            self.assertIn('ruff', failures[0])
            self.assertIn('F401', failures[0])
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(fast_guard.main(['--repo', self.repo, '--files', lint_py]), 1)
            self.write('tools/brain/lint_check.py', 'x = 1\n')
            self.assertEqual(fast_guard.run_checks(self.repo, [lint_py]), [])
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(fast_guard.main(['--repo', self.repo, '--files', lint_py]), 0)
        else:
            calls = []

            def fake_run(argv, cwd):
                calls.append(list(argv))
                return 'ruff check failed:\nF401 unused import' if argv[:2] == ['ruff', 'check'] else None
            with mock.patch.object(shutil, 'which', return_value='/usr/bin/ruff'), \
                    mock.patch.object(fast_guard, '_run', side_effect=fake_run):
                failures = fast_guard.run_checks(self.repo, [lint_py])
            self.assertEqual(len(failures), 1)
            self.assertIn(['ruff', 'check', lint_py], calls)

    def test_skips_ruff_when_not_on_path(self):
        lint_py = self.write('tools/brain/lint_skip.py', 'import os\nx = 1\n')
        with mock.patch.object(fast_guard.shutil, 'which', return_value=None):
            self.assertEqual(fast_guard.run_checks(self.repo, [lint_py]), [])

    def test_run_combines_stdout_and_stderr_on_failure(self):
        done = subprocess.CompletedProcess(['ruff', 'check', 'x.py'], 1, stdout='x.py:1:8: F401 unused import', stderr='warning: deprecation')
        with mock.patch.object(subprocess, 'run', return_value=done):
            err = fast_guard._run(['ruff', 'check', 'x.py'], self.repo)
        self.assertIn('F401 unused import', err)
        self.assertIn('warning: deprecation', err)

    def ui_build_calls(self, files, failing=None):
        """Run run_checks with _run stubbed; returns (failures, argv lists that ran the UI build)."""
        calls = []

        def fake_run(argv, cwd):
            calls.append(list(argv))
            return failing if argv == fast_guard.UI_BUILD else None
        with mock.patch.object(fast_guard, '_run', side_effect=fake_run):
            failures = fast_guard.run_checks(self.repo, files)
        return failures, [c for c in calls if c == fast_guard.UI_BUILD]

    def test_a_changed_ui_file_runs_the_ui_build_and_its_failure_fails_the_guard(self):
        os.makedirs(os.path.join(self.repo, 'ui', 'node_modules'))
        ui = self.write('ui/src/App.tsx', 'export const x = 1;\n')
        self.assertEqual(fast_guard.UI_BUILD, ['npm', '--prefix', 'ui', 'run', 'build'])
        failures, builds = self.ui_build_calls([ui], failing='npm --prefix ui run build failed:\nerror TS6133')
        self.assertEqual(len(builds), 1)
        self.assertIn('TS6133', '\n'.join(failures))
        failures, builds = self.ui_build_calls([ui])
        self.assertEqual(len(builds), 1)
        self.assertNotIn('ui run build', '\n'.join(failures))

    def test_the_ui_build_is_skipped_without_ui_node_modules_or_a_changed_ui_file(self):
        ui = self.write('ui/src/App.tsx', 'export const x = 1;\n')
        other = self.write('tools/brain/ok.py', 'x = 1\n')
        self.assertEqual(self.ui_build_calls([ui])[1], [], 'ran with no ui/node_modules')
        os.makedirs(os.path.join(self.repo, 'ui', 'node_modules'))
        self.assertEqual(self.ui_build_calls([other])[1], [], 'ran with no ui/ file changed')
        not_ui = self.write('tests/unit/ui-thing.mjs', 'const x = 1;\n')
        self.assertEqual(self.ui_build_calls([not_ui])[1], [], 'ran for a file outside ui/')

    def stand_in_cargo(self, code=0):
        """A cargo in the stand-in home's ~/.cargo/bin, on no PATH, that writes down its folder, words and PATH."""
        folder = os.path.join(self.home, '.cargo', 'bin')
        os.makedirs(folder)
        self.asked = os.path.join(self.top, 'cargo-asked')
        with open(os.path.join(folder, 'cargo'), 'w') as f:
            f.write(f'#!/bin/sh\necho "$PWD|$*|$PATH" >> "{self.asked}"\necho "error[E0308]: mismatched types" >&2\nexit {code}\n')
        os.chmod(os.path.join(folder, 'cargo'), 0o755)
        self.enterContext(mock.patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}))
        return folder

    def cargo_runs(self):
        if not os.path.exists(self.asked):
            return []
        with open(self.asked) as f:
            return [line.rstrip('\n').split('|') for line in f]

    def test_a_changed_rust_file_runs_both_cargo_checks_with_the_home_cargo_folder_first_on_path(self):
        folder = self.stand_in_cargo()
        rs = self.write('distributor/rust/crates/reactor/src/main.rs', 'fn main() {}\n')
        self.assertEqual(fast_guard.run_checks(self.repo, [rs]), [])
        where = os.path.realpath(os.path.join(self.repo, 'distributor', 'rust'))
        path = f'{folder}:/usr/bin:/bin'
        self.assertEqual([[os.path.realpath(cwd), *rest] for cwd, *rest in self.cargo_runs()],
                         [[where, 'fmt --check', path], [where, 'check --workspace --tests', path]])

    def test_a_failing_cargo_check_fails_the_guard_and_says_why(self):
        self.stand_in_cargo(code=101)
        rs = self.write('distributor/rust/crates/reactor/src/main.rs', 'fn main() {}\n')
        failures = fast_guard.run_checks(self.repo, [rs])
        self.assertEqual([f.splitlines()[0] for f in failures],
                         ['cargo fmt --check failed:', 'cargo check --workspace --tests failed:'])
        self.assertIn('E0308', failures[1])

    def test_which_files_start_the_cargo_checks(self):
        for rel, want in (('distributor/rust/crates/nntp/src/lib.rs', True), ('distributor/rust/Cargo.lock', True),
                          ('distributor/rust/crates/reactor/Cargo.toml', True), ('distributor/rust/providers/eweka.toml', True),
                          ('distributor/rust/CONTRACT.md', False), ('distributor/internal/nntp/conn.go', False),
                          ('distributor/README.md', False), ('src/server.ts', False)):
            with self.subTest(rel):
                self.assertIs(fast_guard.rust_changed([rel]), want)
                self.assertIs(fast_guard.rust_changed([], [rel]), want, 'a deleted file counts as a changed one')
        self.stand_in_cargo()
        go = self.write('distributor/internal/nntp/conn.go', 'package nntp\n')
        self.assertEqual(fast_guard.run_checks(self.repo, [go]), [])
        self.assertEqual(self.cargo_runs(), [])

    def test_without_cargo_the_skipped_rust_checks_are_said(self):
        rs = self.write('distributor/rust/crates/reactor/src/main.rs', 'fn main() {}\n')
        out = io.StringIO()
        with mock.patch.object(fast_guard.shutil, 'which', return_value=None), contextlib.redirect_stdout(out):
            self.assertEqual(fast_guard.main(['--repo', self.repo, '--files', rs]), 0)
        self.assertIn('Rust checks skipped: no cargo', out.getvalue())


class FastGuardCommandTest(unittest.TestCase):
    """`npm run check:fast` as it runs: main() works out the changed files from git in a throwaway repo; the UI build is a stand-in."""

    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-fastguard-cmd-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.repo, home = os.path.join(self.top, 'repo'), os.path.join(self.top, 'home')
        stand_in_home(home)
        self.enterContext(mock.patch.dict(os.environ, {'HOME': home}))
        os.makedirs(os.path.join(self.repo, 'ui', 'src'))
        for rel in ('ui/src/old.ts', 'ui/src/app.ts'):
            with open(os.path.join(self.repo, rel), 'w') as f:
                f.write('export const x = 1;\n')
        self.git('init', '-q', '-b', 'main')
        self.git('add', '-A')
        self.git('commit', '-qm', 'base')
        self.base = self.git('rev-parse', 'HEAD')

    def git(self, *args):
        return subprocess.run(['git', '-C', self.repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                              capture_output=True, text=True, check=True).stdout.strip()

    def main(self):
        """(exit code, stdout, the UI builds asked for) of fast_guard.main on the throwaway repo."""
        builds, out = [], io.StringIO()

        def fake_run(argv, cwd):
            if argv == fast_guard.UI_BUILD:
                builds.append(cwd)
                return 'npm --prefix ui run build failed:\nerror TS2307: Cannot find module ./old'
            return None
        with mock.patch.object(fast_guard, '_run', side_effect=fake_run), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            code = fast_guard.main(['--repo', self.repo, '--base', self.base])
        return code, out.getvalue(), builds

    def test_a_ui_file_only_deleted_still_runs_the_ui_build(self):
        os.makedirs(os.path.join(self.repo, 'ui', 'node_modules'))
        self.git('rm', '-q', 'ui/src/old.ts')  # staged
        self.assertEqual(self.main()[::2], (1, [self.repo]))
        self.git('commit', '-qm', 'cleanup')  # committed
        self.assertEqual(self.main()[::2], (1, [self.repo]))

    def test_without_ui_node_modules_the_skipped_build_is_said(self):
        self.git('rm', '-q', 'ui/src/old.ts')
        code, out, builds = self.main()
        self.assertEqual((code, builds), (0, []))
        self.assertIn('UI build skipped: no ui/node_modules', out)


if __name__ == '__main__':
    unittest.main()

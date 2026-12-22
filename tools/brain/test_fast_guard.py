"""Tests for tools/brain/fast_guard.py (fast local pre-push check)."""
import os
import shutil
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


if __name__ == '__main__':
    unittest.main()

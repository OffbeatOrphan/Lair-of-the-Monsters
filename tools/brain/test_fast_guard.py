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


if __name__ == '__main__':
    unittest.main()

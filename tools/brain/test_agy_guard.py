"""Tests for tools/brain/agy_guard.py (Antigravity PreToolUse hook adapter for guard.py)."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import agy_guard


class AgyGuardTest(unittest.TestCase):
    def run_hook(self, payload):
        out = io.StringIO()
        with mock.patch('sys.stdin', io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
            code = agy_guard.main()
        self.assertEqual(code, 0)
        return json.loads(out.getvalue())

    def test_allows_safe_command_and_unmapped_tool(self):
        self.assertEqual(self.run_hook({'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'git status'}}, 'cwd': '/tmp'}), {})
        self.assertEqual(self.run_hook({'toolCall': {'name': 'update_steps', 'args': {}}, 'cwd': '/tmp'}), {})

    def test_denies_secret_read_and_force_push_and_question_box(self):
        secret = os.path.expanduser('~/kaijuflow-test/indexers.json')
        res = self.run_hook({'toolCall': {'name': 'read_file', 'args': {'Path': secret}}, 'cwd': '/tmp'})
        self.assertEqual(res.get('decision'), 'deny')
        self.assertIn('reason', res)

        res2 = self.run_hook({'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'git push --force origin feat'}}, 'cwd': '/tmp'})
        self.assertEqual(res2.get('decision'), 'deny')

        res3 = self.run_hook({'toolCall': {'name': 'ask_question', 'args': {'questions': []}}, 'cwd': '/tmp'})
        self.assertEqual(res3.get('decision'), 'deny')
        self.assertIn('question box', res3.get('reason', ''))

    def test_denies_secret_shell_read(self):
        res = self.run_hook({'toolCall': {'name': 'run_command', 'args': {'CommandLine': 'cat ~/kaijuflow-test/indexers.json'}}, 'cwd': '/tmp'})
        self.assertEqual(res.get('decision'), 'deny')


if __name__ == '__main__':
    unittest.main()

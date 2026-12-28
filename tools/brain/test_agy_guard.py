"""Tests for tools/brain/agy_guard.py (Antigravity PreToolUse hook adapter for guard.py)."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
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


class HookLineTest(unittest.TestCase):
    """The line in .agents/hooks.json, run by sh as Antigravity does, with a home folder that has no checkout."""

    def setUp(self):
        self.root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        with open(os.path.join(self.root, '.agents', 'hooks.json'), encoding='utf-8') as f:
            self.line = json.load(f)['kaiju-guard']['PreToolUse'][0]['hooks'][0]['command']
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home)

    def run_line(self, command, cwd, **env):
        call = {'toolCall': {'name': 'run_command', 'args': {'CommandLine': command}}, 'cwd': '/tmp'}
        done = subprocess.run(['/bin/sh', '-c', self.line], input=json.dumps(call), cwd=cwd, capture_output=True, text=True,
                              timeout=60, env={**os.environ, 'HOME': self.home, **env})
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_finds_the_guard_of_the_checkout_it_is_in(self):
        for cwd in (self.root, os.path.join(self.root, '.agents')):
            with self.subTest(cwd=cwd):
                self.assertEqual(self.run_line('git push --force origin feat', cwd).get('decision'), 'deny')
                self.assertEqual(self.run_line('git status', cwd), {})

    def test_refuses_when_there_is_no_guard(self):
        out = self.run_line('git status', self.home)
        self.assertEqual(out.get('decision'), 'deny')
        self.assertIn('guard', out['reason'])

    def test_refuses_when_the_guard_cannot_run(self):
        place = os.path.join(self.home, 'code', 'Lair-of-the-Monsters', 'tools', 'brain')
        os.makedirs(place)
        with open(os.path.join(place, 'agy_guard.py'), 'w', encoding='utf-8') as f:
            f.write('import no_such_module_here\n')
        self.assertEqual(self.run_line('git status', self.root).get('decision'), 'deny')


if __name__ == '__main__':
    unittest.main()

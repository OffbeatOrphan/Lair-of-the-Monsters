"""Tests for thinkpad.py (#1180): the notes brought up to date before a live check. Git is real, in throwaway repos; backup.sh is a
stand-in that says it was called.
    python3 -I -m unittest discover -s tools/brain -p 'test_thinkpad.py'
"""
import os
import subprocess
import unittest

import thinkpad
from test_settings import tempdir


class FreshenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempdir(self)
        self.hub, self.notes, self.called = (os.path.join(self.tmp, n) for n in ('hub', 'notes', 'called'))
        self.script = os.path.join(self.tmp, 'backup.sh')
        self.backup_says(0)
        subprocess.run(['git', 'init', '-q', '-b', 'main', self.hub], check=True)
        self.commit(self.hub, 'a')
        subprocess.run(['git', 'clone', '-q', self.hub, self.notes], check=True)

    def backup_says(self, code):
        with open(self.script, 'w') as f:
            f.write(f'#!/bin/sh\necho "$KF_NOTES" > {self.called}\necho "the same lines" >&2\nexit {code}\n')
        os.chmod(self.script, 0o755)

    def git(self, repo, *args):
        return subprocess.run(['git', '-C', repo, '-c', 'user.name=t', '-c', 'user.email=t@t', *args], check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, repo, name):
        with open(os.path.join(repo, name), 'w') as f:
            f.write(name)
        self.git(repo, 'add', '-A')
        self.git(repo, 'commit', '-q', '-m', name)

    def test_notes_behind_move_forward(self):
        self.commit(self.hub, 'b')
        self.assertIsNone(thinkpad.freshen(self.notes, self.script))
        self.assertTrue(os.path.exists(os.path.join(self.notes, 'b')))
        self.assertFalse(os.path.exists(self.called))

    def test_notes_that_went_another_way_are_merged_by_the_backup(self):
        self.commit(self.hub, 'b')
        self.commit(self.notes, 'c')
        self.assertIsNone(thinkpad.freshen(self.notes, self.script))
        with open(self.called) as f:
            self.assertEqual(f.read().strip(), self.notes)
        self.backup_says(1)
        self.assertEqual(thinkpad.freshen(self.notes, self.script), 'the same lines')

    def test_notes_that_cannot_be_brought_up_to_date_say_so(self):
        self.git(self.notes, 'switch', '-q', '-c', 'other')
        self.assertIn('not main', thinkpad.freshen(self.notes, self.script))
        self.git(self.notes, 'switch', '-q', 'main')
        self.git(self.notes, 'remote', 'set-url', 'origin', os.path.join(self.tmp, 'gone'))
        self.assertTrue(thinkpad.freshen(self.notes, self.script))
        self.assertTrue(thinkpad.freshen(os.path.join(self.tmp, 'nowhere'), self.script))


if __name__ == '__main__':
    unittest.main()

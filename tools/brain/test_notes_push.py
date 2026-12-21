"""Tests for tools/brain/notes_push.py (atomic, lock-safe, editor-free Lair-Notes sync)."""
import os
import shutil
import subprocess
import tempfile
import unittest

import notes_push


class NotesPushTest(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-notespush-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.remote = os.path.join(self.top, 'remote.git')
        self.a = os.path.join(self.top, 'clone-a')
        self.b = os.path.join(self.top, 'clone-b')
        self.git(self.top, 'init', '--bare', '-b', 'main', self.remote)
        self.git(self.top, 'clone', '-q', self.remote, self.a)
        self.git(self.a, 'checkout', '-q', '-b', 'main')
        self.cfg(self.a)
        with open(os.path.join(self.a, 'README.md'), 'w') as f:
            f.write('notes\n')
        self.git(self.a, 'add', 'README.md')
        self.git(self.a, 'commit', '-q', '-m', 'init')
        self.git(self.a, 'push', '-q', '-u', 'origin', 'main')
        self.git(self.top, 'clone', '-q', self.remote, self.b)
        self.cfg(self.b)

    def git(self, cwd, *args):
        return subprocess.run(['git', '-C', cwd, *args], capture_output=True, text=True, check=True).stdout.strip()

    def cfg(self, cwd):
        self.git(cwd, 'config', 'user.name', 'Test')
        self.git(cwd, 'config', 'user.email', 'test@example.com')

    def test_merges_concurrent_remote_push_without_editor_and_leaves_untracked_files_alone(self):
        # Clone B pushes a sibling file to remote first
        with open(os.path.join(self.b, 'other.md'), 'w') as f:
            f.write('from b\n')
        self.git(self.b, 'add', 'other.md')
        self.git(self.b, 'commit', '-q', '-m', 'b change')
        self.git(self.b, 'push', '-q', 'origin', 'main')

        # Clone A has an unrelated dirty file AND its own report file, with GIT_EDITOR=false
        with open(os.path.join(self.a, 'stray.md'), 'w') as f:
            f.write('do not commit\n')
        with open(os.path.join(self.a, 'mine.md'), 'w') as f:
            f.write('from a\n')

        old_editor = os.environ.get('GIT_EDITOR')
        os.environ['GIT_EDITOR'] = 'false'
        try:
            head, committed = notes_push.sync(self.a, 'add mine', ['mine.md'])
        finally:
            if old_editor is None:
                os.environ.pop('GIT_EDITOR', None)
            else:
                os.environ['GIT_EDITOR'] = old_editor

        self.assertTrue(committed)
        self.assertTrue(head)
        # Remote has both mine.md and other.md, and does NOT have stray.md
        self.git(self.b, 'pull', '-q', '--ff-only')
        self.assertTrue(os.path.exists(os.path.join(self.b, 'mine.md')))
        self.assertTrue(os.path.exists(os.path.join(self.b, 'other.md')))
        self.assertFalse(os.path.exists(os.path.join(self.b, 'stray.md')))
        self.assertIn('?? stray.md', self.git(self.a, 'status', '--porcelain'))

    def test_refuses_path_outside_notes_repo(self):
        with self.assertRaises(notes_push.GitError):
            notes_push.sync(self.a, 'bad', ['/tmp/outside.md'], push_remote=False)


if __name__ == '__main__':
    unittest.main()

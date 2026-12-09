"""The line in DEVELOPING.md the owner pastes to tag a Version (spec #554)."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class OwnersTagLineTest(unittest.TestCase):
    """DEVELOPING.md's line the owner pastes to tag a Version (#554 second review, r2max 10): run in bash with stand-ins
    for `git`, `gh` and `ck-owner`, it tags and pushes only when GitHub has no Release of the number or only a draft, so it never
    moves a published Version's tag."""

    def setUp(self):
        with open(os.path.join(HERE, '..', '..', 'DEVELOPING.md')) as f:
            text = f.read()
        block = re.search(r'\*\*The owner tags it\.\*\*.*?```sh\n(.*?)\n\s*```', text, re.S)
        self.assertIsNotNone(block)
        self.line = block.group(1).strip()
        self.assertEqual(len(self.line.splitlines()), 1, 'one line the owner can paste')
        self.bin = tempfile.mkdtemp(prefix='tagline-')
        self.addCleanup(shutil.rmtree, self.bin, True)
        self.log = os.path.join(self.bin, 'calls')
        with open(os.path.join(self.bin, 'ck-owner'), 'w') as f:
            f.write(f'#!/bin/sh\necho "ck-owner $*" >> "{self.log}"\nexec "$@"\n')  # the owner's key, for that one command
        os.chmod(os.path.join(self.bin, 'ck-owner'), 0o755)
        for name in ('git', 'gh'):
            with open(os.path.join(self.bin, name), 'w') as f:
                f.write(f'#!/bin/sh\necho "{name} $*" >> "{self.log}"\n'
                        + ('[ -n "$GH_ERR" ] && { echo "$GH_ERR" >&2; exit 1; }\n[ -n "$GH_OUT" ] && echo "$GH_OUT"\n'
                           if name == 'gh' else '') + 'exit 0\n')
            os.chmod(os.path.join(self.bin, name), 0o755)

    def run_line(self, out='', err=''):
        env = {'PATH': f"{self.bin}:{os.environ['PATH']}", 'GH_OUT': out, 'GH_ERR': err}
        r = subprocess.run(['bash', '-c', self.line], capture_output=True, text=True, env=env)
        with open(self.log) as f:
            return [c for c in f.read().splitlines() if c.startswith(('git ', 'ck-owner ')) and c != 'git fetch origin'], r.stdout + r.stderr

    def test_no_release_or_a_draft_is_tagged_and_pushed(self):
        for out, err in (('true', ''), ('', 'release not found')):
            open(self.log, 'w').close()
            calls, said = self.run_line(out, err)
            self.assertEqual(calls, ['git tag -f v0.1.0 origin/main', 'ck-owner git push -f origin refs/tags/v0.1.0', 'git push -f origin refs/tags/v0.1.0'],
                             (out, err, said))  # the push with the owner's own key: the agents' key cannot write there

    def test_a_published_number_or_an_unknown_answer_tags_nothing(self):
        for out, err in (('false', ''), ('', 'HTTP 401: Bad credentials'), ('', 'error connecting to api.github.com')):
            open(self.log, 'w').close()
            calls, said = self.run_line(out, err)
            self.assertEqual(calls, [], (out, err))
            self.assertIn('Not tagged', said)

"""The line in DEVELOPING.md the owner pastes to tag a Version (spec #554)."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


class WayInTest(unittest.TestCase):
    """DEVELOPING.md's lines that bring the copy into the public repo, whose main takes only a commit with its six tests passed,
    and whose drafts only the owner's key sees."""

    def setUp(self):
        with open(os.path.join(HERE, '..', '..', 'DEVELOPING.md')) as f:
            self.made = f.read().split('\n## How a Version is made\n')[1].split('\n## ')[0]

    def test_a_branch_then_a_pull_request_then_the_same_commit_to_main(self):
        self.assertIn('**The way in', self.made)
        way = self.made.split('**The way in')[1].split('**The owner tags it.**')[0]
        clone = 'git -C ~/code/Codename-Kaiju push origin '
        self.assertEqual([line.split(' --title')[0] for line in re.findall(r'^\s*! ck-owner (.*)$', way, re.M)], [
            clone + 'main:version-0.1.0',
            'gh pr create -R OffbeatOrphan/Codename-Kaiju --base main --head version-0.1.0',
            clone + 'main',
            clone + '--delete version-0.1.0'])

    def test_each_command_on_a_draft_has_the_owners_key(self):
        for command in (r'python3 -I tools/brain/signversion\.py (?:search )?\d', r'python3 -I \S*versiontest\.py \d', r'gh release edit'):
            before = re.findall(rf'(\S+) {command}|[`(]{command}', self.made)
            self.assertTrue(before, command)
            self.assertEqual({word.strip('`(') for word in before}, {'ck-owner'}, command)

    def test_the_words_on_the_draft_are_changed_in_its_own_text(self):
        """release/notes/ holds two marks where the draft has its install and removal lines, so that file never goes on it."""
        step = self.made.split('**The owner reads the notes and publishes.**')[1]
        taken = re.search(r'ck-owner gh release view v0\.1\.0 -R OffbeatOrphan/Codename-Kaiju --json body --jq \.body > (\S+?)`', step)
        self.assertIsNotNone(taken)
        self.assertIn(f'--notes-file {taken.group(1)}`', step[taken.end():])

    def test_a_copy_made_again_is_looked_at_again_and_a_find_takes_the_branch_away(self):
        way = self.made.split('**The way in')[1].split('**The owner tags it.**')[0]
        again = next(p for p in way.split('\n\n') if 'push -f' in p)
        self.assertIn('`python3 -I tools/brain/lookout.py` again', again)
        find = next(p for p in way.split('\n') if 'With a find' in p)
        self.assertIn('line 4', find)
        self.assertIn('closes the pull request', find)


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

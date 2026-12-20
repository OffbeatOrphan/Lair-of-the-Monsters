"""Tests for thinkpad.py (#1180): a live check started and read on the ThinkPad, and the notes brought up to date before one. Git is
real, in throwaway repos; ssh is a stand-in program that runs the command here or loses the connection, backup.sh and batchrun.py
stand-ins that say what they were asked. No test reaches the real ThinkPad.
    python3 -I -m unittest discover -s tools/brain -p 'test_thinkpad.py'
"""
import json
import os
import subprocess
import unittest
from unittest import mock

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


SSH = """#!/bin/sh
echo "$@" >> "$HOME/ssh-asked"
[ -e "$HOME/lost" ] && { echo "ssh: connect to host 10.0.0.9 port 22: No route to host" >&2; exit 255; }
while [ "$1" != me@10.0.0.9 ]; do shift; done
shift
cd "$HOME" && exec sh -c "$*"
"""
BATCHRUN = """import json, sys
print(*sys.argv[1:], file=open('asked', 'a'))
said = json.load(open('says'))
print(said['out'])
sys.stderr.write(said.get('err', ''))
sys.exit(said['code'])
"""


class ThinkPadTest(unittest.TestCase):
    """A home folder with a checkout `kf` in it; `ssh` on the PATH leads to it."""

    def setUp(self):
        self.home = tempdir(self)
        self.checkout, bins = os.path.join(self.home, 'kf'), os.path.join(self.home, 'bin')
        os.makedirs(os.path.join(self.checkout, 'tools', 'brain'))
        os.makedirs(bins)
        for path, text in ((os.path.join(bins, 'ssh'), SSH), (os.path.join(self.checkout, 'tools/brain/batchrun.py'), BATCHRUN)):
            with open(path, 'w') as f:
                f.write(text)
            os.chmod(path, 0o755)
        patch = mock.patch.dict(os.environ, {'HOME': self.home, 'PATH': f"{bins}:{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)
        self.pad = self.settings()

    def settings(self, at='dell', **more):
        path = os.path.join(self.home, 'thinkpad.json')
        with open(path, 'w') as f:
            json.dump({'login': 'me@10.0.0.9', 'key': '~/.ssh/k', 'hostname': 'Brain', 'checkout': 'kf', **more}, f)
        os.chmod(path, 0o600)
        return thinkpad.ThinkPad(path, hostname=lambda: at)

    def says(self, out, code=0, err=''):
        with open(os.path.join(self.checkout, 'says'), 'w') as f:
            json.dump({'out': out, 'code': code, 'err': err}, f)

    def read(self, *path):
        try:
            with open(os.path.join(self.home, *path)) as f:
                return f.read()
        except FileNotFoundError:
            return ''

    def lose(self):
        with open(os.path.join(self.home, 'lost'), 'w'):
            pass

    def test_a_check_is_started_and_read_over_ssh_and_on_the_thinkpad_itself_without(self):
        for at, over_ssh in (('dell', True), ('brain', False)):
            with self.subTest(at):
                pad = self.settings(at)
                self.says('{"job": "j-1", "log": "x"}')
                self.assertEqual(pad.start(12), 'j-1')
                self.says('{"job": "j-1", "state": "running"}')
                self.assertEqual(pad.job('j-1')['state'], 'running')
                self.assertEqual(self.read('kf', 'asked'), 'start --pr 12\njob j-1\n')
                self.assertEqual('me@10.0.0.9' in self.read('ssh-asked'), over_ssh)
                for f in ('kf/asked', 'ssh-asked'):
                    if os.path.exists(os.path.join(self.home, f)):
                        os.remove(os.path.join(self.home, f))

    def test_a_lost_connection_is_no_answer_and_never_names_the_address(self):
        self.says('{"job": "j-1", "state": "ended"}')
        self.lose()
        for ask in (lambda: self.pad.start(12), lambda: self.pad.job('j-1')):
            with self.assertRaises(thinkpad.NoAnswer) as e:
                ask()
            self.assertNotIn('10.0.0.9', str(e.exception))
        self.assertNotIn('10.0.0.9', self.pad.fetch_copies(self.checkout))

        def slow(*_, **kw):
            raise subprocess.TimeoutExpired('ssh', kw['timeout'])
        for at in ('dell', 'brain'):
            pad = self.settings(at)
            pad.run = slow
            with self.assertRaisesRegex(thinkpad.NoAnswer, 'gave no answer within 300 seconds') as e:
                pad.job('j-1')
            self.assertNotIn('Expired', str(e.exception))

    def test_a_refusal_and_an_answer_nobody_knows_are_said(self):
        for out, code, err, words in (('kf is on a branch: nothing was started.', 1, '', 'is on a branch'), ('', 2, "can't open file", "can't open file"), ('', 137, '', 'exit 137'),
                                      ('no JSON', 0, '', 'no JSON'), ('{"job": null}', 0, '', 'null'), ('[]', 0, '', '[]')):
            with self.subTest(out=out):
                self.says(out, code, err)
                with self.assertRaisesRegex(thinkpad.Trouble, words.replace('[', r'\[')) as e:
                    self.pad.start(12)
                self.assertEqual(isinstance(e.exception, thinkpad.NotStarted), code in (1, 2))  # else one may have started
        self.says('{"job": "another", "state": "ended", "ended": {"code": 0}}')
        with self.assertRaises(thinkpad.Trouble):
            self.pad.job('j-1')

    def test_a_run_nobody_knows_is_told_as_such(self):
        self.says('{"job": "j-1", "state": "unknown"}', 1)
        self.assertEqual(self.pad.job('j-1')['state'], 'unknown')

    def test_without_its_settings_it_says_which_file_is_missing(self):
        for make in (lambda: thinkpad.ThinkPad(os.path.join(self.home, 'none.json')), lambda: self.settings(login=''), lambda: self.settings(key=None)):
            with self.assertRaisesRegex(thinkpad.Trouble, 'json does not say how to reach'):
                make()

    def test_its_settings_are_outside_the_notes_and_only_the_owners_to_read(self):
        self.assertTrue(thinkpad.SETTINGS.endswith('/.config/codename-kaiju/thinkpad.json'), thinkpad.SETTINGS)
        with self.assertRaises(thinkpad.Trouble) as missing:
            thinkpad.ThinkPad(os.path.join(self.home, 'none.json'))
        for word in ('"login"', '"key"', '"hostname"', '"checkout"', 'chmod 600', 'never in the notes'):
            self.assertIn(word, str(missing.exception))
        self.settings()
        path = os.path.join(self.home, 'thinkpad.json')
        for mode in (0o640, 0o604):
            os.chmod(path, mode)
            with self.assertRaisesRegex(thinkpad.Trouble, 'others can read it'):
                thinkpad.ThinkPad(path)

    def test_the_copies_a_check_played_are_brought_here(self):
        mine = os.path.join(self.home, 'mine')
        for repo in (self.checkout, mine):
            subprocess.run(['git', 'init', '-q', '-b', 'main', repo], check=True)
        subprocess.run(['git', '-C', self.checkout, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'a'], check=True)
        sha = subprocess.check_output(['git', '-C', self.checkout, 'rev-parse', 'HEAD'], text=True).strip()
        subprocess.run(['git', '-C', self.checkout, 'update-ref', f'refs/kf-batch/{sha}', sha], check=True)
        for at in ('dell', 'brain'):
            with self.subTest(at):
                self.assertIsNone(self.settings(at).fetch_copies(mine))
                self.assertEqual(subprocess.check_output(['git', '-C', mine, 'rev-parse', f'refs/kf-batch/{sha}'], text=True).strip(), sha)
                subprocess.run(['git', '-C', mine, 'update-ref', '-d', f'refs/kf-batch/{sha}'], check=True)


if __name__ == '__main__':
    unittest.main()

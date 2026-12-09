"""Tests for `kf-sign` (#703, spec #574, "The signature"): the owner's keys, and the signature on a Version's draft.

The command runs as the owner runs it: in a terminal (a pty), with the password typed at its question. Around it: a
throwaway home folder, a copy of the tools whose rescue.py holds the test's keys, and a `gh` standing in for GitHub that
keeps a Release as a folder. Every key and password here is a throwaway.
    python3 -I -m unittest discover -s tools/brain -p 'test_signversion.py'
"""
import hashlib
import json
import os
import pty
import re
import select
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(REPO, 'release'), os.path.join(REPO, 'installer')]
import rescue  # noqa: E402
import test_signature  # noqa: E402  its throwaway keys
import versionfile  # noqa: E402

MAIN, SPARE = 'correct horse battery staple', 'another four words here'  # throwaway passwords
QUESTION = re.compile(rb"(?:New|The same|key's) password: ")
# `gh`, as kf-sign uses it: a Release is the folder $GH_RELEASES/<tag>, a draft while it holds the file `.draft`.
GH = '''#!/usr/bin/python3 -I
import json, os, shutil, sys
args = sys.argv[1:]
with open(os.path.join(os.environ['GH_RELEASES'], 'calls'), 'a') as f:
    f.write(json.dumps(args) + '\\n')
assert args[args.index('--repo') + 1] == 'ReyesPascal/KaijuFlow', args
folder = os.path.join(os.environ['GH_RELEASES'], args[2])
if not os.path.isdir(folder):
    sys.exit('release not found')
if args[:2] == ['release', 'view']:
    assert args[args.index('--json') + 1] == 'isDraft', args
    print(json.dumps({'isDraft': os.path.exists(os.path.join(folder, '.draft'))}))
elif args[:2] == ['release', 'download']:
    name = args[args.index('--pattern') + 1]
    if not os.path.exists(os.path.join(folder, name)):
        sys.exit('no assets match the file pattern')
    shutil.copyfile(os.path.join(folder, name), os.path.join(args[args.index('--dir') + 1], name))
elif args[:2] == ['release', 'upload']:
    assert '--clobber' in args, args
    if os.path.exists(os.path.join(os.environ['GH_RELEASES'], 'no-upload')):
        sys.exit('HTTP 502')
    shutil.copy(args[3], folder)
else:
    sys.exit(f'a gh command the stand-in does not know: {args}')
'''


class SignCase(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-signversion-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home, self.releases = self.path('home'), self.path('releases')
        self.keys = os.path.join(self.home, 'kaijuflow-test', 'signing-keys')
        for folder in (self.home, self.releases, self.path('bin'), self.path('repo/tools/brain'), self.path('repo/installer'), self.path('repo/release')):
            os.makedirs(folder)
        shutil.copy(os.path.join(REPO, 'release', 'versionfile.py'), self.path('repo/release'))
        for name in ('kf-sign', 'signversion.py'):
            shutil.copy(os.path.join(HERE, name), self.path('repo/tools/brain'))
        self.put_keys_in()
        with open(self.path('bin/gh'), 'w') as f:
            f.write(GH)
        os.chmod(self.path('bin/gh'), 0o755)
        self.env = {'HOME': self.home, 'PATH': self.path('bin') + ':/usr/bin:/bin', 'GH_RELEASES': self.releases,
                    'LANG': 'C.UTF-8'}

    def path(self, name):
        return os.path.join(self.top, name)

    def put_keys_in(self, *keys):
        with open(self.path('repo/installer/rescue.py'), 'w') as f:
            f.write(test_signature.rescue_program(*keys))

    def locked_key(self, which, password):
        """A key file as `kf-sign make` leaves it, but locked the quick way: its public line."""
        key = test_signature.ThrowawayKey()
        os.makedirs(self.keys, exist_ok=True)
        subprocess.run(['openssl', 'pkcs8', '-topk8', '-scrypt', '-passout', 'pass:' + password, '-out',
                        os.path.join(self.keys, f'kaijuflow-{which}.key')], input=key.private, check=True)
        return key.public

    def key_files(self):
        found = {}
        for name in os.listdir(self.keys):
            with open(os.path.join(self.keys, name)) as f:
                found[name] = f.read()
        return found

    def sign(self, *args, typed=(), **env):
        """(exit code, all the terminal showed) of `kf-sign <args>`, with each of `typed` typed at the next question for a
        password; None is Ctrl+C."""
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.chdir('/')
                os.execve(self.path('repo/tools/brain/kf-sign'), ['kf-sign', *args], {**self.env, **env})
            finally:
                os._exit(127)
        shown, answered, typed, until = b'', 0, list(typed), time.monotonic() + 60
        try:
            while True:
                if not select.select([terminal], [], [], max(0, until - time.monotonic()))[0]:
                    os.kill(pid, 9)
                    self.fail(f'kf-sign still waits: {shown.decode()}')
                try:
                    more = os.read(terminal, 4096)
                except OSError:  # Linux: the other end is closed
                    break
                if not more:
                    break
                shown += more
                while typed and len(QUESTION.findall(shown)) > answered:
                    answered += 1
                    word = typed.pop(0)
                    os.write(terminal, b'\x03' if word is None else word.encode() + b'\n')
        finally:
            os.close(terminal)
            code = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
        self.assertNotIn(b'Traceback', shown)
        self.assertEqual(typed, [], shown.decode())
        for word in (MAIN, SPARE):
            self.assertNotIn(word.encode(), shown, 'a password showed on the screen')
        return code, ' '.join(shown.decode().split())


class MakeTest(SignCase):
    """`kf-sign make main` and `kf-sign make spare`."""

    def test_both_keys_are_made_locked_and_their_signatures_accepted(self):
        for which, password in (('main', MAIN), ('spare', SPARE)):
            code, said = self.sign('make', which, typed=[password, password])
            self.assertEqual(code, 0, said)
            key = os.path.join(self.keys, f'kaijuflow-{which}.key')
            self.assertIn(key, said)
            self.assertIn('cloud', said)
            with open(key) as f:
                self.assertTrue(f.read().startswith('-----BEGIN ENCRYPTED PRIVATE KEY-----'))
            self.assertEqual(stat.S_IMODE(os.stat(key).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.keys).st_mode), 0o700)
        self.assertEqual(sorted(os.listdir(self.keys)), ['kaijuflow-main.key', 'kaijuflow-main.public',
                                                         'kaijuflow-spare.key', 'kaijuflow-spare.public'])
        # the lines a session reads, with no terminal and from inside Claude Code
        r = subprocess.run([self.path('repo/tools/brain/kf-sign'), 'public'], env={**self.env, 'CLAUDECODE': '1'},
                           capture_output=True, text=True, start_new_session=True)
        self.assertEqual(r.returncode, 0, r)
        lines = dict(line.split(': ') for line in r.stdout.splitlines())
        self.assertEqual(sorted(lines), ['main', 'spare'])
        for which, password in (('main', MAIN), ('spare', SPARE)):
            with open(self.path('data'), 'wb') as f:
                f.write(b'some bytes')
            signature = subprocess.run(['openssl', 'pkeyutl', '-sign', '-rawin', '-inkey',
                                        os.path.join(self.keys, f'kaijuflow-{which}.key'), '-passin', 'pass:' + password,
                                        '-in', self.path('data')], check=True, capture_output=True).stdout
            self.assertTrue(rescue.signed(b'some bytes', signature, [lines[which]]))

    def test_a_key_already_made_is_never_replaced(self):
        """Also when its file was moved away to the cloud and only the public line is left."""
        self.locked_key('main', MAIN)
        with open(os.path.join(self.keys, 'kaijuflow-spare.public'), 'w') as f:
            f.write('a line\n')
        before = self.key_files()
        for which in ('main', 'spare'):
            code, said = self.sign('make', which)
            self.assertEqual(code, 1, said)
            self.assertIn('already', said)
        self.assertEqual(self.key_files(), before)

    def test_a_short_a_mistyped_or_the_other_keys_password_is_asked_again(self):
        self.locked_key('main', MAIN)
        code, said = self.sign('make', 'spare', typed=['short', SPARE, SPARE + 'x', MAIN, MAIN, SPARE, SPARE])
        self.assertEqual(code, 0, said)
        self.assertIn('too short', said)
        self.assertIn('not the same', said)
        self.assertIn("main key's password", said)

    def test_stopping_halfway_makes_nothing(self):
        code, said = self.sign('make', 'main', typed=[MAIN, None])
        self.assertEqual(code, 1, said)
        self.assertIn('Stopped. Nothing was changed.', said)
        self.assertFalse(os.path.exists(self.keys) and os.listdir(self.keys))


class PlaceTest(SignCase):
    """A password is only ever typed in a terminal of the owner's own, never in a chat."""

    def test_inside_claude_code_or_without_a_terminal_nothing_is_asked(self):
        self.locked_key('main', MAIN)
        for args in (['make', 'spare'], ['0.1.1']):
            code, said = self.sign(*args, CLAUDECODE='1')
            self.assertEqual(code, 1, said)
            self.assertIn('terminal window of your own', said)
            r = subprocess.run([self.path('repo/tools/brain/kf-sign'), *args], env=self.env, input=MAIN + '\n' + MAIN + '\n',
                               capture_output=True, text=True, start_new_session=True)
            self.assertEqual(r.returncode, 1, r)
            self.assertIn('terminal window of your own', r.stderr)
        self.assertEqual(os.listdir(self.keys), ['kaijuflow-main.key'])
        self.assertEqual(os.listdir(self.releases), [])

    def test_anything_else_shows_the_commands(self):
        for args in ([], ['make'], ['make', 'third'], ['v0.1'], ['0.1.1', 'other'], ['--help']):
            code, said = self.sign(*args)
            self.assertEqual(code, 2, said)
            self.assertIn('kf-sign make main', said)


class VersionTest(SignCase):
    """`kf-sign <number>`, between GitHub's build and the publish."""

    def setUp(self):
        super().setUp()
        self.put_keys_in(self.locked_key('main', MAIN), self.locked_key('spare', SPARE))

    def release(self, number, draft=True, names=None):
        """A Release of `number` as the publishing workflow leaves it: its folder."""
        folder = os.path.join(self.releases, 'v' + number)
        os.makedirs(folder)
        if draft:
            open(os.path.join(folder, '.draft'), 'w').close()
        with open(os.path.join(folder, versionfile.FILE), 'w') as f:
            json.dump({'version': names or number, 'commit': 'c' * 40, 'kaijuflow': versionfile.IMAGE + '@sha256:' + 'a' * 64,
                       'altmount': 'ghcr.io/kipsilabs/altmount@sha256:' + 'b' * 64, 'later': 'é'}, f, ensure_ascii=False)
            f.write('\r\n')  # signed byte for byte, whatever it holds
        return folder

    def kept(self, number):
        return os.path.join(self.home, '.local', 'share', 'kaijuflow-signed', 'v' + number)

    def right(self, version_folder, signature_folder):
        """Whether the laptop's own check finds the signature right."""
        return subprocess.run([sys.executable, '-I', self.path('repo/installer/rescue.py'), 'check',
                               os.path.join(version_folder, versionfile.FILE),
                               os.path.join(signature_folder, versionfile.FILE + '.sig')]).returncode == 0

    def test_a_versions_signature_stays_on_brain(self):
        draft = self.release('0.1.1')
        for number in ('0.1.1', 'v0.1.1'):  # a second signing replaces the first
            code, said = self.sign(number, typed=[MAIN])
            self.assertEqual(code, 0, said)
            self.assertIn('KaijuFlow 0.1.1', said)
            self.assertIn('ccccccc', said)
            self.assertTrue(self.right(draft, self.kept('0.1.1')))
            self.assertTrue(self.right(self.kept('0.1.1'), self.kept('0.1.1')))
            self.assertEqual(sorted(os.listdir(draft)), ['.draft', versionfile.FILE])

    def attach(self, number):
        """What `signversion.attach(number)`, the only way a kept signature gets on a draft, says: '' when it did it."""
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import signversion\n'
                'try: signversion.attach(sys.argv[2])\nexcept signversion.Stop as e: print(e)')
        return subprocess.run([sys.executable, '-I', '-c', code, self.path('repo/tools/brain'), number], env=self.env,
                              check=True, capture_output=True, text=True).stdout

    def test_a_versions_signature_is_attached_only_after_the_blank_machines_test_of_that_draft(self):
        """#707: the hold. A pass counts for the Version file it was made with, and no other."""
        draft = self.release('0.1.1')
        self.assertIn('not signed yet', self.attach('0.1.1'))
        self.assertEqual(self.sign('0.1.1', typed=[MAIN])[0], 0)
        with open(os.path.join(draft, versionfile.FILE), 'rb') as f:
            right = 'sha256:' + hashlib.sha256(f.read()).hexdigest()
        for record in (None, 'not json', '[]', json.dumps({'versionFile': 'sha256:' + 'd' * 64, 'done': True}),
                       json.dumps({'versionFile': right, 'passed': ['the update from 0.1.0'], 'done': False})):
            if record is not None:
                with open(os.path.join(self.kept('0.1.1'), 'tested.json'), 'w') as f:
                    f.write(record)
            self.assertIn('blank machine', self.attach('0.1.1'), record)
            self.assertEqual(sorted(os.listdir(draft)), ['.draft', versionfile.FILE])
        with open(os.path.join(self.kept('0.1.1'), 'tested.json'), 'w') as f:
            json.dump({'versionFile': right, 'passed': [], 'done': True}, f)
        self.assertEqual(self.attach('0.1.1'), '')
        self.assertTrue(self.right(draft, draft))

    def test_a_test_versions_signature_goes_on_its_draft_at_once(self):
        draft = self.release('0.1.1-test.1')
        code, said = self.sign('0.1.1-test.1', typed=[MAIN])
        self.assertEqual(code, 0, said)
        self.assertTrue(self.right(draft, draft))

    def test_a_signature_github_does_not_take_is_said(self):
        draft = self.release('0.1.1-test.1')
        open(os.path.join(self.releases, 'no-upload'), 'w').close()
        code, said = self.sign('0.1.1-test.1', typed=[MAIN])
        self.assertEqual(code, 1, said)
        self.assertIn('HTTP 502', said)
        self.assertNotIn('Nothing was changed', said)
        self.assertEqual(sorted(os.listdir(draft)), ['.draft', versionfile.FILE])

    def test_the_spare_key_signs_too(self):
        draft = self.release('0.1.1')
        code, said = self.sign('0.1.1', 'spare', typed=[SPARE])
        self.assertEqual(code, 0, said)
        self.assertTrue(self.right(draft, self.kept('0.1.1')))

    def test_a_wrong_password_is_asked_three_times(self):
        draft = self.release('0.1.1')
        code, said = self.sign('0.1.1', typed=['wrong', MAIN])
        self.assertEqual(code, 0, said)
        shutil.rmtree(self.kept('0.1.1'))
        code, said = self.sign('0.1.1', typed=['wrong', '', SPARE])
        self.assertEqual(code, 1, said)
        self.assertIn('kf-sign 0.1.1 spare', said)
        self.assertFalse(os.path.exists(self.kept('0.1.1')))
        self.assertEqual(sorted(os.listdir(draft)), ['.draft', versionfile.FILE])

    def test_a_key_laptops_do_not_know_signs_nothing(self):
        self.release('0.1.1-test.1')
        self.put_keys_in(test_signature.ThrowawayKey().public)
        code, said = self.sign('0.1.1-test.1', typed=[MAIN])
        self.assertEqual(code, 1, said)
        self.assertIn('does not know this key', said)
        self.assertFalse(os.path.exists(self.kept('0.1.1-test.1')))

    def test_what_is_not_a_draft_of_that_version_is_refused_before_the_password(self):
        self.release('0.1.1', draft=False)
        self.release('0.1.2', names='0.1.3')
        os.remove(os.path.join(self.release('0.1.4'), versionfile.FILE))
        for number, words in (('0.1.1', 'already published'), ('0.1.2', 'it names Version 0.1.3'),
                              ('0.1.4', 'no assets match'), ('0.1.5', 'release not found')):
            code, said = self.sign(number)
            self.assertEqual(code, 1, said)
            self.assertIn(words, said)
            self.assertIn('Nothing was changed.', said)

    def test_a_missing_key_file_is_said_before_the_password(self):
        self.release('0.1.1')
        os.remove(os.path.join(self.keys, 'kaijuflow-main.key'))
        code, said = self.sign('0.1.1')
        self.assertEqual(code, 1, said)
        self.assertIn('cloud', said)


if __name__ == '__main__':
    unittest.main()

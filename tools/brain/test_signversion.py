"""Tests for `signversion.py` (#703, spec #574, "The signature"): the owner's keys, and the signature on a Version's draft.

The command runs as the owner runs it: in a terminal (a pty), with the password typed at its question. Around it: a
throwaway home folder, a copy of the tools whose rescue.py holds the test's keys, and a `gh` standing in for GitHub that
keeps a Release as a folder, a `docker` whose registry is a folder, and a made-up owner and word list for the clean test
(#754). Every key and password here is a throwaway.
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
sys.path[:0] = [HERE, os.path.join(REPO, 'release'), os.path.join(REPO, 'installer')]
import cleansearch  # noqa: E402
import publishversion  # noqa: E402  the publishing workflow's own making of a Version's compose file
import rescue  # noqa: E402
import test_signature  # noqa: E402  its throwaway keys
import versionfile  # noqa: E402
from test_cleansearch import KEY, MADE_UP_LIST, stand_in_home, stand_in_search, tar  # noqa: E402
from test_freshfolder import up_to_date  # noqa: E402

MAIN, SPARE = 'correct horse battery staple', 'another four words here'  # throwaway passwords
QUESTION = re.compile(rb"(?:New|The same|key's) password: ")
# `gh`, as signversion.py uses it: a Release is the folder $GH_RELEASES/<tag>, a draft while it holds the file `.draft`.
GH = '''#!/usr/bin/python3 -I
import json, os, shutil, sys
args = sys.argv[1:]
with open(os.path.join(os.environ['GH_RELEASES'], 'calls'), 'a') as f:
    f.write(json.dumps(args) + '\\n')
assert args[args.index('--repo') + 1] == 'OffbeatOrphan/Codename-Kaiju', args
if args[:2] == ['release', 'list']:  # newest first; without the key a draft is not among them
    tops = [os.path.join(os.environ['GH_RELEASES'], n) for n in os.listdir(os.environ['GH_RELEASES']) if n[0] == 'v']
    all_ = [{'tagName': os.path.basename(t), 'isDraft': os.path.exists(os.path.join(t, '.draft'))} for t in tops]
    print(json.dumps([r for r in all_ if not r['isDraft'] or 'NEEDS_KEY' not in os.environ or os.environ.get('GH_TOKEN')]))
    sys.exit(0)
folder = os.path.join(os.environ['GH_RELEASES'], args[2])
unseen = 'NEEDS_KEY' in os.environ and not os.environ.get('GH_TOKEN') and os.path.exists(os.path.join(folder, '.draft'))
if not os.path.isdir(folder) or unseen:
    sys.exit('release not found')
if args[:2] == ['release', 'view']:
    draft = os.path.exists(os.path.join(folder, '.draft'))
    with open(os.path.join(folder, '.about')) as f:
        about = {'isDraft': draft, 'url': 'https://github.com/x/releases/tag/untagged-1', 'assets': [{'name': n, 'label': ''} for n in os.listdir(folder) if n[0] != '.'], **json.load(f)}
    print(json.dumps({k: about[k] for k in args[args.index('--json') + 1].split(',')}))
elif args[:2] == ['release', 'download']:
    names = [n for n in os.listdir(folder) if n[0] != '.' and ('--pattern' not in args or n == args[args.index('--pattern') + 1])]
    if not names:
        sys.exit('no assets match the file pattern')
    for name in names:
        shutil.copyfile(os.path.join(folder, name), os.path.join(args[args.index('--dir') + 1], name))
elif args[:2] == ['release', 'upload']:
    assert '--clobber' in args, args
    if os.path.exists(os.path.join(os.environ['GH_RELEASES'], 'no-upload')):
        sys.exit('HTTP 502')
    shutil.copy(args[3], folder)
else:
    sys.exit(f'a gh command the stand-in does not know: {args}')
'''

# `docker`, as signversion.py uses it: the registry is the folder $GH_RELEASES/images, an image there what `docker save` writes of it.
DOCKER = '''#!/usr/bin/python3 -I
import os, shutil, sys
args = sys.argv[1:]
with open(os.path.join(os.environ['GH_RELEASES'], 'docker-calls'), 'a') as f:
    f.write(args[0] + '\\n')
image, _, digest = args[-1].partition('@sha256:')
saved = os.path.join(os.environ['GH_RELEASES'], 'images', digest)
if not os.path.exists(saved):
    sys.exit(f'Error response from daemon: {args[-1]}: not found')
if args[0] == 'save':
    assert args[1] == '--output', args
    shutil.copyfile(saved, args[2])
else:
    assert args[:2] == ['pull', '--quiet'], args
'''
BUILT = sorted([versionfile.FILE, *versionfile.PARTS.values()])  # a draft's files before its signature
ALTMOUNT = 'ghcr.io/kipsilabs/altmount@sha256:' + 'b' * 64
PLACE = f'https://api.github.com/repos/{versionfile.REPO}/releases'  # the `place` the publishing workflow writes
# The development compose file at the tagged commit, in the form publishversion.version_compose reads
DEV_COMPOSE = ('name: codename-kaiju-dev\nservices:\n  codename-kaiju:\n    build: .\n    image: codename-kaiju:dev\n'
               '  altmount:\n    image: ghcr.io/kipsilabs/altmount:v1@' + ALTMOUNT.split('@')[1] + '\n')


def saved_image(files, label=''):
    """(its fingerprint's 64 letters, what `docker save` writes) of an image with one layer, {path: bytes}, and a label."""
    blobs = {}

    def blob(data):
        name = hashlib.sha256(data).hexdigest()
        blobs[f'blobs/sha256/{name}'] = data
        return {'digest': 'sha256:' + name}
    about = {'config': blob(json.dumps({'Labels': {'a': label}}).encode()), 'layers': [blob(tar(files, mode='w:gz'))]}
    digest = blob(json.dumps(about).encode())['digest']
    return digest[len('sha256:'):], tar({**blobs, 'index.json': json.dumps({'manifests': [{'digest': digest}]}).encode()})


class SignCase(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-signversion-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.home, self.releases = self.path('home'), self.path('releases')
        self.keys = os.path.join(self.home, 'kaijuflow-test', 'signing-keys')
        for folder in (self.home, self.releases, self.path('bin'), self.path('repo/tools/brain'), self.path('repo/installer'), self.path('repo/release')):
            os.makedirs(folder)
        for name in ('versionfile.py', 'publishversion.py'):
            shutil.copy(os.path.join(REPO, 'release', name), self.path('repo/release'))
        for name in ('signversion.py', 'lastsearch.py', 'freshfolder.py'):
            shutil.copy(os.path.join(HERE, name), self.path('repo/tools/brain'))
        stand_in_search(self.path('repo'))
        stand_in_home(self.home)
        self.put_keys_in()
        for name, program in (('gh', GH), ('docker', DOCKER)):
            with open(self.path('bin/' + name), 'w') as f:
                f.write(program)
            os.chmod(self.path('bin/' + name), 0o755)
        self.env = {'HOME': self.home, 'PATH': self.path('bin') + ':/usr/bin:/bin', 'GH_RELEASES': self.releases,
                    'LANG': 'C.UTF-8'}

    def path(self, name):
        return os.path.join(self.top, name)

    def put_keys_in(self, *keys):
        with open(self.path('repo/installer/rescue.py'), 'w') as f:
            f.write(test_signature.rescue_program(*keys))
        up_to_date(self.path('repo'))  # else signing refuses the folder (#1275)

    def locked_key(self, which, password):
        """A key file as `signversion.py make` leaves it, but locked the quick way: its public line."""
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

    def sign(self, *args, typed=(), tool='signversion.py', **env):
        """(exit code, all the terminal showed) of `<tool> <args>`, with each of `typed` typed at the next question for a
        password; None is Ctrl+C."""
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.chdir('/')
                os.execve(sys.executable, [sys.executable, '-I', self.path('repo/tools/brain/' + tool), *args], {**self.env, **env})
            finally:
                os._exit(127)
        shown, answered, typed, until = b'', 0, list(typed), time.monotonic() + 60
        try:
            while True:
                if not select.select([terminal], [], [], max(0, until - time.monotonic()))[0]:
                    os.kill(pid, 9)
                    self.fail(f'{tool} still waits: {shown.decode()}')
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
    """`signversion.py make main` and `signversion.py make spare`."""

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
        r = subprocess.run([sys.executable, '-I', self.path('repo/tools/brain/signversion.py'), 'public'], env={**self.env, 'CLAUDECODE': '1'},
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

    def test_the_keys_need_no_network_and_no_folder_as_on_main(self):
        """#1275: only signing and the search ask GitHub whether the tools are the newest."""
        shutil.rmtree(self.path('repo.github'))
        with open(self.path('repo/mine'), 'w') as f:
            f.write('x')
        code, said = self.sign('make', 'main', typed=[MAIN, MAIN])
        self.assertEqual(code, 0, said)
        code, said = self.sign('public')
        self.assertEqual(code, 0, said)
        self.assertIn('main: ', said)
        code, said = self.sign('0.1.1')
        self.assertEqual(code, 1, said)
        self.assertIn('changes of its own: mine', said)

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
            r = subprocess.run([sys.executable, '-I', self.path('repo/tools/brain/signversion.py'), *args], env=self.env, input=MAIN + '\n' + MAIN + '\n',
                               capture_output=True, text=True, start_new_session=True)
            self.assertEqual(r.returncode, 1, r)
            self.assertIn('terminal window of your own', r.stderr)
        self.assertEqual(os.listdir(self.keys), ['kaijuflow-main.key'])
        self.assertEqual(os.listdir(self.releases), [])

    def test_anything_else_shows_the_commands(self):
        for args in ([], ['make'], ['make', 'third'], ['v0.1'], ['0.1.1', 'other'], ['--help']):
            code, said = self.sign(*args)
            self.assertEqual(code, 2, said)
            self.assertIn('signversion.py make main', said)


class VersionCase(SignCase):
    """A draft of a Version, between GitHub's build and the publish."""

    def setUp(self):
        super().setUp()
        self.put_keys_in(self.locked_key('main', MAIN), self.locked_key('spare', SPARE))

    def release(self, number, draft=True, names=None, files=(), image=(), label='', source=(), commit=None, altmount=ALTMOUNT,
                app_repo=versionfile.IMAGE, place=PLACE, **about):
        """A Release of `number` as the publishing workflow leaves it, built from the commit the owner tagged in the app's
        clone, but for what `files` (the Release's), `image` and `label` (the image's), `about` (its title and notes), and
        `source` (the tagged commit's files), `commit`, `altmount`, `app_repo` (the repository of its image) and `place`
        (the Version file's) change: its folder."""
        folder = os.path.join(self.releases, 'v' + number)
        os.makedirs(folder)
        if draft:
            open(os.path.join(folder, '.draft'), 'w').close()
        digest, saved = saved_image({'usr/bin/node': b'mw-x', 'app/dist/a.js': b'// clean', **dict(image)}, label)
        os.makedirs(os.path.join(self.releases, 'images'), exist_ok=True)
        with open(os.path.join(self.releases, 'images', digest), 'wb') as f:
            f.write(saved)
        app = app_repo + '@sha256:' + digest
        programs = {name: dict(files).get(name, b'# clean\n') for name in ('codename_kaiju.py', 'rescue.py')}
        self.commit = self.tag(number, {**{f'installer/{n}': data for n, data in programs.items()},
                                        'docker-compose.yml': DEV_COMPOSE.encode(), **dict(source)})
        files = {**programs, 'docker-compose.yml': publishversion.version_compose(DEV_COMPOSE, number, app)[0].encode(), **dict(files)}
        version = {'version': names or number, 'commit': commit or self.commit, 'codename_kaiju': app,
                   'altmount': altmount, 'place': place, 'later': 'é',
                   **{part: versionfile.fingerprint(files[name]) for part, name in versionfile.PARTS.items()}}
        files[versionfile.FILE] = json.dumps(version, ensure_ascii=False).encode() + b'\r\n'  # signed byte for byte, whatever it holds
        for name, data in {**files, '.about': json.dumps({'name': f'App {number}', 'body': 'What changed', **about}).encode()}.items():
            with open(os.path.join(folder, name), 'wb') as f:
                f.write(data)
        return folder

    def app_git(self, *args):
        """git in the app's clone, with an environment of its own: no GIT_* of the caller's reaches another repo."""
        app = os.path.join(self.home, 'code', 'Codename-Kaiju')
        env = {'HOME': self.home, 'PATH': '/usr/bin:/bin', 'GIT_CONFIG_NOSYSTEM': '1'}
        return subprocess.run(['git', '-C', app, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], env=env,
                              check=True, capture_output=True, text=True).stdout.strip()

    def tag(self, number, files):
        """Commits `files` ({path: bytes}) in the app's clone, as the owner's tag line finds it, and tags it v<number>; its id."""
        app, git = os.path.join(self.home, 'code', 'Codename-Kaiju'), self.app_git
        os.makedirs(app, exist_ok=True)
        git('init', '-q')
        for path, data in files.items():
            os.makedirs(os.path.dirname(os.path.join(app, path)), exist_ok=True)
            with open(os.path.join(app, path), 'wb') as f:
                f.write(data)
        git('add', '-A')
        git('commit', '-q', '--allow-empty', '-m', number)
        git('tag', '-f', 'v' + number)
        return git('rev-parse', 'HEAD')

    def put(self, path, data):
        with open(path, 'wb') as f:
            f.write(data)

    def on(self, draft):
        """The files on a draft."""
        return sorted(n for n in os.listdir(draft) if not n.startswith('.'))

    def kept(self, number):
        return os.path.join(self.home, '.local', 'share', 'kaijuflow-signed', 'v' + number)

    def right(self, version_folder, signature_folder):
        """Whether the laptop's own check finds the signature right."""
        return subprocess.run([sys.executable, '-I', self.path('repo/installer/rescue.py'), 'check',
                               os.path.join(version_folder, versionfile.FILE),
                               os.path.join(signature_folder, versionfile.FILE + '.sig')]).returncode == 0


class VersionTest(VersionCase):
    """`signversion.py <number>`, between GitHub's build and the publish."""

    def test_a_versions_signature_stays_on_brain(self):
        draft = self.release('0.1.1')
        for number in ('0.1.1', 'v0.1.1'):  # a second signing replaces the first
            code, said = self.sign(number, typed=[MAIN])
            self.assertEqual(code, 0, said)
            self.assertIn('Codename: Kaiju 0.1.1', said)
            self.assertIn(self.commit[:7], said)
            self.assertTrue(self.right(draft, self.kept('0.1.1')))
            self.assertTrue(self.right(self.kept('0.1.1'), self.kept('0.1.1')))
            self.assertEqual(self.on(draft), BUILT)

    def test_the_drafts_exact_files_title_and_notes_are_saved_beside_the_signature(self):
        """#1287: the blank machine's test reads them, without the owner's key."""
        for number, more in (('0.1.1', {'more.txt': b'more'}), ('0.1.1', {}), ('0.1.1-test.1', {})):  # signed again: nothing stays of the draft before
            shutil.rmtree(os.path.join(self.releases, 'v' + number), True)
            draft = self.release(number, files=more, name='A title', body='Notes\r\n\u00e9')
            before = {}
            for name in self.on(draft):
                with open(os.path.join(draft, name), 'rb') as f:
                    before[name] = f.read()
            self.assertEqual(self.sign(number, typed=[MAIN])[0], 0)
            saved = {}
            for name in os.listdir(os.path.join(self.kept(number), 'files')):
                path = os.path.join(self.kept(number), 'files', name)
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
                with open(path, 'rb') as f:
                    saved[name] = f.read()
            self.assertEqual(saved, before)
            with open(os.path.join(self.kept(number), 'about.json'), encoding='utf-8') as f:
                self.assertEqual(json.load(f), {'name': 'A title', 'body': 'Notes\r\n\u00e9'})

    def attach(self, number):
        """What `signversion.attach(number)`, the only way a kept signature gets on a draft, says: '' when it did it."""
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import signversion\n'
                'try: signversion.attach(sys.argv[2])\nexcept signversion.Stop as e: print(e)')
        return subprocess.run([sys.executable, '-I', '-c', code, self.path('repo/tools/brain'), number], env=self.env,
                              check=True, capture_output=True, text=True).stdout

    def test_a_versions_signature_is_attached_only_after_the_blank_machines_test_of_that_draft(self):
        """#707: the hold. A pass counts for the Version file it was made with, and no other."""
        self.release('0.1.0', draft=False)
        draft = self.release('0.1.1')
        self.assertIn('not signed yet', self.attach('0.1.1'))
        self.assertEqual(self.sign('0.1.1', typed=[MAIN])[0], 0)
        with open(os.path.join(draft, versionfile.FILE), 'rb') as f:
            right = 'sha256:' + hashlib.sha256(f.read()).hexdigest()
        steps = ['the update from 0.1.0', 'the forced failure from 0.1.0']
        whole = {'versionFile': right, 'passed': steps, 'done': True, 'rehearsal': False}
        for record in (None, 'not json', '[]', *(json.dumps({**whole, **less}) for less in (
                {'versionFile': 'sha256:' + 'd' * 64}, {'passed': steps[:1], 'done': False}, {'passed': steps[:1]}, {'passed': steps[1:]}, {'passed': []},
                {'passed': [steps[0], 'the forced failure from 0.0.9']}, {'passed': 'all'}, {'done': 1}, {'done': 'yes'}, {'rehearsal': True}, {'rehearsal': None})),
                       json.dumps({k: v for k, v in whole.items() if k != 'rehearsal'})):
            if record is not None:
                with open(os.path.join(self.kept('0.1.1'), 'tested.json'), 'w') as f:
                    f.write(record)
            self.assertIn('blank machine', self.attach('0.1.1'), record)
            self.assertEqual(self.on(draft), BUILT)
        with open(os.path.join(self.kept('0.1.1'), 'tested.json'), 'w') as f:
            json.dump(whole, f)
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
        self.assertEqual(self.on(draft), BUILT)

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
        self.assertIn('ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/signversion.py 0.1.1 spare', said)
        self.assertFalse(os.path.exists(self.kept('0.1.1')))
        self.assertEqual(self.on(draft), BUILT)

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

    def test_a_draft_that_is_not_seen_names_the_owners_key(self):
        """GitHub shows a draft only to a key that can write there; to the agents' key it is not there at all."""
        for args in (('0.1.5',), ('search', '0.1.5')):
            code, said = self.sign(*args)
            self.assertEqual(code, 1, said)
            self.assertIn('release not found', said)
            self.assertIn("A draft shows only with the owner's key", said)
            self.assertIn('ck-owner', said)

    def test_a_draft_with_an_old_or_private_word_is_refused_before_the_password(self):
        """#754: in a file, in the title or the notes, anywhere in the image; and what could not be searched whole."""
        for number, (draft, words) in enumerate((
                ({'files': {'docker-compose.yml': b'# mothrawing'}}, 'docker-compose.yml:1: the old name'),
                ({'files': {'more.txt': b'mw-x'}}, 'more.txt:1: a short one'),
                ({'files': {'mothrawing.txt': b'x'}}, 'a file name'),
                ({'assets': [{'name': 'a', 'label': 'mothrawing'}]}, "the files' names"),
                ({'body': 'New: mothra wing'}, 'its notes:1: the old name'),
                ({'body': 'by Josephine Bloggs'}, 'its notes:1: a private name'),
                ({'name': 'mothrawing 1'}, 'its title:1: the old name'),
                ({'image': {'app/dist/b.js': b'// mw-x'}}, 'app/dist/b.js:1: a short one'),
                ({'image': {'usr/bin/x': b'mothrawing'}}, 'usr/bin/x:1: the old name'),
                ({'label': 'mw-x'}, 'a short one')), 1):
            with self.subTest(words):
                version = f'0.2.{number}'
                folder = self.release(version, **draft)
                code, said = self.sign(version)  # nothing typed: no password was asked
                self.assertEqual(code, 1, said)
                self.assertIn(words, said)
                self.assertIn('Nothing was changed.', said)
                self.assertNotIn('password', said)
                self.assertNotIn('Josephine', said)
                self.assertNotIn(versionfile.FILE + '.sig', os.listdir(folder))
                self.assertFalse(os.path.exists(self.kept(version)))

    def test_a_draft_unlike_the_commit_the_owner_tagged_is_refused_before_the_password(self):
        """Each of the draft's files, and its Version file's commit and AltMount, against the tag in ~/code/Codename-Kaiju."""
        other = b'# another\n'
        for number, (draft, words) in enumerate((
                ({'source': {'installer/codename_kaiju.py': other}}, 'codename_kaiju.py is not the one'),
                ({'source': {'installer/rescue.py': other}}, 'rescue.py is not the one'),
                ({'files': {'docker-compose.yml': b'name: codename-kaiju\n'}}, 'docker-compose.yml is not the one'),
                ({'source': {'docker-compose.yml': DEV_COMPOSE.replace('image: codename-kaiju:dev\n', 'image: codename-kaiju:dev\n    privileged: true\n').encode()}},
                 'docker-compose.yml is not the one'),
                ({'source': {'docker-compose.yml': b'no compose file'}}, 'docker-compose.yml is not the one'),
                ({'commit': 'd' * 40}, 'built from commit ddddddd'),
                ({'altmount': 'ghcr.io/kipsilabs/altmount@sha256:' + 'f' * 64}, 'AltMount'),
                # the image of another repository, its compose file made from the tagged commit with it: only its name differs
                ({'app_repo': 'ghcr.io/someone/codename-kaiju'}, 'is not Codename: Kaiju\'s image'),
                ({'app_repo': versionfile.IMAGE + '-x'}, 'is not Codename: Kaiju\'s image'),
                # where installed computers look for Versions from then on
                ({'place': 'https://api.github.com/repos/someone/else/releases'}, 'tells computers to look for Versions'),
                ({'place': PLACE.replace('https', 'http')}, 'tells computers to look for Versions'),
                ({'place': None}, 'tells computers to look for Versions')), 1):
            with self.subTest(words, number=number):
                version = f'0.3.{number}'
                folder = self.release(version, **draft)
                for args in (['search', version], [version]):  # nothing typed: no password was asked
                    code, said = self.sign(*args)
                    self.assertEqual(code, 1, said)
                    self.assertIn(words, said)
                    self.assertIn('Nothing was changed.', said)
                    self.assertNotIn('password', said)
                self.assertNotIn(versionfile.FILE + '.sig', os.listdir(folder))
                self.assertFalse(os.path.exists(self.kept(version)))

    def test_without_the_tag_in_the_apps_clone_nothing_is_signed(self):
        self.release('0.3.0')
        self.app_git('tag', '-d', 'v0.3.0')
        code, said = self.sign('0.3.0')
        self.assertEqual(code, 1, said)
        self.assertIn('no tag v0.3.0', said)
        self.assertNotIn('password', said)
        shutil.rmtree(os.path.join(self.home, 'code'))
        code, said = self.sign('0.3.0')
        self.assertEqual(code, 1, said)
        self.assertIn('no tag v0.3.0', said)

    def test_a_draft_that_could_not_be_searched_whole_is_refused(self):
        folder = self.release('0.2.0')
        images = os.path.join(self.releases, 'images')
        image = os.path.join(images, os.listdir(images)[0])
        with open(image, 'rb') as f:
            whole = f.read()
        other = saved_image({'app/dist/a.js': b'another'})[1]
        for what, saved, words in (('another image', other, 'not the whole image'), ('no image', b'', 'not the whole image'),
                                   ('not in the registry', None, 'not found')):
            with self.subTest(what):
                os.remove(image) if saved is None else self.put(image, saved)
                code, said = self.sign('0.2.0')
                self.assertEqual(code, 1, said)
                self.assertIn(words, said)
        self.put(image, whole)
        self.put(os.path.join(folder, 'rescue.py'), b'# swapped')
        code, said = self.sign('0.2.0')
        self.assertEqual(code, 1, said)
        self.assertIn('rescue.py is not the one its Version file names', said)
        self.put(os.path.join(folder, 'rescue.py'), b'# clean\n')
        os.remove(os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:]))
        code, said = self.sign('0.2.0')
        self.assertEqual(code, 1, said)
        self.assertIn('The search could not run', said)

    def test_notes_changed_after_the_signing_are_searched_before_the_signature_goes_on(self):
        self.release('0.1.0', draft=False)
        draft = self.release('0.2.0')
        self.assertEqual(self.sign('0.2.0', typed=[MAIN])[0], 0)
        with open(os.path.join(draft, versionfile.FILE), 'rb') as f:
            self.put(os.path.join(self.kept('0.2.0'), 'tested.json'),
                     json.dumps({'versionFile': versionfile.fingerprint(f.read()), 'done': True, 'rehearsal': False,
                                 'passed': ['the update from 0.1.0', 'the forced failure from 0.1.0']}).encode())
        self.put(os.path.join(draft, '.about'), b'{"name": "App", "body": "mothrawing"}')
        self.assertIn('its notes:1: the old name', self.attach('0.2.0'))
        self.assertEqual(self.on(draft), BUILT)
        self.put(os.path.join(draft, '.about'), b'{"name": "App", "body": "clean"}')
        self.assertEqual(self.attach('0.2.0'), '')

    def test_a_session_searches_a_draft_before_the_owner_is_asked(self):
        """`signversion.py search`: no terminal, no password, from inside Claude Code."""
        self.release('0.2.0')
        self.release('0.2.1', body='mothrawing')
        for number, code, words in (('0.2.0', 0, 'Nothing old or private was found'), ('0.2.1', 1, 'its notes:1: the old name')):
            r = subprocess.run([sys.executable, '-I', self.path('repo/tools/brain/signversion.py'), 'search', number], env={**self.env, 'CLAUDECODE': '1'},
                               capture_output=True, text=True, start_new_session=True)
            self.assertEqual(r.returncode, code, r)
            self.assertIn(words, r.stdout + r.stderr)

    def test_a_missing_key_file_is_said_before_the_password(self):
        self.release('0.1.1')
        os.remove(os.path.join(self.keys, 'kaijuflow-main.key'))
        code, said = self.sign('0.1.1')
        self.assertEqual(code, 1, said)
        self.assertIn('cloud', said)


class ImageOnceTest(VersionCase):
    """#1278: the image is searched once, and again only when something that could change the answer did."""

    def setUp(self):
        super().setUp()
        self.receipts = os.path.join(self.home, '.local', 'share', 'kaijuflow-searched')
        self.draft = self.release('0.2.0')

    def search(self, number='0.2.0', code=0):
        """(what `signversion.py search` said, what Docker was asked for): it must end with `code`."""
        calls = os.path.join(self.releases, 'docker-calls')
        if os.path.exists(calls):
            os.remove(calls)
        got, said = self.sign('search', number)
        self.assertEqual(got, code, said)
        if not os.path.exists(calls):
            return said, []
        with open(calls) as f:
            return said, f.read().split()

    def searched(self, number='0.2.0', code=0):
        said, docker = self.search(number, code)
        self.assertEqual(docker, ['pull', 'save'], said)
        self.assertNotIn('was searched before', said)
        return said

    def not_searched(self):
        said, docker = self.search()
        self.assertEqual(docker, [], said)
        self.assertIn('was searched before', said)
        return said

    def receipt(self):
        """The path of the one receipt there is."""
        name, = os.listdir(self.receipts)
        return os.path.join(self.receipts, name)

    def test_after_a_clean_search_the_image_is_neither_downloaded_nor_saved(self):
        self.searched()
        self.not_searched()
        code, said = self.sign('0.2.0', typed=[MAIN])  # nor when it is signed
        self.assertEqual(code, 0, said)
        self.assertIn('was searched before', said)
        self.not_searched()

    def add(self, path, text):
        with open(path, 'a') as f:
            f.write(text)

    def test_a_change_in_the_search_or_in_what_it_looks_for_searches_the_image_again(self):
        self.searched()
        keys = os.path.join(self.home, cleansearch.TEST_DIR[2:], cleansearch.KEY_FILE)
        for what, change in (
                ('the search', lambda: self.add(self.path('repo/tools/brain/cleansearch.py'), '# changed\n')),
                ('how the image is got', lambda: self.add(self.path('repo/tools/brain/signversion.py'), '# changed\n')),
                ('the word list', lambda: self.add(self.path('repo/tools/brain/clean-words.txt'), 'ours | another | zyx+wv\n')),
                ('where a word counts', lambda: self.put(self.path('repo/tools/brain/clean-words.txt'),
                                                         (MADE_UP_LIST + 'everywhere | another | zyx+wv\n').encode())),
                ('a private word', lambda: self.add(os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:]), 'Wilhelmina Quux\n')),
                ('who is someone else', lambda: self.add(os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:]), 'ok: Wilhelmina Tell\n')),
                ("Git's settings", lambda: self.add(os.path.join(self.home, '.gitconfig'), '\temail = other@bloggs.example\n')),
                ('a key', lambda: self.put(keys, json.dumps({'indexers': {'one': {'apikey': KEY[::-1]}}}).encode())),
                ('another secret', lambda: self.add(os.path.join(self.home, cleansearch.TEST_DIR[2:], '.env'), 'A_PASSWORD=long-enough-to-count\n'))):
            with self.subTest(what):
                change()
                up_to_date(self.path('repo'))  # it came with a newer main
                self.searched()
                self.not_searched()

    def test_another_image_is_searched(self):
        self.searched()
        first = self.receipt()
        self.release('0.2.1', image={'app/dist/b.js': b'// more'})
        self.searched('0.2.1')
        second, = set(os.listdir(self.receipts)) - {os.path.basename(first)}
        with open(first, 'rb') as f:  # one image's receipt in the other's place
            self.put(os.path.join(self.receipts, second), f.read())
        self.searched('0.2.1')
        self.not_searched()

    def test_a_receipt_that_is_missing_damaged_or_unreadable_searches_the_image_again(self):
        self.searched()
        path = self.receipt()
        with open(path, 'rb') as f:
            whole = f.read()

        def swap(make):
            os.remove(path)
            make()
        for what, damage in (('missing', lambda: os.remove(path)), ('empty', lambda: self.put(path, b'')),
                             ('cut short', lambda: self.put(path, whole[:-2])), ('longer', lambda: self.put(path, whole + b'x')),
                             ('no receipt', lambda: self.put(path, b'{}\n')), ('no text', lambda: self.put(path, b'\xff\0')),
                             ('one letter off', lambda: self.put(path, whole.replace(whole[-4:-3], b'x'))),
                             ('not to be opened', lambda: os.chmod(path, 0)), ('open to others', lambda: os.chmod(path, 0o644)),
                             ('a link', lambda: (os.rename(path, self.path('elsewhere')), os.symlink(self.path('elsewhere'), path)))):
            with self.subTest(what):
                damage()
                self.searched()
                self.not_searched()
        swap(lambda: os.mkdir(path))  # a folder is not taken away: nothing can be kept there, and that stops nothing
        for _ in range(2):
            self.assertIn('No receipt could be kept', self.searched())

    def test_only_a_whole_clean_search_leaves_a_receipt(self):
        private = os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:])
        for number, (what, draft, words) in enumerate((
                ('a word in the image', {'image': {'app/dist/b.js': b'// mw-x'}}, 'a short one'),
                ('a word in the notes', {'body': 'mothrawing'}, 'the old name'),
                ('a layer that does not open', {'image': {'app/x.gz': b'\x1f\x8b broken'}}, 'could not be looked into')), 1):
            with self.subTest(what):
                self.release(f'0.4.{number}', **draft)
                self.assertIn(words, self.searched(f'0.4.{number}', 1))
                self.assertFalse(os.path.exists(self.receipts))
        with self.subTest('an archive another program opens'):
            self.release('0.4.8', image={'app/x.7z': b'7z\xbc\xaf\x27\x1c broken'})
            for _ in range(2):
                self.searched('0.4.8')
            self.assertFalse(os.path.exists(self.receipts))
        with self.subTest('no whole image'):
            images = os.path.join(self.releases, 'images')
            for name in os.listdir(images):
                self.put(os.path.join(images, name), b'')
            self.assertIn('not the whole image', self.searched(code=1))
            self.assertFalse(os.path.exists(self.receipts))
        with self.subTest('no list of private words'):
            os.remove(private)
            self.release('0.4.9', image={'app/dist/c.js': b'// c'})
            self.assertEqual(self.searched('0.4.9', 1).count('The search could not run'), 1)
            self.assertFalse(os.path.exists(self.receipts))

    def test_a_word_listed_after_a_clean_search_is_found_in_the_image(self):
        self.release('0.2.2', image={'app/dist/b.js': b'// by Wilhelmina Quux'})
        self.searched('0.2.2')
        self.add(os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:]), 'Wilhelmina Quux\n')
        for _ in range(2):
            self.assertIn('a private name', self.searched('0.2.2', 1))
        self.assertEqual(os.listdir(self.receipts), [])  # the old receipt is gone too

    def test_all_but_the_image_is_searched_and_compared_every_time(self):
        self.searched()
        about = os.path.join(self.draft, '.about')
        with open(about, 'rb') as f:
            clean = f.read()
        more = os.path.join(self.draft, 'more.txt')
        for what, change, back, words in (
                ('the title', lambda: self.put(about, b'{"name": "mothrawing", "body": "x"}'), lambda: self.put(about, clean), 'its title:1: the old name'),
                ('the notes', lambda: self.put(about, b'{"name": "x", "body": "mothrawing"}'), lambda: self.put(about, clean), 'its notes:1: the old name'),
                ('a file', lambda: self.put(more, b'mothrawing'), lambda: os.remove(more), 'more.txt:1: the old name'),
                ("a file's name", lambda: self.put(more + '.mothrawing', b'x'), lambda: os.remove(more + '.mothrawing'), "the files' names:"),
                ('the tagged commit', lambda: self.tag('0.2.0', {'installer/rescue.py': b'# another\n'}), lambda: None, 'was built from commit')):
            with self.subTest(what):
                change()
                said, docker = self.search(code=1)
                self.assertIn(words, said)
                self.assertEqual(docker, [], said)
                back()

    def test_a_receipt_shows_nothing_and_only_the_owners_account_reads_it(self):
        os.makedirs(self.receipts, mode=0o755)
        self.searched()
        self.assertEqual(stat.S_IMODE(os.stat(self.receipts).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(self.receipt()).st_mode), 0o600)
        with open(self.receipt()) as f:
            text = f.read()
        self.assertRegex(text, r'^\{"image": "sha256:[0-9a-f]{64}", "search": "[0-9a-f]{64}"\}\n$')
        for word in (KEY, 'josephine', 'bloggs', 'post.example', 'mothra'):
            self.assertNotIn(word.lower(), (text + self.receipt()).lower())


class LastSearchTest(VersionCase):
    """#1283: the last search, on what is or will be published with its signature on it, leaves a receipt."""

    def setUp(self):
        super().setUp()
        self.draft = self.release('0.9.0')
        self.path_of_receipt = os.path.join(self.home, '.local', 'share', 'kaijuflow-searched', 'last-v0.9.0.json')

    def put_signature_on(self, wrong=False):
        """As `attach` does, once the blank machine's test passed."""
        if not os.path.exists(self.kept('0.9.0')):
            self.assertEqual(self.sign('0.9.0', typed=[MAIN])[0], 0)
        name = versionfile.FILE + '.sig'
        shutil.copy(os.path.join(self.kept('0.9.0'), name), self.draft)
        if wrong:
            self.put(os.path.join(self.draft, name), b'x' * 64)

    def about(self, **about):
        self.put(os.path.join(self.draft, '.about'), json.dumps({'name': 'App 0.9.0', 'body': 'What changed', **about}).encode())

    def search(self, code=0):
        got, said = self.sign('search', '0.9.0')
        self.assertEqual(got, code, said)
        return said

    def receipt(self):
        """What the receipt says, or None."""
        if not os.path.exists(self.path_of_receipt):
            return None
        with open(self.path_of_receipt) as f:
            return json.load(f)

    def last_search(self):
        """What `signversion.last_search('0.9.0')`, the one way in for another tool, says when it stops: '' when it did not."""
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import signversion\n'
                'try: signversion.last_search("0.9.0")\nexcept signversion.Stop as e: print("STOP", e)')
        said = subprocess.run([sys.executable, '-I', '-c', code, self.path('repo/tools/brain')], env=self.env, check=True, capture_output=True, text=True).stdout
        return said.partition('STOP ')[2]

    def test_a_clean_last_search_writes_what_it_searched(self):
        self.put_signature_on()
        self.assertIn('This was the last search', self.search())
        got = self.receipt()
        self.assertEqual(sorted(got), ['files', 'image', 'notes', 'title', 'version'])
        self.assertEqual((got['version'], got['title'], got['notes']),
                         ('0.9.0', *('sha256:' + hashlib.sha256(t).hexdigest() for t in (b'App 0.9.0', b'What changed'))))
        self.assertEqual(sorted(got['files']), sorted([*BUILT, versionfile.FILE + '.sig']))
        for name, (label, fingerprint) in got['files'].items():
            with open(os.path.join(self.draft, name), 'rb') as f:
                self.assertEqual((label, fingerprint), ('', 'sha256:' + hashlib.sha256(f.read()).hexdigest()))
        image, = os.listdir(os.path.join(self.releases, 'images'))
        self.assertEqual(got['image'], 'sha256:' + image)
        self.assertEqual(stat.S_IMODE(os.stat(self.path_of_receipt).st_mode), 0o600)

    def test_a_search_before_the_signature_went_on_is_not_the_last(self):
        self.assertIn('This was not the last search', self.search())
        self.assertIsNone(self.receipt())
        self.assertIn('signature is not on', self.last_search())
        self.assertIsNone(self.receipt())
        self.put_signature_on()
        self.assertEqual(self.last_search(), '')
        self.assertIsNotNone(self.receipt())
        os.remove(os.path.join(self.draft, versionfile.FILE + '.sig'))  # a draft built again has none, and is another one
        self.search()
        self.assertIsNone(self.receipt())

    def test_a_signature_that_is_not_right_for_it_is_refused(self):
        self.put_signature_on(wrong=True)
        self.assertIn('is not right', self.search(code=1))
        self.assertIn('is not right', self.last_search())
        self.assertIsNone(self.receipt())

    def test_a_find_or_a_search_that_stopped_voids_an_older_receipt(self):
        self.put_signature_on()
        more = os.path.join(self.draft, 'more.txt')
        private = os.path.join(self.home, cleansearch.PRIVATE_WORDS[2:])
        for what, change, back in (
                ('the notes', lambda: self.about(body='mothrawing'), self.about),
                ('a file', lambda: self.put(more, b'mothrawing'), lambda: os.remove(more)),
                ('a file changed', lambda: self.put(os.path.join(self.draft, 'rescue.py'), b'# other\n'),
                 lambda: self.put(os.path.join(self.draft, 'rescue.py'), b'# clean\n')),
                ('files that changed meanwhile', lambda: self.about(assets=[{'name': n, 'label': ''} for n in ('other', versionfile.FILE + '.sig')]), self.about),
                ('the tagged commit', lambda: self.app_git('tag', '-d', 'v0.9.0'), lambda: self.app_git('tag', 'v0.9.0')),
                ('no list of private words', lambda: os.rename(private, private + '-'), lambda: os.rename(private + '-', private))):
            with self.subTest(what):
                self.search()
                self.assertIsNotNone(self.receipt())
                change()
                self.search(code=1)
                self.assertIsNone(self.receipt())
                back()
        self.search()
        self.about(body='mothrawing')
        self.assertEqual(self.sign('0.9.0')[0], 1)  # a find of the search that comes before signing, too
        self.assertIsNone(self.receipt())

    def test_no_answer_from_github_leaves_the_receipt(self):
        self.put_signature_on()
        self.search()
        before = self.receipt()
        os.rename(self.draft, self.draft + '-away')
        self.search(code=1)
        self.assertEqual(self.receipt(), before)

    def test_from_an_old_or_changed_folder_there_is_no_last_search(self):
        """#1275: by either way in, before anything is asked or voided."""
        self.put_signature_on()
        self.search()
        before, calls = self.receipt(), os.path.join(self.releases, 'calls')
        with open(self.path('repo/mine'), 'w') as f:
            f.write('x')
        os.remove(calls)
        self.assertIn('changes of its own: mine', self.search(code=1))
        self.assertIn('changes of its own: mine', self.last_search())
        self.assertFalse(os.path.exists(calls))
        self.assertEqual(self.receipt(), before)

    def test_a_published_version_is_searched_again_after_a_wanted_edit(self):
        self.put_signature_on()
        self.search()
        before = self.receipt()
        os.remove(os.path.join(self.draft, '.draft'))
        self.about(body='What changed, in better words')
        self.assertIn('This was the last search', self.search())
        after = self.receipt()
        self.assertNotEqual(after.pop('notes'), before.pop('notes'))
        self.assertEqual(after, before)
        self.about(body='mothrawing')
        said = self.search(code=1)
        self.assertIn('is published', said)
        self.assertNotIn('must not be published', said)

    def test_a_receipt_that_cannot_be_written_is_no_last_search(self):
        self.put_signature_on()
        self.search()
        os.remove(self.path_of_receipt)
        os.mkdir(self.path_of_receipt)
        said = self.search(code=1)
        self.assertNotIn('This was the last search', said)
        self.assertIn('receipt', said)


if __name__ == '__main__':
    unittest.main()

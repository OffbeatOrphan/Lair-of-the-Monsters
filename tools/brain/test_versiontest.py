"""Tests for the blank machine's test before every publish (#707, spec #574): `versiontest.py <number>`.

The command runs as the lead runs it, with stand-ins around it in a throwaway folder: `gh` (a Release is a folder), the blank
machine (`~/kf-test-machine`, whose `ssh` runs the line here, with a root folder, a home folder, `docker`, `apt-get`, `sudo`
and `systemctl` of the test's own), and an older Version (OLDER) whose program installs a Codename: Kaiju and a Kaiju Version Helper
that go by spec #574's fixed forms. No machine is started, and every key is a throwaway.
    python3 -I -m unittest discover -s tools/brain -p 'test_versiontest.py'
"""
import contextlib
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(REPO, 'release'), os.path.join(REPO, 'installer')]
import signversion  # noqa: E402  its own saving of what was signed
import test_signature  # noqa: E402  its throwaway keys
import versionfile  # noqa: E402
from test_cleansearch import stand_in_home, stand_in_search  # noqa: E402  signversion.py imports the clean test
from test_freshfolder import up_to_date  # noqa: E402

ALTMOUNT = 'ghcr.io/kipsilabs/altmount:v0.4.0@sha256:' + 'b' * 64
ONE_CONTAINER = (0, 1, 2)  # the made-up Versions from this one on are one container, as from 0.9.0; those before it, up to 0.8.0, run AltMount too

GH = '''#!/usr/bin/python3 -I
import fnmatch, json, os, shutil, sys
args, top = sys.argv[1:], os.environ['T'] + '/releases'
assert args[args.index('--repo') + 1] == 'OffbeatOrphan/Codename-Kaiju', args
key = bool(os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN'))
with open(os.environ['T'] + '/asked', 'a') as f:
    f.write(f"{'with the key' if key else 'no key'}: {' '.join(args[:3])}\\n")
def about(tag):
    with open(f'{top}/{tag}/.about') as f:
        return {'tagName': tag, 'assets': [{'name': n, 'label': ''} for n in os.listdir(f'{top}/{tag}') if n[0] != '.'], **json.load(f)}
def fields(release):
    return {k: release[k] for k in args[args.index('--json') + 1].split(',')}
if args[:2] == ['release', 'list']:
    assert int(args[args.index('--limit') + 1]) >= 1000, args
    print(json.dumps([fields(about(tag)) for tag in sorted(os.listdir(top)) if key or not about(tag)['isDraft']]))
    sys.exit()
folder = f'{top}/{args[2]}'
if not os.path.isdir(folder) or about(args[2])['isDraft'] and not key:  # GitHub shows a draft only to who can write there
    sys.exit('release not found')
if args[:2] == ['release', 'view']:
    print(json.dumps(fields(about(args[2]))))
elif args[:2] == ['release', 'download']:
    pattern = args[args.index('--pattern') + 1] if '--pattern' in args else '*'
    names = [n for n in os.listdir(folder) if n[0] != '.' and fnmatch.fnmatch(n, pattern)]
    if not names:
        sys.exit('no assets match the file pattern')
    for name in names:
        shutil.copyfile(f'{folder}/{name}', os.path.join(args[args.index('--dir') + 1], name))
else:
    sys.exit(f'a gh command the stand-in does not know: {args}')
'''

# The blank machine's own commands. Its disk is $T/machine, and it is on while $T/on is there.
MACHINE = {
    'start': '''#!/bin/sh
echo "start${1:+ $*}" >> $T/calls; [ -z "$GH_TOKEN$GITHUB_TOKEN" ] || echo "with the key: start" >> $T/asked
[ ! -e $T/check-plays ] || { echo "not started: a check is playing"; exit 1; }
mkdir -p $T/machine$(getent passwd $(id -un) | cut -d: -f6); touch $T/on; echo on
''',
    'stop': '''#!/bin/sh
echo stop >> $T/calls; rm -f $T/on; pkill -9 -f $T/machine/; echo off
''',
    'reset': '''#!/bin/sh
echo reset >> $T/calls; pkill -9 -f $T/machine/; rm -rf $T/on $T/machine; echo blank
''',
    'ssh': '''#!/bin/sh
[ -e $T/on ] || { echo "Connection refused" >&2; exit 255; }
cd $T/machine$(getent passwd $(id -un) | cut -d: -f6)
exec env KF_STAND_IN_ROOT=$T/machine KF_STAND_IN_MINUTE=${KF_STAND_IN_MINUTE:-0.2} PATH=$T/inside:/usr/bin:/bin HOME=$PWD sh -c "$*"
''',
    'password': 'the machine\'s password\n',
}

# On the blank machine. Containers are files in $KF_STAND_IN_ROOT/containers: the id is the name, the image the content.
INSIDE = {
    'sudo': '''#!/bin/sh
[ "$1" = -S ] && shift
read -r password; [ "$password" = "the machine's password" ] || { echo "sudo: wrong password" >&2; exit 1; }
SUDO_USER=$(id -un) exec "$@"
''',
    'apt-get': '''#!/bin/sh
echo "apt-get $*" >> $T/calls
case "$*" in *install*docker.io*docker-compose-v2*) touch $KF_STAND_IN_ROOT/docker-is-in;; esac
''',
    'systemctl': '#!/bin/sh\necho "systemctl $*" >> $T/calls\n',
    'journalctl': '#!/bin/sh\necho "what the laptop logged"\n',
    'docker': '''#!/usr/bin/python3 -I
import os, sys
top, args = os.environ['KF_STAND_IN_ROOT'], sys.argv[1:]
if not os.path.exists(top + '/docker-is-in'):
    sys.exit('docker: not installed')
os.makedirs(top + '/containers', exist_ok=True)
if args == ['ps', '-q']:
    print(*(n for n in os.listdir(top + '/containers') if not n.endswith('.new')), sep='\\n')
elif args[:3] == ['inspect', '--format', '{{.Id}} {{.Config.Image}}']:
    for name in args[3:]:
        try:
            with open(f'{top}/containers/{name}') as f:
                print(name, f.read())
        except FileNotFoundError:
            sys.exit(f'no such object: {name}')
elif args[0] == 'kill':
    os.remove(f'{top}/containers/{args[1]}')
elif args[:2] != ['ps', '-a']:
    sys.exit(f'a docker command the stand-in does not know: {args}')
'''}

# An older Version's program: `install <tag>` sets up a Codename: Kaiju (a login, kept in config/) and starts a helper that looks
# at the Releases list once, takes a request, and updates to the Version it found, or goes back. Only after a click it recorded
# (`update-click.json`, as in src/setup/updating.ts) does Codename: Kaiju try a failed update once more. $T/fault names what it
# does wrong.
OLDER = '''
import contextlib, hashlib, http.server, json, os, pwd, shutil, subprocess, sys, tempfile, threading, time, urllib.request
ROOT, T = os.environ['KF_STAND_IN_ROOT'], os.environ['T']
HOME = ROOT + pwd.getpwnam(os.environ['SUDO_USER']).pw_dir
FOLDER, CONFIG, PLACE = HOME + '/codename-kaiju', HOME + '/codename-kaiju/config', ROOT + '/usr/local/lib/codename-kaiju'
fault = open(T + '/fault').read() if os.path.exists(T + '/fault') else ''
OWN = json.load(open(f'{T}/releases/{sys.argv[2]}/codename-kaiju-version.json'))
SETTINGS = ['config', *(['altmount'] if 'altmount' in OWN else [])]

def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + '.new', 'wb') as f:
        f.write(data if isinstance(data, bytes) else json.dumps(data).encode())
    os.replace(path + '.new', path)

def run(version):
    for part in ('codename_kaiju', 'altmount'):
        if part in version:
            put(f'{ROOT}/containers/{part}', version[part].encode())
        elif fault != 'AltMount still runs' and os.path.exists(f'{ROOT}/containers/{part}'):
            os.remove(f'{ROOT}/containers/{part}')

def running():
    return os.path.exists(ROOT + '/containers/codename_kaiju')

def fetch(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return r.read()

class App(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if running() else 503); self.end_headers()
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        login, code = CONFIG + '/login.json', 200
        if not running():
            code = 503
        elif self.path == '/api/auth/setup':
            put(login, asked)
        elif not os.path.exists(login) or json.load(open(login)) != asked:
            code = 401
        self.send_response(code); self.end_headers(); self.wfile.write(b'{}')
    def log_message(self, *_):
        pass

def newest():
    """The signed Release in the list: (its Version file, its helper, its rescue program)."""
    place = ROOT + '/etc/codename-kaiju/place'
    release, = json.loads(fetch(open(place).read().strip()))
    assert release['draft'] is False and release['prerelease'] is ('-test.' in release['tag_name']), release
    files = {a['name']: a['browser_download_url'] for a in release['assets']}
    with tempfile.TemporaryDirectory() as d:
        for name in ('codename-kaiju-version.json', 'codename-kaiju-version.json.sig', 'rescue.py'):
            put(f'{d}/{name}', fetch(files[name]))
        subprocess.run([sys.executable, '-I', d + '/rescue.py', 'check', d + '/codename-kaiju-version.json', d + '/codename-kaiju-version.json.sig'], check=True)
        version, rescue = json.load(open(d + '/codename-kaiju-version.json')), open(d + '/rescue.py', 'rb').read()
    put(CONFIG + '/newest-version.json', {'version': version['version'], 'notes': release['body']})
    return version, fetch(files['codename_kaiju.py']), rescue

def update(version, helper, rescue, again):
    def result(state, failed=''):
        put(CONFIG + '/update-result.json', {'state': state, 'from': OWN['version'], 'to': version['version'],
                                             'failed': failed, 'again': again, 'at': str(time.time())})
    result('updating')
    if fault == 'nothing changed':
        return result('nothing changed', 'the download failed')
    os.remove(ROOT + '/containers/codename_kaiju')
    copy = f"{FOLDER}/copies/2026-12-06-12000{int(again)}-{OWN['version']}"
    for part in SETTINGS:
        if (part, fault) != ('altmount', 'copy without AltMount'):
            shutil.copytree(f'{FOLDER}/{part}', f'{copy}/{part}')
    run(version)
    time.sleep(0.6)  # its check
    if running() or fault == 'failure not seen':
        if fault != 'old helper stays':
            put(PLACE + '/codename_kaiju.py', helper)
        if fault != 'old rescue program stays':
            put(PLACE + '/rescue.py', rescue)
        if fault == 'settings lost':
            os.remove(CONFIG + '/login.json')
        return result('updated')
    for part in SETTINGS:
        if fault != 'settings not put back' and (part, fault) != ('altmount', 'AltMount not put back'):
            for name in os.listdir(f'{copy}/{part}'):
                shutil.copy(f'{copy}/{part}/{name}', f'{FOLDER}/{part}/{name}')
    run(OWN)
    result('went back', 'Codename: Kaiju did not answer')

def helper_and_app():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), App)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    put(FOLDER + '/.env', f'CODENAME_KAIJU_PORT={server.server_port}\\n'.encode())
    found = None
    with contextlib.suppress(Exception):
        found = newest()
    request = CONFIG + '/update-request'
    while True:
        time.sleep(0.05)
        if found and os.path.exists(request):
            asked = open(request).read()
            assert os.stat(request).st_uid == os.stat(CONFIG).st_uid
            os.remove(request)
            assert asked.strip() == 'update to ' + found[0]['version'], asked
            update(*found, False)
            if json.load(open(CONFIG + '/update-result.json'))['state'] != 'updated' and os.path.exists(CONFIG + '/update-click.json'):
                time.sleep(0.2)
                update(*found, True)

assert sys.argv[1] == 'install', sys.argv
if not os.path.exists(ROOT + '/docker-is-in'):
    sys.exit('Docker is not installed.')
if fault == 'no install':
    sys.exit('Could not download')
for part in SETTINGS:
    os.makedirs(f'{FOLDER}/{part}')
put(PLACE + '/codename_kaiju.py', open(__file__, 'rb').read())
put(PLACE + '/rescue.py', open(f'{T}/releases/{sys.argv[2]}/rescue.py', 'rb').read())
run(OWN)
if os.fork() == 0:
    os.setsid()
    with open(T + '/older.log', 'a') as log:
        for fd in (1, 2):
            os.dup2(log.fileno(), fd)
    helper_and_app()
while not os.path.exists(FOLDER + '/.env'):
    time.sleep(0.05)
'''


class VersionTestCase(unittest.TestCase):
    def setUp(self):
        self.top = tempfile.mkdtemp(prefix='kf-versiontest-')
        self.addCleanup(shutil.rmtree, self.top, True)
        self.addCleanup(self.end_programs)
        self.home = self.path('home')
        for folder in ('home/kf-test-machine', 'releases', 'bin', 'inside', 'repo/tools/brain', 'repo/installer', 'repo/release'):
            os.makedirs(self.path(folder))
        for name in ('versionfile.py', 'publishversion.py'):  # signversion.py imports both
            shutil.copy(os.path.join(REPO, 'release', name), self.path('repo/release'))
        for name in ('signversion.py', 'lastsearch.py', 'freshfolder.py', 'versiontest.py', 'versionsteps.py', 'versionthere.py', 'versiontest_inside.py',
                     'batchgo.py', 'brain_state.py', 'checkwatch.py', 'thinkpad.py', 'turns.py'):
            shutil.copy(os.path.join(HERE, name), self.path('repo/tools/brain'))
        stand_in_search(self.path('repo'))
        stand_in_home(self.home)
        self.key = test_signature.ThrowawayKey()
        self.rescue = test_signature.rescue_program(self.key.public)
        self.write('repo/installer/rescue.py', self.rescue)
        up_to_date(self.path('repo'))  # else the test refuses the folder (#1275)
        self.write('bin/gh', GH)
        self.write('bin/systemctl', '#!/bin/sh\n[ "$*" = "--user -q is-active kf-test-machine" ] && [ -e $T/on ]\n')
        for folder, programs in (('home/kf-test-machine', MACHINE), ('inside', INSIDE)):
            for name, text in programs.items():
                self.write(f'{folder}/{name}', text)
        self.write('meminfo', 'MemTotal:       16777216 kB\nMemAvailable:    8388608 kB\n')
        self.env = {'HOME': self.home, 'PATH': self.path('bin') + ':/usr/bin:/bin', 'T': self.top, 'LANG': 'C.UTF-8',
                    'KF_STAND_IN_MEMINFO': self.path('meminfo')}

    def end_programs(self):
        """Ends what still runs "in the machine": the older Version's program and the Releases stand-in."""
        for pid in filter(str.isdigit, os.listdir('/proc')):
            with contextlib.suppress(OSError):
                with open(f'/proc/{pid}/cmdline') as f:
                    if self.top in f.read():
                        os.kill(int(pid), signal.SIGKILL)

    def path(self, name):
        return os.path.join(self.top, name)

    def write(self, name, text):
        with open(self.path(name), 'w') as f:
            f.write(text)
        os.chmod(self.path(name), 0o755)

    def release(self, number, draft=False, updater=True, image=None):
        """A Release as the publishing workflow leaves it, with AltMount beside it before ONE_CONTAINER: its folder."""
        tag = 'v' + number
        os.makedirs(self.path(f'releases/{tag}'))
        self.write(f'releases/{tag}/.about', json.dumps({
            'isDraft': draft, 'isPrerelease': '-test.' in number, 'name': f'Codename: Kaiju {number}', 'body': f'What {number} changes'}))
        files = {'docker-compose.yml': f'# {number}', 'codename_kaiju.py': f'# {number}\n{OLDER}', 'rescue.py': f'{self.rescue}# {number}\n'}
        for name, text in files.items():
            self.write(f'releases/{tag}/{name}', text)
        image = image or hashlib.sha256(number.encode()).hexdigest()
        text = versionfile.text(number, 'c' * 40, f'{versionfile.IMAGE}@sha256:{image}', {n: t.encode() for n, t in files.items()},
                                'https://api.github.com/repos/x/y/releases',
                                ALTMOUNT if tuple(map(int, number.split('-')[0].split('.'))) < ONE_CONTAINER else None)
        if not updater:
            text = json.dumps({k: v for k, v in json.loads(text).items() if k not in ('compose', 'helper', 'rescue', 'place')})
        self.write(f'releases/{tag}/{versionfile.FILE}', text)
        return self.path(f'releases/{tag}')

    def signed_draft(self, number, **built):
        """A draft signed by the owner, all of it saved here with its signature as `signversion.py` leaves it. One that is there is signed again."""
        draft = self.path(f'releases/v{number}')
        if not os.path.exists(draft):
            self.release(number, draft=True, **built)
        files = {}
        for name in os.listdir(draft):
            with open(os.path.join(draft, name), 'rb') as f:
                files[name] = f.read()
        about = json.loads(files.pop('.about'))
        data = files[versionfile.FILE]
        with mock.patch.object(signversion, 'SIGNED_FOLDER', os.path.dirname(self.kept(number))):
            signversion.save(number, data, self.key.sign(data), {'name': about['name'], 'body': about['body']}, files)
        return draft

    def kept(self, number):
        return os.path.join(self.home, '.local', 'share', 'kaijuflow-signed', 'v' + number)

    def holds(self, number):
        """Whether the record says that this Version passed whole. The test never puts the signature on, passed or not."""
        self.assertNotIn(versionfile.FILE + '.sig', os.listdir(self.path(f'releases/v{number}')))
        with mock.patch.object(signversion, 'SIGNED_FOLDER', os.path.dirname(self.kept(number))), mock.patch.dict(os.environ, self.env):
            with open(os.path.join(self.kept(number), versionfile.FILE), 'rb') as f:
                data = f.read()
            try:
                signversion.refuse_untested(number, data)
            except signversion.Stop:
                return False
            return True

    def run_tool(self, *args, timeout=120, env=None):
        """(exit code, all it said) of `versiontest.py <args>`."""
        r = subprocess.run([sys.executable, '-I', self.path('repo/tools/brain/versiontest.py'), *args],
                           env={**self.env, 'GH_TOKEN': 'the owners', 'GITHUB_TOKEN': 'the owners', **(env or {})},
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        self.assertNotIn('Traceback', r.stdout)
        return r.returncode, r.stdout

    def calls(self, *starts):
        """The machine's calls so far that start with one of `starts`."""
        if not os.path.exists(self.path('calls')):
            return []
        with open(self.path('calls')) as f:
            return [line for line in f.read().splitlines() if line.startswith(starts)]


class PassTest(VersionTestCase):
    def test_only_the_newest_published_version_with_the_updater_is_tried(self):
        """Of several older published Versions, only the newest with the Updater is tried; Test Versions and later Versions are skipped.
        Both here are one container, so no AltMount is looked for."""
        self.release('0.1.0', updater=False)
        for number in ('0.1.1-test.2', '0.1.1', '0.1.2', '0.1.10', '0.2.0'):
            self.release(number)
        self.signed_draft('0.1.3')
        code, said = self.run_tool('0.1.3')
        self.assertEqual(code, 0, said)
        self.assertIn('Codename: Kaiju 0.1.3: the update from 0.1.2\n', said)
        self.assertEqual([line for line in said.splitlines() if line.startswith('Passed')],
                         ['Passed: the update from 0.1.2', 'Passed: the forced failure from 0.1.2'])
        self.assertNotIn('0.1.1', said)
        self.assertTrue(self.holds('0.1.3'), said)
        # each on a blank machine, which ends blank and off
        self.assertEqual(self.calls('start', 'stop', 'reset'), ['reset', 'start'] * 2 + ['reset'])

    def test_with_no_older_updater_it_is_tried_from_the_newest_test_version(self):
        """0.1.1's own case. A Test Version is tried from the one before it, never from a Version, and passes the same way."""
        self.release('0.1.0', updater=False)
        for number in ('0.1.1-test.2', '0.1.1-test.10'):
            self.release(number)
        self.signed_draft('0.1.1')
        code, said = self.run_tool('v0.1.1')
        self.assertEqual(code, 0, said)
        self.assertIn('Passed: the update from 0.1.1-test.10\n', said)
        self.assertIn('Passed: the forced failure from 0.1.1-test.10\n', said)
        self.assertNotIn('test.2', said)
        self.assertTrue(self.holds('0.1.1'))

        self.write('releases/v0.1.1/.about', json.dumps({'isDraft': False, 'isPrerelease': False, 'name': '', 'body': ''}))
        self.signed_draft('0.1.2-test.1')
        code, said = self.run_tool('0.1.2-test.1')
        self.assertEqual(code, 0, said)
        self.assertIn('Passed: the update from 0.1.1-test.10\n', said)
        self.assertNotIn('from 0.1.1\n', said)
        self.assertTrue(self.holds('0.1.2-test.1'))

    def test_what_passed_is_not_run_again_for_the_same_draft(self):
        self.release('0.1.1')
        draft = self.signed_draft('0.1.2')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        self.assertEqual(said.rstrip().splitlines()[-1], 'Next: the owner types, in a terminal window of their own: '
                         'ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py finish 0.1.2')
        starts = self.calls('start')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        self.assertEqual(self.calls('start'), starts)
        self.signed_draft('0.1.2')  # signed again, with the same Version file: what passed still counts
        self.assertTrue(self.holds('0.1.2'))
        # built again: another Version file, signed again, and tested from the start
        shutil.rmtree(draft)
        self.signed_draft('0.1.2', image='e' * 64)
        self.assertFalse(self.holds('0.1.2'))
        self.assertEqual(self.run_tool('0.1.2')[0], 0)
        self.assertEqual(self.calls('start'), starts * 2)
        self.assertTrue(self.holds('0.1.2'))

    def test_a_record_cut_off_at_its_very_end_says_that_the_machine_was_not_heard_to_be_off(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.assertEqual(self.run_tool('0.1.2')[0], 0)
        self.assertNotIn('not heard', self.run_tool('0.1.2')[1])  # whole: nothing to say
        path = os.path.join(self.kept('0.1.2'), 'tested.json')
        with open(path) as f:
            record = json.load(f)
        with open(path, 'w') as f:
            json.dump({**record, 'done': False}, f)
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        self.assertIn('It was not heard that the blank machine is off', said)
        self.assertTrue(self.holds('0.1.2'))

    def test_a_version_published_since_it_passed_is_tried_too_before_it_counts(self):
        self.release('0.1.1')
        self.signed_draft('0.1.3')
        self.assertEqual(self.run_tool('0.1.3')[0], 0)
        self.release('0.1.2')
        self.write('fault', 'failure not seen')  # the update from 0.1.2 passes, the forced failure does not
        code, said = self.run_tool('0.1.3')
        self.assertEqual(code, 1, said)
        self.assertFalse(self.holds('0.1.3'))
        os.remove(self.path('fault'))
        self.assertEqual(self.run_tool('0.1.3')[0], 0)
        self.assertTrue(self.holds('0.1.3'))

    def test_it_needs_only_what_was_saved_and_no_key(self):
        """#1287: the draft itself is never asked for, no key of the owner's reaches GitHub or the machine, and no signature goes on."""
        self.release('0.1.1')
        shutil.rmtree(self.signed_draft('0.1.2'))
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        with open(self.path('asked')) as f:
            asked = f.read()
        self.assertIn('no key: release download v0.1.1', asked)
        for words in ('with the key', 'v0.1.2', 'upload'):
            self.assertNotIn(words, asked)
        self.assertRegex(said.splitlines()[-1], r'^Next: .*release\.py finish 0\.1\.2$')

    def test_forced_failure_ends_at_the_first_went_back_without_waiting_for_a_second_try(self):
        """With no recorded click, no second try comes; the forced failure must not wait out the 5-minute window."""
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        # 5 * MINUTE = 30 s with KF_STAND_IN_MINUTE=6; without the dead wait both steps finish in a few seconds.
        code, said = self.run_tool('0.1.2', timeout=15, env={'KF_STAND_IN_MINUTE': '6'})
        self.assertEqual(code, 0, said)
        self.assertIn('Passed: the forced failure from 0.1.1\n', said)
        self.assertEqual(said.count('went back'), 1, said)


class HoldTest(VersionTestCase):
    """What does not pass leaves the draft without its signature."""

    def test_each_way_to_go_wrong(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        for fault, step, words in (
                ('no install', 'update', 'could not be installed'),
                ('nothing changed', 'update', 'ended with "nothing changed": the download failed'),
                ('old helper stays', 'update', "the Kaiju Version Helper is not 0.1.2's"),
                ('old rescue program stays', 'update', "the rescue program is not 0.1.2's"),
                ('settings lost', 'update', 'does not take the login'),
                # 0.1.1 runs AltMount and 0.1.2 does not: its container must go with the update, and its folder stay and come back
                ('AltMount still runs', 'update', "0.1.2's containers are not what runs"),
                ('copy without AltMount', 'update', "there is no whole copy of 0.1.1's settings"),
                ('AltMount not put back', 'forced failure', 'a settings folder was not kept'),
                ('settings not put back', 'forced failure', 'a settings folder was not kept'),
                ('failure not seen', 'forced failure', 'ended with "updated"')):
            with self.subTest(fault):
                self.write('fault', fault)
                code, said = self.run_tool('0.1.2')
                self.assertEqual(code, 1, said)
                self.assertIn(words, said)
                self.assertIn(f'did not pass: the {step} from 0.1.1. Do not publish it.', said)
                self.assertFalse(self.holds('0.1.2'))
                self.assertEqual(self.calls('start', 'stop', 'reset')[-1], 'stop')  # off, its disk kept
                with open(os.path.join(self.kept('0.1.2'), f"the-{step.replace(' ', '-')}-from-0.1.1.log")) as f:
                    self.assertIn('what the laptop logged', f.read())

    def test_a_version_the_older_one_never_offers_does_not_pass(self):
        """Its rescue program, with the keys the laptop trusts, does not find the signature right."""
        self.release('0.1.1')
        self.rescue = test_signature.rescue_program(test_signature.ThrowawayKey().public)
        self.signed_draft('0.1.2')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 1, said)
        self.assertIn("0.1.1's helper never offered 0.1.2", said)
        self.assertFalse(self.holds('0.1.2'))

    def test_what_is_not_ready_is_refused_before_the_machine_is_touched(self):
        def refused(words, *args):
            code, said = self.run_tool(*(args or ['0.1.2']))
            self.assertEqual(code, 1, said)
            self.assertIn(words, said)
            self.assertEqual(self.calls('start', 'stop', 'reset'), [])
        refused('not signed yet')
        self.release('0.1.2', draft=True)
        refused('not signed yet')
        self.signed_draft('0.1.2')
        refused('nothing to update from')
        self.release('0.1.1')
        self.write('on', '')
        refused('The blank machine is on')
        os.remove(self.path('on'))
        shutil.rmtree(self.path('home/kf-test-machine'))
        refused('is not on this computer')

    def test_saved_files_that_do_not_fit_the_signed_version_file_stop_it_before_the_machine(self):
        self.release('0.1.1')
        kept = os.path.relpath(self.kept('0.1.2'), self.top)

        def other_version_file():
            text = versionfile.text('0.1.2', 'd' * 40, f'{versionfile.IMAGE}@sha256:' + 'a' * 64, dict.fromkeys(versionfile.PARTS.values(), b''), '')
            for name in (versionfile.FILE, f'files/{versionfile.FILE}'):
                self.write(f'{kept}/{name}', text)
        for words, change in (
                ('The saved docker-compose.yml of', lambda: self.write(f'{kept}/files/docker-compose.yml', 'another')),
                ('The saved rescue.py of', lambda: os.remove(self.path(f'{kept}/files/rescue.py'))),
                (f'The saved {versionfile.FILE} of', lambda: self.write(f'{kept}/files/{versionfile.FILE}', '{}')),
                ('is not the one that was signed', other_version_file),
                ('is not the one that was signed', lambda: self.write(f'{kept}/{versionfile.FILE}.sig', 'x' * 64)),
                ('is not whole', lambda: os.remove(self.path(f'{kept}/about.json'))),
                ('is not whole', lambda: self.write(f'{kept}/about.json', '[]')),
                ('is not whole', lambda: os.remove(self.path(f'{kept}/{versionfile.FILE}'))),
                ('is not whole', lambda: shutil.rmtree(self.path(f'{kept}/files')))):
            with self.subTest(words):
                self.signed_draft('0.1.2')
                change()
                code, said = self.run_tool('0.1.2')
                self.assertEqual(code, 1, said)
                self.assertIn(words, said)
                self.assertIn('ck-owner python3 -I ~/code/Lair-of-the-Monsters/tools/brain/release.py sign 0.1.2', said)
                self.assertEqual(self.calls('start', 'stop', 'reset'), [])
                self.assertFalse(os.path.exists(os.path.join(self.kept('0.1.2'), 'tested.json')))

    def test_a_machine_that_does_not_start_is_said(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('check-plays', '')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 1, said)
        self.assertIn('a check is playing', said)
        self.assertFalse(self.holds('0.1.2'))

    def test_anything_else_shows_the_commands(self):
        for args in ([], ['0.1'], ['0.1.2', 'now'], ['stand-in'], ['stand-in', '0.1.2', 'off'], ['--help']):
            code, said = self.run_tool(*args)
            self.assertEqual(code, 2, said)
            self.assertIn('versiontest.py 0.1.2', said)


class StandInTest(VersionTestCase):
    """`versiontest.py stand-in`: the list alone, for #582's unsigned and changed files."""

    def listed(self):
        with open(self.path('machine/etc/codename-kaiju/place')) as f:
            self.place = f.read().strip()
        with urllib.request.urlopen(self.place) as r:
            release, = json.load(r)
        files = {}
        for asset in release['assets']:
            with urllib.request.urlopen(asset['browser_download_url']) as r:
                files[asset['name']] = r.read()
        return release, files

    def test_a_release_is_served_whole_unsigned_or_changed(self):
        draft = self.signed_draft('0.1.1-test.2')
        self.write('releases/v0.1.1-test.2/.about', json.dumps({
            'isDraft': False, 'isPrerelease': True, 'name': 'Codename: Kaiju 0.1.1-test.2', 'body': 'What it changes'}))
        right = {}
        for name in ('docker-compose.yml', 'codename_kaiju.py', 'rescue.py', versionfile.FILE):
            with open(os.path.join(draft, name), 'rb') as f:
                right[name] = f.read()
        with open(os.path.join(self.kept('0.1.1-test.2'), versionfile.FILE + '.sig'), 'rb') as f:
            signature = {versionfile.FILE + '.sig': f.read()}
        self.assertIn('The blank machine is off', self.run_tool('stand-in', '0.1.1-test.2')[1])
        subprocess.run([self.path('home/kf-test-machine/start')], env=self.env, check=True, capture_output=True)

        self.assertEqual(self.run_tool('stand-in', '0.1.1-test.2')[0], 0)
        release, files = self.listed()
        self.assertEqual(files, {**right, **signature})
        self.assertEqual((release['tag_name'], release['draft'], release['prerelease'], release['body']),
                         ('v0.1.1-test.2', False, True, 'What it changes'))
        self.assertEqual(self.calls('systemctl'), ['systemctl restart codename-kaiju-helper.service'])
        with urllib.request.urlopen(self.place + '?per_page=100&page=2') as r:
            self.assertEqual(json.load(r), [])
        for path in ('/download/v0.1.1-test.2/none', '/download/v0.1.1-test.2/.about.json', '/download/../plan.json'):
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(self.place + path)
            e.exception.close()
            self.assertEqual(e.exception.code, 404)

        self.assertEqual(self.run_tool('stand-in', '0.1.1-test.2', 'unsigned')[0], 0)
        self.assertEqual(self.listed()[1], right)

        self.assertEqual(self.run_tool('stand-in', '0.1.1-test.2', 'changed')[0], 0)
        files = self.listed()[1]
        before, after = right.pop(versionfile.FILE), files.pop(versionfile.FILE)
        self.assertEqual(files, {**right, **signature})
        self.assertEqual(len(after), len(before))
        self.assertEqual(sum(a != b for a, b in zip(after, before)), 1)
        self.assertIsNone(versionfile.fault(json.loads(after), '0.1.1-test.2'))

    def test_the_machines_program_refuses_to_run_anywhere_else(self):
        r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'versiontest_inside.py'), 'stand-in'], env={},
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2, r)
        self.assertIn('only on the blank test machine', r.stderr)


class MemoryWaitTest(VersionTestCase):
    """Short of memory: says free and missing at once, again every 30s, stops after 10 minutes."""

    def test_short_of_memory_reports_free_and_missing_every_30s_and_proceeds_when_freed(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('meminfo', 'MemTotal:       16777216 kB\nMemAvailable:    4194304 kB\n')
        with subprocess.Popen(
            [sys.executable, '-I', self.path('repo/tools/brain/versiontest.py'), '0.1.2'],
            env={**self.env, 'KF_STAND_IN_MINUTE': '0.1'},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL,
        ) as p:
            lines, waiting = [], []
            for line in p.stdout:
                lines.append(line)
                if 'Waiting for memory' in line:
                    waiting.append(line)
                    if len(waiting) == 2:
                        self.write('meminfo', 'MemTotal:       16777216 kB\nMemAvailable:    8388608 kB\n')
            code, said = p.wait(timeout=30), ''.join(lines)
        self.assertEqual(code, 0, said)
        self.assertGreaterEqual(len(waiting), 2, said)
        self.assertIn('4096 MiB', waiting[0])
        self.assertIn('2048 MiB', waiting[0])
        self.assertIn('4.0 GB', waiting[0])
        self.assertIn('2.0 GB', waiting[0])
        self.assertTrue(self.holds('0.1.2'), said)

    def test_short_of_memory_stops_after_ten_minutes_with_nothing_half_done(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('meminfo', 'MemTotal:       16777216 kB\nMemAvailable:    4194304 kB\n')
        code, said = self.run_tool('0.1.2', env={'KF_STAND_IN_MINUTE': '0.06'})
        self.assertEqual(code, 1, said)
        waiting = [line for line in said.splitlines() if 'Waiting for memory' in line]
        self.assertGreaterEqual(len(waiting), 3, said)
        self.assertIn('4096 MiB', waiting[0])
        self.assertIn('2048 MiB', waiting[0])
        self.assertIn('10 minutes', said)
        self.assertEqual(self.calls('start', 'stop', 'reset'), [])
        self.assertFalse(self.holds('0.1.2'))
        self.assertFalse(os.path.exists(os.path.join(self.kept('0.1.2'), 'tested.json')))

    def test_start_refusing_once_for_memory_waits_and_passes(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('home/kf-test-machine/start', '''#!/bin/sh
echo "start${1:+ $*}" >> $T/calls
if [ ! -e "$T/refused-once" ]; then
  touch "$T/refused-once"
  echo "not started: under 6 GB of memory available (start --wait waits for it)"
  exit 1
fi
mkdir -p $T/machine$(getent passwd $(id -un) | cut -d: -f6); touch $T/on; echo on
''')
        code, said = self.run_tool('0.1.2', env={'KF_STAND_IN_MINUTE': '0.06'})
        self.assertEqual(code, 0, said)
        self.assertEqual(self.calls('start'), ['start', 'start', 'start'])
        self.assertTrue(self.holds('0.1.2'), said)

    def test_start_keeping_memory_refusal_stops_after_ten_minutes(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('home/kf-test-machine/start', '''#!/bin/sh
echo "start${1:+ $*}" >> $T/calls
echo "not started: under 6 GB of memory available (start --wait waits for it)"
exit 1
''')
        code, said = self.run_tool('0.1.2', env={'KF_STAND_IN_MINUTE': '0.06'})
        self.assertEqual(code, 1, said)
        self.assertIn('10 minutes', said)
        self.assertGreaterEqual(len(self.calls('start')), 2, said)
        self.assertFalse(self.holds('0.1.2'))
        self.assertFalse(os.path.exists(os.path.join(self.kept('0.1.2'), 'tested.json')))

    def test_start_refusing_for_another_reason_is_not_retried(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('check-plays', '')
        code, said = self.run_tool('0.1.2', env={'KF_STAND_IN_MINUTE': '0.06'})
        self.assertEqual(code, 1, said)
        self.assertIn('a check is playing', said)
        self.assertEqual(self.calls('start'), ['start'])
        self.assertFalse(self.holds('0.1.2'))


class LiveOutputAndHeartbeatTest(VersionTestCase):
    """Machine script output streams live (and stays in failure messages), and long steps emit a heartbeat every 30s."""

    def test_machine_script_output_shows_live_and_stays_in_failure_message(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('home/kf-test-machine/start', '''#!/bin/sh
echo "booting blank machine"
while [ ! -e "$T/go" ]; do sleep 0.02; done
echo "not started: a check is playing"
exit 1
''')
        saw_live = False
        with subprocess.Popen(
            [sys.executable, '-I', self.path('repo/tools/brain/versiontest.py'), '0.1.2'],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL,
        ) as p:
            lines = []
            for line in p.stdout:
                lines.append(line)
                if 'booting blank machine' in line and not saw_live:
                    saw_live = True
                    self.write('go', '')
            code, said = p.wait(timeout=30), ''.join(lines)
        self.assertTrue(saw_live, said)
        self.assertEqual(code, 1, said)
        self.assertIn("The blank machine's `start` says:", said)
        tail = said.split("The blank machine's `start` says:", 1)[1]
        self.assertIn('booting blank machine', tail)
        self.assertIn('not started: a check is playing', tail)

    def test_long_step_prints_a_line_at_least_every_30_seconds(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        self.write('home/kf-test-machine/start', '''#!/bin/sh
echo "start${1:+ $*}" >> $T/calls
sleep 0.16
mkdir -p $T/machine$(getent passwd $(id -un) | cut -d: -f6); touch $T/on; echo on
''')
        self.write('inside/apt-get', '''#!/bin/sh
echo "apt-get $*" >> $T/calls
case "$*" in *install*docker.io*docker-compose-v2*) sleep 0.2; touch $KF_STAND_IN_ROOT/docker-is-in;; esac
''')
        code, said = self.run_tool('0.1.2', env={'KF_STAND_IN_MINUTE': '0.1'})
        self.assertEqual(code, 0, said)
        heartbeats = [line for line in said.splitlines() if 'still running:' in line]
        self.assertGreaterEqual(len(heartbeats), 3, said)


class ProgressFileTest(VersionTestCase):
    """A progress file beside tested.json holds step, start and last duration; right after stop + rerun; no secret."""

    def read_progress(self, number):
        path = os.path.join(self.kept(number), 'progress.json')
        with open(path, encoding='utf-8') as f:
            raw = f.read()
        return raw, json.loads(raw)

    def test_progress_file_tracks_step_start_last_duration_and_holds_no_secret(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        raw, prog = self.read_progress('0.1.2')
        self.assertEqual(prog['version'], '0.1.2')
        self.assertEqual(prog['status'], 'done')
        self.assertEqual(prog['step'], 'the forced failure from 0.1.1')
        self.assertTrue(prog['stepStartedAt'].endswith('Z'), prog)
        self.assertEqual(prog['passed'], ['the update from 0.1.1', 'the forced failure from 0.1.1'])
        self.assertGreater(prog['durations']['the update from 0.1.1'], 0)
        self.assertGreater(prog['durations']['the forced failure from 0.1.1'], 0)
        self.assertNotIn("the machine's password", raw)

        # Publish 0.1.2 and test 0.1.3: while step 1 runs, progress.json already shows lastDurationSeconds from 0.1.2.
        self.write('releases/v0.1.2/.about', json.dumps({
            'isDraft': False, 'isPrerelease': False, 'name': 'Codename: Kaiju 0.1.2', 'body': 'What 0.1.2 changes'}))
        self.signed_draft('0.1.3')
        self.write('home/kf-test-machine/start', '''#!/bin/sh
echo "start${1:+ $*}" >> $T/calls
echo "paused-for-progress"
while [ ! -e "$T/go" ]; do sleep 0.02; done
mkdir -p $T/machine$(getent passwd $(id -un) | cut -d: -f6); touch $T/on; echo on
''')
        mid_prog = None
        with subprocess.Popen(
            [sys.executable, '-I', self.path('repo/tools/brain/versiontest.py'), '0.1.3'],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL,
        ) as p:
            lines = []
            for line in p.stdout:
                lines.append(line)
                if 'paused-for-progress' in line and mid_prog is None:
                    _, mid_prog = self.read_progress('0.1.3')
                    self.write('go', '')
            code, said = p.wait(timeout=30), ''.join(lines)
        self.assertEqual(code, 0, said)
        self.assertIsNotNone(mid_prog)
        self.assertEqual(mid_prog['status'], 'running')
        self.assertEqual(mid_prog['step'], 'the update from 0.1.2')
        self.assertTrue(mid_prog['stepStartedAt'].endswith('Z'), mid_prog)
        self.assertIsInstance(mid_prog['lastDurationSeconds'], (int, float))
        self.assertGreater(mid_prog['lastDurationSeconds'], 0)

    def test_progress_file_is_right_after_a_stop_and_a_second_run(self):
        self.release('0.1.1')
        self.signed_draft('0.1.2')
        # Pause on the second start (forced failure) so we can stop it cleanly with SIGTERM.
        self.write('home/kf-test-machine/start', '''#!/bin/sh
echo "start${1:+ $*}" >> $T/calls
if [ -e "$T/pause-next" ]; then
  echo "ready-to-stop"
  while [ ! -e "$T/never" ]; do sleep 0.05; done
fi
touch "$T/pause-next"
mkdir -p $T/machine$(getent passwd $(id -un) | cut -d: -f6); touch $T/on; echo on
''')
        with subprocess.Popen(
            [sys.executable, '-I', self.path('repo/tools/brain/versiontest.py'), '0.1.2'],
            env=self.env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL,
        ) as p:
            lines = []
            for line in p.stdout:
                lines.append(line)
                if 'ready-to-stop' in line:
                    p.terminate()
            code, said = p.wait(timeout=30), ''.join(lines)
        self.assertNotEqual(code, 0, said)
        _, stopped = self.read_progress('0.1.2')
        self.assertEqual(stopped['status'], 'stopped')
        self.assertEqual(stopped['step'], 'the forced failure from 0.1.1')
        self.assertEqual(stopped['passed'], ['the update from 0.1.1'])
        self.assertTrue(stopped['stepStartedAt'].endswith('Z'), stopped)

        # Second run resumes from step 2 and finishes cleanly.
        self.write('home/kf-test-machine/start', MACHINE['start'])
        code, said = self.run_tool('0.1.2')
        self.assertEqual(code, 0, said)
        self.assertIn('Passed before: the update from 0.1.1', said)
        _, done = self.read_progress('0.1.2')
        self.assertEqual(done['status'], 'done')
        self.assertEqual(done['step'], 'the forced failure from 0.1.1')
        self.assertEqual(done['passed'], ['the update from 0.1.1', 'the forced failure from 0.1.1'])
        self.assertGreaterEqual(done['stepStartedAt'], stopped['stepStartedAt'])
        self.assertIn('the update from 0.1.1', done['durations'])
        self.assertIn('the forced failure from 0.1.1', done['durations'])


class RehearsalTest(VersionTestCase):
    """`versiontest.py rehearse <published>`: published files + signature, newest before it, no pass record."""

    def published_signed(self, number):
        folder = self.release(number, draft=False)
        with open(os.path.join(folder, versionfile.FILE), 'rb') as f:
            sig = self.key.sign(f.read())
        with open(os.path.join(folder, versionfile.FILE + '.sig'), 'wb') as f:
            f.write(sig)
        return folder

    def test_rehearsal_uses_published_version_from_newest_before_it_and_leaves_no_pass_record(self):
        self.release('0.1.0', updater=False)
        self.release('0.1.1')
        self.release('0.1.2')
        self.published_signed('0.1.3')
        self.release('0.2.0')
        code, said = self.run_tool('rehearse', '0.1.3')
        self.assertEqual(code, 0, said)
        self.assertIn('Passed: the update from 0.1.2\n', said)
        self.assertIn('Passed: the forced failure from 0.1.2\n', said)
        self.assertNotIn('0.1.1', said)
        self.assertNotIn('0.2.0', said)
        self.assertFalse(os.path.exists(self.kept('0.1.3')), 'rehearsal must not write in kaijuflow-signed/v<number>')
        prog_path = os.path.join(self.home, '.local', 'share', 'kaijuflow-signed', 'rehearsal', 'v0.1.3', 'progress.json')
        with open(prog_path, encoding='utf-8') as f:
            prog = json.load(f)
        self.assertEqual(prog['status'], 'done')
        self.assertTrue(prog['rehearsal'])
        with open(self.path('asked')) as f:
            self.assertNotIn('with the key', f.read())
        # not even put in the record's place
        self.release('0.1.1-test.1')
        self.signed_draft('0.1.3-test.1')
        with open(os.path.join(self.kept('0.1.3-test.1'), versionfile.FILE), 'rb') as f:
            fits = {**prog, 'versionFile': versionfile.fingerprint(f.read()), 'done': True,
                    'passed': ['the update from 0.1.1-test.1', 'the forced failure from 0.1.1-test.1']}
        for rehearsal, passed in ((True, False), (False, True)):
            with open(os.path.join(self.kept('0.1.3-test.1'), 'tested.json'), 'w') as f:
                json.dump({**fits, 'rehearsal': rehearsal}, f)
            self.assertEqual(self.holds('0.1.3-test.1'), passed)

    def test_rehearsal_refuses_draft_or_unsigned_published_version(self):
        self.release('0.1.1')
        self.signed_draft('0.1.3')
        code, said = self.run_tool('rehearse', '0.1.3')
        self.assertEqual(code, 1, said)
        self.assertIn('There is no published Codename: Kaiju 0.1.3', said)
        self.assertNotIn('ck-owner', said)
        self.assertEqual(self.calls('start', 'stop', 'reset'), [])

        folder = self.release('0.1.2')
        code, said = self.run_tool('rehearse', '0.1.2')
        self.assertEqual(code, 1, said)
        self.assertEqual(self.calls('start', 'stop', 'reset'), [])

        with open(os.path.join(folder, versionfile.FILE + '.sig'), 'wb') as f:
            f.write(b'not a valid signature')
        code, said = self.run_tool('rehearse', '0.1.2')
        self.assertEqual(code, 1, said)
        self.assertIn('signature', said)
        self.assertEqual(self.calls('start', 'stop', 'reset'), [])


if __name__ == '__main__':
    unittest.main()

"""The part of the test before every publish that runs on the blank machine (#707, spec #574). versiontest.py sends it there
with the files it needs and starts it as root, with sudo; it refuses to run on any other computer.

    versiontest_inside.py update <plan>     the older Version installed, then updated to the new one
    versiontest_inside.py failure <plan>    the same, but the new Version's Codename: Kaiju is killed each time it starts
    versiontest_inside.py stand-in          only the stand-in for the Releases list, for a Codename: Kaiju that is installed
    versiontest_inside.py serve             the stand-in's own loop, started by the others

The stand-in gives the Releases in the folder `releases` beside this file in the form of GitHub's list, each as a published
one. It reads the folder anew for each question, so a file changed there is changed for Codename: Kaiju. /etc/codename-kaiju/place, which
only root can write, points the Kaiju Version Helper at it. It listens on the machine's own address, as Codename: Kaiju, in its
container, reads the list too.

What is asked and read goes by spec #574's fixed forms: the request file, the result file and the helper's folder.
"""
import contextlib
import glob
import hashlib
import http.server
import json
import os
import pwd
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MACHINE = 'kf-test'  # the blank machine's name (~/kf-test-machine/seed/meta-data)
ROOT = os.environ.get('KF_STAND_IN_ROOT', '')  # only the tests set these two
MINUTE = float(os.environ.get('KF_STAND_IN_MINUTE', 60))  # seconds
PLACE = ROOT + '/etc/codename-kaiju/place'
HELPER = ROOT + '/usr/local/lib/codename-kaiju/codename_kaiju.py'
RESCUE = os.path.join(os.path.dirname(HELPER), 'rescue.py')
HELPER_UNIT = 'codename-kaiju-helper.service'
MARK = 'blank-machine-test'  # a file of this test's in each settings folder
LOGIN = {'username': 'tester', 'password': 'the blank machine test'}  # made up, and gone with the machine's disk


class Stop(Exception):
    """The test did not pass; the message says why."""


def say(words):
    print(words, flush=True)


def read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def read_json(path):
    """A small JSON object, or {} while it is not there."""
    try:
        data = json.loads(read(path))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def run(*argv, **more):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **more)


def wait(minutes, look, why):
    """What `look` gives once that is something; Stop with why() after `minutes`."""
    until = time.monotonic() + minutes * MINUTE
    while True:
        found = look()
        if found:
            return found
        if time.monotonic() > until:
            raise Stop(why())
        time.sleep(MINUTE / 60)


# --- The stand-in for the Releases list
def releases(address):
    """The folder's Releases as GitHub's list gives them: the fields installed copies read, and a few more."""
    found = []
    for tag in sorted(os.listdir(os.path.join(HERE, 'releases')), reverse=True):
        folder = os.path.join(HERE, 'releases', tag)
        about = read_json(os.path.join(folder, '.about.json'))
        assets = [{'name': name, 'state': 'uploaded', 'size': os.path.getsize(os.path.join(folder, name)),
                   'browser_download_url': f'{address}/download/{tag}/{name}'}
                  for name in sorted(os.listdir(folder)) if not name.startswith('.')]
        found.append({'tag_name': tag, 'name': about.get('name'), 'body': about.get('body'), 'draft': False,
                      'prerelease': '-test.' in tag, 'html_url': f'{address}/tag/{tag}', 'assets': assets})
    return found


class List(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        file = re.fullmatch(r'/releases/download/(v[\w.-]+)/(\w[\w.-]*)', url.path)
        kind, data = 'application/octet-stream', None
        if url.path == '/releases':
            first = urllib.parse.parse_qs(url.query).get('page', ['1']) == ['1']  # as GitHub: past the last page, nothing
            host, port = self.server.server_address
            kind, data = 'application/json', json.dumps(releases(f'http://{host}:{port}/releases') if first else []).encode()
        elif file:
            with contextlib.suppress(OSError), open(os.path.join(HERE, 'releases', *file.groups()), 'rb') as f:
                data = f.read()
        self.send_response(404 if data is None else 200)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data or b'')))
        self.end_headers()
        self.wfile.write(data or b'')


def own_address():
    """The machine's own address, which Codename: Kaiju's container reaches too. Nothing is sent."""
    if ROOT:
        return '127.0.0.1'
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(('1.1.1.1', 53))
        return s.getsockname()[0]


def serve():
    server = http.server.ThreadingHTTPServer((own_address(), 0), List)
    os.makedirs(os.path.dirname(PLACE), mode=0o755, exist_ok=True)
    with open(PLACE + '.new', 'w') as f:
        f.write('http://{}:{}/releases\n'.format(*server.server_address))
    os.chmod(PLACE + '.new', 0o644)
    os.replace(PLACE + '.new', PLACE)
    server.serve_forever()


def start_stand_in():
    """Starts it, in place of one from before, and leaves it running when this program ends."""
    with contextlib.suppress(FileNotFoundError):
        os.remove(PLACE)
    with open(os.path.join(HERE, 'stand-in.log'), 'a') as log:
        subprocess.Popen([sys.executable, '-I', os.path.abspath(__file__), 'serve'], stdin=subprocess.DEVNULL, stdout=log,
                         stderr=log, start_new_session=True)
    wait(5, lambda: os.path.exists(PLACE), lambda: 'the stand-in for the Releases list did not start')
    with urllib.request.urlopen(read(PLACE).strip(), timeout=10) as r:
        say('The Releases list Codename: Kaiju will see: ' + ', '.join(rel['tag_name'] for rel in json.load(r)))


def fingerprint(path):
    with open(path, 'rb') as f:
        return 'sha256:' + hashlib.sha256(f.read()).hexdigest()


# --- The older Version, installed as on any laptop
def get_docker():
    say('Getting Docker, from Ubuntu')
    env = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive'}
    steps = (('update',), ('-o', 'DPkg::Lock::Timeout=900', 'install', '-y', 'docker.io', 'docker-compose-v2'))
    for step in steps:
        for left in range(9, -1, -1):  # Ubuntu's own updates can hold the lock just after a start
            r = run('apt-get', *step, env=env)
            if r.returncode == 0:
                break
            if not left:
                raise Stop(f"Docker could not be installed: apt-get {' '.join(step)} said\n{r.stdout[-2000:]}")
            time.sleep(MINUTE / 2)


class Laptop:
    """The machine with Codename: Kaiju on it: what the user would see there."""

    def __init__(self, plan):
        self.older, self.new = plan['older'], plan['new']  # both Version files, read
        self.home = ROOT + pwd.getpwnam(os.environ['SUDO_USER']).pw_dir
        self.folder = os.path.join(self.home, 'codename-kaiju')
        self.config = os.path.join(self.folder, 'config')
        self.killed = 0
        # AltMount's folder too when the older Version runs AltMount (up to 0.8.0): it stays through the update, and comes back
        self.settings = ('config', 'altmount') if self.older.get('altmount') else ('config',)

    def install(self):
        number = self.older['version']
        say(f'Installing Codename: Kaiju {number}')
        r = run(sys.executable, '-I', os.path.join(HERE, 'codename_kaiju.py'), 'install', 'v' + number, cwd=self.home)
        if r.returncode != 0:
            raise Stop(f'Codename: Kaiju {number} could not be installed:\n{r.stdout[-2000:]}')
        # Older published installers (0.2.0, 0.3.0) start the helper before writing rescue.py; restarting once install
        # finishes avoids the 0.2s race where the first check misses rescue.py and sleeps 6 hours.
        run('systemctl', 'restart', HELPER_UNIT)
        wait(10, lambda: self.ask('setup'), lambda: f'Codename: Kaiju {number} did not take a login')
        self.mark('before')

    def ask(self, what):
        """Whether Codename: Kaiju takes the test's login: `setup` makes it, `login` signs in with it."""
        port = re.search(r'^CODENAME_KAIJU_PORT=(\d+)$', read(os.path.join(self.folder, '.env')), re.M).group(1)
        request = urllib.request.Request(f'http://127.0.0.1:{port}/api/auth/{what}', json.dumps(LOGIN).encode(),
                                         {'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status == 200
        except OSError:
            return False

    def marks(self, folder=None):
        return [os.path.join(folder or self.folder, part, MARK) for part in self.settings]

    def mark(self, words):
        for path in self.marks():
            with open(path, 'w') as f:
                f.write(words)

    def kept(self, folder=None):
        """Whether each settings folder there, or in the copy `folder`, is as it was before the update."""
        return all(os.path.exists(p) and read(p) == 'before' for p in self.marks(folder))

    def containers(self):
        """{id: the image's fingerprint} of the containers that run."""
        ids = run('docker', 'ps', '-q').stdout.split()
        lines = run('docker', 'inspect', '--format', '{{.Id}} {{.Config.Image}}', *ids).stdout.splitlines() if ids else []
        return dict(re.findall(r'^(\S+) \S*@(sha256:[0-9a-f]{64})$', '\n'.join(lines), re.M))

    def kill_the_new(self):
        """The forced failure: each time the new Version's Codename: Kaiju starts it is killed, and the settings are changed as a
        Version that went wrong might, so that only a real going back brings them back."""
        while True:
            for name, image in self.containers().items():
                if self.new['codename_kaiju'].endswith('@' + image) and run('docker', 'kill', name).returncode == 0:
                    self.killed += 1
                    with contextlib.suppress(OSError):
                        self.mark('changed by the new Version')
            time.sleep(MINUTE / 200)

    def wrong(self, version):
        """What is not as it must be with `version` (a Version file) running and the settings kept; '' when all is right."""
        runs = set(self.containers().values())
        number = version['version']
        return '; '.join(words for words, right in (
            # each image the Version names and no other: AltMount's container is gone after the update from 0.8.0, and back after a failed one
            (f"{number}'s containers are not what runs",
             runs == {version[part].rpartition('@')[2] for part in ('codename_kaiju', 'altmount') if version.get(part)}),
            (f"the Kaiju Version Helper is not {number}'s", fingerprint(HELPER) == version['helper']),
            # its KEYS too: an update whose rescue program does not run passes on a laptop, and keeps the old one
            (f"the rescue program is not {number}'s", fingerprint(RESCUE) == version['rescue']),
            ('a settings folder was not kept', self.kept()),
            ("Codename: Kaiju does not take the login made before the update", self.ask('login')),
            (f"there is no whole copy of {self.older['version']}'s settings",
             any(map(self.kept, glob.glob(os.path.join(glob.escape(self.folder), 'copies', f"*-{self.older['version']}")))))) if not right)

    def update(self):
        """Asks for the update as Update now does, once the older helper found the new Version: the last result."""
        number = self.new['version']
        say(f'Waiting until {self.older["version"]} finds {number}')
        wait(15, lambda: read_json(os.path.join(self.config, 'newest-version.json')).get('version') == number,
             lambda: f"{self.older['version']}'s helper never offered {number}")
        say(f'Updating to {number}')
        request = os.path.join(self.config, 'update-request')
        with open(request + '.new', 'w') as f:
            f.write(f'update to {number}\n')
        owner = os.stat(self.config)
        os.chown(request + '.new', owner.st_uid, owner.st_gid)
        os.replace(request + '.new', request)
        return self.last_result()

    def last_result(self):
        """The result once the update ends. The test writes the request file itself with no recorded click, so Codename: Kaiju
        does not start a second try (spec #1273)."""
        seen = {}

        def settled():
            nonlocal seen
            now = read_json(os.path.join(self.config, 'update-result.json'))
            if now != seen:
                seen = now
                say(f"  {now.get('state')}" + (f": {now['failed']}" if now.get('failed') else ''))
            return now if now.get('state') in ('updated', 'went back', 'nothing changed') else None
        return wait(60, settled, lambda: f"the update did not end within an hour; its last word was {seen.get('state')}")


def test(kind, plan):
    laptop = Laptop(plan)
    get_docker()
    start_stand_in()
    laptop.install()
    if kind == 'failure':
        threading.Thread(target=laptop.kill_the_new, daemon=True).start()
    result = laptop.update()
    ended, failed = result['state'], result.get('failed') or 'nothing more'
    if kind == 'update':
        if ended != 'updated':
            raise Stop(f'the update ended with "{ended}": {failed}')
        if result.get('again'):
            raise Stop('the update worked only at the second try')
    elif ended != 'went back' or not laptop.killed:
        raise Stop(f'the forced failure ended with "{ended}" ({failed}), not with "went back"; '
                   f"the new Version's Codename: Kaiju was killed {laptop.killed} times")
    version = plan['new' if kind == 'update' else 'older']
    wait(5, lambda: not laptop.wrong(version), lambda: f'after "{ended}": {laptop.wrong(version)}')


def what_happened(plan):
    """For the log of a test that did not pass."""
    folder = Laptop(plan).folder
    for path in [*glob.glob(folder + '/config/update-*'), folder + '/config/newest-version.json', *glob.glob(folder + '/*log*'),
                 os.path.join(HERE, 'stand-in.log')]:
        with contextlib.suppress(OSError):
            say(f'--- {path}\n{read(path)[-20000:]}')
    for argv in (('docker', 'ps', '-a'), ('journalctl', '--no-pager', '-n', '400', '-u', 'codename-kaiju-*')):
        with contextlib.suppress(OSError):
            say(f"--- {' '.join(argv)}\n{run(*argv).stdout}")


def main(argv):
    if not ROOT and (os.uname().nodename != MACHINE or os.geteuid() != 0):
        print(f'This runs only on the blank test machine ({MACHINE}), as root: versiontest.py starts it there.', file=sys.stderr)
        return 2
    if argv == ['serve']:
        serve()
    if argv == ['stand-in']:
        start_stand_in()
        say('The Kaiju Version Helper starts again, and looks at it now')
        return run('systemctl', 'restart', HELPER_UNIT).returncode
    plan = json.loads(read(argv[1]))
    try:
        test(argv[0], plan)
    except (Stop, OSError) as e:
        say(f'NOT PASSED: {e}')
        what_happened(plan)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

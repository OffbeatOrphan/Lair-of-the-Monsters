"""Tests for the hand-over to a new Version's Kaiju Version Helper (#580, spec #574, "The update", steps 1 to 4), on
test_looking.py's stand-in laptop with its throwaway keys and its stand-in for GitHub.

The service manager is a stand-in that really runs a helper: the program that is on the disk, by the start line of the
service file it last loaded, again 10 seconds after it stopped. The real rescue program looks every minute. So A's helper
(this repo's program) hands over to a B's, which is the same program with one thing changed.
    python3 -I -m unittest discover -s installer -p 'test_hand_over.py'
"""
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import types
import unittest
from unittest import mock

import kaijuflow
import rescue
from test_install import PROGRAM, tree
from test_looking import HELPERS, Looking, LookingLaptop

UNIT = 'etc/systemd/system/kaijuflow-helper.service'
MAIN = "if __name__ == '__main__':"


class Killed(BaseException):
    """The service manager stopped the helper."""


class TimeIsUp(BaseException):
    """The test's minutes are over."""


def helper(*changes, then=''):
    """This repo's program with each (old, new) text changed, and `then` run before it starts."""
    text = PROGRAM.decode()
    for old, new in (*changes, (MAIN, f'{then}\n\n{MAIN}')):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text.encode()


A = PROGRAM
GOES_ON = 'def update(laptop, folder, port, mark, alive):\n    pass'  # an update that is under way: nothing is ended
B = helper(then=f'# the helper of 0.1.2\n{GOES_ON}')
OTHER_UNIT = ("'RestartSec=10\\n\\n'", "'RestartSec=7\\n\\n'")


class ServiceLaptop(LookingLaptop):
    """The stand-in laptop with its service manager and the rescue program's timer."""

    def __init__(self, home):
        super().__init__(home)
        self.program, self.inside, self.until = kaijuflow, False, 0
        self.ran_helpers = []  # (the program, the service file it was started by), in order
        self.restart_fails = False

    def read(self, path):
        with open(os.path.join(self.root, path), 'rb') as f:
            return f.read()

    def run(self, argv, cwd=None):
        if argv[0] != 'systemctl':
            return super().run(argv, cwd)
        self.ran.append(list(argv))
        if argv[1] == 'daemon-reload':
            self.loaded = self.read(UNIT)
        elif argv[1] in ('stop', 'restart', 'start'):
            assert argv[2:] == ['kaijuflow-helper.service'], argv
            if argv[1] == 'restart' and self.restart_fails:
                return 1, '', 'Failed to restart\n'
            if self.inside:
                raise Killed
            self.kill = True
        return 0, '', ''

    def download(self, url, timeout, biggest=None):
        try:
            return super().download(url, timeout, biggest)
        except kaijuflow.NotThere as e:
            raise self.program.NotThere(str(e)) from e

    def sleep(self, seconds):
        self.clock += seconds
        for t in sorted(t for t in self.at if t <= self.clock):
            self.at.pop(t)()
        if self.clock % 60 == 0:
            self.inside, self.kill = False, False
            rescue.main(['look', self.folder], self)
            self.inside = True
            if self.kill:
                raise Killed
        if self.clock >= self.until:
            raise TimeIsUp

    def go(self, minutes):
        """The laptop's next minutes, from a start of the helper."""
        self.until = self.clock + 60 * minutes
        with contextlib.suppress(TimeIsUp):
            while True:
                with contextlib.suppress(Killed):
                    self.start_helper()
                    self.sleep(10)  # RestartSec

    def start_helper(self):
        text = self.read(f'{HELPERS}/kaijuflow.py')
        self.ran_helpers.append((text, self.loaded))
        line = shlex.split(re.search(rb'^ExecStart=(.*)$', self.loaded, re.M).group(1).decode())
        assert line[:3] == ['/usr/bin/python3', '-I', f'/{HELPERS}/kaijuflow.py'], line
        self.program, self.inside = types.ModuleType('helper'), True
        try:
            exec(compile(text, 'kaijuflow.py', 'exec'), self.program.__dict__)
            self.program.main(line[3:], self)
        except (Exception, SystemExit) as e:
            print(f'the helper stopped: {e!r}')


class HandOver(Looking):
    """A laptop that runs 0.1.1, with 0.1.2 out."""

    def setUp(self):
        with mock.patch('test_looking.LookingLaptop', ServiceLaptop):
            super().setUp()
        self.laptop.folder, self.laptop.clock = self.folder, 3600.0
        self.request, self.result = (os.path.join(self.folder, 'config', f) for f in ('update-request', 'update-result.json'))
        self.unit = self.laptop.loaded = kaijuflow.helper_unit(self.folder, 1337)
        self.put(UNIT, self.unit.decode())
        for name, text in (('kaijuflow.py', A.decode()), ('last-working/kaijuflow.py', 'older'),
                           ('last-working/kaijuflow-helper.service', 'older')):
            self.put(f'{HELPERS}/{name}', text)
        patch = mock.patch.object(rescue.signed, '__defaults__', ((self.key.public,),))  # in place of KEYS
        patch.start()
        self.addCleanup(patch.stop)
        self.releases(self.version())

    def version(self, number='0.1.2', program=B, key=None, served=None, **fields):
        """A Release with a helper: its Version file names `program`, is signed by `key` (the owner's) and may hold other
        `fields`; `served` is what is downloaded instead of the program."""
        release = self.release(number)
        urls = {a['name']: a['browser_download_url'] for a in release['assets']}
        urls['kaijuflow.py'] = f'https://files.example/{number}/kaijuflow.py'
        release['assets'].append({'name': 'kaijuflow.py', 'browser_download_url': urls['kaijuflow.py']})
        file = json.dumps({'version': number, 'helper': 'sha256:' + hashlib.sha256(program).hexdigest(), 'later': {'x': [1]},
                           **fields}).encode()
        self.laptop.downloads.update({
            urls['kaijuflow-version.json']: file, urls['kaijuflow-version.json.sig']: (key or self.key).sign(file),
            urls['kaijuflow.py']: served or program})
        return release

    def ask(self, words='update to 0.1.2\n', age=0):
        """Leaves a request, `age` seconds ago, as KaijuFlow does: written beside it and renamed."""
        with open(self.request + '.new', 'w') as f:
            f.write(words)
        when = self.laptop.wall_clock() - age
        os.utime(self.request + '.new', (when, when))
        os.replace(self.request + '.new', self.request)

    def in_a_minute(self, do, seconds=65):
        self.laptop.at[self.laptop.clock + seconds] = do

    def go(self, minutes=3):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.laptop.go(minutes)
        self.said = out.getvalue()
        return self.said

    def at(self, name):
        return self.laptop.read(f'{HELPERS}/{name}')

    def mark(self):
        try:
            return json.loads(self.at('hand-over.json'))
        except FileNotFoundError:
            return None

    def told(self):
        with open(self.result) as f:
            return json.load(f)

    def ran(self, **others):
        """The helpers that ran, in order: A, B or a name in `others`, each with + when not started by A's service file."""
        names = {A: 'A', B: 'B', **{program: name for name, program in others.items()}}
        return [names.get(program, '?') + ('' if unit == self.unit else '+') for program, unit in self.laptop.ran_helpers]


class AGoodRequest(HandOver):
    def test_it_ends_with_the_new_versions_helper_running_and_the_old_one_kept(self):
        outside = {k: v for k, v in tree(self.folder).items() if not k.startswith('config')}
        self.in_a_minute(self.ask)
        self.go()
        self.assertEqual(self.ran(), ['A', 'B'], self.said)
        self.assertEqual((self.at('last-working/kaijuflow.py'), self.at('last-working/kaijuflow-helper.service')), (A, self.unit))
        mark = self.mark()
        self.assertEqual({k: mark[k] for k in ('from', 'to', 'why', 'when', 'started')}, {
            'from': '0.1.1', 'to': '0.1.2', 'why': 'update', 'when': '2027-01-15T09:01:05Z', 'started': True})
        self.assertEqual(self.told(), {
            'state': 'updating', 'from': '0.1.1', 'to': '0.1.2', 'failed': '', 'again': False,
            'clickedAt': '2027-01-15T09:01:05Z', 'at': '2027-01-15T09:01:05Z'})
        self.assertFalse(os.path.exists(self.request))
        self.assertEqual({k: v for k, v in tree(self.folder).items() if not k.startswith('config')}, outside)
        self.assertEqual({a[0] for a in self.laptop.ran}, {'systemctl'})  # KaijuFlow untouched

    def test_it_is_taken_within_seconds(self):
        self.in_a_minute(self.ask)
        seen = []
        self.in_a_minute(lambda: seen.append(os.path.exists(self.request)), 75)
        self.go()
        self.assertEqual(seen, [False])


if __name__ == '__main__':
    unittest.main()

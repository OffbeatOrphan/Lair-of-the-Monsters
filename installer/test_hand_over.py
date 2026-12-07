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

    def test_everything_put_in_is_roots_alone(self):
        self.in_a_minute(self.ask)
        self.go()
        for name in ('kaijuflow.py', 'hand-over.json', 'last-working/kaijuflow.py', 'last-working/kaijuflow-helper.service'):
            self.assertEqual(self.laptop.owners[f'/{HELPERS}/{name}'], (0, 0), name)
            self.assertEqual(os.stat(os.path.join(self.laptop.root, HELPERS, name)).st_mode & 0o777, 0o644, name)
        for folder in ('', 'last-working'):
            self.assertEqual(os.stat(os.path.join(self.laptop.root, HELPERS, folder)).st_mode & 0o022, 0, folder)
        config = os.stat(os.path.join(self.folder, 'config'))
        self.assertEqual(self.laptop.owners['kaijuflow/config/update-result.json'], (config.st_uid, config.st_gid))


class NotTheOwners(HandOver):
    """What is fetched on the click is checked then, whatever the look found before."""

    def refused(self, words, change):
        self.version()
        before = tree(os.path.join(self.laptop.root, HELPERS))
        self.laptop.ran_helpers.clear()

        def click():
            change()
            self.ask()
        self.in_a_minute(click)
        self.go()
        self.assertEqual((self.ran(), tree(os.path.join(self.laptop.root, HELPERS)), self.laptop.ran), (['A'], before, []))
        self.assertEqual({k: self.told()[k] for k in ('state', 'from', 'to', 'again')}, {
            'state': 'nothing changed', 'from': '0.1.1', 'to': '0.1.2', 'again': False})
        self.assertIn(words, self.told()['failed'])
        self.assertIn(words, self.said)

    def url(self, name):
        return f'https://files.example/0.1.2/{name}'

    def test_a_missing_signature_a_strangers_or_a_cut_one(self):
        self.refused('could not be downloaded', lambda: self.laptop.downloads.pop(self.url('kaijuflow-version.json.sig')))
        self.refused('signed', lambda: self.version(key=self.stranger))
        self.refused('signed', lambda: self.laptop.downloads.update({self.url('kaijuflow-version.json.sig'): b'x'}))

    def test_a_version_file_of_another_number_though_signed(self):
        for number in ('0.1.3', '0.1.0', '0.1.2-test.1', None):
            self.refused('names another Version', lambda: self.version(version=number))

    def test_a_program_that_is_not_the_one_the_version_file_names(self):
        self.refused('fingerprint', lambda: self.version(served=B + b'#'))
        self.refused('fingerprint', lambda: self.version(helper=None))
        self.refused('fingerprint', lambda: self.version(program=b'#' * (6 << 20)))  # far too big: only its start is read

    def test_a_download_that_does_not_answer(self):
        for name in ('kaijuflow-version.json', 'kaijuflow.py'):
            self.refused('could not be downloaded', lambda: self.laptop.downloads.pop(self.url(name)))

    def test_a_release_without_a_helper_or_with_one_at_no_web_address(self):
        for address in (None, 'file:///etc/passwd'):
            release = self.version()
            release['assets'][2]['browser_download_url'] = address
            self.releases(release)
            self.refused('could not be downloaded', lambda: None)

    def test_a_broken_rescue_program_finds_nothing_signed(self):
        def broken():
            self.laptop.at[self.laptop.clock + 30] = lambda: self.put(f'{HELPERS}/rescue.py', good)
            self.put(f'{HELPERS}/rescue.py', 'broken(')
        good = self.at('rescue.py').decode()
        self.refused('signed', broken)


class NoSuchRequest(HandOver):
    def starts_nothing(self, left):
        """`left` leaves something at the request's place; it is gone within seconds, and nothing was fetched or changed."""
        before = tree(os.path.join(self.laptop.root, HELPERS))
        self.laptop.ran_helpers.clear()
        self.in_a_minute(lambda: (self.laptop.asked.clear(), left()))
        self.go()
        self.assertFalse(os.path.lexists(self.request))
        self.assertEqual((self.ran(), tree(os.path.join(self.laptop.root, HELPERS)), self.laptop.ran, self.laptop.asked),
                         (['A'], before, [], []))

    def test_a_number_the_helper_did_not_find_is_refused_and_the_page_hears_it(self):
        for number in ('0.1.3', '0.1.1', '0.1.0', '0.1.2-test.1', '0.1.20'):
            self.starts_nothing(lambda: self.ask(f'update to {number}'))
            self.assertEqual((self.told()['state'], self.told()['to']), ('nothing changed', number))
            self.assertIn('did not find', self.told()['failed'])

    def test_a_test_version_that_is_out_is_refused_on_a_version_install(self):
        self.releases(self.version('0.1.3-test.1'), self.version())
        self.starts_nothing(lambda: self.ask('update to 0.1.3-test.1'))
        self.assertIn('did not find', self.told()['failed'])

    def test_with_nothing_found_everything_is_refused(self):
        self.releases()
        self.starts_nothing(self.ask)

    def test_one_over_10_minutes_old_or_from_the_future_is_thrown_away_without_a_word(self):
        """KaijuFlow tries again after a result: one here could start an update out of nowhere."""
        for age in (601, 86400, -3600):
            self.starts_nothing(lambda: self.ask(age=age))
            self.assertFalse(os.path.exists(self.result))
        self.in_a_minute(lambda: self.ask(age=590))
        self.go()
        self.assertEqual(self.ran()[-1], 'B')

    def test_anything_but_the_fixed_words_is_thrown_away(self):
        for words in ('', 'update', 'update to', 'update to 0.1.2; reboot', 'update to 0.1.2\n\n', ' update to 0.1.2',
                      'update to v0.1.2', 'UPDATE TO 0.1.2', 'update to 0.1.2\nupdate to 0.1.2', 'update to ../0.1.2',
                      'update to 0.1.٢', 'update to 0.1.2\0', 'update again  to 0.1.2', 'update to 0.1.2' + ' ' * 200):
            with self.subTest(words):
                self.starts_nothing(lambda: self.ask(words))
                self.assertFalse(os.path.exists(self.result))

    def test_a_link_a_pipe_or_a_file_too_big_is_thrown_away_and_what_a_link_points_at_stays(self):
        target = self.put('etc/elsewhere', 'update to 0.1.2')

        def big():
            self.ask('update to 0.1.2\n')
            os.truncate(self.request, 100 << 20)
        for left in (lambda: os.symlink(target, self.request), lambda: os.mkfifo(self.request), big):
            self.starts_nothing(left)
            self.assertFalse(os.path.exists(self.result))
        with open(target) as f:
            self.assertEqual(f.read(), 'update to 0.1.2')

    def test_one_that_cannot_be_taken_away_starts_nothing(self):
        self.in_a_minute(lambda: os.mkdir(self.request))
        self.go()
        self.assertEqual((self.ran(), os.path.exists(self.result)), (['A'], False))


if __name__ == '__main__':
    unittest.main()

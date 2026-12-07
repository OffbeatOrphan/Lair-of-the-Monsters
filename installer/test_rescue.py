"""Tests for the rescue program (spec #574, ADR 0017, ticket #704).

Each test drives `rescue.main(['look', <folder>])`, as the service manager's timer starts it every minute, on the stand-in
laptop of test_install.py. The helper is a stand-in too: the service manager's start runs what the helper's program on
disk says, so a test sees which helper runs and whether it is alive. Every key is a throwaway.
    python3 -I -m unittest discover -s installer -p 'test_rescue.py'
"""
import contextlib
import hashlib
import io
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import rescue
from test_install import FakeLaptop
from test_signature import ThrowawayKey

A, B = b'# the helper of 0.1.1', b'# the helper of 0.1.2'
UNIT_A, UNIT_B = b'[Service]\n# 0.1.1\n', b'[Service]\n# 0.1.2\n'


class ServiceLaptop(FakeLaptop):
    """The stand-in laptop with a service manager that runs the helper: `broken` programs never get through a round."""

    def __init__(self, home):
        super().__init__(home)
        self.broken, self.running, self.start_fails = set(), None, False

    def run(self, argv, cwd=None):
        if argv[0] != 'systemctl':
            raise AssertionError(f'the rescue program runs only systemctl, not {argv}')
        self.ran.append(list(argv))
        if argv[1] == 'stop':
            self.running = None
        elif argv[1] == 'start':
            if self.start_fails:
                return 1, '', 'Failed to start\n'
            self.running = read(self.system_path('/usr/local/lib/kaijuflow/kaijuflow.py'))
        return 0, '', ''

    def minute(self):
        """A minute in which the running helper, when it works, gets through a round."""
        self.clock += 60
        if self.running is not None and self.running not in self.broken:
            path = self.system_path('/run/kaijuflow/alive')
            os.makedirs(os.path.dirname(path), exist_ok=True)
            put(path, b'')
            os.utime(path, (self.wall_clock(), self.wall_clock()))


def read(path):
    with open(path, 'rb') as f:
        return f.read()


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def version_file(number, program):
    return json.dumps({'version': number, 'helper': 'sha256:' + hashlib.sha256(program).hexdigest(),
                       'of a later Version': 1}).encode()


class Rescue(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.owner, cls.stranger = ThrowawayKey(), ThrowawayKey()

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='kf-rescue-')
        self.addCleanup(shutil.rmtree, self.home)
        self.folder = os.path.join(self.home, 'kaijuflow')
        self.new_helper = os.path.join(self.folder, 'config', 'new-helper')
        os.makedirs(os.path.dirname(self.new_helper))
        self.laptop = ServiceLaptop(self.home)
        self.addCleanup(shutil.rmtree, self.laptop.root)
        self.laptop.clock = 3600.0  # the laptop has been on for an hour
        self.place = self.laptop.system_path('/usr/local/lib/kaijuflow')
        self.unit = self.laptop.system_path('/etc/systemd/system/kaijuflow-helper.service')
        self.runs(A, UNIT_A)
        put(f'{self.place}/last-working/kaijuflow.py', A)
        put(f'{self.place}/last-working/kaijuflow-helper.service', UNIT_A)
        put(f'{self.place}/now/kaijuflow-version.json', version_file('0.1.1', A))
        patch = mock.patch.object(rescue.signed, '__defaults__', ((self.owner.public,),))  # in place of KEYS
        patch.start()
        self.addCleanup(patch.stop)

    def runs(self, program, unit):
        put(f'{self.place}/kaijuflow.py', program)
        put(self.unit, unit)
        self.laptop.running = program

    def mark(self, name='hand-over.json'):
        try:
            return json.loads(read(f'{self.place}/{name}'))
        except FileNotFoundError:
            return None

    def look(self, minutes=1):
        """The timer's next `minutes` looks, a minute apart; returns what they said."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            for _ in range(minutes):
                self.laptop.minute()
                self.assertEqual(rescue.main(['look', self.folder], self.laptop), 0)
        return out.getvalue()


class ANewHelperThatDoesNotWork(Rescue):
    def handed_over(self, started=False):
        self.look()
        self.runs(B, UNIT_B)
        put(f'{self.place}/hand-over.json', json.dumps(
            {'from': '0.1.1', 'to': '0.1.2', 'why': 'update', 'when': 'x', 'started': started}).encode())

    def test_one_that_cannot_start_is_replaced_by_the_last_working_one_with_its_service_file(self):
        self.handed_over()
        self.laptop.broken = {B}
        self.look(3)
        self.assertEqual(self.laptop.running, B)  # it gets its 3 minutes
        out = self.look(1)
        self.assertEqual((self.laptop.running, read(f'{self.place}/kaijuflow.py'), read(self.unit)), (A, A, UNIT_A))
        self.assertIn(['systemctl', 'daemon-reload'], self.laptop.ran)
        self.assertIn('last working', out)
        # the helper put back reads "started", so it ends the update rather than carrying it on (#579)
        self.assertEqual((self.mark()['started'], self.mark()['why'], self.mark()['to']), (True, 'update', '0.1.2'))

    def test_one_that_works_is_left_alone_however_long_the_update_takes(self):
        self.handed_over()
        self.look(30)
        self.assertEqual((self.laptop.running, self.laptop.ran, self.mark()['started']), (B, [], False))

    def test_without_a_hand_over_a_dead_helper_is_left_to_kaijuflows_repair(self):
        self.laptop.broken = {A}
        self.look(30)
        self.assertEqual(self.laptop.ran, [])

    def test_a_laptop_that_slept_or_whose_clock_jumped_takes_no_working_helper_for_a_dead_one(self):
        self.handed_over()
        self.look()
        with mock.patch.object(self.laptop, 'wall_clock', lambda: 2_000_000_000 + self.laptop.clock):
            rescue.main(['look', self.folder], self.laptop)  # before the helper's next round
            self.look(3)
        self.assertEqual(self.laptop.running, B)

    def test_after_the_laptop_starts_the_helper_gets_time_for_a_slow_network_and_docker(self):
        self.handed_over()
        shutil.rmtree(self.laptop.system_path('/run'))  # what a restart empties
        self.laptop.clock, self.laptop.broken = 0.0, {B}
        self.look(5)
        self.assertEqual(self.laptop.running, B)
        self.look(1)
        self.assertEqual(self.laptop.running, A)

    def test_a_put_back_that_could_not_start_is_tried_again_and_one_that_did_is_not_repeated(self):
        self.handed_over()
        self.laptop.broken, self.laptop.start_fails = {A, B}, True
        self.look(4)
        self.assertFalse(self.mark()['started'])
        self.laptop.start_fails = False
        self.look(4)
        self.assertEqual(self.laptop.running, A)
        self.laptop.ran.clear()
        self.look(10)
        self.assertEqual(self.laptop.ran, [])


class AHelperKaijuFlowFetched(Rescue):
    def leave(self, program=B, number='0.1.2', key=None, names=None):
        put(f'{self.new_helper}/kaijuflow.py', program)
        version = version_file(number, names or program)
        put(f'{self.new_helper}/kaijuflow-version.json', version)
        put(f'{self.new_helper}/kaijuflow-version.json.sig', (key or self.owner).sign(version))

    def refused(self, words):
        out = self.look()
        self.assertIn(words, out)
        self.assertFalse(os.path.lexists(self.new_helper))
        self.assertEqual((self.laptop.running, read(f'{self.place}/kaijuflow.py'), self.laptop.ran), (A, A, []))

    def test_a_signed_one_replaces_a_dead_helper_and_becomes_the_last_working_one_after_its_first_round(self):
        self.laptop.broken = {A}
        self.look(5)
        self.leave()
        self.look()
        self.assertFalse(os.path.lexists(self.new_helper))
        self.assertEqual((self.laptop.running, self.mark()['why']), (B, 'repair'))
        self.assertEqual(read(f'{self.place}/last-working/kaijuflow.py'), A)
        self.look()
        self.assertIsNone(self.mark())
        self.assertEqual(read(f'{self.place}/last-working/kaijuflow.py'), B)

    def test_its_mark_is_there_before_new_helper_is_emptied(self):
        """The helper takes "update again" once new-helper is gone and no repair's mark is there: with neither, it would
        take the request and be stopped a moment later, the request lost (#580)."""
        self.leave()
        empty, seen = rescue.empty, []
        with mock.patch.object(rescue, 'empty', lambda config: (seen.append(self.mark()['why']), empty(config))):
            self.look()
        self.assertEqual((seen, self.laptop.running), (['repair'], B))

    def test_the_working_helper_it_replaces_stays_the_last_working_one(self):
        put(f'{self.place}/last-working/kaijuflow.py', b'# an older one')
        self.look()
        self.leave()
        self.look(2)
        self.assertEqual((self.laptop.running, self.mark()), (B, None))
        self.assertEqual(read(f'{self.place}/last-working/kaijuflow.py'), A)

    def test_one_that_does_not_work_goes_and_the_last_working_one_comes_back(self):
        self.look()
        self.leave()
        self.laptop.broken = {B}
        self.look(5)
        self.assertEqual((self.laptop.running, self.mark(), read(self.unit)), (A, None, UNIT_A))

    def test_a_dead_helpers_lost_service_file_comes_back_with_it(self):
        self.laptop.broken = {A}
        self.look(5)
        os.remove(self.unit)
        self.leave()
        self.look()
        self.assertEqual((self.laptop.running, read(self.unit)), (B, UNIT_A))

    def test_one_not_signed_is_refused(self):
        self.leave(key=self.stranger)
        self.refused('not signed')

    def test_one_that_is_not_the_program_the_version_file_names_is_refused(self):
        self.leave(names=A)
        self.refused('fingerprint')

    def test_an_older_one_is_refused_and_the_running_versions_own_is_taken(self):
        for older in ('0.1.0', '0.0.9'):
            self.leave(number=older)
            self.refused('older')
        self.leave(number='0.1.1')
        self.look()
        self.assertEqual(self.laptop.running, B)

    def test_a_test_versions_is_refused_on_a_version_install_and_taken_on_a_test_version_install(self):
        self.leave(number='0.1.2-test.1')
        self.refused('Test Version')
        put(f'{self.place}/now/kaijuflow-version.json', version_file('0.1.2-test.2', A))
        self.leave(number='0.1.2-test.1')
        self.refused('older')
        self.leave(number='0.1.2')
        self.look()
        self.assertEqual(self.laptop.running, B)

    def test_while_an_update_is_under_way_none_is_taken(self):
        for mark in ('hand-over.json', 'begun.json'):
            put(f'{self.place}/{mark}', b'{"why": "update"}')
            self.leave()
            self.refused('update is under way')
            os.remove(f'{self.place}/{mark}')

    def test_without_the_running_versions_file_none_is_taken(self):
        os.remove(f'{self.place}/now/kaijuflow-version.json')
        self.leave()
        self.refused('which Version runs')

    def test_links_pipes_and_files_too_big_are_refused_and_what_a_link_points_at_is_never_touched(self):
        outside = os.path.join(self.home, 'outside')
        put(f'{outside}/kaijuflow.py', B)
        program = f'{self.new_helper}/kaijuflow.py'

        def big():
            with open(program, 'wb') as f:
                f.truncate(100 << 20)
        for plant in (lambda: os.symlink(f'{outside}/kaijuflow.py', program), lambda: os.mkfifo(program), big,
                      lambda: os.mkdir(program), lambda: None):
            self.leave()
            os.remove(program)
            plant()
            self.refused('could not be read')
        self.leave()
        shutil.copytree(self.new_helper, outside, dirs_exist_ok=True)
        shutil.rmtree(self.new_helper)
        os.symlink(outside, self.new_helper)
        self.refused('could not be read')
        self.assertEqual(len(os.listdir(outside)), 3)

    def test_a_settings_folder_that_is_a_link_is_not_looked_through(self):
        self.leave()
        os.rename(f'{self.folder}/config', f'{self.home}/elsewhere')
        os.symlink(f'{self.home}/elsewhere', f'{self.folder}/config')
        self.look()
        self.assertEqual((self.laptop.running, len(os.listdir(f'{self.home}/elsewhere/new-helper'))), (A, 3))


if __name__ == '__main__':
    unittest.main()

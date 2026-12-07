"""Tests for what Test Version B does and Test Version A cannot (#582, spec #574): B's compose file does not start without a
value in the folder's .env that only B's helper writes, and B's service file has a line of its own. Never merged into main.
On test_update.py's stand-in laptop, whose Compose refuses a value that is asked for and not there, as the real one does. A,
and the Version after B, are this program and its compose file without B's parts.
    python3 -I -m unittest discover -s installer -p 'test_test_version_b.py'
"""
import os
import re
import unittest
from unittest import mock

import test_update
from test_hand_over import HELPERS, UNIT, helper
from test_install import REPO, Install, publishversion
from test_update import COMPOSE, Update, compose_file, images

VALUES = 'KAIJUFLOW_PORT=1400\nKAIJUFLOW_UID=1234\nKAIJUFLOW_GID=1235\nMINE=1\n'  # the folder's, as test_update.py makes it
VALUE, UNIT_LINE = 'KAIJUFLOW_TEST_B=1\n', 'Environment=KAIJUFLOW_TEST_B=1\n'
B = helper(then='# the helper of Test Version B')
NOT_B = helper((f"        {UNIT_LINE!r}\n", ''), then='def put_test_b_value(*_):\n    pass')  # A's, and 0.1.1's


def bs_compose(number):
    """The compose file a Version made from this branch gets, with the stand-in's AltMount."""
    with open(os.path.join(REPO, COMPOSE)) as f:
        text, pin = publishversion.version_compose(f.read(), number, images(number)[0])
    return re.sub(rf'image: \S+{pin.split("@")[1]}', f'image: {images(number)[1]}', text)


def missing(folder):
    """What the folder's compose file asks for with ${NAME:?...} and its .env does not have: Compose then starts nothing."""
    with open(os.path.join(folder, COMPOSE)) as compose, open(os.path.join(folder, '.env')) as env:
        has = re.findall(r'^(\w+)=.', env.read(), re.M)
        return [name for name in re.findall(r'\$\{(\w+):\?', compose.read()) if name not in has]


class AsCompose(test_update.UpdateLaptop):
    def run(self, argv, cwd=None, limit=None):
        if argv[:2] == ['docker', 'compose'] and 'up' in argv and missing(cwd):
            return 1, '', f'required variable {missing(cwd)[0]} is missing a value\n'
        return super().run(argv, cwd, limit)


class Laptop(Update):
    def setUp(self):
        with mock.patch('test_update.UpdateLaptop', AsCompose):
            super().setUp()

    def runs_with(self, program, unit):
        """The Version that runs has this helper and service file."""
        self.unit = self.laptop.loaded = unit.encode()
        self.put(UNIT, unit)
        for place in ('', 'now/'):
            self.put(f'{HELPERS}/{place}kaijuflow.py', program.decode())

    def env(self):
        return self.folder_now()['.env']


class FromAToB(Laptop):
    def setUp(self):
        super().setUp()
        self.runs_with(NOT_B, self.unit.decode().replace(UNIT_LINE, ''))
        self.bs(B)

    def bs(self, program):
        with mock.patch('test_update.compose_file', bs_compose):
            self.b(program)

    def is_a(self, state):
        self.assertEqual((self.told()['state'], self.laptop.runs(), self.env()), (state, '0.1.1', VALUES), self.said)
        self.assertEqual((self.at('kaijuflow.py'), self.laptop.read(UNIT)), (NOT_B, self.unit))

    def test_bs_helper_writes_the_value_and_its_own_service_file(self):
        self.click()
        self.assertEqual((self.told()['state'], self.laptop.runs(), self.env()), ('updated', '0.1.2', VALUES + VALUE), self.said)
        self.assertEqual((self.at('kaijuflow.py'), UNIT_LINE in self.laptop.read(UNIT).decode()), (B, True))

    def test_a_helper_that_can_only_do_what_as_can_does_not_get_b_started(self):
        other = NOT_B + b'# another'
        self.bs(other)
        self.click(14)
        self.is_a('went back')
        self.assertIn('required variable KAIJUFLOW_TEST_B is missing a value', self.told()['failed'])

    def test_a_b_that_fails_takes_the_value_and_the_service_file_away_again(self):
        self.laptop.silent = ('0.1.2',)
        self.click(14)
        self.is_a('went back')

    def test_so_does_going_back_by_hand(self):
        self.click()
        self.in_a_minute(lambda: self.ask('go back\n'))
        self.go(8)
        self.is_a('went back')


class FromBToTheNextVersion(Laptop):
    """0.1.1's own test before its publish starts from B, installed by its line (#707)."""

    def setUp(self):
        super().setUp()
        self.runs_with(B, self.unit.decode())
        for path in (os.path.join(self.folder, COMPOSE), os.path.join(self.laptop.root, HELPERS, 'now', COMPOSE)):
            with open(path, 'w') as f:
                f.write(bs_compose('0.1.1'))
        self.mine('.env', VALUES + VALUE)
        self.b(NOT_B)

    def test_the_next_version_runs(self):
        self.click()
        self.assertEqual((self.told()['state'], self.laptop.runs()), ('updated', '0.1.2'), self.said)
        self.assertNotIn(UNIT_LINE, self.laptop.read(UNIT).decode())
        self.assertNotIn('KAIJUFLOW_TEST_B', compose_file('0.1.2'))

    def test_when_it_fails_b_starts_again(self):
        self.laptop.silent = ('0.1.2',)
        self.click(14)
        self.assertEqual((self.told()['state'], self.laptop.runs(), self.env()), ('went back', '0.1.1', VALUES + VALUE), self.said)
        self.assertEqual((self.at('kaijuflow.py'), self.laptop.read(UNIT)), (B, self.unit))


class InstalledByItsLine(Install):
    def test_b_has_its_value(self):
        code, out = self.install()
        self.assertEqual((code, missing(os.path.join(self.home, 'kaijuflow'))), (0, []), out)


if __name__ == '__main__':
    unittest.main()

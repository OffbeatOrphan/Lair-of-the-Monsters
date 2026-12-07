"""Tests for going back by hand, the helper's side (#581, spec #574, "Going back by hand"), on test_update.py's stand-in
laptop: KaijuFlow's "go back", left after a real update there from A to B, with the helpers and the rescue program running.
    python3 -I -m unittest discover -s installer -p 'test_go_back.py'
"""
import json
import os
import unittest

from test_hand_over import A, HELPERS, OTHER_UNIT, UNIT, helper
from test_install import stored, tree
from test_update import COMPOSE, SIGNATURE, VERSION_FILE, Update, compose_file, images

B = helper(OTHER_UNIT, then='# the helper of 0.1.2')
MINE = ('.env', 'config/config.json', 'altmount/altmount.db')


class GoBack(Update):
    """A laptop updated from 0.1.1 (A) to 0.1.2 (B), whose user then changed a setting and whose AltMount moved on."""

    AS_COPY = Update.COPY
    PROGRAM = B

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.laptop.root, HELPERS, 'now', SIGNATURE), 'wb') as f:  # A too is signed by the owner
            f.write(self.key.sign(self.at(f'now/{VERSION_FILE}')))
        self.a_now = self.inside('now')
        self.b(self.PROGRAM)
        self.click(4)
        self.assertEqual((self.told()['state'], self.laptop.runs()), ('updated', '0.1.2'), self.said)
        self.mine('config/config.json', 'changed in B')
        self.mine('altmount/altmount.db', 'moved forward by B')
        self.bs_unit = self.laptop.read(UNIT)
        self.bs_folder, self.bs_helpers = self.settings(), self.inside()
        for seen in (self.laptop.steps, self.laptop.ran, self.laptop.ran_helpers):
            seen.clear()

    def settings(self):
        return {k: v for k, v in self.folder_now().items() if k in (*MINE, COMPOSE, VERSION_FILE, 'config/new-in-b')}

    def go_back(self, minutes=8):
        self.in_a_minute(lambda: self.ask('go back\n'))
        self.go(minutes)

    def facts(self):
        with open(os.path.join(self.folder, 'config/helper.json')) as f:
            return json.load(f)

    def copies(self):
        return sorted(os.listdir(os.path.join(self.folder, 'copies')))

    def is_back(self, helper_=A):
        """A runs with its own settings, and nothing of B or of the going back is left."""
        self.assertEqual({k: self.told()[k] for k in ('state', 'from', 'to', 'failed', 'again')}, {
            'state': 'went back', 'from': '0.1.2', 'to': '0.1.1', 'failed': '', 'again': False}, self.said)
        self.assertEqual((self.laptop.runs(), self.laptop.ruined), ('0.1.1', False))
        self.assertEqual({k: self.folder_now()[k] for k in (*MINE, COMPOSE)}, {
            '.env': self.bs_folder['.env'], 'config/config.json': '{"made": "up"}', 'altmount/altmount.db': 'made up',
            COMPOSE: compose_file('0.1.1')})
        self.assertEqual(json.loads(self.folder_now()[VERSION_FILE])['version'], '0.1.1')
        self.assertEqual({n.split('/')[0] for n in self.inside()}, {'kaijuflow.py', 'rescue.py', 'now', 'last-working'})
        self.assertEqual({k: self.at(f'now/{k}') for k in self.a_now}, self.a_now)
        unit = {A: self.unit, self.PROGRAM: self.bs_unit}[helper_]
        self.assertEqual((self.at('kaijuflow.py') == helper_, self.laptop.read(UNIT)), (True, unit), self.said)
        self.assertEqual((self.at('last-working/kaijuflow.py') == helper_, self.at('last-working/kaijuflow-helper.service')), (True, unit))
        self.assertEqual(self.laptop.images, {stored(i) for i in images('0.1.1')} | {'photos:1'})
        self.assertNotIn('before', self.facts())


class AGoodGoingBack(GoBack):
    def test_a_runs_with_its_settings_its_helper_its_service_file_and_its_rescue_program(self):
        self.go_back()
        self.is_back()
        self.assertEqual(self.names(), ['stop', 'start 0.1.1'])
        self.assertEqual(self.at('rescue.py').decode(), self.rescue)
        self.assertEqual(self.told()['clickedAt'], self.clicked())

    def clicked(self):
        return '2027-01-15T09:05:05Z'


if __name__ == '__main__':
    unittest.main()

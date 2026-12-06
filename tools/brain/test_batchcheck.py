"""Tests for the owner's one go for the whole waiting batch (#667): batchcheck.py (the question, the temporary copy, the
check) and batchgo.py (the go, asked for by brainrun.py at the very stop of the everyday KaijuFlow).

Git is real, in throwaway repos with a throwaway remote; GitHub, Docker and the check itself are stand-ins.
    python3 -I -m unittest discover -s tools/brain -p 'test_batchcheck.py'
"""
import unittest

import batchgo
from test_everyday import EverydayCheckWorld
from test_quickcheck import check_cfg, run_check
from test_settings import make_copies, tempdir


class GoAtTheStopTest(unittest.TestCase):
    """A check run from a batch's copy stops the everyday KaijuFlow only while that batch's go is open."""

    def setUp(self):
        self.batches = tempdir(self)
        self.cfg = dict(check_cfg(self), stop_everyday=True, test_dir=make_copies(self))

    def run_on_copy(self, batch=None):
        world = EverydayCheckWorld(self.cfg)
        world.setup.cfg['batches'] = self.batches
        self.copy = world.setup.git_info()[0]
        if batch is not None:
            batchgo.write(dict(batch, commit=self.copy), self.batches)
        code, out = run_check(self.cfg, world)
        return code, out, world.docker.verbs('stop', 'start')

    def test_a_copy_without_the_owners_go_stops_nothing(self):
        for go in (None, {'said': 'go', 'stops': 0}):
            with self.subTest(go=go):
                code, out, docker = self.run_on_copy({'id': 'abc', 'go': go})
                self.assertEqual((code, docker), (1, []), out)
                self.assertIn("no go from the owner", out)

    def test_an_open_go_is_used_up_by_the_stop(self):
        code, out, docker = self.run_on_copy({'id': 'abc', 'go': {'said': 'go', 'stops': 1}})
        self.assertEqual(code, 0, out)
        self.assertEqual([c[1] for c in docker], ['stop', 'start'])
        batch = batchgo.read(self.copy, self.batches)
        self.assertEqual((batch['go']['stops'], batch['used']), (0, True))

    def test_a_batch_file_that_cannot_be_read_stops_nothing(self):
        world = EverydayCheckWorld(self.cfg)
        with open(batchgo.path(world.setup.git_info()[0], self.batches), 'w') as f:
            f.write('{')
        code, out, docker = self.run_on_copy()
        self.assertEqual((code, docker), (1, []), out)

    def test_a_check_that_is_no_batch_goes_by_the_owners_word_as_before(self):
        code, out, docker = self.run_on_copy()
        self.assertEqual(code, 0, out)
        self.assertEqual([c[1] for c in docker], ['stop', 'start'])


if __name__ == '__main__':
    unittest.main()

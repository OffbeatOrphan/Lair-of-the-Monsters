"""Tests for going back by hand, the helper's side (#581, spec #574, "Going back by hand"), on test_update.py's stand-in
laptop: KaijuFlow's "go back", left after a real update there from A to B, with the helpers and the rescue program running.
    python3 -I -m unittest discover -s installer -p 'test_go_back.py'
"""
import json
import os
import shutil
import unittest
from unittest import mock

from test_hand_over import A, HELPERS, OTHER_UNIT, UNIT, helper
from test_install import stored, tree
from test_update import COMPOSE, GOOD, SIGNATURE, VERSION_FILE, Update, compose_file, images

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
        self.assertEqual(self.ran(B=self.PROGRAM), ['B+', 'A'])

    def test_as_result_and_facts_are_this_going_backs_before_a_starts(self):
        """The copy holds what KaijuFlow was told as it was made: an old "updating" to B would have it update again."""
        self.assertEqual(json.loads(self.folder_at('copies')[self.AS_COPY + 'config/update-result.json'])['state'], 'updating')
        self.go_back()
        start = dict(self.laptop.steps)['start 0.1.1']
        told, facts = (json.loads(start[f'config/{f}.json']) for f in ('update-result', 'helper'))
        self.assertEqual({k: told[k] for k in ('state', 'from', 'to', 'failed', 'again', 'clickedAt')}, {
            'state': 'going back', 'from': '0.1.2', 'to': '0.1.1', 'failed': '', 'again': False, 'clickedAt': self.told()['clickedAt']})
        self.assertNotIn('before', facts)
        self.assertEqual([n for n in start if n.startswith(('config/new-helper', 'config/update-request', 'config/startup-check'))], [])

    def test_as_old_start_up_check_does_not_count(self):
        self.mine(self.AS_COPY + 'config/startup-check.json', json.dumps({'version': '0.1.1', **GOOD}))
        self.laptop.a_says = []
        self.go_back(12)
        self.assertIn('KaijuFlow 0.1.1 did not say whether it works', self.told()['failed'])

    def test_bs_settings_are_copied_first_and_the_copy_gone_back_to_stays_among_3(self):
        for day in (1, 2, 3):
            self.mine(f'copies/2030-12-0{day}-120000-0.1.2/MADE-BY-AN-UPDATE.txt', '')  # of updates from B that failed
        self.go_back()
        self.is_back()
        new = [n for n in self.copies() if n.startswith('2027') and n.endswith('0.1.2')]
        self.assertEqual(self.copies(), [self.AS_COPY.split('/')[1], *new, '2030-12-02-120000-0.1.2', '2030-12-03-120000-0.1.2'])
        copy = {n: self.folder_at('copies').get(f'copies/{new[0]}/{n}') for n in self.bs_folder}
        self.assertEqual(copy, self.bs_folder)
        self.assertEqual(self.folder_now()[self.AS_COPY + 'config/config.json'], '{"made": "up"}')

    def test_the_newest_copy_an_update_made_of_a_is_the_one(self):
        self.mine('copies/2026-01-01-120000-0.1.1/config/config.json', 'of an update to B that failed')
        self.mine('copies/2026-01-01-120000-0.1.1/MADE-BY-AN-UPDATE.txt', '')
        self.mine('copies/2031-01-01-120000-0.1.1/config/config.json', 'the one the install made')
        self.go_back()
        self.is_back()

    def test_images_that_are_gone_are_downloaded_while_b_still_runs(self):
        self.laptop.images.discard(stored(images('0.1.1')[1]))
        self.go_back()
        self.is_back()
        self.assertEqual(self.names(), ['pull', 'stop', 'start 0.1.1'])
        self.assertIn(['docker', 'pull', images('0.1.1')[1]], self.laptop.ran)

    def test_the_log_says_each_step(self):
        lines = len(self.log().splitlines())
        self.go_back()
        for line, words in zip(self.log().splitlines()[lines:], (
                'Going back from KaijuFlow 0.1.2 to 0.1.1', 'Stopping KaijuFlow', 'Copying the settings to copies/2027-01-15-',
                f'Putting the settings back from {self.AS_COPY[:-1]}', 'Starting KaijuFlow 0.1.1', 'Checking KaijuFlow 0.1.1',
                'KaijuFlow 0.1.1 works', 'Went back to KaijuFlow 0.1.1'), strict=True):
            self.assertIn(words, line)

    def test_update_now_to_b_works_again_and_so_does_going_back(self):
        self.go_back()
        with open(os.path.join(self.folder, 'config/newest-version.json')) as f:
            self.assertEqual(json.load(f)['version'], '0.1.2')
        self.click()
        self.assertEqual((self.told()['state'], self.laptop.runs(), self.facts()['before']), ('updated', '0.1.2', '0.1.1'), self.said)
        self.assertEqual(self.inside('before'), {**self.a_now, 'kaijuflow-helper.service': self.unit})
        self.go_back()
        self.is_back()

    def folder_at(self, start):
        return {n: t for n, t in self.folder_now().items() if n.startswith(start)}


class TheVersionBefore(GoBack):
    """`before` in the helper's file: KaijuFlow's button is there with it."""

    def test_it_is_told_as_soon_as_the_update_is_done(self):
        self.assertEqual(self.facts()['before'], '0.1.1')
        self.assertEqual(self.facts()['port'], 1400)

    def test_without_a_whole_copy_of_it_there_is_none_and_a_request_changes_nothing(self):
        for gone in ('altmount', 'MADE-BY-AN-UPDATE.txt', ''):
            with self.subTest(gone=gone):
                self.setUp()
                copy = os.path.join(self.folder, self.AS_COPY)
                os.rename(os.path.join(copy, gone), os.path.join(self.home, 'elsewhere'))
                self.go_back(3)
                self.assertNotIn('before', self.facts())
                self.assertEqual((self.told()['state'], self.told()['from'], self.told()['to']), ('nothing changed', '0.1.2', '0.1.1'))
                self.assertIn('no copy of the settings', self.told()['failed'])
                self.assertEqual((self.names(), self.inside()), ([], self.bs_helpers))

    def test_a_laptop_that_was_never_updated_has_none_and_the_request_is_thrown_away(self):
        shutil.rmtree(os.path.join(self.laptop.root, HELPERS, 'before'))
        told = self.told()
        self.go_back(3)
        self.assertNotIn('before', self.facts())
        self.assertEqual((self.told(), self.names(), os.path.exists(self.request)), (told, [], False))

    def test_an_old_request_is_thrown_away(self):
        self.in_a_minute(lambda: self.ask('go back\n', age=700))
        self.go(3)
        self.assertEqual((self.told()['state'], self.names()), ('updated', []))


class Failing(GoBack):
    """Whatever fails before A passed its check ends with B, its settings as they were and its helper; A can be gone back to
    once more, and nothing tries that by itself."""

    def still_b(self, *words, can_go_back=True):
        self.assertEqual({k: self.told()[k] for k in ('state', 'from', 'to', 'again')}, {
            'state': 'nothing changed', 'from': '0.1.2', 'to': '0.1.1', 'again': False}, self.said)
        self.assertEqual(self.laptop.runs(), '0.1.2')
        self.assertEqual(self.settings(), self.bs_folder)
        self.assertEqual((self.inside(), self.laptop.read(UNIT)), (self.bs_helpers, self.bs_unit), self.said)
        self.assertEqual({n for n in os.listdir(self.folder) if n.startswith('.')}, {'.env'})
        self.assertLessEqual({stored(i) for n in ('0.1.1', '0.1.2') for i in images(n) if stored(i) in self.laptop.registry},
                             self.laptop.images)
        self.assertFalse(self.laptop.ruined)
        self.assertEqual(self.facts().get('before'), '0.1.1' if can_go_back else None)
        for w in words:
            self.assertIn(w, self.told()['failed'], self.said)
            self.assertIn(w, self.log())

    def fails(self, *words, minutes=14, **laptop):
        for name, value in laptop.items():
            setattr(self.laptop, name, value)
        self.go_back(minutes)
        self.still_b(*words)


class GoingBackThatFails(Failing):
    def test_an_a_that_does_not_start_answer_or_work(self):
        for words, laptop in (
                ('KaijuFlow 0.1.1 did not start: unhealthy', {'up_fails_for': {'0.1.1': 'unhealthy'}}),
                ('KaijuFlow 0.1.1 did not answer.', {'silent': ('0.1.1',)}),
                ('KaijuFlow 0.1.1 could not log in to the Usenet provider: 481',
                 {'a_says': [(5, {**GOOD, 'provider': 'failed', 'providerDetail': '481'})]})):
            with self.subTest(words):
                self.setUp()
                self.fails(words, 'KaijuFlow 0.1.2 works again.', **laptop)
                self.assertEqual(self.names(), ['stop', 'start 0.1.1', 'stop', 'start 0.1.2'])

    def test_it_can_be_tried_again_by_hand(self):
        self.fails('did not answer', silent=('0.1.1',))
        self.laptop.silent = ()
        self.go_back()
        self.is_back()

    def test_an_image_that_is_gone_and_cannot_be_downloaded_leaves_b_running(self):
        self.laptop.images.discard(stored(images('0.1.1')[0]))
        self.laptop.registry.discard(stored(images('0.1.1')[0]))
        self.fails('KaijuFlow 0.1.1 could not be downloaded: Error response from daemon: manifest unknown')
        self.assertEqual(self.names(), ['pull'])

    def test_a_kaijuflow_that_cannot_be_stopped(self):
        self.fails('could not be stopped', stop_fails='cannot stop')

    def test_settings_that_cannot_be_copied(self):
        real = os.mkdir
        with mock.patch('os.mkdir', lambda name, *a, **k: full() if str(name).endswith('-0.1.2.part') else real(name, *a, **k)):
            self.fails('The settings could not be copied: [Errno 28] No space left')
        self.assertEqual(self.names(), ['stop', 'start 0.1.2'])

    def test_the_log_says_it(self):
        self.fails(silent=('0.1.1',))
        self.assertIn('Did not go back to KaijuFlow 0.1.1: KaijuFlow 0.1.1 did not answer. KaijuFlow 0.1.2 works again.',
                      self.log().splitlines()[-1])


def full():
    raise OSError(28, 'No space left on device')


if __name__ == '__main__':
    unittest.main()

"""Tests for a signed "look here from now on" (#705, spec #574, "Looking"): the Version file's `place` moves where the Kaiju
Version Helper looks for Versions. Through the helper's run command, on test_looking.py's stand-ins.
    python3 -I -m unittest discover -s installer -p 'test_place.py'
"""
import json
import os
import unittest

from test_looking import HELPERS, HOUR, LIST, Looking

NEW = 'https://api.example/repos/someone/new-home/releases'
NEWER = 'https://api.example/repos/someone/newer-home/releases'


class Moving(Looking):
    def looks(self, place, number):
        """The helper starts and looks once: KaijuFlow is told this place and this number."""
        self.laptop.asked.clear()
        said = self.run_helper()
        self.assertEqual((self.told()['place'], self.told()['version']), (place, number))
        return said

    def installed_signed(self, number, says, key=None, signature=None):
        """The Version that runs, as an install or an update leaves its files."""
        files = self.release(number, says=says, key=key, signature=signature)['assets']
        for asset in files:
            path = self.put(f"{HELPERS}/now/{asset['name']}", '')
            with open(path, 'wb') as f:
                f.write(self.laptop.downloads[asset['browser_download_url']])


class TheMove(Moving):
    def test_a_signed_version_moves_where_the_helper_looks_from_the_next_look_on(self):
        self.releases(self.release('0.1.2', says=NEW))
        self.releases(self.release('0.1.3', says=NEW), self.release('0.1.2', says=NEW), place=NEW)
        self.run_helper(hours=6.1)
        self.assertEqual((self.told()['place'], self.told()['version']), (NEW, '0.1.3'))
        del self.laptop.downloads[LIST]  # the old place is gone
        self.looks(NEW, '0.1.3')
        self.assertNotIn(LIST, self.laptop.asked)

    def test_the_highest_signed_number_ever_seen_says_where(self):
        self.releases(self.release('0.1.5', says=NEW))
        self.releases(self.release('0.1.5', says=NEW), place=NEW)
        self.looks(LIST, '0.1.5')
        for lower in ('0.1.4', '0.1.5-test.1', '0.1.5'):  # back at a place, its Releases say otherwise
            self.installed('0.1.1-test.1')
            self.releases(self.release('0.1.5', says=NEW), place=NEW)
            self.looks(NEW, '0.1.5')
            self.releases(self.release(lower, says=NEWER), place=NEW)
            self.looks(NEW, lower)
            self.looks(NEW, lower)
        self.releases(self.release('0.1.6', says=NEWER), place=NEW)
        self.releases(self.release('0.1.6', says=NEWER), place=NEWER)
        self.looks(NEW, '0.1.6')
        self.looks(NEWER, '0.1.6')

    def test_one_not_signed_by_the_owner_is_ignored(self):
        self.releases(self.release('0.1.9', says=NEW), place=NEW)
        stolen = self.laptop.downloads[self.release('0.1.8')['assets'][1]['browser_download_url']]
        for bad in (dict(key=self.stranger), dict(signature=b''), dict(signature=stolen), dict(names='0.1.8')):
            with self.subTest(bad):
                self.releases(self.release('0.1.9', says=NEW, **bad), self.release('0.1.2', says=LIST))
                self.looks(LIST, '0.1.2')
                self.looks(LIST, '0.1.2')
                self.assertNotIn(NEW, self.laptop.asked)

    def test_what_is_no_web_address_is_ignored(self):
        for says in ('file:///etc/passwd', 'ftp://a/b', 'http://a b', 7, ['https://x'], {'a': 1}):
            self.releases(self.release('0.1.2', says=says))
            self.looks(LIST, '0.1.2')
            self.looks(LIST, '0.1.2')

    def test_a_kept_place_that_cannot_be_read_is_started_afresh_and_the_helper_goes_on(self):
        self.releases(self.release('0.1.2'))
        good = {'place': NEW, 'version': '0.1.2', 'says': NEW}
        for text in ('', '[]', 'null', '7', '"x"', '{}', '[' * 60_000, json.dumps({**good, 'place': 'file:///etc/passwd'}),
                     json.dumps({**good, 'says': None}), json.dumps({**good, 'version': 7}),
                     json.dumps({**good, 'version': 'what'})):
            with self.subTest(text[:60]):
                self.put(f'{HELPERS}/place.json', text)
                self.looks(LIST, '0.1.2')

    def test_a_place_that_cannot_be_kept_is_said_and_the_version_still_offered(self):
        os.mkdir(os.path.join(self.laptop.root, HELPERS, 'place.json'))
        self.releases(self.release('0.1.2', says=NEW))
        self.assertIn('place.json', self.looks(LIST, '0.1.2'))

    def test_roots_own_word_still_beats_it(self):
        self.releases(self.release('0.1.2', says=NEW))
        self.releases(self.release('0.1.5', says=NEW), place=NEW)
        self.looks(LIST, '0.1.2')
        path = self.put('etc/kaijuflow/place', NEWER)
        os.chmod(path, 0o644)
        os.chmod(os.path.dirname(path), 0o755)
        self.releases(self.release('0.1.4', says=LIST), place=NEWER)
        self.looks(NEWER, '0.1.4')
        self.assertEqual(self.laptop.asked[0], NEWER)
        self.assertNotIn(NEW, self.laptop.asked)


if __name__ == '__main__':
    unittest.main()

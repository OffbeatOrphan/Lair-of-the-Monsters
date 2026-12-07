"""Tests for the Kaiju Version Helper's look for a newer Version (#712, spec #574, "Looking"): the helper's run command on
test_install.py's stand-in laptop, with a stand-in for GitHub's list of Releases and throwaway keys. The signature is
checked by the real rescue program, holding those keys.
    python3 -I -m unittest discover -s installer -p 'test_looking.py'
"""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest

import kaijuflow
from test_install import Enough, FakeLaptop
from test_signature import ThrowawayKey, rescue_program

LIST = 'https://api.github.com/repos/ReyesPascal/KaijuFlow/releases'
HELPERS = 'usr/local/lib/kaijuflow'  # the helper's own folder
HOUR = 3600


class LookingLaptop(FakeLaptop):
    """The stand-in laptop, on which the rescue program's check really runs."""

    def run(self, argv, cwd=None):
        if argv[:3] == ['/usr/bin/python3', '-I', os.path.join(self.root, HELPERS, 'rescue.py')] and argv[3] == 'check':
            return kaijuflow.Laptop.run(self, argv, cwd)
        return super().run(argv, cwd)


class Looking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key, cls.stranger = ThrowawayKey(), ThrowawayKey()

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix='kf-looking-')
        self.addCleanup(shutil.rmtree, self.home)
        self.folder = os.path.join(self.home, 'kaijuflow')
        self.file = os.path.join(self.folder, 'config', 'newest-version.json')
        os.makedirs(os.path.dirname(self.file))
        self.laptop = LookingLaptop(self.home)
        self.addCleanup(shutil.rmtree, self.laptop.root)
        self.laptop.downloads = {}
        self.put(f'{HELPERS}/rescue.py', rescue_program(self.key.public))
        self.installed('0.1.1')
        self.releases()

    def put(self, path, text):
        """A file in the laptop's own folders."""
        path = os.path.join(self.laptop.root, path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        return path

    def installed(self, number):
        self.put(f'{HELPERS}/now/kaijuflow-version.json', json.dumps({'version': number}))

    def release(self, number, names=None, key=None, signature=None, **fields):
        """One entry of the list, in GitHub's form, its files put up for download: the Version file names `names` (the
        Release's own number) and is signed by `key` (the owner's), unless `signature` is given (b'': there is none)."""
        files = {'kaijuflow-version.json': json.dumps({'version': names or number, 'later': 'a field not known yet'}).encode()}
        files['kaijuflow-version.json.sig'] = (
            (key or self.key).sign(files['kaijuflow-version.json']) if signature is None else signature)
        assets = []
        for name, data in files.items():
            if data:
                url = f'https://files.example/{number}/{name}'
                self.laptop.downloads[url] = data
                assets.append({'name': name, 'browser_download_url': url})
        return {'tag_name': f'v{number}', 'draft': False, 'prerelease': '-test.' in number, 'body': f'Notes of {number}',
                'assets': assets, **fields}

    def releases(self, *found, place=LIST):
        self.laptop.downloads[place] = json.dumps(found).encode()

    def run_helper(self, hours=0):
        """Runs the helper for a minute, or for `hours`; returns what it said."""
        self.laptop.rounds = [lambda: None] * int(hours * 60)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), self.assertRaises(Enough):
            kaijuflow.main(['run', self.folder, '1337'], self.laptop)
        return out.getvalue()

    def told(self):
        """What KaijuFlow is told."""
        with open(self.file) as f:
            return json.load(f)

    def offered(self, *found):
        """The number KaijuFlow is told with these Releases in the list."""
        self.releases(*found)
        self.said = self.run_helper()
        return self.told()['version']


class ANewerVersion(Looking):
    def test_it_is_written_with_its_notes_as_the_helper_starts(self):
        self.releases(self.release('0.1.2', body='Faster <b>search</b> → \ud800'))
        self.run_helper()
        self.assertEqual(self.told(), {'version': '0.1.2', 'notes': 'Faster <b>search</b> → \ud800',
                                       'lookedAt': '2027-01-15T08:00:00Z', 'place': LIST})

    def test_with_nothing_newer_it_says_that(self):
        self.assertIsNone(self.offered(self.release('0.1.1'), self.release('0.1.0')))
        self.assertEqual(self.told(), {'version': None, 'notes': '', 'lookedAt': '2027-01-15T08:00:00Z', 'place': LIST})
        self.assertIsNone(self.offered())

    def test_it_looks_again_every_6_hours(self):
        self.laptop.at[HOUR] = lambda: self.releases(self.release('0.1.2'))
        self.run_helper(hours=5.9)
        self.assertIsNone(self.told()['version'])
        self.laptop.clock = 0.0
        self.laptop.asked.clear()
        self.releases()
        self.laptop.at[HOUR] = lambda: self.releases(self.release('0.1.2'))
        self.run_helper(hours=13)
        self.assertEqual(self.told()['version'], '0.1.2')
        self.assertEqual(self.told()['lookedAt'], '2027-01-15T20:00:00Z')
        self.assertEqual(self.laptop.asked.count(LIST), 3)

    def test_hours_the_laptop_slept_count(self):
        self.laptop.asleep = 0
        self.laptop.wall_clock = lambda: 1_800_000_000 + self.laptop.clock + self.laptop.asleep

        def sleeps():
            self.laptop.asleep = 8 * HOUR
            self.releases(self.release('0.1.2'))
        self.laptop.at[120] = sleeps
        self.run_helper(hours=0.1)
        self.assertEqual(self.told()['version'], '0.1.2')

    def test_notes_left_empty_on_github_are_empty(self):
        self.assertEqual(self.offered(self.release('0.1.2', body=None)), '0.1.2')
        self.assertEqual(self.told()['notes'], '')

    def test_the_file_belongs_to_the_settings_folders_owner_and_a_link_there_is_never_written_through(self):
        target = self.put('etc/important', 'kept')
        os.symlink(target, self.file)
        self.assertEqual(self.offered(self.release('0.1.2')), '0.1.2')
        with open(target) as f:
            self.assertEqual(f.read(), 'kept')
        self.assertFalse(os.path.islink(self.file))
        st = os.stat(os.path.dirname(self.file))
        self.assertIn((st.st_uid, st.st_gid), [w for p, w in self.laptop.owners.items() if 'newest-version' in p])


class Which(Looking):
    def test_several_behind_is_offered_the_highest_number_wherever_it_is_in_the_list(self):
        self.assertEqual(self.offered(*map(self.release, ('0.1.9', '0.1.10', '0.1.2', '0.1.1'))), '0.1.10')
        self.assertEqual(self.told()['notes'], 'Notes of 0.1.10')

    def test_a_draft_is_never_seen(self):
        for number in ('0.1.1', '0.1.1-test.1'):
            self.installed(number)
            self.assertEqual(self.offered(self.release('0.1.3', draft=True), self.release('0.1.2')), '0.1.2')

    def test_a_version_install_never_sees_a_test_version_or_a_version_still_marked_a_pre_release(self):
        hidden = (self.release('0.1.4-test.1'), self.release('0.1.4-test.2', prerelease=False),
                  self.release('0.1.3', prerelease=True))
        self.assertIsNone(self.offered(*hidden))
        self.assertEqual(self.offered(*hidden, self.release('0.1.2')), '0.1.2')

    def test_a_test_version_install_sees_both(self):
        self.installed('0.1.1-test.2')
        self.assertIsNone(self.offered(self.release('0.1.1-test.2'), self.release('0.1.1-test.1'), self.release('0.1.0')))
        self.assertEqual(self.offered(self.release('0.1.1-test.10'), self.release('0.1.1-test.9')), '0.1.1-test.10')
        self.assertEqual(self.offered(self.release('0.1.1-test.10'), self.release('0.1.1', prerelease=True)), '0.1.1')
        self.assertEqual(self.offered(self.release('0.1.2-test.1'), self.release('0.1.1')), '0.1.2-test.1')

    def test_the_installed_number_is_the_helpers_own_folders_never_the_users(self):
        with open(os.path.join(self.folder, 'kaijuflow-version.json'), 'w') as f:
            json.dump({'version': '0.0.1'}, f)
        self.assertIsNone(self.offered(self.release('0.1.0')))


class Signed(Looking):
    def test_a_release_not_signed_by_the_owner_or_naming_another_number_is_passed_over_and_said(self):
        """Each is never offered, alone or above a signed one, which still is."""
        good = self.release('0.1.2')
        theirs = self.release('0.1.2')['assets'][1]['browser_download_url']
        for why, bad in (('no signature', dict(signature=b'')), ('a stranger', dict(key=self.stranger)),
                         ('a cut one', dict(signature=b'short')), ('another number', dict(names='0.1.2')),
                         ("a Test Version's", dict(names='0.1.3-test.1')),
                         ("another Release's signature", dict(signature=self.laptop.downloads[theirs]))):
            with self.subTest(why):
                release = self.release('0.1.3', **bad)
                self.assertIsNone(self.offered(release))
                self.assertIn('0.1.3', self.said)
                self.assertEqual(self.offered(release, good), '0.1.2')
                self.assertEqual(self.told()['notes'], 'Notes of 0.1.2')

    def test_a_signed_file_that_is_no_version_file_is_passed_over(self):
        for text in (b'not json', b'[]', b'\xff', b'[' * 60_000):
            release = self.release('0.1.3')
            urls = [a['browser_download_url'] for a in release['assets']]
            self.laptop.downloads.update(zip(urls, (text, self.key.sign(text))))
            self.assertEqual(self.offered(release, self.release('0.1.2')), '0.1.2', text[:9])

    def test_a_file_gone_from_its_address_is_passed_over(self):
        for i in (0, 1):
            release = self.release('0.1.3')
            del self.laptop.downloads[release['assets'][i]['browser_download_url']]
            self.assertEqual(self.offered(release, self.release('0.1.2')), '0.1.2')

    def test_only_web_addresses_are_downloaded(self):
        release = self.release('0.1.3')
        for address in ('file:///etc/hostname', 'ftp://files.example/x', None, 7, ['https://x']):
            release['assets'][1]['browser_download_url'] = address
            self.assertEqual(self.offered(release, self.release('0.1.2')), '0.1.2')
            self.assertNotIn(address, self.laptop.asked)

    def test_without_a_rescue_program_that_works_nothing_is_offered(self):
        self.put(f'{HELPERS}/rescue.py', 'broken(')
        self.assertIsNone(self.offered(self.release('0.1.2')))


if __name__ == '__main__':
    unittest.main()

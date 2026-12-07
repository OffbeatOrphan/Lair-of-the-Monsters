"""Tests for the Version's files at the install (#575, spec #574, ADR 0017): the install line downloads the Version file,
the compose file and the rescue program, holds them and itself against the Version file's fingerprints before anything
changes, and keeps them. Driven as test_install.py drives it, on its stand-in laptop.
    python3 -I -m unittest discover -s installer -p 'test_version_files.py'
"""
import json
import unittest

import test_install
from test_install import RELEASE, TAG

VERSION_FILE, SIGNATURE = 'kaijuflow-version.json', 'kaijuflow-version.json.sig'


class HeldAgainstTheVersionFile(test_install.Install):
    """Nothing is changed when a file is missing or is not the one the Version file names."""

    def stops(self, *words):
        code, out = self.install()
        self.assertEqual(code, 1, out)
        for w in (*words, 'Nothing was changed'):
            self.assertIn(w, out)
        self.made_nothing()

    def version_file(self, **changes):
        """The Version file on the Release with these fields changed; None takes a field out."""
        v = {**json.loads(self.laptop.downloads[RELEASE + VERSION_FILE]), **changes}
        self.laptop.downloads[RELEASE + VERSION_FILE] = json.dumps({k: x for k, x in v.items() if x is not None}).encode()

    def test_a_file_that_is_not_the_one_the_version_file_names_stops_the_install(self):
        for name, what in (('docker-compose.yml', 'compose file'), ('rescue.py', 'rescue program')):
            with self.subTest(name=name):
                self.setUp()
                self.laptop.downloads[RELEASE + name] += b'# one line more\n'
                self.stops(f"{TAG}'s {what} is not the one its Version file names")

    def test_another_versions_program_stops_the_install(self):
        """A kaijuflow.py of another Version, run with this one's tag: it would become this Version's helper."""
        self.version_file(helper='sha256:' + '0' * 64)
        self.stops(f"This program is not KaijuFlow {TAG}'s own", 'copy the whole install line')

    def test_a_version_file_that_names_no_fingerprint_or_another_version_or_is_not_json_stops_the_install(self):
        for changes, words in (({'compose': None}, 'compose file is not the one'), ({'rescue': 7}, 'rescue program is not'),
                               ({'version': '0.1.9'}, 'Version file cannot be used')):
            with self.subTest(changes=changes):
                self.setUp()
                self.version_file(**changes)
                self.stops(words)
        for text in (b'not json', b'[]', b'\xff\xfe'):
            with self.subTest(text=text):
                self.setUp()
                self.laptop.downloads[RELEASE + VERSION_FILE] = text
                self.stops('Version file cannot be used')

    def test_a_release_without_one_of_the_files_stops_the_install_and_names_it(self):
        for name, what in ((VERSION_FILE, 'Version file'), ('docker-compose.yml', 'compose file'),
                           ('rescue.py', 'rescue program')):
            with self.subTest(name=name):
                self.setUp()
                del self.laptop.downloads[RELEASE + name]
                self.stops(f"Could not download KaijuFlow {TAG}'s {what}", RELEASE + name)


if __name__ == '__main__':
    unittest.main()

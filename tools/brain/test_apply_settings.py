"""Tests for `testbed.py apply <copy>` (ticket #163): the expected settings written into one test copy's config.

Fixture test copies in a temporary folder with a planted fake key; nothing real is read or written.
    python3 -I -m unittest discover -s tools/brain -p 'test_*.py'
"""
import contextlib
import io
import json
import os
import unittest

import brainreport as br
import brainrun
import testbed
from test_preflight import PLENTY, FakeWorld, make_cfg, run_command
from test_settings import SECRET, make_copies, rules, tempdir

STAMP = '20261115T120000Z'


def apply(td, copy, expected=None):
    """Runs the command as the owner would, with TEST_DIR pointing at the fixture folder; returns (exit code, output)."""
    out = io.StringIO()
    old = os.environ.get('TEST_DIR')
    os.environ['TEST_DIR'] = td
    try:
        with contextlib.redirect_stdout(out):
            code = testbed.main(['testbed.py', 'apply', copy] + (['--expected', expected] if expected else []))
    finally:
        if old is None:
            del os.environ['TEST_DIR']
        else:
            os.environ['TEST_DIR'] = old
    return code, out.getvalue()


def read(path):
    with open(path) as f:
        return f.read()


def write_expected(case, entries):
    path = os.path.join(tempdir(case), 'expected-settings.json')
    with open(path, 'w') as f:
        json.dump({'expected': entries}, f)
    return path


class ApplyJsonCopyTest(unittest.TestCase):
    def setUp(self):
        self.td = make_copies(self)
        self.path = os.path.join(self.td, 'config/config.json')
        self.before = read(self.path)
        want = rules()
        want['movieFilters']['maxFileSize'] = 9000
        want['movieFilters']['sortOrder'] = ['size', 'quality', 'language']
        want['tvFilters']['enabledSorts']['language'] = True
        self.expected = write_expected(self, [{'copies': ['kaijuflow'], 'settings': want}])

    def test_the_copy_is_backed_up_the_values_written_and_the_changes_printed_one_by_one(self):
        code, text = apply(self.td, 'kaijuflow', self.expected)
        self.assertEqual(code, 0, text)
        backups = os.listdir(os.path.join(self.td, 'backups'))
        self.assertEqual(len(backups), 1, backups)
        self.assertEqual(read(os.path.join(self.td, 'backups', backups[0])), self.before)  # the copy as it was
        self.assertTrue(backups[0].startswith('kaijuflow-') and backups[0].endswith('-config.json'), backups)
        lines = text.splitlines()
        self.assertEqual(lines[0], f'Codename: Kaiju: config/config.json backed up to backups/{backups[0]}.')
        self.assertEqual(lines[1:-1], [
            'Codename: Kaiju: movieFilters.sortOrder: ["quality", "size", "language"] -> ["size", "quality", "language"]',
            'Codename: Kaiju: movieFilters.maxFileSize: 3000 -> 9000',
            'Codename: Kaiju: tvFilters.enabledSorts.language: false -> true'])
        self.assertEqual(lines[-1], 'Codename: Kaiju: 3 settings changed in config/config.json.')
        self.assertNotIn(SECRET, text)

    def test_every_other_setting_is_left_as_it_was_and_the_keys_stay_in_the_file(self):
        apply(self.td, 'kaijuflow', self.expected)
        data = json.loads(read(self.path))
        self.assertEqual(data['movieFilters']['maxFileSize'], 9000)
        names = ['movieFilters', 'tvFilters']
        self.assertEqual(testbed.outside_named(br.flatten(data), names), testbed.outside_named(br.flatten(json.loads(self.before)), names))
        self.assertEqual(data['indexers'][0]['apiKey'], SECRET)  # the real values are written back, not the reader's ***

    def test_a_missing_rule_and_an_extra_setting_are_named_once_each(self):
        mine = rules()
        mine['tvFilters']['rules']['rankedRegexPatterns'] = []
        mine['tvFilters']['minFileSize'] = 5
        td = make_copies(self, kf_rules=mine)
        code, text = apply(td, 'kaijuflow', write_expected(self, [{'copies': ['kaijuflow'], 'settings': rules()}]))
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[1:], [
            'Codename: Kaiju: tvFilters.rules: added',  # an empty list is no rule at all, as the preflight names it
            'Codename: Kaiju: tvFilters.minFileSize: removed (was 5)',
            'Codename: Kaiju: 2 settings changed in config/config.json.'])

    def test_applied_twice_the_second_time_says_nothing_changed_and_writes_nothing(self):
        apply(self.td, 'kaijuflow', self.expected)
        once = read(self.path)
        code, text = apply(self.td, 'kaijuflow', self.expected)
        self.assertEqual((code, text), (0, 'Codename: Kaiju: nothing changed; config/config.json already holds the expected settings.\n'))
        self.assertEqual(read(self.path), once)
        self.assertEqual(len(os.listdir(os.path.join(self.td, 'backups'))), 1)

    def test_a_copy_the_file_names_no_settings_for_is_refused(self):
        code, text = apply(self.td, 'altmount-kf', self.expected)
        self.assertEqual((code, text), (1, "Nothing applied: the expected settings file holds no settings for Codename: Kaiju's AltMount.\n"))
        code, text = apply(self.td, 'nzbdav', self.expected)
        self.assertEqual(code, 1)
        self.assertIn('nzbdav is not a test copy with a config file', text)
        self.assertFalse(os.path.exists(os.path.join(self.td, 'backups')))


class ApplyBackupSwitchTest(unittest.TestCase):
    """#448: an indexer's Backup switch, named by the indexer (`indexers[DrunkenSlug].backup`), set as the other settings."""

    def test_one_named_indexer_gets_its_backup_switch_and_no_other(self):
        td = make_copies(self)
        expected = write_expected(self, [{'copies': ['kaijuflow'], 'settings': {'indexers[DrunkenSlug].backup': True}}])
        code, text = apply(td, 'kaijuflow', expected)
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[1:], ['Codename: Kaiju: indexers[DrunkenSlug].backup: added, true',
                                                 'Codename: Kaiju: 1 setting changed in config/config.json.'])
        data = json.loads(read(os.path.join(td, 'config/config.json')))
        self.assertEqual([(i['name'], i.get('backup')) for i in data['indexers']], [('NinjaCentral', None), ('DrunkenSlug', True), ('altHUB', None)])
        self.assertEqual(testbed.settings_report(td)['indexers']['kaijuflow'][1]['backup'], True)
        self.assertIn('already holds the expected settings', apply(td, 'kaijuflow', expected)[1])

    def test_an_indexer_the_copy_does_not_have_is_refused_and_nothing_is_written(self):
        td = make_copies(self)
        before = read(os.path.join(td, 'config/config.json'))
        expected = write_expected(self, [{'copies': ['kaijuflow'], 'settings': {'indexers[Nobody].backup': True}}])
        code, text = apply(td, 'kaijuflow', expected)
        self.assertEqual(code, 1, text)
        self.assertIn('has no indexer called Nobody', text)
        self.assertEqual(read(os.path.join(td, 'config/config.json')), before)


class ApplyBiomeAnswersTest(unittest.TestCase):
    """#1363: the default Biome's answers (`filters.picks`), lists of levels among them, beside its three old settings."""

    OLD = {'sortOrder': ['size', 'quality'], 'enabledPriorities': {'resolution': {'720p': False}}}
    PICKS = {'languages': [['en'], ['fr', 'de']], 'service': [], 'extras': [['imax']], 'maxGbPerHour': None}

    def applied(self, filters):
        """The lines printed for a copy with these filters, its backup line left out; its filters are PICKS beside the old three after."""
        td = make_copies(self, kf_rules={'filters': filters})
        expected = write_expected(self, [{'copies': ['kaijuflow'], 'settings': {'filters.picks': self.PICKS}}])
        code, text = apply(td, 'kaijuflow', expected)
        self.assertEqual(code, 0, text)
        self.assertEqual(json.loads(read(os.path.join(td, 'config/config.json')))['filters'], {**self.OLD, 'picks': self.PICKS})
        self.assertIn('already holds the expected settings', apply(td, 'kaijuflow', expected)[1])
        return text.splitlines()[1:]

    def test_a_copy_that_is_not_set_up_gets_the_answers_and_keeps_its_old_three(self):
        self.assertEqual(self.applied(self.OLD), ['Codename: Kaiju: filters.picks: added', 'Codename: Kaiju: 1 setting changed in config/config.json.'])

    def test_each_answer_that_differs_is_named_once_with_all_its_levels(self):
        theirs = {'languages': [['en', 'fr'], ['de']], 'service': [['nf'], ['hmax']], 'extras': [], 'maxGbPerHour': 20}
        self.assertEqual(self.applied({**self.OLD, 'picks': theirs}), [
            'Codename: Kaiju: filters.picks.languages: [["en", "fr"], ["de"]] -> [["en"], ["fr", "de"]]',
            'Codename: Kaiju: filters.picks.service: [["nf"], ["hmax"]] -> []',
            'Codename: Kaiju: filters.picks.extras: [] -> [["imax"]]',
            'Codename: Kaiju: filters.picks.maxGbPerHour: 20 -> null',
            'Codename: Kaiju: 4 settings changed in config/config.json.'])


class ApplyYamlCopyTest(unittest.TestCase):
    """KaijuFlow's AltMount copy (config.yaml, four spaces a level): the way its settings change (spec #183, AltMount tuning)."""

    SETTINGS = {'import.max_processor_workers': 4, 'streaming.max_prefetch': 8, 'segment_cache.enabled': True}

    def setUp(self):
        self.td = make_copies(self)
        self.yaml = os.path.join(self.td, 'altmount-kf/config/config.yaml')
        self.expected = write_expected(self, [{'copies': ['altmount-kf'], 'settings': self.SETTINGS}])

    def test_a_changed_setting_and_two_new_sections_are_written_and_nothing_else(self):
        before = read(self.yaml)
        code, text = apply(self.td, 'altmount-kf', self.expected)
        self.assertEqual(code, 0, text)
        backups = os.listdir(os.path.join(self.td, 'backups'))
        self.assertEqual(read(os.path.join(self.td, 'backups', backups[0])), before)
        self.assertEqual(text.splitlines()[1:], [
            "Codename: Kaiju's AltMount: import.max_processor_workers: \"2\" -> \"4\"",
            "Codename: Kaiju's AltMount: streaming.max_prefetch: added, \"8\"",
            "Codename: Kaiju's AltMount: segment_cache.enabled: added, \"true\"",
            "Codename: Kaiju's AltMount: 3 settings changed in altmount-kf/config/config.yaml."])
        after = br.flatten_yaml(read(self.yaml))
        self.assertEqual(testbed.outside_named(after, list(self.SETTINGS)), testbed.outside_named(br.flatten_yaml(before), list(self.SETTINGS)))
        self.assertEqual(read(self.yaml).count('password: ' + SECRET), before.count('password: ' + SECRET))
        self.assertNotIn(SECRET, text)
        self.assertEqual(brainrun.setting_differences(brainrun.load_expected_settings(self.expected), {'altmount-kf': after}), [])
        self.assertEqual(apply(self.td, 'altmount-kf', self.expected)[1],
                         "Codename: Kaiju's AltMount: nothing changed; altmount-kf/config/config.yaml already holds the expected settings.\n")


class ApplyCommittedFileTest(unittest.TestCase):
    """The committed expected settings file, read as it is (so a change to it is picked up)."""

    def setUp(self):
        self.td = make_copies(self)

    def test_kaijuflow_with_its_head_start_off_gets_it_switched_on(self):
        td = make_copies(self, kf_head_start=False, kf_rules={'filters': {'picks': brainrun.load_expected_settings()[0]['settings']['filters.picks']}}, backups=('drunkenslug',))
        code, text = apply(td, 'kaijuflow')
        self.assertEqual(code, 0, text)
        self.assertEqual(text.splitlines()[1:], ['Codename: Kaiju: play.whenToResolve: "on-tile-selection" -> "on-results"',
                                                 'Codename: Kaiju: 1 setting changed in config/config.json.'])
        self.assertEqual(json.loads(read(os.path.join(td, 'config/config.json')))['play']['whenToResolve'], 'on-results')

    def test_after_applying_to_every_copy_the_preflight_finds_no_difference(self):
        cfg = make_cfg(self.td, expected_settings=None)
        code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual(code, 1, text)
        self.assertIn('the expected settings file', text)
        code, out = apply(self.td, 'kaijuflow')
        self.assertEqual(code, 0, out)
        self.assertNotIn(SECRET, out)
        code, text = run_command(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual(code, 0, text)
        self.assertEqual(testbed.settings_report(self.td)['caps']['kaijuflow'], 100)  # the rest of the copy still reads
        # #369's full check runs with DrunkenSlug as the backup (owner's pick, 2026-12-02, #448)
        self.assertEqual([r['name'] for r in testbed.settings_report(self.td)['indexers']['kaijuflow'] if r['backup']], ['DrunkenSlug'])


if __name__ == '__main__':
    unittest.main()

"""Tests for `testbed.py tvdb off|on|status` (#399): the test copy's TVDB key switched off for a drill-down and back.

Fixture test copies in a temporary folder (test_settings.make_copies) with a planted fake TVDB key and PIN; the copy's
stop is faked, nothing real is read or written. The preflight's warning goes through the real reader (test_preflight's
FakeWorld), the drill report's line through a Drill-down in the quick check's fake world.
    python3 -I -m unittest discover -s tools/brain -p 'test_tvdb_switch.py'
"""
import contextlib
import io
import json
import os
import stat
import unittest
from unittest import mock

import brainrun
import testbed
from test_preflight import PLENTY, FakeWorld, make_cfg, run_command
from test_settings import make_copies

TVDB_KEY = 'tvdb-key-5f1c9e0a77'
TVDB_PIN = 'pin-8812'
KF_CONFIG = 'config/config.json'


def kf_style(data):
    """A config as KaijuFlow writes it: JSON.stringify(data, null, 2), no newline at the end."""
    return json.dumps(data, indent=2, ensure_ascii=False)


def with_tvdb(case, pin=True, newline=False):
    """A fixture test folder whose KaijuFlow config holds a TVDB key (and PIN) in the middle of its searchConfig."""
    td = make_copies(case)
    path = os.path.join(td, KF_CONFIG)
    with open(path) as f:
        data = json.load(f)
    data['searchConfig'] = {'seasonPackAdditionalPages': 2, 'tmdbApiKey': 'tmdb-x', 'tvdbApiKey': TVDB_KEY,
                            **({'tvdbPin': TVDB_PIN} if pin else {}), 'seriesPackAdditionalPages': 2, 'languages': []}
    data['note'] = 'Pokémon'  # a character JSON.stringify keeps as it is
    with open(path, 'w') as f:
        f.write(kf_style(data) + ('\n' if newline else ''))
    return td


def read(path):
    with open(path) as f:
        return f.read()


def tvdb(td, *args, stop_code=0):
    """Runs `testbed.py tvdb <args>` as the owner would, TEST_DIR at the fixture folder and Docker faked; returns
    (exit code, output, the docker calls)."""
    out, calls = io.StringIO(), []

    def run(argv):
        calls.append(argv)
        return stop_code
    with mock.patch.dict(os.environ, {'TEST_DIR': td}), mock.patch.object(testbed, '_run', run), \
            contextlib.redirect_stdout(out):
        code = testbed.main(['testbed.py', 'tvdb'] + list(args))
    return code, out.getvalue(), calls


class OffThenOnTest(unittest.TestCase):
    def setUp(self):
        self.td = with_tvdb(self)
        self.path = os.path.join(self.td, KF_CONFIG)
        self.before = read(self.path)

    def test_off_then_on_gives_back_the_config_byte_for_byte(self):
        self.assertEqual(tvdb(self.td, 'off')[0], 0)
        self.assertNotEqual(read(self.path), self.before)
        code, out, _ = tvdb(self.td, 'on')
        self.assertEqual(code, 0, out)
        self.assertEqual(read(self.path), self.before)
        self.assertFalse(os.path.exists(os.path.join(self.td, testbed.TVDB_ASIDE)))

    def test_a_config_ending_in_a_newline_comes_back_byte_for_byte_too(self):
        td = with_tvdb(self, newline=True)
        before = read(os.path.join(td, KF_CONFIG))
        tvdb(td, 'off')
        tvdb(td, 'on')
        self.assertEqual(read(os.path.join(td, KF_CONFIG)), before)

    def test_off_moves_only_the_key_and_pin_into_a_private_file_and_backs_the_config_up(self):
        code, out, calls = tvdb(self.td, 'off')
        self.assertEqual(code, 0, out)
        was, now = json.loads(self.before), json.loads(read(self.path))
        del was['searchConfig']['tvdbApiKey'], was['searchConfig']['tvdbPin']
        self.assertEqual(now, was)  # every other setting as it was
        self.assertEqual(list(now['searchConfig']), list(was['searchConfig']))  # in its order
        aside = os.path.join(self.td, testbed.TVDB_ASIDE)
        self.assertEqual(stat.S_IMODE(os.stat(aside).st_mode), 0o600)
        self.assertIn(TVDB_KEY, read(aside))
        self.assertIn(TVDB_PIN, read(aside))
        [backup] = os.listdir(os.path.join(self.td, testbed.BACKUP_DIR))
        self.assertEqual(read(os.path.join(self.td, testbed.BACKUP_DIR, backup)), self.before)
        self.assertIn('backed up to backups/', out)
        # the copy is stopped first, so a running KaijuFlow cannot write the key it holds back into its config
        self.assertEqual([c[-2:] for c in calls], [['stop', 'kaijuflow']])

    def test_without_a_pin_only_the_key_moves_and_comes_back(self):
        td = with_tvdb(self, pin=False)
        before = read(os.path.join(td, KF_CONFIG))
        tvdb(td, 'off')
        self.assertNotIn('tvdbApiKey', json.loads(read(os.path.join(td, KF_CONFIG)))['searchConfig'])
        tvdb(td, 'on')
        self.assertEqual(read(os.path.join(td, KF_CONFIG)), before)

    def test_nothing_printed_holds_the_key_or_the_pin(self):
        said = ''.join(tvdb(self.td, *a)[1] for a in (['status'], ['off'], ['status'], ['off'], ['on'], ['on'], ['status']))
        self.assertNotIn(TVDB_KEY, said)
        self.assertNotIn(TVDB_PIN, said)

    def test_status_says_on_or_off(self):
        self.assertIn('TVDB is on', tvdb(self.td, 'status')[1])
        tvdb(self.td, 'off')
        code, out, calls = tvdb(self.td, 'status')
        self.assertEqual(code, 0)
        self.assertIn('TVDB is off', out)
        self.assertIn('testbed.py tvdb on', out)
        self.assertEqual(calls, [])  # status stops nothing

    def test_a_second_on_says_there_is_nothing_to_put_back(self):
        tvdb(self.td, 'off')
        tvdb(self.td, 'on')
        code, out, calls = tvdb(self.td, 'on')
        self.assertEqual(code, 0)
        self.assertIn('nothing to put back', out)
        self.assertEqual(read(self.path), self.before)
        self.assertEqual(calls, [])

    def test_a_second_off_moves_nothing_and_keeps_the_moved_aside_key(self):
        tvdb(self.td, 'off')
        aside = read(os.path.join(self.td, testbed.TVDB_ASIDE))
        code, out, _ = tvdb(self.td, 'off')
        self.assertEqual(code, 0)
        self.assertIn('already off', out)
        self.assertEqual(read(os.path.join(self.td, testbed.TVDB_ASIDE)), aside)
        tvdb(self.td, 'on')
        self.assertEqual(read(self.path), self.before)

    def test_off_with_no_key_moves_nothing(self):
        td = make_copies(self)
        before = read(os.path.join(td, KF_CONFIG))
        code, out, calls = tvdb(td, 'off')
        self.assertEqual(code, 0)
        self.assertIn('no TVDB key', out)
        self.assertEqual(read(os.path.join(td, KF_CONFIG)), before)
        self.assertFalse(os.path.exists(os.path.join(td, testbed.TVDB_ASIDE)))
        self.assertEqual(calls, [])

    def test_when_the_copy_cannot_be_stopped_nothing_moves_and_the_sentence_names_the_fix(self):
        code, out, _ = tvdb(self.td, 'off', stop_code=1)
        self.assertEqual(code, 1)
        self.assertIn('testbed.py stop kaijuflow', out)
        self.assertEqual(read(self.path), self.before)
        self.assertFalse(os.path.exists(os.path.join(self.td, testbed.TVDB_ASIDE)))

    def test_the_moved_aside_key_is_still_a_secret_a_check_scrubs(self):
        tvdb(self.td, 'off')
        values = testbed.secret_values(self.td)
        self.assertIn(TVDB_KEY, values)
        self.assertIn(TVDB_PIN, values)
        self.assertNotIn('tvdbApiKey', values)  # names are not scrubbed as secrets


class PreflightWarningTest(unittest.TestCase):
    def setUp(self):
        self.td = with_tvdb(self)
        self.cfg = make_cfg(self.td)

    def test_the_preflight_warns_when_tvdb_is_off_and_names_the_fix_but_still_says_go(self):
        tvdb(self.td, 'off')
        code, out = run_command(self.cfg, FakeWorld(self.cfg, allowance=PLENTY))
        self.assertEqual(code, 0, out)
        self.assertIn('Setup is right', out)
        self.assertIn('TVDB is off', out)
        self.assertIn('python3 -I tools/brain/testbed.py tvdb on', out)
        self.assertNotIn(TVDB_KEY, out)

    def test_no_warning_when_tvdb_is_on(self):
        code, out = run_command(self.cfg, FakeWorld(self.cfg, allowance=PLENTY))
        self.assertEqual(code, 0, out)
        self.assertNotIn('TVDB', out)

    def test_the_preflight_hands_the_check_what_it_saw(self):
        tvdb(self.td, 'off')
        seen = {}
        self.assertEqual(brainrun.preflight(self.cfg, FakeWorld(self.cfg, allowance=PLENTY), seen), [])
        self.assertEqual(seen['tvdb'], 'off')


class DrillReportTest(unittest.TestCase):
    """A Drill-down played with TVDB off records it in its report and meta.json (through play_check, as a real one)."""

    def run_drill(self, tvdb_state):
        from test_drill import CheckWorld, WITCHER, casebook_copy, drill_cfg, earlier_check, run_drill
        from test_quickcheck import read as read_in

        class World(CheckWorld):
            def preflight(self, seen=None, stop_everyday=None):
                out = super().preflight(seen)
                if seen is not None and tvdb_state:
                    seen['tvdb'] = tvdb_state
                return out
        book = casebook_copy(self)
        root = earlier_check(self, book)
        code, out = run_drill(drill_cfg(self, root, book), World(drawn=[WITCHER]))
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        return code, out, read_in(folder, 'report.md'), json.loads(read_in(folder, 'meta.json'))

    def test_the_drill_report_records_that_tvdb_was_off(self):
        code, out, report, meta = self.run_drill('off')
        self.assertEqual(code, 0, out)
        self.assertIn('TVDB was off', report)
        self.assertIn('testbed.py tvdb on', report)
        self.assertIn('TVDB is off', out)  # said when the check starts, as the preflight says it
        self.assertEqual(meta['tvdb'], 'off')

    def test_a_drill_with_tvdb_on_says_nothing_of_it(self):
        code, out, report, meta = self.run_drill('on')
        self.assertEqual(code, 0, out)
        self.assertNotIn('TVDB', report)
        self.assertEqual(meta['tvdb'], 'on')


if __name__ == '__main__':
    unittest.main()

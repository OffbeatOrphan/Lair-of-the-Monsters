"""Tests of what only a real Head start recording uses (#1035): its look at the running programs, its count of the everyday app's
requests, and `headstart.py record` itself. Nothing is recorded, and neither Docker nor the machine's own programs are read.

    python3 -I -m unittest discover -s tools/brain -p 'test_headstart_realio.py'
"""
import contextlib
import datetime
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import checkwatch  # noqa: E402
import everydayuse  # noqa: E402
import headstart  # noqa: E402
import headstart_record as hr  # noqa: E402
from test_everydayuse import START, EverydayDocker, download, search  # noqa: E402


class TheWayOut(unittest.TestCase):
    def test_a_check_or_a_drill_down_that_runs_is_seen(self):
        for running, commands in ((True, ['bash', 'python3 -I tools/brain/brainrun.py check --quick']),
                                  (True, ['/usr/bin/python3 -I /home/x/tools/brain/brainrun.py drill tt1']),
                                  (False, ['python3 -I tools/brain/brainrun.py preflight', 'vim tools/brain/brainrun.py']),
                                  (False, ['python3 -I tools/brain/headstart.py record x']),
                                  (False, [])):
            with self.subTest(commands), mock.patch.object(checkwatch, 'processes', lambda c=commands: [(str(n), line) for n, line in enumerate(c)]):
                self.assertIs(hr.RealIO().check_running(), running)

    def test_the_everyday_apps_requests_are_read_from_its_log(self):
        since, log = datetime.datetime(2026, 12, 2, tzinfo=datetime.timezone.utc), START + search('2026-12-02T10:00:00') + download('2026-12-02T10:00:02')
        at = [since.replace(hour=10), since.replace(hour=10, second=2)]
        with mock.patch.object(everydayuse, 'docker', EverydayDocker(log=log)):
            self.assertEqual(hr.RealIO().everyday(since, dict.fromkeys(hr.INDEXERS)),
                             ([('ninjacentral', 'search', at[0]), ('ninjacentral', 'download', at[1])], None))
        with mock.patch.object(everydayuse, 'docker', EverydayDocker(gone=True)):
            self.assertEqual(hr.RealIO().everyday(since, dict.fromkeys(hr.INDEXERS)), (None, "Docker can't be read"))


class TheRecordCommand(unittest.TestCase):
    def record(self, ends):
        """`headstart.py record`, its recorder ending so: (exit code, what it printed, the configurations the recorder was given)."""
        given, out = [], io.StringIO()

        def recorder(cfg, io=None):
            given.append((cfg, io))
            if isinstance(ends, Exception):
                raise ends
            return ends
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(hr, 'record', recorder), contextlib.redirect_stdout(out):
            code = headstart.main(['record', 'head-start-1', '--test-dir', tmp, '--runs-root', os.path.join(tmp, 'runs')])
            self.assertEqual(given, [({'test_dir': tmp, 'runs_root': os.path.join(tmp, 'runs'), 'name': 'head-start-1'}, None)])  # None: the real way out
        return code, out.getvalue()

    def test_its_exit_says_whether_the_recording_is_done(self):
        self.assertEqual(self.record('done'), (0, ''))
        self.assertEqual(self.record('stopped'), (130, ''))  # as a shell has it after Ctrl-C
        self.assertEqual(self.record(hr.Refused('A real-use check is running.')), (1, 'A real-use check is running.\n'))


if __name__ == '__main__':
    unittest.main()

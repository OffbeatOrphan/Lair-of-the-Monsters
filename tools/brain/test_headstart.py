"""The Head start's recorded test as one command (headstart.py, #1035): the dry run's whole path, the forecast, the refusals.

    python3 -I -m unittest discover -s tools/brain -p 'test_headstart.py'
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import headstart  # noqa: E402
import headstart_record  # noqa: E402


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = headstart.main(list(argv))
    return code, out.getvalue()


class TheCommand(unittest.TestCase):
    def test_the_dry_run_records_pauses_swaps_replays_and_judges(self):
        with tempfile.TemporaryDirectory() as tmp:
            said = []
            text = headstart.dry_run(tmp, say=said.append, each=1)
            log = '\n'.join(said)
            self.assertIn('NinjaCentral says its limit is reached', log)
            self.assertIn('NZBGeek answered a search with HTTP 500', log)
            self.assertIn('Swapped for another', log)
            folder = os.path.join(tmp, 'runs', 'recording')
            with open(os.path.join(folder, 'recording.jsonl')) as f:
                lines = [json.loads(line) for line in f]
            self.assertEqual(sorted(x['kind'] for x in lines), sorted(headstart_record.KINDS))
            with open(os.path.join(folder, 'report.md')) as f:
                self.assertEqual(f.read(), text)
            for words in ('Saved seat, track record and clues', 'Swapped for another of their kind: 1', 'The replay is an estimate'):
                self.assertIn(words, text)
            self.assertNotIn('http', text)
            # the same recording gives the same report: the halves are not drawn again
            self.assertEqual(run('report', 'recording', '--runs-root', os.path.join(tmp, 'runs'))[1].strip(), text.strip())

    def test_the_forecast_reads_the_limits_and_asks_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run('forecast', '--test-dir', tmp)[0], 1)  # no key file: one sentence
            limits = {s: {'url': 'https://x.invalid', 'apikey': 'SECRET', 'search_per_day': 1000, 'download_per_day': 100} for s in headstart_record.INDEXERS}
            with open(os.path.join(tmp, 'indexers.json'), 'w') as f:
                json.dump({'indexers': limits}, f)
            code, out = run('forecast', '--test-dir', tmp)
            self.assertEqual(code, 0)
            self.assertIn('100 titles', out)
            self.assertIn('About 3.0 days of allowance', out)  # 300 downloads at 100 a day
            self.assertNotIn('SECRET', out)

    def test_what_it_refuses(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn('There is no recording', run('report', 'none', '--runs-root', tmp)[1])
            with open(os.path.join(tmp, 'mine'), 'w'):
                pass
            self.assertIn('is not empty', run('dry-run', '--folder', tmp)[1])


if __name__ == '__main__':
    unittest.main()

"""The grilling-files check (#480): no tracked `grill-*.md` anywhere in the repo; grillings live in `~/kaijuflow-notes/`.
    python3 -I -m unittest discover -s tools/brain -p 'test_grill_check.py'
"""
import os
import subprocess
import unittest

import grillcheck

REPO = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))


class GrillCheckTest(unittest.TestCase):
    def test_each_tracked_grilling_file_is_named(self):
        found = grillcheck.problems(['README.md', 'grill-x.md', 'docs/grill-y.md', 'docs/grilling.md', 'grill-z.txt'])
        self.assertEqual(found, ['grill-x.md: a grilling file is tracked; grillings go in ~/kaijuflow-notes/',
                                 'docs/grill-y.md: a grilling file is tracked; grillings go in ~/kaijuflow-notes/'])

    def test_the_repos_tracked_files_hold_none(self):
        tracked = subprocess.run(['git', 'ls-files'], cwd=REPO, capture_output=True, text=True, check=True, timeout=30)
        found = grillcheck.problems(tracked.stdout.splitlines())
        self.assertEqual(found, [], 'the grilling-files check found:\n' + '\n'.join(found))


if __name__ == '__main__':
    unittest.main()

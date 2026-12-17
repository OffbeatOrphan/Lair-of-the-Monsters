"""Small tests on GitHub (scripts/small-test.mjs, .github/workflows/ci.yml, #945):
the four brain lanes together run every tools/brain/test_*.py file exactly once, slow files are spread across lanes,
and a new test file joins a lane by itself."""
import json
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
SCRIPT = os.path.join(REPO, 'scripts', 'small-test.mjs')
WORKFLOW = os.path.join(REPO, '.github', 'workflows', 'ci.yml')


def run(*args):
    r = subprocess.run(['node', SCRIPT, *args], cwd=REPO, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


class BrainLanesTest(unittest.TestCase):
    def test_the_workflows_lanes_together_run_every_brain_test_file_once(self):
        with open(WORKFLOW) as f:
            ci = f.read()
        lanes = json.loads(re.search(r'lane: (\[.*\])', ci)[1])
        of = int(re.search(r'small-test\.mjs lane \$\{\{ matrix\.lane \}\} (\d+)', ci)[1])
        self.assertIn(f"name: 'Small tests: brain (${{{{ matrix.lane }}}} of {of})'", ci)
        self.assertEqual(lanes, list(range(1, of + 1)))

        per_lane = []
        for n in lanes:
            code, out, err = run('lane', str(n), str(of))
            self.assertEqual(code, 0, err)
            files = out.split()
            self.assertTrue(files, f'lane {n} is empty')
            per_lane.append(files)

        all_ran = [f for files in per_lane for f in files]
        actual = sorted(f for f in os.listdir(HERE) if re.fullmatch(r'test_.*\.py', f))
        self.assertEqual(len(all_ran), len(set(all_ran)), 'a test file ran in more than one lane')
        self.assertEqual(sorted(all_ran), actual)

        # The slowest committed files sit in different lanes so they run side by side.
        lane_of = {f: i for i, files in enumerate(per_lane) for f in files}
        slow = [f for f in ('test_powertest.py', 'test_versiontest.py', 'test_cleancopy.py') if f in lane_of]
        self.assertEqual(len({lane_of[f] for f in slow}), len(slow))

    def test_a_lane_that_does_not_exist_is_refused(self):
        for args in (('5', '4'), ('0', '4'), ('x', '4'), ('1',), ()):
            with self.subTest(args):
                code, _, _ = run('lane', *args)
                self.assertNotEqual(code, 0)

    def test_check_sh_runs_named_files_and_refuses_unknown_flags(self):
        r = subprocess.run(['bash', os.path.join(HERE, 'check.sh'), '--files', 'test_retired.py'],
                           cwd=REPO, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('Ran 4 tests', r.stderr)
        bad = subprocess.run(['bash', os.path.join(HERE, 'check.sh'), '--bogus'],
                             cwd=REPO, capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)


if __name__ == '__main__':
    unittest.main()

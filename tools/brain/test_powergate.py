"""Tests for how the tools ask Power Test (powergate.py, #885), with a stand-in powertest.py; what is refused when is the Tester's
test_powertest.py.
    python3 -I -m unittest discover -s tools/brain -p 'test_powergate.py'
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mainguard  # noqa: E402
import powergate  # noqa: E402

SHA = 'a' * 40


class PowerGateTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix='powergate-')
        self.addCleanup(folder.cleanup)
        self.home = folder.name
        for name, value in ('PROGRAM', f'{self.home}/powertest.py'), ('SECONDS', 2):
            patch = unittest.mock.patch.object(powergate, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def program(self, text):
        with open(powergate.PROGRAM, 'w') as f:
            f.write('import json, os, sys, time\n' + text)

    def says(self, **answer):
        self.program(f"print(json.dumps({({'code': 0, 'words': '', 'mark': '', **answer})!r}))")

    def test_an_answer_is_passed_on_in_one_line(self):
        self.says()
        self.assertEqual(powergate.pull_request(12, SHA), (0, '', ''))
        self.says(mark='without Power Test')
        self.assertEqual(powergate.pull_request(12), (0, '', 'without Power Test'))
        self.says(words='3 steps are not\non the page yet')
        self.assertEqual(powergate.pull_request(12), (0, '3 steps are not on the page yet', ''))
        self.says(code=1, words='no list\nfor #900')
        self.assertEqual(powergate.pull_request(12), (1, 'Power Test: no list for #900', ''))

    def test_what_is_asked(self):
        self.program(f"open({self.home + '/asked'!r}, 'w').write(json.dumps([sys.argv[1:], os.environ.get('GH_REPO')]))\nprint('{{\"code\": 0, \"words\": \"\", \"mark\": \"\"}}')")
        subprocess.run(['git', 'init', '-q', '-b', 'fix/lamp', self.home], check=True)
        with unittest.mock.patch.dict(os.environ, GH_REPO='owner/other'):
            self.assertEqual(powergate.start('build', 900, self.home).code, 0)
        with open(f'{self.home}/asked') as f:
            (stage, asked), repo = json.load(f)
        self.assertEqual((stage, json.loads(asked), repo), ('gate', {'stage': 'start', 'job': 'build', 'ticket': 900, 'branch': 'fix/lamp', 'repairs': ''}, None))

    def test_anything_but_a_whole_answer_is_cannot_tell(self):
        good = "print('{\"code\": 0, \"words\": \"\", \"mark\": \"\"}')"
        for what, text in (('it does not load', 'def ('), ('it ends quietly', 'sys.exit(0)'), ('a failing exit', good + '\nsys.exit(3)'), ('no JSON', "print('fine')"),
                           ('false for 0', "print('{\"code\": false, \"words\": \"\", \"mark\": \"\"}')"), ('no such code', "print('{\"code\": 5, \"words\": \"\", \"mark\": \"\"}')"),
                           ('a part left out', "print('{\"code\": 0}')"), ('a list', "print('[0]')"), ('it says so', "print('{\"code\": 2, \"words\": \"GitHub is down\", \"mark\": \"\"}')")):
            with self.subTest(what):
                self.program(text)
                got = powergate.pull_request(12, SHA)
                self.assertEqual(got.code, 2)
                self.assertRegex(got.words, r"^Power Test: can't tell.*/powertest off$")

    def test_one_that_never_answers_is_ended_with_what_it_started(self):
        self.program(f"import subprocess\nchild = subprocess.Popen(['sleep', '60'])\nopen({self.home + '/child'!r}, 'w').write(str(child.pid))\ntime.sleep(60)")
        began = time.monotonic()
        self.assertEqual(powergate.pull_request(12, SHA).code, 2)
        self.assertLess(time.monotonic() - began, 10)
        with open(f'{self.home}/child') as f:
            child = f.read()
        for _ in range(50):
            try:
                with open(f'/proc/{child}/stat') as f:
                    if f.read().rpartition(')')[2].split()[0] == 'Z':
                        break
            except (FileNotFoundError, ProcessLookupError):  # it ended before it was opened, or before it was read
                break
            time.sleep(0.1)
        else:
            self.fail('what it started still runs')

    def test_a_start_that_is_not_asked(self):
        self.program('sys.exit(1)')
        self.assertEqual(powergate.start('review', None, self.home).code, 0)
        self.assertRegex(powergate.start('fix', None, self.home, 'review.md').words, '--ticket')
        self.assertEqual(powergate.start('build', 900, self.home).code, 2)  # no branch there


class WhichMergeTest(unittest.TestCase):
    """How the guard reads a merge."""

    def way(self, *words):
        return mainguard.Main().gh(list(words), '/', 'owner/den')

    def test_the_pull_request_and_the_commit(self):
        for words, pr, sha, later in (
                (['pr', 'merge', '12', '--merge', '--match-head-commit', SHA], '12', SHA, False), (['pr', 'merge', f'--match-head-commit={SHA}', '#12'], '12', SHA, False),
                (['pr', 'merge', '--body', '--auto', '12'], '12', None, False), (['pr', 'merge', '12', '--match-head-commit', SHA[:7]], '12', None, False),
                (['pr', 'merge', '12', '--auto=false'], '12', None, False), (['pr', 'merge', '12', '--auto=true'], '12', None, True), (['pr', 'merge', '--auto'], None, None, True),
                (['pr', 'merge', 'fix-12'], 'fix-12', None, False), (['api', '-XPUT', 'repos/owner/den/pulls/12/merge', '-f', f'sha={SHA}'], '12', SHA, False)):
            with self.subTest(words):
                self.assertEqual(self.way(*words), ('owner/den', True, pr, sha, later, '--body' in words))
        self.assertIsNone(self.way('pr', 'merge', '12', '--disable-auto'))
        self.assertFalse(self.way('api', '-XPATCH', 'repos/owner/den/git/refs/heads/main', '-f', 'sha=abc').merge)


if __name__ == '__main__':
    unittest.main()

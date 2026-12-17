"""rules_only.py: a change to rule pages alone runs only the rules check (#936)."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rules_only  # noqa: E402


class OnlyRulePages(unittest.TestCase):
    def test_rule_pages_alone(self):
        for paths in (['tools/brain/docs/rules.md'], ['docs/agents/testing.md', 'CLAUDE.md', 'GLOSSARY.md', 'docs/adr/0019-a.md']):
            with self.subTest(paths):
                self.assertTrue(rules_only.only_rule_pages(paths))

    def test_anything_else_needs_the_tests(self):
        for paths in ([], [''], ['tools/brain/docs/rules.md', 'src/a.ts'], ['tools/brain/rulescheck.py'],
                      ['docs/agents/sub/page.md'], ['README.md'], ['.github/workflows/ci.yml'], ['docs/adr/0001.txt']):
            with self.subTest(paths):
                self.assertFalse(rules_only.only_rule_pages(paths))


class TheCommand(unittest.TestCase):
    """What the workflows run: `rules_only.py <base> <head>` in a checkout."""

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.git('init', '-q')
        self.base = self.commit('README.md')

    def git(self, *args):
        return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=self.dir, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, name):
        path = os.path.join(self.dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'a') as f:
            f.write('x\n')
        self.git('add', '-A')
        self.git('commit', '-q', '-m', name)
        return self.git('rev-parse', 'HEAD')

    def says(self, base, head):
        return subprocess.run([sys.executable, '-I', os.path.join(HERE, 'rules_only.py'), base, head], cwd=self.dir,
                              capture_output=True, text=True).stdout.strip()

    def test_yes_for_rule_pages_no_otherwise(self):
        rules = self.commit('tools/brain/docs/rules.md')
        self.assertEqual(self.says(self.base, rules), 'yes')
        code = self.commit('src/a.ts')
        self.assertEqual(self.says(self.base, code), 'no')
        self.assertEqual(self.says(rules, code), 'no')

    def test_no_when_git_cannot_say(self):
        self.assertEqual(self.says('0' * 40, 'HEAD'), 'no')
        self.assertEqual(self.says(self.base, self.base), 'no')  # nothing changed: run everything


class TheShortPathsTests(unittest.TestCase):
    """The tests that read the rule pages (#948): the rules check, the briefs' and the live docs'. Their one list is
    rules_only.TESTS; `rules_only.py test` runs it, on GitHub and through `npm run check:rules` in kf-merge."""

    def test_the_list_is_the_tests_that_read_rule_pages(self):
        self.assertEqual(rules_only.TESTS, ('test_rules_check.py', 'test_briefs.py', 'test_live_docs.py'))
        for name in rules_only.TESTS:
            self.assertTrue(os.path.isfile(os.path.join(HERE, name)), name)

    def test_github_and_kf_merge_run_the_list(self):
        repo = os.path.dirname(os.path.dirname(HERE))
        with open(os.path.join(repo, 'package.json')) as f:
            self.assertEqual(json.load(f)['scripts']['check:rules'], 'python3 -I tools/brain/rules_only.py test')
        with open(os.path.join(repo, '.github/workflows/ci.yml')) as f:
            ci = f.read()
        self.assertIn("        if: matrix.lane == 1 && steps.scope.outputs.rules_only == 'yes'\n        run: python3 -I tools/brain/rules_only.py test\n", ci)

    def run_in(self, files):
        folder = tempfile.mkdtemp()
        for name, body in files.items():
            with open(os.path.join(folder, name), 'w') as f:
                f.write(f'import unittest\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        {body}\n')
        out = io.StringIO()
        return rules_only.run(tuple(files), folder, out), out.getvalue()

    def test_it_runs_each_listed_file_and_fails_if_one_does(self):
        code, out = self.run_in({'test_rules_only_a.py': 'pass', 'test_rules_only_b.py': 'pass'})
        self.assertEqual((code, 'Ran 2 tests' in out), (0, True), out)
        code, out = self.run_in({'test_rules_only_c.py': 'pass', 'test_rules_only_d.py': 'self.fail("d")'})
        self.assertEqual((code, 'Ran 2 tests' in out), (1, True), out)

    def test_a_listed_file_that_is_missing_fails(self):
        folder = tempfile.mkdtemp()
        self.assertEqual(rules_only.run(('test_rules_only_gone.py',), folder, io.StringIO()), 1)


if __name__ == '__main__':
    unittest.main()

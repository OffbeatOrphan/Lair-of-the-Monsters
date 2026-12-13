"""rules_only.py: a change to rule pages alone runs only the rules check (#936)."""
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


if __name__ == '__main__':
    unittest.main()

"""The lasting briefs (#618): every builder's brief starts from docs/agents/builder-brief.md and every reviewer's from
docs/agents/review-brief.md, so a wrong line is fixed once (eight review briefs named a test tool this repo does not use,
each copied from the last).

    python3 -I -m unittest discover -s tools/brain -p 'test_briefs.py'
"""
import json
import os
import re
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BRIEFS = ('docs/agents/builder-brief.md', 'docs/agents/review-brief.md')


def read(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


class BriefsTest(unittest.TestCase):
    def test_every_session_is_sent_to_both(self):
        for rel in BRIEFS:
            self.assertIn(rel, read('CLAUDE.md'))

    def test_they_name_only_npm_scripts_this_repo_has(self):
        scripts = json.loads(read('package.json'))['scripts']
        for rel in BRIEFS:
            text = read(rel)
            with self.subTest(rel):
                named = re.findall(r'npm run ([\w:-]+)', text)
                self.assertIn('check', named)
                self.assertEqual([n for n in named if n not in scripts], [])
                self.assertEqual(re.findall(r'vitest|jest|pytest', text), [])

    def test_the_files_they_point_to_exist(self):
        for rel in BRIEFS:
            for path in re.findall(r'`((?:docs|tools|tests|scripts)/[\w./-]+\.\w+|[A-Z]+\.md)`', read(rel)):
                with self.subTest(rel, path=path):
                    self.assertTrue(os.path.exists(os.path.join(REPO, path)))


if __name__ == '__main__':
    unittest.main()

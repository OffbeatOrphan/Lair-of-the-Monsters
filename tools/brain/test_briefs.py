"""The lasting briefs (#618): every builder's brief starts from docs/agents/builder-brief.md and every reviewer's from
docs/agents/review-brief.md, so a wrong line is fixed once (eight review briefs named a test tool this repo does not use,
each copied from the last). Each is the one page its agent reads; rules.md, the GLOSSARY and testing.md are looked up (#670).

    python3 -I -m unittest discover -s tools/brain -p 'test_briefs.py'
"""
import json
import os
import re
import subprocess
import unittest

import apprepo
import rulescheck

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BRIEFS = ('docs/agents/builder-brief.md', 'docs/agents/review-brief.md')


def read(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


class BriefsTest(unittest.TestCase):
    def test_every_session_is_sent_to_both(self):
        for rel in BRIEFS:
            self.assertIn(rel, read('CLAUDE.md'))

    def test_they_name_only_npm_scripts_the_app_has(self):
        scripts = json.loads(read(os.path.join(apprepo.APP, 'package.json')))['scripts']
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

    def test_each_stays_one_page(self):
        for rel in BRIEFS:
            with self.subTest(rel):
                self.assertLess(len(read(rel)), 8000, 'say it shorter, or point to where it is looked up')

    def test_a_rule_on_building_or_reviewing_is_on_the_page_of_its_job(self):
        """Nobody reads rules.md through any more, so a rule no page names would reach no one."""
        part = read('tools/brain/docs/rules.md').split('\n## Building and reviewing\n')[1].split('\n## ')[0]
        pages = ''.join(read(rel) for rel in BRIEFS)
        self.assertEqual([name for name, _ in rulescheck.rules(part) if f'rules.md#{rulescheck.anchor(name)})' not in pages], [],
                         'link each from docs/agents/builder-brief.md or review-brief.md, whichever job it is for')

    def test_the_lookup_they_give_prints_one_rule(self):
        for rel in BRIEFS:
            with self.subTest(rel):
                command = re.search(r'`(sed -n ./\^### <name>/[^`]+)`', read(rel)).group(1)
                out = subprocess.run(['bash', '-c', command.replace('<name>', "KaijuFlow is tested in a check's order")], cwd=REPO,
                                     capture_output=True, text=True).stdout
                self.assertIn('the reset restarts KaijuFlow with its config kept', out)
                self.assertNotIn('in its report under', out)  # the next rule's


class TicketListTest(unittest.TestCase):
    def test_listing_tickets_fetches_numbers_and_titles(self):
        line = re.search(r'^- \*\*List issues\*\*.*$', read('docs/agents/issue-tracker.md'), re.M).group(0)
        self.assertEqual(re.findall(r'--json ([\w,]+)', line), ['number,title'])


if __name__ == '__main__':
    unittest.main()

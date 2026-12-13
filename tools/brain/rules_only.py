"""Whether a change touches only rule pages, which no test reads but the few listed here (#790, #936, #948).

    python3 -I tools/brain/rules_only.py <base> <head>     prints "yes" or "no"
    python3 -I tools/brain/rules_only.py test              runs those few tests (`npm run check:rules`)

Such a pull request runs only those tests: the rules check, the briefs' and the live docs'. GitHub's Small tests run them
alone, and its A4 test and Big app test pass without running (.github/workflows); kf-merge's short path runs them alone
too (kf_merge.py, through `npm run check:rules`). A push to main still runs everything, so whatever the short path misses
is caught right after the merge. The list of pages and the list of tests have their one home here. Known limit (#790's
review): nothing stops a later test from reading one of these pages; then add it to TESTS, or take the page off the list.
"""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

RULE_PAGES = re.compile(r'(CLAUDE|GLOSSARY)\.md|(docs/agents|docs/adr|tools/brain/docs)/[^/]+\.md')
TESTS = ('test_rules_check.py', 'test_briefs.py', 'test_live_docs.py')  # every test that reads those pages (#948)


def only_rule_pages(paths):
    """True when there is at least one path and every one is a rule page."""
    paths = [p for p in paths if p]
    return bool(paths) and all(RULE_PAGES.fullmatch(p) for p in paths)


def changed(base, head, cwd=None):
    """The paths changed from `base` to `head`, or None when git can't say."""
    diff = subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', base, head, '--'], capture_output=True, cwd=cwd)
    return None if diff.returncode else diff.stdout.decode(errors='replace').split('\0')


def run(names=TESTS, folder=HERE, stream=sys.stderr):
    """Runs the test files `names` in `folder` as one run: 0 when all pass, 1 when one fails or a file has no tests."""
    loader, suite, empty = unittest.TestLoader(), unittest.TestSuite(), []
    for name in names:
        found = loader.discover(folder, pattern=name, top_level_dir=folder)
        if not found.countTestCases():
            empty.append(name)
        suite.addTests(found)
    passed = unittest.TextTestRunner(stream=stream).run(suite).wasSuccessful()
    for name in empty:
        print(f'{name}: no tests found in {folder}', file=stream)
    return 0 if passed and not empty else 1


def main(argv):
    if argv == ['test']:
        return run()
    if len(argv) != 2:
        print('Usage: rules_only.py <base> <head> | rules_only.py test', file=sys.stderr)
        return 2
    paths = changed(*argv)
    print('yes' if paths is not None and only_rule_pages(paths) else 'no')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

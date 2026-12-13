"""Whether a change touches only rule pages, which no test reads but the rules check (#790, #936).

    python3 -I tools/brain/rules_only.py <base> <head>     prints "yes" or "no"

Such a pull request runs only the rules check (`npm run check:rules`): GitHub's Small tests run it alone, and its A4 test
and Big app test pass without running (.github/workflows); kf-merge's short path runs it alone too (kf_merge.py). A push
to main still runs everything, so whatever the short path misses is caught right after the merge. The list of pages has
its one home here. Known limit (#790's review): nothing stops a later test from reading one of these pages; then take
the page off the list.
"""
import re
import subprocess
import sys

ONLY_THE_RULES_CHECK_READS = re.compile(r'(CLAUDE|GLOSSARY)\.md|(docs/agents|docs/adr|tools/brain/docs)/[^/]+\.md')


def only_rule_pages(paths):
    """True when there is at least one path and every one is a rule page."""
    paths = [p for p in paths if p]
    return bool(paths) and all(ONLY_THE_RULES_CHECK_READS.fullmatch(p) for p in paths)


def changed(base, head, cwd=None):
    """The paths changed from `base` to `head`, or None when git can't say."""
    diff = subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', base, head, '--'], capture_output=True, cwd=cwd)
    return None if diff.returncode else diff.stdout.decode(errors='replace').split('\0')


def main(argv):
    if len(argv) != 2:
        print('Usage: rules_only.py <base> <head>', file=sys.stderr)
        return 2
    paths = changed(*argv)
    print('yes' if paths is not None and only_rule_pages(paths) else 'no')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

"""One big run split across both computers (#795): a whole `npm run test:integration` shares its suites between the test
machine and this computer, so that both halves end near the same time.

    kf_split.py share     from the folder to test: two lines, the test machine's suites, then this computer's

A suite is a tests/integration/<name>.mjs of the commit. Fewer than two suites: nothing (nothing to share).
"""
import subprocess
import sys


def suites(folder='.'):
    """The commit's integration suites, by name."""
    done = subprocess.run(['git', '--no-optional-locks', 'ls-tree', '--name-only', 'HEAD', 'tests/integration/'], cwd=folder,
                          capture_output=True, text=True, errors='replace')
    names = [line.rsplit('/', 1)[-1] for line in done.stdout.splitlines()] if done.returncode == 0 else []
    return sorted(name[:-len('.mjs')] for name in names if name.endswith('.mjs'))


def share(names, times):
    """(the test machine's suites, this computer's): the longest first, each to the half with less so far; a suite never
    timed counts as the average of those timed."""
    known = [times[n] for n in names if n in times]
    average = sum(known) / len(known) if known else 1
    halves = ([], [])
    totals = [0.0, 0.0]
    for name in sorted(names, key=lambda n: (-times.get(n, average), n)):
        at = 0 if totals[0] <= totals[1] else 1
        halves[at].append(name)
        totals[at] += times.get(name, average)
    return sorted(halves[0]), sorted(halves[1])


def main(argv):
    if argv == ['share']:
        names = suites()
        if len(names) >= 2:
            for half in share(names, {}):
                print(' '.join(half))
        return 0
    print(__doc__.split('\n\n')[1], file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

"""One big run split across both computers (#795): a whole `npm run test:integration` shares its suites between the test
machine and this computer, so that both halves end near the same time.

    kf_split.py share     from the folder to test: two lines, the test machine's suites, then this computer's

Each line is `<seconds>\t<suites>`: the half's past seconds, then its suites. A suite is a tests/integration/<name>.mjs
of the commit; fewer than two: nothing (nothing to share).

A suite's past seconds, the median of its newest few: the integration runner's own (its `INTEGRATION SCENARIO <name>
exit=0 took=<s>s` line) in the output of kept test:integration results, else from suite-runs.log, a passed run of that
suite alone less the build and setup every run has (BUILD_S). A suite never timed counts as the average of those timed.
"""
import glob
import gzip
import os
import re
import statistics
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import kf_results  # noqa: E402

BUILD_S = 20      # what a run of one suite takes besides the suite (npm run build, build:ui, the namespace's setup)
NEWEST = 5        # a suite's times counted, the newest
KEPT_RUNS = 40    # the newest kept test:integration results read
SCENARIO = re.compile(r'INTEGRATION SCENARIO (\S+) exit=0 took=(\d+)s')
ONE_SUITE = re.compile(r'npm run test:integration -- ([a-z0-9][a-z0-9_.-]*)')


def suites(folder='.'):
    """The commit's integration suites, by name."""
    done = subprocess.run(['git', '--no-optional-locks', 'ls-tree', '--name-only', 'HEAD', 'tests/integration/'], cwd=folder,
                          capture_output=True, text=True, errors='replace')
    names = [line.rsplit('/', 1)[-1] for line in done.stdout.splitlines()] if done.returncode == 0 else []
    return sorted(name[:-len('.mjs')] for name in names if name.endswith('.mjs'))


def kept_times():
    """{suite: [seconds, newest first]} from the output of the newest kept test:integration results."""
    rows = []
    for tsv in glob.glob(os.path.join(kf_results.RESULTS, '*', '*.tsv')):
        try:
            with open(tsv) as f:
                rows += [dict(zip(kf_results.FIELDS, line.rstrip('\n').split('\t'))) for line in f if line.strip()]
        except OSError:
            continue
    # A split's whole (where split, or split-there: both halves on the test machine) holds its halves' output, kept as
    # their own results too.
    rows = [r for r in rows if r.get('command', '').startswith('npm run test:integration')
            and r.get('where') not in ('split', 'split-there')]
    times = {}
    for row in sorted(rows, key=lambda r: r['start'], reverse=True)[:KEPT_RUNS]:
        try:
            with gzip.open(row['output'], 'rt', errors='replace') as f:
                said = f.read()
        except (OSError, EOFError, KeyError):
            continue
        for name, took in SCENARIO.findall(said):
            times.setdefault(name, []).append(int(took))
    return times


def logged_times():
    """{suite: [seconds, newest first]} from suite-runs.log's passed runs of one suite alone."""
    times = {}
    try:
        with open(kf_results.RUNS, errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        return times
    for line in reversed(lines):
        p = line.split('\t')
        if len(p) < 10 or p[4] != '0' or p[1] in ('read', 'split'):
            continue
        one = ONE_SUITE.fullmatch(p[9])
        if one and p[3].isdigit():
            times.setdefault(one[1], []).append(max(1, int(p[3]) - BUILD_S))
    return times


def past_times():
    """{suite: its past seconds}: the runner's own where kept, else the log's."""
    kept, logged = kept_times(), logged_times()
    return {name: statistics.median(seen[:NEWEST]) for name, seen in {**logged, **kept}.items()}


def share(names, times):
    """((seconds, suites) of the test machine, (seconds, suites) of this computer): the longest first, each to the half
    with less so far; a suite never timed counts as the average of those timed."""
    known = [times[n] for n in names if n in times]
    average = sum(known) / len(known) if known else 1
    halves = ([], [])
    totals = [0.0, 0.0]
    for name in sorted(names, key=lambda n: (-times.get(n, average), n)):
        at = 0 if totals[0] <= totals[1] else 1
        halves[at].append(name)
        totals[at] += times.get(name, average)
    return (totals[0], sorted(halves[0])), (totals[1], sorted(halves[1]))


def main(argv):
    if argv == ['share']:
        names = suites()
        if len(names) >= 2:
            for seconds, half in share(names, past_times()):
                print(f"{seconds:.0f}\t{' '.join(half)}")
        return 0
    print(__doc__.split('\n\n')[1], file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

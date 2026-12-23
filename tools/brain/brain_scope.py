"""Which brain test files a change needs (#953), using the Python import graph and the measured read-map.

    python3 -I tools/brain/brain_scope.py needed <base> <head>           prints "yes" or "no"
    python3 -I tools/brain/brain_scope.py lint <base> <head>             prints "yes" or "no"
    python3 -I tools/brain/brain_scope.py lane <n> <of> [<base> <head>]  prints the test_*.py files for lane n of <of>

As long as tools/brain/test-reads.json has not been measured and committed, every brain test runs.
In doubt (git fails, nothing changed, a file nobody placed, or CI/package files changed), every brain test runs.
"""
import ast
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
READS_FILE = os.path.join(HERE, 'test-reads.json')

# Seconds a slow brain test file takes; any other counts as OTHER. Only the balance hangs on these. GitHub's log gives no time per
# file, so these were measured on the Dell on 2026-12-22, five files at a time: how they compare is what counts.
SECONDS = {
    'test_versionthere.py': 119,
    'test_release_sign.py': 109,
    'test_cleancopy.py': 108,
    'test_signversion.py': 104,
    'test_versiontest.py': 100,
    'test_lookout.py': 70,
    'test_release.py': 61,
    'test_copyproof.py': 53,
    'test_freshfolder.py': 37,
    'test_appguard.py': 23,
}
OTHER = 1

# Every top-level place in this repo; a path outside these is "a file nobody placed" and runs everything.
KNOWN_DIRS = ('src/', 'ui/', 'distributor/', 'tests/', 'scripts/', 'release/', 'installer/', '.github/', 'docs/', 'tools/', '.claude/')
KNOWN_ROOT = frozenset({
    'Dockerfile', 'docker-compose.yml', 'package.json', 'package-lock.json',
    'tsconfig.json', 'tsconfig.test.json', '.dockerignore', '.gitignore', '.env.example', 'LICENSE',
})

# Core files whose changes always run every brain test.
ALWAYS_ALL = frozenset({
    '.github/workflows/ci.yml', 'scripts/small-test.mjs', 'tools/brain/check.sh',
    'tools/brain/brain_scope.py', 'tools/brain/test-reads.json', 'package.json', 'package-lock.json',
})


def known_path(path):
    """True when `path` sits in a known folder or is a known root file."""
    return (any(path.startswith(d) for d in KNOWN_DIRS)
            or path in KNOWN_ROOT
            or ('/' not in path and path.endswith('.md')))


def brain_test_files(folder=HERE):
    return sorted(f for f in os.listdir(folder) if re.fullmatch(r'test_.*\.py', f))


def pack_lanes(files, of):
    """Longest-first greedy bin packing over `of` lanes; returns list of `of` lists of filenames."""
    ordered = sorted(sorted(files), key=lambda f: SECONDS.get(f, OTHER), reverse=True)
    lanes = [{'total': 0, 'files': []} for _ in range(of)]
    for f in ordered:
        shortest = min(lanes, key=lambda lane: lane['total'])
        shortest['files'].append(f)
        shortest['total'] += SECONDS.get(f, OTHER)
    return [lane['files'] for lane in lanes]


def local_imports(folder=HERE):
    """{filename: set of local tools/brain/*.py filenames it directly imports}."""
    py_files = {f for f in os.listdir(folder) if f.endswith('.py')}
    mod_to_file = {f[:-3]: f for f in py_files}
    graph = {}
    for fname in sorted(py_files):
        deps = set()
        try:
            with open(os.path.join(folder, fname), encoding='utf-8') as fh:
                tree = ast.parse(fh.read(), filename=fname)
        except (OSError, SyntaxError):
            graph[fname] = deps
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split('.')[0]
                    if top in mod_to_file and mod_to_file[top] != fname:
                        deps.add(mod_to_file[top])
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split('.')[0]
                if top in mod_to_file and mod_to_file[top] != fname:
                    deps.add(mod_to_file[top])
        # A test_<name>.py may invoke <name>.py as a subprocess without importing it.
        if fname.startswith('test_') and fname[5:] in py_files:
            deps.add(fname[5:])
        graph[fname] = deps
    return graph


def transitive_imports(graph, start):
    """All local filenames reachable from `start` via imports."""
    seen, stack = set(), list(graph.get(start, ()))
    while stack:
        cur = stack.pop()
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(graph.get(cur, ()) - seen)
    return seen


def load_reads(path=READS_FILE):
    """Load the measured read-map JSON, or None if it has not been committed yet or is unreadable."""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        tests = data.get('tests')
        return tests if isinstance(tests, dict) else None
    except (OSError, ValueError, AttributeError):
        return None


def stale_reasons(reads_tests, test_files):
    """Return a list of reasons the read-map is stale or malformed; empty list means up to date."""
    reasons = []
    if not isinstance(reads_tests, dict):
        return ['test-reads.json is missing a "tests" object']
    actual, recorded = set(test_files), set(reads_tests)
    for missing in sorted(actual - recorded):
        reasons.append(f'{missing} is not in test-reads.json (re-run measure-brain-reads.yml)')
    for extra in sorted(recorded - actual):
        reasons.append(f'{extra} is in test-reads.json but no longer exists')
    for name in sorted(actual & recorded):
        entries = reads_tests[name]
        if not isinstance(entries, list) or not all(isinstance(p, str) for p in entries):
            reasons.append(f'{name}: reads must be a list of strings')
            continue
        for p in entries:
            if p == '*':
                continue
            if not p or p.startswith('/') or '..' in p.split('/') or '__pycache__' in p or p.startswith('node_modules/'):
                reasons.append(f'{name}: invalid read path {p!r}')
    return reasons


def git_changed(base, head, cwd=REPO):
    """Repo-relative changed paths from `base` to `head`, or None when git cannot tell."""
    if not base or not head:
        return None
    r = subprocess.run(['git', 'diff', '--name-only', '--no-renames', '-z', base, head, '--'],
                       cwd=cwd, capture_output=True)
    if r.returncode != 0:
        return None
    return [p for p in r.stdout.decode(errors='replace').split('\0') if p]


def path_matches_read(changed_path, read_entry):
    if read_entry == '*':
        return True
    if read_entry.endswith('/'):
        return changed_path.startswith(read_entry)
    return changed_path == read_entry


def select_tests(changed, folder=HERE, reads_path=READS_FILE):
    """Return the set of `test_*.py` filenames needed for `changed` (list of repo-relative paths, or None if in doubt)."""
    all_tests = brain_test_files(folder)
    if not changed:
        return set(all_tests)
    if any(not known_path(p) or p in ALWAYS_ALL for p in changed):
        return set(all_tests)
    reads = load_reads(reads_path)
    if reads is None:
        return set(all_tests)

    graph = local_imports(folder)
    changed_set = set(changed)
    needed = set()
    for tf in all_tests:
        # Unmeasured test file always runs so nothing is silently skipped.
        if tf not in reads:
            needed.add(tf)
            continue
        if f'tools/brain/{tf}' in changed_set:
            needed.add(tf)
            continue
        deps = transitive_imports(graph, tf)
        if any(f'tools/brain/{d}' in changed_set for d in deps):
            needed.add(tf)
            continue
        entries = reads.get(tf, ())
        if any(path_matches_read(p, r) for p in changed for r in entries):
            needed.add(tf)
    return needed


def lint_needed(changed):
    """True when py_compile + ruff on tools/brain should run."""
    if not changed:
        return True
    return any(
        not known_path(p)
        or p in ALWAYS_ALL
        or (p.startswith('tools/brain/') and p.endswith('.py'))
        for p in changed
    )


def main(argv):
    if not argv:
        print('Usage: brain_scope.py needed <base> <head> | lint <base> <head> | lane <n> <of> [<base> <head>]', file=sys.stderr)
        return 2
    cmd = argv[0]
    if cmd == 'needed' and len(argv) == 3:
        changed = git_changed(argv[1], argv[2])
        print('yes' if (select_tests(changed) or lint_needed(changed)) else 'no')
        return 0
    if cmd == 'lint' and len(argv) == 3:
        changed = git_changed(argv[1], argv[2])
        print('yes' if lint_needed(changed) else 'no')
        return 0
    if cmd == 'lane' and len(argv) in (3, 5):
        try:
            n, of = int(argv[1]), int(argv[2])
        except ValueError:
            return 2
        if not (1 <= n <= of):
            return 2
        all_tests = brain_test_files()
        lane_files = pack_lanes(all_tests, of)[n - 1]
        if len(argv) == 5:
            changed = git_changed(argv[3], argv[4])
            wanted = select_tests(changed)
            lane_files = [f for f in lane_files if f in wanted]
        print(' '.join(lane_files))
        return 0
    print('Usage: brain_scope.py needed <base> <head> | lint <base> <head> | lane <n> <of> [<base> <head>]', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

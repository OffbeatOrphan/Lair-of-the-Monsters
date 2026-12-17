"""Measure what repo files each tools/brain/test_*.py reads, using strace (#953).

    python3 -I tools/brain/measure_reads.py --output tools/brain/test-reads.json [--jobs 4]
    python3 -I tools/brain/measure_reads.py --only test_rules_check.py

Run on GitHub via .github/workflows/measure-brain-reads.yml and commit the resulting JSON.
"""
import argparse
import concurrent.futures
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

# Matches strace lines for openat / openat2 / newfstatat / statx with a quoted path argument.
STRACE_PATH = re.compile(
    r'^\d+\s+(?:openat2?|newfstatat|statx)\([^,]+,\s*"((?:[^"\\]|\\.)*)"'
)
STRACE_FAILED = re.compile(r'\)\s*=\s*-1\s+E(?:NOENT|NOTDIR|ACCES|LOOP)\b')


def unescape_strace(raw):
    """Unescape simple C-style escapes in a strace path string."""
    return raw.replace('\\"', '"').replace('\\\\', '\\')


def parse_strace_lines(lines, repo=REPO):
    """Extract sorted repo-relative file/dir paths (or ['*'] if repo .git/index is read) from strace output."""
    repo_real = os.path.realpath(repo)
    prefix = repo_real.rstrip('/') + '/'
    paths = set()
    whole_repo = False

    for line in lines:
        if STRACE_FAILED.search(line):
            continue
        m = STRACE_PATH.search(line)
        if not m:
            continue
        raw = unescape_strace(m.group(1))
        if not raw or raw == '.':
            continue
        full = raw if os.path.isabs(raw) else os.path.normpath(os.path.join(repo_real, raw))
        if full == repo_real:
            continue
        if not full.startswith(prefix):
            continue
        rel = full[len(prefix):]
        if rel in ('.git/index', '.git/HEAD') or rel.startswith('.git/refs/') or rel.startswith('.git/objects/'):
            whole_repo = True
            continue
        if rel.startswith(('.git/', 'node_modules/', 'ui/node_modules/', '__pycache__/')):
            continue
        if '/__pycache__/' in rel or rel.endswith('.pyc'):
            continue
        if os.path.isdir(full) and not rel.endswith('/'):
            rel = rel + '/'
        paths.add(rel)

    if whole_repo:
        paths.add('*')
    return sorted(paths)


def measure_one(test_file, repo=REPO):
    """Run one tools/brain/test_*.py under strace and return (test_file, sorted_reads, returncode)."""
    with tempfile.NamedTemporaryFile(prefix='kf-strace-', suffix='.log', delete=False) as tf:
        trace_path = tf.name
    try:
        cmd = [
            'strace', '-f', '-e', 'trace=openat,openat2,newfstatat,statx',
            '-o', trace_path,
            sys.executable, '-I', '-m', 'unittest', 'discover', '-s', 'tools/brain', '-p', test_file,
        ]
        r = subprocess.run(cmd, cwd=repo, capture_output=True, text=True)
        with open(trace_path, encoding='utf-8', errors='replace') as fh:
            reads = parse_strace_lines(fh, repo=repo)
        return test_file, reads, r.returncode
    finally:
        try:
            os.unlink(trace_path)
        except OSError:
            pass


def main(argv=None):
    ap = argparse.ArgumentParser(description='Measure repo reads of tools/brain/test_*.py under strace.')
    ap.add_argument('--output', '-o', help='Write JSON to this file (default: stdout)')
    ap.add_argument('--jobs', '-j', type=int, default=1, help='Parallel workers (default: 1)')
    ap.add_argument('--only', nargs='*', help='Measure only these test_*.py filenames')
    args = ap.parse_args(argv)

    files = sorted(args.only) if args.only else sorted(
        f for f in os.listdir(HERE) if re.fullmatch(r'test_.*\.py', f)
    )
    results = {}
    failed = []

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for test_file, reads, code in pool.map(measure_one, files):
            results[test_file] = reads
            status = 'OK' if code == 0 else f'FAIL({code})'
            print(f'{test_file}: {len(reads)} reads [{status}]', file=sys.stderr, flush=True)
            if code != 0:
                failed.append(test_file)

    payload = {'version': 1, 'tests': {k: results[k] for k in sorted(results)}}
    text = json.dumps(payload, indent=2) + '\n'
    if args.output:
        with open(args.output, 'w', encoding='utf-8') as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)

    if failed:
        print(f'Failed tests: {", ".join(failed)}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())

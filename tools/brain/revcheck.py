"""revcheck.py <before> <merge> <merge-sha:ticket>...: lines an earlier ticket's merge added that a new merge removes, or
removed that it brings back. Run after every merge into an integration branch (rules.md, "Merging into an integration
branch"): twice in #323's build a builder's squash, made from a tree older than the branch, undid a merged ticket
(#326 undid #332; #336 deleted all of #329).

    python3 -I tools/brain/revcheck.py HEAD^1 HEAD <sha:ticket of every earlier ticket merge>

Prints one line per (ticket, file) with two or more such lines and exits 1; exits 0 when there are none. Under it, each
line the merge brings back (one the ticket removed: the risky signal), as `    back: <line>`. Lines of three
characters or fewer (`}`, `);`) are skipped; a generic line that still shows up is a false alarm to read and judge.
Earlier merges: `git log --merges --format='%h %s' origin/main..HEAD`. `--help` prints this; any other flag is refused (exit 2).
"""
import collections
import subprocess
import sys

USAGE = 'usage: revcheck.py <before> <merge> <merge-sha:ticket>...'


def _diff(repo, a, b):
    out = subprocess.run(['git', '-C', repo, 'diff', '-U0', a, b], capture_output=True, text=True, check=True).stdout
    added, removed = collections.defaultdict(set), collections.defaultdict(set)
    name = None
    for line in out.splitlines():
        if line.startswith('+++ '):
            name = line[6:] if line != '+++ /dev/null' else name
        elif line.startswith('--- '):
            name = line[6:] if line != '--- /dev/null' else None
        elif name and len(line.strip()) > 3 and line[:1] in '+-':
            (added if line[0] == '+' else removed)[name].add(line[1:].strip())
    return added, removed


def undone(repo, before, merge, earlier):
    """One line per (ticket, file) where `merge` removes two or more of the ticket's added lines or brings back its removed ones,
    each followed by the lines it brings back."""
    new_added, new_removed = _diff(repo, before, merge)
    found = []
    for sha, ticket in earlier:
        added, removed = _diff(repo, sha + '^1', sha)
        for name in sorted(set(added) | set(removed)):
            gone = added[name] & new_removed.get(name, set())
            back = removed[name] & new_added.get(name, set())
            if len(gone) + len(back) >= 2:
                found.append(f'#{ticket} {name}: {len(gone)} of its added lines removed, {len(back)} of its removed lines back')
                found += [f'    back: {line}' for line in sorted(back)]
    return found


def main(argv):
    if any(a in ('--help', '-h') for a in argv):
        print(__doc__.strip())
        return 0
    flags = [a for a in argv if a.startswith('-')]
    if flags or len(argv) < 2:
        print(USAGE + (f' (unknown flag {flags[0]}; --help for more)' if flags else ' (--help for more)'), file=sys.stderr)
        return 2
    earlier = [tuple(arg.split(':', 1)) for arg in argv[2:]]
    found = undone('.', argv[0], argv[1], earlier)
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

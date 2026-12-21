"""Atomic, lock-safe, editor-free sync for ~/kaijuflow-notes (OffbeatOrphan/Lair-Notes).

Reuses backup.sh's proven flock + merge-tree + commit-tree + fast-forward + push pattern so concurrent agents never hit
`error: there was a problem with the editor 'false'` or accidentally stage another session's untracked files.

    python3 -I tools/brain/notes_push.py "<commit message>" <path> [<path> ...]
    python3 -I tools/brain/notes_push.py --notes DIR "<commit message>" <path> [...]

Paths are relative to the notes repo (or absolute paths inside it). Only those exact paths are staged and committed.
Exits 0 on push (or when nothing changed in those paths), 1 on conflict/error with a plain-English explanation.
"""
import argparse
import fcntl
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brain_state as kf_state  # noqa: E402

TIMEOUT = 120
LOCK = '.git/backup.lock'  # shared with backup.sh so checks and agents never race


class GitError(Exception):
    pass


def _git(notes, *args):
    env = {**os.environ, 'GIT_TERMINAL_PROMPT': '0', 'GIT_EDITOR': 'true', 'EDITOR': 'true'}
    try:
        done = subprocess.run(['git', '-C', notes, *args], capture_output=True, text=True,
                              errors='surrogateescape', timeout=TIMEOUT, stdin=subprocess.DEVNULL, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError(str(e)) from e
    if done.returncode:
        raise GitError((done.stderr.strip() or done.stdout.strip()) or f'git {args[0]} exited {done.returncode}')
    return done.stdout


def _rel_paths(notes, paths):
    root = os.path.realpath(notes)
    out = []
    for raw in paths:
        full = os.path.realpath(raw if os.path.isabs(raw) else os.path.join(root, raw))
        if full == root or not full.startswith(root + os.sep):
            raise GitError(f'{raw} is outside {notes}')
        out.append(os.path.relpath(full, root))
    return out


def sync(notes, message, paths, push_remote=True):
    """Stage & commit ONLY `paths` inside `notes`, merge origin/main without an editor via merge-tree, and push."""
    if not os.path.isdir(os.path.join(notes, '.git')):
        raise GitError(f'no git repo at {notes}')
    if not paths:
        raise GitError('at least one path inside the notes repo is required')
    rels = _rel_paths(notes, paths)
    lock_path = os.path.join(notes, LOCK)
    with open(lock_path, 'a', encoding='utf-8') as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        branch = _git(notes, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
        if branch != 'main':
            raise GitError(f'{notes} is on {branch}, not main; refusing to sync')
        _git(notes, 'add', '-A', '--', *rels)
        changed = _git(notes, 'diff', '--cached', '--name-only', 'HEAD', '--', *rels).strip()
        committed = False
        if changed:
            _git(notes, 'commit', '-q', '--only', '-m', message, '--', *rels)
            committed = True
        if push_remote:
            _git(notes, 'fetch', '-q', 'origin', 'main')
            ours, theirs = _git(notes, 'rev-parse', 'HEAD', 'origin/main').split()
            if int(_git(notes, 'rev-list', '--count', f'{ours}..{theirs}')):
                try:
                    tree = _git(notes, 'merge-tree', '--write-tree', '--name-only', ours, theirs).strip().splitlines()[0]
                except GitError as e:
                    raise GitError(f'another session changed the same lines in {notes}; merge origin/main by hand: {e}') from e
                merged = theirs
                if int(_git(notes, 'rev-list', '--count', f'{theirs}..{ours}')):
                    merged = _git(notes, 'commit-tree', tree, '-p', ours, '-p', theirs,
                                  '-m', "Merge remote-tracking branch 'origin/main'").strip()
                _git(notes, 'merge', '-q', '--ff-only', merged)
            if int(_git(notes, 'rev-list', '--count', 'origin/main..HEAD')):
                _git(notes, 'push', '-q', 'origin', 'HEAD:main')
        head = _git(notes, 'rev-parse', '--short', 'HEAD').strip()
        return head, committed


def main(argv=None):
    ap = argparse.ArgumentParser(prog='notes_push.py', description=__doc__)
    ap.add_argument('--notes', default=kf_state.NOTES, help='Path to the notes git repo (default ~/kaijuflow-notes)')
    ap.add_argument('--no-push', action='store_true', help='Commit locally without fetching/pushing (for tests)')
    ap.add_argument('message', help='Commit message')
    ap.add_argument('paths', nargs='+', help='File or folder paths inside the notes repo to commit and push')
    a = ap.parse_args(argv)
    try:
        head, committed = sync(a.notes, a.message, a.paths, push_remote=not a.no_push)
    except GitError as e:
        print(f'Notes sync failed: {e}', file=sys.stderr)
        return 1
    what = 'Committed and synced' if committed else 'Nothing new to commit; synced'
    print(f'{what} {a.notes} at {head}.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

"""Save your own notes: commit and push only the files you name, to the notes repo's main (#665).

    kf-save-notes "<message>" <file> [<file> ...]

Every session shares the one checkout of ~/kaijuflow-notes, so `git add -A` or an autostash there takes another session's
half-written files along. This commits the named files alone (changed, new or removed); every other edit stays as it was,
staged or not. A file is named from the notes folder (`leads/665.md`) or by its full path; a folder is refused. What
another machine pushed is merged in first, without touching a file someone is editing.

    exit 0   saved and pushed (or there was nothing new)
    exit 1   not pushed, or not committed, with git's reason. Nothing is lost: the files are as you left them. Fix the
             reason and run the same line again; it pushes a commit an earlier run could not
    exit 2   refused before anything was done: a wrong file name, no message, the notes repo not on main

Two sessions naming the same file (the index, NEXT_SESSION.md) share it: it is saved with both their edits. Check folders
(brain-runs/) and Case logs (diagnosis/cases/) go in with tools/brain/backup.sh, which looks for keys in them first and
takes this command's lock. `KF_NOTES` overrides the folder.
"""
import fcntl
import os
import subprocess
import sys

TIMEOUT = 90  # seconds for one git command
USAGE = 'Usage: kf-save-notes "<message>" <file> [<file> ...]'


class GitError(Exception):
    pass


def git(notes, *args):
    """stdout of git in the notes folder, file names taken literally; GitError with git's words when it fails."""
    try:
        done = subprocess.run(['git', '--literal-pathspecs', *args], cwd=notes, capture_output=True, text=True, errors='surrogateescape', timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL, env=dict(os.environ, GIT_TERMINAL_PROMPT='0'))
    except (OSError, subprocess.TimeoutExpired) as e:
        raise GitError(str(e)) from e
    if done.returncode:
        raise GitError((done.stderr.strip() or done.stdout.strip()) or f'git {args[0]} exited {done.returncode}')
    return done.stdout


def named(notes, arg):
    """The file's path inside the notes folder; ValueError saying why when it may not be saved."""
    path = os.path.normpath(os.path.join(notes, os.path.expanduser(arg)))
    path = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    rel = os.path.relpath(path, notes)
    if os.path.isdir(path) and not os.path.islink(path):
        raise ValueError(f'{arg} is a folder: name the files, so no other session\'s go along')
    if rel.startswith('../'):
        raise ValueError(f'{arg} is not in {notes}')
    if rel.startswith(('brain-runs/', 'diagnosis/cases/')):  # backup.sh's `dirs`
        raise ValueError(f'{arg} is in a check folder or a Case log: tools/brain/backup.sh saves those, and looks for keys first')
    # A removed file is known from the last commit, or from origin when its removal was committed but could not be pushed.
    known = ('HEAD', 'origin/main')
    if not os.path.lexists(path) and not any(git(notes, 'ls-tree', '--name-only', ref, '--', rel) for ref in known):
        raise ValueError(f'{arg}: no such file in {notes}')
    return rel


def commit(notes, message, files):
    """Commit the named files alone; True when there was something to commit."""
    new = [f for f in files if os.path.lexists(os.path.join(notes, f)) and not git(notes, 'ls-files', '--', f)]
    if new:
        git(notes, 'add', '--intent-to-add', '--', *new)  # a commit by name knows only files git has heard of
    changed = [f for f in files if f in new or git(notes, 'diff', '--name-only', 'HEAD', '--', f)]
    if not changed:
        return False
    git(notes, 'commit', '-q', '--only', '-m', message, '--', *changed)
    return True


def _paths(notes, *args):
    """The file names a git command lists."""
    return set(git(notes, args[0], '-z', *args[1:]).split('\0')) - {''}


def push(notes):
    """Push main, with what another machine pushed merged in first; True when there was something to push."""
    git(notes, 'fetch', '-q', 'origin', 'main')
    # Looked up once: plain git here takes no lock, and a merge of names that moved would undo what moved them (#709). A
    # moved HEAD then stops the fast-forward, a moved origin/main the push.
    ours, theirs = git(notes, 'rev-parse', 'HEAD', 'origin/main').split()
    if int(git(notes, 'rev-list', '--count', f'{ours}..{theirs}')):
        try:
            tree = git(notes, 'merge-tree', '--write-tree', '--name-only', ours, theirs).strip()  # touches no file
        except GitError as e:
            raise GitError(f'another machine changed the same lines; merge origin/main by hand: {e}') from e
        merged = theirs
        if int(git(notes, 'rev-list', '--count', f'{theirs}..{ours}')):
            merged = git(notes, 'commit-tree', tree, '-p', ours, '-p', theirs, '-m', "Merge remote-tracking branch 'origin/main'").strip()
        # A real merge refuses while any file is staged (#709). A fast-forward refuses, changing nothing, over a file that is
        # edited or staged here and changed there; a new file here whose folder is a file there it would delete.
        new = _paths(notes, 'ls-files') - _paths(notes, 'ls-tree', '-r', '--name-only', ours)
        theirs_now = _paths(notes, 'diff', '--name-only', '--no-renames', '--diff-filter=d', ours, merged)
        for path in sorted(new):
            parts = path.split('/')
            if any('/'.join(parts[:n]) in theirs_now for n in range(1, len(parts))):
                raise GitError(f'{path} is new here, and another machine pushed a file named as its folder: rename one of them')
        git(notes, 'merge', '-q', '--ff-only', merged)
    if not int(git(notes, 'rev-list', '--count', 'origin/main..HEAD')):
        return False
    git(notes, 'push', '-q', 'origin', 'HEAD:main')
    return True


def main(argv):
    notes = os.path.realpath(os.environ.get('KF_NOTES') or os.path.expanduser('~/kaijuflow-notes'))
    if argv[:1] in (['-h'], ['--help']):
        print(__doc__.strip())
        return 0
    if len(argv) < 2 or not argv[0].strip():
        print(USAGE, file=sys.stderr)
        return 2
    message = argv[0]
    try:
        if os.path.lexists(os.path.join(notes, os.path.expanduser(message))):
            raise ValueError(f'{message} is a file: the message comes first. {USAGE}')
        lock = open(os.path.join(notes, '.git', 'kf-save-notes.lock'), 'w')
        fcntl.flock(lock, fcntl.LOCK_EX)  # two sessions saving at once take turns
        branch = git(notes, 'rev-parse', '--abbrev-ref', 'HEAD').strip()
        if branch != 'main':
            raise ValueError(f'{notes} is on {branch}, not main (someone may be in the middle of a merge)')
        files = [named(notes, a) for a in argv[1:]]
    except (ValueError, OSError, GitError) as e:
        print(f'kf-save-notes: {e}. Nothing was done.', file=sys.stderr)
        return 2
    try:
        committed = commit(notes, message, files)
    except GitError as e:
        print(f'kf-save-notes: not committed and not pushed: {e}\nNothing was lost: the files are as you left them. '
              'Run the same line again.', file=sys.stderr)
        return 1
    try:
        pushed = push(notes)
    except GitError as e:
        print(f'kf-save-notes: not pushed: {e}\nNothing was lost: your files are committed on this machine. Run the same line again '
              'to push them.', file=sys.stderr)
        return 1
    sha = git(notes, 'rev-parse', '--short', 'HEAD').strip()
    print(f"Saved and pushed at {sha}: {', '.join(files)}" if committed else
          f'Nothing new in those files; pushed what was waiting, at {sha}' if pushed else f'Nothing new: already pushed at {sha}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

"""What both machines do around a live check on the ThinkPad (#1180): so far the notes, which say what was played, how much of
the allowance is left and what each check showed."""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brain_state as kf_state  # noqa: E402

BACKUP = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backup.sh')


def _run(argv, timeout, env=None):
    """None when the command passed, else why not, in one line."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL,
                           env={**os.environ, 'GIT_TERMINAL_PROMPT': '0', **(env or {})})
    except (OSError, subprocess.TimeoutExpired) as e:
        return f'{type(e).__name__}: {e}'
    return ' '.join((r.stderr.strip() or r.stdout.strip() or f'exit {r.returncode}').split()) if r.returncode else None


def backup(notes=kf_state.NOTES, script=BACKUP):
    """Saves what checks wrote in the notes to GitHub, and merges what came from there: None, or why not."""
    return _run([script], 1900, {'KF_NOTES': notes})


def freshen(notes=kf_state.NOTES, script=BACKUP):
    """Brings the notes up to GitHub's: None, or why they are not. Notes that cannot simply move forward are merged by backup.sh."""
    try:
        on = subprocess.run(['git', '-C', notes, 'symbolic-ref', '--short', '-q', 'HEAD'], capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f'{type(e).__name__}: {e}'
    if on != 'main':
        return f"{notes} is on {on or 'no branch'}, not main"
    error = _run(['git', '-C', notes, 'fetch', '-q', 'origin', 'refs/heads/main'], 300)
    if error:
        return error
    return _run(['git', '-C', notes, 'merge', '-q', '--ff-only', 'FETCH_HEAD'], 300) and backup(notes, script)

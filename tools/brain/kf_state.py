"""KaijuFlow's live state files in the notes (#501): one small JSON file per session or agent in a folder of the notes
(`~/kaijuflow-notes/<folder>/<name>.json`), written whole so a reader never sees half of one, and kept out of the
notes' git. `kf-now`'s now-files (kf_now.py, folder `now`) and `kf-agent`'s records (kf_agent_record.py, folder
`agents`) are kept here; the status board reads both. So is milestone.py's and sidequest.py's word to the board to read GitHub again (folder
`board`, #656), and what a closed helper left for the owner (kf_close_panes.py, folder `for-owner`, #674). Also the paths the board's parts share."""
import argparse
import datetime
import json
import os
import re
import subprocess

import apprepo

NOTES = os.path.expanduser('~/kaijuflow-notes')
# the maps of the work off the Road: #183 (since 2026-11-20; #159 before, #58 before that), and #646 for the loose tickets it
# has no room for (GitHub takes 100 sub-issues an issue). A spec's own tickets (#425's) are no map's: they are built as one.
OFF_ROAD, LOOSE = 183, 646
# the labels a Milestone's map carries: one open map is current; milestone.py moves them, on the owner's word only (#648)
CURRENT, PAUSED, FINISHED = MILESTONE_LABELS = 'milestone:current', 'milestone:paused', 'milestone:finished'
FOR_OWNER = 'for-owner'  # the folder of the notes with what closed helpers left for the owner
REPO_DIR = apprepo.WORKSHOP  # this checkout


def repos():
    """The checkouts a commit, a branch or a worktree can be in: this one, and the app's when it has its own (apprepo.py)."""
    return apprepo.REPOS if REPO_DIR == apprepo.WORKSHOP else [REPO_DIR]  # else a test's


def repo_holding(commit):
    """The one of them that has `commit`; this one when none has."""
    def has(repo):
        try:
            return not subprocess.run(['git', '-C', repo, 'cat-file', '-e', f'{commit}^{{commit}}'], capture_output=True, timeout=30).returncode
        except (OSError, subprocess.TimeoutExpired):
            return False
    return next(filter(has, repos()), REPO_DIR) if len(repos()) > 1 else REPO_DIR


def iso(epoch):
    """An epoch as a UTC ISO time, to the second."""
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def path_of(where, name):
    """The file of `name` in the folder `where`, its name made safe."""
    return os.path.join(where, re.sub(r'[^A-Za-z0-9._-]', '_', name) + '.json')


def read(where, name):
    """The JSON of `name` in the folder `where`, or None when it is missing or cannot be read."""
    try:
        with open(path_of(where, name)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def write(where, name, data):
    """Write it whole (a temporary file renamed over it); the folder gets a `.gitignore` of `*` (live state, not
    notes). Returns its path."""
    os.makedirs(where, exist_ok=True)
    ignore = os.path.join(where, '.gitignore')
    if not os.path.exists(ignore):
        with open(ignore, 'w') as f:
            f.write('*\n')
    path = path_of(where, name)
    tmp = f'{path}.tmp{os.getpid()}'
    with open(tmp, 'w') as f:
        json.dump(data, f, indent=1)
        f.write('\n')
    os.replace(tmp, path)
    return path


def ask_board(notes):
    """Ask the status board to read GitHub again now, not at its next two minutes (#656): it looks at the file's time."""
    write(os.path.join(notes, 'board'), 'read-again', {'asked': 'read GitHub again'})


def board_asked(notes):
    """When the board was last asked to (an epoch), or None."""
    try:
        return os.path.getmtime(path_of(os.path.join(notes, 'board'), 'read-again'))
    except OSError:
        return None


def ticket(text):
    """argparse's type for --ticket: `812` or `#812`."""
    m = re.fullmatch(r'#?(\d+)', text.strip())
    if not m:
        raise argparse.ArgumentTypeError(f'--ticket is a ticket number, not {text!r}')
    return int(m.group(1))

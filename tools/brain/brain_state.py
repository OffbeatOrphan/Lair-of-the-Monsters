"""Shared live state helpers for brain tools (#501): one small JSON file per session or agent in a folder of the notes
(`~/kaijuflow-notes/<folder>/<name>.json`), written whole so a reader never sees half of one, and kept out of the
notes' git. Also shared paths, milestone labels, and lightweight session/agent-record readers used by the status board
and tracker tools.
"""
import argparse
import datetime
import json
import os
import re
import subprocess

NOTES = os.path.expanduser('~/kaijuflow-notes')
OFF_ROAD, LOOSE = 183, 646  # the two old maps of the work off the Road, closed by #1023; tickets still hang under them
CURRENT, PAUSED, FINISHED = MILESTONE_LABELS = 'milestone:current', 'milestone:paused', 'milestone:finished'
FOR_OWNER = 'for-owner'
NOW_FOLDER = 'now'
AGENTS_FOLDER = 'agents'
REPO_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ERROR_NAME = re.compile(r'\b(?:[a-z_]\w*\.)*[A-Z]\w*(?:Error|Exception|Expired)\b')  # as a program that broke off prints it
DONE = re.compile(r'DONE(?: ([\w./-]+)(?: ([0-9a-f]{7,40}))?)?$')


def iso(epoch):
    """An epoch as a UTC ISO time, to the second."""
    return datetime.datetime.fromtimestamp(epoch, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def in_words(e):
    """What went wrong, for a line the owner reads: never a Python error's name (#1180)."""
    if isinstance(e, subprocess.TimeoutExpired):
        program = e.cmd if isinstance(e.cmd, str) else e.cmd[0]
        return f'{os.path.basename(program)} gave no answer within {e.timeout:g} seconds'
    if isinstance(e, OSError) and e.strerror:
        return f'{e.strerror}{f": {e.filename}" if e.filename else ""}'
    if isinstance(e, (ValueError, KeyError, TypeError, AttributeError)):
        return 'an answer could not be read'
    return ERROR_NAME.sub('an error', str(e)) or 'no reason was given'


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


# --- lead session now-files ---

def now_folder(notes=NOTES):
    return os.path.join(notes, NOW_FOLDER)


def session_of(agent):
    """What an agent of herdr's list files its now-file under: its name, or with none its pane's id."""
    return agent.get('name') or agent.get('pane_id')


def herdr_session():
    """This session's name: the herdr agent in this pane (HERDR_PANE_ID), else the pane's id; None outside herdr."""
    pane = os.environ.get('HERDR_PANE_ID')
    if not pane:
        return None
    try:
        done = subprocess.run(['herdr', 'agent', 'list'], capture_output=True, text=True, timeout=10)
        agents = json.loads(done.stdout)['result']['agents'] if done.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError):
        agents = []
    return next((session_of(a) for a in agents if a.get('pane_id') == pane), pane)


def write_now(notes, session, now):
    return write(now_folder(notes), session, now)


def read_now(notes, session):
    return read(now_folder(notes), session)


# --- agent records ---

def agents_folder(notes=NOTES):
    return os.path.join(notes, AGENTS_FOLDER)


def read_agent_record(notes, name):
    return read(agents_folder(notes), name)


def write_agent_record(notes, record):
    write(agents_folder(notes), record['name'], record)


def says(text):
    """What a report says of itself at its end: ('DONE', name or None, commit or None), ('BLOCKED', line, None), or None."""
    text = text.strip()
    done = DONE.match((text.splitlines() or [''])[-1].strip())
    blocked = re.search(r'^(BLOCKED:.*)(\n(?!#).*)*\Z|^(BLOCKED .*)\Z', text, re.M)
    return ('DONE', *done.groups()) if done else ('BLOCKED', blocked[1] or blocked[3], None) if blocked else None


def from_prompt(prompt, watch=None):
    """The ticket and report path a brief names: {'ticket': int or None, 'report': path or None}."""
    m_ticket = re.search(r'\bticket:?\s+#(\d+)', prompt, re.IGNORECASE)
    m_report = re.search(r'\bReport:\s*`?(\S+?\.md)\b', prompt)
    path = watch or (m_report.group(1) if m_report else None)
    return {'ticket': int(m_ticket.group(1)) if m_ticket else None, 'report': os.path.expanduser(path) if path else None}

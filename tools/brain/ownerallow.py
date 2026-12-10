"""The owner's Allow answers (owner, 2026-12-09): what lets a command the guard refuses for the owner's yes through.

When the owner presses Allow in the window `kf-ask-allow` opens (askallow.py), that window's process writes one allowance
here, `PLACE/allowed/<request>.json`: the asking agent's session, the exact command (the whole Bash call), when, and the
window's own process (its number and start). It then holds it: it stays until the allowance is used or ALLOWED_SECONDS
pass, then takes it away.
The guard (guard.check_command) lets that exact command through, from that session only, once, within ALLOWED_SECONDS, and
only what needs the owner's yes in it: any other refusal on the line still refuses. It believes an allowance only while
the process named in it is there, started when it says, running `askallow.py window`, with no Claude Code among its parents
and no session's id in its environment (systemd starts it, never an agent). It takes the file away as it lets the command
through, so a second use finds nothing. Agents cannot write here: the guard refuses any Bash call that names the place or
runs the window itself, and an Edit or Write in it (guard.py).
Each request and answer is logged, one JSON line each, in LOG.
Known limits (a guardrail, not a sandbox: agents run as the owner's own user): a program run from a file, or a path built at
run time, can write in the place; such a file is still believed only with a live window's process named in it, which an
agent could start only through a file or a program of its own that has systemd start `askallow.py window` for it.

    python3 -I -m unittest discover -s tools/brain -p 'test_ownerallow.py'
"""
import json
import os
import re
import time

import stopguard

PLACE = PLACE_AS_WRITTEN = '~/.local/share/kf-run/owner-allowed'  # asks/ (kf-ask-allow's requests), allowed/ (the window's allowances)
NAMES_IT = re.compile(r'owner-allowed|askallow(?:\.py)?\W+window\b')  # a Bash call that names the place or runs the window itself
REFUSE_PLACE = ("That is where the owner's Allow answers are kept. Only the owner's window writes there (owner, 2026-12-09). To "
                'ask the owner, run: kf-ask-allow "<what you want to do and why, in plain words>" -- \'<the exact command>\'')
LOG = '~/.local/share/kf-run/ask-allow.log'
PROC = '/proc'
ALLOWED_SECONDS = stopguard.ALLOWED_MINUTES * 60
WINDOW = re.compile(r'(?:.*/)?askallow\.py')  # the window's program, `askallow.py window <request>`
now = time.time


def place(*parts):
    return os.path.join(os.path.expanduser(PLACE), *parts)


def inside(path, cwd):
    """Whether the file `path` (from `cwd`) is in the place, as given or with its links followed."""
    if not path:
        return False
    full = os.path.join(cwd, os.path.expanduser(path))
    home = os.path.realpath(place())
    return any(p == home or p.startswith(home + os.sep) for p in {os.path.normpath(full), os.path.realpath(full)})


def log(event, **fields):
    """One line of the log: the time, the event (asked, allowed, refused, ...) and what it is about."""
    path = os.path.expanduser(LOG)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now())), 'event': event, **fields}) + '\n')


def started(pid, proc=None):
    """When the process `pid` started (stat's 22nd field, clock ticks since boot), or None when it is not there."""
    try:
        with open(os.path.join(proc or PROC, str(pid), 'stat'), encoding='utf-8', errors='replace') as f:
            return int(f.read().rpartition(')')[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def grant(request, session, command, pid=None):
    """The window's own write when the owner presses Allow: the allowance for `session` to run `command` once. Returns its path."""
    pid = pid or os.getpid()
    folder = place('allowed')
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(folder, re.sub(r'[^\w.-]', '_', request) + '.json')
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump({'request': request, 'session': session, 'command': command, 'made': now(), 'pid': pid, 'started': started(pid)}, f)
    os.replace(path + '.new', path)
    log('allowed', request=request, session=session, command=command)
    return path


def held(allowance):
    """Whether the window's process named in `allowance` is there and holds it (see the docstring)."""
    pid, proc = allowance.get('pid'), PROC
    if not isinstance(pid, int) or pid <= 1 or started(pid) != allowance.get('started'):
        return False
    try:
        with open(os.path.join(proc, str(pid), 'cmdline'), 'rb') as f:
            words = f.read().decode('utf-8', 'replace').split('\0')
        with open(os.path.join(proc, str(pid), 'environ'), 'rb') as f:
            environ = f.read().split(b'\0')
    except OSError:
        return False
    if not window_program(words):
        return False
    if any(v.startswith(stopguard.SESSION_VARIABLE.encode() + b'=') for v in environ):
        return False
    return stopguard.claude_process(pid, proc) is None


def window_program(words):
    """Whether a process's words (cmdline) are Python running the window's program: `python3 [-I ...] <...>/askallow.py window`."""
    if not words or not re.fullmatch(r'python3?(?:\.\d+)?', os.path.basename(words[0])):
        return False
    rest = words[1:]
    while rest and rest[0].startswith('-'):
        if re.fullmatch(r'-\w*[cmWX]\w*', rest[0]) or rest[0] == '-':
            return False  # code, a module or a value-taking option: not a script run by its file
        rest = rest[1:]
    return bool(rest[:2] and WINDOW.fullmatch(rest[0]) and rest[1:2] == ['window'])


def use(session, command):
    """Whether an allowance lets `session` run `command` now: if so it is used up (taken away) and logged."""
    folder = place('allowed')
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith('.json'))
    except OSError:
        return False
    for name in names:
        path = os.path.join(folder, name)
        try:
            with open(path, encoding='utf-8') as f:
                allowance = json.load(f)
        except (OSError, ValueError):
            continue
        if not (isinstance(allowance, dict) and session and allowance.get('session') == session and allowance.get('command') == command):
            continue
        made = allowance.get('made')
        if not isinstance(made, (int, float)) or not 0 <= now() - made <= ALLOWED_SECONDS or not held(allowance):
            continue
        try:
            os.remove(path)  # the first to take it away has it: once
        except OSError:
            continue
        log('used', request=allowance.get('request'), session=session, command=command)
        return True
    return False

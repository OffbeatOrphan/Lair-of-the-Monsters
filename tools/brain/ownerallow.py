"""The owner's Allow answers (owner, 2026-12-09): what lets a command the guard refuses for the owner's yes through.

A request (askallow.py, `kf-ask-allow`) is the asking session, the exact command (the whole Bash call), the folder it runs
in and the variables that change what it reaches (REACH: `COMPOSE_PROJECT_NAME`, `DOCKER_HOST`, `TMUX`, ...). Its id ends
with a seal of these four (request_id), and systemd starts the owner's window as `askallow.py window <id>`, so the window's
own process words say which request it is for; the window shows a request only when its seal matches.
When the owner presses Allow, that window's process writes one Allow here, `PLACE/allowed/<id>.json`: the request's four,
when, and the window's own process (its number and start). It keeps the file open while it holds it: until the Allow is
used or ALLOWED_SECONDS pass, then it takes it away.
The guard (guard.check_command) lets that exact command through, from that session only, run in that folder with those
variables, once, within ALLOWED_SECONDS, and only what needs the owner's yes in it: any other refusal on the line still
refuses. It believes an Allow only while the window's process named in it (held()):
- is there, started when it says, with no Claude Code among its parents and no session's id in its environment;
- is the system's Python (`/usr/bin/python3...`) run with `-I` on this repo's own `tools/brain/askallow.py` (in any of
  its checkouts), as `window <id>` for the Allow's own request, and the Allow's four match that id's seal;
- runs in its own systemd unit, `kf-ask-allow-<id>.service`, as `kf-ask-allow` has systemd start it;
- holds the Allow's file open: a window the owner has not answered holds nothing, so it vouches for nothing.
It takes the file away as it lets the command through, so a second use finds nothing. Agents cannot write here: the guard
refuses a Bash call that names the place or runs the window itself, read as the shell would read its quotes, braces and
globs, and an Edit or Write in it (guard.py).
Each request and answer is logged, one JSON line each, in LOG.

Known limits (a guardrail, not a sandbox: agents run as the owner's own user, so what the owner's programs can do, an agent's
can): see askallow.py's, which hold this part's too.

    python3 -I -m unittest discover -s tools/brain -p 'test_ownerallow.py'
"""
import fnmatch
import glob
import hashlib
import itertools
import json
import os
import re
import time

import stopguard

HERE = os.path.dirname(os.path.abspath(__file__))
PLACE = '~/.local/share/kf-run/owner-allowed'  # asks/ (kf-ask-allow's requests), allowed/ (the window's Allows)
REFUSE_PLACE = ("That is where the owner's Allow answers are kept. Only the owner's window writes there (owner, 2026-12-09). To "
                'ask the owner, run: kf-ask-allow "<what you want to do and why, in plain words>" -- \'<the exact command>\'')
LOG = '~/.local/share/kf-run/ask-allow.log'
PROC = '/proc'
ALLOWED_SECONDS = stopguard.ALLOWED_MINUTES * 60
# The variables that change what a container's or a terminal session's command reaches: an Allow is for the values asked with.
REACH = ('COMPOSE_PROJECT_NAME', 'COMPOSE_FILE', 'COMPOSE_PROFILES', 'COMPOSE_ENV_FILES', 'DOCKER_HOST', 'DOCKER_CONTEXT',
         'DOCKER_CONFIG', 'CONTAINER_HOST', 'CONTAINER_CONNECTION', 'TMUX', 'TMUX_TMPDIR', 'STY', 'SCREENDIR')
SYSTEM_PYTHON = re.compile(r'/usr/(?:local/)?bin/python3(?:\.\d+)?')  # agents cannot write there
UNIT = 'kf-ask-allow-{}.service'  # the window's own systemd unit (askallow.start_window)
now = time.time


def place(*parts):
    return os.path.join(os.path.expanduser(PLACE), *parts)


def file_name(request):
    """The file a request's id names, in asks/ or allowed/."""
    return re.sub(r'[^\w.-]', '_', request) + '.json'


def reach(env):
    """The variables of `env` that change what a command reaches (REACH), those set only."""
    return {k: env[k] for k in REACH if env.get(k)}


def seal(session, command, cwd, env):
    """What a request's id ends with: its session, command, folder and REACH variables, in one."""
    text = json.dumps([session, command, os.path.realpath(cwd), sorted(reach(env).items())])
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def request_id(session, command, cwd, env):
    return time.strftime('%Y%m%d-%H%M%S', time.gmtime(now())) + '-' + seal(session, command, cwd, env)


def sealed(request):
    """Whether the request (or an Allow) holds what its id's seal says."""
    try:
        return str(request['id' if 'id' in request else 'request']).endswith(
            '-' + seal(request['session'], request['command'], request['cwd'], request.get('env') or {}))
    except (KeyError, TypeError):
        return False


def names_it(command, cwd):
    """Whether the Bash call `command` run from `cwd` names the place or runs the window itself, read as the shell reads its
    quotes, backslashes, braces and globs: `owner-allowe''d`, `owner-allow?d`, `owner-allow{e,}d`, `kf-run/*/allowed`,
    `askallow.p''y 'win'dow`."""
    home = os.path.expanduser('~')
    plain = re.sub(r'\$\{?HOME\b\}?', home, re.sub(r'[\'"\\]', '', command))  # the shell's quotes and backslashes taken out
    words = [w for w in re.split(r'[\s;&|<>()=`]+', plain) if w]
    names = [n for w in words for n in re.split(r'[/$]+', re.sub(r'\{[^{}]*\}', '*', w)) if n]
    place_name = os.path.basename(os.path.expanduser(PLACE))
    if any(could_be(n, place_name) for n in names):
        return True
    if any(could_be(n, w) and could_be(after, 'window') for n, after in zip(names, names[1:]) for w in ('askallow', 'askallow.py')):
        return True
    return any(reaches(w, cwd, home) for w in words)


def could_be(word, name):
    """Whether the shell could read `word` (quotes taken out, braces as `*`) as `name`: itself, or a glob for it that writes
    out at least half of it (`*` alone could be anything, and is not counted)."""
    if word == name:
        return True
    return bool(re.search(r'[*?\[]', word)) and fnmatch.fnmatchcase(name, word) and \
        len(re.sub(r'\[[^]]*\]|[*?]', '', word)) * 2 >= len(name)


def reaches(word, cwd, home):
    """Whether the path `word` (`~` and braces read as the shell would) reaches into the place: it, or the folders its globs
    match on the disk now, at any of its steps (`~/.local/share/kf-run/*/allowed/x`)."""
    path = re.sub(r'^~(?=/|$)', home, re.sub(r'\{[^{}]*\}', '*', word))
    if '/' not in path or '$' in path:
        return False
    steps = path.split('/')
    for end in range(1, len(steps) + 1):
        step = '/'.join(steps[:end]) or '/'
        found = list(itertools.islice(glob.iglob(os.path.join(cwd, step)), 200)) if re.search(r'[*?\[]', step) else [os.path.join(cwd, step)]
        if any(inside(f, cwd) for f in found):
            return True
    return False


def inside(path, cwd):
    """Whether the file `path` (from `cwd`) is in the place, as given or with its links followed."""
    if not path:
        return False
    full = os.path.join(cwd, os.path.expanduser(path))
    home = os.path.realpath(place())
    return any(p == home or p.startswith(home + os.sep) for p in {os.path.normpath(full), os.path.realpath(full)})


def about(request):
    """What a log line says a request or an Allow is about."""
    return {'request': request.get('id') or request.get('request'), 'session': request.get('session'), 'command': request.get('command')}


def log(event, **fields):
    """One line of the log: the time, the event (asked, allowed, refused, ...) and what it is about."""
    path = os.path.expanduser(LOG)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'a', encoding='utf-8') as f:
        f.write(json.dumps({'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now())), 'event': event, **fields}) + '\n')


def files(folder):
    """The JSON files of `folder` that hold one object each: [(path, object)], by name."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.endswith('.json'))
    except OSError:
        return []
    out = []
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                found = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(found, dict):
            out.append((os.path.join(folder, name), found))
    return out


def started(pid):
    """When the process `pid` started (stat's 22nd field, clock ticks since boot), or None when it is not there."""
    try:
        with open(os.path.join(PROC, str(pid), 'stat'), encoding='utf-8', errors='replace') as f:
            return int(f.read().rpartition(')')[2].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def grant(request, pid=None):
    """The window's own write when the owner presses Allow: the Allow for the request's session to run its command, in its
    folder with its variables, once. Returns (its path, the open file the window holds while the Allow may be used)."""
    pid = pid or os.getpid()
    folder = place('allowed')
    os.makedirs(folder, mode=0o700, exist_ok=True)
    path = os.path.join(os.path.realpath(folder), file_name(request['id']))
    held = open(path + '.new', 'w', encoding='utf-8')  # noqa: SIM115 (kept open: held() looks for it)
    json.dump({'request': request['id'], 'session': request['session'], 'command': request['command'],
               'cwd': os.path.realpath(request['cwd']), 'env': reach(request.get('env') or {}), 'made': now(), 'pid': pid,
               'started': started(pid)}, held)
    held.flush()
    os.replace(path + '.new', path)
    log('allowed', **about(request))
    return path, held


def held(allowance, path):
    """Whether the window's process named in `allowance` (the file `path`) is there and holds it (see the docstring)."""
    pid = allowance.get('pid')
    if not isinstance(pid, int) or pid <= 1 or started(pid) != allowance.get('started'):
        return False
    folder = os.path.join(PROC, str(pid))
    try:
        with open(os.path.join(folder, 'cmdline'), 'rb') as f:
            words = f.read().decode('utf-8', 'replace').split('\0')
        with open(os.path.join(folder, 'environ'), 'rb') as f:
            environ = f.read().split(b'\0')
        with open(os.path.join(folder, 'cgroup'), encoding='utf-8', errors='replace') as f:
            groups = f.read()
        exe = os.readlink(os.path.join(folder, 'exe'))
        fds = os.listdir(os.path.join(folder, 'fd'))
    except OSError:
        return False
    request = window_request(words)
    if not request or request != allowance.get('request') or not sealed(allowance) or not SYSTEM_PYTHON.fullmatch(exe):
        return False
    if not any(line.split(':', 2)[-1].rsplit('/', 1)[-1] == UNIT.format(request) for line in groups.splitlines()):
        return False
    if any(v.startswith(stopguard.SESSION_VARIABLE.encode() + b'=') for v in environ):
        return False
    if stopguard.claude_process(pid, PROC) is not None:
        return False
    return any(link(os.path.join(folder, 'fd', fd)) == os.path.realpath(path) for fd in fds)


def link(path):
    try:
        return os.readlink(path)
    except OSError:
        return None


def window_request(words):
    """The request a process's words (cmdline) show it is the window for: Python run with `-I` on this repo's own
    `askallow.py`, as `window <id>`; None for anything else."""
    words = words[:-1] if words[-1:] == [''] else words  # /proc's cmdline ends with a NUL
    if not words or not re.fullmatch(r'python3?(?:\.\d+)?', os.path.basename(words[0])):
        return None
    rest, options = words[1:], []
    while rest and rest[0].startswith('-'):
        if re.fullmatch(r'-\w*[cmWX]\w*', rest[0]) or rest[0] == '-':
            return None  # code, a module or a value-taking option: not a script run by its file
        options.append(rest.pop(0))
    if '-I' not in options or len(rest) != 3 or rest[1] != 'window' or not os.path.isabs(rest[0]):
        return None
    return rest[2] if os.path.realpath(rest[0]) in scripts() else None


def scripts():
    """This repo's own window program, `tools/brain/askallow.py`, in each of its checkouts: the main one and every worktree."""
    top = os.path.dirname(os.path.dirname(HERE))
    tops = {top}
    dot = os.path.join(top, '.git')
    try:
        if os.path.isdir(dot):
            common = dot
        else:
            with open(dot, encoding='utf-8') as f:
                gitdir = os.path.join(top, f.read().partition('gitdir:')[2].strip())
            common = gitdir
            if os.path.exists(os.path.join(gitdir, 'commondir')):
                with open(os.path.join(gitdir, 'commondir'), encoding='utf-8') as f:
                    common = os.path.normpath(os.path.join(gitdir, f.read().strip()))
        if os.path.basename(common) == '.git':
            tops.add(os.path.dirname(common))
        for name in os.listdir(os.path.join(common, 'worktrees')):
            try:
                with open(os.path.join(common, 'worktrees', name, 'gitdir'), encoding='utf-8') as f:
                    tops.add(os.path.dirname(f.read().strip()))
            except OSError:
                continue
    except OSError:
        pass
    return {os.path.realpath(os.path.join(t, 'tools', 'brain', 'askallow.py')) for t in tops}


def use(session, command, cwd, env):
    """Whether an Allow lets `session` run `command` from `cwd` under the variables `env` now: if so it is used up (taken
    away) and logged."""
    for path, allowance in files(place('allowed')):
        if not (session and allowance.get('session') == session and allowance.get('command') == command
                and allowance.get('cwd') == os.path.realpath(cwd) and allowance.get('env') == reach(env)):
            continue
        made = allowance.get('made')
        if not isinstance(made, (int, float)) or not 0 <= now() - made <= ALLOWED_SECONDS or not held(allowance, path):
            continue
        try:
            os.remove(path)  # the first to take it away has it: once
        except OSError:
            continue
        log('used', **about(allowance))
        return True
    return False

"""Asking the owner about a command the guard refused for their yes (owner, 2026-12-09). Nothing waits.

    kf-ask-allow "<what you want to do and why, in plain words>" -- '<the exact command>'

The guard (guard.py, stopguard.py) refuses at once a container's stop, a terminal session's close and a command whose name
is only known when it runs, and names this. `kf-ask-allow`, run by the agent from its own pane:
- sends nothing to the owner without a reason in plain words (at least three words, not the command again), nor for a
  command the guard lets through as it is or refuses whatever the owner says, nor for one already asked and still open;
- judges the command as the guard does, as the asking session, and writes what it would affect (never the agent's words);
- writes the request in the allowance place (ownerallow.py), logs it, has systemd start the owner's window (`askallow.py
  window <request>`: outside every agent's session) and returns at once. The agent carries on with other work.
The window shows the owner a notification on the Dell's screen; clicking it opens one window: who asks, what it wants to
do in its own words, what this would affect, the exact command, and Allow, Refuse, Suggest another way... (window()).

    python3 -I -m unittest discover -s tools/brain -p 'test_askallow.py'
"""
import json
import os
import re
import secrets
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainrun  # noqa: E402
import guard  # noqa: E402
import ownerallow  # noqa: E402
import stopguard  # noqa: E402
import testbed  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = 'kf-ask-allow "<what you want to do and why, in plain words>" -- \'<the exact command>\''
SYSTEMD_RUN, DOCKER, TMUX = 'systemd-run', 'docker', 'tmux'
OPEN_SECONDS = 30 * 60 + 5 * 60  # a request is open while its notification waits (NOTICE_SECONDS) and its window is up (WINDOW_SECONDS)
PASSED_ON = ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR', 'HERDR_SOCKET_PATH', 'HERDR_BIN_PATH')
NOT_SENT = 'Nothing was sent to the owner.'
UNSEEN = 'The guard cannot see what this command will run.'
TV = 'anything playing on the TV stops.'
TEST = 'only the test copy stops.'
CONTAINER_VALUES = {'-t', '--time', '--timeout', '-s', '--signal'}


def main(argv=None, cwd=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['ask']:
        return ask(argv[1:], cwd or os.getcwd())
    print(f'usage: {USAGE}', file=sys.stderr)
    return 2


def ask(args, cwd):
    """kf-ask-allow: puts the question to the owner and returns at once. 0: asked (or nothing to ask), 2: not sent, 1: no window."""
    if '--' not in args or not args[args.index('--') + 1:]:
        print(f'Give what you want to do and why, then the exact command: {USAGE}. {NOT_SENT}')
        return 2
    at = args.index('--')
    reason, rest = ' '.join(args[:at]).strip(), args[at + 1:]
    command = rest[0] if len(rest) == 1 else ' '.join(rest)
    session, pane = os.environ.get(stopguard.SESSION_VARIABLE), os.environ.get('HERDR_PANE_ID')
    if len(re.findall(r'[^\W\d_]{2,}', reason)) < 3 or reason == command.strip():
        print(f'Say in plain words what you want to do and why, at least a short sentence: {USAGE}. {NOT_SENT}')
        return 2
    if not session:
        print(f'This is not run from an agent\'s session ({stopguard.SESSION_VARIABLE} is not set). {NOT_SENT}')
        return 2
    own = stopguard.Own(root=stopguard.claude_process(os.getppid()), session=session, pane=pane)
    refused, stop = guard.asked(command, cwd, own)
    if refused:
        print(f'The guard refuses this whatever the owner says:\n{refused}\n{NOT_SENT}')
        return 2
    if not stop.asks:
        print(f'The guard lets this command through as it is: run it. {NOT_SENT}')
        return 0
    if any(r['session'] == session and r['command'] == command and 0 <= ownerallow.now() - r.get('asked', 0) <= OPEN_SECONDS
           for r in requests()):
        print('You have already asked the owner this; it is still open. Their answer comes to this pane. Carry on with other work.')
        return 0
    request = {'id': time.strftime('%Y%m%d-%H%M%S', time.gmtime(ownerallow.now())) + '-' + secrets.token_hex(3), 'session': session,
               'pane': pane, 'command': command, 'reason': reason, 'who': who(session, pane),
               'affects': affects(stop.asks, cwd), 'cwd': cwd, 'asked': ownerallow.now()}
    path = ownerallow.place('asks', request['id'] + '.json')
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(request, f, indent=1)
    started = start_window(request['id'])
    if started is not True:
        os.remove(path)
        ownerallow.log('not sent', request=request['id'], session=session, command=command, why=started)
        print(f"The owner's window could not be shown ({started}). {NOT_SENT} Tell your lead.")
        return 1
    ownerallow.log('asked', request=request['id'], session=session, agent=request['who'], command=command, reason=reason,
                   affects=request['affects'])
    print(f"Asked the owner: a notification is on the Dell's screen. Nothing waits for it: carry on with other work. Their "
          f'answer comes to this pane as a message. If they allow it, run the exact command again, once, within '
          f'{stopguard.ALLOWED_MINUTES} minutes of their answer.')
    return 0


def requests():
    """The open requests' files, as read."""
    folder, out = ownerallow.place('asks'), []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return out
    for name in names:
        try:
            with open(os.path.join(folder, name), encoding='utf-8') as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            continue
    return [r for r in out if isinstance(r, dict)]


def start_window(request):
    """Has systemd start the owner's window for `request`, outside the agent's session: True, or why not."""
    setenv = [f'--setenv={k}={os.environ[k]}' for k in PASSED_ON if os.environ.get(k)]
    try:
        done = subprocess.run([SYSTEMD_RUN, '--user', '--collect', '--quiet', f'--unit=kf-ask-allow-{request}', *setenv,
                               sys.executable, '-I', os.path.join(HERE, 'askallow.py'), 'window', request],
                              capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return type(e).__name__
    return True if done.returncode == 0 else (done.stderr.strip().splitlines() or [f'exit {done.returncode}'])[-1]


def who(session, pane):
    """Who asks, in plain words: the agent's name, its ticket or job, and its lead (the kf-agent record, herdr's names)."""
    panes = stopguard.Own.herdr() or []
    mine = next((p for p in panes if pane and p['pane_id'] == pane), None) or next((p for p in panes if p['session'] == session), None)
    name = mine and mine.get('name')
    if not name:
        return f'an agent in pane {pane}' if pane else 'an agent whose window cannot be found'
    record = read_record(name)
    if not record:
        return f'{name}, a lead: a session you started, with no lead above it'
    if record.get('ticket'):
        job = f"ticket #{record['ticket']}"
    elif record.get('report'):
        job = 'the job ' + os.path.basename(os.path.dirname(record['report']))
    else:
        job = 'no ticket or job on record'
    lead = next((p.get('name') for p in panes if record.get('lead') and p['session'] == record['lead']), None)
    return f'{name}, working on {job}, ' + (f'started by the lead {lead}' if lead else 'started by a lead that is no longer open')


def read_record(name):
    try:
        with open(os.path.join(os.path.expanduser(stopguard.RECORDS), re.sub(r'[^A-Za-z0-9._-]', '_', name) + '.json'), encoding='utf-8') as f:
            record = json.load(f)
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def affects(asks, cwd):
    """What the commands that need the owner's yes would affect, one sentence each (never the agent's words)."""
    out = []
    for kind, words, remote in asks:
        if kind == 'unseen':
            out.append(UNSEEN)
        elif remote:
            out.append(('A container' if kind == 'container' else 'A terminal session') + ' on another machine, not this Dell: '
                       'the guard cannot tell whose it is.')
        elif kind == 'container':
            out += container(words, cwd)
        else:
            out.append(terminal(words))
    return list(dict.fromkeys(out))


def container(words, cwd):
    name, args = os.path.basename(words[0]), words[1:]
    rest = stopguard.after_options(args, stopguard.DOCKER_VALUES)
    if name in stopguard.COMPOSES or rest[:1] == ['compose']:
        compose_args = args if name in stopguard.COMPOSES else rest[1:]
        project = compose_project(compose_args, cwd)
        return [whose(project, f'compose project {project}')]
    rest = rest[1:] if rest[:1] == ['container'] else rest
    names, i = [], 1
    while i < len(rest):
        if rest[i] in CONTAINER_VALUES:
            i += 2
            continue
        if not rest[i].startswith('-'):
            names.append(rest[i])
        i += 1
    out = []
    for n in names:
        project = label(n)
        if project is None:
            out.append(f'{n}: no container of that name is on this Dell, so the guard cannot tell whose it is.')
        else:
            out.append(whose(project, n))
    return out or ['A container the guard cannot name.']


def whose(project, shown):
    if project in brainrun.EVERYDAY_PROJECTS:
        part = 'AltMount of the everyday Codename: Kaiju' if 'altmount' in shown.lower() else 'The everyday Codename: Kaiju'
        return f'{part} ({shown}): {TV}'
    if project == testbed.PROJECT:
        return f'A test copy ({shown}): {TEST}'
    return f'{shown}: neither the everyday Codename: Kaiju nor a test copy; the guard cannot tell what else stops with it.'


def label(name):
    """The compose project of the container `name` on this Dell ('' for none), or None when there is no such container."""
    try:
        done = subprocess.run([DOCKER, 'inspect', '--format', '{{index .Config.Labels "com.docker.compose.project"}}', name],
                              capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def compose_project(args, cwd):
    """The compose project `docker compose <args>` works on, run from `cwd`: `-p`, the environment, the file's `name:`, its folder."""
    given = [v for o, v in zip(args, args[1:]) if o in ('-p', '--project-name')]
    given += [a.partition('=')[2] for a in args if a.startswith('--project-name=')]
    if given:
        return given[0]
    if os.environ.get('COMPOSE_PROJECT_NAME'):
        return os.environ['COMPOSE_PROJECT_NAME']
    files = [v for o, v in zip(args, args[1:]) if o in ('-f', '--file')] + [a.partition('=')[2] for a in args if a.startswith('--file=')]
    folder = os.path.join(cwd, os.path.dirname(files[0])) if files else cwd
    for path in [os.path.join(cwd, f) for f in files[:1]] or [os.path.join(cwd, n) for n in ('compose.yaml', 'compose.yml',
                                                                                              'docker-compose.yaml', 'docker-compose.yml')]:
        try:
            with open(path, encoding='utf-8') as f:
                named = re.search(r'^name:\s*["\']?([\w.-]+)', f.read(), re.M)
        except OSError:
            continue
        if named:
            return named[1]
    return re.sub(r'[^a-z0-9_-]', '', os.path.basename(os.path.normpath(folder)).lower())


def terminal(words):
    """A terminal session's close: which one, and whose window it is when that can be read."""
    name, args = os.path.basename(words[0]), words[1:]
    targets = [v for o, v in zip(args, args[1:]) if o in ('-t', '-S')]
    if name == 'tmux' and 'kill-server' in args or name == 'screen' and not targets:
        return 'Every terminal session of that kind on this Dell closes, and whatever runs in them stops.'
    target = targets[0] if targets else 'the current one'
    owner = 'whose window it is cannot be told'
    if name == 'tmux' and targets:
        try:
            done = subprocess.run([TMUX, 'list-panes', '-s', '-t', target, '-F', '#{pane_pid}'], capture_output=True, text=True,
                                  timeout=10, stdin=subprocess.DEVNULL)
            pids = [int(p) for p in done.stdout.split()] if done.returncode == 0 else []
        except (OSError, subprocess.SubprocessError, ValueError):
            pids = []
        if pids:
            own = stopguard.Own(root=stopguard.claude_process(os.getppid()), session=os.environ.get(stopguard.SESSION_VARIABLE))
            owner = ("it is the asking agent's own" if all(own.is_own(p) for p in pids)
                     else 'it is not the asking agent\'s own: it may be your window or another agent\'s')
    return f'The terminal session {target} closes, and whatever runs in it stops; {owner}.'


if __name__ == '__main__':
    sys.exit(main())

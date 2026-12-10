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
import kf_compact  # noqa: E402
import ownerallow  # noqa: E402
import stopguard  # noqa: E402
import testbed  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = 'kf-ask-allow "<what you want to do and why, in plain words>" -- \'<the exact command>\''
SYSTEMD_RUN, DOCKER, TMUX = 'systemd-run', 'docker', 'tmux'
# The window's programs by their full paths: systemd starts it with its own PATH, never an agent's.
NOTIFY, ZENITY, GDBUS = '/usr/bin/notify-send', '/usr/bin/zenity', '/usr/bin/gdbus'
NOTICE_SECONDS = 30 * 60  # the notification waits this long for a click; then: no answer
WINDOW_SECONDS = 5 * 60  # the open window waits this long for a button; then: no answer
OPEN_SECONDS = NOTICE_SECONDS + WINDOW_SECONDS  # a request is open, and not put again, this long
TELL_SECONDS, TELL_EVERY, HOLD_EVERY = 2 * 60 * 60, 15, 2  # the owner's answer waits for the agent's empty input line this long
SUGGEST = 'Suggest another way…'
ALLOWED = 'From the owner: Allow ({short}). Run that exact command again now: it passes once, within {minutes} minutes.'
REFUSED = 'From the owner: Refuse ({short}). Do not run it another way; carry on with other work.'
SUGGESTED = 'From the owner, instead of {short}: {words}'
sleep = time.sleep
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
    if argv[:1] == ['window'] and len(argv) == 2:
        return window(argv[1])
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


# --- the owner's window (systemd runs `askallow.py window <request>`, never an agent)

def window(request_id):
    """Shows the owner the request: a notification, then on its click one window. Allow: the allowance, held while it may be
    used (ownerallow.py); Refuse, or no answer: nothing passes; Suggest another way...: the owner's words go to the agent."""
    path = ownerallow.place('asks', re.sub(r'[^\w.-]', '_', request_id) + '.json')
    try:
        with open(path, encoding='utf-8') as f:
            request = json.load(f)
    except (OSError, ValueError):
        return 1
    about = {'request': request['id'], 'session': request['session'], 'command': request['command']}
    short = ' '.join(request['command'].split())
    short = short if len(short) <= 80 else short[:77] + '...'
    try:
        answer, words = question(request) if notice(request) else ('no answer', '')
        if answer == 'allow':
            hold(request, ownerallow.grant(request['id'], request['session'], request['command']),
                 ALLOWED.format(short=short, minutes=stopguard.ALLOWED_MINUTES))
        elif answer == 'refuse':
            ownerallow.log('refused', **about)
            tell(request, REFUSED.format(short=short))
        elif answer == 'suggest' and words:
            ownerallow.log('suggested', words=words, **about)
            tell(request, SUGGESTED.format(short=short, words=words))
        else:
            ownerallow.log('no answer', **about)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return 0


def notice(request):
    """The notification on the Dell's screen: whether the owner clicked it within NOTICE_SECONDS."""
    name = request['who'].split(',')[0]
    reason = request['reason'] if len(request['reason']) <= 160 else request['reason'][:157] + '...'
    try:
        p = subprocess.Popen([NOTIFY, '--app-name=Codename: Kaiju', '--urgency=critical', '--icon=dialog-warning', '--print-id',
                              '--action=open=Open', 'An agent asks to run a command', f'{name}: {reason}\nClick to see it and answer.'],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True)
    except OSError:
        return False
    try:
        out, _ = p.communicate(timeout=NOTICE_SECONDS)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        shown = (out.split() or [''])[0]
        if shown.isdigit():  # take the notification away: a click on it would open nothing
            subprocess.run([GDBUS, 'call', '--session', '--dest', 'org.freedesktop.Notifications', '--object-path',
                            '/org/freedesktop/Notifications', '--method', 'org.freedesktop.Notifications.CloseNotification', shown],
                           capture_output=True, timeout=10, stdin=subprocess.DEVNULL, check=False)
        return False
    return 'open' in out.split()[1:]


def window_text(request):
    return '\n'.join((
        'An agent asks to run a command that the guard stopped.', '',
        'Who', request['who'], '',
        'What it wants to do, in its own words', request['reason'], '',
        'What this would affect (the guard wrote this, not the agent)', *(f'- {a}' for a in request['affects']), '',
        'The exact command', request['command'], '',
        f'Allow lets this exact command run once, from this agent only, within the next {stopguard.ALLOWED_MINUTES} minutes. '
        'Refuse, or no answer, lets nothing through.'))


def question(request):
    """The window: ('allow' | 'refuse' | 'suggest' | 'no answer', the owner's words for 'suggest')."""
    zenity = [ZENITY, '--title=Codename: Kaiju: an agent asks', '--width=760', f'--timeout={WINDOW_SECONDS}']
    try:
        done = subprocess.run([ZENITY, '--question', *zenity[1:], '--no-markup', f'--text={window_text(request)}', '--ok-label=Allow',
                               '--cancel-label=Refuse', f'--extra-button={SUGGEST}', '--default-cancel', '--icon=dialog-warning'],
                              capture_output=True, text=True, timeout=WINDOW_SECONDS + 10, stdin=subprocess.DEVNULL)
        if done.returncode == 0:
            return 'allow', ''
        if done.returncode == 1 and SUGGEST in done.stdout:
            name = request['who'].split(',')[0]
            said = subprocess.run([ZENITY, '--entry', *zenity[1:], f'--text=Your words go to {name} as an instruction from you, '
                                   f'instead of this command:\n{request["command"]}'],
                                  capture_output=True, text=True, timeout=WINDOW_SECONDS + 10, stdin=subprocess.DEVNULL)
            words = ' '.join(said.stdout.split()) if said.returncode == 0 else ''
            return ('suggest', words) if words else ('no answer', '')
        return ('refuse', '') if done.returncode == 1 else ('no answer', '')  # 5: its time ran out
    except (OSError, subprocess.SubprocessError):
        return 'no answer', ''


def hold(request, allowance, text):
    """Keeps the allowance while it may be used, telling the agent meanwhile; then takes it away if it is still there."""
    end, told, next_try = ownerallow.now() + ownerallow.ALLOWED_SECONDS, False, 0
    while ownerallow.now() < end and os.path.exists(allowance):
        if told is False and ownerallow.now() >= next_try:
            told, next_try = tell_once(request, text), ownerallow.now() + TELL_EVERY
        sleep(HOLD_EVERY)
    if os.path.exists(allowance):
        os.remove(allowance)
        ownerallow.log('not used', request=request['id'], session=request['session'], command=request['command'])


def tell(request, text):
    """Types the owner's answer into the agent's pane once its input line is empty, trying again for TELL_SECONDS."""
    end = ownerallow.now() + TELL_SECONDS
    while ownerallow.now() < end:
        told = tell_once(request, text)
        if told is not False:
            break
        sleep(TELL_EVERY)
    else:
        told = None
    if not told:
        ownerallow.log('not told', request=request['id'], session=request['session'], command=request['command'])


def tell_once(request, text):
    """True: typed and sent. False: not now (the agent is at work, or its input line holds text). None: never (its pane is gone
    or holds another agent)."""
    if not request.get('pane'):
        return None
    s = {'pane': request['pane'], 'session': request['session']}
    try:
        if kf_compact.status(s) not in ('idle', 'done'):
            return False
        kf_compact.line_free(s)
        kf_compact.herdr('pane', 'send-text', s['pane'], text)
        for _ in range(10):
            if kf_compact.squeezed(''.join(kf_compact.typed_now(s))) == kf_compact.squeezed(text):
                kf_compact.keys(s, 'enter')
                return True
            sleep(0.3)
        kf_compact.take_out(s, text)
        return False
    except kf_compact.Refused as e:
        return None if e.code == kf_compact.CODES['session'] else False


if __name__ == '__main__':
    sys.exit(main())

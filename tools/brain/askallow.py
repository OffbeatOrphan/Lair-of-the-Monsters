"""Asking the owner about a command the guard refused for their yes (owner, 2026-12-09). Nothing waits.

    python3 -I tools/brain/askallow.py ask "<what you want to do and why, in plain words>" -- '<the exact command>'

The guard (guard.py, stopguard.py) refuses at once a container's stop, a terminal session's close and a command whose name
is only known when it runs, and names this. Run by the agent from its own pane:
- sends nothing to the owner without a reason in plain words (at least three words, not the command again), nor for a
  command the guard lets through as it is or refuses whatever the owner says, nor for one already asked and still open;
- finds who asks from the processes above it, never from a variable on the agent's line: its pane is the HERDR_PANE_ID
  herdr gave the first of them that herdr's own program started, its session herdr's for that pane (and the call's own
  session must be that one); outside such a pane nothing is sent;
- judges the command as the guard does, as the asking session;
- writes the request (its session, pane, exact command, folder, the variables that change what it reaches, its reason) in
  the Allow place (ownerallow.py), logs it, has systemd start the owner's window (`askallow.py window <request>`, by full
  path, in its own unit, with systemd's own environment: none of the agent's) and returns at once. The agent carries on.
The window shows only a request that still matches its id's seal, and works out itself, never from the request's file:
who asks (herdr, the agent record) and what the command would affect (docker and tmux by full path, under the request's
variables), and the pane its answer goes to. It shows the owner a notification on the Dell's screen; clicking it opens one
window: who asks, what it wants to do in its own words, what this would affect, the exact command, and Allow, Refuse,
Suggest another way... (window()). On Allow it writes the Allow and holds it open while it may be used (ownerallow.py).

Known limits (of this and ownerallow.py; a guardrail, not a sandbox). Agents run as the owner's own user, so a program an
agent runs from a file, which the guard does not read, can do what the owner's own programs can:
- write in the Allow place (a file there passes nothing by itself), and start, through systemd itself, a process in the
  unit the guard looks for;
- edit this repo's own code in any checkout (askallow.py, ownerallow.py, guard.py), or add a worktree with code of its own:
  the window believed is any checkout's `tools/brain/askallow.py`, so an edited copy could write and hold an Allow with no
  owner's click (the Edit or Write tool changing the guard is a known limit of stopguard.py too);
- replace a program in the owner's own folders, such as `~/.local/bin/herdr`, which says who asks and types the answer;
- start a herdr server of its own: a pane that server starts counts as an agent's pane;
- change systemd's own environment (`systemctl --user set-environment DISPLAY=...`) so the window shows on another screen,
  where a desktop tool (`xdotool`, `ydotool`) could press Allow; on the Dell's own screen too, while the window shows.
And, whatever the agent means:
- the folder and the variables bound to an Allow are those askallow.py saw; the guard compares them with its own
  environment (Claude Code's). A variable the shell's start-up files set for the agent's commands is not in it: the Allow
  then never passes (the safe side), and a variable they set the same way for both is not seen by either;
- what the window reads to say what a command affects (a compose file's `name:`, a container's labels, the Docker settings
  in `~/.docker`) is read when the window shows; a change before the command runs, within the 10 minutes, is not seen;
- the reason is the agent's own words, shown as such;
- a command of any length is shown whole: no limit (the owner's question, open).

    python3 -I -m unittest discover -s tools/brain -p 'test_askallow.py'
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import checkwatch  # noqa: E402
import guard  # noqa: E402
import herdr_pane  # noqa: E402
import ownerallow  # noqa: E402
import stopguard  # noqa: E402
import testbed  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
USAGE = 'python3 -I tools/brain/askallow.py ask "<what you want to do and why, in plain words>" -- \'<the exact command>\''
# The programs by their full paths, never one an agent puts first on its PATH.
SYSTEMD_RUN, DOCKER, TMUX = '/usr/bin/systemd-run', '/usr/bin/docker', '/usr/bin/tmux'
HERDR = '~/.local/bin/herdr'  # the owner's herdr: its server starts every agent's pane
PROC = '/proc'
caller = os.getppid  # the process that ran askallow.py: the agent's Bash call
NOTIFY, ZENITY, GDBUS = '/usr/bin/python3', '/usr/bin/zenity', '/usr/bin/gdbus'  # why not notify-send: powerswitch.show()
NOTICE_SECONDS = 30 * 60  # the notification waits this long for a click; then: no answer
WINDOW_SECONDS = 5 * 60  # the open window waits this long for a button; then: no answer
OPEN_SECONDS = NOTICE_SECONDS + WINDOW_SECONDS  # a request is open, and not put again, this long
TELL_SECONDS, TELL_EVERY, HOLD_EVERY = 2 * 60 * 60, 15, 2  # the owner's answer waits for the agent's empty input line this long
SUGGEST = 'Suggest another way…'
ALLOWED = 'From the owner: Allow ({short}). Run that exact command again now: it passes once, within {minutes} minutes.'
REFUSED = 'From the owner: Refuse ({short}). Do not run it another way; carry on with other work.'
SUGGESTED = 'From the owner, instead of {short}: {words}'
sleep = time.sleep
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
    """Puts the question to the owner and returns at once. 0: asked (or nothing to ask), 2: not sent, 1: no window."""
    if '--' not in args or not args[args.index('--') + 1:]:
        print(f'Give what you want to do and why, then the exact command: {USAGE}. {NOT_SENT}')
        return 2
    at = args.index('--')
    reason, rest = ' '.join(args[:at]).strip(), args[at + 1:]
    command = rest[0] if len(rest) == 1 else ' '.join(rest)
    if len(re.findall(r'[^\W\d_]{2,}', reason)) < 3 or reason == command.strip():
        print(f'Say in plain words what you want to do and why, at least a short sentence: {USAGE}. {NOT_SENT}')
        return 2
    pane = asking_pane(caller())
    session = next((p['session'] for p in stopguard.Own.herdr() or [] if pane and p['pane_id'] == pane), None)
    if not session:
        print(f"This is not run from an agent's own pane in herdr, so the guard cannot tell who asks. {NOT_SENT}")
        return 2
    if session != os.environ.get(stopguard.SESSION_VARIABLE):
        print(f"This call's session is not the one in the pane it runs in. {NOT_SENT}")
        return 2
    own = stopguard.Own(root=stopguard.claude_process(caller(), PROC), session=session, pane=pane)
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
    request = {'id': ownerallow.request_id(session, command, cwd, os.environ), 'session': session, 'pane': pane, 'command': command,
               'reason': reason, 'cwd': cwd, 'env': ownerallow.reach(os.environ), 'asked': ownerallow.now()}
    path = ownerallow.place('asks', ownerallow.file_name(request['id']))
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(request, f, indent=1)
    started = start_window(request['id'])
    if started is not True:
        os.remove(path)
        ownerallow.log('not sent', request=request['id'], session=session, command=command, why=started)
        print(f"The owner's window could not be shown ({started}). {NOT_SENT} Tell your lead.")
        return 1
    ownerallow.log('asked', reason=reason, cwd=cwd, env=request['env'], **ownerallow.about(request))
    print(f"Asked the owner: a notification is on the Dell's screen. Nothing waits for it: carry on with other work. Their "
          f'answer comes to this pane as a message. If they allow it, run the exact command again, once, within '
          f'{stopguard.ALLOWED_MINUTES} minutes of their answer.')
    return 0


def requests():
    """The open requests' files, as read."""
    return [request for _, request in ownerallow.files(ownerallow.place('asks'))]


def start_window(request):
    """Has systemd start the owner's window for `request`, outside the agent's session: True, or why not."""
    try:  # the window runs with systemd's own environment (the Dell's screen), none of the agent's
        done = subprocess.run([SYSTEMD_RUN, '--user', '--collect', '--quiet', f'--unit={ownerallow.UNIT.format(request)}',
                               sys.executable, '-I', os.path.join(HERE, 'askallow.py'), 'window', request],
                              capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return type(e).__name__
    return True if done.returncode == 0 else (done.stderr.strip().splitlines() or [f'exit {done.returncode}'])[-1]


def asking_pane(pid):
    """The herdr pane the process `pid` runs in: the HERDR_PANE_ID herdr gave the first of its parents that herdr's own
    program started (a variable an agent sets on its line is not believed). None outside herdr."""
    own, seen, herdr = stopguard.Own(proc=PROC), set(), program_of(os.path.expanduser(HERDR))
    while pid and pid > 1 and pid not in seen:
        seen.add(pid)
        parent = own.parent(pid)
        if parent and program_of(os.path.join(PROC, str(parent), 'exe')) == herdr:
            try:
                with open(os.path.join(PROC, str(pid), 'environ'), 'rb') as f:
                    found = [v.partition(b'=')[2].decode() for v in f.read().split(b'\0') if v.startswith(b'HERDR_PANE_ID=')]
            except OSError:
                return None
            return found[0] if found else None
        pid = parent
    return None


def program_of(path):
    """The program a link (/proc's `exe`) or path names, its links followed; a program replaced since it started counts."""
    try:
        path = os.readlink(path) if os.path.islink(path) else path
    except OSError:
        return None
    return os.path.realpath(path.removesuffix(' (deleted)'))


def who(session):
    """(the agent's name or None, who asks in plain words, its herdr pane or None): its name, its ticket or job and its lead
    (the agent record, herdr's names), found by its session."""
    panes = stopguard.Own.herdr() or []
    mine = next((p for p in panes if session and p['session'] == session), None)
    name, pane = mine and mine.get('name'), mine and mine['pane_id']
    if not name:
        return None, 'an agent with no name on record' if mine else 'an agent whose window cannot be found', pane
    record = read_record(name)
    if not record:
        return name, f'{name}, a lead: a session you started, with no lead above it', pane
    if record.get('ticket'):
        job = f"ticket #{record['ticket']}"
    elif record.get('report'):
        job = 'the job ' + os.path.basename(os.path.dirname(record['report']))
    else:
        job = 'no ticket or job on record'
    lead = next((p.get('name') for p in panes if record.get('lead') and p['session'] == record['lead']), None)
    return name, f'{name}, working on {job}, ' + (f'started by the lead {lead}' if lead else 'started by a lead that is no longer open'), pane


def read_record(name):
    try:
        with open(os.path.join(os.path.expanduser(stopguard.RECORDS), re.sub(r'[^A-Za-z0-9._-]', '_', name) + '.json'), encoding='utf-8') as f:
            record = json.load(f)
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def affects(asks, cwd, env, own):
    """What the commands that need the owner's yes would affect, one sentence each (never the agent's words)."""
    out = []
    for kind, words, remote in asks:
        if kind == 'unseen':
            out.append(UNSEEN)
        elif remote:
            out.append(('A container' if kind == 'container' else 'A terminal session') + ' on another machine, not this Dell: '
                       'the guard cannot tell whose it is.')
        elif kind == 'container':
            out += container(words, cwd, env)
        else:
            out.append(terminal(words, env, own))
    return list(dict.fromkeys(out))


def container(words, cwd, env):
    name, args = os.path.basename(words[0]), words[1:]
    rest = stopguard.after_options(args, stopguard.DOCKER_VALUES)
    if name in stopguard.COMPOSES or rest[:1] == ['compose']:
        compose_args = args if name in stopguard.COMPOSES else rest[1:]
        project = compose_project(compose_args, cwd, env)
        return [whose(project, f"all of {project}'s containers")]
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
        project = label(n, env)
        if project is None:
            out.append(f'{n}: no container of that name is on this Dell, so the guard cannot tell whose it is.')
        else:
            out.append(whose(project, n))
    return out or ['A container the guard cannot name.']


def whose(project, shown):
    if project in checkwatch.EVERYDAY_PROJECTS:
        part = 'AltMount of the everyday Codename: Kaiju' if 'altmount' in shown.lower() else 'The everyday Codename: Kaiju'
        return f'{part} ({shown}): {TV}'
    if project == testbed.PROJECT:
        return f'A test copy ({shown}): {TEST}'
    return f'{shown}: neither the everyday Codename: Kaiju nor a test copy; the guard cannot tell what else stops with it.'


def run_env(env):
    """The window's own environment with the request's variables that change what a command reaches (ownerallow.REACH)."""
    return {**{k: v for k, v in os.environ.items() if k not in ownerallow.REACH}, **ownerallow.reach(env)}


def label(name, env):
    """The compose project of the container `name` on this Dell ('' for none), or None when there is no such container."""
    try:
        done = subprocess.run([DOCKER, 'inspect', '--format', '{{index .Config.Labels "com.docker.compose.project"}}', name],
                              capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL, env=run_env(env))
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def compose_project(args, cwd, env):
    """The compose project `docker compose <args>` works on, run from `cwd`: `-p`, the environment, the file's `name:`, its folder."""
    given = [v for o, v in zip(args, args[1:]) if o in ('-p', '--project-name')]
    given += [a.partition('=')[2] for a in args if a.startswith('--project-name=')]
    if given:
        return given[0]
    if env.get('COMPOSE_PROJECT_NAME'):
        return env['COMPOSE_PROJECT_NAME']
    files = [v for o, v in zip(args, args[1:]) if o in ('-f', '--file')] + [a.partition('=')[2] for a in args if a.startswith('--file=')]
    files = files or [f for f in (env.get('COMPOSE_FILE') or '').split(os.pathsep) if f]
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


def terminal(words, env, own):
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
                                  timeout=10, stdin=subprocess.DEVNULL, env=run_env(env))
            pids = [int(p) for p in done.stdout.split()] if done.returncode == 0 else []
        except (OSError, subprocess.SubprocessError, ValueError):
            pids = []
        if pids:
            owner = ("it is the asking agent's own" if all(own.is_own(p) for p in pids)
                     else 'it is not the asking agent\'s own: it may be your window or another agent\'s')
    return f'The terminal session {target} closes, and whatever runs in it stops; {owner}.'


# --- the owner's window (systemd runs `askallow.py window <request>`, never an agent)

def window(request_id):
    """Shows the owner the request: a notification, then on its click one window. Allow: an Allow for it, held while it may be
    used (ownerallow.py); Refuse, or no answer: nothing passes; Suggest another way...: the owner's words go to the agent."""
    path = ownerallow.place('asks', ownerallow.file_name(request_id))
    try:
        with open(path, encoding='utf-8') as f:
            request = json.load(f)
    except (OSError, ValueError):
        return 1
    request = request if isinstance(request, dict) else {}
    about = ownerallow.about(request)
    if request.get('id') != request_id or not ownerallow.sealed(request):
        ownerallow.log('not shown', why='the request was changed after it was asked', **about)  # what the owner would see is not what was asked
        os.remove(path)
        return 1
    os.environ['HERDR_BIN_PATH'] = os.path.expanduser(HERDR)  # the owner's herdr, never one an agent names
    request = shown(request)
    if request is None:
        ownerallow.log('not shown', why='the guard no longer asks the owner about this command', **about)
        os.remove(path)
        return 1
    short = ' '.join(request['command'].split())
    short = short if len(short) <= 80 else short[:77] + '...'
    try:
        try:
            clicked = notice(request)
        except OSError as e:
            ownerallow.log('not shown', why=e.strerror, **about)
            return 1
        answer, words = question(request) if clicked else ('no answer', '')
        if answer == 'allow':
            allow, holding = ownerallow.grant(request)
            with holding:  # held open: the guard believes the Allow only while this process holds it
                hold(request, allow, ALLOWED.format(short=short, minutes=stopguard.ALLOWED_MINUTES))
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


def shown(request):
    """The request as the window shows it: who asks and what it would affect worked out here, from its session, command,
    folder and variables (never what the request's file says), and the pane the owner's answer goes to. None when the guard
    no longer asks the owner about it."""
    own = stopguard.Own(root=None, session=request['session'])
    refused, stop = guard.asked(request['command'], request['cwd'], own)
    if refused or not stop.asks:
        return None
    name, said, pane = who(request['session'])
    return {**request, 'name': name, 'who': said, 'pane': pane,
            'affects': affects(stop.asks, request['cwd'], request.get('env') or {}, own)}


def notice(request):
    """The notification on the Dell's screen: whether the owner clicked it within NOTICE_SECONDS. OSError with the reason when it can't be shown."""
    name = request['name'] or 'An agent'
    reason = request['reason'] if len(request['reason']) <= 160 else request['reason'][:157] + '...'
    try:
        p = subprocess.Popen([NOTIFY, '-I', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'powerswitch.py'), 'notice',
                              'An agent asks to run a command', f'{name}: {reason}\nClick to see it and answer.'],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True)
    except OSError as e:
        raise OSError(e.errno, f'the notice could not be started: {e.strerror}') from e
    try:
        out, err = p.communicate(timeout=NOTICE_SECONDS)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        shown = (out.split() or [''])[0]
        if shown.isdigit():  # take the notification away: a click on it would open nothing
            subprocess.run([GDBUS, 'call', '--session', '--dest', 'org.freedesktop.Notifications', '--object-path',
                            '/org/freedesktop/Notifications', '--method', 'org.freedesktop.Notifications.CloseNotification', shown],
                           capture_output=True, timeout=10, stdin=subprocess.DEVNULL, check=False)
        return False
    if p.returncode:
        raise OSError(p.returncode, f"the notice ended with {p.returncode}: {(err.strip().splitlines() or ['no reason given'])[-1]}")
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
            name = request['name'] or 'the agent'
            said = subprocess.run([ZENITY, '--entry', *zenity[1:], f'--text=Your words go to {name} as an instruction from you, '
                                   f'instead of this command:\n{request["command"]}'],
                                  capture_output=True, text=True, timeout=WINDOW_SECONDS + 10, stdin=subprocess.DEVNULL)
            words = ' '.join(said.stdout.split()) if said.returncode == 0 else ''
            return ('suggest', words) if words else ('no answer', '')
        return ('refuse', '') if done.returncode == 1 else ('no answer', '')  # 5: its time ran out
    except (OSError, subprocess.SubprocessError):
        return 'no answer', ''


def hold(request, allow, text):
    """Keeps the Allow while it may be used, telling the agent meanwhile; then takes it away if it is still there."""
    end, told, next_try = ownerallow.now() + ownerallow.ALLOWED_SECONDS, False, 0
    while ownerallow.now() < end and os.path.exists(allow):
        if told is False and ownerallow.now() >= next_try:
            told, next_try = tell_once(request, text), ownerallow.now() + TELL_EVERY
        sleep(HOLD_EVERY)
    if os.path.exists(allow):
        os.remove(allow)
        ownerallow.log('not used', **ownerallow.about(request))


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
        ownerallow.log('not told', **ownerallow.about(request))


def tell_once(request, text):
    """True: typed and sent. False: not now (the agent is at work, or its input line holds text). None: never (its pane is gone
    or holds another agent)."""
    if not request.get('pane'):
        return None
    s = {'pane': request['pane'], 'session': request['session']}
    try:
        if herdr_pane.status(s) not in ('idle', 'done'):
            return False
        herdr_pane.line_free(s)
        herdr_pane.herdr('pane', 'send-text', s['pane'], text)
        for _ in range(10):
            if herdr_pane.squeezed(''.join(herdr_pane.typed_now(s))) == herdr_pane.squeezed(text):
                herdr_pane.keys(s, 'enter')
                return True
            sleep(0.3)
        herdr_pane.take_out(s, text)
        return False
    except herdr_pane.Refused as e:
        return None if e.code == herdr_pane.CODES['session'] else False


if __name__ == '__main__':
    sys.exit(main())

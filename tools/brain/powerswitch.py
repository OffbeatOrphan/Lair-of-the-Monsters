"""Power Test's switch, and the one window in which the owner answers: `off`, the yes to a list, letting a line in (#885).

    powertest            which it is: off and since when, on, or on because the switch is missing or can't be read
    powertest off        asks the owner in a window; only their Allow there turns it off
    powertest on         turns it on; asks nothing

The owner types `/powertest`, `/powertest on` or `/powertest off` in a session: the UserPromptSubmit hook in
`.claude/settings.json` runs `powertest typed` with the message on stdin, and what the switch says is shown to them without
a model turn (typed()). Without Claude Code: `powertest` in a terminal.

This file stands alone: Python's own modules only, nothing of ours, so a broken guard or a broken Power Test can't break the
way to turn it off. `python3 -I` keeps files lying beside it out too.

The window runs as systemd starts it (`powerswitch.py window <request>`), in its own unit with systemd's own environment:
none of the asker's. Its process, never the asker's, writes the answer down, and only what it showed. So the answer holds
when the asker is gone by then (Esc in the session, a closed terminal).

Kept under PLACE, where the guard lets no agent write (ownerallow.py):
- `switch.jsonl`: one line each time it was turned, `{"at": "2026-12-11T23:05:00Z", "on": false}`; the last one counts;
- `yes/<ticket>-<branch>.jsonl`: one line for each yes (`kind` `yes`) or line let in (`let-in`), with the parts shown;
- `asks/`: the questions and answers on their way. An answer nobody fetched stays there.

Missing or unreadable means on. By hand, when no window can come: the owner writes that line themselves (by_hand()).
Known limit, as askallow.py's: a guardrail against forgetting, no sandbox; agents run as the owner's own user.

    python3 -I -m unittest discover -s tools/brain -p 'test_powerswitch*.py'
"""
import datetime
import json
import os
import re
import subprocess
import sys
import time
import uuid

PLACE = '~/.local/share/kf-run/owner-allowed/powertest'
# The programs by their full paths, never one an agent puts first on its PATH, and not to be set by a variable.
SYSTEMD_RUN, NOTIFY, ZENITY, GDBUS = '/usr/bin/systemd-run', '/usr/bin/notify-send', '/usr/bin/zenity', '/usr/bin/gdbus'
PYTHON = '/usr/bin/python3'
NOTICE_SECONDS = 30 * 60  # the notice waits this long for a click; then: no answer
OFF_SECONDS = 10 * 60  # the window for `off` waits this long; with the notice it stays under the hook's time limit (settings.json)
LIST_SECONDS = 4 * 60 * 60  # the window with a list: time to read it and to be called away
TITLE = 'Codename: Kaiju: Power Test'
CHANGE = 'Type a change…'
KINDS = {'off': 'Turn Power Test off?', 'yes': 'A list waits for your yes', 'let-in': 'A line that was not checked'}
USAGE = 'Type `/powertest`, `/powertest on` or `/powertest off`.'
now, sleep = time.time, time.sleep


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv == ['typed']:
        return typed()
    if argv[:1] == ['window'] and len(argv) == 2:
        return window(argv[1])
    print(answer(argv))
    return 0


def typed():
    """The hook on what the owner types: for `/powertest`, with `on`, `off` or nothing after it, does it and prints the hook
    answer that shows them what the switch says and starts no turn; for everything else prints nothing."""
    try:
        said = re.fullmatch(r'/powertest(?: (on|off))?', json.load(sys.stdin)['prompt'].strip())
    except (ValueError, KeyError, TypeError, AttributeError):
        return 0
    if said:
        print(json.dumps({'decision': 'block', 'reason': answer([said[1]] if said[1] else []),
                          'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'suppressOriginalPrompt': True}}))
    return 0


def answer(argv):
    """Does what was asked; the words for the owner. The last line is what the switch says afterwards, read back from it."""
    if argv not in ([], ['on'], ['off']):
        return f'{USAGE}\n{says()}.'
    if not argv or turned(argv == ['on']):
        return f'{says()}.'
    hint = ''
    if argv == ['on']:
        why = turn(True)
    else:
        got = ask('off')
        why = '' if got['answer'] == 'yes' else got['why']
        hint = f'{by_hand()}\n' if got['answer'] == 'failed' else ''
    if not turned(argv == ['on']):
        return f"{hint}{says()}; nothing changed, because {why or 'the switch does not hold what was written'}."
    return f'{says()}.'


# --- the switch

def place(*parts):
    return os.path.join(os.path.expanduser(PLACE), *parts)


def stamp(seconds):
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def moment(text):
    """The time `text` gives, as GitHub and stamp() write it. ValueError or TypeError when it gives none, or no zone."""
    at = datetime.datetime.fromisoformat(text)
    if at.tzinfo is None:
        raise ValueError('a time without its zone')
    return at


def entry(line):
    """One line of the switch. ValueError, KeyError or TypeError when it is none."""
    one = json.loads(line)
    if not isinstance(one, dict) or not isinstance(one['on'], bool):
        raise ValueError('no entry of the switch')
    moment(one['at'])
    return one


def entries():
    """Every line of the switch. FileNotFoundError: missing; another OSError, or what entry() raises: can't be read."""
    with open(place('switch.jsonl'), encoding='utf-8') as f:
        text = f.read()
    if not text.endswith('\n'):  # empty, or cut off in its last line
        raise ValueError('cut off')
    return [entry(line) for line in text.splitlines()]


def state():
    """{'on', 'since' (as stamp() writes it, or None), 'why' ('', 'missing' or 'broken')}. Missing or broken is on."""
    try:
        last = entries()[-1]
    except FileNotFoundError:
        return {'on': True, 'since': None, 'why': 'missing'}
    except (OSError, ValueError, KeyError, TypeError):
        return {'on': True, 'since': None, 'why': 'broken'}
    return {'on': last['on'], 'since': last['at'], 'why': ''}


def was_off(when):
    """Whether it was off at `when`, as GitHub gives a time; before its first line Power Test wasn't there yet, so True.
    None: can't tell."""
    try:
        at, found = moment(when), entries()
    except (OSError, ValueError, KeyError, TypeError):
        return None
    off = True
    for one in found:
        if moment(one['at']) <= at:
            off = not one['on']
    return off


def turned(on):
    """Whether the switch can be read and is `on`."""
    s = state()
    return s['on'] is on and not s['why']


def says():
    """What the switch says, in plain words, without the full stop."""
    s = state()
    if s['why']:
        return 'Power Test is on: ' + ('its switch is missing' if s['why'] == 'missing' else "its switch can't be read")
    if s['on']:
        return 'Power Test is on'
    at = moment(s['since'])
    try:
        from zoneinfo import ZoneInfo
        at = at.astimezone(ZoneInfo('America/Chicago'))
    except Exception:  # no time zone data: this computer's own time
        at = at.astimezone()
    return f'Power Test is off since {at:%A, %B} {at.day}, {at:%I:%M %p}'.replace(', 0', ', ')


def turn(on):
    """Writes the switch, whatever state its file is in; '' or why it could not be written."""
    if turned(on):
        return ''
    path = place('switch.jsonl')
    try:
        old = None
        if state()['why'] == 'broken':
            old = rescued(path)
            os.rename(path, f'{path}.broken-{uuid.uuid4().hex[:8]}')
        add(path, {'at': stamp(now()), 'on': on}, old)
    except OSError as e:
        return unwritten(e)
    return ''


def rescued(path):
    """The lines of a broken switch that can be read. What a lost line said can't be told, so from the line before it on it
    counts as on (was_off())."""
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            lines = f.read().splitlines()
    except OSError:
        return ''
    good = []
    for line in lines:
        try:
            good.append(entry(line))
        except (ValueError, KeyError, TypeError):
            good += [{'at': good[-1]['at'], 'on': True}] if good else []
    return ''.join(json.dumps(one) + '\n' for one in good)


def add(path, line, old=None):
    """Puts one line under the file's others (or under `old`). The file is written anew beside it and then exchanged, so it is
    never cut off."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    if old is None:
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                old = f.read()
        except FileNotFoundError:
            old = ''
    new = f'{path}.{uuid.uuid4().hex[:8]}.new'
    try:
        with open(new, 'w', encoding='utf-8') as f:
            f.write(old + ('' if old.endswith('\n') or not old else '\n') + json.dumps(line) + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.replace(new, path)
    finally:
        if os.path.exists(new):
            os.remove(new)


def unwritten(error):
    return f'it could not be written ({error.strerror or type(error).__name__}: {error.filename or place()})'


def by_hand():
    """What the owner types in a terminal of their own when no window can come, or the place can't be written."""
    line = json.dumps({'at': stamp(now()), 'on': False})
    return ('To turn it off without the window, type this in a terminal window of your own (agents are kept from it):\n'
            f"mkdir -p {PLACE}; chmod -R u+rwX {PLACE}; echo '{line}' {'>' if state()['why'] else '>>'} {PLACE}/switch.jsonl")


# --- asking the owner

def ask(kind, ticket=None, branch=None, title='', parts=(), open=()):
    """Asks the owner in the window and waits until it is done: {'answer', 'why', 'words', 'lines', 'at'}.
    `kind`: `off`, `yes` (to a list) or `let-in` (a line that was not checked). `parts`: what they see, `{'id', 'says'}` each,
    and `was` for a change. `open`: what is still unsolved, in words.
    `answer`: `yes`; `refused`; `no answer`; `change` (their `words`, for which `lines`); `failed` (anything else: nothing was
    answered, or it could not be kept). `at`: when they were asked."""
    request = f'{time.strftime("%Y%m%d-%H%M%S", time.gmtime(now()))}-{uuid.uuid4().hex[:12]}'
    got = {'answer': 'failed', 'why': '', 'words': '', 'lines': '', 'at': stamp(now())}
    question, answered = place('asks', f'{request}.json'), place('asks', f'{request}.answer.json')
    try:
        os.makedirs(place('asks'), mode=0o700, exist_ok=True)
        save(question, {'kind': kind, 'ticket': ticket, 'branch': branch, 'title': title, 'parts': list(parts), 'open': list(open)})
    except OSError as e:
        return {**got, 'why': unwritten(e)}
    try:
        done = subprocess.run([SYSTEMD_RUN, '--user', '--collect', '--quiet', '--wait', f'--unit=powertest-{request}',
                               PYTHON, '-I', os.path.abspath(__file__), 'window', request], capture_output=True, text=True,
                              errors='replace', stdin=subprocess.DEVNULL, timeout=NOTICE_SECONDS + limit(kind) + 60)
        why = (done.stderr.strip().splitlines() or [f'it ended with {done.returncode}'])[-1]
    except (OSError, subprocess.SubprocessError) as e:
        why = type(e).__name__
    try:
        return {**got, **load(answered)}
    except (OSError, ValueError, TypeError):
        return {**got, 'why': f'the window did not come ({why})'}
    finally:
        for path in question, answered:
            if os.path.exists(path):
                os.remove(path)


def limit(kind):
    return OFF_SECONDS if kind == 'off' else LIST_SECONDS


def save(path, what):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(what, f)


def load(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


# --- the owner's window (systemd runs `powerswitch.py window <request>`)

def window(request):
    """Shows the owner the request, writes down what they answered, and leaves the answer for ask()."""
    name = os.path.basename(request)
    try:
        asked = load(place('asks', f'{name}.json'))
    except (OSError, ValueError):
        return 1
    try:
        got = shown(asked)
        if got['answer'] == 'yes':
            why = turn(False) if asked['kind'] == 'off' else keep(asked)
            got = {'answer': 'failed', 'why': why} if why else got
    except Exception as e:  # whatever it is, it is no yes, and ask() is told
        got = {'answer': 'failed', 'why': f'the window broke ({type(e).__name__}: {e})'}
    save(place('asks', f'{name}.answer.json'), got)
    return 0


def keep(asked):
    """Writes down the owner's yes with exactly what the window showed; '' or why it could not be."""
    name = f"{asked['ticket']}-{asked['branch']}.jsonl".replace('/', '-')
    try:
        add(place('yes', name), {'at': stamp(now()), 'kind': asked['kind'], 'parts': asked['parts'], 'open': asked['open']})
    except OSError as e:
        return unwritten(e)
    return ''


def shown(asked):
    """The notice, then on its click the window: {'answer', 'why'}, for a change `words` and `lines` too."""
    kind = asked['kind']
    about = KINDS[kind] if kind == 'off' else f"Ticket #{asked['ticket']}: {asked['title']}"
    try:
        clicked = notice(KINDS[kind], about)
        if not clicked:
            return nobody('the notice was not clicked')
        done = zenity(kind, *(off_window() if kind == 'off' else list_window(asked)))
        if 'Failed to open display' in done.stderr:  # it ends with 1 then, as a refusal does (zenity 4.2.1)
            raise OSError(1, 'no screen to show it on', ZENITY)
        if done.returncode == 1 and CHANGE in done.stdout:
            return change(kind)
    except subprocess.TimeoutExpired:
        return nobody('the window was left open')
    except OSError as e:
        return {'answer': 'failed', 'why': f'the window did not come ({e.strerror}: {e.filename})'}
    if done.returncode == 0:
        return {'answer': 'yes', 'why': ''}
    if done.returncode == 1:
        return {'answer': 'refused', 'why': 'you refused it, or closed the window'}
    if done.returncode == 5:
        return nobody('the window was left open')
    return {'answer': 'failed', 'why': f'the window broke (it ended with {done.returncode})'}


def nobody(why):
    return {'answer': 'no answer', 'why': f'there was no answer: {why}'}


def notice(summary, about):
    """The notice on the owner's screen: whether they clicked it within NOTICE_SECONDS."""
    with subprocess.Popen([NOTIFY, '--app-name=Codename: Kaiju', '--urgency=critical', '--icon=dialog-question', '--print-id',
                           '--action=open=Open', f'Power Test: {summary}', f'{about}\nClick to see it and answer.'],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, text=True) as p:
        try:
            out, _ = p.communicate(timeout=NOTICE_SECONDS)
        except subprocess.TimeoutExpired as e:
            p.kill()
            take_away(e.output)
            return False
    if p.returncode:
        raise OSError(p.returncode, f'the notice ended with {p.returncode}', NOTIFY)
    return 'open' in out.split()


def take_away(printed):
    """Takes a notice nobody clicked off the screen: a click on it would open nothing."""
    shown_as = re.match(rb'\d+', printed if isinstance(printed, bytes) else (printed or '').encode())
    if shown_as:
        try:
            subprocess.run([GDBUS, 'call', '--session', '--dest', 'org.freedesktop.Notifications', '--object-path',
                            '/org/freedesktop/Notifications', '--method', 'org.freedesktop.Notifications.CloseNotification',
                            shown_as[0].decode()], capture_output=True, timeout=10, stdin=subprocess.DEVNULL, check=False)
        except (OSError, subprocess.SubprocessError):
            pass


def zenity(kind, options, text=''):
    return subprocess.run([ZENITY, f'--title={TITLE}', f'--timeout={limit(kind)}', *options], input=text, capture_output=True,
                          text=True, encoding='utf-8', errors='replace', timeout=limit(kind) + 10)


def off_window():
    return (['--question', '--no-markup', '--width=620', '--icon=dialog-warning', '--ok-label=Allow', '--cancel-label=Refuse',
             '--default-cancel', '--text=Turn Power Test off?\n\n'
             'While it is off, a build can start and a change can go in without a list, its tests or your yes. What is opened '
             'in that time is marked "without Power Test" for good.\n\n'
             'You turn it on again with /powertest on.\n\n'
             'If you did not ask for this yourself, press Refuse.'],)


def list_window(asked):
    return (['--text-info', '--width=900', '--height=800', '--checkbox=I have read it to the end',
             f"--ok-label={'Yes' if asked['kind'] == 'yes' else 'Let it in'}", '--cancel-label=No', f'--extra-button={CHANGE}'],
            list_text(asked))


def list_text(asked):
    """What the window shows: the ticket, what is unsolved, then the parts; a changed one as it was and as it is now."""
    text = [f"Ticket #{asked['ticket']}: {asked['title']}"]
    if asked['kind'] == 'let-in':
        text.append('NOT CHECKED. No test has shown what stands below. "Let it in" lets it go in all the same, and it is shown '
                    'as not checked.')
    if asked['open']:
        text += ['STILL UNSOLVED', *asked['open']]
    if asked['open'] or asked['kind'] == 'let-in':
        text.append('-' * 60)
    for part in asked['parts']:
        if 'was' in part:
            text.append(f"As it was:\n{part['was'] or '(not there)'}\n\nAs it is now:\n{part['says'] or '(taken out)'}\n")
        else:
            text.append(part['says'])
    return '\n\n'.join(text) + '\n'


def change(kind):
    """The owner types a change: their words and for which lines. No words: no answer."""
    mark = '\x1f'  # between the fields: no sign the owner types
    done = zenity(kind, ['--forms', '--width=700', '--text=What should change? Your words go to the agent that asked.',
                         '--add-entry=For which lines', '--add-multiline-entry=The change', f'--separator={mark}'])
    lines, _, words = done.stdout.strip('\n').partition(mark)
    if done.returncode or not words.strip():
        return nobody('no change was typed')
    return {'answer': 'change', 'why': '', 'words': words.strip(), 'lines': lines.strip()}


if __name__ == '__main__':
    sys.exit(main())

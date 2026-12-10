"""Trample (#840): finished pull requests wait in a line until the owner says go; then the whole line is tested at once,
on the test machine only, and every change that passed is merged. Off by default; with it off, kf-merge is unchanged.

    kf-merge trample           off: turns it on. On: what is waiting, and every test slot on both machines
    kf-merge trample go        tests the whole line and merges in order each change that passed (in the background)
    kf-merge trample off       turns it off; what is waiting is merged the usual way, one at a time (in the background)
    kf-merge trample silent    no pop-ups (the sidebar line stays)
    kf-merge trample stomp     the pop-ups again
    kf-merge <pr>              while it is on: the pull request joins the line (exit 3), once kf-merge's own look at it
                               (kf_merge.ready) finds nothing against it

Each time a change joins or leaves the line, the line in herdr's sidebar says how many wait ("⏸ 3 waiting to merge",
the token `trample` on the pane that turned it on; gone when the line is empty), and a quiet pop-up says which change
(no sound; it goes away by itself), unless `silent`. The state is STATE; its edits take turns by LOCK.
"""
import fcntl
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import kf_merge  # noqa: E402

STATE = os.path.join(kf_merge.STATE, 'trample.json')
LOCK = os.path.join(kf_merge.STATE, 'trample.lock')
POPUP_MS = 8000  # how long a pop-up shows before it goes by itself
WAITING = 3  # kf-merge's exit code for a pull request that joined the line


def load():
    """The state: on, silent, the sidebar's pane, the line (oldest first)."""
    try:
        with open(STATE) as f:
            state = json.load(f)
    except FileNotFoundError:
        state = {}
    return {'on': False, 'silent': False, 'pane': None, 'line': [], **state}


def save(state):
    os.makedirs(kf_merge.STATE, exist_ok=True)
    new = STATE + '.new'
    with open(new, 'w') as f:
        json.dump(state, f, indent=1)
    os.replace(new, STATE)


class Edit:
    """The state, read and written back under LOCK: `with Edit() as state: ...`."""
    def __enter__(self):
        os.makedirs(kf_merge.STATE, exist_ok=True)
        self.lock = open(LOCK, 'w')
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.state = load()
        return self.state

    def __exit__(self, kind, *_):
        try:
            if kind is None:
                save(self.state)
        finally:
            self.lock.close()


def on():
    return load()['on']


def tell(state, what):
    """The owner's sidebar line says how many wait, and a quiet pop-up says `what` (unless silent). Neither may stop
    the work: a herdr or desktop that does not answer is let be."""
    n = len(state['line'])
    pane = state['pane'] or os.environ.get('HERDR_PANE_ID')
    if pane:
        token = ['--token', f'trample=⏸ {n} waiting to merge'] if n else ['--clear-token', 'trample']
        quietly(['herdr', 'pane', 'report-metadata', pane, '--source', 'kf-trample', *token])
    if not state['silent']:
        quietly(['notify-send', '-u', 'low', '-e', '-t', str(POPUP_MS), '-h', 'boolean:suppress-sound:true',
                 '-a', 'Codename: Kaiju', f'Trample: {what}', f'{n} waiting to merge' if n else 'nothing waiting to merge'])


def quietly(command):
    try:
        subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        pass


def join(pr):
    """kf-merge <pr> while trample is on: (its exit code, what it says)."""
    answer = kf_merge.ready(pr)
    with Edit() as state:
        if any(w['pr'] == pr for w in state['line']):
            return WAITING, f"PR #{pr} WAITING TO MERGE: it is already in trample's line ({len(state['line'])} waiting)"
        state['line'].append({'pr': pr, 'title': answer['title'], 'joined': time.strftime('%Y-%m-%dT%H:%M:%S')})
        tell(state, f"#{pr} joined the line: {answer['title']}")
        n = len(state['line'])
    return WAITING, (f'PR #{pr} WAITING TO MERGE: trample is on, so it joins the line ({n} waiting); '
                     'the owner\'s go (kf-merge trample go) tests the whole line and merges it')


def line_words(state):
    return '\n'.join(f"  {i}. #{w['pr']} {w['title']} (since {w['joined']})" for i, w in enumerate(state['line'], 1)) or '  (empty)'


def turn_on():
    with Edit() as state:
        if state['on']:
            return 0, status(state)
        state['on'] = True
        state['pane'] = os.environ.get('HERDR_PANE_ID') or state['pane']
    return 0, ('Trample is on: kf-merge <pr> now puts the pull request in a line; `kf-merge trample go` tests the whole '
               'line and merges each change that passed; `kf-merge trample off` merges what waits the usual way.')


def status(state):
    return f"Trample is on{' (silent)' if state['silent'] else ''}. Waiting to merge, in order:\n{line_words(state)}"


def loudness(silent):
    with Edit() as state:
        state['silent'] = silent
    return 0, 'Trample: no pop-ups (the sidebar line stays).' if silent else 'Trample: pop-ups on again.'


def main(argv):
    """kf-merge trample [word]: (exit code, what to say)."""
    if argv == []:
        return turn_on()
    if argv in (['silent'], ['stomp']):
        return loudness(argv == ['silent'])
    return 2, 'Usage: kf-merge trample [go | off | silent | stomp]'

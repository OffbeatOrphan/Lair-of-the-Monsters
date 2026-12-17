"""Herdr pane input-line helpers used by askallow.py to type answers safely into an idle agent pane."""
import json
import os
import re
import subprocess

CODES = {'session': 10, 'helper': 11, 'notes': 12, 'pushed': 13, 'check': 14, 'merge': 15, 'question': 16, 'typing': 17,
         'unseen': 18, 'unknown': 19, 'already': 20}
COMMAND = '/compact'
HINTED = COMMAND + '  <optional'
SGR = re.compile(r'\x1b\[([0-9;]*)m')
RULE = re.compile(r'─{3}.*─{2}$')


class Refused(Exception):
    def __init__(self, kind, why):
        super().__init__(why)
        self.code = CODES[kind]


def herdr(*args):
    try:
        done = subprocess.run([os.environ.get('HERDR_BIN_PATH') or 'herdr', *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as e:
        raise Refused('unknown', f'herdr did not answer ({type(e).__name__})') from e
    if '"pane_not_found"' in done.stdout + done.stderr:
        raise Refused('session', 'the pane is gone')
    if done.returncode or done.stdout.startswith('{"error"'):
        raise Refused('unknown', f'herdr {args[0]} {args[1]} failed: {(done.stderr or done.stdout).strip()[:120]}')
    return done.stdout


def pane_of(s):
    try:
        return json.loads(herdr('pane', 'get', s['pane']))['result']['pane']
    except (ValueError, KeyError, TypeError) as e:
        raise Refused('unknown', 'herdr gave an answer that cannot be read') from e


def status(s):
    """The session's state as herdr tells it; refuses when the pane is another session's by now."""
    pane = pane_of(s)
    if (pane.get('agent_session') or {}).get('value') != s['session']:
        raise Refused('session', f"herdr's pane {s['pane']} does not hold this session")
    return pane.get('agent_status')


def typed_part(row):
    """A screen row without its colour codes and without its dim text (Claude Code's grey suggestion)."""
    out, dim, at = '', False, 0
    for code in [*SGR.finditer(row), None]:
        piece = row[at:code.start() if code else len(row)]
        out += '' if dim else piece
        if code:
            at = code.end()
            params = code[1].split(';')
            if params[0] in ('', '0', '22'):
                dim = False
            if params == ['2'] or params[:2] == ['0', '2']:
                dim = True
    return out


def box_rows(screen):
    """What stands between the screen's last two rules, the upper rule first; None without them."""
    rows = [row.rstrip('\r') for row in screen.split('\n')]
    rules = [i for i, row in enumerate(rows) if RULE.match(SGR.sub('', row).strip())]
    if len(rules) < 2 or rules[-1] - rules[-2] < 2:
        return None
    return [SGR.sub('', rows[rules[-2]]), *(typed_part(row) for row in rows[rules[-2] + 1:rules[-1]])]


def input_rows(screen):
    """The rows of text in Claude Code's input line on a pane's screen (`--ansi`)."""
    box = (box_rows(screen) or [])[1:]
    mark = box and re.match(r'([❯!])[ \xa0]?', box[0])
    if not mark:
        return None
    first = ('!' if mark[1] == '!' else '') + box[0][mark.end():]
    return [first.rstrip(), *(row[2:].rstrip() for row in box[1:])]


def squeezed(words):
    return ''.join(words.split())


def screen_of(s):
    if (pane_of(s).get('scroll') or {}).get('offset_from_bottom') != 0:
        raise Refused('unseen', 'the pane is scrolled up, so its input line cannot be seen')
    return herdr('pane', 'read', s['pane'], '--source', 'visible', '--ansi')


def typed_now(s):
    """input_rows of the session's pane; refuses when they cannot be seen."""
    rows = input_rows(screen_of(s))
    if rows is None:
        raise Refused('unseen', 'the input line cannot be seen (a menu is open, or the pane is too small)')
    return rows


def line_free(s):
    if typed_now(s) != ['']:
        raise Refused('typing', 'something is typed in the input line')


def keys(s, *names):
    herdr('pane', 'send-keys', s['pane'], *names)


def take_out(s, text):
    """Take typed `text` out of the line, leaving the owner's words around it untouched."""
    rows = typed_now(s)
    if ''.join(rows).startswith(HINTED) and text == COMMAND:
        keys(s, 'ctrl+e', *['backspace'] * (len(text) + 1))
    elif len(rows) == 1 and rows[0].count(text) == 1:
        keys(s, 'ctrl+a', *['right'] * (rows[0].index(text) + len(text)), *['backspace'] * len(text), 'ctrl+e')

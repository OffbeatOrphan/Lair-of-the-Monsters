"""What a slow start waited on (#612): the time between the press of Best and the video, told by what KaijuFlow was doing.

Read from KaijuFlow's log of the visit: its step lines (a Health check, Unscramble, AltMount's import: each ends at `t` and
took `ms`) and the Walk's NZB downloads (`[grab #1] ... Downloading NZB`, then `NZB downloaded` or `Grab failed for #1`).
Each moment counts once, for the first of these that was going on: the played Source's preparing, a Source that then
failed, a Health check, an NZB download. A moment none of them covers is `not known`.
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import common  # noqa: E402

DOWNLOAD, UNSCRAMBLE, ALTMOUNT = 'an NZB download', 'Unscramble', 'AltMount'
CHECKS, FAILED, NOT_KNOWN = 'Health checks', 'a Source that then failed', 'not known'
PREPARING = {'nzb_fetch': DOWNLOAD, 'unscramble': UNSCRAMBLE, 'upload': ALTMOUNT, 'import_wait': ALTMOUNT, 'first_byte': ALTMOUNT}
GRAB = re.compile(r'^(\S+Z) .*\[([^\]\s]*)\] (?:\[grab #(\d+)\]\s+\S+ (Downloading NZB|NZB downloaded)|\S+ Grab failed for #(\d+) )')


def _downloads(text, tail, until):
    """[(start, end)] of the title's NZB downloads (`tail`: its session key's end); one with no end runs to `until`."""
    out, going = [], {}
    for line in text.splitlines():
        m = GRAB.match(line)
        if not m or not m.group(2).endswith(tail):
            continue
        at, n = br.parse_ts(m.group(1)[:23] + 'Z'), m.group(3) or m.group(5)
        if m.group(4) == 'Downloading NZB':
            going[n] = at
        elif n in going:
            out.append((going.pop(n), at))
    return out + [(start, until) for start in going.values()]


def waited(text, steps, title, first_byte_s):
    """[[what, seconds]], the longest first, of a press that gave video `first_byte_s` seconds later, ending at the
    visit's first `played` line; None when there is none. `text` is KaijuFlow's log of the visit, `steps` its step lines."""
    steps = [s for s in steps if s.get('ref') in (None, title[1])]
    played = next((s for s in steps if s.get('step') == 'played'), None)
    if not played:
        return None
    until = br.parse_ts(played['t'])
    pressed = until - datetime.timedelta(seconds=first_byte_s)
    failed = [(s.get('title'), br.parse_ts(s['t'])) for s in steps if s.get('step') == 'play_failed']
    going = []  # (order, what, start, end)
    for s in steps:
        if s.get('step') not in (*PREPARING, 'play_check'):
            continue
        end = br.parse_ts(s['t'])
        start = end - datetime.timedelta(milliseconds=s.get('ms') or 0)
        if s['step'] == 'play_check':
            going.append((2, CHECKS, start, end))
        elif any(name == s.get('title') and at >= end for name, at in failed):
            going.append((1, FAILED, start, end))
        else:
            going.append((0, PREPARING[s['step']], start, end))
    going += [(3, DOWNLOAD, *d) for d in _downloads(text, common.session_key_title_part(title[0], title[1]), until)]
    edges = sorted({pressed, until} | {t for g in going for t in g[2:] if pressed < t < until})
    spent = {}
    for a, b in zip(edges, edges[1:]):
        what = min((g for g in going if g[2] <= a and g[3] >= b), default=(9, NOT_KNOWN))[1]
        spent[what] = spent.get(what, 0) + (b - a).total_seconds()
    return [[what, round(s, 1)] for what, s in sorted(spent.items(), key=lambda x: -x[1])]


def text(waits):
    """`an NZB download 23.0 s, AltMount 6.5 s`: every wait of a second or more; '' when none is known."""
    return ', '.join(f'{what} {s:.1f} s' for what, s in waits or [] if s >= 1)

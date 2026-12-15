"""The status board's shared words (#501): every part of the board says times, ticket purposes and words to type
through here, so they read the same everywhere.

- Times are said in the 12-hour clock in US Central ("8:14 PM"), the owner's clock (#501, story 28).
- Nothing is cut off with "…" (#501, story 22): a box grows to fit its words.
- `say` turns words to say or type, with commands in backticks, into escaped HTML with the commands in <code>.
"""
import datetime
import html
import re
import zoneinfo

import brain_state as kf_state

iso = kf_state.iso  # an epoch as a UTC ISO time: the board's, kf-now's and kf-agent's one

NEXT_SAY = 'Type `/milestone` and what you want next, or `/milestone` alone for ideas.'  # with no Milestone set, or a finished one (#652)
CENTRAL = zoneinfo.ZoneInfo('America/Chicago')


def e(s):
    """Text escaped for HTML (None as empty)."""
    return html.escape(str(s if s is not None else ''), quote=True)


def say(text):
    """Words with `commands` in backticks as escaped HTML, each command in <code>."""
    parts = str(text or '').split('`')
    return ''.join(f'<code>{e(p)}</code>' if i % 2 else e(p) for i, p in enumerate(parts))


def in_words(name):
    """A Milestone's name inside a sentence: "the Beta", not "The Beta"."""
    return 'the ' + name[4:] if name.startswith('The ') else name


def plain(md):
    """Markdown to plain words: links to their text, emphasis and code marks dropped, spaces folded."""
    s = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', md)
    s = re.sub(r'[*_`]{1,3}', '', s)
    return ' '.join(s.split())


def first_sentence(text):
    """The first sentence of three words or more (a lone label such as "KaijuFlow." is skipped), whole."""
    parts = re.split(r'(?<=[.!?])\s+(?=[A-Z"“(#])', text)
    return next((x for x in parts if len(x.split()) >= 3), parts[0])


def purpose(body):
    """What a ticket is for, in one sentence: the first paragraph under a "What" heading (or that list's first item),
    else the first plain paragraph (a "Part of #…" line, other lists, tables and code left out)."""
    text = re.sub(r'<!--.*?-->', '', body or '', flags=re.S)
    found, heading = [], None
    for para in re.split(r'\n\s*\n', text):
        lines = [ln for ln in para.strip().splitlines() if ln.strip()]
        while lines and lines[0].lstrip().startswith('#'):
            heading = lines.pop(0).lstrip('#').strip().lower()
        if not lines or lines[0].lstrip().startswith(('|', '```', '>')):
            continue
        if lines[0].lstrip().startswith(('- ', '* ', '1. ')):
            if not (heading or '').startswith('what'):
                continue
            lines = [re.sub(r'^\s*([-*]|1\.)\s+', '', lines[0])]
        p = plain(' '.join(lines))
        if len(p.split()) < 3 or re.match(r'(Part of|From the retro|Parent)\b', p):
            continue
        found.append((heading or '', p))
    pick = next((p for h, p in found if h.startswith('what')), None) or (found[0][1] if found else '')
    return first_sentence(pick) if pick else ''


def section_of(body, name):
    """The text under a `## name` heading of a markdown body, up to the next `## `."""
    m = re.search(rf'^##\s+{re.escape(name)}\s*$(.*?)(?=^##\s|\Z)', body or '', re.M | re.S)
    return m.group(1).strip() if m else ''


def when(iso):
    """An ISO time (UTC when it says Z) as an aware datetime in US Central; None when unreadable."""
    try:
        t = datetime.datetime.fromisoformat(str(iso).replace('Z', '+00:00'))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)).astimezone(CENTRAL)


def clock(iso):
    """"8:14 PM": a time in the 12-hour clock, US Central; '' when unreadable."""
    t = when(iso)
    return f'{t.hour % 12 or 12}:{t.minute:02d} {"AM" if t.hour < 12 else "PM"}' if t else ''


def day_clock(iso):
    """"Dec 2, 8:14 PM": the day and the time, US Central; '' when unreadable."""
    t = when(iso)
    return f'{t.strftime("%b")} {t.day}, {clock(iso)}' if t else ''


def ago(then, now):
    t, n = when(then), when(now)
    if not t or not n:
        return ''
    m = int((n - t).total_seconds() // 60)
    return 'just now' if m < 1 else f'{m} min ago' if m < 60 else f'{m // 60} h ago' if m < 48 * 60 else f'{m // 1440} days ago'


def duration(seconds):
    """A time so far in words, as the page's ticker writes it (the script's dur)."""
    s = max(0, int(seconds))
    return f'{s} s' if s < 60 else f'{s // 60} min {s % 60:02d} s' if s < 3600 else f'{s // 3600} h {s % 3600 // 60:02d} min'


def since(at, taken):
    """A time so far that the page keeps ticking (data-since), worked out first from when the facts were taken."""
    t, n = when(at), when(taken)
    return f'<span class="since" data-since="{e(at)}">{duration((n - t).total_seconds()) if t and n else ""}</span>'


def until(at, taken):
    """A time left that the page keeps counting down (data-until), worked out first from when the facts were taken."""
    t, n = when(at), when(taken)
    return f'<span class="until" data-until="{e(at)}">{duration((t - n).total_seconds()) if t and n else ""}</span>'

"""Power Test's page (#884): what a build's page on claude.ai shows, worked out from the build's own folder, and what of it is not
sent yet. The page itself is powerpage/index.html; how a session makes it and sends to it: docs/agents/power-page.md.

    steps(check_folder)          one check's steps in plain words, and those only counted, by name (the status board can use it: #735)
    take(folder, run, check)     puts what a check has done so far, and is not there yet, into the build's record
    page(folder)                 everything the page may hold, searched for keys and addresses
    unsent(folder)               the pieces that are not read back from the page yet
    sent(folder, read_back)      counts as sent what was read back from the page
    waiting(folder)              in words, how many steps are not on the page yet; '' when none

`folder` is powertest.folder(ticket, branch). A step's and a message's place on the page is its number in the record (`n`), so
it can't be there twice; place 0 holds all the rest, worked out anew each time. Yes and no come from powertest.results alone.

From a check's logs only the parts named here are taken. Everything that is sent or shown is searched first for keys, logins and
addresses (`_search`); when that search can't run, nothing is given out (cleansearch.CannotRun).

    powerpage.py take|follow <ticket> <branch> <run> [<check folder>]
    powerpage.py unsent|sent|link|work <ticket> <branch> ...
"""
import argparse
import contextlib
import datetime
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)  # python3 -I leaves it off
import brainreport as br  # noqa: E402  it puts steplines.py's folder on the path
import checkkinds  # noqa: E402
import cleansearch  # noqa: E402
import powertest  # noqa: E402
from steplines import DOCKER_TS_RE  # noqa: E402

UTC = datetime.timezone.utc
APP, PROGRESS = 'logs/kaijuflow-test.log', 'progress.log'

# --------------------------------------------------------------------------- nothing private leaves

# The search is meant to take out too much rather than too little. What has to stay readable is a release's name, a file's name, and
# the sentence round it. What the test folder holds is found whatever its shape; all else goes by how it is written.
# Both sides are in test_powerpage_send.py (SearchTest), word by word: a new shape goes there first.

PRIVATE_KEY = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY.*?(?:END [A-Z ]*PRIVATE KEY-*|\Z)', re.S)
LONG_KEY = re.compile(r'(?<![A-Za-z0-9])(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{24,}(?![A-Za-z0-9])')  # no word of a person's
UUID = re.compile(r'(?i)(?<![a-z0-9])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![a-z0-9])')

URL = re.compile(r"""(?<![a-z0-9+.-])[a-z0-9+.-]+(?::|%3a)(?:\\*/|%2f){2}[^\s"'<>]+""", re.I)  # also as JSON and as a link in a link write it
IP = re.compile(r"""(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w]|\.\d)(?::\d+)?(?:/[^\s"'<>]*)?""")
IP6 = re.compile(r'(?<![\w:.])\[?((?:[0-9a-f]{0,4}:){2,7}[0-9a-f]{0,4})(?:%\w+)?\]?(?::\d{2,5})?(?![\w:])', re.I)
CARD = re.compile(r'(?:[0-9a-f]{2}:){5}[0-9a-f]{2}', re.I)  # a network card's address
DOTTED = re.compile(r"""(?<![\w-])(?<![^\s.]\.)((?:[\w-]+\.)+[\w-]+)(:\d{2,5}(?!\w))?(\\*/[^\s"'<>]*)?""")  # a name with dots: an address, a file or a release
NAME_PORT = re.compile(r"""(?<![\w.@/#-])([a-z][\w-]*):(80|\d{3,5})(?!\w|[:.]\d)(?:/[^\s"'<>]*)?""", re.I)  # a machine of the home network
MAIL = re.compile(r"(?<![\w.%+'-])([\w.%+'-]+)@([a-z][\w-]*(?:\.[\w-]+)*)", re.I)
LOGIN_AT = re.compile(r"""(?<![\w.%+-])[\w.%+-]+:[^\s:@/"'<>]+@[\w.-]+""")  # name:password@address

# The endings of an address: any of two letters (a country's), and these.
ENDINGS = frozenset("""com net org info io xyz biz name pro mobi tel int edu gov mil arpa onion test local lan home internal intranet example invalid localhost localdomain
    academy agency app art asia bar best bid blog blue buzz cafe camp care casa cash cat center chat city click cloud club codes coffee community company computer cool
    date design dev digital direct directory download earth email energy engineering events exchange expert express fans farm finance fit fun fund fyi gallery game games
    gdn global gold green group guide guru help host hosting house icu ink institute international kim land lat life limited link live loan lol love ltd market media men
    moe money monster network news ninja one online ooo page parts party photo photos pics pink place plus press properties pub racing realty red rent repair report rest
    review reviews rip rocks run sale school science services sexy shop show site ski social software solutions space store stream studio style sucks supply support surf
    systems team tech technology tips today tools top tours town toys trade training tube uno ventures video vip vision wang watch website wiki win wine work works world
    wtf yoga zone""".split())
OLD_ENDINGS = ('com', 'net', 'org', 'info', 'io', 'xyz', 'test', 'local', 'lan')  # taken for an address in capitals too
FILES = frozenset("""py sh md js ts go db so gz xz mk rb cs ps mjs cjs tsx jsx json jsonl toml yaml yml html htm css log txt out err env lock conf cfg ini service sql
    mkv mp4 avi mov m4v webm srt sub idx ass nzb nfo rar zip par2 tar iso png jpg jpeg svg webp gif pdf csv xml bak tmp old orig patch diff""".split())
SERVERS = ('www', 'api', 'news', 'nntp', 'usenet', 'reader', 'ssl', 'feed', 'feeds', 'rss', 'mail', 'cdn')  # before an ending a file has too (.sh, .md)
KNOWN_SITES = ('github.com', 'www.github.com', 'claude.ai')  # by their name alone
OF_A_RELEASE = re.compile(r'(?i)(?:19|20)\d\d|\d{3,4}[pi]|s\d\d?(?:e\d\d+)+|(?:bluray|web-?dl|webrip|hdtv)(?:-\w+)?|[hx]26[45](?:-\w+)?')

_IS = r"""\\?["']?\s*(?:=|:|%3d|%3a)\s*\\?["']?"""
_WORD = r"""(?P<v>(?!\[left out)[^\s"',;&<>\\]+)"""
_PASS = r'(?<![a-z])(?:pass(?:word|wd|phrase|code)s?|pwd|pw)'
_KEY = r'(?<![\w-])[\w-]*(?:key|token|secret|cookie|auth)s?'
NO_SECRET = frozenset("""the a an it its this that there here he she they we you i my your our his her and or but so if when while then of for from in on at by to with without as not no
    none never always still yet now just only also all any every each one two both some what which who where how why asks waits presses watches opens searches looks
    nothing missing wrong right correct incorrect needed required empty unknown known kept stored shown hidden asked checked taken left gone refused accepted changed
    protected different something set unset invalid valid new old is was are were has had can cannot must will may should""".split())


def _mixed(v, least):
    """Letters and digits together, as no word has them."""
    return len(v) >= least and bool(re.search(r'\d', v) and re.search(r'[a-z]', v, re.I)) and not _is_name(v)


SHORT_KEY = re.compile(rf'{_KEY}\s+(?:(?:is|was)\s+)?(?P<v>[\w+/=~-]+)(?![\w.@:])', re.I)  # looked for after the long ones, so "the key" before one stays
SAID = [(re.compile(rx, re.I), what, secret) for rx, what, secret in (  # what is named, and what after it is taken: never a plain word
    (rf'(?<![a-z])authorization{_IS}(?:(?:basic|bearer|digest|token)\s+)?{_WORD}', 'a key', lambda v: True),
    (rf'(?<![a-z])(?:bearer|basic)\s+{_WORD}', 'a key', lambda v: _mixed(v, 8) or v.endswith('=') or len(v) >= 24 and not _is_name(v)),
    (rf'{_PASS}{_IS}{_WORD}', 'a key', lambda v: len(v) >= 3),
    (rf'{_PASS}\s+(?:is|was)\s+{_WORD}', 'a key', lambda v: len(v) >= 8 or re.search(r'[^a-z]', v, re.I)),
    (rf'(?<![a-z])pass\\?["\']?\s*=\s*\\?["\']?{_WORD}', 'a key', lambda v: len(v) >= 3),
    (rf'(?:{_PASS}|(?<![a-z])pass:)\s+{_WORD}', 'a key', lambda v: _mixed(v, 6)),
    (rf'{_KEY}{_IS}{_WORD}', 'a key', lambda v: (len(v) >= 6 and re.search(r'\d', v) or len(v) >= 16) and not _is_name(v)),
    (rf'(?<![a-z])(?:user[ _-]?(?:name|id)|login){_IS}{_WORD}', 'a login', lambda v: len(v) >= 2),
    (rf'(?<![a-z])user[ _-]?name\s+(?:is|was)\s+{_WORD}', 'a login', lambda v: len(v) >= 2),
    (rf'(?<![a-z])(?:user|account)=\s*["\']?{_WORD}', 'a login', lambda v: len(v) >= 2),
    (r'(?<![a-z])(?:login|user|account|credentials?)\s+(?P<v>[^\s/:"\',;]*[a-z][^\s/:"\',;]*)(?:\s*/\s*|:)[^\s/:"\',;]+', 'a login', lambda v: True),
    (rf'(?<![a-z])(?:user|login|account)(?::\s*|\s+){_WORD}', 'a login', lambda v: _mixed(v, 4)),
)]


def _out(what):
    return f'[left out: {what}]'


def _end(words):
    """The full stop or bracket of the sentence that a thing taken out stands in."""
    return re.search(r'[.,;:!?)\]}]*$', words)[0]


def _address(m):
    return _out('a web address') + _end(m[0])


def _is_name(word):
    """Whether it is a release's or a file's name: these stay."""
    parts = word.split('.')
    return len(parts) > 1 and parts[-1].lower() in FILES or len(parts) > 2 and any(map(OF_A_RELEASE.fullmatch, parts))


def _is_address(name, port, path):
    """Whether a name with dots is an address. Written as a title is (Talk.To.Me, The.Office.US), it is none."""
    parts = name.split('.')
    end, as_one = parts[-1].lower(), parts[-1].islower() or name.isupper()
    if name.lower() in KNOWN_SITES and not port and not path.strip('\\/.,;:!?)]}'):
        return False
    if not re.search('[a-z]', '.'.join(parts[:-1]), re.I) or not re.fullmatch(r'[a-z]{2,}|xn--[\w-]+', end):
        return bool(port) and not end.isdigit() and not _is_name(name)
    if end in FILES:
        return len(parts) > 2 and parts[0].lower() in SERVERS
    ending = as_one and (len(end) == 2 or end in ENDINGS or end.startswith('xn--'))
    if ending and (port or path):
        return True
    if _is_name(name):
        return False
    return ending or end in OLD_ENDINGS or parts[-2].lower() == 'co' and len(end) == 2 or bool(port) or bool(path) and as_one


def _dotted(m):
    if _is_address(m[1], m[2] or '', m[3] or ''):
        return _address(m)
    return m[1] + (m[2] or '') + DOTTED.sub(_dotted, m[3] or '')


def _ip6(m):
    try:
        ipaddress.IPv6Address(m[1])
    except ValueError:
        return _out('a web address') if CARD.fullmatch(m[1]) else m[0]
    return _out('a web address') if m[1].strip(':') else m[0]


def _name_port(m):
    return m[0] if m[1][0].isupper() and re.fullmatch(r'(?:19|20)\d\d', m[2]) else _address(m)  # Blade Runner:2049


def _mail(m):
    name, at = m[1], m[2].lower()
    stays = _is_name(m[0]) or cleansearch.FILE_NAME.search(at.encode()) or re.fullmatch(r'v\d[\w.]*', at) or '.' not in at and len(name) < 2
    return m[0] if stays else _out('a login') + _end(m[0])


def _said(what, secret):
    def out(m):
        v = m['v'].rstrip('.,;:!?)]}')
        return _out(what) + _end(m[0]) if v.lower() not in NO_SECRET and secret(v) else m[0]
    return out


def _search():
    """A function that gives a text back without what looks like a key, a login or an address, saying that it was left out; of
    a list or a dict, with that done to every text in it. Raises cleansearch.CannotRun when the known keys can't be read."""
    known = sorted((s.decode('utf-8', 'replace') for s in cleansearch._secrets()), key=len, reverse=True)
    known = re.compile('|'.join(map(re.escape, known)), re.I)
    shapes = [re.compile(rx.pattern.decode(), rx.flags & re.I) for _, rx in cleansearch.KEYS[1:]]

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        if not isinstance(value, str):
            return value
        value = URL.sub(_address, value)
        for rx in (PRIVATE_KEY, known, *shapes):
            value = rx.sub(_out('a key'), value)
        value = LOGIN_AT.sub(lambda m: m[0] if _is_name(m[0]) else _out('a login') + _end(m[0]), value)
        for rx, what, secret in SAID:
            value = rx.sub(_said(what, secret), value)
        for rx in (UUID, LONG_KEY):
            value = rx.sub(_out('a key'), value)
        for rx, out in ((SHORT_KEY, _said('a key', lambda v: _mixed(v, 8))), (MAIL, _mail), (IP, _address), (IP6, _ip6), (DOTTED, _dotted), (NAME_PORT, _name_port)):
            value = rx.sub(out, value)
        return value
    return clean


# --------------------------------------------------------------------------- one check, step by step

CHECK = re.compile(r'\d{4}-\d\d-\d\dT\d{6}Z')  # how the name of a check's folder begins: the time it began
STAMP = re.compile(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(\.\d{1,3})?\d*Z')
SKIPPED = re.compile(r'not healthy \((.*)\) — (.*)$')  # the app's line that says why a copy was skipped
PROGRESS_LINE = re.compile(r'(\d\d):(\d\d):(\d\d) \[[^\]]*\](?: proof)? (.*)$')
WHY_SKIPPED = [(re.compile(rx), words) for rx, words in (  # only these are said: the line itself can hold a file's name
    (r'^The NZB leaves out |^Missing \d+ ', 'a piece of it is missing'),
    (r'^Archive header unreadable', 'its packed file could not be read'),
    (r'^Encrypted ', 'it is locked with a password'),
    (r'^No video ', 'there is no video in it'),
    (r'^(?:RAR5|Nested|Compressed) ', 'it is packed in a way that cannot be played while it loads'),
    (r'^No file of the pack ', 'the episode is not in it'),
    (r'^Check failed', 'the health check itself broke off'))]
NAME = re.compile(r'"step":"(\w{1,40})"')
WHY = '. Why: '  # between a skipped copy and the reason
NO_NAME, OTHER = 'a step whose name could not be read', "another line of the test's own notes"

# What a step is that the page only counts. One that isn't here is counted all the same, and the page says it has no words yet.
ABOUT = {
    'indexer_page': 'a page of search results was fetched',
    'search': 'a search, with nothing said of how it was done',
    'list_filter': 'copies that do not fit were taken off the list',
    'list_sort': 'the list was put in order',
    'list_build': 'the list was written out',
    'regeneration_group': 'the copies that can stand in for each other were put together',
    'head_start': 'the first copy was made ready before anyone pressed play',
    'nzb_fetch': "a copy's small index file was fetched",
    'unscramble': 'a scrambled copy was looked at, to put it right',
    'upload': 'a repaired copy was sent on',
    'first_byte': 'the first piece of the video arrived',
    'stream_reconnect': 'the video was picked up again after a break',
    'stream_end': 'the video stopped being sent',
    'gate_send': "the Distributor checked enough of a copy's pieces to send it on",
    'gate_open': "the Distributor's gate check of a copy finished",
}


NUMBERS = {'imdb': 'IMDb', 'tmdb': 'TMDB', 'tvdb': 'TVDB', 'tvmaze': 'TVmaze'}  # the film and series lists a search goes by
KINDS = {checkkinds.QUICK: 'a quick check, some new titles one after the other', checkkinds.FULL: 'a full check, many new titles and what a viewer does between them',
         checkkinds.DRILL: 'a drill-down, one title looked at closely'}


def _seconds(s):
    return f"{(s.get('ms') or 0) / 1000:.1f} s"


def _searched(s):
    by, _, how = s['way'].split(' ')[0].partition(':')  # 'id:imdb', 'name:main:season'
    if by == 'id':
        how = f"its {NUMBERS[how]} number" if how in NUMBERS else 'its number'
    else:
        more = ', '.join(p for p in how.split(':') if p and p != 'main')
        how = by + (f' ({more})' if more else '')
    return (f"{s.get('source') or 'An indexer'} searched by {how}: "
            f"{s.get('count') or 0} found, {s.get('kept') or 0} fit the title")


def _app_words(s):
    """One step of the app in plain words, or None when it is only counted."""
    what, ok, name = s.get('step'), s.get('ok'), s.get('title') or 'a copy without a name'
    if what == 'list':
        copies = max(0, (s.get('streams') or 1) - 1)  # the first entry is the app's own pick, not a copy
        return f"The list was ready in {_seconds(s)}: {copies} {'copy' if copies == 1 else 'copies'} to choose from" if ok else f'The list failed after {_seconds(s)}'
    if what == 'search' and s.get('way'):
        return _searched(s)
    if what == 'play_check':
        return f'Passed the health check in {_seconds(s)}: {name}' if ok else f'Skipped: {name}'
    if what == 'import_wait':
        return f'Made ready in {_seconds(s)}: {name}' if ok else f'Tried for {_seconds(s)}, not ready: {name}'
    if what == 'play_failed':
        return f'Could not play: {name}'
    if what == 'played':
        return f'Playing: {name}'
    return None


def _app_steps(text, live=False):
    """The app's steps in a log, in its order: (when, words, name), words None for one that is only counted. Of a log that is still
    being written (`live`) a skipped copy on the last line is left for the next time: the reason comes on the line after it."""
    out, skipped, last = [], {}, False
    for line in text.split('\n')[:-1]:  # the last one is still being written
        stamp, line = STAMP.match(line), DOCKER_TS_RE.sub('', line)  # Docker cuts a long line and puts its time in the middle
        reason, last = SKIPPED.search(line), False
        if not br.STEP_TAG.search(line):
            if reason and reason[2] in skipped:
                at = skipped.pop(reason[2])
                why = next((words for rx, words in WHY_SKIPPED if rx.search(reason[1])), '')
                out[at] = (out[at][0], out[at][1] + (f'{WHY}{why}' if why else ''), out[at][2])
            continue
        read, _ = br.read_step_lines(line)
        step = read[0] if read and isinstance(read[0], dict) else {}
        stamp = stamp or STAMP.match(str(step.get('t')))
        named = NAME.search(line)
        words = None
        if stamp:
            with contextlib.suppress(TypeError, ValueError, AttributeError):  # an odd value: the step is counted by its name
                words = _app_words(step)
        if words and step.get('step') == 'play_check' and not step.get('ok'):
            skipped[step.get('title')], last = len(out), True
        out.append((f"{stamp[1]}{(stamp[2] or '.0').ljust(4, '0')}Z" if stamp else None, words, named[1] if named else NO_NAME))
    return out[:-1] if live and last else out


_T = r'(?P<title>.*)'
PROGRESS_WORDS = [(re.compile(rx + '$'), words, name) for rx, words, name in (
    (f"(?P<kind>{'|'.join(checkkinds.NAMES)}) started", 'The test started: {kind}', ''),
    (r'The everyday .* stopped for the check .*', 'Your everyday app was stopped for the test. It is started again when the test ends', ''),
    (r'The everyday .* was started again .*', 'Your everyday app was started again', ''),
    (r'(?P<title>The everyday .* could not be started again).*', 'Your everyday app could not be started again', ''),
    (r'reset kaijuflow: restored from template', "The test app's memory was cleared", ''),
    (r'reset .*', None, 'a step in getting the test app ready'),
    (r'titles: .*', None, 'a note of how many titles are done'),
    (r'> reset', None, 'a step in getting the test app ready'),
    (r'> log wait: .*', None, "a look at the app's own log"),
    (r'> draw', 'The titles are drawn', ''),
    (f'> draw a replacement: {_T}', '{title}: nothing to play, so another title is drawn', ''),
    (f'> list: {_T}', '{title}: asks for the list of copies', ''),
    (f'> Browse pause: {_T}', '{title}: waits, as a person reading the page does', ''),
    (f'> press of Best: {_T}', '{title}: presses play', ''),
    (f'> watch: {_T}', '{title}: watches', ''),
    (f'> browse: {_T}', '{title}: opens the page and plays nothing', ''),
    (f'> search by name: {_T}', '{title}: searches for it by name', ''),
    (f'> next episode after: {_T}', '{title}: looks for the next episode', ''),
    (r'> the ending: .*', 'The report is written', ''),
    (rf'{_T}: video list (?P<list>\S+) s start (?P<start>[\d.]+) s(?P<rest>.*)', '{title}: the video came {start} s after the press{rest}', ''),
    (rf'{_T}: (?:no video|failed) list \S+ s.*', '{title}: no video came', ''),
    (r'(?P<title>(?:opened|searched for|no next episode after) .*)', '{title}', ''),
    (r'ended: \S+, exit \d+: (?P<title>.*)', 'The test ended. {title}', ''),
)]


def _progress_steps(text, start):
    """The lines of progress.log, as _app_steps gives them. They hold a time in world time and no date: the date is the day the
    check began (`start`), and a day later each time the clock goes back past midnight."""
    out, last = [], start
    for line in filter(None, text.split('\n')[:-1]):
        m = PROGRESS_LINE.match(line)
        if not m:
            out.append((None, None, OTHER))
            continue
        at = last.replace(hour=int(m[1]), minute=int(m[2]), second=int(m[3]), microsecond=0) - datetime.timedelta(days=1)
        while at < last - datetime.timedelta(minutes=1):  # a clock put right by some seconds is no new day
            at += datetime.timedelta(days=1)
        last = at
        rx, words, name = next(((rx.match(m[4]), w, n) for rx, w, n in PROGRESS_WORDS if rx.match(m[4])), (None, None, OTHER))
        out.append((at.strftime('%Y-%m-%dT%H:%M:%SZ'), words and _capital(words.format(**{k: KINDS.get(v, v) for k, v in rx.groupdict().items()})), name))
    return out


def _capital(words):
    return words[:1].upper() + words[1:]


def _in_order(app, progress):
    """Both in the order they happened. progress.log knows whole seconds only, so within one second: what it says is about to
    happen comes before the app's steps, and what it says has happened comes after them. Neither's own order is changed."""
    about_to = re.compile(r': (asks|waits|presses|watches|opens|searches|looks)\b')
    out, app, progress = [], list(app), list(progress)
    last = ''
    while app or progress:
        a, p = (lines[0][0] or last if lines else '~' for lines in (app, progress))
        next_up = progress and about_to.search(progress[0][1] or '')
        first = next_up and not (next_up[1] == 'waits' and app and (app[0][1] or '').startswith('The list '))  # it waits once it has the list
        take = progress if p[:19] < a[:19] or (p[:19] == a[:19] and first) else app
        out.append(take.pop(0))
        last = out[-1][0] or last
    return out


def _read(path):
    with open(path, encoding='utf-8', errors='replace', newline='') as f:
        return f.read()


class Refused(ValueError):
    """A slip in what was asked for, in words for who asked."""


def _began(check_folder):
    """When the check of this folder began."""
    folder = os.path.basename(os.path.normpath(check_folder))
    start = CHECK.match(folder)
    if not start:
        raise Refused(f"{folder}: not a check's folder (its name starts with the time it began)")
    if not os.path.isdir(check_folder):
        raise Refused(f'{check_folder} is not there')
    return datetime.datetime.strptime(start[0], '%Y-%m-%dT%H%M%SZ').replace(tzinfo=UTC)


def steps(check_folder, app_log=None):
    """(shown, counted) of one check: [{'when', 'words'}] in the order it happened, `when` in world time with its date, and
    {name: how many} of the steps that are only counted. Each step of the app and each line of progress.log is in one of
    the two. `app_log` is the app's log so far, for a check that has not written it into its folder yet."""
    start, texts, live = _began(check_folder), {}, app_log is not None and not os.path.exists(os.path.join(check_folder, APP))
    for name in (APP, PROGRESS):
        try:
            texts[name] = _read(os.path.join(check_folder, name))
        except FileNotFoundError:
            texts[name] = app_log or '' if name == APP else ''
    clean, shown, counted = _search(), [], Counter()
    for when, words, name in _in_order(_app_steps(texts[APP], live), _progress_steps(texts[PROGRESS], start)):
        if words:
            shown.append({'when': when, 'words': clean(words)})
        else:
            counted[clean(name)] += 1
    return shown, dict(counted)


# --------------------------------------------------------------------------- the build's record


def _events(folder):
    """The record's events. A line still being written is none yet; one that can't be read is an error, never left out."""
    try:
        text = _read(os.path.join(folder, 'record.jsonl'))
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.split('\n')[:-1] if line]


@contextlib.contextmanager
def _turn(folder):
    """Two sessions may take and send at the same moment: each waits for its turn."""
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, '.page.lock'), 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _bare(words):
    """A step's words without the reason a copy was skipped, which the app may write a moment later."""
    return words.rsplit(WHY, 1)[0] if words.startswith('Skipped: ') else words


def _not_there(events, run, check, shown, counted):
    """What of a check's steps the record does not hold yet: (those shown, {name: how many} of those only counted)."""
    there, named, new = Counter(), Counter(), []
    for e in events:
        if e['what'] == 'step' and e.get('run') == run and e.get('check') == check:
            if e.get('words'):
                there[e['when'], _bare(e['words'])] += 1
            else:
                named[e['name']] += e['count']
    for s in shown:
        key = s['when'], _bare(s['words'])
        if there[key]:
            there[key] -= 1
        else:
            new.append(s)
    return new, {name: count - named[name] for name, count in counted.items() if count > named[name]}


def _begun(events, run):
    return any(e['what'] == 'run' and e.get('run') == run for e in events)


def take(folder, run, check_folder, app_log=None):
    """Puts what the check has done so far, and is not in the record yet, there as `step` events. Gives how many it added."""
    check = os.path.basename(os.path.normpath(check_folder))
    with _turn(folder):
        shown, counted = steps(check_folder) if app_log is None else steps(check_folder, app_log)
        events = _events(folder)
        if not _begun(events, run):
            raise Refused(f'The record knows no run {run}')
        other = next((e.get('run') for e in events if e['what'] == 'step' and e.get('check') == check and e.get('run') != run), None)
        if other is not None:
            raise Refused(f'{check} is already in run {other}')
        shown, counted = _not_there(events, run, check, shown, counted)
        for s in shown:
            powertest.add(folder, 'step', run=run, check=check, **s)
        for name, count in counted.items():
            powertest.add(folder, 'step', run=run, check=check, name=name, count=count)
    return len(shown) + sum(counted.values())


def _untaken(folder):
    """[(run, check folder, how many)]: the steps of runs that ended, in the checks kept with them, that the record does not hold."""
    out, events = [], _events(folder)
    for run in _runs(events):
        kept = os.path.join(folder, 'runs', str(run['run']))
        for check in sorted(os.listdir(kept)) if run['how'] and os.path.isdir(kept) else ():
            if CHECK.match(check) and os.path.isdir(os.path.join(kept, check)):
                shown, counted = _not_there(events, run['run'], check, *steps(os.path.join(kept, check)))
                if shown or counted:
                    out.append((run['run'], os.path.join(kept, check), len(shown) + sum(counted.values())))
    return out


def _world(when):
    """A time as the record gives it, as world time that sorts as text; '' when there is none."""
    try:
        t = datetime.datetime.fromisoformat(when)
    except (TypeError, ValueError):
        return ''
    return (t if t.tzinfo else t.replace(tzinfo=UTC)).astimezone(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')


def _first_words(events):
    """{n: [who, words]}: how each message read when it was first read back from the page."""
    first = {}
    for e in events:
        if e['what'] == 'sent':
            for n, said in e.get('said', {}).items():
                first.setdefault(int(n), said)
    return first


def _talk(events, clean):
    """The conversation, as it was said. A message changed by hand after it was sent keeps its first words, and says so."""
    first, talk = _first_words(events), []
    for e in events:
        if e['what'] == 'said':
            now = [clean(e.get('who') or ''), clean(e.get('words') or '')]
            then = clean(first.get(e['n'], now))
            talk.append({'n': e['n'], 'who': then[0], 'words': then[1], 'changed': then != now,
                         'round': e.get('round'), 'line': e.get('line'), 'when': e.get('at')})
    return talk


WHERE = {'github': 'by itself, on GitHub, with every change', 'laptop': 'on the laptop', 'live': 'live, with real films and episodes'}
JOBS = {'build': 'A builder started', 'fix': 'An agent started on a repair', 'review': 'A reviewer started', 'test': 'The Tester started',
        'research': 'An agent started to look something up', 'other': 'A helper started'}
WORK = {'now': 'Being worked on', 'done': 'Done', 'review': 'The review found', 'github': "GitHub's tests"}


def _in_shape(listed):
    """Whether its lines, tests and the lists in them are that: a word where a list should be is valid TOML too."""
    def rows(of, part, lists=()):
        held = of.get(part, [])
        return isinstance(held, list) and all(isinstance(x, dict) and all(isinstance(x.get(name, []), list) for name in lists) for x in held)
    return isinstance(listed.get('open', []), list) and rows(listed, 'line', ('fooled',)) and rows(listed, 'test', ('covers', 'proof')) and all(rows(t, 'proof') for t in listed.get('test', []))


def _the_list(folder, events):
    """(the list as it is now, what is wrong with its file). When the file can't be read, the list the record kept last."""
    kept = [e['list'] for e in events if e['what'] in ('list-changed', 'round') and isinstance(e.get('list'), dict)]
    try:
        with open(os.path.join(folder, 'list.toml'), 'rb') as f:
            listed = tomllib.load(f)
        if not _in_shape(listed):
            raise ValueError('a part of it is not what it should be')
        return listed, '', kept
    except FileNotFoundError:
        return (kept[-1] if kept else {}), 'The list is not there yet' if not kept else "The list's file is gone: this is how it was last", kept
    except ValueError:
        return (kept[-1] if kept else {}), "The list's file can't be read just now" + (': this is how it was last' if kept else ''), kept


def _was(kept, part, one, field):
    """How this line's or test's words read before, oldest first."""
    was = []
    for old in kept:
        was += [o.get(field) for o in old.get(part) or [] if o.get('id') == one.get('id')]
    return [w for i, w in enumerate(was) if w and w != one.get(field) and w not in was[:i]]


def _answers(folder):
    """powertest.results, the one place an answer comes from. When it can't say, no line has one."""
    try:
        return powertest.results(folder), ''
    except Exception:  # noqa: BLE001  a list that is half filled in, or a proof that can't be read: never a yes
        return {}, 'the answers could not be worked out, as the list is not whole or the proof cannot be read'


def _yes(listed, events, ticket, branch):
    """The owner's yes as Power Test itself sees it; the record only adds when it was given."""
    changes = [{'when': e['at'], 'words': e.get('words') or 'Nobody wrote down what'} for e in events if e['what'] == 'owner-change']
    given = next((e for e in reversed(events) if e['what'] == 'yes'), None)
    try:
        codes = {code for code, _ in powertest.missing('start', ticket, branch)}
    except Exception:  # noqa: BLE001  said on the page: it can't tell
        codes = {'cannot-tell'}
    if listed.get('kind') == 'bug' and not codes & {'yes', 'yes-changed'}:  # a reviewer may have said that it is none
        return {'state': 'not needed', 'when': None, 'why': listed.get('why_bug') or '', 'changes': changes}
    # `part`: the yes was to a whole list, and this one is not whole any more. `list`, `list-ticket`: it was not looked for at all
    state = ('changed' if 'yes-changed' in codes else 'missing' if 'yes' in codes or not given else 'changed' if 'part' in codes else
             'cannot tell' if codes & {'cannot-tell', 'list', 'list-ticket'} else 'given')
    return {'state': state, 'when': given and given['at'], 'why': '', 'changes': changes}


def _built(events):
    """What happened to the change so far, in words: [{when, part, words}]."""
    out = []
    for e in events:
        what, part, words = e['what'], 'done', None
        if what == 'work':
            part, words = e.get('part') if e.get('part') in WORK else 'done', e.get('words')
        elif what == 'started':
            words = JOBS.get(e.get('job'), JOBS['other']) if e.get('job') else 'Work began without Power Test'
        elif what == 'tests-made':
            words = 'The tests were made'
        elif what == 'fail-seen':
            words = f"Seen to fail when what it guards is not there: {e.get('saw') or 'nothing was written down'}"
        elif what == 'review-said':
            part, words = 'review', e.get('words') or f"The reviewer said {e.get('answer')}"
        if words:
            out.append({'when': e['at'], 'part': part, 'words': words})
    return out


def _runs(events):
    """Every run, oldest first, with its steps in the order they happened."""
    runs = {}
    for e in events:
        if e['what'] in ('run', 'run-end', 'step') and e.get('run') is not None:
            run = runs.setdefault(e['run'], {'run': e['run'], 'how': '', 'why': '', 'changed': '', 'when': e.get('at'), 'steps': [], 'counted': {}})
            if e['what'] == 'run-end':
                run.update({k: e.get(k) or '' for k in ('how', 'why', 'changed')})
            elif e['what'] == 'step' and e.get('words'):
                run['steps'].append({'n': e['n'], 'when': _world(e.get('when')), 'words': e['words']})
            elif e['what'] == 'step':
                run['counted'][e['name']] = run['counted'].get(e['name'], 0) + e['count']
    runs = [runs[r] for r in sorted(runs)]
    for run, later in zip(runs, runs[1:]):
        if not run['how']:
            run.update(how='cut off', why=f"Run {later['run']} began, and nobody wrote down how this one ended")
    for run in runs:
        run['steps'].sort(key=lambda s: (s['when'], s['n']))
    return runs


def _missing(listed, lines, tests):
    """The parts of the list nobody filled in yet, in words."""
    out = [] if lines else ['what you should see when it works']
    out += [f"what you should see, in line {x['number']}" for x in lines if not x['see']]
    out += [f"how line {x['number']} could look true and still be broken" for x in lines if x['see'] and not x['fooled']]
    out += [] if any(t['words'] for t in tests) else ['the tests']
    covered = {i for t in tests if t['words'] for i in t['covers']}
    out += [f"a test for line {x['number']}" for x in lines if covered and x['id'] not in covered and not x['after_merge']]
    proved = {p['line'] for t in tests for p in t['proof'] if p['see']}
    out += [f"what proves line {x['number']}" for x in lines if x['id'] in covered - proved]
    return out + ([] if listed.get('downloads') else ['what has to be downloaded'])


def _stage(built, runs, lines, yes, events):
    """Where the build is, in one sentence."""
    last = {e['what']: e for e in events}
    if 'released' in last:
        return 'Finished, and in a release'
    if 'merged' in last:
        return 'Finished: it is in the app'
    if runs and not runs[-1]['how']:
        return f"Run {runs[-1]['run']} of the test is under way"
    if runs:
        good = sum(x['answer'] == 'yes' for x in lines)
        return f"Run {runs[-1]['run']} {({'passed': 'passed', 'failed': 'failed'}).get(runs[-1]['how'], 'was cut off')}: {good} of {len(lines)} lines are a yes"
    if any(e['what'] in ('started', 'work') for e in events):
        return 'It is being built'
    return {'given': 'You said yes: the building can start', 'not needed': 'The list is there: the repair can start'}.get(yes['state'], 'The list is being made')


def page(folder):
    """Everything the page may hold, already searched for keys, logins and addresses."""
    clean, events = _search(), _events(folder)
    listed, wrong, kept = _the_list(folder, events)
    place = os.path.normpath(folder).split(os.sep)
    ticket, branch = listed.get('ticket') or (int(place[-2]) if place[-2].isdigit() else None), listed.get('branch') or place[-1]
    results, no_answers = _answers(folder)
    let_in = {e.get('line') for e in events if e['what'] == 'owner-let-in'}
    lines = []
    for number, x in enumerate(listed.get('line') or [], 1):
        r = results.get(x.get('id')) or {}
        lines.append({'id': x.get('id'), 'number': number, 'see': x.get('see') or '', 'was': _was(kept, 'line', x, 'see'), 'fooled': [f for f in x.get('fooled') or [] if f],
                      'after_merge': x.get('after_merge') or '', 'answer': r.get('answer') or 'not checked', 'wanted': r.get('wanted') or '', 'got': r.get('got') or '',
                      'when': r.get('when'), 'run': r.get('run'), 'why': r.get('why') or no_answers, 'let_in': x.get('id') in let_in})
    tests = [{'id': t.get('id'), 'number': number, 'covers': t.get('covers') or [], 'words': t.get('words') or '', 'was': _was(kept, 'test', t, 'words'),
              'proof': [{'line': p.get('line'), 'see': p.get('see') or ''} for p in t.get('proof') or []], 'where': WHERE.get(t.get('where'), '')}
             for number, t in enumerate(listed.get('test') or [], 1)]
    ids = {x['id'] for x in lines}
    gone = {o.get('id'): o.get('see') for old in kept for o in old.get('line') or [] if o.get('id') not in ids and o.get('see')}
    yes, built, runs, missing = _yes(listed, events, ticket, branch), _built(events), _runs(events), _missing(listed, lines, tests)
    for run in runs:  # a name is searched as well, not only what stands beside it
        named = Counter()
        for name, count in run['counted'].items():
            named[clean(name)] += count
        run['counted'] = dict(named)
    begun = any(e['what'] in ('started', 'work', 'run', 'merged', 'released') for e in events)
    # after a change of theirs it is the agents' turn, until the list is another one
    turn = next((e for e in reversed(events) if e['what'] in ('asked', 'owner-change', 'list-changed', 'round')), {})
    theirs = not (turn.get('what') == 'owner-change' or turn.get('what') == 'asked' and turn.get('answer') == 'change')
    waits = []
    if yes['state'] == 'changed' and theirs:
        waits.append('Your yes: the list was changed after you gave it')
    elif yes['state'] == 'missing' and theirs and (not missing or begun):
        waits.append('Your yes to the list and its tests')
    asked = next((e for e in reversed(events) if e['what'] in ('asked', 'owner-let-in') and (e['what'] == 'owner-let-in' or e.get('kind') == 'let-in')), None)
    if asked and asked['what'] == 'asked' and asked.get('answer') != 'refused':
        waits.append('Your word on whether it may go in with a line that is not a yes')
    return clean({
        'ticket': ticket, 'stage': _stage(built, runs, lines, yes, events), 'waits': waits, 'missing': missing, 'wrong': wrong,
        'bug': listed.get('why_bug') or '' if listed.get('kind') == 'bug' else '', 'open': [o for o in listed.get('open') or [] if o],
        'downloads': listed.get('downloads') or '', 'lines': lines, 'gone': [{'id': i, 'see': see} for i, see in gone.items()], 'tests': tests,
        'rounds': [{'round': e.get('round'), 'changed': e.get('changed') or '', 'when': e['at']} for e in events if e['what'] == 'round'],
        'yes': yes, 'built': built, 'runs': runs, 'talk': _talk(events, clean),
        'finished': {what: {'when': e['at'], 'words': e.get('release') or e.get('version') or ''} for e in events if (what := e['what']) in ('merged', 'released')}})


# --------------------------------------------------------------------------- sending, and reading back


def _mark(piece):
    """The same for the same piece: what it holds, without how it travelled."""
    body = {k: v for k, v in piece.items() if k not in ('mark', 'version')}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode('utf-8', 'surrogatepass')).hexdigest()[:10]


def _pieces(folder):
    """{place: piece}, all that the page is to hold now: each step and each message at its own number, the rest at 0."""
    whole = page(folder)
    pieces = {}
    for m in whole.pop('talk'):
        pieces[m['n']] = {'n': m['n'], 'what': 'said', **{k: v for k, v in m.items() if k != 'n'}}
        pieces[m['n']]['mark'] = _mark(pieces[m['n']])
    clean = _search()
    for e in _events(folder):
        if e['what'] == 'step':
            pieces[e['n']] = {'n': e['n'], 'what': 'step', 'run': e.get('run'),
                              **({'when': _world(e.get('when')), 'words': clean(e['words'])} if e.get('words') else
                                 {'name': clean(e['name']), 'about': ABOUT.get(e['name'], ''), 'count': e['count']})}
    for run in whole['runs']:
        del run['steps'], run['counted']
    return {0: {'n': 0, 'what': 'now', **whole}, **pieces}


def _there(events):
    """({place: mark} of what the page holds, as it was read back last, the version its place 0 had there). A mark is '' when it
    isn't known what stands at that place. A page made or named anew (a `page` event) holds nothing until it is read back."""
    marks, version = {}, None
    for e in events:
        if e['what'] == 'sent':
            marks.update({int(n): mark for n, mark in e.get('got', {}).items()})
            version = e.get('version', version)
        elif e['what'] == 'page':
            marks, version = {}, None
    return marks, version


def unsent(folder):
    """The pieces that are not on the page yet, or stand there otherwise, by their places."""
    marks, _ = _there(_events(folder))
    return [p for n, p in sorted(_pieces(folder).items()) if marks.get(n) != _mark(p)]


def _write_down(folder, pieces, marks, got, said, version):
    """The `sent` event. `upto` is the last number up to which nothing is missing."""
    upto = 0
    for n in sorted(pieces)[1:]:
        if {**marks, **got}.get(n) != _mark(pieces[n]):
            break
        upto = n
    powertest.add(folder, 'sent', upto=upto, got=got, said=said, version=version)


def sent(folder, read_back):
    """Writes down what stands on the page, from the pieces that were read back from it. Only one that stands there as it should
    counts as sent; another is known to stand there too, so that it is sent again, also when the build is as it was before.
    Gives how many places are new."""
    with _turn(folder):
        events = _events(folder)
        (marks, version), first, pieces = _there(events), _first_words(events), _pieces(folder)
        got, said, seen = {}, {}, version
        for p in read_back:
            n, mark = p.get('n'), _mark(p)
            if n not in pieces:
                continue
            if n == 0:
                seen = p.get('version', version)
                if version and seen < version:
                    mark = ''  # older than what was read before: what stands there now isn't known
            if p.get('what') == 'said' and n not in first and p.get('mark') == mark:  # whole, as it was sent: what it first said
                said[n] = [p['who'], p['words']]
            got[n] = mark
        got = {n: mark for n, mark in got.items() if marks.get(n) != mark}
        if got or said or seen != version:
            _write_down(folder, pieces, marks, got, said, seen)
        return sum(mark == _mark(pieces[n]) for n, mark in got.items())


def waiting(folder):
    """How many steps are not on the page yet, in words for "ready to merge"; '' when nothing is missing."""
    pieces = unsent(folder)
    count = sum(p.get('count', 1) for p in pieces if p['what'] == 'step') + sum(n for _, _, n in _untaken(folder))
    if count:
        return f"{count} {'step is' if count == 1 else 'steps are'} not on the page yet"
    return 'the page does not show the newest yet' if pieces else ''


# --------------------------------------------------------------------------- for a session: what to send, and a running check

COLLECTION = 'page'  # the documents on claude.ai: `now`, and one for each batch sent, {sent: <time>, pieces: [...]}
NOW = {'place': 'now'}  # by which db_query finds that document, whoever sent it
AT_ONCE = 9000  # letters in one call: a session has to write them all out
RUNS = os.path.expanduser('~/kaijuflow-notes/brain-runs')
CONTAINER = 'kaijuflow-test'
EVERY, TOLD_EVERY, SETTLED, GIVE_UP = 3, 15, 12, 1800  # seconds


def batch(folder, stamp):
    """(the writes to send now, how many pieces are left after them). A batch is a new document each time, so sending one twice
    does no harm: the page takes the newest piece at each place. Only `now` is written over. From here on it isn't known what
    stands at a place that is sent again, until it is read back: the session may stop before that."""
    pieces, ops, now = unsent(folder), [], None
    if pieces and pieces[0]['n'] == 0:
        now = pieces.pop(0)
    held, size = [], len(json.dumps(now, ensure_ascii=False)) if now else 0
    for p in pieces:
        size += len(json.dumps(p, ensure_ascii=False))
        if size > AT_ONCE and (held or now):
            break
        held.append(p)
    marks, version = _there(_events(folder))
    again = {p['n']: '' for p in ([now] if now else []) + held if marks.get(p['n'])}
    if again:
        with _turn(folder):
            _write_down(folder, _pieces(folder), marks, again, {}, version)
    if now:
        ops.append({'op': 'set', 'path': f'{COLLECTION}/now', 'data': {'sent': stamp, **NOW, 'pieces': [now]}, **({'ifVersion': version} if version else {})})
    if held:
        ops.append({'op': 'set', 'path': f"{COLLECTION}/{held[0]['n']}-{re.sub(r'[^0-9]', '', stamp)}", 'data': {'sent': stamp, 'pieces': held}})
    return ops, len(pieces) - len(held)


def read_documents(text):
    """The pieces in documents as claude.ai's db_query gives them, one JSON object a line, those sent last at the end. Other lines
    are passed over."""
    found = []
    for line in text.split('\n'):
        try:
            document = json.loads(line)
        except ValueError:
            continue
        data = document.get('data', document) if isinstance(document, dict) else {}
        held = data.get('pieces') if isinstance(data, dict) else None
        for p in held if isinstance(held, list) else []:
            if isinstance(p, dict) and isinstance(p.get('n'), int):
                found.append((str(data.get('sent')), {**p, 'version': document['version']} if p['n'] == 0 and 'version' in document else p))
    return [p for _, p in sorted(found, key=lambda one: one[0])]


def _docker_log(since):
    """The test app's log since then, while a check runs; only read."""
    r = subprocess.run(['docker', 'logs', '--timestamps', '--since', since, CONTAINER], capture_output=True, text=True, errors='replace', timeout=60, check=False)
    return r.stdout + r.stderr


def follow(folder, run, check=None, runs=None, log=_docker_log, now=time.time, sleep=time.sleep, say=print):
    """Takes the steps of a check as they happen, and says when there is something to send. Without `check` it waits for the next
    check to begin, and takes nothing before the run has. Ends some seconds after the check has, or when nothing new came for
    half an hour. True when the check ended."""
    runs = runs or RUNS
    before = set(os.listdir(runs)) if not check else ()
    heard, told, untold, named, begun = now(), 0, 0, False, False
    while True:
        check = check or next((os.path.join(runs, f) for f in sorted(os.listdir(runs)) if f not in before and re.match(r'\d{4}-', f)), None)
        ended, begun = False, begun or _begun(_events(folder), run)
        if check and not named:
            _began(check)
            say(f'following {os.path.basename(os.path.normpath(check))}')
            named = True
        if check and begun:
            live = None
            if not os.path.exists(os.path.join(check, APP)):  # a check writes the app's log into its folder only when it ends
                live = log(f'{_began(check):%Y-%m-%dT%H:%M:%SZ}')
            new = take(folder, run, check, live)
            if new:
                heard, untold = now(), untold + new
            with contextlib.suppress(FileNotFoundError):
                ended = live is None and bool(re.search(r'^\S+ \[[^\]]*\] ended: .*\n', _read(os.path.join(check, PROGRESS)), re.M))
        done = ended and now() - heard >= SETTLED
        if untold and (done or now() - told >= TOLD_EVERY):
            say(f'{untold} new steps to send: powerpage.py unsent')
            told, untold = now(), 0
        if done:
            say('the check has ended, and every step of it is in the record')
            return True
        if now() - heard >= GIVE_UP:
            say(f"nothing new for {GIVE_UP // 60} minutes: no longer following{'' if check else ', and no check began'}"
                f"{'' if begun else f', and the record knows no run {run}'}")
            return False
        sleep(EVERY)


def _unsent_command(folder, build):
    powertest.keep(folder)  # so that the page can show how a line read before it was changed by hand
    stamp = datetime.datetime.now(UTC).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    ops, left = batch(folder, stamp)
    untaken = _untaken(folder)
    for run, check, count in untaken:
        print(f'Run {run} ended, and {count} of its steps are not in the record. First: powerpage.py take {build} {run} {check}')
    if not ops:
        print('Nothing else to send.' if untaken else 'Nothing to send: the page has everything.')
        return
    link = next((e.get('link') for e in reversed(_events(folder)) if e['what'] == 'page'), None)
    print(f"Page: {link or 'none yet (docs/agents/power-page.md, Make the page)'}")
    print('1. db_write, with these ops exactly as they are:')
    print(json.dumps(ops, ensure_ascii=False, separators=(',', ':')))
    print(f"2. db_query: collection {COLLECTION}, where {json.dumps({'sent': stamp})}")
    print('3. powerpage.py sent, with the lines the query gave on its standard input')
    print(f'When db_write refuses, as another session was first, nothing was written. db_query: collection {COLLECTION}, where {json.dumps(NOW)}; '
          'give its lines to powerpage.py sent, and run this again.')
    print(f'Then run this again: {left} more are waiting.' if left else 'That is all there is now.')


def main(argv):
    ap = argparse.ArgumentParser(prog='powerpage.py', description="Power Test's page: docs/agents/power-page.md")
    sub = ap.add_subparsers(dest='do', required=True)
    for do, about, more in (('take', 'put what a check has done so far into the record', ('run', 'check')), ('follow', 'the same, as it happens', ('run', 'check?')),
                            ('unsent', 'what to send now', ()), ('sent', 'count what was read back (standard input) as sent', ()),
                            ('link', "write the page's link down", ('link',)), ('work', 'a line about the building', ('part', 'words'))):
        p = sub.add_parser(do, help=about)
        p.add_argument('ticket', type=int)
        p.add_argument('branch')
        for a in more:
            p.add_argument(a.rstrip('?'), **({'nargs': '?'} if a.endswith('?') else {}), **({'type': int} if a == 'run' else {}), **({'choices': list(WORK)} if a == 'part' else {}))
    a = ap.parse_args(argv)
    folder = powertest.folder(a.ticket, a.branch)
    if a.do not in ('work', 'link') and not os.path.isdir(folder):
        print(f'{folder} is not there: is this the right ticket and branch?')
        return 2
    try:
        if a.do == 'take':
            print(f'{take(folder, a.run, a.check)} new steps')
        elif a.do == 'follow':
            return 0 if follow(folder, a.run, a.check, say=lambda words: print(words, flush=True)) else 1
        elif a.do == 'unsent':
            _unsent_command(folder, f'{a.ticket} {a.branch}')
        elif a.do == 'sent':
            pieces = read_documents(sys.stdin.read())
            if not pieces:
                print('Nothing could be read: give the lines that db_query gave, as they came. Nothing counts as sent.')
                return 2
            print(f'{sent(folder, pieces)} pieces are on the page, read back. {_capital(waiting(folder)) or "Nothing is missing"}.')
        elif a.do == 'link':
            powertest.add(folder, 'page', link=a.link)
        else:
            powertest.add(folder, 'work', part=a.part, words=a.words)
    except Refused as e:
        print(f'Nothing was taken: {e}.')
        return 2
    except cleansearch.CannotRun as e:
        print(f'Nothing is given out: the search for keys cannot run, as {e}.')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

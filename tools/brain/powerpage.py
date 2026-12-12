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

URL = re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s\"'<>]+", re.I)
MAIL = re.compile(r"[\w.%+'-]+@((?:[a-z0-9-]+\.)+[a-z]{2,})(?![a-z0-9])", re.I)
PRIVATE_KEY = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY.*?(?:END [A-Z ]*PRIVATE KEY-*|\Z)', re.S)
SAID_KEY = re.compile(r'(?i)\b(?:api[ _-]?key|password|passwd|secret|token)\b["\']?\s*[=:]\s*["\']?(?=\S*\d)[^\s"\',;]{6,}')
LONG_KEY = re.compile(r'(?<![A-Za-z0-9])(?=[A-Za-z]*[0-9])(?=[0-9]*[A-Za-z])[A-Za-z0-9]{24,}(?![A-Za-z0-9])')  # no word of a person's
UUID = re.compile(r'(?i)(?<![a-z0-9])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![a-z0-9])')
# An address without its https://. Only the endings people use, so a file's or a release's name stays.
HOST = re.compile(r'(?i)(?<![\w.@/-])(?:www\.[\w-]+(?:\.[\w-]+)+|(?!(?:www\.)?github\.com\b)(?:[a-z0-9-]+\.)+(?:com|net|org|info|io|xyz|test|local|lan|co\.[a-z]{2}))'
                  r'(?![\w-]|\.\w)(?::\d+)?(?:/[^\s"\'<>]*)?')
IP = re.compile(r'(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?![\w]|\.\d)(?::\d+)?(?:/[^\s"\'<>]*)?')


def _out(what):
    return f'[left out: {what}]'


def _address(m):
    """A web address taken out, but not the full stop or bracket of the sentence it stands in."""
    return _out('a web address') + re.search(r"[.,;:!?)\]}]*$", m[0])[0]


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
        for rx in (PRIVATE_KEY, known, *shapes, SAID_KEY, UUID, LONG_KEY):
            value = rx.sub(_out('a key'), value)
        value = MAIL.sub(lambda m: m[0] if cleansearch.FILE_NAME.search(m[1].lower().encode()) else _out('a login'), value)
        return IP.sub(_address, HOST.sub(_address, value))
    return clean


# --------------------------------------------------------------------------- one check, step by step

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


def _app_steps(text):
    """The app's steps in a log, in its order: (when, words, name), words None for one that is only counted."""
    out, skipped = [], {}
    for line in text.split('\n')[:-1]:  # the last one is still being written
        stamp, line = STAMP.match(line), DOCKER_TS_RE.sub('', line)  # Docker cuts a long line and puts its time in the middle
        reason = SKIPPED.search(line)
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
            skipped[step.get('title')] = len(out)
        out.append((f"{stamp[1]}{(stamp[2] or '.0').ljust(4, '0')}Z" if stamp else None, words, named[1] if named else NO_NAME))
    return out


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


def steps(check_folder, app_log=None):
    """(shown, counted) of one check: [{'when', 'words'}] in the order it happened, `when` in world time with its date, and
    {name: how many} of the steps that are only counted. Each step of the app and each line of progress.log is in one of
    the two. `app_log` is the app's log so far, for a check that has not written it into its folder yet."""
    folder = os.path.basename(os.path.normpath(check_folder))
    start = re.match(r'\d{4}-\d\d-\d\dT\d{6}Z', folder)
    if not start:
        raise ValueError(f"{folder}: not a check's folder (its name starts with the time it began)")
    texts = {}
    for name in (APP, PROGRESS):
        try:
            texts[name] = _read(os.path.join(check_folder, name))
        except FileNotFoundError:
            texts[name] = app_log or '' if name == APP else ''
    start = datetime.datetime.strptime(start[0], '%Y-%m-%dT%H%M%SZ').replace(tzinfo=UTC)
    clean, shown, counted = _search(), [], Counter()
    for when, words, name in _in_order(_app_steps(texts[APP]), _progress_steps(texts[PROGRESS], start)):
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


def take(folder, run, check_folder, app_log=None):
    """Puts what the check has done so far, and is not in the record yet, there as `step` events. Gives how many it added."""
    check = os.path.basename(os.path.normpath(check_folder))
    with _turn(folder):
        shown, counted = steps(check_folder) if app_log is None else steps(check_folder, app_log)
        there, named = Counter(), Counter()
        for e in _events(folder):
            if e['what'] == 'step' and e.get('run') == run and e.get('check') == check:
                if e.get('words'):
                    there[e['when'], _bare(e['words'])] += 1
                else:
                    named[e['name']] += e['count']
        added = 0
        for s in shown:
            key = s['when'], _bare(s['words'])
            if there[key]:
                there[key] -= 1
                continue
            powertest.add(folder, 'step', run=run, check=check, **s)
            added += 1
        for name, count in counted.items():
            if count > named[name]:
                powertest.add(folder, 'step', run=run, check=check, name=name, count=count - named[name])
                added += count - named[name]
    return added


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


def _the_list(folder, events):
    """(the list as it is now, what is wrong with its file). When the file can't be read, the list the record kept last."""
    kept = [e['list'] for e in events if e['what'] in ('list-changed', 'round') and isinstance(e.get('list'), dict)]
    try:
        with open(os.path.join(folder, 'list.toml'), 'rb') as f:
            return tomllib.load(f), '', kept
    except FileNotFoundError:
        return (kept[-1] if kept else {}), 'The list is not there yet' if not kept else "The list's file is gone: this is how it was last", kept
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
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
    if listed.get('kind') == 'bug':
        return {'state': 'not needed', 'when': None, 'why': listed.get('why_bug') or ''}
    given = next((e for e in reversed(events) if e['what'] == 'yes'), None)
    try:
        codes = {code for code, _ in powertest.missing('start', ticket, branch)}
    except Exception:  # noqa: BLE001  said on the page: it can't tell
        codes = {'cannot-tell'}
    state = 'changed' if 'yes-changed' in codes else 'missing' if 'yes' in codes or not given else 'cannot tell' if 'cannot-tell' in codes else 'given'
    return {'state': state, 'when': given and given['at'], 'why': ''}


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
        elif what == 'owner-change':
            words = f"You changed the list: {e.get('words') or ''}"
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
    begun = any(e['what'] in ('started', 'work', 'run', 'merged', 'released') for e in events)
    waits = []
    if yes['state'] == 'changed':
        waits.append('Your yes: the list was changed after you gave it')
    elif yes['state'] == 'missing' and (not missing or begun):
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
    """({place: mark} of what was read back from the page, the version its place 0 had there)."""
    marks, version = {}, None
    for e in events:
        if e['what'] == 'sent':
            marks.update({int(n): mark for n, mark in e.get('got', {}).items()})
            version = e.get('version', version)
    return marks, version


def unsent(folder):
    """The pieces that are not on the page yet, or stand there otherwise, by their places."""
    marks, _ = _there(_events(folder))
    return [p for n, p in sorted(_pieces(folder).items()) if marks.get(n) != _mark(p)]


def sent(folder, read_back):
    """Counts as sent the pieces of `read_back`, as they were read back from the page: only what stands there as it should.
    `upto` is the last number up to which nothing is missing. Gives how many places are new."""
    with _turn(folder):
        events = _events(folder)
        (marks, version), first, pieces = _there(events), _first_words(events), _pieces(folder)
        got, said, seen = {}, {}, version
        for p in read_back:
            n, mark = p.get('n'), _mark(p)
            if n not in pieces or p.get('what') != pieces[n]['what']:
                continue
            if n == 0:
                seen = p.get('version', seen)
            if p['what'] == 'said' and n not in first and p.get('mark') == mark:  # whole, as it was sent: what it first said
                said[n] = [p['who'], p['words']]
            if mark == _mark(pieces[n]) and marks.get(n) != mark:
                got[n] = mark
        if not (got or said or seen != version):
            return 0
        upto = 0
        for n in sorted(pieces)[1:]:
            if {**marks, **got}.get(n) != _mark(pieces[n]):
                break
            upto = n
        powertest.add(folder, 'sent', upto=upto, got=got, said=said, version=seen)
        return len(got)


def waiting(folder):
    """How many steps are not on the page yet, in words for "ready to merge"; '' when nothing is missing."""
    pieces = unsent(folder)
    count = sum(p.get('count', 1) for p in pieces if p['what'] == 'step')
    if count:
        return f"{count} {'step is' if count == 1 else 'steps are'} not on the page yet"
    return 'the page does not show the newest yet' if pieces else ''


# --------------------------------------------------------------------------- for a session: what to send, and a running check

COLLECTION = 'page'  # the documents on claude.ai: `now`, and one for each batch sent, {sent: <time>, pieces: [...]}
AT_ONCE = 9000  # letters in one call: a session has to write them all out
RUNS = os.path.expanduser('~/kaijuflow-notes/brain-runs')
CONTAINER = 'kaijuflow-test'
EVERY, TOLD_EVERY, SETTLED, GIVE_UP = 3, 15, 12, 1800  # seconds


def batch(folder, stamp):
    """(the writes to send now, how many pieces are left after them). A batch is a new document each time, so sending one twice
    does no harm: the page takes the newest piece at each place. Only `now` is written over."""
    pieces, ops, now = unsent(folder), [], None
    if pieces and pieces[0]['n'] == 0:
        now = pieces.pop(0)
    held, size = [], len(json.dumps(now, ensure_ascii=False)) if now else 0
    for p in pieces:
        size += len(json.dumps(p, ensure_ascii=False))
        if size > AT_ONCE and (held or now):
            break
        held.append(p)
    if now:
        _, version = _there(_events(folder))
        ops.append({'op': 'set', 'path': f'{COLLECTION}/now', 'data': {'sent': stamp, 'pieces': [now]}, **({'ifVersion': version} if version else {})})
    if held:
        ops.append({'op': 'set', 'path': f"{COLLECTION}/{held[0]['n']}-{re.sub(r'[^0-9]', '', stamp)}", 'data': {'sent': stamp, 'pieces': held}})
    return ops, len(pieces) - len(held)


def read_documents(text):
    """The pieces in documents as claude.ai's db_query or db_get gives them, one JSON object a line. Other lines are passed over."""
    pieces = []
    for line in text.split('\n'):
        try:
            document = json.loads(line)
        except ValueError:
            continue
        data = document.get('data', document) if isinstance(document, dict) else {}
        held = data.get('pieces') if isinstance(data, dict) else None
        for p in held if isinstance(held, list) else []:
            if isinstance(p, dict) and isinstance(p.get('n'), int):
                pieces.append({**p, 'version': document['version']} if p['n'] == 0 and 'version' in document else p)
    return pieces


def _docker_log(since):
    """The test app's log since then, while a check runs; only read."""
    r = subprocess.run(['docker', 'logs', '--timestamps', '--since', since, CONTAINER], capture_output=True, text=True, errors='replace', timeout=60, check=False)
    return r.stdout + r.stderr


def follow(folder, run, check=None, runs=None, log=_docker_log, now=time.time, sleep=time.sleep, say=print):
    """Takes the steps of a check as they happen, and says when there is something to send. Without `check` it waits for the next
    check to begin. Ends some seconds after the check has, or when nothing new came for half an hour. True when the check ended."""
    runs = runs or RUNS
    before = set(os.listdir(runs)) if not check else ()
    heard, told, untold = now(), 0, 0
    while True:
        check = check or next((os.path.join(runs, f) for f in sorted(os.listdir(runs)) if f not in before and re.match(r'\d{4}-', f)), None)
        ended = False
        if check:
            live = None
            if not os.path.exists(os.path.join(check, APP)):  # a check writes the app's log into its folder only when it ends
                day, clock = os.path.basename(os.path.normpath(check))[:17].split('T')
                live = log(f'{day}T{clock[:2]}:{clock[2:4]}:{clock[4:6]}Z')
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
            say(f"nothing new for {GIVE_UP // 60} minutes: no longer following{'' if check else ', and no check began'}")
            return False
        sleep(EVERY)


def _unsent_command(folder):
    stamp = datetime.datetime.now(UTC).isoformat(timespec='milliseconds').replace('+00:00', 'Z')
    ops, left = batch(folder, stamp)
    if not ops:
        print('Nothing to send: the page has everything.')
        return
    link = next((e.get('link') for e in reversed(_events(folder)) if e['what'] == 'page'), None)
    print(f"Page: {link or 'none yet (docs/agents/power-page.md, Make the page)'}")
    print('1. db_write, with these ops exactly as they are:')
    print(json.dumps(ops, ensure_ascii=False, separators=(',', ':')))
    print(f"2. db_query: collection {COLLECTION}, where {json.dumps({'sent': stamp})}")
    print('3. powerpage.py sent, with the lines the query gave on its standard input')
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
            _unsent_command(folder)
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
    except cleansearch.CannotRun as e:
        print(f'Nothing is given out: the search for keys cannot run, as {e}.')
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

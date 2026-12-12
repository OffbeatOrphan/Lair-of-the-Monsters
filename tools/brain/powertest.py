"""Power Test's core (#885): the list of a change, its record, and what is still missing before it may start, be called ready or
go in. `powergate.py` asks it for the tools that refuse (kf-agent, prwatch.py, kf-merge, the guard), powerpage.py for the page (#884).
The way of working: docs/agents/power-test.md. The switch and the owner's window: powerswitch.py.

    powertest.py new <ticket>                     an empty list for this branch, to be filled in
    powertest.py missing <stage> <ticket>         what is missing for `start`, `ask-yes`, `ready` or `merge`
    powertest.py add <ticket> <event> '<JSON>'    one event into the record
    powertest.py ask-yes <ticket>                 the owner's window for the list (waits for hours: run it in the background)
    powertest.py let-in <ticket> <line>           the owner's window for a line that was not checked (the same)
    powertest.py results <ticket>                 the results in words
    powertest.py after-merge <ticket>             what still waits after the merge; puts the ticket's label right
    powertest.py gate '<JSON>'                    the tools' question; the answer is one line of JSON (gate())
`--branch <name>` after any of them names a branch other than the current one.

Two files per change, in the private notes, `~/kaijuflow-notes/builds/<ticket>/<branch>/` (a `/` in the branch as `-`):
- `list.toml`, by hand: TOP, LINE, TEST and PROOF below are all the words it knows;
- `record.jsonl`, only through add(): what happened, one line each with `n`, `at`, `what`, `by` and `job`. Nothing is taken out.
  add() and missing() first put a copy of the list in it (`list-changed`) when it changed. What came first goes by `n`.
Beside them `runs/<n>/`: what run n left; a yes counts only when the words to look for stand in there.

Nobody writes "ready" anywhere: missing() works it out each time, and what it can't tell is never "nothing is missing".
The owner's yes counts only from the place where their window keeps it (powerswitch.PLACE). Known limit, as the guard's: it is against
forgetting and shortcuts. What a window showed in which they typed a change stands in the record only.

    python3 -I -m unittest discover -s tools/brain -p 'test_powertest*.py'
"""
import contextlib
import fcntl
import glob
import json
import os
import re
import subprocess
import sys
import time
import tomllib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # python3 -I leaves it off sys.path
import powerswitch  # noqa: E402

REPO = os.path.dirname(os.path.dirname(HERE))  # gh and git are always asked from here, whatever folder the asker is in
SECONDS = 6  # for one answer of git or gh; powergate.py gives 8 in all
TRIES = 3  # after so many runs that could not see a line, the owner may be asked to let it in
LABEL = 'power-test:after-merge'  # on a ticket with a line that can only be seen after the merge, until it has its yes
WITHOUT = 'without Power Test'
JOBS = ('build', 'fix')  # the jobs that need a list, as powergate.py's
now = time.time

TOP = {'ticket': int, 'also': [int], 'branch': str, 'kind': str, 'why_bug': str, 'downloads': str, 'open': [str], 'line': [dict], 'test': [dict]}
LINE = {'id': str, 'see': str, 'fooled': [str], 'after_merge': str}
TEST = {'id': str, 'covers': [str], 'words': str, 'proof': [dict], 'where': str, 'run': str, 'never_failed': str}
PROOF = {'line': str, 'see': str, 'find': str}
MAY_LACK = {'also', 'open', 'why_bug', 'after_merge', 'never_failed'}  # an empty one says the same as none
KINDS, PLACES = ('change', 'bug'), ('github', 'laptop', 'live')
EMPTY = '''ticket = {ticket}
also = []                  # a spec's other tickets
branch = {branch}
kind = "change"            # or "bug": a fix that adds no new rule or choice; then why_bug says why, in one line
why_bug = ""
downloads = ""             # "none", or: what, from where, about how big
open = []                  # what is still unsolved, in words; the owner sees it first

[[line]]
id = "L1"                  # never used again for another line
see = ""                   # what the owner should see
fooled = [""]              # how it could look true and still be broken
after_merge = ""           # only when it can't be seen before the merge: who looks, and when

[[test]]
id = "T1"
covers = ["L1"]
words = ""                 # the test, as the owner reads it, and what was used again for it
proof = [{{ line = "L1", see = "", find = "" }}]  # what has to be seen, and the words the run's log must hold
where = "github"           # or "laptop", or "live": played for real
run = ""                   # the test's file, or how it is run
never_failed = ""          # only for a live test no check of ours ever saw fail: why
'''

# What an agent may add by hand; the rest of the events come from this program and kf-agent.
BY_HAND = ('said', 'round', 'tests-made', 'fail-seen', 'review-said', 'run', 'run-end', 'step', 'result', 'page', 'sent', 'work', 'started', 'released')
NEEDS = {'said': ('who', 'words'), 'round': ('round', 'changed'), 'tests-made': ('commit', 'tests'), 'fail-seen': ('test', 'commit', 'how', 'saw'), 'review-said': ('about', 'answer'),
         'run': ('run', 'commit'), 'run-end': ('run', 'how'), 'result': ('run', 'line', 'answer')}
# The only words these take: a "No" or "not a bug" that nobody reads would be a no that nobody hears.
WORDS = {'review-said': {'about': ('fail', 'bug'), 'answer': ('yes', 'no')}, 'result': {'answer': ('yes', 'no', 'not checked')},
         'run-end': {'how': ('passed', 'failed', 'cut off')}, 'fail-seen': {'how': ('before', 'taken-out', 'record')}}

# Only notes (settled before the build): what needs no list. Power Test's own pages are never just notes.
NOTE = re.compile(r'(?:docs|tools/brain/docs|tools/brain/casebook)/.+\.md|GLOSSARY\.md|tools/brain/(?:README|RUNBOOK)\.md')
OWN_PAGES = {'docs/agents/power-test.md', 'docs/agents/power-page.md', 'docs/agents/builder-brief.md', 'docs/agents/review-brief.md', 'CLAUDE.md'}
CASEBOOK, RULES = 'tools/brain/casebook/', 'tools/brain/docs/rules.md'
NAMES_IT = re.compile(r'power[ -]?test|power(?:gate|switch|page)', re.I)

# A line of a log that names a test which did not run, or did not pass: no proof, whatever it names.
NOT_RUN = re.compile(r'#\s*(?i:skip|todo)\b|\.\.\.\s*(?:skipped|FAIL|ERROR|expected failure)|\b(?:SKIPPED|FAILED)\b|^\s*(?:not ok\b|[✖✗×↓﹣○])')
# Lines that only announce a test: Node's, and unittest's name of one (`test_a (m.X.test_a)`), whose docstring, output and result come after it.
ANNOUNCED = re.compile(r'\s*#\s*Subtest:')
UNITTEST = re.compile(r'\w+ \([\w.]+\)(?: \.\.\.|$)')
PASSED, NO_PASS = re.compile(r'(?:^|\W)ok$'), re.compile(r'(?:^|\.\.\. )(?:skipped\b|FAIL$|ERROR$|expected failure$|unexpected success$)')
STAMPED = re.compile(r'^(?:[^\t]*\t[^\t]*\t)?\ufeff?\d{4}-\d\d-\d\dT[\d:.]+Z ')  # what GitHub puts before each line of a log
CLOSES = r'(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\b:?\s+(?:[\w.-]+/[\w.-]+#|#|GH-|https://github\.com/[\w.-]+/[\w.-]+/issues/){}(?!\d)'


class CannotTell(Exception):
    """Something could not be read, so nobody can say whether anything is missing."""


# --- the two files

def notes():
    return os.path.expanduser('~/kaijuflow-notes')


def folder(ticket, branch):
    return os.path.join(notes(), 'builds', str(ticket), branch.replace('/', '-'))


def read_list(where):
    """The list in the folder `where`, or None when there is none. CannotTell when it can't be read."""
    try:
        with open(os.path.join(where, 'list.toml'), 'rb') as f:
            return tomllib.load(f)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError) as e:
        raise CannotTell(f"the list {where}/list.toml can't be read: {e}") from e


def record(where):
    """Every event of the record, oldest first."""
    try:
        with open(os.path.join(where, 'record.jsonl'), encoding='utf-8') as f:
            events = [json.loads(line) for line in f if line.strip()]
    except (FileNotFoundError, NotADirectoryError):
        return []
    except (OSError, ValueError) as e:
        raise CannotTell(f"the record {where}/record.jsonl can't be read: {e}") from e
    if not all(isinstance(e, dict) and isinstance(e.get('n'), int) and 'what' in e for e in events):
        raise CannotTell(f'the record {where}/record.jsonl holds a line that is no event')
    return events


def add(where, what, **fields):
    """Puts one event into the record, and gives it back. Who wrote it comes from kf-agent's record, never from `fields`."""
    return _write(where, {'what': what, **fields})


def keep(where):
    """A copy of the list into the record, when it is another than the last one kept."""
    _write(where, None)


def _write(where, event):
    os.makedirs(where, exist_ok=True)
    said = None
    with contextlib.suppress(CannotTell):  # add() goes on with a broken list; missing() says that it is broken
        said = read_list(where)
    with open(os.path.join(where, 'record.jsonl'), 'a', encoding='utf-8') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        events = record(where)
        n, last, out = max((e['n'] for e in events), default=0), next((e.get('list') for e in reversed(events) if e['what'] == 'list-changed'), None), []
        agent = os.environ.get('KF_AGENT') or ''
        for one in ({'what': 'list-changed', 'list': said} if said is not None and _same(said) != _same(last) else None), event:
            if one:
                n += 1
                out.append({'n': n, 'at': powerswitch.stamp(now()), **{k: v for k, v in one.items() if k not in ('n', 'at')}, 'by': agent, 'job': _job(agent)})
        f.write(''.join(json.dumps(one, ensure_ascii=False, default=str) + '\n' for one in out))
        f.flush()
    return out[-1] if out else None


def _same(said):
    return json.dumps(said, sort_keys=True, default=str)


def _agent(name):
    """kf-agent's record of an agent, {} when there is none."""
    try:
        with open(os.path.join(notes(), 'agents', re.sub(r'[^A-Za-z0-9._-]', '_', name) + '.json'), encoding='utf-8') as f:  # kf_state.path_of's name
            got = json.load(f)
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _job(agent):
    return (_agent(agent).get('job') or '') if agent else ''


# --- the list: is it whole, and what the owner is shown of it

def wrong(said):
    """What in the list is no list: an unknown word, a wrong kind of value, two parts of one name. Nothing more is looked at then."""
    def check(one, words, where):
        for key, value in one.items():
            kind = words.get(key)
            if kind is None:
                out.append(f"{where} has a word nobody knows: {key}")
            elif not isinstance(value, kind if isinstance(kind, type) else list) or isinstance(value, bool) or \
                    isinstance(kind, list) and not all(isinstance(v, kind[0]) and not isinstance(v, bool) for v in value):
                out.append(f"{where}: {key} is not written as it should be")
    out = []
    check(said, TOP, 'the list')
    if out:
        return out
    for part, words in ('line', LINE), ('test', TEST):
        ids = [one.get('id') for one in said.get(part, [])]
        for one in said.get(part, []):
            check(one, words, f"{part} {one.get('id') or '(without an id)'}")
            if not one.get('id') or ids.count(one['id']) > 1:
                out.append(f"a {part} has no id of its own ({one.get('id') or 'none'})")
    if out:
        return out
    lines = {x['id'] for x in said.get('line', [])}
    for t in said.get('test', []):
        for p in t.get('proof', []):
            check(p, PROOF, f"the proof of test {t['id']}")
        out += [f"test {t['id']} names {x}, which is no line of the list" for x in dict.fromkeys([*t.get('covers', []), *(p.get('line') for p in t.get('proof', []))]) if x not in lines]
        if t.get('where') not in PLACES:
            out.append(f"test {t['id']} does not say where it runs ({', '.join(PLACES)})")
    if said.get('kind') not in KINDS:
        out.append(f"the list's kind is none of {', '.join(KINDS)}")
    return out


def empty(said):
    """What the list still lacks."""
    def has(text):
        return bool((text or '').strip())
    out, tests = [], said.get('test', [])
    if not said.get('line'):
        out.append('the list has no lines')
    for x in said.get('line', []):
        name = f"line {x['id']}"
        if not has(x.get('see')):
            out.append(f'{name} does not say what the owner should see')
        if not any(map(has, x.get('fooled', []))):
            out.append(f'{name} does not say how it could fool us')
        mine = [t for t in tests if x['id'] in t.get('covers', [])]
        if not mine:
            out.append(f'{name} has no test')
        for t in mine:
            proof = [p for p in t.get('proof', []) if p['line'] == x['id']]
            if not proof or not all(has(p.get('see')) and has(p.get('find')) for p in proof):
                out.append(f"test {t['id']} does not say what proves {name} (what has to be seen, and the words to find)")
    for t in tests:
        out += [f"test {t['id']} does not say {what}" for key, what in (('words', 'in words what is done'), ('run', 'how it is run')) if not has(t.get(key))]
    if not has(said.get('downloads')):
        out.append('the list says nothing of downloads ("none" is an answer)')
    if said['kind'] == 'bug' and not has(said.get('why_bug')):
        out.append('it is called just a bug, without the one line why (why_bug)')
    return out


def parts(said):
    """What the owner says yes to, {id: words}: every line, every test, what proves each line, and the downloads."""
    out = {f"line:{x['id']}": line_words(x) for x in said['line']}
    for t in said['test']:
        real = f"\nPlayed for real.{' Never seen to fail: ' + t['never_failed'].strip() if (t.get('never_failed') or '').strip() else ''}" if t['where'] == 'live' else ''
        out[f"test:{t['id']}"] = f"Test {t['id']}, for {', '.join(t['covers'])}: {t['words'].strip()}{real}"
        for x in t['covers']:
            out[f"proof:{t['id']}:{x}"] = '\n'.join(f"A yes to {x} in test {t['id']} needs: {p['see'].strip()}\nLooked for in its log: {p['find']}" for p in t['proof'] if p['line'] == x)
    out['downloads'] = f"Downloads: {said['downloads'].strip()}"
    if said.get('also'):
        out['also'] = 'Also for ' + ', '.join(f'#{n}' for n in said['also'])
    return out


def line_words(x):
    after = (x.get('after_merge') or '').strip()
    return f"What you should see, {x['id']}: {x['see'].strip()}" + (f'\nIt can only be seen after the merge: {after}' if after else '')


def name_of(part):
    kind, _, rest = part.partition(':')
    test, _, line = rest.partition(':')
    return {'proof': f'what proves line {line} in test {test}', 'downloads': 'the downloads', 'also': 'the other tickets', 'open': 'what is unsolved'}.get(kind, f'{kind} {rest}')


# --- the owner's yes

def kept(ticket, branch, kind):
    """The owner's answers of one kind for this change, from the one place agents can't write. `fix/lamp` and `fix-lamp` share a file."""
    try:
        with open(powerswitch.place('yes', f'{ticket}-{branch}.jsonl'.replace('/', '-')), encoding='utf-8') as f:
            found = [json.loads(line) for line in f if line.strip()]
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        raise CannotTell(f"the owner's answers can't be read: {e}") from e
    return [one for one in found if (one['kind'], one['ticket'], one['branch']) == (kind, ticket, branch)]


def seen(ticket, branch, events):
    """What the owner last saw of each part, {id: words}, and of what is unsolved: what they said yes to, and what stood in a window in
    which they typed a change. A window with the whole list starts anew; one with changes has `was` in each part."""
    shown = [(e['at'], e['parts'], e.get('open')) for e in events if e['what'] == 'asked' and (e.get('kind'), e.get('answer')) == ('yes', 'change')]
    saw, unsolved = {}, []
    for _, some, unsolved_then in sorted([*shown, *((k['at'], k['parts'], k.get('open')) for k in kept(ticket, branch, 'yes'))], key=lambda one: one[0]):
        if not any('was' in p for p in some):
            saw = {}
        saw.update({p['id']: p.get('says') or '' for p in some if p['id'] != 'open'})
        unsolved = unsolved_then or []
    return {k: v for k, v in saw.items() if v}, unsolved


def changes(said, saw, unsolved):
    """What differs from what the owner saw, as the window shows it."""
    is_, new = parts(said), [o for o in said.get('open', []) if o not in unsolved]
    return [*([{'id': 'open', 'says': 'Still unsolved: ' + '; '.join(new), 'was': ''}] if new else []),
            *({'id': k, 'says': v, 'was': saw.get(k, '')} for k, v in is_.items() if saw.get(k) != v), *({'id': k, 'says': '', 'was': v} for k, v in saw.items() if k not in is_)]


def yes_missing(ticket, branch, said, events, why=''):
    """What stands between this list and the owner's yes: [(code, words)]."""
    yes, change = kept(ticket, branch, 'yes'), next((e for e in reversed(events) if e['what'] == 'owner-change'), None)
    ours = next((e for e in reversed(events) if e['what'] == 'yes'), None)
    if not yes or change and yes[-1]['at'] <= change['at']:
        asked = next((e for e in reversed(events) if e['what'] == 'asked' and e.get('kind') == 'yes'), None)
        words = "no yes of the owner's was found" if not yes else 'the owner typed a change after their last yes, so it needs a new yes'
        if asked:
            words += f"; they were asked on {local(asked['asked_at'])}: {({'change': 'they typed a change'}).get(asked['answer'], asked['answer'])}"
        elif ours and not yes:
            words += ", though the build's own file says there is one: only their click in the window counts"
        return [('yes', why + words)]
    differ = changes(said, *seen(ticket, branch, events))
    if not differ:
        return []
    words = f"not what the owner said yes to: {', '.join(name_of(p['id']) for p in differ)} (ask again: the window shows only that)"
    if ours and {p['id']: p.get('says') for p in ours['parts']} != {p['id']: p.get('says') for p in yes[-1]['parts']}:
        words += "; the build's own file and the owner's own place differ, and the owner's counts"
    return [('yes-changed', why + words)]


def local(at):
    from zoneinfo import ZoneInfo
    when = powerswitch.moment(at).astimezone(ZoneInfo('America/Chicago'))
    return f"{when:%A, %B} {when.day}, {when:%I:%M %p}".replace(', 0', ', ')


def ask_yes(ticket, branch):
    """Opens the owner's window for the list, or for what changed since they saw it. What powerswitch.ask gives, or {'answer': 'not asked',
    'missing': [(code, words)]} with no window when something has to come first."""
    gap = missing('ask-yes', ticket, branch)
    if gap:
        return {'answer': 'not asked', 'missing': gap}
    where = folder(ticket, branch)
    said, events = read_list(where), record(where)
    if not yes_missing(ticket, branch, said, events):
        return {'answer': 'not asked', 'missing': [('yes', 'the owner has already said yes to this very list')]}
    saw, unsolved = seen(ticket, branch, events)
    return _ask(where, 'yes', ticket, branch, (changes(said, saw, unsolved) if saw else []) or [{'id': k, 'says': v} for k, v in parts(said).items()], said.get('open', []))


def ask_let_in(ticket, branch, line):
    """Opens the owner's window for one line that was not checked; as ask_yes()."""
    try:
        gap = let_in_missing(ticket, branch, line)
        if gap:
            return {'answer': 'not asked', 'missing': gap}
        where = folder(ticket, branch)
        said = _whole(where)
        x = next(x for x in said['line'] if x['id'] == line)
        return _ask(where, 'let-in', ticket, branch, [{'id': f'line:{line}', 'says': line_words(x)},
                                                      {'id': f'why:{line}', 'says': f"Runs that could not see it: {tries(said, where, line)}. {results(where)[line]['why']}"}], [], line)
    except CannotTell as e:
        return {'answer': 'not asked', 'missing': [('cannot-tell', f"can't tell: {e}")]}


def let_in_missing(ticket, branch, line):
    where = folder(ticket, branch)
    said = _whole(where)
    x = next((x for x in said['line'] if x['id'] == line), None)
    if not x:
        return [('part', f'the list has no line {line}')]
    if empty(said):
        return [('part', one) for one in empty(said)]
    answer = results(where)[line]
    if answer['answer'] == 'no':
        return [('no', f"line {line} is a no ({x['see']}): that is fixed, never let in")]
    if answer['answer'] == 'yes':
        return [('not-checked', f'line {line} has its yes')]
    tried = tries(said, where, line)
    if tried < TRIES and not (x.get('after_merge') or '').strip():
        return [('not-checked', f"line {line} was tried {tried} of {TRIES} times ({x['see']}): make a test that can see it")]
    return []


def _ask(where, kind, ticket, branch, some, unsolved, line=None):
    try:
        title = json.loads(gh('issue', 'view', str(ticket), '--json', 'title'))['title']
    except CannotTell as e:
        return {'answer': 'not asked', 'missing': [('cannot-tell', f"can't tell the ticket's name: {e}")]}
    got = powerswitch.ask(kind, ticket=ticket, branch=branch, title=title, parts=some, open=unsolved)
    add(where, 'asked', kind=kind, answer=got['answer'], why=got['why'], asked_at=got['at'], parts=some, open=unsolved, **({'line': line} if line else {}))
    if got['answer'] == 'yes':
        add(where, 'yes', parts=some, open=unsolved) if kind == 'yes' else add(where, 'owner-let-in', line=line)
    elif got['answer'] == 'change':
        add(where, 'owner-change', words=got['words'], lines=got['lines'])
    return got


def _whole(where):
    """The list, when it is there and can be used; what it does not say yet is empty in it."""
    said = read_list(where)
    if said is None or wrong(said):
        raise CannotTell(f'{where}/list.toml is no list that can be used')
    return filled(said)


def filled(said):
    """The list with every word it may hold; the ones it lacks are empty."""
    def fill(one, words):
        return {**{key: [] if isinstance(kind, list) else '' for key, kind in words.items()}, **one}
    said = fill(said, TOP)
    return {**said, 'line': [fill(x, LINE) for x in said['line']], 'test': [{**(one := fill(t, TEST)), 'proof': [fill(p, PROOF) for p in one['proof']]} for t in said['test']]}


# --- the runs and what counts as a yes

def runs(events):
    """Every run in order: {'run', 'commit', 'n', 'at', 'how', 'why', 'changed'}; `how` is '' while nobody wrote down its end."""
    out = []
    for e in events:
        if e['what'] == 'run':
            out.append({'run': e.get('run'), 'commit': e.get('commit') or '', 'n': e['n'], 'at': e['at'], 'how': '', 'why': '', 'changed': e.get('changed') or ''})
        elif e['what'] == 'run-end':
            for one in [r for r in out if r['run'] == e.get('run')][-1:]:
                one.update(how=e.get('how') or '', why=e.get('why') or '', changed=e.get('changed') or one['changed'])
    return out


def how_of(run, all_runs):
    """How a run ended, in words."""
    if run['how'] == 'passed':
        return 'passed'
    ended = run['how'] or ('cut off' if run is not all_runs[-1] else 'has not ended')
    return f"{ended}: {run['why'] or 'what stopped it is missing'}" if ended != 'has not ended' else ended


def tries(said, where, line):
    """How many runs looked at the line and could not see it: no `no`, and no yes that counted by the list as it was then."""
    events, by_run = record(where), {}
    for e in events:
        if e['what'] == 'result' and e.get('line') == line:
            by_run.setdefault(e.get('run'), []).append(e)
    count = 0
    for mine in by_run.values():
        then = _list_at(events, mine[0]['n'])
        count += _answer(where, filled(then) if then and not wrong(then) else said, events, line, mine)['answer'] == 'not checked'
    return count


def _list_at(events, n):
    """The list as it was at event `n`; {} when none was kept by then."""
    return next((e['list'] for e in reversed(events) if e['what'] == 'list-changed' and e['n'] < n), {})


def results(where):
    """Each line's answer, {id: {'answer', 'wanted', 'got', 'when', 'run', 'why'}}. `yes` only when what had to be seen stands in what
    a run left that passed from start to end, and was written in the list before that run began; else `not checked`, and `why` says so.
    An earlier fail of the same version stands in `why` beside a yes."""
    said, events = _whole(where), record(where)
    return {x['id']: _answer(where, said, events, x['id'], [e for e in events if e['what'] == 'result' and e.get('line') == x['id']]) for x in said['line']}


def _answer(where, said, events, line, mine):
    if not mine:
        return {'answer': 'not checked', 'wanted': '', 'got': '', 'when': None, 'run': None, 'why': 'no run has looked at it'}
    last, all_runs = mine[-1], runs(events)
    run = next((r for r in reversed(all_runs) if r['run'] == last.get('run')), None)
    out = {'answer': 'not checked', 'wanted': last.get('wanted') or '', 'got': last.get('got') or '', 'when': last['at'], 'run': last.get('run'), 'why': ''}
    if last.get('answer') == 'no':
        out.update(answer='no', why=last.get('why') or (how_of(run, all_runs) if run else ''))
    elif last.get('answer') != 'yes':
        out['why'] = last.get('why') or 'the test could not see it'
    else:
        out['why'] = _no_proof(where, said, events, line, run, all_runs, [e for e in mine if run and e.get('run') == run['run'] and e['n'] > run['n']])
        if not out['why']:
            out['answer'] = 'yes'
            out['why'] = '; '.join(f"run {r['run']} of the same version {how_of(r, all_runs)}" for r in all_runs if r['commit'] == run['commit'] and r['how'] != 'passed' and r is not run)
    return out


def _no_proof(where, said, events, line, run, all_runs, mine):
    """Why a yes that was written down does not count; '' when it does."""
    if not run:
        return 'nobody wrote down when its run began, and on which version'
    if run['how'] != 'passed':
        return f"run {run['run']} {how_of(run, all_runs)}"
    then = _list_at(events, run['n'])
    if not _finds(said, line) or not all(find.strip() for find in _finds(said, line)):
        return 'the list does not say what proves it'
    if wrong(then) or _question(said, line) != _question(filled(then), line):
        return f"what proves it was written or changed after run {run['run']} began"
    logs = []
    for proof in [e.get('proof') for e in mine if e.get('answer') == 'yes']:
        if not isinstance(proof, dict) or not str(proof.get('file') or '').strip() or not str(proof.get('words') or '').strip():
            return 'its proof is not there'
        own = os.path.realpath(os.path.join(where, 'runs', str(run['run'])))
        path = os.path.realpath(os.path.join(own, str(proof['file'])))
        if not path.startswith(own + os.sep):
            return f"its proof is not in runs/{run['run']}/"
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                logs.append(f.read())
        except OSError:
            return f"its proof is not there: runs/{run['run']}/{proof['file']}"
        if str(proof['words']) not in logs[-1]:
            return f"the words of its proof are not in runs/{run['run']}/{proof['file']}"
    for find in _finds(said, line):
        hits = [(one, ran) for log in logs for one, ran in _read(log) if find in one]
        if not hits:
            return f'what had to be seen is not in the log: "{find}"'
        if not any(ran and not NOT_RUN.search(one.replace(find, '')) for one, ran in hits):
            return f'the log names "{find}" only for a test that was skipped or failed'
    return ''


def _read(log):
    """[(a line of the log, whether it can prove something)]: not one that only announces a test, and none of a unittest that did not pass,
    from its name to its result."""
    out, own = [], None  # own: where the lines of the unittest begin whose result has not come yet
    for one in log.splitlines():
        one = STAMPED.sub('', one)
        if own is not None and (UNITTEST.match(one) or one.startswith('-----')):
            own = None
        if own is None and UNITTEST.match(one):
            own = len(out)
        out.append((one, own is None and not ANNOUNCED.match(one)))
        if own is not None and PASSED.search(one):
            out[own:] = [(line, True) for line, _ in out[own:]]
            own = None
        elif own is not None and NO_PASS.search(one):
            own = None
    return out


def _question(said, line):
    """What a line asks of a run: its words, and each test's words and proof for it."""
    return [[x['see'] for x in said['line'] if x['id'] == line],
            [[t['id'], t['words'], [[p['see'], p['find']] for p in t['proof'] if p['line'] == line]] for t in said['test'] if line in t['covers']]]


def _finds(said, line):
    return [p['find'] for t in said['test'] if line in t['covers'] for p in t['proof'] if p['line'] == line]


# --- git and GitHub

def _out(*command):
    """(whether it went well, its stdout, its last line on stderr) of a program, run in this repo."""
    try:
        done = subprocess.run(command, cwd=REPO, capture_output=True, text=True, errors='replace', stdin=subprocess.DEVNULL, timeout=SECONDS)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CannotTell(f"{command[0]} did not answer ({type(e).__name__})") from e
    return done.returncode == 0, done.stdout, (done.stderr.strip().splitlines() or [f'it ended with {done.returncode}'])[-1]


def gh(*args):
    ok, out, why = _out('gh', *args)
    if not ok:
        raise CannotTell(f'GitHub did not answer: {why}')
    return out


def git(*args):
    ok, out, why = _out('git', *args)
    if not ok:
        raise CannotTell(f'git {args[0]}: {why}')
    return out.strip()


def have(commit, pr=None):
    """Whether git here knows the commit, fetched when it did not."""
    def known():
        return _out('git', 'cat-file', '-e', f'{commit}^{{commit}}')[0]
    if not re.fullmatch(r'[0-9a-f]{7,40}', str(commit or '')):
        return False
    if not known():
        _out('git', 'fetch', '-q', '--no-write-fetch-head', 'origin', 'main', f'refs/pull/{pr}/head' if pr else commit)
    return known()


def contains(commit, piece):
    """Whether the version `commit` holds the commit `piece`."""
    if not have(commit):
        raise CannotTell(f'git does not know the commit {str(commit)[:8]} a run was made of')
    return _out('git', 'merge-base', '--is-ancestor', piece, commit)[0]


def merge_base(a, b):
    ok, out, _ = _out('git', 'merge-base', a, b)
    return out.strip() if ok else None


def tree(commit):
    """{path: what is in it} of a commit; {} for none."""
    if not commit:
        return {}
    return {path: about.split()[2] for about, _, path in (one.partition('\t') for one in git('ls-tree', '-r', '-z', commit).split('\0') if one)}


PR = 'number,title,body,headRefName,headRefOid,createdAt,state,changedFiles,closingIssuesReferences,mergeCommit'


def pull(pr):
    return json.loads(gh('pr', 'view', str(pr), '--json', PR))


def pull_of(branch, merged=False):
    """The pull request of a branch: the open one, else the newest; None when there is none."""
    found = [p for p in json.loads(gh('pr', 'list', '--head', branch, '--state', 'all', '--json', PR)) if not merged or p['state'] == 'MERGED']
    return max(found, key=lambda p: (p['state'] == 'OPEN', p['number']), default=None)


def only_notes(files, diff):
    """Whether a change needs no list: `files` are its paths, a moved file's old one too; `diff` its text, None when not known."""
    files = set(files)
    if not files or files & OWN_PAGES or any('skills' in f.split('/') for f in files):
        return False
    index = CASEBOOK + 'index.json'
    if not all(NOTE.fullmatch(f) or f == index for f in files) or index in files and not any(f.startswith(CASEBOOK) and f.endswith('.md') for f in files):
        return False
    if RULES not in files:
        return True
    if diff is None:
        return False
    pieces = re.split(r'(?m)^diff --git ', diff)
    own = pieces[0] + ''.join(p[p.find('\n@@'):] for p in pieces[1:] if RULES in p.split('\n', 1)[0])
    return not any(NAMES_IT.search(one) for one in own.splitlines() if one[:1] in ('+', '-'))


def needs_none(pr):
    """Why a pull request needs no list: `notes`, WITHOUT when it was opened while Power Test was off, '' when it needs one, None when
    nobody can tell when it was opened."""
    pages = json.loads(gh('api', '--paginate', '--slurp', f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/files?per_page=100"))
    files = [f for page in pages for f in page]
    rules = [f.get('patch') for f in files if RULES in (f['filename'], f.get('previous_filename'))]
    paths = [f[k] for f in files for k in ('previous_filename', 'filename') if f.get(k)]
    if len(files) == pr['changedFiles'] and only_notes(paths, None if None in rules else ''.join(rules)):
        return 'notes'
    off = powerswitch.was_off(pr['createdAt'])
    return None if off is None else WITHOUT if off else ''


# --- the tests: are they the Tester's, and was each seen to fail

def is_test(path):
    *folders, name = path.split('/')
    return bool({'tests', 'test', 'fixtures', '__tests__'} & set(folders)) or name.startswith(('test_', 'conftest.')) or bool(re.search(r'\.(?:test|spec)\.', name))


def files_of(test, paths):
    """The files a test's `run` names."""
    words = set(re.split(r'[\s\'"=]+', test.get('run') or ''))
    return {p for p in paths if p in words or p.rsplit('/', 1)[-1] in words}


def touched(said, test, then, newest):
    """What the test is or leans on that differs between the commits `then` and `newest`, not counting what only main changed. Nobody can
    tell what a test leans on, so every test file and helper that was there `then` counts, but not the other tests of the list."""
    main = merge_base('origin/main', newest)
    was, is_, main_was, main_is = tree(then), tree(newest), tree(merge_base(main, then) if main else None), tree(main)
    both = {*was, *is_}
    own, others = files_of(test, both), set().union(*(files_of(t, both) for t in said['test'] if t['id'] != test['id']))
    leans = {p for p in was if is_test(p) and p not in others} if test['where'] != 'live' else set()
    return sorted(p for p in own | leans if was.get(p) != is_.get(p) and not (was.get(p) == main_was.get(p) and is_.get(p) == main_is.get(p)))


def made(events, test):
    """The Tester's last word on a test: the event in which they made it, or looked at it again."""
    return next((e for e in reversed(events) if e['what'] == 'tests-made' and e.get('job') == 'test' and test['id'] in (e.get('tests') or [])), None)


def tests_missing(said, events):
    gone = [t['id'] for t in said['test'] if not made(events, t)]
    return [('tests', f"the tests are not there: the Tester (an agent started with --job test) has not made {', '.join(gone)}")] if gone else []


def record_fail_missing(said, events):
    """Tests played for real with no fail in our records, when the list doesn't say so."""
    return [('fail-seen', f"test {t['id']} is played for real: no check of ours is named in which it failed for this very thing, and the list does not say there is none (never_failed)")
            for t in said['test'] if t['where'] == 'live' and not (t.get('never_failed') or '').strip() and not any(_says(e, t) for e in events)]


def _says(e, test):
    return e['what'] == 'fail-seen' and e.get('test') == test['id'] and bool((e.get('saw') or '').strip()) and (e.get('how') in ('before', 'taken-out') or
                                                                                                             e.get('how') == 'record' and test['where'] == 'live')


def fails_missing(said, events, newest):
    """Tests changed by somebody else than the Tester, and tests whose newest version was not seen to fail for the right reason."""
    out = []
    for t in said['test']:
        name, by = f"test {t['id']}", made(events, t)
        if not by:
            continue  # tests_missing says so
        if not have(by['commit']):
            out.append(('leans-on', f"the Tester's commit {str(by['commit'])[:8]} of {name} can't be found, so nobody can see whether it was changed"))
            continue
        changed = touched(said, t, by['commit'], newest)
        if changed:
            out.append(('leans-on', f"{', '.join(changed)} was changed after the Tester made {name}, which is or may lean on it: the Tester has to look"))
            continue
        if t['where'] == 'live' and (t.get('never_failed') or '').strip():
            continue
        tried = [e for e in events if e['what'] == 'fail-seen' and e.get('test') == t['id']]
        good = [e for e in tried if _says(e, t) and (e['how'] == 'record' or have(e.get('commit')) and not touched(said, t, e['commit'], newest))]
        no = next((e for e in reversed(events) if e['what'] == 'review-said' and (e.get('job'), e.get('about'), e.get('test')) == ('review', 'fail', t['id'])), None)
        if not tried:
            out.append(('fail-seen', f'{name} was never seen to fail'))
        elif not any(_says(e, t) for e in tried):
            out.append(('fail-seen', f'{name}: a fail was written down, but not what was seen'))
        elif not good:
            out.append(('fail-seen', f'{name} as it is now was not seen to fail: it, or what it leans on, changed since'))
        elif no and no.get('answer') != 'yes' and no['n'] > good[-1]['n']:
            out.append(('fail-seen', f"{name} did not fail for the right reason, says the reviewer: {no.get('words') or ''}"))
    return out


# --- what is missing

def missing(stage, ticket, branch, job='build', repairs='', pr=None, sha='', change=None):
    """What is missing for a stage, [(code, words)]; empty: nothing. `start` (an agent of `job`; `repairs`: the review's report a fix is
    for), `ask-yes`, `ready` or `merge` (`pr`: the pull request, else the branch's; `sha`: the version that was looked at; `change`: what
    pull() and needs_none() gave, when the caller has it). An error is never an empty list: code `cannot-tell`.
    Besides answering it keeps a copy of a changed list in the record, and when nothing is missing for `ready` or `merge` but a line waits
    for after the merge, it puts LABEL on the ticket."""
    try:
        if not os.path.isdir(notes()) and (stage != 'start' or job in JOBS):
            raise CannotTell('there is no notes folder here (~/kaijuflow-notes)')
        if stage == 'start':
            return start_missing(ticket, branch, job, repairs)
        if stage == 'ask-yes':
            return list_missing(ticket, branch, 'ask-yes')
        if stage not in ('ready', 'merge'):
            raise CannotTell(f'nobody knows the stage {stage}')
        return ready_missing(ticket, branch, *(change or seen_change(pr, branch)), sha)
    except CannotTell as e:
        return [('cannot-tell', f"can't tell: {e}")]
    except Exception as e:  # whatever broke, it is never "nothing is missing"
        return [('cannot-tell', f"can't tell: {type(e).__name__}: {e}")]


def seen_change(pr, branch):
    """(the pull request, why it needs no list)."""
    it = pull(pr) if pr else pull_of(branch)
    if not it:
        raise CannotTell(f'GitHub has no pull request of the branch {branch}')
    return it, needs_none(it)


def start_missing(ticket, branch, job, repairs):
    if not job:
        return [('job', 'no job was given (--job)')]
    if job not in JOBS:
        return []
    if not ticket:
        return [('ticket', 'no ticket number was given outright (--ticket <number>)')]
    if job == 'fix' and repairs:
        return report_missing(ticket, branch, repairs)
    return list_missing(ticket, branch, 'start')


def report_missing(ticket, branch, report):
    """A fix that repairs a review needs that review's report, and it must be of this change."""
    path, report = os.path.realpath(os.path.expanduser(report)), f"the review's report {os.path.basename(report)}"
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return [('report', f'{report} is not there')]
    def names(one):
        return bool(re.search(rf'(?<![\w/.-]){re.escape(one or "#")}(?![\w/-])', top))
    of = [a['ticket'] for a in (_agent(os.path.basename(one)[:-5]) for one in glob.glob(os.path.join(glob.escape(notes()), 'agents', '*.json')))
          if a.get('job') == 'review' and a.get('ticket') and a.get('report') and os.path.realpath(os.path.expanduser(a['report'])) == path]
    top = text.split('\n## ')[0]  # its summary
    if not text.strip() or ticket not in of and (of or not re.search(rf'#{ticket}(?!\d)', top) and not names(branch)):
        return [('report', f'{report} is of another change: its summary names neither ticket #{ticket} nor the branch {branch}')]
    other = next((one for one in _branches(ticket) if one != branch and names(one)), None)
    if other and not names(branch):
        return [('report', f'{report} is of another change of ticket #{ticket}: its summary names the branch {other}, and not {branch}')]
    return []


def _branches(ticket):
    """The branches of a ticket that have a list."""
    out = []
    for where in sorted(glob.glob(os.path.join(glob.escape(notes()), 'builds', str(ticket), '*'))):
        with contextlib.suppress(CannotTell):  # another change's broken list is not ours to judge
            out.append((read_list(where) or {}).get('branch'))
    return [one for one in out if isinstance(one, str) and one]


def found(ticket, branch):
    """Where a change's list is: (folder, list, what is wrong with that). Without a ticket the list is looked for by its branch."""
    if not branch:
        return None, None, [('list', 'no branch, so no list can be found: a list belongs to a branch')]
    if ticket:
        places, whose = [folder(ticket, branch)], f'ticket #{ticket}, branch {branch}'
    else:
        places, whose = glob.glob(os.path.join(glob.escape(notes()), 'builds', '*', glob.escape(branch.replace('/', '-')))), f'the branch {branch}'
    lists = [(where, said) for where in places if (said := read_list(where)) is not None]
    if len(lists) > 1:
        raise CannotTell(f"more than one list is for the branch {branch}: {', '.join(where for where, _ in lists)}")
    if not lists and ticket:  # a ticket of a spec, whose one list names it under `also`
        lists = [(where, said) for where in glob.glob(os.path.join(glob.escape(notes()), 'builds', '*', '*')) if (said := _names(where, ticket))]
        if len(lists) == 1:
            return *lists[0], []
        lists = []
    if not lists:
        return None, None, [('list', f"no list was found for {whose} (~/kaijuflow-notes/builds/{ticket or '<ticket>'}/{branch.replace('/', '-')}/list.toml)")]
    (where, said), = lists
    return where, said, []


def _names(where, ticket):
    """The list in `where` when it names the ticket under `also`; another change's broken list is not ours to judge."""
    with contextlib.suppress(CannotTell):
        said = read_list(where)
        return said if said and isinstance(said.get('also'), list) and ticket in said['also'] else None


def list_missing(ticket, branch, stage, newest=None):
    """What the list, its yes and its tests still lack for a stage."""
    where, said, gap = found(ticket, branch)
    if gap:
        return gap
    own = int(os.path.basename(os.path.dirname(where)))
    if said.get('ticket') != own and not (isinstance(said.get('also'), list) and own in said['also']):
        return [('list-ticket', f"the list in builds/{own}/ names another ticket, #{said.get('ticket')}")]
    if where == folder(own, branch) and said.get('branch') != branch:
        return [('list', f"no list is there for the branch {branch}: the one in its folder is for {said.get('branch')}")]
    with contextlib.suppress(OSError):
        keep(where)
    bad = wrong(said)
    if bad:
        return [('part', one) for one in bad]
    lacks, events = [('part', one) for one in empty(said)], record(where)
    if lacks and stage == 'ask-yes':
        return lacks
    change, held = (next((e['n'] for e in reversed(events) if e['what'] == what), 0) for what in ('owner-change', 'round'))
    if change > held:
        lacks.append(('round', 'the owner typed a change: a round of questions about it comes first, then their click'))
    if stage == 'ask-yes':
        return lacks + record_fail_missing(said, events)
    no_bug = [e for e in events if e['what'] == 'review-said' and (e.get('job'), e.get('about'), e.get('answer')) == ('review', 'bug', 'no')]
    if not any(code == 'part' for code, _ in lacks) and (said['kind'] == 'change' or no_bug):
        lacks += yes_missing(said['ticket'], said['branch'], said, events, "it needs the owner's yes, as the reviewer says it is not just a bug: " if said['kind'] == 'bug' else '')
    return lacks + tests_missing(said, events)


def ready_missing(ticket, branch, pr, free, sha=''):
    """What a pull request still lacks before it may be called ready, or go in."""
    newest = pr['headRefOid']
    if sha and sha != newest:
        return [('version', f"the newest version is {newest[:8]}, and {sha[:8]} is the one that was looked at: look again")]
    if free:
        return []
    out = list_missing(ticket, branch, 'ready')
    if not {'list', 'list-ticket'} & {code for code, _ in out}:
        where, said, _ = found(ticket, branch)
        if not wrong(said) and not empty(said):
            if not have(newest, pr['number']):
                raise CannotTell(f'git does not know the newest version, {newest[:8]}')
            out += change_missing(where, said, record(where), pr, newest)
            if not out and after_the_merge(where, said):
                put_label(said['ticket'], True)
    if out and free is None:
        when = 'GitHub does not say when it was opened' if not pr['createdAt'] else "the switch is missing or can't be read"
        out.insert(0, ('cannot-tell', f"can't tell whether it was opened while Power Test was off: {when}"))
    return out


def change_missing(where, said, events, pr, newest):
    """What the change itself lacks: the reviewer's word, its tests' fails, and a yes for every line."""
    out = []
    if said['kind'] == 'bug':  # a no asks for the owner's yes (list_missing); a yes holds only for the list it was said of
        looked = [e for e in events if e['what'] == 'review-said' and (e.get('job'), e.get('about')) == ('review', 'bug') and e.get('answer') in ('yes', 'no')]
        if not looked:
            out.append(('review', 'no reviewer has said yet that it is really just a bug'))
        elif looked[-1]['answer'] == 'yes' and _promises(_list_at(events, looked[-1]['n'])) != _promises(said):
            out.append(('review', 'the list was changed after the reviewer said that it is really just a bug: they have to look again'))
    out += fails_missing(said, events, newest)
    answers, commits = results(where), {r['run']: r['commit'] for r in runs(events)}
    in_ = let_in(said, answers)
    for x in said['line']:
        a, name = answers[x['id']], f"line {x['id']} ({x['see']})"
        if a['answer'] == 'no':
            out.append(('no', f"{name} is a no: {a['why']}"))
        elif a['answer'] == 'yes':
            if not contains(commits[a['run']], newest):
                out.append(('version', f"{name} was seen in run {a['run']}, of an older version than {newest[:8]}"))
        elif x['id'] not in in_:
            claimed = any(e['what'] == 'result' and (e.get('run'), e.get('line'), e.get('answer')) == (a['run'], x['id'], 'yes') for e in events)
            out.append(('proof' if claimed else 'not-checked', f"{name} is not checked: {a['why']}"))
    waits = after_the_merge(where, said, answers)
    closed = closes(pr, [said['ticket'], *said.get('also', [])]) if waits else None
    if closed:
        out.append(('closes', f"the merge would close #{closed}, and {', '.join(waits)} can only be seen after it: take that out of its text or the piece that says it"))
    return out


def _promises(said):
    """What a list promises, for a reviewer who said that it is just a bug."""
    return None if wrong(said) or empty(said) else (parts(said), said.get('open', []), said.get('why_bug'))


def after_the_merge(where, said, answers=None):
    """The lines the owner let in because they can only be seen after the merge."""
    in_ = let_in(said, answers or results(where))
    return [x['id'] for x in said['line'] if x['id'] in in_ and (x.get('after_merge') or '').strip()]


def let_in(said, answers):
    """The lines the owner let in as they stand now, and that are still not checked."""
    words = {p['says'] for one in kept(said['ticket'], said['branch'], 'let-in') for p in one['parts'] if p['id'].startswith('line:')}
    return {x['id'] for x in said['line'] if line_words(x) in words and answers[x['id']]['answer'] == 'not checked'}


def closes(pr, tickets):
    """The first of `tickets` that GitHub closes when the pull request goes in: by its text, or by one of its pieces."""
    pages = json.loads(gh('api', '--paginate', '--slurp', f"repos/{{owner}}/{{repo}}/pulls/{pr['number']}/commits?per_page=100"))
    text = '\n'.join([pr['title'] or '', pr['body'] or '', *(c['commit']['message'] for page in pages for c in page)])
    by_text = {one['number'] for one in pr['closingIssuesReferences'] or []}
    return next((n for n in tickets if n in by_text or re.search(CLOSES.format(n), text)), None)


def put_label(ticket, on):
    """Puts the label of a line that waits on the ticket, or takes it off."""
    def edit():
        gh('issue', 'edit', str(ticket), '--add-label' if on else '--remove-label', LABEL)
    if (LABEL in [x['name'] for x in json.loads(gh('issue', 'view', str(ticket), '--json', 'labels'))['labels']]) == on:
        return
    try:
        edit()
    except CannotTell:
        if not on:
            raise
        gh('label', 'create', LABEL, '--description', 'A line of its Power Test list can only be seen after the merge, and has no yes yet', '--color', 'D4A72C')
        edit()


def gate(asked):
    """The tools' question, as powergate.py asks it, and the answer: {'code': 0 (nothing is missing), 1 (refused) or 2 (can't tell), 'words',
    'mark' (WITHOUT for a change opened while Power Test was off)}. With nothing missing, `words` say what its page still lacks, which refuses nothing."""
    label, change = '', None
    if asked.get('stage') == 'start':
        gap = missing('start', asked.get('ticket'), asked.get('branch') or '', job=asked.get('job'), repairs=asked.get('repairs') or '')
    elif asked.get('stage') == 'pr':
        try:
            change = seen_change(int(asked['pr']), '')
        except CannotTell as e:
            return {'code': 2, 'words': f"can't tell: {e}", 'mark': ''}
        label = WITHOUT if change[1] == WITHOUT else ''
        gap = missing('merge' if asked.get('sha') else 'ready', None, change[0]['headRefName'], sha=asked.get('sha') or '', change=change)
    else:
        gap = [('cannot-tell', f"can't tell: nobody knows the stage {asked.get('stage')}")]
    words = ' '.join('; '.join(words for _, words in gap).split()) if gap else not_on_page(change)
    return {'code': 0 if not gap else 2 if any(code == 'cannot-tell' for code, _ in gap) else 1, 'words': words, 'mark': label if not gap else ''}


# --- the results in words, and after the merge

def not_on_page(change):
    """What Power Test's page still lacks of a pull request that may go in, in words; '' for nothing, or for a change without a list."""
    if not change or change[1]:
        return ''
    try:
        import powerpage  # only now: it loads this file, and a broken page refuses nothing
        where, _, _ = found(None, change[0]['headRefName'])
        return powerpage.waiting(where) if where else ''
    except Exception as e:  # noqa: BLE001  whatever broke, it is never "nothing is missing"
        return f"can't tell whether the page has everything: {e or type(e).__name__}"


def building_began(said, events, pr):
    """When the first piece of the change was made that is no test and no note, or its builder was started; None when there is none yet."""
    newest = pr['headRefOid']
    if not have(newest, pr['number']):
        raise CannotTell('git does not know the change')
    main = 'origin/main'
    if pr['mergeCommit']:
        if not have(pr['mergeCommit']['oid']):
            raise CannotTell('git does not know its merge')
        main = pr['mergeCommit']['oid'] + '^1'
    times = []
    for one in git('log', '--no-merges', '--format=%x01%at', '--name-only', f'{main}..{newest}').split('\x01')[1:]:
        at, *paths = one.split('\n')
        if any(p and not is_test(p) and not p.endswith('.md') for p in paths):
            times.append(int(at))
    times += [powerswitch.moment(e['at']).timestamp() for e in events if e['what'] == 'started' and e.get('job') in JOBS]
    return min(times, default=None)


def list_and_building(said, events, pr):
    """What to say when the list is younger than the building, or was changed after it began. Only whole lists count: not the empty one new()
    makes, nor one that was half filled in."""
    began, copies = building_began(said, events, pr), [e for e in events if e['what'] == 'list-changed' and not wrong(e['list']) and not empty(e['list'])]
    if began is None or not copies:
        return []
    late = [powerswitch.moment(e['at']).timestamp() > began for e in copies]
    out = ['The list was written after the building had begun: the list was written after the building.'] if late[0] else []
    for old, new, is_late in zip(copies, copies[1:], late[1:]):
        if is_late:
            for p in changes(new['list'], parts(old['list']), old['list'].get('open', [])):
                out.append(f"Changed after the building began ({local(new['at'])}), {name_of(p['id'])}:\n  it was: {p['was'] or '(not there)'}\n  it is: {p['says'] or '(taken out)'}")
    return out


def say_results(ticket, branch):
    """The results in words, as the owner gets them."""
    where = folder(ticket, branch)
    said, events = _whole(where), record(where)
    answers, all_runs, out = results(where), runs(events), [f'Ticket #{ticket}, branch {branch}']
    if said['kind'] == 'bug':
        out.append(f"Just a bug: {said.get('why_bug')}")
    try:
        pr = pull_of(branch)
        out += list_and_building(said, events, pr) if pr else []
    except CannotTell as e:
        pr = None
        out.append(f"Can't tell whether the list came before the building: {e}")
    in_, commits = let_in(said, answers), {r['run']: r['commit'] for r in all_runs}
    for x in said['line']:
        a = answers[x['id']]
        words = a['answer'] + (', let in by the owner' if x['id'] in in_ else '')
        if a['answer'] == 'yes':
            try:
                if pr and not contains(commits[a['run']], pr['headRefOid']):
                    words = 'not checked: it was a yes for an older version'
                elif pr and not pr['mergeCommit'] and (more := besides(commits[a['run']], pr['headRefOid'])):
                    words += f"\n  the run held more than this change: {'; '.join(more)}"
            except CannotTell as e:
                words = f"not checked: {e}"
        out.append(f"{x['id']}: {x['see']}\n  {words}" + (f"\n  wanted: {a['wanted']}\n  got: {a['got']}\n  run {a['run']}, {local(a['when'])}" if a['when'] else '') +
                   (f"\n  {a['why']}" if a['why'] else ''))
    for i, r in enumerate(all_runs):
        words, before = f"Run {r['run']}, {local(r['at'])}, version {r['commit'][:8]}: {how_of(r, all_runs)}", all_runs[i - 1] if i else None
        if r['changed']:
            words += f"\n  changed before it: {r['changed']}"
        elif before and before['how'] != 'passed' and before['commit'] != r['commit']:
            words += f"\n  what was changed is missing (after run {before['run']})"
        out.append(words)
    return '\n'.join(out)


def besides(commit, newest):
    """The pieces a tested version holds that are neither in the change nor on main, in their own first lines."""
    return git('log', '--no-merges', '--format=%h %s', commit, f'^{newest}', '^origin/main').splitlines()


def after_merge(ticket, branch):
    """{'open': the lines that still wait for their yes after the merge, 'words'}; puts the ticket's label right."""
    where = folder(ticket, branch)
    said, events, pr = _whole(where), record(where), pull_of(branch, merged=True)
    wait = [x for x in said['line'] if (x.get('after_merge') or '').strip()]
    if not pr:
        return {'open': [x['id'] for x in wait], 'words': f'The branch {branch} is not merged yet.'}
    if not any(e['what'] == 'merged' for e in events):
        add(where, 'merged', pr=pr['number'], commit=(pr['mergeCommit'] or {}).get('oid'))
    have(pr['headRefOid'], pr['number'])
    answers, commits = results(where), {r['run']: r['commit'] for r in runs(events)}
    wait = [x for x in wait if answers[x['id']]['answer'] != 'yes' or not contains(commits[answers[x['id']]['run']], pr['headRefOid'])]
    others = [os.path.basename(one) for one in glob.glob(os.path.join(glob.escape(os.path.dirname(where)), '*')) if one != where and _waits(one)]
    put_label(ticket, bool(wait or others))
    if wait:
        return {'open': [x['id'] for x in wait], 'words': '\n'.join([f'Ticket #{ticket} stays open. Still without a yes:', *(
            f"{x['id']}: {x['see']} ({answers[x['id']]['answer']}; {x['after_merge']})" for x in wait)])}
    if others:
        return {'open': [], 'words': f"Every line of {branch} has its yes, but ticket #{ticket} stays open: {', '.join(others)} still waits."}
    return {'open': [], 'words': f'Every line has its yes: ticket #{ticket} may be closed.'}


def _waits(where):
    """Whether another change of the ticket still has a line that waits for its yes after the merge."""
    if read_list(where) is None:
        return False
    said = _whole(where)
    answers = results(where)
    return any((x.get('after_merge') or '').strip() and answers[x['id']]['answer'] != 'yes' for x in said['line'])


# --- the commands

def new(ticket, branch):
    where = folder(ticket, branch)
    path = os.path.join(where, 'list.toml')
    os.makedirs(where, exist_ok=True)
    with open(path, 'x', encoding='utf-8') as f:
        f.write(EMPTY.format(ticket=ticket, branch=json.dumps(branch)))
    return path


def by_hand(ticket, branch, what, fields):
    """`add`, as an agent types it: only its own kinds of event, with their fields, into the folder of a list that is there."""
    needs = (*NEEDS.get(what, ()), *(('test',) if what == 'review-said' and fields.get('about') == 'fail' else ()))
    where, lacks = folder(ticket, branch), [k for k in needs if fields.get(k) in (None, '', [])]
    if what not in BY_HAND:
        sys.exit(f"{what} is none of {', '.join(BY_HAND)}")
    said = read_list(where)
    if said is None:
        sys.exit(f'no list in {where}: `powertest.py new {ticket}` first')
    if lacks:
        sys.exit(f"{what} needs {', '.join(lacks)}")
    of_list = {part: tuple(x.get('id') for x in said.get(part, [])) for part in ('line', 'test') if part in needs} if not wrong(said) else {}
    for key, words in {**WORDS.get(what, {}), **of_list}.items():
        if fields[key] not in words:
            sys.exit(f"{what}: {key} is one of these, written just so: {', '.join(words)}; not {fields[key]}")
    if 'commit' in fields:
        done = subprocess.run(['git', 'rev-parse', '--verify', '--quiet', f"{fields['commit']}^{{commit}}"], capture_output=True, text=True)
        fields['commit'] = done.stdout.strip() or sys.exit(f"git does not know the commit {fields['commit']}")
    if what == 'tests-made' and (gone := not_in(said, fields['commit'], fields['tests'])):
        sys.exit(f"tests-made: {', '.join(gone)} can't be found in {fields['commit'][:8]}: its `run` names no file there, and no test file differs from main's. Commit the tests first")
    if what == 'round':
        fields.setdefault('list', read_list(where))
    return add(where, what, **fields)


def not_in(said, commit, tests):
    """The tests a commit does not hold: `run` names no file of it, and no test file in it is new or changed. One played for real needs no file."""
    there, was = tree(commit), tree(merge_base('origin/main', commit))
    if any(is_test(p) and was.get(p) != there[p] for p in there):
        return []
    return [t['id'] for t in filled(said)['test'] if t['id'] in tests and t['where'] != 'live' and not files_of(t, there)] if not wrong(said) else []


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ['gate'] and len(argv) == 2:
        print(json.dumps(gate(json.loads(argv[1]))))
        return 0
    branch = ''
    if '--branch' in argv[:-1]:
        at = argv.index('--branch')
        branch = argv[at + 1]
        del argv[at:at + 2]
    command, rest = (argv[0] if argv else ''), argv[1:]
    stage = rest.pop(0) if command == 'missing' and rest else ''
    takes = {'new': 0, 'missing': 0, 'add': 2, 'ask-yes': 0, 'let-in': 1, 'results': 0, 'after-merge': 0}
    if command not in takes or len(rest) != takes[command] + 1 or not rest[0].lstrip('#').isdigit():
        sys.exit(__doc__.split('\n\n')[1])
    ticket = int(rest[0].lstrip('#'))
    branch = branch or subprocess.run(['git', 'branch', '--show-current'], capture_output=True, text=True).stdout.strip() or sys.exit('no branch here: --branch <name>')
    if command == 'missing':
        gap = missing(stage, ticket, branch)
        print('\n'.join(f'{code}: {words}' for code, words in gap) or 'Nothing is missing.')
        return 1 if gap else 0
    if command in ('ask-yes', 'let-in'):
        got = ask_yes(ticket, branch) if command == 'ask-yes' else ask_let_in(ticket, branch, rest[1])
        print(json.dumps(got, ensure_ascii=False))
        return 0 if got['answer'] == 'yes' else 1
    try:
        said = {'new': lambda: new(ticket, branch), 'results': lambda: say_results(ticket, branch), 'after-merge': lambda: after_merge(ticket, branch)['words'],
                'add': lambda: json.dumps(by_hand(ticket, branch, rest[1], json.loads(rest[2])), ensure_ascii=False)}[command]()
    except (CannotTell, FileExistsError, ValueError) as e:
        sys.exit(f"Can't: {e}")
    print(said)
    return 0


if __name__ == '__main__':
    sys.exit(main())

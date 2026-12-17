"""The recorded Head start test (#1035): the split of a recording's titles in two halves, the judging of the rules, and the
report's text. The replay itself is the app's own code (headstart/replay.ts), run once per report.

- `split`: half of each kind at random, saved once in the recording's split.json and never moved.
- `judge`: which rule won, on the judging half only, and there on the titles where no rule wanted a copy not recorded.
- `report`: the report of a recording folder as markdown, for the owner.

The command is headstart.py's.
"""
import contextlib
import datetime
import json
import math
import os
import random
import shutil
import statistics
import subprocess
import tempfile

import board_words
from kaijuflow_code import REPO

TODAY = 'today'
# The rules (headstart/replay.ts, RULES, has the same names), simplest first: of two that do about as well the first one here wins.
RULES = {
    TODAY: "Today's",
    'seat': 'Saved seat',
    'seat+record': 'Saved seat and track record',
    'seat+clues': "Saved seat and the copy's clues",
    'seat+record+clues': 'Saved seat, track record and clues',
}
SETUP, JUDGE = 'setup', 'judge'
SWAPS = 10_000  # of the two rules' times, for the chance of a gain
CHANCE = 0.05  # a gain counts when chance alone gives one as large less often than this
SWAP_SEED = 1035  # so a report made again from the same recording says the same


# ── The recording ─────────────────────────────────────────────────────

def read_recording(folder):
    """The finished titles of a recording, in the order they were recorded; a title recorded twice counts as its last. A
    last line cut off by a crash is no finished title."""
    with open(os.path.join(folder, 'recording.jsonl'), encoding='utf-8') as f:
        lines = f.read().split('\n')
    titles = {}
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            title = json.loads(line)
        except ValueError:
            if n == len(lines):  # no line end after it
                break
            raise ValueError(f'recording.jsonl, line {n}, is not a whole title') from None
        titles[title['id']] = title
    return list(titles.values())


def read_place(folder):
    """titles.json: how many titles there are to be (`kinds`) and where each stands."""
    with open(os.path.join(folder, 'titles.json'), encoding='utf-8') as f:
        return json.load(f)


# ── The split ─────────────────────────────────────────────────────────

def _split_file(folder):
    return os.path.join(folder, 'split.json')


def _save_split(folder, saved):
    path = _split_file(folder)
    with open(path + '.new', 'w', encoding='utf-8') as f:
        json.dump(saved, f, indent=1)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + '.new', path)


def split(titles, folder, seed=None):
    """Which half each title is in: half of each kind at random, the odd one of a kind to each half in turn. Saved in
    split.json with its seed and used again: a title recorded later is added, none is moved. One added after a report was
    made from the split is listed in `added_after_report`, so the next report says so. Returns what is saved."""
    try:
        with open(_split_file(folder), encoding='utf-8') as f:
            saved = json.load(f)
    except FileNotFoundError:
        saved = {'seed': random.SystemRandom().randrange(2 ** 32) if seed is None else seed, 'odd_next': SETUP,
                 'reported': None, 'added_after_report': [], 'half': {}}
    half = saved['half']
    fresh = [t for t in titles if t['id'] not in half]
    for kind in sorted({t['kind'] for t in fresh}):
        count = {SETUP: 0, JUDGE: 0}
        for t in titles:
            if t['kind'] == kind and t['id'] in half:
                count[half[t['id']]] += 1
        mine = sorted(t['id'] for t in fresh if t['kind'] == kind)
        random.Random(f"{saved['seed']} {kind} {sum(count.values())}").shuffle(mine)
        for n, title in enumerate(mine):
            if count[SETUP] != count[JUDGE]:
                to = min(count, key=count.get)
            elif n == len(mine) - 1:  # the odd one of its kind
                to = saved['odd_next']
                saved['odd_next'] = JUDGE if to == SETUP else SETUP
            else:
                to = SETUP
            half[title] = to
            count[to] += 1
    if fresh:
        if saved['reported']:
            saved['added_after_report'] += [t['id'] for t in fresh]
        _save_split(folder, saved)
    return saved


# ── The judging ───────────────────────────────────────────────────────

def typical(times):
    """The median: half the titles are faster."""
    return statistics.median(times)


def slow_starts(times):
    """The mean of the slowest quarter."""
    worst = sorted(times)[-math.ceil(len(times) / 4):]
    return sum(worst) / len(worst)


MEASURES = {'typical': typical, 'slow': slow_starts}


def compare(rule, other):
    """`rule`'s times against `other`'s, title by title: the gain of each measure in ms, how often chance alone gives one
    as large (the two rules' times swapped title by title, SWAPS times), and whether it beats it: both gains, each more
    than chance."""
    gain = {m: of(other) - of(rule) for m, of in MEASURES.items()}
    hits = dict.fromkeys(MEASURES, 0)
    rng = random.Random(SWAP_SEED)
    pairs = [(i, x, y) for i, (x, y) in enumerate(zip(rule, other))]
    for _ in range(SWAPS):
        bits = rng.getrandbits(len(pairs))
        a = sorted([y if bits >> i & 1 else x for i, x, y in pairs])
        b = sorted([x if bits >> i & 1 else y for i, x, y in pairs])
        for m, of in MEASURES.items():
            if of(b) - of(a) >= gain[m] - 1e-6:
                hits[m] += 1
    chance = {m: (1 + hits[m]) / (1 + SWAPS) for m in MEASURES}
    return {'gain': gain, 'chance': chance, 'beats': all(gain[m] > 0 and chance[m] < CHANCE for m in MEASURES)}


def by_title(results):
    """{title id: {rule: its line}}. Raises when the replay's rules are not the ones judged here."""
    titles = {}
    for r in results:
        titles.setdefault(r['id'], {})[r['rule']] = r
    for title, t in titles.items():
        if set(t) != set(RULES):
            raise RuntimeError(f"the replay gave {title} the rules {', '.join(sorted(t))}, and the judging knows {', '.join(sorted(RULES))}: "
                               'RULES in headstart/replay.ts and in headstart_judge.py must have the same names')
    return titles


def judge(results, every=False):
    """Which rule won on the judging half, over the titles judged fairly: no rule wanted a copy not recorded, sure or maybe,
    before its first healthy one, and every rule found a healthy copy. A winner is faster than today's on both measures by
    more than chance, and never with a lower resolution than today's; of several the simplest, unless a later one beats it by
    the same test. `results`: the replay's, every rule's line for every title. `every`: over the titles that wanted one too,
    which is a guide and no verdict."""
    half = [t for t in by_title(results).values() if t[TODAY]['half'] == JUDGE]
    known = [t for t in half if every or not any(r['unknown_wanted'] or r['unknown_maybes'] for r in t.values())]
    judged = [t for t in known if all(r['first_healthy_ms'] is not None for r in t.values())]
    out = {'titles': [t[TODAY]['id'] for t in judged], 'half': len(half), 'winner': None, 'rules': {},
           'left_out': {'not_recorded': len(half) - len(known), 'no_healthy': len(known) - len(judged)}}
    if not judged:
        return out
    times = {rule: [t[rule]['first_healthy_ms'] for t in judged] for rule in RULES}
    for rule in RULES:
        lower = [t[rule]['id'] for t in judged if t[rule]['pick'] and t[TODAY]['pick']
                 and t[rule]['pick']['resolution_rank'] > t[TODAY]['pick']['resolution_rank']]
        out['rules'][rule] = {**{m: of(times[rule]) for m, of in MEASURES.items()}, 'lower': lower,
                              'handed': {m: of([t[rule]['handed_over_ms'] for t in judged if t[rule]['handed_over_ms'] is not None])
                                         for m, of in MEASURES.items()} if all(t[rule]['pick'] for t in judged) else None,
                              **({} if rule == TODAY else {'today': compare(times[rule], times[TODAY])})}
    for rule in list(RULES)[1:]:
        said = out['rules'][rule]
        said['wins'] = said['today']['beats'] and not said['lower']
        if said['wins'] and (out['winner'] is None or compare(times[rule], times[out['winner']])['beats']):
            out['winner'] = rule
    return out


# ── The report ────────────────────────────────────────────────────────

REPLAY_TS = os.path.join('tools', 'brain', 'headstart', 'replay.ts')


@contextlib.contextmanager
def _apps_code():
    """A copy of the app's code for one replay: the app keeps its files in the config/ folder beside its code, and a report
    must leave none in the checkout."""
    with tempfile.TemporaryDirectory(prefix='kaiju-head-start-replay-') as home:
        shutil.copytree(os.path.join(REPO, 'src'), os.path.join(home, 'src'))
        os.makedirs(os.path.dirname(os.path.join(home, REPLAY_TS)))
        shutil.copy(os.path.join(REPO, REPLAY_TS), os.path.join(home, REPLAY_TS))
        shutil.copy(os.path.join(REPO, 'package.json'), home)
        os.symlink(os.path.join(REPO, 'node_modules'), os.path.join(home, 'node_modules'))
        yield home


def replay(setup, judged):
    """The replay's answer (headstart/replay.ts, replayAll): what the rules learned from `setup`, every title's results."""
    try:
        with _apps_code() as home:
            r = subprocess.run(['node', '--import', 'tsx', REPLAY_TS], cwd=home, input=json.dumps({'setup': setup, 'judge': judged}),
                               capture_output=True, text=True, timeout=900, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f'the replay could not run: {e}') from e
    if r.returncode != 0:
        hint = f' (run `npm ci` in {REPO} first)' if "Cannot find package 'tsx'" in r.stderr else ''
        raise RuntimeError(f'the replay could not run{hint}: {r.stderr.strip()[-600:]}')
    return json.loads(r.stdout.strip().splitlines()[-1])


def _s(ms):
    return f'{ms / 1000:.2f} s'


def _gain(ms):
    return f"{_s(abs(ms))} {'sooner' if ms > 0 else 'later'}" if abs(ms) >= 5 else 'the same'


def _chance(p):
    return 'under 0.1%' if p < 0.001 else f'{p * 100:.1f}%'


def _count(n, one, many=None):
    return f'{n} {one if n == 1 else many or one + "s"}'


def _table(head, rows):
    return ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)] + ['| ' + ' | '.join(str(c).replace('|', '/') for c in row) + ' |' for row in rows]


def _left_out(said, whole):
    """How many titles of the judging half the verdict (or so far the numbers) is on, and why not the others."""
    why = [(said['left_out']['not_recorded'], 'where a rule wanted a copy that was not recorded, so nobody knows how it would have done'),
           (said['left_out']['no_healthy'], 'without a healthy copy under every rule')]
    why = [f"{_count(n, 'title')} {what}" for n, what in why if n]
    return (f"{'Judged on' if whole else 'The rules are timed on'} {len(said['titles'])} of the {_count(said['half'], 'title')} of the judging half, "
            'the half that set no rule up.' + (f" Left out: {', and '.join(why)}." if why else ''))


def _answer(said):
    """The first lines: which rule won, or that none did and what stopped the nearest."""
    if not said['titles']:
        return ['**Nothing to judge yet:** no title of the judging half can be judged fairly.']
    winner = said['winner']
    if winner:
        r = said['rules'][winner]
        out = [f"**{RULES[winner]} wins.** On {_count(len(said['titles']), 'title')} a play's first healthy copy came {_gain(r['today']['gain']['typical'])} "
               f"on a typical start and {_gain(r['today']['gain']['slow'])} on the slow ones."]
        today = said['rules'][TODAY]['handed']
        if r['handed'] and today:
            gain = {m: today[m] - r['handed'][m] for m in MEASURES}
            if all(g > 0 for g in gain.values()):
                out.append(f"It also hands a copy over to be played sooner: {_gain(gain['typical'])} on a typical start, {_gain(gain['slow'])} on the slow ones.")
            else:
                out.append(f"**Warning: it does not hand a copy over to be played sooner.** That moment comes {_gain(gain['typical'])} on a typical start and "
                           f"{_gain(gain['slow'])} on the slow ones: a healthy copy may still wait for a better one above it in the list.")
        return out
    out = ['**None won: the Head start stays as it is.** No rule was faster than today\'s on both the typical start and the slow starts by more than chance gives.']
    stopped = [RULES[r] for r in list(RULES)[1:] if said['rules'][r]['today']['beats']]
    if stopped:
        out = [f"**None won: the Head start stays as it is.** Faster on both, but out because a title got a lower resolution than today: {', '.join(stopped)}."]
    return out


def _learned(learned):
    """The setting-up half's numbers in short: each indexer's, and the clues that moved a copy most."""
    out = [f"From {_count(learned['copies'], 'copy', 'copies')} of {_count(learned['titles'], 'title')}. One more try (an NZB and its Health check) took "
           f"{_s(learned['try_ms'])} on average. Each number is what a copy costs beside the other copies of its title; the lowest is tried first."]
    record = learned['ms'].get('seat+record') or {}
    indexers = sorted({f.rsplit(', ', 1)[0] for f in record})
    if indexers:
        cell = lambda name, kind: f"{record[f'{name}, {kind}'] / 1000:+.2f} s" if f'{name}, {kind}' in record else 'none'  # noqa: E731
        out += ['', *_table(['Indexer', 'Films', 'Episodes'], [[name, cell(name, 'films'), cell(name, 'episodes')] for name in indexers])]
    clues = sorted((learned['ms'].get('seat+clues') or {}).items(), key=lambda x: x[1])
    if clues:
        say = lambda some: ', '.join(f'{name} ({ms / 1000:+.2f} s)' for name, ms in some)  # noqa: E731
        out += ['', f"Clues that put a copy first: {say([c for c in clues if c[1] < 0][:4]) or 'none'}.",
                f"Clues that put a copy last: {say([c for c in reversed(clues) if c[1] > 0][:4]) or 'none'}."]
    return out


def _put_last(titles):
    """What became of the titles put at the end of the list, in a sentence."""
    n = {state: sum(t['state'] == state for t in titles) for state in ('done', 'swapped', 'waiting')}
    of = lambda state, words: f"{n[state]} {'was' if n[state] == 1 else 'were'} {words}"  # noqa: E731
    to_come = f" and {n['waiting']} {'is' if n['waiting'] == 1 else 'are'} still to come" if n['waiting'] else ''
    return (f"Put at the end of the list for one more turn, after three refusals: {len(titles)}. Of those, {of('done', 'recorded after all')}"
            f"{',' if to_come else ' and'} {of('swapped', 'swapped')}{to_come}.")


def _whys(titles):
    """A line for each reason the titles were swapped for, the most frequent first."""
    whys = {}
    for t in titles:
        whys.setdefault(t['why'], []).append(t['label'])
    return [f"- {why}: {len(labels)} ({', '.join(labels)})" for why, labels in sorted(whys.items(), key=lambda x: -len(x[1]))]


def write_up(name, results, learned, saved, place):
    """The report's markdown from the replay's answer. `saved`: the split; `place`: titles.json. An unfinished recording's has
    the numbers and names no winner."""
    said, by = judge(results), by_title(results)
    judging = {i: t for i, t in by.items() if t[TODAY]['half'] == JUDGE}
    to_be = sum(place['kinds'].values())
    whole = len(by) >= to_be
    answer = _answer(said) if whole else [f"**This recording is unfinished: {len(by)} of {_count(to_be, 'title')}.** No rule is named before it is whole, "
                                          'and every number below can still change.']
    out = [f'# The Head start test: {name}', '', *answer, '', _left_out(said, whole), '',
           'A Head start is the app trying copies of a title as soon as its list is asked for, before anyone presses play. A copy is healthy when the '
           'Health check, which reads a few pieces of it, finds it playable. The test recorded each title\'s copies once, then replayed every rule on that '
           'same recording. The clock runs from the beginning of the Head start to the first healthy copy.', '']

    out += ['## The rules', '']
    if said['titles']:
        rows = []
        for rule, r in said['rules'].items():
            t = r.get('today')
            result = '' if not t else '**wins**' if rule == said['winner'] else 'beats today\'s' if r['wins'] else 'no'
            against = [x for m in MEASURES for x in (_gain(t['gain'][m]), _chance(t['chance'][m]))] + [len(r['lower'])] if t else [''] * 5
            rows.append([RULES[rule], _s(r['typical']), _s(r['slow']), *against, *([result] if whole else [])])
        out += _table(['Rule', 'Typical start', 'Slow starts', 'Typical against today', 'By chance', 'Slow starts against today', 'By chance',
                       'Lower resolutions', *(['Result'] if whole else [])], rows)
        wins = ' A rule wins when both gains are real and no title gets a lower resolution than today. Of two that do about as well, the simpler wins.'
        out += ['', 'The typical start is the median: half the titles are faster, half slower. The slow starts are the mean of the slowest quarter. '
                f'"By chance" is how often luck alone would give a gain that large; under {CHANCE:.0%} counts as real.' + (wins if whole else ''), '']
    out += ['- Saved seat: the first indexer to answer gets two of the three early tries; the third is kept for another indexer\'s copy, and given back when there is none.',
            '- Track record: how quick and how reliable each indexer was, films and episodes apart.',
            '- Clues: a copy\'s age, number of files, size, release group (who made it) and how many indexers have it.', '']

    out += ['## By kind (given, not judged)', '', 'The typical start of each kind, on the judging half. Few titles each, so read nothing into small differences.', '']
    kinds = {}
    for i in said['titles']:
        kinds.setdefault(by[i][TODAY]['kind'], []).append(by[i])
    out += _table(['Kind', 'Titles', *RULES.values()], [[kind.replace('-', ' '), len(ts), *(_s(typical([t[rule]['first_healthy_ms'] for t in ts])) for rule in RULES)]
                                                        for kind, ts in sorted(kinds.items())]) if kinds else ['None yet.']

    out += ['', '## Copies that were not recorded', '',
            'Only the first copies of each indexer were recorded, in the order the app would try them. A sure copy\'s name fits the title; a maybe\'s fits '
            'only loosely, so it is played last. A rule that wanted a copy not recorded passed it by: it counts as not known, never as failed. From there on '
            'the replay can differ from the app, so such a title is left out of the judging.', '']
    heads = {'unknown_wanted': 'Titles where it wanted a sure one', 'unknown_maybes': 'Titles where it wanted a maybe',
             'other_source_used': 'Titles where it took the same upload from another indexer'}
    out += _table(['Rule', *heads.values()],
                  [[RULES[rule], *(f'{sum(t[rule][what] > 0 for t in judging.values())} of {len(judging)}' for what in heads)] for rule in RULES])
    guide = judge(results, every=True) if said['left_out']['not_recorded'] else None  # else the same titles again
    if guide and guide['titles']:
        best = '' if not whole else ', no rule beats today\'s' if guide['winner'] is None else f", {RULES[guide['winner']]} comes out best"
        out += ['', f"**A guide, no verdict:** over all {_count(len(guide['titles']), 'title')} with a healthy copy under every rule, those left out above too{best}. "
                'Typical and slow starts: ' + ', '.join(f"{RULES[rule]} {_s(r['typical'])} and {_s(r['slow'])}" for rule, r in guide['rules'].items()) + '.']
        if whole and said['titles'] and guide['winner'] != said['winner']:
            out += ['', '**The two disagree.** The verdict above stands, as only its titles were judged fairly. But either the copies not recorded make '
                        'the difference, or the titles judged fairly are too few to show it.']

    out += ['', '## Titles', '', f"{_count(len(by), 'title')} recorded: {len(by) - len(judging)} set the rules up, {len(judging)} judge them."]
    none = [t[TODAY] for t in by.values() if all(t[rule]['first_healthy_ms'] is None for rule in RULES)]
    out += [f"No healthy copy among the recorded ones: {len(none)}" + (f" ({', '.join(r['id'] for r in none)})." if none else '.')]
    put_last = [t for t in place['titles'] if t.get('put_last')]
    if put_last:
        out += ['', _put_last(put_last), *_whys([t for t in put_last if t['state'] == 'swapped']), '']
    swaps = [t for t in place['titles'] if t['state'] == 'swapped' and not t.get('put_last')]
    out += [f"Swapped for another of their kind{', beside those' if put_last else ''}: {len(swaps)}.", *_whys(swaps)]
    if saved['added_after_report']:
        out += ['', f"**{_count(len(saved['added_after_report']), 'title')} came after a report had already been made from this split** "
                    f"({board_words.day_clock(saved['reported'])} US Central), so these numbers were looked at before the recording was whole."]

    out += ['', '## What the setting-up half taught', '', *_learned(learned)]
    out += ['', '## How far to trust it', '',
            '- The replay is an estimate. Copies checked at once slow each other down, and it gives each copy the time it took when recorded.',
            '- Only big differences show at this size: a rule that is a little faster can look the same as today\'s.']
    return '\n'.join(out) + '\n'


def report(folder):
    """The report of a recording folder, as markdown. Splits the titles on the first one, and notes in split.json that a
    report was made."""
    titles = read_recording(folder)
    saved = split(titles, folder)
    halves = {half: [t for t in titles if saved['half'][t['id']] == half] for half in (SETUP, JUDGE)}
    answer = replay(halves[SETUP], halves[JUDGE])
    text = write_up(os.path.basename(os.path.abspath(folder)), answer['results'], answer['learned'], saved, read_place(folder))
    if not saved['reported']:
        saved['reported'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        _save_split(folder, saved)
    return text

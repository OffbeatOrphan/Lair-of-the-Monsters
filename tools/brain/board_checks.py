"""The status board's Checks part (#496, #501; #508 builds on it): the check running now (its folder's progress.log and
the process list) and the indexer allowance with what a quick and a full check need, read from files and the everyday
KaijuFlow's log in Docker (#650), and the Checks section drawn from them.

Snapshot facts: `check` (read_check) and `allowance` (read_allowance); board_snapshot.py.
"""
import datetime
import os
import re
import subprocess
import time

import allowance
import brainrun
import checkkinds
import everydayuse
from board_words import clock, duration, e as _e, iso as _iso, since as _since, when
from common import DEFAULT_TEST_DIR

RUNS = os.path.expanduser('~/kaijuflow-notes/brain-runs')

PROGRESS = brainrun.PROGRESS  # a check's lines as it goes, in its folder (formats.md, "Check folder")
CLK_TCK = brainrun.CLK_TCK
CHECK_CMD = brainrun.CHECK_CMD
IMAGE_BUILD = re.compile(rf'^\S*docker build .*-t {re.escape(brainrun.IMAGE)}(?!\S)')  # brainrun.build_image (--rebuild-image)
LINE = re.compile(r'^(\d\d):(\d\d):(\d\d) \[(\d+)/(\d+|\?)\] (.*)$')  # brainrun.line_prefix and the text
STEPS = sorted(brainrun.PROGRESS_STEPS, key=len, reverse=True)  # longest first: a `> ` line names one
FOLDER_START = brainrun.FOLDER_START
ENDED_SHOWN = 12 * 3600  # how long the board shows a check that ended (or was cut off) in Checks
processes, started_at, _folder_start = brainrun.processes, brainrun.started_at, brainrun.folder_start


def _no_progress():
    """What read_progress_log gives before a check's first line: nothing done, no step, no ending."""
    return {'folder': None, 'kind': None, 'done': 0, 'planned': None, 'titles_done': 0, 'titles_drawn': None, 'title': None,
            'step': None, 'step_at': None, 'lines': [], 'result': None, 'exit': None, 'ended': None, 'ended_at': None,
            'folder_started': None, 'by_owner': False, 'used': {}}


def read_progress_log(folder):
    """A check folder's progress file (#496) read: kind, plays done and planned, drawn titles done and drawn
    (brainrun.titles_line), the step running now with its title and the time it started, the finished lines (newest
    first), what it used of each indexer so far (used_by) and, once it ended, its result, exit and headline. A line's
    time is the UTC clock time; its date is the folder's start date, a day later once the clock went past midnight.
    None when the folder has no progress file."""
    try:
        with open(os.path.join(folder, PROGRESS), errors='replace') as f:
            raw = f.read().splitlines()
    except OSError:
        return None
    start = _folder_start(os.path.basename(folder))
    out = dict(_no_progress(), folder=os.path.basename(folder), folder_started=_iso(start.timestamp()) if start else None,
               by_owner=brainrun.owner_stopped(folder), used=used_by(folder))
    day = start
    for line in raw:
        m = LINE.match(line)
        if not m:
            continue
        h, mi, se, done, planned, text = m.groups()
        at = None
        if day:
            at = day.replace(hour=int(h), minute=int(mi), second=int(se))
            if at < day - datetime.timedelta(minutes=1):  # past midnight
                at += datetime.timedelta(days=1)
            day = at
        out['done'], out['planned'] = int(done), None if planned == '?' else int(planned)
        line_at = _iso(at.timestamp()) if at else None
        started = ' ' + brainrun.STARTED
        if text.endswith(started) and text[:-len(started)] in checkkinds.NAMES:
            out['kind'] = text[:-len(started)]
        elif text.startswith(brainrun.STEP):
            rest = text[len(brainrun.STEP):]
            name = next((n for n in STEPS if rest == n or rest.startswith(n + ': ')), None)
            out['step'], out['title'] = (name, rest[len(name) + 2:] or None) if name else (rest, None)
            out['step_at'] = line_at
        elif titles := brainrun.read_titles(text):
            out['titles_done'], out['titles_drawn'] = titles
        elif ending := brainrun.read_ended(text):
            out['result'], out['exit'], out['ended'] = ending
            out['ended_at'], out['step'], out['title'], out['step_at'] = line_at, None, None, None
        else:
            out['lines'].insert(0, line)
    return out


def used_by(folder):
    """What a check has used of each indexer so far: {slug: {'search': n, 'download': n}}, its own folder's stand-in
    requests (allowance.requests_in; a replay costs nothing), in the order first used."""
    out = {}
    for slug, kind, _ in allowance.requests_in(os.path.join(folder, 'logs', 'standin.log')):
        out.setdefault(slug, dict.fromkeys(allowance.KINDS, 0))[kind] += 1
    return out


def read_check(runs=RUNS, proc='/proc', now=None):
    """The check running now, or the last one if it ended lately (#496), for Checks: its `state`
    (`starting`: its command runs and its folder is not made yet, in its `preflight` or its `image build`; `running`;
    `ended`; `cut off`: its command is gone and no ending was written), `kind`, `folder`, `started` (the command's start,
    else the folder's), what read_progress_log reads. None when no check runs and none ended in the last ENDED_SHOWN, and
    when the owner stopped the newest on purpose (`brainrun.py stop --by-owner`, #508), while it finishes and after."""
    now = now or time.time()
    procs = processes(proc)
    cmd = next(((pid, m) for pid, c in procs for m in [CHECK_CMD.search(c)] if m), None)
    newest = None
    try:
        names = sorted((n for n in os.listdir(runs) if FOLDER_START.match(n)), reverse=True)
    except OSError:
        names = []
    for name in names:
        newest = read_progress_log(os.path.join(runs, name))
        if newest:
            break
    if cmd:
        pid, m = cmd
        began = started_at(proc, pid)
        args = m.group(2).split()
        kind = checkkinds.DRILL if m.group(1) == 'drill' else checkkinds.FULL if '--full' in args else checkkinds.QUICK
        # the newest folder is this check's when it was made after the command started; when either time cannot be read,
        # when it has no ending yet
        made = newest and _folder_start(newest['folder'])
        mine = newest and (newest['ended'] is None if began is None or made is None else made.timestamp() >= began - 5)
        if not mine:
            building = any(IMAGE_BUILD.search(c) for _, c in procs)
            return dict(_no_progress(), state='starting', kind=kind, started=_iso(began) if began else None,
                        step='image build' if building else 'preflight')
        if newest['by_owner']:  # the owner stopped it on purpose, and it is finishing its record: left out (#508)
            return None
        return dict(newest, state='running', kind=newest['kind'] or kind,
                    started=_iso(began) if began else newest['folder_started'])
    if not newest or newest['by_owner']:  # past checks are not shown (#501): an earlier one is not either
        return None
    try:
        changed = os.path.getmtime(os.path.join(runs, newest['folder'], PROGRESS))
    except OSError:
        return None
    if now - changed > ENDED_SHOWN:
        return None
    return dict(newest, state='ended' if newest['ended'] is not None else 'cut off', started=newest['folder_started'])


# --------------------------------------------------------------------------- the indexer allowance (#496)

def _reset_words(row):
    if row['reset'] == allowance.ROLLING:
        return 'rolling: the last 24 hours'
    return f"daily at {row['reset']} {row['timezone']}, last at {_iso(row['since'].timestamp())}"


def _frees(row):
    """A rolling allowance's {kind: when its oldest counted request turns 24 hours old and one frees up (an ISO time), or
    None when none is counted}; None for one that resets at a clock time (all of it frees up then)."""
    if row['reset'] != allowance.ROLLING:
        return None
    return {kind: _iso((t + datetime.timedelta(hours=24)).timestamp()) if t else None for kind, t in row['oldest'].items()}


def _use(rows, want, as_backup):
    """What a check may use of each indexer in `rows` and what would be left of it after (#508): left after = left minus
    what it may use (below 0 when it does not fit). Searches: the check's of each indexer. Downloads are shared (the
    preflight holds the indexers together against them), so it may use up to the check's downloads of any one, as much as
    it has left. A backup indexer: its own part of both (brainrun.check_need)."""
    out = []
    for r in rows:
        use = {}
        for kind in allowance.KINDS:
            have = r[kind]['left']
            may = as_backup[kind] if r['backup'] else min(have, want[kind]) if kind == 'download' else want[kind]
            use[kind] = {'use': may, 'left': have, 'after': have - may}
        out.append({'slug': r['slug'], 'name': r['name'], 'backup': r['backup'], **use})
    return out


EVERYDAY_EVERY = 120  # seconds between reads of the everyday KaijuFlow's whole log (up to 30 MB)


def read_everyday(cfg, now, docker, kept):
    """(the everyday KaijuFlow's facts, its requests to the indexers) (#650): `running` (None: Docker can't be read, and
    the preflight refuses then too), `why` its use is not known (None: counted), and the `search` and `download` requests
    counted. No `docker`: as if it can't be read. `kept` keeps its requests for EVERYDAY_EVERY; whether it runs is read
    every time."""
    def cannot(argv, timeout=60):
        raise OSError('no docker')
    docker = docker or cannot
    try:
        running = bool(brainrun.everyday_containers(docker))
    except (brainrun.EverydayUnknown, OSError, subprocess.SubprocessError):
        running = None
    limits, _ = allowance.load_limits(allowance.limits_path(cfg))
    if not limits:  # no allowance to count it against: the key file's problem is said instead
        return {'running': running, 'why': 'there are no limits', 'search': 0, 'download': 0}, []
    at, use = kept.get('everyday use', (None, None))
    if at is None or not 0 <= (now - at).total_seconds() < EVERYDAY_EVERY:
        use = everydayuse.read_use(docker, min(allowance.last_reset(lim, now) for lim in limits.values()), limits)
        kept['everyday use'] = (now, use)
    requests, why = use
    counted = [kind for slug, kind, when_ in requests or [] if allowance.last_reset(limits[slug], now) <= when_]
    return {'running': running, 'why': why, **{kind: counted.count(kind) for kind in allowance.KINDS}}, requests or []


def read_allowance(test_dir=DEFAULT_TEST_DIR, runs=RUNS, now=None, docker=None, kept=None):
    """The indexer allowance as `brainrun.py usage` reads it (allowance.rows: the key file's limits and the stand-in's
    requests since each indexer's reset) with the everyday KaijuFlow's use counted too (read_everyday, `everyday`; the
    preflight does not count it): no request to any indexer. For the indexers switched on in
    KaijuFlow's test copy (all of the key file's when its config cannot be read), each backup marked; and what a quick
    and a full check need (brainrun.check_need) with whether each fits, as the preflight judges it
    (brainrun.allowance_problems: its sentences when not)."""
    now = datetime.datetime.fromtimestamp(now or time.time(), datetime.timezone.utc)
    cfg = {'test_dir': test_dir, 'runs_root': runs, 'key_file': None}
    everyday, more = read_everyday(cfg, now, docker, {} if kept is None else kept)
    found, problem = allowance.rows(cfg, now, more)
    io = brainrun.RealIO(cfg)
    rep, readable, _ = brainrun.setup_problems(cfg, io)
    on = {allowance.norm(slug) for s in readable for slug in rep['enabled'][s]} if readable else None
    backups = {allowance.norm(slug) for slug in brainrun.backup_slugs(rep, readable)}
    shown = [dict({k: v for k, v in r.items() if k not in ('since', 'timezone', 'oldest')}, reset=_reset_words(r),
                  frees=_frees(r), backup=r['slug'] in backups) for r in found or [] if on is None or r['slug'] in on]
    left = {r['slug']: {kind: r[kind]['left'] for kind in allowance.KINDS} for r in found or []}

    class Left:  # the allowance just read, as the preflight asks for it
        def allowance_left(self):
            return (None, problem) if problem else (left, None)
    needs = []
    for kind, full in ((checkkinds.QUICK, False), (checkkinds.FULL, True)):
        want, as_backup = brainrun.check_need({'full_check': full})
        why = brainrun.allowance_problems({'full_check': full}, Left(), rep, readable)
        needs.append({'kind': kind, 'search': want['search'], 'download': want['download'], 'backup': as_backup,
                      'fits': not why, 'why': [str(w) for w in why], 'use': _use(shown, want, as_backup)})
    return {'rows': shown, 'problem': problem, 'needs': needs, 'switched': on is not None, 'everyday': everyday}


CHECK_STEPS = {'preflight': 'the preflight: the setup check before anything is drawn (its folder is made once it passes)',
               'image build': f"building the {brainrun.IMAGE} image (the preflight's --rebuild-image)"}


# a check's ending (#501): passed the gold coin, failed the red ✕, any other end without a verdict didn't finish, the
# magenta ⚠ (a check the owner stopped on purpose is not shown at all, read_check); the icons are the main quest's
ENDINGS = {'pass': ('coin', 'passed'), 'FAIL': ('cross', 'failed')}
CUT_OFF = 'Its command is gone and it wrote no ending: no report, no verdict (killed, or the machine stopped).'
SHOWN_LINES = 5  # a running check's newest results shown open; the rest fold under them (#512); an ended check shows none


def _icon(kind):
    import board_quest_page as bqp  # here: the drawing's icons, one set for the whole board
    import board_snapshot as bs
    svg = {'coin': bqp.icon(bs.DONE, 'sm'), 'cross': bqp.icon(bs.STUCK, 'sm'), 'play': bqp.icon(bs.WORKING, 'sm'),
           'broke': '<svg class="ic sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" '
                    'fill="var(--you)"/><path d="M12 7v6" stroke="#ffffff" stroke-width="3" stroke-linecap="round"/>'
                    '<circle cx="12" cy="16.8" r="1.6" fill="#ffffff"/></svg>'}[kind]
    return f'<span class="ico {kind}" aria-hidden="true">{svg}</span>'


def _n(x):
    return f'{x:,}'


def _count(n, one, many):
    return f'{_n(n)} {one if n == 1 else many}'


def _check_html(m):
    """The check running now, or the one that ended lately (#496), from read_check, as the prototype's check box."""
    c = m.get('check')
    if not c or c.get('kind') not in (checkkinds.QUICK, checkkinds.FULL):
        return ''  # only quick and full checks (#501; the owner: drill-downs do not belong)
    name = checkkinds.NAMES.get(c['kind'], c['kind'] or 'A check')
    if c['state'] == 'ended':
        took = ''
        if when(c.get('started')) and when(c.get('ended_at')):
            took = f' after {duration((when(c["ended_at"]) - when(c["started"])).total_seconds())}'
        icon, said = ENDINGS.get(c['result'], ('broke', "didn't finish"))
        return (f'<div class="check" data-state="ended" data-result="{_e(c["result"])}" data-end="{icon}">'
                f'<b>{_icon(icon)}{_e(name)} {said}</b><div class="why">{_e(c["ended"])}</div>'
                f'<div class="muted">At {_e(clock(c["ended_at"]))}{_e(took)}, exit {_e(c["exit"])}; its report is in its '
                'folder.</div></div>')
    planned, done = c.get('planned'), c.get('done') or 0
    if c['state'] == 'starting':
        return (f'<div class="check" data-state="starting"><b>{_e(name)} starting</b>'
                f'<div class="playing">{_icon("play")} <span class="muted">Now:</span> '
                f'{_e(CHECK_STEPS.get(c["step"], c["step"]))}</div></div>')
    if c['state'] == 'running':
        head = f'<b>{_e(name)} playing</b>'
    else:
        head = f'<b>{_icon("broke")}{_e(name)} didn\'t finish</b><div class="why">{_e(CUT_OFF)}</div>'
    drawn, titles = c.get('titles_drawn'), c.get('titles_done') or 0
    if drawn:  # titles done out of those drawn (#496), the plays beside (a next episode, a play stopped early)
        said, pct = f'<b>{titles} of {drawn}</b> titles done', round(100 * titles / drawn)
        said += f' · {done} of {planned} plays' if planned else ''
    elif planned:  # a check from before its progress file counted titles
        said, pct = f'<b>{done} of {planned}</b> plays done', round(100 * done / planned)
    else:
        said, pct = 'Its titles are not drawn yet.', None
    far = f'<div>{said}</div>' + (f'<div class="meter"><i style="width:{pct}%"></i></div>' if pct is not None else '')
    at = f' <span class="muted">for {_since(c["step_at"], m["taken"])}</span>' if c.get('step_at') and c['state'] == 'running' else ''
    playing = (f'<div class="playing">{_icon("play")} {_e(c.get("title") or "")} <span class="muted">{_e(c.get("step") or "")}'
               f'</span>{at}</div>') if c.get('title') or c.get('step') else ''
    lines = [f'<li>{_e(LINE.sub(lambda x: x.group(6), ln))}</li>' for ln in c.get('lines') or []]
    results = ''.join(lines[:SHOWN_LINES]) + (
        f'<li><details><summary>{len(lines) - SHOWN_LINES} earlier</summary><ol class="results">'
        + ''.join(lines[SHOWN_LINES:]) + '</ol></details></li>' if len(lines) > SHOWN_LINES else '')
    used = '; '.join(f'{_e(slug)} {_count(u["search"], "search", "searches")}, {_count(u["download"], "download", "downloads")}'
                     for slug, u in (c.get('used') or {}).items())
    results += f'<li class="used">Used so far: {used}</li>' if used and c['state'] == 'running' else ''
    since = (f'<div class="muted">Running for {_since(c["started"], m["taken"])}, since {_e(clock(c["started"]))}</div>'
             if c.get('started') and c['state'] != 'cut off' else '')
    return (f'<div class="check" data-state="{_e(c["state"])}">{head}{playing}{far}'
            + (f'<ol class="results">{results}</ol>' if results else '') + since + '</div>')


def _frees_words(r, taken, counted=True):
    """When an indexer's allowance frees up, in the prototype's words: a rolling one "from 7:54 AM, bit by bit (the
    last 24 hours count)", as its oldest counted request turns 24 hours old ("7:54 AM tomorrow" when that is
    after the day of `taken`, the facts' time); one with a clock reset, all of it then.
    Not `counted`: the everyday KaijuFlow's use is not known, so nothing is called free (#650)."""
    frees = r.get('frees')
    if frees is None:
        last = re.search(r'last at (\S+)', r['reset'])
        nxt = when(last.group(1)) + datetime.timedelta(hours=24) if last and when(last.group(1)) else None
        return f'all of it at {clock(nxt.isoformat())}, every day' if nxt else r['reset']
    first = min((t for t in frees.values() if t), default=None)
    if not first:
        return 'nothing counted: all of it is free' if counted else 'not known'
    tomorrow = ' tomorrow' if when(first).date() > when(taken).date() else ''
    return f'from {clock(first)}{tomorrow}, bit by bit (the last 24 hours count)'


SHORT = re.compile(r'^(\S+) has (\d+) (searches|downloads) left today, and the check may need (\d+)')


def _short_words(why, rows, taken, counted=True):
    """The preflight's reason a check does not fit, as one short line: "Needs 180 downloads from ninjacentral; 166 left,
    freeing up from 7:54 AM" (its note for agents left out); a reason in other words, up to its first colon."""
    m = SHORT.match(why)
    up_to = '' if counted else 'up to '
    if not m:
        have, need, rest = why.split(': ')[0].replace(' left today', ' left now').partition(', and the check')
        return re.sub(r'(?<= )(?=[1-9]\d*\b)', up_to, have) + need + rest
    who, have, kind, need = m.groups()
    row = next((r for r in rows if r['slug'] == who or r['name'] == who), None)
    frees = _frees_words(row, taken, counted) if row else ''
    frees = frees.replace(', bit by bit (the last 24 hours count)', '')
    return (f'Needs {_n(int(need))} {kind} from {who}; {up_to}{_n(int(have))} left'
            + (f', freeing up {frees}' if frees.startswith('from') else f', {frees}' if frees and frees != 'not known' else ''))


def _in_the_way(m):
    """What stops any check from starting now, whatever the allowance (#650): a check that runs, the everyday KaijuFlow
    (brainrun.everyday_problems). The preflight's other refusals (the test setup, the network, the power) are its own."""
    out, running = [], m['allowance']['everyday']['running']
    if (m.get('check') or {}).get('state') in ('starting', 'running'):
        out.append('A check is running.')
    if running:
        out.append('Your everyday KaijuFlow is running: a check needs it stopped first.')
    elif running is None:
        out.append("Docker can't be read, so nothing says whether your everyday KaijuFlow is running.")
    return out


def _card_html(n, rows, in_the_way, taken, counted):
    """A quick or a full check's card (the prototype's .fit, compact: review-all-1): whether it could start now (what is
    in the way and one short reason of the allowance when not), and #508's table: what it may use of each indexer and what would be left of each after it."""
    name = checkkinds.NAMES[n['kind']]
    why = in_the_way + [_short_words(w, rows, taken, counted) for w in n['why']]
    if why:
        fits = (f'<div class="y no">✕ {"Can&#x27;t start now" if in_the_way else "Does not fit now"}</div>'
                + ''.join(f'<div class="why">{_e(w)}</div>' for w in why))
    else:
        fits = f'<div class="y">✓ Fits now{"" if counted else ", going by what is counted"}</div>'
    body = ''
    for u in n.get('use') or []:
        s_, d = u['search'], u['download']
        up_to = '' if u['backup'] else 'up to '
        left = (f'<span class="nw">{_left_after(s_["after"], "searches", counted)},</span> '
                f'<span class="nw">{_left_after(d["after"], "downloads", counted)}</span>')
        body += (f'<tr><td>{_e(u["name"])}{" <span class=muted>(backup)</span>" if u["backup"] else ""}</td>'
                 f'<td><span class="nw">{_n(s_["use"])} searches,</span> <span class="nw">{up_to}{_n(d["use"])} '
                 f'downloads</span></td><td>{left}</td></tr>')
    table = ('<table class="after"><tr><th>Indexer</th><th>May use</th><th>Left after</th></tr>' + body + '</table>'
             if body else '')
    return (f'<div class="fit" data-card="{_e(n["kind"])}" data-fits="{"no" if why else "yes"}">'
            f'<div class="h">{_e(name)}</div>{fits}{table}</div>')


def _left_after(n, kind, counted):
    if n < 0:
        return f'<b class="short">{"" if counted else "at least "}{_n(-n)} {kind} short</b>'
    return f'{"" if counted or not n else "up to "}{_n(n)} {kind}'


def _everyday_html(d):
    """Whether the allowance counts the everyday KaijuFlow (#650), as one line under its table."""
    said = (f'is not counted: {d["why"]}.' if d['why'] else
            f'is counted too: {_count(d["search"], "search", "searches")}, {_count(d["download"], "download", "downloads")}.')
    return f'<p class="muted everyday">Your everyday KaijuFlow {_e(said)}</p>'


def _allowance_html(m):
    """The indexer allowance table and the quick and full check cards (the prototype's `checks`), no lede (#512)."""
    a = m.get('allowance')
    if not a:
        return '<p class="muted">The allowance could not be read yet.</p>'
    if a['problem']:
        return f'<p class="errors">{_e(a["problem"])}</p>'
    counted = a['everyday']['why'] is None
    up_to = '' if counted else 'up to '
    rows = ''.join(
        f'<tr><td><b>{_e(r["name"])}</b>{" <span class=muted>(backup)</span>" if r["backup"] else ""}</td>'
        + ''.join(f'<td class="n">{up_to}{_n(r[k]["left"])} of {_n(r[k]["limit"])}</td>' for k in allowance.KINDS)
        + f'<td class="muted">{_e(_frees_words(r, m["taken"], counted))}</td></tr>' for r in a['rows'])
    table = ('<table class="allow"><tr><th>Indexer</th><th>Searches left</th><th>Downloads left</th><th>Frees up</th></tr>'
             f'{rows}</table>' if rows else '<p class="muted">No switched-on indexer has limits.</p>')
    in_the_way = _in_the_way(m)
    cards = ''.join(_card_html(n, a['rows'], in_the_way, m['taken'], counted) for n in a['needs'])
    return f'<div id="allowance">{table}{_everyday_html(a["everyday"])}<div class="fitcards">{cards}</div></div>'


# page.html's checks styles, as they are
CSS = '''
.check{border:2px solid var(--blue);border-radius:12px;padding:14px 16px;margin-bottom:18px}
.check[data-end=coin]{border-color:#d9a62a}.check[data-end=cross]{border-color:var(--red)}
.check[data-end=broke],.check[data-state="cut off"]{border-color:var(--you);background:var(--you-bg)}
.check .playing{font-size:20px;font-weight:700;margin:6px 0}.check .playing .muted{font-weight:400}
.check .why{margin:4px 0}
.ico{display:inline-grid;vertical-align:-4px;margin-right:6px}.ico.broke{color:var(--magenta)}.ico.cross{color:var(--red)}
.results{margin:6px 0 0;padding-left:0;list-style:none;font-size:15px;color:var(--muted)}
.meter{height:12px;border-radius:6px;background:var(--panel);overflow:hidden;max-width:360px;margin:4px 0}
.meter i{display:block;height:100%;background:var(--blue)}
.everyday{font-size:15px;margin:8px 0 0}
.fitcards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,280px),1fr));gap:14px;margin-top:16px}
.fit{border:2px solid var(--rule);border-radius:12px;padding:12px 16px}
.fit .h{font-size:20px;font-weight:800}
.fit .y{font-size:18px;font-weight:700;margin-top:2px}.fit .y.no{color:var(--red)}
.fit .why{font-size:16px;color:var(--muted)}
.after{font-size:15px;margin-top:8px}.after .nw{white-space:nowrap}.after th,.after td{padding:3px 10px 3px 0}.after .short{color:var(--red)}
'''


FEEDS = ('the running check', 'the allowance')  # each read on its own: one that fails is said in this section


def gather(ctx):
    """The running check and the allowance, each read through the Gatherer's `read` (one that cannot be read keeps its
    last facts and is said with since when in this section, #501 story 49)."""
    return {'check': ctx.read(FEEDS[0], lambda: read_check(ctx.runs, ctx.proc, ctx.clock())),
            'allowance': ctx.read(FEEDS[1], lambda: read_allowance(ctx.test_dir, ctx.runs, ctx.clock(), ctx.docker, ctx.kept))}


def section(snap):
    """Checks: the check running now (or ended lately) and the allowance with the quick and full check cards."""
    return ('<section id="checks"><h2>Checks</h2>' + _check_html(snap) + _allowance_html(snap)
            + '</section><!--checks-->')

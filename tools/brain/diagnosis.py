"""Diagnosis (#283, spec #279): one call, an evidence folder in, and for each failure of that play one answer.

    python3 -I tools/brain/diagnosis.py diagnose <check folder | evidence folder>   diagnose and write diagnosis.json
    python3 -I tools/brain/diagnosis.py record <check folder>     put its proved occurrences and ruled-out leads on the Casebook
    python3 -I tools/brain/diagnosis.py refingerprint [runs root]  fingerprint every stored failure and Case log with the current rules
    python3 -I tools/brain/diagnosis.py fix <check folder> [--casebook DIR] [--dry-run]   its proved causes' fixes (#288)
    python3 -I tools/brain/diagnosis.py case <list|show|run|add|repeat|entry> ...   work a Case log (#287; case --help)

The answers: *found: X, proved by Clues A, B* (a lead's confirming recipe passed on this failure's own evidence),
*suspected: X (no confirming test)* (a look-alike whose recipe cannot run yet), or *new* (no entry matches, or every
lead was ruled out). A fingerprint match only orders the leads; only a passing recipe names a cause. A lead whose recipe
fails is ruled out for this failure. The fingerprint (kind | where it failed | the reason, masked) follows the masking
rules in masking-rules.json; every answer records the rules' version, and a new version fingerprints every stored
failure again. Formats: tools/brain/docs/formats.md, "Diagnosis".
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import batchgo  # noqa: E402
import brainreport as br  # noqa: E402
import casebook  # noqa: E402
import caselog  # noqa: E402
import clues  # noqa: E402
import evidence  # noqa: E402
import fixing  # noqa: E402
import scoreboard  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, 'masking-rules.json')
LIST_OWN = ('list_filter', 'list_sort', 'regeneration_group', 'list_build', 'head_start', 'list')
EVENTS = ('played', 'play_failed')
# Kaiju Search's evidence lines (dev switch only, #285), the title lookup's (#1037) and the holes check ahead finds in a
# copy that plays (051-05), what the check of every piece found (#1431) and a video's waits for the Yamata Reactor (#1345): no step, so
# never where it failed
EVIDENCE_LINES = ('search', 'title_lookup', 'title_request', 'check_ahead_hole', 'forewatch', 'stream_wait')


def _stream_went_on(s):
    """A line of the video's sending (#1345; the video proxy's before 0.9.0, #770) that says the stream went on or ended well: never where a play failed (#778). A
    `stream_end` that is not ok (`reactor_error`; `quiet`, `altmount_error` before 0.9.0) is the stream failing, so it can be."""
    return s.get('step') == 'stream_reconnect' or (s.get('step') == 'stream_end' and s.get('ok'))
FAILED_LINE = re.compile(r'❌ (?:Failed: (?P<a>.*)|Stream failed \[\d+/\d+\] .*?: (?P<b>AltMount .*|.*))$')
NEAR_S = 2  # a KaijuFlow failure line belongs to the failed step it is this near to (builds before play_failed)


# --------------------------------------------------------------------------- the fingerprint

def load_rules(path=RULES):
    with open(path) as f:
        rules = json.load(f)
    if not isinstance(rules.get('version'), int) or rules['version'] < 1:
        raise ValueError(f'{path}: version must be a whole number from 1')
    return rules


def _checked(ev, release):
    return any(s.get('step') == 'play_check' and s.get('ok') and s.get('title') == release for s in ev.steps)


def _line(s):
    return f"{s['step']} {'ok' if s.get('ok') else 'not ok'}"


def _failing_step(ev, release):
    """The step line where one Source failed: its first prepare step that was not ok, else its last prepare step."""
    steps = [s for s in ev.steps if s.get('title') == release and s.get('step') in clues.PREPARE]
    bad = [s for s in steps if not s.get('ok')]
    return bad[0] if bad else (steps[-1] if steps else None)


def _reason(ev, release, step):
    """Why one Source failed: its `play_failed` reason, or (builds from before #242) KaijuFlow's own failure line
    nearest to its failing step."""
    for s in ev.steps:
        if s.get('step') == 'play_failed' and s.get('title') == release and s.get('reason'):
            return s['reason']
    if step is None:
        return ''
    at, best = br.parse_ts(step['t']), None
    for line in ev.kf_lines:
        m = FAILED_LINE.search(line)
        t = clues._ts(line)
        if not m or t is None:
            continue
        gap = abs((t - at).total_seconds())
        if gap <= NEAR_S and (best is None or gap < best[0]):
            best = (gap, (m.group('a') or m.group('b') or '').strip())
    return best[1] if best else ''


TOO_SHORT = 'too short for the title'  # how the why of a play whose video cannot be the title starts (quickcheck.too_short)


def failures(ev):
    """The failures of one play: one per Source that failed for it (AltMount refused it, or it failed after its check),
    in the order they failed, and one for the play itself when no Source failed (nothing to play, a fail before any
    Source, a slow play) or when the wrong title played, or a video too short to be the title (#611; story 71: its
    refused Sources are their own failures, check misses or Regenerations, as video came). Each: release, kind, step (the failing step line or None), where, reason."""
    o = ev.meta.get('outcome') or {}
    if not ev.meta.get('kept_because'):
        return []  # a play that went fine (a Drill-down keeps its folder too, #272) has no failure
    if o.get('outcome') == 'fail':
        play_kind = 'wrong title' if (o.get('why') or '').startswith('the wrong title played') else 'fail'
    elif o.get('outcome') == 'nothing to play':
        play_kind = 'nothing to play'
    else:
        play_kind = None
    wrong_video = play_kind == 'wrong title' or (play_kind == 'fail' and (o.get('why') or '').startswith(TOO_SHORT))
    out = []
    for f in ev.meta.get('failed_sources') or []:
        if f.get('failed') not in ('play', 'import'):
            continue  # a Source its Play-time check stopped is the check working, not a failure
        release = f['release']
        step = _failing_step(ev, release)
        kind = play_kind if play_kind in ('fail', 'nothing to play') and not wrong_video else \
            ('check miss' if _checked(ev, release) else 'regeneration')
        out.append({'release': release, 'kind': kind, 'step': step, 'where': _line(step) if step else 'none',
                    'reason': _reason(ev, release, step)})
    if out and not wrong_video:
        return out
    steps = [s for s in ev.steps if br.step_name(s) not in LIST_OWN + EVENTS + EVIDENCE_LINES and not _stream_went_on(s)]
    step = steps[-1] if steps else None
    kind = play_kind or ('slow play' if o.get('slow') else br.current_name(ev.meta.get('kept_because')) or 'fail')
    reason = o.get('why') or '' if play_kind else ''
    if reason.startswith(TOO_SHORT):  # one cause, one fingerprint: judged by its length or by its size
        reason = TOO_SHORT
    if kind == 'slow play':
        step, reason = _slow(ev, steps) or (step, reason)
    return out + [{'release': None, 'kind': kind, 'step': step, 'where': _line(step) if step else 'none', 'reason': reason}]


def _played(ev):
    """The release whose video played: its `played` line's (#242), else the one whose `first_byte` was ok last."""
    title = next((s.get('title') for s in ev.steps if s.get('step') == 'played' and s.get('title')), None)
    return title or next((s.get('title') for s in reversed(ev.steps) if s.get('step') == 'first_byte' and s.get('ok')), None)


def _slow(ev, steps):
    """(step, reason) of a slow play: the played Source's last step line (the Walk can go on after it), and the step
    of it that took the most time, `most time in <step>`; None when no Source is known to have played."""
    played = _played(ev)
    mine = [s for s in steps if played and s.get('title') == played]
    if not mine:
        return None
    longest = max((s for s in mine if s.get('step') in clues.PREPARE + ('play_check',)), key=lambda s: s.get('ms') or 0,
                  default=None)
    return mine[-1], f"most time in {longest['step']}" if longest else ''


def _never_a_sign(ev):
    """{placeholder: [values]} of what the evidence names that is never part of a fingerprint."""
    meta = ev.meta
    title = meta.get('title') or []
    titles = {meta.get('label'), title[2] if len(title) > 2 else None}
    titles |= {re.sub(r'\s+S\d+E\d+$', '', t) for t in titles if t}
    releases = {s.get('title') for s in ev.steps} | {f.get('release') for f in meta.get('failed_sources') or []}
    releases.add((meta.get('outcome') or {}).get('release'))
    indexers = {s.get('source') for s in ev.steps}
    indexers |= {i.get('indexer') for i in (meta.get('outcome') or {}).get('indexers') or [] if isinstance(i, dict)}
    jobs = {str(s['job']) for s in ev.steps if s.get('job') is not None}
    return {'title': titles, 'indexer': indexers, 'release': releases, 'job': jobs}


def mask(reason, ev, rules):
    """The reason with what is never a sign replaced (the title, indexer, release names and job ids the evidence
    names), then the masks in order; a `keep` mask protects what it matches from the masks after it. A `first` mask runs
    before the names are replaced (the app's name, which a title such as `Kaiju` could split, #830)."""
    parts = [(reason or '', False)]  # (text, done)

    def apply(pattern, repl, flags=0):
        nonlocal parts
        out = []
        for text, done in parts:
            if done:
                out.append((text, done))
                continue
            at = 0
            for m in re.finditer(pattern, text, flags):
                if m.start() == m.end():
                    continue
                out.append((text[at:m.start()], False))
                out.append((m.group(0) if repl is None else repl, True))
                at = m.end()
            out.append((text[at:], False))
        parts = [(t, d) for t, d in out if t]

    for m in rules['masks']:
        if m.get('first'):
            apply(m['pattern'], None if m.get('keep') else m['with'])
    values = []
    for name, found in _never_a_sign(ev).items():
        placeholder = rules['never_a_sign'].get(name)
        if placeholder:
            values += [(v, placeholder) for v in found if v and len(v) >= 2]
    for value, placeholder in sorted(values, key=lambda v: -len(v[0])):
        edge = r'(?<![A-Za-z0-9])' if value[0].isalnum() else ''
        tail = r'(?![A-Za-z0-9])' if value[-1].isalnum() else ''
        apply(edge + re.escape(value) + tail, placeholder, re.I)
    for m in rules['masks']:
        if not m.get('first'):
            apply(m['pattern'], None if m.get('keep') else m['with'])
    return re.sub(r'\s+', ' ', ''.join(t for t, _ in parts)).strip()


def fingerprint(failure, ev, rules):
    return f"{failure['kind']} | {failure['where']} | {mask(failure['reason'], ev, rules) or '-'}"


# --------------------------------------------------------------------------- matching and proving

def sign_fits(sign, fp):
    """Whether a Casebook sign (`<kind> | <step> ok|not ok | <reason>`, `*` for anything) fits a fingerprint."""
    want, got = sign.split(' | ', 2), fp.split(' | ', 2)
    if len(want) != 3 or len(got) != 3:
        return False
    for w, g in zip(want[:2], got[:2]):
        if w != '*' and w != g:
            return False
    pattern = '.*'.join(re.escape(p) for p in want[2].split('*'))
    return re.fullmatch(pattern, got[2], re.S) is not None


def load_index(folder=None):
    folder = casebook.FOLDER if folder is None else folder
    with open(os.path.join(folder, casebook.INDEX)) as f:
        return json.load(f)['entries']


def leads(fp, entries, altmount=True):
    """The entries whose match fits, most occurrences first, each with the sign that fit. `altmount`: AltMount made the play
    (clues.made_with_altmount); without it an entry whose cause went with AltMount (`superseded`) is none."""
    out = []
    for e in entries:
        if e.get('superseded') and not altmount:
            continue
        sign = next((m for m in e['match'] if sign_fits(m['sign'], fp)), None)
        if sign:
            out.append({'id': e['id'], 'sign': sign['sign'], 'sign_rules': sign['rules'], 'occurrences': e['occurrences'],
                        'status': e['status'], 'whose': e['whose'], 'confirm': e['confirm']})
    return sorted(out, key=lambda lead: (-lead['occurrences'], lead['id']))


def prove(lead, ev, failure, library):
    """Runs the lead's confirming recipe on this failure's evidence: `result` proved, ruled out (an answer opposite to the
    recipe's), can't tell, or no confirming test (no evidence kept, or a Clue not built yet)."""
    confirm = lead['confirm']
    if confirm == casebook.NO_EVIDENCE:
        return dict(lead, result='no confirming test', why=casebook.NO_EVIDENCE, clues=[])
    missing = [c['clue'] for c in confirm if c['clue'] not in library]
    if missing:
        return dict(lead, result='no confirming test', why='Clues not built yet: ' + ', '.join(missing), clues=[])
    ran = []
    for item in confirm:
        r = clues.run(item['clue'], ev, failure, library)
        ran.append(dict(r, wanted=item['answer']))
    if any(r['answer'] != r['wanted'] and r['answer'] in (clues.YES, clues.NO) for r in ran):
        result = 'ruled out'
    elif all(r['answer'] == r['wanted'] for r in ran):
        result = 'proved'
    else:
        result = "can't tell"
    return dict(lead, result=result, clues=ran)


def verdict(tried):
    """(verdict, cause, proved_by, says) from the tried leads."""
    proved = [t for t in tried if t['result'] == 'proved']
    if proved:
        names = [c['clue'] for c in proved[0]['clues']]
        also = ''.join(f"; also found: {t['id']}" for t in proved[1:])
        return 'found', proved[0]['id'], names, f"found: {proved[0]['id']}, proved by Clues {', '.join(names)}{also}"
    open_ = [t for t in tried if t['result'] in ('no confirming test', "can't tell")]
    if open_:
        t = open_[0]
        why = 'no confirming test' if t['result'] == 'no confirming test' else "its confirming test could not tell"
        return 'suspected', t['id'], [], f"suspected: {t['id']} ({why})"
    if tried:
        return 'new', None, [], 'new: every lead was ruled out (' + ', '.join(t['id'] for t in tried) + ')'
    return 'new', None, [], 'new: no Casebook entry matches'


def diagnose(folder, entries=None, library=None, rules=None):
    """Diagnosis of one evidence folder: {'folder', 'check', 'title', 'label', 'rules', 'failures': [...]}, each failure
    {'release', 'kind', 'where', 'reason', 'fingerprint', 'leads' (tried, in order), 'verdict', 'cause', 'proved_by',
    'says'}."""
    ev = evidence.read(folder)
    entries = load_index() if entries is None else entries
    library = clues.CLUES if library is None else library
    rules = load_rules() if rules is None else rules
    out = []
    altmount = clues.made_with_altmount(ev)
    for f in failures(ev):
        fp = fingerprint(f, ev, rules)
        tried = [prove(lead, ev, f, library) for lead in leads(fp, entries, altmount)]
        v, cause, proved_by, says = verdict(tried)
        out.append({'release': f['release'], 'kind': f['kind'], 'where': f['where'], 'reason': f['reason'],
                    'fingerprint': fp, 'leads': tried, 'verdict': v, 'cause': cause, 'proved_by': proved_by, 'says': says})
    meta = ev.meta
    return {'folder': os.path.basename(os.path.normpath(folder)), 'check': meta.get('check'), 'title': meta.get('title'),
            'label': meta.get('label'), 'rules': rules['version'], 'failures': out}


# --------------------------------------------------------------------------- stored failures: a check's evidence folders

STORED = 'diagnosis.json'  # in each evidence folder (that play's answers) and in the check's folder (the summary)


def evidence_folders(run_dir):
    d = os.path.join(run_dir, evidence.DIR)
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    return [os.path.join(d, n) for n in names if os.path.exists(os.path.join(d, n, 'evidence.json'))]


def store(folder, result, earlier=()):
    """Writes one play's answers into its evidence folder, with the fingerprints of earlier rule versions."""
    br.write_json(os.path.join(folder, STORED), dict(result, earlier=list(earlier)))


def diagnose_stored(folder, entries=None, library=None, rules=None):
    """Diagnoses one stored evidence folder and writes its diagnosis.json; an earlier answer made with other rules goes
    into `earlier` (its version and fingerprints)."""
    old = br.read_json(os.path.join(folder, STORED))
    result = diagnose(folder, entries, library, rules)
    earlier = list((old or {}).get('earlier') or [])
    if old and old.get('rules') != result['rules']:
        earlier.append({'rules': old.get('rules'), 'fingerprints': [f.get('fingerprint') for f in old.get('failures') or []]})
    store(folder, result, earlier)
    return dict(result, earlier=earlier)


def explained(f):
    """Whether a failure's cause is known: found by its own confirming test, or `solved` in its Case log (mark_solved)."""
    return f['verdict'] == 'found' or bool(f.get('solved'))


def mark_solved(summary, run_dir, solved):
    """Puts `solved` (the Casebook entry) on each failure of a check's summary that Diagnosis did not find and its Case
    log solved (caselog.solved), and counts it so; the failures of an earlier check solved since too (#612)."""
    for p in summary.get('plays') or []:
        for f in p['failures']:
            entry = solved.get((os.path.abspath(os.path.join(run_dir, p['evidence'])), f.get('release')))
            if entry and f['verdict'] != 'found':
                f['solved'], f['says'] = entry, f'solved before: {entry} (its Case log proved it on this failure)'
    fs = [f for p in summary.get('plays') or [] for f in p['failures']]
    if summary.get('counts'):
        summary['counts'].update(unexplained=sum(1 for f in fs if not explained(f)), solved=sum(1 for f in fs if f.get('solved')))
    return summary


def solved_failures(cases, book, library):
    """caselog.solved over the Casebook's entries whose confirming test runs (an entry with none is only suspected)."""
    import drill  # noqa: PLC0415  (it imports this module)
    if cases is None:
        return {}
    library = clues.CLUES if library is None else library
    return caselog.solved(cases, {i for i, e in casebook.load(book)[0].items() if drill.runnable(e, library)})


def counts(plays):
    """The report's numbers over a check's answers (story 57)."""
    fs = [f for p in plays for f in p.get('failures') or []]
    return {'failures': len(fs), 'new': sum(1 for f in fs if not f['leads']), 'matched': sum(1 for f in fs if f['leads']),
            'proved': sum(1 for f in fs if f['verdict'] == 'found'),
            'unexplained': sum(1 for f in fs if not explained(f)),
            'solved': sum(1 for f in fs if f.get('solved')),
            'suspected': sum(1 for f in fs if f['verdict'] == 'suspected'),
            'unreadable': sum(1 for p in plays if p.get('error'))}


def summarize(run_dir, plays, rules, library=None, kept=None):
    """Writes the check's summary; `kept` are the fields of its earlier summary to keep (a new masking version)."""
    keep = ('release', 'kind', 'fingerprint', 'verdict', 'cause', 'proved_by', 'says')
    out = dict(kept or {}, rules=rules['version'], counts=counts(plays), plays=[])
    if library is not None:
        out['library'] = sorted(library)  # the Clues there were, so the next check tells reused from new (#288)
    for p in plays:
        row = {'evidence': os.path.relpath(p['path'], run_dir), 'label': p.get('label')}
        if p.get('error'):
            row['error'] = p['error']
        row['failures'] = [{k: f.get(k) for k in keep} for f in p.get('failures') or []]
        out['plays'].append(row)
    br.write_json(os.path.join(run_dir, STORED), out)
    return out


def diagnose_check(run_dir, entries=None, library=None, rules=None):
    """Diagnoses every evidence folder of one check (its run folder): each folder's diagnosis.json, and the check's
    summary in <run folder>/diagnosis.json. An unreadable folder is said in the summary and the others go on."""
    entries = load_index() if entries is None else entries
    rules = load_rules() if rules is None else rules
    plays = []
    for folder in evidence_folders(run_dir):
        try:
            plays.append(dict(diagnose_stored(folder, entries, library, rules), path=folder))
        except Exception as e:  # noqa: BLE001  (one broken folder never stops the others)
            plays.append({'path': folder, 'error': br.scrub_text(f'{type(e).__name__}: {e}'), 'failures': []})
    return summarize(run_dir, plays, rules, clues.CLUES if library is None else library)


def stored_checks(root):
    """The run folders under `root` (and its archive/) that hold an evidence folder."""
    out = []
    for base in (root, os.path.join(root, 'archive')):
        try:
            names = sorted(os.listdir(base))
        except OSError:
            continue
        out += [os.path.join(base, n) for n in names if evidence_folders(os.path.join(base, n))]
    return out


def refingerprint(root, rules=None, entries=None, library=None):
    """Fingerprints again every stored failure under the runs root whose answers were made with another rules version
    (and diagnoses it again: the leads follow the fingerprint); returns the evidence folders it changed."""
    rules = load_rules() if rules is None else rules
    entries = load_index() if entries is None else entries
    changed = []
    for run_dir in stored_checks(root):
        mine = []
        for folder in evidence_folders(run_dir):
            old = br.read_json(os.path.join(folder, STORED))
            if old is not None and old.get('rules') != rules['version']:
                mine.append(folder)
        if mine:
            for folder in mine:
                diagnose_stored(folder, entries, library, rules)
            changed += mine
            plays = []
            for folder in evidence_folders(run_dir):
                d = br.read_json(os.path.join(folder, STORED))
                if d is not None:
                    plays.append(dict(d, path=folder))
            old = br.read_json(os.path.join(run_dir, STORED)) or {}
            summarize(run_dir, plays, rules, kept={k: v for k, v in old.items() if k not in ('rules', 'counts', 'plays')})
    return changed


# --------------------------------------------------------------------------- after a check, and its report

def live_clues(run_dir, open_usenet, now=None):
    """The live read-only Clues (clues.LIVE), asked once for every failed Source of the check whose NZB its evidence
    folder kept, over one connection (`open_usenet()`, opened only when there is something to ask and closed at the
    end); each folder's answers go into its live.json. Returns how many Sources were asked about."""
    jobs = []
    for folder in evidence_folders(run_dir):
        ev = evidence.read(folder)
        mine = [f for f in failures(ev) if f['release'] and ev.nzb(f['release']) is not None]
        if mine:
            jobs.append((folder, ev, mine))
    if not jobs:
        return 0
    when = br.iso(now or datetime.datetime.now(datetime.timezone.utc))
    try:
        usenet = open_usenet()
    except Exception as e:  # noqa: BLE001  (no provider login: the Clues that need it say they could not tell)
        for folder, _, _ in jobs:
            br.write_json(os.path.join(folder, evidence.LIVE), {'t': when, 'error': br.scrub_text(f'{type(e).__name__}: {e}')})
        return 0
    asked = 0
    try:
        for folder, ev, mine in jobs:
            answers = {}
            for f in mine:
                asked += 1
                for name in sorted(clues.LIVE):
                    r = clues.run_live(name, ev, f, usenet)
                    answers.setdefault(name, {})[f['release']] = {'answer': r['answer'], 'facts': r['facts']}
            br.write_json(os.path.join(folder, evidence.LIVE), {'t': when, 'clues': answers})
    finally:
        usenet.close()
    return asked


def live_searches(run_dir, open_search, now=None):
    """The live search Clues (clues.LIVE_SEARCH, #287), asked once for every play of the check that had nothing to play,
    through one stand-in (`open_search()`: an object with `get(slug, params)`, `spare(slug)` and `close()`, as
    brainrun.StandinSearch, opened only when there is such a play and closed at the end); each folder's answers go into
    its live.json under `play`, beside the live Clues' `clues`. A Clue that may ask many pages is asked after every other
    Clue of every play (clues.live_search_order). Returns how many plays were asked about."""
    jobs = []
    for folder in evidence_folders(run_dir):
        ev = evidence.read(folder)
        mine = [f for f in failures(ev) if not f['release'] and f['kind'] == clues.NOTHING]
        if mine:
            jobs.append((folder, ev, mine[0]))
    if not jobs:
        return 0
    when = br.iso(now or datetime.datetime.now(datetime.timezone.utc))

    def keep(folder, play):
        path = os.path.join(folder, evidence.LIVE)
        br.write_json(path, dict(br.read_json(path) or {}, play=play))
    try:
        search = open_search()
    except Exception as e:  # noqa: BLE001  (no stand-in: the Clues that need it say they could not tell)
        for folder, _, _ in jobs:
            keep(folder, {'t': when, 'error': br.scrub_text(f'{type(e).__name__}: {e}')})
        return 0
    try:
        answers = {folder: {} for folder, _, _ in jobs}
        for name in clues.live_search_order():
            for folder, ev, f in jobs:
                r = clues.run_live_search(name, ev, f, search.get, search.spare)
                answers[folder][name] = {k: v for k, v in r.items() if k != 'clue'}
                keep(folder, {'t': when, 'clues': answers[folder]})
    finally:
        search.close()
    return len(jobs)


def open_cases(run_dir, cases, library=None):
    """A Case log for every failure of the check with no proved cause (new or suspected): opened, or joined when one
    with its fingerprint is there, the code's attempt written into it (caselog.open_or_join). [{'id', 'status',
    'occurrences', 'new'}], one per Case log, in the order the failures came."""
    out = {}
    for folder in evidence_folders(run_dir):
        d = br.read_json(os.path.join(folder, STORED))
        if not d:
            continue
        ev = evidence.read(folder)
        for f, said in zip(failures(ev), d['failures']):
            if said['verdict'] == 'found':
                continue
            f = dict(f, fingerprint=said['fingerprint'])
            cid, new, _ = caselog.open_or_join(cases, folder, ev, f, dict(said, rules=d['rules']), library)
            log = caselog.load(os.path.join(cases, cid))
            row = out.setdefault(cid, {'id': cid, 'status': log['status'], 'occurrences': 0, 'new': False})
            row.update(status=log['status'], occurrences=len(log['occurrences']), new=row['new'] or new)
    return list(out.values())


def _is_paused(cases, cid):
    try:
        return caselog.paused_on_ticket(caselog.load(os.path.join(cases, cid)))
    except (OSError, ValueError, caselog.Refused):
        return False


def _start_agent(summary, run_dir, cases, agent, alert):
    """Starts the diagnosing agent on the check's open, unpaused Case logs and tells the owner in one line (story 49).
    Case logs already paused behind an open ticket (next.do == 'ticket') record the new occurrence without re-spawning."""
    waiting = [k['id'] for k in summary.get('cases') or [] if k['status'] == caselog.OPEN and not _is_paused(cases, k['id'])]
    if not waiting or agent is None:
        return
    try:
        started, error = agent(cases, waiting, run_dir), None
    except Exception as e:  # noqa: BLE001  (the check's report comes first; the line says so)
        started, error = None, br.scrub_text(f'{type(e).__name__}: {e}')
    summary['agent'] = {'started': started, 'error': error, 'cases': waiting}
    n = sum(1 for p in summary['plays'] for f in p['failures'] if not explained(f))
    logs = f"Case log{'s' if len(waiting) > 1 else ''} {', '.join(waiting)}"
    line = f"Diagnosis: {br.plural(n, 'failure')} in {os.path.basename(os.path.normpath(run_dir))} " \
           f"{'has' if n == 1 else 'have'} no proved cause; "
    line += f'the diagnosing agent is on {logs} ({started}).' if error is None else \
        f"the diagnosing agent could not start ({error}): {logs} wait{'s' if len(waiting) == 1 else ''} for it."
    if alert is not None:
        try:
            alert(line)
        except Exception:  # noqa: BLE001, S110  (an alert that fails never stops the check)
            pass


def stored_plays(run_dir):
    """Every diagnosed evidence folder of a check: {'path', 'evidence' (relative to the run folder), 'meta', 'diagnosis'}."""
    out = []
    for folder in evidence_folders(run_dir):
        d = br.read_json(os.path.join(folder, STORED))
        if d is not None:
            out.append({'path': folder, 'evidence': os.path.relpath(folder, run_dir), 'meta': evidence.read(folder).meta,
                        'diagnosis': d})
    return out


def after_check(run_dir, runs_root, entries=None, library=None, rules=None, usenet=None, cases=None, agent=None,
                alert=None, book=None, tracker=None, search=None):
    """What a check runs by itself at its end when a play left an evidence folder: the live Clues asked once (when
    `usenet` opens the connection for them; the live search Clues when `search` opens the stand-in for them), every stored failure under the runs root fingerprinted again if the masking
    rules changed (the Case logs under `cases` too), then this check's plays diagnosed against the Casebook in `book` (default the repo's), every proved
    cause's fix (fixing.after_check: a KaijuFlow cause's ticket, filed through `tracker` unless it is None, a dry run),
    and every failure with no proved cause put in its Case log under `cases`; when one of those logs is open,
    `agent(cases, ids, run_dir)` starts the diagnosing agent on them and `alert(line)` tells the owner in one line. The
    summary; a check that left no evidence folder gets only its scoreboard (spec #279: after every check), and no
    diagnosis.json."""
    if not evidence_folders(run_dir):
        book = casebook.FOLDER if book is None else book
        return {'scoreboard': score(run_dir, runs_root, {}, library, book, cases),
                'open_cases': None if cases is None else caselog.count_open(cases)}
    if usenet is not None:
        live_clues(run_dir, usenet)
    if search is not None:
        live_searches(run_dir, search)
    book = casebook.FOLDER if book is None else book
    rules = load_rules() if rules is None else rules
    entries = load_index(book) if entries is None else entries
    refingerprint(runs_root, rules, entries, library)
    if cases is not None:
        caselog.refingerprint(cases, rules)
    summary = diagnose_check(run_dir, entries, library, rules)
    summary['fixes'] = fixing.after_check(run_dir, stored_plays(run_dir), book, tracker)
    if cases is not None:
        summary['cases'] = open_cases(run_dir, cases, library)
        mark_solved(summary, run_dir, solved_failures(cases, book, library))
        summary['open_cases'] = caselog.count_open(cases)
        _start_agent(summary, run_dir, cases, agent, alert)
    summary['scoreboard'] = score(run_dir, runs_root, summary, library, book, cases)
    br.write_json(os.path.join(run_dir, STORED), summary)
    return summary


def score(run_dir, runs_root, summary, library, book, cases):
    """The scoreboard's four extra numbers (story 58, scoreboard.score) for a check just diagnosed."""
    name = os.path.basename(os.path.normpath(run_dir))
    earlier, solved = [], solved_failures(cases, book, library)
    for d in stored_checks(runs_root):
        other = os.path.basename(os.path.normpath(d))
        s = br.read_json(os.path.join(d, STORED)) if other < name else None
        if s is not None:
            earlier.append((other, mark_solved(s, d, solved)))
    earlier.sort(key=lambda e: e[0])
    return scoreboard.score(name, summary, stored_plays(run_dir), clues.CLUES if library is None else library, earlier,
                            casebook.load(book)[0], None if cases is None else caselog.logs(cases))


def report_section(summary, error=None):
    """The check report's Diagnosis section (story 57): the numbers, then one line per failure."""
    lines = ['## Diagnosis', '']
    if error:
        return lines + [f'Diagnosis could not run: {error}.']
    if not summary or 'counts' not in summary:
        open_ = (summary or {}).get('open_cases')
        lines.append('None: no play failed or regenerated' + ('.' if open_ is None else f'; open Case logs: {open_}.'))
        return lines + ([''] + scoreboard.report_lines(summary['scoreboard']) if (summary or {}).get('scoreboard') else [])
    c = summary['counts']
    open_ = summary.get('open_cases')
    lines.append(f"{br.plural(c['failures'], 'failure')}: {c['new']} new, {c['matched']} matched, {c['proved']} proved, "
                 + (f"{c['solved']} solved before, " if c.get('solved') else '') + f"{c['unexplained']} unexplained; open Case logs: {'not kept' if open_ is None else open_}.")
    lines.append('')
    for p in summary['plays']:
        if p.get('error'):
            lines.append(f"- {p.get('label') or p['evidence']}: its evidence folder could not be read: {p['error']}.")
        for f in p['failures']:
            source = f"{f['release']}: " if f.get('release') else ''
            lines.append(f"- {p.get('label') or p['evidence']}: {source}{f['says']}.")
    if summary.get('fixes'):
        lines += ['', 'Fixing:', ''] + fixing.report_lines(summary['fixes'])
    if summary.get('cases'):
        lines.append('')
        for k in summary['cases']:
            lines.append(f"- Case log `{k['id']}`: {'opened' if k['new'] else 'one more occurrence'} "
                         f"({br.plural(k['occurrences'], 'occurrence')}, {k['status']}).")
    a = summary.get('agent')
    if a:
        lines += ['', f"The diagnosing agent started: {a['started']}." if a['error'] is None else
                  f"The diagnosing agent could not start: {a['error']}."]
    if summary.get('scoreboard'):
        lines += [''] + scoreboard.report_lines(summary['scoreboard'])
    return lines


# --------------------------------------------------------------------------- recording on the Casebook

_value = casebook.written


def _seen_lines(item):
    keys = [k for k in ('check', 'title', 'play', 'date', 'rules') if k in item]
    return [f'  - {keys[0]}: {_value(item[keys[0]])}'] + [f'    {k}: {_value(item[k])}' for k in keys[1:]]


def _ruled_out_line(when, check, label, play, lead):
    said = '; '.join(f"{c['clue']} answered {c['answer']} (wanted {c['wanted']})" for c in lead['clues']
                     if c['answer'] != c['wanted'])
    return (f"- {when}, {check}, {label} ({play}): matched `{lead['sign']}` (rules {lead['sign_rules']}), but its "
            f"confirming test said no: {said}. (Diagnosis, #283)")


def _add_to_entry(path, seen=(), ruled=()):
    with open(path) as f:
        lines = f.read().split('\n')
    end = lines.index('---', 1)
    if seen:
        if lines[end - 1].strip() == 'seen: []':
            lines[end - 1] = 'seen:'
        lines[end:end] = [line for item in seen for line in _seen_lines(item)]
    if ruled:
        at = lines.index('## Ruled out')
        nxt = next(i for i in range(at + 1, len(lines)) if lines[i].startswith('## '))
        body = [line for line in lines[at + 1:nxt] if line.strip()]
        if body == ['Nothing tested and rejected yet.']:
            body = []
        lines[at + 1:nxt] = [''] + body + list(ruled) + ['']
    with open(path, 'w') as f:
        f.write('\n'.join(lines))


def record(run_dir, folder=casebook.FOLDER):
    """Puts a diagnosed check on the Casebook: every proved lead's occurrence in its entry's `seen` (with the rules
    version), every ruled-out lead in its entry's Ruled out, then the index written again. An occurrence or line already
    there is not added twice. Returns {entry id: {'seen': n, 'ruled_out': n}}. The check's own run leaves the Casebook
    alone (the repository stays clean for the next check's preflight): run this, then commit the entries. A fix proved by its
    play in a batch (#667) is written once it is in main as it was played; before that batchgo.NotYet, and nothing is written."""
    entries, problems = casebook.load(folder)
    if problems:
        raise casebook.FormatError('\n'.join(problems))
    summary = br.read_json(os.path.join(run_dir, STORED)) or {}
    marked = summary.get('drill')
    if marked and 'marks' in marked and not marked.get('error'):
        # marked again with the Casebook as it is now (#362): an entry may have learnt since what its fix accepts
        import drill  # drill imports this module
        suspects = marked.get('suspects') or []
        marked = drill.mark(run_dir, suspects, folder)
        if marked.get('batch') and any(m['result'] == 'proved fixed' for m in marked['marks']):
            why = batchgo.went_in(marked['batch']['fixes'], copy=marked['batch'].get('commit'))
            marked = drill.mark(run_dir, suspects, folder, no_proof=why) if why else marked
    texts = {}
    for i, e in entries.items():
        with open(os.path.join(folder, e['file'])) as f:
            texts[i] = f.read()
    add = {}
    for ev_folder in evidence_folders(run_dir):
        d = br.read_json(os.path.join(ev_folder, STORED))
        if not d:
            continue
        meta = evidence.read(ev_folder).meta
        when = (meta.get('t_start') or '')[:10]
        play = os.path.relpath(ev_folder, run_dir)
        check, label = meta.get('check'), meta.get('label')
        for f in d['failures']:
            for lead in f['leads']:
                if lead['id'] not in entries:
                    continue
                slot = add.setdefault(lead['id'], {'seen': [], 'ruled_out': []})
                if lead['result'] == 'proved':
                    item = {'check': check, 'title': label, 'play': play, 'date': when, 'rules': d['rules']}
                    have = [{k: s.get(k) for k in ('check', 'title', 'play')} for s in entries[lead['id']]['seen']]
                    if {k: item[k] for k in ('check', 'title', 'play')} not in have + [
                            {k: s[k] for k in ('check', 'title', 'play')} for s in slot['seen']]:
                        slot['seen'].append(item)
                elif lead['result'] == 'ruled out':
                    line = _ruled_out_line(when, check, label, play, lead)
                    if line not in texts[lead['id']] and line not in slot['ruled_out']:
                        slot['ruled_out'].append(line)
    out = {}
    for i, slot in sorted(add.items()):
        if slot['seen'] or slot['ruled_out']:
            _add_to_entry(os.path.join(folder, entries[i]['file']), slot['seen'], slot['ruled_out'])
            out[i] = {'seen': len(slot['seen']), 'ruled_out': len(slot['ruled_out'])}
    # a Drill-down's marks first (#272): a comeback it reopened is then not reopened again by its fix
    for i, changed in fixing.record_drill(marked, folder).items():
        out.setdefault(i, {'seen': 0, 'ruled_out': 0})['drill'] = changed
    for i, changed in fixing.record(run_dir, summary.get('fixes') or [], folder).items():
        out.setdefault(i, {'seen': 0, 'ruled_out': 0})['fixes'] = changed
    casebook.write_index(folder)
    return out


# --------------------------------------------------------------------------- the command

def _say(play):
    name = os.path.basename(play['path'])
    if play.get('error'):
        return [f"{name}: its evidence folder could not be read: {play['error']}"]
    return [f"{name}: {play.get('label')}: " + (f"{f['release']}: " if f.get('release') else '') + f['says']
            for f in play['failures']]


def diagnose_again(run_dir, entries=None):
    """A check diagnosed again by hand (`diagnose`, `fix`): its plays' answers new, the rest of its summary (fixes, the
    Drill-down's marks, Case logs, scoreboard, ...) kept and written back. The summary."""
    old = br.read_json(os.path.join(run_dir, STORED)) or {}
    summary = dict(old, **diagnose_check(run_dir, entries))
    br.write_json(os.path.join(run_dir, STORED), summary)
    return summary


def fix(run_dir, book=None, tracker=None):
    """`diagnosis.py fix`: the check diagnosed again against the Casebook in `book` (one that has the cause now: a Case
    log written up as an entry) and its fixes made as after the check (fixing.after_check); the rest of the check's
    summary is kept. Returns the fixes."""
    book = casebook.FOLDER if book is None else book
    summary = diagnose_again(run_dir, load_index(book))
    summary['fixes'] = fixing.after_check(run_dir, stored_plays(run_dir), book, tracker)
    br.write_json(os.path.join(run_dir, STORED), summary)
    return summary['fixes']


def main(argv):
    if len(argv) > 1 and argv[1] == 'case':
        return caselog.main(argv[2:])
    if len(argv) > 1 and argv[1] == 'fix':
        import argparse  # noqa: PLC0415
        ap = argparse.ArgumentParser(prog='diagnosis.py fix', description='Diagnose a check again with the Casebook as it '
                                     'is now, and make its proved causes\' fixes (a Codename: Kaiju cause files its ticket).')
        ap.add_argument('folder', help='the check folder')
        ap.add_argument('--casebook', help='the Casebook folder (default the repo\'s)')
        ap.add_argument('--dry-run', action='store_true', help='write the fix tickets\' text, file none')
        a = ap.parse_args(argv[2:])
        fixes = fix(a.folder, a.casebook, None if a.dry_run else fixing.GitHub())
        for line in fixing.report_lines(fixes) or ['No proved cause: nothing to fix.']:
            print(line)
        return 0
    use = __doc__.strip().split('\n\n')[1]
    if '-h' in argv[1:] or '--help' in argv[1:]:
        print(use)
        return 0
    if len(argv) < 2 or argv[1] not in ('diagnose', 'record', 'refingerprint') or \
            len(argv) > 3 or (argv[1] != 'refingerprint' and len(argv) != 3):
        print(use, file=sys.stderr)
        return 2
    if len(argv) == 3 and not os.path.isdir(argv[2]):  # a mistyped flag too
        print(f'No such folder: {argv[2]}\n{use}', file=sys.stderr)
        return 2
    if argv[1] == 'refingerprint':
        root = argv[2] if len(argv) == 3 else os.path.expanduser('~/kaijuflow-notes/brain-runs')
        rules = load_rules()
        changed = refingerprint(root, rules)
        logs = caselog.refingerprint(caselog.CASES, rules)
        print(f"{br.plural(len(changed), 'stored failure')} and {br.plural(len(logs), 'Case log')} fingerprinted again with "
              f"rules version {rules['version']}")
        return 0
    folder = argv[2]
    if argv[1] == 'record':
        try:
            recorded = record(folder)
        except batchgo.NotYet as e:
            print(f'Nothing was written: {e}. This play proves its fix once that is in main with no new commit; run this again then.')
            return 1
        for i, n in recorded.items():
            print(f"{i}: {br.plural(n['seen'], 'occurrence')} added, {br.plural(n['ruled_out'], 'ruled-out line')} added"
                  + ''.join(f"; {what}: {', '.join(n[k])}" for k, what in (('drill', 'Drill-down'), ('fixes', 'fixes'))
                            if n.get(k)))
        print('Casebook index written again: commit the entries and the index.')
        return 0
    if os.path.exists(os.path.join(folder, 'evidence.json')):
        for line in _say(dict(diagnose_stored(folder), path=folder)):
            print(line)
        return 0
    summary = diagnose_again(folder)
    for p, row in zip(evidence_folders(folder), summary['plays']):
        for line in _say(dict(row, path=p)):
            print(line)
    c = summary['counts']
    print(f"{br.plural(c['failures'], 'failure')}: {c['new']} new, {c['matched']} matched, {c['proved']} proved, "
          f"{c['unexplained']} unexplained")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))

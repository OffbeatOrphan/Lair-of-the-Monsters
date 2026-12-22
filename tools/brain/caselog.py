"""Case logs (#287, spec #279): the record of a failure with no proved cause yet, kept until the cause is proved.

A check's failure that Diagnosis could not prove (new, or suspected) opens a Case log, or joins the open one with the
same fingerprint: `<cases root>/<id>/case.json`, with a readable `CASE.md` written from it. Code writes the first
attempt (the play's path to its first wrong step, what changed since the last check that passed, the leads it tried, and
every Clue in the library run once on the failure); then the diagnosing agent works the log through `diagnosis.py case`
(tools/brain/docs/diagnosing-agent.md), every claim it writes checked against the evidence it quotes. A Clue already
run on an occurrence is never run on it again. Formats: tools/brain/docs/formats.md, "Case log".
"""
import contextlib
import copy
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import brainreport as br  # noqa: E402
import checkkinds  # noqa: E402
import clues  # noqa: E402
import evidence  # noqa: E402

FORMAT = 2  # 2 (#471): a conclusion per cause (`conclusions`), each with its occurrences and its entry
READS = (1, 2)  # a format-1 log (one `conclusion`, the log's `entry`) is read as one cause (_upgrade)
CASE = 'case.json'
READABLE = 'CASE.md'
MERGED = 'merged.json'  # in the folder of a log merged into another (#870): {'into', 't', 'says'}
BEFORE_MERGE = 'case-before-merge.json'  # its case.json as it was, once the other log holds all of it
CASES = os.path.expanduser('~/kaijuflow-notes/diagnosis/cases')  # in the notes repo, beside the evidence it quotes
OPEN = 'open'
MIN_QUOTE = 10  # characters that are not spaces: a shorter quote ("503", "ok") would fit almost any file


class Refused(Exception):
    """A write the Case log does not take, with why (a quote the evidence does not hold, a missing refutation, ...)."""


def _now():
    return br.iso(datetime.datetime.now(datetime.timezone.utc))


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-') or 'none'


def case_id(failure):
    """`<kind>-<failing step>-<8 hex of the fingerprint>`: one Case log per fingerprint."""
    step = failure['where'].split(' ')[0]
    return f"{_slug(failure['kind'])}-{_slug(step)}-{hashlib.sha1(failure['fingerprint'].encode()).hexdigest()[:8]}"


class Merged(Refused):
    """The Case log was merged into another (#870): it takes no write any more, the other does."""


def _merged_into(case_dir):
    """Where a Case log's failures went: its pointer {'into', 't', 'says'}, or None for a log never merged."""
    return br.read_json(os.path.join(case_dir, MERGED))


def _merged_text(case_dir, to):
    return f"{os.path.basename(os.path.normpath(case_dir))} was merged into {to['into']} on {to['t'][:10]}" + \
        (' and the merge stopped halfway: run `case merge` on the two again'
         if os.path.exists(os.path.join(case_dir, CASE)) else f" ({to['says']})")


def load(case_dir):
    """The Case log of a folder, for its reader or its writer; a log merged into another is refused with where it went."""
    if to := _merged_into(case_dir):
        raise Merged(_merged_text(case_dir, to))
    return _read(case_dir)


def _read(case_dir):
    with open(os.path.join(case_dir, CASE)) as f:
        log = json.load(f)
    if log.get('format') not in READS:
        raise Refused(f"{case_dir}: Case log format {log.get('format')!r}, this reader knows {', '.join(map(str, READS))}")
    return _upgrade(log)


def _upgrade(log):
    """A format-1 log (before #471) held one `conclusion` and the log's `entry`. Read as one cause over the occurrences
    its recipe passed on; one it said no on or could not tell on is under no cause (#870)."""
    if log['format'] == 1:
        c, entry = log.pop('conclusion', None), log.pop('entry', None)
        log['conclusions'] = []
        if c:
            c.pop('against', None)
            log['conclusions'].append(dict(c, n=1, occurrences=list(c['passed_on']), entry=entry))
        log['format'] = FORMAT
        log['status'] = _status(log)
    return log


@contextlib.contextmanager
def locked(case_dir):
    """One writer of a Case log at a time (two agents, or a check joining it while an agent works it): every load,
    change and save of a log runs inside its lock, so no write is lost."""
    os.makedirs(case_dir, exist_ok=True)
    with open(os.path.join(case_dir, '.lock'), 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _write_whole(path, data):
    """Writes a JSON file whole or not at all: a writer that stops halfway leaves the old one."""
    with open(path + '.tmp', 'w') as f:
        f.write(json.dumps(data, indent=1, ensure_ascii=False) + '\n')
    os.replace(path + '.tmp', path)


def save(case_dir, log):
    os.makedirs(case_dir, exist_ok=True)
    _write_whole(os.path.join(case_dir, CASE), log)
    with open(os.path.join(case_dir, READABLE), 'w') as f:
        f.write(render(log))


def evidence_folder(case_dir, occ):
    """The evidence folder one occurrence names (kept relative to the Case log's folder)."""
    return os.path.normpath(os.path.join(case_dir, occ['evidence']))


# --------------------------------------------------------------------------- the first attempt, by code

def _raw_step_lines(folder):
    with open(os.path.join(folder, 'steps.jsonl')) as f:
        return [line.rstrip('\n') for line in f if line.strip()]


def _raw_line(folder, step):
    return next((line for line in _raw_step_lines(folder) if json.loads(line) == step), None)


def _path_steps(ev, failure):
    import diagnosis  # noqa: PLC0415  (diagnosis imports this module)
    steps = [s for s in ev.steps if s.get('step') not in diagnosis.EVIDENCE_LINES]
    if failure['release']:
        return [s for s in steps if s.get('title') == failure['release']]
    return [s for s in steps if s.get('step') not in diagnosis.EVENTS]


def _path_text(steps):
    out = []
    for s in steps:
        word = f"{s['step']} {'ok' if s.get('ok') else 'not ok'}" + (f" ({s['result']})" if s.get('result') else '')
        if out and out[-1][0] == word:
            out[-1][1] += 1
        else:
            out.append([word, 1])
    return ', '.join(w if n == 1 else f'{w} x{n}' for w, n in out)


def path_observation(ev, failure):
    """The play (or its failed Source) followed along its path: its step lines in order, and the first that was not
    ok, quoted from steps.jsonl."""
    steps = _path_steps(ev, failure)
    who = failure['release'] or 'the play'
    if not steps:
        return {'says': f'{who} has no step line', 'quotes': []}
    bad = next((s for s in steps if not s.get('ok')), None)
    says = f'the path of {who}: {_path_text(steps)}; '
    if bad is None:
        return {'says': says + 'every step line was ok', 'quotes': []}
    line = _raw_line(ev.folder, bad)
    return {'says': says + f"the first step whose output is wrong: {bad['step']} not ok",
            'quotes': [{'occurrence': None, 'file': 'steps.jsonl', 'text': line}] if line else []}


def _runs_root(folder):
    """(the runs root, the run folder) an evidence folder sits in: <runs root>/<run folder>/evidence/<NN-label>/."""
    run_dir = os.path.dirname(os.path.dirname(os.path.normpath(folder)))
    return os.path.dirname(run_dir), run_dir


def last_good_check(folder):
    """The name and meta.json of the last quick or full check under the runs root that passed before this play's check."""
    root, run_dir = _runs_root(folder)
    mine = br.read_json(os.path.join(run_dir, 'meta.json')) or {}
    since = mine.get('started') or (br.read_json(os.path.join(folder, 'evidence.json')) or {}).get('t_start') or ''
    for name in reversed(br.run_folders(root)):
        if name == os.path.basename(run_dir):
            continue
        meta = br.read_json(os.path.join(root, name, 'meta.json')) or {}
        if meta.get('kind') in checkkinds.PASS_COUNTS and meta.get('verdict') == 'pass' and (meta.get('started') or '') < since:
            return name, meta
    return None, None


def _flat(d, at=''):
    out = {}
    for k, v in (d or {}).items():
        if isinstance(v, dict):
            out.update(_flat(v, f'{at}{k}.'))
        else:
            out[f'{at}{k}'] = (k, v)
    return out


def _shown(v):
    return v if isinstance(v, str) else json.dumps(v)


def _pair(key, value):
    return f'{json.dumps(key)}: {json.dumps(value)}'


def changed_observation(ev):
    """What changed since the last quick check that passed (story 42): the image's commit, AltMount's version and the
    settings, each quoted from this play's evidence and from that check's folder."""
    name, good = last_good_check(ev.folder)
    if name is None:
        return {'says': 'no check passed before this one: nothing to compare with', 'quotes': []}
    said, quotes = [], []

    def mine(file, key, value):
        quotes.append({'occurrence': None, 'file': file, 'text': _pair(key, value)})

    def theirs(file, key, value):
        quotes.append({'occurrence': None, 'check': name, 'file': file, 'text': _pair(key, value)})
    meta = ev.meta
    if meta.get('commit') and good.get('commit'):
        if meta['commit'] != good['commit']:
            said.append(f"the commit changed ({good['commit']} to {meta['commit']})")
            mine('evidence.json', 'commit', meta['commit'])
            theirs('meta.json', 'commit', good['commit'])
        else:
            said.append('the same commit')
    else:
        said.append("the commit is not recorded in both")
    am, good_am = (meta.get('altmount') or {}).get('image'), (good.get('altmount') or {}).get('image')
    if am is None:
        said.append("AltMount's version is not recorded in this play's evidence")
    elif good_am is None:
        said.append(f'AltMount {am}; its version is not recorded in {name}')
    elif am != good_am:
        said.append(f'AltMount changed ({good_am} to {am})')
        mine('evidence.json', 'image', am)
        theirs('meta.json', 'image', good_am)
    else:
        said.append(f'the same AltMount ({am})')
    now = _flat(br.read_json(os.path.join(ev.folder, 'settings.json')))
    then = _flat(br.read_json(os.path.join(_runs_root(ev.folder)[0], name, 'settings.json')))
    if not now or not then:
        said.append('the settings are not recorded in both')
    else:
        diff = sorted(k for k in set(now) | set(then) if (now.get(k) or (None, None))[1] != (then.get(k) or (None, None))[1])
        if not diff:
            said.append('the same settings')
        else:
            words = []
            for k in diff[:10]:
                old, new = then.get(k), now.get(k)
                words.append(f"{k} {_shown(old[1]) if old else '(none)'} to {_shown(new[1]) if new else '(none)'}")
                if new and not isinstance(new[1], (dict, list)):
                    mine('settings.json', *new)
                if old and not isinstance(old[1], (dict, list)):
                    theirs('settings.json', *old)
            said.append(f"{len(diff)} setting{'' if len(diff) == 1 else 's'} changed: " + ', '.join(words) +
                        (', ...' if len(diff) > 10 else ''))
    return {'says': f'since the last check that passed ({name}): ' + '; '.join(said), 'quotes': quotes}


def _ran(log, occurrence):
    return {r['clue'] for r in log['clue_runs'] if r['occurrence'] == occurrence}


def run_clues(log, case_dir, occurrence, names, library=None, by='code', ran_by_diagnosis=()):
    """Runs the named Clues on one occurrence, each only if it has not run on it before; ({ran}, {skipped})."""
    library = clues.CLUES if library is None else library
    occ = next(o for o in log['occurrences'] if o['n'] == occurrence)
    have = _ran(log, occurrence)
    ran, skipped = [], []
    t = _now()
    for r in ran_by_diagnosis:  # the recipes Diagnosis already ran on this failure count as run
        if r['clue'] not in have:
            log['clue_runs'].append({'clue': r['clue'], 'occurrence': occurrence, 'answer': r['answer'], 'facts': r['facts'],
                                     't': t, 'by': 'diagnosis'})
            have.add(r['clue'])
            ran.append(r['clue'])
    unknown = [n for n in names if n not in library and n not in have]
    if unknown:
        raise Refused(f"no Clue named {', '.join(unknown)} in the library")
    ev = failure = None
    for name in names:
        if name in have:
            skipped.append(name)
            continue
        if ev is None:
            ev = evidence.read(evidence_folder(case_dir, occ))
            failure = _failure_of(ev, occ)
        r = clues.run(name, ev, failure, library)
        log['clue_runs'].append({'clue': name, 'occurrence': occurrence, 'answer': r['answer'], 'facts': r['facts'], 't': t,
                                 'by': by})
        have.add(name)
        ran.append(name)
    return ran, skipped


def _failure_of(ev, occ):
    import diagnosis  # noqa: PLC0415
    rules = diagnosis.load_rules()
    for f in diagnosis.failures(ev):
        if f['release'] == occ['release']:
            return dict(f, fingerprint=diagnosis.fingerprint(f, ev, rules))
    raise Refused(f"the evidence folder of occurrence {occ['n']} has no failure for {occ['release'] or 'the play'}")


def _new_log(failure, cid, when, rules):
    return {'format': FORMAT, 'id': cid, 'fingerprint': failure['fingerprint'], 'rules': rules, 'earlier': [],
            'kind': failure['kind'],
            'where': failure['where'], 'reason': failure['reason'], 'status': OPEN, 'opened': when,
            'occurrences': [], 'observations': [], 'hypotheses': [], 'clue_runs': [], 'attempts': [], 'research': [],
            'tickets': [], 'asks': [], 'conclusions': []}


def _note(log, kind, item, by, t=None):
    rows = log[kind]
    item = dict(item, n=len(rows) + 1, by=by, t=t or _now())
    rows.append(item)
    return item


def _how(ev, log):
    """`repeat` for the evidence folder of a play repeated at will (a Drill-down's, #272) that joins a log already
    seen; else `check` (a Drill-down that opens a log is its first sighting: it repeated nothing yet)."""
    import drill  # noqa: PLC0415  (drill imports diagnosis, which imports this module)
    return 'repeat' if ev.meta.get('kind') == drill.KIND and log['occurrences'] else 'check'


def _join(log, case_dir, folder, ev, failure, rules, library=None, diagnosed=None, how=None):
    """Adds one occurrence (the evidence folder's failure) to the log and writes the code's attempt for it: its path,
    what changed since the last good check and the leads Diagnosis tried (`diagnosed`), the library run once. With a
    conclusion, its recipe runs on the new occurrence and the status follows. `how` defaults to what the evidence
    folder's check was (_how). The line it says."""
    meta = ev.meta
    n = len(log['occurrences']) + 1
    how = how or _how(ev, log)
    log['occurrences'].append({'n': n, 'evidence': os.path.relpath(folder, case_dir), 'check': meta.get('check'),
                               'label': meta.get('label'), 'release': failure['release'],
                               'date': (meta.get('t_start') or '')[:10], 'rules': rules, 'how': how})
    t = _now()
    for obs in (path_observation(ev, failure),) + ((changed_observation(ev),) if diagnosed is not None else ()):
        for q in obs['quotes']:
            q['occurrence'] = n
        _note(log, 'observations', {'occurrence': n, **obs}, 'code', t)
    for lead in (diagnosed or {}).get('leads') or []:
        _note(log, 'observations', {'occurrence': n, 'says': _lead_text(lead),
                                    'quotes': [{'occurrence': n, 'clue': c['clue'], 'text': c['facts'][0]}
                                               for c in lead.get('clues') or [] if c.get('facts')]}, 'code', t)
    names = sorted(clues.CLUES if library is None else library)
    done = [c for lead in (diagnosed or {}).get('leads') or [] for c in lead.get('clues') or []]
    ran, skipped = run_clues(log, case_dir, n, names, library, 'code', done)
    _note(log, 'attempts', {'occurrence': n, 'ran': ran, 'skipped': skipped, 'next': None}, 'code', t)
    line = f'occurrence {n} added ({how})'
    if log['conclusions']:
        c, why = _cause_of(log, case_dir, n, library)
        if c is None:  # no concluded cause is it, or the recipes cannot tell which: the case is open again
            line += f'; {why}: open again'
        else:
            c['occurrences'].append(n)
            c['passed_on'] = _recipe_passes(log, case_dir, c['recipe'], library, c['occurrences'])[0]
            c['result'] = _result(log, c['passed_on'])
            name = _cause_name(log, c)
            line += (f'; under {name},' if name else ';') + f" now {c['result']}"
        log['status'] = _status(log)
    return line


def _pass_text(causes):
    """`the recipes of causes 1 and 2 both pass on`."""
    return f"the recipes of causes {_and([str(c['n']) for c in causes])} {'both' if len(causes) == 2 else 'all'} pass on"


def _cause_of(log, case_dir, n, library=None):
    """The concluded cause a new occurrence is under: the one whose recipe passes on it. (cause, None), or (None, why it
    is under none: what the recipes said). A recipe that can't tell puts it under nothing, the log's only cause too
    (#870: its Clue may never ask about such a failure). When more than one recipe passes it is under none: the recipes
    no longer tell the causes apart."""
    passing, cant_tell, why = [], [], []
    for c in log['conclusions']:
        passed, against, untold = _recipe_passes(log, case_dir, c['recipe'], library, [n])
        if passed:
            passing.append(c)
        elif against:
            why.append(against[0][1])
        else:
            cant_tell.append(untold[0][1])
            why.append(f"cause {c['n']}'s recipe could not tell")
    if len(passing) == 1:
        return passing[0], None
    if passing:
        return None, f'{_pass_text(passing)} it'
    if len(log['conclusions']) == 1:
        return None, f'the recipe could not tell on it ({cant_tell[0]})' if cant_tell else f'the recipe says no on it ({why[0]})'
    return None, f"no cause's recipe passes on it ({'; '.join(why)})"


def _occurrence_of(log, case_dir, folder, release=None, any_release=True):
    return next((o for o in log['occurrences'] if evidence_folder(case_dir, o) == os.path.normpath(folder)
                 and (any_release or o['release'] == release)), None)


def open_or_join(cases, folder, ev, failure, diagnosed, library=None):
    """Opens the Case log of one unproved failure, or adds this occurrence to the one with its fingerprint (as a
    `repeat` when a Drill-down played it again), and writes the code's attempt for it. Returns (id, whether the log is
    new, whether the occurrence is new)."""
    cid = next((i for i, log in logs(cases).items() if br.current_fingerprint(log['fingerprint']) == failure['fingerprint']), None) \
        or case_id(failure)  # a log fingerprinted again under new rules keeps its first id
    while True:
        case_dir = os.path.join(cases, cid)
        with locked(case_dir):
            to = _merged_into(case_dir)
            if to is None:
                new = not os.path.exists(os.path.join(case_dir, CASE))
                log = _new_log(failure, cid, _now(), diagnosed.get('rules')) if new else load(case_dir)
                if _occurrence_of(log, case_dir, folder, failure['release'], any_release=False):
                    return cid, False, False
                _join(log, case_dir, folder, ev, failure, diagnosed.get('rules'), library, diagnosed)
                save(case_dir, log)
                return cid, new, True
        cid = to['into']  # a log merged into another is never opened or joined again (#870)


def _lead_text(lead):
    if lead['result'] == 'no confirming test':
        return f"looked like {lead['id']} (`{lead['sign']}`), which has no confirming test: {lead.get('why')}"
    said = ', '.join(f"{c['clue']} answered {c['answer']} (wanted {c['wanted']})" for c in lead.get('clues') or [])
    return f"looked like {lead['id']} (`{lead['sign']}`); its confirming test: {lead['result']}: {said}"


def _ids(cases):
    try:
        names = sorted(os.listdir(cases))
    except OSError:
        return []
    return [n for n in names if os.path.exists(os.path.join(cases, n, CASE))]


def logs(cases):
    """Every Case log under the cases root, by id; one merged into another is no log of its own, from the moment the
    other holds its failures."""
    out = {}
    for n in _ids(cases):
        with contextlib.suppress(FileNotFoundError):  # a merge put it away since the folder was listed
            out[n] = _read(os.path.join(cases, n))
    merged = {i for log in out.values() for i in merged_ids(log)}
    return {n: log for n, log in out.items() if n not in merged}


def merged_ids(log):
    """The ids of the Case logs merged into this one."""
    return [h['log'] for h in log.get('history') or [] if h['what'] == 'merged']


def _rules_of(log):
    return log.get('rules') or (log['occurrences'][0]['rules'] if log['occurrences'] else None)


def _refingerprint_log(case_dir, log, rules):
    """Fingerprints one Case log again with `rules`, from the first of its occurrences whose evidence folder can be read
    (one may be archived, or in an older evidence format); the old fingerprint goes into `earlier`. Whether it could."""
    import diagnosis  # noqa: PLC0415
    for occ in log['occurrences']:
        try:
            ev = evidence.read(evidence_folder(case_dir, occ))
        except (OSError, ValueError, evidence.FormatUnknown):
            continue
        f = next((f for f in diagnosis.failures(ev) if f['release'] == occ['release']), None)
        if f is None:
            continue
        log.setdefault('earlier', []).append({'rules': _rules_of(log), 'fingerprint': log['fingerprint']})
        log['fingerprint'], log['rules'] = diagnosis.fingerprint(f, ev, rules), rules['version']
        return True
    return False


def refingerprint(cases, rules):
    """Fingerprints again every Case log made with another masking version (story 25), so the same failure under the
    new rules joins it (_refingerprint_log). Returns the ids it changed; a log none of whose evidence folders can be
    read keeps its fingerprint."""
    changed = []
    for cid in logs(cases):
        d = os.path.join(cases, cid)
        with locked(d), contextlib.suppress(Merged):  # its merge into another stopped halfway: that one is the log
            log = load(d)
            if _rules_of(log) == rules['version'] or not _refingerprint_log(d, log, rules):
                continue
            save(d, log)
            changed.append(cid)
    return changed


def _under(log):
    """{occurrence: the cause it is under}."""
    return {n: c['n'] for c in log['conclusions'] for n in c['occurrences']}


def under_no_cause(log):
    """The occurrences under no concluded cause yet."""
    under = _under(log)
    return [o['n'] for o in log['occurrences'] if o['n'] not in under]


def paused_on_ticket(log):
    """Whether the latest diagnosing agent attempt paused this Case log behind an open ticket (next.do == 'ticket')."""
    agent_attempts = [a for a in log.get('attempts') or [] if a.get('by') == 'agent']
    if not agent_attempts:
        return False
    last = sorted(agent_attempts, key=lambda a: a.get('t') or '')[-1]
    return (last.get('next') or {}).get('do') == 'ticket'


def _status(log):
    """open while an occurrence is under no cause; else proved when every cause is, probable otherwise."""
    if not log['conclusions'] or under_no_cause(log):
        return OPEN
    return 'proved' if all(c['result'] == 'proved' for c in log['conclusions']) else 'probable'


def written_up(log):
    """Every occurrence under a cause, and every cause written up as a Casebook entry."""
    return _status(log) != OPEN and all(c.get('entry') for c in log['conclusions'])


def solved(cases, entries):
    """{(evidence folder, release): entry id} of the failures the Case logs solved (#612): under a cause whose own recipe
    passed on that very failure (`passed_on`), written up as one of `entries` (ids). Before #870 a log's only cause also
    held those its recipe could not tell on; in a log not judged again yet (judge) those are not solved."""
    out = {}
    for cid, log in logs(cases).items():
        for c in log['conclusions']:
            for o in log['occurrences']:
                if c.get('entry') in entries and o['n'] in (c.get('passed_on') or []):
                    out[os.path.abspath(evidence_folder(os.path.join(cases, cid), o)), o['release']] = c['entry']
    return out


def count_open(cases):
    return sum(1 for log in logs(cases).values() if not written_up(log))


# --------------------------------------------------------------------------- the agent's commands

def case_dir_of(cases, cid):
    d = os.path.join(cases, cid)
    if to := _merged_into(d):
        raise Merged(_merged_text(d, to))
    if not os.path.exists(os.path.join(d, CASE)):
        raise Refused(f'no Case log {cid} under {cases}')
    return d


def run_command(cases, cid, names, occurrence=None, library=None):
    """`case run`: the named Clues on every occurrence (or one), each only where it has not run; the lines it says."""
    d = case_dir_of(cases, cid)
    with locked(d):
        return _run_command(d, cid, names, occurrence, library)


def _run_command(d, cid, names, occurrence, library):
    log = load(d)
    occs = [o for o in log['occurrences'] if occurrence is None or o['n'] == occurrence]
    if not occs:
        raise Refused(f'{cid} has no occurrence {occurrence}')
    said, t = [], _now()
    for o in occs:
        ran, skipped = run_clues(log, d, o['n'], names, library, 'agent')
        _note(log, 'attempts', {'occurrence': o['n'], 'ran': ran, 'skipped': skipped, 'next': None}, 'agent', t)
        answers, facts = _answers(log, o['n']), {r['clue']: r['facts'] for r in log['clue_runs'] if r['occurrence'] == o['n']}
        for name in sorted(set(names)):
            answer = ' and '.join(answers[name])
            if name in ran:
                said.append(f"occurrence {o['n']}: {name}: {answer}" + (f": {facts[name][0]}" if facts[name] else ''))
            else:
                said.append(f"occurrence {o['n']}: {name}: already run ({answer}), not run again")
    save(d, log)
    return said


def _fold(text):
    return re.sub(r'\s+', ' ', text or '').strip()


def check_quotes(log, case_dir, quotes, what):
    """Refused unless every quote is in the evidence it names: {'occurrence', 'file' (a file in that occurrence's
    evidence folder), 'text'}, or {'occurrence', 'clue', 'text'} (what that Clue said when it ran on it). Each text is
    looked up whole, spaces folded; none may be shorter than MIN_QUOTE (a fact a Clue cut short may keep its "…"). A quote with a `check` (a run folder's name)
    reads that check's folder in the same runs root instead (its meta.json, settings.json, ...)."""
    if not quotes:
        raise Refused(f'{what} quotes the evidence it rests on: no quote given')
    occs = {o['n']: o for o in log['occurrences']}
    for i, q in enumerate(quotes, 1):
        text = q.get('text') if isinstance(q, dict) else None
        if isinstance(text, str) and q.get('clue'):
            text = text.rstrip('…')
        if not isinstance(text, str) or len(re.sub(r'\s', '', text)) < MIN_QUOTE:
            raise Refused(f'quote {i} is too short to check (at least {MIN_QUOTE} characters that are not spaces)')
        n = q.get('occurrence')
        if n not in occs:
            raise Refused(f'quote {i} names occurrence {n}; this Case log has {len(occs)}')
        if q.get('clue'):
            facts = [f.rstrip('…') for r in log['clue_runs'] if r['clue'] == q['clue'] and r['occurrence'] == n
                     for f in r['facts']]
            if not any(_fold(text) in _fold(f) for f in facts):
                raise Refused(f"quote {i} is not in what Clue {q['clue']} said on occurrence {n}: \"{text}\"")
            continue
        rel = q.get('file') or ''
        folder = evidence_folder(case_dir, occs[n])
        where = f"occurrence {n}'s {rel}"
        if q.get('check'):  # another check's folder in the same runs root (what changed since the last good one)
            root = _runs_root(folder)[0]
            folder = os.path.normpath(os.path.join(root, q['check']))
            where = f"{q['check']}'s {rel}"
            if os.path.dirname(folder) != os.path.normpath(root) or not os.path.isdir(folder):
                raise Refused(f"quote {i} names {q['check']}, not a check in the runs root")
        path = os.path.normpath(os.path.join(folder, rel))
        if not rel or os.path.isabs(rel) or not path.startswith(folder + os.sep) or not os.path.isfile(path):
            raise Refused(f'quote {i} names {rel or "no file"}, not a file in the '
                          + ('check folder' if q.get('check') else 'evidence folder'))
        with open(path, errors='replace') as f:
            if _fold(text) not in _fold(f.read()):
                raise Refused(f'quote {i} is not in {where}: "{text}"')


def _text(write, field, what):
    v = write.get(field)
    if not isinstance(v, str) or not v.strip():
        raise Refused(f'{what} ({field})')
    return v.strip()


def _hypothesis(log, n):
    h = next((h for h in log['hypotheses'] if h['n'] == n), None)
    if h is None:
        raise Refused(f'this Case log has no hypothesis {n}')
    return h


WRITES = ('observation', 'hypothesis', 'result', 'research', 'ticket', 'ask', 'pause', 'conclude')
ASKS = ('live go', 'login')  # what only the owner can give (spec #279, story 47)
NEXT = ('research', 'clue', 'ticket', 'owner', 'capture')  # what a stuck case does next: never nothing (story 44)
TICKET = re.compile(r'^(#\d+|https://github\.com/\S+/(issues|pull)/\d+)$')


def add(cases, cid, write):
    """`case add`: one write of the agent's into the Case log, refused (and nothing written) unless it holds. Returns
    the line it says."""
    d = case_dir_of(cases, cid)
    with locked(d):
        return _add(d, cid, write)


def _add(d, cid, write):
    log = load(d)
    kind = write.get('write') if isinstance(write, dict) else None
    if kind not in WRITES:
        raise Refused(f"no write named {kind} ({', '.join(WRITES)})")
    quotes = write.get('quotes') or []
    if kind == 'observation':
        says = _text(write, 'says', 'an observation says what was seen')
        check_quotes(log, d, quotes, 'an observation')
        item = _note(log, 'observations', {'occurrence': None, 'says': says, 'quotes': quotes}, 'agent')
        line = f"observation {item['n']} written"
    elif kind == 'hypothesis':
        says = _text(write, 'says', 'a hypothesis says what the cause may be')
        refuted_if = _text(write, 'refuted_if', 'a hypothesis says what result would refute it')
        check_quotes(log, d, quotes, 'a hypothesis')
        item = _note(log, 'hypotheses', {'says': says, 'refuted_if': refuted_if, 'quotes': quotes, 'status': OPEN,
                                         'result': None}, 'agent')
        line = f"hypothesis {item['n']} written"
    elif kind == 'research':
        item = _note(log, 'research', {'question': _text(write, 'question', 'research names its question'),
                                       'source': _text(write, 'source', 'research names where it looked (a link or a file)'),
                                       'found': _text(write, 'found', 'research says what it found'),
                                       'used': bool(write.get('used'))}, 'agent')
        line = f"research {item['n']} written"
    elif kind == 'ticket':
        ref = _text(write, 'ref', 'a ticket is named by its number (#123) or its link')
        if not TICKET.match(ref):
            raise Refused('a ticket is named by its number (#123) or its link')
        item = _note(log, 'tickets', {'ref': ref, 'fact': _text(write, 'fact', 'a ticket says what Codename: Kaiju should record')},
                     'agent')
        line = f"ticket {item['n']} written"
    elif kind == 'ask':
        if write.get('kind') not in ASKS:
            raise Refused('a Case log comes to the owner only for what only they can give: a live go or a login (kind)')
        item = _note(log, 'asks', {'kind': write['kind'], 'what': _text(write, 'what', 'an ask says what is needed')}, 'agent')
        line = f"ask {item['n']} written: tell the owner in one line"
    elif kind == 'pause':
        if len(log['hypotheses']) < 2:
            raise Refused(f"keep several hypotheses at once: this Case log has {len(log['hypotheses'])}")
        nxt = write.get('next')
        if not isinstance(nxt, dict) or nxt.get('do') not in NEXT or not str(nxt.get('what') or '').strip():
            raise Refused(f"a stuck case keeps going: say what comes next (next.do: {', '.join(NEXT)})")
        if nxt['do'] == 'owner' and not log['asks']:
            raise Refused('the next step is the owner only after an ask (a live go or a login)')
        item = _note(log, 'attempts', {'occurrence': None, 'ran': [], 'skipped': [],
                                       'next': {'do': nxt['do'], 'what': nxt['what'].strip()}}, 'agent')
        line = f"attempt {item['n']} paused; next: {nxt['do']}"
    elif kind == 'conclude':
        line = conclude(log, d, write)
    else:
        h = _hypothesis(log, write.get('hypothesis'))
        now = write.get('now')
        if now not in ('refuted', 'holds'):
            raise Refused('a result says whether the hypothesis is now refuted or holds (now)')
        says = _text(write, 'says', 'a result says what the test showed')
        check_quotes(log, d, quotes, 'a result')
        h['status'], h['result'] = now, {'says': says, 'quotes': quotes, 't': _now()}
        line = f"hypothesis {h['n']} now {now}"
    save(d, log)
    return f'{cid}: {line}'


WHOSE = ('KaijuFlow', 'AltMount', 'indexer', 'Usenet', 'test-only')  # the Casebook's, less `unknown`: a cause is named


def _answers(log, n):
    """{Clue: its answers on one occurrence}: one, or two when two logs merged had asked it and got different ones."""
    out = {}
    for r in log['clue_runs']:
        if r['occurrence'] == n and r['answer'] not in out.setdefault(r['clue'], []):
            out[r['clue']].append(r['answer'])
    return out


def _recipe_says(log, recipe, n):
    """What a recipe says on one occurrence, from the Clue runs recorded on it: (yes, None) when it passes; (no, the Clue
    that gave the opposite yes or no); (can't tell, the Clue that could not tell). A Clue with two answers on it, one from
    each of two logs merged, is a can't tell: neither is picked."""
    said = {clue: answers[0] if len(answers) == 1 else ' and '.join(answers) for clue, answers in _answers(log, n).items()}
    wrong = [r for r in recipe if said.get(r['clue']) != r['answer']]
    if not wrong:
        return clues.YES, None
    r = next((r for r in wrong if said.get(r['clue']) in (clues.YES, clues.NO)), None)
    if r is not None:
        return clues.NO, f"{r['clue']} answered {said[r['clue']]} (wanted {r['answer']})"
    r = wrong[0]
    return clues.CANT, f"{r['clue']} answered {said.get(r['clue'])}, wanted {r['answer']}"


def _recipe_says_now(log, case_dir, recipe, n, library=None):
    """_recipe_says on one occurrence, judged again: from the answers recorded on it, a Clue of the recipe that never ran
    on it run now. Evidence that is archived or cannot be read is a can't tell, never a pass and never an error."""
    have = _ran(log, n)
    missing = [r['clue'] for r in recipe if r['clue'] not in have]
    answer, why = _recipe_says(log, [r for r in recipe if r['clue'] in have], n)
    if not missing or answer != clues.YES:
        return answer, why
    try:
        run_clues(log, case_dir, n, missing, library, 'code')
    except Exception as e:  # noqa: BLE001  (whatever is wrong with one evidence folder, the other failures are judged)
        return clues.CANT, f'{missing[0]} never ran on it and cannot now: {type(e).__name__}: {e}'
    return _recipe_says(log, recipe, n)


def _recipe_passes(log, case_dir, recipe, library=None, occurrences=None):
    """Runs the recipe's Clues on every occurrence, or those named (each only where it has not run): (the occurrences
    it passed on, those where a Clue gave the opposite yes or no, those it can't tell on), the last two each with what
    the Clue said."""
    passed, against, untold = [], [], []
    for o in log['occurrences']:
        if occurrences is not None and o['n'] not in occurrences:
            continue
        run_clues(log, case_dir, o['n'], [r['clue'] for r in recipe], library, 'agent')
        answer, why = _recipe_says(log, recipe, o['n'])
        if answer == clues.YES:
            passed.append(o['n'])
        else:
            (against if answer == clues.NO else untold).append((o['n'], why))
    return passed, against, untold


def _result(log, passed):
    """proved when the recipe passed on a check's occurrence and on one repeated at will (a Drill-down or a replay);
    probable otherwise (spec #279, story 45)."""
    how = {o['n']: o['how'] for o in log['occurrences']}
    return 'proved' if any(how[n] == 'repeat' for n in passed) and any(how[n] == 'check' for n in passed) else 'probable'


def _and(items):
    """`1`, `1 and 2`, `1, 2 and 3`."""
    return ' and '.join(filter(None, [', '.join(items[:-1]), items[-1]]))


def _occurrences_text(ns):
    """`occurrence 2`, `occurrences 2, 3`."""
    return f"occurrence{'s' if len(ns) > 1 else ''} {', '.join(map(str, ns))}"


def _under_no_cause_text(ns):
    """`occurrence 2 is under no cause`, `occurrences 2, 3 are under no cause`."""
    return f"{_occurrences_text(ns)} {'are' if len(ns) > 1 else 'is'} under no cause"


def _cause_name(log, c):
    """`cause n`, how a cause is named wherever the log speaks of it; empty when it is the log's only cause and every
    occurrence is under it, the shape of a log before #471, which speaks as it did then."""
    return '' if len(log['conclusions']) == 1 and not under_no_cause(log) else f"cause {c['n']}"


def _covers(log, write):
    """The occurrences a conclusion is for (#471): those it names (`occurrences`), none under another cause; else every
    occurrence under no cause yet, of which it covers those its recipe passes on. (them, whether they were named)."""
    under, have = _under(log), [o['n'] for o in log['occurrences']]
    ns = write.get('occurrences')
    if ns is None:
        ns = [n for n in have if n not in under]
        if not ns:
            raise Refused('every occurrence is under a cause already')
        return ns, False
    if not isinstance(ns, list) or not ns or any(not isinstance(n, int) or isinstance(n, bool) for n in ns):
        raise Refused('occurrences lists the numbers of the occurrences this cause covers')
    for n in ns:
        if n not in have:
            raise Refused(f'this Case log has no occurrence {n}')
        if n in under:
            raise Refused(f'occurrence {n} is under cause {under[n]} already')
    return sorted(set(ns)), True


def conclude(log, case_dir, write, library=None):
    """The agent's conclusion of one cause: the hypothesis that holds, every other one settled, the cause and the recipe
    of Clues that proves it, for the occurrences it covers: those it names (#471, a fingerprint more than one cause
    shares), or else every one under no cause yet that the recipe passes on, the ones it can't tell on left under none
    (#870). The recipe must pass on every one named; with none named it says no on none; and it passes on no occurrence
    of another cause. The log is open while an occurrence is under no cause; then proved when every cause is, else probable."""
    h = _hypothesis(log, write.get('hypothesis'))
    if h['status'] != 'holds':
        raise Refused(f"hypothesis {h['n']} does not hold yet ({h['status']})")
    done = next((c for c in log['conclusions'] if c['hypothesis'] == h['n']), None)
    if done:
        raise Refused(f"hypothesis {h['n']} is concluded already (cause {done['n']})")
    if len(log['hypotheses']) < 2:
        raise Refused(f"keep several hypotheses at once: this Case log has {len(log['hypotheses'])}")
    still = [str(o['n']) for o in log['hypotheses'] if o['status'] == OPEN]
    if still:
        raise Refused(f"refute or hold every other hypothesis first: {', '.join(still)} still open")
    fields = {k: _text(write, k, w) for k, w in (('title', 'a conclusion names the cause in one sentence'),
                                                 ('saw', 'a conclusion says what the viewer saw'),
                                                 ('cause', 'a conclusion says what the cause is'))}
    if write.get('whose') not in WHOSE:
        raise Refused(f"whose must be one of: {', '.join(WHOSE)}")
    import casebook  # noqa: PLC0415  (the Casebook's own list of steps)
    if write.get('step') not in casebook.STEPS:
        raise Refused(f"step must be one of: {', '.join(casebook.STEPS)}")
    recipe = write.get('recipe')
    if not isinstance(recipe, list) or not recipe or any(
            not isinstance(r, dict) or r.get('answer') not in (clues.YES, clues.NO) or not r.get('clue') for r in recipe):
        raise Refused('a conclusion gives its recipe: Clues, each with the answer (yes or no) that proves the cause')
    recipe = [{'clue': r['clue'], 'answer': r['answer']} for r in recipe]
    covers, named = _covers(log, write)
    check_quotes(log, case_dir, write.get('quotes') or [], 'a conclusion')
    passed, against, untold = _recipe_passes(log, case_dir, recipe, library, covers)
    if against:
        raise Refused(f'the recipe says no on occurrence {against[0][0]}: {against[0][1]}' +
                      ('' if named or len(log['occurrences']) == 1 else
                       '; a cause that covers only some occurrences names them (occurrences)'))
    if not passed:
        raise Refused("the recipe passed on no occurrence (a Clue could not tell): it proves nothing yet")
    if named and untold:
        raise Refused(f"the recipe can't tell on occurrence {untold[0][0]}: {untold[0][1]}; a cause covers only the "
                      'occurrences its recipe passes on')
    covers, under = passed, _under(log)
    elsewhere = _recipe_passes(log, case_dir, recipe, library,
                               [o['n'] for o in log['occurrences'] if o['n'] not in covers])[0]
    if elsewhere:  # a new occurrence goes under the cause whose recipe passes on it: each recipe tells its own cause
        k = elsewhere[0]
        raise Refused(f'the recipe passes on occurrence {k} too, which cause {under[k]} covers: a recipe tells its cause '
                      'from the others' if k in under else
                      f'the recipe passes on occurrence {k} too: name it among the occurrences this cause covers')
    result = _result(log, passed)
    c = dict(fields, n=len(log['conclusions']) + 1, hypothesis=h['n'], whose=write['whose'], step=write['step'],
             recipe=recipe, quotes=write['quotes'], occurrences=covers, passed_on=passed, result=result, entry=None,
             t=_now(), by='agent')
    log['conclusions'].append(c)
    log['status'] = _status(log)
    said = f"{result} (the recipe passed on {_occurrences_text(passed)}" + ('' if result == 'proved' else '; not repeated at will') + ')'
    name, left = _cause_name(log, c), under_no_cause(log)
    if not name:
        return f'concluded: {said}'
    return f'concluded {name}: {said}; ' + \
        (f'{_under_no_cause_text(left)} yet: still open' if left else 'every occurrence is under a cause')


def repeat(cases, cid, folder, library=None):
    """`case repeat`: the evidence folder of a Drill-down or a replay that repeated the failure at will, added as an
    occurrence; with a conclusion, its recipe runs on it and the status follows."""
    d = case_dir_of(cases, cid)
    with locked(d):
        return _repeat(d, cid, folder, library)


def _repeat(d, cid, folder, library):
    import diagnosis  # noqa: PLC0415
    log = load(d)
    folder = os.path.normpath(os.path.abspath(folder))
    had = _occurrence_of(log, d, folder)
    if had:
        raise Refused(f"that evidence folder is occurrence {had['n']} already ({had['how']})")
    ev = evidence.read(folder)
    rules = diagnosis.load_rules()
    if _rules_of(log) != rules['version']:  # new masking rules since the log was made: its fingerprint first (story 25)
        _refingerprint_log(d, log, rules)
    found = [dict(f, fingerprint=diagnosis.fingerprint(f, ev, rules)) for f in diagnosis.failures(ev)]
    mine = next((f for f in found if f['fingerprint'] == log['fingerprint']), None)
    if mine is None:
        raise Refused("no failure in that evidence folder has this Case log's fingerprint: "
                      + '; '.join(f['fingerprint'] for f in found))
    line = _join(log, d, folder, ev, mine, rules['version'], library, how='repeat')
    save(d, log)
    return f'{cid}: {line}'


# --------------------------------------------------------------------------- judging again, and merging (#870)

def _ranges(ns):
    """`occurrence 2`, `occurrences 1, 2`, `occurrences 1, 3 to 47`."""
    runs = []
    for n in sorted(ns):
        if runs and runs[-1][1] == n - 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return f"occurrence{'s' if len(ns) > 1 else ''} " + ', '.join(
        str(a) if a == b else f'{a}, {b}' if b == a + 1 else f'{a} to {b}' for a, b in runs)


def _by_reason(out):
    """[(n, why)] as [(why, its occurrences)], in the order the reasons came."""
    reasons = {}
    for n, why in out:
        reasons.setdefault(why, []).append(n)
    return list(reasons.items())


def _take_out(log, case_dir, library=None):
    """Takes every occurrence under a cause whose recipe does not pass on it out of that cause, and sets the status
    again. Returns (what it took, what a cause would keep none of): each [(cause, [(occurrence, why)])]. With any of the
    second the log is not to be saved: a cause with no occurrence is the lead's to settle, never deleted or guessed."""
    took, none_left = [], []
    for c in log['conclusions']:
        said = [(n, *_recipe_says_now(log, case_dir, c['recipe'], n, library)) for n in c['occurrences']]
        out = [(n, why) for n, answer, why in said if answer != clues.YES]
        keep = [n for n, answer, _ in said if answer == clues.YES]
        if not keep:
            none_left.append((c, out))
            continue
        if out:
            took.append((c, out))
        c['occurrences'], c['passed_on'], c['result'] = keep, sorted(keep), _result(log, keep)
    log['status'] = _status(log)
    return took, none_left


def _none_left_text(none_left):
    return '; '.join(f"cause {c['n']} would keep no occurrence (" +
                     '; '.join(f'{_ranges(ns)}: {why}' for why, ns in _by_reason(out)) + ')' for c, out in none_left)


def _took_text(took, word='took'):
    return '; '.join(f'{word} ' + ' and '.join(f"{_ranges(ns)} out of cause {c['n']} ({why})" for why, ns in _by_reason(out)) +
                     f"; cause {c['n']} keeps {_ranges(c['occurrences'])}" for c, out in took)


def _record(log, what, says, merged=None, numbers=None):
    """One row of the log's history: what was done to the log itself (`judged` again, `merged`: the id of the other log
    and its `numbers`, each with the one it has here)."""
    log.setdefault('history', [])
    _note(log, 'history', dict({'log': merged, 'numbers': numbers} if merged else {}, what=what, says=says), 'code')


def _judge(d, library=None):
    """(the log judged again, to save, or None; the line for it, as done and as a dry run says it, or None)."""
    log = load(d)
    before = copy.deepcopy(log)
    took, none_left = _take_out(log, d, library)
    if none_left:
        line = f'left as it is, for the lead to settle: {_none_left_text(none_left)}'
        return None, line, line
    if log == before:
        return None, None, None
    asked = {r['occurrence'] for r in log['clue_runs'][len(before['clue_runs']):]}

    def told(took_word, went):
        said = [_took_text(took, took_word)] if took else []
        for c, old in zip(log['conclusions'], before['conclusions']):
            if new := [n for n in c['passed_on'] if n in asked or n not in old['passed_on']]:
                said.append(f"cause {c['n']}'s recipe passes on {_ranges(new)}, not recorded before")
            if c['result'] != old['result']:
                said.append(f"cause {c['n']} {went} from {old['result']} to {c['result']}")
        return '; '.join([*said, 'the log ' + (f"{went} from {before['status']} to {log['status']}" if log['status'] != before['status']
                                               else f"stays {log['status']}")])
    done = told('took', 'went')
    _record(log, 'judged', done)
    return log, done, told('would take', 'would go')


def judge(cases, cid=None, dry_run=False, library=None):
    """`case judge`: every failure filed under a cause whose recipe did not pass on it (before #870 a can't tell went under
    a log's only cause) comes out of it, in one log or in every one, from the answers recorded where there are some.
    The lines it says. A dry run writes nothing, not even the lock file; a second run finds nothing to change."""
    said = []
    for i in [cid] if cid else _ids(cases):
        try:
            d = case_dir_of(cases, i)
            with contextlib.nullcontext() if dry_run else locked(d):
                log, done, would = _judge(d, library)
                if log is not None and not dry_run:
                    save(d, log)
        except (Refused, OSError, ValueError, KeyError) as e:
            if cid:
                raise e if isinstance(e, Refused) else Refused(f'{i} cannot be read: {type(e).__name__}: {e}') from e
            said.append(f'{i}: not judged: {e}')
            continue
        if done:
            said.append(f'{i}: {would if dry_run else done}')
    return said or ['Nothing to change: the recipe passed on every failure under a cause.']


def _map_text(word, at):
    """Old numbers and new ones: `occurrences 1 to 4 are now 48 to 51, 5 is now 47`."""
    runs = []
    for old, new in sorted(at.items()):
        if runs and runs[-1][1] == old - 1 and runs[-1][3] == new - 1:
            runs[-1][1], runs[-1][3] = old, new
        else:
            runs.append([old, old, new, new])
    many = {'hypothesis': 'hypotheses'}.get(word, word + 's') if runs and runs[0][0] != runs[0][1] else word
    return f'{many} ' + ', '.join(f'{a} is now {c}' if a == b else f'{a} to {b} are now {c} to {d}' for a, b, c, d in runs)


def _combine(kept, kept_dir, other, other_dir):
    """A new log, `kept` with everything of `other` after it, numbered on; {what is numbered: {the other log's number: the
    new one}}; the numbers of the failures both hold (the same evidence folder and release: one occurrence), each with what
    it was (`how`) in the two. The numbers `kept` had stay. Every number of the other log that points at something is
    changed with what it points at; the numbers in its words cannot be, so each of its rows says where it was (`was`), and
    a hypothesis's result its own, as one written after the merge has the new numbers."""
    log, theirs = copy.deepcopy(kept), copy.deepcopy(other)
    gone = theirs['id']

    def add(kind, row):
        was = {'log': gone, 'n': row['n']}
        row = dict(row, n=len(log[kind]) + 1)
        row.setdefault('was', was)  # a row of an earlier merge keeps the log its words were written in
        log[kind].append(row)
        return row['n']

    here = {(evidence_folder(kept_dir, o), o['release']): o for o in log['occurrences']}
    at, both = {}, {}
    for o in theirs['occurrences']:
        folder = evidence_folder(other_dir, o)
        mine = here.get((folder, o['release']))
        if mine is None:
            at[o['n']] = add('occurrences', dict(o, evidence=os.path.relpath(folder, kept_dir)))
            continue
        at[o['n']] = mine['n']
        both[mine['n']] = (mine['how'], o['how'])

    def quotes(qs):
        return [dict(q, occurrence=at[q['occurrence']]) if q.get('occurrence') is not None else q for q in qs]

    for o in theirs['observations']:
        o['occurrence'], o['quotes'] = at.get(o['occurrence']), quotes(o['quotes'])
        if o['by'] != 'code' or not any(m['by'] == 'code' and [m[k] for k in ('occurrence', 'says', 'quotes')] ==
                                        [o[k] for k in ('occurrence', 'says', 'quotes')] for m in log['observations']):
            add('observations', o)  # what code said of a failure in both logs, word for word, is kept once
    hypotheses = {}
    for h in theirs['hypotheses']:
        h['quotes'] = quotes(h['quotes'])
        if h.get('result'):
            h['result']['quotes'] = quotes(h['result']['quotes'])
            h['result'].setdefault('was', {'log': gone, 'n': h['n']})
        hypotheses[h['n']] = add('hypotheses', h)
    for r in theirs['clue_runs']:
        r['occurrence'] = at[r['occurrence']]
        had = [m for m in log['clue_runs'] if (m['clue'], m['occurrence']) == (r['clue'], r['occurrence'])]
        if any((m['answer'], m['facts']) == (r['answer'], r['facts']) for m in had):
            continue
        if had:  # two answers, or other facts, on the failure both hold: both stay
            r.setdefault('was', {'log': gone, 'n': None})
        log['clue_runs'].append(r)
    for a in theirs['attempts']:
        a['occurrence'] = at.get(a['occurrence'])
        add('attempts', a)
    for kind in ('research', 'tickets', 'asks'):
        for row in theirs[kind]:
            add(kind, row)
    causes = {}
    for c in theirs['conclusions']:
        c.update(hypothesis=hypotheses[c['hypothesis']], quotes=quotes(c['quotes']),
                 occurrences=sorted(at[n] for n in c['occurrences']), passed_on=sorted(at[n] for n in c['passed_on']))
        causes[c['n']] = add('conclusions', c)
    log['earlier'] = (log.get('earlier') or []) + [e for e in theirs.get('earlier') or [] if e not in (log.get('earlier') or [])]
    log.setdefault('history', [])
    numbers = {'occurrence': at, 'hypothesis': hypotheses, 'cause': causes}
    for h in theirs.get('history') or []:
        if h.get('numbers'):  # a log merged into the other one before: its numbers lead to the ones here
            h['numbers'] = {word: [[old, numbers[word][n]] for old, n in pairs] for word, pairs in h['numbers'].items()}
        add('history', h)
    return log, numbers, both


def _false_quotes(log, case_dir):
    """Every row of the log whose quotes its evidence does not hold, with why."""
    out = []
    for kind, word in (('observations', 'observation'), ('hypotheses', 'hypothesis'), ('conclusions', 'cause')):
        for row in log[kind]:
            result = row.get('result') if kind == 'hypotheses' else None
            for qs in filter(None, (row['quotes'], (result or {}).get('quotes'))):
                try:
                    check_quotes(log, case_dir, qs, word)
                except (Refused, OSError) as e:
                    was = f" ({word} {row['was']['n']} of {row['was']['log']})" if row.get('was') else ''
                    out.append(f"{word} {row['n']}{was}: {e}")
    return out


def _numbers_text(numbers, both=()):
    """The other log's numbers and the new ones, of everything that has a number its words may name."""
    out = [_map_text(word, at) for word, at in numbers.items() if at]
    out[0] += f" ({_ranges(both)} {'were' if len(both) > 1 else 'was'} in both logs)" if both else ''
    return '; '.join(out)


def _place(log, case_dir, library=None):
    """Two logs made one: every cause's recipe judged on every occurrence, each then under the only cause whose recipe
    passes on it, as a new one is (_cause_of); under none when no recipe passes on it, or more than one. What came out of
    a cause, {its number: [(occurrence, why)]}, and what it did and what the recipes no longer tell apart, as text."""
    said, out, unsure = [], {}, {}
    filed = {c['n']: list(c['occurrences']) for c in log['conclusions']}
    for c in log['conclusions']:
        c['occurrences'] = []
    for o in log['occurrences']:
        n, says = o['n'], {c['n']: _recipe_says_now(log, case_dir, c['recipe'], o['n'], library) for c in log['conclusions']}
        fits = [c for c in log['conclusions'] if says[c['n']][0] == clues.YES]
        if len(fits) > 1:
            unsure.setdefault(_pass_text(fits), []).append(n)
        elif fits:
            fits[0]['occurrences'].append(n)
            if not any(n in ns for ns in filed.values()):
                said.append(f"occurrence {n} goes under cause {fits[0]['n']}, whose recipe passes on it")
        for k, ns in filed.items():
            if n in ns and [c['n'] for c in fits] != [k]:
                out.setdefault(k, []).append((n, f'{_pass_text(fits)} it' if len(fits) > 1 else says[k][1]))
    return out, said + [f'{text} {_ranges(ns)}: they do not tell those causes apart' for text, ns in unsure.items()]


def _merge(kept_dir, kept, other_dir, other, library=None):
    """The log two of one fingerprint make, every rule of a Case log checked on it, or Refused: nothing is written here.
    Each log is judged again first, as `case judge` does it, so whether that ran before makes no difference."""
    out, own = [], (copy.deepcopy(kept), copy.deepcopy(other))
    for log, d in zip(own, (kept_dir, other_dir)):
        took, none_left = _take_out(log, d, library)
        if none_left:
            raise Refused(f"{log['id']}: {_none_left_text(none_left)}: settle that first")
        out.append({c['n']: rows for c, rows in took})
    log, numbers, both = _combine(own[0], kept_dir, own[1], other_dir)
    out = out[0] | {numbers['cause'][k]: [(numbers['occurrence'][n], why) for n, why in rows] for k, rows in out[1].items()}
    filed = {c['n']: list(c['occurrences']) for c in log['conclusions']}
    more, placed = _place(log, kept_dir, library)
    numbered = f"the numbers are those the one log would have; of {other['id']}, {_numbers_text(numbers, both)}"
    if none_left := [(c, more[c['n']]) for c in log['conclusions'] if len(more.get(c['n'], ())) == len(filed[c['n']])]:
        raise Refused(f'{_none_left_text(none_left)}: settle that first ({numbered})')
    said = [_numbers_text(numbers, both)]
    for n, (mine, theirs) in both.items():
        occ = next(o for o in log['occurrences'] if o['n'] == n)
        if mine != theirs:  # the log it opened saw it first, the other knew the failure already: it repeated it
            k = next((c['n'] for c in log['conclusions'] if n in c['occurrences'] and n in filed[c['n']]), None)
            occ['how'] = 'repeat' if k is None else theirs if k in numbers['cause'].values() else mine  # what proved its cause
            said.append(f"occurrence {n} was a check's in one log and a repeat in the other: kept as a {occ['how']}")
        said += [f"{clue} has two answers on occurrence {n} ({' and '.join(answers)}): neither counts"
                 for clue, answers in sorted(_answers(log, n).items()) if len(answers) > 1]
    for c in log['conclusions']:
        was, c['passed_on'], c['result'] = c['result'], list(c['occurrences']), _result(log, c['occurrences'])
        if rows := out.get(c['n'], []) + more.get(c['n'], []):
            said.append(_took_text([(dict(c, occurrences=[n for n in c['occurrences'] if n in filed[c['n']]]), rows)]))
        if c['result'] != was:
            said.append(f"cause {c['n']} went from {was} to {c['result']}")
    said += placed
    said += [f"{h['log']}, merged into {other['id']} before: {_numbers_text({w: dict(ps) for w, ps in h['numbers'].items()})}"
             for h in log['history'][len(kept.get('history') or []):] if h.get('numbers')]
    if false := _false_quotes(log, kept_dir):
        raise Refused(f"{br.plural(len(false), 'row')} would quote what the evidence does not hold: " + '; '.join(false) +
                      f' ({numbered})')
    log['status'] = _status(log)
    was = f"{kept['status']} and {other['status']}"
    _record(log, 'merged', f"{other['id']} merged into this log: " + '; '.join(said) +
            f"; the logs were {was}, this one is {log['status']}", other['id'],
            {word: sorted(map(list, at.items())) for word, at in numbers.items()})
    return log


def merge(cases, a, b, dry_run=False, library=None):
    """`case merge`: two Case logs with the same fingerprint made one, the older, with every failure, quote and answer of
    both (_combine). The other's folder keeps its log as it was and points to the one kept. The line it says.

    Stopped at any point it loses nothing and run again it finishes: the other log is closed to writes first (MERGED),
    then the kept one is saved whole, with its CASE.md, and only then is the other's case.json put away."""
    dirs = []
    for i in (a, b):
        d = os.path.join(cases, i)
        if not os.path.exists(os.path.join(d, CASE)):
            case_dir_of(cases, i)  # refused, with why
        dirs.append(d)
    if os.path.samefile(*dirs):
        raise Refused(f'{a} and {b} are one Case log: name two')
    first, second = sorted(dirs, key=os.path.realpath)  # always the same order: two merges cannot wait for each other
    with contextlib.nullcontext() if dry_run else locked(first), contextlib.nullcontext() if dry_run else locked(second):
        return _merge_command(dirs, dry_run, library)


def _merge_command(dirs, dry_run, library):
    import diagnosis  # noqa: PLC0415
    rules = diagnosis.load_rules()
    two = []
    for d in dirs:
        to = _merged_into(d)
        if to and not os.path.exists(os.path.join(d, CASE)):  # another merge took it while this one waited for its lock
            raise Merged(_merged_text(d, to))
        log = _read(d)
        if _rules_of(log) != rules['version']:
            _refingerprint_log(d, log, rules)
        two.append((to is not None, log['opened'], log['id'], d, log, to))
    two.sort(key=lambda t: t[:3])  # the older is kept; a merge that stopped halfway goes on with the one it kept
    (_, _, kept_id, kept_dir, kept, kept_to), (_, _, other_id, other_dir, other, to) = two
    if kept_to or to and to['into'] != kept_id:
        raise Merged(_merged_text(kept_dir, kept_to) if kept_to else _merged_text(other_dir, to))
    cases = os.path.dirname(os.path.normpath(kept_dir))
    for i in _ids(cases):
        into = (_merged_into(os.path.join(cases, i)) or {}).get('into')
        if i != other_id and into in (kept_id, other_id):  # else it would lead to a log that is gone, its failures in none
            raise Refused(f'the merge of {i} into {into} stopped halfway: run `case merge {i} {into}` first')
    ours, theirs = (br.current_fingerprint(log['fingerprint']) for log in (kept, other))
    if ours != theirs:
        raise Refused(f'their fingerprints differ, so they are two failures: `{ours}` and `{theirs}`')
    if other_id in merged_ids(kept):
        if not dry_run:
            save(kept_dir, kept)  # its CASE.md: the merge may have stopped before that was written
            _put_away(other_dir, to)
        return f'{kept_id}: holds {other_id} already; the merge that stopped halfway ' + \
            ('would be finished' if dry_run else 'is finished')
    log = _merge(kept_dir, kept, other_dir, other, library)
    says = log['history'][-1]['says']
    if not dry_run:
        to = {'into': kept_id, 't': _now(), 'says': says}
        _write_whole(os.path.join(other_dir, MERGED), to)
        save(kept_dir, log)
        _put_away(other_dir, to)
    return f"{kept_id}: {'would hold both: ' if dry_run else ''}{says}"


def _put_away(case_dir, to):
    """The last step of a merge, once the kept log holds everything: the other's CASE.md leads to it, its case.json is
    kept as it was under another name, where no reader of Case logs looks."""
    cid = os.path.basename(os.path.normpath(case_dir))
    with open(os.path.join(case_dir, READABLE), 'w') as f:
        f.write(f"# Case log {cid}\n\nOn {to['t'][:10]} merged into `{to['into']}`: read and work that one "
                f"(`../{to['into']}/{READABLE}`).\n\n{to['says']}.\n\nThis log as it was: `{BEFORE_MERGE}`.\n")
    os.replace(os.path.join(case_dir, CASE), os.path.join(case_dir, BEFORE_MERGE))


# --------------------------------------------------------------------------- a solved case, written up

def _value(v):
    import casebook  # noqa: PLC0415
    return casebook.written(v)


def _sign(log):
    kind, where, reason = log['fingerprint'].split(' | ', 2)
    return ' | '.join((kind, where if where != 'none' else '*', reason.replace(' | ', '*') or '*'))


def _quote_line(log, q):
    occ = next(o for o in log['occurrences'] if o['n'] == q['occurrence'])
    where = f"Clue {q['clue']}" if q.get('clue') else f"`{q['file']}`"
    return f"- {where}, {q.get('check') or occ['check']}: \"{q['text']}\""  # a quote from another check's folder names it


def _old_numbers(row):
    """Said after words of a merged log's row in a Casebook entry: the numbers in them are that log's, not the kept one's."""
    return f" [numbers as in Case log `{row['was']['log']}`]" if row.get('was') else ''


NUMBERED = re.compile(r'\b(occurrence|hypothes[ie]s|cause|observation|attempt)s? \d', re.I)  # a title that names one


def entry_text(log, entry_id, c=None):
    """The Casebook entry one concluded cause of a Case log is written up as (tools/brain/casebook/README.md); `c` its
    conclusion (default the log's only one)."""
    c = c or log['conclusions'][0]
    occs = {o['n']: o for o in log['occurrences']}
    title = c['title'] + (_old_numbers(c) if NUMBERED.search(c['title']) else '')
    seen = []
    for n in c['passed_on']:
        o = occs[n]
        play = os.path.join(*os.path.normpath(o['evidence']).split(os.sep)[-2:])
        seen += [f"  - check: {_value(o['check'])}", f"    title: {_value(o['label'])}", f'    play: {_value(play)}',
                 f"    date: {o['date']}", f"    rules: {o['rules']}"]
    rules = occs[c['passed_on'][0]]['rules']
    front = ['---', f'id: {entry_id}', f"title: {_value(title)}", f"kind: {log['kind']}", f"step: {c['step']}",
             f"whose: {c['whose']}", 'status: open', 'match:', f'  - rules: {rules}', f'    sign: {_value(_sign(log))}',
             'confirm:'] + [f"  - clue: {r['clue']}\n    answer: {r['answer']}" for r in c['recipe']] + \
        ['fix: none yet', 'seen:' if seen else 'seen: []'] + seen + ['---']
    held = _hypothesis(log, c['hypothesis'])
    quotes = []
    for q in c['quotes'] + held['quotes'] + ((held.get('result') or {}).get('quotes') or []):
        line = _quote_line(log, q)
        if line not in quotes:
            quotes.append(line)
    recipe = ', '.join(f"{r['clue']} answers {r['answer']}" for r in c['recipe'])
    checks = ', '.join(f"{occs[n]['check']} ({occs[n]['how']})" for n in c['passed_on'])
    others = [o for o in log['conclusions'] if o['n'] != c['n']]
    siblings = [] if not others else [
        f"Its Case log holds {br.plural(len(others), 'other cause')} under the same fingerprint, each told apart by its "
        'own recipe: ' + '; '.join(f"{o['title'].rstrip('.')}{_old_numbers(o)} ({_occurrences_text(o['occurrences'])}" +
                                   (f", Casebook entry `{o['entry']}`" if o.get('entry') else '') + ')' for o in others) + '.']
    proof = (f"Proved: it was repeated at will ({', '.join(occs[n]['check'] for n in c['passed_on'] if occs[n]['how'] == 'repeat')})."
             if c['result'] == 'proved' else
             'Probable, not proved: it was not repeated at will (no Drill-down or replay has played it again).')
    own = set(c['occurrences'])  # with several causes, what was ruled out on another cause's occurrences is not this one's

    def on_own(quotes):  # quotes naming no occurrence, or one of this cause's
        named = {q.get('occurrence') for q in quotes} - {None}
        return not named or bool(named & own)
    ruled = [f"- {h['says']}{_old_numbers(h)}: refuted ({h['result']['says']}{_old_numbers(h['result'])}; Case log `{log['id']}`, hypothesis {h['n']})."
             for h in log['hypotheses'] if h['status'] == 'refuted' and on_own(h['quotes'] + h['result']['quotes'])]
    ruled += [f"- {o['says']}{_old_numbers(o)} (Case log `{log['id']}`)." for o in log['observations']
              if o['by'] == 'code' and ': ruled out:' in o['says'] and o['occurrence'] in own | {None}]
    name = _cause_name(log, c)
    body = [
        '', '## What the viewer saw', '', c['saw'] + _old_numbers(c), '',
        '## Signs', '', f"The fingerprint: `{log['fingerprint']}`", ''] + quotes + [
        '', '## Cause', '', c['cause'] + _old_numbers(c), '',
        '## How it was proved', '', f'The confirming test is a recipe of Clues: {recipe}. It passed on {checks}. {proof}',
        f"Written up from Case log `{log['id']}` (the notes repo, `diagnosis/cases/{log['id']}/`)" +
        (f', {name}.' if name else '.')] + [
        f"Written up from Case log `{i}` too, merged into that one: the History of `{log['id']}` has its numbers and the new "
        'ones.' for i in merged_ids(log)] + siblings + ['',
        '## Ruled out', ''] + (ruled or ['Nothing tested and rejected yet.']) + [
        '', '## Fix', '', 'None yet.' if c['whose'] == 'KaijuFlow' else
        f"None yet. A cause that is {c['whose']}'s gets a workaround, no ticket.", '',
        '## History', '', f"- {c['t'][:10]}: written up from Case log `{log['id']}` ({c['result']}) by the diagnosing "
        'agent (#287).', '']
    return '\n'.join(front + body)


def write_entry(cases, cid, entry_id, folder=None, cause=None):
    """`case entry`: one concluded cause of the Case log (`cause`, its number: needed when the log has several, #471)
    written up as a Casebook entry, the format and index checked, the index written again. The cause then names its
    entry; the log is no longer open once every cause is written up and every occurrence is under one."""
    import casebook  # noqa: PLC0415
    folder = casebook.FOLDER if folder is None else folder
    d = case_dir_of(cases, cid)
    with locked(d):
        return _write_entry(d, cid, entry_id, folder, cause)


def _cause_to_write(log, cid, cause):
    cs = log['conclusions']
    if cause is not None:
        c = next((c for c in cs if c['n'] == cause), None)
        if c is None:
            raise Refused(f'{cid} has no cause {cause}' + (f" (its causes: {', '.join(str(c['n']) for c in cs)})" if cs else ''))
    elif not cs:
        raise Refused(f"{cid} is not concluded yet ({log['status']})")
    elif left := under_no_cause(log):
        raise Refused(f"{cid} is not concluded yet ({log['status']}): {_under_no_cause_text(left)} "
                      '(--cause <n> writes up one cause alone)')
    elif len(cs) > 1:
        names = [str(c['n']) for c in cs]
        raise Refused(f"{cid} has {len(cs)} causes: name the one to write up (--cause {', '.join(names[:-1])} or {names[-1]})")
    else:
        c = cs[0]
    if c.get('entry'):
        raise Refused(f"cause {c['n']} is written up already (Casebook entry {c['entry']})")
    return c


def _write_entry(d, cid, entry_id, folder, cause=None):
    import casebook  # noqa: PLC0415
    log = load(d)
    c = _cause_to_write(log, cid, cause)
    if not casebook.NAME.match(entry_id):
        raise Refused(f'an entry id is lower-case words joined by -, not {entry_id}')
    path = os.path.join(folder, entry_id + '.md')
    if os.path.exists(path):
        raise Refused(f'the Casebook has an entry {entry_id} already')
    with open(path, 'w') as f:
        f.write(entry_text(log, entry_id, c))
    try:
        casebook.read_entry(path)
    except casebook.FormatError as e:
        os.remove(path)
        raise Refused(f'the entry would break the Casebook format: {e}') from e
    casebook.write_index(folder)
    c['entry'] = entry_id
    save(d, log)
    name = _cause_name(log, c)
    return f'{cid}: Casebook entry {entry_id} written' + (f' for {name}' if name else '') + \
        ', index written again: commit both through review'


DRY = 'Dry run: nothing was written.'


def show(cases, cid):
    d = os.path.join(cases, cid)
    if to := _merged_into(d):
        return f"{_merged_text(d, to)}.\n\n{show(cases, to['into'])}"
    return render(load(case_dir_of(cases, cid)))


def main(argv):
    """`diagnosis.py case ...` (argv from `case` on)."""
    import argparse  # noqa: PLC0415
    ap = argparse.ArgumentParser(prog='diagnosis.py case', description='Work a Case log (#287).')
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument('--cases', default=CASES, help='the Case logs folder (default %(default)s)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('list', parents=[common], help='every Case log, its status and occurrences')
    p = sub.add_parser('show', parents=[common], help='the Case log as CASE.md has it')
    p.add_argument('id')
    p = sub.add_parser('run', parents=[common],
                       help='run Clues on the failure (a Clue already run on an occurrence is not run again)')
    p.add_argument('id')
    p.add_argument('clues', nargs='+')
    p.add_argument('--occurrence', type=int)
    p = sub.add_parser('add', parents=[common], help='one write from a JSON file (- for stdin): observation, hypothesis, '
                       'result, research, ticket, ask, pause, conclude; every quote is checked against the evidence')
    p.add_argument('id')
    p.add_argument('file')
    p = sub.add_parser('repeat', parents=[common], help='add the evidence folder of a Drill-down or a replay that '
                       'repeated the failure at will')
    p.add_argument('id')
    p.add_argument('folder')
    p = sub.add_parser('entry', parents=[common], help="write a Case log's concluded cause up as a Casebook entry")
    p.add_argument('id')
    p.add_argument('entry')
    p.add_argument('--cause', type=int, help='the cause to write up, by its number (needed when the log has several)')
    p.add_argument('--casebook', help='the Casebook folder (default tools/brain/casebook)')
    p = sub.add_parser('judge', parents=[common], help="take every failure whose cause's recipe did not pass on it out of "
                       'that cause, in one Case log or in all')
    p.add_argument('id', nargs='?', help='the Case log (default: every one)')
    p.add_argument('--dry-run', action='store_true', help='say what would change, write nothing')
    p = sub.add_parser('merge', parents=[common], help='make two Case logs with the same fingerprint one: the older stays')
    p.add_argument('id')
    p.add_argument('other')
    p.add_argument('--dry-run', action='store_true', help='check it and say what it would do, write nothing')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'list':
            for cid, log in logs(a.cases).items():
                print(f"{cid}: {log['status']}, {len(log['occurrences'])} occurrence(s)" +
                      (f", {br.plural(len(log['conclusions']), 'cause')}" if log['conclusions'] else '') +
                      f": {log['fingerprint']}")
        elif a.cmd == 'show':
            print(show(a.cases, a.id), end='')
        elif a.cmd == 'run':
            print('\n'.join(run_command(a.cases, a.id, a.clues, a.occurrence)))
        elif a.cmd == 'add':
            try:
                with (sys.stdin if a.file == '-' else open(a.file)) as f:
                    write = json.load(f)
            except (OSError, ValueError) as e:
                raise Refused(f'{a.file}: not a JSON write: {e}') from e
            print(add(a.cases, a.id, write))
        elif a.cmd == 'repeat':
            print(repeat(a.cases, a.id, a.folder))
        elif a.cmd == 'entry':
            print(write_entry(a.cases, a.id, a.entry, a.casebook, a.cause))
        elif a.cmd == 'merge':
            print('\n'.join([merge(a.cases, a.id, a.other, a.dry_run)] + [DRY] * a.dry_run))
        elif a.cmd == 'judge':
            print('\n'.join(judge(a.cases, a.id, a.dry_run) + [DRY] * a.dry_run))
    except Refused as e:
        print(f'refused: {e}')
        return 1
    return 0


# --------------------------------------------------------------------------- starting the diagnosing agent

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the agent works in the repo
ROUTINE = 'tools/brain/docs/diagnosing-agent.md'
TOOK_MS = '20000'  # how long a started agent has to take its prompt (herdr agent wait --timeout)
DIAG_SETTINGS = '~/.config/codename-kaiju/diag.json'  # optional {"runner": "gemini"|"claude"|"disabled", "command": [...]}


def diag_runner(env, settings=DIAG_SETTINGS):
    """(runner name, custom command prefix or None) for detached Diagnosis runs.
    Defaults to 'gemini' so ThinkPad live checks never silently burn Claude quota; set KF_DIAG_RUNNER or diag.json to change."""
    choice = (env.get('KF_DIAG_RUNNER') or '').strip().lower()
    custom = None
    if not choice and settings:
        try:
            with open(os.path.expanduser(settings), encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                choice = str(data.get('runner') or '').strip().lower()
                if isinstance(data.get('command'), list) and all(isinstance(x, str) and x for x in data['command']):
                    custom = list(data['command'])
        except (OSError, ValueError):
            pass
    return (choice or 'gemini'), custom


def prompt(cases, ids, run_dir):
    return (f"You are the diagnosing agent (#287). Work the Case log{'s' if len(ids) > 1 else ''} {', '.join(ids)}, "
            f"opened or joined by the check {run_dir}. Follow {ROUTINE} step by step; every write goes through "
            f"`python3 -I tools/brain/diagnosis.py case <command> ... --cases {cases}`.")


def _json(r):
    return json.loads(r.stdout or '{}').get('result') or {}


def start_agent(cases, ids, run_dir, run=subprocess.run, popen=subprocess.Popen, env=None, name=None, cwd=REPO, settings=DIAG_SETTINGS):
    """Starts the diagnosing agent and returns where it runs. Inside herdr (HERDR_ENV=1): an agent in a tab of its
    own in the `agents` workspace (made when missing), prompted with the routine; outside it, detached `gemini -p`
    by default (configurable via KF_DIAG_RUNNER or ~/.config/codename-kaiju/diag.json: gemini, claude, disabled, or
    custom command), its output in <cases>/<name>.log. Either way it has KF_AGENT=<name>: it is no lead, so the lead's
    hooks (session_page.py, ctx_nudge.py) leave it alone."""
    env = os.environ if env is None else env
    name = name or 'diag-' + datetime.datetime.now().strftime('%m%d-%H%M%S')
    text = prompt(cases, ids, run_dir)
    if env.get('HERDR_ENV') == '1':
        def herdr(*args):
            r = run(['herdr', *args], capture_output=True, text=True, timeout=60, check=False)
            if r.returncode != 0:
                raise OSError(f"herdr {' '.join(args[:2])} failed: {(r.stderr or r.stdout or '').strip()[:200]}")
            return _json(r)

        new = ('--cwd', cwd, '--env', f'KF_AGENT={name}', '--no-focus')
        space = next((w['workspace_id'] for w in herdr('workspace', 'list').get('workspaces') or [] if w.get('label') == 'agents'), None)
        if space:
            made = herdr('tab', 'create', '--workspace', space, '--label', name, *new)
        else:
            made = herdr('workspace', 'create', '--label', 'agents', *new)
            run(['herdr', 'tab', 'rename', made['tab']['tab_id'], name], capture_output=True, text=True, timeout=60, check=False)
        pane = made['root_pane']['pane_id']
        herdr('agent', 'start', name, '--kind', 'claude', '--pane', pane, '--', '--dangerously-skip-permissions')
        herdr('agent', 'prompt', name, text)  # no --wait: that waits out the agent's whole turn

        def took():  # the agent took the prompt: it is working on it (or asks, or is done already)
            r = run(['herdr', 'agent', 'wait', name, '--until', 'working', '--until', 'blocked', '--until', 'done',
                     '--timeout', TOOK_MS], capture_output=True, text=True, timeout=60, check=False)
            return r.returncode == 0
        if not took():  # the prompt sat in the input box: Enter sends it
            herdr('agent', 'send-keys', name, 'enter')
            if not took():
                raise OSError(f'herdr agent {name} did not take the prompt (not working {int(TOOK_MS) // 1000} s after '
                              'it, nor after Enter)')
        return f'herdr agent {name} in pane {pane}'
    runner, custom = diag_runner(env, settings=settings)
    if runner == 'disabled':
        return 'disabled (automatic diagnosis runner turned off)'
    if custom:
        cmd = [*custom, text]
        label = custom[0]
    elif runner == 'claude':
        cmd = ['claude', '-p', text, '--dangerously-skip-permissions']
        label = 'claude -p'
    elif runner == 'gemini':
        cmd = ['gemini', '-p', text, '--yolo', '--skip-trust']
        label = 'gemini -p'
    else:
        raise ValueError(f'unknown diagnosis runner {runner!r} (use gemini, claude, or disabled)')
    os.makedirs(cases, exist_ok=True)
    out = os.path.join(cases, name + '.log')
    with open(out, 'w') as f:
        p = popen(cmd, cwd=cwd, stdout=f, stderr=subprocess.STDOUT,
                  env={**env, 'KF_AGENT': name}, stdin=subprocess.DEVNULL, start_new_session=True)
    return f'{label} (pid {p.pid}), its output in {out}'


# --------------------------------------------------------------------------- the readable copy

def _quote_md(q):
    where = f"clue {q['clue']}" if q.get('clue') else q.get('file')
    return f"    > {q['text']}  \n    > ({where}, occurrence {q.get('occurrence')})"


def _was_md(row):
    return f" [was {row['was']['n']} of {row['was']['log']}]" if row.get('was') else ''


def render(log):
    entries = [c['entry'] for c in log['conclusions'] if c.get('entry')]
    lines = [f"# Case log {log['id']}", '', f"**Status:** {log['status']}" +
             (f" (Casebook entr{'ies' if len(entries) > 1 else 'y'} {', '.join(f'`{e}`' for e in entries)})"
              if entries else ''), '',
             f"**Fingerprint:** `{log['fingerprint']}`", '', f"Opened {log['opened']}. Written from `{CASE}` (#287): "
             'never edit this file, use `diagnosis.py case`.', '']
    if merged_ids(log):
        lines += [f"Merged into this log: {', '.join(f'`{i}`' for i in merged_ids(log))} (History, below, has its old numbers "
                  'and the new ones). Words followed by `[was <n> of <log>]` came from that log, and so do the numbers in them.', '']
    lines += ['## Occurrences', '']
    for o in log['occurrences']:
        lines.append(f"{o['n']}. {o['date']}, {o['check']}, {o['label']}" + (f": {o['release']}" if o['release'] else '') +
                     f" ({o['how']}; `{o['evidence']}`)")
    for title, key in (('Observations', 'observations'), ('Hypotheses', 'hypotheses')):
        lines += ['', f'## {title}', '']
        if not log[key]:
            lines.append('None yet.')
        for item in log[key]:
            head = f"{item['n']}. ({item['by']}) {item['says']}"
            if key == 'hypotheses':
                head += f" *Refuted if:* {item['refuted_if']}"
            head += _was_md(item)
            if key == 'hypotheses':
                head += f" *Now:* {item['status']}" + \
                    (f" ({item['result']['says']}){_was_md(item['result'])}" if item.get('result') else '')
            lines.append(head)
            lines += [_quote_md(q) for q in item.get('quotes') or []]
    lines += ['', '## Clues run', '']
    answers = {o['n']: _answers(log, o['n']) for o in log['occurrences']}
    for r in log['clue_runs']:
        two = len(answers[r['occurrence']][r['clue']]) > 1
        lines.append(f"- {r['clue']} on occurrence {r['occurrence']}: **{r['answer']}** ({r['by']}" +
                     (f"; from {r['was']['log']}" if r.get('was') else '') + ')' +
                     (' (**two answers on this occurrence: neither counts**)' if two else '') +
                     (f": {r['facts'][0]}" if r['facts'] else ''))
    lines += ['', '## Attempts', '']
    for a in log['attempts']:
        lines.append(f"{a['n']}. {a['t']} ({a['by']}): ran {', '.join(a['ran']) or 'nothing'}" +
                     (f"; skipped (already run) {', '.join(a['skipped'])}" if a['skipped'] else '') +
                     (f"; next: {a['next']['do']}: {a['next']['what']}" if a.get('next') else '') + _was_md(a))
    for title, key, fmt in (('Research', 'research', lambda r: f"{r['question']} ({r['source']}): {r['found']}"),
                            ('Tickets', 'tickets', lambda r: f"{r['ref']}: {r['fact']}"),
                            ('Asked of the owner', 'asks', lambda r: f"{r['kind']}: {r['what']}")):
        if log[key]:
            lines += ['', f'## {title}', ''] + [f"{r['n']}. {fmt(r)}{_was_md(r)}" for r in log[key]]
    cs = log['conclusions']
    if cs:
        lines += ['', '## Conclusions' if len(cs) > 1 else '## Conclusion']
        for c in cs:
            name = _cause_name(log, c)
            lines += ['', (f"{name.capitalize()}, {_occurrences_text(c['occurrences'])}: " if name else '') +
                      f"**{c['result']}**: {c['title']} ({c['whose']}, step {c['step']}). {c['cause']}{_was_md(c)}", '',
                      'Recipe: ' + ', '.join(f"{r['clue']} = {r['answer']}" for r in c['recipe']) +
                      (f". Casebook entry `{c['entry']}`." if c.get('entry') else '')]
        if left := under_no_cause(log):
            lines += ['', f'Under no cause yet: {_occurrences_text(left)}.']
    if log.get('history'):
        lines += ['', '## History', ''] + [
            f"{h['n']}. {h['t']}: {h['what']}" + (f", told in the numbers of `{h['was']['log']}`" if h.get('was') else '') +
            f": {h['says']}.{_was_md(h)}" for h in log['history']]
    return '\n'.join(lines) + '\n'

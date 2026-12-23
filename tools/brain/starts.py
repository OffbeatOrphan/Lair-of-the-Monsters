"""What a slow start waited on (#612): the time between the press of Best and the video, told by what KaijuFlow was doing.

Read from KaijuFlow's log of the visit: its step lines (a Health check, Unscramble, AltMount's import: each ends at `t` and
took `ms`) and the Walk's NZB downloads (`[grab #1] ... Downloading NZB`, then `NZB downloaded` or `Grab failed for #1`).
Each moment counts once, for the first of these that was going on: the played Source's preparing, a Source that then
failed, a Health check, an NZB download. A moment none of them covers is `not known`.
"""
import datetime
import json
import math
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

MIN_WAIT_S = 1  # waited entries shorter than this are omitted from slow-start prose
MIN_SCRAMBLED_PARTS = 2  # Unscramble only inspects number-named sets of at least 2 parts (src/archive/unscramble.ts)
UNRAVEL_STEPS = ('unscramble',)
ALTMOUNT_STEPS = ('upload', 'import_wait', 'first_byte')
PREPARE_STEPS = (*UNRAVEL_STEPS, *ALTMOUNT_STEPS)
ARCHIVE_KINDS = ('plain', 'rar5', 'scrambled-rar5', 'rar4', 'scrambled-rar4', '7z', '.001', 'encrypted')
UNKNOWN_ARCHIVE = 'unknown'

_SCRAMBLED_ATTEMPT_RESULTS = {'missing-article', 'read-error', 'duplicate-volume', 'volume-gap', 'timeout', 'stopped'}
_HC_LINE = re.compile(r'^(?:\S+Z\s+)?  \[([^\]]+)\] (.*)$')
_HC_FILES_START = re.compile(r'^\d+ files \(')
_HC_CHECKING_ARCHIVE = re.compile(r'^Checking archive:\s+(.+)$')
_HC_ARCHIVE = re.compile(r'^Archive:\s*([^,\s]+),\s*encrypted=(true|false),\s*compression=([^,\s]+)', re.I)
_HC_ARCHIVE_FILES = re.compile(r'^\s+files:\s+(.+)$')
_HC_VERIFIED_STORED = re.compile(r'^→ Verified: stored archive\b')
_HC_VERIFIED = re.compile(r'^→ Verified\b')
_HC_BLOCKED = re.compile(r'^→ Blocked:\s*(.+)$')
_IMPORT_SUFFIX = re.compile(r'(?:\.kj-[0-9a-f]{8})?(?:-[0-9a-f]{16})?$', re.I)
_ENCRYPTED_REASON = re.compile(
    r'(?i)\b(?:encrypted(?:\s+(?:archive|header|rar|7z|7zip))?|password[- ]protected|wrong\s+password|missing\s+password'
    r'|no\s+password|password\s+in\s+nzb|password\s+only\s+in)\b')
_SEVEN_Z_REASON = re.compile(r'(?i)(?:\.7z(?:\.\d{3})?\b|\b7-?zip\b|\b7z\b)')
_RAR4_REASON = re.compile(r'(?i)\brar4\b')
_RAR5_REASON = re.compile(r'(?i)\brar5\b')
_SPLIT_001_REASON = re.compile(r'(?i)(?:plain\s+pieces|(?:^|[\s"\'])\.001\b|\.(?:mkv|mp4|m4v|avi|ts|m2ts|mov|wmv|mpg|mpeg)\.001\b)')
_SEVEN_Z_NAME = re.compile(r'(?i)(?:\.7z(?:\.\d{3})?(?:$|["\'\s])|(?:^|[\s._\-\[\(])7z(?:ip)?(?:$|[\s._\-\]\)]))')
_RAR4_NAME = re.compile(r'(?i)(?:(?:^|[\s._\-\[\(])rar4(?:$|[\s._\-\]\)])|\.r\d{2}(?:$|["\'\s]))')
_SPLIT_001_NAME = re.compile(r'(?i)(?<!\.7z)(?<!\.zip)\.001(?:$|["\'\s])')
_RAR5_NAME = re.compile(r'(?i)(?:(?:^|[\s._\-\[\(])rar5(?:$|[\s._\-\]\)])|\.(?:part\d+\.)?rar(?:$|["\'\s]))')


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
    """`an NZB download 23.0 s, AltMount 6.5 s`: every wait of MIN_WAIT_S or more; '' when none is known."""
    return ', '.join(f'{what} {s:.1f} s' for what, s in waits or [] if s >= MIN_WAIT_S)


def valid_ms(value):
    """Non-negative integer milliseconds from a step line's `ms` value; None for missing, boolean, negative or non-finite."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return int(round(value))


def ms_text(ms):
    """Millisecond reading for the report (`0 ms`, `5054 ms`); `-` when missing."""
    return '-' if ms is None else f'{int(ms)} ms'


def _title_key(name):
    return re.sub(r'[\s._-]+', '', str(name or '').lower())


def _same_title(a, b):
    ka, kb = _title_key(a), _title_key(b)
    return bool(ka and kb and ka == kb)


def _import_matches(imp, release):
    if not release:
        return True
    raw = str(imp.get('name') or '').removesuffix('.nzb')
    stripped = _IMPORT_SUFFIX.sub('', raw)
    rk = _title_key(release)
    ik = _title_key(stripped)
    return bool(rk and ik and (ik == rk or ik in rk or rk in ik))


def _visit_context(visit, outcome):
    visit = visit or {}
    outcome = outcome or {}
    title = visit.get('title')
    ref = visit.get('id') or (title[1] if isinstance(title, (list, tuple)) and len(title) > 1 else None) or outcome.get('id')
    raw_steps = [s for s in (visit.get('steps') or []) if isinstance(s, dict)]
    steps = [s for s in raw_steps if ref is None or s.get('ref') in (None, ref)]
    release = outcome.get('release') or next((s.get('title') for s in steps if s.get('step') == 'played' and s.get('title')), None)
    return visit, outcome, ref, steps, release


def _matching_steps(steps, names, release):
    mine = [s for s in steps if s.get('step') in names]
    if not release:
        return mine
    return [s for s in mine if s.get('title') is None or _same_title(s.get('title'), release)]


def _normalize_archive_kind(value, unscrambled=False):
    raw = str(value or '').strip().lower().replace('_', '-')
    if not raw:
        return None
    if raw == 'encrypted':
        return 'encrypted'
    if raw in ('scrambled-rar5', 'scrambled'):
        return 'scrambled-rar5'
    if raw == 'rar5':
        return 'scrambled-rar5' if unscrambled else 'rar5'
    if raw in ('rar4', 'scrambled-rar4'):
        return raw
    if raw in ('7z', '7zip', '7-zip'):
        return '7z'
    if raw in ('.001', '001', 'split', 'plain-split'):
        return '.001'
    if raw in ('plain', 'video', 'raw'):
        return 'plain'
    return None


def _reason_archive_kind(reason):
    if not reason:
        return None
    if _ENCRYPTED_REASON.search(reason):
        return 'encrypted'
    if _SEVEN_Z_REASON.search(reason):
        return '7z'
    if _RAR4_REASON.search(reason):
        return 'rar4'
    if _SPLIT_001_REASON.search(reason):
        return '.001'
    if _RAR5_REASON.search(reason):
        return 'rar5'
    return None


def _name_archive_kind(name):
    if not name:
        return None
    if _SEVEN_Z_NAME.search(name):
        return '7z'
    if _RAR4_NAME.search(name):
        return 'rar4'
    if _SPLIT_001_NAME.search(name):
        return '.001'
    if _RAR5_NAME.search(name):
        return 'rar5'
    return None


def _entry_matches_title(entry, title):
    rk = _title_key(title)
    if not rk:
        return False
    for name in entry.get('files') or ():
        base = name.rsplit('/', 1)[-1].rsplit('\\', 1)[-1]
        stem = re.sub(r'\.[a-z0-9]{2,4}$', '', base, flags=re.I)
        fk = _title_key(stem)
        if fk and (fk == rk or fk in rk or rk in fk):
            return True
    checked = entry.get('checked')
    if checked:
        ck = _title_key(re.sub(r'\.(?:part\d+\.rar|rar|7z(?:\.\d{3})?|r\d{2,3}|\d{3})$', '', checked, flags=re.I))
        if ck and len(ck) >= 6 and (ck == rk or ck in rk or rk in ck):
            return True
    label = entry.get('label')
    if label:
        lk = _title_key(label)
        if lk and len(lk) >= 6 and rk.startswith(lk):
            return True
    return False


def archive_inspections(kf_text, ref=None):
    """Extracts per-release archive inspection metadata from Codename: Kaiju v0.8.0 plain-text logs (`kf_text`)
    and correlates each completed health-check block (`Checking archive:`, `Archive:`, `→ Verified`/`→ Blocked:`)
    to its `[KAIJU-STEP] {"step":"play_check", ...}` line."""
    if not kf_text:
        return []
    by_label, finished, out = {}, [], []
    step_tag = '[KAIJU-STEP] '
    for line in kf_text.splitlines():
        if step_tag in line:
            try:
                step = json.loads(line.split(step_tag, 1)[1])
            except (ValueError, TypeError):
                continue
            if not isinstance(step, dict) or step.get('step') != 'play_check':
                continue
            status = step.get('status')
            title = step.get('title')
            cands = [i for i, e in enumerate(finished) if e.get('status') == status]
            matched = None
            if cands:
                pick = None
                if len(cands) > 1 and title:
                    for i in reversed(cands):
                        if _entry_matches_title(finished[i], title):
                            pick = i
                            break
                if pick is None:
                    pick = cands[-1]
                matched = finished.pop(pick)
            if ref is not None and step.get('ref') not in (None, ref):
                continue
            if matched and any(k in matched for k in ('format', 'encrypted', 'checked', 'blocked_reason')):
                rec = {'title': title, 'status': status}
                if step.get('ref') is not None:
                    rec['ref'] = step['ref']
                for k in ('format', 'encrypted', 'checked', 'blocked_reason'):
                    if k in matched:
                        rec[k] = matched[k]
                out.append(rec)
            continue

        m = _HC_LINE.match(line)
        if not m:
            continue
        label, body = m.group(1), m.group(2)
        if _HC_FILES_START.match(body):
            by_label[label] = {'label': label}
            continue
        if cm := _HC_CHECKING_ARCHIVE.match(body):
            entry = by_label.setdefault(label, {'label': label})
            entry['checked'] = cm.group(1).strip()
            continue
        if am := _HC_ARCHIVE.match(body):
            entry = by_label.setdefault(label, {'label': label})
            entry['format'] = am.group(1).strip().lower()
            entry['encrypted'] = am.group(2).lower() == 'true'
            entry['compression'] = am.group(3).strip().lower()
            continue
        if fm := _HC_ARCHIVE_FILES.match(body):
            entry = by_label.setdefault(label, {'label': label})
            entry['files'] = [f.strip() for f in fm.group(1).split(',') if f.strip()]
            continue
        if _HC_VERIFIED_STORED.match(body):
            entry = by_label.pop(label, {'label': label})
            entry['status'] = 'verified_stored'
            finished.append(entry)
            continue
        if _HC_VERIFIED.match(body):
            entry = by_label.pop(label, {'label': label})
            entry['status'] = 'verified'
            finished.append(entry)
            continue
        if bm := _HC_BLOCKED.match(body):
            entry = by_label.pop(label, {'label': label})
            entry['status'] = 'blocked'
            entry['blocked_reason'] = bm.group(1).strip()
            finished.append(entry)
            continue
    return out


def archive_kind(visit, outcome=None):
    """Archive kind of one play (`plain`, `rar5`, `scrambled-rar5`, `rar4`, `scrambled-rar4`, `7z`, `.001`, `encrypted`, or `unknown`).

    Read from kept step lines (`play_check`, `unscramble`, `import_wait`, `played`, `play_failed`), v0.8.0 health-check
    archive inspection metadata (`visit['archive_checks']` or `visit['kf_text']`), AltMount imports, and outcome metadata.
    """
    visit, outcome, ref, steps, release = _visit_context(visit, outcome)
    unscrambles = _matching_steps(steps, ('unscramble',), release)
    play_checks = _matching_steps(steps, ('play_check',), release)
    failed_steps = _matching_steps(steps, ('play_failed',), release)
    played_steps = _matching_steps(steps, ('played',), release)
    import_steps = _matching_steps(steps, ('import_wait', 'upload'), release)
    last_unscramble = unscrambles[-1] if unscrambles else None
    unscrambled = bool(last_unscramble and last_unscramble.get('result') == 'unscrambled')
    scrambled_attempt = bool(
        last_unscramble
        and last_unscramble.get('result') in _SCRAMBLED_ATTEMPT_RESULTS
        and (parts := valid_ms(last_unscramble.get('parts'))) is not None
        and parts >= MIN_SCRAMBLED_PARTS
    )
    raw_checks = visit.get('archive_checks')
    if raw_checks is None and visit.get('kf_text'):
        raw_checks = archive_inspections(visit['kf_text'], ref)
    archive_checks = [c for c in (raw_checks or []) if isinstance(c, dict) and (ref is None or c.get('ref') in (None, ref))]
    matched_checks = ([c for c in archive_checks if c.get('title') is None or _same_title(c.get('title'), release)]
                      if release else archive_checks)

    # 1. Explicit metadata fields on steps, health-check archive inspections, or visit
    for item in (*unscrambles, *play_checks, *played_steps, *import_steps, *matched_checks, visit):
        if item.get('encrypted') is True:
            return 'encrypted'
        for key in ('archive_kind', 'archive', 'archive_format', 'format'):
            kind = _normalize_archive_kind(item.get(key), unscrambled=(unscrambled or scrambled_attempt))
            if kind:
                return kind

    # 2. Diagnostic reasons (play_failed, last unscramble why, health-check blocked reasons, matching check_misses, outcome why)
    reasons = [s.get('reason') for s in failed_steps if s.get('reason')]
    if last_unscramble and last_unscramble.get('why'):
        reasons.append(last_unscramble['why'])
    reasons += [c.get('blocked_reason') for c in matched_checks if c.get('blocked_reason')]
    for miss in outcome.get('check_misses') or []:
        if not release or _same_title(miss.get('release'), release):
            if miss.get('reason'):
                reasons.append(miss['reason'])
    if not release and outcome.get('why'):
        reasons.append(outcome['why'])
    if any(_ENCRYPTED_REASON.search(reason) for reason in reasons):
        return 'encrypted'

    # 3. Unscramble explicitly renamed a Scrambled RAR5 set
    if unscrambled:
        return 'scrambled-rar5'

    # 4. Other archive-specific failure/block reasons
    for reason in reasons:
        kind = _reason_archive_kind(reason)
        if kind:
            return kind

    # 5. Play-time check status: `verified` (or `video` on play_check) is a plain loose video file
    checked_statuses = [c.get('status') for c in (outcome.get('checked') or [])
                        if not release or _same_title(c.get('release'), release)]
    statuses = [s.get('status') for s in play_checks if s.get('status')] or [st for st in checked_statuses if st]
    if any(st == 'verified' for st in statuses) or any(s.get('video') for s in play_checks):
        return 'plain'

    # 6. Archive hints in release name, checked archive filename, or matching AltMount import names
    names = [release] if release else []
    names += [c.get('checked') for c in matched_checks if c.get('checked')]
    names += [s.get('title') for s in play_checks + unscrambles + failed_steps if s.get('title')]
    names += [i.get('name') for i in (visit.get('imports') or []) if isinstance(i, dict) and _import_matches(i, release) and i.get('name')]
    for name in names:
        kind = _name_archive_kind(name)
        if kind:
            return kind

    # 7. Unscramble attempted a number-named scrambled set (>= MIN_SCRAMBLED_PARTS) and stopped/errored
    if scrambled_attempt:
        return 'scrambled-rar5'

    # 8. Stored/verified archive with no more specific format signal (standard unscrambled RAR5 in v0.8.0)
    if any(st in ('verified_stored', 'verified_archive') for st in statuses):
        return 'rar5'

    return UNKNOWN_ARCHIVE


def reactor_ms(step):
    """The Yamata Reactor's own prepare inside a `play_check` line (from 0.9.0 on), without the NZB's download, which the
    line's `ms` holds too. The gate and the archive's reading go on at once, so the longer of them counts. None for a line
    that carries no such numbers: 0.8.0's check, a library hit, a failed one."""
    if valid_ms(step.get('gate_ms')) is None:
        return None
    parse, gate, archive, duration = (valid_ms(step.get(k)) or 0 for k in ('parse_ms', 'gate_ms', 'archive_ms', 'duration_ms'))
    return parse + max(gate, archive) + duration


def prepare_breakdown(visit, outcome=None):
    """Per-play Prepare / Unravel / Backend ms and archive kind (#1300). `altmount_ms` is the Backend's part, whichever it is:
    AltMount's up to 0.8.0, then the Yamata Reactor's, whose prepare happens in the Play-time check (reactor_ms, #1314).

    Reads kept step lines (`unscramble` -> `unravel_ms`; `upload`, `import_wait`, `first_byte` -> `altmount_ms`;
    total `prepare_ms` across preparing steps), falling back to `visit['imports']` and `visit['waited']` / `outcome['waited']`
    when prepare step lines are absent. Works on every play even when `visit['waited']` is None (fast starts <= 20 s).
    """
    visit, outcome, _, steps, release = _visit_context(visit, outcome)
    prep = _matching_steps(steps, PREPARE_STEPS, release)

    unravel_vals = [ms for s in prep if s.get('step') in UNRAVEL_STEPS and (ms := valid_ms(s.get('ms'))) is not None]
    unravel_ms = sum(unravel_vals) if unravel_vals else None

    import_waits = [s for s in prep if s.get('step') == 'import_wait']
    includes_upload = any(bool(s.get('includes_upload')) for s in import_waits)
    uploads = [] if includes_upload else [s for s in prep if s.get('step') == 'upload']
    first_bytes = [s for s in prep if s.get('step') == 'first_byte']
    altmount_vals = [ms for s in (uploads + import_waits + first_bytes) if (ms := valid_ms(s.get('ms'))) is not None]
    altmount_vals += [ms for s in _matching_steps(steps, ('play_check',), release) if (ms := reactor_ms(s)) is not None]
    altmount_ms = sum(altmount_vals) if altmount_vals else None

    waits = visit.get('waited') or outcome.get('waited') or []
    if altmount_ms is None:
        imports = [i for i in (visit.get('imports') or []) if isinstance(i, dict) and _import_matches(i, release)]
        imp_vals = [ms for i in imports if isinstance(i.get('seconds'), (int, float)) and not isinstance(i.get('seconds'), bool)
                    and (ms := valid_ms(i['seconds'] * 1000)) is not None]
        if imp_vals:
            altmount_ms = sum(imp_vals)
        else:
            am_secs = [s for what, s in waits if what == ALTMOUNT and isinstance(s, (int, float)) and not isinstance(s, bool)]
            if am_secs and (ms := valid_ms(sum(am_secs) * 1000)) is not None:
                altmount_ms = ms

    if unravel_ms is None:
        unr_secs = [s for what, s in waits if what == UNSCRAMBLE and isinstance(s, (int, float)) and not isinstance(s, bool)]
        if unr_secs and (ms := valid_ms(sum(unr_secs) * 1000)) is not None:
            unravel_ms = ms

    parts = [v for v in (unravel_ms, altmount_ms) if v is not None]
    prepare_ms = sum(parts) if parts else None
    return {
        'prepare_ms': prepare_ms,
        'unravel_ms': unravel_ms,
        'altmount_ms': altmount_ms,
        'archive_kind': archive_kind(visit, outcome),
    }

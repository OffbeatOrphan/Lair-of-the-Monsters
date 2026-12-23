"""The full check's own pieces (#271, spec #268, ADR 0010): the watch, the viewer's steps between plays, the replacement
draw of a hard-case title with nothing to play, the next episode and the search by name.

A full check (`brainrun.py check --full`) plays 12 new titles as the quick check plays a title (quickcheck.py judges
each, and writes report.md), and then watches each play for 60 s at about its bitrate with three seeks (30%, 65%, 90%);
between plays it browses as a viewer does. This module holds what it decides, with its I/O passed in (a read,
a clock, TMDB's `get`), so the tests can feed it anything. The rules: tools/brain/docs/rules.md, "How a title is
watched" and "How a full check browses".
"""
import os
import re
import statistics
import sys
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import checkkinds  # noqa: E402
import common  # noqa: E402
import draw  # noqa: E402
import quickcheck  # noqa: E402

# --------------------------------------------------------------------------- the watch

WATCH_S = 30  # seconds of video read from the start (rules.md, "How a title is watched")
SEEK_FRACTIONS = (0.30, 0.65, 0.90)  # three seeks across the file after the initial watch (#1009)
REWIND_SEEK_FRACTION = 0.30  # backward seek (90% -> 30%) after forward seeks to measure cache hit latency (#1300)
REWIND_SLOW_S = 2.5  # rewind seeks above this match seek_verdict 'slow'/'lagged' and are flagged in report.md (#1300)
AFTER_SKIP_S = 10  # seconds read after each seek (30 s start + 3 forward + 1 rewind x 10 s = 70 s total)
STALL_LIMIT_S = 10  # a read that brings nothing for this long is a freeze (rules.md, "How a title is watched")
CHUNK_S = 5  # seconds of video one read asks for
STOP_AFTER_S = 15  # a play the viewer stops early: seconds watched before another title is picked
LONG_FILM_S = 10 * 60  # scene 1 (#1009): 10-minute stress & lag scene
SECOND_FILM_S = 4 * 60  # scene 1 (#1009): 4-minute second film beside the long film
SECOND_FILM_SEEK_AT_S = 150  # scene 1 (#1009): seek to 50% at 2:30 into Film B (4:00 of Scene 1)
THIRD_FILM_S = 90  # scene 1 bonus: 90 s third overlapping film during contention
THIRD_FILM_DELAY_S = 45  # seconds into contention before starting the third film
LONG_PAUSE_S = 75  # scene 1 (#1009): 75 s pause past upstream idleLimit=60 s
LONG_BROWSE_COUNT = 3  # scene 1 (#1009): rapid browses during contention
BUFFER_START_S = 15.0  # scene 1 (#1009): simulated player buffer level at start / after seek / after pause
BUFFER_CAP_S = 30.0  # scene 1 (#1009): simulated player buffer capacity
BUFFER_WARN_S = 5.0  # scene 1 (#1009): warn when simulated buffer dips below this
BUSY_SEEK_WARN_S = 4.0  # scene 1 (#1009): warn when busy seek exceeds this
BUSY_SEEK_FAIL_S = 10.0  # scene 1 (#1009): fail when busy seek exceeds this
DIST_STOP_BEFORE_S = 30  # scene 2 (#1006): seconds watched before stopping the Distributor
DIST_RECOVERY_LIMIT_S = 30  # scene 2 (#1006): playback must move again within 30 s, else a fail
DIST_STOP_AFTER_S = 30  # scene 2 (#1006): seconds watched after recovery to confirm smooth playback
SLOW_WATCH = 2  # a watch that takes more than this many times its planned time is slow watching: a finding, no fail
LATE_STOP = 3  # a watch is stopped once it has taken this many times its planned time (rules.md, "How a title is watched")
RUNTIME_MIN = {'movie': 110, 'series': 45}  # a typical runtime: a file's size over it is about its bitrate


def bitrate(size, title_type):
    """About a file's bitrate in bytes a second: its size over a typical runtime of its type (a film's or an episode's),
    since nothing a check reads says the video's own length."""
    return size // (RUNTIME_MIN.get(title_type, RUNTIME_MIN['movie']) * 60)


def seek_verdict(seek_s):
    """Plain-word rating for how fast video resumed after a seek."""
    if seek_s is None:
        return None
    if seek_s <= 1.2:
        return 'instant'
    if seek_s <= 2.5:
        return 'fast'
    if seek_s <= 5.0:
        return 'slow'
    return 'lagged'


def _buf_state(buf_s):
    if buf_s <= 1.0:
        return 'buffering'
    if buf_s < BUFFER_WARN_S:
        return 'dipping'
    return 'smooth'


def _resolve_rewind(after_skip_s, seeks, rewind_seek):
    if after_skip_s <= 0 or rewind_seek is False:
        return None
    if rewind_seek is not None:
        return rewind_seek
    return REWIND_SEEK_FRACTION if seeks is None else None


def planned_watch_s(watch_s=WATCH_S, after_skip_s=AFTER_SKIP_S, seeks=None, rewind_seek=None):
    """Planned watch duration in seconds: initial watch plus forward seeks and optional backward rewind seek (#1300)."""
    base = max(0, watch_s)
    if after_skip_s <= 0:
        return base
    n_forward = len(SEEK_FRACTIONS) if seeks is None else len(seeks)
    has_rewind = _resolve_rewind(after_skip_s, seeks, rewind_seek) is not None
    return base + (n_forward + (1 if has_rewind else 0)) * after_skip_s


def watch(read, size, rate, clock, sleep, watch_s=WATCH_S, after_skip_s=AFTER_SKIP_S, stall_s=STALL_LIMIT_S,
          on_skip=None, on_seek=None, on_buffer=None, seeks=None, rewind_seek=None):
    """A viewer watching a video: `watch_s` seconds from the start, read CHUNK_S seconds at a time at about `rate` bytes
    a second (paced by `sleep`, as a player keeps pace), then seeks to each fraction in `seeks` (default SEEK_FRACTIONS:
    30%, 65%, 90%) and reads `after_skip_s` seconds at each (none when `after_skip_s == 0`), followed by one backward
    rewind seek (default REWIND_SEEK_FRACTION: 90% -> 30%, recording `rewind_seek_s`) when default seeks run or
    `rewind_seek` is given. `read(offset, length, timeout)` -> (ok, why) reads one range, not ok when it brought nothing
    for `stall_s` seconds (url_reader: the timeout bounds each wait for bytes, not the whole read) or went wrong;
    `clock()` gives seconds. A read that is not ok is a freeze, and the watch ends there; a steady stream slower than
    the bitrate is not (the watch only runs late), but a watch is stopped before a read that would start LATE_STOP times
    its planned time after it began."""
    chunk = max(1, rate * CHUNK_S)
    seek_points = (SEEK_FRACTIONS if seeks is None else tuple(seeks)) if after_skip_s > 0 else ()
    rewind_frac = _resolve_rewind(after_skip_s, seeks, rewind_seek)
    planned, began_watch = planned_watch_s(watch_s, after_skip_s, seeks=seeks, rewind_seek=rewind_seek), clock()
    late = []

    def phase(name, start, seconds, seek_pct=None, seek_label=None):
        began, at, offset, first_s = clock(), 0, start, None
        while at < seconds and offset < size:
            if clock() - began_watch >= LATE_STOP * planned:
                late.append(True)
                return at, None, first_s
            n = min(chunk, size - offset)
            t0 = clock()
            ok, why = read(offset, n, stall_s)
            dt = clock() - t0
            if first_s is None:
                first_s = round(dt, 3)
                if seek_pct is not None and on_seek:
                    extra = {'label': seek_label} if seek_label else {}
                    if ok:
                        on_seek({'state': 'resumed', 'pct': seek_pct, 'seek_s': first_s, 'verdict': seek_verdict(first_s), **extra})
                    else:
                        on_seek({'state': 'froze', 'pct': seek_pct, 'seek_s': first_s, 'why': why, **extra})
            if not ok:
                return at, {'phase': name, 'at_s': at, 'offset': offset, 'why': why}, first_s
            if on_buffer and dt > 0:
                read_mb_s = round((n / 1_048_576) / dt, 2)
                need_mb_s = round(rate / 1_048_576, 2) if rate else 0
                on_buffer({'read_mb_s': read_mb_s, 'need_mb_s': need_mb_s,
                           'ratio': round(read_mb_s / need_mb_s, 2) if need_mb_s > 0 else None,
                           'pct': round(min(100.0, (offset + n) * 100.0 / size), 1) if size else 0,
                           'phase': name})
            offset += n
            at += CHUNK_S
            ahead = at - (clock() - began)
            if ahead > 0:
                sleep(ahead)
        return at, None, first_s

    def ended(out):
        return dict(out, wall_s=round(clock() - began_watch, 1), planned_s=planned, stopped_late=bool(late))

    watched, freeze, _ = phase('watch', 0, watch_s)
    out = {'watched_s': watched, 'after_skip_s': None, 'freeze': freeze, 'seeks': [], 'rewind_seek_s': None}
    if freeze or late or (not seek_points and rewind_frac is None):
        return ended(out)
    if on_skip:
        on_skip()
    total_skip = 0
    for frac in seek_points:
        pct = int(round(frac * 100))
        if on_seek:
            on_seek({'state': 'started', 'pct': pct, 'at_s': watched + total_skip})
        got_s, freeze, first_s = phase('skip', int(size * frac), after_skip_s, seek_pct=pct)
        total_skip += got_s
        if not (late and got_s == 0 and first_s is None):
            out['seeks'].append({'pct': pct, 'watched_s': got_s, 'seek_s': first_s, 'verdict': seek_verdict(first_s)})
        if freeze:
            out['freeze'] = freeze
            break
        if late:
            break
    if not freeze and not late and rewind_frac is not None:
        pct = int(round(rewind_frac * 100))
        if on_seek:
            on_seek({'state': 'started', 'pct': pct, 'label': 'rewind', 'at_s': watched + total_skip})
        got_s, freeze, first_s = phase('skip', int(size * rewind_frac), after_skip_s, seek_pct=pct, seek_label='rewind')
        total_skip += got_s
        if not (late and got_s == 0 and first_s is None):
            out['seeks'].append({'pct': pct, 'watched_s': got_s, 'seek_s': first_s,
                                 'verdict': seek_verdict(first_s), 'rewind': True})
            if got_s > 0:
                out['rewind_seek_s'] = first_s
        if freeze:
            out['freeze'] = freeze
    out['after_skip_s'] = (total_skip or None) if late else total_skip
    return ended(out)


def watch_stress_scene(read, size, rate, clock, sleep, on_phase=None, on_skip=None, on_seek=None, on_buffer=None,
                       total_s=LONG_FILM_S, pause_s=None, stall_s=STALL_LIMIT_S):
    """Scene 1 (#1009): 10-minute stress & lag watch with 4 phases (scaled proportionally if `total_s != 600`):
      - 0:00–1:30 (90 s, 15%) baseline, quiet seek to 25% at 1:15 (75 s)
      - 1:30–5:30 (240 s, 40%) contention (`on_phase('contention')`), busy seek to 60% at 3:00 (90 s into contention)
      - 5:30–6:45 (75 s) pause (`on_phase('pause')`), sleep `pause_s` (past upstream idleLimit=60 s)
      - 6:45–10:00 (195 s, 32.5%) resume (`on_phase('resume')`), seek to 85% at 8:30 (105 s into resume)
    Tracks a simulated 30 s player buffer (start 15 s, cap 30 s, reset to 15 s after each seek and after pause).
    Fails on rebuffer (`buf_low <= 0`), read error/stall, or busy seek > BUSY_SEEK_FAIL_S."""
    chunk = max(1, rate * CHUNK_S)
    if total_s == LONG_FILM_S:
        baseline_s, contention_s, resume_s = 90, 240, 195
        pause_dur = LONG_PAUSE_S if pause_s is None else pause_s
        q_before, b_before, r_before = 75, 90, 105
    else:
        scale = total_s / float(LONG_FILM_S)
        baseline_s = max(CHUNK_S, int(round(total_s * 0.15 / CHUNK_S)) * CHUNK_S)
        contention_s = max(CHUNK_S, int(round(total_s * 0.40 / CHUNK_S)) * CHUNK_S)
        resume_s = max(CHUNK_S, int(round(total_s * 0.325 / CHUNK_S)) * CHUNK_S)
        pause_dur = max(0, round(LONG_PAUSE_S * scale)) if pause_s is None else pause_s

        def _split(dur, frac):
            if dur <= CHUNK_S:
                return 0
            return min(dur - CHUNK_S, max(CHUNK_S, int(round(dur * frac / CHUNK_S)) * CHUNK_S))

        q_before = _split(baseline_s, 75 / 90)
        b_before = _split(contention_s, 0.375)
        r_before = _split(resume_s, 105 / 195)

    planned = baseline_s + contention_s + pause_dur + resume_s
    began_watch = clock()
    offset = 0
    watched = 0
    buf = BUFFER_START_S
    min_buffer_s = BUFFER_START_S
    seek_times = {'quiet': None, 'busy': None, 'resume': None}
    seeks = []
    skip_called = False
    late = []

    def stream_segment(phase_name, seconds, seek_to=None, seek_label=None, scene_phase=None):
        nonlocal offset, watched, buf, min_buffer_s, skip_called
        seek_pct = int(round(seek_to * 100)) if seek_to is not None else None
        if seek_to is not None:
            if not skip_called and on_skip:
                skip_called = True
                on_skip()
            if on_seek:
                on_seek({'state': 'started', 'pct': seek_pct, 'label': seek_label, 'at_s': watched})
            offset = int(size * seek_to)
            buf = BUFFER_START_S
        began, at, first_chunk = clock(), 0, True
        while at < seconds and offset < size:
            if clock() - began_watch >= LATE_STOP * planned:
                late.append(True)
                return None
            n = min(chunk, size - offset)
            t0 = clock()
            ok, why = read(offset, n, stall_s)
            dt = clock() - t0
            if not ok:
                if first_chunk and seek_label and on_seek:
                    on_seek({'state': 'froze', 'pct': seek_pct, 'label': seek_label, 'seek_s': round(dt, 3), 'why': why})
                err_phase = 'busy_seek' if (first_chunk and seek_label == 'busy') else phase_name
                return {'phase': err_phase, 'at_s': watched, 'offset': offset, 'why': why}
            if first_chunk and seek_label:
                seek_times[seek_label] = round(dt, 3)
                verdict = seek_verdict(dt)
                seeks.append({'pct': seek_pct, 'label': seek_label, 'seek_s': round(dt, 3), 'verdict': verdict})
                if on_seek:
                    on_seek({'state': 'resumed', 'pct': seek_pct, 'label': seek_label, 'seek_s': round(dt, 3), 'verdict': verdict})
                if seek_label == 'busy' and dt > BUSY_SEEK_FAIL_S:
                    return {'phase': 'busy_seek', 'at_s': watched, 'offset': offset,
                            'why': f'busy seek took {dt:.2f} s (limit {BUSY_SEEK_FAIL_S:g} s)'}
            buf_low = buf - dt
            min_buffer_s = min(min_buffer_s, max(0.0, buf_low))
            buf_after = 0.0 if buf_low <= 0 else min(BUFFER_CAP_S, buf_low + CHUNK_S)
            if on_buffer:
                read_mb_s = round((n / 1_048_576) / max(dt, 0.001), 2)
                need_mb_s = round(rate / 1_048_576, 2) if rate else 0
                on_buffer({
                    'buf_s': round(max(0.0, buf_low), 1),
                    'buf_after_s': round(buf_after, 1),
                    'buf_cap_s': BUFFER_CAP_S,
                    'read_mb_s': read_mb_s,
                    'need_mb_s': need_mb_s,
                    'ratio': round(read_mb_s / need_mb_s, 2) if need_mb_s > 0 else None,
                    'pct': round(min(100.0, (offset + n) * 100.0 / size), 1) if size else 0,
                    'phase': scene_phase or phase_name,
                    'state': _buf_state(buf_low),
                    'watched_s': watched,
                    'planned_s': planned,
                })
            if buf_low <= 0:
                return {'phase': 'rebuffer', 'at_s': watched, 'offset': offset,
                        'why': f'buffer drained (read took {dt:.1f} s)'}
            buf = buf_after
            first_chunk = False
            offset += n
            at += CHUNK_S
            watched += CHUNK_S
            ahead = at - (clock() - began)
            if ahead > 0:
                sleep(ahead)
        return None

    def finish(freeze):
        qs, bs, rs = seek_times['quiet'], seek_times['busy'], seek_times['resume']
        min_buf = round(min_buffer_s, 1)
        lag_warnings = []
        if min_buf < BUFFER_WARN_S:
            lag_warnings.append(f'player buffer dipped to {min_buf:.1f} s (below {BUFFER_WARN_S:g} s)')
        if bs is not None and bs > BUSY_SEEK_WARN_S:
            lag_warnings.append(f'busy seek took {bs:.2f} s (above {BUSY_SEEK_WARN_S:g} s)')
        if qs is not None and bs is not None and qs > 0 and bs > 2.0 * qs and bs > 2.0:
            lag_warnings.append(f'busy seek ({bs:.2f} s) was more than 2x slower than quiet seek ({qs:.2f} s)')
        return {
            'watched_s': watched, 'after_skip_s': None, 'freeze': freeze, 'seeks': seeks,
            'wall_s': round(clock() - began_watch, 1), 'planned_s': planned, 'stopped_late': bool(late),
            'min_buffer_s': min_buf, 'quiet_seek_s': qs, 'busy_seek_s': bs,
            'resume_seek_s': rs, 'pause_s': pause_dur, 'lag_warnings': lag_warnings, 'stress': True,
        }

    # Phase 1: Baseline (0:00-1:30), quiet seek to 25% at 1:15
    if on_phase:
        on_phase('baseline')
    for phase_name, dur, seek_to, seek_label in (
        ('watch', q_before, None, None),
        ('skip', baseline_s - q_before, 0.25, 'quiet'),
    ):
        if dur > 0 or seek_to is not None:
            freeze = stream_segment(phase_name, dur, seek_to=seek_to, seek_label=seek_label, scene_phase='baseline')
            if freeze or late:
                return finish(freeze)

    # Phase 2: Contention (1:30-5:30), busy seek to 60% at 3:00
    if on_phase:
        on_phase('contention')
    for phase_name, dur, seek_to, seek_label in (
        ('watch', b_before, None, None),
        ('skip', contention_s - b_before, 0.60, 'busy'),
    ):
        if dur > 0 or seek_to is not None:
            freeze = stream_segment(phase_name, dur, seek_to=seek_to, seek_label=seek_label, scene_phase='contention')
            if freeze or late:
                return finish(freeze)

    # Phase 3: Pause (5:30-6:45, 75 s past upstream idleLimit=60 s)
    if on_phase:
        on_phase('pause')
    if pause_dur > 0:
        sleep(pause_dur)

    # Phase 4: Resume (6:45-10:00), seek to 85% at 8:30
    if on_phase:
        on_phase('resume')
    buf = BUFFER_START_S
    for phase_name, dur, seek_to, seek_label in (
        ('resume', r_before, None, None),
        ('resume', resume_s - r_before, 0.85, 'resume'),
    ):
        if dur > 0 or seek_to is not None:
            freeze = stream_segment(phase_name, dur, seek_to=seek_to, seek_label=seek_label, scene_phase='resume')
            if freeze or late:
                return finish(freeze)

    return finish(None)


def stress_summary(watch_result, peak=None, plan=None):
    """Plain-English summary of Scene 1's 10-minute stress & lag watch (#1009)."""
    w = watch_result or {}
    parts = []
    min_buf = w.get('min_buffer_s')
    if min_buf is not None:
        parts.append(f"Lowest buffer: {min_buf:.1f} s of {int(BUFFER_CAP_S)} s")
    qs, bs = w.get('quiet_seek_s'), w.get('busy_seek_s')
    if qs is not None or bs is not None:
        q_txt = f"{qs:.2f} s" if qs is not None else 'n/a'
        b_txt = f"{bs:.2f} s" if bs is not None else 'n/a'
        parts.append(f"Seek (quiet vs. busy): {q_txt} vs. {b_txt}")
    if peak is not None and plan is not None:
        parts.append(f"Peak: {peak} / {plan} connections")
    text = ' · '.join(parts)
    warnings = w.get('lag_warnings') or []
    if warnings:
        note = f"Warning: {'; '.join(warnings)}"
        text = f"{text} · {note}" if text else note
    return text


def watch_with_distributor_stop(read, size, rate, clock, sleep, stop_distributor,
                                before_s=DIST_STOP_BEFORE_S, limit_s=DIST_RECOVERY_LIMIT_S,
                                after_s=DIST_STOP_AFTER_S, stall_s=STALL_LIMIT_S):
    """Scene 2 (#1006): watches `before_s` seconds, stops the Distributor mid-film (`stop_distributor()`), then keeps
    reading from the same offset until bytes arrive again within `limit_s` seconds (else a fail), then watches `after_s`
    more seconds. Returns a watch dict with `recovered`, `recovery_s`, and `limit_s`."""
    chunk = max(1, rate * CHUNK_S)
    began_watch, offset, watched = clock(), 0, 0

    def stream_phase(name, seconds):
        nonlocal offset, watched
        began, at = clock(), 0
        while at < seconds and offset < size:
            n = min(chunk, size - offset)
            ok, why = read(offset, n, stall_s)
            if not ok:
                return {'phase': name, 'at_s': watched, 'offset': offset, 'why': why}
            offset += n
            at += CHUNK_S
            watched += CHUNK_S
            ahead = at - (clock() - began)
            if ahead > 0:
                sleep(ahead)
        return None

    freeze = stream_phase('watch', before_s)
    if freeze:
        return {'watched_s': watched, 'after_skip_s': None, 'freeze': freeze,
                'wall_s': round(clock() - began_watch, 1), 'planned_s': before_s + after_s, 'stopped_late': False,
                'recovered': False, 'recovery_s': None, 'limit_s': limit_s}

    stop_distributor()
    t_stop = clock()
    recovered, recovery_s, last_why = False, None, 'no answer'
    while clock() - t_stop < limit_s and offset < size:
        rem = max(1, min(stall_s, limit_s - (clock() - t_stop)))
        n = min(chunk, size - offset)
        ok, why = read(offset, n, rem)
        if ok:
            recovery_s = round(clock() - t_stop, 2)
            recovered = True
            offset += n
            watched += CHUNK_S
            break
        last_why = why or 'no bytes'
        left = limit_s - (clock() - t_stop)
        if left > 0:
            sleep(min(1, left))

    if not recovered:
        freeze = {'phase': 'recovery', 'at_s': watched, 'offset': offset,
                  'why': f'did not resume within {limit_s} s after Distributor stop ({last_why})'}
        return {'watched_s': watched, 'after_skip_s': None, 'freeze': freeze,
                'wall_s': round(clock() - began_watch, 1), 'planned_s': before_s + after_s, 'stopped_late': False,
                'recovered': False, 'recovery_s': None, 'limit_s': limit_s}

    freeze = stream_phase('after_recovery', after_s)
    return {'watched_s': watched, 'after_skip_s': None, 'freeze': freeze,
            'wall_s': round(clock() - began_watch, 1), 'planned_s': before_s + after_s, 'stopped_late': False,
            'recovered': True, 'recovery_s': recovery_s, 'limit_s': limit_s}


def url_reader(url, get=None):
    """The watch's `read` of a played video's address: one ranged read of the whole range (`get`, common.get by
    default, whose timeout bounds each wait for bytes: urlopen's socket timeout). Not ok, with why, when it brought no
    bytes for the timeout (`no bytes in 10 s`), on another error, a read shorter than asked, or a video that
    says why nothing plays (common.NOTICES)."""
    def read(offset, length, timeout):
        st, h, body, _ = (get or common.get)(url, f'{offset}-{offset + length - 1}', timeout=timeout, limit=0)
        if st is None:
            error = h.get('error') or 'network error'
            return False, f'no bytes in {timeout} s' if 'timed out' in error else error[:120]
        if st not in (200, 206):
            return False, f'HTTP {st}'
        if common.total_size(st, h) in common.NOTICES:
            return False, common.NOTICES[common.total_size(st, h)]
        if len(body) < length:
            return False, f'{len(body)} of {length} bytes'
        return True, None
    return read



# --------------------------------------------------------------------------- the titles and the viewer's steps

# The 12 titles' kinds (draw.KINDS): 4 popular, 8 rare/older/hard with one of each hard search kind, 6 of them episodes (#1009).
FULL_KINDS = {'popular-film': 2, 'popular-episode': 2, 'rare-film': 2, 'rare-episode': 2,
              'foreign': 1, 'anime': 1, 'remake': 1, 'daily': 1}
HARD_KINDS = ('foreign', 'anime', 'remake', 'daily')  # a hard case with nothing to play is replaced by one of its kind
REPLACE_TRIES = 2  # replacements drawn for one hard-case title at most, before its nothing to play stands
NEXT_EPISODES = 2  # TV plays followed by a play of their next episode
BROWSED, SEARCHED, STOPPED = 2, 1, 1  # extra titles whose list is opened and left, found by name, or played and stopped
EXTRA_KINDS = {'popular-film': 2, 'popular-episode': 2}  # the extra titles' kinds: BROWSED + SEARCHED + STOPPED (4)
BROWSE_PAUSES_REGULAR = (1, 1, 1, 1, 1, 1, 3, 3, 3, 3, 5, 5)  # realistic Browse pause mix across 12 titles (#1009)
WATCHED, STOPPED_EARLY = 'watched', 'stopped early'  # how a play is watched: in full with seeks, or stopped early
LONG_FILM, SECOND_FILM, THIRD_FILM = 'long film', 'second film', 'third film'  # scene 1 (#1006, #1009, 3-way bonus)
DIST_STOPPED, OLD_LIST = 'distributor stopped', 'old list'  # scenes 2 and 3 (#1006)
SCENE_ROLES = (LONG_FILM, SECOND_FILM, THIRD_FILM, DIST_STOPPED, OLD_LIST)
SCENE_PAUSES = {LONG_FILM: 3, SECOND_FILM: 1, THIRD_FILM: 2, DIST_STOPPED: 1, OLD_LIST: 0}  # Browse pauses for scenes (#1009)
SCENE_PLAYED = 5  # long film, second film, third film, distributor stopped, old list
SCENE_REPLACE_TRIES = 2  # replacements drawn for a scene title with nothing to play
SCENE_RELIST = 1  # the old-list scene searches its title a second time when pressed after forgetting
FULL_CHECK = checkkinds.FULL  # the check's kind (meta.json, the report's name)
NEXT_EPISODE = 'next episode'  # a next-episode play's role (GLOSSARY "Next-episode play"), apart from fresh plays
# The titles a full check may ask the indexers for at most, for the allowance (quickcheck.need): the 12, the 4 extras,
# the 2 next episodes, every hard-case replacement (8), and the 3 scenes after them (4 played, 3 browsed, 8 replacements, 1 relist) = 42.
ALLOWANCE_TITLES = (sum(FULL_KINDS.values()) + sum(EXTRA_KINDS.values()) + NEXT_EPISODES
                    + len(HARD_KINDS) * REPLACE_TRIES
                    + SCENE_PLAYED + LONG_BROWSE_COUNT + SCENE_PLAYED * SCENE_REPLACE_TRIES + SCENE_RELIST)
# A full check's downloads, charged per title (owner's pick, 2026-12-02; was 10, the owner's pick of 2026-11-30): the
# Walk grabs about 2.3 NZBs a play (#250: 182 over 80 plays), so 36 titles at 5 is 180, under the 450 + 100 a day; the
# quick check and a Drill-down keep 30.
DOWNLOAD_PER_TITLE = 5


def viewer_plan(titles, extras, rng):
    """The full check's steps, a viewer's evening: each drawn title played once and watched (`play`, in a random order,
    with shuffled BROWSE_PAUSES_REGULAR as `pause_s`), NEXT_EPISODES of the TV plays followed by their next episode
    (`next`, `after` the title, `pause_s`: 0), and the extra titles: BROWSED whose list is opened and left (`browse`,
    its Head start begun and stopped by the next list), SEARCHED found by name first (`search`), and STOPPED played and
    stopped early (`stop`, `pause_s`: 1), each just before a play, so another title is picked right after a stop. Steps
    are dicts: {'do', 'title' or 'after', 'watch' and 'pause_s' for a play}."""
    order = list(titles)
    rng.shuffle(order)
    tv = [t for t in order if t[0] == 'series']
    nexts = {t[1] for t in rng.sample(tv, min(NEXT_EPISODES, len(tv)))}
    extras = list(extras)
    rng.shuffle(extras)
    roles = ['stop'] * STOPPED + ['browse'] * BROWSED + ['search'] * SEARCHED
    before = dict(zip(rng.sample(range(len(order)), min(len(extras), len(order))), zip(roles, extras)))
    n = len(order)
    pauses = (list(BROWSE_PAUSES_REGULAR) * ((n // len(BROWSE_PAUSES_REGULAR)) + 1))[:n]
    rng.shuffle(pauses)
    steps = []
    for i, title in enumerate(order):
        if i in before:
            do, extra = before[i]
            extra_fields = {'watch': STOPPED_EARLY, 'pause_s': 1} if do == 'stop' else {}
            steps.append({'do': do, 'title': extra, **extra_fields})
        steps.append({'do': 'play', 'title': title, 'watch': WATCHED, 'pause_s': pauses[i]})
        if title[1] in nexts:
            steps.append({'do': 'next', 'after': title, 'watch': WATCHED, 'pause_s': 0})
    return steps


def replacement(outcome, tries):
    """The kind of title to draw in place of a played title (`outcome`, quickcheck.judge's), or None: a hard case
    (HARD_KINDS) with nothing to play is replaced by another of its kind, REPLACE_TRIES times at most (`tries` drawn
    already). A fail is never replaced: hard cases are never set up to fail, and never hidden either."""
    if outcome.get('outcome') == quickcheck.NOTHING and outcome.get('kind') in HARD_KINDS and tries < REPLACE_TRIES:
        return outcome['kind']
    return None


def name_of(title):
    """The name a viewer types for a title: a film's label, an episode's show."""
    m = quickcheck.EPISODE_LABEL.match(title[2]) if title[0] == 'series' else None
    return m.group(1) if m else title[2]


def next_episode(get, title, today):
    """The episode after a TV title ([type, id, label, kind, date]), as a viewer watching on picks it: the next of its
    season, else the next season's first, once aired by `today`; None when there is none or TMDB does not know the
    show. `get(path)` -> (status, JSON), as pool.tmdb_getter gives it."""
    show, season, episode = title[1].split(':')
    status, found = get(f'/find/{show}?external_source=imdb_id')
    hits = (found or {}).get('tv_results') or [] if status == 200 else []
    if not hits:
        return None
    for s, e in ((int(season), int(episode) + 1), (int(season) + 1, 1)):
        status, ep = get(f"/tv/{hits[0]['id']}/season/{s}/episode/{e}")
        if status == 200 and ep and ep.get('air_date'):
            if ep['air_date'] > today:
                return None
            return ['series', f'{show}:{s}:{e}', f'{name_of(title)} S{s:02d}E{e:02d}', title[3], ep['air_date']]
    return None


def found_by_name(get, title):
    """A viewer's search by name: TMDB's search for the title's name (an episode's show), and the top hit opened, as a
    viewer opens the first result. {'name', 'title' (the hit's, an episode's same season and episode), 'same' (whether
    it is the drawn title)}, or None when the name finds nothing with an IMDb ID."""
    name, what = name_of(title), 'movie' if title[0] == 'movie' else 'tv'
    status, found = get(f'/search/{what}?' + urllib.parse.urlencode({'query': name}))
    hits = (found or {}).get('results') if status == 200 else None
    if not hits:
        return None
    status, ids = get(f"/{what}/{hits[0]['id']}/external_ids")
    imdb = (ids or {}).get('imdb_id') if status == 200 else None
    if not imdb or not re.fullmatch(r'tt\d+', imdb):
        return None
    tid = imdb + (title[1][len(title[1].split(':')[0]):] if title[0] == 'series' else '')
    return {'name': name, 'title': [title[0], tid, title[2], title[3], title[4]], 'same': tid == title[1]}


WATCH_MODES = {
    WATCHED: {},
    STOPPED_EARLY: {'watch_s': STOP_AFTER_S, 'after_skip_s': 0},
    LONG_FILM: {'watch_s': LONG_FILM_S, 'after_skip_s': 0},
    SECOND_FILM: {'watch_s': SECOND_FILM_SEEK_AT_S, 'after_skip_s': SECOND_FILM_S - SECOND_FILM_SEEK_AT_S, 'seeks': (0.50,)},
    THIRD_FILM: {'watch_s': 45, 'after_skip_s': THIRD_FILM_S - 45, 'seeks': (0.40,)},
}


# What KaijuFlow's log says of a browsed title's Head start once the next list was asked for (src/play/playEntry.ts:
# headStart writes `[<session key>] Head start: ...`, listAsked `[<session key>] Head start stopped: ...`, and a Walk
# that ends, on its own or stopped, its summary `[<session key>]   3 checked · ...`, or `No eligible candidates`, or
# `Error:`).
HEAD_STOPPED, HEAD_LEFT_RUNNING, HEAD_NOT_BEGUN, HEAD_ENDED = 'stopped', 'left running', 'not begun', 'ended on its own'
HEAD_LINE = re.compile(r'\[([^\]\s]*)\] (?:(Head start)( stopped)?:|\s*\d+ checked · |No eligible candidates|Error:)')


def head_start(kf_text, kind, vid):
    """A browsed title's Head start in KaijuFlow's log (`kf_text`, from its list request on, read after the next list
    request): HEAD_STOPPED, HEAD_ENDED (its Walk ended before the next list: no stop needed), HEAD_LEFT_RUNNING (begun,
    and neither stopped nor ended: a finding) or HEAD_NOT_BEGUN. Its session key ends with the title's
    `:<type>:<imdb id>:<season>:<episode>` (src/play/playContext.ts, sessionKeyOf)."""
    tail = common.session_key_title_part(kind, vid)
    seen = {'stopped' if m.group(3) else 'begun' if m.group(2) else 'ended'
            for m in HEAD_LINE.finditer(kf_text) if m.group(1).endswith(tail)}
    if 'begun' not in seen:
        return HEAD_NOT_BEGUN
    return HEAD_STOPPED if 'stopped' in seen else HEAD_ENDED if 'ended' in seen else HEAD_LEFT_RUNNING


def watched_press(play, stream, title_type, mode, read=url_reader, clock=None, sleep=None, started=None,
                  on_skip=None, on_phase=None, on_seek=None, on_buffer=None):
    """A press of Best (`play`, common.play_stream's result for `stream`) then watched as `mode` says (WATCHED: the
    whole watch with its seeks; STOPPED_EARLY: STOP_AFTER_S seconds, no seek; LONG_FILM: 10-minute stress & lag scene),
    when it gave video: the press's result with the watch's in 'watch'. A press with no video is not watched.
    `started()` is called as the watch starts (#496: the check's progress line)."""
    if not mode or not play.get('plays') or not play.get('size'):
        return play
    if started:
        started()
    clk, slp = clock or time.monotonic, sleep or time.sleep
    if mode == LONG_FILM:
        got = watch_stress_scene(read(stream['url']), play['size'], bitrate(play['size'], title_type), clk, slp,
                                 on_phase=on_phase, on_skip=on_skip, on_seek=on_seek, on_buffer=on_buffer)
    else:
        got = watch(read(stream['url']), play['size'], bitrate(play['size'], title_type), clk, slp,
                    on_skip=on_skip, on_seek=on_seek, on_buffer=on_buffer, **WATCH_MODES[mode])
    return {**play, 'watch': got}


# --------------------------------------------------------------------------- the report

def viewer_text(step):
    """One viewer step in words, for the log line and the report."""
    if step['do'] == 'next':
        if step.get('skipped'):
            return f"no next episode after {step['label']} was played: {step['skipped']}"
        if step.get('error'):
            return f"no next episode after {step['label']} was looked up: {step['error']}"
        return f"no next episode after {step['label']} has aired"
    if step['do'] == 'search' and not step.get('found'):
        return f"searched for {step['label']} by name: " + (step.get('error') or 'TMDB found nothing')
    listed = (f"its list had {step.get('sources')} Sources in {step.get('list_s')} s" if step.get('list_status') == 200
              else f"its list did not come ({step.get('note') or 'HTTP %s' % step.get('list_status')})")
    listed += HEAD_TEXT.get(step.get('head_start'), '')
    if step['do'] == 'search':
        hit = '' if step.get('same') else f" (the top hit was {step['found']}, not {step['id']})"
        return f"searched for \"{step['name']}\" by name and opened the top hit{hit}: {listed}"
    return f"opened {step['label']} and left it: {listed}"


HEAD_TEXT = {HEAD_STOPPED: '; its Head start stopped at the next list',
             HEAD_LEFT_RUNNING: '; its Head start began and the next list did not stop it',
             HEAD_ENDED: '; its Head start ended on its own before the next list',
             HEAD_NOT_BEGUN: '; no Head start began'}


def rewind_seek_stats(outcomes):
    """Aggregate stats over watched outcomes that recorded `rewind_seek_s` (90% -> 30%): count, median/min/max,
    verdict of the median, and slow/lagged plays (`rewind_seek_s > REWIND_SLOW_S`). None when none recorded."""
    pairs = [(o.get('label') or '?', float(o['watch']['rewind_seek_s']))
             for o in outcomes or []
             if (o.get('watch') or {}).get('rewind_seek_s') is not None]
    if not pairs:
        return None
    times = [s for _, s in pairs]
    med = round(statistics.median(times), 3)
    slow = [(label, s, seek_verdict(s)) for label, s in pairs if s > REWIND_SLOW_S]
    return {'count': len(times), 'median_s': med, 'min_s': round(min(times), 3), 'max_s': round(max(times), 3),
            'verdict': seek_verdict(med), 'slow': slow}


def rewind_seek_line(outcomes):
    """Plain-English summary of backward rewind seek (90% -> 30%) latencies across watched plays."""
    stats = rewind_seek_stats(outcomes)
    if not stats:
        return 'Rewind seek (90% -> 30%): none recorded.'
    n = stats['count']
    plays_word = 'play' if n == 1 else 'plays'
    return (f"Rewind seek (90% -> 30%): median {stats['median_s']:.2f} s "
            f"(min {stats['min_s']:.2f} s, max {stats['max_s']:.2f} s, {stats['verdict']}) across {n} {plays_word}.")


WARM_LIBRARY_HIT = 'library-hit'
WARM_COLD_REIMPORT = 'cold-reimport'
WARM_UNKNOWN = 'unknown'
WARM_FAILED = 'failed'
WARM_SKIPPED = 'skipped'
# Matches primary library hit lines (`📚 Library hit — ...`, `✅ Resolved via library in ...s`, `library-hit`),
# while excluding `Backup ready (library hit, ...)` and `Library hit deferred`.
PRIMARY_LIBRARY_HIT_RE = re.compile(r'(?:Library hit\s*[—:-]|Resolved via library|\blibrary-hit\b)', re.IGNORECASE)


def pick_warm_replay_title(visits):
    """Picks one already-played title from earlier in the check for Scene 3's warm post-restart replay (#1300):
    prefers a clean base title (`role` is None, played without freeze or cap cut), falling back to any clean
    earlier played visit; None when no earlier title played."""
    def _playable(v):
        if v.get('cut_by_limit'):
            return False
        play = v.get('play') or {}
        if not play.get('plays'):
            return False
        watch_info = play.get('watch') or {}
        return not watch_info.get('freeze')

    for prefer_base in (True, False):
        for v in visits or []:
            if prefer_base and v.get('role') is not None:
                continue
            if _playable(v) and v.get('title'):
                return list(v['title'])
    return None


def warm_replay_mode(kf_text, steps, played=True):
    """Classifies Scene 3's warm post-restart replay from Codename: Kaiju logs and step lines (#1300):
    `library-hit` when primary resolution hit the persisted library, `cold-reimport` when it re-imported/prepared
    without a library hit, `unknown` when logs and steps are empty, or `failed` when no video played."""
    if not played:
        return WARM_FAILED
    text = kf_text or ''
    step_list = list(steps or [])
    hit_by_log = bool(PRIMARY_LIBRARY_HIT_RE.search(text))
    hit_by_step = any(
        (s.get('step') in ('library_hit', 'library-hit') and s.get('ok', True) is not False)
        or s.get('via') == 'library'
        or s.get('library_hit') is True
        for s in step_list
    )
    if hit_by_log or hit_by_step:
        return WARM_LIBRARY_HIT
    if step_list or text.strip():
        return WARM_COLD_REIMPORT
    return WARM_UNKNOWN


def warm_replay_text(warm_replay):
    """Plain-English summary of Scene 3's warm post-restart replay for report.md (#1300)."""
    wr = warm_replay or {}
    fb = f"{wr['first_byte_s']:.2f} s" if wr.get('first_byte_s') is not None else 'n/a'
    if wr.get('ok'):
        return f"{wr.get('title') or '?'}: {wr.get('mode') or WARM_UNKNOWN}, first byte {fb} (pass)"
    who = f"{wr['title']}: " if wr.get('title') else ''
    why = wr.get('why') or 'failed'
    fb_part = f" (first byte {fb})" if wr.get('first_byte_s') is not None else ''
    return f"{who}FAIL — {why}{fb_part}"


def report_lines(check, outcomes):
    """The full check's sections of report.md (quickcheck.render_report adds them): the watch and its freezes, the
    next-episode plays on their own line, apart from fresh plays' typical speed, the viewer between plays and the
    hard-case titles replaced."""
    watched = [o for o in outcomes if o.get('watch')]
    frozen = [o for o in watched if o['watch'].get('freeze')]
    stopped = [o for o in watched if o.get('role') == STOPPED_EARLY]
    seeks_str = ', '.join(f'{int(round(f * 100))}%' for f in SEEK_FRACTIONS)
    rewind_pct = int(round(REWIND_SEEK_FRACTION * 100))
    lines = [f'## Watching ({WATCH_S} s from the start at about the bitrate, then seeks to {seeks_str} and rewind to '
             f'{rewind_pct}% for {AFTER_SKIP_S} s each; a read with nothing for {STALL_LIMIT_S} s is a freeze)', '',
             f"{len(watched) - len(stopped)} plays watched; {len(stopped)} stopped early after {STOP_AFTER_S} s, as a viewer "
             'who picks another title.',
             rewind_seek_line(outcomes)]
    rewind_stats = rewind_seek_stats(outcomes)
    if rewind_stats and rewind_stats['slow']:
        lines += [f"- {label}: rewind seek (90% -> {rewind_pct}%) took {s:.2f} s ({verdict})."
                  for label, s, verdict in rewind_stats['slow']]
    lines += [f"- {o['label']}: {quickcheck.freeze_text(o['watch']['freeze'])}." for o in frozen] or [
        'None: no video froze or broke on the skip.']
    lines += ['', f'## Slow watching (a watch that took more than {SLOW_WATCH} times its planned time: a viewer would have '
              f'sat through buffering; stopped at {LATE_STOP} times; not a fail)', '']
    lines += [slow_watching_text(o) for o in watched if slow_watching(o['watch'])] or [
        'None: every watch kept about its planned time.']
    lines += ['', '## Next-episode plays (part warm: apart from the typical title to video)', '', next_episode_line(outcomes)]
    lines += ['', '## The viewer between plays', '']
    lines += [f"- {viewer_text(step)}." for step in check.get('viewer') or []] or ['None.']
    lines += ['', "## Head starts left running (a browsed title's, not stopped by the next list)", '']
    lines += [f"- {step['label']}: its Head start began and the next list did not stop it."
              for step in check.get('viewer') or [] if step.get('head_start') == HEAD_LEFT_RUNNING] or [
        "None: every browsed title's Head start stopped at the next list, or ended on its own before it."]
    lines += ['', '## Hard cases replaced (nothing to play, another title of the kind drawn)', '']
    lines += [f"- {r['label']} ({r['kind']}): nothing to play; " + (f"replaced by {r['by']}." if r.get('by') else
                                                                     f"no other title of the kind: {r['why']}")
              for r in check.get('replaced') or []] or ['None.']
    lines += [f'- {t[2]} (daily) aired {t[4]}: no new daily show had an episode of the last {draw.DAILY_DAYS[1]} days, so an older one '
              'was drawn.' for t in check.get('titles') or [] if draw.is_old_daily(t, check['started'][:10])]
    if check.get('scenes'):
        lines += ['', f'## Scenes after the {sum(FULL_KINDS.values())} titles', '']
        for sc in check['scenes']:
            status = 'pass' if sc.get('ok') else 'FAIL'
            detail = sc.get('summary') or sc.get('why') or ''
            lines.append(f"- **{sc['name']}** ({status}): {detail}")
            if sc.get('simulated'):
                lines.append(f"  - Note: {sc['simulated']}")
            if sc.get('warm_replay'):
                lines.append(f"  - Warm restart replay: {warm_replay_text(sc['warm_replay'])}")
    return lines


def slow_watching(watched):
    """True when a watch (`watch`'s) took more than SLOW_WATCH times its planned time, or was stopped at LATE_STOP."""
    return bool(watched.get('stopped_late')) or (watched.get('wall_s') or 0) > SLOW_WATCH * (watched.get('planned_s') or 0) > 0


def slow_watching_text(o):
    """One slow watch in the report: its time against its plan, and its stop."""
    w = o['watch']
    stop = (f"; stopped at {LATE_STOP} times its planned time, after {w['watched_s']} s of video" if w.get('stopped_late')
            else '')
    return f"- {o['label']}: watched in {w['wall_s']:g} s, {w['planned_s']} s planned{stop}."


def next_episode_line(outcomes):
    """The next-episode plays' title to video in one line (GLOSSARY "Next-episode play"), apart from fresh plays."""
    mine = [o for o in outcomes if o.get('role') == NEXT_EPISODE]
    times = [o['title_to_video'] for o in mine if o['outcome'] == quickcheck.PLAYED and o['title_to_video'] is not None]
    if not mine:
        return 'None played.'
    if not times:
        return f"None of {len(mine)} gave the right video."
    return (f"{statistics.median(times):.2f} s (median of {len(times)} next-episode plays with the right video, of "
            f"{len(mine)}).")

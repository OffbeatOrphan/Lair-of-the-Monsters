"""The full check's own pieces (#271, spec #268, ADR 0010): the watch, the viewer's steps between plays, the replacement
draw of a hard-case title with nothing to play, the next episode and the search by name.

A full check (`brainrun.py check --full`) plays 20 new titles as the quick check plays a title (quickcheck.py judges
each, and writes report.md), and then watches each play for a few minutes at about its bitrate with one skip into the
middle; between plays it browses as a viewer does. This module holds what it decides, with its I/O passed in (a read,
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

WATCH_S = 120  # seconds of video read from the start (rules.md, "How a title is watched")
AFTER_SKIP_S = 30  # seconds read after the skip into the middle
STALL_LIMIT_S = 10  # a read that brings nothing for this long is a freeze (rules.md, "How a title is watched")
CHUNK_S = 5  # seconds of video one read asks for
STOP_AFTER_S = 15  # a play the viewer stops early: seconds watched before another title is picked
LONG_FILM_S = 20 * 60  # scene 1 (#1006): 20-minute film watched while browsing and playing a second film
SECOND_FILM_S = 3 * 60  # scene 1 (#1006): 3-minute second film beside the long film
LONG_BROWSE_COUNT = 2  # scene 1 (#1006): titles browsed during the long film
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


def watch(read, size, rate, clock, sleep, watch_s=WATCH_S, after_skip_s=AFTER_SKIP_S, stall_s=STALL_LIMIT_S, on_skip=None):
    """A viewer watching a video: `watch_s` seconds from the start, read CHUNK_S seconds at a time at about `rate` bytes
    a second (paced by `sleep`, as a player keeps pace), then one skip into the middle and `after_skip_s` seconds from
    there (none when 0). `read(offset, length, timeout)` -> (ok, why) reads one range, not ok when it brought nothing for
    `stall_s` seconds (url_reader: the timeout bounds each wait for bytes, not the whole read) or went wrong; `clock()`
    gives seconds. A read that is not ok is a freeze, and the watch ends there; a steady stream slower than the bitrate
    is not (the watch only runs late), but a watch is stopped before a read that would start LATE_STOP times its planned
    time (`watch_s` + `after_skip_s`) after it began: {'watched_s', 'after_skip_s' (None without a skip, or a freeze or
    a stop before it), 'freeze': None or {'phase': 'watch' | 'skip', 'at_s' (seconds into the phase), 'offset', 'why'},
    'wall_s' (the watch's own time), 'planned_s', 'stopped_late'}."""
    chunk = max(1, rate * CHUNK_S)
    planned, began_watch = watch_s + after_skip_s, clock()
    late = []

    def phase(name, start, seconds):
        began, at, offset = clock(), 0, start
        while at < seconds and offset < size:
            if clock() - began_watch >= LATE_STOP * planned:
                late.append(True)
                return at, None
            n = min(chunk, size - offset)
            ok, why = read(offset, n, stall_s)
            if not ok:
                return at, {'phase': name, 'at_s': at, 'offset': offset, 'why': why}
            offset += n
            at += CHUNK_S
            ahead = at - (clock() - began)
            if ahead > 0:
                sleep(ahead)
        return at, None

    def ended(out):
        return dict(out, wall_s=round(clock() - began_watch, 1), planned_s=planned, stopped_late=bool(late))

    watched, freeze = phase('watch', 0, watch_s)
    out = {'watched_s': watched, 'after_skip_s': None, 'freeze': freeze}
    if freeze or late or not after_skip_s:
        return ended(out)
    if on_skip:
        on_skip()
    out['after_skip_s'], out['freeze'] = phase('skip', size // 2, after_skip_s)
    if late:
        out['after_skip_s'] = out['after_skip_s'] or None  # stopped before a read after the skip: no skip watched
    return ended(out)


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
    bytes for the timeout (`no bytes in 10 s`), on another error, a read shorter than asked, or KaijuFlow's failure
    video."""
    def read(offset, length, timeout):
        st, h, body, _ = (get or common.get)(url, f'{offset}-{offset + length - 1}', timeout=timeout, limit=0)
        if st is None:
            error = h.get('error') or 'network error'
            return False, f'no bytes in {timeout} s' if 'timed out' in error else error[:120]
        if st not in (200, 206):
            return False, f'HTTP {st}'
        if common.total_size(st, h) == common.FAILURE_SIZE:
            return False, 'failure video'
        if len(body) < length:
            return False, f'{len(body)} of {length} bytes'
        return True, None
    return read



# --------------------------------------------------------------------------- the titles and the viewer's steps

# The 20 titles' kinds (draw.KINDS): 10 popular, 10 rare or older with one of each hard search kind, 10 of them episodes.
FULL_KINDS = {'popular-film': 5, 'popular-episode': 5, 'rare-film': 3, 'rare-episode': 3,
              'foreign': 1, 'anime': 1, 'remake': 1, 'daily': 1}
HARD_KINDS = ('foreign', 'anime', 'remake', 'daily')  # a hard case with nothing to play is replaced by one of its kind
REPLACE_TRIES = 2  # replacements drawn for one hard-case title at most, before its nothing to play stands
NEXT_EPISODES = 3  # TV plays followed by a play of their next episode
BROWSED, SEARCHED, STOPPED = 2, 1, 2  # extra titles whose list is opened and left, found by name, or played and stopped
EXTRA_KINDS = {'popular-film': 3, 'popular-episode': 2}  # the extra titles' kinds: BROWSED + SEARCHED + STOPPED
WATCHED, STOPPED_EARLY = 'watched', 'stopped early'  # how a play is watched: in full with a skip, or stopped early
LONG_FILM, SECOND_FILM = 'long film', 'second film'  # scene 1 (#1006)
DIST_STOPPED, OLD_LIST = 'distributor stopped', 'old list'  # scenes 2 and 3 (#1006)
SCENE_ROLES = (LONG_FILM, SECOND_FILM, DIST_STOPPED, OLD_LIST)
SCENE_PLAYED = 4  # long film, second film, distributor stopped, old list
SCENE_REPLACE_TRIES = 2  # replacements drawn for a scene title with nothing to play
SCENE_RELIST = 1  # the old-list scene searches its title a second time when pressed after forgetting
FULL_CHECK = checkkinds.FULL  # the check's kind (meta.json, the report's name)
NEXT_EPISODE = 'next episode'  # a next-episode play's role (GLOSSARY "Next-episode play"), apart from fresh plays
# The titles a full check may ask the indexers for at most, for the allowance (quickcheck.need): the 20, the extras,
# the next episodes, every hard-case replacement, and the 3 scenes after them (4 played, 2 browsed, replacements, relist).
ALLOWANCE_TITLES = (sum(FULL_KINDS.values()) + sum(EXTRA_KINDS.values()) + NEXT_EPISODES
                    + len(HARD_KINDS) * REPLACE_TRIES
                    + SCENE_PLAYED + LONG_BROWSE_COUNT + SCENE_PLAYED * SCENE_REPLACE_TRIES + SCENE_RELIST)
# A full check's downloads, charged per title (owner's pick, 2026-12-02; was 10, the owner's pick of 2026-11-30): the
# Walk grabs about 2.3 NZBs a play (#250: 182 over 80 plays), so 36 titles at 5 is 180, under the 450 + 100 a day; the
# quick check and a Drill-down keep 30.
DOWNLOAD_PER_TITLE = 5


def viewer_plan(titles, extras, rng):
    """The full check's steps, a viewer's evening: each drawn title played once and watched (`play`, in a random order),
    NEXT_EPISODES of the TV plays followed by their next episode (`next`, `after` the title), and the extra titles:
    BROWSED whose list is opened and left (`browse`, its Head start begun and stopped by the next list), SEARCHED found
    by name first (`search`), and STOPPED played and stopped early (`stop`), each just before a play, so another title
    is picked right after a stop. Steps are dicts: {'do', 'title' or 'after', 'watch' for a play}."""
    order = list(titles)
    rng.shuffle(order)
    tv = [t for t in order if t[0] == 'series']
    nexts = {t[1] for t in rng.sample(tv, min(NEXT_EPISODES, len(tv)))}
    extras = list(extras)
    rng.shuffle(extras)
    roles = ['stop'] * STOPPED + ['browse'] * BROWSED + ['search'] * SEARCHED
    before = dict(zip(rng.sample(range(len(order)), min(len(extras), len(order))), zip(roles, extras)))
    steps = []
    for i, title in enumerate(order):
        if i in before:
            do, extra = before[i]
            steps.append({'do': do, 'title': extra, **({'watch': STOPPED_EARLY} if do == 'stop' else {})})
        steps.append({'do': 'play', 'title': title, 'watch': WATCHED})
        if title[1] in nexts:
            steps.append({'do': 'next', 'after': title, 'watch': WATCHED})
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
    SECOND_FILM: {'watch_s': SECOND_FILM_S, 'after_skip_s': 0},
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


def watched_press(play, stream, title_type, mode, read=url_reader, clock=None, sleep=None, started=None, on_skip=None):
    """A press of Best (`play`, common.play_stream's result for `stream`) then watched as `mode` says (WATCHED: the
    whole watch with its skip; STOPPED_EARLY: STOP_AFTER_S seconds, no skip), when it gave video: the press's result
    with the watch's in 'watch'. A press with no video is not watched. `started()` is called as the watch starts (#496:
    the check's progress line)."""
    if not mode or not play.get('plays') or not play.get('size'):
        return play
    if started:
        started()
    got = watch(read(stream['url']), play['size'], bitrate(play['size'], title_type), clock or time.monotonic,
                sleep or time.sleep, on_skip=on_skip, **WATCH_MODES[mode])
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


def report_lines(check, outcomes):
    """The full check's sections of report.md (quickcheck.render_report adds them): the watch and its freezes, the
    next-episode plays on their own line, apart from fresh plays' typical speed, the viewer between plays and the
    hard-case titles replaced."""
    watched = [o for o in outcomes if o.get('watch')]
    frozen = [o for o in watched if o['watch'].get('freeze')]
    stopped = [o for o in watched if o.get('role') == STOPPED_EARLY]
    lines = [f'## Watching ({WATCH_S} s from the start at about the bitrate, then a skip into the middle and {AFTER_SKIP_S} s '
             f'more; a read with nothing for {STALL_LIMIT_S} s is a freeze)', '',
             f"{len(watched) - len(stopped)} plays watched; {len(stopped)} stopped early after {STOP_AFTER_S} s, as a viewer "
             'who picks another title.']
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
        lines += ['', '## Scenes after the 20 titles', '']
        for sc in check['scenes']:
            status = 'pass' if sc.get('ok') else 'FAIL'
            detail = sc.get('summary') or sc.get('why') or ''
            lines.append(f"- **{sc['name']}** ({status}): {detail}")
            if sc.get('simulated'):
                lines.append(f"  - Note: {sc['simulated']}")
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

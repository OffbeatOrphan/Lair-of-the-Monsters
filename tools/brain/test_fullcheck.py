"""Tests for the full check (#271, spec #268): the watch and its freeze detection, the viewer's steps between plays, the
replacement draw of a hard-case title with nothing to play, the next episode and the search by name, and the check's
run through brainrun.quick_check_command in a fake world (test_quickcheck.CheckWorld, with a watch and a viewer).
    python3 -I -m unittest discover -s tools/brain -p 'test_fullcheck.py'
"""
import contextlib
import io
import json
import os
import random
import unittest

from unittest import mock

import brainreport as br
import brainrun
import common
import pool
import fullcheck as fc
import quickcheck as qc
from test_quickcheck import CheckWorld, check_cfg, read, visit
from test_settings import make_copies, tempdir

MB = 1_000_000


class Clock:
    """A clock that moves only when a read takes time or the watch sleeps."""

    def __init__(self):
        self.t, self.sleeps = 0.0, []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def reader(clock, took=0.5, bad=None):
    """read(offset, length, timeout) that takes `took` seconds; `bad(offset)` gives (seconds, why) for a read that goes
    wrong (why None: it only took that long)."""
    reads = []

    def read(offset, length, timeout):
        reads.append((offset, length, timeout))
        spent, why = (bad(offset) if bad else None) or (took, None)
        clock.t += min(spent, timeout)
        if spent > timeout:
            return False, f'no bytes in {timeout} s'
        return why is None, why
    read.reads = reads
    return read


class WatchTest(unittest.TestCase):
    def test_a_watch_reads_at_about_the_bitrate_for_its_minutes_then_skips_into_the_middle(self):
        clock = Clock()
        read = reader(clock)
        got = fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep)
        self.assertIsNone(got['freeze'])
        self.assertEqual((got['watched_s'], got['after_skip_s']), (fc.WATCH_S, fc.AFTER_SKIP_S))
        chunk = fc.CHUNK_S * MB
        offsets = [r[0] for r in read.reads]
        before = fc.WATCH_S // fc.CHUNK_S
        self.assertEqual(offsets[:before], [i * chunk for i in range(before)])  # from the start, one chunk after another
        self.assertEqual(offsets[before], 2000 * MB)  # the skip: the middle of the file
        self.assertEqual(len(offsets), before + fc.AFTER_SKIP_S // fc.CHUNK_S)
        self.assertTrue(all(r[1] == chunk and r[2] == fc.STALL_LIMIT_S for r in read.reads))
        # paced like a player: the whole watch takes its minutes, not the time of the reads alone
        self.assertAlmostEqual(clock.t, fc.WATCH_S + fc.AFTER_SKIP_S, delta=1)

    def test_a_read_that_stalls_past_the_limit_is_a_freeze_at_its_second(self):
        clock = Clock()
        stall_at = 10 * fc.CHUNK_S * MB
        read = reader(clock, bad=lambda off: (fc.STALL_LIMIT_S + 5, None) if off == stall_at else None)
        got = fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep)
        self.assertEqual(got['freeze'], {'phase': 'watch', 'at_s': 10 * fc.CHUNK_S, 'offset': stall_at,
                                         'why': f'no bytes in {fc.STALL_LIMIT_S} s'})
        self.assertIsNone(got['after_skip_s'])

    def test_a_slow_read_under_the_limit_is_no_freeze(self):
        clock = Clock()
        read = reader(clock, bad=lambda off: (fc.STALL_LIMIT_S - 1, None) if off == 0 else None)
        self.assertIsNone(fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep)['freeze'])

    def test_a_steady_but_slow_stream_is_no_freeze(self):
        # every read brings bytes all along but takes longer than the limit in all: below the bitrate, never stalled
        clock = Clock()

        def read(offset, length, timeout):
            clock.t += timeout + 5
            return True, None
        got = fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep)
        self.assertIsNone(got['freeze'])
        self.assertEqual((got['watched_s'], got['after_skip_s']), (fc.WATCH_S, fc.AFTER_SKIP_S))

    def test_a_read_that_errors_after_the_skip_is_a_freeze_on_the_skip(self):
        clock = Clock()
        read = reader(clock, bad=lambda off: (0.1, 'HTTP 500') if off >= 2000 * MB else None)
        got = fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep)
        self.assertEqual(got['freeze'], {'phase': 'skip', 'at_s': 0, 'offset': 2000 * MB, 'why': 'HTTP 500'})
        self.assertEqual(got['watched_s'], fc.WATCH_S)

    def test_a_play_stopped_early_reads_its_seconds_and_does_not_skip(self):
        clock = Clock()
        read = reader(clock)
        got = fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep, watch_s=fc.STOP_AFTER_S, after_skip_s=0)
        self.assertEqual((got['watched_s'], got['after_skip_s'], got['freeze']), (fc.STOP_AFTER_S, None, None))
        self.assertTrue(all(r[0] < 2000 * MB for r in read.reads))

    def test_a_short_file_is_read_to_its_end_and_no_further(self):
        clock = Clock()
        read = reader(clock)
        got = fc.watch(read, 10 * MB, 1 * MB, clock, clock.sleep)
        self.assertIsNone(got['freeze'])
        self.assertTrue(all(off + n <= 10 * MB for off, n, _ in read.reads))

    def test_a_watch_records_its_wall_time_and_its_planned_time(self):
        clock = Clock()
        got = fc.watch(reader(clock), 4000 * MB, 1 * MB, clock, clock.sleep)
        self.assertEqual((got['planned_s'], got['stopped_late']), (fc.WATCH_S + fc.AFTER_SKIP_S, False))
        self.assertAlmostEqual(got['wall_s'], fc.WATCH_S + fc.AFTER_SKIP_S, delta=1)
        stopped = fc.watch(reader(clock), 4000 * MB, 1 * MB, clock, clock.sleep, watch_s=fc.STOP_AFTER_S, after_skip_s=0)
        self.assertEqual(stopped['planned_s'], fc.STOP_AFTER_S)

    def test_a_watch_is_stopped_at_three_times_its_planned_time_and_marked_so_and_no_freeze(self):
        # bytes come all along (no stall), 5 s of video every 25 s: a fifth of the bitrate
        clock = Clock()

        def read(offset, length, timeout):
            clock.t += 25
            return True, None
        got = fc.watch(read, 4000 * MB, 1 * MB, clock, clock.sleep)
        planned = fc.WATCH_S + fc.AFTER_SKIP_S
        self.assertEqual((got['stopped_late'], got['freeze'], got['after_skip_s']), (True, None, None))
        self.assertEqual(got['wall_s'], fc.LATE_STOP * planned)  # stopped at the first read that would start past it
        self.assertEqual(got['watched_s'], fc.LATE_STOP * planned // 25 * fc.CHUNK_S)

    def test_the_bitrate_is_the_size_over_a_typical_runtime_of_its_type(self):
        self.assertEqual(fc.bitrate(6600 * MB, 'movie'), 6600 * MB // (fc.RUNTIME_MIN['movie'] * 60))
        self.assertEqual(fc.bitrate(2700 * MB, 'series'), 2700 * MB // (fc.RUNTIME_MIN['series'] * 60))


class UrlReaderTest(unittest.TestCase):
    """The watch's read of the played video's address: a ranged read through common.get."""

    def read_with(self, answer):
        asked = []

        def get(url, rng=None, timeout=None, limit=None):
            asked.append((url, rng, timeout, limit))
            return answer
        return fc.url_reader('http://kf/play/x', get), asked

    def test_a_ranged_read_of_the_whole_chunk_is_ok(self):
        read, asked = self.read_with((206, {'Content-Range': 'bytes 100-199/4000'}, b'x' * 100, {'ready': 0.1}))
        self.assertEqual(read(100, 100, 10), (True, None))
        self.assertEqual(asked, [('http://kf/play/x', '100-199', 10, 0)])

    def test_a_read_that_brought_nothing_for_the_timeout_is_said_so(self):
        # urlopen's timeout bounds each wait for bytes, so a timeout is a read that brought nothing for that long
        for error in ('timed out', '<urlopen error timed out>'):
            read, _ = self.read_with((None, {'error': error}, b'', {'ready': 10}))
            self.assertEqual(read(100, 100, 10), (False, 'no bytes in 10 s'))

    def test_an_error_a_short_read_or_the_failure_video_is_not(self):
        for answer, why in (((500, {}, b'', {'ready': 0.1}), 'HTTP 500'),
                            ((None, {'error': 'Connection refused'}, b'', {'ready': 0.1}), 'Connection refused'),
                            ((206, {'Content-Range': 'bytes 100-199/4000'}, b'x' * 40, {'ready': 0.1}), '40 of 100 bytes'),
                            ((206, {'Content-Range': f'bytes 100-199/{common.FAILURE_SIZE}'}, b'x' * 100, {'ready': 0.1}),
                             'failure video')):
            read, _ = self.read_with(answer)
            self.assertEqual(read(100, 100, 10), (False, why))


FROZEN = {'watched_s': 40, 'after_skip_s': None, 'freeze': {'phase': 'watch', 'at_s': 40, 'offset': 9, 'why': 'HTTP 500'}}


class FrozenPlayTest(unittest.TestCase):
    """quickcheck.judge on a watched play (the full check's): video that freezes or breaks on a skip is a fail."""

    def judged(self, watched, passed=True):
        v = visit(title=['movie', 'tt0000001', 'A Film', 'popular-film', '2020-05-01'], steps=[{'step': 'play_check', 'title': 'A.Film.2020.1080p', 'ok': passed, 'status': 'verified'},
                         {'step': 'played', 'title': 'A.Film.2020.1080p'}])
        v['play']['watch'] = watched
        return qc.judge(v)

    def test_video_that_froze_while_watched_is_a_fail_and_a_check_miss_of_the_source_that_passed(self):
        o = self.judged(FROZEN)
        self.assertEqual(o['outcome'], qc.FAIL)
        self.assertEqual(o['why'], 'the video froze 40 s into the watch: HTTP 500')
        self.assertEqual(o['check_misses'], [{'release': 'A.Film.2020.1080p', 'reason': 'its video froze 40 s into the watch: HTTP 500',
                                              'froze': 'froze 40 s into the watch: HTTP 500'}])

    def test_a_break_on_the_skip_is_said_so(self):
        o = self.judged({**FROZEN, 'after_skip_s': 0, 'freeze': {**FROZEN['freeze'], 'phase': 'skip', 'at_s': 0}})
        self.assertEqual(o['why'], 'the video broke on the skip into the middle: HTTP 500')

    def test_a_freeze_of_a_source_the_check_did_not_pass_is_no_check_miss(self):
        self.assertEqual(self.judged(FROZEN, passed=False)['check_misses'], [])

    def test_a_watch_with_no_freeze_is_played(self):
        o = self.judged({'watched_s': 120, 'after_skip_s': 30, 'freeze': None})
        self.assertEqual((o['outcome'], o['watch']['watched_s']), (qc.PLAYED, 120))


def drawn(kinds, start=1):
    """Titles as the draw gives them, for `kinds` ({kind: count}): films and episodes by the kind's type."""
    import draw
    out, n = [], start
    for kind, count in kinds.items():
        for _ in range(count):
            if draw.KINDS[kind].title_type == 'movie':
                out.append(['movie', f'tt{n:07d}', f'Film {n}', kind, '2020-01-01'])
            else:
                out.append(['series', f'tt{n:07d}:1:2', f'Show {n} S01E02', kind, '2020-01-08'])
            n += 1
    return out


class ViewerPlanTest(unittest.TestCase):
    def setUp(self):
        self.titles, self.extras = drawn(fc.FULL_KINDS), drawn(fc.EXTRA_KINDS, start=100)

    def plan(self, seed=1):
        return fc.viewer_plan(self.titles, self.extras, random.Random(seed))

    def test_twenty_titles_half_popular_half_rare_about_half_episodes_with_every_hard_kind(self):
        self.assertEqual(len(self.titles), 20)
        self.assertEqual(sum(n for k, n in fc.FULL_KINDS.items() if k.startswith('popular')), 10)
        self.assertEqual(sum(1 for t in self.titles if t[0] == 'series'), 10)
        self.assertTrue(set(fc.HARD_KINDS) <= set(fc.FULL_KINDS))

    def test_every_drawn_title_is_played_once_and_watched(self):
        for seed in range(20):
            plays = [s for s in self.plan(seed) if s['do'] == 'play']
            self.assertEqual(sorted(s['title'][1] for s in plays), sorted(t[1] for t in self.titles))
            self.assertTrue(all(s['watch'] == fc.WATCHED for s in plays))

    def test_next_episodes_follow_tv_plays(self):
        for seed in range(20):
            steps = self.plan(seed)
            nexts = [i for i, s in enumerate(steps) if s['do'] == 'next']
            self.assertEqual(len(nexts), fc.NEXT_EPISODES)
            for i in nexts:
                self.assertEqual(steps[i - 1]['do'], 'play')
                self.assertEqual(steps[i]['after'], steps[i - 1]['title'])
                self.assertEqual(steps[i]['after'][0], 'series')

    def test_the_extra_titles_are_browsed_searched_or_stopped_early_and_each_stop_is_followed_by_another_title(self):
        for seed in range(20):
            steps = self.plan(seed)
            by = {}
            for s in steps:
                by.setdefault(s['do'], []).append(s)
            self.assertEqual((len(by['browse']), len(by['search']), len(by['stop'])), (fc.BROWSED, fc.SEARCHED, fc.STOPPED))
            extra = sorted(s['title'][1] for k in ('browse', 'search', 'stop') for s in by[k])
            self.assertEqual(extra, sorted(t[1] for t in self.extras))
            self.assertTrue(all(s['watch'] == fc.STOPPED_EARLY for s in by['stop']))
            for i, s in enumerate(steps):
                if s['do'] == 'stop':
                    self.assertEqual(steps[i + 1]['do'], 'play')

    def test_the_plan_is_drawn_at_random(self):
        self.assertNotEqual([s['title'][1] for s in self.plan(1) if 'title' in s],
                            [s['title'][1] for s in self.plan(2) if 'title' in s])


class ReplacementTest(unittest.TestCase):
    def outcome(self, kind, outcome=qc.NOTHING):
        return {'kind': kind, 'outcome': outcome}

    def test_a_hard_case_with_nothing_to_play_is_replaced_by_one_of_its_kind_a_few_times_at_most(self):
        for kind in fc.HARD_KINDS:
            self.assertEqual(fc.replacement(self.outcome(kind), 0), kind)
        self.assertEqual(fc.replacement(self.outcome('anime'), fc.REPLACE_TRIES - 1), 'anime')
        self.assertIsNone(fc.replacement(self.outcome('anime'), fc.REPLACE_TRIES))

    def test_a_fail_or_a_play_or_a_title_of_another_kind_is_never_replaced(self):
        self.assertIsNone(fc.replacement(self.outcome('anime', qc.FAIL), 0))  # never set up to fail, nor hidden
        self.assertIsNone(fc.replacement(self.outcome('anime', qc.PLAYED), 0))
        self.assertIsNone(fc.replacement(self.outcome('rare-film'), 0))


def tmdb(answers):
    """get(path) -> (status, JSON) from {path without its query, or with it: JSON}; 404 for any other."""
    asked = []

    def get(path):
        asked.append(path)
        for key in (path, path.split('?')[0]):
            if key in answers:
                return 200, answers[key]
        return 404, None
    get.asked = asked
    return get


SHOW = ['series', 'tt0903747:1:6', 'Breaking Bad S01E06', 'rare-episode', '2008-03-02']


class NextEpisodeTest(unittest.TestCase):
    FIND = {'/find/tt0903747': {'tv_results': [{'id': 1396, 'name': 'Breaking Bad'}]}}

    def test_the_next_episode_of_the_season(self):
        get = tmdb({**self.FIND, '/tv/1396/season/1/episode/7': {'air_date': '2008-03-09'}})
        self.assertEqual(fc.next_episode(get, SHOW, '2026-11-30'),
                         ['series', 'tt0903747:1:7', 'Breaking Bad S01E07', 'rare-episode', '2008-03-09'])

    def test_after_a_seasons_last_episode_the_next_seasons_first(self):
        get = tmdb({**self.FIND, '/tv/1396/season/2/episode/1': {'air_date': '2009-03-08'}})
        self.assertEqual(fc.next_episode(get, SHOW, '2026-11-30')[1:3], ['tt0903747:2:1', 'Breaking Bad S02E01'])

    def test_none_when_the_next_has_not_aired_or_tmdb_does_not_know_the_show(self):
        get = tmdb({**self.FIND, '/tv/1396/season/1/episode/7': {'air_date': '2027-01-01'}})
        self.assertIsNone(fc.next_episode(get, SHOW, '2026-11-30'))
        self.assertIsNone(fc.next_episode(tmdb({}), SHOW, '2026-11-30'))


class RealNextEpisodeTest(unittest.TestCase):
    """RealIO's next episode, with TMDB faked: the episode found is written to the ledger before it is played, as a
    drawn title is (rules.md, "New titles every time")."""

    def test_the_next_episode_is_written_to_the_ledger_with_its_check(self):
        import draw
        ledger = os.path.join(tempdir(self), 'titles-played.json')
        real = brainrun.RealIO(dict(test_dir=tempdir(self), user_id='u', ledger=ledger))
        get = tmdb({**NextEpisodeTest.FIND, '/tv/1396/season/1/episode/7': {'air_date': '2008-03-09'}})
        with mock.patch.object(pool, 'tmdb_getter', return_value=get):
            got = real.next_episode(SHOW, 'full check 2026-11-25T100000Z-full-check')
        self.assertEqual(got[1], 'tt0903747:1:7')
        self.assertEqual([(e['id'], e['check']) for e in draw.read_ledger(ledger)],
                         [('tt0903747:1:7', 'full check 2026-11-25T100000Z-full-check')])

    def test_in_a_check_the_show_is_already_in_the_ledger_so_its_next_episode_adds_no_entry(self):
        import draw
        ledger = os.path.join(tempdir(self), 'titles-played.json')
        draw.add_to_ledger(ledger, [SHOW], 'full check x', '2026-11-25T10:00:00')  # the drawn episode, before it played
        real = brainrun.RealIO(dict(test_dir=tempdir(self), user_id='u', ledger=ledger))
        get = tmdb({**NextEpisodeTest.FIND, '/tv/1396/season/1/episode/7': {'air_date': '2008-03-09'}})
        with mock.patch.object(pool, 'tmdb_getter', return_value=get):
            self.assertEqual(real.next_episode(SHOW, 'full check x')[1], 'tt0903747:1:7')
        self.assertEqual([e['id'] for e in draw.read_ledger(ledger)], [SHOW[1]])

    def test_no_episode_writes_nothing(self):
        ledger = os.path.join(tempdir(self), 'titles-played.json')
        real = brainrun.RealIO(dict(test_dir=tempdir(self), user_id='u', ledger=ledger))
        with mock.patch.object(pool, 'tmdb_getter', return_value=tmdb({})):
            self.assertIsNone(real.next_episode(SHOW, 'full check x'))
        self.assertFalse(os.path.exists(ledger))


class HeadStartTest(unittest.TestCase):
    """fullcheck.head_start on KaijuFlow's own lines (src/play/playEntry.ts), as `docker logs --timestamps` gives them."""
    BEGAN = "2026-11-30T10:00:00.1Z ▶️ Play entry [{}] Head start: checking its Sources before a press"
    STOPPED = "2026-11-30T10:00:03.2Z ▶️ Play entry [{}] Head start stopped: a newer list request [k:movie:tt9::] has it"

    def test_a_head_start_begun_and_stopped_by_the_next_list(self):
        key = 'abc123:series:tt0903747:1:6'
        text = '\n'.join([self.BEGAN.format(key), self.STOPPED.format(key)])
        self.assertEqual(fc.head_start(text, 'series', 'tt0903747:1:6'), fc.HEAD_STOPPED)

    def test_one_begun_and_never_stopped_is_left_running(self):
        text = '\n'.join([self.BEGAN.format('abc123:movie:tt0113277::'), self.STOPPED.format('abc123:movie:tt01132770::')])
        self.assertEqual(fc.head_start(text, 'movie', 'tt0113277'), fc.HEAD_LEFT_RUNNING)  # another title's stop

    def test_one_whose_walk_ended_on_its_own_before_the_next_list_is_not_left_running(self):
        key = 'abc123:movie:tt0113277::'
        for ended in ('2026-11-30T10:00:02.0Z ▶️ Play entry [{}]   3 checked · 1 healthy · 2 dead · 0 skipped · '
                      '1 grabbed · 1.9s', '2026-11-30T10:00:02.0Z ▶️ Play entry [{}] No eligible candidates'):
            text = '\n'.join([self.BEGAN.format(key), ended.format(key)])
            self.assertEqual(fc.head_start(text, 'movie', 'tt0113277'), fc.HEAD_ENDED)
        # a Walk the next list stopped writes its summary too: stopped it is
        text = '\n'.join([self.BEGAN.format(key), self.STOPPED.format(key), ended.format(key)])
        self.assertEqual(fc.head_start(text, 'movie', 'tt0113277'), fc.HEAD_STOPPED)

    def test_none_begun(self):
        self.assertEqual(fc.head_start(self.BEGAN.format('abc123:series:tt0903747:1:7'), 'series', 'tt0903747:1:6'),
                         fc.HEAD_NOT_BEGUN)


class SearchByNameTest(unittest.TestCase):
    def test_a_film_is_found_by_its_name_and_the_top_hits_id_is_opened(self):
        get = tmdb({'/search/movie?query=Heat': {'results': [{'id': 949, 'title': 'Heat'}, {'id': 5, 'title': 'Heat'}]},
                    '/movie/949/external_ids': {'imdb_id': 'tt0113277'}})
        got = fc.found_by_name(get, ['movie', 'tt0113277', 'Heat', 'popular-film', '1995-12-15'])
        self.assertEqual(got, {'name': 'Heat', 'title': ['movie', 'tt0113277', 'Heat', 'popular-film', '1995-12-15'],
                               'same': True})

    def test_an_episode_is_found_by_its_shows_name_and_another_top_hit_is_said(self):
        get = tmdb({'/search/tv?query=Breaking+Bad': {'results': [{'id': 7, 'name': 'Breaking Bad'}]},
                    '/tv/7/external_ids': {'imdb_id': 'tt9999999'}})
        got = fc.found_by_name(get, SHOW)
        self.assertEqual((got['name'], got['title'][1], got['same']), ('Breaking Bad', 'tt9999999:1:6', False))

    def test_none_when_the_name_finds_nothing(self):
        self.assertIsNone(fc.found_by_name(tmdb({'/search/movie?query=Heat': {'results': []}}),
                                           ['movie', 'tt0113277', 'Heat', 'popular-film', '1995-12-15']))


# --------------------------------------------------------------------------- the check's run, in a fake world

TITLES, EXTRAS = drawn(fc.FULL_KINDS), drawn(fc.EXTRA_KINDS, start=100)
DAILY = next(t for t in TITLES if t[3] == 'daily')


class FullWorld(CheckWorld):
    """The quick check's fake world (test_quickcheck.CheckWorld) with what a full check adds: a watch after a press that
    gave video (`watches` maps a title's id to the watch it gives; by default the whole watch, no freeze), a list opened
    and left, a search by name, the next episode and replacement draws (`replacements`: {kind: [titles]})."""

    def __init__(self, plays=None, watches=None, replacements=None, seed=7, left_running=(),
                 dist_recovery_s=4.5, dist_fail=False, old_list_relist=True):
        self.replacements = {k: [list(t) for t in v] for k, v in (replacements or {}).items()}
        spare = [t for ts in self.replacements.values() for t in ts]
        super().__init__(plays=plays, drawn=TITLES + EXTRAS + spare)
        self.watches, self.seed = watches or {}, seed
        self.dist_recovery_s, self.dist_fail, self.old_list_relist = dist_recovery_s, dist_fail, old_list_relist
        self._scene_seq = 900
        self._scene_plays = plays or {}
        # KaijuFlow's Head start of a list asked for and left: begun by the list, stopped by the next list request
        # (src/play/playEntry.ts, headStart and listAsked), unless its title is in `left_running`
        self.heads, self.left_running = [], set(left_running)

    def list_asked(self, kind, vid, browsed=False):
        imdb, season, episode = (vid.split(':') + ['', ''])[:3]
        key = f'mk:{kind}:{imdb}:{season}:{episode}'
        t = br.iso(self.clock)
        for vid_, key_ in self.heads:
            if vid_ not in self.left_running:
                self.log.append(f"{t} ▶️ Play entry [{key_}] Head start stopped: a newer list request [{key}] has it")
        self.heads = [(vid, key)] if browsed else []  # a played title's session is a play (claimSession): not a Head start's
        self.log.append(f"{t} ▶️ Play entry [{key}] Head start: checking its Sources before a press")

    def draw_titles(self, check, kinds):
        self.calls.append(('draw', check.split(' ')[0], dict(kinds)))
        if kinds == fc.FULL_KINDS:
            return [list(t) for t in TITLES]
        if kinds == fc.EXTRA_KINDS:
            return [list(t) for t in EXTRAS]
        (kind, _), = kinds.items()
        if self.replacements.get(kind):
            return [self.replacements[kind].pop(0)]
        self._scene_seq += 1
        n = self._scene_seq
        t = ['movie', f'tt{n:07d}', f'Scene Film {n}', kind, '2021-06-01']
        if t[1] not in self.plays:
            self.plays[t[1]] = self._scene_plays.get(t[1], f'Scene.Film.{n}.2021.1080p.WEB')
        return [t]

    def check_visit(self, kind, vid, pause_s, watch=None, step=None):
        self.list_asked(kind, vid)
        got = super().check_visit(kind, vid, pause_s, step)
        if watch and (got.get('play') or {}).get('plays'):
            if step:  # as RealIO.check_visit tells it (fullcheck.watched_press's `started`)
                step(brainrun.VISIT_STEPS['watch'])
            self.calls.append(('watch', vid, watch))
            if watch == fc.LONG_FILM:
                self.takes(fc.LONG_FILM_S)
                w = {'watched_s': fc.LONG_FILM_S, 'after_skip_s': None, 'freeze': None}
            elif watch == fc.SECOND_FILM:
                self.takes(fc.SECOND_FILM_S)
                w = {'watched_s': fc.SECOND_FILM_S, 'after_skip_s': None, 'freeze': None}
            else:
                full = watch == fc.WATCHED
                self.takes(fc.WATCH_S + fc.AFTER_SKIP_S if full else fc.STOP_AFTER_S)
                w = {'watched_s': fc.WATCH_S if full else fc.STOP_AFTER_S,
                     'after_skip_s': fc.AFTER_SKIP_S if full else None, 'freeze': None}
            got['play']['watch'] = self.watches.get(vid) or w
        return got

    def stop_distributor(self):
        self.calls.append(('stop-distributor',))
        t = br.iso(self.clock)
        self.emit_log(f'{t} 🧭 Distributor: stopped by SIGKILL')
        if not self.dist_fail:
            self.takes(self.dist_recovery_s)
            self.emit_log(f'{br.iso(self.clock)} 🧭 Distributor: ready')

    def check_visit_distributor_stop(self, kind, vid, pause_s, stop_distributor, step=None):
        self.list_asked(kind, vid)
        got = super().check_visit(kind, vid, pause_s, step)
        if (got.get('play') or {}).get('plays'):
            if step:
                step(brainrun.VISIT_STEPS['watch'])
            self.calls.append(('watch-dist-stop', vid))
            self.takes(fc.DIST_STOP_BEFORE_S)
            stop_distributor()
            if self.dist_fail:
                self.takes(fc.DIST_RECOVERY_LIMIT_S)
                got['play']['watch'] = {
                    'watched_s': fc.DIST_STOP_BEFORE_S, 'after_skip_s': None,
                    'recovered': False, 'recovery_s': None, 'limit_s': fc.DIST_RECOVERY_LIMIT_S,
                    'freeze': {'phase': 'recovery', 'at_s': fc.DIST_STOP_BEFORE_S, 'offset': 10,
                               'why': f'did not resume within {fc.DIST_RECOVERY_LIMIT_S} s after Distributor stop (HTTP 500)'},
                }
            else:
                self.takes(fc.DIST_STOP_AFTER_S)
                got['play']['watch'] = {
                    'watched_s': fc.DIST_STOP_BEFORE_S + fc.CHUNK_S + fc.DIST_STOP_AFTER_S,
                    'after_skip_s': None, 'recovered': True, 'recovery_s': self.dist_recovery_s,
                    'limit_s': fc.DIST_RECOVERY_LIMIT_S, 'freeze': None,
                }
        return got

    def list_only(self, kind, vid):
        self.calls.append(('list-only', vid))
        self.list_asked(kind, vid)
        self.takes(2.0)
        if self.plays.get(vid) is None:
            t = br.iso(self.clock)
            self.emit_log(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'list_filter', 'ok': True, 'results': 0, 'kept': 0, 'ref': vid, 't': t}))
            return {'list_status': 200, 'list_s': 2.0, 'note': None, 'sources': 0, 'play': None, 'browse_pause_s': 0, 'best': False}, None
        best = {'name': 'KaijuFlow', 'title': 'Best', 'url': f'http://localhost:1338/u/play/stream/play-entry?vid={vid}'}
        return {'list_status': 200, 'list_s': 2.0, 'note': None, 'sources': 2, 'play': None, 'browse_pause_s': 0, 'best': True}, best

    def forget_lists(self, log=print):
        self.calls.append(('forget-lists',))
        self.takes(3.0)

    def press_stream(self, stream, kind, watch=None, step=None):
        vid = stream['url'].split('vid=')[-1]
        if step:
            step(brainrun.VISIT_STEPS['press'])
        self.takes(3.0)
        t = br.iso(self.clock)
        release = self.plays.get(vid)
        if self.old_list_relist:
            self.emit_log(f'{t} ▶️ Play entry pressed after its list expired — searching again')
            self.emit_log(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'list', 'ok': True, 'again': 'play_entry', 'ref': vid, 't': t}))
        self.emit_log(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'play_check', 'ref': vid, 'title': release, 'ok': True, 'status': 'verified', 't': t}))
        self.emit_log(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'played', 'title': release, 't': t}))
        if watch and step:
            step(brainrun.VISIT_STEPS['watch'])
        self.takes(fc.WATCH_S + fc.AFTER_SKIP_S)
        return {'plays': True, 'first_byte_s': 3.0, 'note': None,
                'watch': {'watched_s': fc.WATCH_S, 'after_skip_s': fc.AFTER_SKIP_S, 'freeze': None}}

    def browse(self, kind, vid):
        self.calls.append(('browse', vid))
        self.list_asked(kind, vid, browsed=True)
        self.takes(1)
        return {'list_status': 200, 'list_s': 1.0, 'sources': 2, 'note': None}

    def search_by_name(self, title):
        self.calls.append(('search', title[1]))
        return {'name': title[2], 'title': list(title), 'same': True}

    def next_episode(self, title, check):
        self.calls.append(('next', title[1], check.split(' ')[0]))
        show, season, episode = title[1].split(':')
        name = title[2].rsplit(' ', 1)[0]
        nxt = ['series', f'{show}:{season}:{int(episode) + 1}', f'{name} S{int(season):02d}E{int(episode) + 1:02d}', title[3],
               '2020-01-15']
        self.plays.setdefault(nxt[1], nxt[2].replace(' ', '.') + '.1080p.WEB')
        return nxt

    def rng(self):
        return random.Random(self.seed)


def full_cfg(case):
    return dict(check_cfg(case), name='full-check', scene_gap_s=0)


def run_full(cfg, world):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = brainrun.quick_check_command(cfg, world, brainrun.full_check_all)
    return code, out.getvalue()


FOLDER = '2026-11-25T100000Z-full-check'


class FullCheckProgressTest(unittest.TestCase):
    """#496: a full check writes its progress file as the quick check does, with its watches and a viewer's steps."""

    def test_its_progress_file_says_each_watch_and_each_viewers_step_as_it_starts(self):
        from test_quickcheck import progress_lines
        cfg = full_cfg(self)
        code, out = run_full(cfg, FullWorld())
        self.assertEqual(code, 0, out)
        lines = progress_lines(os.path.join(cfg['runs_root'], FOLDER))
        self.assertEqual(lines[:14], [
            '10:00:00 [0/?] full check started', '10:00:00 [0/?] > draw', '10:00:00 [0/29] titles: 0 of 20 done',
            '10:00:00 [0/29] > reset',
            '10:00:20 [0/29] > list: Show 18 S01E02', '10:00:22 [0/29] > Browse pause: Show 18 S01E02',
            '10:00:27 [0/29] > press of Best: Show 18 S01E02', '10:00:30 [0/29] > watch: Show 18 S01E02',
            '10:03:00 [0/29] > log wait: Show 18 S01E02',
            '10:03:00 [1/29] Show 18 S01E02: video list 2.0 s start 3.0 s; watched 120 s, 30 s after the skip',
            '10:03:00 [1/29] titles: 1 of 20 done',
            '10:03:00 [1/29] > browse: Show 104 S01E02',
            '10:03:01 [1/29] opened Show 104 S01E02 and left it: its list had 2 Sources in 1.0 s',
            '10:03:01 [1/29] > list: Show 16 S01E02'])
        # the titles drawn, done out of 20: a next episode, a play stopped early and scenes are plays, not titles
        titles = [ln.split(' ', 2)[2] for ln in lines if ' titles: ' in ln]
        self.assertEqual(titles, [f'titles: {n} of 20 done' for n in range(21)])
        self.assertIn('10:05:41 [2/29] > next episode after: Show 16 S01E02', lines)
        self.assertIn('10:05:41 [2/29] > list: Show 16 S01E03 (next episode)', lines)
        self.assertIn('10:21:41 [8/29] > search by name: Film 100', lines)
        stopped = [ln for ln in lines if ln.endswith('(stopped early)')]  # each one's list, then its line
        self.assertEqual(len(stopped), 2 * fc.STOPPED)
        self.assertRegex(stopped[1], r'^10:56:48 \[22/29\] Film 101: video .*; watched 15 s \(stopped early\)$')
        self.assertEqual(sum(1 for ln in lines if ' > watch: ' in ln), 29)  # 25 + 4 scene plays
        self.assertRegex(lines[-1], r'^\S+ \[29/29\] ended: pass, exit 0: ')
        for line in lines:
            self.assertIn(line + '\n', out)


class FullCheckRunTest(unittest.TestCase):
    def test_a_full_check_draws_twenty_titles_and_the_extras_watches_each_play_and_browses_between_them(self):
        cfg, world = full_cfg(self), FullWorld()
        code, out = run_full(cfg, world)
        self.assertEqual(code, 0, out)
        self.assertEqual(world.calls[:4], [('preflight',), ('draw', 'full', fc.FULL_KINDS), ('draw', 'full', fc.EXTRA_KINDS),
                                           ('reset', tuple(brainrun.ALL_TESTBED))])
        watched = [c[1] for c in world.calls if c[0] == 'watch' and c[2] == fc.WATCHED]
        stopped = [c[1] for c in world.calls if c[0] == 'watch' and c[2] == fc.STOPPED_EARLY]
        self.assertEqual(sorted(t[1] for t in TITLES), sorted(v for v in watched if v in {t[1] for t in TITLES}))
        self.assertEqual(len(watched), 20 + fc.NEXT_EPISODES)  # the next episodes are watched too
        self.assertEqual(len(stopped), fc.STOPPED)
        # each next episode is looked up for this check, which writes it to the ledger (RealIO.next_episode)
        self.assertEqual([c[2] for c in world.calls if c[0] == 'next'], ['full'] * fc.NEXT_EPISODES)
        self.assertEqual(len([c for c in world.calls if c[0] == 'browse']), fc.BROWSED + fc.SEARCHED + fc.LONG_BROWSE_COUNT)
        self.assertEqual(len([c for c in world.calls if c[0] == 'search']), fc.SEARCHED)
        extra_ids = {t[1] for t in EXTRAS}
        played = {c[1] for c in world.calls if c[0] == 'visit'}
        self.assertEqual(len(played & extra_ids), fc.STOPPED)  # browsed and searched titles are never played
        folder = os.path.join(cfg['runs_root'], FOLDER)
        meta = json.loads(read(folder, 'meta.json'))
        self.assertEqual((meta['kind'], meta['verdict']), ('full check', 'pass'))
        raw = json.loads(read(folder, 'raw.json'))
        roles = [o.get('role') for o in raw['outcomes']]
        self.assertEqual((roles.count('next episode'), roles.count('stopped early')), (fc.NEXT_EPISODES, fc.STOPPED))
        self.assertEqual((roles.count(fc.LONG_FILM), roles.count(fc.SECOND_FILM),
                          roles.count(fc.DIST_STOPPED), roles.count(fc.OLD_LIST)), (1, 1, 1, 1))
        self.assertEqual(len(raw['viewer']), fc.BROWSED + fc.SEARCHED + fc.LONG_BROWSE_COUNT)
        self.assertEqual([s['ok'] for s in raw['scenes']], [True, True, True])
        report = read(folder, 'report.md')
        self.assertTrue(report.startswith('# Full check '))
        self.assertIn('Pass: 0 fails in 29 titles (29 gave the right video, 0 had nothing to show).', report)
        self.assertIn('## Watching', report)
        self.assertIn('## Scenes after the 20 titles', report)
        self.assertIn('2.5 h was not waited', report)
        self.assertIn('None: no video froze or broke on the skip.', report)
        # the next-episode plays on their own line, apart from fresh plays' typical speed
        self.assertIn('## Next-episode plays', report)
        self.assertIn(f'5.00 s (median of {fc.NEXT_EPISODES} next-episode plays with the right video', report)
        self.assertIn('5.00 s (median of 22 plays with the right video', report)  # 20 fresh plays and the 2 stopped early
        self.assertIn('## The viewer between plays', report)
        self.assertIn('| full-check | pass |', read(cfg['runs_root'], 'INDEX.md'))

    def test_a_browsed_titles_head_start_is_seen_to_stop_at_the_next_list(self):
        cfg = full_cfg(self)
        code, out = run_full(cfg, FullWorld())
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], FOLDER)
        viewer = json.loads(read(folder, 'raw.json'))['viewer']
        self.assertEqual([s.get('head_start') for s in viewer[:fc.BROWSED + fc.SEARCHED]], [fc.HEAD_STOPPED] * (fc.BROWSED + fc.SEARCHED))
        report = read(folder, 'report.md')
        self.assertIn('its Head start stopped at the next list', report)
        self.assertIn('## Head starts left running', report)
        self.assertIn('None: every browsed title\'s Head start stopped at the next list, or ended on its own before it.', report)

    def test_a_head_start_the_next_list_did_not_stop_is_a_finding_not_a_fail(self):
        browsed = [s['title'] for s in fc.viewer_plan([list(t) for t in TITLES], [list(t) for t in EXTRAS], random.Random(7))
                   if s['do'] == 'browse'][0]
        cfg = full_cfg(self)
        code, out = run_full(cfg, FullWorld(left_running={browsed[1]}))
        self.assertEqual(code, 0, out)  # no play failed
        folder = os.path.join(cfg['runs_root'], FOLDER)
        self.assertEqual(json.loads(read(folder, 'meta.json'))['verdict'], 'pass')
        viewer = json.loads(read(folder, 'raw.json'))['viewer']
        self.assertEqual([s['head_start'] for s in viewer if s['id'] == browsed[1]], [fc.HEAD_LEFT_RUNNING])
        report = read(folder, 'report.md')
        self.assertIn(f'- {browsed[2]}: its Head start began and the next list did not stop it.', report)
        from test_quickcheck import progress_lines  # #496: said as it is seen, in progress.log and on stdout
        said = [ln for ln in progress_lines(folder) if ln.endswith(f'{browsed[2]}: its Head start began and the next list did not stop it')]
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r'^\d\d:\d\d:\d\d \[\d+/29\] ')
        self.assertIn(said[0] + '\n', out)

    def test_video_that_froze_fails_the_check_and_its_source_is_a_check_miss_with_a_ticket(self):
        frozen = TITLES[0]
        world = FullWorld(watches={frozen[1]: {'watched_s': 60, 'after_skip_s': None,
                                               'freeze': {'phase': 'watch', 'at_s': 60, 'offset': 1, 'why': 'no bytes in 10 s'}}})
        cfg = full_cfg(self)
        code, out = run_full(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertIn(f'Fail: 1 of 29 titles failed ({frozen[2]}); 28 gave the right video, 0 had nothing to show.', out)
        report = read(cfg['runs_root'], FOLDER, 'report.md')
        self.assertIn(f'- {frozen[2]}: the video froze 60 s into the watch: no bytes in 10 s.', report)
        self.assertIn(f'### Full check fail: {frozen[2]}', report)
        self.assertIn('### Check miss: Film.1.2020.1080p.WEB', report)
        self.assertIn('and its video then froze 60 s into the watch: no bytes in 10 s', report)
        fail_ticket = report[report.index(f'### Full check fail: {frozen[2]}'):].split('\n### ')[0]
        self.assertIn('A fail is no video, the wrong title or episode, a video too short to be the title, or video that froze while watched', fail_ticket)
        self.assertIn(f'`python3 -I tools/brain/brainrun.py drill --title {frozen[1]} --full`', fail_ticket)
        miss_ticket = report[report.index('### Check miss: Film.1.2020.1080p.WEB'):].split('\n### ')[0]
        self.assertIn(f'`python3 -I tools/brain/brainrun.py drill --title {frozen[1]} --full`', miss_ticket)

    def test_slow_watching_is_a_finding_in_its_own_section_not_a_fail(self):
        slow, late = TITLES[0], TITLES[1]
        planned = fc.WATCH_S + fc.AFTER_SKIP_S
        world = FullWorld(watches={
            slow[1]: {'watched_s': fc.WATCH_S, 'after_skip_s': fc.AFTER_SKIP_S, 'freeze': None, 'wall_s': 2 * planned + 1,
                      'planned_s': planned, 'stopped_late': False},
            late[1]: {'watched_s': 90, 'after_skip_s': None, 'freeze': None, 'wall_s': 3 * planned, 'planned_s': planned,
                      'stopped_late': True}})
        cfg = full_cfg(self)
        code, out = run_full(cfg, world)
        self.assertEqual(code, 0, out)
        report = read(cfg['runs_root'], FOLDER, 'report.md')
        self.assertIn('Pass: 0 fails in 29 titles (29 gave the right video, 0 had nothing to show).', report)
        section = report[report.index('## Slow watching'):].split('\n## ')[0]
        self.assertIn(f'more than {fc.SLOW_WATCH} times its planned time', section)
        self.assertIn(f'- {slow[2]}: watched in {2 * planned + 1} s, {planned} s planned.', section)
        self.assertIn(f'- {late[2]}: watched in {3 * planned} s, {planned} s planned; stopped at {fc.LATE_STOP} times its '
                      'planned time, after 90 s of video.', section)
        self.assertEqual(section.count('\n- '), 2)

    def test_no_slow_watching_says_none(self):
        cfg = full_cfg(self)
        run_full(cfg, FullWorld())
        self.assertIn('None: every watch kept about its planned time.', read(cfg['runs_root'], FOLDER, 'report.md'))

    def test_a_next_episode_step_after_a_title_that_had_nothing_to_play_or_failed_is_skipped_and_said(self):
        afters = [s['after'] for s in fc.viewer_plan([list(t) for t in TITLES], [list(t) for t in EXTRAS], random.Random(7))
                  if s['do'] == 'next']
        empty, failed = afters[0], afters[1]
        world = FullWorld(plays={empty[1]: None, failed[1]: 'Wrong.Show.S01E01.1080p'})
        cfg = full_cfg(self)
        code, out = run_full(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertEqual([c[1] for c in world.calls if c[0] == 'next'], [afters[2][1]])  # only the third is looked up
        folder = os.path.join(cfg['runs_root'], FOLDER)
        raw = json.loads(read(folder, 'raw.json'))
        self.assertEqual(len([o for o in raw['outcomes'] if o.get('role') == 'next episode']), 1)
        report = read(folder, 'report.md')
        self.assertIn(f'- no next episode after {empty[2]} was played: it had nothing to play.', report)
        self.assertIn(f'- no next episode after {failed[2]} was played: it failed.', report)

    def test_a_tmdb_error_on_a_next_episode_step_skips_that_step_and_the_check_goes_on(self):
        class Blip(FullWorld):
            def next_episode(self, title, check):
                raise pool.TmdbError('TMDB did not answer (URLError)')
        cfg = full_cfg(self)
        code, out = run_full(cfg, Blip())
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], FOLDER)
        self.assertEqual(json.loads(read(folder, 'meta.json'))['verdict'], 'pass')
        raw = json.loads(read(folder, 'raw.json'))
        self.assertEqual(len([o for o in raw['outcomes'] if o.get('role') == 'next episode']), 0)
        self.assertEqual(len(raw['outcomes']), 20 + fc.STOPPED + fc.SCENE_PLAYED)  # every other play still played
        skipped = [s for s in raw['viewer'] if s['do'] == 'next']
        self.assertEqual(len(skipped), fc.NEXT_EPISODES)
        report = read(folder, 'report.md')
        self.assertIn(f"- no next episode after {skipped[0]['label']} was looked up: TMDB did not answer (URLError).", report)
        self.assertIn('Pass: 0 fails in 26 titles (26 gave the right video, 0 had nothing to show).', report)

    def test_a_hard_case_with_nothing_to_play_is_replaced_by_another_of_its_kind(self):
        spare = ['series', 'tt0000500:3:120', 'Late Show S03E120', 'daily', '2020-02-02']
        world = FullWorld(plays={DAILY[1]: None}, replacements={'daily': [spare]})
        cfg = full_cfg(self)
        code, out = run_full(cfg, world)
        self.assertEqual(code, 0, out)
        self.assertIn(('draw', 'full', {'daily': 1}), world.calls)
        self.assertIn(('watch', spare[1], fc.WATCHED), world.calls)
        folder = os.path.join(cfg['runs_root'], FOLDER)
        self.assertIn(spare, json.loads(read(folder, 'titles.json')))
        report = read(folder, 'report.md')
        self.assertIn(f'- {DAILY[2]} (daily): nothing to play; replaced by {spare[2]}.', report)
        self.assertIn(f'- {DAILY[2]}: every Source Codename: Kaiju looked at failed its check', report)
        # the check is of 2026-11-25: the draw found no new daily show with a recent episode (#612)
        self.assertIn('- Late Show S03E120 (daily) aired 2020-02-02: no new daily show had an episode of the last 21 days, so an '
                      'older one was drawn.', report)
        from test_quickcheck import progress_lines  # #496: the replacement's draw is a step of its own
        steps = [ln.split(' ', 2)[2] for ln in progress_lines(folder) if ' > ' in ln]
        at = steps.index(f'> draw a replacement: {DAILY[2]}')
        self.assertEqual(steps[at - 1:at + 2], [f'> log wait: {DAILY[2]}', f'> draw a replacement: {DAILY[2]}', f'> list: {spare[2]}'])
        titles = [ln.split(' ', 2)[2] for ln in progress_lines(folder) if ' titles: ' in ln]
        self.assertEqual(titles[-1], 'titles: 21 of 21 done')  # the replacement is a title drawn too

    def test_a_replacement_with_nothing_to_play_is_replaced_again_a_few_times_at_most(self):
        spares = [['series', f'tt000050{i}:3:120', f'Late Show {i} S03E120', 'daily', '2020-02-02'] for i in range(3)]
        world = FullWorld(plays={DAILY[1]: None, **{s[1]: None for s in spares}}, replacements={'daily': spares})
        code, out = run_full(full_cfg(self), world)
        self.assertEqual(code, 0, out)
        self.assertEqual(len([c for c in world.calls if c == ('draw', 'full', {'daily': 1})]), fc.REPLACE_TRIES)

    def test_a_fail_of_a_hard_case_is_never_replaced(self):
        world = FullWorld(plays={DAILY[1]: 'Wrong.Show.S01E01.1080p'})
        code, out = run_full(full_cfg(self), world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertNotIn(('draw', 'full', {'daily': 1}), world.calls)


class FullCommandTest(unittest.TestCase):
    def parsed(self, argv, cmd='check'):
        seen = {}
        root = tempdir(self)
        with mock.patch.object(brainrun, 'quick_check_command', side_effect=lambda cfg, world, run=None: seen.update(cfg, run=run) or 0):
            brainrun.main([cmd, '--test-dir', make_copies(self), '--runs-root', root] + argv)
        return seen

    def test_check_full_runs_the_full_check_with_the_full_checks_preflight_and_allowance(self):
        cfg = self.parsed(['--full'])
        self.assertEqual((cfg['name'], cfg['run'], cfg['full_check'], cfg['standing_go'], cfg['check_titles']),
                         ('full-check', brainrun.full_check_all, True, False, fc.ALLOWANCE_TITLES))
        self.assertTrue(self.parsed(['--full', '--standing-go'])['standing_go'])

    def test_a_check_needs_quick_or_full_and_not_both(self):
        for argv in ([], ['--quick', '--full']):
            err = io.StringIO()
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(err):
                self.parsed(argv)
            self.assertIn('--quick or --full', err.getvalue())

    def test_drill_full_watches_its_play_as_the_full_check_does(self):
        cfg = self.parsed(['--title', 'tt5180504', '--full'], cmd='drill')
        self.assertTrue(cfg['drill_full'])
        self.assertFalse(self.parsed(['--title', 'tt5180504'], cmd='drill')['drill_full'])


class RealWatchTest(unittest.TestCase):
    """RealIO's watched press, with HTTP faked: the watch reads the Best entry's address after its first video."""

    def test_a_watched_press_reads_the_best_entrys_address_after_the_video_starts(self):
        best = {'name': 'KaijuFlow', 'title': 'Best', 'url': 'http://localhost:1338/u/play/stream/play-entry?x=1'}
        body = json.dumps({'streams': [best, {'name': 'KaijuFlow', 'title': 'A'}]}).encode()
        size = 6600 * 1_000_000
        ranges = []

        def get(url, rng=None, timeout=None, limit=None):
            if '/stream/' in url and rng is None:
                return 200, {}, body, {'ready': 1.0, 'total': 1.2}
            ranges.append((url, rng))
            start, end = (int(x) for x in rng.split('-'))
            return 206, {'Content-Range': f'bytes {rng}/{size}'}, b'x' * min(end - start + 1, 65536 if limit else end - start + 1), {'ready': 0.1, 'first_byte': 0.1}
        real = brainrun.RealIO(dict(test_dir=tempdir(self), user_id='u'))
        real.sleep, steps = (lambda s: None), []
        with mock.patch.object(common, 'get', side_effect=get), mock.patch.object(brainrun.time, 'sleep'):
            out = real.check_visit('movie', 'tt0000001', 5, fc.STOPPED_EARLY, step=steps.append)
        self.assertEqual(steps, ['Browse pause', 'press of Best', 'watch'])  # as each starts: the progress lines (#496)
        self.assertEqual(out['play']['watch'], {'watched_s': fc.STOP_AFTER_S, 'after_skip_s': None, 'freeze': None,
                                                'wall_s': 0.0, 'planned_s': fc.STOP_AFTER_S, 'stopped_late': False})
        self.assertTrue(all(url == best['url'] for url, _ in ranges))
        chunk = fc.bitrate(size, 'movie') * fc.CHUNK_S
        self.assertEqual(ranges[1:], [(best['url'], f'{i * chunk}-{(i + 1) * chunk - 1}') for i in range(fc.STOP_AFTER_S // fc.CHUNK_S)])


class FullCheckScenesTest(unittest.TestCase):
    """#1006: the 3 scenes after the 20 titles (long film + second film + browsing, Distributor stopped mid-film, old list)."""

    def test_watch_with_distributor_stop_recovers_within_30_s(self):
        clock = Clock()
        stopped = []
        fail_until = [None]

        def stop_fn():
            stopped.append(clock.t)
            fail_until[0] = clock.t + 6

        def read(offset, length, timeout):
            if fail_until[0] is not None and clock.t < fail_until[0]:
                clock.t += 2
                return False, 'HTTP 502'
            clock.t += 0.5
            return True, None

        got = fc.watch_with_distributor_stop(read, 4000 * MB, 1 * MB, clock, clock.sleep, stop_fn, before_s=10, limit_s=30, after_s=10)
        self.assertTrue(got['recovered'])
        self.assertIsNone(got['freeze'])
        self.assertLessEqual(got['recovery_s'], 30)
        self.assertEqual(len(stopped), 1)

    def test_watch_with_distributor_stop_fails_past_30_s(self):
        clock = Clock()
        stopped = []

        def read(offset, length, timeout):
            if stopped:
                clock.t += timeout
                return False, 'HTTP 502'
            clock.t += 0.5
            return True, None

        got = fc.watch_with_distributor_stop(read, 4000 * MB, 1 * MB, clock, clock.sleep, lambda: stopped.append(1),
                                             before_s=10, limit_s=30, after_s=10)
        self.assertFalse(got['recovered'])
        self.assertIn('did not resume within 30 s', got['freeze']['why'])

    def test_distributor_stop_failing_to_recover_fails_the_full_check(self):
        cfg = full_cfg(self)
        code, out = run_full(cfg, FullWorld(dist_fail=True))
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        raw = json.loads(read(cfg['runs_root'], FOLDER, 'raw.json'))
        dist_scene = next(s for s in raw['scenes'] if s['id'] == 'distributor_stopped')
        self.assertFalse(dist_scene['ok'])
        self.assertEqual(raw['distributor_crashes'], [])  # intentional stop is not a crash

    def test_old_list_without_research_fails_the_scene(self):
        cfg = full_cfg(self)
        code, out = run_full(cfg, FullWorld(old_list_relist=False))
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        raw = json.loads(read(cfg['runs_root'], FOLDER, 'raw.json'))
        old_scene = next(s for s in raw['scenes'] if s['id'] == 'old_list')
        self.assertFalse(old_scene['ok'])

    def test_scene_title_with_nothing_to_play_draws_a_replacement(self):
        cfg = full_cfg(self)
        world = FullWorld(plays={'tt0000901': None})  # first scene film (long film) has nothing to play
        code, out = run_full(cfg, world)
        self.assertEqual(code, 0, out)
        raw = json.loads(read(cfg['runs_root'], FOLDER, 'raw.json'))
        self.assertEqual([s['ok'] for s in raw['scenes']], [True, True, True])
        self.assertTrue(any(r['label'] == 'Scene Film 901' for r in raw['replaced']))

    def test_forget_lists_stops_kaijuflow_removes_files_and_restarts(self):
        import testbed
        td = os.path.join(tempdir(self), 'kaijuflow-test')
        conf = os.path.join(td, 'config')
        os.makedirs(conf)
        for name in (testbed.SESSIONS_FILE, testbed.REGEN_GROUPS_FILE, 'config.json'):
            with open(os.path.join(conf, name), 'w') as f:
                f.write('{}')
        cmds, waited = [], []
        testbed.forget_lists(td, runner=lambda argv: cmds.append(argv) or 0, wait=waited.append)
        self.assertEqual((cmds[0][-2:], cmds[1][-3:]), (['stop', 'kaijuflow'], ['up', '-d', 'kaijuflow']))
        self.assertEqual(waited, ['kaijuflow'])
        self.assertFalse(os.path.exists(os.path.join(conf, testbed.SESSIONS_FILE)))
        self.assertFalse(os.path.exists(os.path.join(conf, testbed.REGEN_GROUPS_FILE)))
        self.assertTrue(os.path.exists(os.path.join(conf, 'config.json')))


if __name__ == '__main__':
    unittest.main()

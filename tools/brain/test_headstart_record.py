"""Tests for headstart_record.py, the recorder of the Head start test (#1035): over the stand-in world (headstart/standins.py), and
its pauses on their own. Nothing here reaches the internet or the real notes and test copies."""
import datetime
import json
import multiprocessing
import os
import random
import shutil
import signal
import socket
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, 'headstart')]
import allowance  # noqa: E402
import brainrun  # noqa: E402
import diagnosis  # noqa: E402
import draw  # noqa: E402
import headstart_record as hr  # noqa: E402
import indexer_standin  # noqa: E402
import needscheck  # noqa: E402
import standins  # noqa: E402
import testbed  # noqa: E402


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='head-start-test-')
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def world(self, kinds, **how):
        w = standins.world(self.dir, kinds, **how)
        got = w.__enter__()
        self.addCleanup(w.__exit__, None, None, None)
        self.config = os.path.join(got.cfg['test_dir'], 'config', 'config.json')
        with open(self.config, 'rb') as f:
            self.before = f.read()
        return got

    def assert_untouched(self, w):
        """The test copy's settings are byte for byte what they were, its DrunkenSlug a backup."""
        with open(self.config, 'rb') as f:
            self.assertEqual(f.read(), self.before)
        self.assertIn(b'"backup": true', self.before)

    def private(self, w):
        return [n for n in os.listdir(w.cfg['private_dir']) if n.startswith(hr.HOME_PREFIX)]

    def programs(self, w):
        """The recorder's children that run (by the private folder in their command line)."""
        out = []
        for pid in filter(str.isdigit, os.listdir('/proc')):
            try:
                with open(f'/proc/{pid}/cmdline', 'rb') as f:
                    line = f.read()
            except OSError:
                continue
            if b'record.ts' in line and w.cfg['private_dir'].encode() in line:
                out.append(pid)
        return out

    def wait(self, what, seconds=30):
        end = time.monotonic() + seconds
        while not what():
            self.assertLess(time.monotonic(), end, 'it did not come')
            time.sleep(0.02)


class TheWholePath(Temp):
    """One recording over the world, with a limit, a one-off error and a title only one indexer has."""

    def test_a_recording(self):
        kinds = {'popular-film': 1, 'popular-episode': 1, 'anime': 1, 'remake': 1, 'daily': 1}
        w = self.world(kinds, limit={'slug': 'drunkenslug', 'download': 2}, error={'slug': 'ninjacentral', 'search': 12}, alone=[3])
        self.assertEqual(hr.record(w.cfg, w.io), 'done')
        lines, titles = w.lines(), w.titles()

        # every kind has its number, each title once, the swapped one drawn again of its kind
        self.assertEqual({k: sum(x['kind'] == k for x in lines) for k in kinds}, kinds)
        self.assertEqual(len({x['id'] for x in lines}), 5)
        swapped = [t for t in titles if t['state'] == 'swapped']
        self.assertEqual([t['why'] for t in swapped], ['only altHUB has a sure copy'])
        self.assertEqual({t['id'] for t in titles if t['state'] == 'done'}, {x['id'] for x in lines})
        with open(os.path.join(w.cfg['runs_root'], 'titles-played.json')) as f:
            self.assertEqual({t['id'] for t in json.load(f)['titles']}, {t['id'] for t in titles})

        # the limit paused everything for an hour, the error for ten minutes; the titles cut off were done again whole
        self.assertEqual([round(p / 60) for p in w.io.pauses], [60, 10])
        self.assertTrue(any('DrunkenSlug says its limit is reached' in s for s in w.io.said))
        self.assertTrue(any('NinjaCentral answered a search with HTTP 500' in s for s in w.io.said))
        for x in lines:
            by = {n: [c for c in x['copies'].values() if c['indexer'] == n] for n in x['indexers']}
            self.assertEqual({n: len(c) for n, c in by.items()}, {'altHUB': 3, 'NinjaCentral': 3, 'NZBGeek': 3, 'DrunkenSlug': 1})
            self.assertEqual({a['indexer'] for a in x['arrivals']}, set(x['indexers']))

        self.check_a_line(lines)
        self.check_the_folder(w)
        self.assert_untouched(w)
        self.assertEqual(w.strays(), [])
        self.assertEqual((self.private(w), self.programs(w)), ([], []))

    def check_a_line(self, lines):
        faults, verdicts = set(), set()
        for x in lines:
            self.assertEqual(x['v'], 1)
            self.assertEqual(x['indexers'], ['altHUB', 'NinjaCentral', 'NZBGeek', 'DrunkenSlug'])
            self.assertEqual(x['first_answerer'], 'altHUB')
            self.assertEqual([x['lists'][0]['what'], x['lists'][0]['at'], x['lists'][-1]['what']], ['list', 0, 'whole'])
            self.assertGreaterEqual(len(x['lists'][-1]['candidates']), len(x['lists'][0]['candidates']))
            self.assertEqual(x['in_flight'], 3)
            self.assertTrue(x['length'])
            self.assertTrue(all(0 < a['ms'] < 5000 for a in x['arrivals']), x['arrivals'])
            listed = {s['nzbUrl']: (s['indexerName'], s['title']) for at in x['lists'] for c in at['candidates'] for s in c['sources']}
            for sid, c in x['copies'].items():
                self.assertEqual(sid.split('/')[0], c['indexer'])
                self.assertEqual(listed[sid][0], c['indexer'])
                self.assertGreater(c['clues']['size'], 0)
                self.assertIsNotNone(c['clues']['age_days'])
                self.assertTrue(c['clues']['group'])
                if c['grab']['ok']:
                    self.assertTrue(c['clues']['files_nzb'])
                    verdicts.add((c['check']['verdict'], c['check']['source_only']))
                else:
                    self.assertIsNone(c['check'])
                    faults.add(c['grab']['fault'])
            sure = {s['nzbUrl'] for c in x['lists'][-1]['candidates'] if c['flow'] != 'maybe' for s in c['sources']}
            self.assertEqual(set(x['clues']), sure)  # of every sure copy listed, fetched or not
            self.assertGreater(len(sure), len(x['copies']))
            self.assertTrue(all('files_nzb' not in c for c in x['clues'].values()))
            # the upload all four have: each knows the others have it
            shared = [c for c in x['copies'].values() if c['clues']['also_on']]
            self.assertEqual({len(c['clues']['also_on']) for c in shared}, {3})
        self.assertEqual(faults, {'gone'})
        self.assertEqual(verdicts, {('healthy', False), ('blocked', False), ('blocked', True), ('error', False)})  # error: the NZB that is no XML
        self.assertEqual(lines[0]['download_ms'], {})
        self.assertEqual(set(lines[-1]['download_ms']), set(lines[0]['indexers']))

    def check_the_folder(self, w):
        """No key and no link in anything the recording wrote; its requests are counted."""
        secrets = [*standins.KEYS.values(), standins.TMDB_KEY, standins.NEWS_PASSWORD]
        files = [os.path.join(d, f) for d, _, names in os.walk(w.folder) for f in names]
        self.assertEqual({os.path.relpath(f, w.folder) for f in files}, {'recording.jsonl', 'titles.json', 'downloads.json', 'logs/standin.log'})
        for path in files:
            with open(path) as f:
                text = f.read()
            self.assertNotIn('http', text.lower(), path)
            self.assertEqual([s for s in secrets if s in text], [], path)
        now = datetime.datetime.fromtimestamp(w.io.time(), datetime.timezone.utc)
        left, problem = allowance.left(w.cfg, now)
        self.assertIsNone(problem)
        for slug, (searches, downloads) in standins.LIMITS.items():
            seen = w.seen(slug)
            self.assertEqual(left[slug], {'search': searches - seen['searches'], 'download': downloads - seen['downloads']})

    def test_a_slow_indexer_is_seen_at_the_looks(self):
        w = self.world({'popular-film': 1}, delays={'nzbgeek': 1300})
        self.assertEqual(hr.record(w.cfg, w.io), 'done')
        lists = w.lines()[0]['lists']
        self.assertEqual([x['what'] for x in lists], ['list', 'look', 'whole'])
        self.assertEqual([x['at'] for x in lists], sorted(x['at'] for x in lists))
        self.assertGreaterEqual(lists[1]['at'], 950)  # the app's look at 1 s; how much later is the machine's
        self.assertFalse(any(c['indexerName'] == 'NZBGeek' for c in lists[1]['candidates']))

    def test_a_web_page_is_no_search_answer_and_no_nzb(self):
        for what, said in (('search', 'NinjaCentral answered a search with something that is no search answer'),
                           ('download', 'NinjaCentral answered a download with something that is no NZB')):
            with self.subTest(what):
                self.dir = tempfile.mkdtemp(dir=self.dir)
                w = self.world({'popular-film': 1}, page={'slug': 'ninjacentral', what: 1})
                self.assertEqual(hr.record(w.cfg, w.io), 'done')
                self.assertEqual([round(p / 60) for p in w.io.pauses], [10])
                self.assertTrue(any(said in s for s in w.io.said), w.io.said)
                line = w.lines()[0]
                self.assertEqual({a['indexer'] for a in line['arrivals']}, set(line['indexers']))
                self.assertNotIn('bad', [c['grab'].get('fault') for c in line['copies'].values()])

    def test_a_news_server_that_does_not_answer_is_no_failed_copy(self):
        w = self.world({'popular-film': 1}, news_down=2)  # a video's length is read first, and may fail
        self.assertEqual(hr.record(w.cfg, w.io), 'done')
        self.assertEqual([round(p / 60) for p in w.io.pauses], [10])
        self.assertTrue(any('the Health check of a copy gave no answer' in s for s in w.io.said), w.io.said)
        self.assertEqual(len(w.lines()[0]['copies']), 10)


def _record(cfg, io):
    hr.record(cfg, io)
    os._exit(0)


class StoppedAndStarted(Temp):
    def stop_in_the_second_title(self, how):
        w = self.world({'popular-film': 2})
        other = multiprocessing.get_context('fork').Process(target=_record, args=(w.cfg, w.io))
        other.start()
        self.addCleanup(other.kill)
        self.wait(lambda: len(w.lines()) == 1 and self.programs(w))
        time.sleep(0.5)
        self.assertTrue(hr.running(w.cfg['runs_root']))
        home = os.path.join(w.cfg['private_dir'], self.private(w)[0])
        self.assertEqual(os.stat(home).st_mode & 0o777, 0o700)
        self.assertEqual(os.stat(os.path.join(home, 'config', 'config.json')).st_mode & 0o777, 0o600)
        os.kill(other.pid, how)
        other.join(20)
        self.wait(lambda: not self.programs(w), 10)
        self.assertFalse(hr.running(w.cfg['runs_root']))
        self.assert_untouched(w)
        return w, w.lines()

    def goes_on(self, w, first):
        self.assertEqual(hr.record(w.cfg, w.io), 'done')
        lines = w.lines()
        self.assertEqual(lines[0], first[0])
        self.assertEqual(len({x['id'] for x in lines}), 2)
        self.assertEqual(set(lines[1]['download_ms']), set(lines[1]['indexers']))  # what the first run learned is kept
        self.assertEqual(self.private(w), [])
        self.assert_untouched(w)

    def test_sigterm_tidies_up_and_it_goes_on(self):
        w, first = self.stop_in_the_second_title(signal.SIGTERM)
        self.assertEqual(self.private(w), [])
        self.assertEqual(len(first), 1)
        self.goes_on(w, first)

    def test_sigkill_leaves_nothing_running_and_it_goes_on(self):
        w, first = self.stop_in_the_second_title(signal.SIGKILL)
        self.assertEqual(len(self.private(w)), 1)  # removed by the next start
        with open(os.path.join(w.folder, 'recording.jsonl'), 'a') as f:
            f.write('{"v": 1, "id": "tt9')  # a line cut off half-written
        self.goes_on(w, first)


class FakeIO(hr.RealIO):
    def __init__(self, used=(), at=1_800_000_000):
        super().__init__(random.Random(1))
        self.clock, self.pauses, self.said, self.used, self.checks = at, [], [], list(used), False

    def time(self):
        return self.clock

    def sleep(self, seconds):
        self.pauses.append(round(seconds))
        self.clock += seconds

    def say(self, line):
        self.said.append(line)

    def everyday(self, since, slugs):
        return self.used, None

    def check_running(self):
        return self.checks

    def at(self, hours):
        return datetime.datetime.fromtimestamp(self.clock + hours * 3600, datetime.timezone.utc)


class Scripted(hr.Recorder):
    """A recorder whose tries end as the script says."""

    def __init__(self, cfg, io, script):
        folder = hr.Folder(cfg['runs_root'], 'r', [])
        folder.open()
        super().__init__(cfg, io, folder, None, None, hr.Allowance(cfg, io), {s: standins.NAMES[s] for s in hr.INDEXERS})
        self.script, self.stuck = list(script), []
        self.kinds = {'popular-film': 1}
        self.titles = [{'type': 'movie', 'id': 'tt1', 'label': 'A film', 'kind': 'popular-film', 'date': '', 'state': 'waiting'}]

    def try_once(self, title, stuck):
        self.stuck.append(stuck)
        got = self.script.pop(0)
        return got() if callable(got) else got

    def keep_downloads(self):
        pass


LINE = ('line', {'id': 'tt1', 'copies': {}})


class Pauses(Temp):
    def recorder(self, script, used=(), secrets=(), **limits):
        rows = {s: {'search_per_day': 1000, 'download_per_day': 100, 'reset': allowance.ROLLING, **limits.get(s, {})} for s in hr.INDEXERS}
        with open(os.path.join(self.dir, 'indexers.json'), 'w') as f:
            json.dump({'indexers': rows}, f)
        self.io = FakeIO(used)
        r = Scripted({'test_dir': self.dir, 'runs_root': self.dir}, self.io, script)
        r.folder.secrets = list(secrets)
        r.record_title(r.titles[0])
        return r

    def test_three_refusals_put_the_title_last_and_three_more_swap_it(self):
        no = ('refused', {'why': 'altHUB did not answer a search'})
        r = self.recorder([no, LINE])
        self.assertEqual((self.io.pauses, r.titles[0]['state']), ([600], 'done'))
        r = self.recorder([no, no, no])
        first, other = r.titles[0], {'id': 'tt2', 'label': 'B', 'kind': 'popular-film', 'state': 'waiting'}
        self.assertEqual((self.io.pauses, first['state'], first['put_last']), ([600] * 3, 'waiting', 'altHUB did not answer a search'))
        r.titles.append(other)
        r.script = [no, LINE]
        r.record_title(first)  # its second turn
        self.assertEqual((self.io.pauses[3:], first['state']), ([3600], 'done'))  # still refused: no hiccup
        r = self.recorder([no, no, no])
        r.titles.insert(0, other)
        r.script = [no, no, no]
        r.record_title(other)
        self.assertEqual([t['id'] for t in r.titles], ['tt1', 'tt2'])  # at the end
        r.script = [no, ('limit', ('nzbgeek', 'search', True)), no, no]
        r.record_title(r.titles[0])
        self.assertEqual((r.titles[0]['state'], r.titles[0]['why']), ('swapped', 'refused 3 times, twice over: altHUB did not answer a search'))
        self.assertEqual(r.swaps_in_a_row, 3)

    def test_a_reason_with_a_link_or_a_key_is_not_kept(self):
        r = self.recorder([('swap', 'user sec"ret is over it')], secrets=['sec"ret'])
        self.assertEqual(r.titles[0]['why'], 'the reason is not kept: it held a key')
        r = self.recorder([('refused', {'why': 'see http://x/y'})] * 3)
        with open(r.folder.place) as f:
            self.assertEqual(json.load(f)['titles'][0]['put_last'], 'the reason is not kept: it held a link')

    def test_a_recording_keeps_the_depths_it_began_with(self):
        r = self.recorder([LINE])
        r.cfg['name'] = 'r'
        again = Scripted({**r.cfg, 'depth': {**hr.DEPTH, 'althub': 6}}, self.io, [])
        with self.assertRaisesRegex(hr.Refused, 'began with altHUB 3, .* now altHUB 6, '):
            again.run()

    def test_the_same_copy_unanswered_twice_may_be_kept_as_its_own_error(self):
        no = ('refused', {'why': 'no answer', 'copy': 'altHUB|x'})
        self.assertEqual(self.recorder([no, no, LINE]).stuck, [[], [], ['altHUB|x']])
        other = ('refused', {'why': 'no answer', 'copy': 'altHUB|y'})
        self.assertEqual(self.recorder([no, other, LINE]).stuck, [[], [], []])
        self.assertEqual(self.recorder([('refused', {'why': 'no search'}), no, LINE]).stuck, [[], [], []])

    def test_a_limit_is_no_try(self):
        said = ('limit', ('nzbgeek', 'search', True))
        r = self.recorder([said] * 5 + [LINE])
        self.assertEqual((self.io.pauses, r.titles[0]['state']), ([3600] * 5, 'done'))

    def test_a_day_used_up_waits_for_room_for_a_whole_title(self):
        io = FakeIO()
        used = [('drunkenslug', 'download', io.at(-20 + n / 100)) for n in range(100)]
        self.recorder([LINE], used)
        self.assertEqual(self.io.pauses, [4 * 3600 + 1])  # DrunkenSlug gives one copy: one download free is enough
        used = [('nzbgeek', 'download', io.at(-20 + n)) for n in range(5)]
        self.recorder([LINE], used, nzbgeek={'download_per_day': 5})
        self.assertEqual(self.io.pauses, [6 * 3600 + 1])  # the third oldest is a day old then
        used = [('althub', 'search', io.at(-20 + n / 10)) for n in range(30)]
        self.recorder([LINE], used, althub={'search_per_day': 30})
        self.assertEqual(self.io.pauses, [4 * 3600 + 5400 + 1])  # sixteen searches free

    def test_the_count_reached_within_a_title(self):
        used = []
        r = self.recorder([lambda: used.extend(('drunkenslug', 'download', self.io.at(-1)) for _ in range(100)) or self.io.used.extend(used)
                           or ('limit', ('drunkenslug', 'download', False)), LINE])
        self.assertEqual((self.io.pauses, r.titles[0]['state']), ([23 * 3600 + 1], 'done'))

    def test_a_clock_reset(self):
        self.recorder([LINE], [('althub', 'search', FakeIO().at(-1))], althub={'search_per_day': 1, 'reset': '04:00'})
        at = datetime.datetime.fromtimestamp(self.io.clock, datetime.timezone.utc)
        self.assertEqual((len(self.io.pauses), at.hour, at.minute), (1, 4, 1))

    def test_ten_swaps_in_a_row_stop_it(self):
        r = self.recorder([('swap', 'no indexer has a sure copy')])
        with self.assertRaisesRegex(hr.Refused, '10 titles in a row'):
            for _ in range(9):
                r.script.append(('swap', 'no indexer has a sure copy'))
                r.record_title(r.titles[0])

    def test_a_line_with_a_link_or_a_key_is_not_written(self):
        folder = hr.Folder(self.dir, 'x', ['sec"ret'])
        folder.open()
        self.assertEqual(folder.add({'id': 'a', 'reason': 'at HTTPS://x'}), 'it held a link')
        self.assertEqual(folder.add({'id': 'a', 'reason': 'a sec"ret'}), 'it held a key')
        self.assertFalse(os.path.exists(folder.recording))
        self.assertIsNone(folder.add({'id': 'a'}))


class OneTry(Temp):
    """What the stand-in's lines say of a try."""

    def recorder(self, *lines):
        class Seen:
            state = type('S', (), {'limit_reached': None})()

            def seen(self):
                return list(lines)
        r = object.__new__(hr.Recorder)
        r.standin, r.names = Seen(), dict(standins.NAMES)
        return r

    def left(self, n=5):
        return {s: {'search': n, 'download': n} for s in hr.INDEXERS}

    def test_trouble(self):
        fine = 'RECORD althub api t=movie -> 200 90 bytes from=127.0.0.1 t=5'
        self.assertIsNone(self.recorder(fine).trouble(self.left()))
        self.assertEqual(self.recorder(fine, fine).trouble(self.left(1)), ('limit', ('althub', 'search', False)))
        self.assertEqual(self.recorder('ERROR nzbgeek api q=A 200 -> 502 from=127.0.0.1 t=5').trouble(self.left()),
                         ('refused', {'why': 'NZBGeek did not answer a search'}))
        self.assertEqual(self.recorder('ERROR nzbgeek api t=movie -> 200 from=127.0.0.1 t=5').trouble(self.left()),
                         ('refused', {'why': 'NZBGeek answered a search with an error'}))
        # an NZB's error is the app's to sort: a link that is gone is no refusal
        self.assertIsNone(self.recorder('ERROR nzbgeek nzb abc -> 200 from=127.0.0.1 t=5').trouble(self.left()))
        r = self.recorder()
        r.standin.state.limit_reached = {'indexer': 'drunkenslug', 'request': 'nzb abc'}
        self.assertEqual(r.trouble(self.left()), ('limit', ('drunkenslug', 'download', True)))

    def test_a_download_over_the_apps_limit(self):
        key = {t: indexer_standin.cache_key('nzb', [('token', t)])[:12] for t in 'AB'}
        came, failed = (lambda t: f'RECORD nzbgeek nzb {key[t]} -> 200 9 bytes from=127.0.0.1 t=31000'), (lambda t: f'ERROR nzbgeek nzb {key[t]} -> 502 from=127.0.0.1 t=60050')
        self.assertIsNone(self.recorder(came('A')).not_slow('NZBGeek', 'A', True))
        # the next copy's NZB came in before the first one was given up
        self.assertEqual(self.recorder(came('B'), failed('A')).not_slow('NZBGeek', 'A', True), 'NZBGeek did not answer a download')
        self.assertEqual(self.recorder(came('B')).not_slow('NZBGeek', 'A', True), 'NZBGeek did not answer a download')
        self.assertIsNone(self.recorder(came('B')).not_slow('NZBGeek', 'A', False))  # still coming after a minute more

    def test_every_indexer_has_its_turn(self):
        row = lambda slug, results=0, status=200, query='q=a&t=movie': {'indexer': slug, 'kind': 'search', 'query': query, 'status': status, 'results': results}  # noqa: E731
        r = self.recorder()
        says = lambda *rows: setattr(r.standin, 'searches', lambda: list(rows)) or r.no_turn()  # noqa: E731
        three = [row(s) for s in hr.INDEXERS[1:]]
        self.assertIsNone(says(row('althub', 5), *three))
        self.assertEqual(says(*three), 'altHUB was not searched')
        self.assertEqual(says(row('althub', 5), row('althub', None, 404), *three), 'altHUB answered a search with HTTP 404')


class TheStandin(Temp):
    def test_many_connections_at_once_all_find_room(self):
        s = hr.Standin({}, os.path.join(self.dir, 'store'), os.path.join(self.dir, 'log'), time.time)
        s.srv.shutdown()  # it takes none in: each has to wait in the queue
        self.addCleanup(s.srv.server_close)
        for n in range(64):
            c = socket.create_connection(s.srv.server_address, timeout=0.5)  # one without room gets no answer at all
            self.addCleanup(c.close)


class Beside(Temp):
    def test_one_at_a_time_and_none_beside_a_check(self):
        w = self.world({'popular-film': 1})
        w.io.check_running = lambda: True
        with self.assertRaisesRegex(hr.Refused, 'A real-use check is running'):
            hr.record(w.cfg, w.io)
        self.assertEqual(brainrun.recording_problems(w.cfg), [])
        with hr._the_runs_root(w.cfg['runs_root']):
            with self.assertRaisesRegex(hr.Refused, 'Another Head start recording is running'):
                hr.record(w.cfg, w.io)
            self.assertIn('A Head start recording is running or paused', brainrun.recording_problems(w.cfg)[0])
        self.assertFalse(os.path.exists(w.folder))

    def test_no_check_folders_name(self):
        for name in ('2026-12-17T120000Z-quick-check', '../x', ''):
            with self.assertRaises(hr.Refused):
                hr.record({'test_dir': self.dir, 'runs_root': self.dir, 'name': name}, FakeIO())

    def test_the_tools_that_read_the_runs_root_pass_it_by(self):
        folder = hr.Folder(self.dir, 'head-start-1', [])
        folder.open()
        folder.save([], {}, {})
        folder.add({'id': 'tt1'})
        self.assertIsNone(needscheck.covered('a' * 40, self.dir))
        self.assertIsNone(needscheck.failed_title('a' * 40, self.dir))
        self.assertIsNone(brainrun.check_folder(self.dir, None))
        self.assertEqual(diagnosis.stored_checks(self.dir), [])

    def test_the_settings_of_the_private_copy(self):
        os.makedirs(os.path.join(self.dir, 'config'))
        was = standins.test_copy(119)
        with open(os.path.join(self.dir, 'config', 'config.json'), 'w') as f:
            json.dump(was, f)
        got, names = hr.app_settings(self.dir, 'http://127.0.0.1:9')
        self.assertEqual(names, standins.NAMES)
        self.assertEqual({k: v for k, v in got.items() if k != 'indexers'}, {k: v for k, v in was.items() if k != 'indexers'})
        for row, old in zip(got['indexers'], was['indexers'], strict=False):
            self.assertEqual(row, {**old, 'backup': False, 'url': f"http://127.0.0.1:9/{testbed.standin_slug(old['url'])}/api"})
        self.assertEqual(len(got['indexers']), 4)

    def test_the_titles_asked_for(self):
        self.assertEqual(sum(hr.KINDS.values()), 100)
        self.assertEqual(set(hr.KINDS), set(draw.KINDS))
        limits = {s: {'search': a, 'download': b} for s, (a, b) in standins.LIMITS.items()}
        got = hr.forecast(limits)
        self.assertEqual((got['titles'], got['tight'], got['days']), (100, ('drunkenslug', 'search'), 1.43))
        self.assertEqual(got['by']['ninjacentral']['download'], 300)


if __name__ == '__main__':
    unittest.main()

"""Tests for the connection peaks a check records (#379, spec #369 stories 38-41): a quick check, a Drill-down and a full
check, each in its fake world (test_quickcheck.CheckWorld, test_fullcheck.FullWorld) with a fake AltMount on loopback
that answers its login and its pool metrics as AltMount v0.4.0 does (~/kaijuflow-notes/research/altmount-connection-facts.md).
KaijuFlow's checks' peak comes from its play_check lines (`conns`, `conns_cap`), as in the integration scenario
play-check-lines-carry-the-checks-connection-peak.
    python3 -I -m unittest discover -s tools/brain -p 'test_peaks.py'
"""
import base64
import datetime
import hashlib
import hmac
import http.server
import json
import os
import sqlite3
import threading
import time
import unittest

import brainreport as br
import brainrun
import evidence
import fullcheck
import peaks
import test_drill
from test_diagnosis import casebook_copy
from test_evidence import WITCHER, FailedPlayWorld, run_failed_check
from test_fullcheck import FOLDER as FULL_FOLDER, FullWorld, full_cfg, run_full
from test_quickcheck import CheckWorld, check_cfg, read, run_check

USER, PASSWORD, TOKEN = 'kaijuflow', 'not-a-real-password', 'tok-1'
JWT_SECRET, API_KEY, USER_ID = 'not-a-real-jwt-secret', 'not-a-real-api-key-32-characters', 'kaijuflow-user-id'
IDLE, MAX = 2, 20  # AltMount's warm sessions between plays, and its provider's max_connections


class FakeAltmount:
    """AltMount's login (`POST /api/auth/login`, the token as a `JWT` cookie) and pool metrics
    (`GET /api/system/pool/metrics`, refused without the token). `used` is its used_connections now; `expire()` makes
    the next metrics read answer 401 once, as after AltMount restarts. With `secret` (its JWT_SECRET) it also takes a
    token it never gave, as AltMount v0.4.0 does (go-pkgz/auth v2.0.0 token.Get): an HS256 JWT signed with the secret,
    one audience, and a `user.id` of a user it holds (`users`)."""

    def __init__(self, secret=None, users=()):
        self.used, self.logins, self.reads, self.token, self.expired = IDLE, 0, 0, TOKEN, False
        self.secret, self.users = secret, set(users)
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, body, cookie=None):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                if cookie:
                    self.send_header('Set-Cookie', f'JWT={cookie}; Path=/; HttpOnly')
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
                if self.path != '/api/auth/login' or body != {'username': USER, 'password': PASSWORD}:
                    return self.answer(401, {'success': False})
                fake.logins += 1
                fake.token = f'tok-{fake.logins}'
                return self.answer(200, {'success': True, 'data': {'user': {'username': USER}}}, cookie=fake.token)

            def do_GET(self):
                if self.path != '/api/system/pool/metrics':
                    return self.answer(404, {'success': False})
                cookie = self.headers.get('Cookie') or ''
                if fake.expired or (cookie != f'JWT={fake.token}' and not fake.signed(cookie.removeprefix('JWT='))):
                    fake.expired = False
                    return self.answer(401, {'success': False})
                fake.reads += 1
                return self.answer(200, {'success': True, 'data': {'providers': [
                    {'id': 'p1', 'used_connections': fake.used, 'max_connections': MAX}]}})

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def signed(self, token):
        """True when `token` is a JWT AltMount takes: signed HS256 with its secret, one audience, a user it holds."""
        if not self.secret:
            return False
        try:
            head, body, sig = token.split('.')
            want = hmac.new(self.secret.encode(), f'{head}.{body}'.encode(), hashlib.sha256).digest()
            claims = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
            alg = json.loads(base64.urlsafe_b64decode(head + '=' * (-len(head) % 4)))['alg']
        except (ValueError, KeyError):
            return False
        aud = claims.get('aud')
        return (alg == 'HS256' and hmac.compare_digest(base64.urlsafe_b64encode(want).rstrip(b'=').decode(), sig)
                and (aud == 'altmount-api' or aud == ['altmount-api']) and (claims.get('user') or {}).get('id') in self.users)

    def expire(self):
        self.expired = True

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def kaijuflow_config(test_dir, url):
    """KaijuFlow's test copy config as the reader meets it: its AltMount address and the user it made there."""
    os.makedirs(os.path.join(test_dir, 'config'), exist_ok=True)
    with open(os.path.join(test_dir, 'config', 'config.json'), 'w') as f:
        json.dump({'altmountUrl': url, 'altmountBuiltIn': {'username': USER, 'password': PASSWORD}}, f)


def api_key_config(test_dir, url, secret=JWT_SECRET, users=((USER_ID, API_KEY),)):
    """KaijuFlow's test copy as it is set up today (#405): it reaches its AltMount with `altmountApiKey`, and has no
    `altmountBuiltIn`; the test folder's .env holds AltMount's JWT_SECRET (compose.test.yaml) and AltMount's database
    its users (user_id, api_key)."""
    os.makedirs(os.path.join(test_dir, 'config'), exist_ok=True)
    with open(os.path.join(test_dir, 'config', 'config.json'), 'w') as f:
        json.dump({'altmountUrl': url, 'altmountApiKey': API_KEY}, f)
    with open(os.path.join(test_dir, '.env'), 'w') as f:
        f.write(f'TEST_DIR={test_dir}\n' + (f'JWT_SECRET={secret}\n' if secret else ''))
    db_dir = os.path.join(test_dir, 'altmount-kf', 'config')
    os.makedirs(db_dir, exist_ok=True)
    with sqlite3.connect(os.path.join(db_dir, 'altmount.db')) as db:
        db.execute('CREATE TABLE users (id INTEGER PRIMARY KEY, user_id TEXT UNIQUE NOT NULL, api_key TEXT)')
        db.executemany('INSERT INTO users (user_id, api_key) VALUES (?, ?)', [('someone-else', 'another-key'), *users])
    db.close()


def with_altmount(world_cls):
    """`world_cls` with the fake AltMount: during each play AltMount's pool is at `busy[id]`, until the play's poller has
    read it (until_read: counted, never timed, #1091), else at IDLE; KaijuFlow's log has one more play_check line per play carrying `conns[id]` of 8, before
    the video started, or after it for a title in `overlap` (its Head start's check ran on during the stream)."""
    class World(world_cls):
        def setup(self, fake, test_dir, busy, conns, overlap=(), pool=True):
            self.fake, self.test_dir, self.busy, self.conns, self.overlap, self.pool = fake, test_dir, busy, conns, set(overlap), pool
            self.pool_reads = []  # (thread, used) of each answered read
            return self

        def altmount_pool(self):
            pool = peaks.pool_of(self.test_dir) if self.pool else None
            if pool:
                read_pool = pool.read

                def noted():
                    used, most = read_pool()
                    self.pool_reads.append((threading.get_ident(), used))
                    return used, most
                pool.read = noted
            return pool

        def until_read(self, vid, since):
            """Waits until `busy[vid]` was read after the first `since` reads."""
            self.until_read_by(1, self.busy.get(vid), since, vid)

        def until_read_by(self, need, busy, since, who):
            """Waits until `need` pollers (each play's is a thread of its own) read `busy` after the first `since` reads."""
            give_up = time.monotonic() + 30
            while len({reader for reader, used in self.pool_reads[since:] if used == busy}) < need:
                if time.monotonic() > give_up:
                    raise AssertionError(f'{who}: its connections were not read by {need} poller(s) in 30 s')
                time.sleep(0.002)

        def check_visit(self, kind, vid, pause_s, *rest, step=None):
            t_start, since = self.clock, len(self.pool_reads)
            self.fake.used = self.busy.get(vid, IDLE)
            got = super().check_visit(kind, vid, pause_s, *rest, step=step)
            if vid in self.busy:
                self.until_read(vid, since)
            self.fake.used = IDLE
            if vid in self.conns:
                if vid in self.overlap:
                    self.takes(0.5)
                    t = self.clock
                else:
                    t = t_start + datetime.timedelta(seconds=0.5)
                self.log.append(f'{br.iso(t)} [KAIJU-STEP] ' + json.dumps({
                    'step': 'play_check', 'ref': vid, 'title': 'Other.Source', 'ok': True, 'status': 'verified',
                    'conns': self.conns[vid], 'conns_cap': 8, 'ms': 400, 't': br.iso(t)}))
            return got
    return World


class Fake(unittest.TestCase):
    def setUp(self):
        self.fake = FakeAltmount()
        self.addCleanup(self.fake.close)

    def cfg(self, make=check_cfg):
        cfg = make(self)
        cfg['altmount_poll_s'] = 0.01
        kaijuflow_config(cfg['test_dir'], self.fake.url)
        return cfg


class QuickCheckPeaksTest(Fake):
    def test_the_report_and_peaks_json_hold_both_peaks_per_play_and_overall_and_mark_a_play_with_checks_during_its_stream(self):
        cfg = self.cfg()
        world = with_altmount(CheckWorld)().setup(self.fake, cfg['test_dir'], busy={'tt0000001': 9, 'tt0000002': 14},
                                                  conns={'tt0000001': 3, 'tt0000002': 6}, overlap={'tt0000002'})
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        saved = json.loads(read(os.path.join(folder, peaks.PEAKS_FILE)))
        first, second, third = saved['plays'][:3]
        self.assertEqual((first['label'], first['kaijuflow'], first['altmount']['peak'], first['altmount']['max'], first['overlap']),
                         ('First Film', {'peak': 3, 'cap': 8}, 9, MAX, False))
        self.assertEqual((second['kaijuflow'], second['altmount']['peak'], second['overlap']), ({'peak': 6, 'cap': 8}, 14, True))
        self.assertEqual((third['kaijuflow'], third['altmount']['peak'], third['overlap']), (None, IDLE, False))
        self.assertEqual(saved['overall'], {'kaijuflow': {'peak': 6, 'cap': 8}, 'altmount': {'peak': 14, 'max': MAX}, 'overlapped': 1})
        report = read(os.path.join(folder, 'report.md'))
        self.assertIn('## Connection peaks', report)
        self.assertIn('| First Film | 3 of 8 | 9 of 20 | no |', report)
        self.assertIn('| Second Film | 6 of 8 | 14 of 20 | yes |', report)
        self.assertIn('| Old Film | not recorded | 2 of 20 | no |', report)
        self.assertIn('Overall: Codename: Kaiju checks 6 of 8, AltMount 14 of 20; 1 of 5 plays had Head start checks during the stream.',
                      report)
        self.assertEqual(self.fake.logins, 1, 'one login for the whole check')
        self.assertNotIn(PASSWORD, read(os.path.join(folder, peaks.PEAKS_FILE)) + report)

    def test_a_token_refused_after_altmount_restarts_logs_in_again(self):
        cfg = self.cfg()
        world = with_altmount(CheckWorld)().setup(self.fake, cfg['test_dir'], busy={'tt0000003': 7}, conns={})
        original = world.check_visit

        def visit(kind, vid, pause_s, *rest, step=None):
            if vid == 'tt0000003':
                self.fake.expire()
            return original(kind, vid, pause_s, *rest, step=step)
        world.check_visit = visit
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        saved = json.loads(read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', peaks.PEAKS_FILE)))
        self.assertEqual(saved['plays'][2]['altmount']['peak'], 7)
        self.assertEqual(self.fake.logins, 2)

    def test_with_no_altmount_to_read_the_report_says_so_and_the_check_goes_on(self):
        cfg = self.cfg()
        kaijuflow_config(cfg['test_dir'], 'http://127.0.0.1:9')  # nothing listens there
        world = with_altmount(CheckWorld)().setup(self.fake, cfg['test_dir'], busy={}, conns={'tt0000001': 2})
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        report = read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md'))
        self.assertRegex(report, r'\| First Film \| 2 of 8 \| not read \(\d+ reads failed\) \| no \|')

    def test_a_copy_with_no_altmount_of_its_own_records_none(self):
        cfg = self.cfg()
        world = with_altmount(CheckWorld)().setup(self.fake, cfg['test_dir'], busy={}, conns={}, pool=False)
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        report = read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md'))
        self.assertIn('| First Film | not recorded | not recorded | no |', report)


class ApiKeyCopyPeaksTest(unittest.TestCase):
    """#405: the test copy reaches AltMount with an API key and holds no AltMount user of KaijuFlow's own."""

    def setUp(self):
        self.fake = FakeAltmount(secret=JWT_SECRET, users=[USER_ID, 'someone-else'])
        self.addCleanup(self.fake.close)

    def test_a_copy_reaching_altmount_with_an_api_key_records_altmounts_peak(self):
        cfg = dict(check_cfg(self), altmount_poll_s=0.01)
        api_key_config(cfg['test_dir'], self.fake.url)
        world = with_altmount(CheckWorld)().setup(self.fake, cfg['test_dir'], busy={'tt0000001': 9}, conns={})
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        saved = json.loads(read(os.path.join(folder, peaks.PEAKS_FILE)))
        self.assertEqual(saved['plays'][0]['altmount']['peak'], 9)
        self.assertEqual(saved['overall']['altmount'], {'peak': 9, 'max': MAX})
        report = read(os.path.join(folder, 'report.md'))
        self.assertIn('| First Film | not recorded | 9 of 20 | no |', report)
        self.assertEqual(self.fake.logins, 0, 'no password login: AltMount takes the token as it is')
        everything = ''.join(read(os.path.join(d, f)) for d, _, fs in os.walk(folder) for f in fs)
        self.assertNotIn(JWT_SECRET, everything + out)
        self.assertNotIn(API_KEY, everything + out)


    def test_a_check_whose_preflight_warns_that_altmount_cannot_be_read_says_so_as_it_starts(self):
        cfg = dict(check_cfg(self), altmount_poll_s=0.01)
        api_key_config(cfg['test_dir'], self.fake.url, secret=None)

        class World(with_altmount(CheckWorld)):
            def preflight(self, seen=None, stop_everyday=None):  # the real preflight's AltMount step (#405), the rest as CheckWorld answers it
                out = super().preflight(seen)
                seen['altmount_peaks'] = brainrun.RealIO(cfg).altmount_note()
                return out
        world = World().setup(self.fake, cfg['test_dir'], busy={}, conns={})
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        self.assertIn("AltMount's connection peaks will not be recorded: the test folder's .env holds no JWT_SECRET", out)
        report = read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md'))
        self.assertIn('| First Film | not recorded | not recorded | no |', report)


class DrillDownPeaksTest(Fake):
    def test_a_drill_down_writes_the_peaks(self):
        book = casebook_copy(self)
        root = test_drill.earlier_check(self, book)
        cfg = dict(test_drill.drill_cfg(self, root, book), altmount_poll_s=0.01)
        kaijuflow_config(cfg['test_dir'], self.fake.url)
        world = with_altmount(CheckWorld)(drawn=[WITCHER]).setup(self.fake, cfg['test_dir'], busy={WITCHER[1]: 11},
                                                                 conns={WITCHER[1]: 4})
        code, out = test_drill.run_drill(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(root, '2026-11-25T100000Z-drill-down')
        (play,) = json.loads(read(os.path.join(folder, peaks.PEAKS_FILE)))['plays']
        self.assertEqual((play['kaijuflow'], play['altmount']['peak']), ({'peak': 4, 'cap': 8}, 11))
        self.assertIn(f'| {WITCHER[2]} | 4 of 8 | 11 of 20 | no |', read(os.path.join(folder, 'report.md')))


class PoolReadsTest(Fake):
    """#468: a kept play's evidence folder holds AltMount's pool reads with their times, so a Clue can tell a pool that was
    full during the import from one full during the watch."""
    FOLDER = os.path.join('evidence', '01-the-witcher-s01e01')

    def failed_check(self, at_start=IDLE, at_end=IDLE, url=None):
        """A check whose first play fails: AltMount's pool is at `at_start` at its list request (19:10:20, after the reset) and at
        `at_end` at its end (19:12:32), and at 14 during the plays after it. `url` an AltMount other than the fake."""
        fake, test_dir = self.fake, None

        def in_use(used):  # until a third read is asked: the one before it was asked after `used` was set, and is kept
            fake.used = used
            give_up, answered = time.monotonic() + 5, fake.reads
            while url is None and fake.reads < answered + 3 and time.monotonic() < give_up:
                time.sleep(0.005)

        class World(FailedPlayWorld):
            def altmount_pool(self):
                return peaks.pool_of(test_dir)

            def check_visit(self, kind, vid, pause_s, *rest, step=None):
                first = vid == WITCHER[1]
                in_use(at_start if first else 14)
                got = super().check_visit(kind, vid, pause_s, *rest, step=step)
                in_use(at_end if first else 14)
                return got
        fake.used = at_start  # the poller's first read can come before check_visit
        cfg = self.cfg()
        test_dir = cfg['test_dir']
        kaijuflow_config(test_dir, url or fake.url)
        world = World()
        world.case, world.cases = self, cfg['cases']
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        return os.path.join(cfg['runs_root'], '2026-11-23T191000Z-quick-check')

    def test_a_kept_play_has_its_pool_reads_with_their_times_and_none_of_the_next_plays(self):
        folder = self.failed_check(at_start=20, at_end=3)
        reads = evidence.read(os.path.join(folder, self.FOLDER)).pool
        self.assertIn({'t': '2026-11-23T19:10:20.000Z', 'used': 20, 'max': MAX}, reads)
        self.assertIn({'t': '2026-11-23T19:12:32.000Z', 'used': 3, 'max': MAX}, reads)
        self.assertEqual({r['used'] for r in reads}, {20, 3}, 'the next plays had 14 in use')
        self.assertEqual([r['t'] for r in reads], sorted(r['t'] for r in reads))
        first = json.loads(read(os.path.join(folder, peaks.PEAKS_FILE)))['plays'][0]['altmount']
        self.assertEqual(first, {'peak': 20, 'max': MAX, 'reads': len(reads), 'unread': first['unread']}, 'peaks.json as it was')

    def test_with_no_read_answered_the_folder_is_kept_without_pool_reads(self):
        folder = os.path.join(self.failed_check(url='http://127.0.0.1:9'), self.FOLDER)  # nothing listens there
        self.assertFalse(os.path.exists(os.path.join(folder, evidence.POOL)))
        saved = evidence.read(folder)
        self.assertEqual(saved.pool, [])
        self.assertTrue(saved.steps)

    def test_reads_from_outside_the_plays_window_are_left_out(self):
        _, _, folder, world = run_failed_check(self)
        raw = json.loads(read(os.path.join(folder, 'raw.json')))
        visit = dict(raw['visits'][0], t_start='2026-11-23T19:12:12.663Z', t_end='2026-11-23T19:12:32.000Z')
        times = ['2026-11-23T19:12:12.662Z', '2026-11-23T19:12:12.663Z', '2026-11-23T19:12:20.100Z',
                 '2026-11-23T19:12:32.000Z', '2026-11-23T19:12:32.001Z']
        world.check_answers = lambda: None  # the check's store is gone
        play = {'check': 'c', 'kind': 'quick check', 'visit': visit, 'outcome': raw['outcomes'][0], 'kf_text': '', 'be_text': '',
                'pool': [{'t': t, 'used': n, 'max': MAX} for n, t in enumerate(times)], 'settings': {}, 'commit': None,
                'head': None, 'dirty': False, 'until': '2026-11-23T19:12:40.000Z'}
        rel = evidence.save(os.path.join(folder, 'again'), 1, play, world)
        self.assertEqual([r['used'] for r in evidence.read(os.path.join(folder, 'again', rel)).pool], [1, 2, 3])


class FullCheckPeaksTest(Fake):
    def test_a_full_check_writes_the_peaks_of_every_play_watched(self):
        self.full_check_peaks()

    def test_the_films_played_at_once_see_one_peak_however_late_the_second_film_starts(self):
        self.full_check_peaks(second_film_late_s=0.3)  # #1091: as on a loaded runner

    def full_check_peaks(self, second_film_late_s=0):
        cfg = self.cfg(full_cfg)
        world = with_altmount(FullWorld)()
        played = []
        world.setup(self.fake, cfg['test_dir'], busy={}, conns={})
        # The long film, the second and the third run at once over one pool. The last two draw their titles at the same
        # moment, so each is known by how it is watched, never by its ID. Every key is here from the start: threads read it.
        films = dict.fromkeys((fullcheck.LONG_FILM, fullcheck.SECOND_FILM, fullcheck.THIRD_FILM))
        scene = {}

        def all_play():  # run once, when the last of them plays: the pool is at the highest of the three
            scene.update(busy=max(world.busy[v] for v in films.values()), since=len(world.pool_reads))
            world.fake.used = scene['busy']
        all_playing, all_read = threading.Barrier(len(films), all_play, timeout=30), threading.Barrier(len(films), timeout=30)
        read_alone = world.until_read

        def until_read(vid, since):
            if vid not in films.values():
                return read_alone(vid, since)
            all_playing.wait()  # none of them ends before every one's poller read that peak (#1091)
            world.until_read_by(len(films), scene['busy'], scene['since'], 'the films played at once')
            all_read.wait()
        world.until_read = until_read
        original = world.check_visit
        orig_stress = world.check_visit_stress
        orig_dist = world.check_visit_distributor_stop
        orig_press = world.press_stream

        def record_peak(vid):
            played.append(vid)
            world.busy[vid] = 5 + len(played) % 7
            world.conns[vid] = 1 + len(played) % 5

        def visit(kind, vid, pause_s, watch=None, step=None):
            if watch == fullcheck.SECOND_FILM:
                time.sleep(second_film_late_s)
            # #1300: Scene 3b warm replay replays an already-played title without adding a duplicate check['visits'] entry
            if vid not in world.busy:
                record_peak(vid)
            if watch in films:
                films[watch] = vid
            return original(kind, vid, pause_s, watch, step=step)

        def visit_stress(kind, vid, pause_s, on_phase=None, step=None):
            record_peak(vid)
            films[fullcheck.LONG_FILM] = vid
            t_start, since = world.clock, len(world.pool_reads)
            world.fake.used = world.busy[vid]
            got = orig_stress(kind, vid, pause_s, on_phase=on_phase, step=step)
            world.until_read(vid, since)
            world.fake.used = IDLE
            t = t_start + datetime.timedelta(seconds=0.5)
            world.log.append(f'{br.iso(t)} [KAIJU-STEP] ' + json.dumps({
                'step': 'play_check', 'ref': vid, 'title': 'Other.Source', 'ok': True, 'status': 'verified',
                'conns': world.conns[vid], 'conns_cap': 8, 'ms': 400, 't': br.iso(t)}))
            return got

        def visit_dist(kind, vid, pause_s, stop_fn, step=None):
            record_peak(vid)
            t_start, since = world.clock, len(world.pool_reads)
            world.fake.used = world.busy[vid]
            got = orig_dist(kind, vid, pause_s, stop_fn, step=step)
            world.until_read(vid, since)
            world.fake.used = IDLE
            t = t_start + datetime.timedelta(seconds=0.5)
            world.log.append(f'{br.iso(t)} [KAIJU-STEP] ' + json.dumps({
                'step': 'play_check', 'ref': vid, 'title': 'Other.Source', 'ok': True, 'status': 'verified',
                'conns': world.conns[vid], 'conns_cap': 8, 'ms': 400, 't': br.iso(t)}))
            return got

        def visit_press(stream, kind, watch=None, step=None):
            vid = stream['url'].split('vid=')[-1]
            record_peak(vid)
            t_start, since = world.clock, len(world.pool_reads)
            world.fake.used = world.busy[vid]
            got = orig_press(stream, kind, watch=watch, step=step)
            world.until_read(vid, since)
            world.fake.used = IDLE
            t = t_start + datetime.timedelta(seconds=0.5)
            world.log.append(f'{br.iso(t)} [KAIJU-STEP] ' + json.dumps({
                'step': 'play_check', 'ref': vid, 'title': 'Other.Source', 'ok': True, 'status': 'verified',
                'conns': world.conns[vid], 'conns_cap': 8, 'ms': 400, 't': br.iso(t)}))
            return got

        world.check_visit = visit
        world.check_visit_stress = visit_stress
        world.check_visit_distributor_stop = visit_dist
        world.press_stream = visit_press
        code, out = run_full(cfg, world)
        self.assertEqual(code, 0, out)
        saved = json.loads(read(os.path.join(cfg['runs_root'], FULL_FOLDER, peaks.PEAKS_FILE)))
        # the three films run at once, so any of them may end, and be saved, first (#1091)
        together = list(films.values())
        ids = [p['id'] for p in saved['plays']]
        self.assertEqual([i for i in ids if i not in together], [v for v in played if v not in together], 'every play, in order')
        at = played.index(films[fullcheck.LONG_FILM])
        self.assertCountEqual(ids[at:at + len(together)], together, 'the three films beside each other, where they were played')
        # they share the fake AltMount's pool, so each one's peak is the highest of the three
        expected_busy = [scene['busy'] if v in together else world.busy[v] for v in played]
        by_id = {p['id']: p for p in saved['plays']}
        self.assertEqual([by_id[v]['altmount']['peak'] for v in played], expected_busy)
        self.assertEqual([by_id[v]['kaijuflow']['peak'] for v in played], [world.conns[v] for v in played])
        self.assertEqual(saved['overall']['altmount'], {'peak': max(world.busy.values()), 'max': MAX})
        self.assertIn('## Connection peaks', read(os.path.join(cfg['runs_root'], FULL_FOLDER, 'report.md')))


class ResourcePollerTest(unittest.TestCase):
    def _poll_sequence(self, readings):
        """Runs a real ResourcePoller thread over `readings` (counted via Event, never timed) and returns (summary, poller)."""
        it = iter(readings)
        done = threading.Event()
        base = datetime.datetime(2026, 12, 23, 1, 0, 0, tzinfo=datetime.timezone.utc)
        tick = [0]

        def now():
            tick[0] += 1
            return base + datetime.timedelta(seconds=tick[0])

        def reader():
            try:
                val = next(it)
            except StopIteration:
                done.set()
                return {}
            if isinstance(val, Exception):
                raise val
            return val

        poller = peaks.ResourcePoller(reader, now, every=0.002).start()
        self.assertTrue(done.wait(timeout=5), 'poller did not exhaust test readings in time')
        summary = poller.stop()
        return summary, poller

    def test_poller_collects_samples_per_container_peaks_and_single_sample_total_peak_rss(self):
        # Sample 1: kaiju peaks (200 MB) while altmount is 50 MB -> combined 250 MB
        # Sample 2: altmount peaks (120 MB) while kaiju is 100 MB -> combined 220 MB
        # Sample 3: kaiju 150 MB, altmount 80 MB -> combined 230 MB
        readings = [
            {'kaiju': {'rss_mb': 200.0, 'cpu_s': 10.0}, 'altmount': {'rss_mb': 50.0, 'cpu_s': 5.0}},
            {'kaiju': {'rss_mb': 100.0, 'cpu_s': 11.5}, 'altmount': {'rss_mb': 120.0, 'cpu_s': 6.0}},
            {'kaiju': {'rss_mb': 150.0, 'cpu_s': 13.5}, 'altmount': {'rss_mb': 80.0, 'cpu_s': 6.5}},
        ]
        summary, poller = self._poll_sequence(readings)
        self.assertEqual(len(poller.samples), 3)
        self.assertTrue(all('t' in s and 'containers' in s for s in poller.samples))
        self.assertEqual(summary, {
            'containers': {
                'kaiju': {'peak_rss_mb': 200.0, 'cpu_s': 3.5},
                'altmount': {'peak_rss_mb': 120.0, 'cpu_s': 1.5},
            },
            'total_peak_rss_mb': 250.0,  # peak single-sample sum (200+50), NOT 200+120=320
            'total_cpu_s': 5.0,
            'samples': 3,
        })

    def test_poller_returns_none_when_zero_valid_samples_collected(self):
        summary, poller = self._poll_sequence([{}, RuntimeError('container starting'), None, {}])
        self.assertIsNone(summary)
        self.assertEqual(poller.samples, [])

    def test_poller_clamps_cpu_delta_on_mid_play_container_restart_and_handles_absent_altmount(self):
        # kaiju restarts between sample 2 (12.5 s) and sample 3 (0.8 s), then runs to 3.0 s -> 2.5 + 0 + 2.2 = 4.7 s
        readings = [
            {'kaiju': {'rss_mb': 120.0, 'cpu_s': 10.0}},
            {'kaiju': {'rss_mb': 140.0, 'cpu_s': 12.5}},
            {'kaiju': {'rss_mb': 90.0, 'cpu_s': 0.8}},
            {'kaiju': {'rss_mb': 110.0, 'cpu_s': 3.0}},
        ]
        summary, _ = self._poll_sequence(readings)
        self.assertEqual(summary, {
            'containers': {'kaiju': {'peak_rss_mb': 140.0, 'cpu_s': 4.7}},
            'total_peak_rss_mb': 140.0,
            'total_cpu_s': 4.7,
            'samples': 4,
        })

    def test_cpu_delta_clamp_four_point_boundaries(self):
        # 4-point numeric boundary around wrap threshold prev=10.0: 0/empty, limit-1 (9.0), limit (10.0), limit+1 (11.0)
        self.assertEqual(peaks.cpu_delta_s(0.0, 0.0), 0.0)
        self.assertEqual(peaks.cpu_delta_s(10.0, 9.0), 0.0)
        self.assertEqual(peaks.cpu_delta_s(10.0, 10.0), 0.0)
        self.assertEqual(peaks.cpu_delta_s(10.0, 11.0), 1.0)

        self.assertEqual(peaks.accumulate_cpu_s([]), 0.0)
        self.assertEqual(peaks.accumulate_cpu_s([10.0, 9.0]), 0.0)
        self.assertEqual(peaks.accumulate_cpu_s([10.0, 10.0]), 0.0)
        self.assertEqual(peaks.accumulate_cpu_s([10.0, 11.0]), 1.0)

        # Reaches real production caller ResourcePoller.stop()
        s_below, _ = self._poll_sequence([
            {'kaiju': {'rss_mb': 50.0, 'cpu_s': 10.0}},
            {'kaiju': {'rss_mb': 50.0, 'cpu_s': 9.0}},
        ])
        s_equal, _ = self._poll_sequence([
            {'kaiju': {'rss_mb': 50.0, 'cpu_s': 10.0}},
            {'kaiju': {'rss_mb': 50.0, 'cpu_s': 10.0}},
        ])
        s_above, _ = self._poll_sequence([
            {'kaiju': {'rss_mb': 50.0, 'cpu_s': 10.0}},
            {'kaiju': {'rss_mb': 50.0, 'cpu_s': 11.0}},
        ])
        self.assertEqual(s_below['containers']['kaiju']['cpu_s'], 0.0)
        self.assertEqual(s_equal['containers']['kaiju']['cpu_s'], 0.0)
        self.assertEqual(s_above['containers']['kaiju']['cpu_s'], 1.0)

    def test_sample_count_and_peak_aggregation_four_point_boundaries(self):
        # 4-point numeric boundary around minimum delta sample count (limit=2): 0, 1 (limit-1), 2 (limit), 3 (limit+1)
        s0, _ = self._poll_sequence([])
        self.assertIsNone(s0)

        s1, _ = self._poll_sequence([
            {'kaiju': {'rss_mb': 80.0, 'cpu_s': 5.0}},
        ])
        self.assertEqual(s1['samples'], 1)
        self.assertEqual(s1['containers']['kaiju'], {'peak_rss_mb': 80.0, 'cpu_s': 0.0})
        self.assertEqual(s1['total_peak_rss_mb'], 80.0)
        self.assertEqual(s1['total_cpu_s'], 0.0)

        s2, _ = self._poll_sequence([
            {'kaiju': {'rss_mb': 80.0, 'cpu_s': 5.0}},
            {'kaiju': {'rss_mb': 110.0, 'cpu_s': 6.25}},
        ])
        self.assertEqual(s2['samples'], 2)
        self.assertEqual(s2['containers']['kaiju'], {'peak_rss_mb': 110.0, 'cpu_s': 1.25})
        self.assertEqual(s2['total_peak_rss_mb'], 110.0)
        self.assertEqual(s2['total_cpu_s'], 1.25)

        s3, _ = self._poll_sequence([
            {'kaiju': {'rss_mb': 80.0, 'cpu_s': 5.0}},
            {'kaiju': {'rss_mb': 110.0, 'cpu_s': 6.25}},
            {'kaiju': {'rss_mb': 95.0, 'cpu_s': 8.0}},
        ])
        self.assertEqual(s3['samples'], 3)
        self.assertEqual(s3['containers']['kaiju'], {'peak_rss_mb': 110.0, 'cpu_s': 3.0})
        self.assertEqual(s3['total_peak_rss_mb'], 110.0)
        self.assertEqual(s3['total_cpu_s'], 3.0)


class ContainerResourcesPeaksReportTest(unittest.TestCase):
    def test_check_peaks_write_and_report_lines_include_per_play_and_overall_container_resources(self):
        import tempfile
        import livefeed

        # End-to-end from livefeed.ContainerResources.read -> peaks.ResourcePoller -> check_peaks -> write -> report_lines
        snapshots = [
            {
                '/proc/11/status': 'VmRSS:\t 153600 kB\n',
                '/proc/11/cgroup': '0::/docker-kf\n',
                '/sys/fs/cgroup/docker-kf/cgroup.procs': '11\n',
                '/sys/fs/cgroup/docker-kf/cpu.stat': 'usage_usec 10000000\n',
                '/proc/22/status': 'VmRSS:\t  51200 kB\n',
                '/proc/22/cgroup': '0::/docker-am\n',
                '/sys/fs/cgroup/docker-am/cgroup.procs': '22\n',
                '/sys/fs/cgroup/docker-am/cpu.stat': 'usage_usec 2000000\n',
            },
            {
                '/proc/11/status': 'VmRSS:\t 204800 kB\n',
                '/proc/11/cgroup': '0::/docker-kf\n',
                '/sys/fs/cgroup/docker-kf/cgroup.procs': '11\n',
                '/sys/fs/cgroup/docker-kf/cpu.stat': 'usage_usec 13500000\n',
                '/proc/22/status': 'VmRSS:\t  61440 kB\n',
                '/proc/22/cgroup': '0::/docker-am\n',
                '/sys/fs/cgroup/docker-am/cgroup.procs': '22\n',
                '/sys/fs/cgroup/docker-am/cpu.stat': 'usage_usec 3500000\n',
            },
        ]
        idx = [0]
        done = threading.Event()
        current = {}

        def read_file(path):
            return current[path]

        res_reader = livefeed.ContainerResources(
            {'kaiju': 'kf', 'altmount': 'am'},
            inspect_pid={'kf': 11, 'am': 22}.get,
            read_file=read_file,
        )

        def step_reader():
            i = idx[0]
            if i >= len(snapshots):
                done.set()
                return {}
            current.clear()
            current.update(snapshots[i])
            idx[0] += 1
            return res_reader.read()

        now_base = datetime.datetime(2026, 12, 23, 2, 0, 0, tzinfo=datetime.timezone.utc)
        poller = peaks.ResourcePoller(step_reader, lambda: now_base, every=0.002).start()
        self.assertTrue(done.wait(timeout=5))
        play1_res = poller.stop()

        play2_res = {
            'containers': {'kaiju': {'peak_rss_mb': 180.0, 'cpu_s': 2.0}},
            'total_peak_rss_mb': 180.0,
            'total_cpu_s': 2.0,
            'samples': 4,
        }
        check = {
            'visits': [
                {'label': 'First Film', 'id': 'tt1', 'steps': [], 'altmount_pool': {'peak': 4, 'max': 20, 'reads': 2, 'unread': 0},
                 'container_resources': play1_res},
                {'label': 'Second Film', 'id': 'tt2', 'steps': [], 'altmount_pool': None,
                 'container_resources': play2_res},
                {'label': 'Third Film', 'id': 'tt3', 'steps': [], 'altmount_pool': None,
                 'container_resources': None},
            ],
        }
        data = peaks.check_peaks(check)
        self.assertEqual(data['plays'][0]['container_resources'], play1_res)
        self.assertEqual(data['plays'][1]['container_resources'], play2_res)
        self.assertIsNone(data['plays'][2]['container_resources'])
        self.assertEqual(data['overall']['container_resources'], {
            'containers': {
                'kaiju': {'peak_rss_mb': 200.0, 'cpu_s': 5.5, 'peak_cpu_s': 3.5},
                'altmount': {'peak_rss_mb': 60.0, 'cpu_s': 1.5, 'peak_cpu_s': 1.5},
            },
            'total_peak_rss_mb': 260.0,
            'total_cpu_s': 7.0,
            'samples': 6,
        })

        with tempfile.TemporaryDirectory() as td:
            peaks.write(td, data)
            saved = json.loads(read(os.path.join(td, peaks.PEAKS_FILE)))
            self.assertEqual(saved, data)

        report = '\n'.join(peaks.report_lines(data))
        self.assertIn('## Connection peaks', report)
        self.assertIn('## Container resources', report)
        self.assertIn('| Play | kaiju RAM / CPU | altmount RAM / CPU | Total peak RAM | Total CPU |', report)
        self.assertIn('| First Film | 200.0 MB / 3.50 s | 60.0 MB / 1.50 s | 260.0 MB | 5.00 s |', report)
        self.assertIn('| Second Film | 180.0 MB / 2.00 s | not running | 180.0 MB | 2.00 s |', report)
        self.assertIn('| Third Film | not recorded | not recorded | not recorded | not recorded |', report)
        self.assertIn('Overall: peak RAM 260.0 MB total (kaiju 200.0 MB, altmount 60.0 MB); '
                      'total CPU 7.00 s (kaiju 5.50 s, altmount 1.50 s) across 6 samples.', report)

    def test_backwards_compatible_when_container_resources_missing_or_none(self):
        for visits in (
            [{'label': 'Old Film', 'id': 'tt1', 'steps': [], 'altmount_pool': None}],
            [{'label': 'Old Film', 'id': 'tt1', 'steps': [], 'altmount_pool': None, 'container_resources': None}],
        ):
            data = peaks.check_peaks({'visits': visits})
            self.assertEqual(set(data['overall'].keys()), {'kaijuflow', 'altmount', 'overlapped'})
            self.assertNotIn('container_resources', data['plays'][0])
            report = '\n'.join(peaks.report_lines(data))
            self.assertIn('## Connection peaks', report)
            self.assertNotIn('## Container resources', report)

    def test_quickcheck_render_report_includes_container_resources_section_when_present(self):
        import quickcheck as qc
        cfg = check_cfg(self)
        world = CheckWorld()
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        meta = json.loads(read(os.path.join(folder, 'meta.json')))
        raw = json.loads(read(os.path.join(folder, 'raw.json')))
        check = {**meta, **raw, 'folder': os.path.basename(folder)}
        check['visits'][0]['container_resources'] = {
            'containers': {'kaiju': {'peak_rss_mb': 142.5, 'cpu_s': 4.25}},
            'total_peak_rss_mb': 142.5,
            'total_cpu_s': 4.25,
            'samples': 5,
        }
        rendered = qc.render_report(check, check['outcomes'])
        self.assertIn('## Connection peaks', rendered)
        self.assertIn('## Container resources', rendered)
        self.assertIn('| First Film | 142.5 MB / 4.25 s | 142.5 MB | 4.25 s |', rendered)
        self.assertIn('Overall: peak RAM 142.5 MB total (kaiju 142.5 MB); total CPU 4.25 s (kaiju 4.25 s) across 5 samples.', rendered)

    def test_overall_container_resources_deduplicates_overlapping_scene_1_visits(self):
        # Scene 1 concurrent topology: second_film and third_film finish inside long_film and may appear
        # before long_film in check['visits']. Overall CPU and sample counts must not double/triple-count.
        def res(rss, cpu, samples):
            return {
                'containers': {'kaiju': {'peak_rss_mb': rss, 'cpu_s': cpu}},
                'total_peak_rss_mb': rss,
                'total_cpu_s': cpu,
                'samples': samples,
            }

        visits = [
            # third_film finishes first (nested inside long_film & second_film)
            {'label': 'Third Film', 'id': 'tt3', 'steps': [], 'altmount_pool': None,
             't_start': '2026-12-23T10:02:15.000Z', 't_end': '2026-12-23T10:03:45.000Z',
             'container_resources': res(250.0, 15.0, 90)},
            # second_film finishes second (nested inside long_film)
            {'label': 'Second Film', 'id': 'tt2', 'steps': [], 'altmount_pool': None,
             't_start': '2026-12-23T10:01:30.000Z', 't_end': '2026-12-23T10:05:30.000Z',
             'container_resources': res(220.0, 40.0, 240)},
            # long_film finishes last (covers 10:00:00..10:10:00)
            {'label': 'Long Film', 'id': 'tt1', 'steps': [], 'altmount_pool': None,
             't_start': '2026-12-23T10:00:00.000Z', 't_end': '2026-12-23T10:10:00.000Z',
             'container_resources': res(200.0, 40.0, 600)},
            # Adjacent non-overlapping visit right at 10:10:00..10:11:10
            {'label': 'Fourth Film', 'id': 'tt4', 'steps': [], 'altmount_pool': None,
             't_start': '2026-12-23T10:10:00.000Z', 't_end': '2026-12-23T10:11:10.000Z',
             'container_resources': res(150.0, 5.0, 70)},
        ]
        overall = peaks.check_peaks({'visits': visits})['overall']['container_resources']
        self.assertEqual(overall['containers']['kaiju']['cpu_s'], 45.0)
        self.assertEqual(overall['total_cpu_s'], 45.0)
        self.assertEqual(overall['samples'], 670)
        # RAM peak still takes max across all plays including nested concurrent plays
        self.assertEqual(overall['containers']['kaiju']['peak_rss_mb'], 250.0)
        self.assertEqual(overall['total_peak_rss_mb'], 250.0)

        # 4-point overlap boundary around boundary t=10 s (base window [0, 10]):
        # nested ([2, 8] -> +0), partial overlap ([9, 19] -> +90% = 9.0), adjacent ([10, 20] -> +100% = 10.0),
        # disjoint ([11, 21] -> +100% = 10.0).
        base = res(100.0, 10.0, 10)
        b_win = ('2026-12-23T10:00:00.000Z', '2026-12-23T10:00:10.000Z')
        for label, win, want_cpu, want_samples in (
            ('nested', ('2026-12-23T10:00:02.000Z', '2026-12-23T10:00:08.000Z'), 10.0, 10),
            ('overlap_1s', ('2026-12-23T10:00:09.000Z', '2026-12-23T10:00:19.000Z'), 19.0, 19),
            ('adjacent', ('2026-12-23T10:00:10.000Z', '2026-12-23T10:00:20.000Z'), 20.0, 20),
            ('disjoint', ('2026-12-23T10:00:11.000Z', '2026-12-23T10:00:21.000Z'), 20.0, 20),
        ):
            with self.subTest(boundary=label):
                got = peaks.overall_container_resources([base, res(100.0, 10.0, 10)], intervals=[b_win, win])
                self.assertEqual(got['total_cpu_s'], want_cpu)
                self.assertEqual(got['samples'], want_samples)


if __name__ == '__main__':
    unittest.main()

"""Tests for the Clues of #284 (spec #279): the NNTP tool's provider read from the test copy's AltMount config, AltMount's
raw answer for an import, and the live read-only Clues (a full STAT sweep, a yEnc CRC check), tried on recorded NNTP
answers (fixtures/2026-11-24-live-clues/README.md) and run once right after a check with a failure.
    python3 -I -m unittest discover -s tools/brain -p 'test_clues.py'
"""
import copy
import http.server
import io
import json
import os
import re
import shutil
import tempfile
import threading
import unicodedata
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

import allowance
import brainreport
import brainrun
import clues
import diagnosis
import evidence
import indexer_standin
import nntp
import yenc
from test_evidence import ALTHUB_KEY, CHECK, FRAMESTOR, NINJACENTRAL_KEY, TWICE, FailedPlayWorld
from test_quickcheck import DRAWN, CheckWorld, check_cfg, read, run_check
from test_diagnosis import (TOM_JERRY, NOGRP, WALKING_DEAD, CAT_IN_HAT, CAT_DRILL, ROCKY, DDL_IL, LION_KING, LION_4K4U, BLOOM, BY_NAME, CTRLHD, GRAB_PAST, IVY, LOG_CUT, RENT_EXTRAS, STAR_WARS_ONE_FILE, TRASH, DEAD_PACK, GHOST, HEAVENS, HHWEB, IMPORT_STALL, IRON_GIANT, POF, READ_ERROR, SIC, SOUL_MATE, TWILIGHT, TWO_REFUSALS,
                            WIRE_S0407, ERAI, INUYASHA, SLAM_DUNK, SLAM_IVY, casebook_copy)
from test_search_ping import WRONG_KEY, captured, free_port
from test_settings import SECRET, make_copies, put_limits, tempdir

HERE = os.path.dirname(os.path.abspath(__file__))
LIVE = os.path.join(HERE, 'fixtures', '2026-11-24-live-clues')
PLAYWEB = 'The Witcher S01E01 The Ends Beginning 2160p NF WEB-DL DD 5 1 Atmos DoVi HDR H 265-playWEB'
SIC_NZB = os.path.join(LIVE, 'sic-asrequested.nzb')  # every article there, its sampled bodies whole
DEAD_NZB = os.path.join(LIVE, 'aaf-tz-s02e06-dead.nzb')  # its articles gone from the provider
# The Clues this file tries on two captures (test_diagnosis.CLUE_CAPTURES tries the others).
TRIED_HERE = ('altmount-refused-import', 'segment-crc-bad', 'rar-volume-start-unsigned', 'season-pack-search',
              'nzb-segments-listed-twice')


def recorded():
    with open(os.path.join(LIVE, 'answers.json')) as f:
        return json.load(f)


def nfo_lines():
    """The recorded body of a real 2538-byte .nfo article, as BODY gives it (dot-unstuffed lines)."""
    with open(os.path.join(LIVE, 'nfo-article.yenc'), 'rb') as f:
        return f.read().split(b'\r\n')[:-1]


class Replay:
    """A Usenet that gives the recorded answers, in the order they were recorded, and refuses anything it has no
    recorded answer for (a real server would not have answered it the way a guess would)."""

    def __init__(self, answers=None):
        self.answers = copy.deepcopy(answers or recorded())
        self.closed, self.asked = False, 0

    def _next(self, kind, mid):
        left = self.answers[kind].get(mid)
        if not left:
            raise AssertionError(f'no recorded {kind} answer left for {mid}')
        self.asked += 1
        return left.pop(0)

    def stat(self, mids):
        assert not self.closed
        return [self._next('stat', m) for m in mids]

    def body(self, mid):
        assert not self.closed
        return self._next('body', mid)

    def start(self, mid):
        assert not self.closed
        return self._next('start', mid)

    def close(self):
        self.closed = True


class Kept:
    """An evidence folder that kept one NZB, for a live Clue asked about it directly."""

    def __init__(self, path):
        with open(path, 'rb') as f:
            self.body = f.read()

    def nzb(self, release):
        return self.body


def put_app_config(td, data):
    """Writes `<td >/config/config.json` (a dict as JSON, or raw text for broken-file tests)."""
    path = os.path.join(td, 'config', 'config.json')
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        if isinstance(data, str):
            f.write(data)
        else:
            json.dump(data, f)
    return path


class ProviderTest(unittest.TestCase):
    APP_USER = 'PLANTED-APP-USER-9911'
    APP_PASS = 'PLANTED-APP-PASS-9911'
    APP_HOST = 'app-news.example'

    def _app_provider(self, **overrides):
        p = {'id': 'p1', 'name': 'Main', 'host': self.APP_HOST, 'port': 443, 'useTLS': True,
             'username': self.APP_USER, 'password': self.APP_PASS, 'enabled': True, 'type': 'pool'}
        p.update(overrides)
        return p

    def test_the_app_settings_provider_wins_over_altmounts_file(self):
        td = make_copies(self)
        put_app_config(td, {'healthChecks': {'providers': [self._app_provider()]}})
        self.assertEqual(nntp.provider(test_dir=td), (self.APP_HOST, 443, self.APP_USER, self.APP_PASS))

    def test_the_app_settings_provider_works_without_altmounts_file(self):
        td = tempdir(self)
        put_app_config(td, {'healthChecks': {'providers': [self._app_provider(port=0, type=None)]}})
        self.assertEqual(nntp.provider(test_dir=td), (self.APP_HOST, 563, self.APP_USER, self.APP_PASS))

    def test_app_provider_picks_the_first_switched_on_non_backup_with_an_address(self):
        td = tempdir(self)
        put_app_config(td, {'healthChecks': {'providers': [
            self._app_provider(host='off.example', enabled=False),
            self._app_provider(host='no-enabled.example', enabled=None),
            self._app_provider(host='backup.example', type='backup'),
            self._app_provider(host='', enabled=True),
            self._app_provider(host='   ', enabled=True),
            'not-a-dict',
            self._app_provider(host='first-good.example', port=563, username='u1', password='p1'),
            self._app_provider(host='second-good.example', port=563, username='u2', password='p2'),
        ]}})
        self.assertEqual(nntp.provider(test_dir=td), ('first-good.example', 563, 'u1', 'p1'))

    def test_without_a_qualifying_app_provider_altmounts_file_is_the_fallback(self):
        cases = [
            ('none switched on', {'healthChecks': {'providers': [self._app_provider(enabled=False)]}}),
            ('only a backup', {'healthChecks': {'providers': [self._app_provider(type='backup')]}}),
            ('empty address', {'healthChecks': {'providers': [self._app_provider(host='')]}}),
            ('whitespace address', {'healthChecks': {'providers': [self._app_provider(host='  ')]}}),
            ('broken json', '{"healthChecks": {"providers": [{"host": "' + self.APP_HOST + '", "password": "' + self.APP_PASS + '"'),
            ('non-object json', '[]'),
            ('missing app file', None),
        ]
        for label, payload in cases:
            with self.subTest(case=label):
                td = make_copies(self)
                app_path = os.path.join(td, 'config', 'config.json')
                if payload is None:
                    os.remove(app_path)
                else:
                    put_app_config(td, payload)
                self.assertEqual(nntp.provider(test_dir=td), ('news.example', 563, SECRET, SECRET))

    def test_with_neither_file_holding_a_provider_says_plainly_what_is_missing_and_leaks_no_login(self):
        cases = [
            ('none switched on', {'healthChecks': {'providers': [self._app_provider(enabled=False)]}}, 'no enabled main provider'),
            ('only a backup', {'healthChecks': {'providers': [self._app_provider(type='backup')]}}, 'no enabled main provider'),
            ('empty address', {'healthChecks': {'providers': [self._app_provider(host='')]}}, 'no enabled main provider'),
            ('broken json', '{"healthChecks": {"providers": [{"host": "' + self.APP_HOST + '", "username": "'
             + self.APP_USER + '", "password": "' + self.APP_PASS + '"', 'not valid JSON'),
            ('non-object json', '[]', 'not a JSON object'),
        ]
        for label, payload, want in cases:
            with self.subTest(case=label):
                td = tempdir(self)
                put_app_config(td, payload)
                with self.assertRaises(ValueError) as e:
                    nntp.provider(test_dir=td)
                msg = str(e.exception)
                self.assertIn('config/config.json', msg)
                self.assertIn('altmount-kf/config/config.yaml', msg)
                self.assertIn(want, msg)
                for secret in (self.APP_HOST, self.APP_USER, self.APP_PASS):
                    self.assertNotIn(secret, msg)

    def test_the_test_folder_is_test_dir_when_set(self):
        td = tempdir(self)
        put_app_config(td, {'healthChecks': {'providers': [self._app_provider()]}})
        with mock.patch.dict(os.environ, {'TEST_DIR': td}):
            self.assertEqual(nntp.provider(), (self.APP_HOST, 443, self.APP_USER, self.APP_PASS))

    def test_a_missing_config_names_both_files_it_looked_for(self):
        with self.assertRaises(FileNotFoundError) as e:
            nntp.provider(test_dir='/nonexistent-test-dir')
        self.assertIn('config/config.json', str(e.exception))
        self.assertIn('altmount-kf/config/config.yaml', str(e.exception))

    def test_altmount_fallback_with_only_backup_or_empty_host_fails_plainly(self):
        td = tempdir(self)
        am = os.path.join(td, 'altmount-kf', 'config', 'config.yaml')
        os.makedirs(os.path.dirname(am), exist_ok=True)
        with open(am, 'w') as f:
            f.write(f'providers:\n    - host: {self.APP_HOST}\n      username: {self.APP_USER}\n'
                    f'      password: {self.APP_PASS}\n      enabled: true\n      is_backup_provider: true\n'
                    f'    - host: ""\n      enabled: true\n      is_backup_provider: false\n')
        with self.assertRaises(ValueError) as e:
            nntp.provider(test_dir=td)
        msg = str(e.exception)
        self.assertIn('config/config.json is missing', msg)
        self.assertIn('altmount-kf/config/config.yaml names no enabled main provider', msg)
        for secret in (self.APP_HOST, self.APP_USER, self.APP_PASS):
            self.assertNotIn(secret, msg)

    def test_check_command_logs_in_once_names_source_and_prints_no_login(self):
        td = tempdir(self)
        put_app_config(td, {'healthChecks': {'providers': [self._app_provider()]}})
        FakeServer.opened = []
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(nntp, 'Conn', FakeServer), mock.patch.dict(os.environ, {'TEST_DIR': td}), \
                mock.patch('sys.stdout', out), mock.patch('sys.stderr', err):
            code = nntp.main(['check'])
        self.assertEqual(code, 0)
        self.assertEqual(FakeServer.opened, [(self.APP_HOST, 443, self.APP_USER, self.APP_PASS)])
        text = out.getvalue() + err.getvalue()
        self.assertIn('config/config.json', out.getvalue())
        for secret in (self.APP_HOST, self.APP_USER, self.APP_PASS):
            self.assertNotIn(secret, text)

    def test_check_command_failure_prints_no_login(self):
        class Refused(FakeServer):
            def __init__(self, host, port, user, pw):
                raise AssertionError('auth failed')

        class Unreachable(FakeServer):
            def __init__(self, host, port, user, pw):
                raise OSError(f'cannot reach {host} as {user}:{pw}')

        td = tempdir(self)
        put_app_config(td, {'healthChecks': {'providers': [self._app_provider()]}})
        for label, conn_cls, want in (('auth', Refused, 'auth failed'), ('network', Unreachable, 'connection error')):
            with self.subTest(failure=label):
                out, err = io.StringIO(), io.StringIO()
                with mock.patch.object(nntp, 'Conn', conn_cls), mock.patch.dict(os.environ, {'TEST_DIR': td}), \
                        mock.patch('sys.stdout', out), mock.patch('sys.stderr', err):
                    code = nntp.main(['check'])
                self.assertEqual(code, 1)
                self.assertIn(want, err.getvalue())
                for secret in (self.APP_HOST, self.APP_USER, self.APP_PASS):
                    self.assertNotIn(secret, out.getvalue() + err.getvalue())


class FakeServer:
    """Stands in for nntp.Conn at the network's edge: keeps the login it was opened with, answers STAT 223."""
    opened = []

    def __init__(self, host, port, user, pw):
        FakeServer.opened.append((host, port, user, pw))
        self.sent, self.s = [], self
        self.f = None

    def sendall(self, data):
        self.sent.append(data)

    def line(self):
        return '223 0 <x>'

    def cmd(self, c):
        return '223 0 <x>' if c.startswith('STAT ') else '205 bye'

    def close(self):
        pass


class RealConnectionTest(unittest.TestCase):
    APP_LOGIN = ('app-news.example', 443, 'PLANTED-APP-USER-77', 'PLANTED-APP-PASS-77')

    def _td_with_app_provider(self, with_altmount=True):
        td = make_copies(self) if with_altmount else tempdir(self)
        host, port, user, pw = self.APP_LOGIN
        put_app_config(td, {'healthChecks': {'providers': [
            {'id': 'p0', 'host': 'bak.example', 'port': 563, 'username': 'b', 'password': 'b', 'enabled': True, 'type': 'backup'},
            {'id': 'p1', 'host': host, 'port': port, 'username': user, 'password': pw, 'enabled': True, 'type': 'pool'},
        ]}})
        return td

    def _tiny_nzb(self, td):
        path = os.path.join(td, 'sample.nzb')
        with open(path, 'w') as f:
            f.write('<?xml version="1.0" encoding="utf-8"?>'
                    '<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">'
                    '<file poster="p" date="1" subject="[1/1] - &quot;set.001&quot; yEnc (1/1)">'
                    '<segments><segment bytes="10" number="1">seg1@example</segment></segments>'
                    '</file></nzb>')
        return path

    def test_the_checks_connection_logs_in_to_the_app_settings_provider_at_its_first_command_only(self):
        td = self._td_with_app_provider(with_altmount=True)
        FakeServer.opened = []
        with mock.patch.object(nntp, 'Conn', FakeServer):
            usenet = brainrun.RealIO({'test_dir': td}).usenet()
            self.assertEqual(FakeServer.opened, [])
            self.assertEqual(usenet.stat(['a@b', 'c@d']), [223, 223])
            usenet.stat(['e@f'])
            usenet.close()
        self.assertEqual(FakeServer.opened, [self.APP_LOGIN])

    def test_the_checks_connection_falls_back_to_altmounts_file_when_app_settings_has_no_provider(self):
        td = make_copies(self)
        FakeServer.opened = []
        with mock.patch.object(nntp, 'Conn', FakeServer):
            usenet = brainrun.RealIO({'test_dir': td}).usenet()
            self.assertEqual(FakeServer.opened, [])
            self.assertEqual(usenet.stat(['a@b', 'c@d']), [223, 223])
            usenet.close()
        self.assertEqual(FakeServer.opened, [('news.example', 563, SECRET, SECRET)])

    def test_live_clues_records_a_plain_error_with_no_login_when_settings_are_broken(self):
        td = tempdir(self)
        host, _port, user, pw = self.APP_LOGIN
        put_app_config(td, f'{{"healthChecks": {{"providers": [{{"host": "{host}", "username": "{user}", "password": "{pw}"')
        run_dir = tempdir(self)
        ev_dir = os.path.join(run_dir, evidence.DIR, '01-play')
        shutil.copytree(WALKING_DEAD, ev_dir)
        os.remove(os.path.join(ev_dir, evidence.LIVE))
        asked = diagnosis.live_clues(run_dir, brainrun.RealIO({'test_dir': td}).usenet)
        self.assertEqual(asked, 0)
        live = json.loads(read(ev_dir, evidence.LIVE))
        self.assertIn('config/config.json', live['error'])
        self.assertIn('altmount-kf/config/config.yaml', live['error'])
        for secret in (host, user, pw):
            self.assertNotIn(secret, json.dumps(live))

    def test_usenet_without_explicit_login_reads_app_settings_from_test_dir(self):
        td = self._td_with_app_provider(with_altmount=False)
        FakeServer.opened = []
        with mock.patch.dict(os.environ, {'TEST_DIR': td}):
            usenet = nntp.Usenet(connect=FakeServer)
            self.assertEqual(usenet.stat(['a@b']), [223])
            usenet.close()
        self.assertEqual(FakeServer.opened, [self.APP_LOGIN])

    def test_rarorder_logs_in_through_app_settings_and_prints_no_login(self):
        import rarorder
        td = self._td_with_app_provider(with_altmount=False)
        nzb = self._tiny_nzb(td)
        FakeServer.opened = []
        out = io.StringIO()
        with mock.patch.object(nntp, 'Conn', OneArticleServer), mock.patch.dict(os.environ, {'TEST_DIR': td}), \
                mock.patch('sys.stdout', out):
            rarorder.main([nzb])
        self.assertTrue(FakeServer.opened)
        self.assertEqual(set(FakeServer.opened), {self.APP_LOGIN})
        rows = json.loads(out.getvalue())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], 'set.001')
        for secret in (self.APP_LOGIN[0], self.APP_LOGIN[2], self.APP_LOGIN[3]):
            self.assertNotIn(secret, out.getvalue())

    def test_statcheck_logs_in_through_app_settings_and_prints_no_login(self):
        import statcheck
        td = self._td_with_app_provider(with_altmount=False)
        nzb = self._tiny_nzb(td)
        FakeServer.opened = []
        out = io.StringIO()
        with mock.patch.object(nntp, 'Conn', FakeServer), mock.patch.dict(os.environ, {'TEST_DIR': td}), \
                mock.patch('sys.stdout', out):
            statcheck.main([nzb])
        self.assertTrue(FakeServer.opened)
        self.assertEqual(set(FakeServer.opened), {self.APP_LOGIN})
        rep = json.loads(out.getvalue())
        self.assertEqual((rep['articles'], rep['missing']), (1, 0))
        for secret in (self.APP_LOGIN[0], self.APP_LOGIN[2], self.APP_LOGIN[3]):
            self.assertNotIn(secret, out.getvalue())

    def test_rarorder_and_statcheck_fall_back_to_altmounts_file_when_app_settings_has_no_provider(self):
        import rarorder
        import statcheck
        td = make_copies(self)
        nzb = self._tiny_nzb(td)
        for tool, conn_cls in ((rarorder, OneArticleServer), (statcheck, FakeServer)):
            with self.subTest(tool=tool.__name__):
                FakeServer.opened = []
                out = io.StringIO()
                with mock.patch.object(nntp, 'Conn', conn_cls), mock.patch.dict(os.environ, {'TEST_DIR': td}), \
                        mock.patch('sys.stdout', out):
                    tool.main([nzb])
                self.assertEqual(set(FakeServer.opened), {('news.example', 563, SECRET, SECRET)})
                self.assertNotIn(SECRET, out.getvalue())


class OneArticleServer(FakeServer):
    """Stands in for nntp.Conn: answers one BODY with the real 2538-byte .nfo article, dot-stuffed as a server sends it."""

    def __init__(self, *login):
        super().__init__(*login)
        body = b''.join((b'.' + ln if ln.startswith(b'.') else ln) + b'\r\n' for ln in nfo_lines())
        self.f = io.BytesIO(b'222 0 <nfo@x> body\r\n' + body + b'.\r\n')

    def line(self):
        return self.f.readline().decode('latin-1').strip()


class StartTest(unittest.TestCase):
    """nntp.Usenet.start: the byte an article begins at in its file and its first bytes, the rest read and dropped."""

    def test_the_start_of_a_real_article_is_its_ypart_begin_and_its_first_decoded_bytes(self):
        usenet = nntp.Usenet(login=('h', 563, 'u', 'p'), connect=OneArticleServer)
        got = usenet.start('nfo@x')
        self.assertEqual(got, {'code': 222, 'begin': 1, 'head': yenc.decode(nfo_lines())[:16].hex()})
        self.assertEqual(usenet._conn.sent, [b'BODY <nfo@x>\r\n'])
        self.assertEqual(usenet._conn.f.read(), b'', 'the whole body was read off the connection')

    def test_an_article_the_server_lacks_gives_its_answer_code_only(self):
        class Lost(FakeServer):
            def line(self):
                return '430 no such article'
        self.assertEqual(nntp.Usenet(login=('h', 563, 'u', 'p'), connect=Lost).start('gone@x'), {'code': 430})


class RarVolumeStartUnsignedTest(unittest.TestCase):
    """rar-volume-start-unsigned on The Walking Dead S05E13's capture (fixtures/2026-12-10-volume-start/): AltMount
    stopped the NOGRP set at 'RAR signature not found'; read live on 2026-12-10 (live-starts.json, its answers to the
    first listed article of each volume), part01 to part23 start with RAR5's signature and part24, listed from article
    2, does not. The answers changed to the edge cases the capture does not hold."""
    ANSWERS = os.path.join(os.path.dirname(WALKING_DEAD), 'live-starts.json')
    PART24 = 'f25-2@fixture'

    def answers(self):
        with open(self.ANSWERS) as f:
            return json.load(f)

    def ask(self, answers=None, folder=WALKING_DEAD, release=NOGRP):
        usenet = Replay(answers or self.answers())
        return clues.run_live('rar-volume-start-unsigned', evidence.read(folder), {'release': release}, usenet), usenet

    def test_the_first_volume_without_a_signature_is_named_with_where_it_was_read_from(self):
        got, usenet = self.ask()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][-2:], [
            '2198a6ba41f3ef3f27ecdd873ca27899.part24.rar, read from article 2 (byte 716801 of the volume): starts '
            'e95759b4ba42ac70, no RAR signature', 'the 23 volumes before it start with one'])
        self.assertEqual(usenet.asked, 24)

    def test_every_volume_starting_with_a_signature_says_no(self):
        answers = self.answers()
        answers['start'][self.PART24] = [{'code': 222, 'begin': 1, 'head': '526172211a0701000000000000000000'}]
        got, _ = self.ask(answers)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][-1], 'each of the 24 RAR volumes starts with a RAR signature')

    def test_a_volume_the_provider_lost_cannot_tell(self):
        answers = self.answers()
        answers['start'][self.PART24] = [{'code': 430}]
        got, _ = self.ask(answers)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('part24.rar article 2: answer 430, not read', got['facts'][-1])

    def test_a_first_volume_listed_whole_without_a_signature_says_no_and_names_it(self):
        # Hypothesis 2 of the Case log: part01, listed from its article 1, is not RAR data. rardecode stops there and
        # never opens part24, so the cut volume is not the cause.
        answers = self.answers()
        answers['start']['f2-1@fixture'] = [{'code': 222, 'begin': 1, 'head': '4d5a9000030000000400000000000000'}]
        got, usenet = self.ask(answers)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][-1], '2198a6ba41f3ef3f27ecdd873ca27899.part01.rar, read from its article 1: starts '
                                           '4d5a900003000000, no RAR signature at its start, and the NZB lists it whole')
        self.assertEqual(usenet.asked, 1)

    def test_a_first_volume_numbered_from_0_counts_as_listed_whole(self):
        answers = self.answers()
        answers['start']['f2-1@fixture'] = [{'code': 222, 'begin': 1, 'head': '4d5a9000030000000400000000000000'}]
        ev = evidence.read(WALKING_DEAD)
        with open(os.path.join(WALKING_DEAD, 'nzbs', NOGRP + '.nzb'), 'rb') as f:
            body = f.read().replace(b'number="1">f2-1@fixture', b'number="0">f2-1@fixture')
        ev.nzb = lambda r: body
        got = clues.run_live('rar-volume-start-unsigned', ev, {'release': NOGRP}, Replay(answers))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_volume_mid_set_listed_whole_without_a_signature_says_no(self):
        answers = self.answers()
        answers['start']['f11-1@fixture'] = [{'code': 222, 'begin': 1, 'head': '00112233445566778899aabbccddeeff'}]
        got, _ = self.ask(answers)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('part10.rar, read from its article 1', got['facts'][-1])

    def test_a_volume_whose_first_listed_article_is_its_start_is_whole_whatever_its_number(self):
        # An NZB that numbers a volume's articles from 2: the article's own =ypart begin says it is the volume's start.
        for name, mid in (('part10', 'f11-1@fixture'), ('part24', self.PART24)):
            with self.subTest(volume=name):
                answers = self.answers()
                answers['start'][mid] = [{'code': 222, 'begin': 1, 'head': '00112233445566778899aabbccddeeff'}]
                ev = evidence.read(WALKING_DEAD)
                with open(os.path.join(WALKING_DEAD, 'nzbs', NOGRP + '.nzb'), 'rb') as f:
                    body = f.read().replace(b'number="1">f11-1@fixture', b'number="2">f11-1@fixture')
                ev.nzb = lambda r: body
                got = clues.run_live('rar-volume-start-unsigned', ev, {'release': NOGRP}, Replay(answers))
                self.assertEqual(got['answer'], 'no', got['facts'])
                self.assertIn(f'{name}.rar, read from its article 2', got['facts'][-1])

    def test_of_two_failed_sets_the_one_without_a_signature_is_read(self):
        # AltMount joins the errors of an NZB's RAR sets into one line. NOGRP's set stopped at another error here, so its
        # cut part24 is not why the other set had no signature.
        nogrp, extras = 'bad volume number', 'RAR signature not found'
        for first, second, answer in ((nogrp, extras, 'no'), (extras, nogrp, 'yes')):
            with self.subTest(nogrp=first):
                ev = evidence.read(WALKING_DEAD)
                ev.am_lines = [line.replace('rardecode: RAR signature not found"', f'rardecode: {first}\\nfailed to iterate RAR '
                                            f'archive \\"extras.part01.rar\\": rardecode: {second}"') for line in ev.am_lines]
                with open(os.path.join(WALKING_DEAD, 'nzbs', NOGRP + '.nzb'), 'rb') as f:
                    body = f.read().replace(b'</nzb>', b'<file poster="p" date="1" subject="[52/52] - &quot;extras.part01.rar'
                                            b'&quot; yEnc (1/1)"><segments><segment bytes="1" number="1">x@fixture</segment>'
                                            b'</segments></file></nzb>')
                ev.nzb = lambda r: body
                answers = self.answers()
                answers['start']['x@fixture'] = [{'code': 222, 'begin': 1, 'head': '00112233445566778899aabbccddeeff'}]
                got = clues.run_live('rar-volume-start-unsigned', ev, {'release': NOGRP}, Replay(answers))
                self.assertEqual(got['answer'], answer, got['facts'])
                self.assertIn('extras.part01.rar, read from its article 1' if answer == 'no' else 'part24.rar, read from '
                              'article 2', '\n'.join(got['facts'][-2:]))

    def test_an_article_too_short_to_hold_a_signature_cannot_tell(self):
        answers = self.answers()
        answers['start'][self.PART24] = [{'code': 222, 'begin': 716801, 'head': '5261'}]
        got, _ = self.ask(answers)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('part24.rar article 2: 2 bytes, too few to hold a RAR signature', got['facts'][-1])

    def test_another_sets_signature_stop_in_the_window_reads_nothing(self):
        ev = evidence.read(IRON_GIANT)
        first = next(line for line in ev.am_lines if 'bad volume number' in line)
        ev.am_lines.append(first[:first.index(' time=')] + ' time=x level=ERROR msg="Skipping RAR archive group after '
                           'failed analysis" error="failed to iterate RAR archive \\"0a1b.part01.rar\\": rardecode: RAR '
                           'signature not found" first_file=0a1b.part01.rar')
        usenet = Replay({'start': {}})
        got = clues.run_live('rar-volume-start-unsigned', ev, {'release': POF}, usenet)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(usenet.asked, 0)

    def test_a_set_altmount_stopped_otherwise_is_not_read(self):
        got, usenet = self.ask(folder=IRON_GIANT, release=POF)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(usenet.asked, 0)

    def test_after_a_check_its_kept_answer_is_read_and_a_source_not_asked_cannot_tell(self):
        ev = evidence.read(WALKING_DEAD)
        got = clues.run('rar-volume-start-unsigned', ev, {'release': NOGRP})
        self.assertEqual(got['answer'], 'yes', got['facts'])
        ev.live['clues'].pop('rar-volume-start-unsigned')
        got = clues.run('rar-volume-start-unsigned', ev, {'release': NOGRP})
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('not among the live Clues asked after this check', got['facts'][0])
        ev.live.clear()
        got = clues.run('rar-volume-start-unsigned', ev, {'release': NOGRP})
        self.assertIn('the live Clues did not run after this check', got['facts'][0])


class RarVolumeStartUnlistedTest(unittest.TestCase):
    """rar-volume-start-unlisted on The Walking Dead S05E13's capture: the NZB (scrubbed, five articles a file kept)
    lists 25 files of the post's 51, the last, part24.rar, from its article 2. rar-volume-start-unsigned, asked live
    after that check, says which volume failed. The NZB, the log and that answer changed to the edge cases the capture
    does not hold."""
    NZB = os.path.join(WALKING_DEAD, 'nzbs', NOGRP + '.nzb')

    def ask(self, nzb=None, drop=()):
        ev = evidence.read(WALKING_DEAD)
        ev.am_lines = [line for line in ev.am_lines if not any(d in line for d in drop)]
        if nzb is not None:
            ev.nzb = lambda r: nzb
        return clues.run('rar-volume-start-unlisted', ev, {'release': NOGRP})

    def test_the_volume_listed_without_its_start_and_the_files_left_out_are_given(self):
        got = self.ask()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(any(f.startswith('asked live at 2026-12-1') for f in got['facts']), got['facts'])
        self.assertEqual(len(got['facts']), len(set(got['facts'])), got['facts'])
        self.assertEqual([f for f in got['facts'] if not f.startswith(('asked live', 'BODY'))][-5:], [
            '1 of the 24 RAR volumes the NZB lists lacks its article 1:',
            '2198a6ba41f3ef3f27ecdd873ca27899.part24.rar: listed from article 2, 5 of its 293 articles',
            'the NZB lists 25 files of the 51 its subjects number',
            '2198a6ba41f3ef3f27ecdd873ca27899.part24.rar, read from article 2 (byte 716801 of the volume): starts '
            'e95759b4ba42ac70, no RAR signature', 'the 23 volumes before it start with one'])

    def test_every_volume_listed_from_article_1_says_no(self):
        with open(self.NZB, 'rb') as f:
            whole = f.read().replace(b'number="2">f25-2@fixture', b'number="1">f25-1@fixture')
        got = self.ask(nzb=whole)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][-1], 'the NZB lists each of the 24 RAR volumes from article 1')

    def test_no_signature_stop_says_no(self):
        self.assertEqual(self.ask(drop=('RAR signature not found',))['answer'], 'no')

    def test_an_nzb_with_no_rar_volume_cannot_tell(self):
        with open(self.NZB, 'rb') as f:
            body = re.sub(rb'\.part(\d+)\.rar', rb'.part\1.bin', f.read())
        got = self.ask(nzb=body)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('lists no volume of the RAR set AltMount stopped', got['facts'][-1])

    def asked_live(self, changed):
        """The capture after its live Clue was asked again on recorded answers, some of them changed."""
        with open(RarVolumeStartUnsignedTest.ANSWERS) as f:
            answers = json.load(f)
        answers['start'].update(changed)
        ev = evidence.read(WALKING_DEAD)
        got = clues.run_live('rar-volume-start-unsigned', ev, {'release': NOGRP}, Replay(answers))
        ev.live['clues']['rar-volume-start-unsigned'] = {NOGRP: {'answer': got['answer'], 'facts': got['facts']}}
        return clues.run('rar-volume-start-unlisted', ev, {'release': NOGRP})

    def test_another_volume_failing_says_no_however_far_altmount_read(self):
        # rardecode reads the volumes several at a time and starts again one by one when one fails, so AltMount can have
        # read part24 (25 segments, as here) in a set that part10, listed whole, broke.
        for name, mid in (('part01', 'f2-1@fixture'), ('part10', 'f11-1@fixture')):
            with self.subTest(volume=name):
                got = self.asked_live({mid: [{'code': 222, 'begin': 1, 'head': '00112233445566778899aabbccddeeff'}]})
                self.assertEqual(got['answer'], 'no', got['facts'])
                self.assertIn(f'{name}.rar, read from its article 1', got['facts'][-1])

    def test_a_volume_the_live_clue_could_not_read_cannot_tell(self):
        got = self.asked_live({'f11-1@fixture': [{'code': 430}]})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_with_no_live_answer_it_cannot_tell_which_volume_failed(self):
        ev = evidence.read(WALKING_DEAD)
        ev.live['clues'].pop('rar-volume-start-unsigned')
        got = clues.run('rar-volume-start-unlisted', ev, {'release': NOGRP})
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('2198a6ba41f3ef3f27ecdd873ca27899.part24.rar: listed from article 2, 5 of its 293 articles', got['facts'])

    def test_a_volume_numbered_from_0_is_not_cut(self):
        with open(self.NZB, 'rb') as f:
            body = f.read().replace(b'number="2">f25-2@fixture', b'number="1">f25-1@fixture').replace(
                b'number="1">f2-1@fixture', b'number="0">f2-0@fixture')
        got = self.ask(nzb=body)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_another_sets_volumes_are_left_out(self):
        with open(self.NZB, 'rb') as f:
            body = f.read().replace(b'</nzb>', b'<file poster="p" date="1" subject="[52/52] - &quot;subs.rar&quot; yEnc '
                                    b'(1/2)"><segments><segment bytes="1" number="2">s@x</segment></segments></file></nzb>')
        got = self.ask(nzb=body)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('1 of the 24 RAR volumes the NZB lists lacks its article 1:', got['facts'])
        self.assertNotIn('subs.rar', '\n'.join(got['facts']))

    def test_only_altmounts_line_for_this_source_counts(self):
        got = self.ask(drop=('msg="Processing failed"',))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_volumes_are_taken_in_the_order_rardecode_opens_them(self):
        nzb = (b'<?xml version="1.0"?><nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">'
               + b''.join(b'<file subject="[%d/3] - &quot;x.%s&quot; yEnc (1/2)"><segments><segment bytes="1" '
                          b'number="1">%s@x</segment></segments></file>' % (i, n, n) for i, n in
                          ((1, b'r00'), (2, b'rar'), (3, b'r01')))
               + b'</nzb>')
        self.assertEqual([v.name for v in clues._rar_volumes(nzb)], ['x.rar', 'x.r00', 'x.r01'])


class NzbSegmentsListedTwiceTest(unittest.TestCase):
    """nzb-segments-listed-twice on two real captures (#1216). Cause present: X-Men's FraMeSToR
    (fixtures/2026-12-20-segments-listed-twice/), whose altHUB NZB lists two postings of a RAR volume under one file, so
    AltMount sized the set at their sum and refused it as truncated; NinjaCentral's NZB of the same files, kept beside
    it, lists each number once, and the Clue reads altHUB's because the failed step line names altHUB. Cause absent: The
    Iron Giant's PoF, a refused RAR import whose 129 volumes list each number once. The fixtures keep five numbers a
    file, every posting of each."""

    def ask(self, folder=TWICE, release=FRAMESTOR, nzb=None):
        ev = evidence.read(folder)
        if nzb is not None:
            ev.nzb = lambda r: nzb
        return clues.run('nzb-segments-listed-twice', ev, {'release': release})

    def kept(self, slug, key):
        """The bytes of an NZB the X-Men folder keeps under answers/<slug>/."""
        with open(os.path.join(TWICE, evidence.ANSWERS, slug, key + '.body'), 'rb') as f:
            return f.read()

    def test_two_postings_under_one_file_say_yes_with_the_bytes_listed_and_counted_once(self):
        got = self.ask()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'], [
            "2 of the NZB's 3 files (par2 left out) list a segment number more than once, each time under another "
            'message-id: two postings under one file',
            'the 3 files list 17,521,851 bytes; counted once per number, 10,513,444',
            f'{FRAMESTOR}.part001.rar: 5 of its 5 segment numbers listed 2 times',
            f'{FRAMESTOR}.part002.rar: 5 of its 5 segment numbers listed 2 times'])

    def test_each_number_listed_once_says_no(self):
        got = self.ask(folder=IRON_GIANT, release=POF)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], ["each of the NZB's 129 files (par2 left out) lists each segment number once"])

    def test_the_other_indexers_nzb_of_the_same_files_says_no(self):
        """NinjaCentral's NZB of the same release lists the first posting only."""
        got = self.ask(nzb=self.kept('ninjacentral', NINJACENTRAL_KEY))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_par2_files_listed_twice_are_left_out(self):
        body = self.kept('althub', ALTHUB_KEY)
        rars = re.findall(rb'<file [^>]*part00[12]\.rar&quot;.*?</file>\s*', body, flags=re.S)
        self.assertEqual(len(rars), 2)
        for rar in rars:
            body = body.replace(rar, b'')
        got = self.ask(nzb=body)  # its .par2 still lists number 1 twice
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_number_listed_again_under_the_same_message_id_is_one_posting(self):
        body = re.sub(rb'(f\d+-\d+)\.2@fixture', rb'\1@fixture', self.kept('althub', ALTHUB_KEY))
        got = self.ask(nzb=body)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_segments_without_a_number_are_not_taken_for_repeats(self):
        """nzbfile reads a missing `number` as 0: a file whose segments carry none is not two postings of number 0."""
        body = re.sub(rb' number="\d+"', b'', self.kept('althub', ALTHUB_KEY))
        got = self.ask(nzb=body)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'], ['25 segments of the NZB (par2 left out) carry no segment number, so a repeat '
                                        'among them cannot be told'])

    def test_no_nzb_kept_or_no_source_cannot_tell(self):
        ev = evidence.read(TWICE)
        ev.nzb = lambda r: None
        got = clues.run('nzb-segments-listed-twice', ev, {'release': FRAMESTOR})
        self.assertEqual((got['answer'], got['facts']), ("can't tell", [f'no NZB of {FRAMESTOR} was kept']))
        self.assertEqual(clues.run('nzb-segments-listed-twice', ev, {'release': None})['answer'], "can't tell")


class NzbLacksRarVolumesTest(unittest.TestCase):
    """nzb-lacks-rar-volumes on The Cat in the Hat's capture: DrunkenSlug's NZB (scrubbed, five articles a file kept) lists
    31 files of the post's 44, 23 of the RAR set's 35 volumes. The NZB changed to the edge cases the capture does not
    hold, and The Walking Dead S05E13's NOGRP (part01 to part24, no gap) for a set by .partN.rar names."""
    NZB = os.path.join(CAT_IN_HAT, 'nzbs', DDL_IL + '.nzb')
    NOGRP_NZB = os.path.join(WALKING_DEAD, 'nzbs', NOGRP + '.nzb')

    def ask(self, nzb=None, folder=CAT_IN_HAT, release=DDL_IL):
        ev = evidence.read(folder)
        if nzb is not None:
            ev.nzb = lambda r: nzb
        return clues.run('nzb-lacks-rar-volumes', ev, {'release': release})

    def body(self, path=None):
        with open(path or self.NZB, 'rb') as f:
            return f.read()

    def without(self, body, names):
        """The NZB less the files of these names."""
        for name in names:
            body, n = re.subn(rb'<file [^>]*&quot;' + re.escape(name.encode()) + rb'&quot;.*?</file>\s*', b'', body,
                              flags=re.S)
            self.assertEqual(n, 1, name)
        return body

    def test_the_volumes_left_out_are_named(self):
        got = self.ask()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'], [
            f'{DDL_IL}: the NZB lists 23 of the 35 volumes rar to r33, and leaves out 12: r02, r03, r06, r09, r15, r17, '
            'r18, r20, r22, r23, r26, r29', 'the NZB lists 31 files of the 44 its subjects number'])

    def test_the_first_volume_left_out_is_a_gap(self):
        got = self.ask(nzb=self.without(self.body(), [DDL_IL + '.rar']))
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('leaves out 13: rar, r02,', got['facts'][0])

    def test_a_gap_in_a_set_by_part_names(self):
        stem = '2198a6ba41f3ef3f27ecdd873ca27899'
        got = self.ask(nzb=self.without(self.body(self.NOGRP_NZB), [stem + '.part05.rar']), folder=WALKING_DEAD,
                       release=NOGRP)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][0], f'{stem}: the NZB lists 23 of the 24 volumes part01.rar to part24.rar, and '
                         'leaves out 1: part05.rar')

    def test_a_set_listed_whole_says_no_and_volumes_past_the_last_listed_cannot_be_seen(self):
        got = self.ask(folder=WALKING_DEAD, release=NOGRP)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], [
            '2198a6ba41f3ef3f27ecdd873ca27899: the NZB lists all 24 volumes part01.rar to part24.rar, with no gap',
            'the NZB lists 25 files of the 51 its subjects number'])

    def test_no_rar_volume_by_name_or_no_nzb_cannot_tell(self):
        got = self.ask(nzb=re.sub(rb'\.(rar|r\d\d)&quot;', rb'.bin&quot;', self.body()))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('lists no RAR set of two volumes or more by name', got['facts'][0])
        ev = evidence.read(CAT_IN_HAT)
        ev.nzb = lambda r: None
        self.assertEqual(clues.run('nzb-lacks-rar-volumes', ev, {'release': DDL_IL})['answer'], "can't tell")

    # Names a whole set can have that must never read as a gap (review of #1047), on made-up NZBs.
    def made(self, *files, bare=()):
        """An NZB of these file names, each with one segment (none for a name in `bare`); a name starting `!` is
        written with no quotes in its subject."""
        out = ['<?xml version="1.0" encoding="utf-8"?>\n<nzb xmlns="http://www.newzbin.com/DTD/2003/nzb">']
        for i, name in enumerate(files, 1):
            subject = f'[{i}/{len(files)}] - {name[1:]} yEnc (1/1)' if name.startswith('!') else \
                f'[{i}/{len(files)}] - &quot;{name}&quot; yEnc (1/1)'
            segs = '' if name in bare else f'<segment bytes="100" number="1">f{i}-1@fixture</segment>'
            out.append(f'<file poster="p@example.invalid" date="1" subject="{subject}"><groups><group>a.b</group>'
                       f'</groups><segments>{segs}</segments></file>')
        return ('\n'.join(out) + '\n</nzb>\n').encode()

    def answer(self, *files, **kw):
        return self.ask(nzb=self.made(*files, **kw))

    def test_old_style_sets_named_part_n_are_whole(self):
        for files in ((['Movie.Part1.rar'] + [f'Movie.Part1.r0{n}' for n in range(5)]
                       + ['Movie.Part2.rar'] + [f'Movie.Part2.r0{n}' for n in range(5)]),
                      ['x.part01.rar', 'x.part01.r00', 'x.part01.r01', 'x.part01.r02']):
            with self.subTest(first=files[0]):
                got = self.answer(*files)
                self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_lone_volume_or_random_stems_cannot_tell(self):
        for files in (['Harry.Potter.Part3.rar'], ['a1.rar', 'b2.r00', 'c3.r01', 'd4.r02']):
            with self.subTest(files=files):
                got = self.answer(*files)
                self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_names_that_differ_in_case_are_one_set(self):
        got = self.answer('Movie.rar', 'movie.r00', 'MOVIE.r01')
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_subject_that_names_no_file_cannot_tell(self):
        got = self.answer('x.rar', 'x.r00', '!x.r01', 'x.r02')
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_volume_listed_with_no_segment_is_listed(self):
        got = self.answer('x.rar', 'x.r00', 'x.r01', 'x.r02', bare=('x.r01',))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_the_first_and_last_are_the_names_listed(self):
        names = [f'y.part{n:02d}.rar' for n in range(1, 10) if n != 5] + [f'y.part{n:03d}.rar' for n in range(10, 13)]
        got = self.answer(*names)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][0], 'y: the NZB lists 11 of the 12 volumes part01.rar to part012.rar, and leaves '
                         'out 1: part05.rar')

    def test_a_number_named_set_cannot_tell(self):
        # The sets the other missing-volume causes share AltMount's line with (Unscramble's) are number-named.
        got = clues.run('nzb-lacks-rar-volumes', evidence.read(LION_KING), {'release': LION_4K4U})
        self.assertEqual(got['answer'], "can't tell", got['facts'])


class BlockedSourcesLackRarVolumesTest(unittest.TestCase):
    """blocked-sources-lack-rar-volumes (Case log nothing-to-play-gate-send-9fc87a3a): a play with nothing to play names
    no Source, so nzb-lacks-rar-volumes is asked of each Source its check blocked. The Cat in the Hat's Drill-down: its
    one Source blocked by #1084's test, the NZB leaving out 12 volumes. I Play Rocky: its one Source blocked as RAR4, a
    whole set."""

    def ask(self, folder, failure=None):
        ev = evidence.read(folder)
        return ev, clues.run('blocked-sources-lack-rar-volumes', ev,
                             failure or next(f for f in diagnosis.failures(ev) if f['release'] is None))

    def test_every_blocked_source_lacking_volumes_says_yes_naming_each(self):
        _, got = self.ask(CAT_DRILL)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'], [
            f'{DDL_IL}: blocked by its check (blocked)',
            f'{DDL_IL}: the NZB lists 23 of the 35 volumes rar to r33, and leaves out 12: r02, r03, r06, r09, r15, r17, '
            'r18, r20, r22, r23, r26, r29', 'the NZB lists 31 files of the 44 its subjects number'])

    def test_a_blocked_source_with_a_whole_set_says_no(self):
        _, got = self.ask(ROCKY)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], ['I.Play.Rocky.2026.1080p.CAM.HEVC.10bit.AAC-LuCY: blocked by its check for another '
                                        'reason: RAR4 archive'])

    def test_a_whole_set_whose_volume_the_check_called_missing_says_no(self):
        # Rocky's own NZB lists part01 to its last part with no gap: had the check named part03 missing, it was wrong
        ev = evidence.read(ROCKY)
        rocky = 'I.Play.Rocky.2026.1080p.CAM.HEVC.10bit.AAC-LuCY'
        ev.kf_lines = [x.replace('Blocked: RAR4 archive', f'Blocked: The NZB leaves out whole volumes of its RAR set, the '
                                 f'lowest {rocky}.part03.rar') for x in ev.kf_lines]
        got = self.nothing(ev)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], [f'{rocky}: its check calls {rocky}.part03.rar left out, and the NZB lists it or no '
                                        'volume above it'])

    def test_one_source_that_cannot_be_told_leaves_the_whole_play_untold(self):
        ev = evidence.read(CAT_DRILL)
        ev.meta['failed_sources'] = ev.meta['failed_sources'] + [
            {'release': 'Another.Source', 'failed': 'check', 'status': 'blocked', 'nzb': None}]
        got = clues.run('blocked-sources-lack-rar-volumes', ev, {'release': None, 'kind': 'nothing to play'})
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'], ["Another.Source: no line of Codename: Kaiju's log says why its check blocked it"])

    def test_a_source_that_failed_past_its_check_says_no(self):
        ev = evidence.read(CAT_DRILL)
        ev.meta['failed_sources'] = [dict(ev.meta['failed_sources'][0], failed='import', status=None)]
        got = clues.run('blocked-sources-lack-rar-volumes', ev, {'release': None, 'kind': 'nothing to play'})
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], [f'{DDL_IL}: not blocked by its check: it failed at import'])

    # Review of #1097: the Clue must never say yes unless the app's own check blocked each Source for a volume its NZB
    # really leaves out.
    BLOCK = ('2026-12-18T07:30:30.890457070Z   [The.Cat.in.The.Hat.DVDRiP] → Blocked: The NZB leaves out whole volumes '
             'of its RAR set, the lowest The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp.r02')

    def nothing(self, ev):
        return clues.run('blocked-sources-lack-rar-volumes', ev, {'release': None, 'kind': 'nothing to play'})

    def with_block_line(self, line):
        ev = evidence.read(CAT_DRILL)
        self.assertIn(self.BLOCK, ev.kf_lines)
        ev.kf_lines = [line if x == self.BLOCK else x for x in ev.kf_lines]
        return ev

    def test_a_check_that_ended_in_error_says_no(self):
        ev = evidence.read(CAT_DRILL)
        ev.meta['failed_sources'] = [dict(ev.meta['failed_sources'][0], status='error')]
        got = self.nothing(ev)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], [f'{DDL_IL}: its check ended error, not blocked'])

    def test_a_source_blocked_for_another_reason_says_no_though_its_nzb_has_a_gap(self):
        got = self.nothing(self.with_block_line(self.BLOCK.split(' → ')[0] + ' → Blocked: RAR4 archive'))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], [f'{DDL_IL}: blocked by its check for another reason: RAR4 archive'])

    def test_no_block_line_of_the_source_cannot_tell(self):
        # a build before #1084, or a log cut: the app's own reason is unknown
        got = self.nothing(self.with_block_line('2026-12-18T07:30:30.890457070Z   [The.Cat.in.The.Hat.DVDRiP] 31 files'))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'], [f"{DDL_IL}: no line of Codename: Kaiju's log says why its check blocked it"])

    def test_a_volume_the_app_names_that_the_nzb_lists_says_no(self):
        # the app's rule and the NZB disagree (#1084's exceptions: a set from .rar to .r01, a set under two names)
        got = self.nothing(self.with_block_line(self.BLOCK.replace('ReUp.r02', 'ReUp.r04')))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], [f"{DDL_IL}: its check calls The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp.r04 "
                                        "left out, and the NZB lists it or no volume above it"])

    def test_one_name_checked_from_two_indexers_cannot_tell(self):
        # failed_sources lists a name once and Saved.nzb reads one NZB of it: a second Source of it may be whole
        ev = evidence.read(CAT_DRILL)
        line = next(s for s in ev.steps if s.get('step') == 'play_check')
        ev.steps = ev.steps + [dict(line, source='NZBGeek')]
        got = self.nothing(ev)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'], [f'{DDL_IL}: 2 Sources of the name were checked (DrunkenSlug, NZBGeek), and only '
                                        'one NZB of a name is read'])

    def test_one_source_checked_twice_is_one_source(self):
        # the Head start and the press can check one Source twice
        ev = evidence.read(CAT_DRILL)
        line = next(s for s in ev.steps if s.get('step') == 'play_check')
        ev.steps = ev.steps + [dict(line)]
        self.assertEqual(self.nothing(ev)['answer'], 'yes')

    def test_only_a_play_with_nothing_to_play_and_a_blocked_source_is_asked(self):
        ev = evidence.read(CAT_DRILL)
        for failure, why in (({'release': DDL_IL, 'kind': 'fail'}, 'not a play with nothing to play'),
                             ({'release': None, 'kind': 'fail'}, 'not a play with nothing to play')):
            got = clues.run('blocked-sources-lack-rar-volumes', ev, failure)
            self.assertEqual(got['answer'], "can't tell", got['facts'])
            self.assertIn(why, got['facts'][0])
        ev.meta['failed_sources'] = []
        got = clues.run('blocked-sources-lack-rar-volumes', ev, {'release': None, 'kind': 'nothing to play'})
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'], ['no Source of the play failed its check, so there is no NZB to ask about'])


class EpisodeCutInsideMultiEpisodeFilesTest(unittest.TestCase):
    """episode-cut-inside-multi-episode-files (review of #1100): an indexer's answer naming the episode does not say which
    filter lost it, so the Clue reads the season pack filter's own cuts. Tom & Jerry Kids Show S04E29: every release of
    it is a three-episode file that filter cut."""

    def ask(self, change_answers=None, change_log=None):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, os.path.basename(TOM_JERRY))
            shutil.copytree(TOM_JERRY, folder)
            for d, _, names in os.walk(os.path.join(folder, 'answers')):
                for n in names if change_answers else []:
                    if n.endswith('.body'):
                        path = os.path.join(d, n)
                        with open(path, 'rb') as f:
                            body = f.read()
                        with open(path, 'wb') as f:
                            f.write(change_answers(body))
            ev = evidence.read(folder)
            if change_log:
                ev.kf_lines = change_log(ev.kf_lines)
            failure = next(f for f in diagnosis.failures(ev) if f['release'] is None)
            entry = next(e for e in diagnosis.load_index() if e['id'] == 'multi-episode-files-cut-at-season-pack-filter')
            return (clues.run('episode-cut-inside-multi-episode-files', ev, failure),
                    diagnosis.prove(dict(entry, sign='*', sign_rules=1), ev, failure, clues.CLUES)['result'])

    def test_every_release_cut_by_the_season_pack_filter_says_yes(self):
        got, result = self.ask()
        self.assertEqual((got['answer'], result), ('yes', 'proved'), got['facts'])
        self.assertTrue(any('S04E28E29E30' in f for f in got['facts']), got['facts'])
        self.assertTrue(any('S04E28-E30' in f for f in got['facts']), got['facts'])

    def test_a_plain_episode_lost_to_another_filter_is_not_this_cause(self):
        got, result = self.ask(lambda b: b.replace(b'S04E28E29E30', b'S04E29').replace(b'S04E28-E30', b'S04E29'))
        self.assertEqual((got['answer'], result), ('no', 'ruled out'), got['facts'])
        self.assertIn('names no other episode of the season', got['facts'][0])

    def test_a_multi_episode_file_the_filter_did_not_cut_is_not_this_cause(self):
        got, result = self.ask(change_log=lambda lines: [x for x in lines if 'S04E28-E30' not in x])
        self.assertEqual((got['answer'], result), ('no', 'ruled out'), got['facts'])
        self.assertIn('not among the releases the season pack filter cut', got['facts'][0])

    def test_a_release_cut_by_another_filter_is_not_the_season_pack_filters(self):
        got, _ = self.ask(change_log=lambda lines: [x.replace('Season pack filter', 'Name filter') for x in lines] + [
            '2026-12-18T06:50:31.0Z   📦 [altHUB] Season pack filter: 1 → 1 (removed 0 mismatches)'])
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_log_without_the_filter_cannot_tell(self):
        got, result = self.ask(change_log=lambda lines: [x for x in lines if 'Season pack filter' not in x])
        self.assertEqual((got['answer'], result), ("can't tell", "can't tell"), got['facts'])


class AltMountAnswerTest(unittest.TestCase):
    """altmount-refused-import on real captures (fixtures/2026-11-24-diagnosis/): AltMount's raw answer to KaijuFlow and the
    reasons its log gives for that one import."""

    def ask(self, folder, release):
        return clues.run('altmount-refused-import', evidence.read(folder), {'release': release})

    def test_a_refused_import_gives_altmounts_answer_code_its_error_and_the_reason_under_it(self):
        got = self.ask(READ_ERROR, HHWEB)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][0], 'AltMount answered Codename: Kaiju INTERNAL_SERVER_ERROR: no files were successfully '
                                          'processed (all files failed validation)')
        self.assertEqual(got['facts'][1], 'queue item 10: Processing failed: no files were successfully processed (all '
                                          'files failed validation)')
        self.assertTrue(any('msg="Skipping RAR archive group with missing volume(s)"' in f for f in got['facts'][2:]), got['facts'])
        self.assertFalse(any('First segment has no data' in f for f in got['facts']), got['facts'])

    def test_a_fast_fail_refusal_gives_its_own_answer_and_reasons(self):
        got = self.ask(DEAD_PACK, TWILIGHT)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('fast-fail segment check failed', got['facts'][0])
        self.assertTrue(any('Skipping file due to early fast-fail segment check error' in f for f in got['facts']), got['facts'])

    def test_an_import_altmount_took_answers_no(self):
        got = self.ask(READ_ERROR, PLAYWEB)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], ['queue item 11: Successfully processed queue item'])


class EpisodeNameUnreadTest(unittest.TestCase):
    """altmount-episode-name-unread on The Wire's capture (fixtures/2026-12-01-episode-match/), its WARN line's file list
    changed to the edge cases the captures do not hold."""

    def ask(self, files=None, season=4, episode=7, release=CTRLHD, listed=None, nzb_name=None):
        """`listed` is the available_files value as slog writes it; by default the files joined in brackets, quoted."""
        ev = evidence.read(WIRE_S0407)
        warn = 'msg="No media file in Stremio release matched the requested episode"'
        if files is not None or listed is not None:
            listed = listed or '"[' + ' '.join(files) + ']"'
            ev.am_lines = [re.sub(r'season=\d+ episode=\d+ available_files="\[.*\]"',
                                  lambda m: f'season={season} episode={episode} available_files={listed}', line)
                           if warn in line else line for line in ev.am_lines]
        if nzb_name is not None:  # the Source renamed in AltMount's lines and its own steps alike
            ev.am_lines = [line.replace(f'nzb_name={CTRLHD}', f'nzb_name={nzb_name}') for line in ev.am_lines]
        return clues.run('altmount-episode-name-unread', ev, {'release': release})

    def test_a_name_holding_spaces_is_named_whole(self):
        got = self.ask(['The Wire S0406 1080p.mkv', 'The Wire S0407 1080p.mkv', 'The Wire S0408 1080p.mkv'])
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][1], "The Wire S0407 1080p.mkv names S04E07 as S0407, with no E, which AltMount "
                                          "v0.4.0's matcher does not read")

    def test_a_three_digit_episode_is_read(self):
        got = self.ask(['Show.S01070.mkv', 'Show.s01071.mkv'], season=1, episode=71)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][1].startswith('Show.s01071.mkv names S01E71 as s01071'), got['facts'])

    def test_another_episode_or_a_longer_number_is_not_it(self):
        got = self.ask(['Show.S0406.mkv', 'Show.S04071.mkv', 'Show.XS0407.mkv'])
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][1], 'none of the 3 files AltMount listed names S04E07 with no E (as S0407)')

    def test_a_name_with_its_sxxeyy_marker_too_is_not_it(self):
        got = self.ask(['Show.S04E07.S0407.mkv'])
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_no_such_warn_line_answers_no(self):
        ev = evidence.read(WIRE_S0407)
        ev.am_lines = [line for line in ev.am_lines if 'No media file in Stremio release' not in line]
        got = clues.run('altmount-episode-name-unread', ev, {'release': CTRLHD})
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('says no media file in the Stremio release matched the requested episode', got['facts'][0])

    def test_one_file_listed_unquoted_is_read(self):  # slog quotes a value only when it holds a space, = or "
        got = self.ask(listed='[The.Wire.S0407.mkv]')
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][1].startswith('The.Wire.S0407.mkv names S04E07'), got['facts'])

    def test_no_file_listed_answers_no(self):
        got = self.ask(listed='[]')
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][1], 'none of the 0 files AltMount listed names S04E07 with no E (as S0407)')

    def test_a_quoted_nzb_name_is_this_sources_line(self):
        got = self.ask(['Show.S0407.mkv'], nzb_name=f'"{CTRLHD}"')
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_a_dotted_word_mid_name_does_not_cut_the_name(self):
        got = self.ask(['Show 1080p.WEB S0407.mkv'])
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][1].startswith('Show 1080p.WEB S0407.mkv names'), got['facts'])

    def test_a_folder_named_ssee_is_not_the_file(self):
        got = self.ask(['Show.S0407.Extras/Show.Behind.The.Scenes.mkv'])
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_an_escaped_quote_in_a_name_is_read_as_a_quote(self):
        got = self.ask(listed='"[Show \\"Pilot\\" S0407.mkv]"')
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][1].startswith('Show "Pilot" S0407.mkv names'), got['facts'])

    def test_a_failure_with_no_source_cannot_tell(self):
        self.assertEqual(self.ask(release=None)['answer'], "can't tell")

    def test_a_file_that_is_not_a_video_ends_its_name(self):  # one parser with pack-lacks-episode (#319)
        got = self.ask(['Show.S0406.srt', 'Show.S0407.mkv'])
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][1].startswith('Show.S0407.mkv names S04E07'), got['facts'])

    def test_gos_byte_escape_does_not_leave_the_others_unread(self):  # \xff is no JSON escape: strconv.Quote's own
        got = self.ask(listed='"[Show \\"Pilot\\" \\xff S0407.mkv]"')
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][1].startswith('Show "Pilot" \xff S0407.mkv names'), got['facts'])


class ImportStalledOnStatsTest(unittest.TestCase):
    """altmount-import-stalled-on-stats on The Closer's capture (fixtures/2026-12-02-import-stall/): the play regenerated
    because KaijuFlow gave up on the 4.96 GB NTb import at 15 s while AltMount's fast-fail STATs waited on the provider;
    AltMount finished it 2.3 s later. Its lines changed to the edge cases the captures do not hold."""
    NTB = 'The.Closer.S04E04.Live.Wire.1080p.AMZN.WEB-DL.DDP2.0.x264-NTb'
    STALL = ('Retrying inconclusive fast-fail STATs', 'Fast-fail release probe proceeding with unverified stragglers')

    def ask(self, release=None, drop=()):
        ev = evidence.read(IMPORT_STALL)
        ev.am_lines = [line for line in ev.am_lines if not any(d in line for d in drop)]
        return clues.run('altmount-import-stalled-on-stats', ev, {'release': release, 'kind': 'regeneration'})

    def test_the_regenerations_timed_out_source_is_found_and_its_stall_and_late_end_given(self):
        got = self.ask()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        text = '\n'.join(got['facts'])
        self.assertIn(self.NTB, text)
        self.assertIn('context deadline exceeded', text)
        self.assertIn('unverified stragglers', text)
        self.assertIn('2.3 s after Codename: Kaiju gave up', text)
        self.assertIn('queued 17.3 s', text)

    def test_a_failure_naming_the_source_is_asked_about_it(self):
        self.assertEqual(self.ask(release=self.NTB)['answer'], 'yes')

    def test_a_slow_import_with_no_stat_stall_answers_no(self):
        got = self.ask(drop=self.STALL)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('no fast-fail STAT', '\n'.join(got['facts']))

    def test_an_import_with_no_end_in_the_log_cannot_tell(self):
        got = self.ask(drop=('msg="Successfully processed queue item" component=importer-service queue_id=6',))
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_source_whose_import_did_not_time_out_cannot_tell(self):
        got = self.ask(release='The.Closer.2005.S04E04.1080p.AMZN.Webrip.DDP5.1.x265.Vialle')
        self.assertEqual(got['answer'], "can't tell", got['facts'])


class RarPartNamesOutOfPostingOrderTest(unittest.TestCase):
    """rar-part-names-out-of-posting-order on The Iron Giant's capture (fixtures/2026-12-03-rar-part-names/): AltMount
    stopped the PoF set at 'rardecode: bad volume number', and its NZB posts part054 52nd, before part051 to part053 (read
    live, part054 holds the 51st volume, RAR5 volume number 50). The NZB and the log changed to the edge cases the
    capture does not hold."""
    NZB = os.path.join(IRON_GIANT, 'nzbs', POF + '.nzb')
    KEPT = object()  # ask(): the capture's own NZB
    POSTED = {'part054': '052', 'part051': '053', 'part052': '054', 'part053': '055'}  # as the poster posted them

    def ask(self, nzb=KEPT, drop=(), release=POF):
        ev = evidence.read(IRON_GIANT)
        ev.am_lines = [line for line in ev.am_lines if not any(d in line for d in drop)]
        if nzb is not self.KEPT:
            ev.nzb = lambda r: nzb
        return clues.run('rar-part-names-out-of-posting-order', ev, {'release': release})

    def nzb_in_name_order(self):
        """The capture's NZB with each moved part's posting number put back in its name's place."""
        with open(self.NZB, 'rb') as f:
            body = f.read().decode()
        for name, posted in self.POSTED.items():
            right = f'{int(name[4:]) + 1:03d}'
            body = body.replace(f'[{posted}/148] - &quot;{POF}.{name}.rar', f'[{right}/148] - &quot;{POF}.{name}.rar')
        return body.encode()

    def test_the_misnamed_parts_and_altmounts_stop_are_given(self):
        got = self.ask()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        text = '\n'.join(got['facts'])
        self.assertIn('rardecode: bad volume number', text)
        self.assertIn(f'{POF}.part054.rar posted 52nd of 148', text)
        self.assertIn('4 of the 129 .partN.rar parts', text)
        self.assertIn(f'AltMount read 50 segments of the set before it stopped; by name, 50 parts come before the first '
                      f'one out of place ({POF}.part051.rar)', text)

    def test_parts_posted_in_name_order_cannot_tell(self):
        got = self.ask(nzb=self.nzb_in_name_order())
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('posted in the order of their names', '\n'.join(got['facts']))

    def test_no_bad_volume_number_answers_no(self):
        got = self.ask(drop=('bad volume number',))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_no_kept_nzb_cannot_tell(self):
        got = self.ask(nzb=None)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('no NZB of', '\n'.join(got['facts']))

    def test_a_failure_with_no_source_cannot_tell(self):
        self.assertEqual(self.ask(release=None)['answer'], "can't tell")


class PackLacksEpisodeTest(unittest.TestCase):
    """pack-lacks-episode on the Soul Mate capture (fixtures/2026-12-01-episode-match/) with its AltMount line's
    available_files changed: names in other namings, and names with spaces of their own (Go's %v joins them with one
    space, unquoted)."""

    def changed_copy(self, capture, changes):
        """A copy of `capture` whose files (paths in it) are each run through their function in `changes`."""
        copy_dir = os.path.join(tempdir(self), os.path.basename(capture))
        shutil.copytree(capture, copy_dir)
        for name, change in changes.items():
            path = os.path.join(copy_dir, name)
            with open(path) as f:
                text = f.read()
            with open(path, 'w') as f:
                f.write(change(text))
        return copy_dir

    def ask(self, files, episode=71, release=BLOOM):
        """The Clue on a copy of the capture whose AltMount lines list `files` (as the log writes them, escapes and all)
        for `episode`, and whose Source is renamed `release` everywhere (quoted in nzb_name when it holds a space, as
        Go's slog writes it)."""
        def altmount(text):
            text = re.sub(r'available_files="\[[^"]*\]"', lambda _: 'available_files="[' + ' '.join(files) + ']"', text)
            text = text.replace(' episode=71 ', f' episode={episode} ')
            if ' ' in release:
                text = text.replace('nzb_name=' + BLOOM, f'nzb_name="{release}"')
            return text.replace(BLOOM, release)
        rename = {name: lambda text: text.replace(BLOOM, release)
                  for name in ('logs/kaijuflow-test.log', 'steps.jsonl', 'evidence.json')}
        copy_dir = self.changed_copy(SOUL_MATE, {'logs/altmount-kf-test.log': altmount, **rename})
        return clues.run('pack-lacks-episode', evidence.read(copy_dir), {'release': release})

    def test_names_with_spaces_are_counted_whole_and_their_episodes_read(self):
        got = self.ask(['Soul Mate/Soul Mate S01E01 The Gravity of Fate.mkv', 'Soul Mate/Soul Mate S01E02 Two.mkv',
                        'Soul Mate/Soul Mate S01E04.mkv', 'Soul Mate/Extras.mkv'])
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][1], "none of AltMount's 4 files names S01E71; they name S01E01 to S01E02, S01E04, "
                                          'and 1 names no episode')

    def test_the_episode_named_in_another_naming_answers_no(self):
        for name, as_ in (('Soul Mate/Soul Mate 1x71 The End.mkv', '1x71'), ('Soul Mate/Season 1/Episode 71.mkv', 'Episode 71'),
                          ('Soul.Mate.S0171.mkv', 'S0171'), ('Soul.Mate.S01E70E71.mkv', 'S01E70E71')):
            with self.subTest(name=name):
                got = self.ask(['Soul Mate/Soul Mate S01E01.mkv', name])
                self.assertEqual(got['answer'], 'no', got['facts'])
                self.assertEqual(got['facts'][1], f"AltMount's file {name} names S01E71 (as {as_}), among its 2 files")

    def test_files_that_name_no_episode_it_can_read_cannot_tell(self):
        for files in ([], ['Extras/Episode 71 Making Of.mkv'], ['[Grp] Soul Mate - 71 [1080p].mkv'],
                      ['Soul.Mate.S2026E71.mkv']):
            with self.subTest(files=files):
                got = self.ask(files)
                self.assertEqual(got['answer'], "can't tell", got['facts'])
                self.assertEqual(got['facts'][1], f"none of AltMount's {len(files)} file{'' if len(files) == 1 else 's'} "
                                                  'names an episode in a naming this Clue reads')

    def test_an_episode_range_holds_the_episodes_inside_it(self):
        for name, as_ in (('Soul.Mate.S01E70-E72.mkv', 'S01E70-E72'), ('Soul.Mate.S01E70-72.mkv', 'S01E70-72')):
            with self.subTest(name=name):
                got = self.ask(['Soul.Mate.S01E01.mkv', name])
                self.assertEqual(got['answer'], 'no', got['facts'])
                self.assertEqual(got['facts'][1], f"AltMount's file {name} names S01E71 (as {as_}), among its 2 files")

    def test_an_episode_token_goes_with_the_nearest_season_before_it_and_not_a_season_range(self):
        got = self.ask(['Show.Complete.S01-S05/Season 3/Episode 71.mkv', 'Show.Complete.S01-S05/Season 3/Episode 72.mkv'])
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][1], "none of AltMount's 2 files names S01E71; they name S03E71 to S03E72")
        got = self.ask(['Soul Mate/Season 1-3/Soul.Mate.E71.mkv'])
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_single_digit_nxn_is_read(self):
        got = self.ask(['Soul Mate 1x7.mkv'], episode=7)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_one_file_is_spoken_of_as_one(self):
        got = self.ask(['Soul.Mate.S01E01.mkv'])
        self.assertEqual(got['facts'][1], "none of AltMount's 1 file names S01E71; it names S01E01")

    def test_a_source_with_spaces_is_found_in_its_quoted_nzb_name(self):
        got = self.ask(['Soul Mate S01/Soul Mate S01E01.mkv'], release='Soul Mate S01 720p NF WEB-DL DDP5 1 H 264-BLOOM')
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][1], "none of AltMount's 1 file names S01E71; it names S01E01")

    def test_a_file_that_is_not_a_video_ends_its_name(self):
        got = self.ask(['Soul.Mate.S01E01.srt', 'Soul Mate S01E02 Two.mkv'])
        self.assertEqual(got['facts'][1], "none of AltMount's 2 files names S01E71; they name S01E01 to S01E02")

    def test_one_file_listed_unquoted_is_read(self):  # slog quotes a value only when it holds a space, = or "
        copy_dir = os.path.join(tempdir(self), 'soul-mate')
        shutil.copytree(SOUL_MATE, copy_dir)
        log = os.path.join(copy_dir, 'logs', 'altmount-kf-test.log')
        with open(log) as f:
            text = f.read()
        with open(log, 'w') as f:
            f.write(re.sub(r'available_files="\[[^"]*\]"', 'available_files=[Soul.Mate.S01E01.mkv]', text))
        got = clues.run('pack-lacks-episode', evidence.read(copy_dir), {'release': BLOOM})
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][1], "none of AltMount's 1 file names S01E71; it names S01E01")

    def test_gos_escapes_in_a_name_are_decoded(self):
        got = self.ask(['Soul.Mate.S01\\tE71.mkv'])  # a tab, as Go's strconv.Quote writes it
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][1], "AltMount's file Soul.Mate.S01\tE71.mkv names S01E71 (as E71), among its 1 file")

    def test_a_source_altmount_did_not_say_it_about_answers_no_and_no_source_cannot_tell(self):
        got = clues.run('pack-lacks-episode', evidence.read(DEAD_PACK), {'release': TWILIGHT})
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('says no media file matched the requested episode', got['facts'][0])
        self.assertEqual(clues.run('pack-lacks-episode', evidence.read(SOUL_MATE), {'release': None})['answer'], "can't tell")

    def test_a_play_whose_only_sources_kaijuflow_blocked_as_lacking_the_episode_answers_yes(self):  # #534
        got = clues.run('pack-lacks-episode', evidence.read(BY_NAME), {'release': None, 'kind': 'nothing to play'})
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('[c309076c-9dcd-4ba3-bd6d-cae75b6148bc:series:tt0476078:1:71] ❌ #2 not healthy (No file of the '
                      'pack is S01E71: its files name S01E01 to S01E08) — ' + BLOOM, got['facts'][0])

    def blocked_play(self, change, kind=clues.NOTHING):
        """The Clue, for a failure of `kind` that names no Source, on a copy of the Drill-down whose two Sources
        KaijuFlow blocked as a pack without S01E71 (fixtures/2026-12-01-sources-by-name/), its KaijuFlow log run
        through `change`."""
        copy_dir = self.changed_copy(BY_NAME, {'logs/kaijuflow-test.log': change})
        return clues.run('pack-lacks-episode', evidence.read(copy_dir), {'release': None, 'kind': kind})

    def test_another_plays_blocks_cannot_tell(self):
        got = self.blocked_play(lambda text: text.replace(':series:tt0476078:1:71]', ':series:tt0306414:4:7]'))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertNotIn('No file of the pack', '\n'.join(got['facts']))

    def test_a_source_stopped_for_another_reason_cannot_tell(self):
        got = self.blocked_play(lambda text: text.replace(
            '#1 not healthy (No file of the pack is S01E71: its files name S01E01 to S01E08)',
            '#1 not healthy (Archive header unreadable)'))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'][-1], "Codename: Kaiju blocked 1 of the 2 Sources this play's Walk took as a pack "
                                           'without the episode')

    def test_a_source_stopped_with_no_not_healthy_line_cannot_tell(self):
        # A failed grab (playEntry.ts:487) and a rejected check (:416) write no `not healthy` line; the play's summary
        # still lists the Source with its end.
        blocked_line = '❌ #1 not healthy (No file of the pack is S01E71: its files name S01E01 to S01E08) — ' + BLOOM
        for stopped, end in (('❌ Grab failed for #1: the NZB link is gone', 'grab-failed'), (None, 'check-error')):
            with self.subTest(end=end):
                def change(text):
                    text = text.replace(f'  #1 [MKV] {BLOOM} [NinjaCentral] → dead', f'  #1 [MKV] {BLOOM} [NinjaCentral] → {end}')
                    if stopped:
                        return text.replace(blocked_line, stopped)
                    return '\n'.join(line for line in text.split('\n') if not line.endswith(blocked_line))
                got = self.blocked_play(change)
                self.assertEqual(got['answer'], "can't tell", got['facts'])
                self.assertIn(f'#1 [MKV] {BLOOM} [NinjaCentral] → {end}', got['facts'][1])
                self.assertEqual(got['facts'][-1], "Codename: Kaiju blocked 1 of the 2 Sources this play's Walk took as a pack "
                                                   'without the episode')

    def test_a_source_logged_twice_is_counted_once(self):
        line = ('▶️ Play entry [c309076c-9dcd-4ba3-bd6d-cae75b6148bc:series:tt0476078:1:71] ❌ #2 not healthy (No file of '
                'the pack is S01E71: its files name S01E01 to S01E08) — ' + BLOOM)
        got = self.blocked_play(lambda text: text.replace(line, line + '\n' + line).replace(
            '#1 not healthy (No file of the pack is S01E71: its files name S01E01 to S01E08)',
            '#1 not healthy (Archive header unreadable)'))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'][-1], "Codename: Kaiju blocked 1 of the 2 Sources this play's Walk took as a pack "
                                           'without the episode')

    def test_a_failure_of_another_kind_is_not_read_from_kaijuflows_blocks(self):
        for kind in ('wrong title', 'slow play', 'fail'):
            with self.subTest(kind=kind):
                got = self.blocked_play(lambda text: text, kind=kind)
                self.assertEqual(got['answer'], "can't tell", got['facts'])
                self.assertNotIn('No file of the pack', '\n'.join(got['facts']))


class CheckPassedEpisodeNotInPackTest(unittest.TestCase):
    """check-passed-episode-not-in-pack on the two pass-rule escapes (fixtures/2026-12-02-pass-rule-escapes/) and on the
    two other causes of AltMount's no-match (fixtures/2026-12-01-episode-match/), and the matcher's port on names."""

    def ask(self, folder, release):
        return clues.run('check-passed-episode-not-in-pack', evidence.read(folder), {'release': release})

    def test_one_file_of_ten_episodes_answers_yes(self):
        got = self.ask(STAR_WARS_ONE_FILE, IVY)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][0].startswith('[KAIJU-STEP] step=play_check'), got['facts'])
        self.assertEqual(got['facts'][-1], 'none of the 1 video AltMount listed is read by its matcher as S01E04: '
                         'Star.Wars.Clone.Wars.S01E01-E10.Chapter.I.-Chapter.X.1080p.WEBRip.10bit.EAC3.2.0.x265-iVy.mkv')

    def test_only_extras_answers_yes(self):
        got = self.ask(RENT_EXTRAS, TRASH)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertTrue(got['facts'][-1].startswith('none of the 2 videos AltMount listed is read by its matcher as S01E41: '
                                                    'Extras/[TrashEnthusiast] Rent-a-Girlfriend - NCED'), got['facts'])

    def test_the_ssee_cause_answers_no(self):
        got = self.ask(WIRE_S0407, CTRLHD)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][-1], "The.Wire.S0407.1080p.BluRay.DD5.1.x264-CtrlHD.mkv names S04E07 with no E: "
                                           "the SSEE cause, AltMount's")

    def test_a_pack_of_other_episodes_answers_no(self):  # the case #346's pass rule refuses
        got = self.ask(SOUL_MATE, BLOOM)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertTrue(got['facts'][-1].startswith('8 files: No file of the pack is S01E71: its files name S01E01 to S01E08; '
                                                    'a pack of other episodes'), got['facts'])

    def test_a_source_the_check_did_not_pass_answers_no(self):
        got = self.ask(STAR_WARS_ONE_FILE, 'Not.A.Source.Of.This.Play')
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_the_answer_is_kaijuflows_own_pass_rule_run_not_a_copy(self):  # ADR 0015
        import kaijuflow_code
        ran, real = [], kaijuflow_code.call

        def recorded(module, function, calls):
            ran.append((module, function))
            return real(module, function, calls)
        with mock.patch.object(kaijuflow_code, 'call', recorded):
            self.assertEqual(self.ask(SOUL_MATE, BLOOM)['answer'], 'no')
        self.assertEqual(sorted(set(ran)), [('tools/brain/retired/altmountPassRule', 'altMountReadsEpisode'),
                                            ('tools/brain/retired/altmountPassRule', 'whyReleaseLacksEpisode')])
        self.assertFalse(hasattr(clues, 'altmount_reads_episode') or hasattr(clues, 'altmount_episodes'))


class PacksWithoutTheEpisodeTest(unittest.TestCase):
    """The two season packs without the asked episode the check passed (fixtures/2026-12-17-packs-without-the-episode/),
    both handed to AltMount under a tagged name (#989), and that name in the Clues that read AltMount's lines."""
    NUMBERED = 'check-passed-numbered-pack-without-episode'

    def ask(self, name, folder, release, change=None):
        ev = evidence.read(folder)
        if change:
            change(ev)
        return clues.run(name, ev, {'release': release})

    def test_the_tagged_name_is_this_sources_line(self):
        got = self.ask('pack-lacks-episode', SLAM_DUNK, SLAM_IVY)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('they name S01E01 to S01E26', got['facts'][-1])
        got = self.ask('altmount-refused-import', SLAM_DUNK, SLAM_IVY)
        self.assertEqual((got['answer'], got['facts']), ('no', ['queue item 7: Successfully processed queue item']))

    def test_the_ssee_clue_reads_a_tagged_name(self):
        def tag(ev):
            ev.am_lines = [line.replace(f'nzb_name={CTRLHD}', f'nzb_name={CTRLHD}.kj-52e52ef5') for line in ev.am_lines]
        self.assertEqual(self.ask('altmount-episode-name-unread', WIRE_S0407, CTRLHD, tag)['answer'], 'yes')

    def test_the_name_altmount_gets_is_the_release_tagged_or_as_it_is_and_no_other(self):
        for release, name, same in (('A.Film-GRP', 'A.Film-GRP', True), ('A.Film-GRP', 'A.Film-GRP.kj-0123abcd', True),
                                    ('A_Film-GRP.mkv', 'A.Film-GRP.kj-0123abcd', True), ('A.Film-GRP', 'A.Film-GRP2', False),
                                    ('A.Film-GRP', 'A.Film-GRP.kj-0123', False), ('A.Film', 'A.Film-GRP.kj-0123abcd', False)):
            with self.subTest(release=release, name=name):
                self.assertEqual(bool(re.fullmatch(brainreport.upload_name(release), name)), same)

    def test_a_pack_holding_the_number_answers_no(self):
        def holds(ev):
            ev.am_lines = [line.replace('InuYasha - 027 ', 'InuYasha - 073 ') for line in ev.am_lines]
        got = self.ask(self.NUMBERED, INUYASHA, ERAI, holds)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('S01E73 is number 73, which the pack holds', got['facts'][-1])

    def test_a_later_season_whose_number_nothing_gives_cannot_tell(self):
        def season_2(ev):
            ev.steps = [s for s in ev.steps if s.get('step') != 'played']
            ev.am_lines = [line.replace('season=1 episode=73', 'season=2 episode=73') for line in ev.am_lines]
        got = self.ask(self.NUMBERED, INUYASHA, ERAI, season_2)
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_the_numbered_pack_is_not_the_fixed_escapes_cause(self):
        got = self.ask('check-passed-episode-not-in-pack', INUYASHA, ERAI)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('1 to 27', got['facts'][-1])

    def test_a_list_read_whole_is_not_read_in_part(self):  # BLOOM's 7z names all its files
        got = self.ask('check-passed-archive-pack-read-in-part', SOUL_MATE, BLOOM)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn("held 9 files, no fewer than the pack's 8 videos", got['facts'][-1])

    def test_the_read_in_part_pack_is_not_put_down_to_another_shows_pack(self):
        lead = dict(next(e for e in diagnosis.load_index() if e['id'] == 'yearless-pack-of-another-show'), sign='*', sign_rules=1)
        for folder, release, want in ((SLAM_DUNK, SLAM_IVY, 'ruled out'), (SOUL_MATE, BLOOM, 'proved')):
            self.assertEqual(diagnosis.prove(lead, evidence.read(folder), {'release': release}, clues.CLUES)['result'], want)


class YencTest(unittest.TestCase):
    def test_a_whole_article_matches_its_trailer(self):
        got = yenc.check(nfo_lines())
        self.assertEqual((got['intact'], got['size'], got['crc']), (True, 2538, '1d74bd1e'))

    def test_a_body_cut_short_or_changed_does_not(self):
        lines = nfo_lines()
        self.assertEqual(yenc.check(lines[:-2])['why'], 'no =yend line: the body ends early')
        changed = lines[:2] + [lines[2][:5] + bytes([lines[2][5] ^ 1]) + lines[2][6:]] + lines[3:]
        got = yenc.check(changed)
        self.assertFalse(got['intact'])
        self.assertTrue(got['why'].startswith('CRC32 '), got['why'])
        self.assertEqual(yenc.check(lines[:2] + lines[3:])['why'], '2410 bytes decoded, its trailer names 2538')


class SweepTest(unittest.TestCase):
    """articles-missing asked live, on recorded NNTP answers."""

    def test_a_release_with_every_article_says_no_after_asking_all_of_them(self):
        usenet = Replay()
        got = clues.run_live('articles-missing', Kept(SIC_NZB), {'release': 'SiC'}, usenet)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'], ['STAT of all 1872 articles of 1 file (par2 left out): 0 missing (430 when asked '
                                        'twice), 0 other answers'])
        self.assertEqual(usenet.asked, 1872)

    def test_a_dead_release_says_yes_and_stops_after_ten_misses_each_asked_twice(self):
        usenet = Replay()
        got = clues.run_live('articles-missing', Kept(DEAD_NZB), {'release': 'aAF'}, usenet)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(got['facts'][0], 'STAT of 10 of 1551 articles of 27 files (par2 left out): 10 missing (430 when '
                                          'asked twice), 0 other answers; the sweep stopped once 10 had not answered 223')
        self.assertEqual(usenet.asked, 20)

    def test_a_moments_miss_that_answers_the_second_time_is_not_counted(self):
        answers = recorded()
        first = clues.nzb_files(Kept(SIC_NZB).body)[2][1][0][2]  # 3YuT.mkv's first article
        answers['stat'][first] = [430, 223]
        got = clues.run_live('articles-missing', Kept(SIC_NZB), {'release': 'SiC'}, Replay(answers))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_with_no_nzb_kept_it_cannot_tell_and_asks_nothing(self):
        usenet = Replay()
        got = clues.run_live('articles-missing', evidence.read(TWO_REFUSALS), {'release': HHWEB}, usenet)
        self.assertEqual((got['answer'], usenet.asked), ("can't tell", 0))


class KeptAnswersTest(unittest.TestCase):
    """A diagnosis reads the live Clues' answers the check kept (live.json); it never asks again."""

    def test_the_kept_answer_is_given_with_when_it_was_asked(self):
        ev = evidence.read(TWO_REFUSALS)
        got = clues.run('segment-crc-bad', ev, {'release': SIC})
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][0], 'asked live at 2026-11-24T10:51:46.034Z')
        self.assertEqual(clues.run('articles-missing', evidence.read(DEAD_PACK), {'release': TWILIGHT})['answer'], 'yes')

    def test_a_source_not_asked_live_cannot_tell(self):
        got = clues.run('articles-missing', evidence.read(READ_ERROR), {'release': HHWEB})
        self.assertEqual(got, {'clue': 'articles-missing', 'answer': "can't tell", 'facts': [
            f'articles-missing was not asked live for {HHWEB}: no NZB of it was kept']})


class CrcTest(unittest.TestCase):
    """segment-crc-bad asked live: the first, middle and last article of the biggest file, read and checked."""

    def test_whole_bodies_say_no(self):
        got = clues.run_live('segment-crc-bad', Kept(SIC_NZB), {'release': 'SiC'}, Replay())
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][1:], [f'3YuT.mkv article {n}: size and CRC32 match its trailer' for n in (1, 937, 1872)])

    def test_a_body_that_comes_back_cut_short_says_yes(self):
        # Derived: no damaged article was found on the provider, so the middle article's answer is the real .nfo
        # article's body cut short (a truncated transfer), as yenc.check reads it.
        answers = recorded()
        middle = clues.nzb_files(Kept(SIC_NZB).body)[2][1][936][2]
        answers['body'][middle] = [dict(yenc.check(nfo_lines()[:-2]), code=222)]
        got = clues.run_live('segment-crc-bad', Kept(SIC_NZB), {'release': 'SiC'}, Replay(answers))
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('3YuT.mkv article 937: no =yend line: the body ends early', got['facts'])

    def test_articles_the_provider_lost_cannot_tell(self):
        got = clues.run_live('segment-crc-bad', Kept(DEAD_NZB), {'release': 'aAF'}, Replay())
        self.assertEqual(got['answer'], "can't tell", got['facts'])


class LiveWorld(FailedPlayWorld):
    """The captured failed play (test_evidence), with a news server giving the recorded answers: the NZB the check
    stored for the failed Source (HHWEB) is a real recorded one, SiC's (`sic-asrequested.nzb`)."""

    def __init__(self, usenet=None, **kw):
        super().__init__(**kw)
        self.opened, self.make = [], usenet or Replay

    def open_check_store(self, run_dir):
        super().open_check_store(run_dir)
        d = os.path.join(self.root, 'store', 'check', 'ninjacentral')
        for token, title in indexer_standin.nzb_titles(d).items():
            if title == HHWEB:
                with open(SIC_NZB, 'rb') as src, open(os.path.join(d, indexer_standin.cache_key('nzb', [('token', token)]) + '.body'), 'wb') as f:
                    f.write(src.read())

    def usenet(self):
        u = self.make()
        self.opened.append(u)
        return u


def run_live_check(case, world):
    cfg = check_cfg(case)
    world.case = case
    code, out = run_check(cfg, world)
    return os.path.join(cfg['runs_root'], CHECK, 'evidence', '01-the-witcher-s01e01'), world


class AfterACheckTest(unittest.TestCase):
    def test_a_check_with_a_failure_asks_the_live_clues_once_right_after_it_ends(self):
        folder, world = run_live_check(self, LiveWorld())
        [usenet] = world.opened  # one connection for the whole check
        self.assertTrue(usenet.closed)
        live = json.loads(read(folder, evidence.LIVE))
        self.assertEqual(sorted(live['clues']), sorted(clues.LIVE))
        kept = live['clues']['articles-missing'][HHWEB]
        self.assertEqual(kept['answer'], 'no', kept)
        self.assertEqual(kept['facts'], ['STAT of all 1872 articles of 1 file (par2 left out): 0 missing (430 when asked '
                                         'twice), 0 other answers'])
        self.assertEqual(live['clues']['segment-crc-bad'][HHWEB]['answer'], 'no')
        self.assertEqual(usenet.asked, 1872 + 3)
        [f] = json.loads(read(folder, diagnosis.STORED))['failures']  # Diagnosis ran after them, as before
        self.assertEqual(f['verdict'], 'found')

    def test_a_check_with_no_failure_asks_nothing_live(self):
        class World(CheckWorld):
            opened = []

            def usenet(self):
                self.opened.append(1)
                return Replay()
        cfg, world = check_cfg(self), World()
        run_check(cfg, world)
        self.assertEqual(world.opened, [])

    def test_a_connection_that_cannot_open_is_said_and_diagnosis_goes_on(self):
        def refuse():
            raise OSError('connection refused')
        folder, world = run_live_check(self, LiveWorld(usenet=refuse))
        self.assertEqual(json.loads(read(folder, evidence.LIVE))['error'], 'OSError: connection refused')
        [f] = json.loads(read(folder, diagnosis.STORED))['failures']
        self.assertEqual(f['verdict'], 'found')


# --------------------------------------------------------------------------- live search Clues (#287)

YEARLESS = os.path.join(HERE, 'fixtures', '2026-12-01-yearless')
ANSWERS = os.path.join(YEARLESS, 'live-answers')  # the live answers of 2026-12-01, trimmed (README.md)
APP_ANSWERS = os.path.join(os.path.dirname(os.path.dirname(HERE)), 'tests', 'fixtures', 'indexer-answers')  # DrunkenSlug's is the app's, whose tests read it too
SHRIDHUU = '[Shridhuu] Battle Through the Heavens Movie - Battle of the Two Emperors [1080p HEVC + DDP2.0, AAC2.0]'


class FakeIndexers(http.server.BaseHTTPRequestHandler):
    """Both indexers on loopback, told apart by their key: each search answered with its recorded live answer for that
    name, DrunkenSlug's captured wrong-key error when `wrong` names the indexer."""
    asked, wrong = [], ()
    answers = {('nc-key', 'Battle Through the Heavens'): 'heavens-ninjacentral.xml',
               ('ds-key', 'Battle Through the Heavens'): 'heavens-drunkenslug.xml',
               ('nc-key', 'Ghost in the Shell'): 'ghost-ninjacentral.xml'}

    def log_message(self, *a):
        pass

    def do_GET(self):
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        type(self).asked.append({k: v for k, v in q.items() if k != 'apikey'})
        slug = {'nc-key': 'ninjacentral', 'ds-key': 'drunkenslug'}[q.get('apikey')]
        if slug in self.wrong:
            body = captured(WRONG_KEY)
        else:
            name = self.answers[(q.get('apikey'), q.get('q'))]
            with open(os.path.join(APP_ANSWERS if slug == 'drunkenslug' else ANSWERS, name), 'rb') as f:
                body = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/xml;charset=UTF-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class LiveSearchTest(unittest.TestCase):
    """A check's nothing-to-play play searched live once per indexer through the real stand-in code, to fake indexers
    giving the recorded live answers; the answer kept in live.json, the searches counted by the allowance."""

    def setUp(self):
        FakeIndexers.asked, FakeIndexers.wrong = [], ()
        real = http.server.ThreadingHTTPServer(('127.0.0.1', 0), FakeIndexers)
        threading.Thread(target=real.serve_forever, daemon=True).start()
        self.addCleanup(real.server_close)
        self.addCleanup(real.shutdown)
        self.root = tempdir(self)
        self.key_file = os.path.join(self.root, 'indexers.json')
        url = 'http://127.0.0.1:%d' % real.server_port
        with open(self.key_file, 'w') as f:
            json.dump({'indexers': {'ninjacentral': {'url': url, 'apikey': 'nc-key'},
                                    'drunkenslug': {'url': url, 'apikey': 'ds-key', 'drop_params': ['o']}}}, f)
        put_limits(self.key_file, {'ninjacentral': (2000, 450), 'drunkenslug': (1000, 100)})
        self.runs_root = os.path.join(self.root, 'runs')
        self.opened = []

    def check_with(self, *plays):
        """A stored check whose evidence/ holds copies of the captured plays, their live.json left out."""
        run_dir = os.path.join(self.runs_root, '2026-12-01T004045Z-quick-check')
        for n, folder in enumerate(plays, 1):
            copy = os.path.join(run_dir, evidence.DIR, f'{n:02d}-{os.path.basename(folder)}')
            shutil.copytree(folder, copy, ignore=shutil.ignore_patterns(evidence.LIVE))
        return run_dir

    def stand_in(self):
        s = brainrun.StandinSearch(self.key_file, free_port(), self.runs_root)
        self.opened.append(s)
        return s

    def after(self, run_dir, search=None):
        return diagnosis.after_check(run_dir, self.runs_root, search=search or self.stand_in, book=casebook_copy(self))

    def test_a_play_with_nothing_to_play_is_searched_once_per_indexer_with_no_year_and_no_category(self):
        run_dir = self.check_with(HEAVENS)
        self.after(run_dir)
        self.assertEqual(FakeIndexers.asked, [{'t': 'search', 'q': 'Battle Through the Heavens', 'extended': '1',
                                               'limit': '100'}] * 2)  # the indexers its own searches asked, in their order
        [stand_in] = self.opened
        self.assertFalse(stand_in.srv.state.limit_reached)
        live = json.loads(read(run_dir, evidence.DIR, '01-02-battle-through-the-heavens', evidence.LIVE))
        kept = live['play']['clues']['search-missed-yearless-release']
        self.assertEqual(kept['answer'], 'yes', kept['facts'])
        self.assertIn(f'drunkenslug: {SHRIDHUU} (category TV > Anime, 5070; 3.0 GB; no year in its name)', kept['facts'])
        self.assertIn("the play's search of drunkenslug cat=2000&q=Battle Through the Heavens The Battle of Two Emperors "
                      '2026&t=search missed these 5: the year 2026, not in the name; category 2000, not 5070', kept['facts'])
        self.assertIn('ninjacentral: 10 hits of 977, 0 of them a release of the film', kept['facts'])
        # the Clue Diagnosis runs reads the kept answer
        ev = evidence.read(os.path.join(run_dir, evidence.DIR, '01-02-battle-through-the-heavens'))
        got = clues.run('search-missed-yearless-release', ev, diagnosis.failures(ev)[0])
        self.assertEqual((got['answer'], got['facts'][0]), ('yes', f"asked live at {live['play']['t']}"))

    def test_the_searches_are_counted_by_the_allowance_and_no_key_is_kept(self):
        self.after(self.check_with(HEAVENS))
        left, problem = allowance.left({'key_file': self.key_file, 'runs_root': self.runs_root, 'test_dir': self.root})
        self.assertIsNone(problem)
        self.assertEqual((left['ninjacentral']['search'], left['drunkenslug']['search']), (1999, 999))
        with open(os.path.join(self.runs_root, brainrun.PING_LOG)) as f:
            text = f.read()
        self.assertNotIn('nc-key', text)
        self.assertNotIn('ds-key', text)

    def test_no_missed_release_in_part_of_a_larger_answer_is_cant_tell(self):  # owner's pick, 2026-11-30
        run_dir = self.check_with(GHOST)
        self.after(run_dir)
        self.assertEqual(len(FakeIndexers.asked), 1)  # the play asked NinjaCentral alone
        kept = json.loads(read(run_dir, evidence.DIR, '01-265-ghost-in-the-shell', evidence.LIVE))['play']['clues']
        self.assertEqual(kept['search-missed-yearless-release']['answer'], "can't tell")
        self.assertIn('not counted: 10 with an episode or season marker, 6 with another year',
                      kept['search-missed-yearless-release']['facts'])
        self.assertEqual(kept['search-missed-yearless-release']['facts'][-1],
                         'ninjacentral: 16 of its 2358 hits were read, so a missed release may be among the rest')

    def test_an_indexer_answering_an_error_is_cant_tell_unless_another_found_one(self):
        FakeIndexers.wrong = ('drunkenslug',)
        run_dir = self.check_with(HEAVENS)
        self.after(run_dir)
        kept = json.loads(read(run_dir, evidence.DIR, '01-02-battle-through-the-heavens', evidence.LIVE))['play']['clues']
        self.assertEqual(kept['search-missed-yearless-release']['answer'], "can't tell")
        self.assertEqual(kept['search-missed-yearless-release']['facts'][-1], 'drunkenslug answered 200 with an error')

    def test_only_a_play_with_nothing_to_play_is_searched(self):
        self.after(self.check_with(READ_ERROR))
        self.assertEqual((self.opened, FakeIndexers.asked), ([], []))
        ev = evidence.read(READ_ERROR)
        got = clues.run('search-missed-yearless-release', ev, diagnosis.failures(ev)[0])
        self.assertEqual(got['answer'], "can't tell")

    def test_a_stand_in_that_cannot_start_is_said_and_diagnosis_goes_on(self):
        def refuse():
            raise OSError('Address already in use')
        run_dir = self.check_with(HEAVENS)
        self.after(run_dir, search=refuse)
        folder = os.path.join(run_dir, evidence.DIR, '01-02-battle-through-the-heavens')
        self.assertEqual(json.loads(read(folder, evidence.LIVE))['play']['error'], 'OSError: Address already in use')
        ev = evidence.read(folder)
        got = clues.run('search-missed-yearless-release', ev, diagnosis.failures(ev)[0])
        self.assertEqual(got, {'clue': 'search-missed-yearless-release', 'answer': "can't tell",
                               'facts': ['the live searches could not run after this check: OSError: Address already in use']})
        self.assertTrue(os.path.exists(os.path.join(folder, diagnosis.STORED)))

    def test_a_kept_answer_of_the_usenet_clues_is_kept_beside_it(self):
        run_dir = self.check_with(HEAVENS)
        folder = os.path.join(run_dir, evidence.DIR, '01-02-battle-through-the-heavens')
        with open(os.path.join(folder, evidence.LIVE), 'w') as f:
            json.dump({'t': 'earlier', 'clues': {'articles-missing': {}}}, f)
        self.after(run_dir)
        live = json.loads(read(folder, evidence.LIVE))
        self.assertEqual((live['t'], live['clues']), ('earlier', {'articles-missing': {}}))
        self.assertIn('play', live)


def rss(*titles, total=None, category='2000'):
    """A newznab search answer holding `titles` (made here, in the shape of the recorded ones)."""
    items = ''.join(f'<item><title>{t}</title><category>Movies</category>'
                    f'<newznab:attr name="category" value="{category}" /><newznab:attr name="size" value="1000000000" />'
                    '</item>' for t in titles)
    return (f'<rss><channel><newznab:response offset="0" total="{total or len(titles)}" />{items}</channel></rss>').encode()


def made_play(case, label, lines, kept=()):
    """An evidence folder of a film's play that had nothing to play: its stand-in `lines`, and `kept` answers
    ((slug, request, body))."""
    folder = os.path.join(tempdir(case), 'play')
    os.makedirs(os.path.join(folder, 'logs'))
    outcome = {'outcome': 'nothing to play', 'why': 'the list held no Source', 'sources': 0}
    with open(os.path.join(folder, 'evidence.json'), 'w') as f:
        json.dump({'format': 1, 'title': ['movie', 'tt1', label, 'popular-film', None], 'label': label,
                   'kept_because': 'nothing to play', 'outcome': outcome, 'failed_sources': []}, f)
    open(os.path.join(folder, 'steps.jsonl'), 'w').close()
    with open(os.path.join(folder, 'logs', 'standin.log'), 'w') as f:
        f.write(''.join(line + '\n' for line in lines))
    for n, (slug, request, body) in enumerate(kept):
        os.makedirs(os.path.join(folder, 'answers', slug), exist_ok=True)
        with open(os.path.join(folder, 'answers', slug, f'{n}.meta.json'), 'w') as f:
            json.dump({'status': 200, 'request': request}, f)
        with open(os.path.join(folder, 'answers', slug, f'{n}.body'), 'wb') as f:
            f.write(body)
    ev = evidence.read(folder)
    return ev, diagnosis.failures(ev)[0]


def asked(ev, failure, answers):
    """The live search Clue on a made play, each indexer answering from `answers` {slug: body}."""
    return clues.run_live_search('search-missed-yearless-release', ev, failure,
                                 lambda slug, params: (200, answers[slug]) if slug in answers else None)


def record(slug, query):
    return f'RECORD {slug} api {query} -> 200 900 bytes from=172.18.0.2 t=1'


class YearlessMatchTest(unittest.TestCase):
    """What the Clue counts as a release of the film, on made answers (review of #320)."""

    def test_no_missed_release_in_a_whole_answer_is_no_and_in_part_of_one_cant_tell(self):
        q = 'cat=2000&extended=1&q=Film Name 2023&t=search'
        other = 'Film.Name.S01E01.1080p.WEB-DL-GRP'
        for total, want in ((1, 'no'), (101, "can't tell")):  # the answer gives 1 hit: read whole only when that is all
            with self.subTest(total=total):
                ev, f = made_play(self, 'Film Name', [record('nc', q)], [('nc', 'api ' + q, rss())])
                got = asked(ev, f, {'nc': rss(other, total=total)})
                self.assertEqual(got['answer'], want, got['facts'])
        self.assertEqual(got['facts'][-1], 'nc: 1 of its 101 hits were read, so a missed release may be among the rest')

    def test_a_missed_release_in_part_of_a_larger_answer_is_still_yes(self):
        q = 'cat=2000&extended=1&q=Film Name 2023&t=search'
        ev, f = made_play(self, 'Film Name', [record('nc', q)], [('nc', 'api ' + q, rss())])
        got = asked(ev, f, {'nc': rss('Film.Name.1080p.WEB-DL-GRP', total=977)})
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_a_number_in_the_films_own_name_is_not_another_year(self):
        q = 'cat=2000&extended=1&q=Blade Runner 2049 2017&t=search'
        ev, f = made_play(self, 'Blade Runner 2049', [record('nc', q)], [('nc', 'api ' + q, rss())])
        got = asked(ev, f, {'nc': rss('Blade.Runner.2049.2160p.UHD.BluRay.x265-GRP')})
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_a_play_whose_searches_name_no_year_cannot_compare_years(self):
        q = 'extended=1&imdbid=1&t=movie'
        ev, f = made_play(self, 'Film Name', [record('nc', q)], [('nc', 'api ' + q, rss())])
        got = asked(ev, f, {'nc': rss('Film.Name.2023.1080p.WEB-DL-GRP')})
        self.assertNotEqual(got['answer'], 'no', got['facts'])

    def test_an_episode_word_of_the_films_own_name_is_no_episode_marker(self):
        q = 'cat=2000&extended=1&q=Star Wars Episode IV A New Hope 1977&t=search'
        ev, f = made_play(self, 'Star Wars: Episode IV - A New Hope', [record('nc', q)], [('nc', 'api ' + q, rss())])
        got = asked(ev, f, {'nc': rss('Star.Wars.Episode.IV.A.New.Hope.1080p.BluRay.x264-GRP')})
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_a_title_with_an_ampersand_is_read_whole_from_the_stand_ins_log(self):
        q = 'cat=2000&extended=1&q=Fast & Furious 2009&t=search'
        ev, f = made_play(self, 'Fast & Furious', [record('nc', q)], [('nc', 'api ' + q, rss())])
        got = asked(ev, f, {'nc': rss('Fast.and.Furious.1080p.BluRay.x264-GRP')})
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_an_unkept_answer_of_another_indexer_or_an_error_does_not_hide_a_found_release(self):
        q = 'cat=2000&extended=1&q=Film Name 2023&t=search'
        lines = [record('nc', q), f'ERROR nc api {q}&offset=100 -> 503 from=172.18.0.2 t=2', record('ds', q)]
        ev, f = made_play(self, 'Film Name', lines, [('nc', 'api ' + q, rss())])  # DrunkenSlug's answer not kept
        got = asked(ev, f, {'nc': rss('Film.Name.1080p.WEB-DL-GRP'), 'ds': rss()})
        self.assertEqual(got['answer'], 'yes', got['facts'])


def made_episode_play(case, label, imdb, other_names, lines, kept=(), aired=None):
    """An evidence folder of an episode's play that had nothing to play: KaijuFlow's search line naming the title's
    other names (`other_names`, as the title lookup tagged them), its stand-in `lines` and `kept` answers; `aired` the
    draw's air date."""
    ev, failure = made_play(case, label, lines, kept)
    m = re.match(r'^(.*) S(\d+)E(\d+)$', label)
    meta = dict(ev.meta, title=['series', f'{imdb}:{int(m.group(2))}:{int(m.group(3))}', label, 'popular-episode', aired])
    with open(os.path.join(ev.folder, 'evidence.json'), 'w') as f:
        json.dump(meta, f)
    with open(os.path.join(ev.folder, 'steps.jsonl'), 'w') as f:
        f.write(json.dumps({'step': 'search', 'ms': 0, 'ok': True, 'ref': f'{imdb}:1:2', 'title': m.group(1),
                            'other_names': other_names, 'at_once': False}) + '\n')
    ev = evidence.read(ev.folder)
    return ev, diagnosis.failures(ev)[0]


NATIVE = '주간 합창'  # TVDB's native name of a show KaijuFlow asks by its English one (rules.md, Latin only)
CHORUS = [{'name': NATIVE, 'from': 'native', 'ask': 'proof'}]


def asked_native(ev, failure, answers, seen=None):
    """The Clue posted-under-native-name on a made play, each indexer answering from `answers` {slug: body}."""
    def search(slug, params):
        if seen is not None:
            seen.append((slug, params))
        return (200, answers[slug]) if slug in answers else None
    return clues.run_live_search('posted-under-native-name', ev, failure, search)


class PostedUnderNativeNameTest(unittest.TestCase):
    """#477: a title KaijuFlow never asks by its native name (rules.md "Names are searched in Latin letters only") is
    searched live by it, composed, on the indexers its play asked; yes when that finds a release of the right title and
    episode the play's own searches did not, no when it finds nothing or only wrong ones."""
    Q = 'cat=5000&extended=1&q=KaijuFlow Weekly Chorus S01E02&t=search'

    def play(self, other_names=CHORUS):
        return made_episode_play(self, 'KaijuFlow Weekly Chorus S01E02', 'tt0412001', other_names,
                                 [record('nc', self.Q)], [('nc', 'api ' + self.Q, rss())])

    def test_a_release_of_the_episode_posted_under_the_native_name_is_yes(self):
        ev, f = self.play()
        seen = []
        got = asked_native(ev, f, {'nc': rss(f'{NATIVE}.S01E02.1080p.WEB-DL.AAC2.0.H.264-KFKR', category='5040')}, seen)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(seen, [('nc', {'t': 'search', 'q': NATIVE, 'extended': '1', 'limit': '100'})])
        self.assertIn(f'nc: {NATIVE}.S01E02.1080p.WEB-DL.AAC2.0.H.264-KFKR (category Movies, 5040; 1.0 GB)', got['facts'])

    def test_the_native_name_is_sent_composed(self):
        ev, f = self.play([{'name': unicodedata.normalize('NFD', NATIVE), 'from': 'native', 'ask': 'proof'}])
        seen = []
        asked_native(ev, f, {'nc': rss()}, seen)
        self.assertEqual(seen[0][1]['q'], NATIVE)

    def test_only_other_episodes_or_other_shows_is_no(self):
        ev, f = self.play()
        junk = rss(f'{NATIVE}.S01E03.1080p.WEB-DL-KFKR', f'{NATIVE} 2.S01E02.1080p.WEB-DL-KFKR', 'E02', 'Other.Show.S01E02-X')
        got = asked_native(ev, f, {'nc': junk})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_an_empty_answer_is_no(self):
        ev, f = self.play()
        got = asked_native(ev, f, {'nc': rss()})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_release_the_plays_own_search_found_is_not_counted(self):
        right = f'{NATIVE}.S01E02.1080p.WEB-DL-KFKR'
        ev, f = made_episode_play(self, 'KaijuFlow Weekly Chorus S01E02', 'tt0412001', CHORUS,
                                  [record('nc', self.Q)], [('nc', 'api ' + self.Q, rss(right))])
        got = asked_native(ev, f, {'nc': rss(right)})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_title_with_no_native_name_is_not_searched(self):
        ev, f = self.play([{'name': 'Chorus Weekly', 'from': 'tvdb', 'ask': 'proof'}])
        seen = []
        got = asked_native(ev, f, {'nc': rss()}, seen)
        self.assertEqual((got['answer'], seen), ('no', []), got['facts'])


SHOW = 'KaijuFlow Ward S01E02'
SHOW_Q = 'cat=5000&extended=1&q=KaijuFlow Ward S01E02&t=search'
SHOW_ID_Q = 'ep=2&extended=1&imdbid=0412002&season=1&t=tvsearch'
SHORT = [{'name': 'Ward', 'from': 'tvdb', 'ask': 'short'}]


def ward_play(case, answers, lines=None, other_names=(), aired=None):
    """A made play of KaijuFlow Ward S01E02 that had nothing to play: `answers` {query: body} kept, each sent to the
    stand-in as a RECORD line (or `lines`)."""
    lines = [record('nc', q) for q in answers] if lines is None else lines
    return made_episode_play(case, SHOW, 'tt0412002', list(other_names), lines,
                             [('nc', 'api ' + q, body) for q, body in answers.items()], aired)


SEASON_PAGES = os.path.join(HERE, 'fixtures', '2026-12-10-season-pages')
CASUALTY_PAGES = os.path.join(SEASON_PAGES, '01-casualty-s01e02')  # `Casualty S01` read 200 of 547 hits (#868)


class IndexerAnswerNamesEpisodeTest(unittest.TestCase):
    """#829: does an item in the play's kept indexer answers name the drawn episode of the drawn show (the quick
    check's title rule): yes names it; no needs every search answered and kept, and each indexer's search for the
    episode itself read whole; else can't tell."""

    def ask(self, ev, f):
        return clues.run('indexer-answer-names-episode', ev, f)

    def test_an_item_naming_the_episode_is_yes(self):
        got = self.ask(*ward_play(self, {SHOW_Q: rss('KaijuFlow.Ward.S01E02.1080p.WEB-DL-GRP', 'Other.Show.S01E02-X')}))
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('nc, cat=5000&q=KaijuFlow Ward S01E02&t=search: KaijuFlow.Ward.S01E02.1080p.WEB-DL-GRP', got['facts'])

    def test_only_other_episodes_and_other_shows_in_whole_answers_is_no(self):
        junk = rss('KaijuFlow.Ward.S01E03-X', 'KaijuFlow.Ward.1900s.S01E05.WEBRip-X', 'Other.Show.S01E02-X',
                   'This.Ward.Has.KaijuFlow.Million.S01E02-X')
        got = self.ask(*ward_play(self, {SHOW_Q: junk, SHOW_ID_Q: rss()}))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][-1], 'no item of the 2 kept answers names KaijuFlow Ward S01E02')

    def test_a_namesake_with_the_episodes_marker_is_not_the_episode(self):
        # the three shapes of Casualty S01E02's answers (#868): more words between the name and the marker, the name
        # after the marker, as an episode's title, and the name as the release group
        for name in ('KaijuFlow.Ward.1900s.S01E02.WEBRip-X', 'KaijuFlow.Ward.24.7.S01E02.1080p.HDTV-X',
                     'V.for.Valor.S01E02.The.KaijuFlow.Ward.1080p-FLUX', 'Almost.Done.S01E02.1080p.WEB.h264-KaijuFlow.Ward'):
            with self.subTest(name=name):
                got = self.ask(*ward_play(self, {SHOW_Q: rss(name), SHOW_ID_Q: rss()}))
                self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_country_tag_or_a_year_before_the_marker_may_be_the_show_itself(self):
        # the title rule knows few country tags, so it may turn away the drawn show's own episode (#843, #868)
        for name in ('KaijuFlow.Ward.CA.S01E02.DVDRip-GRP', 'KaijuFlow.Ward.2005.NZ.S01E02-GRP',
                     'KaijuFlow.Ward.CA.2005.S01E02-GRP', 'KaijuFlow.Ward.CA.S01.1080p.WEB-DL-GRP'):
            with self.subTest(name=name):
                got = self.ask(*ward_play(self, {SHOW_Q: rss(name), SHOW_ID_Q: rss()}))
                self.assertEqual(got['answer'], "can't tell", got['facts'])
                self.assertIn(name, ' '.join(got['facts']))

    def test_a_longer_name_right_before_the_marker_still_cannot_tell(self):
        got = self.ask(*ward_play(self, {SHOW_Q: rss('The.KaijuFlow.Ward.S01E02.DVDRip-GRP'), SHOW_ID_Q: rss()}))
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_longer_names_pack_is_not_the_shows(self):  # Blood.Brothers.S02 is not Brothers' season 2
        got = self.ask(*ward_play(self, {SHOW_Q: rss('Blood.KaijuFlow.Ward.S01.1080p-GRP'), SHOW_ID_Q: rss()}))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_only_the_searches_a_season_pack_no_names_count_as_read(self):
        second = 'cat=5000&extended=1&q=Ward S01&t=search'
        ev, f = season_play(self, more={second: rss(*others(1, 100), total=300)})
        first = {'indexer': 'nc', 'search': 'cat=5000&q=KaijuFlow Ward S01&t=search', 'hits': 250}
        both = [first, {'indexer': 'nc', 'search': 'cat=5000&q=Ward S01&t=search', 'hits': 300}]
        for answer, read_live, want in (('no', both, 'no'), ('no', [first], "can't tell"), ("can't tell", both, "can't tell"),
                                        ('yes', both, "can't tell"), ('no', [dict(x, indexer='ds') for x in both], "can't tell")):
            with self.subTest(answer=answer, read=read_live):
                with open(os.path.join(ev.folder, evidence.LIVE), 'w') as fh:
                    json.dump({'play': {'t': 'now', 'clues': {'season-pack-search': {'answer': answer, 'facts': [], 'read': read_live}}}}, fh)
                got = self.ask(evidence.read(ev.folder), f)
                self.assertEqual(got['answer'], want, got['facts'])

    def test_casualtys_namesakes_leave_only_its_unread_pages(self):
        # the Drill-down 2026-12-10T011601Z: the kept answers hold Casualty 1900s, Casualty 24/7 and more (#868)
        ev = evidence.read(CASUALTY_PAGES)
        got = self.ask(ev, diagnosis.failures(ev)[0])
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertEqual(got['facts'][1:], ["the play's search ninjacentral, cat=5000&q=Casualty S01&t=search was read only in "
                                            'part (200 of its 547 hits), so the rest may hold the episode'])

    def test_a_search_read_whole_over_its_pages_is_whole(self):
        q2 = 'cat=5000&extended=1&offset=100&q=KaijuFlow Ward S01E02&t=search'
        first = rss(*[f'Other.Show.S01E{n:02d}-X' for n in range(1, 101)], total=150)
        got = self.ask(*ward_play(self, {SHOW_Q: first, q2: rss(*[f'Other.Show.S02E{n:02d}-X' for n in range(1, 51)], total=150)}))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_pack_of_its_season_may_hold_it_so_cannot_tell(self):
        # a namesake's packs (Doctors.S01, Casebook episode-not-on-indexers-namesake-packs) look the same by name (#843)
        got = self.ask(*ward_play(self, {SHOW_Q: rss('KaijuFlow.Ward.S01.1080p.BluRay-GRP'), SHOW_ID_Q: rss()}))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('nc, cat=5000&q=KaijuFlow Ward S01E02&t=search: KaijuFlow.Ward.S01.1080p.BluRay-GRP is a pack of season '
                      '1, which may hold it', got['facts'])

    def test_an_item_with_the_name_and_the_episode_that_the_title_rule_turns_away_cannot_tell(self):
        # the rule is Search Flow's own: a real episode it turns away is a miss of Codename: Kaiju's, not the indexers' (#843)
        got = self.ask(*ward_play(self, {SHOW_Q: rss('KaijuFlow.Ward.CA.S01E02.DVDRip-GRP'), SHOW_ID_Q: rss()}))
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertIn('nc, cat=5000&q=KaijuFlow Ward S01E02&t=search: KaijuFlow.Ward.CA.S01E02.DVDRip-GRP holds the name and '
                      "S01E02, but the check's title rule turns it away", got['facts'])

    def test_a_partly_read_answer_beside_a_whole_episode_search_cannot_tell(self):
        season_q = 'cat=5000&extended=1&q=KaijuFlow Ward S01&t=search'
        for answers in ({SHOW_ID_Q: rss(), SHOW_Q: rss('Other.Show.S01E01-X', total=140)},
                        {SHOW_ID_Q: rss(), SHOW_Q: rss(), season_q: rss('Other.Show.S01E01-X', total=300)}):
            with self.subTest(answers=list(answers)):
                got = self.ask(*ward_play(self, answers))
                self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_full_page_with_no_total_may_be_cut_so_cannot_tell(self):
        page = rss(*[f'Other.Show.S01E{n:02d}-X' for n in range(1, 101)]).replace(b'<newznab:response offset="0" total="100" />', b'')
        got = self.ask(*ward_play(self, {SHOW_ID_Q: rss(), SHOW_Q: page}))
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_search_met_by_a_limit_or_refused_cannot_tell(self):
        for line in (f'LIMIT_REACHED indexer=nc at=2026-12-10T01:00:00Z status=429 api {SHOW_Q} from=172.18.0.3 t=1',
                     f'REFUSED nc api {SHOW_Q} (token leads to another host) from=172.18.0.3 t=1'):
            with self.subTest(line=line[:8]):
                got = self.ask(*ward_play(self, {SHOW_ID_Q: rss()}, lines=[record('nc', SHOW_ID_Q), line]))
                self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_play_that_wrote_no_line_of_its_other_names_cannot_tell(self):
        ev, f = made_episode_play(self, SHOW, 'tt0412002', [], [record('nc', SHOW_Q)], [('nc', 'api ' + SHOW_Q, rss())])
        with open(os.path.join(ev.folder, 'steps.jsonl'), 'w') as fh:  # a build before other_names
            fh.write(json.dumps({'step': 'search', 'ms': 0, 'ok': True, 'title': 'KaijuFlow Ward'}) + '\n')
        got = self.ask(evidence.read(ev.folder), f)
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_an_item_under_the_shows_own_name_is_yes_even_with_its_other_names_unknown(self):
        ev, f = made_episode_play(self, SHOW, 'tt0412002', [], [record('nc', SHOW_Q)],
                                  [('nc', 'api ' + SHOW_Q, rss('KaijuFlow.Ward.S01E02.720p-GRP'))])
        with open(os.path.join(ev.folder, 'steps.jsonl'), 'w') as fh:
            fh.write(json.dumps({'step': 'search', 'ms': 0, 'ok': True, 'title': 'KaijuFlow Ward'}) + '\n')
        got = self.ask(evidence.read(ev.folder), f)
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_its_air_date_names_it(self):
        got = self.ask(*ward_play(self, {SHOW_Q: rss('KaijuFlow.Ward.2024.03.14.720p.HDTV-GRP')}, aired='2024-03-14'))
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_a_name_the_play_searched_by_names_it(self):
        got = self.ask(*ward_play(self, {SHOW_Q: rss('Ward.S01E02.720p.HDTV-GRP')}, other_names=SHORT))
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_an_answer_not_kept_or_not_given_cannot_tell(self):
        for lines in ([record('nc', SHOW_Q), record('nc', SHOW_ID_Q)], [record('nc', SHOW_Q), f'MISS nc api {SHOW_ID_Q} from=1 t=1']):
            with self.subTest(lines=lines[1][:6]):
                got = self.ask(*ward_play(self, {SHOW_Q: rss()}, lines=lines))
                self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_an_indexer_whose_episode_search_was_not_read_whole_cannot_tell(self):
        season_q = 'cat=5000&extended=1&q=KaijuFlow Ward S01&t=search'
        for answers in ({season_q: rss('Other.Show.S01E01-X')}, {SHOW_Q: rss('Other.Show.S01E01-X', total=140)}):
            with self.subTest(answers=list(answers)):
                got = self.ask(*ward_play(self, answers))
                self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_film_is_not_asked_about(self):
        q = 'cat=2000&extended=1&q=Film Name 2023&t=search'
        got = self.ask(*made_play(self, 'Film Name', [record('nc', q)], [('nc', 'api ' + q, rss())]))
        self.assertEqual(got['answer'], "can't tell", got['facts'])


SEASON_Q = 'cat=5000&extended=1&q=KaijuFlow Ward S01&t=search'
WARD_PACK = 'KaijuFlow.Ward.S01.1080p.BluRay-GRP'


def others(first, last):
    """Titles `first` to `last` of another show's episodes: one page or more of hits that are never the drawn one's."""
    return [f'Other.Show.S09E{n:04d}.720p-X' for n in range(first, last + 1)]


def season_play(case, total=250, query=SEASON_Q, first=None, more=None):
    """A made play of KaijuFlow Ward S01E02 whose search for the episode itself was read whole and whose season search
    `query` gave page 1 (`first`, else 100 other shows' hits) of `total`; `more` {query: body} of further answers."""
    return ward_play(case, {SHOW_Q: rss(), query: rss(*(first or others(1, 100)), total=total), **(more or {})})


def asked_season(ev, failure, pages, spare=1000, seen=None):
    """The Clue season-pack-search on a made play, each request answered from `pages` {offset: body}, `spare` the
    searches an indexer may still be asked today."""
    def search(slug, params):
        if seen is not None:
            seen.append((slug, params))
        body = pages.get(int(params['offset']))
        return None if body is None else (200, body)
    return clues.run_live_search('season-pack-search', ev, failure, search, lambda slug: (spare, ''))


class SeasonPackSearchTest(unittest.TestCase):
    """#868: the pages of the play's season searches that it never read, asked live: yes when one holds a pack of the
    drawn season, no when all are read and none does, else can't tell."""

    def test_a_pack_on_an_unread_page_is_yes_and_ends_the_reading(self):
        ev, f = season_play(self, total=350)
        seen = []
        got = asked_season(ev, f, {100: rss(*others(101, 199), WARD_PACK, total=350)}, seen=seen)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn(f'nc, cat=5000&q=KaijuFlow Ward S01&t=search&offset=100: {WARD_PACK} is a pack of season 1, which may hold '
                      'it', got['facts'])
        self.assertEqual(seen, [('nc', {'cat': '5000', 'extended': '1', 'q': 'KaijuFlow Ward S01', 't': 'search',
                                        'offset': '100'})])  # the play's own request, from where it stopped

    def test_every_page_read_and_no_pack_is_no_and_names_the_search_it_read(self):
        ev, f = season_play(self)
        got = asked_season(ev, f, {100: rss(*others(101, 200), total=250), 200: rss(*others(201, 250), total=250)})
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['read'], [{'indexer': 'nc', 'search': 'cat=5000&q=KaijuFlow Ward S01&t=search', 'hits': 250}])

    def cannot_tell(self, ev, f, pages, spare=1000, asks=None):
        """The facts of a can't tell, after `asks` requests."""
        seen = []
        got = asked_season(ev, f, pages, spare, seen)
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertNotIn('read', got)
        if asks is not None:
            self.assertEqual(len(seen), asks, seen)
        return ' | '.join(got['facts'])

    def test_a_pack_of_several_seasons_in_the_first_seasons_search_is_yes(self):
        later = 'KaijuFlow Ward S03E02'
        ev, f = made_episode_play(self, later, 'tt0412002', [], [record('nc', SEASON_Q)],
                                  [('nc', 'api ' + SEASON_Q, rss(*others(1, 100), total=150))])
        got = asked_season(ev, f, {100: rss(*others(101, 149), 'KaijuFlow.Ward.S01-S03.1080p.BluRay-GRP', total=150)})
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_the_episode_itself_on_an_unread_page_is_yes(self):
        ev, f = season_play(self, total=101)
        got = asked_season(ev, f, {100: rss('KaijuFlow.Ward.S01E02.720p-GRP', total=101)})
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_no_season_search_read_in_part_asks_nothing_and_says_so(self):
        ev, f = season_play(self, total=100)
        seen = []
        got = asked_season(ev, f, {}, seen=seen)
        self.assertEqual((got['answer'], seen), ('no', []), got['facts'])
        self.assertIn('no season search of the play was read only in part, so nothing was asked', got['facts'])

    def test_a_pack_on_a_page_the_play_read_is_yes_and_asks_nothing(self):
        ev, f = season_play(self, first=[WARD_PACK, *others(1, 99)])
        seen = []
        got = asked_season(ev, f, {}, seen=seen)
        self.assertEqual((got['answer'], seen), ('yes', []), got['facts'])

    def test_an_empty_or_short_page_before_the_total_is_not_read_whole(self):
        for page in (rss(total=250), rss(*others(101, 130), total=250)):
            ev, f = season_play(self)
            with self.subTest(size=len(page)):
                self.assertIn('before its 250 hits', self.cannot_tell(ev, f, {100: page, 130: rss(*others(131, 250), total=250),
                                                                              200: rss(*others(201, 250), total=250)}, asks=1))

    def test_a_page_missing_between_two_read_ones_is_read_live(self):
        gone, kept = SEASON_Q.replace('&q=', '&offset=100&q='), SEASON_Q.replace('&q=', '&offset=200&q=')
        ev, f = ward_play(self, {SEASON_Q: rss(*others(1, 100), total=300), kept: rss(*others(201, 300), total=300)},
                          lines=[record('nc', SEASON_Q), f'MISS nc api {gone} from=1 t=1', record('nc', kept)])
        pages = {100: rss(*others(101, 200), total=300), 200: rss(*others(201, 300), total=300)}
        self.assertIn('nc needs 2 more pages', self.cannot_tell(ev, f, pages, spare=1, asks=0))
        self.assertEqual(asked_season(ev, f, pages, spare=2)['read'][0]['hits'], 300)

    def test_a_last_page_with_more_hits_than_were_left_or_page_one_again_is_not_read_whole(self):
        second = SEASON_Q.replace('&q=', '&offset=100&q=')
        for last in (others(1, 100), others(201, 251), others(1, 50)):  # page 1 again, one hit too many, page 1 cut short
            ev, f = season_play(self, total=250, more={second: rss(*others(101, 200), total=250)})
            with self.subTest(hits=len(last)):
                self.assertIn('not read whole', self.cannot_tell(ev, f, {200: rss(*last, total=250)}, asks=1))

    def test_another_plays_season_search_is_neither_counted_nor_paid_for(self):
        # a full check's play beside it: Jeopardy S01 in the log of Sturm der Liebe S12E66
        other, page2 = SEASON_Q.replace('KaijuFlow Ward', 'Jeopardy'), SEASON_Q.replace('&q=KaijuFlow Ward', '&offset=100&q=Jeopardy')
        season_9 = SEASON_Q.replace('S01', 'S09')
        for beside in ({other: rss(*others(1, 100), total=90000)}, {page2: rss(*others(101, 200), total=549)},
                       {season_9: rss(*others(1, 100), total=90000)}):
            ev, f = season_play(self, total=150, more=beside)
            seen = []
            with self.subTest(beside=list(beside)):
                got = asked_season(ev, f, {100: rss(*others(101, 150), total=150)}, seen=seen)
                self.assertEqual((got['answer'], len(seen)), ('no', 1), got['facts'])

    def test_no_page_is_asked_once_a_no_is_out_of_reach(self):
        unsure, own = 'KaijuFlow.Ward.CA.S01.720p-GRP', rss('KaijuFlow.Ward.S01E02.720p-GRP')
        ev, f = season_play(self, total=5000, first=[unsure, *others(1, 99)])
        self.assertIn('so no more pages were asked', self.cannot_tell(ev, f, {100: rss(*others(101, 200), total=5000)}, asks=0))
        ev, f = season_play(self, total=5000)  # the one page that shows it is the last one asked
        self.cannot_tell(ev, f, {100: rss(unsure, *others(101, 199), total=5000), 200: rss(*others(201, 300), total=5000)}, asks=1)
        ev, f = ward_play(self, {SHOW_Q: own, SEASON_Q: rss(*others(1, 100), total=5000)})  # the episode itself, in another search
        seen = []
        self.assertEqual((asked_season(ev, f, {}, seen=seen)['answer'], seen), ('yes', []))

    def test_a_season_search_without_its_first_page_or_a_total_cannot_tell(self):
        second = SEASON_Q.replace('&q=', '&offset=100&q=')
        untold = rss(*others(101, 130)).replace(b'<newznab:response offset="0" total="30" />', b'')
        for answers, why in (({second: untold}, 'has no first page kept'), ({SEASON_Q: untold}, 'gave no total')):
            ev, f = ward_play(self, {SHOW_Q: rss(), **answers})
            with self.subTest(answers=list(answers)):
                self.assertIn(why, self.cannot_tell(ev, f, {}, asks=0))
        got = clues.run('indexer-answer-names-episode', *ward_play(self, {SHOW_Q: rss(), second: untold}))
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_page_given_twice_is_not_read_whole(self):  # an indexer that does not heed the offset
        ev, f = season_play(self, total=200)
        self.assertIn('gave an earlier page again', self.cannot_tell(ev, f, {100: rss(*others(1, 100), total=200)}, asks=1))

    def test_a_total_that_shrinks_while_it_is_read_is_not_read_whole(self):  # items moved up, past a page's edge
        ev, f = season_play(self, total=250)
        self.cannot_tell(ev, f, {100: rss(*others(101, 200), total=240), 200: rss(*others(201, 240), total=240)}, asks=2)

    def test_a_total_that_grows_is_read_to_its_new_end(self):
        ev, f = season_play(self, total=200)
        pages = {100: rss(*others(101, 200), total=201), 200: rss(*others(201, 201), total=201)}
        self.assertEqual(asked_season(ev, f, pages)['read'][0]['hits'], 201)
        self.assertIn('more than could be asked of nc', self.cannot_tell(*season_play(self, total=200), pages, spare=1, asks=1))

    def test_an_indexer_that_does_not_answer_or_is_at_its_limit_cannot_tell(self):
        ev, f = season_play(self)
        self.assertIn('did not answer', self.cannot_tell(ev, f, {}, asks=1))
        limit = b'<error code="500" description="Request limit reached"/>'
        self.assertIn('its limit is reached', self.cannot_tell(ev, f, {100: limit}, asks=1))

    def test_a_search_past_the_page_cap_asks_no_page_and_says_how_many_it_needs(self):
        cap = clues.SEASON_PAGES_CAP
        ev, f = season_play(self, total=100 + 100 * cap + 1)
        self.assertIn(f'nc needs {cap + 1} more pages, and the most this Clue asks of an indexer is {cap}', self.cannot_tell(ev, f, {100: rss(total=1)}, asks=0))

    def test_the_cap_is_over_all_the_season_searches_of_an_indexer(self):
        cap, second = clues.SEASON_PAGES_CAP, SEASON_Q.replace('KaijuFlow Ward', 'Ward')
        half = 100 + 100 * (cap // 2 + 1)
        ev, f = ward_play(self, {SHOW_Q: rss(), **{q: rss(*others(1, 100), total=half) for q in (SEASON_Q, second)}},
                          other_names=[{'name': 'Ward', 'from': 'tmdb', 'ask': 'asked'}])
        self.assertIn(f'nc needs {2 * (cap // 2 + 1)} more pages', self.cannot_tell(ev, f, {}, asks=0))

    def test_an_indexer_short_of_searches_today_asks_no_page(self):
        ev, f = season_play(self, total=350)  # 3 more pages
        self.assertIn('nc needs 3 more pages, and 2 can be asked today', self.cannot_tell(ev, f, {}, spare=2, asks=0))
        self.assertIn('nc needs 3 more pages, and 0 can be asked today', self.cannot_tell(ev, f, {}, spare=-5, asks=0))

    def test_one_indexer_that_cannot_be_read_whole_stops_the_others_too(self):
        lines = [record('nc', SEASON_Q), record('ds', SEASON_Q)]
        ev, f = made_episode_play(self, SHOW, 'tt0412002', [], lines, [
            ('nc', 'api ' + SEASON_Q, rss(*others(1, 100), total=150))])
        with open(os.path.join(ev.folder, 'answers', 'nc', '0.body'), 'rb') as fh:
            body = fh.read()
        os.makedirs(os.path.join(ev.folder, 'answers', 'ds'))
        for name, text in (('0.meta.json', json.dumps({'status': 200, 'request': 'api ' + SEASON_Q}).encode()),
                           ('0.body', body.replace(b'total="150"', b'total="90000"'))):
            with open(os.path.join(ev.folder, 'answers', 'ds', name), 'wb') as fh:
                fh.write(text)
        self.assertIn('ds needs 899 more pages', self.cannot_tell(ev, f, {100: rss(*others(101, 150), total=150)}, asks=0))

    def test_an_allowance_that_cannot_be_read_asks_nothing(self):
        ev, f = season_play(self)
        seen = []
        got = clues.run_live_search('season-pack-search', ev, f, lambda *a: seen.append(a), lambda slug: (None, 'no key file'))
        self.assertEqual((got['answer'], seen), ("can't tell", []))
        self.assertIn('no key file', ' '.join(got['facts']))

    def test_a_season_search_with_no_kept_first_page_or_no_total_asks_nothing(self):
        ev, f = ward_play(self, {SHOW_Q: rss()}, lines=[record('nc', SHOW_Q), f'MISS nc api {SEASON_Q} from=1 t=1'])
        self.cannot_tell(ev, f, {}, asks=0)
        second = SEASON_Q.replace('&q=', '&offset=100&q=')  # page 2 alone kept, page 1 another play's
        ev, f = ward_play(self, {SHOW_Q: rss(), second: rss(*others(101, 200), total=300)})
        self.assertIn('has no first page kept', self.cannot_tell(ev, f, {}, asks=0))
        untold = rss(*others(1, 100)).replace(b'<newznab:response offset="0" total="100" />', b'')
        ev, f = ward_play(self, {SHOW_Q: rss(), SEASON_Q: untold})
        self.cannot_tell(ev, f, {}, asks=0)

    def test_an_item_that_may_be_the_show_itself_is_never_a_no(self):
        ev, f = season_play(self, total=101)
        self.assertIn('KaijuFlow.Ward.CA.S01.720p-GRP', self.cannot_tell(
            ev, f, {100: rss('KaijuFlow.Ward.CA.S01.720p-GRP', total=101)}, asks=1))

    def test_a_play_that_wrote_no_line_of_its_names_asks_nothing(self):
        ev, f = season_play(self)
        with open(os.path.join(ev.folder, 'steps.jsonl'), 'w') as fh:
            fh.write(json.dumps({'step': 'search', 'ms': 0, 'ok': True, 'title': 'KaijuFlow Ward'}) + '\n')
        self.cannot_tell(evidence.read(ev.folder), f, {}, asks=0)

    def test_a_film_is_not_asked_about(self):
        q = 'cat=2000&extended=1&q=Film Name 2023&t=search'
        self.cannot_tell(*made_play(self, 'Film Name', [record('nc', q)], [('nc', 'api ' + q, rss())]), {}, asks=0)


class CouldHoldItTest(unittest.TestCase):
    """The rule above the others in both Clues (#868's reviews): a no only when nothing in hand could be the drawn
    episode or a pack holding it. Each name stands on a page the play never read, and then on one it did read."""

    def answers(self, name, label='KaijuFlow Ward S03E02', aired=None):
        """(season-pack-search's answer, then indexer-answer-names-episode's with that kept in live.json; the latter's with
        `name` on the page the play read)."""
        season = re.search(r' (S\d+)E', label).group(1)
        own_q, q = [f'cat=5000&extended=1&q=KaijuFlow Ward {x}&t=search' for x in (label.split()[-1], season)]

        def play(first, total):
            return made_episode_play(self, label, 'tt0412002', [], [record('nc', own_q), record('nc', q)],
                                     [('nc', 'api ' + own_q, rss()), ('nc', 'api ' + q, rss(*first, total=total))], aired)
        ev, f = play(others(1, 100), 101)
        live = asked_season(ev, f, {100: rss(name, total=101)})
        with open(os.path.join(ev.folder, evidence.LIVE), 'w') as fh:
            json.dump({'play': {'t': 'now', 'clues': {'season-pack-search': {k: v for k, v in live.items() if k != 'clue'}}}}, fh)
        after = clues.run('indexer-answer-names-episode', evidence.read(ev.folder), f)
        return live['answer'], after['answer'], clues.run('indexer-answer-names-episode', *play([name], 1))['answer']

    def test_a_range_that_holds_it_is_a_yes(self):
        for tail in ('S01-S05.1080p', 'S01-05.COMPLETE.1080p', 'S01.to.S05.1080p', 'Season.1-5.1080p', 'S03E01-08.1080p',
                     'S03E01-S03E08.1080p', 'S02E05-S03E08.1080p', '2005.S01-05.1080p', 'S01+S05.1080p'):
            with self.subTest(name=tail):
                self.assertEqual(self.answers(f'KaijuFlow.Ward.{tail}-GRP'), ('yes', "can't tell", "can't tell"))
        self.assertEqual(self.answers('KaijuFlow.Ward.S01E01-10.1080p-GRP', 'KaijuFlow Ward S01E02'), ('yes', "can't tell", "can't tell"))

    def test_an_episode_written_with_no_e_is_the_episode(self):
        self.assertEqual(self.answers('KaijuFlow.Ward.S0302.1080p'), self.answers('KaijuFlow.Ward.S03E02.1080p'))
        self.assertEqual(self.answers('KaijuFlow.Ward.S0302.1080p')[2], 'yes')

    def test_a_name_that_may_hold_it_cannot_tell(self):
        for name in ('KaijuFlow.Ward.302.HDTV', 'KaijuFlow.Ward.S03D01.COMPLETE.BLURAY',
                     'KaijuFlow.Ward.S01.05.1080p', 'KaijuFlow.Ward.S01 - 05', 'KaijuFlow.Ward.S0301-S0305',
                     'KaijuFlow.Ward.CA.S01-05', 'KaijuFlow.Ward.IE.S03E02', 'KaijuFlow.Ward.IE.S03', 'KaijuFlow.Ward.GERMAN.S03E02',
                     'KaijuFlow.Ward.AKA.Warda.S03E02', 'KaijuFlow.Ward.AKA.Warda.S03', 'Warda.Nine.AKA.KaijuFlow.Ward.S03',
                     'KaijuFlow.Ward.The.Complete.Series.S03E02', 'KaijuFlow.Ward.The.Complete.Series.S01-S05',
                     'KaijuFlow.Ward.The.Complete.Series.1080p', 'The.KaijuFlow.Ward.S03', 'The.KaijuFlow.Ward.S03E02',
                     'KaijuFlow.Ward.3rd.Season.E02', 'KaijuFlow.Ward.(Some Country).S03E02', 'KaijuFlow.Ward.E02.1080p'):
            with self.subTest(name=name):
                self.assertEqual(self.answers(name), ("can't tell",) * 3)

    def test_an_air_date_one_day_off_or_day_first_cannot_tell(self):
        for tail in ('2024.03.15', '14.03.2024'):
            with self.subTest(date=tail):
                self.assertEqual(self.answers(f'KaijuFlow.Ward.{tail}.720p-GRP', aired='2024-03-14'), ("can't tell",) * 3)

    def test_what_is_surely_another_is_still_a_no(self):
        for name in ('KaijuFlow.Ward.S03E03.1080p', 'KaijuFlow.Ward.S02.1080p', 'KaijuFlow.Ward.S04-06.1080p', 'KaijuFlow.Ward.S03E04-08',
                     'KaijuFlow.Ward.S0303.1080p', 'KaijuFlow.Ward.S02D01.COMPLETE.BLURAY', 'KaijuFlow.Ward.S03E03.5.1.DDP', 'KaijuFlow.Ward.S01.x264',
                     'KaijuFlow.Ward.1900s.S03E02', 'KaijuFlow.Ward.24.7.S03E02', 'KaijuFlow.Ward.and.Sisters.S03E02',
                     'V.for.Valor.S03E02.The.KaijuFlow.Ward.1080p-FLUX', 'The.Goode.Family.S03E02.1080p.WEB.h264-KaijuFlow.Ward',
                     'Blood.KaijuFlow.Ward.S03.1080p', 'KaijuFlow.Ward.2009.1080p.BluRay', 'KaijuFlow.Ward.2024.05.20.720p'):
            with self.subTest(name=name):
                self.assertEqual(self.answers(name, aired='2024-03-14'), ('no',) * 3)


class SeasonPackOnRealAnswersTest(unittest.TestCase):
    """season-pack-search's two captures (fixtures/2026-12-10-season-pages/README.md): an indexer's real second page,
    kept by a play, given as the page asked live."""

    def test_dragon_ball_supers_second_page_holds_a_pack_of_its_seasons(self):
        pages = [captured(os.path.join(SEASON_PAGES, 'dragon-ball-super-s01-pages', f'ninjacentral-Dragon_Ball_Super_S01-offset-{n}.xml'))
                 for n in (0, 100)]
        q, number_q = [f'cat=5000&extended=1&q=Dragon Ball Super {x}&t=search' for x in ('S01', '86')]
        ev, f = made_episode_play(self, 'Dragon Ball Super S05E10', 'tt4644488', [], [record('ninjacentral', x) for x in (q, number_q)],
                                  [('ninjacentral', 'api ' + q, pages[0]), ('ninjacentral', 'api ' + number_q, rss())], '2017-04-16')
        seen = []
        got = asked_season(ev, f, {100: pages[1]}, seen=seen)
        self.assertEqual((got['answer'], len(seen)), ('yes', 1), got['facts'])
        self.assertIn('Dragon.Ball.Super.S01-S05.BDRip.x264-HiTSQUAD', ' '.join(got['facts']))

    def test_casualtys_second_page_holds_none(self):
        folder = os.path.join(tempdir(self), 'casualty')
        shutil.copytree(CASUALTY_PAGES, folder)
        log = os.path.join(folder, 'logs', 'standin.log')
        with open(log) as fh:
            lines = [line for line in fh if ' drunkenslug ' in line and 'offset=100' not in line]
        with open(log, 'w') as fh:
            fh.writelines(lines)
        params = {'cat': '5000', 'extended': '1', 'offset': '100', 'q': 'Casualty S01', 't': 'search'}
        ev, seen = evidence.read(folder), []
        got = asked_season(ev, diagnosis.failures(ev)[0], {100: clues.kept_answer(ev, 'drunkenslug', params)}, seen=seen)
        self.assertEqual((got['answer'], len(seen)), ('no', 1), got['facts'])
        self.assertEqual(got['read'], [{'indexer': 'drunkenslug', 'search': 'cat=5000&q=Casualty S01&t=search', 'hits': 153}])


class PagedIndexers(http.server.BaseHTTPRequestHandler):
    """Both indexers on loopback, told apart by their key: `totals` {(key, q): hits} of other shows' episodes (made here),
    given 100 a page from the offset on; every other search finds nothing."""
    asked, totals = [], {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        type(self).asked.append((q['apikey'], q['q'], int(q.get('offset') or 0)))
        total, offset = self.totals.get((q['apikey'], q['q']), 0), int(q.get('offset') or 0)
        body = rss(*others(offset + 1, min(total, offset + 100)), total=total)
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class SeasonPackSearchAfterACheckTest(unittest.TestCase):
    """#868, through the code a check runs (diagnosis.after_check): Casualty S01E02's unread pages asked live through the
    real stand-in, within what the allowance leaves, its answer in live.json before the recipes run. The answers are
    made: what NinjaCentral's 347 unread hits are is not known (the fixture's README)."""
    ENTRY = 'episode-not-on-indexers-namesake-packs'

    def setUp(self):
        PagedIndexers.asked, PagedIndexers.totals = [], {('nc-key', 'Casualty S01'): 547}
        real = http.server.ThreadingHTTPServer(('127.0.0.1', 0), PagedIndexers)
        threading.Thread(target=real.serve_forever, daemon=True).start()
        self.addCleanup(real.server_close)
        self.addCleanup(real.shutdown)
        self.root = tempdir(self)
        self.key_file, self.runs_root = os.path.join(self.root, 'indexers.json'), os.path.join(self.root, 'runs')
        url = 'http://127.0.0.1:%d' % real.server_port
        with open(self.key_file, 'w') as f:
            json.dump({'indexers': {'ninjacentral': {'url': url, 'apikey': 'nc-key'},
                                    'drunkenslug': {'url': url, 'apikey': 'ds-key'}}}, f)

    def check(self, searches_a_day, plays=1):
        """Runs Diagnosis on a check of `plays` Casualty plays; NinjaCentral allows `searches_a_day`. [(a play's live
        answer of season-pack-search, its evidence)]."""
        put_limits(self.key_file, {'ninjacentral': (searches_a_day, 450), 'drunkenslug': (1000, 100)})
        run_dir = os.path.join(self.runs_root, '2026-12-11T004045Z-quick-check')
        folders = [os.path.join(run_dir, evidence.DIR, f'{n:02d}-casualty') for n in range(1, plays + 1)]
        for folder in folders:
            shutil.copytree(CASUALTY_PAGES, folder, ignore=shutil.ignore_patterns(evidence.LIVE))
        entries = [dict(e, match=[{'sign': 'nothing to play | * | *', 'rules': 3}]) for e in diagnosis.load_index()
                   if e['id'] == self.ENTRY]  # its own sign is another wording's; here it is the recipe that is tried
        diagnosis.after_check(run_dir, self.runs_root, entries=entries, book=casebook_copy(self),
                              search=lambda: brainrun.StandinSearch(self.key_file, free_port(), self.runs_root))
        return [(json.loads(read(f, evidence.LIVE))['play']['clues']['season-pack-search'], evidence.read(f)) for f in folders]

    def test_the_unread_pages_are_read_live_and_settle_that_no_indexer_holds_it(self):
        [(kept, ev)] = self.check(2000)
        self.assertEqual(kept['answer'], 'no', kept['facts'])
        self.assertEqual(PagedIndexers.asked, [('nc-key', 'Casualty S01', n) for n in (200, 300, 400, 500)])
        self.assertEqual(kept['read'], [{'indexer': 'ninjacentral', 'search': 'cat=5000&q=Casualty S01&t=search', 'hits': 547}])
        got = clues.run('indexer-answer-names-episode', ev, diagnosis.failures(ev)[0])
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('season-pack-search read the rest of ninjacentral, cat=5000&q=Casualty S01&t=search live', got['facts'])
        [f] = json.loads(read(ev.folder, diagnosis.STORED))['failures']  # the recipes ran after it, on its answer
        self.assertEqual((f['verdict'], f['cause']), ('found', self.ENTRY), f['leads'])

    def test_the_pages_are_asked_after_every_other_search_of_every_play(self):
        # so what it leaves of the allowance for a Drill-down is not asked away after it
        run_dir, seen = os.path.join(self.runs_root, '2026-12-11T004045Z-quick-check'), []
        for n in (1, 2):
            ev, _ = made_episode_play(self, SHOW, 'tt0412002', SHORT, [record('nc', SEASON_Q)],
                                      [('nc', 'api ' + SEASON_Q, rss(*others(1, 100), total=150))])
            shutil.copytree(ev.folder, os.path.join(run_dir, evidence.DIR, f'{n:02d}-ward'))

        class Search:
            def get(self, slug, params):
                seen.append('page' if 'offset' in params else params['q'])
                return 200, rss(*others(101, 150), total=150) if 'offset' in params else rss()

            def spare(self, slug):
                return 1000, ''

            def close(self):
                pass
        diagnosis.live_searches(run_dir, Search)
        self.assertEqual(seen, ['Ward S01E02', 'Ward S01'] * 2 + ['page'] * 2)

    def test_the_pages_are_counted_by_the_allowance(self):
        self.check(2000)
        left, _ = allowance.left({'key_file': self.key_file, 'runs_root': self.runs_root})
        self.assertEqual((left['ninjacentral']['search'], left['drunkenslug']['search']), (1996, 1000))

    def test_a_drill_downs_searches_are_kept_back(self):
        want = brainrun.check_need({'check_titles': 1})[0]['search']
        [(kept, _)] = self.check(want + 3)
        self.assertEqual((kept['answer'], PagedIndexers.asked), ("can't tell", []))
        self.assertIn('ninjacentral needs 4 more pages, and 3 can be asked today (a Drill-down kept back)', kept['facts'])

    def test_the_pages_of_the_play_before_it_are_counted_though_not_yet_logged(self):
        want = brainrun.check_need({'check_titles': 1})[0]['search']
        (first, _), (second, _) = self.check(want + 5, plays=2)
        self.assertEqual((first['answer'], second['answer'], len(PagedIndexers.asked)), ('no', "can't tell", 4))
        self.assertIn('ninjacentral needs 4 more pages, and 1 can be asked today (a Drill-down kept back)', second['facts'])

    def test_an_indexer_with_no_limits_in_the_key_file_is_asked_nothing(self):
        put = put_limits
        with mock.patch(f'{__name__}.put_limits', lambda path, entries: put(path, {'drunkenslug': (1000, 100)})):
            [(kept, _)] = self.check(2000)
        self.assertEqual((kept['answer'], PagedIndexers.asked), ("can't tell", []))
        self.assertIn('The key file has no daily limits for ninjacentral', ' '.join(kept['facts']))


class PlaySearchesTest(unittest.TestCase):
    def test_a_search_met_by_a_limit_or_refused_is_one_with_no_answer(self):
        lines = [f'LIMIT_REACHED indexer=nc at=2026-12-10T01:00:00Z status=429 api {SHOW_Q} from=172.18.0.3 t=1',
                 f'REFUSED ds api {SHOW_ID_Q} (token leads to another host) from=172.18.0.3 t=1']
        ev, _ = ward_play(self, {}, lines=lines)
        self.assertEqual([(slug, p.get('q') or p.get('imdbid'), status) for slug, p, status in clues.play_searches(ev)],
                         [('nc', 'KaijuFlow Ward S01E02', None), ('ds', '0412002', None)])

    def test_a_replayed_answers_wait_is_not_read_as_part_of_its_request(self):
        ev, _ = ward_play(self, {}, lines=[f'HIT nc api {SHOW_Q} wait_ms=0 from=172.18.0.3 t=1'])
        self.assertEqual(clues.play_searches(ev), [('nc', {'cat': '5000', 'extended': '1', 'q': 'KaijuFlow Ward S01E02',
                                                          't': 'search'}, 200)])


def asked_short(ev, failure, answers, seen=None):
    """The Clue short-name-episode-search on a made play, each indexer answering {query: body} from `answers` {slug: ...}."""
    def search(slug, params):
        if seen is not None:
            seen.append((slug, params))
        return (200, answers[slug].get(params['q'], rss())) if slug in answers else None
    return clues.run_live_search('short-name-episode-search', ev, failure, search)


class ShortNameEpisodeSearchTest(unittest.TestCase):
    """#829: TVDB's short name is asked by Search Flow only with the air date; this asks it live with the episode's
    marker and with its season, on the indexers the play asked: yes when that finds the episode the play's own answers
    did not hold."""
    RIGHT = 'Ward.S01E02.720p.HDTV.x264-GRP'

    def test_the_episode_under_the_short_name_is_yes(self):
        ev, f = ward_play(self, {SHOW_Q: rss()}, other_names=SHORT)
        seen = []
        got = asked_short(ev, f, {'nc': {'Ward S01E02': rss(self.RIGHT)}}, seen)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertEqual(seen, [('nc', {'t': 'search', 'q': q, 'extended': '1', 'limit': '100'})
                                for q in ('Ward S01E02', 'Ward S01')])
        self.assertIn(f'nc: {self.RIGHT} (category Movies, 5040; 1.0 GB)', [x.replace('2000', '5040') for x in got['facts']])

    def test_only_other_shows_and_episodes_is_no(self):
        ev, f = ward_play(self, {SHOW_Q: rss()}, other_names=SHORT)
        got = asked_short(ev, f, {'nc': {'Ward S01': rss('Ward.S01E03.720p-GRP', 'Dead.End.S01E06.Wait.Time.Ward-X')}})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_title_with_no_short_name_is_not_searched(self):
        ev, f = ward_play(self, {SHOW_Q: rss()}, other_names=[{'name': 'Ward Again', 'from': 'tmdb', 'ask': 'asked'}])
        seen = []
        got = asked_short(ev, f, {'nc': {}}, seen)
        self.assertEqual((got['answer'], seen), ('no', []), got['facts'])

    def test_a_release_the_plays_own_answers_held_is_not_counted(self):
        ev, f = ward_play(self, {SHOW_Q: rss(self.RIGHT)}, other_names=SHORT)
        got = asked_short(ev, f, {'nc': {'Ward S01E02': rss(self.RIGHT)}})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_an_indexer_that_does_not_answer_cannot_tell(self):
        ev, f = ward_play(self, {SHOW_Q: rss()}, other_names=SHORT)
        got = asked_short(ev, f, {})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_an_answer_read_only_in_part_cannot_tell(self):
        ev, f = ward_play(self, {SHOW_Q: rss()}, other_names=SHORT)
        got = asked_short(ev, f, {'nc': {'Ward S01': rss('Other.S01E01-X', total=300)}})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_film_is_not_asked_about(self):
        q = 'cat=2000&extended=1&q=Film Name 2023&t=search'
        ev, f = made_play(self, 'Film Name', [record('nc', q)], [('nc', 'api ' + q, rss())])
        seen = []
        got = asked_short(ev, f, {'nc': {}}, seen)
        self.assertEqual((got['answer'], seen), ("can't tell", []), got['facts'])


TWENTY_TWO = os.path.join(HERE, 'fixtures', '2026-12-10-quick-check-case', '05-this-hour-has-22-minutes-s01e04')
SHORT_ANSWERS = os.path.join(HERE, 'fixtures', '2026-12-10-quick-check-case', 'short-name-answers')


class ShortNameOnRealAnswersTest(unittest.TestCase):
    """short-name-episode-search's cause-absent capture (#843): the 22 Minutes play, its live searches answered by the
    indexers' real answers to the same queries, asked by hand on 2026-12-10 (with cat=5000: see the fixture's README)."""

    def test_the_real_answers_hold_no_22_minutes_episode(self):
        ev = evidence.read(TWENTY_TWO)
        seen = []

        def search(slug, params):
            seen.append((slug, params['q']))
            with open(os.path.join(SHORT_ANSWERS, f"{slug}-{params['q'].replace(' ', '_')}.xml"), 'rb') as f:
                return 200, f.read()
        got = clues.run_live_search('short-name-episode-search', ev, diagnosis.failures(ev)[0], search)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(sorted(seen), sorted((s, q) for s in ('drunkenslug', 'ninjacentral')
                                              for q in ('22 Minutes S01E04', '22 Minutes S01')))

class LiveSearchAfterACheckTest(unittest.TestCase):
    def test_a_check_stopped_by_an_indexers_limit_sends_no_live_search(self):
        class World(CheckWorld):
            opened = []

            def indexer_search(self):
                self.opened.append(1)
                raise OSError('no indexer in this world')
        cfg = check_cfg(self)
        world = World(plays={DRAWN[0][1]: 'indexer down'})
        world.marker_on_stop = {'indexer': 'ninjacentral', 'time': '2026-11-25T10:05:00Z'}
        run_check(cfg, world)
        self.assertEqual(world.opened, [])

    def test_the_live_search_stand_in_takes_a_free_port_of_its_own(self):
        cfg = dict(check_cfg(self), standin_port=1340)
        search = brainrun.RealIO(cfg).indexer_search()
        try:
            self.assertNotEqual(search.srv.server_address[1], 1340)
        finally:
            search.close()

    def test_a_check_with_nothing_to_play_opens_the_stand_in_for_the_live_searches_once(self):
        class Search:
            def __init__(self):
                self.closed, self.asked = False, []

            def get(self, slug, params):
                self.asked.append((slug, params))
                return None

            def spare(self, slug):
                return 1000, ''

            def close(self):
                self.closed = True

        class World(CheckWorld):
            opened = []

            def indexer_search(self):
                s = Search()
                self.opened.append(s)
                return s
        cfg = check_cfg(self)
        world = World(plays={DRAWN[0][1]: 'indexer down', DRAWN[1][1]: 'indexer down'})
        run_check(cfg, world)
        [search] = world.opened  # one stand-in for the whole check, closed at its end
        self.assertTrue(search.closed)
        folders = sorted(os.listdir(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', evidence.DIR)))
        self.assertEqual(len(folders), 2)
        for name in folders:
            live = json.loads(read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', evidence.DIR, name, evidence.LIVE))
            self.assertEqual(sorted(live['play']['clues']), sorted(clues.LIVE_SEARCH))


class GrabPastStandinTest(unittest.TestCase):
    """grab-past-standin reads only this play's grab lines (#533): on a full check's I Play Rocky its "no" quoted Moana
    2's grab line, browsed just before. Girlfriends' capture (fixtures/287-girlfriends-log-cut, every grab to the
    stand-in) with its grab lines given to another play key."""
    MOANA = 'movie:tt13622970::'

    def test_another_titles_grab_line_and_none_of_this_plays_cannot_tell(self):
        ev = evidence.read(LOG_CUT)
        ev.kf_lines = [line.replace('series:tt0247102:4:4]', self.MOANA + ']') if 'Downloading NZB from indexer' in line
                       else line for line in ev.kf_lines]
        got = clues.run('grab-past-standin', ev, {'release': None})
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertFalse([f for f in got['facts'] if 'tt13622970' in f], got['facts'])

    def test_a_refusal_of_another_titles_grab_is_not_this_plays(self):
        """Battle Through the Heavens' capture (its grabs went past the stand-in and were refused), its refusals given to
        another play key."""
        ev = evidence.read(GRAB_PAST)
        ev.kf_lines = [line.replace('movie:tt51165610::]', self.MOANA + ']') if clues.BAD_KEY in line else line
                       for line in ev.kf_lines]
        got = clues.run('grab-past-standin', ev, {'release': None})
        self.assertEqual(got['answer'], "can't tell", got['facts'])
        self.assertFalse([f for f in got['facts'] if 'tt13622970' in f], got['facts'])

    def test_a_grab_line_with_no_session_key_is_the_play_of_the_user_pick_line_before_it(self):
        """The Twilight Zone S02E06's capture: its only grab, from the user-pick path, carries no session key; the
        `🎯 User-pick attempt: … sk=…:series:tt0052520:2:6` line before it names the play. It went to the stand-in."""
        got = clues.run('grab-past-standin', evidence.read(DEAD_PACK), {'release': None})
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('Downloading NZB from indexer', got['facts'][0])

    def test_a_grab_line_with_no_session_key_after_another_titles_user_pick_line_is_not_this_plays(self):
        """The same capture with its user-pick line naming another title (Moana 2)."""
        ev = evidence.read(DEAD_PACK)
        ev.kf_lines = [line.replace(':series:tt0052520:2:6', ':' + self.MOANA) if 'User-pick attempt' in line else line
                       for line in ev.kf_lines]
        got = clues.run('grab-past-standin', ev, {'release': None})
        self.assertEqual(got['answer'], "can't tell", got['facts'])


class MixedScriptSeasonsLeftTest(unittest.TestCase):
    """_seasons_left (#1212): a concurrent play's season search matching only a mixed-script leftover in drawn.known
    is not attributed to this play, while a full mixed-script query still is."""

    def test_seasons_left_ignores_leftover_only_query_and_keeps_verbatim_mixed_script_query(self):
        import episode_item
        drawn = episode_item.Drawn(['series', 'tt1:1:1', 'Some Show S01E01', 'popular-episode', None],
                                   'Some Show', [], ['카3: 새로운 도전'], 1, 1, set())
        page = {'params': {'q': '3 S01'}, 'total': 500, 'by_offset': {0: [object()] * 100}}
        full_page = {'params': {'q': '카3 새로운 도전 S01'}, 'total': 500, 'by_offset': {0: [object()] * 100}}
        parts, need, _, _ = clues._seasons_left(drawn, {('idx', 'q=3 S01'): page})
        self.assertEqual((parts, dict(need)), ({}, {}))
        parts_full, need_full, _, _ = clues._seasons_left(drawn, {('idx', 'q=카3 새로운 도전 S01'): full_page})
        self.assertIn(('idx', 'q=카3 새로운 도전 S01'), parts_full)
        self.assertEqual(need_full['idx'], 4)


if __name__ == '__main__':
    unittest.main()

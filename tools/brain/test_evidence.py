"""Tests for the evidence folder (#280, spec #279): a check's collection run (brainrun.quick_check_all, the fake world of
test_quickcheck) saves one evidence folder per failed or fallen-back play, from what KaijuFlow, AltMount and the stand-in
really wrote in one failed play (fixtures/2026-11-23-failed-play/), and nothing more for a play that went fine.
    python3 -I -m unittest discover -s tools/brain -p 'test_evidence.py'
"""
import base64
import datetime
import json
import os
import re
import shutil
import threading
import unittest
import urllib.request

import brainrun
import brainreport as br
import evidence
import indexer_standin
from test_quickcheck import ALTMOUNT, DRAWN, CheckWorld, check_cfg, read, run_check
from test_settings import SECRET, make_copies, tempdir

HERE = os.path.dirname(os.path.abspath(__file__))
CAPTURE = os.path.join(HERE, 'fixtures', '2026-11-23-failed-play')
UTC = datetime.timezone.utc
WITCHER = ['series', 'tt5180504:1:1', 'The Witcher S01E01', 'popular-episode', '2019-12-20']
HHWEB = 'The.Witcher.S01E01.The.Ends.Beginning.2160p.NF.WEB-DL.DDP5.1.Atmos.DV.HEVC-HHWEB'
PLAYWEB = 'The Witcher S01E01 The Ends Beginning 2160p NF WEB-DL DD 5 1 Atmos DoVi HDR H 265-playWEB'
CRYBABIES = 'The.Witcher.S01E01.The.Ends.Beginning.2160p.NF.WEB-DL.DDP5.1.Atmos.DV.H.265-CRYBABIES'
SONARR = "The Witcher - S01E01 - The End's Beginning WEBDL-2160p"
SEARCH = 'api cat=5000&extended=1&q=The Witcher S01E01&t=search'
PLANTED = 'PLANTED-SECRET-9f3'  # a key file's value, planted in both logs, bare and as a query parameter
CHECK = '2026-11-23T191000Z-quick-check'


def captured(name):
    return read(CAPTURE, name)


class FailedPlayWorld(CheckWorld):
    """A check whose first title is the captured failed play (the Witcher, chain A): its list, its press, both containers'
    logs and the stand-in's lines are the captured ones, and the check's store holds the captured search answer and an
    NZB at each stored key its links give. The other four titles play as CheckWorld plays them. AltMount's test copy holds
    its copy of the failed import at the path its log names; a key file holds PLANTED."""

    def __init__(self, settings=None, **kw):
        super().__init__(drawn=[WITCHER] + DRAWN[:4], **kw)
        self.clock = datetime.datetime(2026, 11, 23, 19, 10, 0, tzinfo=UTC)
        self.settings = settings or {'kaijuflow': {'play.whenToResolve': 'on-results', 'altmountApiKey': '***'}}
        self.root = None
        kf = captured('kaijuflow-test.log').splitlines()
        kf.insert(5, f'2026-11-23T19:12:12.700000000Z 🔍 Searching NinjaCentral: http://host.docker.internal:1340/ninjacentral/api?t=tvsearch&apikey={PLANTED}')
        am = captured('altmount-kf-test.log').splitlines()
        am.insert(3, f'2026-11-23T19:12:26.300000000Z time=x level=WARN msg="provider login" component=nntp user=kf pass {PLANTED}')
        self.captured = {brainrun.KF_CONTAINER: kf, brainrun.ALTMOUNT_CONTAINER: am}
        self.nzbs, self.altmount_nzb = {}, b'<nzb>AltMount copy of ' + HHWEB.encode() + b'</nzb>\n'

    def snapshot(self):
        return self.settings

    def open_check_store(self, run_dir):
        super().open_check_store(run_dir)
        self.root = tempdir(self.case)
        d = os.path.join(self.root, 'store', 'check', 'ninjacentral')
        os.makedirs(d)
        items = [tuple(kv.split('=', 1)) for kv in SEARCH[len('api '):].split('&')]
        key = indexer_standin.cache_key('api', items)
        with open(os.path.join(d, key + '.body'), 'wb') as f:
            f.write(captured('search-answer.xml').encode())
        with open(os.path.join(d, key + '.meta.json'), 'w') as f:
            json.dump({'status': 200, 'content_type': 'application/rss+xml', 'request': SEARCH, 'ms': 512}, f)
        for token, title in indexer_standin.nzb_titles(d).items():  # the NZB each stored link gives, as a check stores it
            nzb = indexer_standin.cache_key('nzb', [('token', token)])
            body = f'<nzb>{title}</nzb>\n'.encode()
            self.nzbs[title] = body
            with open(os.path.join(d, nzb + '.body'), 'wb') as f:
                f.write(body)
            with open(os.path.join(d, nzb + '.meta.json'), 'w') as f:
                json.dump({'status': 200, 'content_type': 'application/x-nzb', 'request': 'nzb ' + nzb[:12], 'ms': 871}, f)

    def close_check_store(self):  # as RealIO's: the check's answers are deleted with its store
        super().close_check_store()
        shutil.rmtree(os.path.join(self.root, 'store'))

    def check_answers(self):
        return os.path.join(self.root, 'store', 'check')

    def standin_lines(self):
        return captured('standin.log').splitlines()

    def altmount_file(self, path):
        if path == f'/config/.nzbs/failed/kaijuflow/{HHWEB}.nzb':
            return self.altmount_nzb
        return None

    def secret_values(self):
        return [PLANTED]

    def check_visit(self, kind, vid, pause_s, step=None):
        if vid != WITCHER[1]:
            return super().check_visit(kind, vid, pause_s, step)
        self.calls.append(('visit', vid))
        self.clock = datetime.datetime(2026, 11, 23, 19, 12, 12, 663000, tzinfo=UTC)
        body = json.dumps({'streams': [{'name': 'KaijuFlow', 'title': 'KaijuFlow ▶ Play', 'url': 'http://x/play/stream/play-entry'},
                                       *({'name': 'KaijuFlow', 'title': t} for t in (HHWEB, PLAYWEB, CRYBABIES, SONARR))]}).encode()

        def press(stream):
            # the press ends after the stand-in's last line of the play (19:12:31.993): with no pause after a title
            # (spec #298's review, P6), a line after the press's end falls in the next title's window
            self.clock = datetime.datetime(2026, 11, 23, 19, 12, 32, 0, tzinfo=UTC)
            return {'plays': True, 'first_byte_s': 14.0, 'note': None}
        self.takes(1.0)
        return brainrun.check_visit_answer((200, {}, body, {'ready': 1.0, 'total': 1.0}), press, pause_s, self.sleep, step)

    def logs(self, container, since):
        lines = [line for line in self.captured.get(container, []) if line[:24] >= since[:24]]
        return '\n'.join(lines + [super().logs(container, since)])


def run_failed_check(case, cfg=None, **kw):
    cfg, world = dict(check_cfg(case), **(cfg or {})), FailedPlayWorld(**kw)
    world.case, world.cases = case, cfg['cases']
    code, out = run_check(cfg, world)
    folder = os.path.join(cfg['runs_root'], CHECK)
    return code, out, folder, world


def files_under(root):
    return sorted(os.path.relpath(os.path.join(d, n), root) for d, _, names in os.walk(root) for n in names)


class FailedPlayEvidenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.case = cls('test_the_failed_play_gets_one_folder_and_the_played_titles_none')
        cls.case.setUp()
        cls.code, cls.out, cls.folder, cls.world = run_failed_check(cls.case)
        cls.ev = os.path.join(cls.folder, 'evidence', '01-the-witcher-s01e01')

    @classmethod
    def tearDownClass(cls):
        cls.case.doCleanups()

    def meta(self):
        return json.loads(read(self.ev, 'evidence.json'))

    def test_the_failed_play_gets_one_folder_and_the_played_titles_none(self):
        self.assertEqual(self.code, brainrun.EXIT_FAILS, self.out)
        self.assertEqual(os.listdir(os.path.join(self.folder, 'evidence')), ['01-the-witcher-s01e01'])
        raw = json.loads(read(self.folder, 'raw.json'))
        self.assertEqual([o.get('evidence') for o in raw['outcomes']], ['evidence/01-the-witcher-s01e01', None, None, None, None])
        self.assertNotIn('evidence', raw['visits'][1])  # a play that went fine keeps only what a check keeps today
        self.assertEqual(sorted(os.listdir(self.folder)), ['answers', 'connections.json', 'diagnosis.json', 'evidence', 'live.jsonl', 'logs', 'meta.json', 'peaks.json', 'progress.log', 'raw.json', 'report.md',
                                                           'search-record.json', 'settings.json',
                                                           'titles.json'])

    def test_it_keeps_the_altmount_version_the_play_ran_on_as_the_check_does(self):
        self.assertEqual(self.meta()['altmount'], ALTMOUNT)  # what changed since the last good check (#287)
        self.assertEqual(json.loads(read(self.folder, 'meta.json'))['altmount'], ALTMOUNT)

    def test_it_says_what_it_is_for_whom_and_why_it_was_kept(self):
        m = self.meta()
        self.assertEqual((m['format'], m['check'], m['kind'], m['title'], m['kept_because']),
                         (1, CHECK, 'quick check', WITCHER, 'fail'))
        self.assertEqual(m['outcome']['outcome'], 'fail')
        self.assertEqual((m['commit'], m['head'], m['dirty']), ('img1', 'head1', False))
        self.assertEqual(json.loads(read(self.ev, 'settings.json')), self.world.settings)

    def test_every_step_line_of_the_play_is_kept_in_order(self):
        want = [s for s in br.parse_step_lines(captured('kaijuflow-test.log'))]
        got = [json.loads(line) for line in read(self.ev, 'steps.jsonl').splitlines()]
        self.assertEqual(got, want)
        self.assertEqual([s['step'] for s in got].count('unscramble'), 2)  # steps a check's raw.json does not keep

    def test_both_logs_and_the_stand_ins_lines_are_kept_scrubbed_with_no_secret(self):
        kf, am = read(self.ev, 'logs', 'kaijuflow-test.log'), read(self.ev, 'logs', 'altmount-kf-test.log')
        self.assertIn('Archive inspection failed (Newshosting): Article not found: 430 No Such Article', kf)
        self.assertIn('msg="Skipping RAR archive group with missing volume(s)" first_file=7a870da9cbcc480a075cde6a2bd4dbd5.10 parts=74', am)
        self.assertIn('apikey=***', kf)
        self.assertEqual(read(self.ev, 'logs', 'standin.log').splitlines(), captured('standin.log').splitlines())
        for name in files_under(self.folder):  # nowhere in the evidence, nor in the check's own logs
            with open(os.path.join(self.folder, name), 'rb') as f:
                self.assertNotIn(PLANTED.encode(), f.read(), name)

    def test_the_nzb_of_every_failed_source_and_altmounts_copy_are_kept(self):
        m = self.meta()
        self.assertEqual(m['failed_sources'], [
            {'release': CRYBABIES, 'failed': 'check', 'status': 'blocked', 'nzb': None},  # in no answer the visit kept
            {'release': SONARR, 'failed': 'check', 'status': 'blocked', 'nzb': None},
            {'release': HHWEB, 'failed': 'import', 'status': None, 'nzb': f'nzbs/{HHWEB}.nzb'}])
        with open(os.path.join(self.ev, 'nzbs', HHWEB + '.nzb'), 'rb') as f:
            self.assertEqual(f.read(), self.world.nzbs[HHWEB])
        self.assertEqual(m['altmount_nzbs'], [{'from': f'/config/.nzbs/failed/kaijuflow/{HHWEB}.nzb',
                                               'nzb': f'nzbs/altmount/{HHWEB}.nzb'}])
        with open(os.path.join(self.ev, 'nzbs', 'altmount', HHWEB + '.nzb'), 'rb') as f:
            self.assertEqual(f.read(), self.world.altmount_nzb)

    def test_the_indexer_answers_are_kept_and_the_stand_in_replays_them(self):
        m = self.meta()
        self.assertEqual(m['answers']['list'], 'answers')
        self.assertEqual(m['answers']['kept'], 3)  # the stored search answer and the two NZBs the visit asked for
        self.assertIn('MISS ninjacentral nzb 49dfcbc6a806 The.Witcher.2019.S01E01.2160p.NF.WEB-DL.H265.SDR.DDP.Atmos.5.1.English-HONE',
                      m['answers']['not_stored'][-1])
        server = indexer_standin.make_server({'indexers': {}}, self.ev, 'replay', 'answers', port=0, bind='127.0.0.1', wait=False)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        q = SEARCH[len('api '):].replace(' ', '%20')
        with urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/ninjacentral/api?{q}&apikey=x', timeout=5) as r:
            body = r.read()
        self.assertIn(HHWEB.encode(), body)

    def test_the_dev_switchs_state_is_recorded(self):
        self.assertEqual(self.meta()['dev_switch'], {'setting': False, 'step_lines': 0, 'of': 17})


class WhichPlaysTest(unittest.TestCase):
    def test_a_regeneration_or_a_slow_play_gets_a_folder_and_a_clean_play_none(self):
        clean = {'outcome': 'played', 'regenerations': 0, 'slow': False}
        self.assertIsNone(evidence.kept_because(clean))
        self.assertEqual(evidence.kept_because({**clean, 'regenerations': 1}), 'regeneration')
        self.assertEqual(evidence.kept_because({**clean, 'slow': True}), 'slow play')
        self.assertEqual(evidence.kept_because({'outcome': 'fail', 'regenerations': 0}), 'fail')
        self.assertEqual(evidence.kept_because({'outcome': 'nothing to play', 'regenerations': 0}), 'nothing to play')

    def test_an_outcome_judged_before_443_counts_its_fallbacks_as_regenerations(self):
        self.assertEqual(evidence.kept_because({'outcome': 'played', 'fallbacks': 1, 'slow': False}), 'regeneration')

    def test_with_the_dev_switch_on_its_state_and_marked_lines_are_recorded(self):
        settings = {'kaijuflow': {'devDiagnostics': True}}
        code, out, folder, world = run_failed_check(self, settings=settings)
        m = json.loads(read(folder, 'evidence', '01-the-witcher-s01e01', 'evidence.json'))
        self.assertEqual(m['dev_switch'], {'setting': True, 'step_lines': 0, 'of': 17})


class SearchLinesTest(unittest.TestCase):
    """Kaiju Search's dev lines (#285): with the dev switch on, KaijuFlow's `search` lines of a failed play are in its
    evidence folder. The lines are KaijuFlow's own (fixtures/2026-11-24-search-lines/), put at the failed play's time."""

    def test_with_the_dev_switch_on_the_search_lines_are_in_the_evidence(self):
        lines = read(HERE, 'fixtures', '2026-11-24-search-lines', 'kaijuflow-search.log').splitlines()
        world = FailedPlayWorld(settings={'kaijuflow': {'devDiagnostics': True}})
        kf = world.captured[brainrun.KF_CONTAINER]
        at = next(i for i, line in enumerate(kf) if '"step":"indexer_page"' in line) + 3  # after the search's pages
        kf[at:at] = [f'2026-11-23T19:12:14.2{n}0000000Z {line}' for n, line in enumerate(lines)]
        cfg = check_cfg(self)
        world.case = self
        run_check(cfg, world)
        ev = os.path.join(cfg['runs_root'], CHECK, 'evidence', '01-the-witcher-s01e01')
        steps = [json.loads(line) for line in read(ev, 'steps.jsonl').splitlines()]
        search = [s for s in steps if s['step'] == 'search']
        self.assertEqual([(s['source'], s['way'], s['asked'], s['count'], s['kept']) for s in search],
                         [('NinjaCentral', 'id', ['imdb'], 2, 2), ('NinjaCentral', 'name', ['name'], 2, 2)])
        self.assertEqual({(r['release'], r['flow']) for s in search for r in s['results']}, {(PLAYWEB, 'sure'), (HHWEB, 'sure')})
        self.assertEqual(json.loads(read(ev, 'evidence.json'))['dev_switch'], {'setting': True, 'step_lines': 2, 'of': 19})


class RealPartsTest(unittest.TestCase):
    """The parts of RealIO the evidence step reads with, on fixture test copies."""

    def test_the_test_copies_secret_values_are_found_for_scrubbing(self):
        td = make_copies(self)
        values = brainrun.RealIO({'test_dir': td}).secret_values()
        self.assertIn(SECRET, values)
        self.assertTrue(all(len(v) >= 6 for v in values))
        self.assertEqual(evidence.scrub(f'login {SECRET} and apikey=abc123', values), 'login *** and apikey=***')

    def test_the_key_files_limits_and_settings_are_not_secrets(self):
        # #302: the limits live in the key file's entries; "rolling-24h" or a time zone scrubbed out of the kept logs would
        # be noise, and backup.sh would refuse every backup that names them
        td = make_copies(self)
        path = os.path.join(td, 'indexers.json')
        with open(path) as f:
            data = json.load(f)
        data['indexers']['ninjacentral'].update(search_per_day=2000, download_per_day=450, reset='rolling-24h',
                                                timezone='Europe/Amsterdam', drop_params=['format-xyz'], enabled=True)
        with open(path, 'w') as f:
            json.dump(data, f)
        values = brainrun.RealIO({'test_dir': td}).secret_values()
        self.assertIn(SECRET, values)
        for plain in ('rolling-24h', 'Europe/Amsterdam', 'format-xyz'):
            self.assertNotIn(plain, values)
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'backup.sh')) as f:
            self.assertIn('"reset", "timezone", "drop_params"', f.read())

    def test_only_altmounts_failed_nzbs_are_read_from_its_test_copy(self):
        td = make_copies(self)
        failed = os.path.join(td, 'altmount-kf', 'config', '.nzbs', 'failed', 'kaijuflow')
        os.makedirs(failed)
        with open(os.path.join(failed, 'Rel.nzb'), 'wb') as f:
            f.write(b'<nzb/>')
        real = brainrun.RealIO({'test_dir': td})
        self.assertEqual(real.altmount_file('/config/.nzbs/failed/kaijuflow/Rel.nzb'), b'<nzb/>')
        self.assertIsNone(real.altmount_file('/config/.nzbs/failed/kaijuflow/Gone.nzb'))
        for path in ('/config/config.yaml', '/config/.nzbs/failed/../../config.yaml', '/config/.nzbs/failed/kaijuflow/x.txt'):
            self.assertIsNone(real.altmount_file(path), path)

    def test_the_check_answers_are_the_check_stores_list(self):
        cfg = {'test_dir': tempdir(self)}
        real = brainrun.RealIO(cfg)
        real.open_check_store('/runs/2026-11-25T100000Z-quick-check')
        self.assertEqual(real.check_answers(), os.path.join(cfg['store'], 'check'))
        real.close_check_store()


class FailedSourcesOfOneNameTest(unittest.TestCase):
    """Several Sources share a release name: one blocked by its Health check, then another of the name refused by
    AltMount, is a Source that failed after its check (Case log check-miss-import-wait-ba6c483f)."""
    NAME = 'Pans.Labyrinth.2006.UHD.BluRay.2160p.DTS-HD.MA.7.1.DV.HEVC.HYBRID.REMUX-FraMeSToR'

    def test_a_later_refusal_of_the_name_wins_over_a_blocked_check(self):
        steps = [{'step': 'play_check', 'ok': False, 'title': self.NAME, 'status': 'blocked'},
                 {'step': 'play_check', 'ok': True, 'title': self.NAME, 'status': 'verified'},
                 {'step': 'import_wait', 'ok': False, 'title': self.NAME},
                 {'step': 'play_failed', 'ok': False, 'title': self.NAME}]
        self.assertEqual(evidence.failed_sources(steps), [{'release': self.NAME, 'failed': 'import', 'status': None}])

    def test_a_blocked_check_after_a_refusal_changes_nothing(self):
        steps = [{'step': 'import_wait', 'ok': False, 'title': self.NAME},
                 {'step': 'play_check', 'ok': False, 'title': self.NAME, 'status': 'blocked'}]
        self.assertEqual(evidence.failed_sources(steps), [{'release': self.NAME, 'failed': 'import', 'status': None}])


SAME_NAME = os.path.join(HERE, 'fixtures', '2026-12-03-same-name-nzbs')
ROCCAT = 'An.Officer.and.a.Spy.2019.2160p.WEB-DL.x265-ROCCaT'
BLURANIUM = 'An.Officer.And.A.Spy.AKA.Jaccuse.2019.1080p.BluRay.REMUX.AVC.DTS-HD.MA.5.1-BLURANiUM'
NTB = 'The.Closer.S04E04.Live.Wire.1080p.AMZN.WEB-DL.DDP2.0.x264-NTb'
SCRAMBLED, PLAYED = b'46aed1c5829a3f4d26a5886f87cfe193', b'66a8ac9a93d97f399813e0ce2b8ec22d'  # ROCCaT's two Sources
STALLED, BLOCKED = b'7f1833fb4616e9f767272896e71b4277', b'X6Je8uRhcmGPatsLEItye7ma'  # NTb's two Sources
SCRAMBLED_KEY = '8c309b5d01b514b270d44039c4c60b4e69c26b035f31b6c385b0e06187086238'  # the stored answer of 46aed1c5…'s NZB


class SavedFolderIO:
    """The io `evidence.save` reads, over a captured evidence folder: its kept answers stand for the check's store, and
    its stand-in log for the stand-in's lines."""

    def __init__(self, folder):
        self.folder = folder

    def check_answers(self):
        return os.path.join(self.folder, evidence.ANSWERS)

    def standin_lines(self):
        return captured_lines(self.folder, 'standin.log')

    def altmount_file(self, path):
        return None

    def secret_values(self):
        return []


def captured_lines(folder, name):
    with open(os.path.join(folder, 'logs', name)) as f:
        return f.read().splitlines()


def save_again(case, name, src=None):
    """The captured folder `name` (or the folder `src` made from it) saved again by today's evidence.save, from what it
    kept (its step lines as KaijuFlow's log writes them, AltMount's log, the stand-in's lines and kept answers): the new
    folder's path."""
    src = src or os.path.join(SAME_NAME, name)
    with open(os.path.join(src, 'evidence.json')) as f:
        meta = json.load(f)
    with open(os.path.join(src, 'steps.jsonl')) as f:
        kf_text = ''.join(f"{json.loads(line)['t']} [KF-STEP] {line.strip()}\n" for line in f if line.strip())
    play = {'check': meta['check'], 'kind': meta['kind'], 'outcome': meta['outcome'], 'kf_text': kf_text,
            'be_text': '\n'.join(captured_lines(src, 'altmount-kf-test.log')), 'settings': {}, 'commit': meta['commit'],
            'head': meta['head'], 'dirty': meta['dirty'], 'altmount': meta.get('altmount'),
            'visit': {k: meta[k] for k in ('label', 'id', 'title', 't_start', 't_end')},
            'until': br.iso(br.parse_ts(meta['t_end']) + datetime.timedelta(seconds=30))}
    run_dir = tempdir(case)
    return os.path.join(run_dir, evidence.save(run_dir, int(name[:2]), play, SavedFolderIO(src)))


def folder_without_why(case):
    """A copy of 07 whose step lines lose Unscramble's `why`: nothing in them names a file of either ROCCaT NZB, and
    AltMount's log names none (its import of the name went fine)."""
    folder = os.path.join(tempdir(case), '07')
    shutil.copytree(os.path.join(SAME_NAME, '07-an-officer-and-a-spy'), folder)
    with open(os.path.join(folder, 'steps.jsonl')) as f:
        steps = [json.loads(line) for line in f if line.strip()]
    with open(os.path.join(folder, 'steps.jsonl'), 'w') as f:
        f.writelines(json.dumps({k: v for k, v in s.items() if k != 'why'}) + '\n' for s in steps)
    return folder


TWICE = os.path.join(HERE, 'fixtures', '2026-12-20-segments-listed-twice', '01-x-men-days-of-future-past')
FRAMESTOR = 'X-Men.Days.of.Future.Past.2014.UHD.BluRay.2160p.DTS-HD.MA.7.1.HEVC.REMUX-FraMeSToR'
ALTHUB_KEY = 'a0aed7f61acd8e0f4dc06f2835c132a2cf72ada06af6bd431ef3a1e49bf610ec'  # altHUB's stored NZB of FRAMESTOR
NINJACENTRAL_KEY = '24f7258d15131b0c36604f802c3dd9def9a661579311365ea19f8a81f7b29507'  # NinjaCentral's, each number once


class SameFilesOnTwoIndexersTest(unittest.TestCase):
    """Two indexers carry one posting of a release (#1216): X-Men's FraMeSToR on altHUB and on NinjaCentral, whose NZBs
    name the same files, so AltMount's log names a file of both. The failed one is the NZB kept under the indexer the
    name's failed step line names (`"source": "altHUB"` on its import_wait), not none."""

    def althub_nzb(self):
        with open(os.path.join(TWICE, evidence.ANSWERS, 'althub', ALTHUB_KEY + '.body'), 'rb') as f:
            return f.read()

    def test_the_links_the_fixture_keeps_carry_a_stand_in_account(self):
        """An indexer's download link names the account (`&i=<user id>`): the fixture, public, keeps `i=0` in its place
        (its README's script rewrites each link and renames the NZB it gives)."""
        accounts = []
        for root, _, names in os.walk(TWICE):
            for name in names:
                with open(os.path.join(root, name), errors='replace') as f:
                    for token in re.findall(r'/nzb/([A-Za-z0-9_-]{20,})', f.read()):
                        url = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4)).decode('utf-8', 'replace')
                        accounts += re.findall(r'[?&]i=([^&]*)', url)
        self.assertTrue(accounts)
        self.assertEqual(set(accounts), {'0'})

    def test_the_reader_gives_the_nzb_of_the_indexer_the_failed_step_line_names(self):
        self.assertEqual(evidence.read(TWICE).nzb(FRAMESTOR), self.althub_nzb())

    def test_the_saver_keeps_the_nzb_of_the_indexer_the_failed_step_line_names(self):
        out = save_again(self, '01-x-men-days-of-future-past', TWICE)
        with open(os.path.join(out, 'nzbs', FRAMESTOR + '.nzb'), 'rb') as f:
            self.assertEqual(f.read(), self.althub_nzb())

    def with_steps(self, steps_of_name):
        """A copy of the X-Men folder whose FraMeSToR step lines are `steps_of_name` (each given the name)."""
        folder = os.path.join(tempdir(self), '01')
        shutil.copytree(TWICE, folder)
        with open(os.path.join(folder, 'steps.jsonl')) as f:
            steps = [json.loads(line) for line in f if line.strip()]
        kept = [s for s in steps if s.get('title') != FRAMESTOR] + [dict(s, title=FRAMESTOR) for s in steps_of_name]
        with open(os.path.join(folder, 'steps.jsonl'), 'w') as f:
            f.writelines(json.dumps(s) + '\n' for s in kept)
        return folder

    def kept_nzb(self, slug):
        return dict(evidence._nzbs_of(TWICE, FRAMESTOR))[slug]

    def test_a_step_line_naming_a_file_of_both_gives_the_nzb_of_its_failed_indexer(self):
        """Rule 1 the same way: Unscramble's `why` (its line says ok) names a part both NZBs hold, and that indexer's
        Source then failed (play_failed); the one kept under it is the failed one."""
        folder = self.with_steps([
            {'step': 'unscramble', 'ok': True, 'source': 'NinjaCentral', 'result': 'read-error',
             'why': f'{FRAMESTOR}.part002.rar: Newshosting: 430 No Such Article'},
            {'step': 'play_failed', 'ok': False, 'source': 'NinjaCentral', 'reason': 'AltMount returned no ready file'}])
        self.assertEqual(evidence.read(folder).nzb(FRAMESTOR), self.kept_nzb('ninjacentral'))

    def test_a_step_line_naming_a_file_of_the_source_that_played_does_not_pick_it(self):
        """altHUB's copy had an Unscramble read-error naming part002.rar, was retried and played; NinjaCentral's copy
        failed its import. Rule 1 must not take the one that played: it gives none, and rule 2 (AltMount's log names
        part001.rar, the failed import_wait is NinjaCentral's) gives NinjaCentral's."""
        folder = self.with_steps([
            {'step': 'import_wait', 'ok': False, 'source': 'NinjaCentral'},
            {'step': 'play_failed', 'ok': False, 'source': 'NinjaCentral', 'reason': 'AltMount returned no ready file'},
            {'step': 'unscramble', 'ok': True, 'source': 'altHUB', 'result': 'read-error',
             'why': f'{FRAMESTOR}.part002.rar: Newshosting: getaddrinfo EAI_AGAIN host'},
            {'step': 'unscramble', 'ok': True, 'source': 'altHUB', 'result': 'unscrambled'},
            {'step': 'import_wait', 'ok': True, 'source': 'altHUB'},
            {'step': 'played', 'ok': True, 'source': 'altHUB'}])
        self.assertEqual(evidence.read(folder).nzb(FRAMESTOR), self.kept_nzb('ninjacentral'))

    def test_a_failed_step_line_naming_another_indexer_gives_no_nzb(self):
        """Had the import failed on an indexer that kept no NZB of the name, neither kept NZB is the failed one."""
        folder = os.path.join(tempdir(self), '01')
        shutil.copytree(TWICE, folder)
        with open(os.path.join(folder, 'steps.jsonl')) as f:
            steps = [json.loads(line) for line in f if line.strip()]
        with open(os.path.join(folder, 'steps.jsonl'), 'w') as f:
            f.writelines(json.dumps(dict(s, source='NZBGeek') if s.get('title') == FRAMESTOR else s) + '\n' for s in steps)
        self.assertTrue(evidence.read(folder).nzb(FRAMESTOR) is None)


class SameNameNzbsTest(unittest.TestCase):
    """Two Sources of one play share a release name (#467): a Clue reads the failed one's NZB, never the other's. Captures
    from the full check 2026-12-02T135955Z (fixtures/2026-12-03-same-name-nzbs/): An Officer and a Spy's ROCCaT, a
    Scrambled set Unscramble gave up on (46aed1c5…) and an unscrambled Source that played (66a8ac9a…); The Closer S04E04's
    NTb, a Source blocked by its check (X6Je8u…) and one whose import stalled (7f1833fb…)."""

    def sources(self, body):
        """Which of the four Sources an NZB's bytes are, by the obfuscated name of their files."""
        return {mark.decode() for mark in (SCRAMBLED, PLAYED, STALLED, BLOCKED) if mark in (body or b'')}

    def nzb(self, folder, release):
        return self.sources(evidence.read(folder).nzb(release))

    def test_a_folder_saved_before_467_gives_the_scrambled_set_unscramble_gave_up_on(self):
        self.assertEqual(self.nzb(os.path.join(SAME_NAME, '07-an-officer-and-a-spy'), ROCCAT), {SCRAMBLED.decode()})

    def test_a_folder_saved_before_467_gives_the_source_whose_import_stalled(self):
        self.assertEqual(self.nzb(os.path.join(SAME_NAME, '06-the-closer-s04e04'), NTB), {STALLED.decode()})

    def test_a_name_only_one_source_has_gives_its_kept_nzb_as_before(self):
        folder = os.path.join(SAME_NAME, '07-an-officer-and-a-spy')
        with open(os.path.join(folder, 'nzbs', BLURANIUM + '.nzb'), 'rb') as f:
            self.assertEqual(evidence.read(folder).nzb(BLURANIUM), f.read())

    def test_the_saver_keeps_the_scrambled_set_unscramble_gave_up_on(self):
        out = save_again(self, '07-an-officer-and-a-spy')
        with open(os.path.join(out, 'nzbs', ROCCAT + '.nzb'), 'rb') as f:
            self.assertEqual(self.sources(f.read()), {SCRAMBLED.decode()})
        self.assertEqual(self.nzb(out, ROCCAT), {SCRAMBLED.decode()})

    def test_the_saver_keeps_the_source_whose_import_stalled(self):
        out = save_again(self, '06-the-closer-s04e04')
        with open(os.path.join(out, 'nzbs', NTB + '.nzb'), 'rb') as f:
            self.assertEqual(self.sources(f.read()), {STALLED.decode()})
        self.assertEqual(self.nzb(out, NTB), {STALLED.decode()})

    def test_a_shared_name_whose_failed_source_nothing_names_gives_no_nzb(self):
        """Nothing in the step lines or AltMount's log tells which Source of the name failed: a Clue gets no NZB (it says
        it can't tell) rather than maybe the one that played."""
        folder = folder_without_why(self)
        self.assertTrue(evidence.read(folder).nzb(ROCCAT) is None)

    def test_a_shared_name_nothing_tells_apart_gives_altmounts_copy_of_its_failed_import(self):
        """AltMount's copy of a failed import named after the release is the Source that failed, when the step lines and
        AltMount's log tell none of the name's NZBs apart."""
        folder = folder_without_why(self)
        with open(os.path.join(folder, 'evidence.json')) as f:
            meta = json.load(f)
        meta['altmount_nzbs'] = [{'from': f'/config/.nzbs/failed/kaijuflow/{ROCCAT}.nzb', 'nzb': f'nzbs/altmount/{ROCCAT}.nzb'}]
        with open(os.path.join(folder, 'evidence.json'), 'w') as f:
            json.dump(meta, f)
        os.makedirs(os.path.join(folder, 'nzbs', 'altmount'))
        with open(os.path.join(folder, 'nzbs', 'altmount', ROCCAT + '.nzb'), 'wb') as f:
            f.write(b'<nzb>AltMount copy of ' + SCRAMBLED + b'</nzb>')
        self.assertEqual(self.nzb(folder, ROCCAT), {SCRAMBLED.decode()})


    def test_the_saver_keeps_no_nzb_of_a_shared_name_nothing_tells_apart(self):
        """When nothing tells which NZB of a shared name failed, the saved folder's nzbs/ holds none of the name (and
        its failed_sources entry says so), so nzbs/ and what a Clue reads agree."""
        out = save_again(self, '07-an-officer-and-a-spy', folder_without_why(self))
        self.assertFalse(os.path.exists(os.path.join(out, 'nzbs', ROCCAT + '.nzb')))
        saved = evidence.read(out)
        self.assertEqual([f['nzb'] for f in saved.meta['failed_sources'] if f['release'] == ROCCAT], [None])
        self.assertTrue(saved.nzb(ROCCAT) is None)

    def test_one_kept_nzb_of_a_name_checked_twice_is_not_taken_for_the_failed_one(self):
        """The play checked two Sources of ROCCaT but the folder kept one NZB of it (the played one's), and nothing
        names a file: that NZB may be the Source that played, so a Clue gets none (rule: the name's only NZB counts only
        when the play checked one Source of the name)."""
        folder = folder_without_why(self)
        os.remove(os.path.join(folder, evidence.ANSWERS, 'ninjacentral', SCRAMBLED_KEY + '.body'))
        self.assertTrue(evidence.read(folder).nzb(ROCCAT) is None)

    def test_one_kept_nzb_of_a_name_every_check_blocked_is_the_failed_one(self):
        """Every check of the name blocked its Source: whichever NZB was kept is one that failed (the rule's second
        case), even with two checks."""
        folder = folder_without_why(self)
        os.remove(os.path.join(folder, evidence.ANSWERS, 'ninjacentral', SCRAMBLED_KEY + '.body'))
        with open(os.path.join(folder, 'steps.jsonl')) as f:
            steps = [json.loads(line) for line in f if line.strip()]
        blocked = [dict(s, ok=False, status='blocked') if s.get('step') == 'play_check' and s.get('title') == ROCCAT
                   else s for s in steps if not (s.get('title') == ROCCAT and s.get('step') != 'play_check')]
        with open(os.path.join(folder, 'steps.jsonl'), 'w') as f:
            f.writelines(json.dumps(s) + '\n' for s in blocked)
        self.assertEqual(self.nzb(folder, ROCCAT), {PLAYED.decode()})

if __name__ == '__main__':
    unittest.main()

"""Tests for Diagnosis (#283, spec #279), through its one call: an evidence folder in, for each failure of the play one
answer: found (a cause, proved by its Clues), suspected (a look-alike with no confirming test) or new (unmatched).
The evidence folders are real plays cut from run folders (fixtures/2026-11-24-diagnosis/README.md).
    python3 -I -m unittest discover -s tools/brain -p 'test_diagnosis.py'
"""
import contextlib
import gc
import io
import json
import os
import re
import shutil
import types
import unittest
import warnings
from unittest import mock

import casebook
import clues
import namefold
import diagnosis
import quickcheck as qc
import evidence
from test_evidence import run_failed_check
from test_quickcheck import CheckWorld, check_cfg, read, run_check, visit
from test_settings import tempdir

HERE = os.path.dirname(os.path.abspath(__file__))
CAPTURES = os.path.join(HERE, 'fixtures', '2026-11-24-diagnosis')
READ_ERROR = os.path.join(CAPTURES, '219-witcher-read-error')  # HHWEB: read-error, original uploaded, volumes missing
TWO_REFUSALS = os.path.join(CAPTURES, '218-witcher-two-refusals')  # HHWEB read-error, then SiC refused for its extension
DEAD_PACK = os.path.join(CAPTURES, '189-twilight-dead-pack')  # an unchecked season pack, AltMount's fast-fail refused it
INDEXER_DOWN = os.path.join(CAPTURES, '265-inception-indexer-down')  # the search had no answer: an empty list
LOG_CUT = os.path.join(CAPTURES, '287-girlfriends-log-cut')  # video came, the log copied before its played line (#287)
HHWEB = 'The.Witcher.S01E01.The.Ends.Beginning.2160p.NF.WEB-DL.DDP5.1.Atmos.DV.HEVC-HHWEB'
SIC = 'The.Witcher.S01E01.2160p.NF.WEB-DL.DDPA5.1.HDR.DV.HEVC-SiC-AsRequested'
TWILIGHT = 'The.Twilight.Zone.(1959).S02.(1080p.BDRip.x265.10bit.FLAC.2.0.-.Frys).[TAoE]'
FIX_EPISODES = os.path.join(HERE, 'fixtures', '2026-12-01-episode-match')
WIRE_S0407 = os.path.join(FIX_EPISODES, '04-the-wire-s04e07')  # files named S0407: AltMount found no S4E7 (#287)
SOUL_MATE = os.path.join(FIX_EPISODES, '05-soul-mate-s01e71')  # another show's 8-episode pack: no episode 71 (#287)
CTRLHD = 'The.Wire.S04.1080p.BluRay.DD5.1.x264-CtrlHD'
BLOOM = 'Soul.Mate.S01.720p.NF.WEB-DL.DDP5.1.H.264-BLOOM'
FIX_ESCAPES = os.path.join(HERE, 'fixtures', '2026-12-02-pass-rule-escapes')
FIX_PACKS = os.path.join(HERE, 'fixtures', '2026-12-17-packs-without-the-episode')
INUYASHA = os.path.join(FIX_PACKS, '05-inuyasha-s01e73')  # videos numbered 001 to 027, no marker: no episode 73 (#287)
ERAI = 'InuYasha.S01.1080p.NF.WEB-DL.AAC2.0.x264-Erai-raws'
SLAM_DUNK = os.path.join(FIX_PACKS, '11-slam-dunk-s01e43')  # a RAR pack of S01E01 to E26, read in part: no E43 (#287)
SLAM_IVY = 'Slam.Dunk.S01.Bluray.EAC3.2.0.1080p.x265-iVy'
STAR_WARS_ONE_FILE = os.path.join(FIX_ESCAPES, '04-star-wars-clone-wars-s01e04')  # one S01E01-E10 file, no E04 (#287)
RENT_EXTRAS = os.path.join(FIX_ESCAPES, '08-rent-a-girlfriend-s01e41')  # an 'S01' 7z of the NCOP and NCED only (#287)
IVY = 'Star Wars Clone Wars (2003) S01 1080p WEBRip 10bit EAC3 2 0 x265-iVy'
TRASH = '[TrashEnthusiast] Rent-a-Girlfriend S01 (BD 1080p HEVC Opus) [Dual-Audio]'
YEARLESS = os.path.join(HERE, 'fixtures', '2026-12-01-yearless')
HEAVENS = os.path.join(YEARLESS, '02-battle-through-the-heavens')  # nothing to play; a yearless search found the film (#287)
GHOST = os.path.join(YEARLESS, '265-ghost-in-the-shell')  # nothing to play; a yearless search found no yearless release
BY_NAME = os.path.join(HERE, 'fixtures', '2026-12-01-sources-by-name', '01-soul-mate-s01e71')  # 2 of 1 name, counted 1 (#287)
GRAB_PAST = os.path.join(HERE, 'fixtures', '2026-12-01-grab-past-standin', '01-battle-through-the-heavens')  # NZBs fetched past the stand-in
WEEKLY_IDOL = os.path.join(HERE, 'fixtures', '2026-12-01-native-name', '04-weekly-idol-s01e118')  # a Hangul name kept a bare E118
SAME_NAME = os.path.join(HERE, 'fixtures', '2026-12-01-same-name-refusal')
PANS_DRILL = os.path.join(SAME_NAME, '01-pan-s-labyrinth-drill')  # a blocked post hid a same-named post AltMount refused
PANS_CHECK = os.path.join(SAME_NAME, '01-pan-s-labyrinth-check')  # the same 7z post refused at AltMount's fast-fail check
FRAMESTOR_7Z = 'Pans.Labyrinth.2006.UHD.BluRay.2160p.DTS-HD.MA.7.1.DV.HEVC.HYBRID.REMUX-FraMeSToR'
IMPORT_STALL = os.path.join(HERE, 'fixtures', '2026-12-02-import-stall', '06-the-closer-s04e04')  # AltMount's STATs stalled past 15 s (#287)
CLOSER_NTB = 'The.Closer.S04E04.Live.Wire.1080p.AMZN.WEB-DL.DDP2.0.x264-NTb'  # one NTb post blocked, a same-named one stalled
IRON_GIANT = os.path.join(HERE, 'fixtures', '2026-12-03-rar-part-names', '07-the-iron-giant')  # 4 parts misnamed: bad volume number
POF = 'The.Iron.Giant.1999.2160p.BluRay.Upscale.REMUX.DTS.5.1.x264-PoF'
WALKING_DEAD = os.path.join(HERE, 'fixtures', '2026-12-10-volume-start', '01-the-walking-dead-s05e13')  # NZB lists part24 from article 2
NOGRP = 'The.Walking.Dead.S05E13.Forget.1080p.BluRay.REMUX.AVC.TrueHD.7.1-NOGRP'
CAT_IN_HAT = os.path.join(HERE, 'fixtures', '2026-12-18-missing-volumes', '02-the-cat-in-the-hat')  # NZB lacks 12 RAR volumes
DDL_IL = 'The.Cat.in.The.Hat.DVDRiP.HeB.DubbeD-DDL-IL.ReUp'
CAT_DRILL = os.path.join(HERE, 'fixtures', '2026-12-18-missing-volumes', '01-the-cat-in-the-hat')  # the same Source, blocked
ROCKY = os.path.join(HERE, 'fixtures', '2026-12-03-nothing-to-play-causes', '03-i-play-rocky')  # blocked as RAR4: a whole set
DEC03 = os.path.join(HERE, 'fixtures', '2026-12-03-full-check-cases')  # the Case logs of 2026-12-03T184203Z-full-check
DOCTORS = os.path.join(DEC03, '01-doctors-s01e35')  # nothing to play: only a 2024 namesake's 10-episode packs (#287)
LION_KING = os.path.join(DEC03, '02-the-lion-king')  # a RAR set excluded whole at AltMount's early fast-fail check
LION_4K4U = 'The.Lion.King.2019.2160p.UHD.BluRay.Remux.HEVC.HDR.TrueHD.Atmos7.1-4K4U'
FALLON = os.path.join(DEC03, '21-the-tonight-show-s03e41')  # the right episode, named by TVDB's short name 'Jimmy Fallon'
MONTY = os.path.join(DEC03, '24-monty-python-and-the-holy-grail')  # a split 7z opened without a part whose last article is gone
MONTY_7Z = 'Monty.Python.and.the.Holy.Grail.1975.UHD.BluRay.2160p.TrueHD.Atmos.7.1.DV.HEVC.REMUX-FraMeSToR'
BATTLE_DRILL = os.path.join(DEC03, '01-battle-through-the-heavens-drill')  # the right film, a yearless maybe (before #359)
CASUALTY = os.path.join(HERE, 'fixtures', '2026-12-08-full-check-case', '15-casualty-s01e02')  # another show, filed under the drawn one's IDs
KURULUS = os.path.join(HERE, 'fixtures', '2026-12-09-full-check-case', '01-kurulu-osman-s06e30')  # the right episode, its ş mis-encoded
CRAYON = os.path.join(HERE, 'fixtures', '2026-12-18-proof-name', '03-crayon-shinchan-the-movie')  # the right film, by a proof-only name
SECOND_FILM = os.path.join(HERE, 'fixtures', '2026-12-19-second-film', '18-tenet')  # the right film; the long film's played line judged
TOM_JERRY = os.path.join(HERE, 'fixtures', '2026-12-18-multi-episode-files', '05-tom-jerry-kids-show-s04e29')  # the episode only in 3-episode files, cut
TWENTY_TWO = os.path.join(HERE, 'fixtures', '2026-12-10-quick-check-case', '05-this-hour-has-22-minutes-s01e04')  # no indexer holds it (#829)
CLOSER_SAME = os.path.join(HERE, 'fixtures', '2026-12-03-same-name-nzbs', '06-the-closer-s04e04')  # its own episode search found it
LATE_LATE = os.path.join(HERE, 'fixtures', '2026-12-18-quick-check-case', '04-the-late-late-show-with-craig-ferguson-s10e01')  # #287
CRAIG = 'Craig.Ferguson.2013.09.04.Elijah.Wood.720p.HDTV.x264-2HD'  # AltMount's queue moved its upload first; another night's show
ANGRY_BEAVERS = os.path.join(HERE, 'fixtures', '2026-12-18-quick-check-case', '05-the-angry-beavers-s03e09')  # #287
MUSCULAR = 'The.Angry.Beavers.S03E09.Muscular.Beaver.4.Act.Your.Age.480i.DVDRip.DD5.1.MPEG-AndreMor'  # its queue's move lost
X_MEN = os.path.join(HERE, 'fixtures', '2026-12-20-segments-listed-twice', '01-x-men-days-of-future-past')  # #1216: two postings under one file
X_MEN_FRAMESTOR = 'X-Men.Days.of.Future.Past.2014.UHD.BluRay.2160p.DTS-HD.MA.7.1.HEVC.REMUX-FraMeSToR'


def answers(folder):
    return diagnosis.diagnose(folder)['failures']


class FoundTest(unittest.TestCase):
    def test_a_failure_with_a_proved_cause_says_found_and_names_its_clues(self):
        [f] = answers(READ_ERROR)
        self.assertEqual(f['release'], HHWEB)
        self.assertEqual(f['verdict'], 'found')
        self.assertEqual(f['cause'], 'unscramble-read-error')
        self.assertEqual(f['proved_by'], ['unscramble-read-error', 'original-uploaded-after-unscramble', 'altmount-missing-volumes'])
        self.assertEqual(f['says'], 'found: unscramble-read-error, proved by Clues unscramble-read-error, '
                                    'original-uploaded-after-unscramble, altmount-missing-volumes')

    def test_a_look_alike_whose_lead_is_ruled_out_is_found_by_the_lead_that_proves(self):
        [f] = answers(DEAD_PACK)
        self.assertEqual((f['release'], f['kind'], f['verdict']), (TWILIGHT, 'fail', 'found'))
        self.assertEqual(f['says'], 'found: unchecked-dead-season-pack, proved by Clues played-source-unchecked, '
                                    'altmount-fast-fail-refused, articles-missing')
        ruled = {t['id']: t for t in f['leads'] if t['result'] == 'ruled out'}
        self.assertEqual(set(ruled), {'unscramble-read-error'})  # it matched (all files failed validation), its recipe said no
        said = {c['clue']: c['answer'] for c in ruled['unscramble-read-error']['clues']}
        self.assertEqual(said['unscramble-read-error'], 'no')


class LibraryTest(unittest.TestCase):
    def test_a_lead_is_proved_by_the_clues_of_the_library_diagnosis_is_given(self):
        [f] = answers(INDEXER_DOWN)
        entry = {'id': 'indexer-down', 'match': [{'rules': 1, 'sign': f['fingerprint']}], 'occurrences': 0,
                 'status': 'open', 'whose': 'indexer', 'confirm': [{'clue': 'only-here', 'answer': 'yes'}]}
        library = dict(clues.CLUES, **{'only-here': clues.Clue('only-here', 'Only in this library?',
                                                                lambda ev, failure: (clues.YES, ['it is here']))})
        [f] = diagnosis.diagnose(INDEXER_DOWN, entries=[entry], library=library)['failures']
        self.assertEqual((f['verdict'], f['cause'], f['proved_by']), ('found', 'indexer-down', ['only-here']))


class FingerprintTest(unittest.TestCase):
    def test_one_cause_seen_in_two_runs_has_one_fingerprint_and_its_details_are_masked(self):
        [in_219], [in_218, sic] = answers(READ_ERROR), answers(TWO_REFUSALS)
        self.assertEqual(in_219['fingerprint'], in_218['fingerprint'])
        self.assertEqual(in_219['fingerprint'], 'check miss | import_wait not ok | AltMount could not process the Source: '
                         '{"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"no files were successfully processed '
                         '(all files failed validation)"},"success":false}')
        self.assertTrue(sic['fingerprint'].startswith('check miss | import_wait not ok | AltMount could not process the '
                                                      'Source: {"error":{"code":"INTERNAL_SERVER_ERROR","details":"","message":"'
                                                      "file '<release>' does not match allowed extensions (allowed: [.mkv .mp4 "),
                        sic['fingerprint'])
        self.assertNotIn(SIC, sic['fingerprint'])


def variant(case, folder, outcome, keep=None, failed_sources=False):
    """A copy of a captured play told as another outcome: evidence.json's `outcome` updated, no failed Source (unless
    `failed_sources`: its own kept), and only the step lines up to and with the first `keep` names (all when None)."""
    copy = os.path.join(tempdir(case), os.path.basename(folder))
    shutil.copytree(folder, copy)
    with open(os.path.join(copy, 'evidence.json')) as f:
        meta = json.load(f)
    meta['outcome'] = dict(meta['outcome'], **outcome)
    meta['kept_because'] = evidence.kept_because(meta['outcome'])
    if not failed_sources:
        meta['failed_sources'] = []
    with open(os.path.join(copy, 'evidence.json'), 'w') as f:
        json.dump(meta, f)
    if keep is not None:
        with open(os.path.join(copy, 'steps.jsonl')) as f:
            lines = f.readlines()
        at = next(i for i, line in enumerate(lines) if json.loads(line)['step'] == keep)
        with open(os.path.join(copy, 'steps.jsonl'), 'w') as f:
            f.writelines(lines[:at + 1])
    return copy


def signs_of(kind):
    return {e['id'] for e in diagnosis.load_index() for m in e['match'] if m['sign'].startswith(kind + ' | ')}


class EverySignCanMatchTest(unittest.TestCase):
    def test_a_slow_play_is_where_its_played_source_ended_and_where_its_time_went(self):
        # #218's Witcher told as a slow play: the Walk goes on after the played Source (playWEB) sent its first byte
        folder = variant(self, TWO_REFUSALS, {'outcome': 'played', 'why': '', 'slow': True, 'start_s': 75.0})
        [f] = diagnosis.diagnose(folder)['failures']
        self.assertEqual((f['kind'], f['where'], f['reason']), ('slow play', 'first_byte ok', 'most time in play_check'))
        self.assertEqual({t['id'] for t in f['leads']},
                         {'busy-machine', 'first-title-after-reset-swings', 'health-check-before-list', 'laptop-on-battery',
                          'warm-lists-slow-2026-11-13', 'head-start-ran-on', 'eeaao-slow-start'})

    def test_every_slow_play_sign_can_be_given(self):
        steps = ('nzb_fetch', 'unscramble', 'upload', 'import_wait', 'first_byte', 'play_check')
        reachable = {f'slow play | first_byte ok | most time in {s}' for s in steps}
        for e in diagnosis.load_index():
            for m in e['match']:
                if m['sign'].startswith('slow play | '):
                    with self.subTest(entry=e['id']):
                        self.assertTrue(any(diagnosis.sign_fits(m['sign'], fp) for fp in reachable), m['sign'])

    def test_nothing_to_play_with_the_dev_switch_on_is_where_the_search_failed(self):
        why = "the list held no Source: KaijuFlow's search kept 0 Sources and its filters kept none"  # as #287's check wrote it
        folder = variant(self, LOG_CUT, {'outcome': 'nothing to play', 'why': why, 'sources': 0}, keep='list')
        [f] = diagnosis.diagnose(folder)['failures']
        self.assertEqual((f['kind'], f['where']), ('nothing to play', 'indexer_page ok'))  # the search lines come after
        # all but those whose sign names another reason: every Source <app> looked at failed its check
        self.assertEqual({t['id'] for t in f['leads']}, signs_of('nothing to play') - {
            'episode-not-on-indexers-namesake-packs', 'only-source-nzb-lacks-volumes'})


class SupersededTest(unittest.TestCase):
    """#1314: from 0.9.0 the Yamata Reactor plays, and an entry whose cause went with AltMount is no lead for its plays.
    The same capture with AltMount's log as a check of 0.9.0 has it (none, or a copy that ran idle beside the play)."""
    IDLE = 'time=2026-12-23T10:00:00.000Z level=INFO msg="Starting AltMount server"\n'

    def without_altmount(self, folder, log):
        copy = os.path.join(tempdir(self), os.path.basename(folder))
        shutil.copytree(folder, copy)
        with open(os.path.join(copy, 'logs', 'altmount-kf-test.log'), 'w') as f:
            f.write(log)
        return copy

    def superseded(self):
        return {e['id'] for e in diagnosis.load_index() if e.get('superseded')}

    def test_a_play_altmount_did_not_make_is_never_put_down_to_a_cause_that_went_with_it(self):
        self.assertIn('altmount-ssee-episode-names', self.superseded())
        for folder in (WIRE_S0407, READ_ERROR, DEAD_PACK, IRON_GIANT):
            for log in ('', self.IDLE):
                with self.subTest(capture=os.path.basename(folder), log=log):
                    for f in diagnosis.diagnose(self.without_altmount(folder, log))['failures']:
                        self.assertEqual({t['id'] for t in f['leads']} & self.superseded(), set())
                        self.assertNotIn(f['cause'], self.superseded())

    def test_a_slow_start_of_the_reactors_is_not_suspected_to_be_altmounts_import(self):
        def slow_import(steps):
            for s in steps:
                if s['step'] == 'import_wait':
                    s['ms'] = 60000
        slow = variant(self, edited_copy(self, TWO_REFUSALS, steps=slow_import),
                       {'outcome': 'played', 'why': '', 'slow': True, 'start_s': 75.0})
        [with_it] = diagnosis.diagnose(slow)['failures']
        [without] = diagnosis.diagnose(self.without_altmount(slow, self.IDLE))['failures']
        self.assertEqual((with_it['reason'], without['reason']), ('most time in import_wait',) * 2)
        self.assertIn('large-release-slow-import', {t['id'] for t in with_it['leads']})
        self.assertNotIn('large-release-slow-import', {t['id'] for t in without['leads']})
        self.assertIn('several-sources-prepared', {t['id'] for t in without['leads']})  # ours: it can still happen

    def test_a_play_altmount_made_is_still_put_down_to_it(self):
        self.assertIn('altmount-ssee-episode-names', {f['cause'] for f in diagnosis.diagnose(WIRE_S0407)['failures']})


class RegenerationTest(unittest.TestCase):
    def test_a_regenerated_play_is_a_regeneration_and_so_is_one_kept_as_a_fallback_before_443(self):
        # #219's Witcher told as a play that regenerated with no Source of its own failing, as a folder holds it now and as
        # one from before #443 does (evidence.json's kept_because `fallback`)
        for kept in ('regeneration', 'fallback'):
            folder = variant(self, READ_ERROR, {'outcome': 'played', 'why': '', 'regenerations': 1})
            with open(os.path.join(folder, 'evidence.json')) as f:
                meta = json.load(f)
            with open(os.path.join(folder, 'evidence.json'), 'w') as f:
                json.dump(dict(meta, kept_because=kept), f)
            with self.subTest(kept_because=kept):
                [f] = diagnosis.diagnose(folder)['failures']
                self.assertEqual(f['kind'], 'regeneration')
                self.assertTrue(f['fingerprint'].startswith('regeneration | '), f['fingerprint'])


class TooShortTest(unittest.TestCase):
    def test_a_video_too_short_to_be_the_title_is_a_failure_of_its_own_beside_its_refused_sources(self):
        def fingerprints(why):
            folder = variant(self, TWO_REFUSALS, {'outcome': 'fail', 'why': 'too short for the title: the video played ' + why},
                             failed_sources=True)
            return [(f['release'], f['kind'], f['fingerprint']) for f in diagnosis.diagnose(folder)['failures']]
        fs = fingerprints('runs 3.2 min, the title 109 min (A)')  # #611
        self.assertEqual([f[:2] for f in fs], [(HHWEB, 'check miss'), (SIC, 'check miss'), (None, 'fail')])
        for why in ('runs 0.5 min, the title 45 min (B)',  # one cause, one fingerprint: whatever the lengths, judged by size too
                    "is 0.32 GB of its Source's 25.66 GB, about 1.2 min of the title's 101 min (C)"):
            self.assertEqual(fs[-1], fingerprints(why)[-1])


class WrongTitleTest(unittest.TestCase):
    def test_a_wrong_title_play_with_refused_sources_is_a_failure_of_its_own_beside_theirs(self):
        why = 'the wrong title played: The Witcher S01E02 instead of S01E01'
        folder = variant(self, TWO_REFUSALS, {'outcome': 'fail', 'why': why}, failed_sources=True)
        fs = diagnosis.diagnose(folder)['failures']
        self.assertEqual([(f['release'], f['kind']) for f in fs], [(HHWEB, 'check miss'), (SIC, 'check miss'),
                                                                   (None, 'wrong title')])
        self.assertEqual(fs[0]['verdict'], 'found')  # a refused Source's own cause is still found
        self.assertEqual((fs[2]['where'], fs[2]['reason']), ('import_wait not ok', why))  # its last step line


class SuspectedAndNewTest(unittest.TestCase):
    def test_each_failure_of_a_play_is_answered_and_a_look_alike_without_a_confirming_test_is_suspected(self):
        first, second = answers(TWO_REFUSALS)
        self.assertEqual((first['release'], first['says']), (HHWEB, answers(READ_ERROR)[0]['says']))
        self.assertEqual(second['release'], SIC)
        self.assertEqual(second['verdict'], 'suspected')
        self.assertEqual(second['says'], 'suspected: no-extension-file-passed (no confirming test)')
        self.assertEqual(second['cause'], 'no-extension-file-passed')
        leads = {lead['id']: lead for lead in second['leads']}
        self.assertIn('nzb-file-without-extension', leads['no-extension-file-passed']['why'])
        # a refusal for its extension is also this entry's sign; SiC's own name rules it out (#287)
        self.assertEqual(leads['native-name-keeps-bare-episode']['result'], 'ruled out')

    def test_an_unmatched_failure_is_new(self):
        [f] = answers(INDEXER_DOWN)
        self.assertEqual(f['fingerprint'], 'fail | indexer_page not ok | the list held no Source, and <indexer> did not '
                                           'answer its search (page <n>)')
        self.assertEqual((f['verdict'], f['leads'], f['says']), ('new', [], 'new: no Casebook entry matches'))


# Every Clue, on two real captures: (Clue, capture with the cause present, its failed Source, the same absent).
CLUE_CAPTURES = [
    ('unscramble-read-error', READ_ERROR, HHWEB, DEAD_PACK, TWILIGHT),
    ('original-uploaded-after-unscramble', READ_ERROR, HHWEB, DEAD_PACK, TWILIGHT),
    ('altmount-missing-volumes', READ_ERROR, HHWEB, DEAD_PACK, TWILIGHT),
    ('played-source-unchecked', DEAD_PACK, TWILIGHT, READ_ERROR, HHWEB),
    ('altmount-fast-fail-refused', DEAD_PACK, TWILIGHT, READ_ERROR, HHWEB),
    ('check-passed-source', TWO_REFUSALS, SIC, DEAD_PACK, TWILIGHT),
    ('altmount-extension-refused', TWO_REFUSALS, SIC, TWO_REFUSALS, HHWEB),
    ('articles-missing', DEAD_PACK, TWILIGHT, TWO_REFUSALS, SIC),  # asked live (#284), the answers kept in live.json
    ('log-cut-at-press', LOG_CUT, None, READ_ERROR, HHWEB),  # the play's own failure (no Source failed); the log goes on
    ('altmount-episode-name-unread', WIRE_S0407, CTRLHD, SOUL_MATE, BLOOM),
    ('pack-lacks-episode', SOUL_MATE, BLOOM, WIRE_S0407, CTRLHD),  # The Wire's S0407 is episode 7, unread by AltMount
    ('sources-counted-by-name', BY_NAME, None, SOUL_MATE, BLOOM),  # the same two Sources; that fail claims no short count
    ('grab-past-standin', GRAB_PAST, None, LOG_CUT, None),  # every grab there went to the stand-in, DrunkenSlug's too
    ('empty-name-kept-bare-episode', WEEKLY_IDOL, 'E118', SOUL_MATE, BLOOM),  # BLOOM was kept by the plain name search
    ('check-passed-episode-not-in-pack', STAR_WARS_ONE_FILE, IVY, WIRE_S0407, CTRLHD),  # The Wire's is the SSEE cause
    ('check-passed-numbered-pack-without-episode', INUYASHA, ERAI, SLAM_DUNK, SLAM_IVY),  # Slam Dunk's names have markers
    ('check-passed-archive-pack-read-in-part', SLAM_DUNK, SLAM_IVY, INUYASHA, ERAI),  # InuYasha's are loose videos
    ('altmount-import-stalled-on-stats', IMPORT_STALL, CLOSER_NTB, READ_ERROR, HHWEB),  # HHWEB's import was refused, not slow
    ('rar-part-names-out-of-posting-order', IRON_GIANT, POF, READ_ERROR, HHWEB),  # HHWEB: refused for missing volumes
    ('rar-volume-start-unlisted', WALKING_DEAD, NOGRP, IRON_GIANT, POF),  # PoF's set stopped at 'bad volume number'
    ('nzb-lacks-rar-volumes', CAT_IN_HAT, DDL_IL, IRON_GIANT, POF),  # PoF lists all 129 parts
    ('blocked-sources-lack-rar-volumes', CAT_DRILL, None, ROCKY, None),  # Rocky's one Source: a whole RAR4 set
    ('altmount-dropped-damaged-file', MONTY, MONTY_7Z, READ_ERROR, HHWEB),  # HHWEB: only par2 files went unsized
    ('right-by-search-name', FALLON, None, LION_KING, LION_4K4U),  # the HDH Lion King played fits the label's own name
    ('right-by-proof-name', CRAYON, None, CASUALTY, None),  # Casualty 1900s is another show; it holds no proof-only name
    ('played-maybe-is-the-film', BATTLE_DRILL, None, FALLON, None),  # Fallon's is an episode, kept as sure
    ('played-id-find-of-longer-named-show', CASUALTY, None, FALLON, None),  # Fallon's was kept as sure
    ('played-name-mis-encoded', KURULUS, None, CASUALTY, None),  # Casualty 1900s is another show, no name mis-encoded
    ('indexer-answer-names-episode', CLOSER_SAME, CLOSER_NTB, TWENTY_TWO, None),  # 22 Minutes: only Sidekick's '22 Million Minutes'
    ('altmount-upload-moved-first', LATE_LATE, CRAIG, TWO_REFUSALS, SIC),  # SiC's NZB was moved once; its file was refused
    ('played-id-find-dated-otherwise', LATE_LATE, None, FALLON, None),  # Fallon's names the drawn air date, kept as sure
    ('altmount-queue-move-lost', ANGRY_BEAVERS, MUSCULAR, LATE_LATE, CRAIG),  # Craig's upload lost the race, not its queue
    ('episode-cut-inside-multi-episode-files', TOM_JERRY, None, TWENTY_TWO, None),  # no answer names 22 Minutes S01E04
    ('played-line-of-another-title', SECOND_FILM, None, CRAYON, None),  # Crayon's played line follows its own Lobby line
    ('own-played-line-names-title', SECOND_FILM, None, CASUALTY, None),  # Casualty 1900s, served under Casualty's key
]
# Clues with a real cause-present capture and no real capture of the cause absent yet: (Clue, its yes capture, its failed
# Source, a real capture with the cause absent that can only answer can't tell, why no capture answers no).
NO_ABSENT_CAPTURE_YET = [
    ('search-missed-yearless-release', HEAVENS, None, GHOST,
     "the runs hold two plays with nothing to play; Ghost in the Shell's yearless search read 100 of 2358 hits, so it "
     "can't tell (owner's pick, 2026-11-30), and no answer of 100 hits or fewer exists yet"),
]
# A Clue built before its cause was ever seen, so no capture proves it yet (#477, built at the owner's word): (name, two
# captures where it can only say can't tell, why). It moves to a list above once a play shows it.
NO_CAPTURE_YET = [
    ('posted-under-native-name', (HEAVENS, GHOST),
     'no play posted under its native name has been seen; these two plays with nothing to play were searched live '
     'before the Clue was built'),
    ('short-name-episode-search', (TWENTY_TWO, HEAVENS),
     "no play posted under TVDB's short name with its episode marker has been seen; these two plays with nothing to "
     "play were searched live before the Clue was built (#829: 22 Minutes S01E04 was asked by hand, and found nothing: "
     'ShortNameOnRealAnswersTest replays those answers)'),
]
# Every confirming recipe that runs (all its Clues built), the same way.
RECIPE_CAPTURES = [
    ('unscramble-read-error', READ_ERROR, HHWEB, DEAD_PACK, TWILIGHT),
    ('unchecked-dead-season-pack', DEAD_PACK, TWILIGHT, READ_ERROR, HHWEB),
    ('altmount-ssee-episode-names', WIRE_S0407, CTRLHD, SOUL_MATE, BLOOM),
    ('yearless-pack-of-another-show', SOUL_MATE, BLOOM, WIRE_S0407, CTRLHD),
    ('check-counts-sources-by-name', BY_NAME, None, SOUL_MATE, BLOOM),
    ('native-name-keeps-bare-episode', WEEKLY_IDOL, 'E118', SOUL_MATE, BLOOM),
    ('damaged-post-past-check-sample', PANS_CHECK, FRAMESTOR_7Z, DEAD_PACK, TWILIGHT),
    ('provider-slow-fast-fail-stats', IMPORT_STALL, CLOSER_NTB, READ_ERROR, HHWEB),  # HHWEB's import was refused, not slow
    ('misnamed-rar-parts-name-order', IRON_GIANT, POF, READ_ERROR, HHWEB),
    ('check-passed-pack-lacking-episode', STAR_WARS_ONE_FILE, IVY, WIRE_S0407, CTRLHD),  # The Wire's is the SSEE cause
    ('check-passed-numbered-pack', INUYASHA, ERAI, SLAM_DUNK, SLAM_IVY),
    ('check-passed-archive-pack-read-in-part', SLAM_DUNK, SLAM_IVY, INUYASHA, ERAI),
    ('damaged-rar-post-set-excluded', LION_KING, LION_4K4U, IRON_GIANT, POF),  # PoF's articles are all there
    ('damaged-7z-post-part-dropped', MONTY, MONTY_7Z, IRON_GIANT, POF),
    ('yearless-maybe-film-judged-strictly', BATTLE_DRILL, None, FALLON, None),  # Fallon's is an episode, kept as sure
    ('check-misses-searched-short-name', FALLON, None, LION_KING, LION_4K4U),  # HDH fits the label's own name
    ('check-misses-proof-only-name', CRAYON, None, FALLON, None),  # Fallon's fits a name searched by: the sibling cause
    ('id-find-of-another-show', CASUALTY, None, FALLON, None),  # Fallon's was kept as sure
    ('check-misses-mis-encoded-native-name', KURULUS, None, CASUALTY, None),  # Casualty 1900s: no name mis-encoded
    ('nzb-cut-volume-start', WALKING_DEAD, NOGRP, IRON_GIANT, POF),  # PoF's set stopped at 'bad volume number'
    ('nzb-left-out-rar-volumes', CAT_IN_HAT, DDL_IL, IRON_GIANT, POF),  # PoF lists all 129 parts
    ('only-source-nzb-lacks-volumes', CAT_DRILL, None, ROCKY, None),  # Rocky's one Source: a whole RAR4 set
    ('multi-episode-files-cut-at-season-pack-filter', TOM_JERRY, None, TWENTY_TWO, None),  # no answer names 22 Minutes S01E04
    ('long-film-played-line-judged-for-second-film', SECOND_FILM, None, CRAYON, None),  # Crayon's line follows its own Lobby line
    ('nzb-segments-listed-twice', X_MEN, X_MEN_FRAMESTOR, IRON_GIANT, POF),  # PoF lists each segment number once
]
# A confirming recipe that runs but has no capture to rule it out yet (its Clue is in NO_ABSENT_CAPTURE_YET): (cause, the
# capture it is proved on, its Source, a capture where it can only say can't tell, why none rules it out).
RECIPE_NO_ABSENT_CAPTURE_YET = [
    ('film-posted-yearless-as-anime', HEAVENS, None, GHOST,
     'its one Clue, search-missed-yearless-release, has no capture that answers no yet (NO_ABSENT_CAPTURE_YET)'),
]


# A confirming recipe whose Clue is in NO_CAPTURE_YET: (cause, two captures where it can only say can't tell, why).
RECIPE_NO_CAPTURE_YET = [
    ('posted-under-native-name', (HEAVENS, GHOST), 'its one Clue, posted-under-native-name, has no capture yet (NO_CAPTURE_YET)'),
    ('episode-not-on-indexers-namesake-packs', (TWENTY_TWO, DOCTORS),
     "its Clue short-name-episode-search has no capture yet (NO_CAPTURE_YET): no check has asked it live; "
     'NotOnIndexersRecipeTest proves it on 22 Minutes with a no written in'),
]


def edited_copy(case, folder, steps=None, files=None):
    """A copy of a capture with its step lines changed by `steps(list of dicts)` (in place) and each of `files`
    ({relative path: (old text, new text)}) changed once."""
    copy = os.path.join(tempdir(case), os.path.basename(folder))
    shutil.copytree(folder, copy)
    if steps:
        path = os.path.join(copy, 'steps.jsonl')
        with open(path) as f:
            lines = [json.loads(line) for line in f if line.strip()]
        steps(lines)
        with open(path, 'w') as f:
            f.writelines(json.dumps(line) + '\n' for line in lines)
    for rel, (old, new) in (files or {}).items():
        path = os.path.join(copy, rel)
        with open(path) as f:
            text = f.read()
        case.assertIn(old, text)
        with open(path, 'w') as f:
            f.write(text.replace(old, new))
    return copy


def renamed(case, folder, *swaps):
    """A copy of a capture with each (old text, new text) of `swaps` changed, in order, in every file that holds it."""
    copy = os.path.join(tempdir(case), os.path.basename(folder))
    shutil.copytree(folder, copy)
    found = set()
    for at, _, names in os.walk(copy):
        for name in names:
            path = os.path.join(at, name)
            with open(path) as f:
                text = f.read()
            for swap in swaps:
                if swap[0] in text:
                    found.add(swap)
                    text = text.replace(*swap)
            with open(path, 'w') as f:
                f.write(text)
    case.assertEqual(found, set(swaps))
    return copy


# The Casualty play told as a right episode posted under its show's subtitle, which no list of the show's names holds.
SPARTACUS = (('Casualty.1900s', 'Spartacus.Blood.and.Sand'), ('Casualty 1900s', 'Spartacus Blood and Sand'), ('Casualty', 'Spartacus'))
MONSTER = (('Casualty.1900s', 'Monster.The.Jeffrey.Dahmer.Story'), ('Casualty 1900s', 'Monster The Jeffrey Dahmer Story'),
           ('Casualty', 'Monster'))


def played_lines(lines):
    return [s for s in lines if s.get('step') == 'played']


class Dec03CasesTest(unittest.TestCase):
    """The Clues built for 2026-12-03T184203Z-full-check's Case logs (#287): the damaged post AltMount tells in two other
    ways, and the two causes of one wrong-title fingerprint, told apart."""

    def dropped(self, folder, release):
        return clues.run('altmount-dropped-damaged-file', *failure_of(folder, release))

    def test_a_rar_set_excluded_at_the_early_fast_fail_check_is_a_dropped_damaged_file(self):
        got = self.dropped(LION_KING, LION_4K4U)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('part097.rar', got['facts'][0])
        self.assertFalse(any('by time only' in f for f in got['facts']))  # part097.rar is in AltMount's copy of its NZB

    def test_a_split_7z_part_left_unsized_by_a_430_is_a_dropped_damaged_file(self):
        got = self.dropped(MONTY, MONTY_7Z)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('7z.063', got['facts'][0])

    def test_a_packs_other_episodes_dropped_break_nothing(self):
        # The Wire S04E07: AltMount dropped S0408, S0409, S0405 and S0402 of the pack; its cause is the SSEE names
        got = self.dropped(WIRE_S0407, CTRLHD)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('other-episode files dropped', got['facts'][0])

    def test_a_dropped_file_not_in_the_sources_nzbs_is_another_sources(self):
        folder = edited_copy(self, LION_KING, files={f'nzbs/altmount/{LION_4K4U}.nzb': ('part097.rar', 'part997.rar')})
        got = self.dropped(folder, LION_4K4U)
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn("1 dropped files not in its NZB, so another Source's", got['facts'][0])

    def test_with_no_nzb_kept_a_dropped_file_is_tied_by_time_and_says_so(self):
        folder = edited_copy(self, MONTY)
        shutil.rmtree(os.path.join(folder, 'nzbs'))
        got = self.dropped(folder, MONTY_7Z)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('tied to it by time only', got['facts'][-1])

    def test_the_dropped_file_is_read_from_both_of_altmounts_lines(self):
        quoted = 'level=WARN msg="Skipping file due to early fast-fail segment check error" file="a \\"b\\".vol01+02.par2" x=1'
        self.assertEqual(clues._dropped_file(quoted), 'a "b".vol01+02.par2')
        other = ('msg="Failed to parse file" error="failed to normalize segment sizes for \\"x.7z.001\\": nntp: 451 busy" '
                 'nzb_path=/tmp/.altmount-queue/Some.Film.430.2160p.nzb')
        self.assertIsNone(clues._dropped_file(other))

    def test_the_two_wrong_title_clues_split_the_two_causes(self):
        got = {(os.path.basename(folder), name): clues.run(name, *failure_of(folder, None))['answer']
               for folder in (BATTLE_DRILL, FALLON) for name in ('played-maybe-is-the-film', 'right-by-search-name')}
        self.assertEqual(got, {('01-battle-through-the-heavens-drill', 'played-maybe-is-the-film'): 'yes',
                               ('01-battle-through-the-heavens-drill', 'right-by-search-name'): "can't tell",
                               ('21-the-tonight-show-s03e41', 'played-maybe-is-the-film'): 'no',
                               ('21-the-tonight-show-s03e41', 'right-by-search-name'): 'yes'})

    def test_every_pack_blocked_does_not_prove_that_no_indexer_holds_the_episode(self):
        # the packs' Clues read the Sources KaijuFlow tried, not what the indexers hold: a missed search looks the same
        # (#595, D5); the recipe's Clue reads the play's indexer answers (#829), and this capture kept none
        [f] = diagnosis.diagnose(DOCTORS)['failures']
        [lead] = [t for t in f['leads'] if t['id'] == 'episode-not-on-indexers-namesake-packs']
        self.assertEqual((lead['result'], f['verdict'], f['proved_by']), ("can't tell", 'suspected', []))

    def test_the_short_name_that_mends_fallon_is_named(self):
        got = clues.run('right-by-search-name', *failure_of(FALLON, None))
        self.assertEqual(got['facts'][-1], 'it fits by a name Codename: Kaiju searched by: Jimmy Fallon')

    def test_a_name_kept_for_proof_only_was_not_searched_by(self):
        # the same play, its short name a proof name: no name KaijuFlow searched by fits, so the Clue says no
        folder = edited_copy(self, FALLON, files={'steps.jsonl': ('"ask": "short"', '"ask": "proof"')})
        got = clues.run('right-by-search-name', *failure_of(folder, None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('nor a name Codename: Kaiju searched by (none)', got['facts'][-1])

    def test_the_proof_only_name_that_mends_crayon_shinchan_is_named(self):
        got = clues.run('right-by-proof-name', *failure_of(CRAYON, None))
        self.assertEqual(got['facts'][-1], 'it fits by a name Codename: Kaiju held for proof only: '
                                           'Crayon Shin-chan: Action Kamen vs Haigure Maou')

    def test_a_searched_name_that_fits_is_the_other_clues_question(self):
        # Fallon's short name was searched by: the check tries it (#611), so this Clue says no
        got = clues.run('right-by-proof-name', *failure_of(FALLON, None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertEqual(got['facts'][-1], 'it fits by a name Codename: Kaiju searched by: Jimmy Fallon')

    def test_no_proof_only_name_that_fits_is_a_no(self):
        # the same play without the one proof name the release fits: 13 others not TMDB's are held, none fits
        folder = edited_copy(self, CRAYON, files={'steps.jsonl': (
            '{"name": "Crayon Shin-chan: Action Kamen vs Haigure Maou", "from": "manami", "ask": "proof"}, ', '')})
        got = clues.run('right-by-proof-name', *failure_of(folder, None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('(13 proof-only names among them) fits it', got['facts'][-1])

    def test_a_proof_name_fit_no_id_search_gave_is_a_no(self):
        # the same release, fitting the full proof name, but found by a name search, not an ID search of the drawn film
        # (#1086's review): a proof-only name alone is too weak to clear the check

        def by_name(lines):
            for s in lines:
                if s.get('step') == 'search' and s.get('way') == 'id:imdb':
                    s['way'], s['asked'] = 'name', ['name']
        got = clues.run('right-by-proof-name', *failure_of(edited_copy(self, CRAYON, steps=by_name), None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('no ID search of the drawn title listed it', got['facts'][-1])

    def test_a_franchise_name_on_another_film_an_id_search_gave_is_a_no(self):
        # an indexer files the franchise's next film under the drawn film's IMDb id, and the only name it fits is the
        # franchise's own, a word-for-word start of the title's full names (#1087's review): no
        other = 'Crayon.Shin-chan.(1994).Buriburi.Oukoku.no.Hihou.[1080P.H.265]'
        played = 'Crayon.Shin-CHAN.ACTION.KAMEN.vs.HAIGURE.MAOU.(1993).[1080P.H.265]'

        def next_film(lines):
            for s in lines:
                if s.get('step') == 'played':
                    s['title'] = other
                for r in s['results'] if isinstance(s.get('results'), list) else []:
                    if r.get('release') == played:
                        r['release'] = other
                for n in s.get('other_names') or []:
                    if n.get('name') == 'Crayon Shin-Chan Movie 01':
                        n['name'] = 'Crayon Shin-chan'
        got = clues.run('right-by-proof-name', *failure_of(edited_copy(self, CRAYON, steps=next_film), None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('names only the start of a longer name of the title', got['facts'][-1])

    def test_a_proof_name_from_tmdb_is_one_the_check_tries(self):
        # the check's rule tries TMDB's other names: a fit by one is not this Clue's cause
        folder = edited_copy(self, CRAYON, files={'steps.jsonl': (
            '"Crayon Shin-chan: Action Kamen vs Haigure Maou", "from": "manami"',
            '"Crayon Shin-chan: Action Kamen vs Haigure Maou", "from": "tmdb"')})
        got = clues.run('right-by-proof-name', *failure_of(folder, None))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_the_first_played_line_is_judged_as_the_judge_does(self):
        def later_other(lines):
            lines.append(dict(played_lines(lines)[0], title='The.Tonight.Show.Starring.Jimmy.Fallon.S03E40.720p.HDTV'))
        got = clues.run('right-by-search-name', *failure_of(edited_copy(self, FALLON, steps=later_other), None))
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('Jimmy.Fallon.2016.03.14', got['facts'][0])

    def test_a_sure_film_is_not_a_maybe_film(self):
        def sure(lines):
            for s in played_lines(lines):
                s['flow'] = 'sure'
        got = clues.run('played-maybe-is-the-film', *failure_of(edited_copy(self, BATTLE_DRILL, steps=sure), None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('kept it as sure, not maybe', got['facts'][-1])

    def test_a_maybe_the_yearless_film_rule_does_not_pass_is_not_the_film(self):
        def episode(lines):
            for s in played_lines(lines):
                s['title'] = '[Shridhuu] Battle Through the Heavens S05E12 [2160p HEVC]'
        got = clues.run('played-maybe-is-the-film', *failure_of(edited_copy(self, BATTLE_DRILL, steps=episode), None))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('the yearless film rule does not pass it', got['facts'][-1])


class QueueMoveLostTest(unittest.TestCase):
    """The Clue built for Case log check-miss-import-wait-7fba5aa2 (#287): AltMount's upload moved the NZB and added its
    queue row, and the queue worker, holding the old upload path, lost the move and failed the item."""

    AM_LOG = 'logs/altmount-kf-test.log'
    UPLOAD = ('/tmp/altmount-uploads/The.Angry.Beavers.S03E09.Muscular.Beaver.4.Act.Your.Age.480i.DVDRip.DD5.1.'
              'MPEG-AndreMor.kj-e5504835.nzb')
    MOVE = 'msg="Moved NZB to persistent storage" component=importer-service old_path=' + UPLOAD
    ADDED = 'msg="Added NZB file to queue" component=importer-service file=/tmp/.altmount-queue/'

    def lost(self, **change):
        return clues.run('altmount-queue-move-lost', *failure_of(edited_copy(self, ANGRY_BEAVERS, **change), MUSCULAR))

    def test_the_upload_moved_it_and_the_queue_item_failed_on_the_gone_file(self):
        got = self.lost()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('Moved NZB to persistent storage', got['facts'][0])
        self.assertIn('queue_id=5', got['facts'][1])
        self.assertIn('Processing failed', got['facts'][2])

    def test_the_other_side_of_the_race_is_not_this_clue(self):
        got = clues.run('altmount-upload-moved-first', *failure_of(ANGRY_BEAVERS, MUSCULAR))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_move_that_added_no_queue_row_was_the_queues_own_and_is_no(self):
        got = self.lost(files={self.AM_LOG: (self.ADDED, 'msg="Something else" file=/tmp/.altmount-queue/')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_failed_item_with_no_earlier_move_of_the_upload_cannot_tell(self):
        got = self.lost(files={self.AM_LOG: (self.MOVE, 'msg="Something else" old_path=' + self.UPLOAD)})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_an_item_that_failed_for_another_reason_is_no(self):
        full = '5-The.Angry.Beavers.S03E09.Muscular.Beaver.4.Act.Your.Age.480i.DVDRip.DD5.1.MPEG-AndreMor.kj-e5504835.nzb: '
        got = self.lost(files={self.AM_LOG: (full + 'no such file or directory"', full + 'no space left on device"')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_failure_that_was_not_the_items_answer_is_no(self):
        def other(lines):
            for s in lines:
                if s.get('step') == 'play_failed' and s.get('title') == MUSCULAR:
                    s['reason'] = 'AltMount returned status 500: Failed to process NZB'
        got = self.lost(steps=other)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def reordered(self, order):
        """The capture with AltMount's first six lines (worker's failed move, Moved, Added, the Stremio queue line,
        Processing failed, Item failed) put in `order`: two threads write them, in no order AltMount fixes."""
        copy = edited_copy(self, ANGRY_BEAVERS)
        path = os.path.join(copy, self.AM_LOG)
        with open(path) as f:
            lines = f.read().splitlines(True)
        with open(path, 'w') as f:
            f.writelines([lines[i] for i in order] + lines[6:])
        return clues.run('altmount-queue-move-lost', *failure_of(copy, MUSCULAR))

    def test_the_item_logged_failed_before_the_queue_row_was_added_is_still_yes(self):
        got = self.reordered([0, 1, 4, 5, 2, 3])
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_the_item_logged_failed_before_the_uploads_move_is_still_yes(self):
        got = self.reordered([0, 4, 5, 1, 2, 3])
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_a_same_named_sources_answer_does_not_stand_in_for_this_ones(self):
        # NZBGeek lists the same release: its race answer is not altHUB's, whose own answer here was a timeout
        def sibling(lines):
            at = next(i for i, s in enumerate(lines) if s.get('step') == 'play_failed' and s.get('title') == MUSCULAR)
            lines.insert(at, dict(lines[at], source='NZBGeek', t='2026-12-18T07:32:19.400Z'))
            lines[at + 1]['reason'] = 'AltMount did not finish preparing within 15s'
        got = self.lost(steps=sibling)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_move_of_another_upload_cannot_tell(self):
        got = self.lost(files={self.AM_LOG: ('old_path=' + self.UPLOAD, 'old_path=' + self.UPLOAD.replace('e5504835', 'f0000000'))})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_a_queue_row_added_for_another_path_is_no(self):
        added = self.ADDED + 'The.Angry.Beavers.S03E09'
        got = self.lost(files={self.AM_LOG: (added, self.ADDED + 'Another.Show.S03E09')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_queue_row_added_under_another_id_is_no(self):
        got = self.lost(files={self.AM_LOG: ('kj-e5504835.nzb queue_id=5 file_size', 'kj-e5504835.nzb queue_id=4 file_size')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_an_item_failed_outside_the_failing_imports_time_is_no(self):
        def earlier(lines):
            s = next(s for s in lines if s.get('step') == 'import_wait' and not s.get('ok'))
            s['t'], s['ms'] = '2026-12-18T07:32:19.100Z', 10
        got = self.lost(steps=earlier)
        self.assertEqual(got['answer'], 'no', got['facts'])


class Dec18CaseTest(unittest.TestCase):
    """The Clues built for 2026-12-18T014643Z-quick-check's Case logs (#287): AltMount's queue moved an upload's NZB before
    the upload did, and an ID find of another night's show played."""

    AM_LOG = 'logs/altmount-kf-test.log'
    FIRST_MOVE = ('msg="Moved NZB to persistent storage" component=importer-service old_path=/tmp/altmount-uploads/'
                  'Craig.Ferguson.2013.09.04.Elijah.Wood.720p.HDTV.x264-2HD.kj-a5180326.nzb new_path=/tmp/.altmount-queue/'
                  'Craig.Ferguson.2013.09.04.Elijah.Wood.720p.HDTV.x264-2HD.kj-a5180326.nzb')

    def moved_first(self, **change):
        return clues.run('altmount-upload-moved-first', *failure_of(edited_copy(self, LATE_LATE, **change), CRAIG))

    def test_the_queue_moved_the_upload_before_the_upload_did(self):
        got = self.moved_first()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('Failed to move NZB to persistent storage', got['facts'][1])
        self.assertIn('Moved NZB to persistent storage', got['facts'][0])

    def test_a_failed_move_with_no_earlier_move_of_the_same_upload_cannot_tell(self):
        got = self.moved_first(files={self.AM_LOG: (self.FIRST_MOVE, 'msg="Something else"')})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_an_upload_whose_move_did_not_fail_is_no(self):
        got = self.moved_first(files={self.AM_LOG: ('msg="Failed to move NZB to persistent storage"', 'msg="Something else"')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    FAILED_MOVE_ERROR = ('4-Craig.Ferguson.2013.09.04.Elijah.Wood.720p.HDTV.x264-2HD.kj-a5180326.nzb: no such file or '
                         'directory"')

    def test_a_move_that_failed_for_another_reason_is_no(self):
        # a retry of the same upload whose move failed on a full disk, not on a file the queue took (review of #1046)
        full = '4-Craig.Ferguson.2013.09.04.Elijah.Wood.720p.HDTV.x264-2HD.kj-a5180326.nzb: no space left on device"'
        got = self.moved_first(files={self.AM_LOG: (self.FAILED_MOVE_ERROR, full)})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_when_the_uploads_own_move_won_the_race_it_is_no(self):
        # the mirror race: the upload moved it and added the row, the queue's move failed, and the upload got no 500
        added = (self.FIRST_MOVE + '\n2026-12-18T01:47:22.705000000Z time=2026-12-17T19:47:22.705-06:00 level=INFO '
                 'msg="Added NZB file to queue" component=importer-service file=/tmp/.altmount-queue/'
                 'Craig.Ferguson.2013.09.04.Elijah.Wood.720p.HDTV.x264-2HD.kj-a5180326.nzb queue_id=4')
        got = self.moved_first(files={self.AM_LOG: (self.FIRST_MOVE, added)})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_failed_move_the_upload_did_not_give_up_on_is_no(self):
        got = self.moved_first(files={self.AM_LOG: ('msg="Failed to ensure persistent NZB during queue addition"',
                                                    'msg="Something else"')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_failed_move_outside_the_failing_imports_time_is_no(self):
        # a same-named sibling Source's upload in the prepare window is not this Source's failed upload
        def earlier(lines):
            s = next(s for s in lines if s.get('step') == 'import_wait' and not s.get('ok'))
            s['t'], s['ms'] = '2026-12-18T01:47:22.600Z', 10
        got = self.moved_first(steps=earlier)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_failure_that_was_not_the_500_is_no(self):
        def other(lines):
            next(s for s in lines if s.get('step') == 'play_failed')['reason'] = 'AltMount did not answer in 15 s'
        got = self.moved_first(steps=other)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_an_earlier_move_of_another_upload_cannot_tell(self):
        got = self.moved_first(files={self.AM_LOG: ('old_path=/tmp/altmount-uploads/', 'old_path=/tmp/other-uploads/')})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def renamed_play(self, title, video=None):
        def rename(lines):
            for s in lines:
                for r in s['results'] if isinstance(s.get('results'), list) else []:
                    if r['release'] == CRAIG:
                        r['release'] = title
                if s.get('title') == CRAIG:
                    s['title'] = title
                if video and s.get('step') == 'played':
                    s['video'] = video
        return rename

    def test_a_name_with_the_drawn_episode_marker_is_no(self):
        got = self.dated(steps=self.renamed_play('Craig.Ferguson.Live.2003.12.31.Special.S10E01.720p.HDTV-2HD'))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_dated_range_is_no(self):
        got = self.dated(steps=self.renamed_play('Craig.Ferguson.2013.08.30-2013.09.06.720p.HDTV.x264-2HD'))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_video_dated_the_drawn_night_is_no(self):
        got = self.dated(steps=self.renamed_play(CRAIG, video='craig.ferguson.2013.09.02.mkv'))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_compact_date_is_read(self):
        got = self.dated(steps=self.renamed_play('Craig.Ferguson.20130904.Elijah.Wood.720p.HDTV.x264-2HD'))
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def dated(self, **change):
        return clues.run('played-id-find-dated-otherwise', *failure_of(edited_copy(self, LATE_LATE, **change), None))

    def test_the_id_find_names_another_day_than_the_drawn_air_date(self):
        got = self.dated()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('its name dates it 2013-09-04, the drawn episode aired 2013-09-02', got['facts'][-1])

    def test_a_date_a_day_off_is_the_same_night(self):
        got = self.dated(files={'evidence.json': ('"2013-09-02"', '"2013-09-03"')})
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_release_with_no_date_is_no(self):
        def undated(lines):
            for s in lines:
                for r in s['results'] if isinstance(s.get('results'), list) else []:
                    r['release'] = r['release'].replace('2013.09.04.', '')
                if s.get('title') == CRAIG:
                    s['title'] = CRAIG.replace('2013.09.04.', '')
        got = self.dated(steps=undated)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_find_a_name_search_kept_too_is_not_an_id_find_alone(self):
        def kept_by_name(lines):
            line = next(s for s in lines if s.get('way') == 'name' and s.get('source') == 'DrunkenSlug')
            line['results'] = [{'release': CRAIG, 'flow': 'maybe', 'why': 'the loose rule fits it'}]
        got = self.dated(steps=kept_by_name)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_with_no_drawn_air_date_it_cannot_tell(self):
        got = self.dated(files={'evidence.json': ('"2013-09-02"', 'null')})
        self.assertEqual(got['answer'], "can't tell", got['facts'])


class Dec08CaseTest(unittest.TestCase):
    """The Clue built for 2026-12-08T204249Z-full-check's Case log (#287): another show, filed under the drawn show's IDs."""

    def longer_named(self, **change):
        return clues.run('played-id-find-of-longer-named-show', *failure_of(edited_copy(self, CASUALTY, **change), None))

    def test_the_longer_named_show_is_named_by_an_indexer(self):
        got = self.longer_named()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('ninjacentral gives its show as "Casualty 1900s", the drawn show is "Casualty"', got['facts'])
        self.assertIn('TVDB 99341', got['facts'][-1])

    def test_a_find_a_name_search_kept_too_is_not_an_id_find_alone(self):
        def kept_by_name(lines):
            line = next(s for s in lines if s.get('way') == 'name' and s.get('source') == 'NinjaCentral')
            next(r for r in line['results'] if r['release'] == played_lines(lines)[0]['title'])['flow'] = 'maybe'
        got = self.longer_named(steps=kept_by_name)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_longer_name_kaijuflow_searched_by_is_the_shows_own(self):
        def searched_by(lines):
            next(s for s in lines if 'other_names' in s)['other_names'] = [{'name': 'Casualty 1900s', 'from': 'tvdb', 'ask': 'asked'}]
        got = self.longer_named(steps=searched_by)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_with_no_indexer_naming_the_show_the_clue_cannot_tell(self):
        body = 'answers/ninjacentral/3a93007b2f7ba051767ca99d6fee9d600bff2f722382fcc7c5a56a904c2ed13f.body'
        got = self.longer_named(files={body: ('name="tvtitle"', 'name="other"')})
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def answer(self, *swaps):
        return clues.run('played-id-find-of-longer-named-show', *failure_of(renamed(self, CASUALTY, *swaps), None))

    def test_a_right_episode_under_a_subtitle_is_suspected_never_found(self):
        for swaps in (SPARTACUS, MONSTER):
            with self.subTest(show=swaps[-1][1]):
                [f] = answers(renamed(self, CASUALTY, *swaps))
                self.assertEqual((f['verdict'], f['cause'], f['proved_by']), ('suspected', 'id-find-of-another-show', []))

    def test_casualty_itself_is_found(self):
        [f] = answers(CASUALTY)
        self.assertEqual((f['verdict'], f['cause']), ('found', 'id-find-of-another-show'))

    def test_a_show_looked_up_for_one_drawn_show_says_nothing_about_another(self):
        self.assertEqual(self.answer(('tt0096555', 'tt0000001'))['answer'], "can't tell")

    def test_a_play_whose_video_names_the_drawn_episode_is_no_wrong_title(self):
        # the check passes a release by its video's name, so a play that failed for another reason (a freeze) gets no yes
        got = self.answer(('Casualty.1900s.S01E02.WEBRip.x264-ION10.mp4', 'Casualty.S01E02.WEBRip.x264-ION10.mp4'))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_an_and_or_an_accent_never_rules_another_show_out(self):
        for drawn, show in (('Law & Order', 'Law and Order SVU'), ('Pok\u00e9mon', 'Pokemon Horizons')):
            with self.subTest(drawn=drawn):
                got = self.answer(('"Casualty S01E02"', json.dumps(f'{drawn} S01E02')), ('Casualty 1900s', show))
                self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_an_indexer_that_gives_the_drawn_name_names_no_other_show(self):
        for drawn, show in (('Casualty', 'Casualty'), ('Law & Order', 'Law and Order'), ('Pok\u00e9mon', 'Pokemon')):
            with self.subTest(drawn=drawn):
                got = self.answer(('"Casualty S01E02"', json.dumps(f'{drawn} S01E02')), ('Casualty 1900s', show))
                self.assertEqual(got['answer'], 'no', got['facts'])

    def test_two_indexers_that_disagree_on_the_show_cannot_tell(self):
        got = self.answer(('<newznab:attr name="traktid" value="1016"/>', '<newznab:attr name="tvtitle" value="Casualty"/>'))
        self.assertEqual(got['answer'], "can't tell", got['facts'])


class Dec09CaseTest(unittest.TestCase):
    """The Clue built for 2026-12-09T073005Z-full-check's Case log (#287): the right episode, its show's native name
    Kuruluş written in UTF-8 that was read as Windows-1252 (KuruluAY)."""

    def answer(self, folder):
        return clues.run('played-name-mis-encoded', evidence.read(folder), {'release': None})

    def test_the_native_name_mis_encoded_fits_the_release(self):
        got = self.answer(KURULUS)
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('it fits only by "Kuruluş Osman" mis-decoded: "kuruluay osman"', got['facts'])

    def test_the_release_under_its_right_name_fits_as_named(self):
        got = self.answer(renamed(self, KURULUS, ('KuruluAY.Osman', 'Kurulus.Osman')))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('it holds "Kuruluş Osman" as spelt plain: "kurulus osman"', got['facts'])

    def test_a_release_that_dropped_the_names_and_fits_as_named(self):
        # `Tom..Jerry` for Tom & Jerry (#1104): the title rule reads it, and no letter of it is mis-decoded
        got = self.answer(renamed(self, KURULUS, ('Kurulu\\u015f Osman', 'Tom & Jerry'), ('KuruluAY.Osman', 'Tom..Jerry')))
        self.assertEqual(got['answer'], 'no', got['facts'])
        self.assertIn('it holds "Tom & Jerry" as spelt plain: "tom  and  jerry"', got['facts'])

    def test_another_episode_under_the_mis_encoded_name_does_not_fit(self):
        got = self.answer(renamed(self, KURULUS, ('KuruluAY.Osman.S06E30', 'KuruluAY.Osman.S06E31')))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_the_native_name_from_the_search_line_is_tried_when_the_label_is_in_english(self):
        label = (('"label": "Kurulu\\u015f Osman S06E30"', '"label": "Founder: Osman S06E30"'),
                 ('"Kurulu\\u015f Osman S06E30",\n  "popular-episode"', '"Founder: Osman S06E30",\n  "popular-episode"'))
        got = self.answer(renamed(self, KURULUS, *label))
        self.assertEqual(got['answer'], 'yes', got['facts'])
        without_native = self.answer(renamed(self, KURULUS, *label, ('"name": "Kurulu\\u015f Osman"', '"name": "Ottoman Founder"')))
        self.assertEqual(without_native['answer'], 'no', without_native['facts'])

    def test_another_show_under_a_latin_name_is_no(self):
        got = self.answer(renamed(self, KURULUS, ('KuruluAY.Osman', 'KuruluAY.Orhan')))
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_non_latin_name_mis_encoded_to_a_short_word_never_says_yes(self):
        # Cyrillic or Japanese garbles to a letter or two, which another show's name may well be (PR #779's review)
        for native in ('\\u041c\\u0438\\u0440', '\\u306e\\u3042'):
            name = json.loads(f'"{native}"')
            for cp1252 in (True, False):
                garbage = '.'.join(re.findall(r'[a-z0-9]+', namefold._fold(namefold._misread(name, cp1252))))
                with self.subTest(native=name, cp1252=cp1252):
                    self.assertTrue(garbage)
                    got = self.answer(renamed(self, KURULUS, ('"name": "Kurulu\\u015f Osman"', f'"name": "{native}"'),
                                              ('KuruluAY.Osman', garbage)))
                    self.assertEqual(got['answer'], 'no', got['facts'])

    def test_the_fact_names_the_reading_and_quotes_no_control_character(self):
        got = self.answer(KURULUS)
        self.assertFalse([f for f in got['facts'] if re.search('[\x80-\x9f]', f)], got['facts'])

    def test_a_mixed_script_native_name_leftover_does_not_mask_a_mis_encoded_latin_match(self):
        # #1212: `Курулуш Osman` folds to ` osman`, which must not count as a plain spelling in `KuruluAY.Osman...`
        folder = renamed(self, KURULUS, ('"other_names": [', '"other_names": [{"name": "Курулуш Osman", "from": "native", "ask": "proof"}, '))
        got = self.answer(folder)
        self.assertEqual(got['answer'], 'yes', got['facts'])

    def test_diagnosis_finds_the_entry_by_its_first_byte_sign(self):
        # the stream lines that ended well are left out of the step since #778
        [f] = answers(KURULUS)
        self.assertEqual((f['where'], f['verdict'], f['cause']), ('first_byte ok', 'found', 'check-misses-mis-encoded-native-name'))


# The video proxy's lines (#770) as the Kuruluş Osman play of 2026-12-09T073005Z-full-check wrote them after its first
# byte (its video's name made Casualty's), and a reconnect as play.ts writes one.
CASUALTY_VIDEO = 'Casualty.1900s.S01E02.WEBRip.x264-ION10.mp4'
STREAM_END_DONE = [
    {'step': 'stream_end', 'ms': 4, 'ok': True, 't': '2026-12-08T21:11:24.200Z', 'why': 'done', 'used': 0, 'limit': 30,
     'reconnects': 0, 'bytes': 65536, 'video': CASUALTY_VIDEO, 'dev': True},
    {'step': 'stream_end', 'ms': 581, 'ok': True, 't': '2026-12-08T21:11:24.800Z', 'why': 'done', 'used': 0, 'limit': 30,
     'reconnects': 0, 'bytes': 12372790, 'video': CASUALTY_VIDEO, 'dev': True}]
STREAM_RECONNECT = {'step': 'stream_reconnect', 'ms': 120, 'ok': True, 't': '2026-12-08T21:12:00.000Z', 'why': 'quiet',
                    'counted': True, 'used': 1, 'limit': 30, 'ran_ms': 30000, 'bytes': 20000000, 'video': CASUALTY_VIDEO,
                    'dev': True}
STREAM_END_LEFT = {'step': 'stream_end', 'ms': 65000, 'ok': True, 't': '2026-12-08T21:13:50.000Z', 'why': 'viewer_left',
                   'used': 0, 'limit': 30, 'reconnects': 1, 'bytes': 90000000, 'video': CASUALTY_VIDEO, 'dev': True}


def streamed(case, folder, lines):
    """A copy of a captured play with the video proxy's `lines` written after its own."""
    copy = os.path.join(tempdir(case), os.path.basename(folder))
    shutil.copytree(folder, copy)
    with open(os.path.join(copy, 'steps.jsonl'), 'a') as f:
        f.writelines(json.dumps(line) + '\n' for line in lines)
    return copy


class StreamLinesTest(unittest.TestCase):
    """Since #770 the video proxy writes `stream_reconnect` and `stream_end` lines after a play's first byte (#778)."""

    def test_a_stream_that_ended_well_leaves_a_play_level_fingerprint_as_it_was(self):
        [before] = answers(CASUALTY)
        [f] = answers(streamed(self, CASUALTY, STREAM_END_DONE + [STREAM_RECONNECT, STREAM_END_LEFT]))
        self.assertEqual(f['where'], 'first_byte ok')
        self.assertEqual(f['fingerprint'], before['fingerprint'])
        self.assertEqual((f['verdict'], f['cause']), ('found', 'id-find-of-another-show'))

    def test_a_wrong_title_told_as_the_kurulus_one_is_led_to_the_first_byte_signs(self):
        # Kuruluş Osman's reason (#778's Case log came in new, with no leads): the entries signed on its first byte lead
        why = 'the wrong title played: Casualty.1900s.S01E02.WEBRip.x264-ION10 (the name "Casualty" is not in it)'
        [f] = answers(streamed(self, variant(self, CASUALTY, {'why': why}), STREAM_END_DONE))
        self.assertEqual(f['fingerprint'], 'wrong title | first_byte ok | the wrong title played: <release> (the name '
                                           '"<title>" is not in it)')
        self.assertLessEqual({'check-misses-searched-short-name', 'yearless-maybe-film-judged-strictly'},
                             {t['id'] for t in f['leads']})

    def test_a_stream_that_ended_failing_is_where_the_play_failed(self):
        quiet = dict(STREAM_END_DONE[0], ok=False, why='quiet', t='2026-12-08T21:12:00.000Z', used=31, reconnects=31)
        [f] = answers(streamed(self, CASUALTY, STREAM_END_DONE[:1] + [STREAM_RECONNECT, quiet]))
        self.assertEqual(f['where'], 'stream_end not ok')

    def test_a_wait_of_the_video_is_never_where_the_play_failed(self):
        [before] = answers(CASUALTY)
        wait = {'step': 'stream_wait', 'ms': 1412, 'ok': False, 't': '2026-12-08T21:13:50.000Z', 'stream': 3,
                'into_ms': 60412, 'bytes': 90000000, 'in_hand_sec': 0, 'app_busy_ms': 0, 'open': 9, 'busy': 4}
        [f] = answers(streamed(self, CASUALTY, [wait]))
        self.assertEqual((f['where'], f['fingerprint']), (before['where'], before['fingerprint']))

    def test_a_stream_the_reactor_broke_off_is_where_the_play_failed(self):
        broke = {'step': 'stream_end', 'ms': 61000, 'ok': False, 't': '2026-12-08T21:13:51.000Z', 'why': 'reactor_error',
                 'stream': 3, 'bytes': 90000000}
        [f] = answers(streamed(self, CASUALTY, [broke]))
        self.assertEqual(f['where'], 'stream_end not ok')


class TitleLookupLinesTest(unittest.TestCase):
    """The title lookup's lines say what a list waited for (#1037): never where a play failed, a failed or late one neither."""

    def test_a_failed_request_of_the_title_lookup_is_not_where_the_play_failed(self):
        [before] = answers(CASUALTY)
        lines = [{'step': step, 'place': 'TVDB', 'ms': 5000, 'ok': False, 't': '2026-12-08T21:13:50.000Z', 'dev': True}
                 for step in ('title_lookup', 'title_request')]
        [f] = answers(streamed(self, CASUALTY, lines))
        self.assertEqual((f['where'], f['fingerprint']), (before['where'], before['fingerprint']))


def hole_line(title, t, big):
    """The line of a hole the Distributor's check ahead found in a copy that plays."""
    return {'step': 'check_ahead_hole', 'source': 'NinjaCentral', 'ms': 0, 'ok': not big, 't': t, 'title': title,
            'result': 'big_hole' if big else 'hole', 'missing': 5 if big else 1, 'at': 40, 'of': 900}


class CheckAheadHoleLinesTest(unittest.TestCase):
    """A hole's line says what a copy that plays lacks further on (051-05): never the step where a play failed."""

    def test_a_hole_in_the_copy_that_plays_is_not_where_the_play_failed(self):
        [before] = answers(CASUALTY)
        for big in (False, True):
            with self.subTest(big=big):
                [f] = answers(streamed(self, CASUALTY, [hole_line('Any.Release', '2026-12-08T21:13:50.000Z', big)]))
                self.assertEqual((f['where'], f['fingerprint']), (before['where'], before['fingerprint']))

    def test_a_slow_play_with_a_hole_is_still_told_by_its_first_byte(self):
        folder = variant(self, TWO_REFUSALS, {'outcome': 'played', 'why': '', 'slow': True, 'start_s': 75.0})
        playweb = diagnosis._played(evidence.read(folder))
        [f] = answers(streamed(self, folder, [hole_line(playweb, '2026-11-23T18:37:00.000Z', True)]))
        self.assertEqual((f['where'], f['reason']), ('first_byte ok', 'most time in play_check'))


def forewatch_line(title, t, ok):
    """The line of the Distributor's check of every piece of the copy that would play."""
    return {'step': 'forewatch', 'source': 'NinjaCentral', 'ms': 6200, 'ok': ok, 't': t, 'title': title, 'copy': 'a1', 'kind': 'plain',
            'of': 900, 'parts': '900', 'missing': 0 if ok else 2, 'at': '' if ok else '40-41', 'before_press': 0, 'pressed': True,
            'left': 0, 'gate': 750, 'ended': 'done'}


class ForewatchLinesTest(unittest.TestCase):
    """What the check of every piece found is no step of the play (#1431): never where it failed or was slow."""

    def test_it_is_not_where_the_play_failed(self):
        [before] = answers(CASUALTY)
        for ok in (False, True):
            with self.subTest(ok=ok):
                [f] = answers(streamed(self, CASUALTY, [forewatch_line('Any.Release', '2026-12-08T21:13:50.000Z', ok)]))
                self.assertEqual((f['where'], f['fingerprint']), (before['where'], before['fingerprint']))

    def test_a_slow_play_is_still_told_by_its_first_byte(self):
        folder = variant(self, TWO_REFUSALS, {'outcome': 'played', 'why': '', 'slow': True, 'start_s': 75.0})
        playweb = diagnosis._played(evidence.read(folder))
        [f] = answers(streamed(self, folder, [forewatch_line(playweb, '2026-11-23T18:37:00.000Z', False)]))
        self.assertEqual((f['where'], f['reason']), ('first_byte ok', 'most time in play_check'))


class SameNameRefusalTest(unittest.TestCase):
    """Several Sources can share one release name: a refusal by AltMount of one is a failure even when another of the
    same name failed its Health check first (Case log check-miss-import-wait-ba6c483f)."""

    def test_a_refused_source_is_a_failure_after_a_blocked_source_of_the_same_name(self):
        ev = evidence.read(PANS_DRILL)
        got = [(f['kind'], f['release']) for f in diagnosis.failures(ev)]
        self.assertIn(('check miss', FRAMESTOR_7Z), got)
        f = next(f for f in diagnosis.failures(ev) if f['release'] == FRAMESTOR_7Z)
        check_ev, check_f = failure_of(PANS_CHECK, FRAMESTOR_7Z)
        self.assertEqual(diagnosis.fingerprint(f, ev, diagnosis.load_rules()),
                         diagnosis.fingerprint(check_f, check_ev, diagnosis.load_rules()))

    def test_the_entrys_recipe_proves_the_cause_on_the_drill_down_too(self):
        lead = dict(next(e for e in diagnosis.load_index() if e['id'] == 'damaged-post-past-check-sample'),
                    sign='*', sign_rules=1)
        ev, f = failure_of(PANS_DRILL, FRAMESTOR_7Z)
        self.assertEqual(diagnosis.prove(lead, ev, f, clues.CLUES)['result'], 'proved')

    def test_its_failed_sources_entry_says_import(self):
        ev = evidence.read(PANS_DRILL)
        entry = next(f for f in ev.meta['failed_sources'] if f['release'] == FRAMESTOR_7Z)
        self.assertEqual(entry['failed'], 'import')

    def test_the_closers_stalled_import_after_a_blocked_post_is_found_as_its_entry(self):
        # One NTb post was blocked, a same-named one stalled in import_wait: a check miss, re-signed so (owner, 2026-12-03)
        got = [(f['release'], f['kind'], f['verdict'], f['cause']) for f in answers(IMPORT_STALL)]
        self.assertEqual(got, [(CLOSER_NTB, 'check miss', 'found', 'provider-slow-fast-fail-stats')])

    def test_the_cat_in_the_hats_drill_down_is_found_as_its_entry_through_its_own_sign(self):
        # the sign `nothing to play | gate_send not ok | ...`, not '*': the Distributor writes gate_send after the block
        got = [(f['release'], f['kind'], f['where'], f['verdict'], f['cause']) for f in answers(CAT_DRILL)]
        self.assertEqual(got, [(None, 'nothing to play', 'gate_send not ok', 'found', 'only-source-nzb-lacks-volumes')])


def failure_of(folder, release):
    ev = evidence.read(folder)
    return ev, next(f for f in diagnosis.failures(ev) if f['release'] == release)


class PlayedLineOfAnotherTitleTest(unittest.TestCase):
    """played-line-of-another-title on the Tenet capture, edited: a played line is tied only to the Lobby line written
    just before it, each Lobby line to one played line, and the line judged is the release the check judged."""
    LOG = os.path.join('logs', 'kaijuflow-test.log')
    AVATAR = 'Avatar.Fire.And.Ash.2025.2160p.UHD.BluRay.REMUX.DV.P7.HDR.MULTi-Ben.The.Men'
    TENET = 'Tenet.2020.UHD.BluRay.2160p.DTS-HD.MA.5.1.DV.HEVC.HYBRID.REMUX-FraMeSToR'
    TENET_LOBBY = ("2026-12-19T05:43:42.982061856Z \u25b6\ufe0f Lobby: serving the Play entry's result for "
                   'profile-03d221:movie:tt6723592::')

    def avatar_played(self, ts):
        """An Avatar played line stamped `ts` (seconds past 05:43), as Codename: Kaiju writes one."""
        return (f'2026-12-19T05:43:{ts:09.6f}000Z [KAIJU-STEP] {{"step":"played","source":"altHUB","ms":0,"ok":true,'
                f'"t":"2026-12-19T05:43:{ts:06.3f}Z","title":"{self.AVATAR}","flow":"sure","dev":true}}\n')

    def run_on(self, log=None, release=None, steps=None):
        """The Clue on a copy of the capture whose log lines `log(lines)` changed and whose judged release is
        `release` (unchanged when None; '' for none)."""
        copy = edited_copy(self, SECOND_FILM, steps=steps)
        path = os.path.join(copy, self.LOG)
        with open(path) as f:
            lines = f.read().splitlines(True)
        if log:
            log(lines)
        with open(path, 'w') as f:
            f.writelines(lines)
        if release is not None:
            path = os.path.join(copy, 'evidence.json')
            with open(path) as f:
                meta = json.load(f)
            meta['outcome']['release'] = release or None
            with open(path, 'w') as f:
                json.dump(meta, f)
        return clues.run('played-line-of-another-title', evidence.read(copy), {'release': None})

    def at(self, lines, text):
        return next(i for i, line in enumerate(lines) if text in line)

    def played_at(self, lines, title):
        """Where the first played line of `title` is."""
        return next(i for i, line in enumerate(lines) if '"step":"played"' in line and f'"title":"{title}"' in line)

    def test_its_yes_quotes_the_other_titles_lobby_line_and_this_titles_own_later_one(self):
        got = self.run_on()
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn('sk=profile-03d221:movie:tt1757678::', got['facts'][0])
        self.assertIn(self.AVATAR, got['facts'][1])
        self.assertIn("serving the Play entry's result for profile-03d221:movie:tt6723592::", got['facts'][2])
        self.assertIn(self.TENET, got['facts'][3])

    def test_this_titles_played_line_with_no_lobby_line_of_its_own_cannot_tell(self):
        # Avatar's Lobby line is used by Avatar's played line; Tenet's, 2 ms later, has none and is tied to no title
        def log(lines):
            i = self.at(lines, "serving the Play entry's result for profile-03d221:movie:tt6723592::")
            lines[i:i + 1] = ['2026-12-19T05:43:42.982061856Z \u25b6\ufe0f Lobby: cached resolve served '
                              '(sk=profile-03d221:movie:tt1757678::)\n', self.avatar_played(42.9825)]
        got = self.run_on(log, release=self.TENET)
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_another_titles_played_line_with_no_lobby_line_of_its_own_cannot_tell(self):
        # Avatar's line just after Tenet's Lobby and played lines is not Tenet's: Tenet's Lobby line is used up
        def log(lines):
            del lines[self.at(lines, 'sk=profile-03d221:movie:tt1757678::)'):self.played_at(lines, self.AVATAR) + 1]
            lines.insert(self.played_at(lines, self.TENET) + 1, self.avatar_played(42.985))

        def steps(lines):
            next(s for s in lines if s.get('step') == 'played')['t'] = '2026-12-19T05:43:42.985Z'
        got = self.run_on(log, steps=steps)
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_the_line_judged_is_the_release_the_check_judged_not_the_first_played_line(self):
        # the check skipped Avatar's line (#1006) and judged this title's own, misnamed: not the check's fault
        wrong = 'Wrong.Film.2020.1080p.WEB-DL-GRP'

        def log(lines):
            i = self.played_at(lines, self.TENET)
            lines[i] = lines[i].replace(self.TENET, wrong)
        got = self.run_on(log, release=wrong)
        self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_lobby_line_half_a_second_before_the_played_line_cannot_tell(self):
        def log(lines):
            i = self.at(lines, "serving the Play entry's result for profile-03d221:movie:tt6723592::")
            lines[i] = lines[i].replace('05:43:42.982061856Z', '05:43:42.482061856Z', 1)
        got = self.run_on(log, release=self.TENET)
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def test_no_release_judged_cannot_tell(self):
        got = self.run_on(release='')
        self.assertEqual(got['answer'], "can't tell", got['facts'])

    def own_line_named(self, name):
        """The capture with this title's own played line (after Tenet's Lobby line) naming `name`: Codename: Kaiju
        really played the wrong title, and the check's judged line is still the long film's."""
        def log(lines):
            i = self.played_at(lines, self.TENET)
            lines[i] = lines[i].replace(self.TENET, name)
        copy = edited_copy(self, SECOND_FILM)
        path = os.path.join(copy, self.LOG)
        with open(path) as f:
            lines = f.read().splitlines(True)
        log(lines)
        with open(path, 'w') as f:
            f.writelines(lines)
        return copy

    def test_this_titles_own_played_line_names_the_drawn_title(self):
        got = clues.run('own-played-line-names-title', evidence.read(SECOND_FILM), {'release': None})
        self.assertEqual(got['answer'], 'yes', got['facts'])
        self.assertIn(self.TENET, got['facts'][1])

    def test_this_titles_own_played_line_naming_another_film_is_no(self):
        for name in (self.AVATAR, 'Inception.2010.1080p.BluRay.x264-GRP'):
            with self.subTest(name=name):
                got = clues.run('own-played-line-names-title', evidence.read(self.own_line_named(name)), {'release': None})
                self.assertEqual(got['answer'], 'no', got['facts'])

    def test_a_real_wrong_title_beside_a_long_film_is_not_put_on_the_check(self):
        # the Spec review of #1173: Codename: Kaiju really played the wrong film as the second film, and a long film's
        # line was judged first; the entry must not be found, so the check is not blamed for Codename: Kaiju's fault
        for name in (self.AVATAR, 'Inception.2010.1080p.BluRay.x264-GRP'):
            with self.subTest(name=name):
                [f] = diagnosis.diagnose(self.own_line_named(name))['failures']
                self.assertNotEqual(f['cause'], 'long-film-played-line-judged-for-second-film', f['says'])


class CluesOnRealCapturesTest(unittest.TestCase):
    def test_every_clue_says_yes_with_the_cause_present_and_no_with_it_absent(self):
        for name, yes_folder, yes_release, no_folder, no_release in CLUE_CAPTURES:
            for folder, release, want in ((yes_folder, yes_release, 'yes'), (no_folder, no_release, 'no')):
                with self.subTest(clue=name, capture=os.path.basename(folder), want=want):
                    got = clues.run(name, *failure_of(folder, release))
                    self.assertEqual(got['answer'], want, got['facts'])
                    self.assertTrue(got['facts'])
                    ev = evidence.read(folder)
                    seen = ev.kf_lines + ev.am_lines
                    for f in got['facts']:  # a fact quoting a log line is that line, as the evidence holds it
                        if f.startswith('20') and ' ' in f:
                            self.assertTrue(any(line.startswith(f.rstrip('…')) for line in seen), f)

    def test_a_clue_with_no_absent_capture_yet_says_yes_on_its_own_and_cannot_tell_on_the_other(self):
        for name, yes_folder, yes_release, other, why in NO_ABSENT_CAPTURE_YET:
            for folder, release, want in ((yes_folder, yes_release, 'yes'), (other, None, "can't tell")):
                with self.subTest(clue=name, capture=os.path.basename(folder)):
                    got = clues.run(name, *failure_of(folder, release))
                    self.assertEqual(got['answer'], want, got['facts'])
            self.assertTrue(why)

    def test_a_clue_with_no_capture_yet_cannot_tell_on_two(self):
        for name, folders, why in NO_CAPTURE_YET:
            for folder in folders:
                with self.subTest(clue=name, capture=os.path.basename(folder)):
                    got = clues.run(name, *failure_of(folder, None))
                    self.assertEqual(got['answer'], "can't tell", got['facts'])
            self.assertTrue(why)

    def test_every_clue_in_the_library_is_tried_on_two_captures(self):
        from test_clues import TRIED_HERE  # the Clues test_clues.py tries on two captures (#284)
        self.assertEqual(sorted(clues.CLUES), sorted([c[0] for c in CLUE_CAPTURES] + list(TRIED_HERE)
                                                     + [c[0] for c in NO_ABSENT_CAPTURE_YET] + [c[0] for c in NO_CAPTURE_YET]))

    def test_every_recipe_that_runs_proves_its_cause_present_and_rules_it_out_absent(self):
        entries = {e['id']: e for e in diagnosis.load_index()}
        for cause, yes_folder, yes_release, no_folder, no_release in RECIPE_CAPTURES:
            lead = dict(entries[cause], sign='*', sign_rules=1)
            for folder, release, want in ((yes_folder, yes_release, 'proved'), (no_folder, no_release, 'ruled out')):
                with self.subTest(recipe=cause, capture=os.path.basename(folder)):
                    ev, f = failure_of(folder, release)
                    self.assertEqual(diagnosis.prove(lead, ev, f, clues.CLUES)['result'], want)

    def test_a_recipe_with_no_absent_capture_yet_proves_its_cause_and_cannot_tell_on_the_other(self):
        entries = {e['id']: e for e in diagnosis.load_index()}
        for cause, yes_folder, yes_release, other, why in RECIPE_NO_ABSENT_CAPTURE_YET:
            lead = dict(entries[cause], sign='*', sign_rules=1)
            for folder, release, want in ((yes_folder, yes_release, 'proved'), (other, None, "can't tell")):
                with self.subTest(recipe=cause, capture=os.path.basename(folder)):
                    ev, f = failure_of(folder, release)
                    self.assertEqual(diagnosis.prove(lead, ev, f, clues.CLUES)['result'], want)
            self.assertTrue(why)

    def test_a_recipe_with_no_capture_yet_cannot_tell_on_two(self):
        entries = {e['id']: e for e in diagnosis.load_index()}
        for cause, folders, why in RECIPE_NO_CAPTURE_YET:
            lead = dict(entries[cause], sign='*', sign_rules=1)
            for folder in folders:
                with self.subTest(recipe=cause, capture=os.path.basename(folder)):
                    ev, f = failure_of(folder, None)
                    self.assertEqual(diagnosis.prove(lead, ev, f, clues.CLUES)['result'], "can't tell")
            self.assertTrue(why)

    def test_every_recipe_that_runs_is_tried_on_two_captures(self):
        runs = sorted(e['id'] for e in diagnosis.load_index()
                      if e['confirm'] != casebook.NO_EVIDENCE and all(c['clue'] in clues.CLUES for c in e['confirm']))
        self.assertEqual(runs, sorted([r[0] for r in RECIPE_CAPTURES] + [r[0] for r in RECIPE_NO_ABSENT_CAPTURE_YET]
                                      + [r[0] for r in RECIPE_NO_CAPTURE_YET]))




class NotOnIndexersRecipeTest(unittest.TestCase):
    """#843, the owner's pick on 2026-12-10 (the recommendation, on "idk"): "no indexer holds the episode" needs the
    play's own answers, and the live searches by its short and native names, all to find nothing."""

    def test_the_recipe_asks_all_three(self):
        entry = next(e for e in diagnosis.load_index() if e['id'] == 'episode-not-on-indexers-namesake-packs')
        self.assertEqual(entry['confirm'], [{'clue': 'indexer-answer-names-episode', 'answer': 'no'},
                                            {'clue': 'short-name-episode-search', 'answer': 'no'},
                                            {'clue': 'posted-under-native-name', 'answer': 'no'}])

    def test_it_proves_22_minutes_once_the_short_name_search_found_nothing(self):
        lead = dict(next(e for e in diagnosis.load_index() if e['id'] == 'episode-not-on-indexers-namesake-packs'),
                    sign='*', sign_rules=1)
        asked = edited_copy(self, TWENTY_TWO, files={'live.json': (
            '"search-missed-yearless-release": {',
            '"short-name-episode-search": {"answer": "no", "facts": ["no hit is This Hour Has 22 Minutes S01E04 under '
            'its short name"]},\n   "search-missed-yearless-release": {')})
        for folder, want in ((TWENTY_TWO, "can't tell"), (asked, 'proved')):
            with self.subTest(capture=folder):
                ev, f = failure_of(folder, None)
                self.assertEqual(diagnosis.prove(lead, ev, f, clues.CLUES)['result'], want)


class EntriesFrom287Test(unittest.TestCase):
    """The three entries written up from 2026-12-01T004045Z-quick-check's Case logs (#287): Diagnosis itself offers each
    as a lead and finds it on its own capture, and their signs catch the same cause told another way."""
    def entry(self, name):
        return next(e for e in diagnosis.load_index() if e['id'] == name)

    def fits(self, name, fp):
        return any(diagnosis.sign_fits(m['sign'], fp) for m in self.entry(name)['match'])

    def test_diagnosis_finds_each_entry_on_its_own_capture(self):
        for folder, name in ((WIRE_S0407, 'altmount-ssee-episode-names'), (SOUL_MATE, 'yearless-pack-of-another-show'),
                             (HEAVENS, 'film-posted-yearless-as-anime')):
            with self.subTest(entry=name):
                self.assertIn(f'found: {name}', [f['says'].split(',')[0] for f in diagnosis.diagnose(folder)['failures']])

    def test_an_episode_pick_failure_is_a_lead_for_both_causes_whatever_its_kind(self):
        for kind in ('check miss', 'fail', 'regeneration'):
            fp = f'{kind} | import_wait not ok | AltMount returned no ready file for this Source'
            for name in ('altmount-ssee-episode-names', 'yearless-pack-of-another-show'):
                with self.subTest(kind=kind, entry=name):
                    self.assertTrue(self.fits(name, fp))

    def test_a_film_missed_by_the_search_is_a_lead_however_the_empty_list_is_told(self):
        reason = "the list held no Source: <app>'s search kept <n> Source{} and its filters kept none{}"
        for step in ('indexer_page ok', 'none'):
            for plural, down in (('s', ''), ('', ''), ('s', '; <indexer> did not answer its search')):
                fp = f'nothing to play | {step} | ' + reason.format(plural, down)
                with self.subTest(fingerprint=fp):
                    self.assertTrue(self.fits('film-posted-yearless-as-anime', fp))

    def test_ghost_in_the_shell_with_no_step_lines_gets_the_entry_as_a_lead(self):
        [f] = diagnosis.diagnose(GHOST)['failures']
        self.assertIn('film-posted-yearless-as-anime', [t['id'] for t in f['leads']])


class SignsAcrossTheRenameTest(unittest.TestCase):
    """#830: #718 renamed the app in the check's words. A Casebook sign of a failure the check judges fits the why of a
    check folder written before the rename, and the why the check writes now (quickcheck.judge's own)."""
    def leads(self, folder, why=None):
        if why is not None:
            folder = variant(self, folder, {'why': why}, failed_sources=True)
        return [t['id'] for f in diagnosis.diagnose(folder)['failures'] for t in f['leads']]

    def written_before_the_rename(self, folder):
        with open(os.path.join(folder, 'evidence.json')) as f:
            self.assertIn('KaijuFlow', json.load(f)['outcome']['why'])

    def test_an_empty_list_leads_to_the_yearless_film_told_either_way(self):
        self.written_before_the_rename(HEAVENS)
        now = qc.judge(visit(sources=0, best=False, steps=[{'step': 'list_filter', 'results': 0, 'kept': 0}]))['why']
        for why in (None, now):
            with self.subTest(why=why):
                self.assertIn('film-posted-yearless-as-anime', self.leads(HEAVENS, why))

    def test_every_source_failing_its_check_leads_to_the_namesake_packs_told_either_way(self):
        self.written_before_the_rename(DOCTORS)
        dead = [{'step': 'play_check', 'title': f'Rel.{i}.2026', 'ok': False, 'status': 'blocked'} for i in range(3)]
        now = qc.judge(visit(sources=3, plays=False, steps=dead))['why']
        for why in (None, now):
            with self.subTest(why=why):
                self.assertIn('episode-not-on-indexers-namesake-packs', self.leads(DOCTORS, why))


class TheAppEitherWayTest(unittest.TestCase):
    """#830: the masking rules read the app's old name and its new one (#718) as one placeholder, `<app>`, so a failure
    the check judged before the rename and one since have one fingerprint."""

    def fingerprints(self, folder, why=None):
        if why is not None:
            folder = variant(self, folder, {'why': why}, failed_sources=True)
        return [f['fingerprint'] for f in diagnosis.diagnose(folder)['failures']]

    def test_a_why_naming_the_app_either_way_has_one_fingerprint(self):
        empty = qc.judge(visit(sources=0, best=False, steps=[{'step': 'list_filter', 'results': 0, 'kept': 0}]))['why']
        dead = [{'step': 'play_check', 'title': f'Rel.{i}.2026', 'ok': False, 'status': 'blocked'} for i in range(3)]
        failed = qc.judge(visit(sources=3, plays=False, steps=dead))['why']
        for folder, now in ((HEAVENS, empty), (DOCTORS, failed)):
            with self.subTest(folder=os.path.basename(folder)):
                with open(os.path.join(folder, 'evidence.json')) as f:
                    self.assertIn('KaijuFlow', json.load(f)['outcome']['why'])  # written before the rename
                [old] = self.fingerprints(folder)
                self.assertEqual(self.fingerprints(folder, now), [old])
                self.assertIn('<app>', old)

    def test_the_apps_name_is_masked_before_a_title_or_a_release_that_holds_it(self):
        ev = types.SimpleNamespace(steps=[{'step': 'played', 'title': 'KaijuFlow.PlayTime.ok.2026.2160p.WEB-DL.H265-GRP'}],
                                   meta={'title': ['movie', 'tt1', 'Kaiju', 'film', '2026-01-01'], 'label': 'Kaiju'})
        rules = diagnosis.load_rules()
        self.assertEqual(diagnosis.mask("the list held no Source: Codename: Kaiju's search kept 3 Sources", ev, rules),
                         "the list held no Source: <app>'s search kept <n> Sources")
        self.assertEqual(diagnosis.mask('the wrong title played: KaijuFlow.PlayTime.ok.2026.2160p.WEB-DL.H265-GRP (the name '
                                        '"Kaiju" is not in it, KaijuFlow said)', ev, rules),
                         'the wrong title played: <release> (the name "<title>" is not in it, <app> said)')


class MisnamedRarPartsEntryTest(unittest.TestCase):
    """misnamed-rar-parts-name-order (Case log check-miss-import-wait-b153a7c9, #287): Diagnosis finds it on The Iron
    Giant's capture through its own sign, and the sign leaves the Witcher's refusal for missing volumes alone."""
    def test_diagnosis_finds_the_entry_on_its_own_capture(self):
        found = [f['says'].split(',')[0] for f in diagnosis.diagnose(IRON_GIANT)['failures']]
        self.assertIn('found: misnamed-rar-parts-name-order', found)

    def test_its_sign_does_not_fit_another_refusal(self):
        entry = next(e for e in diagnosis.load_index() if e['id'] == 'misnamed-rar-parts-name-order')
        for f in diagnosis.diagnose(READ_ERROR)['failures']:
            with self.subTest(fingerprint=f['fingerprint']):
                self.assertFalse(any(diagnosis.sign_fits(m['sign'], f['fingerprint']) for m in entry['match']))


class NzbCutVolumeStartEntryTest(unittest.TestCase):
    """nzb-cut-volume-start (Case log check-miss-import-wait-d5ef5f96, #287): Diagnosis finds it on The Walking Dead
    S05E13's capture through its own sign, and the sign leaves The Iron Giant's 'bad volume number' refusal alone."""
    def test_diagnosis_finds_the_entry_on_its_own_capture(self):
        found = [f['says'].split(',')[0] for f in diagnosis.diagnose(WALKING_DEAD)['failures']]
        self.assertIn('found: nzb-cut-volume-start', found)

    def test_its_sign_does_not_fit_another_rar_refusal(self):
        entry = next(e for e in diagnosis.load_index() if e['id'] == 'nzb-cut-volume-start')
        for f in diagnosis.diagnose(IRON_GIANT)['failures']:
            with self.subTest(fingerprint=f['fingerprint']):
                self.assertFalse(any(diagnosis.sign_fits(m['sign'], f['fingerprint']) for m in entry['match']))



class NzbLeftOutRarVolumesEntryTest(unittest.TestCase):
    """nzb-left-out-rar-volumes (Case log fail-import-wait-a8d52f46, #287): Diagnosis finds it on The Cat in the Hat's
    capture through its own sign, and the sign leaves The Witcher's refusal for missing volumes (HHWEB, Unscramble's
    read-error) alone."""
    def test_diagnosis_finds_the_entry_on_its_own_capture(self):
        found = [f['says'].split(',')[0] for f in diagnosis.diagnose(CAT_IN_HAT)['failures']]
        self.assertIn('found: nzb-left-out-rar-volumes', found)

    def test_its_sign_does_not_fit_another_missing_volumes_refusal(self):
        entry = next(e for e in diagnosis.load_index() if e['id'] == 'nzb-left-out-rar-volumes')
        failures = diagnosis.diagnose(READ_ERROR)['failures']
        self.assertTrue(failures)
        for f in failures:
            with self.subTest(fingerprint=f['fingerprint']):
                self.assertFalse(any(diagnosis.sign_fits(m['sign'], f['fingerprint']) for m in entry['match']))

def stored_check(case, name='2026-11-24T070000Z-quick-check', plays=(READ_ERROR, DEAD_PACK)):
    """A runs root holding one check whose evidence/ holds copies of the captured plays, as a check stores them."""
    root = tempdir(case)
    run_dir = os.path.join(root, name)
    for n, folder in enumerate(plays, 1):
        shutil.copytree(folder, os.path.join(run_dir, evidence.DIR, f'{n:02d}-{os.path.basename(folder)}'))
    return root, run_dir


def stored(run_dir):
    out = {}
    for name in sorted(os.listdir(os.path.join(run_dir, evidence.DIR))):
        with open(os.path.join(run_dir, evidence.DIR, name, diagnosis.STORED)) as f:
            out[name] = json.load(f)
    return out


class StoredFailuresTest(unittest.TestCase):
    def test_a_new_masking_version_fingerprints_every_stored_failure_again(self):
        root, run_dir = stored_check(self)
        diagnosis.diagnose_check(run_dir)
        before = stored(run_dir)
        rules = diagnosis.load_rules()
        v = rules['version']
        self.assertEqual({d['rules'] for d in before.values()}, {v})
        rules = dict(rules, version=v + 1, masks=[{'name': 'error code', 'pattern': '[A-Z]+(_[A-Z]+)+', 'with': '<code>'}] + rules['masks'])
        path = os.path.join(tempdir(self), 'masking-rules.json')
        with open(path, 'w') as f:
            json.dump(rules, f)

        changed = diagnosis.refingerprint(root, diagnosis.load_rules(path))

        after = stored(run_dir)
        self.assertEqual(sorted(changed), sorted(os.path.join(run_dir, evidence.DIR, n) for n in after))
        for name, d in after.items():
            self.assertEqual(d['rules'], v + 1)
            old = [f['fingerprint'] for f in before[name]['failures']]
            self.assertEqual(d['earlier'], [{'rules': v, 'fingerprints': old}])
            for f in d['failures']:
                self.assertIn('"code":"<code>"', f['fingerprint'])
                self.assertNotIn('INTERNAL_SERVER_ERROR', f['fingerprint'])
        self.assertEqual(diagnosis.refingerprint(root, diagnosis.load_rules(path)), [])  # the same version: nothing to do


def casebook_copy(case):
    """A copy of the repo's Casebook as the tests were written for: no entry proved fixed or reopened yet (the live
    Casebook's real proofs, from build-fix-1130 on, would move the scoreboard's counts), and none superseded."""
    folder = os.path.join(tempdir(case), 'casebook')
    shutil.copytree(casebook.FOLDER, folder)
    for name in os.listdir(folder):
        if name.endswith('.md'):
            path = os.path.join(folder, name)
            with open(path) as f:
                text = f.read()
            new = re.sub(r'(?m)^status: (proved fixed|reopened)$', 'status: fix in progress', text, count=1)
            new = re.sub(r'(?m)^superseded: .*\n', '', new, count=1)
            if new != text:
                with open(path, 'w') as f:
                    f.write(new)
    casebook.write_index(folder)
    return folder


class CasebookCopyTest(unittest.TestCase):
    def test_the_copy_leaves_no_file_open(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always', ResourceWarning)
            casebook_copy(self)
            gc.collect()
        self.assertEqual([str(w.message) for w in caught if w.category is ResourceWarning], [])


class RecordTest(unittest.TestCase):
    def test_a_proved_cause_gets_the_occurrence_and_a_failed_recipe_goes_into_ruled_out(self):
        root, run_dir = stored_check(self)
        diagnosis.diagnose_check(run_dir)
        book = casebook_copy(self)

        diagnosis.record(run_dir, book)

        entries, problems = casebook.load(book)
        self.assertEqual(casebook.problems(book), [])  # still the format, and the index was written again
        self.assertEqual(entries['unscramble-read-error']['seen'][-1], {
            'check': '2026-11-23T190950Z-grouped-219', 'title': 'The Witcher S01E01', 'play': 'evidence/01-219-witcher-read-error',
            'date': '2026-11-23', 'rules': diagnosis.load_rules()['version']})
        self.assertEqual(entries['unchecked-dead-season-pack']['seen'][-1]['play'], 'evidence/02-189-twilight-dead-pack')
        _, sections = casebook.read_entry(os.path.join(book, 'unscramble-read-error.md'))
        ruled = sections['Ruled out'].splitlines()[-1]
        self.assertTrue(ruled.startswith('- 2026-11-20, 2026-11-20T223814Z-baseline-189, The Twilight Zone S02E06 '
                                         '(evidence/02-189-twilight-dead-pack): matched'), ruled)
        self.assertIn('unscramble-read-error answered no (wanted yes)', ruled)
        _, sections = casebook.read_entry(os.path.join(book, 'unchecked-dead-season-pack.md'))
        self.assertEqual(sections['Ruled out'], 'Nothing tested and rejected yet.')  # proved here, ruled out nowhere

        diagnosis.record(run_dir, book)  # recording again adds nothing
        self.assertEqual(casebook.load(book)[0], entries)


class CommandTest(unittest.TestCase):
    def test_the_diagnose_command_says_one_line_per_failure_and_stores_the_answers(self):
        root, run_dir = stored_check(self, plays=(TWO_REFUSALS, INDEXER_DOWN))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = diagnosis.main(['diagnosis.py', 'diagnose', run_dir])
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().splitlines(), [
            f'01-218-witcher-two-refusals: The Witcher S01E01: {HHWEB}: {answers(READ_ERROR)[0]["says"]}',
            f'01-218-witcher-two-refusals: The Witcher S01E01: {SIC}: suspected: no-extension-file-passed (no confirming test)',
            '02-265-inception-indexer-down: Inception: new: no Casebook entry matches',
            '3 failures: 1 new, 2 matched, 1 proved, 2 unexplained'])
        self.assertEqual(len(json.loads(read(run_dir, diagnosis.STORED))['plays']), 2)

    def test_diagnosing_a_check_again_keeps_the_rest_of_its_summary(self):
        root, run_dir = stored_check(self, plays=(INDEXER_DOWN,))
        diagnosis.diagnose_check(run_dir)
        path = os.path.join(run_dir, diagnosis.STORED)
        summary = json.loads(read(run_dir, diagnosis.STORED))
        kept = {'fixes': [{'entry': 'x', 'ticket': '#1'}], 'drill': {'entry': 'x', 'repeated': True},
                'cases': [{'id': 'c', 'status': 'open', 'occurrences': 1, 'new': True}], 'scoreboard': {'n': 1}}
        with open(path, 'w') as f:
            json.dump(dict(summary, **kept), f)
        with contextlib.redirect_stdout(io.StringIO()):
            diagnosis.main(['diagnosis.py', 'diagnose', run_dir])
        again = json.loads(read(run_dir, diagnosis.STORED))
        self.assertEqual({k: again.get(k) for k in kept}, kept)
        self.assertEqual(again['plays'], summary['plays'])

    def test_one_evidence_folder_can_be_diagnosed_alone(self):
        root, run_dir = stored_check(self, plays=(INDEXER_DOWN,))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = diagnosis.main(['diagnosis.py', 'diagnose', os.path.join(run_dir, evidence.DIR, '01-265-inception-indexer-down')])
        self.assertEqual((code, out.getvalue()), (0, '01-265-inception-indexer-down: Inception: new: no Casebook entry matches\n'))

    def test_help_prints_the_use_and_does_nothing(self):  # #645: `record --help` wrote the Casebook index again
        for args in (['--help'], ['-h'], ['record', '--help'], ['record', '-h'], ['diagnose', '--help'],
                     ['refingerprint', '--help'], ['record', 'a-check-folder', '--help']):
            with self.subTest(args=args), mock.patch.object(diagnosis, 'record', return_value={}) as record, \
                    mock.patch.object(diagnosis, 'diagnose_again', side_effect=AssertionError('diagnosed')), \
                    mock.patch.object(diagnosis, 'refingerprint', return_value=[]) as stored, \
                    mock.patch.object(diagnosis.caselog, 'refingerprint', return_value=[]) as logs:
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    code = diagnosis.main(['diagnosis.py', *args])
                self.assertEqual((record.called, stored.called, logs.called), (False, False, False))
                self.assertEqual(code, 0)
                self.assertIn('diagnosis.py record <check folder>', out.getvalue())

    def test_a_mistyped_flag_or_folder_is_refused_and_nothing_is_done(self):  # #645: it was taken as an empty check
        missing = os.path.join(tempdir(self), 'no-such-check')
        for args in ([c, a] for c in ('record', 'diagnose', 'refingerprint') for a in ('--hlep', missing)):
            with self.subTest(args=args), mock.patch.object(diagnosis, 'record', return_value={}) as record, \
                    mock.patch.object(diagnosis, 'diagnose_again', side_effect=AssertionError('diagnosed')), \
                    mock.patch.object(diagnosis, 'refingerprint', return_value=[]) as stored, \
                    mock.patch.object(diagnosis.caselog, 'refingerprint', return_value=[]) as logs:
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    code = diagnosis.main(['diagnosis.py', *args])
                self.assertEqual((record.called, stored.called, logs.called), (False, False, False))
                self.assertEqual(code, 2)
                self.assertIn(f'No such folder: {args[1]}\n', err.getvalue())


class AfterACheckTest(unittest.TestCase):
    def test_a_check_with_a_failure_runs_diagnosis_by_itself_and_its_report_says_what_it_found(self):
        code, out, folder, world = run_failed_check(self)
        summary = json.loads(read(folder, diagnosis.STORED))
        [play] = summary['plays']
        self.assertEqual(play['evidence'], 'evidence/01-the-witcher-s01e01')
        [f] = play['failures']
        self.assertEqual(f['says'], answers(READ_ERROR)[0]['says'])
        self.assertTrue(os.path.exists(os.path.join(folder, play['evidence'], diagnosis.STORED)))
        report = read(folder, 'report.md')
        self.assertIn('## Diagnosis\n\n1 failure: 0 new, 1 matched, 1 proved, 0 unexplained; open Case logs: 0.\n\n'
                      f'- The Witcher S01E01: {HHWEB}: {f["says"]}.\n', report)

    def test_a_check_with_no_failure_diagnoses_nothing(self):
        cfg = check_cfg(self)
        code, out = run_check(cfg, CheckWorld())
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        self.assertFalse(os.path.exists(os.path.join(folder, diagnosis.STORED)))
        report = read(folder, 'report.md')
        self.assertIn('## Diagnosis\n\nNone: no play failed or regenerated; open Case logs: 0.\n\nClues: the confirming tests ran 0', report)
        self.assertIn('Fixes: ', report)  # the scoreboard after every check (spec #279)
        self.assertIn('Failures per check by cause (the last 10 checks with a failure):', report)

    def test_start_agent_skips_case_logs_already_paused_on_a_ticket(self):
        cases = tempdir(self)
        for cid, nxt in (('paused-case', {'do': 'ticket', 'what': 'waiting on #1174'}), ('active-case', None)):
            d = os.path.join(cases, cid)
            os.makedirs(d)
            with open(os.path.join(d, diagnosis.caselog.CASE), 'w', encoding='utf-8') as f:
                json.dump({'format': diagnosis.caselog.FORMAT, 'status': 'open',
                           'attempts': [{'by': 'agent', 't': '2026-12-20T10:00:00Z', 'next': nxt}]}, f)
        started = []
        summary = {
            'plays': [{'failures': [{'verdict': 'unexplained'}]}],
            'cases': [
                {'id': 'paused-case', 'status': diagnosis.caselog.OPEN, 'occurrences': 5, 'new': False},
                {'id': 'active-case', 'status': diagnosis.caselog.OPEN, 'occurrences': 1, 'new': True},
            ],
        }
        diagnosis._start_agent(summary, '/tmp/run', cases, lambda c, ids, r: started.append(ids) or 'gemini -p', None)
        self.assertEqual(started, [['active-case']])

        started.clear()
        summary_only_paused = {
            'plays': [{'failures': [{'verdict': 'unexplained'}]}],
            'cases': [{'id': 'paused-case', 'status': diagnosis.caselog.OPEN, 'occurrences': 5, 'new': False}],
        }
        diagnosis._start_agent(summary_only_paused, '/tmp/run', cases, lambda c, ids, r: started.append(ids) or 'gemini -p', None)
        self.assertEqual(started, [])


if __name__ == '__main__':
    unittest.main()

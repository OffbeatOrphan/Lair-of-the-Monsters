"""Tests for the quick check (#270, spec #268): the right-title match, one visit's outcome, the verdict and report.md, the
check's run through brainrun.quick_check_all (a fake world: HTTP, the indexer stand-in, Docker and the clock), its
preflight on fixture test copies, and the expected settings' `indexers[*]` rule.
    python3 -I -m unittest discover -s tools/brain -p 'test_quickcheck.py'
"""
import contextlib
import datetime
import io
import json
import os
import re
import unittest

from unittest import mock

import allowance
import brainreport as br
import brainrun
import common
import draw
import fixing
import pool
import quickcheck as qc
import retired
import searches
import starts
import testbed
from test_preflight import PLENTY, FakeWorld, make_cfg, run_command
from test_settings import SECRET, make_copies, put_limits, tempdir

HERE = os.path.dirname(os.path.abspath(__file__))
UTC = datetime.timezone.utc


def names():
    """The captured release names (fixtures/2026-11-24-release-names/), by a short key."""
    with open(os.path.join(HERE, 'fixtures', '2026-11-24-release-names', 'names.txt')) as f:
        lines = f.read().splitlines()
    keys = ['inside out 2', 'pushing daisies e09', 'avatar', 'spider-verse', 'hitcher', '7th time loop', 'space 1999 e04',
            'pushing daisies pack', 'avatar german', 'misanthrope e02', 'chernobyl 1x02', 'chernobyl s01.e02', 'got 2011 s02e03',
            'breaking bad 1x01', 'squid game challenge', 'witcher blood origin', 'guardians imax', 'thief german', 'witcher sonarr',
            'reacher tv', 'inception cobol job', 'oppenheimer real story', 'avatar pandoras box', 'deadpool german', 'witcher us',
            'utopia uk', 'utopia au pack', 'got complete', 'akira special edition']
    return dict(zip(keys, lines))


def shared_release_names():
    """The shared release-name table (tests/fixtures/release-names/table.tsv, #282): one dict per row."""
    head, *lines = read(HERE, '..', '..', 'tests', 'fixtures', 'release-names', 'table.tsv').rstrip('\n').split('\n')
    return [dict(zip(head.split('\t'), line.split('\t'))) for line in lines]


def read(*parts):
    with open(os.path.join(*parts)) as f:
        return f.read()


def step_lines_of(folder, name):
    """KaijuFlow's step lines in one captured log (fixtures/<folder>/<name>)."""
    with open(os.path.join(HERE, 'fixtures', folder, name)) as f:
        return br.parse_step_lines(f.read())


def step_lines(name):
    """KaijuFlow's step lines of one captured Best press (fixtures/2026-11-23-step-lines/)."""
    return step_lines_of('2026-11-23-step-lines', name)


def parity_film(tag):
    """The title a captured Best press played (its releases are `KaijuFlow.PlayTime.<tag>.2026...`)."""
    return ['movie', 'tt1000010', f'KaijuFlow PlayTime {tag}', 'popular-film', '2026-03-01']


FILM = parity_film('log-ok')


class RightTitleTest(unittest.TestCase):
    """quickcheck.right_title on release names NinjaCentral really sent."""

    def setUp(self):
        self.n = names()

    def ok(self, release, title, other=()):
        return qc.right_title(self.n[release], title, other)

    def test_a_film_with_its_name_and_year_is_right(self):
        self.assertEqual(self.ok('avatar', ['movie', 'tt0499549', 'Avatar', 'popular-film', '2009-12-15']), (True, ''))
        self.assertEqual(self.ok('spider-verse', ['movie', 'tt9362722', 'Spider-Man: Across the Spider-Verse', 'popular-film',
                                                  '2023-05-31']), (True, ''))
        self.assertEqual(self.ok('hitcher', ['movie', 'tt0091209', 'The Hitcher', 'rare-film', '1986-02-21']), (True, ''))

    def test_a_year_one_off_is_right_but_further_is_the_wrong_film(self):
        self.assertTrue(self.ok('avatar', ['movie', 'tt0499549', 'Avatar', 'popular-film', '2010-01-01'])[0])
        self.assertEqual(self.ok('avatar', ['movie', 'tt0499549', 'Avatar', 'popular-film', '2012-05-01']),
                         (False, 'its year is 2009, not 2012'))

    def test_a_number_between_a_films_name_and_its_year_is_another_film(self):
        ok, why = self.ok('inside out 2', ['movie', 'tt2096673', 'Inside Out', 'popular-film', '2015-06-17'])
        self.assertEqual((ok, why), (False, 'the name "Inside Out" is not followed by a year (2015 wanted)'))  # the sequel

    def test_editions_languages_and_video_tags_may_stand_between_a_films_name_and_its_year(self):
        self.assertEqual(self.ok('guardians imax', ['movie', 'tt6791350', 'Guardians of the Galaxy Vol. 3', 'popular-film',
                                                    '2023-05-03']), (True, ''))  # IMAX and 1080p before the year
        self.assertEqual(self.ok('deadpool german', ['movie', 'tt6263850', 'Deadpool & Wolverine', 'popular-film', '2024-07-24']),
                         (True, ''))
        self.assertEqual(self.ok('akira special edition', ['movie', 'tt0094625', 'Akira', 'anime', '1988-07-16']), (True, ''))

    def test_every_allowed_tag_was_seen_in_a_real_release_of_the_right_film(self):
        rows = [line.split('\t') for line in read(HERE, 'fixtures', '2026-11-24-release-names', 'film-tags.tsv').splitlines()]
        seen = set()
        for label, year, other, release in rows:
            title = ['movie', 'tt1', label, 'popular-film', f'{year}-06-01']
            self.assertEqual(qc.right_title(release, title, [other] if other else []), (True, ''), release)
            rel, gap = qc.words(release), qc._gaps(release)
            for n in [other or label]:  # the name it fits through
                for _, j in qc._places(rel, qc.words(n), gap):
                    seen |= set(rel[j:next((k for k in range(j, len(rel)) if qc._year(rel[k])), j)])
        self.assertEqual(seen - {'1080p', '2160p', '720p', '4k'}, qc.FILM_TAGS)

    def test_a_longer_film_around_the_name_is_another_film(self):
        for key, label, date in (('inception cobol job', 'Inception', '2010-07-15'), ('oppenheimer real story', 'Oppenheimer', '2023-07-19'),
                                 ('avatar pandoras box', 'Avatar', '2009-12-15')):
            ok, why = self.ok(key, ['movie', 'tt1', label, 'popular-film', date])
            self.assertEqual((ok, why), (False, f'the name "{label}" is not followed by a year ({date[:4]} wanted)'), key)

    def test_a_title_in_another_language_fits_through_another_name_of_it(self):
        title = ['movie', 'tt0499549', 'Avatar', 'popular-film', '2009-12-15']
        self.assertEqual(self.ok('avatar german', title), (False, 'the name "Avatar" is not followed by a year (2009 wanted)'))
        self.assertEqual(self.ok('avatar german', title, ['Avatar: Aufbruch nach Pandora']), (True, ''))
        thief = ['movie', 'tt0083190', 'Thief', 'rare-film', '1981-03-27']
        self.assertFalse(self.ok('thief german', thief)[0])
        self.assertEqual(self.ok('thief german', thief, ['Der Einzelgänger']), (True, ''))  # released as Einzelgaenger
        ok, why = self.ok('spider-verse', ['movie', 'tt0145487', 'Spider-Man', 'popular-film', '2002-05-01'])
        self.assertFalse(ok)

    def test_a_longer_show_around_the_name_is_another_show(self):
        ok, why = self.ok('squid game challenge', ['series', 'tt10919420:1:1', 'Squid Game S01E01', 'popular-episode', '2021-09-17'])
        self.assertEqual((ok, why), (False, 'the name "Squid Game" is not followed by a season or episode'))
        self.assertFalse(self.ok('witcher blood origin', ['series', 'tt5180504:1:1', 'The Witcher S01E01', 'popular-episode',
                                                          '2019-12-20'])[0])

    def test_a_show_tag_year_or_tvdb_number_may_stand_before_the_episode(self):
        witcher = ['series', 'tt5180504:1:1', 'The Witcher S01E01', 'popular-episode', '2019-12-20']
        self.assertEqual(self.ok('witcher sonarr', witcher), (True, ''))  # The Witcher (2019) (362696) - S01E01
        self.assertEqual(self.ok('reacher tv', ['series', 'tt9288030:1:1', 'Reacher S01E01', 'popular-episode', '2022-02-04']),
                         (True, ''))
        self.assertEqual(self.ok('witcher us', witcher), (True, ''))
        utopia = ['series', 'tt2384811:1:1', 'Utopia S01E01', 'popular-episode', '2013-01-15']
        self.assertEqual(self.ok('utopia uk', utopia), (True, ''))
        self.assertEqual(self.ok('utopia au pack', utopia), (True, ''))
        self.assertEqual(self.ok('got complete', ['series', 'tt0944947:2:3', 'Game of Thrones S02E03', 'popular-episode',
                                                  '2012-04-15']), (True, ''))

    def test_a_release_without_the_name_is_the_wrong_title(self):
        ok, why = self.ok('hitcher', ['movie', 'tt0499549', 'Avatar', 'popular-film', '2009-12-15'])
        self.assertEqual((ok, why), (False, 'the name "Avatar" is not in it'))

    def test_another_name_of_the_title_counts(self):
        title = ['movie', 'tt0499549', 'Avatar: Aufbruch nach Pandora', 'foreign', '2009-12-15']
        self.assertFalse(self.ok('avatar', title)[0])
        self.assertEqual(self.ok('avatar', title, ['Avatar']), (True, ''))

    def test_an_episode_needs_its_show_and_its_episode(self):
        self.assertEqual(self.ok('pushing daisies e09', ['series', 'tt0925266:1:9', 'Pushing Daisies S01E09', 'rare-episode',
                                                         '2008-12-03']), (True, ''))
        ok, why = self.ok('pushing daisies e09', ['series', 'tt0925266:1:8', 'Pushing Daisies S01E08', 'rare-episode', '2008-11-26'])
        self.assertEqual((ok, why), (False, 'it is S01E09, not S01E08'))
        self.assertTrue(self.ok('misanthrope e02', ['series', 'tt1:1:2', 'A Misanthrope Teaches a Class for Demi-Humans S01E02',
                                                    'anime', '2025-01-13'])[0])

    def test_a_show_whose_name_holds_a_year(self):
        self.assertEqual(self.ok('space 1999 e04', ['series', 'tt0072564:1:4', 'Space: 1999 S01E04', 'rare-episode', '1975-09-25']),
                         (True, ''))

    def test_a_season_pack_of_the_right_season_is_right_and_of_another_is_wrong(self):
        self.assertTrue(self.ok('pushing daisies pack', ['series', 'tt0925266:1:3', 'Pushing Daisies S01E03', 'rare-episode',
                                                         '2007-10-17'])[0])
        ok, why = self.ok('pushing daisies pack', ['series', 'tt0925266:2:3', 'Pushing Daisies S02E03', 'rare-episode', '2008-10-15'])
        self.assertEqual((ok, why), (False, 'it is a pack of season 1, not season 2'))

    def test_other_episode_markers_as_released(self):
        chernobyl = ['series', 'tt7366338:1:2', 'Chernobyl S01E02', 'popular-episode', '2019-05-13']
        self.assertEqual(self.ok('chernobyl 1x02', chernobyl), (True, ''))
        self.assertEqual(self.ok('chernobyl s01.e02', chernobyl), (True, ''))
        self.assertEqual(self.ok('chernobyl s01.e02', chernobyl[:1] + ['tt7366338:1:5', 'Chernobyl S01E05'] + chernobyl[3:]),
                         (False, 'it is S01E02, not S01E05'))  # S01.E02 is an episode, not a pack of season 1
        self.assertEqual(self.ok('got 2011 s02e03', ['series', 'tt0944947:2:3', 'Game of Thrones S02E03', 'popular-episode',
                                                     '2012-04-15']), (True, ''))  # a year between the name and the episode
        self.assertEqual(self.ok('breaking bad 1x01', ['series', 'tt0903747:1:1', 'Breaking Bad S01E01', 'popular-episode',
                                                       '2008-01-20']), (True, ''))
        self.assertEqual(self.ok('7th time loop', ['series', 'tt1:1:1', '7th Time Loop: The Villainess Enjoys a Carefree Life '
                                                   'Married to Her Worst Enemy! S01E01', 'anime', '2024-01-07']),
                         (False, 'the name "7th Time Loop: The Villainess Enjoys a Carefree Life Married to Her Worst Enemy!" is not in it'))
        self.assertTrue(self.ok('7th time loop', ['series', 'tt1:1:1', '7th Time Loop S01E01', 'anime', '2024-01-07'])[0])

    def test_every_row_of_the_shared_release_name_table_gets_its_strict_answer(self):
        """The table KaijuFlow's Search Flow tests read too (tests/unit/search-flow.test.ts), so the two copies of the
        rule give the same answers: `strict` is `pass` or the why."""
        rows = shared_release_names()
        self.assertGreaterEqual(len(rows), 60)
        for row in rows:
            title = [row['type'], 'tt1', row['label'], 'shared-table', row['date']]
            ok, why = qc.right_title(row['release'], title, row['other'].split('|') if row['other'] else [])
            self.assertEqual('pass' if ok else why, row['strict'], f"{row['release']} as {row['label']}")

    def test_episode_markers_no_recording_holds(self):
        """Invented names: no release in the recordings uses these markers."""
        title = ['series', 'tt1:3:7', 'Some Show S03E07', 'popular-episode', '2024-05-01']
        for release, right in (('Some.Show.S03E06-E08.1080p.WEB', True), ('Some.Show.S03E06E07.1080p', True),
                               ('Some.Show.S03E06E08.1080p', False), ('Some.Show.S03E05E06-E08.1080p', True),
                               ('Some.Show.S01-S04.COMPLETE.1080p', True), ('Some.Show.Season.3.1080p', True),
                               ('Some.Show.1080p.WEB', False)):
            self.assertEqual(qc.right_title(release, title)[0], right, release)

    def test_an_episode_written_with_no_e(self):
        """S0407 is S04E07 and S01071 is S01E71, only where no episode is written plainly; the same names as the app's
        copy is tested on (tests/unit/search-flow.test.ts)."""
        for release, season, episode, right in (
                ('The.Wire.S0407.1080p.BluRay.DD5.1.x264-CtrlHD', 4, 7, True), ('The.Wire.S0407.mkv', 4, 7, True),
                ('the wire s01071 720p', 1, 71, True), ('The.Wire.S0407.mkv', 4, 8, False),
                ('The.Wire.S01071.mkv', 10, 71, False), ('The.Wire.S04E08.S0407.mkv', 4, 7, False),
                ('The.Wire.4x08.S0407.mkv', 4, 7, False), ('The.Wire.S2024.1080p.mkv', 20, 24, False),
                ('The.Wire.S1987.1080p.mkv', 19, 87, False), ('The.Wire.S040712.mkv', 4, 7, False),
                ('The.Wire.S1080p.mkv', 10, 80, False), ('The.Wire.XS0407.mkv', 4, 7, False),
                ('The.Wire.S04.1080p-S1234', 4, 7, True)):
            title = ['series', 'tt1:1:1', f'The Wire S{season:02d}E{episode:02d}', 'popular-episode', '2006-10-22']
            self.assertEqual(qc.right_title(release, title)[0], right, f'{release} as {title[2]}')

    def test_a_daily_show_is_known_by_its_air_date(self):
        """Invented names: no daily show is in the recordings."""
        title = ['series', 'tt3697842:2026:45', 'Late Night Talk S2026E45', 'daily', '2026-11-20']
        self.assertTrue(qc.right_title('Late.Night.Talk.2026.11.20.Guest.Name.1080p.WEB.h264', title)[0])
        self.assertFalse(qc.right_title('Late.Night.Talk.2026.11.19.Guest.Name.1080p.WEB.h264', title)[0])


class GarbledNameTest(unittest.TestCase):
    """A release name in other letters than the title's (#776): written plain, with accents, or mis-decoded (its UTF-8
    read as Windows-1252 or Latin-1, then maybe stripped of accents) still names the right title."""

    def test_the_full_checks_kurulus_osman_played_the_right_title(self):
        # 2026-12-09T073005Z-full-check: KuruluAY.Osman.S06E30 was failed as the wrong title
        visit = json.loads(read(HERE, 'fixtures', '2026-12-09-kurulus-osman', 'visit.json'))
        o = qc.judge(visit, names=lambda: ['Founder: Osman', 'Establishment: Osman'])
        self.assertEqual((o['outcome'], o['why'], o['release']),
                         ('played', '', 'KuruluAY.Osman.S06E30.1080p.ATR.WEB-DL.AAC2.0.H.264-AJ'))

    def test_a_name_in_other_letters_than_latin_does_not_fit_by_its_garble(self):
        # TMDB's other names may be Hebrew, Arabic, Cyrillic or Japanese: mis-decoded and made plain they are a letter
        # or two (שטיסל as `oe`), which another release can hold
        self.assertFalse(qc.right_title('Oe.S01E01.1080p.WEB', ['series', 'tt1', 'Shtisel S01E01', 'k', '2013-06-30'],
                                        ['שטיסל'])[0])
        self.assertFalse(qc.right_title('Uuo.2019.1080p.WEB', ['movie', 'tt1', 'Heart', 'k', '2019-01-01'], ['قلب'])[0])

    def test_a_sequel_holding_a_titles_spelt_out_name_is_read_by_it_and_is_still_another_title(self):
        # the table's `another title` rows the ø-as-oe, å-as-aa spelling reaches (#777); the app's test holds the same
        for release, name, date in [('Boerning.2.2016.NORWEGIAN.1080p.BluRay.x264', 'Børning', '2014-08-15'),
                                    ('Doed.Snoe.2.2014.NORWEGIAN.1080p.BluRay.x264', 'Død snø', '2009-01-09'),
                                    ('Min.Soesters.Boern.i.Sneen.2002.DANISH.720p.WEB-DL', 'Min søsters børn', '2001-10-05'),
                                    ('Aasa-Nisse.paa.semester.1953.SWEDISH.720p.WEB-DL', 'Åsa-Nisse', '1949-12-26')]:
            self.assertEqual(qc.right_title(release, ['movie', 'tt1', name, 'k', date]),
                             (False, f'the name "{name}" is not followed by a year ({date[:4]} wanted)'))

    def test_every_row_of_the_shared_name_spellings_table(self):
        # tests/fixtures/name-spellings/table.tsv: clean, accented, plain, garbled and another title, in many languages
        head, *lines = read(HERE, '..', '..', 'tests', 'fixtures', 'name-spellings', 'table.tsv').rstrip('\n').split('\n')
        rows = [dict(zip(head.split('\t'), line.split('\t'))) for line in lines]
        self.assertEqual({r['language'] for r in rows}, {'Turkish', 'German', 'French', 'Spanish', 'Polish', 'Czech', 'Nordic',
                                                         'Japanese', 'Russian', 'Danish', 'Norwegian', 'Romanian', 'Swedish',
                                                         'Korean', 'Greek'})  # #776's, #777's and #1212's
        for r in rows:
            with self.subTest(language=r['language'], form=r['form'], release=r['release'], label=r['label']):
                ok, why = qc.right_title(r['release'], [r['type'], 'tt1', r['label'], 'kind', r['date']])
                self.assertEqual('yes' if ok else 'no', r['right'], why)

    def test_mixed_script_leftovers_do_not_pass_right_number_proof_names_or_judge(self):
        # #1212: leftover-only matches from mixed-script names fail right_number, proof_names_fitting, and judge;
        # full verbatim mixed-script names still pass.
        import clues
        ep_title = ['series', 'tt1:1:5', 'Pirate King S01E05', 'anime', '2020-01-01']
        numbers = [{'names': ['ONE PIECE ワンピース'], 'episode': 5}]
        self.assertFalse(qc.right_number('[Group] One Piece - 05 (1080p)', ep_title, numbers))
        self.assertTrue(qc.right_number('[Group] ONE PIECE ワンピース - 05 (1080p)', ep_title, numbers))

        cars3 = ['movie', 'tt3606752', 'Cars 3', 'popular-film', '2017-06-16']
        held = [{'step': 'search', 'other_names': [{'name': '카3: 새로운 도전', 'from': 'tvdb', 'ask': 'proof'}]}]
        self.assertEqual(clues.proof_names_fitting('3.2017.HDRip.XviD.AC3-EVO', cars3, held), ([], []))
        self.assertEqual(clues.proof_names_fitting('카3.새로운.도전.2017.1080p.BluRay.x264-GRP', cars3, held),
                         (['카3: 새로운 도전'], []))

        aq2 = ['movie', 'tt9663764', 'Aquaman and the Lost Kingdom', 'popular-film', '2023-12-20']
        aq_held = [{'step': 'search', 'other_names': [{'name': 'Aquaman: Το Χαμένο Βασίλειο', 'from': 'tvdb', 'ask': 'proof'}]}]
        self.assertEqual(clues.proof_names_fitting('Aquaman.2023.1080p.WEB-DL.H264-GRP', aq2, aq_held), ([], []))
        self.assertEqual(clues.proof_names_fitting('Aquaman.Το.Χαμένο.Βασίλειο.2023.1080p.WEB-DL.H264-GRP', aq2, aq_held),
                         (['Aquaman: Το Χαμένο Βασίλειο'], []))

        # A short mixed-script franchise prefix still falls under `franchise` when a longer mixed-script title is held
        red = ['movie', 'tt16183464', 'One Piece Film Red', 'anime', '2022-08-06']
        red_held = [{'step': 'search', 'other_names': [
            {'name': 'ONE PIECE ワンピース', 'from': 'tvdb', 'ask': 'proof'},
            {'name': 'ONE PIECE ワンピース FILM RED', 'from': 'tvdb', 'ask': 'proof'},
        ]}]
        self.assertEqual(clues.proof_names_fitting('ONE.PIECE.ワンピース.2022.1080p.WEB-DL-GRP', red, red_held),
                         ([], ['ONE PIECE ワンピース']))

        zero_ad = ['movie', 'tt34491649', 'Zero A.D.: The Birth of Christ', 'popular-film', '2026-04-03']
        visit = {'title': zero_ad, 'list_status': 200, 'list_s': 1.0, 'sources': 1, 'best': True,
                 'play': {'plays': True, 'first_byte_s': 2.0},
                 'steps': [{'step': 'played', 'title': 'A.D.2026.1080p.VOSTFR.CAM.x264-FS'}]}
        o = qc.judge(visit, names=lambda: ['제로 A.D.: 새로운 시대'])
        self.assertEqual(o['outcome'], qc.FAIL)
        full_visit = dict(visit, steps=[{'step': 'played', 'title': '제로.A.D.새로운.시대.2026.1080p.WEB-DL.H264-GRP'}])
        self.assertEqual(qc.judge(full_visit, names=lambda: ['제로 A.D.: 새로운 시대'])['outcome'], qc.PLAYED)

        # Yearless maybe film fallback (clues.release_of) must also reject leftover-only mixed-script titles/names
        aq_greek = ['movie', 'tt9663764', 'Aquaman: Το Χαμένο Βασίλειο', 'popular-film', '2023-12-20']
        maybe_aq = dict(visit, title=aq_greek, steps=[{'step': 'played', 'title': 'Aquaman.1080p.WEB-DL-GRP', 'flow': 'maybe'}])
        self.assertEqual(qc.judge(maybe_aq)['outcome'], qc.FAIL)
        full_maybe_aq = dict(visit, title=aq_greek,
                             steps=[{'step': 'played', 'title': 'Aquaman.Το.Χαμένο.Βασίλειο.1080p.WEB-DL-GRP', 'flow': 'maybe'}])
        self.assertEqual(qc.judge(full_maybe_aq)['outcome'], qc.PLAYED)

        cars_part2 = dict(visit, title=cars3,
                          steps=[{'step': 'played', 'title': 'Cars.3.Part2.1080p.WEB-DL-GRP', 'flow': 'maybe'}])
        self.assertEqual(qc.judge(cars_part2, names=lambda: ['カーズ3 Part2'])['outcome'], qc.FAIL)


class TmdbNamesTest(unittest.TestCase):
    def test_a_films_other_names_from_tmdbs_real_answers(self):
        answers = json.loads(read(HERE, 'fixtures', '2026-11-24-release-names', 'tmdb-amelie.json'))
        found = qc.tmdb_names(lambda path: tuple(answers.get(path, [404, None])), ['movie', 'tt0211915', 'Amélie', 'foreign', '2001-04-25'])
        self.assertEqual(found[:2], ['Amélie', "Le Fabuleux Destin d'Amélie Poulain"])
        self.assertIn('The Fabulous Destiny of Amelie Poulain', found)
        release = 'Le.Fabuleux.Destin.dAmelie.Poulain.2001.1080p.BluRay.x264-GRP'  # the French name, its apostrophe dropped
        title = ['movie', 'tt0211915', 'Amélie', 'foreign', '2001-04-25']
        self.assertEqual(qc.right_title(release, title), (False, 'the name "Amélie" is not in it'))
        self.assertEqual(qc.right_title(release, title, found), (True, ''))

    def test_an_episode_is_looked_up_by_its_show_in_tmdbs_real_answers(self):
        answers = json.loads(read(HERE, 'fixtures', '2026-11-24-release-names', 'tmdb-breaking-bad.json'))
        asked = []

        def get(path):
            asked.append(path)
            return tuple(answers.get(path, [404, None]))
        found = qc.tmdb_names(get, ['series', 'tt0903747:1:1', 'Breaking Bad S01E01', 'popular-episode', '2008-01-20'])
        self.assertEqual(found[0], 'Breaking Bad')
        self.assertIn('Breaking Bad: A Química do Mal', found)
        self.assertEqual(asked, ['/find/tt0903747?external_source=imdb_id', '/tv/1396/alternative_titles'])

    def test_a_title_tmdb_does_not_know_has_no_other_names(self):
        self.assertEqual(qc.tmdb_names(lambda path: (200, {'movie_results': [], 'tv_results': []}),
                                       ['movie', 'tt9', 'X', 'popular-film', '2000-01-01']), [])

    def test_a_tmdb_that_does_not_answer_raises_so_the_fail_says_so(self):
        for status in (429, 500):
            with self.assertRaisesRegex(pool.TmdbError, f'TMDB answered HTTP {status}'):
                qc.tmdb_names(lambda path: (status, None), ['movie', 'tt9', 'X', 'popular-film', '2000-01-01'])


def visit(title=FILM, steps=(), sources=3, best=True, plays=True, first_byte=4.0, list_s=2.0, status=200, note=None):
    play = {'plays': plays, 'first_byte_s': first_byte, 'note': None if plays else 'failure video'} if best else None
    return {'title': list(title), 'list_status': status, 'list_s': list_s, 'sources': sources, 'best': best, 'play': play,
            'steps': list(steps), 'note': note}


class JudgeTest(unittest.TestCase):
    """quickcheck.judge on the step lines KaijuFlow really writes (the captured Best presses)."""

    def test_best_plays_the_first_healthy_source_and_the_dead_one_is_no_regeneration(self):
        o = qc.judge(visit(steps=step_lines('kaijuflow-best-dead-first.txt')))
        self.assertEqual((o['outcome'], o['release'], o['regenerations'], o['check_misses'], o['title_to_video'], o['slow']),
                         ('played', 'KaijuFlow.PlayTime.log-ok.2026.2160p.WEB-DL.H265-GRP', 0, [], 6.0, False))
        self.assertEqual([(c['release'].split('.')[2], c['status']) for c in o['checked']],
                         [('log-ok', 'verified'), ('log-dead', 'blocked'), ('log-backup', 'verified')])

    def test_a_source_altmount_refused_after_its_check_is_a_check_miss_and_a_regeneration_that_ended_in_video(self):
        o = qc.judge(visit(title=parity_film('hsr-ok'), steps=step_lines('kaijuflow-head-start-refused-first.txt')))
        self.assertEqual((o['outcome'], o['regenerations'], o['video']), ('played', 1, True))
        self.assertEqual(o['check_misses'], [{'release': 'KaijuFlow.PlayTime.hsr-refused.2026.2160p.WEB-DL.H265-GRP',
                                              'reason': 'AltMount could not process the Source: {"error":"NZB processing failed"}'}])

    def test_no_video_after_a_source_passed_its_check_is_a_fail_with_one_check_miss_per_release(self):
        o = qc.judge(visit(sources=1, plays=False, steps=step_lines('kaijuflow-best-first-byte-failed.txt')))
        self.assertEqual(o['outcome'], 'fail')
        self.assertEqual(o['why'], 'no video (failure video); the Yamata Reactor refused KaijuFlow.PlayTime.fbf-400.2026.2160p.WEB-DL.H265-GRP: '
                                   'First byte failed (status 400); the Source is kept')
        self.assertEqual((o['regenerations'], len(o['check_misses'])), (1, 1))  # the Head start and the press both tried it

    def test_the_wrong_title_is_a_fail_even_with_video(self):
        title = ['movie', 'tt2096673', 'Inside Out', 'popular-film', '2015-06-17']
        steps = [{'step': 'played', 'title': names()['inside out 2'], 't': '2026-11-24T10:00:05.000Z'}]
        o = qc.judge(visit(title=title, steps=steps), names=lambda: ['Alles steht Kopf'])
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn('the wrong title played: Inside.Out.2.2024', o['why'])
        self.assertIn('is not followed by a year (2015 wanted)', o['why'])

    def test_a_wrong_title_after_60_s_is_a_fail_not_a_slow_play(self):
        title = ['movie', 'tt2096673', 'Inside Out', 'popular-film', '2015-06-17']
        steps = [{'step': 'played', 'title': names()['inside out 2']}]
        o = qc.judge(visit(title=title, steps=steps, first_byte=75.0), names=lambda: [])
        self.assertEqual((o['outcome'], o['slow']), ('fail', False))

    def test_tmdb_that_cannot_be_read_is_named_in_the_fail(self):
        title = ['movie', 'tt0499549', 'Avatar: Aufbruch nach Pandora', 'foreign', '2009-12-15']
        o = qc.judge(visit(title=title, steps=[{'step': 'played', 'title': names()['avatar']}]), names=lambda: None)
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn("TMDB's other names of the title could not be read", o['why'])

    def test_other_names_are_asked_for_only_when_the_name_is_missing(self):
        asked = []
        title = ['movie', 'tt0499549', 'Avatar: Aufbruch nach Pandora', 'foreign', '2009-12-15']
        steps = [{'step': 'played', 'title': names()['avatar']}]
        o = qc.judge(visit(title=title, steps=steps), names=lambda: asked.append(1) or ['Avatar'])
        self.assertEqual((o['outcome'], asked), ('played', [1]))
        qc.judge(visit(steps=step_lines('kaijuflow-best-dead-first.txt')), names=lambda: asked.append(2) or [])
        self.assertEqual(asked, [1])

    def test_video_without_a_played_line_cannot_be_told_right_and_is_a_fail(self):
        o = qc.judge(visit(steps=[]))
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn('names no release played', o['why'])

    def test_video_after_60_s_is_a_slow_play_not_a_fail(self):
        o = qc.judge(visit(first_byte=61.5, steps=step_lines('kaijuflow-best-dead-first.txt')))
        self.assertEqual((o['outcome'], o['slow'], o['title_to_video']), ('played', True, 63.5))
        self.assertFalse(qc.judge(visit(first_byte=60.0, steps=step_lines('kaijuflow-best-dead-first.txt')))['slow'])

    def test_nothing_to_play_needs_every_source_said_no(self):
        counted = qc.judge(visit(sources=0, best=False, steps=[{'step': 'list_filter', 'results': 12, 'kept': 0}]))
        self.assertEqual((counted['outcome'], counted['why']),
                         ('nothing to play', "the list held no Source: Codename: Kaiju's search kept 12 Sources and its filters kept none"))
        dead = [{'step': 'play_check', 'title': f'Rel.{i}.2026', 'ok': False, 'status': 'blocked'} for i in range(3)]
        o = qc.judge(visit(sources=3, plays=False, steps=dead))
        self.assertEqual((o['outcome'], o['why']), ('nothing to play', 'every Source Codename: Kaiju looked at failed its check (3 of 3)'))
        o = qc.judge(visit(sources=5, plays=False, steps=dead))  # two Sources never reached: not shown that none would play
        self.assertEqual((o['outcome'], o['why']), ('fail', 'no video (failure video), and only 3 of 5 Sources were checked'))

    def test_an_empty_list_is_nothing_to_play_indexers_down_only_when_every_switched_on_indexer_failed(self):
        lines = step_lines_of('2026-11-24-step-lines', 'kaijuflow-indexer-down-empty-list.txt')  # NinjaCentral did not answer
        kept = qc.visit_steps(lines, 'tt1375666', '2026-11-24T06:00:46.348Z')
        self.assertEqual([s['step'] for s in kept], ['indexer_page', 'list_filter', 'list'])
        inception = ['movie', 'tt1375666', 'Inception', 'popular-film', '2010-07-15']
        o = qc.judge(visit(title=inception, sources=0, best=False, steps=kept), indexers=['ninjacentral'])
        self.assertEqual((o['outcome'], o['why']),
                         ('nothing to play', 'indexers down: no switched-on indexer answered its search (NinjaCentral)'))
        # DrunkenSlug switched on too and answered (its real page line of the 2026-11-24 quick check): judged on the list
        drunkenslug = dict(next(s for s in real_steps() if s['step'] == 'indexer_page' and s['source'] == 'DrunkenSlug'),
                           ref='tt1375666', t='2026-11-24T06:00:46.900Z')
        o = qc.judge(visit(title=inception, sources=0, best=False, steps=[drunkenslug, *kept]),
                     indexers=['drunkenslug', 'ninjacentral'])
        self.assertEqual((o['outcome'], o['why']),
                         ('nothing to play', "the list held no Source: Codename: Kaiju's search kept 0 Sources and its filters kept none; "
                                             'NinjaCentral did not answer its search'))
        o = qc.judge(visit(title=inception, sources=0, best=False, steps=[drunkenslug, *kept]),
                     indexers=['drunkenslug', 'ninjacentral', 'nzbgeek'])  # one more switched on and never asked: down too
        self.assertIn('NinjaCentral and nzbgeek did not answer its search', o['why'])
        o = qc.judge(visit(title=inception, sources=0, best=False, steps=kept))  # no switched-on list: the indexers its lines name
        self.assertEqual(o['outcome'], 'nothing to play')
        self.assertIn('indexers down', o['why'])

    def test_an_empty_list_is_a_fail_when_it_is_not_shown_that_nothing_would_play(self):
        lines = step_lines_of('2026-11-24-step-lines', 'kaijuflow-indexer-down-empty-list.txt')
        kept = qc.visit_steps(lines, 'tt1375666', '2026-11-24T06:00:46.348Z')
        answered = [dict(kept[0], ok=True), kept[1]]
        o = qc.judge(visit(sources=0, best=False, steps=answered), indexers=['ninjacentral'])
        self.assertEqual((o['outcome'], o['why']),
                         ('nothing to play', "the list held no Source: Codename: Kaiju's search kept 0 Sources and its filters kept none"))
        o = qc.judge(visit(sources=0, best=False, steps=answered[:1]), indexers=['ninjacentral'])  # no list_filter line
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn('no list_filter line', o['why'])

    def test_visit_steps_drops_earlier_concurrent_films_played_heartbeat(self):
        # Scene 1: long film's play_check happened before second film's `since`, but its periodic `played`
        # heartbeat (ref None) repeats inside second film's window.
        steps = [
            {'step': 'play_check', 'ref': 'tt1757678', 'title': 'Avatar.Fire.And.Ash.2025.REMUX', 'ok': True, 't': '2026-12-19T05:41:52.349Z'},
            {'step': 'played', 'title': 'Avatar.Fire.And.Ash.2025.REMUX', 'ok': True, 't': '2026-12-19T05:41:54.639Z'},
            {'step': 'played', 'title': 'Avatar.Fire.And.Ash.2025.REMUX', 'ok': True, 't': '2026-12-19T05:43:24.689Z'},
            {'step': 'play_check', 'ref': 'tt6723592', 'title': 'Tenet.2020.REMUX', 'ok': True, 't': '2026-12-19T05:43:31.971Z'},
            {'step': 'played', 'title': 'Tenet.2020.REMUX', 'ok': True, 't': '2026-12-19T05:43:42.983Z'},
            {'step': 'played', 'title': 'Avatar.Fire.And.Ash.2025.REMUX', 'ok': True, 't': '2026-12-19T05:43:43.286Z'},
        ]
        kept = qc.visit_steps(steps, 'tt6723592', '2026-12-19T05:43:24.000Z')
        self.assertEqual([s['title'] for s in kept if s['step'] == 'played'], ['Tenet.2020.REMUX'])

    def test_judge_picks_matching_played_line_when_concurrent_films_overlap(self):
        # Even if an earlier concurrent film's play_check was outside `docker logs --since`, judge matches the title.
        steps = [
            {'step': 'played', 'title': 'Fjord.2026.2160p.WEB-DL-Kitsune', 'ok': True},
            {'step': 'played', 'title': 'Demon.Slayer.Kimetsu.no.Yaiba.Infinity.Castle.I.2025.2160p-BiOMA', 'ok': True},
            {'step': 'played', 'title': 'The.Mandalorian.and.Grogu.2026.2160p.REMUX-ADDICTION', 'ok': True},
        ]
        mando = ['movie', 'tt30825738', 'The Mandalorian and Grogu', 'popular-film', '2026-05-22']
        o = qc.judge(visit(title=mando, steps=steps))
        self.assertEqual(o['outcome'], qc.PLAYED)
        self.assertEqual(o['release'], 'The.Mandalorian.and.Grogu.2026.2160p.REMUX-ADDICTION')

    def test_a_list_that_did_not_come_or_has_no_best_entry_is_a_fail(self):
        o = qc.judge(visit(status=None, sources=0, best=False, note='timed out'))
        self.assertEqual((o['outcome'], o['why']), ('fail', "Codename: Kaiju's list did not come: timed out"))
        o = qc.judge(visit(best=False))
        self.assertEqual((o['outcome'], o['why']), ('fail', 'the list had no Best entry to press'))

    def test_a_never_plays_entry_is_nothing_to_play_not_missing_best(self):
        body = json.dumps({'streams': [
            {'name': 'Nothing to play', 'title': '6 Sources found, but your answers say never to play any of them.',
             'url': 'http://localhost:1338/u/play/stream/never-plays'},
        ]}).encode()
        got = (200, {}, body, {'ready': 1.2, 'total': 1.2})
        v = brainrun.check_visit_answer(got, None, 0, lambda _: None)
        self.assertEqual(v['sources'], 0)
        self.assertFalse(v['best'])
        steps = [{'step': 'indexer_page', 'source': 'NZBGeek', 'ok': True},
                 {'step': 'list_filter', 'ok': True, 'results': 6, 'kept': 0}]
        o = qc.judge({**visit(status=200, sources=v['sources'], best=v['best']), 'steps': steps})
        self.assertEqual(o['outcome'], qc.NOTHING)
        self.assertIn('kept 6 Sources and its filters kept none', o['why'])

    def test_visit_steps_keep_the_visits_own_play_lines(self):
        steps = step_lines('kaijuflow-best-dead-first.txt')
        kept = qc.visit_steps(steps + [{'step': 'played', 'ref': 'tt999', 'title': 'Other', 't': '2026-11-23T20:35:13.000Z'}],
                              'tt1000010', '2026-11-23T20:35:11.000Z')
        self.assertEqual([s['step'] for s in kept],
                         ['indexer_page', 'play_check', 'play_check', 'unscramble', 'play_check', 'import_wait', 'first_byte', 'played'])
        self.assertEqual(qc.visit_steps(steps, 'tt1000010', '2026-11-23T20:36:00.000Z'), [])  # lines before the visit
        at_start = [{'step': 'played', 'ref': 'tt1000010', 'title': 'A', 't': '2026-11-23T20:35:11.000Z'}]
        self.assertEqual(len(qc.visit_steps(at_start, 'tt1000010', '2026-11-23T20:35:11Z')), 1)  # times as times, not text


# What the title lookup of a show's list waited for (#1037): TVDB held past its 2 s, its episodes answered after it.
LOOKUP_SHOW = ['series', 'tt7654321:1:2', 'A Show S01E02', 'popular-episode', '2026-10-02']


def lookup_lines(ref='tt7654321:1:2'):
    rows = [('title_request', 'Cinemeta', 'title', 180, True, '00.180'), ('title_lookup', 'Cinemeta', None, 181, True, '00.181'),
            ('title_request', 'TVDB', 'login', 400, True, '00.400'), ('title_lookup', 'TVDB', None, 700, True, '00.700'),
            ('title_lookup', 'TVDB episodes', None, 2001, False, '02.001'),
            # Asked once the others are in, with no time left: neither what was waited for nor a place that was slow
            ('title_lookup', 'TVDB remakes', None, 1, False, '02.003'), ('title_lookup', None, None, 2005, True, '02.005'),
            ('list', None, None, 2600, True, '02.600'), ('title_request', 'TVDB', 'episodes', 3100, True, '03.800')]
    out = []
    for step, place, ask, ms, ok, at in rows:
        s = {'step': step, 'ms': ms, 'ok': ok, 't': f'2026-12-17T20:00:{at}Z', 'ref': ref, 'dev': True}
        s.update({k: v for k, v in (('place', place), ('ask', ask)) if v}, **({'cache': 'miss'} if step == 'list' else {}))
        out.append(s)
    return out


class TitleLookupTest(unittest.TestCase):
    """The report says what each list's title lookup waited for (#1037)."""

    def section(self, *visits):
        report = qc.render_report(check_record(visits=list(visits)), [])
        return report.split('## Title lookup\n\n', 1)[1].split('\n\n## ', 1)[0]

    def kept(self, *lines):
        return qc.visit_steps(list(lines), LOOKUP_SHOW[1], '2026-12-17T20:00:00.000Z')

    def test_a_check_keeps_its_own_titles_lines_the_late_ones_too(self):
        own = lookup_lines()
        other = lookup_lines('tt1:1:1') + [{'step': 'title_request', 'place': 'TVDB', 'ask': 'login', 'ms': 9, 'ok': True,
                                           't': '2026-12-17T20:00:01.000Z'}]  # the token's renewal: no title's
        self.assertEqual(self.kept(*other, *own), own)

    def test_a_row_per_title_says_the_wait_the_place_and_the_slowest_request(self):
        film = [{'step': 'title_lookup', 'place': 'TMDB', 'ms': 150, 'ok': True, 't': '2026-12-17T20:01:00.150Z', 'ref': 'tt1234567'},
                {'step': 'title_lookup', 'ms': 160, 'ok': True, 't': '2026-12-17T20:01:00.160Z', 'ref': 'tt1234567'},
                # The film's TVDB ID, asked for the indexers once the lookup had ended: not what it waited for
                {'step': 'title_request', 'place': 'TVDB', 'ask': 'title', 'ms': 220, 'ok': True, 't': '2026-12-17T20:01:00.381Z', 'ref': 'tt1234567'},
                {'step': 'title_lookup', 'place': 'TVDB', 'ms': 221, 'ok': True, 't': '2026-12-17T20:01:00.382Z', 'ref': 'tt1234567'}]
        text = self.section(visit(title=LOOKUP_SHOW, list_s=2.6, steps=self.kept(*lookup_lines())), visit(list_s=0.5, steps=film))
        self.assertEqual(text, '\n'.join([
            '| Title | The whole list | Title lookup | Waited longest for | Slowest request | Missed its limit |', '|---|---|---|---|---|---|',
            '| A Show S01E02 | 2.60 s | 2.00 s | TVDB episodes, 2.00 s | TVDB episodes, 3.10 s | TVDB episodes |',
            f'| {FILM[2]} | 0.50 s | 0.16 s | TMDB, 0.15 s | none | none |', '',
            'Typical title lookup: 2.00 s for an episode (1), 0.16 s for a film (1).']))

    def test_a_check_from_before_the_lines_says_so(self):
        self.assertEqual(self.section(visit(steps=[])), 'Not known (no title_lookup lines: an app from before #1037 writes none).')


def check_record(**kw):
    return {'status': 'ok', 'folder': '2026-11-25T100000Z-quick-check', 'started': '2026-11-25T10:00:00.000Z', 'commit': 'abc1234def',
            'titles': [FILM] * 5, **kw}


def outcome(label='A Film', outcome='played', **kw):
    base = {'label': label, 'id': 'tt1', 'kind': 'popular-film', 'sources': 3, 'outcome': outcome, 'why': '', 'release': f'{label}.2026',
            'video': outcome == 'played', 'checked': [], 'regenerations': 0, 'check_misses': [], 'start_s': 3.0, 'title_to_video': 5.0,
            'slow': False}
    return {**base, **kw}



REAL_CHECK = '2026-11-24-quick-check'  # the 2026-11-24T122253Z quick check, NinjaCentral and DrunkenSlug both switched on


def real_steps():
    """KaijuFlow's step lines of the real 2026-11-24 quick check (fixtures/2026-11-24-quick-check/)."""
    return step_lines_of(REAL_CHECK, 'kaijuflow-steps.log')


def real_check(edit=lambda steps: steps):
    """The real 2026-11-24 quick check as write_check_ending holds it: each visit's kept steps and the Releases each
    indexer's search found, cut at the visit's end as the check read its log then, and the stand-in's requests.
    `edit(steps)` changes KaijuFlow's lines first (an indexer made down)."""
    folder = os.path.join(HERE, 'fixtures', REAL_CHECK)
    check = json.loads(read(folder, 'check.json'))
    steps = edit(real_steps())
    for v in check['visits']:
        since = br.iso(br.parse_ts(v['t_start']) - datetime.timedelta(seconds=1))
        then = [s for s in steps if br.parse_ts(s['t']) <= br.parse_ts(v['t_end']) + datetime.timedelta(seconds=1)]
        v['steps'], v['found'] = qc.visit_steps(then, v['id'], since), qc.found_by_indexer(then, v['id'], since)
        v['ways'] = qc.found_by_way(then, v['id'], since)
    check.update(status='ok', kind='quick check', folder='2026-11-24T122253Z-quick-check', commit='198e843',
                 requests=qc.requests_by_indexer(allowance.requests_in(os.path.join(folder, 'standin.log'))))
    return check


def ninjacentral_down(steps):
    """The real lines as they would be with NinjaCentral down: its pages not answered, so no search of its and no Source
    of its checked."""
    out = []
    for s in steps:
        if s.get('source') != 'NinjaCentral':
            out.append(s)
        elif s['step'] == 'indexer_page':
            out.append(dict(s, ok=False))
    return out


class ReleaseRuleTest(unittest.TestCase):
    """The Release rule on its shared table (tests/fixtures/release-rule/table.tsv), the one Kaiju Search's copy
    (mergeReleases, tests/unit/release-rule.test.ts) is tested against."""

    def test_each_row_of_the_shared_table(self):
        head, *lines = read(HERE, '..', '..', 'tests', 'fixtures', 'release-rule', 'table.tsv').rstrip('\n').split('\n')
        for row in [dict(zip(head.split('\t'), line.split('\t'))) for line in lines]:
            size = (lambda v: int(v) if v else None)
            with self.subTest(a=row['a'], b=row['b']):
                self.assertEqual(qc.release_key(row['a']), row['key_a'])
                self.assertEqual(qc.same_release(row['a'], size(row['size_a']), row['b'], size(row['size_b'])),
                                 row['same'] == 'yes')


class RealCheckTest(unittest.TestCase):
    """The judge and the indexer table on the real 2026-11-24 quick check, as it was and with one indexer made down."""

    def outcomes(self, check):
        return [qc.judge(v, indexers=check['indexers']) for v in qc.judged(check)]

    def test_the_real_check_judged_as_it_was(self):
        check = real_check()
        self.assertEqual([o['outcome'] for o in self.outcomes(check)], ['played', 'played', 'played', 'played', 'fail'])

    def test_one_indexer_down_with_sources_from_the_other_is_judged_on_its_list(self):
        check = real_check(ninjacentral_down)
        outcomes = self.outcomes(check)
        self.assertEqual([o['outcome'] for o in outcomes], ['played', 'played', 'played', 'played', 'fail'])
        self.assertEqual(outcomes[3]['release'], 'Mad.Men.2007.S04E05.2160p.HMAX.WEB-DL.DUAL.DDP5.1.H.265-FUZEER')
        self.assertNotIn('NinjaCentral', outcomes[4]['why'])  # Girlfriends fails on its own: no played line

    def test_every_indexer_down_is_nothing_to_play_and_not_a_fail(self):
        def all_down(steps):
            return [dict(s, ok=False) for s in steps if s['step'] == 'indexer_page'] + [
                dict(s, results=0, kept=0) for s in steps if s['step'] in ('list_filter', 'list')]
        check = real_check(all_down)
        for v in check['visits']:
            v.update(sources=0, best=False, play=None)
        outcomes = self.outcomes(check)
        self.assertEqual({(o['outcome'], o['why']) for o in outcomes},
                         {('nothing to play', 'indexers down: no switched-on indexer answered its search (DrunkenSlug and NinjaCentral)')})
        self.assertEqual(qc.verdict(check, outcomes), 'pass')

    def test_the_indexer_table(self):
        check = real_check()
        rows = {r['indexer']: r for r in qc.indexer_rows(check, self.outcomes(check))}
        self.assertEqual({k: (r['searches'], r['downloads'], r['typical_s'], r['slowest_s'], r['not_answered'], r['lists'],
                              r['without'], r['only_it']) for k, r in rows.items()},
                         {'DrunkenSlug': (21, 9, 0.49, 2.14, 0, 5, 0, 3),
                          'NinjaCentral': (20, 7, 0.42, 0.69, 0, 5, 0, 0)})
        text = qc.render_report(check, self.outcomes(check))
        self.assertIn('## Indexers\n\n| Indexer | Searches | Downloads | Answer time | Lists sent without it | '
                      'Plays from a Release only it had |\n|---|---|---|---|---|---|\n'
                      '| DrunkenSlug | 21 | 9 | 0.49 s typical, 2.14 s slowest | 0 of 5 | 3 |\n'
                      '| NinjaCentral | 20 | 7 | 0.42 s typical, 0.69 s slowest | 0 of 5 | 0 |\n', text)

    def test_the_table_with_one_indexer_down_and_a_list_sent_before_the_slow_one_answered(self):
        def slow_drunkenslug(steps):  # Mad Men's list goes out before DrunkenSlug's last page (as #301 lets it)
            return [dict(s, t='2026-11-24T12:23:37.500Z') if s.get('ref') == 'tt0804503:4:5' and s['step'] == 'indexer_page'
                    and s['source'] == 'DrunkenSlug' and s['t'] == '2026-11-24T12:23:37.091Z' else s
                    for s in ninjacentral_down(steps)]
        check = real_check(slow_drunkenslug)
        rows = {r['indexer']: r for r in qc.indexer_rows(check, self.outcomes(check))}
        self.assertEqual((rows['NinjaCentral']['not_answered'], rows['NinjaCentral']['typical_s'], rows['NinjaCentral']['without']),
                         (20, None, 0))
        self.assertEqual((rows['DrunkenSlug']['without'], rows['DrunkenSlug']['only_it']), (1, 4))
        text = qc.render_report(check, self.outcomes(check))
        self.assertIn('| NinjaCentral | 20 | 7 | none answered, 20 not answered | 0 of 5 | 0 |', text)
        self.assertIn('| DrunkenSlug | 21 | 9 | 0.49 s typical, 2.14 s slowest | 1 of 5 | 4 |', text)

    def test_the_table_says_how_many_titles_asked_the_backup_indexers(self):
        # #448: each searched list line says whether the backups were asked and why; a cached list says nothing
        whys = {'tt0804503:4:5': ('asked', 'no sure Source'), 'tt36583977': ('asked', 'nothing found')}
        def lines(steps):
            return [dict(s, backup=whys.get(s.get('ref'), ('not needed',))[0], **({'backup_why': whys[s['ref']][1]} if s.get('ref') in whys else {}))
                    if s['step'] == 'list' else s for s in steps]
        check = real_check(lines)
        self.assertEqual(qc.backup_line(qc.judged(check)), 'The backup indexers were asked for 2 of 5 titles (no sure Source 1, nothing found 1).')
        self.assertIn('| NinjaCentral | 20 | 7 | 0.42 s typical, 0.69 s slowest | 0 of 5 | 0 |\n\n'
                      'The backup indexers were asked for 2 of 5 titles (no sure Source 1, nothing found 1).', qc.render_report(check, self.outcomes(check)))
        self.assertIsNone(qc.backup_line(qc.judged(real_check())))  # no backup indexer: the lines say nothing of one
        self.assertNotIn('backup', qc.render_report(real_check(), self.outcomes(real_check())))

    def test_the_table_counts_the_titles_whose_hunt_asked_the_backups_when_every_sure_source_failed(self):
        # #537: the list line says the backups were not needed; every sure Source then failed, so the hunt asked them,
        # and the search line it wrote says so (`every sure Source failed`), apart from the indexers' own search lines
        late = {'tt36583977'}

        def lines(steps):
            out = [dict(s, backup='asked', backup_why='nothing found') if s['step'] == 'list' and s.get('ref') == 'tt0804503:4:5'
                   else dict(s, backup='not needed') if s['step'] == 'list' else s for s in steps]
            said = [{'step': 'search', 'ms': 0, 'ok': True, 't': s['t'], 'ref': s['ref'], 'backup': 'not needed', 'backups': ['DrunkenSlug']}
                    for s in out if s['step'] == 'list']
            asked = [{'step': 'search', 'ms': 0, 'ok': True, 't': s['t'], 'ref': s['ref'], 'backup': 'asked',
                      'backup_why': 'every sure Source failed', 'backups': ['DrunkenSlug']} for s in out if s['step'] == 'list' and s.get('ref') in late]
            plain = [{'step': 'search', 'ms': 0, 'ok': True, 't': s['t'], 'ref': s['ref'], 'source': 'NinjaCentral', 'way': 'imdb'}
                     for s in out if s['step'] == 'list']
            return out + said + asked + plain
        check = real_check(lines)
        kept = [s for v in qc.judged(check) for s in v['steps'] if s['step'] == 'search']
        self.assertTrue(kept and all('backup' in s for s in kept), 'only the search lines that say the backups are kept')
        # tt0804503:4:5's list asked them (Kaiju Search, `nothing found`), tt36583977's hunt did
        self.assertEqual(qc.backup_line(qc.judged(check)),
                         'The backup indexers were asked for 2 of 5 titles (nothing found 1, every sure Source failed 1).')

    def test_lists_sent_without_an_indexer_are_read_from_the_list_lines_not_waited_for(self):
        # a check after #301: Mad Men's list says it went out without DrunkenSlug, and a late NinjaCentral page (its own
        # name search, after the list) does not count NinjaCentral as left out
        def lines(steps):
            out = []
            for s in steps:
                if s.get('ref') == 'tt0804503:4:5' and s['step'] == 'list':
                    out.append(dict(s, not_waited_for=['DrunkenSlug']))
                elif (s.get('ref') == 'tt0804503:4:5' and s['step'] == 'indexer_page' and s['source'] == 'NinjaCentral'
                      and s['t'] == max(x['t'] for x in steps if x.get('ref') == s['ref'] and x['step'] == 'indexer_page'
                                        and x['source'] == 'NinjaCentral')):
                    out.append(dict(s, t='2026-11-24T12:23:39.000Z'))
                else:
                    out.append(s)
            return out
        check = real_check(lines)
        check['started'] = '2026-11-25T10:00:00.000Z'
        rows = {r['indexer']: r for r in qc.indexer_rows(check, self.outcomes(check))}
        self.assertEqual((rows['DrunkenSlug']['without'], rows['NinjaCentral']['without']), (1, 0))

    def test_a_release_only_one_indexer_had_is_matched_by_name_and_a_size_within_one_percent(self):
        # the search lines with sizes (as KaijuFlow writes them since spec #298's review): NinjaCentral's copy of the
        # name DrunkenSlug played Forgotten Island from is 5 % bigger, another upload, so that play is DrunkenSlug's alone
        def sized(far):
            def edit(steps):
                out = []
                for s in steps:
                    if s['step'] == 'search' and s.get('results'):
                        big = far and s['source'] == 'NinjaCentral' and s.get('ref') == 'tt36583977'
                        s = dict(s, results=[dict(r, size=1_050_000_000 if big else 1_000_000_000) for r in s['results']])
                    out.append(s)
                return out
            return edit
        for far, drunkenslug in ((False, 3), (True, 4)):
            check = real_check(sized(far))
            rows = {r['indexer']: r for r in qc.indexer_rows(check, self.outcomes(check))}
            self.assertEqual((rows['DrunkenSlug']['only_it'], rows['NinjaCentral']['only_it']), (drunkenslug, 0), far)

    def test_without_search_lines_the_plays_column_is_not_known(self):
        # #416: the dev switch on (its lines say `"dev": true`), and no search line read: the searches had not ended
        check = real_check(lambda steps: [s for s in steps if s['step'] != 'search'])
        rows = qc.indexer_rows(check, self.outcomes(check))
        self.assertEqual([r['only_it'] for r in rows], [None, None])
        report = qc.render_report(check, self.outcomes(check))
        self.assertIn('| 0 of 5 | not known (no search lines: the search had not ended when its lines were read) |', report)
        self.assertNotIn('dev switch', report)

    def test_without_a_dev_line_the_plays_column_blames_the_dev_switch(self):
        check = real_check(lambda steps: [{k: v for k, v in s.items() if k != 'dev'} for s in steps if s['step'] != 'search'])
        self.assertIn('| 0 of 5 | not known (no search lines: the dev switch was off) |', qc.render_report(check, self.outcomes(check)))


    def test_the_reason_is_each_visits_own_a_cached_list_says_no_search_ran(self):
        # Spec review c2 of #369: one visit's list came from the cache, its lines `"dev": true`; the others' lines say no
        # dev switch. The reason is each visit's own: the cached list ran no search, the others had the switch off.
        cached = 'tt13701240'

        def edit(steps):
            out = []
            for s in steps:
                if s['step'] == 'search':
                    continue
                if s.get('ref') == cached and s['step'] == 'list':
                    out.append(dict(s, cache='hit'))
                elif s.get('ref') == cached:
                    out.append(s)
                else:
                    out.append({k: v for k, v in s.items() if k != 'dev'})
            return out
        check = real_check(edit)
        report = qc.render_report(check, self.outcomes(check))
        self.assertIn('not known (no search lines: the dev switch was off) |', report)
        self.assertIn('## Found by\n\nNot known (no search lines: the dev switch was off).\n', report)
        self.assertNotIn('had not ended', report)
        for v in check['visits']:
            v['sure_sources'] = None
        sections = '\n'.join(searches.report_lines(check))
        self.assertIn('### Miraculous World: Tokyo, Stellar Force\n\nSure Sources: not known (no search lines: its list '
                      'came from the cache, so no search ran).', sections)
        self.assertNotIn('had not ended', sections)


HUNTING = 'Hunting Season 2025 2160p WEB-DL H.265 DTS-HD MA 5.1'


def exact_ways(steps):
    """The real lines as KaijuFlow writes them since #380, each way named exactly: by IMDb, by the main name (an episode's
    in its season); and Hunting Season's played release gone from DrunkenSlug's name line, so only the ID found it."""
    out = []
    for s in steps:
        if s['step'] == 'search' and s.get('way'):
            way = 'id:imdb' if s['way'] == 'id' else 'name:main:season' if ':' in s.get('ref', '') else 'name:main'
            results = s.get('results') or []
            if way == 'name:main' and s.get('ref') == 'tt32537226' and s['source'] == 'DrunkenSlug':
                results = [r for r in results if r.get('release') != HUNTING]
            s = dict(s, way=way, results=results)
        out.append(s)
    return out


class FoundByTest(unittest.TestCase):
    """Found-by (#380): from the search lines, per way, the plays from a Release that way found and those only it found,
    on the real 2026-11-24 quick check (its played Releases: Hunting Season, Forgotten Island and Mad Men found by ID and
    by name, Miraculous by name only), as it was and with each way named exactly."""

    def outcomes(self, check):
        return [qc.judge(v, indexers=check['indexers']) for v in qc.judged(check)]

    def test_the_lines_of_a_check_before_the_exact_ways_count_by_id_and_by_name(self):
        check = real_check()
        rows = {r['way']: (r['found'], r['only_it']) for r in qc.way_rows(check, self.outcomes(check))}
        self.assertEqual(rows, {'id': (3, 0), 'name': (4, 1)})

    def test_each_exact_way_counts_the_played_sources_only_it_found(self):
        check = real_check(exact_ways)
        rows = qc.way_rows(check, self.outcomes(check))
        self.assertEqual([(r['way'], r['found'], r['only_it']) for r in rows],
                         [('id:imdb', 3, 1), ('name:main', 2, 1), ('name:main:season', 1, 0)])
        self.assertIn('## Found by\n\n| Way | Plays it found | Plays only it found |\n|---|---|---|\n'
                      '| id:imdb | 3 | 1 |\n| name:main | 2 | 1 |\n| name:main:season | 1 | 0 |\n',
                      qc.render_report(check, self.outcomes(check)))

    def test_a_way_is_matched_by_the_release_rule_on_the_played_indexers_size(self):
        # with sizes (since spec #298's review): Forgotten Island played from DrunkenSlug, whose name line no longer holds
        # it; NinjaCentral's name line holds its name, the same upload or (far) another one 5 % bigger
        forgotten = 'Forgotten.Island.2026.2160p.iT.WEB-DL.DV.HDR10_-Ben.The.Men'

        def sized(far):
            def edit(steps):
                out = []
                for s in exact_ways(steps):
                    if s['step'] == 'search' and s.get('results'):
                        mine = s['way'] == 'name:main' and s.get('ref') == 'tt36583977'
                        big = far and mine and s['source'] == 'NinjaCentral'
                        s = dict(s, results=[dict(r, size=1_050_000_000 if big else 1_000_000_000) for r in s['results']
                                             if not (mine and s['source'] == 'DrunkenSlug' and r.get('release') == forgotten)])
                    out.append(s)
                return out
            return edit
        for far, rows in ((False, {'id:imdb': (3, 1), 'name:main': (2, 1), 'name:main:season': (1, 0)}),
                          (True, {'id:imdb': (3, 2), 'name:main': (1, 1), 'name:main:season': (1, 0)})):
            check = real_check(sized(far))
            got = {r['way']: (r['found'], r['only_it']) for r in qc.way_rows(check, self.outcomes(check))}
            self.assertEqual(got, rows, far)

    def test_without_search_lines_found_by_is_not_known(self):
        # #416 (Jujutsu Kaisen's after run of #389): the dev switch on, the searches not ended when the log was read
        check = real_check(lambda steps: [s for s in steps if s['step'] != 'search'])
        self.assertEqual(qc.way_rows(check, self.outcomes(check)), [])
        self.assertIn('## Found by\n\nNot known (no search lines: the search had not ended when its lines were read).\n',
                      qc.render_report(check, self.outcomes(check)))

    def test_without_a_dev_line_found_by_blames_the_dev_switch(self):
        check = real_check(lambda steps: [{k: v for k, v in s.items() if k != 'dev'} for s in steps if s['step'] != 'search'])
        self.assertIn('## Found by\n\nNot known (no search lines: the dev switch was off).\n',
                      qc.render_report(check, self.outcomes(check)))


DRILL_DOWNS = os.path.join(HERE, 'fixtures', '2026-12-01-judge')  # two Drill-downs the judge got wrong (#359)
SOUL_MATE = '043004Z-soul-mate-s01e71'  # two Sources of one release name, both blocked at their check
HEAVENS = '042845Z-battle-through-the-heavens'  # a yearless anime film played as a maybe
# TMDB's other names of tt51165610 (its original title, and the name KaijuFlow searched it by), Case log
# wrong-title-first-byte-6f7606e1
HEAVENS_NAMES = ['斗破苍穹剧场版：双帝之战', 'Battle Through the Heavens Movie: Duel of the Two Dou Emperors']


def drill_down(folder, edit=lambda steps: steps):
    """A Drill-down's one visit as write_check_ending judges it (fixtures/2026-12-01-judge/<folder>/): its raw.json visit,
    the steps taken from its play's step lines through quickcheck.visit_steps, as the check does; and its indexers.
    `edit(steps)` changes KaijuFlow's lines first."""
    check = json.loads(read(DRILL_DOWNS, folder, 'check.json'))
    steps = edit([json.loads(line) for line in read(DRILL_DOWNS, folder, 'steps.jsonl').splitlines() if line.strip()])
    v = check['visits'][0]
    v['steps'] = qc.visit_steps(steps, v['id'], br.iso(br.parse_ts(v['t_start']) - datetime.timedelta(seconds=1)))
    return v, check['indexers']


def played_as(**changes):
    """An edit of a Drill-down's step lines: its played line with `changes`."""
    return lambda steps: [dict(s, **changes) if s['step'] == 'played' else s for s in steps]


class DrillDownJudgeTest(unittest.TestCase):
    """The judge on two real Drill-downs it judged fails although KaijuFlow did the right thing (#359)."""

    def judge(self, folder, edit=lambda steps: steps, names=lambda: HEAVENS_NAMES):
        v, indexers = drill_down(folder, edit)
        return qc.judge(v, names=names, indexers=indexers)

    def test_two_sources_of_one_name_both_blocked_are_nothing_to_play(self):
        # Soul Mate S01E71: two NZBs of the BLOOM pack, two play_check lines, both blocked (#346)
        o = self.judge(SOUL_MATE)
        self.assertEqual((o['outcome'], o['why']), ('nothing to play', 'every Source Codename: Kaiju looked at failed its check (2 of 2)'))

    def test_one_of_two_sources_of_one_name_checked_is_still_a_fail(self):
        def one_check(steps):
            first = next(i for i, s in enumerate(steps) if s['step'] == 'play_check')
            return [s for i, s in enumerate(steps) if s['step'] != 'play_check' or i == first]
        o = self.judge(SOUL_MATE, one_check)
        self.assertEqual((o['outcome'], o['why']), ('fail', 'no video (failure video), and only 1 of 2 Sources were checked'))

    def test_a_maybe_film_the_yearless_film_rule_fits_is_the_right_title(self):
        # Battle Through the Heavens: [Shridhuu] ... Movie - Battle of the Two Emperors [2160p ...], kept as a maybe (#345)
        for names in (lambda: HEAVENS_NAMES, lambda: [], lambda: None):
            o = self.judge(HEAVENS, names=names)
            self.assertEqual((o['outcome'], o['why'], o['release']),
                             ('played', '', '[Shridhuu] Battle Through the Heavens Movie - Battle of the Two Emperors '
                                            '[2160p HEVC + DDP2.0, AAC2.0, AAC2.0 HiFi]'))

    def test_a_wrong_film_whose_played_line_is_maybe_is_still_the_wrong_title(self):
        for release in ('[Shridhuu] Battle Through the Heavens Movie - Fights Break Sphere [1080p HEVC]',  # another film
                        '[Shridhuu] Battle Through the Heavens Movie 2018 [1080p HEVC]',  # another year
                        '[FSP] Battle Through the Heavens - 187 [2160p]'):  # an episode of the series
            with self.subTest(release=release):
                o = self.judge(HEAVENS, played_as(title=release, video=release + '.mkv'))
                self.assertEqual((o['outcome'], o['why']), ('fail', f'the wrong title played: {release} (the name '
                                                                    '"Battle Through the Heavens: The Battle of Two Emperors" is not in it)'))

    def test_a_sure_source_is_never_judged_by_the_yearless_film_rule(self):
        for flow in ('sure', None):
            with self.subTest(flow=flow):
                o = self.judge(HEAVENS, played_as(flow=flow))
                self.assertEqual(o['outcome'], 'fail')
                self.assertIn('the wrong title played', o['why'])


class NumberedReleaseTest(unittest.TestCase):
    """A release named as fansubs name an anime episode, by its number counted straight through or in its own cour
    (spec #369, #384, #385): the right title when KaijuFlow's played line names that number of the episode (its
    `numbers`, dev switch on) and it is not one counted from the seasons before (the after run, #389, spec review a1)."""

    ONE_PIECE = ['series', 'tt0388629:23:24', 'One Piece S23E24', 'popular-episode', '2026-09-20']
    FRIEREN = ['series', 'tt22248376:2:5', "Frieren: Beyond Journey's End S02E05", 'popular-episode', '2026-02-06']
    ABSOLUTE = [{'names': ['One Piece', 'ONE PIECE'], 'episode': 1179, 'numbering': 'absolute'}]

    def judge(self, title, release, numbers):
        line = {'step': 'played', 'title': release, 'source': 'NinjaCentral', 't': '2026-12-01T10:00:05.000Z',
                'flow': 'sure', 'proof': 'episode number', **({'numbers': numbers} if numbers is not None else {})}
        return qc.judge(visit(title=title, steps=[line]), names=lambda: [])

    def test_a_release_named_by_the_episodes_number_counted_straight_through_is_the_right_title(self):
        for release in ('[SubsPlease] One Piece - 1179 (1080p) [A1B2C3D4].mkv', 'One.Piece.E1179.1080p.WEB.H264-KFGRP',
                        '[Erai-raws] One Piece - Episode 1179 [1080p][Multiple Subtitle].mkv'):
            with self.subTest(release=release):
                o = self.judge(self.ONE_PIECE, release, self.ABSOLUTE)
                self.assertEqual((o['outcome'], o['why']), ('played', ''))

    def test_another_number_or_another_episodes_marker_is_the_wrong_title(self):
        for release in ('[SubsPlease] One Piece - 1178 (1080p) [A1B2C3D4].mkv',  # the episode before
                        '[KFSubs] One Piece - 1179 [S01E02] [1080p].mkv'):  # season 1's second episode, after the number
            with self.subTest(release=release):
                o = self.judge(self.ONE_PIECE, release, self.ABSOLUTE)
                self.assertEqual(o['outcome'], 'fail')
                self.assertIn('the wrong title played', o['why'])

    def test_a_number_counted_from_the_seasons_before_is_no_proof(self):
        # One Piece S23E24 counts 1178 (TVDB files absolute 590 in season 0): a release numbered so may be the episode before
        counted = [{**self.ABSOLUTE[0], 'episode': 1178, 'counted': True}]
        o = self.judge(self.ONE_PIECE, '[SubsPlease] One Piece - 1178 (1080p) [A1B2C3D4].mkv', counted)
        self.assertEqual(o['outcome'], 'fail')

    # The full check of 2026-12-02 (#464), its played line as KaijuFlow wrote it: TMDB numbers Rent-a-Girlfriend as one
    # season of 60 (its "Seasons" group: S01E41 is the fourth cour's fifth episode, 12 + 12 + 12 + 5), TVDB has no
    # absolute number for it, so KaijuFlow counted 41 from the seasons before it: none.
    RENT_A_GIRLFRIEND = ['series', 'tt11448214:1:41', 'Rent-a-Girlfriend S01E41', 'anime', '2025-08-02']
    RENT_NUMBERS = [{'names': ['Rent-A-Girlfriend', 'Kanojo, Okarishimasu', 'Rental Girlfriend', 'Kano Kari',
                               "I'd Like to Borrow a Girlfriend", 'Kanojo, Okarishimasu 2', 'KanoKari 2',
                               'Rental Girlfriend The Animation', 'Una novia de alquiler', 'Rental Girlfriend 2',
                               'Dich Vu Thue Ban Gai', 'Ban gai, toi thue co', 'Dziewczyna do wynajecia', 'Kanojo',
                               'Novia De Alquiler', 'Okarishimasu', 'Pacar Sewaan', "I'd like to Borrow a Girlfriend",
                               'Kanokari'], 'episode': 41, 'numbering': 'absolute', 'counted': True}]

    RENT_WAY = 'name:anilist:absolute "Kanojo, Okarishimasu"'

    def judge_rent(self, release, ways):
        """The Rent-a-Girlfriend visit, `ways` what each way of searching found ({way: [release names]})."""
        line = {'step': 'played', 'title': release, 'source': 'NinjaCentral', 't': '2026-12-02T14:14:43.250Z',
                'flow': 'maybe', 'numbers': self.RENT_NUMBERS}
        v = visit(title=self.RENT_A_GIRLFRIEND, steps=[line])
        v['ways'] = {way: [[n, None, 'NinjaCentral'] for n in found] for way, found in ways.items()}
        return qc.judge(v, names=lambda: [])

    def test_a_first_seasons_episode_named_by_its_own_number_is_the_right_title_though_counted(self):
        # Nothing was counted before a first season's episode, so its number is the episode's own (#464), after a name
        # KaijuFlow searched under that found the release
        release = '[SubsPlease] Kanojo, Okarishimasu - 41 (1080p) [123BED64]'
        o = self.judge_rent(release, {self.RENT_WAY: [release], 'name:main:season': ['Rent.a.Girlfriend.S01.German.AC3.ML.1080p.Web.x265-FuN']})
        self.assertEqual((o['outcome'], o['why']), ('played', ''))

    def test_a_first_seasons_episode_found_by_a_remembered_way_is_the_right_title(self):
        # Search memory asks by the name of the way it remembers, exactly as that `name…` way would, and KaijuFlow names
        # what it finds `memory:<from>:<numbering> "<name>"`, or `memory:main:<numbering>` for the main name
        # (kaijuSearch.ts `nameWay`): a full check's next-episode plays of #464's show
        for release, way in (('[SubsPlease] Kanojo, Okarishimasu - 41 (1080p) [123BED64]',
                              'memory:anilist:absolute "Kanojo, Okarishimasu"'),
                             ('[SubsPlease] Rent-a-Girlfriend - 41 (1080p) [123BED64]', 'memory:main:absolute')):
            with self.subTest(way=way):
                o = self.judge_rent(release, {way: [release]})
                self.assertEqual((o['outcome'], o['why']), ('played', ''))

    def test_a_first_seasons_counted_number_after_a_name_not_searched_under_is_the_wrong_title(self):
        for release, ways in (
                ('[SubsPlease] Kanojo, Okarishimasu - 40 (1080p) [0A1B2C3D]', None),  # the episode before
                # "Kanojo" is one of KaijuFlow's names for Search Flow's proof, never searched under
                ('[SubsPlease] Kanojo mo Kanojo - 41 (1080p) [0A1B2C3D]', None),
                # the right name and number, but no search under that name found it
                ('[SubsPlease] Kanojo, Okarishimasu - 41 (1080p) [123BED64]', {'name:main:season': []})):
            with self.subTest(release=release):
                o = self.judge_rent(release, ways if ways is not None else {self.RENT_WAY: [release]})
                self.assertEqual(o['outcome'], 'fail')

    def test_a_release_named_by_its_own_cours_name_and_number_is_the_right_title(self):
        own = [{'names': ['Sousou no Frieren 2nd Season'], 'episode': 5, 'numbering': 'own'}]
        o = self.judge(self.FRIEREN, '[SubsPlease] Sousou no Frieren 2nd Season - 05 (1080p) [E5F6A7B8].mkv', own)
        self.assertEqual((o['outcome'], o['why']), ('played', ''))

    def test_without_the_numbers_a_numbered_release_is_the_wrong_title(self):
        o = self.judge(self.ONE_PIECE, '[SubsPlease] One Piece - 1179 (1080p) [A1B2C3D4].mkv', None)  # no dev switch
        self.assertEqual((o['outcome'], o['why']), ('fail', 'the wrong title played: [SubsPlease] One Piece - 1179 (1080p) '
                                                           '[A1B2C3D4].mkv (the name "One Piece" is not followed by a season or episode)'))


class ReportTest(unittest.TestCase):
    def test_a_check_with_no_fail_passes_and_says_regenerations_were_not_tested(self):
        outcomes = [outcome('A', title_to_video=4.0), outcome('B', title_to_video=6.0), outcome('C', title_to_video=5.0),
                    outcome('D', 'nothing to play', why='the list held no Source', video=False, title_to_video=None),
                    outcome('E', title_to_video=9.0, slow=True, start_s=70.0)]
        check = check_record()
        self.assertEqual(qc.verdict(check, outcomes), 'pass')
        text = qc.render_report(check, outcomes)
        lines = text.splitlines()
        self.assertEqual(lines[:3], ['# Quick check 2026-11-25T10:00:00.000Z', '', 'Pass: 0 fails in 5 titles (4 gave the right video, 1 had nothing to show).'])
        self.assertIn('- E: video 70.00 s after the press.', text)
        self.assertIn('Regenerations not tested this time: no play regenerated.', text)
        self.assertIn('- D: the list held no Source.', text)
        self.assertIn('5.50 s (median of 4 plays with the right video', text)
        self.assertNotIn('Tickets to file', text)
        self.assertNotIn('previous', text.lower())

    def test_a_fail_fails_the_check_and_each_fail_and_check_miss_gets_a_ticket_text(self):
        miss = {'release': 'Rel.Refused.2026', 'reason': 'NZB processing failed'}
        outcomes = [outcome('A'), outcome('B', 'fail', why='no video (failure video)', video=False, title_to_video=None,
                                          checked=[{'release': 'Rel.B.2026', 'ok': True, 'status': 'verified'}]),
                    outcome('C', regenerations=1, check_misses=[miss])]
        check = check_record()
        self.assertEqual(qc.verdict(check, outcomes), 'fail')
        text = qc.render_report(check, outcomes)
        self.assertTrue(text.splitlines()[2].startswith('Fail: 1 of 3 titles failed (B);'), text)
        self.assertIn('## Fails\n\n- B: no video (failure video).', text)
        self.assertIn('- C: Rel.Refused.2026: NZB processing failed.', text)
        self.assertIn('## Regenerations\n\n1 Regeneration in 1 title; 1 of them ended in video.\n- C: 1 Regeneration, ended in video.', text)
        old = {o['label']: o for o in outcomes}
        old['C'] = {k: v for k, v in old['C'].items() if k != 'regenerations'} | {'fallbacks': 1}  # judged before #443
        self.assertEqual(qc.render_report(check, list(old.values())), text)
        self.assertIn('### Quick check fail: B', text)
        self.assertIn('### Check miss: Rel.Refused.2026', text)
        self.assertIn('checked: Rel.B.2026 (verified)', text)
        self.assertIn('Quick check `2026-11-25T100000Z-quick-check` (commit abc1234', text)

    def test_a_check_the_cap_rule_stopped_has_no_verdict(self):
        check = check_record(status='null', null={'indexer': 'ninjacentral', 'time': '2026-11-25T10:03:00Z', 'where': 'x'})
        self.assertIsNone(qc.verdict(check, [outcome('B', 'fail')]))
        self.assertEqual(qc.headline(check, []), 'No verdict: ninjacentral said its limit was reached at 2026-11-25T10:03:00Z, so the '
                                                 'check stopped (the cap rule).')

    def test_a_version_of_one_container_is_named_without_altmount(self):
        """From 0.9.0 on a Version file names one image; the report of an older Version still names both."""
        app, altmount = 'ghcr.io/offbeatorphan/codename-kaiju@sha256:' + 'a' * 64, 'ghcr.io/kipsilabs/altmount@sha256:' + 'b' * 64
        one = {'version': '0.9.0', 'commit': 'abc1234', 'codename_kaiju': app}
        for version, line in ((one, f'Version 0.9.0, commit abc1234: Codename: Kaiju {app}.'),
                              ({**one, 'version': '0.8.0', 'altmount': altmount}, f'Version 0.8.0, commit abc1234: Codename: Kaiju {app}, '
                               f'AltMount {altmount}.')):
            with self.subTest(line):
                self.assertIn(line, qc.render_report(check_record(version=version), [outcome('A')]).splitlines())

    def test_report_title_marks_no_head_start_and_freeze_text_covers_stress_phases(self):
        text = qc.render_report(check_record(head_start=False), [outcome('A')])
        self.assertTrue(text.startswith('# Quick check (no Head start) 2026-11-25T10:00:00.000Z\n'))
        normal = qc.render_report(check_record(head_start=True), [outcome('A')])
        self.assertTrue(normal.startswith('# Quick check 2026-11-25T10:00:00.000Z\n'))
        self.assertEqual(qc.freeze_text({'phase': 'rebuffer', 'at_s': 200, 'why': 'buffer drained'}),
                         'rebuffered at 200 s (player buffer drained): buffer drained')
        self.assertEqual(qc.freeze_text({'phase': 'busy_seek', 'at_s': 180, 'why': 'busy seek took 11.20 s'}),
                         'seek under load failed at 180 s: busy seek took 11.20 s')
        self.assertEqual(qc.freeze_text({'phase': 'resume', 'at_s': 410, 'why': 'HTTP 502'}),
                         'froze 410 s into the watch (after pause): HTTP 502')
        self.assertEqual(qc.freeze_text({'phase': 'pause', 'at_s': 330, 'why': 'timeout'}),
                         'froze 330 s into the watch (during pause): timeout')



def table_release(release):
    """The row of the shared release-name table for this release name."""
    return next(r for r in shared_release_names() if r['release'] == release)


class AllowedWordTest(unittest.TestCase):
    """A maybe that played the right title offers its odd word as a new allowed word, with that release as proof (#286,
    spec #279 story 72). The right title is told by the video file KaijuFlow played (its played line's `video`, dev switch
    on) when the release name does not show it. Real release names from the shared table."""

    PULP = ['movie', 'tt0110912', 'Pulp Fiction', 'popular-film', '1994-09-10']
    PULP_CE = 'Pulp.Fiction.CE.1994.INTERNAL.DVDRip.XviD-SChiZO'  # `CE` between the name and the year: a maybe

    def played(self, release, video=None, **kw):
        line = {'step': 'played', 'title': release, 'source': 'NinjaCentral', 't': '2026-11-25T10:00:05.000Z', **kw}
        return [{**line, 'video': video} if video else line]

    def test_a_maybe_whose_video_file_fits_played_the_right_title_and_offers_its_odd_word_with_the_release(self):
        self.assertEqual(table_release(self.PULP_CE)['right'], 'yes')
        video = 'Pulp.Fiction.1994.INTERNAL.DVDRip.XviD-SChiZO.avi'
        o = qc.judge(visit(title=self.PULP, steps=self.played(self.PULP_CE, video, flow='sure', proof='nzb video')), names=lambda: [])
        self.assertEqual((o['outcome'], o['why']), ('played', ''))
        self.assertEqual(o['allowed_word'], {'word': 'ce', 'where': 'between the name and the year', 'release': self.PULP_CE,
                                             'video': video, 'proof': 'nzb video'})

    def test_without_a_video_file_that_fits_the_maybe_is_the_wrong_title_and_offers_nothing(self):
        o = qc.judge(visit(title=self.PULP, steps=self.played(self.PULP_CE)), names=lambda: [])
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn('the wrong title played: Pulp.Fiction.CE.1994', o['why'])
        self.assertIsNone(o['allowed_word'])
        other = qc.judge(visit(title=self.PULP, steps=self.played(self.PULP_CE, 'Jackie.Brown.1997.DVDRip.avi')), names=lambda: [])
        self.assertEqual((other['outcome'], other['allowed_word']), ('fail', None))

    def test_a_right_release_with_more_than_one_odd_word_offers_none(self):
        thief = 'Thief.Der.Einzelgaenger.1981.Directors.Cut.German.DL.1080p.BluRay.x264-CONTRiBUTiON'  # another name, not a tag
        title = ['movie', 'tt0083190', 'Thief', 'rare-film', '1981-03-27']
        o = qc.judge(visit(title=title, steps=self.played(thief, 'Thief.1981.German.DL.1080p.BluRay.x264-CONTRiBUTiON.mkv')),
                     names=lambda: [])
        self.assertEqual((o['outcome'], o['allowed_word']), ('played', None))

    def test_a_release_the_strict_rule_passes_offers_nothing(self):
        o = qc.judge(visit(steps=step_lines('kaijuflow-best-dead-first.txt')))
        self.assertIsNone(o['allowed_word'])

    def test_the_offered_word_is_in_the_checks_report_with_its_release(self):
        offer = {'word': 'ce', 'where': 'between the name and the year', 'release': self.PULP_CE,
                 'video': 'Pulp.Fiction.1994.INTERNAL.DVDRip.XviD-SChiZO.avi', 'proof': 'nzb video'}
        text = qc.render_report(check_record(), [outcome('Pulp Fiction', release=self.PULP_CE, allowed_word=offer), outcome('B')])
        self.assertIn('## Allowed words offered\n\n'
                      '- `ce` (between the name and the year), offered by Pulp Fiction: Pulp.Fiction.CE.1994.INTERNAL.DVDRip.XviD-SChiZO '
                      'played the right title (its video file Pulp.Fiction.1994.INTERNAL.DVDRip.XviD-SChiZO.avi fits; Codename: Kaiju made it '
                      'sure by: nzb video). Added through normal review: the tag lists of both copies of the strict rule '
                      '(tools/brain/quickcheck.py, src/parsers/searchFlow.ts) and a row in tests/fixtures/release-names/table.tsv.', text)
        none = qc.render_report(check_record(), [outcome('A'), outcome('B')])
        self.assertIn('## Allowed words offered\n\nNone.', none)

# --------------------------------------------------------------------------- the check's run, in a fake world

T0 = datetime.datetime(2026, 11, 25, 10, 0, 0, tzinfo=UTC)
DRAWN = [['movie', 'tt0000001', 'First Film', 'popular-film', '2020-05-01'],
         ['movie', 'tt0000002', 'Second Film', 'popular-film', '2018-02-02'],
         ['movie', 'tt0000003', 'Old Film', 'rare-film', '1984-01-01'],
         ['series', 'tt0000004:1:2', 'New Show S01E02', 'popular-episode', '2025-01-08'],
         ['series', 'tt0000005:2:1', 'Old Show S02E01', 'rare-episode', '2001-09-01']]
BEST = {'name': 'KaijuFlow', 'title': 'KaijuFlow ▶ Best', 'url': 'http://localhost:1338/u/play/stream/play-entry?x=1'}


ALTMOUNT = {'image': 'ghcr.io/kipsilabs/altmount:v0.4.0', 'id': 'sha256:5e1f'}  # AltMount's test copy (#287)


class CheckWorld:
    """The real world as a quick check meets it, faked: a clock that moves only while something takes time, the draw, the
    reset, the stand-in, KaijuFlow's list and the press of Best (through brainrun.check_visit_answer, as RealIO does), and
    the two containers' logs. `plays` maps a title's id to what its press gives: a release name (video, a `played` line),
    None (no video, every Source's check failed), or 'limit' (KaijuFlow's log says the indexer's limit was reached).
    A stopped container answers no list (status None), as a stopped copy refuses the connection."""

    def __init__(self, plays=None, problems=(), drawn=DRAWN, refuse_draw=None, other_names=None):
        self.clock, self.calls, self.problems, self.drawn = T0, [], list(problems), [list(t) for t in drawn]
        # by default each press plays the right release: a film's name and year, an episode's show and episode
        self.plays = {t[1]: t[2].replace(' ', '.') + ('.' + t[4][:4] if t[0] == 'movie' else '') + '.1080p.WEB' for t in drawn}
        self.plays.update(plays or {})
        self.log, self.up, self.store, self.marker_ = [], True, None, None
        self._log_listeners = []
        self.conn_counts = None  # optional callable returning {'kaiju': int, 'altmount': int} or None
        self.refuse_draw, self.other_names, self.marker_on_stop = refuse_draw, other_names or {}, None
        # a press whose played line Docker stores only after the visit ends, a press with no played line (#295)
        self.late_played, self.no_played, self.stored_at = set(), set(), {}
        # #416: the dev switch on (every step line says `"dev": true`); a title whose search ends that many seconds after
        # its played line (None: not before the check reads the log), as Jujutsu Kaisen's did in #389's after run; a
        # title whose list came from KaijuFlow's cache (no search, so no search line)
        self.dev, self.late_search, self.cached = False, {}, set()

    def takes(self, s):
        self.clock += datetime.timedelta(seconds=s)

    def take_turn(self):  # no other live check runs in this world (#1180; test_turns.py has one)
        return None

    def end_turn(self):
        pass

    def usenet(self):  # this world has no news server: the live Clues' connection is refused (#284)
        raise OSError('no news server in this world')

    def indexer_search(self):  # nor an indexer to search live: the live search Clues' stand-in is refused (#287)
        raise OSError('no indexer in this world')

    def start_diagnosing_agent(self, cases, ids, run_dir):  # the agent a check starts on its unproved failures (#287)
        self.calls.append(('diagnosing agent', list(ids)))
        return 'herdr agent diag-test'

    def alert(self, line):
        self.calls.append(('alert', line))

    def tracker(self):  # the issue tracker a check files its fix tickets with (#288): none open, each filing noted
        world = self

        class Tracker:
            def find(self, text):
                return None

            def twin(self, names):
                return None

            def file(self, title, body):
                world.calls.append(('file ticket', title))
                return '#401'
        return Tracker()

    def now(self):
        return self.clock

    def sleep(self, s):
        self.calls.append(('sleep', s))
        self.takes(s)

    def preflight(self, seen=None, stop_everyday=None):
        self.calls.append(('preflight',))
        if seen is not None:
            seen.update(load=0.2, machine={'power': 'ac', 'cpu_probe_ms': 900})
        return list(self.problems)

    def snapshot(self):
        return {'kaijuflow': {'play.whenToResolve': 'on-results', 'altmountApiKey': '***'}}

    def git_info(self):
        return 'head1', False

    def image_label(self):
        return 'img1'

    def altmount_image(self):
        return dict(ALTMOUNT)

    def altmount_pool(self):  # no AltMount to read in this world (test_peaks.py adds one)
        return None

    def draw_titles(self, check, kinds):
        self.calls.append(('draw', check.split(' ')[0], dict(kinds)))
        if self.refuse_draw:  # as draw.draw refuses a kind TMDB has no new title of
            raise self.refuse_draw
        return [list(t) for t in self.drawn]

    def reset(self, sides, log=print):
        self.calls.append(('reset', tuple(sides)))
        self.takes(20)

    def open_check_store(self, run_dir):
        self.store = os.path.join(run_dir + '-store')
        self.calls.append(('open-store',))

    def close_check_store(self):
        self.calls.append(('close-store',))
        self.store = None
        self.marker_ = None  # the marker goes with the store

    def start_standin(self, logpath, mode='replay', wait=True):
        if self.store is None:  # the real stand-in has no store to record into
            raise RuntimeError('indexer stand-in did not start')
        self.calls.append(('standin', mode))
        self.standin_log = logpath
        with open(logpath, 'w') as f:
            f.write('stand-in record list=check on 0.0.0.0:1340\n')
        world = self

        class Handle:
            def stop(self):
                world.calls.append(('standin-stop',))
                if world.marker_on_stop:  # a late request hit the limit before the stand-in stopped
                    world.marker_ = world.marker_on_stop
        return Handle()

    def marker(self):
        return self.marker_

    def stop_all(self):
        self.calls.append(('stop-all',))
        self.up = False

    def set_head_start(self, enabled):
        self.calls.append(('set-head-start', enabled))
        prev = getattr(self, '_head_start_mode', testbed.HEAD_START_ON)
        self._head_start_mode = testbed.HEAD_START_ON if enabled else testbed.HEAD_START_OFF
        return prev

    def check_visit(self, kind, vid, pause_s, step=None):
        self.calls.append(('visit', vid))
        self.takes(0.01)  # the list request reaches KaijuFlow a moment after the check sends it
        t_list = br.iso(self.clock)
        if not self.up:
            return brainrun.check_visit_answer((None, {'error': 'connection refused'}, b'', {'ready': 0.0}), None)
        self.takes(2.0)
        release = self.plays.get(vid)
        if release == 'indexer down':  # as KaijuFlow logs a search the indexer did not answer, and the empty list after it
            for line in ({'step': 'indexer_page', 'source': 'NinjaCentral', 'ok': False, 'page': 1},
                         {'step': 'list_filter', 'ok': True, 'results': 0, 'kept': 0}):
                self.log.append(f'{t_list} [KAIJU-STEP] ' + json.dumps({**line, 'ms': 1, 'ref': vid, 't': t_list}))
            return brainrun.check_visit_answer((200, {}, b'{"streams": []}', {'ready': 2.0, 'total': 2.0}), None, pause_s, self.sleep,
                                               step)
        body = json.dumps({'streams': [BEST, {'name': 'KaijuFlow', 'title': 'A'}, {'name': 'KaijuFlow', 'title': 'B'}]}).encode()
        got = (200, {}, body, {'ready': 2.0, 'total': 2.0})
        ms = int(self.clock.timestamp() * 1000)
        with open(self.standin_log, 'a') as f:  # as the stand-in logs what it sent the indexer: the search, and the grab
            f.write(f'RECORD ninjacentral api extended=1&imdbid={vid}&t=movie -> 200 1000 bytes from=172.18.0.3 t={ms}\n'
                    f'RECORD ninjacentral nzb 6b8caa20c9ff -> 200 2000 bytes from=172.18.0.3 t={ms}\n')
        for line in ({'step': 'indexer_page', 'source': 'NinjaCentral', 'ok': True, 'page': 1, 'ms': 300},
                     {'step': 'list', 'ok': True, 'cache': 'hit' if vid in self.cached else 'miss', 'ms': 2000}):
            self.log.append(f'{t_list} [KAIJU-STEP] ' + json.dumps({'ms': 0, **line, 'ref': vid, 't': t_list, **self.dev_field()}))

        def search_line(when):  # written once the search ends: at the list, or `late_search` seconds after the press
            line = f'{br.iso(when)} [KAIJU-STEP] ' + json.dumps({
                'step': 'search', 'ms': 0, 'source': 'NinjaCentral', 'ok': True, 'way': 'id:imdb', 'ref': vid, 't': br.iso(when),
                'results': [{'release': release, 'flow': 'sure'}] if isinstance(release, str) else [], **self.dev_field()})
            self.stored_at[line] = when
            self.log.append(line)
        if vid not in self.cached and vid not in self.late_search:
            search_line(self.clock)

        def press(stream):
            self.takes(3.0)
            t = br.iso(self.clock)
            if vid in self.late_search and vid not in self.cached:
                late = self.late_search[vid]
                search_line(self.clock + datetime.timedelta(seconds=late if late is not None else 3600))
            if release == 'limit':
                self.emit_log(f'{t} Failed to download NZB from ninjacentral: 429 Too Many Requests')
                return {'plays': False, 'first_byte_s': 3.0, 'note': 'failure video'}
            if release is None:
                for rel in ('A', 'B'):
                    self.emit_log(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'play_check', 'ref': vid, 'title': rel, 'ok': False,
                                                                     'status': 'blocked', 't': t}))
                return {'plays': False, 'first_byte_s': 3.0, 'note': 'failure video'}
            self.emit_log(f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'play_check', 'ref': vid, 'title': release, 'ok': True,
                                                             'status': 'verified', 't': t_list}))
            if vid in self.no_played:  # video came, and KaijuFlow's log never holds a played line for it
                return {'plays': True, 'first_byte_s': 3.0, 'note': None}
            line = f'{t} [KAIJU-STEP] ' + json.dumps({'step': 'played', 'title': release, 't': t})
            if vid in self.late_played:  # Docker stores the line 17 ms after the press ends (#295, Girlfriends S04E04)
                self.stored_at[line] = self.clock + datetime.timedelta(milliseconds=17)
            self.emit_log(line)
            return {'plays': True, 'first_byte_s': 3.0, 'note': None}
        return brainrun.check_visit_answer(got, press, pause_s, self.sleep, step)

    def dev_field(self):
        return {'dev': True} if self.dev else {}

    def emit_log(self, line):
        """Appends a Kaiju log line and notifies any active log follower (#1006)."""
        self.log.append(line)
        for fn in list(self._log_listeners):
            fn(line)

    def follow_logs(self, container, since, on_line):
        if container not in testbed.TEST_CONTAINERS:
            raise ValueError('not a test container: ' + container)
        self.calls.append(('follow-logs', container))
        self._log_listeners.append(on_line)
        world = self

        class Handle:
            def stop(self):
                if on_line in world._log_listeners:
                    world._log_listeners.remove(on_line)
        return Handle()

    def provider_connections(self):
        return self.conn_counts() if self.conn_counts else {'kaiju': 0, 'altmount': 0}

    def distributor_open(self):
        return None

    def logs(self, container, since):
        if container not in testbed.TEST_CONTAINERS:
            raise ValueError('not a test container: ' + container)
        stored = [line for line in self.log if self.stored_at.get(line, self.clock) <= self.clock]
        return '\n'.join(line for line in stored if line[:24] >= since[:24]) if container == brainrun.KF_CONTAINER else ''

    def secret_values(self):
        return []

    def check_answers(self):  # the check's store holds no answer here (FailedPlayWorld, test_evidence.py, fills one)
        return None

    def standin_lines(self):
        return []

    def altmount_file(self, path):
        return None

    def title_facts(self, title):  # TMDB's facts of a title, its soup's (#426): none in this world
        return None

    def title_runtime(self, title):  # TMDB's length of a title (#611): not known in this world
        return None

    def search_flow_version(self, commit):
        return None

    def search_memory(self):
        return None

    def title_names(self, title):
        if title[1] in self.other_names and self.other_names[title[1]] is None:
            raise pool.TmdbError('TMDB answered HTTP 503 to /find/' + title[1])  # as quickcheck.tmdb_names does
        return list(self.other_names.get(title[1], []))


def check_cfg(case):
    root = tempdir(case)
    return dict(name='quick-check', runs_root=root, test_dir=os.path.join(root, 'td'), indexers=['ninjacentral'], browse_pause=5,
                ledger=os.path.join(root, 'titles-played.json'), user_id='u', cases=os.path.join(tempdir(case), 'cases'))


def run_check(cfg, world):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = brainrun.quick_check_command(cfg, world)
    return code, out.getvalue()


def progress_lines(folder):
    """The check's progress file (#496), one string per line."""
    return read(os.path.join(folder, brainrun.PROGRESS)).splitlines()


class ProgressLogTest(unittest.TestCase):
    """#496: a check writes its lines into its folder as it goes (progress.log), as well as to stdout, so the status
    board reads what it is doing now: each step as it starts, each finished title's line, and how it ended."""

    def test_a_quick_check_writes_each_step_and_each_titles_line_as_it_goes(self):
        cfg, seen = check_cfg(self), {}
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')

        class Watched(CheckWorld):
            def check_visit(self, kind, vid, pause_s, step=None):  # what the file says while the title plays
                seen[vid] = progress_lines(folder)
                return super().check_visit(kind, vid, pause_s, step)
        code, out = run_check(cfg, Watched())
        self.assertEqual(code, 0, out)
        lines = progress_lines(folder)
        self.assertEqual(lines[:4], ['10:00:00 [0/?] quick check started', '10:00:00 [0/?] > draw',
                                     '10:00:00 [0/5] titles: 0 of 5 done', '10:00:00 [0/5] > reset'])
        first = [ln for ln in lines if 'First Film' in ln]
        self.assertEqual(first, ['10:00:20 [0/5] > list: First Film', '10:00:22 [0/5] > Browse pause: First Film',
                                 '10:00:27 [0/5] > press of Best: First Film',
                                 '10:00:30 [0/5] > log wait: First Film',  # its lines read once KaijuFlow wrote them
                                 '10:00:30 [1/5] First Film: video list 2.0 s start 3.0 s'])
        self.assertEqual(lines[lines.index(first[-1]) + 1], '10:00:30 [1/5] titles: 1 of 5 done')  # the titles drawn
        self.assertEqual(lines[-2:], ['10:01:10 [5/5] > the ending: report, Diagnosis',
                                      '10:01:10 [5/5] ended: pass, exit 0: Pass: 0 fails in 5 titles (5 gave the right video, 0 had nothing to show).'])
        for line in lines:  # every line goes to stdout too, as it is written
            self.assertIn(line + '\n', out)
        # while the third title plays, the second's line is in the file already
        self.assertIn('[2/5] Second Film: video', '\n'.join(seen['tt0000003']))
        self.assertEqual(seen['tt0000003'][-1], '10:00:40 [2/5] > list: Old Film')

    def test_a_check_cut_by_the_cap_rule_ends_with_no_verdict_and_its_exit(self):
        cfg = check_cfg(self)
        code, out = run_check(cfg, CheckWorld(plays={'tt0000002': 'limit'}))
        self.assertEqual(code, brainrun.EXIT_NO_VERDICT, out)
        lines = progress_lines(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check'))
        self.assertRegex(lines[-1], r'^\S+ \[2/5\] ended: NULL, exit 2: ')


FALLON = os.path.join(HERE, 'fixtures', '2026-12-03-full-check-cases', '21-the-tonight-show-s03e41')


def captured_visit(folder, play, change=lambda text: text):
    """A captured play (an evidence folder) collected again as a check collects it (brainrun.collect_check_visit), from
    its step lines (`change`d), with `play` as what the press brought."""
    meta = json.loads(read(folder, 'evidence.json'))
    lines = [json.loads(line) for line in change(read(folder, 'steps.jsonl')).splitlines() if line.strip()]
    times = iter([br.parse_ts(meta['t_start']), br.parse_ts(meta['t_end'])])

    class Captured:
        def now(self):
            return next(times)

        def sleep(self, s):
            pass

        def logs(self, container, since):
            return '\n'.join(f"{s['t']} [KAIJU-STEP] {json.dumps(s)}" for s in lines) if container == brainrun.KF_CONTAINER else ''

        def check_visit(self, kind, vid, pause_s, step=None):
            return {'list_status': 200, 'list_s': 2.0, 'note': None, 'sources': meta['outcome']['sources'], 'best': True, 'play': play}
    return brainrun.collect_check_visit({'browse_pause': 5, 'indexers': ['ninjacentral']}, Captured(), meta['title'], {})


class SearchedNamesTest(unittest.TestCase):
    """#611: a release named by a name KaijuFlow searched the title by is the right title."""

    def judged(self, change=lambda text: text):
        v = captured_visit(FALLON, {'plays': True, 'first_byte_s': 0.01, 'note': None}, change)
        return qc.judge(v, names=lambda: ['The Tonight Show'])  # TMDB's other names do not fit it

    def test_an_episode_released_under_the_short_name_kaijuflow_searched_by_is_right(self):
        o = self.judged()
        self.assertEqual((o['outcome'], o['why']), ('played', ''))

    def test_a_searched_name_never_fails_an_episode_its_number_or_its_file_proves(self):
        # Frieren S01E33 as fansubs name it: the searched name reads "S2" as a pack of season 2 (spec review of #611)
        title = ['series', 'tt22248376:1:33', "Frieren: Beyond Journey's End S01E33", 'anime', '2026-02-13']
        numbers = [{'episode': 5, 'names': ['Sousou no Frieren S2']}]
        for played in ({'title': '[SubsPlease] Sousou no Frieren S2 - 05 (1080p)', 'numbers': numbers},
                       {'title': 'Sousou.no.Frieren.S2.1080p', 'video': 'Frieren.Beyond.Journeys.End.S01E33.1080p.mkv'}):
            v = visit(title=title, steps=[{'step': 'played', **played}])
            for asked in ([], ['Sousou no Frieren']):
                self.assertEqual(qc.judge({**v, 'asked_names': asked}, names=lambda: [])['why'], '', (played, asked))
        wrong = visit(title=title, steps=[{'step': 'played', 'title': '[SubsPlease] Sousou no Frieren S2 - 06 (1080p)', 'numbers': numbers}])
        self.assertEqual(qc.judge({**wrong, 'asked_names': ['Sousou no Frieren']}, names=lambda: [])['outcome'], 'fail')

    def test_another_night_under_that_short_name_is_the_wrong_title(self):
        o = self.judged(lambda text: text.replace('Jimmy.Fallon.2016.03.14', 'Jimmy.Fallon.2016.03.15'))
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn('the wrong title played: Jimmy.Fallon.2016.03.15', o['why'])

    def test_a_name_kept_for_proof_only_was_not_searched_by(self):
        # and no ID search found the release, so as a proof name it does not count either (#1088, ProofNamesTest)
        o = self.judged(lambda text: text.replace('"ask": "short"', '"ask": "proof"').replace('"way": "id:', '"way": "name:'))
        self.assertEqual(o['outcome'], 'fail')


CRAYON = os.path.join(HERE, 'fixtures', '2026-12-18-proof-name', '03-crayon-shinchan-the-movie')


class ProofNamesTest(unittest.TestCase):
    """#1088: a release named by a name Codename: Kaiju held for proof only is the right title when an ID search of the
    drawn title found it, and only then."""

    OTHER_LABEL = 'Action Kamen VS Leotard Devil'  # a label that does not itself start with a short name of the series

    def judged(self, change=lambda text: text, names=lambda: [], label=None):
        v = captured_visit(CRAYON, {'plays': True, 'first_byte_s': 0.01, 'note': None}, change)
        v['title'][2] = label or v['title'][2]
        return qc.judge(v, names=names)

    def test_the_drawn_film_under_a_proof_only_name_that_its_id_search_found_is_right(self):
        o = self.judged()
        self.assertEqual((o['outcome'], o['why']), ('played', ''))

    @staticmethod
    def by_name_only(text):
        """The play with every ID search's finds made a name search's."""
        return text.replace('"way": "id:', '"way": "name:')

    @staticmethod
    def other_film(short, held=None):
        """The play with the series' next film (1994) released under `short`, which the title holds for proof only, beside
        its other names (or only `held`, [(name, from)])."""
        def change(text):
            out = []
            for line in text.splitlines():
                s = json.loads(line.replace('Crayon.Shin-CHAN.ACTION.KAMEN.vs.HAIGURE.MAOU.(1993)',
                                            short.replace(' ', '.') + '.(1994).Buriburi.Oukoku.no.Hihou'))
                if 'other_names' in s:
                    rest = s['other_names'] if held is None else [{'name': n, 'from': f, 'ask': 'proof'} for n, f in held]
                    s['other_names'] = [*rest, {'name': short, 'from': 'manami', 'ask': 'proof'}]
                out.append(json.dumps(s))
            return '\n'.join(out)
        return change

    def assert_wrong(self, o, release):
        self.assertEqual(o['outcome'], 'fail')
        self.assertIn(f'the wrong title played: {release}', o['why'])

    def test_the_same_release_found_by_a_name_search_only_is_the_wrong_title(self):
        self.assert_wrong(self.judged(self.by_name_only), 'Crayon.Shin-CHAN.ACTION.KAMEN')

    def test_the_series_next_film_under_a_short_proof_name_no_id_search_found_is_the_wrong_title(self):
        # `Kureshin`, the series' nickname, starts no longer name of the title: only the missing ID search stops it
        for short in ('Crayon Shin-chan', 'Kureshin'):
            with self.subTest(short):
                change = self.other_film(short)
                self.assert_wrong(self.judged(lambda text: self.by_name_only(change(text))), short.replace(' ', '.'))

    def test_the_series_next_film_under_a_short_proof_name_an_id_search_found_is_the_wrong_title(self):
        self.assert_wrong(self.judged(self.other_film('Crayon Shin-chan')), 'Crayon.Shin-chan.(1994)')

    def test_a_short_proof_name_is_held_against_tmdbs_longer_names_too(self):
        longer = 'Crayon Shin-chan: Action Kamen vs Haigure Mao'
        on_the_line = self.other_film('Crayon Shin-chan', [(longer, 'tmdb')])
        self.assert_wrong(self.judged(on_the_line, label=self.OTHER_LABEL), 'Crayon.Shin-chan.(1994)')
        read_by_the_check = self.judged(self.other_film('Crayon Shin-chan', []), names=lambda: [longer], label=self.OTHER_LABEL)
        self.assert_wrong(read_by_the_check, 'Crayon.Shin-chan.(1994)')

    def test_no_proof_name_counts_when_tmdbs_names_could_not_be_read(self):
        # a longer name that would show the short one up may be among those not read
        o = self.judged(self.other_film('Crayon Shin-chan', []), names=lambda: None, label=self.OTHER_LABEL)
        self.assert_wrong(o, 'Crayon.Shin-chan.(1994)')
        self.assertIn("TMDB's other names of the title could not be read", o['why'])

    def test_a_short_proof_name_whose_longer_name_goes_on_in_another_script_is_still_a_short_name(self):
        held = [('Crayon Shin-chan アクション仮面 VS ハイグレ魔王', 'manami'), ('Crayon Shin-chan アクション仮面', 'manami')]
        for names in (held[:1], held[1:]):
            with self.subTest(names):
                self.assert_wrong(self.judged(self.other_film('Crayon Shin-chan', names), label=self.OTHER_LABEL), 'Crayon.Shin-chan.(1994)')

    def test_a_short_proof_name_split_into_words_otherwise_is_still_a_short_name(self):
        held = [('Crayon Shin-chan: Action Kamen vs Haigure Maou', 'manami')]
        self.assert_wrong(self.judged(self.other_film('Crayon Shinchan', held), label=self.OTHER_LABEL), 'Crayon.Shinchan.(1994)')


class VideoWorld(CheckWorld):
    """A check whose presses bring a black 190 s film, read as RealIO reads a press; `runtimes` {title id: TMDB's
    minutes, or the error it raises}."""

    def __init__(self, runtimes=None, **kw):
        super().__init__(**kw)
        self.runtimes = runtimes or {}

    def check_visit(self, kind, vid, pause_s, step=None):
        got = super().check_visit(kind, vid, pause_s, step)
        with open(os.path.join(HERE, 'fixtures', '2026-12-06-video-lengths', 'film.mkv'), 'rb') as f:
            data = f.read()

        def get(url, rng=None, timeout=330, limit=70000):
            if url.endswith('.json'):
                return 200, {}, json.dumps({'streams': [BEST]}).encode(), {'ready': 2.0, 'total': 2.0}
            return 206, {'Content-Range': f'bytes {rng}/{len(data)}'}, data, {'ready': 3.0, 'first_byte': 3.0}
        with mock.patch.object(common, 'get', get), mock.patch.object(brainrun, 'list_base', lambda cfg: 'http://kf'):
            got['play'] = brainrun.RealIO({}).check_visit(kind, vid, 0)['play']
        return got

    def title_runtime(self, title):
        got = self.runtimes.get(title[1])
        if isinstance(got, BaseException):
            raise got
        return got


class WrongLengthTest(unittest.TestCase):
    """#611: a video far too short to be the title is a fail, and a right video never is."""

    def outcomes(self, world):
        cfg = check_cfg(self)
        code, out = run_check(cfg, world)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        return code, json.loads(read(folder, 'raw.json'))['outcomes'], read(folder, 'report.md')

    def test_a_film_played_as_its_three_minute_sample_fails_the_check_in_plain_words(self):
        code, got, report = self.outcomes(VideoWorld(runtimes={'tt0000001': 109}))
        self.assertEqual(code, brainrun.EXIT_FAILS)
        self.assertEqual([o['outcome'] for o in got], ['fail'] + ['played'] * 4)
        self.assertIn('- First Film: too short for the title: the video played runs 3.2 min, the title 109 min (', report)

    def test_a_title_tmdb_gives_no_length_for_is_not_failed_for_it(self):
        code, got, _ = self.outcomes(VideoWorld(runtimes={'tt0000001': None, 'tt0000002': 0,
                                                          'tt0000003': pool.TmdbError('TMDB did not answer')}))
        self.assertEqual((code, [o['outcome'] for o in got]), (0, ['played'] * 5))

    def test_a_video_a_tenth_as_long_as_the_title_is_not_failed(self):
        # one 3-minute cartoon of a half-hour episode TMDB counts as one
        code, got, _ = self.outcomes(VideoWorld(runtimes={'tt0000004:1:2': 30, 'tt0000001': 31}))
        self.assertEqual((code, [o['outcome'] for o in got]), (0, ['played'] * 5))

    def test_a_length_tmdb_could_not_give_is_said_in_the_report(self):
        _, _, report = self.outcomes(VideoWorld(runtimes={'tt0000003': pool.TmdbError('TMDB did not answer')}))
        self.assertIn("TMDB could not be asked for the length of 1 title (Old Film), so a video too short for it was not looked for.", report)
        self.assertNotIn('TMDB could not be asked', self.outcomes(VideoWorld())[2])  # TMDB gives none: nothing went wrong

    def test_a_stop_while_tmdb_is_asked_keeps_the_title_that_played(self):
        cfg = check_cfg(self)
        code, _ = run_check(cfg, VideoWorld(runtimes={'tt0000002': KeyboardInterrupt()}))
        self.assertEqual(code, brainrun.EXIT_INTERRUPTED)
        raw = json.loads(read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'raw.json'))
        self.assertEqual([v['label'] for v in raw['visits']], ['First Film', 'Second Film'])

    def test_the_real_check_asks_tmdb_with_the_test_copys_key(self):
        td = make_copies(self)
        path = os.path.join(td, 'config', 'config.json')
        config = json.loads(read(path))
        config.setdefault('searchConfig', {})['tmdbApiKey'] = 'k'
        with open(path, 'w') as f:
            json.dump(config, f)
        answers = {'/find/tt1': {'movie_results': [{'id': 7}]}, '/movie/7': {'runtime': 109}}

        def http(url, headers):
            return 200, json.dumps(answers[url[len(pool.TMDB):].split('?')[0]]).encode()
        with mock.patch.object(pool.tmdb_getter, '__defaults__', (http,)):
            self.assertEqual(brainrun.RealIO({'test_dir': td}).title_runtime(['movie', 'tt1', 'A', 'popular-film', '2026-01-01']), 109)

    def sample(self, **change):
        return {**json.loads(read(HERE, 'fixtures', '2026-12-02-unabomber-sample', 'visit.json')), **change}

    def test_with_no_length_read_a_video_far_smaller_than_its_source_fails(self):
        o = qc.judge(self.sample())
        self.assertEqual((o['outcome'], o['why']), (
            'fail', "too short for the title: the video played is 0.32 GB of its Source's 25.66 GB, about 1.2 min of the "
                    "title's 101 min (Unabomber.2026.2160p.MULTI.WEB-DL.SDR.H265-AOC)"))
        self.assertEqual(qc.judge(self.sample(runtime_min=None))['outcome'], 'played')
        self.assertEqual(qc.judge(self.sample(found={}))['outcome'], 'played')  # the Source's size not known

    def test_an_episode_out_of_a_pack_is_not_judged_by_the_packs_size(self):
        # Beauty and the Beast S01E02 (2026-12-03T061151Z-full-check): 0.75 GB of a pack of four seasons
        title = ['series', 'tt0092319:1:2', 'Beauty and the Beast S01E02', 'remake', '1987-10-02']

        def play(release):
            return qc.judge(self.sample(title=title, runtime_min=47, found={'NinjaCentral': [[release, 50_000_000_000]]},
                                        play={'plays': True, 'first_byte_s': 1.0, 'size': 750_000_000},
                                        steps=[{'step': 'played', 'source': 'NinjaCentral', 'title': release}]))['outcome']
        self.assertEqual(play('Beauty.and.the.Beast.S01-S04.German.AC3D.DL.1080p.WebHD.x265-'), 'played')
        self.assertEqual(play('Beauty.and.the.Beast.S01E01-E22.1080p.WEB'), 'played')
        self.assertEqual(play('Beauty.and.the.Beast.S01E02-22.1080p.WEB'), 'played')
        self.assertEqual(play('Beauty and the Beast - S01E02 ~ 22 [1080p]'), 'played')
        self.assertEqual(play('Beauty.and.the.Beast.S01E02.1080p.WEB'), 'fail')  # one episode's own release

    def test_a_film_out_of_a_collection_is_not_judged_by_the_collections_size(self):
        def play(release):
            return qc.judge(self.sample(title=['movie', 'tt0055928', 'Dr. No', 'rare-film', '1962-10-07'], runtime_min=110,
                                        found={'NinjaCentral': [[release, 200_000_000_000]]},
                                        play={'plays': True, 'first_byte_s': 1.0, 'size': 8_000_000_000},
                                        steps=[{'step': 'played', 'source': 'NinjaCentral', 'title': release}]))['outcome']
        self.assertEqual(play('Dr.No.1962.James.Bond.Collection.1080p.BluRay'), 'played')
        self.assertEqual(play('Dr.No.1962-2021.James.Bond.1080p.BluRay'), 'played')
        self.assertEqual(play('Dr.No.1962.2160p.BluRay'), 'fail')

    def test_the_titles_length_is_tmdbs_for_the_film_or_the_episode_itself(self):
        answers = {'/find/tt1?external_source=imdb_id': (200, {'movie_results': [{'id': 7}], 'tv_results': []}),
                   '/movie/7': (200, {'runtime': 109}),
                   '/find/tt2?external_source=imdb_id': (200, {'movie_results': [], 'tv_results': [{'id': 8}]}),
                   '/tv/8/season/3/episode/4': (200, {'runtime': 22})}

        def get(path):
            return answers.get(path, (404, None))
        self.assertEqual(qc.tmdb_runtime(get, ['movie', 'tt1', 'A', 'popular-film', '2026-01-01']), 109)
        self.assertEqual(qc.tmdb_runtime(get, ['series', 'tt2:3:4', 'B S03E04', 'popular-episode', '2026-01-01']), 22)
        self.assertIsNone(qc.tmdb_runtime(get, ['series', 'tt2:3:5', 'B S03E05', 'popular-episode', '2026-01-01']))
        for down in ('/find/tt1?external_source=imdb_id', '/movie/7'):
            with self.subTest(down=down), self.assertRaisesRegex(pool.TmdbError, 'HTTP 429'):
                qc.tmdb_runtime(lambda path: (429, None) if path == down else get(path), ['movie', 'tt1', 'A', 'popular-film', '2026-01-01'])


class SlowStartTest(unittest.TestCase):
    """#612: every start over 20 s is listed with what it waited on; it is no fail."""
    LOTR = ['movie', 'tt0120737', 'The Lord of the Rings: The Fellowship of the Ring', 'popular-film', '2001-12-18']

    def visit(self, first_byte=31.8, change=lambda text: text):
        log = change(read(HERE, 'fixtures', '2026-12-03-stuck-download', 'kaijuflow-test.log'))
        times = iter([br.parse_ts('2026-12-03T06:12:16.210Z'), br.parse_ts('2026-12-03T06:12:57.000Z')])

        class Captured:
            def now(self):
                return next(times)

            def sleep(self, s):
                pass

            def logs(self, container, since):
                return log if container == brainrun.KF_CONTAINER else ''

            def check_visit(self, kind, vid, pause_s, step=None):
                return {'list_status': 200, 'list_s': 3.55, 'note': None, 'sources': 337, 'best': True,
                        'play': {'plays': True, 'first_byte_s': first_byte, 'note': None}}
        return brainrun.collect_check_visit({'browse_pause': 5, 'indexers': ['ninjacentral']}, Captured(), self.LOTR, {})

    def section(self, v):
        o = qc.judge(v)
        self.assertEqual((o['outcome'], o['slow']), ('played', False))
        report = qc.render_report(check_record(visits=[v]), [o])
        return report.split('## Starts over 20 s')[1].split('\n## ')[0].split('\n')[2:-1]

    def test_a_start_over_20_s_is_listed_with_what_it_waited_on(self):
        self.assertEqual(self.section(self.visit()), [
            '- The Lord of the Rings: The Fellowship of the Ring: video 31.80 s after the press. It waited on: an NZB download '
            '23.0 s, AltMount 6.5 s, Health checks 2.1 s.'])

    def test_time_spent_on_a_source_that_then_failed_is_said_so(self):
        # the same play told with #2 failing in AltMount 3 s before another Source's video
        def failed(text):
            lines = text.splitlines()
            played = next(i for i, ln in enumerate(lines) if '"step":"played"' in ln)
            body = json.loads(lines[played].split('[KF-STEP] ')[1])
            fail = {**body, 'step': 'play_failed', 'ok': False, 'reason': 'refused', 't': '2026-12-03T06:12:56.400Z'}
            lines[played] = lines[played].replace('seedpool', 'OTHER')
            return '\n'.join(lines[:played] + ['2026-12-03T06:12:56.400000000Z [KF-STEP] ' + json.dumps(fail)] + lines[played:])
        [line] = self.section(self.visit(change=failed))
        self.assertIn('an NZB download 23.0 s, a Source that then failed 6.6 s, Health checks 2.1 s.', line)

    def test_what_no_line_explains_is_said_not_known(self):
        [line] = self.section(self.visit(change=lambda t: '\n'.join(ln for ln in t.splitlines() if 'NZB from indexer' not in ln)))
        self.assertIn('It waited on: not known 23.1 s, AltMount 6.5 s', line)

    def test_a_step_line_it_cannot_read_never_stops_the_check(self):
        [line] = self.section(self.visit(change=lambda t: t.replace('"step":"import_wait","source":"NinjaCentral","ms":6400',
                                                                    '"step":"import_wait","source":"NinjaCentral","ms":"?"')))
        self.assertTrue(line.endswith('video 31.80 s after the press. What it waited on was not kept.'), line)

    def test_a_start_of_20_s_or_less_is_not_listed(self):
        self.assertEqual(self.section(self.visit(first_byte=20.0)), ['None.'])


class PrepareAndUnravelTest(unittest.TestCase):
    """#1300: keep prepare step lines and report Prepare / Unravel / AltMount ms and archive kind on every play."""

    def prepare_section(self, check, outcomes):
        report = qc.render_report(check, outcomes)
        self.assertIn('## Prepare & Unravel\n\n', report)
        return report.split('## Prepare & Unravel\n\n', 1)[1].split('\n\n## ', 1)[0]

    def test_kept_steps_retains_unscramble_upload_import_wait_and_first_byte_and_drops_foreign(self):
        for step in ('unscramble', 'upload', 'import_wait', 'first_byte'):
            self.assertIn(step, qc.KEPT_STEPS)
        steps = [
            {'step': 'play_check', 'ref': 'tt1', 'title': 'Other.Film.2020', 'ok': True, 'status': 'verified', 't': '2026-12-20T10:00:00.000Z'},
            {'step': 'unscramble', 'title': 'Other.Film.2020', 'ms': 999, 'ok': True, 'result': 'unscrambled', 'parts': 12, 't': '2026-12-20T10:00:01.000Z'},
            {'step': 'import_wait', 'title': 'Other.Film.2020', 'ms': 888, 'ok': True, 't': '2026-12-20T10:00:02.000Z'},
            {'step': 'play_check', 'ref': 'tt2', 'title': 'Own.Film.2024', 'ok': True, 'status': 'verified_stored', 't': '2026-12-20T10:00:03.000Z'},
            {'step': 'unscramble', 'ref': 'tt2', 'title': 'Own.Film.2024', 'ms': 45, 'ok': True, 'result': 'not-scrambled', 'parts': 0, 't': '2026-12-20T10:00:04.000Z'},
            {'step': 'upload', 'ref': 'tt2', 'title': 'Own.Film.2024', 'ms': 30, 'ok': True, 't': '2026-12-20T10:00:05.000Z'},
            {'step': 'import_wait', 'ref': 'tt2', 'title': 'Own.Film.2024', 'ms': 300, 'ok': True, 't': '2026-12-20T10:00:06.000Z'},
            {'step': 'first_byte', 'ref': 'tt2', 'title': 'Own.Film.2024', 'ms': 15, 'ok': True, 't': '2026-12-20T10:00:07.000Z'},
            {'step': 'played', 'title': 'Own.Film.2024', 'ms': 0, 'ok': True, 't': '2026-12-20T10:00:08.000Z'},
            {'step': 'first_byte', 'ref': 'tt999', 'title': 'Third.Film.2021', 'ms': 50, 'ok': True, 't': '2026-12-20T10:00:09.000Z'},
        ]
        kept = qc.visit_steps(steps, 'tt2', '2026-12-20T10:00:01.000Z')
        self.assertEqual([s['step'] for s in kept], ['play_check', 'unscramble', 'upload', 'import_wait', 'first_byte', 'played'])

    def test_fast_start_reports_prepare_unravel_altmount_ms_and_archive_kind_without_waited(self):
        # Fast start <= 20 s: visit['waited'] is None, yet report.md still prints per-play breakdown from kept steps.
        title = ['movie', 'tt1000010', 'KaijuFlow PlayTime log-ok', 'popular-film', '2026-03-01']
        steps = qc.visit_steps(step_lines('kaijuflow-best-dead-first.txt'), 'tt1000010', '2026-11-23T20:35:11.000Z')
        v = {**visit(title=title, steps=steps, first_byte=3.5), 'id': 'tt1000010', 'waited': None}
        o = qc.judge(v)
        self.assertEqual(o['prepare'], {'prepare_ms': 2, 'unravel_ms': 0, 'altmount_ms': 2, 'archive_kind': 'plain'})
        report = qc.render_report(check_record(visits=[v]), [o])
        self.assertIn('## Starts over 20 s', report)
        self.assertIn('| KaijuFlow PlayTime log-ok | played | plain | 2 ms | 0 ms | 2 ms |', report)
        self.assertIn('Typical prepare: 2 ms (median of 1 play; Unravel 0 ms, Backend 2 ms).', report)

    def test_the_reactors_own_prepare_in_its_play_check_is_counted_once(self):
        # #1314: from 0.9.0 on the whole prepare happens in play_check, and import_wait after it is a library hit
        title = ['movie', 'tt9', 'Reactor Film', 'popular-film', '2024-01-01']
        name = 'Reactor.Film.2024'
        times = {'parse_ms': 40, 'gate_ms': 2000, 'archive_ms': 900, 'duration_ms': 60}
        check = {'step': 'play_check', 'ref': 'tt9', 'title': name, 'ok': True, 'status': 'verified_stored', 'archive_kind': 'rar5',
                 **times, 'ms': 2600, 't': '2026-12-20T10:00:03.000Z'}
        hit = {'step': 'import_wait', 'ref': 'tt9', 'title': name, 'ms': 6, 'ok': True, 'includes_upload': True, 'library_hit': True,
               'archive_kind': 'rar5', 't': '2026-12-20T10:00:04.000Z'}
        first = {'step': 'first_byte', 'ref': 'tt9', 'title': name, 'ms': 30, 'ok': True, 't': '2026-12-20T10:00:05.000Z'}
        other = {**check, 'title': 'Other.Film.2020', 'gate_ms': 9000}
        old = {k: v for k, v in check.items() if k not in times}  # 0.8.0's check, which prepared nothing

        def said(*steps):
            v = {**visit(title=title, steps=list(steps), first_byte=3.5), 'id': 'tt9', 'waited': None}
            return v, qc.judge(v)
        for name_, steps, want in (
                ('prepared in the check', (other, check, hit, first), 2136),  # 40 + the longer of 2000 and 900 + 60, + 6 + 30
                ('the archive took longer', ({**check, 'archive_ms': 2500}, hit, first), 2636),
                ('prepared in import_wait', ({**old, 'library_hit': True}, {**hit, **times, 'ms': 2110}, first), 2140),
                ("0.8.0's check", (old, hit, first), 36)):
            with self.subTest(name_):
                v, o = said({'step': 'played', 'title': name, 'ms': 0, 'ok': True, 't': '2026-12-20T10:00:06.000Z'}, *steps)
                self.assertEqual((o['prepare']['prepare_ms'], o['prepare']['altmount_ms']), (want, want))
        v, o = said(check, hit, first, {'step': 'played', 'title': name, 'ms': 0, 'ok': True, 't': '2026-12-20T10:00:06.000Z'})
        sec = self.prepare_section(check_record(visits=[v]), [o])
        self.assertIn('| Title | Outcome | Archive | Prepare | Unravel | Backend |', sec)
        self.assertIn('Typical prepare: 2136 ms (median of 1 play; Unravel -, Backend 2136 ms).', sec)

    def test_upload_counted_unless_import_wait_includes_upload(self):
        base_title = ['movie', 'tt1', 'Upload Film', 'popular-film', '2024-01-01']
        rel = 'Upload.Film.2024.1080p.WEB'
        separate = [
            {'step': 'play_check', 'ref': 'tt1', 'title': rel, 'ok': True, 'status': 'verified', 't': '2026-12-20T10:00:01.000Z'},
            {'step': 'unscramble', 'ref': 'tt1', 'title': rel, 'ms': 10, 'ok': True, 'result': 'not-scrambled', 'parts': 0, 't': '2026-12-20T10:00:02.000Z'},
            {'step': 'upload', 'ref': 'tt1', 'title': rel, 'ms': 120, 'ok': True, 't': '2026-12-20T10:00:03.000Z'},
            {'step': 'import_wait', 'ref': 'tt1', 'title': rel, 'ms': 400, 'ok': True, 't': '2026-12-20T10:00:04.000Z'},
            {'step': 'first_byte', 'ref': 'tt1', 'title': rel, 'ms': 30, 'ok': True, 't': '2026-12-20T10:00:05.000Z'},
            {'step': 'played', 'title': rel, 'ms': 0, 'ok': True, 't': '2026-12-20T10:00:06.000Z'},
        ]
        v_sep = {**visit(title=base_title, steps=separate, first_byte=2.0), 'id': 'tt1'}
        o_sep = qc.judge(v_sep)
        self.assertEqual(o_sep['prepare'], {'prepare_ms': 560, 'unravel_ms': 10, 'altmount_ms': 550, 'archive_kind': 'plain'})

        combined = [dict(s, includes_upload=True) if s['step'] == 'import_wait' else s for s in separate]
        v_inc = {**visit(title=base_title, steps=combined, first_byte=2.0), 'id': 'tt1'}
        o_inc = qc.judge(v_inc)
        self.assertEqual(o_inc['prepare'], {'prepare_ms': 440, 'unravel_ms': 10, 'altmount_ms': 430, 'archive_kind': 'plain'})

    def test_missing_zero_partial_and_malformed_steps_handled_cleanly(self):
        t = ['movie', 'tt1', 'Edge Film', 'popular-film', '2024-01-01']
        rel = 'Edge.Film.2024.1080p.WEB'
        # Missing steps completely
        v_empty = {**visit(title=t, steps=[], sources=0, best=False), 'id': 'tt1'}
        o_empty = qc.judge(v_empty)
        self.assertEqual(o_empty['prepare'], {'prepare_ms': None, 'unravel_ms': None, 'altmount_ms': None, 'archive_kind': 'unknown'})

        # Zero ms steps stay 0 ms, not None
        zero_steps = [
            {'step': 'play_check', 'ref': 'tt1', 'title': rel, 'ok': True, 'status': 'verified'},
            {'step': 'unscramble', 'ref': 'tt1', 'title': rel, 'ms': 0, 'ok': True, 'result': 'not-scrambled', 'parts': 0},
            {'step': 'import_wait', 'ref': 'tt1', 'title': rel, 'ms': 0, 'ok': True, 'includes_upload': True},
            {'step': 'first_byte', 'ref': 'tt1', 'title': rel, 'ms': 0, 'ok': True},
            {'step': 'played', 'title': rel, 'ms': 0, 'ok': True},
        ]
        v_zero = {**visit(title=t, steps=zero_steps, first_byte=0.5), 'id': 'tt1'}
        o_zero = qc.judge(v_zero)
        self.assertEqual(o_zero['prepare'], {'prepare_ms': 0, 'unravel_ms': 0, 'altmount_ms': 0, 'archive_kind': 'plain'})

        # Partial steps: only unscramble present, no AltMount steps
        partial_steps = [{'step': 'unscramble', 'ref': 'tt1', 'title': rel, 'ms': 150, 'ok': True, 'result': 'unscrambled', 'parts': 10}]
        v_part = {**visit(title=t, steps=partial_steps, plays=False), 'id': 'tt1'}
        o_part = qc.judge(v_part)
        self.assertEqual(o_part['prepare'], {'prepare_ms': 150, 'unravel_ms': 150, 'altmount_ms': None, 'archive_kind': 'scrambled-rar5'})

        # Malformed ms values are ignored cleanly without crashing
        bad_steps = [
            {'step': 'unscramble', 'ref': 'tt1', 'title': rel, 'ms': '?', 'ok': True, 'result': 'not-scrambled', 'parts': 0},
            {'step': 'upload', 'ref': 'tt1', 'title': rel, 'ms': True, 'ok': True},
            {'step': 'import_wait', 'ref': 'tt1', 'title': rel, 'ms': -5, 'ok': True},
            {'step': 'first_byte', 'ref': 'tt1', 'title': rel, 'ms': 12, 'ok': True},
            {'step': 'played', 'title': rel, 'ms': 0, 'ok': True},
        ]
        v_bad = {**visit(title=t, steps=bad_steps, first_byte=1.0), 'id': 'tt1'}
        o_bad = qc.judge(v_bad)
        self.assertEqual(o_bad['prepare'], {'prepare_ms': 12, 'unravel_ms': None, 'altmount_ms': 12, 'archive_kind': 'unknown'})

        sec = self.prepare_section(check_record(visits=[v_empty, v_zero, v_part, v_bad]), [o_empty, o_zero, o_part, o_bad])
        self.assertIn('| Edge Film | fail | unknown | - | - | - |', sec)
        self.assertIn('| Edge Film | played | plain | 0 ms | 0 ms | 0 ms |', sec)
        self.assertIn('| Edge Film | fail | scrambled-rar5 | 150 ms | 150 ms | - |', sec)
        self.assertIn('| Edge Film | played | unknown | 12 ms | - | 12 ms |', sec)

    def test_regeneration_uses_played_release_steps_from_real_scrambled_rar5_fixture(self):
        # Real Pan's Labyrinth capture: 2 earlier failed sources (FraMeSToR) + 3rd played scrambled RAR5 (playBD)
        folder = os.path.join(HERE, 'fixtures', '2026-12-01-same-name-refusal', '01-pan-s-labyrinth-check')
        raw_steps = [json.loads(line) for line in read(folder, 'steps.jsonl').splitlines() if line.strip()]
        kept = qc.visit_steps(raw_steps, 'tt0457430', '2026-12-01T22:16:50.000Z')
        title = ['movie', 'tt0457430', "Pan's Labyrinth", 'rare-film', '2006-10-11']
        v = {**visit(title=title, steps=kept, first_byte=18.5), 'id': 'tt0457430', 'waited': None}
        o = qc.judge(v, names=lambda: ['El laberinto del fauno'])
        self.assertEqual(o['outcome'], 'played')
        # Played source (playBD): unscramble 5054 ms (unscrambled, 131 parts), import_wait 5542 ms, first_byte 13 ms
        self.assertEqual(o['prepare'], {'prepare_ms': 10609, 'unravel_ms': 5054, 'altmount_ms': 5555, 'archive_kind': 'scrambled-rar5'})
        sec = self.prepare_section(check_record(visits=[v]), [o])
        self.assertIn("| Pan's Labyrinth | played | scrambled-rar5 | 10609 ms | 5054 ms | 5555 ms |", sec)

    def test_real_stuck_download_log_reports_both_starts_over_20s_and_prepare_breakdown(self):
        # End-to-end through collect_check_visit -> starts.waited -> judge -> render_report (slow start + fast start)
        slow_v = SlowStartTest().visit(first_byte=31.8)
        slow_o = qc.judge(slow_v)
        fast_v = SlowStartTest().visit(first_byte=9.5)
        fast_o = qc.judge(fast_v)
        self.assertIsNotNone(slow_v['waited'])
        # #1300: collect_check_visit computes waited on every played visit; Starts over 20 s still excludes <= 20 s
        self.assertIsNotNone(fast_v['waited'])
        # LOTR log: play_check verified_stored, unscramble 114 ms (not-scrambled), import_wait 6400 ms, first_byte 84 ms
        want = {'prepare_ms': 6598, 'unravel_ms': 114, 'altmount_ms': 6484, 'archive_kind': 'rar5'}
        self.assertEqual(slow_o['prepare'], want)
        self.assertEqual(fast_o['prepare'], want)
        report = qc.render_report(check_record(visits=[slow_v, fast_v]), [slow_o, fast_o])
        starts_sec = report.split('## Starts over 20 s')[1].split('\n## ')[0]
        self.assertIn('video 31.80 s after the press. It waited on: an NZB download 23.0 s, AltMount 6.5 s, Health checks 2.1 s.', starts_sec)
        self.assertNotIn('9.50 s', starts_sec)
        prep_sec = report.split('## Prepare & Unravel\n\n', 1)[1].split('\n\n## ', 1)[0]
        self.assertEqual(prep_sec.count('| The Lord of the Rings: The Fellowship of the Ring | played | rar5 | 6598 ms | 114 ms | 6484 ms |'), 2)

    def test_fallbacks_to_imports_and_waited_when_prepare_steps_are_absent(self):
        t = ['movie', 'tt1', 'Legacy Film', 'popular-film', '2024-01-01']
        rel = 'Legacy.Film.2024.1080p.WEB'
        v_imp = {
            **visit(title=t, steps=[{'step': 'play_check', 'ref': 'tt1', 'title': rel, 'ok': True, 'status': 'verified'},
                                    {'step': 'played', 'title': rel, 'ms': 0, 'ok': True}], first_byte=4.0),
            'id': 'tt1',
            'imports': [{'name': f'{rel}.kj-1234abcd-0123456789abcdef', 'seconds': 2.345, 'ok': True}],
        }
        o_imp = qc.judge(v_imp)
        self.assertEqual(o_imp['prepare'], {'prepare_ms': 2345, 'unravel_ms': None, 'altmount_ms': 2345, 'archive_kind': 'plain'})

        v_wait = {
            **visit(title=t, steps=[{'step': 'played', 'title': rel, 'ms': 0, 'ok': True}], first_byte=25.0),
            'id': 'tt1',
            'waited': [['AltMount', 6.5], ['Unscramble', 2.0]],
        }
        o_wait = qc.judge(v_wait)
        self.assertEqual(o_wait['prepare'], {'prepare_ms': 8500, 'unravel_ms': 2000, 'altmount_ms': 6500, 'archive_kind': 'unknown'})

    def test_all_seven_archive_kinds_classified_and_rendered_in_report(self):
        cases = [
            ('Plain Film', 'plain',
             [{'step': 'play_check', 'ref': 'tt1', 'title': 'Plain.Film.2024.001.1080p.WEB', 'ok': True, 'status': 'verified'},
              {'step': 'unscramble', 'ref': 'tt1', 'title': 'Plain.Film.2024.001.1080p.WEB', 'ms': 1, 'ok': True, 'result': 'not-scrambled', 'parts': 0},
              {'step': 'import_wait', 'ref': 'tt1', 'title': 'Plain.Film.2024.001.1080p.WEB', 'ms': 100, 'ok': True, 'includes_upload': True},
              {'step': 'played', 'title': 'Plain.Film.2024.001.1080p.WEB', 'ms': 0, 'ok': True}], {}, True),
            ('Rar5 Film', 'rar5',
             [{'step': 'play_check', 'ref': 'tt2', 'title': 'Rar5.Film.2024.1080p.REMUX', 'ok': True, 'status': 'verified_stored'},
              {'step': 'unscramble', 'ref': 'tt2', 'title': 'Rar5.Film.2024.1080p.REMUX', 'ms': 5, 'ok': True, 'result': 'not-scrambled', 'parts': 0},
              {'step': 'import_wait', 'ref': 'tt2', 'title': 'Rar5.Film.2024.1080p.REMUX', 'ms': 300, 'ok': True, 'includes_upload': True},
              {'step': 'played', 'title': 'Rar5.Film.2024.1080p.REMUX', 'ms': 0, 'ok': True}], {}, True),
            ('Scrambled Film', 'scrambled-rar5',
             [{'step': 'play_check', 'ref': 'tt3', 'title': 'Scrambled.Film.2024.2160p', 'ok': True, 'status': 'verified_stored'},
              {'step': 'unscramble', 'ref': 'tt3', 'title': 'Scrambled.Film.2024.2160p', 'ms': 2500, 'ok': True, 'result': 'unscrambled', 'parts': 80},
              {'step': 'import_wait', 'ref': 'tt3', 'title': 'Scrambled.Film.2024.2160p', 'ms': 400, 'ok': True, 'includes_upload': True},
              {'step': 'played', 'title': 'Scrambled.Film.2024.2160p', 'ms': 0, 'ok': True}], {}, True),
            ('Rar4 Film', 'rar4',
             [{'step': 'play_check', 'ref': 'tt4', 'title': 'Rar4.Film.2024.1080p', 'ok': True, 'status': 'verified_stored'},
              {'step': 'unscramble', 'ref': 'tt4', 'title': 'Rar4.Film.2024.1080p', 'ms': 3, 'ok': True, 'result': 'not-scrambled', 'parts': 0},
              {'step': 'play_failed', 'ref': 'tt4', 'title': 'Rar4.Film.2024.1080p', 'ok': False, 'reason': 'RAR4 archive'}], {}, False),
            ('SevenZ Film', '7z',
             [{'step': 'play_check', 'ref': 'tt5', 'title': 'SevenZ.Film.2024.7z.001', 'ok': True, 'status': 'verified_stored'},
              {'step': 'unscramble', 'ref': 'tt5', 'title': 'SevenZ.Film.2024.7z.001', 'ms': 2, 'ok': True, 'result': 'not-scrambled', 'parts': 0},
              {'step': 'import_wait', 'ref': 'tt5', 'title': 'SevenZ.Film.2024.7z.001', 'ms': 500, 'ok': True, 'includes_upload': True},
              {'step': 'played', 'title': 'SevenZ.Film.2024.7z.001', 'ms': 0, 'ok': True}], {}, True),
            ('Split Film', '.001',
             [{'step': 'play_check', 'ref': 'tt6', 'title': 'Split.Film.2024.1080p.mkv.001', 'ok': False, 'status': 'blocked'},
              {'step': 'play_failed', 'ref': 'tt6', 'title': 'Split.Film.2024.1080p.mkv.001', 'ok': False,
               'reason': 'Video cut into plain pieces: AltMount refuses them'}], {}, False),
            ('Encrypted Film', 'encrypted',
             [{'step': 'play_check', 'ref': 'tt7', 'title': 'Encrypted.Film.2024.1080p', 'ok': True, 'status': 'verified_stored'},
              {'step': 'play_failed', 'ref': 'tt7', 'title': 'Encrypted.Film.2024.1080p', 'ok': False,
               'reason': 'failed to open password-protected 7zip archive'}], {}, False),
        ]
        visits, outcomes = [], []
        for idx, (label, want_kind, steps, extra, plays_ok) in enumerate(cases, 1):
            tid = f'tt{idx}'
            t = ['movie', tid, label, 'popular-film', '2024-01-01']
            v = {**visit(title=t, steps=steps, plays=plays_ok, first_byte=2.5), 'id': tid, **extra}
            o = qc.judge(v)
            self.assertEqual(o['prepare']['archive_kind'], want_kind, label)
            visits.append(v)
            outcomes.append(o)
        sec = self.prepare_section(check_record(visits=visits), outcomes)
        for label, want_kind, *_ in cases:
            self.assertIn(f'| {label} |', sec)
            self.assertIn(f'| {want_kind} |', sec)

    def test_numeric_boundaries_slow_start_wait_text_ms_and_scrambled_parts(self):
        # 1. Slow start threshold (limit = SLOW_START_S = 20 s): 0, limit-1 (19), limit (20), limit+1 (21)
        limit = qc.SLOW_START_S
        for start_s, in_slow in ((0.0, False), (limit - 1, False), (limit, False), (limit + 1, True)):
            with self.subTest(boundary='slow_start_s', start_s=start_s):
                rel = 'Boundary.Film.2024.1080p.WEB'
                steps = [
                    {'step': 'play_check', 'ref': 'tt1', 'title': rel, 'ok': True, 'status': 'verified'},
                    {'step': 'unscramble', 'ref': 'tt1', 'title': rel, 'ms': 10, 'ok': True, 'result': 'not-scrambled', 'parts': 0},
                    {'step': 'import_wait', 'ref': 'tt1', 'title': rel, 'ms': 200, 'ok': True, 'includes_upload': True},
                    {'step': 'played', 'title': rel, 'ms': 0, 'ok': True},
                ]
                v = {**visit(title=['movie', 'tt1', 'Boundary Film', 'popular-film', '2024-01-01'], steps=steps, first_byte=start_s),
                     'id': 'tt1', 'waited': [['AltMount', 2.0]] if in_slow else None}
                o = qc.judge(v)
                report = qc.render_report(check_record(visits=[v]), [o])
                starts_sec = report.split('## Starts over 20 s')[1].split('\n## ')[0]
                prep_sec = report.split('## Prepare & Unravel\n\n', 1)[1].split('\n\n## ', 1)[0]
                self.assertEqual('Boundary Film' in starts_sec, in_slow)
                self.assertIn('| Boundary Film | played | plain | 210 ms | 10 ms | 200 ms |', prep_sec)

        # 2. Wait text display threshold (limit = MIN_WAIT_S = 1 s): 0/empty, 0.9 (<limit), 1.0 (limit), 1.1 (>limit)
        self.assertEqual(starts.text([]), '')
        self.assertEqual(starts.text([[starts.ALTMOUNT, 0.0]]), '')
        self.assertEqual(starts.text([[starts.ALTMOUNT, starts.MIN_WAIT_S - 0.1]]), '')
        self.assertEqual(starts.text([[starts.ALTMOUNT, float(starts.MIN_WAIT_S)]]), 'AltMount 1.0 s')
        self.assertEqual(starts.text([[starts.ALTMOUNT, starts.MIN_WAIT_S + 0.1]]), 'AltMount 1.1 s')

        # 3. Valid ms lower bound (limit = 0 ms): None/empty, -1 (limit-1), 0 (limit), 1 (limit+1)
        self.assertIsNone(starts.valid_ms(None))
        self.assertIsNone(starts.valid_ms(-1))
        self.assertEqual(starts.valid_ms(0), 0)
        self.assertEqual(starts.valid_ms(1), 1)
        self.assertEqual(starts.ms_text(None), '-')
        self.assertEqual(starts.ms_text(0), '0 ms')
        self.assertEqual(starts.ms_text(1), '1 ms')

        # 4. Scrambled parts threshold (limit = MIN_SCRAMBLED_PARTS = 2): 0, limit-1 (1), limit (2), limit+1 (3)
        p_limit = starts.MIN_SCRAMBLED_PARTS
        for parts, want_kind in ((0, 'unknown'), (p_limit - 1, 'unknown'), (p_limit, 'scrambled-rar5'), (p_limit + 1, 'scrambled-rar5')):
            with self.subTest(boundary='scrambled_parts', parts=parts):
                v = {'id': 'tt1', 'title': ['movie', 'tt1', 'Parts Film', 'popular-film', '2024-01-01'],
                     'steps': [{'step': 'unscramble', 'ref': 'tt1', 'title': 'Parts.Film.2024', 'ms': 500, 'ok': True,
                                'result': 'read-error', 'parts': parts}]}
                self.assertEqual(starts.archive_kind(v), want_kind)
                report = qc.render_report(check_record(visits=[v]), [qc.judge({**visit(title=v['title'], steps=v['steps'], plays=False), 'id': 'tt1'})])
                self.assertIn(f'| Parts Film | fail | {want_kind} | 500 ms | 500 ms | - |', report)

    def test_same_name_two_nzbs_fixture_uses_winning_attempt_archive_kind_and_sums_prepare(self):
        # 07-an-officer-and-a-spy: same release name tried twice — first failed unscramble (missing-article, 168 parts, 2713 ms),
        # second was not-scrambled (15 ms) and played (import_wait 2474 ms, first_byte 10 ms).
        folder = os.path.join(HERE, 'fixtures', '2026-12-03-same-name-nzbs', '07-an-officer-and-a-spy')
        raw_steps = [json.loads(line) for line in read(folder, 'steps.jsonl').splitlines() if line.strip()]
        kept = qc.visit_steps(raw_steps, 'tt2398149', '2026-12-02T14:11:50.000Z')
        title = ['movie', 'tt2398149', 'An Officer and a Spy', 'rare-film', '2019-11-13']
        v = {**visit(title=title, steps=kept, first_byte=5.2), 'id': 'tt2398149', 'waited': None}
        o = qc.judge(v)
        self.assertEqual(o['outcome'], 'played')
        self.assertEqual(o['prepare'], {'prepare_ms': 5212, 'unravel_ms': 2728, 'altmount_ms': 2484, 'archive_kind': 'rar5'})

    def test_explicit_metadata_fields_and_outcomes_only_report_rendering(self):
        t = ['movie', 'tt1', 'Meta Film', 'popular-film', '2024-01-01']
        for extra, want in (({'encrypted': True}, 'encrypted'), ({'archive_kind': '7z'}, '7z'),
                            ({'format': 'rar4'}, 'rar4'), ({'format': '.001'}, '.001')):
            v = {'id': 'tt1', 'title': t, 'steps': [{'step': 'play_check', 'ref': 'tt1', 'title': 'Meta.Film.2024', **extra}]}
            self.assertEqual(starts.archive_kind(v), want, extra)
        # Outcomes-only render_report (no check['visits']) still renders every play cleanly
        sec = self.prepare_section(check_record(), [outcome('Alpha'), outcome('Beta', 'fail', why='no video', video=False)])
        self.assertIn('| Alpha | played | unknown | - | - | - |', sec)
        self.assertIn('| Beta | fail | unknown | - | - | - |', sec)
        # Empty check (no visits, no outcomes) renders None.
        self.assertEqual(self.prepare_section(check_record(), []), 'None.')

    def test_each_kind_the_yamata_reactor_says_is_read_as_it_is_also_on_a_library_hit(self):
        # The words of distributor/CONTRACT.md's table, as src/backends/kaiju.ts writes them in import_wait.
        with open(os.path.join(HERE, '..', '..', 'distributor', 'CONTRACT.md'), encoding='utf-8') as f:
            table = f.read().split('| `archiveKind` | The video is |\n|---|---|\n')[1].split('\n\n')[0]
        kinds = [kind for row in table.splitlines() for kind in re.findall(r'`([^`]+)`', row.split(' | ')[0])]
        self.assertEqual(sorted(kinds), sorted(['plain', 'rar4', 'scrambled-rar4', 'rar5', 'scrambled-rar5', '7z', '.001', 'encrypted']))
        for kind in kinds:
            for hit in ({}, {'library_hit': True}):
                step = {'step': 'import_wait', 'ref': 'tt1', 'title': 'Film.2024', 'ms': 3, 'ok': True,
                        'includes_upload': True, 'archive_kind': kind, **hit}
                self.assertEqual(starts.archive_kind({'id': 'tt1', 'steps': [step]}), kind, hit)

    def test_collect_check_visit_classifies_real_v080_kf_text_archive_lines(self):
        # Real v0.8.0 logs emit archive format and encryption in plain-text kf_text (healthCheckPipeline.ts),
        # while [KAIJU-STEP] play_check emits only status="verified_stored" or "blocked".
        def run_kf_log(tid, label, kf_log, played=True):
            times = iter([br.parse_ts('2026-12-21T07:20:00.000Z'), br.parse_ts('2026-12-21T07:20:10.000Z')])

            class FakeIO:
                def now(self):
                    return next(times)

                def sleep(self, s):
                    pass

                def logs(self, container, since):
                    return kf_log if container == brainrun.KF_CONTAINER else ''

                def check_visit(self, kind, vid, pause_s, step=None):
                    return {'list_status': 200, 'list_s': 1.0, 'note': None, 'sources': 2, 'best': True,
                            'play': {'plays': played, 'first_byte_s': 1.5 if played else None, 'note': None if played else 'no video'}}

            t = ['movie', tid, label, 'popular-film', '2024-01-01']
            v = brainrun.collect_check_visit({'browse_pause': 0, 'indexers': ['althub']}, FakeIO(), t, {})
            return v, qc.judge(v)

        # 1. Parallel health checks: release A is rar5, release B is 7z (played) -> must classify as 7z, not rar5.
        log_7z = '\n'.join([
            '2026-12-21T07:20:01.000Z   [hashA001] 5 files (0 video, 1 archive)',
            '2026-12-21T07:20:01.001Z   [hashA001] Checking archive: hashA001.part01.rar',
            '2026-12-21T07:20:01.050Z   [hashB002] 9 files (0 video, 1 archive)',
            '2026-12-21T07:20:01.051Z   [hashB002] Checking archive: hashB002.7z.001',
            '2026-12-21T07:20:01.200Z   [hashA001] Archive: rar5, encrypted=false, compression=stored, 1 files [MKV]',
            '2026-12-21T07:20:01.201Z   [hashA001]   files: Alpha.Film.2024.1080p.WEB-A.mkv',
            '2026-12-21T07:20:01.210Z   [hashA001] → Verified: stored archive',
            '2026-12-21T07:20:01.211Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":210,"ok":true,"t":"2026-12-21T07:20:01.211Z","ref":"tt101","title":"Alpha.Film.2024.1080p.WEB-A","status":"verified_stored"}',
            '2026-12-21T07:20:01.300Z   [hashB002] Archive: 7z, encrypted=false, compression=stored, 1 files [MKV]',
            '2026-12-21T07:20:01.301Z   [hashB002]   files: Alpha.Film.2024.1080p.WEB-B.mkv',
            '2026-12-21T07:20:01.310Z   [hashB002] → Verified: stored archive',
            '2026-12-21T07:20:01.311Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":260,"ok":true,"t":"2026-12-21T07:20:01.311Z","ref":"tt101","title":"Alpha.Film.2024.1080p.WEB-B","status":"verified_stored"}',
            '2026-12-21T07:20:01.320Z [KAIJU-STEP] {"step":"unscramble","source":"altHUB","ms":3,"ok":true,"t":"2026-12-21T07:20:01.320Z","ref":"tt101","title":"Alpha.Film.2024.1080p.WEB-B","result":"not-scrambled","parts":0}',
            '2026-12-21T07:20:01.600Z [KAIJU-STEP] {"step":"import_wait","source":"altHUB","ms":280,"ok":true,"t":"2026-12-21T07:20:01.600Z","ref":"tt101","title":"Alpha.Film.2024.1080p.WEB-B","includes_upload":true}',
            '2026-12-21T07:20:01.610Z [KAIJU-STEP] {"step":"played","source":"altHUB","ms":0,"ok":true,"t":"2026-12-21T07:20:01.610Z","ref":"tt101","title":"Alpha.Film.2024.1080p.WEB-B"}',
        ])
        _, o_7z = run_kf_log('tt101', 'Alpha Film', log_7z, played=True)
        self.assertEqual(o_7z['prepare']['archive_kind'], '7z')

        # 2. Properly-named stored RAR4 played -> rar4, not rar5.
        log_rar4 = '\n'.join([
            '2026-12-21T07:20:01.000Z   [betaRar4] Checking archive: Beta.Film.2024.part01.rar',
            '2026-12-21T07:20:01.100Z   [betaRar4] Archive: rar4, encrypted=false, compression=stored, 1 files [MKV]',
            '2026-12-21T07:20:01.110Z   [betaRar4] → Verified: stored archive',
            '2026-12-21T07:20:01.111Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":110,"ok":true,"t":"2026-12-21T07:20:01.111Z","ref":"tt102","title":"Beta.Film.2024.1080p.BluRay","status":"verified_stored"}',
            '2026-12-21T07:20:01.400Z [KAIJU-STEP] {"step":"played","source":"altHUB","ms":0,"ok":true,"t":"2026-12-21T07:20:01.400Z","ref":"tt102","title":"Beta.Film.2024.1080p.BluRay"}',
        ])
        _, o_rar4 = run_kf_log('tt102', 'Beta Film', log_rar4, played=True)
        self.assertEqual(o_rar4['prepare']['archive_kind'], 'rar4')

        # 3. Password-opened encrypted 7z played -> encrypted, not rar5.
        log_enc = '\n'.join([
            '2026-12-21T07:20:01.000Z   [gammaEnc] Checking archive: gammaEnc.7z.001',
            '2026-12-21T07:20:01.100Z   [gammaEnc] Archive: 7z, encrypted=true, compression=stored, 1 files [MKV]',
            '2026-12-21T07:20:01.110Z   [gammaEnc] → Verified: stored archive',
            '2026-12-21T07:20:01.111Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":110,"ok":true,"t":"2026-12-21T07:20:01.111Z","ref":"tt103","title":"Gamma.Film.2024.1080p","status":"verified_stored"}',
            '2026-12-21T07:20:01.400Z [KAIJU-STEP] {"step":"played","source":"altHUB","ms":0,"ok":true,"t":"2026-12-21T07:20:01.400Z","ref":"tt103","title":"Gamma.Film.2024.1080p"}',
        ])
        _, o_enc = run_kf_log('tt103', 'Gamma Film', log_enc, played=True)
        self.assertEqual(o_enc['prepare']['archive_kind'], 'encrypted')

        # 4. Blocked .001 plain pieces (no play_failed step) -> .001, not unknown.
        log_001 = '\n'.join([
            '2026-12-21T07:20:01.000Z   [delta001] Checking archive: Delta.Film.2024.mkv.001',
            '2026-12-21T07:20:01.100Z   [delta001] Archive: unknown, encrypted=false, compression=unknown, 0 files',
            '2026-12-21T07:20:01.110Z   [delta001] → Blocked: Video cut into plain pieces: AltMount refuses them',
            '2026-12-21T07:20:01.111Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":110,"ok":false,"t":"2026-12-21T07:20:01.111Z","ref":"tt104","title":"Delta.Film.2024.1080p","status":"blocked"}',
        ])
        _, o_001 = run_kf_log('tt104', 'Delta Film', log_001, played=False)
        self.assertEqual(o_001['prepare']['archive_kind'], '.001')

        # 5. Blocked RAR4 archive (no play_failed step) -> rar4, not unknown.
        log_blk_rar4 = '\n'.join([
            '2026-12-21T07:20:01.000Z   [epsRar4] Checking archive: epsRar4.part01.rar',
            '2026-12-21T07:20:01.100Z   [epsRar4] Archive: rar4, encrypted=false, compression=stored, 1 files [MKV]',
            '2026-12-21T07:20:01.110Z   [epsRar4] → Blocked: RAR4 archive',
            '2026-12-21T07:20:01.111Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":110,"ok":false,"t":"2026-12-21T07:20:01.111Z","ref":"tt105","title":"Epsilon.Film.2024.1080p","status":"blocked"}',
        ])
        _, o_blk_rar4 = run_kf_log('tt105', 'Epsilon Film', log_blk_rar4, played=False)
        self.assertEqual(o_blk_rar4['prepare']['archive_kind'], 'rar4')

        # 6. Scrambled RAR5 with Archive: rar5 + unscramble result=unscrambled -> scrambled-rar5.
        log_scr = '\n'.join([
            '2026-12-21T07:20:01.000Z   [zetaScr] Checking archive: 00001.bin',
            '2026-12-21T07:20:01.100Z   [zetaScr] Archive: rar5, encrypted=false, compression=stored, 1 files [MKV]',
            '2026-12-21T07:20:01.110Z   [zetaScr] → Verified: stored archive',
            '2026-12-21T07:20:01.111Z [KAIJU-STEP] {"step":"play_check","source":"altHUB","ms":110,"ok":true,"t":"2026-12-21T07:20:01.111Z","ref":"tt106","title":"Zeta.Film.2024.2160p","status":"verified_stored"}',
            '2026-12-21T07:20:01.200Z [KAIJU-STEP] {"step":"unscramble","source":"altHUB","ms":900,"ok":true,"t":"2026-12-21T07:20:01.200Z","ref":"tt106","title":"Zeta.Film.2024.2160p","result":"unscrambled","parts":40}',
            '2026-12-21T07:20:01.400Z [KAIJU-STEP] {"step":"played","source":"altHUB","ms":0,"ok":true,"t":"2026-12-21T07:20:01.400Z","ref":"tt106","title":"Zeta.Film.2024.2160p"}',
        ])
        _, o_scr = run_kf_log('tt106', 'Zeta Film', log_scr, played=True)
        self.assertEqual(o_scr['prepare']['archive_kind'], 'scrambled-rar5')

        # 7. PREPARE_STEPS only contains steps retained by quickcheck.KEPT_STEPS (no unreachable nzb_fetch).
        for step_name in starts.PREPARE_STEPS:
            self.assertIn(step_name, qc.KEPT_STEPS)



class HeadlineTest(unittest.TestCase):
    def test_the_first_line_says_how_many_titles_gave_video_and_how_many_had_nothing_to_show(self):
        cfg, world = check_cfg(self), CheckWorld(plays={'tt0000003': None})
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        want = 'Pass: 0 fails in 5 titles (4 gave the right video, 1 had nothing to show).'
        self.assertEqual(read(folder, 'report.md').split('\n')[2], want)
        self.assertEqual(json.loads(read(folder, 'meta.json'))['headline'], want)

    def test_a_failed_check_and_one_with_no_verdict_say_it_too(self):
        outs = [outcome('A', outcome='fail', video=False, why='no video'), outcome('B'), outcome('C', outcome='nothing to play', video=False)]
        self.assertEqual(qc.headline(check_record(), outs), 'Fail: 1 of 3 titles failed (A); 1 gave the right video, 1 had nothing to show.')
        self.assertEqual(qc.headline(check_record(status='stopped'), outs[1:]),
                         'No verdict: the check was stopped. Until then 1 gave the right video, 1 had nothing to show.')


class BusyMachineTest(unittest.TestCase):
    """#612: a busy machine does not stop a check, and its report says so right under its first line."""

    def report(self, load):
        class World(CheckWorld):
            def preflight(self, seen=None, stop_everyday=None):
                problems = super().preflight(seen, stop_everyday)
                seen['load'] = load
                return problems
        cfg = check_cfg(self)
        code, out = run_check(cfg, World())
        self.assertEqual(code, 0, out)
        return read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md').split('\n')

    def test_the_report_says_at_its_top_that_the_machine_was_busy_with_the_load(self):
        lines = self.report(1.49)
        self.assertTrue(lines[2].startswith('Pass: '), lines[2])
        self.assertEqual(lines[4], 'The machine was busy when the check started (1-minute load average 1.49; 1.00 or more is '
                                   'busy), so its times may be slower than on a quiet one.')

    def test_a_quiet_machine_is_not_mentioned(self):
        self.assertNotIn('busy', '\n'.join(self.report(0.99)))


class QuickCheckRunTest(unittest.TestCase):
    def test_a_check_draws_five_titles_resets_plays_each_live_once_and_passes(self):
        cfg, world = check_cfg(self), CheckWorld()
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        self.assertIn('Pass: 0 fails in 5 titles (5 gave the right video, 0 had nothing to show).', out)
        self.assertEqual(world.calls[:5], [('preflight',), ('draw', 'quick', qc.QUICK_KINDS), ('reset', tuple(brainrun.testbed.check_sides())),
                                           ('open-store',), ('standin', 'record')])
        self.assertEqual([c[1] for c in world.calls if c[0] == 'visit'], [t[1] for t in DRAWN])  # each title once
        # the Browse pause only, no pause after a title: the settle is retired (spec #298's review, P6)
        self.assertEqual([c for c in world.calls if c[0] == 'sleep'], [('sleep', 5)] * 5)
        self.assertEqual(world.calls[-3:], [('standin-stop',), ('stop-all',), ('close-store',)])
        self.assertEqual(sum(qc.QUICK_KINDS.values()), 5)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        meta = json.loads(read(os.path.join(folder, 'meta.json')))
        self.assertEqual((meta['kind'], meta['verdict'], meta['status'], meta['commit'], meta['start_load']),
                         ('quick check', 'pass', 'ok', 'img1', 0.2))
        self.assertNotIn('recording', meta)  # never a previous run of anything
        self.assertEqual(json.loads(read(os.path.join(folder, 'titles.json'))), DRAWN)
        raw = json.loads(read(os.path.join(folder, 'raw.json')))
        self.assertEqual([o['outcome'] for o in raw['outcomes']], ['played'] * 5)
        self.assertEqual(raw['visits'][0]['browse_pause_s'], 5)
        report = read(os.path.join(folder, 'report.md'))
        self.assertIn('5.00 s (median of 5 plays', report)  # the list's 2 s and the press's 3 s, the 5 s Browse pause left out
        index = read(os.path.join(cfg['runs_root'], 'INDEX.md'))
        self.assertIn('| quick-check | pass |', index)

    def test_the_wrong_title_played_fails_the_check_and_nothing_to_play_does_not(self):
        cfg, world = check_cfg(self), CheckWorld(plays={'tt0000002': 'Wrong.Film.1999.1080p', 'tt0000003': None})
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        self.assertIn('Fail: 1 of 5 titles failed (Second Film); 3 gave the right video, 1 had nothing to show.', out)
        report = read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md'))
        self.assertIn('- Old Film: every Source Codename: Kaiju looked at failed its check (2 of 2).\n  - A: blocked\n  - B: blocked', report)
        self.assertIn('### Quick check fail: Second Film', report)
        self.assertIn('| quick-check | FAIL |', read(os.path.join(cfg['runs_root'], 'INDEX.md')))

    def test_a_played_line_stored_after_the_visit_ends_still_names_the_release(self):
        # Girlfriends S04E04 (#295): KaijuFlow wrote its played line before serving, Docker stored it 17 ms later
        cfg, world = check_cfg(self), CheckWorld()
        world.late_played.add('tt0000004:1:2')
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        raw = json.loads(read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'raw.json')))
        self.assertEqual(raw['outcomes'][3]['outcome'], 'played')
        self.assertEqual(raw['outcomes'][3]['release'], 'New.Show.S01E02.1080p.WEB')

    def test_a_press_with_no_played_line_ends_after_the_wait_with_todays_fail(self):
        cfg, world = check_cfg(self), CheckWorld()
        world.no_played.add('tt0000004:1:2')
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        raw = json.loads(read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'raw.json')))
        self.assertEqual(raw['outcomes'][3]['why'],
                         "video came, but Codename: Kaiju's log names no release played, so the right title cannot be told")
        waits = [c[1] for c in world.calls if c[0] == 'sleep' and c[1] != 5]
        self.assertAlmostEqual(sum(waits), brainrun.PLAYED_WAIT_S)  # the wait is bounded, then the log is read as it is
        self.assertEqual([c[1] for c in world.calls if c[0] == 'visit'], [t[1] for t in DRAWN])  # the check goes on

    def test_search_lines_written_after_the_played_line_are_still_read(self):
        # #416 (Jujutsu Kaisen S03E03, #389's after run): the list went out before the slower indexer answered, and the
        # search ended, and wrote its lines, 4 s after the played line; the check waits for them, so found-by is known
        cfg, world = check_cfg(self), CheckWorld()
        world.dev, world.late_search['tt0000004:1:2'] = True, 4.0
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        raw = json.loads(read(os.path.join(folder, 'raw.json')))
        self.assertEqual(raw['visits'][3]['ways'], {'id:imdb': [['New.Show.S01E02.1080p.WEB', None, 'NinjaCentral']]})
        waits = sum(c[1] for c in world.calls if c[0] == 'sleep' and c[1] != 5)
        self.assertTrue(4.0 <= waits < 4.5, waits)  # read as soon as the lines are there
        self.assertIn('| id:imdb | 5 | 5 |', read(os.path.join(folder, 'report.md')))

    def test_a_search_that_does_not_end_is_waited_for_a_bounded_time_and_reported_so(self):
        cfg, world = check_cfg(self), CheckWorld()
        world.dev = True
        world.late_search.update({t[1]: None for t in DRAWN})
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        waits = [c[1] for c in world.calls if c[0] == 'sleep' and c[1] != 5]
        self.assertAlmostEqual(sum(waits), 5 * brainrun.SEARCH_WAIT_S)  # each visit waits, at most SEARCH_WAIT_S
        report = read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md'))
        self.assertIn('## Found by\n\nNot known (no search lines: the search had not ended when its lines were read).', report)

    def test_no_wait_for_search_lines_with_the_dev_switch_off_or_a_cached_list(self):
        cfg, world = check_cfg(self), CheckWorld()
        world.late_search.update({t[1]: None for t in DRAWN})  # the switch off: no search line ever comes
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        self.assertEqual([c for c in world.calls if c[0] == 'sleep'], [('sleep', 5)] * 5)
        cfg, world = check_cfg(self), CheckWorld()
        world.dev, world.cached = True, {t[1] for t in DRAWN}  # a cached list searches nothing
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        self.assertEqual([c for c in world.calls if c[0] == 'sleep'], [('sleep', 5)] * 5)

    def test_the_first_limit_reached_stops_the_check_with_no_verdict(self):
        world = CheckWorld()
        world.plays['tt0000002'] = 'limit'
        cfg = check_cfg(self)
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_NO_VERDICT, out)
        self.assertIn('No verdict: ninjacentral said its limit was reached', out)
        self.assertEqual([c[1] for c in world.calls if c[0] == 'visit'], ['tt0000001', 'tt0000002'])
        self.assertEqual(world.calls[-3:], [('standin-stop',), ('stop-all',), ('close-store',)])
        index = read(os.path.join(cfg['runs_root'], 'INDEX.md'))
        self.assertIn('| quick-check | NULL |', index)

    def test_a_limit_after_the_last_title_still_gives_no_verdict(self):
        world = CheckWorld()
        world.marker_on_stop = {'indexer': 'ninjacentral', 'time': '2026-11-25T10:02:00Z'}
        code, out = run_check(check_cfg(self), world)
        self.assertEqual(code, brainrun.EXIT_NO_VERDICT, out)
        self.assertIn('No verdict: ninjacentral said its limit was reached at 2026-11-25T10:02:00Z', out)

    def test_the_play_the_limit_cut_is_not_judged(self):
        world = CheckWorld()
        world.plays['tt0000002'] = 'limit'
        cfg = check_cfg(self)
        run_check(cfg, world)
        folder = os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check')
        raw = json.loads(read(folder, 'raw.json'))
        self.assertEqual([v['id'] for v in raw['visits']], ['tt0000001', 'tt0000002'])
        self.assertTrue(raw['visits'][1]['cut_by_limit'])
        self.assertEqual([o['id'] for o in raw['outcomes']], ['tt0000001'])
        report = read(folder, 'report.md')
        self.assertNotIn('## Fails', report)
        self.assertNotIn('Tickets to file', report)
        self.assertIn('Played 2 of 5 titles; 1 cut by the limit, not judged.', report)

    def test_a_foreign_name_reaches_the_judge_through_tmdbs_names(self):
        drawn = [list(t) for t in DRAWN]
        drawn[0] = ['movie', 'tt0211915', 'Amélie', 'foreign', '2001-04-25']
        world = CheckWorld(drawn=drawn, plays={'tt0211915': 'Le.Fabuleux.Destin.dAmelie.Poulain.2001.1080p.BluRay'},
                           other_names={'tt0211915': ["Le Fabuleux Destin d'Amélie Poulain"]})
        code, out = run_check(check_cfg(self), world)
        self.assertEqual(code, 0, out)
        world = CheckWorld(drawn=drawn, plays={'tt0211915': 'Le.Fabuleux.Destin.dAmelie.Poulain.2001.1080p.BluRay'},
                           other_names={'tt0211915': None})  # TMDB down: a fail that says so
        cfg = check_cfg(self)
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_FAILS, out)
        report = read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md')
        self.assertIn("TMDB's other names of the title could not be read", report)

    def test_a_refused_draw_ends_the_check_with_its_sentence_not_a_traceback(self):
        cfg = check_cfg(self)
        world = CheckWorld(refuse_draw=draw.Refused('TMDB gave no new rare-film title in 8 pages: nothing was drawn.'))
        code, out = run_check(cfg, world)
        self.assertEqual(code, 1, out)
        self.assertIn('No verdict: the check failed: TMDB gave no new rare-film title in 8 pages', out)
        self.assertNotIn(('reset', tuple(brainrun.testbed.check_sides())), world.calls)
        self.assertIn('| quick-check | failed |', read(cfg['runs_root'], 'INDEX.md'))

    def test_an_indexer_that_does_not_answer_is_nothing_to_play_not_a_fail(self):
        world = CheckWorld()
        world.plays['tt0000003'] = 'indexer down'
        cfg = check_cfg(self)
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        report = read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md')
        self.assertIn('- Old Film: indexers down: no switched-on indexer answered its search (NinjaCentral).', report)

    def test_the_report_has_the_indexer_table_from_the_stand_ins_log_and_kaijuflows_lines(self):
        cfg, world = check_cfg(self), CheckWorld()
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        report = read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md')
        # each visit: one search and one grab through the stand-in, one page answered in 0.30 s, the list after it
        self.assertIn('| NinjaCentral | 5 | 5 | 0.30 s typical, 0.30 s slowest | 0 of 5 | 5 |', report)

    def test_the_report_counts_per_way_the_plays_only_it_found_from_kaijuflows_lines(self):
        # #380: each visit's search line names its way (id:imdb), and only it found each of the 5 played Releases
        cfg, world = check_cfg(self), CheckWorld()
        code, out = run_check(cfg, world)
        self.assertEqual(code, 0, out)
        report = read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md')
        self.assertIn('## Found by\n\n| Way | Plays it found | Plays only it found |\n|---|---|---|\n| id:imdb | 5 | 5 |\n', report)

    def test_the_report_says_found_by_is_incomplete_when_a_step_line_cannot_be_read(self):
        # #419: a search line cut short (no Docker timestamp to take out) is lost to found-by, and the report says so
        class CutLineWorld(CheckWorld):
            def check_visit(self, kind, vid, pause_s, step=None):
                answer = super().check_visit(kind, vid, pause_s, step)
                if vid == 'tt0000003':
                    self.log.append(f'{br.iso(self.clock)} [KAIJU-STEP] ' + '{"step":"search","source":"NinjaCentral","ref":"'
                                    + vid + '","way":"name:main","results":[{"release":"Cut.Sho')
                return answer
        cfg = check_cfg(self)
        code, out = run_check(cfg, CutLineWorld())
        self.assertEqual(code, 0, out)
        report = read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md')
        found_by = report.split('## Found by\n\n', 1)[1].split('\n## ', 1)[0]
        indexers = report.split('## Indexers\n\n', 1)[1].split('\n## ', 1)[0]
        for section in (found_by, indexers):
            self.assertIn('found-by incomplete: 1 step line could not be read', section)

    def test_a_report_with_every_step_line_read_says_nothing_of_found_by_being_incomplete(self):
        cfg = check_cfg(self)
        code, out = run_check(cfg, CheckWorld())
        self.assertEqual(code, 0, out)
        self.assertNotIn('found-by incomplete', read(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'report.md'))

    def test_tmdb_failing_the_draw_ends_the_check_with_its_sentence(self):
        cfg = check_cfg(self)
        code, out = run_check(cfg, CheckWorld(refuse_draw=pool.TmdbError('TMDB refused the key of KaijuFlow\'s test copy (HTTP 401), so no ID can be checked.')))
        self.assertEqual(code, 1, out)
        self.assertIn('No verdict: the check failed: TMDB refused the key', out)
        self.assertNotIn('Traceback', out)

    def test_a_stand_in_marker_stops_the_check_too(self):
        world = CheckWorld()
        original = world.check_visit

        def visit_then_mark(kind, vid, pause_s, step=None):
            got = original(kind, vid, pause_s, step)
            world.marker_ = {'indexer': 'ninjacentral', 'time': br.iso(world.clock)}
            return got
        world.check_visit = visit_then_mark
        code, out = run_check(check_cfg(self), world)
        self.assertEqual(code, brainrun.EXIT_NO_VERDICT, out)
        self.assertEqual(len([c for c in world.calls if c[0] == 'visit']), 1)

    def test_a_refused_preflight_draws_nothing_and_writes_no_folder(self):
        cfg, world = check_cfg(self), CheckWorld(problems=['The machine is busy.'])
        code, out = run_check(cfg, world)
        self.assertEqual((code, out), (1, 'The machine is busy.\n'))
        self.assertEqual(world.calls, [('preflight',)])
        self.assertFalse(os.path.exists(os.path.join(cfg['runs_root'], 'INDEX.md')))

    def test_a_stop_keeps_the_titles_played_and_gives_no_verdict(self):
        world = CheckWorld()
        original = world.check_visit
        n = []

        def stop_on_third(kind, vid, pause_s, step=None):
            n.append(vid)
            if len(n) == 3:
                raise KeyboardInterrupt
            return original(kind, vid, pause_s, step)
        world.check_visit = stop_on_third
        cfg = check_cfg(self)
        code, out = run_check(cfg, world)
        self.assertEqual(code, brainrun.EXIT_INTERRUPTED, out)
        self.assertIn('No verdict: the check was stopped', out)
        self.assertIn('2 of 5 plays had finished, and it stopped during the next one (Codename: Kaiju, cold, Old Film)', out)
        raw = json.loads(read(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check', 'raw.json')))
        self.assertEqual(len(raw['outcomes']), 2)
        self.assertRegex(progress_lines(os.path.join(cfg['runs_root'], '2026-11-25T100000Z-quick-check'))[-1],
                         r'^\S+ \[2/5\] ended: stopped, exit 130: No verdict')  # #496


class RealPartsTest(unittest.TestCase):
    """The parts of RealIO a check adds, and main's wiring, with only HTTP, TMDB and Docker faked."""

    def setUp(self):
        self.root = tempdir(self)
        self.cfg = dict(test_dir=os.path.join(self.root, 'td'), user_id='u', ledger=os.path.join(self.root, 'titles-played.json'))

    def test_the_draw_writes_the_ledger_before_any_title_is_played(self):
        with mock.patch.object(brainrun.pool, 'tmdb_getter', return_value=lambda path: (200, {})), \
                mock.patch.object(brainrun.draw, 'draw', return_value=[list(t) for t in DRAWN[:2]]) as drew, \
                contextlib.redirect_stdout(io.StringIO()):
            titles = brainrun.RealIO(self.cfg).draw_titles('quick check x', qc.QUICK_KINDS)
        self.assertEqual(titles, DRAWN[:2])
        self.assertEqual(drew.call_args.args[2], qc.QUICK_KINDS)
        self.assertEqual([e['id'] for e in draw.read_ledger(self.cfg['ledger'])], ['tt0000001', 'tt0000002'])

    def test_the_check_store_is_the_test_folders_own_and_goes_after_the_check(self):
        real = brainrun.RealIO(self.cfg)
        real.open_check_store(os.path.join(self.root, '2026-11-25T100000Z-quick-check'))
        store = self.cfg['store']
        self.assertEqual((os.path.dirname(store), self.cfg['listname']), (os.path.join(self.cfg['test_dir'], 'check-answers'), 'check'))
        os.makedirs(os.path.join(store, 'check', 'ninjacentral'))
        real.close_check_store()
        self.assertFalse(os.path.exists(store))
        self.cfg['store'] = os.path.join(self.root, 'not-a-check-store')  # never a store the check did not make
        os.makedirs(self.cfg['store'])
        real.close_check_store()
        self.assertTrue(os.path.isdir(self.cfg['store']))

    def test_a_visit_asks_the_list_then_presses_best_waiting_up_to_300_s(self):
        body = json.dumps({'streams': [BEST, {'name': 'KaijuFlow', 'title': 'A'}]}).encode()
        pressed = []
        with mock.patch.object(common, 'get', return_value=(200, {}, body, {'ready': 1.0, 'total': 1.2})) as get, \
                mock.patch.object(common, 'play_stream', side_effect=lambda st, timeout, measure: pressed.append((st, timeout)) or
                                  {'plays': True, 'first_byte_s': 2.0}):
            real = brainrun.RealIO(self.cfg)
            real.sleep = lambda s: None
            out = real.check_visit('movie', 'tt0000001', 5)
        self.assertEqual(get.call_args.args[0], 'http://localhost:1338/u/stream/movie/tt0000001.json')
        self.assertEqual(pressed, [(BEST, qc.PLAY_TIMEOUT_S)])
        self.assertEqual((out['sources'], out['best'], out['browse_pause_s'], out['list_s']), (1, True, 5, 1.2))

    def test_main_runs_the_quick_check_with_its_name_ledger_and_key_file_indexers(self):
        td = make_copies(self)
        seen = {}

        def fake_check(cfg, world):
            seen.update(cfg)
            return 0
        with mock.patch.object(brainrun, 'quick_check_command', side_effect=fake_check):
            code = brainrun.main(['check', '--quick', '--test-dir', td, '--runs-root', self.root])
        self.assertEqual(code, 0)
        self.assertEqual((seen['name'], seen['ledger'], seen['indexers']),
                         ('quick-check', os.path.join(self.root, 'titles-played.json'), ['drunkenslug', 'ninjacentral']))
        self.assertFalse(seen['tickets_dry_run'])  # a check files its fix tickets (#288) ...
        with mock.patch.object(brainrun, 'quick_check_command', side_effect=fake_check):
            brainrun.main(['check', '--quick', '--test-dir', td, '--runs-root', self.root, '--tickets-dry-run'])
        self.assertTrue(seen['tickets_dry_run'])  # ... unless it is a dry run
        self.assertIsInstance(brainrun.RealIO(self.cfg).tracker(), fixing.GitHub)
        with contextlib.redirect_stdout(io.StringIO()) as out:  # a run folder's check is retired (ADR 0010, #273)
            self.assertEqual(brainrun.main(['check', '--quick', '--run', self.root]), retired.EXIT_RETIRED)
        self.assertIn('retired by ADR 0010', out.getvalue())


# --------------------------------------------------------------------------- the preflight of a check, on fixture test copies

class CheckPreflightTest(unittest.TestCase):
    def setUp(self):
        self.td = make_copies(self)
        self.root = tempdir(self)
        self.cfg = make_cfg(self.td, runs_root=self.root)
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 300)})

    def limits(self, entries):
        put_limits(os.path.join(self.td, 'indexers.json'), entries)

    def used(self, downloads):
        """A record folder whose stand-in log asked the real ninjacentral `downloads` NZBs just now."""
        logs = os.path.join(self.root, '2026-11-25T090000Z-x-record', 'logs')
        os.makedirs(logs)
        t = int(datetime.datetime.now(UTC).timestamp() * 1000)
        with open(os.path.join(logs, 'standin.log'), 'w') as f:
            f.write(''.join(f'RECORD ninjacentral nzb/abc{i} from=1.2.3.4 t={t}\n' for i in range(downloads)))

    def test_a_right_setup_passes_a_check_with_no_recording(self):
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 0, text)
        self.assertIn("Setup is right for a check", text)
        self.assertIn("the indexer allowance holds the check's requests", text)

    def test_a_check_needs_the_key_file(self):
        os.chmod(os.path.join(self.td, 'indexers.json'), 0o644)
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 1, text)
        self.assertIn('can be read by others', text)
        self.assertNotIn(SECRET, text)

    def test_a_quick_check_does_not_wait_for_an_idle_machine_and_keeps_the_load(self):
        seen = {}
        self.assertEqual(brainrun.preflight(self.cfg, FakeWorld(self.cfg, load=2.5), seen), [])
        self.assertEqual(seen['load'], 2.5)  # the record keeps the load either way (#303)
        code, text = run_command(self.cfg, FakeWorld(self.cfg, load=2.5))
        self.assertEqual(code, 0, text)
        self.assertNotIn('idle', text)

    def test_too_little_allowance_left_refuses_a_check(self):
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 0)})
        self.used(450 - 149)  # 149 downloads left between the two; 5 titles may need 150
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 1, text)
        self.assertIn('The indexers have 149 downloads left today between them (drunkenslug 0, ninjacentral 149), '
                      'and the check may need 150', text)

    def test_the_walks_grabs_are_shared_so_downloads_count_once_across_the_indexers(self):
        # owner's pick on #286, 2026-11-24: the Walk grabs at most 30 per title in all, from whichever indexer has the
        # Source, so two indexers together must hold the check's downloads; neither needs all of them alone
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 100)})
        self.used(450 - 60)  # ninjacentral 60 left, drunkenslug 100: 160 between them, 150 needed
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 0, text)

    def test_searches_still_count_per_indexer(self):
        # every title is searched on every indexer, so each needs the check's searches itself
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (126, 100)})
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 1, text)
        # 5 titles at 25 (#388), 1 for the preflight's search (#303), 1 for KaijuFlow's caps fetch (#297)
        self.assertIn('drunkenslug has 126 searches left today, and the check may need 127', text)

    def test_a_title_is_charged_the_searches_its_other_names_and_numbers_ask(self):
        # #388: an anime episode past its first season asks each indexer by 3 IDs, by its name and 3 other names in its
        # season and counted straight through, by its own cour's name, for 2 packs, and when nothing is found its 3 other
        # names again, each with its 2 packs: 23 searches (its Search memory way is one of these, r2-11), charged at the
        # owner's 25, so one title with the preflight's and the caps fetch's is 27 (the integration world counts the 20
        # name queries, title-lookup.mjs)
        drill = dict(self.cfg, check_titles=1)
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (26, 100)})
        code, text = run_command(drill, FakeWorld(drill))
        self.assertEqual(code, 1, text)
        self.assertIn('drunkenslug has 26 searches left today, and the check may need 27', text)
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (27, 100)})
        code, text = run_command(drill, FakeWorld(drill))
        self.assertEqual(code, 0, text)

    def test_the_caps_fetch_counts_one_more_search_on_each_indexer(self):
        # owner's pick, 2026-11-30: KaijuFlow asks each indexer for its caps once (#297), and the stand-in counts it
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (126, 100)})
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 1, text)
        self.assertIn('drunkenslug has 126 searches left today, and the check may need 127', text)
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (127, 100)})
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 0, text)

    def test_a_full_check_charges_five_downloads_a_title(self):
        # owner's pick, 2026-12-02 (was 10, 2026-11-30): 36 titles at 5 each is 180; searches stay 25 a title (#388)
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 100)})
        full = dict(self.cfg, full_check=True, check_titles=36)
        code, text = run_command(full, FakeWorld(full))
        self.assertEqual(code, 0, text)
        self.used(450 - 79)  # 79 + 100 = 179 left between the two
        code, text = run_command(full, FakeWorld(full))
        self.assertEqual(code, 1, text)
        self.assertIn('The indexers have 179 downloads left today between them (drunkenslug 100, ninjacentral 79), '
                      'and the check may need 180', text)

    def test_the_full_checks_preflight_alone_asks_for_the_full_checks_allowance(self):
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1151, 100)})  # 46 titles x 25 + 2 = 1152 searches
        full = dict(self.cfg, full_check=True)
        code, text = run_command(full, FakeWorld(full))
        self.assertEqual(code, 1, text)
        self.assertIn('drunkenslug has 1151 searches left today, and the check may need 1152', text)
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1152, 100)})
        code, text = run_command(full, FakeWorld(full))
        self.assertEqual(code, 0, text)

    def backup_check(self, limits, backups=('drunkenslug',), used=0):
        """The full check's preflight on copies whose `backups` have their Backup switch on (#448), with these limits."""
        td = make_copies(self, backups=backups)
        put_limits(os.path.join(td, 'indexers.json'), limits)
        self.td = td
        if used:
            self.used(used)
        full = make_cfg(td, runs_root=self.root, full_check=True)
        return run_command(full, FakeWorld(full))

    def test_a_backup_indexer_needs_a_fifth_of_the_checks_searches(self):
        # #448 / #1009 / #1300: a backup is asked only on a miss, so it is budgeted for a fifth of the check's
        # titles: 46 x 25 / 5 = 230 searches, + 2 for the preflight's search and the caps fetch
        code, text = self.backup_check({'ninjacentral': (2000, 450), 'drunkenslug': (231, 100)})
        self.assertEqual(code, 1, text)
        self.assertIn('drunkenslug has 231 searches left today, and the check may need 232 of it as a backup indexer', text)
        code, text = self.backup_check({'ninjacentral': (2000, 450), 'drunkenslug': (232, 100)})
        self.assertEqual(code, 0, text)

    def test_a_backup_indexer_needs_a_fifth_of_the_checks_downloads_and_the_others_hold_them_all(self):
        # a fifth of 46 titles at 5 = 46 downloads for the backup; the others keep today's budget, all 230 between them
        code, text = self.backup_check({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 45)})
        self.assertEqual(code, 1, text)
        self.assertIn('drunkenslug has 45 downloads left today, and the check may need 46 of it as a backup indexer', text)
        code, text = self.backup_check({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 100)}, used=450 - 229)
        self.assertEqual(code, 1, text)
        self.assertIn('ninjacentral has 229 downloads left today, and the check may need 230', text)
        self.assertNotIn('between them', text)

    def test_every_indexer_a_backup_is_every_indexer_asked_at_once(self):
        code, text = self.backup_check({'ninjacentral': (2000, 450), 'drunkenslug': (1151, 100)}, backups=('ninjacentral', 'drunkenslug'))
        self.assertEqual(code, 1, text)
        self.assertIn('drunkenslug has 1151 searches left today, and the check may need 1152', text)
        self.assertNotIn('as a backup', text)

    def test_a_drill_down_asks_for_one_titles_allowance(self):
        self.limits({'ninjacentral': (2000, 450), 'drunkenslug': (1000, 0)})
        self.used(450 - 30)  # 30 downloads left: one title may need 30, five 150
        code, text = run_command(dict(self.cfg, check_titles=1), FakeWorld(self.cfg))
        self.assertEqual(code, 0, text)
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertIn('The indexers have 30 downloads left today between them (drunkenslug 0, ninjacentral 30), '
                      'and the check may need 150', text)

    def test_an_indexer_without_limits_in_the_key_file_refuses_a_check_and_names_the_command(self):
        make_copies(self, base=os.path.dirname(self.td))  # a key file with no limits in it
        self.limits({'ninjacentral': (2000, 450)})
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 1, text)
        self.assertIn('The key file has no daily limits for drunkenslug, so its allowance cannot be checked: add them '
                      '(python3 -I tools/brain/testbed.py indexer add drunkenslug --stash <entry> --searches <n> --downloads <n>)', text)
        self.assertNotIn(SECRET, text)

    def test_a_limits_file_beside_the_key_file_is_not_read(self):
        make_copies(self, base=os.path.dirname(self.td))
        with open(os.path.join(self.td, 'limits.json'), 'w') as f:
            json.dump({'indexers': {s: {'search_per_day': 2000, 'download_per_day': 450} for s in ('ninjacentral', 'drunkenslug')}}, f)
        code, text = run_command(self.cfg, FakeWorld(self.cfg))
        self.assertEqual(code, 1, text)
        self.assertIn('The key file', text)


class IndexerRuleTest(unittest.TestCase):
    """The expected settings' rule for every indexer (`indexers[*]`, #270), tried on a per-indexer setting (`timeout`)."""

    def test_the_committed_file_holds_on_search_and_no_search_method(self):
        wanted = {}
        for entry in brainrun.load_expected_settings():
            wanted.update(entry['settings'])
        self.assertEqual(wanted['play.whenToResolve'], 'on-results')  # "On Search" in the settings UI
        self.assertEqual([k for k in wanted if 'SearchMethod' in k], [])  # Kaiju Search has nothing to set (#285)

    def test_an_indexer_with_another_value_is_named(self):
        expected = [{'copies': ['kaijuflow'], 'settings': {'indexers[*].timeout': 15}}]
        have = {'kaijuflow': {'indexers[NinjaCentral].name': 'NinjaCentral', 'indexers[NinjaCentral].timeout': 15,
                              'indexers[altHUB].name': 'altHUB', 'indexers[altHUB].timeout': 8}}
        self.assertEqual(brainrun.setting_differences(expected, have), [
            'Codename: Kaiju has indexers[altHUB].timeout set to 8, but the expected settings file says 15'
            ": change the test copy's config, or the file if the copy's value is the intended one."])
        have['kaijuflow']['indexers[altHUB].timeout'] = 15
        self.assertEqual(brainrun.setting_differences(expected, have), [])

    def test_the_preflight_refuses_a_copy_whose_indexers_lack_the_setting(self):
        td = make_copies(self)
        cfg = make_cfg(td)
        path = os.path.join(td, 'config', 'config.json')
        with open(path) as f:
            config = json.load(f)
        del config['indexers'][0]['timeout']
        with open(path, 'w') as f:
            json.dump(config, f)
        path = os.path.join(os.path.dirname(td), 'expected-settings.json')
        with open(cfg['expected_settings']) as f:
            data = json.load(f)
        data['expected'].append({'copies': ['kaijuflow'], 'settings': {'indexers[*].timeout': 15}})
        with open(path, 'w') as f:
            json.dump(data, f)
        problems = brainrun.preflight(cfg, FakeWorld(cfg, allowance=PLENTY))
        self.assertEqual([p.split(',')[0] for p in problems if '.timeout' in p], ['Codename: Kaiju has no indexers[NinjaCentral].timeout setting'])

    def test_apply_writes_the_setting_into_every_indexer(self):
        td = make_copies(self)
        path = os.path.join(td, 'config', 'config.json')
        with open(path) as f:
            config = json.load(f)
        for ix in config['indexers']:
            ix.update(timeout=8, maxPages=2)
        with open(path, 'w') as f:
            json.dump(config, f)
        expected = os.path.join(os.path.dirname(td), 'e.json')
        with open(expected, 'w') as f:
            json.dump({'expected': [{'copies': ['kaijuflow'], 'settings': {'indexers[*].timeout': 15}}]}, f)
        lines = testbed.apply_expected(td, 'kaijuflow', expected, stamp='20261125T100000Z')
        self.assertIn('Codename: Kaiju: 3 settings changed in config/config.json.', lines)
        with open(os.path.join(td, 'config', 'config.json')) as f:
            config = json.load(f)
        self.assertEqual([ix['timeout'] for ix in config['indexers']], [15] * 3)
        self.assertEqual([ix['maxPages'] for ix in config['indexers']], [2] * 3)  # nothing else touched
        self.assertEqual(testbed.apply_expected(td, 'kaijuflow', expected), [
            'Codename: Kaiju: nothing changed; config/config.json already holds the expected settings.'])


if __name__ == '__main__':
    unittest.main()

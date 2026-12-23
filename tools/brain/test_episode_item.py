"""Tests for episode_item.read (#868): what an indexer's item is to the drawn episode, on release names the indexers gave
(the kept answers of ~/kaijuflow-notes/brain-runs/) and on a few made ones. Both Clues that use it are tried in
test_clues.py (CouldHoldItTest).
    python3 -I -m unittest discover -s tools/brain -p 'test_episode_item.py'
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it off sys.path
import clues  # noqa: E402, F401  (the modules below import each other: this order, as a check loads them)
import episode_item  # noqa: E402
from episode_item import EPISODE, MAYBE, PACK  # noqa: E402


def drawn(label, names=(), known=(), numbers=(), aired=None):
    show, _, marker = label.rpartition(' ')
    season, episode = (int(n) for n in marker[1:].split('E'))
    return episode_item.Drawn(['series', 'tt1:1:1', label, 'popular-episode', aired], show, list(names), list(known), season,
                              episode, set(numbers))


WIRE, TITAN = drawn('The Wire S04E07'), drawn('Attack on Titan S04E18', names=['Shingeki no Kyojin'], numbers=(2, 77))
DEMON = drawn('Demon Slayer: Kimetsu no Yaiba S04E03', numbers=(3, 47))
PIECE = drawn('One Piece S23E24', numbers=(1179,))
HEIST = drawn('Money Heist S01E02', known=['La Casa de Papel'])
CASUALTY = drawn('Casualty S01E02', numbers=(2,), aired='1986-09-13')
SPY = drawn('SPY x FAMILY S01E14')
REAL = [
    (WIRE, 'The.Wire.S04E07.German.DL.1080p.BluRay.x264-iNTENTiON', EPISODE),
    (WIRE, 'The.Wire.S04.2160p.Upscale.BluRay.DTS-HD.MA.5.1.DV.HDR.AV1-RH', PACK),
    (WIRE, 'The.Wire.Complete.S01-S05.brrip.10bit.ddp.hevc-d3g', PACK),
    (WIRE, 'The.Wire.S01-05.COMPLETE.1080p.BluRay.x265.RARBG', PACK),
    (WIRE, 'The.Wire.S0407.1080p.BluRay.DD5.1.x264-CtrlHD', EPISODE),
    (WIRE, 'The.Wire.S0403.1080p.BluRay.DD5.1.x264-CtrlHD', None),
    (WIRE, 'The.Wire.S04D03.INTERNAL.MULTI.COMPLETE.BLURAY-WeWillRockU', MAYBE),
    (WIRE, 'The.Wire.S01.E09.Game.Day.2160p.Upscale.BluRay.DTS-HD.MA.5.1.H.265-R&H.mkv', None),
    (WIRE, 'Catch and Kill The Podcast Tapes - S01E01 - The Wire - [h264-WEBDL-1080p EAC3-5.1]', None),
    (TITAN, 'Attack.on.Titan.S01-04.[BD.1080p].[Dual.Audio].[TatakaeFuniSubs]', PACK),
    (TITAN, 'Attack on Titan - Shingeki no Kyojin (The Final Season Part 2) - S04E18[77] - (WEBDL 1080p HEVC)', MAYBE),
    (TITAN, 'Attack.on.Titan.Final.Season.The.Final.Chapters.E01.German.ANIME.DL.AAC.1080p.CR.WebDL.x264.v3-DK', MAYBE),
    # 2 was asked by its own part's name: season 1's second episode is still another one
    (TITAN, 'Attack.on.Titan.S01E02.1080p.BluRay.REPACK.MULTi.AV1.OPUS.2.0-GapMoe.mkv', None),
    (DEMON, 'Demon Slayer - Kimetsu no Yaiba (2019) - S04E03v2 - A Sword From Over 300 Years Ago [Bluray-1080p]', MAYBE),
    (DEMON, 'Demon Slayer - Kimetsu no Yaiba - S01E03 - Sabito and Makomo - 1080p CR WEB-DL x264 AAC 2.0 ESubs - S4G4R', None),
    (PIECE, 'One Piece - 1179 H3LL 1080p x264 10bit AAC Multi-Subs', MAYBE),
    (PIECE, 'One.Piece.S01E1179.1080p.CR.WEB-DL.DUAL.AAC2.0.H.264-VARYG', MAYBE),
    (PIECE, 'One.Piece.S01E1162.A.Gargantuan.Wave.of.Emotion.1080p.CR.WEB-DL.DUAL.AAC2.0.H.264-VARYG', None),
    (HEIST, 'La.Casa.De.Papel.A.K.A.Money.Heist.S01E02.DUAL-AUDIO.SPA-ENG.1080p.10bit.WEBRip.2CH.X265.HEVC-PSA', MAYBE),
    (HEIST, 'La.Casa.de.Papel.S01E02.1080p.NF.WEB-DL-GRP', MAYBE),  # a name of it the play never searched by
    (HEIST, 'Money.Heist.Korea.S01E02.MULTi.1080p.WEB.x264-AZR', None),
    (HEIST, 'Money.Heist.Berlin.S01e01-08.(1080p.Ita.Eng.Spa.h265.10bit.SubS).byMe7alh', None),
    (CASUALTY, 'Casualty.1909.Part2.720p.HDTV.x264-BiA', None),  # part 2 of another year's show
    (CASUALTY, 'Casualty.1986.Part2.720p.HDTV.x264-BiA', MAYBE),
    (CASUALTY, 'Casualty.24.7.S01E02.Episode.2.1080p.HDTV.AAC.x264', None),
    (drawn('Casualty S01E24'), 'Casualty.24.7.S01E24.1080p.HDTV.AAC.x264', None),  # 24 is the other show's name, not its number
    (HEIST, 'La.Casa.de.Papel.S01-S05.1080p.NF.WEB-DL-GRP', MAYBE),
    (drawn('Brothers S02E92'), 'Brothers.2009.COMPLETE.BLURAY-GRP', None),  # a film's whole disc
    # one file of a pack, not the pack
    (SPY, '"[BlackRabbit] SPY x FAMILY (2022) - S01 [Bluray-1080p][AV1]/SPY x FAMILY (2022) - S01E02 - SECURE A WIFE [AV1]"', MAYBE),
    # the number in front counts the post's files
    (HEIST, "[02 20] - 'Money.Heist.S01E03.Episode.3.EAC3.5.1.1080p.WEBRip.x265-iVy.part01.rar'", None),
    (drawn("Frieren: Beyond Journey's End S02E05"), 'Frieren Beyond Journey s End S02E05 1080p WEB H.264 AAC-Tsundere-Raws-DSNP', MAYBE),
    (drawn('Squid Game S02E01'), 'Squid Game - S02E03 - 001 - [x264-WEBDL-1080p EAC3 Atmos-5.1]', None),
    (drawn('The Closer S04E04'), 'ohd-the.closer.720p.s04e04', MAYBE),
    (drawn('The Closer S04E04'), 'The Closer 2005 Staffel 4', MAYBE),
    (drawn('Jujutsu Kaisen S02E23'), 'Jujutsu.Kaisen.2nd.Season.E23.Der.Shibuya.Vorfall.German.2023.ANiME.DL.1080p.BluRay.x264-STARS', MAYBE),
    (drawn('Chainsaw Man S01E05'), '05 - Chainsaw Man [BDRip][720p][AVC10][AAC][Dual][BEE1F055]', MAYBE),
    (drawn('Camera Cafe S04E21'), 'Camera.cafe.4x21.Mentiras.pagadas.08-10-08.[DVBRip.by.dsigual][TusSeries.com]', EPISODE),
    (drawn('60 Minutes S30E31'), '60.Minutes.AU.S30E31.WS.PDTV.XviD-RTA', EPISODE),  # the title rule knows AU
    (drawn('Brothers S02E04'), 'Brothers and Sisters S02E04 States of the Union 1080p DSNP WEB-DL DD 5 1 H 264-playWEB', None),
    (drawn('Brothers S02E92', numbers=(354,)), 'Property.Brothers.S02.1080p.WEB-DL-GRP', None),
]


class ReadTest(unittest.TestCase):
    def test_real_names(self):
        for d, name, want in REAL:
            with self.subTest(drawn=d.title[2], name=name):
                self.assertEqual(episode_item.read(name, d)[0], want)

    def test_a_number_counted_straight_through_that_the_play_never_asked_may_be_any_later_one(self):
        self.assertEqual(episode_item.read('Attack.On.Titan.E77.1080p-X', TITAN._replace(numbers=set()))[0], MAYBE)
        self.assertEqual(episode_item.read('Attack.On.Titan.E76.1080p-X', TITAN)[0], None)

    def test_no_way_of_writing_it_is_surely_another(self):
        ward = drawn('KaijuFlow Ward S03E02', aired='2024-03-14')
        for tail in ('Seasons.1.to.5', 'Season.1.-.Season.5', 'S01-S02-S03', 'S01,S02,S03', 'S1-S5', 'Saison 3', 'S03.E01-E08', '3x01-08',
                     'S03EP02', 'S3E2', 'S03E01.E02', 'S03E02v2', 'S03.Part1', 'Seasons 1, 2 and 3', 'S01-03+Specials', 'Season Three',
                     'All.Seasons', '5.Seasons', 'Integrale', '4K.S03', '[3x02]', '3.02', 'Se03Ep02', 'T03E02', 'Third Season E02',
                     '(S01-05)', 'S01 thru S05', 'Seasons.One.To.Five', 'S01toS05', 'S01-Current', 'S03 DISC 1', 'Series 3 Episode 2', 'Vol.3', 'Part.3', 'Book.3.E02',
                     'Episode.2', '1-5', 'S2024E02', '2024-03-14', '14-03-24', '240314', '20240314', 'March.14.2024', '14.Mar.2024'):
            with self.subTest(tail=tail):
                self.assertIsNotNone(episode_item.read(f'KaijuFlow.Ward.{tail}.1080p-GRP', ward)[0])
        for name in ('KaijuFlowWard.S03E02', 'Kaiju.Flow.Ward.S01-S05', 'S03E02.KaijuFlow.Ward', '3x02 - KaijuFlow Ward',
                     'www.site.com.KaijuFlow.Ward.S03E02', 'KaijuFlow Ward/Season 3/02.mkv', 'The KaijuFlow Ward - Season 3'):
            with self.subTest(name=name):
                self.assertIsNotNone(episode_item.read(name + '.1080p', ward)[0])

    def test_another_season_episode_or_day_is_surely_another(self):
        ward = drawn('KaijuFlow Ward S03E02', aired='2024-03-14', numbers=(25,))
        for tail in ('S02E02', 'S03E03-E10', 'S04-S06', 'S01-02', 'S02E01-S02E22', 'Season 2', 'Season 4-6', '2x02', 'S0202', 'S2023E05',
                     '2nd.Season.E02', '2023.01.01', 'S02.1080p.DDP5.1', 'S04D02', 'S03E03.10bit', '4.05', '4-6', '14-03-20', '20230314'):
            with self.subTest(tail=tail):
                self.assertIsNone(episode_item.read(f'KaijuFlow.Ward.{tail}.1080p.WEB.H264-GRP', ward)[0])

    def test_why_says_what_the_item_names(self):
        self.assertEqual(episode_item.read('The.Wire.S01-05.COMPLETE-X', WIRE)[1], 'names a range that holds S04E07')
        self.assertEqual(episode_item.read('The.Wire.S04D07-X', WIRE)[1],
                         "holds the name and may hold S04E07, but the check's title rule turns it away")

    def test_mixed_script_leftovers_do_not_match_via_known_or_searched_names(self):
        # #1212: leftover-only releases from mixed-script drawn.known or drawn.names return None; verbatim full matches stay.
        pirate_known = drawn('Pirate King S01E05', known=['ONE PIECE ワンピース'])
        self.assertIsNone(episode_item.read('One.Piece.S01E05.1080p.WEB-DL-GRP', pirate_known)[0])
        self.assertIsNone(episode_item.read('One.Piece.S01-S05.1080p.WEB-DL-GRP', pirate_known)[0])
        self.assertEqual(episode_item.read('ONE.PIECE.ワンピース.S01E05.1080p.WEB-DL-GRP', pirate_known)[0], MAYBE)

        cars_known = drawn('Some Show S01E01', known=['카3: 새로운 도전'])
        self.assertIsNone(episode_item.read('3.S01E01.1080p.WEB-DL-GRP', cars_known)[0])

        aq_known = drawn('Aquaman and the Lost Kingdom S01E01', known=['Aquaman: Το Χαμένο Βασίλειο'])
        self.assertIsNone(episode_item.read('Aquaman.S01E01.1080p.WEB-DL-GRP', aq_known)[0])

        pirate_named = drawn('Pirate King S01E05', names=['ONE PIECE ワンピース'])
        self.assertIsNone(episode_item.read('One.Piece.S01E05.1080p.WEB-DL-GRP', pirate_named)[0])
        self.assertIsNone(episode_item.read('One.Piece.S01-05.1080p.WEB-DL-GRP', pirate_named)[0])
        self.assertEqual(episode_item.read('ONE.PIECE.ワンピース.S01E05.1080p.WEB-DL-GRP', pirate_named)[0], EPISODE)
        self.assertEqual(episode_item.read('ONE.PIECE.ワンピース.S01-05.1080p.WEB-DL-GRP', pirate_named)[0], PACK)


if __name__ == '__main__':
    unittest.main()

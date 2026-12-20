"""namefold (#776): a name's plain spellings, which the checks and the app (#777) read release names by. The shared list
of names holds both copies to the same spellings; their use by the title rule is tested on the shared table in
test_quickcheck.GarbledNameTest."""
import json
import os
import re
import sys
import unicodedata
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import namefold  # noqa: E402


class SpellingsTest(unittest.TestCase):
    def test_the_full_checks_name_and_its_mis_decodings(self):
        # 2026-12-09T073005Z-full-check: the release was KuruluAY.Osman.S06E30
        self.assertEqual(namefold.spellings('Kuruluş Osman'), ['kurulus osman', 'kuruluay osman', 'kurulua osman'])

    def test_a_mis_decoded_name_is_repaired_before_it_is_made_plain(self):
        self.assertEqual(namefold.spellings('KuruluÅŸ.Osman')[0], 'kurulus.osman')  # read as Windows-1252
        self.assertEqual(namefold.spellings('Kurulu\u00c5\u009f')[0], 'kurulus')  # read as Latin-1
        self.assertEqual(namefold.spellings('AmÃ©lie')[0], 'amelie')
        self.assertEqual(namefold.spellings('â€™')[0], '')  # a curly apostrophe, gone as an apostrophe is

    def test_a_name_in_its_own_letters_stays_as_it_is_before_it_is_made_plain(self):
        for name, plain in [('Amélie', 'amelie'), ('São Paulo', 'sao paulo'), ('Ølstykke', 'olstykke'), ('À la', 'a la')]:
            self.assertEqual(namefold.spellings(name)[0], plain)

    def test_special_letters_become_plain_ones(self):
        self.assertEqual(namefold.spellings('Straße Ærø Łódź Kızıl Þór Œuvre İstanbul')[0],
                         'strasse aero lodz kizil thor oeuvre istanbul')

    def test_german_letters_also_spelt_as_germans_release_them(self):
        self.assertEqual(namefold.spellings('Einzelgänger')[:2], ['einzelganger', 'einzelgaenger'])

    def test_danish_and_norwegian_letters_also_spelt_as_their_releases_spell_them(self):
        # #777: ø as oe and å as aa, beside the plain o and a, as German writes ä as ae
        self.assertEqual(namefold.spellings('Bølgen')[:2], ['bolgen', 'boelgen'])
        self.assertEqual(namefold.spellings('Små ulykker')[:2], ['sma ulykker', 'smaa ulykker'])
        self.assertEqual(namefold.plain_spellings('Øen Åen Hänsel'), ['oen aen hansel', 'oen aen haensel', 'oeen aaen hansel'])

    def test_a_name_in_other_letters_than_latin_has_no_garbled_spelling(self):
        for name in ['שטיסל', 'قلب', 'Ёлки', '東京物語', 'Αλέξης Ζορμπάς', 'Ёлки 2 (Yolki 2)']:
            self.assertEqual(namefold.spellings(name), [namefold.spellings(name)[0]], name)

    def test_the_windows_1252_table_is_the_code_pages_own(self):
        for b in range(0x80, 0xA0):
            try:
                want = bytes([b]).decode('cp1252')
            except UnicodeDecodeError:
                want = None
            self.assertEqual(namefold.CP1252.get(b), want, hex(b))

    def test_the_latin_table_is_unicodes_own(self):
        latin = {n for a, b in namefold.LATIN for n in range(a, b + 1)}
        for n in sorted(latin):  # names do not change, so this holds on every Unicode
            self.assertTrue(chr(n).isalpha() and unicodedata.name(chr(n)).startswith('LATIN'), hex(n))
        if unicodedata.unidata_version != '16.0.0':
            self.skipTest(f'the table is Unicode 16.0.0\'s; this Python knows {unicodedata.unidata_version}')
        self.assertEqual(latin, {n for n in range(0x80, 0x110000) if chr(n).isalpha()
                                 and unicodedata.name(chr(n), '').startswith('LATIN')})

    def test_the_common_letters_table_is_sorted_disjoint_and_nfkd_stable(self):
        latin = {n for a, b in namefold.LATIN for n in range(a, b + 1)}
        prev_end = 0x7F
        common = set()
        for a, b in namefold.COMMON_LETTERS:
            self.assertLessEqual(a, b, f'inverted range {(hex(a), hex(b))}')
            self.assertGreater(a, prev_end + 1 if prev_end > 0x7F else prev_end, f'unsorted or unmerged at {hex(a)}')
            prev_end = b
            for n in range(a, b + 1):
                c = chr(n)
                self.assertNotIn(n, latin, hex(n))
                self.assertTrue(c.isalpha(), hex(n))
                self.assertEqual(unicodedata.normalize('NFKD', c), c, hex(n))
                common.add(n)
        # Representative entries from Common, Latin-extra, and Inherited categories are not flagged as other-script
        for ch in ('ʼ', 'ː', 'ー', 'Ⅎ', 'ⅎ', 'ᳩ'):
            self.assertIn(ord(ch), common, hex(ord(ch)))
            self.assertFalse(namefold.has_other_script(f'Film {ch} 2024'), hex(ord(ch)))


class SharedListTest(unittest.TestCase):
    def test_a_mixed_script_name_is_leftover_only_unless_the_full_name_is_in_the_release(self):
        self.assertTrue(namefold.is_leftover_only('제로 A.D.: 새로운 시대', 'A.D.2026.1080p.VOSTFR.CAM.x264-FS'))
        self.assertFalse(namefold.is_leftover_only('제로 A.D.: 새로운 시대', '제로.A.D.새로운.시대.2026.1080p.WEB-DL.H264-GRP'))
        self.assertTrue(namefold.is_leftover_only('카3: 새로운 도전', '3.2017.HDRip.XviD.AC3-EVO'))
        self.assertFalse(namefold.is_leftover_only('카3: 새로운 도전', '카3.새로운.도전.2017.1080p.BluRay.x264-GRP'))
        self.assertTrue(namefold.is_leftover_only('Aquaman: Το Χαμένο Βασίλειο', 'Aquaman.2023.1080p.WEB-DL.H264-GRP'))
        self.assertFalse(namefold.is_leftover_only('Aquaman: Το Χαμένο Βασίλειο',
                                                   'Aquaman.Το.Χαμένο.Βασίλειο.2023.1080p.WEB-DL.H264-GRP'))
        self.assertFalse(namefold.is_leftover_only('Kuruluş Osman', 'KuruluAY.Osman.S06E30.1080p.WEB-DL'))
        self.assertFalse(namefold.is_leftover_only('Titleː Subtitle', 'Title.Subtitle.2024.1080p.WEB-DL'))
        self.assertFalse(namefold.is_leftover_only('Oʼzbek', 'Ozbek.2024.1080p.WEB-DL'))

    def test_every_name_of_the_shared_list_has_its_spellings(self):
        # tests/fixtures/name-spellings/spellings.json: the app's copy (src/parsers/nameFold.ts) is held to the same list
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, '..', '..', 'tests', 'fixtures', 'name-spellings', 'spellings.json'), encoding='utf-8') as f:
            names = json.load(f)
        for n in names:
            with self.subTest(name=n['name']):
                self.assertEqual((namefold.spellings(n['name']), namefold.plain_spellings(n['name']),
                                  namefold.plain(n['name']), namefold.has_other_script(n['name'])),
                                 (n['spellings'], n['plain'], n['spellings'][0], bool(n.get('otherScript'))))

    def test_the_apps_copy_holds_the_same_tables(self):
        # the shared list tries a few names; the two tables decide every other one
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, '..', '..', 'src', 'parsers', 'nameFold.ts'), encoding='utf-8') as f:
            ts = f.read()
        latin = ts[ts.index('export const LATIN'):]
        latin = latin[:latin.index('];')]
        self.assertEqual(tuple((int(a, 16), int(b, 16)) for a, b in re.findall(r'\[0x([0-9A-F]+), 0x([0-9A-F]+)\]', latin)),
                         namefold.LATIN)
        cp1252 = ts[ts.index('export const CP1252'):]
        cp1252 = cp1252[:cp1252.index('};')]
        self.assertEqual({int(b, 16): c for b, c in re.findall(r"0x([0-9A-F]{2}): '(.)'", cp1252)}, namefold.CP1252)


if __name__ == '__main__':
    unittest.main()

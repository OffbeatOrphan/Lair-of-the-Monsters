"""namefold (#776): a name's plain spellings, the one rule the checks read release names by (the app's in #777).
Its use by the title rule is tested on the shared table in test_quickcheck.GarbledNameTest."""
import os
import sys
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


if __name__ == '__main__':
    unittest.main()

"""A name's plain spellings (#776; GLOSSARY: Plain spellings): how a check reads a release name and a title's name
alike, so that a release written in plain letters, with accents, or mis-decoded still names its title. The app's
strict rule has a TypeScript copy (src/parsers/nameFold.ts, #777) and shares it with the check's judge on the owner's
decision (ADR 0015). What holds the two together: both give every name of tests/fixtures/name-spellings/spellings.json
the spellings listed there, test_namefold compares the app's LATIN and CP1252 tables with these, and both answer every
row of tests/fixtures/name-spellings/table.tsv. A name the list does not try can still differ, as can letters one
runtime's Unicode knows and the other's does not: change both copies or neither, and put the name that shows the
change in the list.

Plain is lower-case ASCII: mis-decoded text repaired first (UTF-8 read as Windows-1252 or Latin-1: `KuruluÅŸ` is
`Kuruluş`), then special letters to plain ones (LETTERS: ß to ss, ø to o, ł to l, æ to ae), accents off (ş to s, é to
e), apostrophes gone and `&` read as `and`. A name with ä, ø or å also has its spelt-out spelling (UMLAUTS, NORDIC: ä as
ae, ø as oe, å as aa), as German, Danish and Norwegian releases write them. Only the standard library: the two code
pages are a table here, so a copy in another language needs no codec."""
import itertools
import re
import unicodedata

# What Windows-1252 shows for the bytes 0x80-0x9F. Latin-1 has control characters there, as Windows-1252 has for the
# five bytes it leaves undefined (0x81, 0x8D, 0x8F, 0x90, 0x9D, as a browser reads them); every other byte is the
# character of its own number in both.
CP1252 = {0x80: '€', 0x82: '‚', 0x83: 'ƒ', 0x84: '„', 0x85: '…', 0x86: '†', 0x87: '‡', 0x88: 'ˆ', 0x89: '‰', 0x8A: 'Š',
          0x8B: '‹', 0x8C: 'Œ', 0x8E: 'Ž', 0x91: '‘', 0x92: '’', 0x93: '“', 0x94: '”', 0x95: '•', 0x96: '–', 0x97: '—',
          0x98: '˜', 0x99: '™', 0x9A: 'š', 0x9B: '›', 0x9C: 'œ', 0x9E: 'ž', 0x9F: 'Ÿ'}
BYTE_OF = {c: b for b, c in CP1252.items()}

# The letters that take no accent off to become plain, as the lower case has them.
LETTERS = {'ß': 'ss', 'æ': 'ae', 'œ': 'oe', 'ø': 'o', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i', 'ħ': 'h',
           'ŧ': 't'}
# German letters as a German release spells them without the dots: Einzelgänger as Einzelgaenger.
UMLAUTS = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue'}
# Danish and Norwegian letters as their releases also spell them (#777): Bølgen as Boelgen, Små as Smaa.
NORDIC = {'ø': 'oe', 'Ø': 'Oe', 'å': 'aa', 'Å': 'Aa'}


def _byte(c):
    """The byte that shows as character c when bytes are read as Windows-1252 or Latin-1; None for any other."""
    return ord(c) if ord(c) < 0x100 else BYTE_OF.get(c)


def repair(text):
    """Text with every mis-decoded character put back: a run of characters whose bytes, read as Windows-1252 or
    Latin-1, make one UTF-8 character becomes that character (`KuruluÅŸ` -> `Kuruluş`, `AmÃ©lie` -> `Amélie`); any other
    character stays."""
    out, i = [], 0
    while i < len(text):
        b = _byte(text[i])
        n = 0 if b is None else 1 if 0xC2 <= b <= 0xDF else 2 if 0xE0 <= b <= 0xEF else 3 if 0xF0 <= b <= 0xF4 else 0
        tail = [_byte(c) for c in text[i + 1:i + 1 + n]]
        if n and len(tail) == n and all(t is not None and 0x80 <= t <= 0xBF for t in tail):
            try:
                out.append(bytes([b, *tail]).decode('utf-8'))
                i += n + 1
                continue
            except UnicodeDecodeError:
                pass
        out.append(text[i])
        i += 1
    return ''.join(out)


def _fold(text):
    """Text as lower-case ASCII, as it stands: special letters to plain ones, accents off, apostrophes gone, `&` as `and`.
    Lower case again after the decomposition, which gives some characters upper-case letters (™ as TM, № as No)."""
    text = ''.join(LETTERS.get(c, c) for c in text.lower())
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()
    return re.sub(r"['`]", '', text).replace('&', ' and ')


def _misread(name, cp1252):
    """The name as its UTF-8 bytes read as Windows-1252 (cp1252) or Latin-1: `Kuruluş` -> `KuruluÅŸ`. A lone surrogate
    (JSON can carry one) is written as U+FFFD, as the app's copy's TextEncoder writes it."""
    name = re.sub('[\ud800-\udfff]', '\ufffd', name)
    return ''.join(CP1252.get(b, chr(b)) if cp1252 else chr(b) for b in name.encode('utf-8'))


def _splits(name, cp1252):
    """Whether a letter of the name, mis-decoded and made plain, holds a space it does not hold as it is (`ø` read as
    `Ã¸` is `a `): that spelling cuts a word in two (`Bølgen` as `ba lgen`), and the owner decided it is none (#777)."""
    return any(' ' in _fold(_misread(c, cp1252)) and ' ' not in _fold(c) for c in name if not c.isascii())


# The letters past ASCII whose Unicode 16 name starts with LATIN (ª, º, modifier letters, fullwidth letters and the Kelvin
# and Ångström signs are not), as first and last code points. Both copies hold this table, so they agree on every name
# whatever Unicode their runtime knows.
LATIN = ((0x00C0, 0x00D6), (0x00D8, 0x00F6), (0x00F8, 0x02AF), (0x1D00, 0x1D25), (0x1D62, 0x1D65), (0x1D6B, 0x1D77),
         (0x1D79, 0x1D9A), (0x1E00, 0x1EFF), (0x2090, 0x209C), (0x2184, 0x2184), (0x2C60, 0x2C7C), (0x2C7E, 0x2C7F),
         (0xA722, 0xA76F), (0xA771, 0xA787), (0xA78B, 0xA7CD), (0xA7D0, 0xA7D1), (0xA7D3, 0xA7D3), (0xA7D5, 0xA7DC),
         (0xA7F5, 0xA7F7), (0xA7FA, 0xA7FF), (0xAB30, 0xAB5A), (0xAB60, 0xAB64), (0xAB66, 0xAB68), (0xFB00, 0xFB06),
         (0x1DF00, 0x1DF1E), (0x1DF25, 0x1DF2A))


# Unicode 16 NFKD-stable letters past ASCII whose script is Latin, Common or Inherited and not in LATIN
# (modifier letters like ʼ, ː, ー, turned Latin letters, etc.), so has_other_script agrees with nameFold.ts
# (`(?![\p{Script=Latin}\p{Script=Common}\p{Script=Inherited}])\p{L}` after NFKD, matching #1208).
COMMON_LETTERS = ((0x02B9, 0x02C1), (0x02C6, 0x02D1), (0x02EC, 0x02EC), (0x02EE, 0x02EE), (0x0640, 0x0640),
                  (0x1CE9, 0x1CEC), (0x1CEE, 0x1CF3), (0x1CF5, 0x1CF6), (0x1CFA, 0x1CFA), (0x1D2F, 0x1D2F),
                  (0x1D3B, 0x1D3B), (0x1D4E, 0x1D4E), (0x2132, 0x2132), (0x214E, 0x214E), (0x2183, 0x2183),
                  (0x2E2F, 0x2E2F), (0x3006, 0x3006), (0x3031, 0x3035), (0x303C, 0x303C), (0x30FC, 0x30FC),
                  (0xA717, 0xA71F), (0xA788, 0xA788), (0xA9CF, 0xA9CF), (0x10780, 0x10780))


def _in_ranges(n, ranges):
    return any(a <= n <= b for a, b in ranges)


def _latin(name):
    """Whether every letter of the name is a Latin one, ASCII or in LATIN (`Kuruluş Osman`, not `Ёлки`, `東京物語` or `Nº`)."""
    return all(c.isascii() or _in_ranges(ord(c), LATIN) for c in name if c.isalpha())


def _repaired(name):
    """The name with its mis-decoded text repaired twice, so a name mis-decoded twice comes back too."""
    return repair(repair(str(name or '')))


def has_other_script(name):
    """Whether the repaired name holds a letter of another script than Latin, after NFKD (matching src/parsers/nameFold.ts
    and #1208's src/lookups/nameLookup.ts)."""
    return any(c.isalpha() and not c.isascii() and not _in_ranges(ord(c), LATIN)
               and not _in_ranges(ord(c), COMMON_LETTERS)
               for c in unicodedata.normalize('NFKD', _repaired(name)))


def _whole_words(text):
    """A repaired name as NFKC lower-case words, keeping letters of every script, marks and digits."""
    s = unicodedata.normalize('NFKC', _repaired(text)).lower()
    return ' '.join(''.join(g) for ok, g in itertools.groupby(s, lambda c: unicodedata.category(c)[0] in ('L', 'M', 'N'))
                    if ok)


def is_leftover_only(name, release):
    """Whether `name` holds another script's letters whose full form (NFKC lower-case words) does not appear in
    `release`: then its plain spelling holds only the stripped Latin or digit leftover, which must not make a release sure."""
    if not has_other_script(name):
        return False
    whole = _whole_words(name)
    return not whole or f' {whole} ' not in f' {_whole_words(release)} '


def plain(name):
    """A name's first spelling (`spellings(name)[0]`), the one a release name is read by, without working out the
    others."""
    return _fold(_repaired(name))


def _plain_spellings(name):
    """The plain spellings of a repaired name: plain, German, Danish and Norwegian, each once."""
    return list(dict.fromkeys([_fold(name), _fold(''.join(UMLAUTS.get(c, c) for c in name)),
                               _fold(''.join(NORDIC.get(c, c) for c in name))]))


def plain_spellings(name):
    """The spellings a name has in a release that kept its letters right: the name repaired and made plain, then its
    German spelling, then its Danish and Norwegian one (spellings' first ones, without the mis-decoded ones), each
    once."""
    return _plain_spellings(_repaired(name))


def spellings(name):
    """The plain spellings a name may take in a release name, each once: first the name itself, repaired and made plain
    (`KuruluÅŸ Osman` -> `kurulus osman`), then its German spelling (`einzelgaenger`), then its Danish and Norwegian
    one (`boelgen`, `smaa`), then the name mis-decoded, as Windows-1252 and as Latin-1, and made plain as a release
    that lost its accents has it (`Kuruluş` -> `kuruluay`, `kurulua`). A release name is read by the first; a title's name fits a release by any of them. Only a name in Latin
    letters gets the mis-decoded ones: another script's name, mis-decoded and made plain, is a letter or two (`שטיסל`
    as `oe`) that a release of another title can hold. A mis-decoded spelling that cuts a word in two (`_splits`) is
    left out."""
    name = _repaired(name)
    out = _plain_spellings(name)
    if _latin(name):
        out += [_fold(_misread(name, cp1252)) for cp1252 in (True, False) if not _splits(name, cp1252)]
    return list(dict.fromkeys(out))

"""A name's plain spellings (#776): the one rule by which a check reads a release name and a title's name alike, so that
a release written in plain letters, with accents, or mis-decoded still names its title. The app's release matching has
a TypeScript copy of it (src/parsers/nameFold.ts, beside src/parsers/searchFlow.ts's strictMatch, #777); both copies
are tested on the one shared table, tests/fixtures/name-spellings/table.tsv, so they cannot drift: change both or
neither.

Plain is lower-case ASCII: mis-decoded text repaired first (UTF-8 read as Windows-1252 or Latin-1: `KuruluÅŸ` is
`Kuruluş`), then special letters to plain ones (LETTERS: ß to ss, ø to o, ł to l, æ to ae), accents off (ş to s, é to
e), apostrophes gone and `&` read as `and`. A name with ä, ø or å also has its spelt-out spelling (UMLAUTS, NORDIC: ä as
ae, ø as oe, å as aa), as German, Danish and Norwegian releases write them. Only the standard library: the two code
pages are a table here, so a copy in another language needs no codec."""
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
    """Text as lower-case ASCII, as it stands: special letters to plain ones, accents off, apostrophes gone, `&` as `and`."""
    text = ''.join(LETTERS.get(c, c) for c in text.lower())
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()
    return re.sub(r"['`]", '', text).replace('&', ' and ')


def _misread(name, cp1252):
    """The name as its UTF-8 bytes read as Windows-1252 (cp1252) or Latin-1: `Kuruluş` -> `KuruluÅŸ`."""
    return ''.join(CP1252.get(b, chr(b)) if cp1252 else chr(b) for b in name.encode('utf-8'))


def _latin(name):
    """Whether every letter of the name is a Latin one (`Kuruluş Osman`, not `Ёлки` or `東京物語`)."""
    return all(c.isascii() or unicodedata.name(c, '').startswith('LATIN') for c in name if c.isalpha())


def plain_spellings(name):
    """The spellings a name has in a release that kept its letters right: the name repaired and made plain, then its
    German spelling, then its Danish and Norwegian one (spellings' first ones, without the mis-decoded ones), each
    once."""
    name = repair(str(name or ''))
    return list(dict.fromkeys([_fold(name), _fold(''.join(UMLAUTS.get(c, c) for c in name)),
                               _fold(''.join(NORDIC.get(c, c) for c in name))]))


def spellings(name):
    """The plain spellings a name may take in a release name, each once: first the name itself, repaired and made plain
    (`KuruluÅŸ Osman` -> `kurulus osman`), then its German spelling (`einzelgaenger`), then its Danish and Norwegian
    one (`boelgen`, `smaa`), then the name mis-decoded, as
    Windows-1252 and as Latin-1, and made plain as a release that lost its accents has it (`Kuruluş` -> `kuruluay`,
    `kurulua`). A release name is read by the first; a title's name fits a release by any of them. Only a name in Latin
    letters gets the mis-decoded ones: another script's name, mis-decoded and made plain, is a letter or two (`שטיסל`
    as `oe`) that a release of another title can hold."""
    name = repair(str(name or ''))
    out = plain_spellings(name)
    if _latin(name):
        out += [_fold(_misread(name, True)), _fold(_misread(name, False))]
    return list(dict.fromkeys(out))

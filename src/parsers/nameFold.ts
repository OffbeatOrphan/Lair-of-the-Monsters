/**
 * A name's plain spellings (#777): the one rule by which the strict rule (`strictMatch`, ./searchFlow.ts) reads a
 * release name and a title's name alike, so that a release written in plain letters, with accents, or mis-decoded still
 * names its title. It is a copy of the checks' rule, tools/brain/namefold.py (#776), the same in behavior; both copies
 * are tested on the one shared table, tests/fixtures/name-spellings/table.tsv, so they cannot drift: change both or
 * neither.
 *
 * Plain is lower-case ASCII: mis-decoded text repaired first (UTF-8 read as Windows-1252 or Latin-1: `KuruluÅŸ` is
 * `Kuruluş`), then special letters to plain ones (LETTERS: ß to ss, ø to o, ł to l, æ to ae), accents off (ş to s, é to
 * e), apostrophes gone and `&` read as `and`. A name with ä, ø or å also has its spelt-out spelling (UMLAUTS, NORDIC:
 * ä as ae, ø as oe, å as aa), as German, Danish and Norwegian releases write them. No codec and no dependency: the
 * two code pages are a table here.
 */

/** What Windows-1252 shows for the bytes 0x80-0x9F. Latin-1 has control characters there, as Windows-1252 has for the
 *  five bytes it leaves undefined (0x81, 0x8D, 0x8F, 0x90, 0x9D, as a browser reads them); every other byte is the
 *  character of its own number in both. */
export const CP1252: Readonly<Record<number, string>> = {
  0x80: '€', 0x82: '‚', 0x83: 'ƒ', 0x84: '„', 0x85: '…', 0x86: '†', 0x87: '‡', 0x88: 'ˆ', 0x89: '‰', 0x8A: 'Š',
  0x8B: '‹', 0x8C: 'Œ', 0x8E: 'Ž', 0x91: '‘', 0x92: '’', 0x93: '“', 0x94: '”', 0x95: '•', 0x96: '–', 0x97: '—',
  0x98: '˜', 0x99: '™', 0x9A: 'š', 0x9B: '›', 0x9C: 'œ', 0x9E: 'ž', 0x9F: 'Ÿ',
};
const BYTE_OF = new Map(Object.entries(CP1252).map(([b, c]) => [c, Number(b)]));

/** The letters that take no accent off to become plain, as the lower case has them. */
const LETTERS: Readonly<Record<string, string>> = {
  'ß': 'ss', 'æ': 'ae', 'œ': 'oe', 'ø': 'o', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ı': 'i', 'ħ': 'h', 'ŧ': 't',
};
/** German letters as a German release spells them without the dots: Einzelgänger as Einzelgaenger. */
const UMLAUTS: Readonly<Record<string, string>> = { 'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue' };
/** Danish and Norwegian letters as their releases also spell them (#777): Bølgen as Boelgen, Små as Smaa. */
const NORDIC: Readonly<Record<string, string>> = { 'ø': 'oe', 'Ø': 'Oe', 'å': 'aa', 'Å': 'Aa' };

const utf8 = new TextDecoder('utf-8', { fatal: true });

/** The byte that shows as character c when bytes are read as Windows-1252 or Latin-1; undefined for any other. */
function byteOf(c: string | undefined): number | undefined {
  if (c === undefined) return undefined;
  const n = c.codePointAt(0)!;
  return n < 0x100 ? n : BYTE_OF.get(c);
}

/**
 * Text with every mis-decoded character put back: a run of characters whose bytes, read as Windows-1252 or Latin-1,
 * make one UTF-8 character becomes that character (`KuruluÅŸ` -> `Kuruluş`, `AmÃ©lie` -> `Amélie`); any other character
 * stays.
 */
export function repair(text: string): string {
  const chars = [...text];
  const out: string[] = [];
  let i = 0;
  while (i < chars.length) {
    const b = byteOf(chars[i]);
    const n = b === undefined ? 0 : b >= 0xC2 && b <= 0xDF ? 1 : b >= 0xE0 && b <= 0xEF ? 2 : b >= 0xF0 && b <= 0xF4 ? 3 : 0;
    const tail = chars.slice(i + 1, i + 1 + n).map(byteOf);
    if (n && tail.length === n && tail.every(t => t !== undefined && t >= 0x80 && t <= 0xBF)) {
      try {
        out.push(utf8.decode(new Uint8Array([b!, ...(tail as number[])])));
        i += n + 1;
        continue;
      } catch { /* not UTF-8 (an overlong form or a surrogate): the character stays */ }
    }
    out.push(chars[i]);
    i++;
  }
  return out.join('');
}

/** Text as lower-case ASCII, as it stands: special letters to plain ones, accents off, apostrophes gone, `&` as `and`. */
function fold(text: string): string {
  const lower = [...text.toLowerCase()].map(c => LETTERS[c] ?? c).join('');
  return lower.normalize('NFKD').replace(/[^\x00-\x7f]/g, '').replace(/['`]/g, '').replace(/&/g, ' and ');
}

/** The name as its UTF-8 bytes read as Windows-1252 (cp1252) or Latin-1: `Kuruluş` -> `KuruluÅŸ`. */
function misread(name: string, cp1252: boolean): string {
  return [...new TextEncoder().encode(name)].map(b => (cp1252 && CP1252[b]) || String.fromCodePoint(b)).join('');
}

/** Whether every letter of the name is a Latin one (`Kuruluş Osman`, not `Ёлки` or `東京物語`). The Python copy asks
 *  whether a letter's Unicode name starts with LATIN; Unicode's Latin script also holds ª, º, modifier letters and
 *  fullwidth Latin letters, which no title is written in. */
function latin(name: string): boolean {
  return [...name].every(c => !/\p{L}/u.test(c) || /\p{Script=Latin}/u.test(c));
}

const once = (names: string[]) => [...new Set(names)];

/** The spellings a name has in a release that kept its letters right: the name repaired and made plain, then its
 *  German spelling, then its Danish and Norwegian one (`spellings`' first ones, without the mis-decoded ones), each
 *  once. */
export function plainSpellings(name: string): string[] {
  const repaired = repair(String(name ?? ''));
  return once([fold(repaired), fold(repaired.replace(/[äöüÄÖÜ]/g, c => UMLAUTS[c])),
    fold(repaired.replace(/[øØåÅ]/g, c => NORDIC[c]))]);
}

/**
 * The plain spellings a name may take in a release name, each once: first the name itself, repaired and made plain
 * (`KuruluÅŸ Osman` -> `kurulus osman`), then its German spelling (`einzelgaenger`), then its Danish and Norwegian
 * one (`boelgen`, `smaa`), then the name mis-decoded, as
 * Windows-1252 and as Latin-1, and made plain as a release that lost its accents has it (`Kuruluş` -> `kuruluay`,
 * `kurulua`). A release name is read by the first; a title's name fits a release by any of them. Only a name in Latin
 * letters gets the mis-decoded ones: another script's name, mis-decoded and made plain, is a letter or two (`שטיסל` as
 * `oe`) that a release of another title can hold.
 */
export function spellings(name: string): string[] {
  const repaired = repair(String(name ?? ''));
  const out = plainSpellings(repaired);
  if (latin(repaired)) out.push(fold(misread(repaired, true)), fold(misread(repaired, false)));
  return once(out);
}

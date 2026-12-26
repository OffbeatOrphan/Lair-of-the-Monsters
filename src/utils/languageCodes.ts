/**
 * Language helpers shared across indexer XML parsing, release merging, deduplication, and title lookups.
 */

/** Split a single Newznab language/subs attribute value into trimmed non-empty entries. */
export function splitIndexerLanguages(value: string): string[] {
  return value.split(/[,;]/).map(part => part.trim()).filter(Boolean);
}

/**
 * Combine indexer-reported language lists (audio or subtitle), preserving first-seen order and
 * removing empty entries and case-insensitive duplicates. Returns undefined when empty.
 */
export function mergeLanguageLists(...lists: (readonly string[] | undefined)[]): string[] | undefined {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const list of lists) {
    if (!Array.isArray(list)) continue;
    for (const raw of list) {
      if (typeof raw !== 'string') continue;
      const value = raw.trim();
      if (!value) continue;
      const key = value.toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(value);
    }
  }
  return out.length > 0 ? out : undefined;
}

/** ISO 639-2 (B/T) and common ISO 639-3 codes (as TVDB returns them) mapped to ISO 639-1. */
const ISO639_3_TO_1: Record<string, string> = {
  aar: 'aa', abk: 'ab', afr: 'af', aka: 'ak', alb: 'sq', amh: 'am', ara: 'ar', arg: 'an', arm: 'hy', asm: 'as',
  ava: 'av', ave: 'ae', aym: 'ay', aze: 'az', bak: 'ba', bam: 'bm', baq: 'eu', bel: 'be', ben: 'bn', bih: 'bh',
  bis: 'bi', bod: 'bo', bos: 'bs', bre: 'br', bul: 'bg', bur: 'my', cat: 'ca', ces: 'cs', cha: 'ch', che: 'ce',
  chi: 'zh', chu: 'cu', chv: 'cv', cmn: 'zh', cor: 'kw', cos: 'co', cre: 'cr', cym: 'cy', cze: 'cs', dan: 'da',
  deu: 'de', div: 'dv', dut: 'nl', dzo: 'dz', ell: 'el', eng: 'en', epo: 'eo', est: 'et', eus: 'eu', ewe: 'ee',
  fao: 'fo', fas: 'fa', fij: 'fj', fil: 'tl', fin: 'fi', fra: 'fr', fre: 'fr', fry: 'fy', ful: 'ff', geo: 'ka',
  ger: 'de', gla: 'gd', gle: 'ga', glg: 'gl', glv: 'gv', gre: 'el', grn: 'gn', guj: 'gu', hat: 'ht', hau: 'ha',
  hbs: 'sh', heb: 'he', her: 'hz', hin: 'hi', hmo: 'ho', hrv: 'hr', hun: 'hu', hye: 'hy', ibo: 'ig', ice: 'is',
  ido: 'io', iii: 'ii', iku: 'iu', ile: 'ie', ina: 'ia', ind: 'id', ipk: 'ik', isl: 'is', ita: 'it', jav: 'jv',
  jpn: 'ja', kal: 'kl', kan: 'kn', kas: 'ks', kat: 'ka', kau: 'kr', kaz: 'kk', khm: 'km', kik: 'ki', kin: 'rw',
  kir: 'ky', kom: 'kv', kon: 'kg', kor: 'ko', kua: 'kj', kur: 'ku', lao: 'lo', lat: 'la', lav: 'lv', lim: 'li',
  lin: 'ln', lit: 'lt', ltz: 'lb', lub: 'lu', lug: 'lg', mac: 'mk', mah: 'mh', mal: 'ml', mao: 'mi', mar: 'mr',
  may: 'ms', mkd: 'mk', mlg: 'mg', mlt: 'mt', mon: 'mn', mri: 'mi', msa: 'ms', mya: 'my', nau: 'na', nav: 'nv',
  nbl: 'nr', nde: 'nd', ndo: 'ng', nep: 'ne', nld: 'nl', nno: 'nn', nob: 'nb', nor: 'no', nya: 'ny', oci: 'oc',
  oji: 'oj', ori: 'or', orm: 'om', oss: 'os', pan: 'pa', per: 'fa', pli: 'pi', pol: 'pl', por: 'pt', pus: 'ps',
  que: 'qu', roh: 'rm', ron: 'ro', rum: 'ro', run: 'rn', rus: 'ru', sag: 'sg', san: 'sa', sin: 'si', slk: 'sk',
  slo: 'sk', slv: 'sl', sme: 'se', smo: 'sm', sna: 'sn', snd: 'sd', som: 'so', sot: 'st', spa: 'es', sqi: 'sq',
  srd: 'sc', srp: 'sr', ssw: 'ss', sun: 'su', swa: 'sw', swe: 'sv', tah: 'ty', tam: 'ta', tat: 'tt', tel: 'te',
  tgk: 'tg', tgl: 'tl', tha: 'th', tib: 'bo', tir: 'ti', ton: 'to', tsn: 'tn', tso: 'ts', tuk: 'tk', tur: 'tr',
  twi: 'tw', uig: 'ug', ukr: 'uk', urd: 'ur', uzb: 'uz', ven: 've', vie: 'vi', vol: 'vo', wel: 'cy', wln: 'wa',
  wol: 'wo', xho: 'xh', yid: 'yi', yor: 'yo', yue: 'zh', zha: 'za', zho: 'zh', zul: 'zu',
};

/** Legacy or service-specific 2-letter codes normalized to standard ISO 639-1. */
const ISO639_1_ALIASES: Record<string, string> = {
  cn: 'zh', // TMDB uses 'cn' for Cantonese
  in: 'id',
  iw: 'he',
  ji: 'yi',
  mo: 'ro',
  nb: 'no',
  nn: 'no',
};

/** Sentinel values meaning "no language" or "undetermined" in TMDB / TVDB. */
const UNKNOWN_LANGUAGES = new Set(['xx', 'und', 'zxx', 'mul', 'mis', 'none', 'unknown']);

/**
 * Normalize a title's original language from TMDB (ISO 639-1, e.g. 'en', 'fr', 'cn') or
 * TVDB (ISO 639-2/3, e.g. 'eng', 'fra', 'jpn') into a canonical lowercase ISO 639-1 code.
 * Returns undefined when absent, undetermined, or unrecognized.
 */
export function normalizeOriginalLanguage(code: unknown): string | undefined {
  if (typeof code !== 'string') return undefined;
  const raw = code.trim().toLowerCase();
  if (!raw || UNKNOWN_LANGUAGES.has(raw)) return undefined;
  if (raw === 'es-419') return 'es-419';
  const base = raw.split(/[-_]/)[0];
  if (!base || UNKNOWN_LANGUAGES.has(base)) return undefined;
  if (base.length === 3) {
    const mapped = ISO639_3_TO_1[base];
    return mapped ? (ISO639_1_ALIASES[mapped] ?? mapped) : undefined;
  }
  if (/^[a-z]{2}$/.test(base)) return ISO639_1_ALIASES[base] ?? base;
  return undefined;
}


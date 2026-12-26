/** An indexer's word for a language as the ISO code the Biomes use, or undefined when it is none. Indexers write names
 *  ("English", "Spanish (Latin America)"), codes ("en", "eng", "pt-BR") and names of their own ("Unknown (he)"). */

/** The two written forms of Norwegian are one choice, and so are the spoken forms of Chinese. */
const SAME: Record<string, string> = { nb: 'no', nn: 'no', yue: 'zh' };
/** Names that English's own list of languages writes otherwise, and the places indexers write for Chinese. */
const NAMES: Record<string, string> = { mandarin: 'zh', 'norwegian bokmal': 'no', cn: 'zh', hk: 'zh', tw: 'zh' };

const inEnglish = new Intl.DisplayNames(['en'], { type: 'language', fallback: 'none' });
const LETTERS = [...'abcdefghijklmnopqrstuvwxyz'];
/** Every language's English name to its code: the two-letter ones, and Cantonese. An old code that stands for a newer
 *  one ("iw") gives the newer. */
const BY_NAME = new Map([...LETTERS.flatMap((a) => LETTERS.map((b) => a + b)), 'yue']
  .flatMap((code) => {
    const name = inEnglish.of(code);
    return name ? [[name.toLowerCase(), Intl.getCanonicalLocales(code)[0]] as const] : [];
  }));

function byCode(word: string): string | undefined {
  if (!/^[a-z]{2,3}(?:[-_][a-z0-9]{2,4})?$/i.test(word)) return undefined;
  const { language, region } = new Intl.Locale(word.replace('_', '-'));
  if (!inEnglish.of(language)) return undefined;
  // Every Spanish but Spain's is Latin America's
  return language === 'es' && region && region !== 'ES' ? 'es-419' : language;
}

export function languageCode(said: string): string | undefined {
  const [, word, more = ''] = /^([^()]*?)\s*(?:\(([^()]*)\))?$/.exec(said.trim().toLowerCase()) ?? [];
  if (!word) return undefined;
  if (word === 'spanish' && /latin/.test(more)) return 'es-419';
  const code = word === 'unknown' ? byCode(more) : NAMES[word] ?? BY_NAME.get(word) ?? byCode(word);
  return code && (SAME[code] ?? code);
}

/** Several of them, each code once; words that are no language are left out. */
export function languageCodes(said: readonly string[] = []): string[] {
  return [...new Set(said.map(languageCode).filter((code) => code !== undefined))];
}

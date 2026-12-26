// The eight questions of a Biome, in the order they are asked: their words, when each counts as answered, the line a
// folded one shows, and what changes along with an answer. Pure: the page (QuestionsPage.tsx) only draws it.
import {
  EXTRAS, HOLD_ON, LANGUAGES, LAST_RESORTS, SERVICES, SHARPNESS, SOURCES, COLORS,
  type BiomeDraft, type Color, type Extra, type GbPerHour, type HoldOn, type Language, type LastResort, type Levels, type Service, type Sharpness, type Source,
} from '../biome.ts';

export type QuestionId = 'languages' | 'sharpness' | 'source' | 'color' | 'extras' | 'size' | 'lastResort' | 'holdOn';

export interface Choice<T extends string> {
  value: T;
  name: string;
  about?: string;
}

const choices = <T extends string>(values: readonly T[], words: Record<T, [name: string, about?: string]>): Choice<T>[] =>
  values.map((value) => ({ value, name: words[value][0], about: words[value][1] }));

const languageNames = new Intl.DisplayNames(['en'], { type: 'language' });
export const LANGUAGE_CHOICES = LANGUAGES.map((value): Choice<Language> => ({ value, name: value === 'es-419' ? 'Latin American Spanish' : languageNames.of(value) ?? value }));
export const SHARPNESS_CHOICES = choices<Sharpness>(SHARPNESS, {
  '4k': ['4K', 'The sharpest'],
  '1080p': ['1080p', 'Sharp, and smaller files'],
  '720p': ['720p', 'Fine on a small screen'],
});
export const SOURCE_CHOICES = choices<Source>(SOURCES, {
  remux: ['Remux', 'Straight from the disc, huge files'],
  bluray: ['Smaller Blu-ray', 'Shrunk from the disc'],
  web: ['Streaming', 'From Netflix, Apple TV+ and so on'],
});
export const SERVICE_CHOICES = choices<Service>(SERVICES, {
  hmax: ['HBO Max'], nf: ['Netflix'], atvp: ['Apple TV+'], amzn: ['Amazon'], dsnp: ['Disney+'], hulu: ['Hulu'], pcok: ['Peacock'], pmtp: ['Paramount+'],
});
export const COLOR_CHOICES = choices<Color>(COLORS, {
  dvHdr: ['Dolby Vision with HDR', 'Shows as HDR where Dolby Vision can’t'],
  dv: ['Dolby Vision without HDR', 'Nothing to fall back on'],
  hdr: ['HDR without Dolby Vision', 'HDR10 or HDR10+'],
  sdr: ['Normal color', 'Neither of the two'],
});
export const EXTRA_CHOICES = choices<Extra>(EXTRAS, {
  hybrid: ['Hybrid', 'The best parts of several sources'],
  imax: ['IMAX', 'The taller picture'],
  longer: ['Longer cut', 'Extended, or the director’s'],
  atmos: ['Atmos sound', 'For a soundbar or receiver that has it'],
  trusted: ['Trusted group', 'From the TRaSH Guides lists'],
});
export const LAST_RESORT_CHOICES = choices<LastResort>(LAST_RESORTS, {
  cinema: ['Cinema recordings', 'Filmed off the big screen: shaky, with bad sound'],
  threeD: ['3D', 'Two pictures side by side'],
  burnedIn: ['Burned-in subtitles', 'They can’t be turned off'],
  aiUpscale: ['Upscaled by AI', 'Old video made to look like 4K'],
  badlyMade: ['Badly made copies', 'From uploaders known for poor quality'],
});
export const HOLD_ON_CHOICES = choices<HoldOn>(HOLD_ON, {
  sharpness: ['Sharpness', 'Rather the sharpest one, wherever it’s from'],
  source: ['Where it’s from', 'Rather the right source, even if it’s less sharp'],
  color: ['Color', 'Rather the right color, even if it’s less sharp'],
  best: ['Let Codename: Kaiju find the best pick', 'The copy that comes closest to everything you asked for'],
});

/** A name inside a sentence: a plain word loses its capital, a name such as Remux, HDR or Netflix keeps it. */
const inside = (name: string) => (/^(Smaller|Streaming|Normal|Longer|Trusted|Cinema|Burned|Upscaled|Badly)/.test(name) ? name[0].toLowerCase() + name.slice(1) : name);
const nameIn = <T extends string>(all: Choice<T>[], v: T) => all.find((c) => c.value === v)?.name ?? v;
const levelWords = <T extends string>(all: Choice<T>[], level: T[], join = 'or') =>
  level.map((v, i) => (i ? inside(nameIn(all, v)) : nameIn(all, v))).join(` ${join} `);

/** Levels in words: "4K or 1080p, then 720p"; the words for any when nothing is picked. */
function levelsSaid<T extends string>(all: Choice<T>[], levels: Levels<T> | undefined, any: string, join = 'or') {
  if (!levels) return '';
  return levels.map((level, i) => (i ? `then ${inside(levelWords(all, level, join))}` : levelWords(all, level, join))).join(', ') || any;
}

/** The languages, main one first: "English, or else French or German". */
export const languagesSaid = (d: BiomeDraft) => (d.languages ?? []).map((l) => levelWords(LANGUAGE_CHOICES, l)).join(', or else ');

const gb = (n: number) => (n < 10 ? +n.toFixed(1) : Math.round(n));
/** A limit as the size of a film (2 hours) and of an episode (45 minutes). */
export const limitSaid = (perHour: number) => `Films up to about ${gb(perHour * 2)} GB, episodes up to about ${gb(perHour * 0.75)} GB`;

const picked = <T>(levels: Levels<T> | undefined, v: T) => !!levels?.flat().includes(v);
export const wantsStreaming = (d: BiomeDraft) => picked(d.source, 'web');

/** Where the slider starts when a limit is asked for: room for a Remux when one is picked. */
export const firstLimit = (d: BiomeDraft): GbPerHour => (picked(d.source, 'remux') ? 30 : 12);

/** Whether the limit would hold back the Remux that is picked: one in 4K is about twice as big as one in 1080p. */
export function limitTooSmallForRemux(d: BiomeDraft): boolean {
  const in4k = !d.sharpness?.length || picked(d.sharpness, '4k');
  return d.maxGbPerHour != null && picked(d.source, 'remux') && d.maxGbPerHour < (in4k ? 30 : 16);
}

/** The draft with new answers in it. The streaming service is asked only with streaming, so it comes and goes with it. */
export function answer(d: BiomeDraft, change: BiomeDraft): BiomeDraft {
  const next = { ...d, ...change };
  if ('source' in change) {
    if (next.source && !wantsStreaming(next)) next.service = [];
    else if (!wantsStreaming(d)) delete next.service;
  }
  for (const key of Object.keys(next) as (keyof BiomeDraft)[]) if (next[key] === undefined) delete next[key];
  return next;
}

export interface Question {
  id: QuestionId;
  /** Its short name, on the folded line. */
  name: string;
  ask: string;
  answered: (d: BiomeDraft) => boolean;
  /** The answer in one line. */
  said: (d: BiomeDraft) => string;
}

export const QUESTIONS: Question[] = [
  {
    id: 'languages', name: 'Language', ask: 'Which languages do you watch in?',
    answered: (d) => !!d.languages?.length && !!d.foreign,
    said: (d) => `${languagesSaid(d)}. ${d.foreign === 'dubbed' ? 'Foreign ones dubbed' : `Foreign ones in the original language${d.dubs ? ', a dub if there’s nothing else' : ', never a dub'}`}`,
  },
  { id: 'sharpness', name: 'Sharpness', ask: 'How sharp should it be?', answered: (d) => !!d.sharpness, said: (d) => levelsSaid(SHARPNESS_CHOICES, d.sharpness, 'Any') },
  {
    id: 'source', name: 'Where it’s from', ask: 'Where should it come from?',
    answered: (d) => !!d.source && !!d.service,
    said: (d) => levelsSaid(SOURCE_CHOICES, d.source, 'Any') + (d.service?.length ? `. ${levelsSaid(SERVICE_CHOICES, d.service, '')}` : ''),
  },
  { id: 'color', name: 'Color', ask: 'What kind of color?', answered: (d) => !!d.color, said: (d) => levelsSaid(COLOR_CHOICES, d.color, 'Any') },
  { id: 'extras', name: 'Extras', ask: 'What else would you like?', answered: (d) => !!d.extras, said: (d) => levelsSaid(EXTRA_CHOICES, d.extras, 'Nothing else', 'and') },
  {
    id: 'size', name: 'File size', ask: 'Is there a limit on the file size?',
    answered: (d) => d.maxGbPerHour !== undefined,
    said: (d) => (d.maxGbPerHour ? limitSaid(d.maxGbPerHour) : 'No limit'),
  },
  {
    id: 'lastResort', name: 'Last resorts', ask: 'Should Codename: Kaiju play these if there’s nothing else?',
    answered: (d) => !!d.lastResort,
    said: (d) => `Never: ${LAST_RESORT_CHOICES.filter((c) => !d.lastResort?.[c.value]).map((c, i) => (i ? inside(c.name) : c.name)).join(', ') || 'nothing'}`,
  },
  {
    id: 'holdOn', name: 'What matters most', ask: 'If you can’t have it all, what should Codename: Kaiju hold on to?',
    answered: (d) => !!d.holdOn, said: (d) => (d.holdOn ? nameIn(HOLD_ON_CHOICES, d.holdOn) : ''),
  },
];

const unanswered = (d: BiomeDraft) => {
  const i = QUESTIONS.findIndex((q) => !q.answered(d));
  return i < 0 ? QUESTIONS.length : i;
};

/** How many questions are behind the person: never past one without an answer. */
export const passed = (d: BiomeDraft, reached: number) => Math.min(reached, unanswered(d));

/** Where a kept draft goes on. The last resorts are on Never before anyone has seen them, so they count only once the
 *  question after them is answered. */
export function resumeAt(d: BiomeDraft): number {
  const at = unanswered(d);
  return QUESTIONS[at]?.id === 'holdOn' ? at - 1 : at;
}

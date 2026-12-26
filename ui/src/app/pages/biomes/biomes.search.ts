// The Biomes page's search results: the cards, Add, and each of a Biome's questions, which open on the default Biome.
// `target` names the `data-search-target` on the page.
import { QUESTIONS } from '@/biome/questions';
import type { SearchEntry } from '@/search/entries';

/** Other words for each question, by its short name. */
const WORDS: Record<string, string> = {
  Language: 'subtitles dubbed dubs original foreign audio',
  Sharpness: 'resolution resolutions 4K 1080p 720p quality',
  'Where it’s from': 'source remux Blu-ray web streaming service Netflix',
  Color: 'colour HDR Dolby Vision SDR',
  Extras: 'hybrid IMAX longer extended cut Atmos sound trusted groups',
  'File size': 'limit GB big small',
  'Last resorts': 'never cinema cam 3D burned-in subtitles AI upscale badly made',
  'What matters most': 'hold on to backup prefer order sort',
};

export const entries: SearchEntry[] = [
  {
    id: 'setting-biomes', group: 'Settings', label: 'Your Biomes', detail: 'Biomes',
    words: 'screen TV laptop phone device profile rename delete details note default results', to: '/biomes', target: 'biomes',
  },
  ...QUESTIONS.map((q): SearchEntry => ({
    id: `setting-biome-${q.id}`, group: 'Settings', label: q.name, detail: 'Default Biome', words: `${q.ask} ${WORDS[q.name] ?? ''}`, to: '/biomes/default', target: `biome-${q.id}`,
  })),
  { id: 'action-add-biome', group: 'Actions', label: 'Add a Biome', detail: 'Biomes', words: 'new screen TV laptop phone device profile', to: '/biomes', target: 'add-biome' },
];

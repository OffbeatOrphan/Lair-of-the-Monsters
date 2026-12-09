// The Install page's search result: the manifest link, as K's search had it.
import type { SearchEntry } from '@/search/entries';

export const entries: SearchEntry[] = [
  {
    id: 'setting-manifest-link', group: 'Settings', label: 'Manifest link', detail: 'Install',
    words: 'install stremio addon add-on player url copy link', to: '/install', target: 'manifest-link',
  },
];

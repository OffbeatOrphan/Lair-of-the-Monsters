/**
 * Device profiles: a named set of the three Results settings for one screen, chosen by the
 * install link's key. Each of a user's manifests (users.json) is one profile; the default is the one of the first key
 * (the link setup made, or the one installed before the upgrade: never chosen by its name, which can change), whose settings
 * are config.json's `filters` (today's place, which the Results page and the Expected settings read), and every other
 * keeps its own on its manifest record. Everything else a list uses (the search, its cache, every learned mark) is shared.
 *
 *  - `resultsSettingsFor(key)`: the settings a list asked through that key is filtered and sorted by.
 *  - `profilesOf`, `addProfile`, `newProfileName`, `saveProfileResults`: the settings API's (src/routes/profiles.ts).
 */

import { v4 as uuidv4 } from 'uuid';
import { addManifest, changeManifest, getManifests, getUserByManifestKey } from '../auth/auth.js';
import { config, updateSettings } from './index.js';
import { PROFILE_NAME_MAX, pickKaijuName } from './profileNames.js';
import { defaultResultsSettings, savedResultsSettings } from './resultsSettings.js';
import type { FilterConfig, Manifest } from '../types.js';

export interface DeviceProfile {
  /** The install link's key: `/stremio/<key>/manifest.json`. */
  key: string;
  name: string;
  /** The default profile: today's link, never deleted. */
  default: boolean;
  /** Its three Results settings. */
  filters: FilterConfig;
  createdAt: string;
  lastUsedAt?: string;
}

export { PROFILE_NAME_MAX };

const profileOf = (m: Manifest, isDefault: boolean): DeviceProfile => ({
  key: m.id, name: m.name, default: isDefault,
  filters: (isDefault ? config.filters : m.filters) ?? defaultResultsSettings(),
  createdAt: m.createdAt, ...(m.lastUsedAt ? { lastUsedAt: m.lastUsedAt } : {}),
});

/** A user's Device profiles, the default first. */
export function profilesOf(userId: string): DeviceProfile[] {
  return getManifests(userId).map((m, i) => profileOf(m, i === 0));
}

/** The Results settings a list asked through `manifestKey` follows: its profile's. A key that is no profile's (a test's
 *  stand-in) gets the default's. */
export function resultsSettingsFor(manifestKey: string): FilterConfig {
  const user = getUserByManifestKey(manifestKey);
  const i = user?.manifests.findIndex(m => m.id === manifestKey) ?? -1;
  if (!user || i <= 0) return config.filters ?? defaultResultsSettings();
  return user.manifests[i].filters ?? defaultResultsSettings();
}

/** What a search's cache and late answers are kept under for `manifestKey`: its user, so every profile of one user
 *  shares them (a key that is no profile's: itself). */
export function searchScopeOf(manifestKey: string): string {
  return getUserByManifestKey(manifestKey)?.id ?? manifestKey;
}

/** A profile's name as typed, or refused in words. */
function nameOf(userId: string, typed: unknown, except?: string): string {
  const name = typeof typed === 'string' ? typed.trim() : '';
  if (!name) throw new Error('Give the profile a name.');
  if (name.length > PROFILE_NAME_MAX) throw new Error(`A profile's name has at most ${PROFILE_NAME_MAX} characters.`);
  if (getManifests(userId).some(m => m.id !== except && m.name.toLowerCase() === name.toLowerCase())) {
    throw new Error(`There is already a profile named "${name}".`);
  }
  return name;
}

/** The name a profile added with none gets: a kaiju name none of the user's profiles has (src/config/profileNames.ts). */
export function newProfileName(userId: string): string {
  return pickKaijuName(getManifests(userId).map(m => m.name));
}

/** A new profile, with a fresh install key and Codename: Kaiju's own Results settings. With no name (absent or blank) it
 *  gets a kaiju name (newProfileName); a typed one is kept as typed, or refused in words. */
export function addProfile(userId: string, typed: unknown): DeviceProfile {
  const blank = typed == null || (typeof typed === 'string' && !typed.trim());
  const name = blank ? newProfileName(userId) : nameOf(userId, typed);
  const made = addManifest(userId, { id: uuidv4(), name, createdAt: new Date().toISOString(), filters: defaultResultsSettings() });
  if (!made) throw new Error('No such user.');
  return profileOf(made, false);
}

/** Save one profile's three Results settings, kept as a save of the Results page keeps them (refused in words as it
 *  refuses them). The default's go where they always have (config.json's `filters`). Null: the user has no such profile. */
export function saveProfileResults(userId: string, key: string, sent: unknown): DeviceProfile | null {
  const i = getManifests(userId).findIndex(m => m.id === key);
  if (i < 0) return null;
  if (i === 0) {
    updateSettings({ filters: sent });
    return profilesOf(userId)[0];
  }
  const filters = savedResultsSettings(sent) as unknown as FilterConfig;
  const saved = changeManifest(userId, key, m => { m.filters = filters; });
  return saved && profileOf(saved, false);
}

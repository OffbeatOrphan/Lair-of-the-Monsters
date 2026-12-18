/**
 * A Device profile's name: at most PROFILE_NAME_MAX characters, typed or given. The names Add gives a new profile are 25
 * hand-picked kaiju names, checked once against the monsters and characters there are. One is picked at random among
 * those no profile of the user has (case doesn't matter). When all 25 are taken, a monster-film sequel of one is given
 * ("Return of Shimagon", then "Revenge of Return of Shimagon"): never a number.
 */

/** The longest name a profile may have. */
export const PROFILE_NAME_MAX = 40;

export const KAIJU_NAMES: readonly string[] = [
  'Shimagon', 'Funagon', 'Kirigon', 'Buchira', 'Hoshira', 'Inkora', 'Kemora', 'Yamirax', 'Kurerax', 'Sunarax', 'Terulon',
  'Nemulon', 'Utalon', 'Sawagar', 'Numagar', 'Tokagar', 'Akadax', 'Hebidax', 'Mizudax', 'Gorotor', 'Mushitor', 'Hanetor',
  'Kazemos', 'Otomos', 'Soramos',
];

/** The sequel titles a taken name comes back under, in order. */
const SEQUELS = ['Return of', 'Revenge of', 'Rise of', 'Child of'];

/** A kaiju name none of `used` has, ignoring case: from the list while one is free, else a sequel of one.
 *  `random` is Math.random's stand-in. Refused in words only past hundreds of profiles, when no sequel fits a name's length. */
export function pickKaijuName(used: readonly string[], random: () => number = Math.random): string {
  const taken = new Set(used.map(n => n.toLowerCase()));
  let names: readonly string[] = KAIJU_NAMES;
  while (names.length > 0) {
    const free = names.filter(n => !taken.has(n.toLowerCase()));
    if (free.length > 0) return free[Math.min(free.length - 1, Math.floor(random() * free.length))];
    names = SEQUELS.flatMap(s => names.map(n => `${s} ${n}`)).filter(n => n.length <= PROFILE_NAME_MAX);
  }
  throw new Error('Give the profile a name.');
}

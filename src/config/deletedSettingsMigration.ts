// AltMount's leftovers in the `distributor` section, kept apart from migrations.ts so it can be tested without loading a
// config from disk.

/** The numbers of the `distributor` section that only AltMount's side used: the two connection shares and the quiet zone around its retries. */
const ALTMOUNT_NUMBERS = ['kaiju_share_pct', 'altmount_share_pct', 'quiet_zone_ms'];

/**
 * Drop what only AltMount needed from the `distributor` section: its login and the numbers above. True when anything
 * changed.
 */
export function dropAltmountSettings(c: Record<string, unknown>): boolean {
  const distributor = c.distributor as Record<string, unknown> | null | undefined;
  if (!distributor || typeof distributor !== 'object') return false;
  let changed = false;
  if ('altmountLogin' in distributor) { delete distributor.altmountLogin; changed = true; }
  const numbers = distributor.settings as Record<string, unknown> | null | undefined;
  if (numbers && typeof numbers === 'object') {
    for (const k of ALTMOUNT_NUMBERS) if (k in numbers) { delete numbers[k]; changed = true; }
  }
  return changed;
}

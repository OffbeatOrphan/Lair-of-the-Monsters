/**
 * Version routes — /api/version (#576, spec #574), behind the login.
 *   GET /api/version — { newest: { version, notes, line } } when the Kaiju Version Helper found a Version above the one
 *     KaijuFlow runs, else { newest: null }. `line` says whether every page shows "KaijuFlow <number> is out".
 *   POST /api/version/not-now { version } — hide the line until a higher number is out; answers as the GET does. Only
 *     for a number that is out, so it never hides a later Version: there is no "never".
 */

import { Router } from 'express';
import { isNewer, isVersion, type NewestVersion } from '../setup/newestVersion.js';

interface VersionDeps {
  /** The Version above this one in the helper's file, read fresh. */
  newest: () => NewestVersion | null;
  /** The highest Version the owner said Not now to (config's `notNowVersion`). */
  notNow: () => string | undefined;
  saveNotNow: (version: string) => void;
}

export function createVersionRoutes(deps: VersionDeps): Router {
  const router = Router();
  const answer = () => {
    const newest = deps.newest();
    const notNow = deps.notNow();
    return { newest: newest && { ...newest, line: !isVersion(notNow) || isNewer(newest.version, notNow) } };
  };
  router.get('/', (_req, res) => {
    res.json(answer());
  });
  router.post('/not-now', (req, res) => {
    const version: unknown = req.body?.version;
    const newest = deps.newest();
    if (!newest || !isVersion(version) || isNewer(version, newest.version)) {
      res.status(400).json({ message: 'Not saved: that Version is not out. Reload this page.' });
      return;
    }
    const before = deps.notNow();
    if (!isVersion(before) || isNewer(version, before)) {
      try {
        deps.saveNotNow(version);
      } catch {
        res.status(500).json({ message: "Not saved: KaijuFlow couldn't write its settings." });
        return;
      }
    }
    res.json(answer());
  });
  return router;
}

/**
 * Version routes — /api/version (#576, spec #574), behind the login.
 *   GET /api/version — { newest: { version, notes, line } } when the Kaiju Version Helper found a Version above the one
 *     KaijuFlow runs, else { newest: null }. `line` says whether every page shows "KaijuFlow <number> is out".
 */

import { Router } from 'express';
import type { NewestVersion } from '../setup/newestVersion.js';

interface VersionDeps {
  /** The Version above this one in the helper's file, read fresh. */
  newest: () => NewestVersion | null;
}

export function createVersionRoutes(deps: VersionDeps): Router {
  const router = Router();
  const answer = () => {
    const newest = deps.newest();
    return { newest: newest && { ...newest, line: true } };
  };
  router.get('/', (_req, res) => {
    res.json(answer());
  });
  return router;
}

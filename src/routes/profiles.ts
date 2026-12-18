/**
 * Device profile routes — /api/profiles, behind the login (src/config/deviceProfiles.ts).
 *   GET  /api/profiles           — the signed-in user's profiles, the default first: [{ key, name, default, filters, createdAt, lastUsedAt? }]
 *   POST /api/profiles { name }  — a new profile, with its own install key and Codename: Kaiju's own Results settings
 *   PUT  /api/profiles/:key { filters } — save one profile's three Results settings (the default's are /api/settings' `filters` too)
 * A refusal says why in words ({ error }): 400 for what can't be saved, 404 for a key that is no profile of this user's.
 */

import { Router, type Request } from 'express';
import type { DeviceProfile } from '../config/deviceProfiles.js';

interface ProfileDeps {
  profilesOf: (userId: string) => DeviceProfile[];
  addProfile: (userId: string, name: unknown) => DeviceProfile;
  saveProfileResults: (userId: string, key: string, filters: unknown) => DeviceProfile | null;
}

const userIdOf = (req: Request): string => (req as any).user?.userId;

export function createProfileRoutes(deps: ProfileDeps): Router {
  const router = Router();
  router.get('/', (req, res) => { res.json(deps.profilesOf(userIdOf(req))); });

  router.post('/', (req, res) => {
    try {
      res.json(deps.addProfile(userIdOf(req), req.body?.name));
    } catch (e) {
      res.status(400).json({ error: (e as Error).message });
    }
  });

  router.put('/:key', (req, res) => {
    try {
      const saved = deps.saveProfileResults(userIdOf(req), req.params.key, req.body?.filters);
      if (!saved) return res.status(404).json({ error: 'No such profile.' });
      res.json(saved);
    } catch (e) {
      res.status(400).json({ error: (e as Error).message });
    }
  });
  return router;
}

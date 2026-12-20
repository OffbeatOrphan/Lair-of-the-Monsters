/**
 * Authentication Middleware
 *
 * requireAuth - Protects API routes with JWT verification
 * validateManifestKey - Validates manifest key in Stremio URL paths
 */

import { Request, Response, NextFunction } from 'express';
import { verifyToken, getUserByManifestKey, getUserById, updateManifestLastUsed, loginNeeded, LOGIN_NEEDED, usersUnreadable, USERS_UNREADABLE } from './auth.js';

/** While the login file can't be read, every /api answer says so but the status, which says it too in its own words. */
export function refuseWhileUsersUnreadable(req: Request, res: Response, next: NextFunction): void {
  if (!usersUnreadable()) return next();
  if (req.method === 'GET' && req.path === '/auth/status') {
    res.json({ status: 'users_unreadable', error: USERS_UNREADABLE });
    return;
  }
  res.status(503).json({ error: USERS_UNREADABLE });
}

export function requireAuth(req: Request, res: Response, next: NextFunction): void {
  if (loginNeeded()) {
    res.status(401).json({ error: LOGIN_NEEDED });
    return;
  }

  // From the header alone: an address, its query included, is kept in histories and logs.
  const authHeader = req.headers.authorization;
  const token = authHeader?.startsWith('Bearer ') ? authHeader.slice(7) : undefined;

  if (!token) {
    res.status(401).json({ error: 'Authentication required' });
    return;
  }

  const payload = verifyToken(token);
  if (!payload) {
    res.status(401).json({ error: 'Invalid or expired token' });
    return;
  }

  const user = getUserById(payload.userId);
  if (!user) {
    res.status(401).json({ error: 'User not found' });
    return;
  }

  // Attach user info to request for downstream handlers
  (req as any).user = { userId: payload.userId, username: payload.username };
  next();
}

/** What each install link has open right now (a list being built, a video being sent), so a replaced link can cut it. */
const openUnder = new Map<string, Set<Response>>();

/** Cut every request still open under an install key: its connection is closed, so a video under way stops. Returns how many. */
export function cutOpenRequests(manifestKey: string): number {
  const open = openUnder.get(manifestKey);
  openUnder.delete(manifestKey);
  for (const res of open ?? []) res.destroy();
  return open?.size ?? 0;
}

export function validateManifestKey(req: Request, res: Response, next: NextFunction): void {
  if (usersUnreadable()) {
    res.status(503).json({ error: USERS_UNREADABLE }); // a Player is told why, not "not found"
    return;
  }
  const { manifestKey } = req.params;
  if (!manifestKey || !getUserByManifestKey(manifestKey)) {
    res.status(404).json({ error: 'Not found' });
    return;
  }
  updateManifestLastUsed(manifestKey);
  const open = openUnder.get(manifestKey) ?? new Set<Response>();
  openUnder.set(manifestKey, open);
  open.add(res);
  res.once('close', () => { open.delete(res); if (!open.size && openUnder.get(manifestKey) === open) openUnder.delete(manifestKey); });
  next();
}

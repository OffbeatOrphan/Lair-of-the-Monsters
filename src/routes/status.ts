/**
 * Status routes — /api/status/*
 *
 *   GET  /api/status               — the verdict, each connection, recent plays (each with its Device profile's current
 *                                    name, never its install key), today, the version
 *                                    (`?fresh=1` checks the connections now instead of using the last minute's check)
 *   POST /api/status/clear-cache   — forget saved searches, remembered Sources, and cached video bytes; settings stay.
 *   POST /api/status/clear-history — empty the saved plays (Recent plays and Today) and wipe disk cache + catalog.
 */
import { Router } from 'express';
import { getConnections } from '../status/connections.js';
import { verdictOf } from '../status/verdict.js';
import { clearPlays, recentPlays, todayOf } from '../status/plays.js';
import { formatBytes } from '../parsers/metadataParsers.js';

export interface ClearCacheOutcome {
  searches: number;
  sources: number;
  freedBytes?: number;
}

export interface ClearHistoryOutcome {
  freedBytes?: number;
}

export interface StatusDeps {
  version: string;
  /** Forget saved searches, remembered Sources, and (when active) the Yamata Reactor's disk cache. */
  clearCache: () => ClearCacheOutcome | Promise<ClearCacheOutcome>;
  /** Wipe the Yamata Reactor's disk cache and prepared catalog (`scope: 'all'`) alongside play history. */
  clearHistory?: () => ClearHistoryOutcome | Promise<ClearHistoryOutcome>;
  /** The current name of the Device profile with this install key; none for a deleted one. */
  profileNameOf: (key: string) => string | undefined;
}

export function createStatusRoutes(deps: StatusDeps): Router {
  const router = Router();

  router.get('/', async (req, res) => {
    try {
      const connections = await getConnections({ fresh: req.query.fresh === '1' });
      const plays = recentPlays().map(({ profileKey, ...p }) =>
        profileKey ? { ...p, profile: deps.profileNameOf(profileKey) ?? 'A deleted profile' } : p);
      res.json({ verdict: verdictOf(connections), connections, plays, today: todayOf(), version: deps.version });
    } catch (error) {
      res.status(500).json({ error: (error as Error).message });
    }
  });

  router.post('/clear-cache', async (_req, res) => {
    try {
      const { searches, sources, freedBytes } = await deps.clearCache();
      const s = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
      const freed = typeof freedBytes === 'number' && freedBytes > 0 ? formatBytes(freedBytes) : '';
      let message: string;
      if (searches + sources === 0 && !freed) {
        message = 'The cache was already empty. Settings stay.';
      } else if (freed && searches + sources === 0) {
        message = `Cleared ${freed} of cached video. Settings stay.`;
      } else if (freed) {
        message = `Cleared ${s(searches, 'saved search', 'saved searches')}, what it remembered of ${s(sources, 'Source', 'Sources')}, and ${freed} of cached video. Settings stay.`;
      } else {
        message = `Cleared ${s(searches, 'saved search', 'saved searches')} and what it remembered of ${s(sources, 'Source', 'Sources')}. Settings stay.`;
      }
      res.json({
        searches,
        sources,
        ...(freedBytes !== undefined ? { freedBytes } : {}),
        message,
      });
    } catch (error) {
      res.status(500).json({ error: (error as Error).message });
    }
  });

  router.post('/clear-history', async (_req, res) => {
    let plays: number;
    try {
      plays = clearPlays();
    } catch {
      res.status(500).json({ error: "the plays could not be written to Codename: Kaiju's settings folder, so they were kept" });
      return;
    }

    let freedBytes: number | undefined;
    if (deps.clearHistory) {
      try {
        const extra = await deps.clearHistory();
        freedBytes = extra?.freedBytes;
      } catch (error) {
        res.status(500).json({ error: `the Yamata Reactor could not clear its cache and catalog: ${(error as Error).message}` });
        return;
      }
    }

    const freed = typeof freedBytes === 'number' && freedBytes > 0 ? formatBytes(freedBytes) : '';
    const message = freedBytes === undefined
      ? 'History cleared.'
      : freed
        ? `History cleared, along with ${freed} of cached video and saved catalog entries.`
        : 'History cleared, along with saved catalog entries.';
    res.json({
      plays,
      ...(freedBytes !== undefined ? { freedBytes } : {}),
      message,
    });
  });

  return router;
}

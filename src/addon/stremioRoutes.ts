/**
 * Stremio add-on HTTP endpoints independent of the stream router:
 *   - GET /manifest.json — add-on manifest with absolute logo URL
 *   - GET /configure     — Stremio's "Configure" button target
 * and `mountPlayerLinks`, which mounts them, the stream list and the play routes under both install links.
 */
import express from 'express';
import { addonRouter, type AddonAnswers } from './addonRouter.js';
import { anyWebsite } from '../anyWebsite.js';

export interface StremioMetaDeps {
  manifest: { name: string; [key: string]: unknown };
  resolveBaseUrl: (req: express.Request) => string;
  getContext: () => { manifestKey?: string; baseUrl?: string } | undefined;
  profileNameOf: (manifestKey: string) => string | undefined;
}

/** Format the Stremio manifest display name for a Biome, falling back cleanly when unnamed. */
function formatManifestName(baseName: string, profileName?: string): string {
  const trimmed = profileName?.trim();
  return trimmed ? `${baseName} · ${trimmed}` : baseName;
}

/** Build a Biome-specific manifest response object without mutating the base manifest. */
function buildProfileManifest<T extends { name: string }>(
  baseManifest: T,
  baseUrl: string,
  profileName?: string,
): T & { logo: string } {
  return {
    ...baseManifest,
    name: formatManifestName(baseManifest.name, profileName),
    logo: `${baseUrl}/icon-512.png`,
  };
}

/** Redirect Stremio's Configure button cleanly to the settings UI without leaking the install key. */
function handleConfigure(_req: express.Request, res: express.Response): void {
  res.removeHeader('Access-Control-Allow-Origin');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate');
  res.redirect(302, '/');
}

/** Express router mounted behind `validateManifestKey` at both `/:manifestKey` and `/stremio/:manifestKey`. */
export function createStremioMetaRoutes(deps: StremioMetaDeps): express.Router {
  const router = express.Router({ mergeParams: false });

  // Serve manifest with Biome name and absolute logo URL (Stremio doesn't resolve relative paths correctly)
  router.get('/manifest.json', (req, res) => {
    const ctx = deps.getContext();
    const baseUrl = ctx?.baseUrl || deps.resolveBaseUrl(req);
    const profileName = ctx?.manifestKey ? deps.profileNameOf(ctx.manifestKey) : undefined;
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    res.end(JSON.stringify(buildProfileManifest(deps.manifest, baseUrl, profileName)));
  });

  // Stremio's Configure button opens /:manifestKey/configure or /stremio/:manifestKey/configure
  router.get('/configure', handleConfigure);

  return router;
}

export interface PlayerLinkDeps {
  meta: StremioMetaDeps;
  addon: AddonAnswers;
  /** The play routes (`/play/stream`, `/play/v`). */
  playRoutes: express.Router;
  validateManifestKey: express.RequestHandler;
  rememberPlayerAddressOf: express.RequestHandler;
  /** The request's context (its install key, base address and link prefix) for the routes under a link. */
  contextMiddleware: (pathPrefix: string) => express.RequestHandler;
}

/** The answer to a path no route answered. */
const notFound: express.RequestHandler = (_req, res) => { res.status(404).json({ error: 'Not found' }); };

/** The routes a Player reaches through an install link, at `/stremio/:manifestKey` (mounted first, so its prefix is
 *  never read as a key) and `/:manifestKey` (the older link). Mounted after the last `/api` route: an `/api` address
 *  no route answered ends here as not found, never read as an install key. Only a Player's own answers (the manifest,
 *  a stream list and a play) are for any website (`anyWebsite`); Configure, a wrong key and a path no route answers
 *  are for none, and such a path is not found, never the settings app. */
export function mountPlayerLinks(app: express.Express, deps: PlayerLinkDeps): void {
  app.use('/api', notFound);
  const stremioRouter = express.Router({ mergeParams: false });
  stremioRouter.use(createStremioMetaRoutes(deps.meta));
  stremioRouter.use(addonRouter(deps.addon));
  const { validateManifestKey, rememberPlayerAddressOf, playRoutes } = deps;
  for (const prefix of ['/stremio', '']) {
    const link = `${prefix}/:manifestKey`;
    app.use(`${link}/play`, anyWebsite, validateManifestKey, rememberPlayerAddressOf, playRoutes, notFound);
    // The very paths addonRouter answers, matched the same way (Express routes ignore case and a trailing slash).
    app.all([`${link}/manifest.json`, `${link}/stream/:type/:id/:extra?.json`], anyWebsite);
    app.use(link, validateManifestKey, rememberPlayerAddressOf, deps.contextMiddleware(prefix), stremioRouter, notFound);
  }
}

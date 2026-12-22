/**
 * Stremio add-on HTTP endpoints independent of the stream router:
 *   - GET /manifest.json — add-on manifest with absolute logo URL
 *   - GET /configure     — Stremio's "Configure" button target
 */
import express from 'express';

export interface StremioMetaDeps {
  manifest: { name: string; [key: string]: unknown };
  resolveBaseUrl: (req: express.Request) => string;
  getContext: () => { manifestKey?: string; baseUrl?: string } | undefined;
  profileNameOf: (manifestKey: string) => string | undefined;
}

/** Redirect Stremio's Configure button cleanly to the settings UI without leaking the install key. */
export function handleConfigure(_req: express.Request, res: express.Response): void {
  res.removeHeader('Access-Control-Allow-Origin');
  res.setHeader('Referrer-Policy', 'no-referrer');
  res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate');
  res.redirect(302, '/');
}

/** Express router mounted behind `validateManifestKey` at both `/:manifestKey` and `/stremio/:manifestKey`. */
export function createStremioMetaRoutes(deps: StremioMetaDeps): express.Router {
  const router = express.Router({ mergeParams: false });

  // Serve manifest with absolute logo URL (Stremio doesn't resolve relative paths correctly)
  router.get('/manifest.json', (req, res) => {
    const baseUrl = deps.getContext()?.baseUrl || deps.resolveBaseUrl(req);
    res.setHeader('Content-Type', 'application/json; charset=utf-8');
    res.end(JSON.stringify({ ...deps.manifest, logo: `${baseUrl}/icon-512.png` }));
  });

  // Stremio's Configure button opens /:manifestKey/configure or /stremio/:manifestKey/configure
  router.get('/configure', handleConfigure);

  return router;
}

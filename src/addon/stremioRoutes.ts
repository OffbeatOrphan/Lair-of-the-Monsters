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

/** Format the Stremio manifest display name for a Biome, falling back cleanly when unnamed. */
export function formatManifestName(baseName: string, profileName?: string): string {
  const trimmed = profileName?.trim();
  return trimmed ? `${baseName} · ${trimmed}` : baseName;
}

/** Build a Biome-specific manifest response object without mutating the base manifest. */
export function buildProfileManifest<T extends { name: string }>(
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
export function handleConfigure(_req: express.Request, res: express.Response): void {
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

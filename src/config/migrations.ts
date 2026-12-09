/**
 * Configuration Migrations
 *
 * Runs all one-time data migrations on startup:
 *  - .env indexer migration
 *  - Legacy single-provider health check → providers array
 *  - Legacy Tor → disabled
 *  - Legacy gluetunUrl/proxyMode:'gluetun' → proxyUrl/proxyMode:'http'
 *  - One-time filter/sort reset (v1.3.0)
 *  - An old stream display layout → its nearest entry style (#337)
 *  - The removed search services' settings dropped (ADR 0013), not saved
 *  - Deleted settings dropped (deletedSettingsMigration.ts), the search methods (#285), the search switches and Zyclops (#335) among them,
 *    and the settings fixed in #334 (delivery, buffers, User-Agents, search cache, Source memory)
 */

import 'dotenv/config';
import crypto from 'crypto';
import { configData, saveConfigFile } from './schema.js';
import { migrateLegacyCaps } from './capsMigration.js';
import { dropDeletedSettings, dropRemovedServices, DELETED_ENV, FIXED_ENV } from './deletedSettingsMigration.js';
import { foldResultsSettings } from './resultsSettings.js';
import { foldEntryStyle, ENTRY_STYLE_NAMES } from './entryStyle.js';
import { migrateToHeadStart } from './headStartMigration.js';

// The search services Codename: Kaiju no longer has (ADR 0013): an old config's settings of them are dropped on load and
// not written back here (a later save writes the config without them).
{
  const dropped = dropRemovedServices(configData as unknown as Record<string, unknown>);
  if (dropped.length > 0) console.log(`🧹 Dropped the settings of search services Codename: Kaiju no longer has (ADR 0013): ${dropped.join(', ')}`);
}

// Migrate from .env if config is empty and .env has indexers
if (configData.indexers.length === 0) {
  const indexerUrls = process.env.INDEXER_URL?.split(',').map(s => s.trim()).filter(Boolean) || [];
  const indexerKeys = process.env.INDEXER_API_KEY?.split(',').map(s => s.trim()).filter(Boolean) || [];

  if (indexerUrls.length > 0) {
    configData.indexers = indexerUrls.map((url, index) => ({
      name: `Indexer ${index + 1}`,
      url,
      apiKey: indexerKeys[index] || '',
      enabled: true,
    }));

    saveConfigFile(configData);
    console.log('✅ Migrated indexers from .env to config.json');
  }
}

// Migrate legacy single-provider health check config to providers array
if (configData.healthChecks?.usenetHost && !configData.healthChecks.providers?.length) {
  const hc = configData.healthChecks;
  configData.healthChecks = {
    providers: [{
      id: crypto.randomUUID(),
      name: 'Primary Provider',
      host: hc.usenetHost!,
      port: hc.usenetPort ?? 563,
      useTLS: hc.useTLS ?? true,
      username: hc.usenetUsername ?? '',
      password: hc.usenetPassword ?? '',
      enabled: true,
      type: 'pool'
    }],
  };
  saveConfigFile(configData);
  console.log('✅ Migrated health check config to multi-provider format');
}

// Migrate legacy useTor / proxyMode='tor' to disabled (Tor support removed)
if ((configData as any).useTor !== undefined || configData.proxyMode === 'tor' as any) {
  delete (configData as any).useTor;
  if (configData.proxyMode === 'tor' as any) {
    configData.proxyMode = 'disabled';
  }
  saveConfigFile(configData);
  console.log(`✅ Migrated legacy Tor config to disabled (Tor support removed)`);
}

// Migrate legacy gluetun proxy config to generic proxy naming
if ((configData as any).gluetunUrl !== undefined || configData.proxyMode === 'gluetun' as any) {
  if ((configData as any).gluetunUrl && !configData.proxyUrl) {
    configData.proxyUrl = (configData as any).gluetunUrl;
  }
  delete (configData as any).gluetunUrl;
  if (configData.proxyMode === 'gluetun' as any) {
    configData.proxyMode = 'http';
  }
  saveConfigFile(configData);
  console.log(`✅ Migrated legacy Gluetun proxy config to generic proxy naming`);
}

// The drag-to-build stream display is gone (#337): an old custom layout becomes the nearest ready-made entry style.
{
  const style = foldEntryStyle(configData as unknown as Record<string, unknown>);
  if (style) {
    saveConfigFile(configData);
    console.log(`✅ Entry style: the old custom layout is now the ${ENTRY_STYLE_NAMES[style]} style (#337)`);
  }
}

// AltMount is the only Backend (#188): an old config naming NzbDAV is read as AltMount.
// The NzbDAV connection, library and Backend-choice settings are dropped; the shared
// stream settings go with the deleted settings below (#200, #334).
{
  const c = configData as any;
  const NZBDAV_ONLY = ['backend', 'nzbdavUrl', 'nzbdavApiKey', 'nzbdavWebdavUrl', 'nzbdavWebdavUser', 'nzbdavWebdavPassword',
    'nzbdavMoviesCategory', 'nzbdavTvCategory', 'staleLibraryFolderCleanupVersion'];
  const LIBRARY_SEARCH = ['displayLibraryInResults', 'librarySearchThreshold', 'libraryApplyToMovies', 'libraryApplyToSeries',
    'librarySearchScanUncategorized', 'libraryRunOnCacheHit', 'libraryDeleteAllTile', 'libraryDeletePerStreamTile',
    'libraryDeleteAllPackScope', 'librarySkipTilePosition'];
  let dropped = false;
  const drop = (obj: Record<string, unknown> | undefined, keys: string[]) => {
    if (!obj) return;
    for (const k of keys) if (k in obj) { delete obj[k]; dropped = true; }
  };
  drop(c, NZBDAV_ONLY);
  drop(c.searchConfig, LIBRARY_SEARCH);
  drop(c.healthChecks, ['libraryPreCheck']);
  for (const f of [c.filters, c.movieFilters, c.tvFilters]) drop(f, ['preferLibraryResults']);
  if (dropped) {
    saveConfigFile(configData);
    console.log('✅ AltMount is the only Backend: removed the NzbDAV and library settings');
  }
}

// Deleted settings go from an old config (the one drop list, deletedSettingsMigration.ts): the list-time
// Smart and Fixed checks (#191), Auto-queue (#226), backups (#192) and the search methods (#285). Runs after the single-provider
// migration above, which still writes some of them.
{
  // The Results settings (#336): one set of three; the movie and TV overrides, the rules and the other filters go.
  if (foldResultsSettings(configData as unknown as Record<string, unknown>)) {
    saveConfigFile(configData);
    console.log('✅ Results settings: kept the resolutions, the prefer order and the entries per resolution; removed the movie and TV overrides, the regex and SEL rules and the other filters (#336)');
  }
  if (dropDeletedSettings(configData as unknown as Record<string, unknown>)) {
    saveConfigFile(configData);
    console.log('✅ Removed deleted settings: the list-time health checks (#191), Auto-queue (#226), backups (#192), the search methods (#285), the search switches and Zyclops (#335), the old Regeneration settings (#332)');
  }
  const ignored = DELETED_ENV.filter(name => process.env[name] !== undefined && process.env[name] !== '');
  if (ignored.length > 0) {
    console.warn(`⚠️  Deprecated env vars set but ignored: ${ignored.join(', ')}. A Source is always checked when it is played, only the Source being played is prepared, a failed list entry walks the whole list, and the Play entry is always on.`);
  }
  const fixed = FIXED_ENV.filter(name => process.env[name] !== undefined && process.env[name] !== '');
  if (fixed.length > 0) {
    console.warn(`⚠️  Deprecated env vars set but ignored: ${fixed.join(', ')}. Codename: Kaiju has one delivery, and fixed search cache and Source memory limits (#334).`);
  }
}

// Caps saved before they were marked read (#285, review of #279): their empty lists meant unknown, not "no ID".
{
  if (migrateLegacyCaps(configData as unknown as Record<string, unknown>)) {
    saveConfigFile(configData);
    console.log('✅ Indexer caps saved before #279 read again: an empty list is unknown (asked by IMDb)');
  }
}

// Remove the legacy NZB Fallback fields. The Play entry, the Head start and walking on fully replace
// it and are always on (#332), so there is nothing to carry over.
{
  const c = configData as any;
  const hadFallback = c.nzbdavFallbackEnabled !== undefined
    || c.nzbdavMaxFallbacks !== undefined
    || c.nzbdavFallbackOrder !== undefined
    || c.autoResolveOnSearch !== undefined
    || c.autoResolveTargets !== undefined;

  if (hadFallback) {
    delete c.nzbdavFallbackEnabled;
    delete c.nzbdavMaxFallbacks;
    delete c.nzbdavFallbackOrder;
    delete c.autoResolveOnSearch;
    delete c.autoResolveTargets;
    saveConfigFile(configData);
    console.log('✅ Removed legacy NZB Fallback config fields');
  }

  const removedEnv = ['NZBDAV_FALLBACK_ENABLED', 'NZBDAV_MAX_FALLBACKS', 'NZBDAV_FALLBACK_ORDER', 'AUTO_RESOLVE_ON_SEARCH', 'AUTO_RESOLVE_TARGETS'];
  const stillSet = removedEnv.filter(name => process.env[name] !== undefined && process.env[name] !== '');
  if (stillSet.length > 0) {
    console.warn(`⚠️  Deprecated env vars set but ignored: ${stillSet.join(', ')}. NZB Fallback was replaced by the Play entry — remove these from your environment.`);
  }
}

// The Head start (#206): a config that saved the old default, the Play entry on a press, gets the new one once.
{
  if (migrateToHeadStart(configData as unknown as Record<string, unknown>)) {
    saveConfigFile(configData);
    console.log('✅ The Play entry begins when the list is asked for (the Head start, #206)');
  }
}

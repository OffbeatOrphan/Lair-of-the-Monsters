/**
 * Cache Utilities
 * Re-exports cache stats and clear functions for external consumers.
 */

export { getCacheStats, clearReadyCache, forgetDeadSources, getCacheEntries, isStreamCached, saveCacheToDisk, evictReadyByVideoPath } from './streamCache.js';

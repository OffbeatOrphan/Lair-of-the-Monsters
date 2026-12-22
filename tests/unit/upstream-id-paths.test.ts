// A title's id and type come from a Player's request: in the Title lookup's addresses (Cinemeta, TMDB and TVDB) each
// is one path segment, encoded, so a slash, a dot-dot, a `?` or a `#` in it stays inside that segment. Nothing is
// sent: axios is faked and every address it was asked for is kept.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/upstream-id-paths.test.ts
import { test, before, after, mock } from 'node:test';
import assert from 'node:assert/strict';
import axios from 'axios';
import { configData } from '../../src/config/index.ts';
import { resolveTitle } from '../../src/addon/titleResolver.ts';
import { captureLogs } from './capture-logs.ts';

const asked: string[] = [];
const saved = { searchConfig: configData.searchConfig };

before(() => {
  configData.searchConfig = { ...saved.searchConfig, tmdbApiKey: 'synthetic-tmdb-key', tvdbApiKey: 'synthetic-tvdb-key' };
  mock.method(axios, 'get', async (url: string) => { asked.push(url); return { status: 200, data: {} }; });
  mock.method(axios, 'post', async () => ({ status: 200, data: { data: { token: 'synthetic-token' } } }));
});
after(() => {
  Object.assign(configData, saved);
  mock.restoreAll();
});

test('the id and the type are each one encoded path segment in every Title lookup address', async () => {
  const id = 'tt1/../../x?y=1#z';
  const type = 'series/../catalog';
  await captureLogs(async () => { await resolveTitle(type, id, 1, 1); });
  await captureLogs(async () => { await resolveTitle('movie', id); });
  await captureLogs(async () => { await resolveTitle('series', id, 1, 1); }); // TVDB is asked for a show only
  const enc = encodeURIComponent(id);
  const seen = (host: string) => asked.filter((u) => new URL(u).host === host).map((u) => u.slice(`https://${host}`.length));
  assert.ok(seen('v3-cinemeta.strem.io').includes(`/meta/${encodeURIComponent(type)}/${enc}.json`), asked.join('\n'));
  assert.ok(seen('v3-cinemeta.strem.io').includes(`/meta/movie/${enc}.json`), asked.join('\n'));
  assert.ok(seen('api.themoviedb.org').includes(`/3/find/${enc}`), asked.join('\n'));
  assert.ok(seen('api4.thetvdb.com').includes(`/v4/search/remoteid/${enc}`), asked.join('\n'));
  for (const url of asked) {
    assert.ok(!url.includes(id) && !url.includes('/../'), `the id is never a raw path in ${url}`);
  }
});

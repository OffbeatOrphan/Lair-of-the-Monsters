// KaijuFlow repairs the Kaiju Version Helper (#704, spec #574, ADR 0017), through a real browser and the settings folder.
// The helper renews config/helper-alive every minute. When it stays old for 10 minutes while KaijuFlow runs, KaijuFlow
// fetches the newest Version's helper and leaves it in config/new-helper/ for the rescue program, at most once a day.
// When that does not help, every settings page shows one line to paste in a terminal. The real KaijuFlow server is
// started the way a check starts it (rule "KaijuFlow is tested in a check's order"): first without helper-alive, as in
// development and the test copies. GitHub's Releases list is a stand-in on loopback, and KaijuFlow's one-minute timers
// run every 50 ms, so 10 minutes are half a second.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import { chromium } from 'playwright';
import { AxeBuilder } from '@axe-core/playwright';
import { createUiWorld, UI_WORLD_BOUNDARIES, TMDB_KEY } from './ui-world/world.mjs';

const root = process.env.A4_APP_ROOT, output = process.env.INTEGRATION_RESULTS;
assert.ok(root && output && fs.existsSync(root + '/../app-import.started'));
assert.match(root, /kaijuflow-a4-[^/]+\/positive\/work$/);
assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
const report = {
  id: 'INT-UI-HELPER-REPAIR-001',
  boundaries: [...UI_WORLD_BOUNDARIES, "config/helper-alive written by the test, as the Kaiju Version Helper renews it",
    "A stand-in for GitHub's Releases list and downloads", 'One-minute timers in KaijuFlow run every 50 ms'],
  results: [],
};
let failed = false;
const check = async (id, fn) => {
  if (failed) return report.results.push({ id, status: 'skipped', reason: 'an earlier step failed; the steps build on each other' });
  try {
    await fn();
    report.results.push({ id, status: 'pass' });
  } catch (e) {
    failed = true;
    report.results.push({ id, status: 'fail', error: String(e?.stack || e).slice(0, 3000) });
  }
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (what, ok, ms = 15_000) => {
  for (const end = Date.now() + ms; Date.now() < end; await wait(25)) if (await ok()) return;
  throw new Error(`timed out waiting for ${what}`);
};

const FILES = ['kaijuflow.py', 'kaijuflow-version.json', 'kaijuflow-version.json.sig'];
let releases = [], listUp = true, listAsked = 0;
const github = http.createServer((req, res) => {
  if (req.url.endsWith('/releases')) {
    listAsked++;
    res.writeHead(listUp ? 200 : 503).end(listUp ? JSON.stringify(releases) : '');
  } else res.end(req.url.slice(1)); // a file's text says which Release's it is
});
await new Promise((r) => github.listen(0, '127.0.0.1', r));
const gh = `http://127.0.0.1:${github.address().port}`;
const release = (tag, { files = FILES, ...more } = {}) => ({ tag_name: tag, draft: false, prerelease: false,
  assets: files.map((name) => ({ name, browser_download_url: `${gh}/${tag}/${name}` })), ...more });

const config = root + '/config', alive = config + '/helper-alive', left = config + '/new-helper', state = config + '/helper-repair.json';
let minute = 0;
const renew = () => { fs.writeFileSync(alive, ''); fs.utimesSync(alive, 1_800_000_000, 1_800_000_000 + 60 * ++minute); };
const leftFrom = () => fs.readdirSync(left).sort().map((f) => fs.readFileSync(`${left}/${f}`, 'utf8'));
/** The rescue program empties the folder; the day's one try is free again (or `tried` is kept), and KaijuFlow starts with `version`. */
const env = { KAIJUFLOW_VERSION: '0.1.1',
  NODE_OPTIONS: '--import=data:text/javascript,' + encodeURIComponent('const s=globalThis.setInterval;globalThis.setInterval=(f,ms,...a)=>s(f,ms===60000?50:ms,...a);') };
const again = async (version, tried) => {
  env.KAIJUFLOW_VERSION = version;
  for (const f of [left, state]) fs.rmSync(f, { recursive: true, force: true });
  if (tried) fs.writeFileSync(state, JSON.stringify(tried));
  await world.restart();
};

let world, browser;
try {
  world = await createUiWorld({ root, config: { searchConfig: { tmdbApiKey: TMDB_KEY } }, redirects: { 'https://api.github.com': gh }, env });
  const { token } = await world.setupUser();
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
  await ctx.addInitScript((t) => localStorage.setItem('auth_token', t), token);
  const page = await ctx.newPage();
  const line = async () => (await (await fetch(world.base + '/api/helper', { headers: { Authorization: `Bearer ${token}` } })).json()).line;
  releases = [release('v0.1.2'), release('v0.1.3'), release('v0.1.0'), release('v0.1.4', { files: FILES.slice(0, 2) }),
    release('v0.1.5', { prerelease: true }), release('v0.1.6-test.1'), release('v0.1.7', { draft: true }), release('../v9.9.9')];

  await check('without helper-alive (development, the test copies) nothing is fetched or shown', async () => {
    await wait(1500);
    assert.deepEqual([listAsked, fs.existsSync(left), await line()], [0, false, null]);
  });

  await check('while the helper renews the file nothing is fetched', async () => {
    for (let i = 0; i < 20; i++) { renew(); await wait(100); }
    assert.equal(listAsked, 0);
  });

  await check('a helper silent for 10 minutes: the newest signed, published Version\'s is left whole, once a day', async () => {
    await until('new-helper', () => fs.existsSync(left));
    assert.deepEqual(leftFrom(), FILES.slice().sort().map((f) => `v0.1.3/${f}`));
    await wait(1500);
    assert.equal(listAsked, 1);
    assert.deepEqual(fs.readdirSync(config).filter((f) => f.endsWith('.part')), []);
  });

  await check('when that did not help, a page shows the one line to paste, for the newest Version', async () => {
    const want = `python3 -c "import urllib.request; urllib.request.urlretrieve('https://github.com/ReyesPascal/KaijuFlow/releases/download/v0.1.3/kaijuflow.py', 'kaijuflow.py')" && sudo python3 -I kaijuflow.py repair v0.1.3`;
    await until('the line', async () => (await line()) !== null);
    for (const at of ['/status', '/account']) {
      await page.goto(world.base + at);
      await page.getByRole('heading', { name: 'Updates need a repair' }).waitFor();
      assert.equal(await page.getByLabel('Repair line').inputValue(), want);
      await page.getByText('Your settings are kept.').waitFor();
    }
    assert.deepEqual((await new AxeBuilder({ page }).analyze()).violations.map((v) => v.id), []);
    for (const width of [390, 1440]) {
      await page.setViewportSize({ width, height: 900 });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `no sideways scroll at ${width}`);
    }
    assert.equal((await fetch(world.base + '/api/helper')).status, 401, 'behind the login');
  });

  await check('KaijuFlow restarted the same day fetches nothing again and still shows the line', async () => {
    await world.restart();
    await until('the line', async () => (await line()) !== null);
    assert.equal(listAsked, 1);
  });

  await check('the helper is back: the line goes', async () => {
    renew();
    await until('no line', async () => { renew(); return (await line()) === null; });
    await page.goto(world.base + '/account');
    await page.getByRole('heading', { name: 'Account', exact: true }).waitFor();
    assert.equal(await page.getByLabel('Repair line').count(), 0);
  });

  await check('a Test Version takes the highest of any kind', async () => {
    await again('0.1.1-test.1');
    await until('new-helper', () => fs.existsSync(left));
    assert.equal(leftFrom()[0].split('/')[0], 'v0.1.6-test.1');
  });

  await check('a Version older than the one that runs is never left, and the line names the one that runs', async () => {
    await again('0.2.0');
    await until('the line', async () => (await line()) !== null);
    assert.equal(fs.existsSync(left), false);
    assert.match(await line(), / repair v0\.2\.0$/);
  });

  await check('the line never names an older Version that was fetched before an update', async () => {
    listUp = false;
    await again('0.2.0', { at: 0, left: true, tag: 'v0.1.3' });
    await until('the line', async () => (await line()) !== null);
    assert.match(await line(), / repair v0\.2\.0$/);
    await again('0.1.2', { at: 0, left: true, tag: 'v0.1.3' });
    await until('the line', async () => (await line()) !== null);
    assert.match(await line(), / repair v0\.1\.3$/);
  });

  await check('GitHub not answering leaves nothing, is not asked again within the hour, and the line is shown', async () => {
    listUp = false;
    await again('0.1.1');
    const before = listAsked;
    await until('the line', async () => (await line()) !== null);
    assert.deepEqual([listAsked - before, fs.existsSync(left)], [1, false]);
  });

  await check('the list is read where the helper last said it is, and nothing but a repo\'s name goes from there into the line', async () => {
    listUp = true;
    fs.writeFileSync(config + '/newest-version.json', JSON.stringify({ version: null, place: `${gh}/moved';reboot;'/releases` }));
    releases = [release('v0.1.8')];
    await again('0.1.1');
    await until('the line', async () => (await line()) !== null);
    assert.equal(leftFrom()[0].split('/')[0], 'v0.1.8');
    assert.ok(!(await line()).includes('reboot'));
  });
  report.status = report.results.every((r) => r.status === 'pass') ? 'pass' : 'fail';
} catch (e) {
  Object.assign(report, { status: 'fail', error: String(e?.stack || e) });
} finally {
  await browser?.close();
  if (report.status !== 'pass') report.server_output = world?.log().slice(-4000);
  await world?.stop();
  github.close();
}
fs.writeFileSync(output, JSON.stringify(report, null, 2));
console.log('INTEGRATION RESULT', JSON.stringify(report));
process.exit(report.status === 'pass' ? 0 : 1);

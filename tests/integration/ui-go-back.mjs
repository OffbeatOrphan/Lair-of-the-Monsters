// Go back to the Version before (#581, spec #574, ADR 0017), through a real browser and the settings folder. The Account
// page offers it while the Kaiju Version Helper names one (`before` in config/helper.json). The click leaves "go back"; the
// helper puts the settings of before that update back, and tells how it goes with `from` the Version left and `to` the one
// gone back to. The real KaijuFlow server is started the way a check starts it, without the helper's files first.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import { chromium } from 'playwright';
import { AxeBuilder } from '@axe-core/playwright';
import { createUiWorld, UI_WORLD_BOUNDARIES, TMDB_KEY } from './ui-world/world.mjs';
import { helperFiles, until } from './ui-world/helper-files.mjs';

const root = process.env.A4_APP_ROOT, output = process.env.INTEGRATION_RESULTS;
assert.ok(root && output && fs.existsSync(root + '/../app-import.started'));
assert.match(root, /kaijuflow-a4-[^/]+\/positive\/work$/);
assert.deepEqual(Object.keys(os.networkInterfaces()), ['lo']);
const report = {
  id: 'INT-UI-GO-BACK-001',
  boundaries: [...UI_WORLD_BOUNDARIES, "The helper's files written by the test, as the Kaiju Version Helper writes them", "KaijuFlow's 5-second look at the update comes every 50 ms, and its clock jumps ahead"],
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

let world, browser;
try {
  const helper = helperFiles(root);
  const env = { KAIJUFLOW_VERSION: '0.1.2', ...helper.env };
  world = await createUiWorld({ root, env, config: { searchConfig: { tmdbApiKey: TMDB_KEY } } });
  const { token } = await world.setupUser();
  browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' });
  await ctx.addInitScript((t) => localStorage.setItem('auth_token', t), token);
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  const line = page.getByRole('region', { name: 'New Version' }), going = page.getByRole('region', { name: 'Update', exact: true });
  const part = page.getByRole('region', { name: 'Version', exact: true });
  const goBack = (body, headers = { Authorization: `Bearer ${token}` }) => fetch(world.base + '/api/version/go-back', {
    method: 'POST', headers: { 'Content-Type': 'application/json', ...headers }, body: JSON.stringify(body) });
  const says = (words) => going.getByText(words, { exact: true }).waitFor();
  const button = part.getByRole('button', { name: 'Go back to 0.1.1', exact: true });
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const WORKING = 'Going back to 0.1.1: KaijuFlow will be back in about a minute.';
  const visit = async () => {
    const said = page.waitForResponse((r) => new URL(r.url()).pathname === '/api/version');
    await page.goto(world.base + '/account');
    await (await said).finished();
    await part.getByText(/^This KaijuFlow runs 0/).waitFor();
    await wait(100);
  };

  await check('with no Version to go back to, or a wrong one in the file, there is no button and no request', async () => {
    await visit();
    assert.equal(await page.getByRole('button', { name: /Go back/ }).count(), 0);
    for (const before of [null, '', 'v0.1.1', '0.1.2', '0.1.3', 1, '0.1.1\n']) {
      helper.put('helper.json', { address: '192.168.1.20', port: 1337, before });
      await visit();
      assert.equal(await page.getByRole('button', { name: /Go back/ }).count(), 0, String(before));
      assert.equal((await goBack({ version: before })).status, 400, String(before));
    }
    assert.equal(helper.request(), null);
  });

  await check('the Account page offers the Version before, and says that settings changed since are lost; not without a login', async () => {
    helper.put('helper.json', { address: '192.168.1.20', port: 1337, before: '0.1.1' });
    await visit();
    await button.waitFor();
    assert.equal(await button.evaluate((b) => document.getElementById(b.getAttribute('aria-describedby')).textContent),
      'Going back to 0.1.1 brings back the settings from before the update to 0.1.2. Settings changed since then are lost.');
    assert.equal((await goBack({ version: '0.1.1' }, {})).status, 401);
    assert.equal((await goBack({ version: '0.1.0' })).status, 400);
    assert.equal(helper.request(), null);
    assert.deepEqual((await new AxeBuilder({ page }).analyze()).violations.map((v) => v.id), []);
  });

  await check('while a video plays it asks first', async () => {
    helper.renew('playing');
    await button.click();
    const asks = page.getByRole('dialog', { name: 'Go back to KaijuFlow 0.1.1' });
    await asks.getByText('A video is playing; it will stop for about a minute. Settings changed since the update to 0.1.2 are lost. Go back anyway?', { exact: true }).waitFor();
    assert.equal(helper.request(), null);
    await asks.getByRole('button', { name: 'Go back anyway' }).click();
    await says(WORKING);
    assert.equal(helper.request(), 'go back\n');
    helper.remove('playing');
  });

  await check('a going back that did not work says why and is never tried again by itself', async () => {
    const taken = helper.take();
    helper.tell(taken, 'going back', '0.1.2', '0.1.1');
    await visit();
    await says(WORKING);
    assert.equal(await page.getByRole('button', { name: /Go back|Update now/ }).count(), 0);
    helper.tell(taken, 'nothing changed', '0.1.2', '0.1.1', 'KaijuFlow 0.1.1 did not start.');
    await says("Going back to 0.1.1 didn't work. KaijuFlow still runs 0.1.2, with your settings.");
    await going.getByText('What failed: KaijuFlow 0.1.1 did not start.', { exact: true }).waitFor();
    await going.getByText('You can try again on the Account page.', { exact: true }).waitFor();
    await button.waitFor(); // as that says
    helper.ahead(130);
    await wait(700);
    assert.deepEqual([helper.request(), helper.has('new-helper')], [null, false]);
    await going.getByRole('button', { name: 'Close' }).click();
    await button.waitFor();
  });

  await check('one no helper takes is waited for, then taken back after 10 minutes, with the line to paste', async () => {
    await button.click();
    await says(WORKING);
    helper.ahead(580);
    await wait(500);
    assert.equal(helper.request(), 'go back\n');
    helper.ahead(30);
    await says("Going back to 0.1.1 didn't work. KaijuFlow still runs 0.1.2, with your settings.");
    await page.getByLabel('Repair line').waitFor();
    await part.getByText('To go back to 0.1.1, repair updates first', { exact: true }).waitFor();
    assert.equal(await part.getByText(/are lost/).count(), 0, 'the repair loses no settings');
    assert.equal(await going.getByText(/try again/).count(), 0, 'the repair comes first');
    assert.match(await page.getByLabel('Repair line').inputValue(), / repair v0\.1\.2$/);
    assert.deepEqual([helper.request(), helper.has('new-helper')], [null, false]);
    helper.renew('helper-alive');
    await visit();
    await button.waitFor();
  });

  await check('it worked: the page is the old Version\'s and says so; the old click and the old Not now in its settings start and offer nothing', async () => {
    await page.evaluate(() => { window.before = true; });
    await button.click();
    await says(WORKING);
    const taken = helper.take();
    helper.tell(taken, 'going back', '0.1.2', '0.1.1');
    await world.kill();
    // 0.1.1's settings as copied during the update to 0.1.2, half an hour ago: its click was still open.
    const old = Date.parse(taken.clickedAt) - 1_800_000, data = JSON.parse(fs.readFileSync(helper.config + '/config.json', 'utf8'));
    helper.put('config.json', { ...data, notNowVersion: '0.1.0' });
    const click = JSON.parse(fs.readFileSync(helper.config + '/update-click.json', 'utf8')).click;
    helper.put('update-click.json', { click: { to: '0.1.2', from: '0.1.1', open: true, again: false, at: click.at - 1_800_000, askedAt: click.askedAt - 1_800_000, asked: old, first: old } });
    helper.put('helper.json', { address: '192.168.1.20', port: 1337 });
    helper.found('0.1.2');
    env.KAIJUFLOW_VERSION = '0.1.1';
    await world.restart();
    await wait(700);
    assert.deepEqual([helper.request(), helper.has('new-helper')], [null, false], 'an old click starts nothing');
    await says(WORKING);
    helper.tell(taken, 'went back', '0.1.2', '0.1.1');
    await says('KaijuFlow went back to 0.1.1, with the settings from before the update to 0.1.2.');
    assert.equal(await page.evaluate(() => window.before), undefined, 'loaded again');
    await wait(700);
    assert.deepEqual([helper.request(), helper.has('new-helper')], [null, false], 'nothing is tried again');
    await part.getByText('This KaijuFlow runs 0.1.1', { exact: true }).waitFor();
    await part.getByText(/^Last update, .*: KaijuFlow went back to 0\.1\.1/).waitFor();
  });

  await check('the line does not offer the Version gone back from, also after a restart; the Account page does, and Update now to it works', async () => {
    await going.getByRole('button', { name: 'Close' }).click();
    await going.waitFor({ state: 'detached' });
    await world.restart();
    await visit();
    assert.deepEqual([await line.count(), await page.getByRole('button', { name: /Go back/ }).count()], [0, 0]);
    await part.getByRole('button', { name: 'Update now' }).click();
    await says('Updating to 0.1.2: KaijuFlow will be back in about a minute.');
    assert.equal(helper.request(), 'update to 0.1.2\n');
    const taken = helper.take();
    helper.tell(taken, 'updating', '0.1.1', '0.1.2');
    helper.tell(taken, 'updated', '0.1.1', '0.1.2');
    await says('KaijuFlow was updated to 0.1.2. Your settings are kept.');
  });
  report.status = report.results.every((r) => r.status === 'pass') ? 'pass' : 'fail';
} catch (e) {
  Object.assign(report, { status: 'fail', error: String(e?.stack || e) });
} finally {
  await browser?.close();
  if (report.status !== 'pass') report.server_output = world?.log().slice(-4000);
  await world?.stop();
}
fs.writeFileSync(output, JSON.stringify(report, null, 2));
console.log('INTEGRATION RESULT', JSON.stringify(report));
process.exit(report.status === 'pass' ? 0 : 1);

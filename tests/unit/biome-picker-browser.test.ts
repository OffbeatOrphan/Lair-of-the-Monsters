// The picker every question of a Biome's set-up uses, in a real browser: headless Chromium taps, drags, touches and
// types on the settings app's own component. Vite builds a small page around it (fixtures/biome-picker/), so each way
// of asking (pick what you like, all of these, any, languages in order) is there by itself.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/biome-picker-browser.test.ts
import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import type { AddressInfo } from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import { chromium, type Browser, type BrowserContextOptions, type Page } from 'playwright';
import { AxeBuilder } from '@axe-core/playwright';
import { REPO_ROOT } from './redirect-config.ts';

const ui = path.join(REPO_ROOT, 'ui');
const fixture = path.join(REPO_ROOT, 'tests/unit/fixtures/biome-picker');
const built = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-biome-picker-'));
let browser: Browser, server: http.Server, base: string;

function launchChromium() {
  const bundled = chromium.executablePath();
  if (bundled && fs.existsSync(bundled)) return chromium.launch();
  const own = ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find((bin) => fs.existsSync(bin));
  return chromium.launch(own ? { executablePath: own } : {});
}

before(async () => {
  // Vite is the settings app's package, not the root's.
  const vite = await import(pathToFileURL(path.join(ui, 'node_modules/vite/dist/node/index.js')).href);
  await vite.build({
    root: fixture,
    configFile: path.join(ui, 'vite.config.ts'),
    logLevel: 'error',
    resolve: { alias: ['react', 'react-dom'].map((name) => ({ find: new RegExp(`^${name}(?=/|$)`), replacement: path.join(ui, 'node_modules', name) })) },
    build: { outDir: built, emptyOutDir: true },
  });
  const type: Record<string, string> = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css' };
  server = http.createServer((req, res) => {
    const name = new URL(req.url!, 'http://127.0.0.1').pathname;
    const file = path.join(built, name === '/' ? 'index.html' : name);
    if (!fs.existsSync(file)) return void res.writeHead(404).end();
    res.writeHead(200, { 'Content-Type': type[path.extname(file)] ?? 'application/octet-stream' }).end(fs.readFileSync(file));
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  base = `http://127.0.0.1:${(server.address() as AddressInfo).port}/`;
  browser = await launchChromium();
});
after(async () => {
  await browser?.close();
  server?.close();
  fs.rmSync(built, { recursive: true, force: true });
});

/** Opens the picker asked one way, gives it to `use`, and closes it again. */
async function withPicker(ask: string, use: (page: Page) => Promise<void>, how: BrowserContextOptions = {}) {
  const context = await browser.newContext({ viewport: { width: 900, height: 900 }, ...how });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await page.goto(`${base}?ask=${ask}`);
    await page.getByRole('group', { name: 'To pick' }).waitFor();
    await use(page);
    assert.deepEqual(errors, [], 'the page threw nothing');
  } finally {
    await context.close();
  }
}

const choice = (page: Page, name: string) => page.getByRole('group', { name: 'To pick' }).getByRole('button', { name: new RegExp(`^${name}`) });
const press = async (page: Page, ...names: string[]) => {
  for (const name of names) await choice(page, name).click();
};
const isPicked = async (page: Page, name: string) => (await choice(page, name).getAttribute('aria-pressed')) === 'true';
/** What the picker answers to the page around it. */
const answer = async (page: Page) => JSON.parse(await page.getByTestId('answer').innerText());
const button = (page: Page, name: string) => page.getByRole('button', { name, exact: true });
/** The levels as shown: [what the level is called, the picks on it]. */
const levels = (page: Page) =>
  page.getByRole('list', { name: 'Your order' }).evaluate((list) =>
    [...list.querySelectorAll('li:not([aria-hidden])')].map((li) => [
      li.querySelector('[data-level-name]')!.textContent,
      [...li.querySelectorAll('[role=group]')].map((card) => card.getAttribute('aria-label')),
    ]));
const focused = (page: Page) => page.evaluate(() => document.activeElement?.getAttribute('aria-label') ?? document.activeElement?.textContent);
const said = (page: Page) => page.getByRole('status').innerText();
/** 4K above 1080p above 720p. */
const threeInOrder = async (page: Page) => {
  await press(page, '4K', '1080p', '720p');
  await button(page, 'Put them in order').click();
  assert.deepEqual(await answer(page), [['4k'], ['1080p'], ['720p']]);
};

test('a tap picks, a second tap takes back, and nothing is picked at the start', () =>
  withPicker('sharpness', async (page) => {
    assert.equal(await answer(page), null, 'not answered yet');
    for (const name of ['4K', '1080p', '720p', 'Any is fine']) assert.equal(await isPicked(page, name), false);
    await press(page, '4K');
    assert.equal(await isPicked(page, '4K'), true);
    assert.deepEqual(await answer(page), [['4k']]);
    await press(page, '4K');
    assert.equal(await isPicked(page, '4K'), false);
    assert.equal(await answer(page), null, 'taking the last one back is no answer, not "any"');
  }));

test('a second pick is equal to the first, and so is a third', () =>
  withPicker('sharpness', async (page) => {
    await press(page, '4K', '1080p');
    assert.deepEqual(await answer(page), [['4k', '1080p']]);
    await page.getByText('You like these equally.').waitFor();
    await press(page, '720p');
    assert.deepEqual(await answer(page), [['4k', '1080p', '720p']]);
    assert.equal(await page.getByRole('list', { name: 'Your order' }).count(), 0, 'no order until it is asked for');
  }));

test('put in order: each on a level of its own, a new pick goes below, one taken back leaves no gap', () =>
  withPicker('sharpness', async (page) => {
    await press(page, '1080p', '4K');
    await button(page, 'Put them in order').click();
    assert.deepEqual(await levels(page), [['1st choice', ['1080p']], ['2nd choice', ['4K']]]);
    await press(page, '720p');
    assert.deepEqual(await levels(page), [['1st choice', ['1080p']], ['2nd choice', ['4K']], ['3rd choice', ['720p']]]);
    await press(page, '4K');
    assert.deepEqual(await levels(page), [['1st choice', ['1080p']], ['2nd choice', ['720p']]]);
  }));

test('up on the second of two goes above it, never equal to it', () =>
  withPicker('sharpness', async (page) => {
    await press(page, '4K', '1080p');
    await button(page, 'Put them in order').click();
    await button(page, '1080p: up').click();
    assert.deepEqual(await answer(page), [['1080p'], ['4k']]);
    await button(page, '1080p: down').click();
    assert.deepEqual(await answer(page), [['4k'], ['1080p']]);
  }));

test('up and down move a pick exactly one place, and stop at the ends', () =>
  withPicker('sharpness', async (page) => {
    await threeInOrder(page);
    await button(page, '4K: down').click();
    assert.deepEqual(await answer(page), [['1080p'], ['4k'], ['720p']]);
    await button(page, '4K: down').click();
    assert.deepEqual(await answer(page), [['1080p'], ['720p'], ['4k']]);
    assert.equal(await button(page, '4K: down').isDisabled(), true);
    assert.equal(await button(page, '1080p: up').isDisabled(), true);
    await button(page, '4K: up').click();
    assert.deepEqual(await answer(page), [['1080p'], ['4k'], ['720p']]);
  }));

test('Equal to above puts a pick on the level above; up and down bring it out just above or just below', () =>
  withPicker('sharpness', async (page) => {
    await threeInOrder(page);
    assert.equal(await button(page, '4K: equal to above').count(), 0, 'nothing is above the first');
    await button(page, '720p: equal to above (1080p)').click();
    assert.deepEqual(await levels(page), [['1st choice', ['4K']], ['2nd choiceEqually good', ['1080p', '720p']]]);
    await button(page, '720p: up').click();
    assert.deepEqual(await answer(page), [['4k'], ['720p'], ['1080p']], 'out of the pair, just above the other');
    await button(page, '1080p: equal to above (720p)').click();
    await button(page, '720p: down').click();
    assert.deepEqual(await answer(page), [['4k'], ['1080p'], ['720p']], 'out of the pair, just below the other');
  }));

test('up out of a pair at the top, and down out of a pair at the bottom', () =>
  withPicker('sharpness', async (page) => {
    await threeInOrder(page);
    await button(page, '1080p: equal to above (4K)').click();
    await button(page, '1080p: up').click();
    assert.deepEqual(await answer(page), [['1080p'], ['4k'], ['720p']]);
    await button(page, '720p: equal to above (4K)').click();
    await button(page, '4K: down').click();
    assert.deepEqual(await answer(page), [['1080p'], ['720p'], ['4k']]);
  }));

test('Make them all equal is the way back', () =>
  withPicker('sharpness', async (page) => {
    await threeInOrder(page);
    await button(page, 'Make them all equal').click();
    assert.deepEqual(await answer(page), [['4k', '1080p', '720p']]);
    assert.equal(await focused(page), 'Put them in order', 'the keyboard stays where it can go on');
  }));

test('any is one press: it takes the picks back, and a pick takes it back', () =>
  withPicker('service', async (page) => {
    await press(page, 'Netflix', 'Hulu', 'Any service');
    assert.deepEqual(await answer(page), [], 'any is an answer');
    assert.equal(await isPicked(page, 'Any service'), true);
    assert.equal(await isPicked(page, 'Netflix'), false);
    await press(page, 'Hulu');
    assert.equal(await isPicked(page, 'Any service'), false);
    assert.deepEqual(await answer(page), [['hulu']]);
    await press(page, 'Any service', 'Any service');
    assert.equal(await answer(page), null);
  }));

test('extras are wanted all together', () =>
  withPicker('extras', async (page) => {
    await press(page, 'Hybrid', 'IMAX', 'Atmos sound');
    await page.getByText('Codename: Kaiju looks for a copy with all of these.').waitFor();
    await button(page, 'Put them in order').click();
    await button(page, 'IMAX: equal to above (Hybrid)').click();
    assert.deepEqual(await levels(page), [['1st choiceAll of these', ['Hybrid', 'IMAX']], ['2nd choice', ['Atmos sound']]]);
  }));

test('languages go one below the other from the start, others come from a menu', () =>
  withPicker('languages', async (page) => {
    await press(page, 'Spanish', 'English');
    assert.deepEqual(await levels(page), [['Main', ['Spanish']], ['Backup', ['English']]]);
    assert.equal(await button(page, 'Make them all equal').count(), 0);
    await button(page, 'Another language').click();
    await page.getByRole('menuitem', { name: 'Polish' }).click();
    assert.deepEqual(await levels(page), [['Main', ['Spanish']], ['Backup', ['English']], ['2nd backup', ['Polish']]]);
    assert.equal(await isPicked(page, 'Polish'), true, 'it stands with the others now');
    await press(page, 'Polish');
    assert.deepEqual(await answer(page), [['es'], ['en']]);
    assert.equal(await focused(page), 'Another language', 'it went back into the menu, and the keyboard with it');
  }));

test('all of it by keyboard: focus follows the pick that moved', () =>
  withPicker('sharpness', async (page) => {
    const key = (k: string) => page.keyboard.press(k);
    await choice(page, '4K').focus();
    await key('Space');
    await key('Tab');
    await key('Enter');
    await key('Tab');
    await key('Space');
    assert.deepEqual(await answer(page), [['4k', '1080p', '720p']]);
    await key('Tab'); // Any is fine
    await key('Tab');
    assert.equal(await focused(page), 'Put them in order');
    await key('Enter');
    assert.equal(await focused(page), '4K: down', 'the first thing that can be moved');
    await key('Enter');
    assert.equal(await focused(page), '4K: down');
    await key('Enter');
    assert.deepEqual(await answer(page), [['1080p'], ['720p'], ['4k']]);
    assert.equal(await focused(page), '4K: up', 'at the end the other arrow is the one left');
    await key('Shift+Tab');
    assert.equal(await focused(page), '4K: equal to above (720p)');
    await key('Enter');
    assert.deepEqual(await answer(page), [['1080p'], ['720p', '4k']]);
    assert.equal(await focused(page), '4K: up');
  }));

test('a screen reader hears what is picked, on which level, and where a pick went', () =>
  withPicker('sharpness', async (page) => {
    await threeInOrder(page);
    const about = (name: string) => choice(page, name).evaluate((b) => document.getElementById(b.getAttribute('aria-describedby') ?? '')?.textContent);
    assert.equal(await about('1080p'), '2nd choice');
    await button(page, '1080p: up').click();
    assert.equal(await said(page), '1080p: 1st choice');
    assert.equal(await about('1080p'), '1st choice');
    await button(page, '4K: equal to above (1080p)').click();
    assert.equal(await said(page), '4K: 1st choice, equal to 1080p');
  }));

for (const colorScheme of ['light', 'dark'] as const) {
  for (const [ask, picks] of [['sharpness', ['4K', '1080p', '720p']], ['languages', ['English', 'Spanish', 'Japanese']]] as const) {
    test(`no accessibility fault and no sideways movement: ${ask}, ${colorScheme}`, () =>
      Promise.all([900, 390].map((width) =>
        withPicker(ask, async (page) => {
          const look = async (state: string) => {
            const { violations } = await new AxeBuilder({ page }).analyze();
            assert.deepEqual(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(' ')}`), [], `${state} ${width}`);
            assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `${state} ${width}: nothing sideways`);
          };
          await look('at the start');
          await press(page, ...picks);
          await look('picked');
          if (ask === 'sharpness') await button(page, 'Put them in order').click();
          await page.getByRole('button', { name: `${picks[2]}: equal to above` }).click();
          await look('in order');
        }, { colorScheme, viewport: { width, height: 844 }, reducedMotion: 'reduce' }))).then(() => undefined));
  }
}

// The page of a Biome's eight questions in a real browser, at its own addresses: the real server serves the built
// settings app (npm run build && npm run build:ui first) with its fakes on loopback, and headless Chromium goes through the
// questions by mouse and by keyboard, in light and dark, on a desk and on a phone. What the first set-up does with the
// answers is setup-biome-step.test.ts's; here nothing is saved from /setup/biome, so each test finds it not set up.
// Run: timeout 120 node --import tsx --test --test-force-exit tests/unit/biome-questions-browser.test.ts
// UI_SHOTS=<folder> keeps a picture of each state.
import { after, before, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { chromium, type Browser, type BrowserContextOptions, type Page } from 'playwright';
import { AxeBuilder } from '@axe-core/playwright';
import { REPO_ROOT } from './redirect-config.ts';

// What the code that runs in the page reads there; the tests are type-checked without a browser's names.
declare const document: any, getComputedStyle: any, localStorage: any;

const root = fs.mkdtempSync(path.join(os.tmpdir(), 'ck-biome-questions-'));
const shots = process.env.UI_SHOTS;
let world: any, token: string, browser: Browser;

function launchChromium() {
  const own = [chromium.executablePath(), '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser'].find((bin) => bin && fs.existsSync(bin));
  return chromium.launch(own ? { executablePath: own } : {});
}

before(async () => {
  for (const [from, to] of [['dist', 'dist'], ['ui/dist', 'ui/dist'], ['tests/integration/ui', 'ui-world'], ['tests/integration/parity', 'parity'], ['package.json', 'package.json']]) {
    fs.cpSync(path.join(REPO_ROOT, from), path.join(root, to), { recursive: true });
  }
  fs.symlinkSync(path.join(REPO_ROOT, 'node_modules'), path.join(root, 'node_modules'));
  world = await (await import(path.join(root, 'ui-world/world.mjs'))).createUiWorld({ root });
  token = (await world.setupUser()).token;
  browser = await launchChromium();
});
after(async () => {
  await browser?.close();
  await world?.stop();
  fs.rmSync(root, { recursive: true, force: true });
});

async function at(address: string, use: (page: Page) => Promise<void>, how: BrowserContextOptions = {}) {
  const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, reducedMotion: 'reduce', locale: 'en-US', ...how });
  try {
    await context.addInitScript((t) => localStorage.setItem('auth_token', t), token);
    const page = await context.newPage();
    page.setDefaultTimeout(5000);
    const errors: string[] = [];
    page.on('pageerror', (e) => errors.push(String(e)));
    await page.goto(world.base + address);
    await page.locator('main h1').waitFor();
    await use(page);
    assert.deepEqual(errors, [], 'the page threw nothing');
  } finally {
    await context.close();
  }
}

const ASKED = ['Which languages do you watch in?', 'How sharp should it be?', 'Where should it come from?', 'What kind of color?', 'What else would you like?',
  'Is there a limit on the file size?', 'Should Codename: Kaiju play these if there’s nothing else?', 'If you can’t have it all, what should Codename: Kaiju hold on to?'];
const main = (page: Page) => page.locator('main');
/** The questions alone, without what stands beside them, which says the answers too. */
const questions = (page: Page) => page.locator('main div:has(> section > h2)');
const button = (page: Page, name: string | RegExp) => main(page).getByRole('button', { name, exact: typeof name === 'string' });
/** A choice, by the words it starts with. */
const choice = (page: Page, name: string) => main(page).getByRole('group').getByRole('button', { name: new RegExp(`^${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`) });
const press = async (page: Page, ...names: string[]) => { for (const n of names) await choice(page, n).first().click(); };
/** A question's line, by its short name (another's answer may hold the same word). */
const line = (page: Page, name: string) => main(page).locator('h2 button').filter({ has: page.locator('.font-semibold').getByText(name, { exact: true }) });
const openOnes = (page: Page) => main(page).locator('h2 button[aria-expanded=true] .font-display').allInnerTexts();
const isOpen = (page: Page, i: number) => main(page).locator('h2 button[aria-expanded=true]', { hasText: ASKED[i] }).waitFor();
const next = (page: Page) => button(page, 'Next');
const said = (page: Page, text: string) => questions(page).getByText(text, { exact: true }).waitFor();
const focused = (page: Page) => page.evaluate(() => document.activeElement?.textContent ?? '');

const PICKS = [['English', 'Original language'], ['4K'], ['Remux'], ['Any is fine'], ['Nothing else'], ['No limit'], [], ['Sharpness']];
/** Answers the questions from `from` up to (not with) `to`. */
async function answer(page: Page, from: number, to: number) {
  for (let i = from; i < to; i++) {
    await isOpen(page, i);
    await press(page, ...PICKS[i]);
    await next(page).click();
  }
}

test('nothing is picked at the start, one question is open at a time, and none is passed without an answer', () => at('/setup/biome', async (page) => {
  await main(page).getByRole('heading', { level: 1, name: 'Set up your Biome' }).waitFor();
  assert.equal(await line(page, 'Sharpness').isDisabled(), true, 'the ones after it are locked');
  for (let i = 0; i < 8; i++) {
    assert.deepEqual(await openOnes(page), [ASKED[i]]);
    await said(page, `${i} of 8 answered`);
    assert.equal(await main(page).locator('[aria-pressed=true], [aria-checked=true]').count(), 0, `nothing is picked in "${ASKED[i]}"`);
    assert.equal(await next(page).isDisabled(), i !== 6, 'Next, before an answer; the last resorts are all on Never');
    if (i === 0) {
      await press(page, 'English');
      assert.equal(await next(page).isDisabled(), true, 'foreign titles are not answered yet');
    }
    await press(page, ...(i === 0 ? PICKS[0].slice(1) : PICKS[i]));
    await next(page).click();
  }
  assert.deepEqual(await openOnes(page), []);
  await said(page, 'Your Biome is ready. You can change it any time.');
  assert.equal(await focused(page), 'Next step', 'the keyboard is at the last button');
}));

test('a question from before opens again, by Back and by its line, and one that lost its answer holds up the rest', () => at('/setup/biome', async (page) => {
  await answer(page, 0, 3);
  await button(page, 'Back').click();
  await isOpen(page, 2);
  assert.equal(await choice(page, 'Remux').getAttribute('aria-pressed'), 'true', 'its answer is still there');
  await line(page, 'Sharpness').click();
  assert.deepEqual(await openOnes(page), [ASKED[1]]);
  await press(page, '4K');
  assert.equal(await button(page, 'Done').isDisabled(), true);
  assert.equal(await line(page, 'Where it’s from').isDisabled(), true);
  await said(page, '1 of 8 answered');
  await press(page, '1080p', '720p');
  await button(page, 'Done').click();
  await isOpen(page, 3);
  await said(page, '1080p or 720p');
}));

test('dubs have a switch with the original language only, on Never at the start', () => at('/setup/biome', async (page) => {
  const dubs = main(page).getByRole('switch', { name: 'Dubs' });
  await press(page, 'English');
  assert.equal(await dubs.count(), 0);
  await press(page, 'Original language');
  assert.equal(await dubs.getAttribute('aria-checked'), 'false');
  assert.match(await dubs.innerText(), /Never/);
  await press(page, 'Dubbed');
  assert.equal(await dubs.count(), 0);
  await press(page, 'Original language');
  await dubs.click();
  assert.match(await dubs.innerText(), /If nothing else/);
  await next(page).click();
  await said(page, 'English. Foreign ones in the original language, a dub if there’s nothing else');
}));

test('the streaming service is asked with streaming only, and must be answered', () => at('/setup/biome', async (page) => {
  await answer(page, 0, 2);
  await isOpen(page, 2);
  const which = main(page).getByRole('heading', { name: 'Which streaming service?' });
  await press(page, 'Remux');
  assert.equal(await which.count(), 0);
  await press(page, 'Streaming');
  await which.waitFor();
  assert.equal(await next(page).isDisabled(), true);
  await press(page, 'Any service');
  await next(page).click();
  await said(page, 'Remux or streaming');
}));

test('the size is said as a film and an episode, starts where a Remux fits, and warns below that', () => at('/setup/biome', async (page) => {
  await answer(page, 0, 5);
  await isOpen(page, 5);
  const slider = main(page).getByRole('slider', { name: 'The most a file may be' });
  const warning = main(page).getByText('Remux copies are usually bigger than this, so they’d wait behind the rest.');
  assert.equal(await slider.count(), 0);
  await press(page, 'Set a limit');
  await said(page, 'Films up to about 60 GB, episodes up to about 23 GB');
  assert.equal(await warning.count(), 0);
  await slider.press('ArrowLeft');
  assert.equal(await slider.getAttribute('aria-valuetext'), 'Films up to about 40 GB, episodes up to about 15 GB');
  await warning.waitFor();
  await next(page).click();
  assert.match(await line(page, 'File size').innerText(), /Films up to about 40 GB[^]*Remux copies are usually bigger/, 'folded, it warns too');
  await line(page, 'File size').click();
  await button(page, 'Take the limit off').click();
  assert.equal(await slider.count(), 0);
  assert.equal(await choice(page, 'No limit').getAttribute('aria-pressed'), 'true');
}));

test('the last resorts are switches, all on Never at the start and Never in the danger color', () => at('/setup/biome', async (page) => {
  await answer(page, 0, 6);
  await isOpen(page, 6);
  const switches = main(page).getByRole('switch');
  assert.deepEqual(await switches.evaluateAll((all: any[]) => all.map((s) => s.getAttribute('aria-checked'))), Array(5).fill('false'));
  const never = questions(page).getByText('Never', { exact: true });
  assert.equal(await never.count(), 5);
  assert.equal(await never.first().evaluate((e: any) => {
    const probe = document.body.appendChild(document.createElement('i'));
    probe.style.color = 'var(--danger)';
    return getComputedStyle(e).color === getComputedStyle(probe).color;
  }), true);
  await main(page).getByRole('switch', { name: '3D' }).click();
  assert.equal(await never.count(), 4);
  await next(page).click();
  await said(page, 'Never: Cinema recordings, burned-in subtitles, upscaled by AI, badly made copies');
}));

test('a reload goes on at the open question with the answers kept', () => at('/setup/biome', async (page) => {
  await answer(page, 0, 3);
  await isOpen(page, 3);
  await page.reload();
  await isOpen(page, 3);
  await said(page, '3 of 8 answered');
  await said(page, 'Remux');
}));

test('adding asks the same questions under its name, and can be cancelled', () => at('/biomes/new?name=Shimagon', async (page) => {
  await main(page).getByRole('heading', { level: 1, name: 'Set up Shimagon' }).waitFor();
  await answer(page, 0, 8);
  await button(page, 'Add Shimagon').waitFor();
  await button(page, 'Cancel').click();
  await page.waitForURL((u) => !u.pathname.startsWith('/biomes'));
}));

test('later all are folded, and one is changed by itself', () => at('/biomes/new?name=Shimagon', async (page) => {
  await answer(page, 0, 8);
  await button(page, 'Add Shimagon').click();
  await main(page).getByRole('heading', { level: 1, name: 'Shimagon', exact: true }).waitFor();
  assert.deepEqual(await openOnes(page), []);
  assert.equal(await main(page).locator('h2').getByText('Change', { exact: true }).count(), 8);
  await line(page, 'Sharpness').click();
  assert.deepEqual(await openOnes(page), [ASKED[1]]);
  await press(page, '4K');
  await line(page, 'Color').click();
  await said(page, 'This one needs an answer first.');
  assert.deepEqual(await openOnes(page), [ASKED[1]]);
  await press(page, '720p');
  await button(page, 'Done').click();
  assert.match(await line(page, 'Sharpness').innerText(), /720p\s+Saved\s+Change/);
  await page.reload();
  assert.match(await line(page, 'Sharpness').innerText(), /720p/, 'the change was handed over');
  assert.match(await line(page, 'Where it’s from').innerText(), /Remux/, 'the others are as they were');
}));

for (const colorScheme of ['light', 'dark'] as const) {
  for (const width of [1280, 390]) {
    test(`by keyboard alone, with a clean accessibility check in every state: ${colorScheme}, ${width} wide`, () => at('/biomes/new?name=Shimagon', async (page) => {
      const look = async (name: string) => {
        const { violations } = await new AxeBuilder({ page }).analyze();
        assert.deepEqual(violations.map((v) => `${v.id}: ${v.nodes[0]?.target}`), [], name);
        const over = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        assert.ok(over <= 0, `${name}: ${over}px too wide`);
        if (shots) await page.screenshot({ path: path.join(shots, `${name}-${colorScheme}-${width}.png`), fullPage: true });
      };
      /** Tab to the control whose words start so, see its focus ring, and press it. */
      const key = async (words: string, how = 'Space') => {
        for (let i = 0; i < 40; i++) {
          await page.keyboard.press('Tab');
          const f = await page.evaluate(() => {
            const e = document.activeElement, s = getComputedStyle(e);
            return { words: (e.getAttribute('aria-label') ?? e.textContent).trim(), ring: s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2 };
          });
          if (!f.words.startsWith(words)) continue;
          assert.ok(f.ring, `${words} has a focus ring`);
          return page.keyboard.press(how);
        }
        assert.fail(`Tab never reached "${words}"`);
      };
      const keys = [['English', 'French', 'Original language', 'Dubs'], ['4K', '1080p'], ['Remux', 'Streaming', 'Netflix'], ['Dolby Vision with HDR'], ['Hybrid', 'IMAX'],
        ['Set a limit'], ['3D'], ['Let Codename: Kaiju']];
      await main(page).locator('h2 button').first().focus();
      for (let i = 0; i < 8; i++) {
        assert.ok((await focused(page)).includes(ASKED[i]), `the keyboard is on "${ASKED[i]}"`);
        for (const words of keys[i]) await key(words);
        if (i === 5) {
          await key('The most a file may be', 'ArrowLeft');
          await main(page).getByText(/^Remux copies are usually bigger/).waitFor();
        }
        await look(`q${i + 1}`);
        await key('Next', 'Enter');
      }
      assert.equal(await focused(page), 'Add Shimagon');
      await look('ready');
      await page.keyboard.press('Enter');
      await main(page).getByRole('heading', { level: 1, name: 'Shimagon', exact: true }).waitFor();
      await look('later');
    }, { colorScheme, viewport: { width, height: 900 } }));
  }
}

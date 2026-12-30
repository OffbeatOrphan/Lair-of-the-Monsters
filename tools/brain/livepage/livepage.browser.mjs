#!/usr/bin/env node
/**
 * Headless Playwright verification suite for tools/brain/livepage.
 *
 * Checks every promise in tools/brain/livepage/CONTRACT.md across 1440 and 390
 * widths in both light and dark themes:
 *  - CLS === 0 over a whole fake_check.py run
 *  - Every box's position and size identical at start, middle, and end
 *  - Event write-to-DOM latency < 250 ms
 *  - Dropped SSE connection shows status in reserved slot and resumes cleanly
 *  - Two videos active at once in Pulse Hunt box
 *  - Clicking a finished video pins it until "Back to live" or Escape
 *  - Reader scroll position never moved by incoming events
 *  - Long names truncated with full name revealed on hover & keyboard focus
 *  - Title holding </script> rendered safely as text with zero console/page errors
 *  - Standalone article loads nothing external and matches live page end state
 *  - Zero horizontal overflow and zero axe-core violations in light and dark
 *
 * Shots are written to tools/brain/livepage/.shots/ (gitignored).
 */

import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { chromium } from 'playwright';
import { AxeBuilder } from '@axe-core/playwright';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const LIVEPAGE_PY = path.join(__dirname, 'livepage.py');
const FAKE_CHECK_PY = path.join(__dirname, 'fake_check.py');
const SHOTS_DIR = path.join(__dirname, '.shots');

const BOX_IDS = [
  'verdict-banner',
  'pulse-hunt',
  'connections-card',
  'features-card',
  'videos-card',
  'fails-card',
  'viewer-card',
  'indexers-card',
  'tuning-card',
];

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const addr = srv.address();
      srv.close(() => resolve(addr.port));
    });
  });
}

function startServer(folder, port) {
  return new Promise((resolve, reject) => {
    const proc = spawn('python3', ['-I', LIVEPAGE_PY, 'serve', folder, '--port', String(port)], {
      stdio: ['ignore', 'pipe', 'pipe'],
    });
    let stderr = '';
    let resolved = false;
    const timer = setTimeout(() => {
      if (!resolved) {
        proc.kill('SIGTERM');
        reject(new Error(`livepage.py serve timed out; stderr=${stderr}`));
      }
    }, 5000);

    proc.stdout.on('data', (chunk) => {
      const text = chunk.toString('utf8');
      if (!resolved && text.includes(`http://127.0.0.1:${port}/`)) {
        resolved = true;
        clearTimeout(timer);
        resolve(proc);
      }
    });
    proc.stderr.on('data', (chunk) => {
      stderr += chunk.toString('utf8');
    });
    proc.on('exit', (code) => {
      if (!resolved) {
        clearTimeout(timer);
        reject(new Error(`livepage.py serve exited early (${code}); stderr=${stderr}`));
      }
    });
  });
}

async function stopProcess(proc) {
  if (!proc || proc.exitCode !== null || proc.killed) return;
  await new Promise((resolve) => {
    const timer = setTimeout(() => {
      try { proc.kill('SIGKILL'); } catch { /* already gone */ }
      resolve();
    }, 3000);
    proc.once('exit', () => {
      clearTimeout(timer);
      resolve();
    });
    try { proc.kill('SIGTERM'); } catch { resolve(); }
  });
}

function runCmd(cmd, args) {
  return new Promise((resolve, reject) => {
    const proc = spawn(cmd, args, { stdio: ['ignore', 'pipe', 'pipe'] });
    let out = '';
    let err = '';
    proc.stdout.on('data', (c) => { out += c.toString('utf8'); });
    proc.stderr.on('data', (c) => { err += c.toString('utf8'); });
    proc.on('exit', (code) => {
      if (code === 0) resolve({ out, err });
      else reject(new Error(`${cmd} ${args.join(' ')} exited ${code}: ${err}`));
    });
  });
}

async function measureBoxes(page) {
  return page.evaluate((ids) => {
    const out = {};
    const sx = window.scrollX;
    const sy = window.scrollY;
    for (const id of ids) {
      const el = document.getElementById(id);
      const r = el.getBoundingClientRect();
      out[id] = {
        x: Math.round((r.x + sx) * 10) / 10,
        y: Math.round((r.y + sy) * 10) / 10,
        width: Math.round(r.width * 10) / 10,
        height: Math.round(r.height * 10) / 10,
      };
    }
    return out;
  }, BOX_IDS);
}

function assertSameBoxes(a, b, label) {
  for (const id of BOX_IDS) {
    assert.deepEqual(b[id], a[id], `Box #${id} shifted/resized (${label}): start=${JSON.stringify(a[id])} now=${JSON.stringify(b[id])}`);
  }
}

async function installTelemetry(page) {
  await page.addInitScript(() => {
    window.__clsScore = 0;
    window.__clsEntries = [];
    window.__eventLatencies = [];
    window.__maxConcurrentShows = 0;

    try {
      const obs = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          if (!entry.hadRecentInput) {
            window.__clsScore += entry.value;
            const sources = (entry.sources || []).map((s) => ({
              id: s.node && s.node.id ? s.node.id : '',
              cls: s.node && s.node.className ? String(s.node.className) : '',
              tag: s.node && s.node.tagName ? s.node.tagName : '',
              prev: s.previousRect ? { x: Math.round(s.previousRect.x), y: Math.round(s.previousRect.y), w: Math.round(s.previousRect.width), h: Math.round(s.previousRect.height) } : null,
              curr: s.currentRect ? { x: Math.round(s.currentRect.x), y: Math.round(s.currentRect.y), w: Math.round(s.currentRect.width), h: Math.round(s.currentRect.height) } : null,
            }));
            window.__clsEntries.push({ value: entry.value, time: entry.startTime, sources });
          }
        }
      });
      obs.observe({ type: 'layout-shift', buffered: true });
    } catch { /* ignore if unsupported */ }

    // Wrap EventSource to measure end-to-end latency from event.t (written time)
    // to after DOM render completes.
    const NativeES = window.EventSource;
    window.EventSource = function WrappedEventSource(url, init) {
      const es = new NativeES(url, init);
      let userHandler = null;
      Object.defineProperty(es, 'onmessage', {
        get() { return userHandler; },
        set(fn) {
          userHandler = fn;
          es.addEventListener('message', (msg) => {
            if (typeof fn === 'function') fn.call(es, msg);
            try {
              const ev = JSON.parse(msg.data);
              const writtenAt = Date.parse(ev.t);
              if (!Number.isNaN(writtenAt)) {
                const lag = Math.max(0, Date.now() - writtenAt);
                window.__eventLatencies.push({ n: ev.n, type: ev.type, lag });
              }
              const count = document.querySelectorAll('#pulse-hunt .show-pane').length;
              if (count > window.__maxConcurrentShows) window.__maxConcurrentShows = count;
            } catch { /* ignore */ }
          });
        },
      });
      return es;
    };
    window.EventSource.prototype = NativeES.prototype;
  });
}

async function snapshotContent(page) {
  return page.evaluate(() => ({
    title: document.getElementById('check-title').textContent,
    connBadge: document.getElementById('conn-badge-text').textContent,
    verdict: document.getElementById('verdict-badge').textContent,
    headline: document.getElementById('verdict-headline').textContent,
    progress: document.getElementById('progress-label').textContent,
    huntTitle: document.querySelector('#pulse-hunt .show-pane-title')?.textContent || '',
    features: Array.from(document.querySelectorAll('#feat-list .feature-row')).map((r) => r.textContent),
    videos: Array.from(document.querySelectorAll('#videos-tbody tr')).map((r) => r.textContent),
    fails: Array.from(document.querySelectorAll('#fails-list li')).map((r) => r.textContent),
    viewer: Array.from(document.querySelectorAll('#viewer-list li')).map((r) => r.textContent),
    indexers: Array.from(document.querySelectorAll('#indexers-tbody tr')).map((r) => r.textContent),
  }));
}

async function runFullLiveCase(browser, { width, height, colorScheme, takeMidShot }) {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'livepage-test-'));
  const port = await getFreePort();
  let serverProc = null;
  let fakeProc = null;
  const pageErrors = [];
  const consoleErrors = [];

  try {
    // Start server BEFORE live.jsonl exists (contract promise!)
    serverProc = await startServer(tmpDir, port);

    const ctx = await browser.newContext({
      viewport: { width, height },
      colorScheme,
    });
    const page = await ctx.newPage();
    page.on('pageerror', (err) => pageErrors.push(String(err)));
    page.on('console', (msg) => {
      if (msg.type() === 'error') consoleErrors.push(msg.text());
    });
    await installTelemetry(page);

    await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(() => document.getElementById('conn-badge-text')?.textContent === 'Live', null, { timeout: 5000 });

    // 1. Measure boxes at START (before any event exists)
    const startBoxes = await measureBoxes(page);

    // Verify no horizontal overflow at start
    const startOverflow = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    assert.equal(startOverflow, false, `Horizontal overflow at start (${width} ${colorScheme})`);

    // Start fake_check.py streaming live
    fakeProc = spawn('python3', ['-I', FAKE_CHECK_PY, tmpDir, '--speed', '12', '--seed', '1'], {
      stdio: ['ignore', 'pipe', 'pipe'],
    });

    // Wait until TWO videos are active at once (show-4 + show-5) -> MIDDLE checkpoint
    await page.waitForFunction(
      () => document.querySelectorAll('#pulse-hunt .show-pane').length === 2,
      null,
      { timeout: 15000 }
    );
    const midBoxes = await measureBoxes(page);
    assertSameBoxes(startBoxes, midBoxes, `mid two-videos ${width} ${colorScheme}`);

    const twoTitles = await page.evaluate(() =>
      Array.from(document.querySelectorAll('#pulse-hunt .show-pane-title')).map((el) => el.textContent)
    );
    assert.equal(twoTitles.length, 2);
    assert.ok(twoTitles.some((t) => t.includes('Saltwater Observatory')));
    assert.ok(twoTitles.some((t) => t.includes('Windward Freight')));

    if (takeMidShot) {
      await page.screenshot({ path: path.join(SHOTS_DIR, `live-two-videos-${width}-${colorScheme}.png`), fullPage: true });
    }

    // Test scroll stability: scroll window down while events are streaming, confirm scrollY stays fixed
    await page.evaluate(() => window.scrollTo(0, 180));
    const scrollBefore = await page.evaluate(() => window.scrollY);
    const nBefore = await page.evaluate(() => Number(document.documentElement.dataset.lastEventN || '0'));
    await page.waitForFunction(
      (prev) => Number(document.documentElement.dataset.lastEventN || '0') >= prev + 5,
      nBefore,
      { timeout: 10000 }
    );
    const scrollAfter = await page.evaluate(() => window.scrollY);
    assert.equal(scrollAfter, scrollBefore, `Window scroll moved during live updates (${width} ${colorScheme})`);
    await page.evaluate(() => window.scrollTo(0, 0));

    // Wait for check to finish
    await page.waitForFunction(
      () => document.getElementById('conn-badge-text')?.textContent === 'Check finished',
      null,
      { timeout: 25000 }
    );

    // Ensure fake_check finished cleanly
    await new Promise((resolve, reject) => {
      if (fakeProc.exitCode !== null) return resolve();
      fakeProc.once('exit', (code) => (code === 0 ? resolve() : reject(new Error(`fake_check exited ${code}`))));
    });

    // 2. Measure boxes at END
    const endBoxes = await measureBoxes(page);
    assertSameBoxes(startBoxes, endBoxes, `end ${width} ${colorScheme}`);

    // Check CLS === 0
    const cls = await page.evaluate(() => window.__clsScore);
    if (cls !== 0) {
      const entries = await page.evaluate(() => window.__clsEntries);
      assert.equal(cls, 0, `Non-zero CLS (${cls}) at ${width} ${colorScheme}: ${JSON.stringify(entries, null, 2)}`);
    }

    // Check latency < 250ms
    const latencies = await page.evaluate(() => window.__eventLatencies);
    assert.ok(latencies.length > 80, `Expected >80 live events, got ${latencies.length}`);
    const maxLatency = Math.max(...latencies.map((x) => x.lag));
    assert.ok(maxLatency < 250, `Max event latency ${maxLatency}ms >= 250ms at ${width} ${colorScheme}`);

    // Check horizontal overflow at end
    const endOverflow = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
    }));
    assert.ok(
      endOverflow.scrollWidth <= endOverflow.innerWidth,
      `Horizontal overflow at end (${width} ${colorScheme}): scrollWidth=${endOverflow.scrollWidth} > innerWidth=${endOverflow.innerWidth}`
    );

    // Verify </script> title rendered safely as plain text
    const bodyText = await page.evaluate(() => document.body.innerText);
    assert.ok(bodyText.includes('Signal at Dusk </script> (2025)'), 'Title containing </script> missing from page');

    // Verify US Central 12-hour time format (AM/PM + CST/CDT)
    const timeText = await page.locator('#last-updated-time').textContent();
    assert.match(timeText, /\d{1,2}:\d{2}:\d{2}\s[AP]M\sC[SD]T/, `Unexpected Central time format: ${timeText}`);

    // Run axe-core accessibility & contrast audit
    const axe = await new AxeBuilder({ page }).analyze();
    assert.equal(
      axe.violations.length,
      0,
      `Axe violations at ${width} ${colorScheme}: ${JSON.stringify(axe.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length })), null, 2)}`
    );

    // Save end screenshot
    await page.screenshot({ path: path.join(SHOTS_DIR, `end-${width}-${colorScheme}.png`), fullPage: true });

    // Click show-1 to verify opening a finished video shows all 6 copies & gate counts
    const liveEndSnap = await snapshotContent(page);
    await page.locator('#videos-tbody tr[data-show-id="show-1"] button').click();
    await page.waitForFunction(
      () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId === 'show-1',
      null,
      { timeout: 3000 }
    );
    const show1Copies = await page.locator('#pulse-hunt .copy-card').count();
    assert.equal(show1Copies, 6, 'Show 1 should display all 6 copies');
    const show1Steps = await page.locator('#pulse-hunt .show-step-chip').allTextContents();
    assert.ok(show1Steps.includes('Wait 3 s'), `Show 1 should display Wait 3 s chip, got ${JSON.stringify(show1Steps)}`);

    // Verify long-name tooltip on keyboard focus without shifting layout
    const longReleaseEl = page.locator('#pulse-hunt .copy-name').first();
    await longReleaseEl.focus();
    const tipState = await page.evaluate(() => {
      const tip = document.getElementById('full-name-tip');
      return { open: tip.getAttribute('data-open'), text: tip.textContent };
    });
    assert.equal(tipState.open, 'true', `Full-name tooltip did not open on keyboard focus (${width} ${colorScheme})`);
    assert.ok(tipState.text.includes('UNUSUALLYVERYLONGRELEASEGROUPIDENTIFIERWITHNOHYPHENS2024'));
    await page.keyboard.press('Escape'); // closes tooltip first
    const tipAfterEsc = await page.evaluate(() => document.getElementById('full-name-tip').getAttribute('data-open'));
    assert.equal(tipAfterEsc, 'false', 'Escape should close full-name tooltip');

    if (width === 1440 && colorScheme === 'light') {
      await page.screenshot({ path: path.join(SHOTS_DIR, `show1-copies-${width}-${colorScheme}.png`), fullPage: true });
    }

    // Press Escape again to return from pinned finished video to latest
    await page.keyboard.press('Escape');
    await page.waitForFunction(
      () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId === 'show-19',
      null,
      { timeout: 3000 }
    );

    const postInteractBoxes = await measureBoxes(page);
    assertSameBoxes(startBoxes, postInteractBoxes, `post-interact ${width} ${colorScheme}`);

    assert.deepEqual(pageErrors, [], `Page errors: ${pageErrors.join('; ')}`);
    assert.deepEqual(consoleErrors, [], `Console errors: ${consoleErrors.join('; ')}`);

    await ctx.close();
    return { cls, maxLatency, tmpDir, liveEndSnap };
  } finally {
    await stopProcess(fakeProc);
    await stopProcess(serverProc);
  }
}

async function runDisconnectAndPinTest(browser) {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'livepage-drop-'));
  const jsonlPath = path.join(tmpDir, 'live.jsonl');
  const port = await getFreePort();
  let serverProc = null;

  try {
    // Generate all events into memory first via fake_check in another folder so we can drip-feed around a server restart
    const staging = fs.mkdtempSync(path.join(os.tmpdir(), 'livepage-stage-'));
    await runCmd('python3', ['-I', FAKE_CHECK_PY, staging, '--speed', '0', '--seed', '2']);
    const allLines = fs.readFileSync(path.join(staging, 'live.jsonl'), 'utf8').trim().split('\n');
    fs.rmSync(staging, { recursive: true, force: true });

    // Find the index right after show-1 ends
    const show1EndIdx = allLines.findIndex((line) => {
      const ev = JSON.parse(line);
      return ev.type === 'show_end' && ev.show === 'show-1';
    });
    assert.ok(show1EndIdx > 10, 'Could not find show-1 end');

    // Write first chunk (through show-1 end + a couple more lines starting show-2)
    const split1 = show1EndIdx + 5;
    fs.writeFileSync(jsonlPath, allLines.slice(0, split1).join('\n') + '\n', 'utf8');

    serverProc = await startServer(tmpDir, port);
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'light' });
    const page = await ctx.newPage();
    await installTelemetry(page);

    await page.goto(`http://127.0.0.1:${port}/`, { waitUntil: 'domcontentloaded' });
    await page.waitForFunction(
      (target) => Number(document.documentElement.dataset.lastEventN || '0') >= target,
      split1,
      { timeout: 5000 }
    );
    const boxesBeforeDrop = await measureBoxes(page);

    // Pin finished show-1 while check is still live
    await page.locator('#videos-tbody tr[data-show-id="show-1"] button').click();
    await page.waitForFunction(
      () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId === 'show-1',
      null,
      { timeout: 3000 }
    );

    // Stop the server to simulate a dropped connection!
    await stopProcess(serverProc);
    serverProc = null;

    await page.waitForFunction(
      () => document.getElementById('conn-badge-text')?.textContent.includes('Connection lost'),
      null,
      { timeout: 5000 }
    );
    const boxesDuringDrop = await measureBoxes(page);
    assertSameBoxes(boxesBeforeDrop, boxesDuringDrop, 'during connection drop');

    // Append more lines WHILE server is down (including show-2 completion and show-3 start)
    const split2 = split1 + 25;
    fs.appendFileSync(jsonlPath, allLines.slice(split1, split2).join('\n') + '\n', 'utf8');

    // Restart server on the same port -> EventSource reconnects with Last-Event-ID
    serverProc = await startServer(tmpDir, port);

    await page.waitForFunction(
      (target) => Number(document.documentElement.dataset.lastEventN || '0') >= target,
      split2,
      { timeout: 6000 }
    );

    // Verify pinned show-1 STAYED pinned while new live events arrived!
    const stillPinned = await page.evaluate(
      () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId
    );
    assert.equal(stillPinned, 'show-1', 'Pinned finished video should stay open as new live events arrive');

    // Click "Back to live" and verify it returns to live showing
    await page.locator('#btn-back-live').click();
    await page.waitForFunction(
      () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId !== 'show-1',
      null,
      { timeout: 3000 }
    );

    // Append remaining lines and wait for finish
    fs.appendFileSync(jsonlPath, allLines.slice(split2).join('\n') + '\n', 'utf8');
    await page.waitForFunction(
      () => document.getElementById('conn-badge-text')?.textContent === 'Check finished',
      null,
      { timeout: 6000 }
    );

    // Verify zero lost or doubled events (exact event count & viewer/fails counts match)
    const counts = await page.evaluate(() => {
      const s = window.__livepage.getState();
      return {
        seenCount: Object.keys(s.seenN).length,
        lastN: s.lastEventN,
        shows: s.showsOrder.length,
        fails: s.fails.length,
        viewer: s.viewer.length,
        cls: window.__clsScore,
      };
    });
    assert.equal(counts.seenCount, allLines.length, 'Lost or missed events across disconnect');
    assert.equal(counts.lastN, allLines.length, 'Last event n mismatch across disconnect');
    assert.equal(counts.shows, 19);
    assert.equal(counts.cls, 0, `Non-zero CLS across disconnect/reconnect: ${counts.cls}`);

    const boxesAfterReconnect = await measureBoxes(page);
    assertSameBoxes(boxesBeforeDrop, boxesAfterReconnect, 'after reconnect');

    await ctx.close();
  } finally {
    await stopProcess(serverProc);
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

async function runArticleParityTest(browser, liveTmpDir, liveEndSnap) {
  const articlePath = path.join(liveTmpDir, 'article.html');
  await runCmd('python3', ['-I', LIVEPAGE_PY, 'article', liveTmpDir, articlePath]);

  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: 'dark' });
  const page = await ctx.newPage();
  const externalRequests = [];
  await page.route('**/*', (route) => {
    const url = route.request().url();
    if (url.startsWith('file://')) {
      route.continue();
    } else {
      externalRequests.push(url);
      route.abort();
    }
  });

  const pageErrors = [];
  page.on('pageerror', (e) => pageErrors.push(String(e)));

  await page.goto(pathToFileURL(articlePath).href, { waitUntil: 'load' });
  const articleSnap = await snapshotContent(page);

  assert.deepEqual(externalRequests, [], `Article attempted external loads: ${externalRequests.join(', ')}`);
  assert.deepEqual(pageErrors, [], `Article page errors: ${pageErrors.join('; ')}`);
  assert.deepEqual(articleSnap, liveEndSnap, 'Standalone article content differs from live page end state');

  const axe = await new AxeBuilder({ page }).analyze();
  assert.equal(axe.violations.length, 0, `Article axe violations: ${JSON.stringify(axe.violations)}`);

  // Verify Scene 1 summary readout (accent tone) when clicking show-16
  await page.locator('#videos-tbody tr[data-show-id="show-16"] button').click();
  await page.waitForFunction(
    () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId === 'show-16',
    null,
    { timeout: 3000 }
  );
  const scene1Note = await page.evaluate(() => {
    const n = document.querySelector('#pulse-hunt .show-pane > .copy-note');
    return n ? { text: n.textContent, tone: n.dataset.tone } : null;
  });
  assert.ok(scene1Note && scene1Note.text.includes('Lowest buffer: 14.2 s of 30 s'), `Unexpected Scene 1 summary: ${JSON.stringify(scene1Note)}`);
  assert.equal(scene1Note.tone, 'accent', 'Clean Scene 1 summary should use accent tone');

  // Verify Wait 0 s chip on show-2
  await page.locator('#videos-tbody tr[data-show-id="show-2"] button').click();
  await page.waitForFunction(
    () => document.querySelector('#pulse-hunt .show-pane')?.dataset.showId === 'show-2',
    null,
    { timeout: 3000 }
  );
  const show2Steps = await page.locator('#pulse-hunt .show-step-chip').allTextContents();
  assert.ok(show2Steps.includes('Wait 0 s'), `Show 2 should display Wait 0 s chip, got ${JSON.stringify(show2Steps)}`);

  await page.screenshot({ path: path.join(SHOTS_DIR, 'article-1440-dark.png'), fullPage: true });
  await ctx.close();
}

async function runNoHeadStartAndWarnArticleTest(browser) {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'livepage-nohs-'));
  try {
    const events = [
      { n: 1, t: '2026-12-17T10:00:00.000Z', type: 'check', kind: 'full check', version: '0.6.1', planned: 1, plan_connections: 100, send_threshold: 300, gate_threshold: 750, head_start: false, features: [] },
      { n: 2, t: '2026-12-17T10:00:01.000Z', type: 'show', show: 's1', title: 'Saltwater Observatory (2022)', kind: 'film', role: 'long film' },
      { n: 3, t: '2026-12-17T10:00:02.000Z', type: 'show_step', show: 's1', step: 'pause', ms: 5000 },
      { n: 4, t: '2026-12-17T10:00:10.000Z', type: 'show_end', show: 's1', result: 'right video', why: 'Warning: buffer dipped to 4.1 s during busy seek lag', list_ms: 300, start_ms: 2100, watched_s: 600, freezes: 0 },
      { n: 5, t: '2026-12-17T10:00:11.000Z', type: 'end', verdict: 'pass', headline: '1 of 1 videos played', seconds: 611 },
    ];
    fs.writeFileSync(path.join(tmpDir, 'live.jsonl'), events.map((e) => JSON.stringify(e)).join('\n') + '\n', 'utf8');
    const articlePath = path.join(tmpDir, 'article.html');
    await runCmd('python3', ['-I', LIVEPAGE_PY, 'article', tmpDir, articlePath]);

    for (const colorScheme of ['light', 'dark']) {
      for (const width of [1440, 390]) {
        const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme });
        const page = await ctx.newPage();
        await installTelemetry(page);
        await page.goto(pathToFileURL(articlePath).href, { waitUntil: 'load' });
        const checkData = await page.evaluate(() => ({
          title: document.getElementById('check-title').textContent,
          steps: Array.from(document.querySelectorAll('#pulse-hunt .show-step-chip')).map((e) => e.textContent),
          noteTone: document.querySelector('#pulse-hunt .show-pane > .copy-note')?.dataset.tone || null,
          cls: window.__clsScore,
        }));
        assert.equal(checkData.title, 'Codename: Kaiju — Full check (no Ambush) · Version 0.6.1');
        assert.ok(checkData.steps.includes('Wait 5 s'), `Expected Wait 5 s, got ${JSON.stringify(checkData.steps)}`);
        assert.equal(checkData.noteTone, 'warn', 'Warning summary should use warn tone');
        assert.equal(checkData.cls, 0, `Non-zero CLS (${checkData.cls}) on no-head-start/warn article (${width} ${colorScheme})`);
        const axe = await new AxeBuilder({ page }).analyze();
        assert.equal(axe.violations.length, 0, `Axe violations on no-head-start/warn (${width} ${colorScheme}): ${JSON.stringify(axe.violations)}`);
        await ctx.close();
      }
    }
  } finally {
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
}

// One Gate cell since 0.9.6; a log whose check line has a send_threshold is older and keeps its two gate cells.
async function runGateCellsArticleTest(browser) {
  const T = '2026-12-17T10:00:0';
  const copy = (n, step, state, more = {}) => ({ n, t: `${T}${n}.000Z`, type: 'copy', show: 's1', copy: 'c1', rank: 1, name: 'A.Film.2025.1080p-X', indexer: 'x', step, state, ...more });
  const log = (check, copies) => [
    { n: 1, t: `${T}1.000Z`, type: 'check', kind: 'quick check', version: '0.9.6', planned: 1, plan_connections: 100, gate_threshold: 750, features: [], ...check },
    { n: 2, t: `${T}2.000Z`, type: 'show', show: 's1', title: 'A Film (2025)', kind: 'film', role: 'title' },
    ...copies,
  ];
  const cases = [
    {
      name: 'one-gate',
      events: log({}, [copy(3, 'health', 'ok'), copy(4, 'gate', 'no', { yes: 412, why: 'missing_430' })]),
      cells: [['NZB', '—'], ['Taste Test', 'OK'], ['Gate', '412 / 750'], ['Reactor', '—'], ['Playing', '—']],
      note: 'Dropped at Gate: missing_430',
    },
    {
      name: 'two-gates',
      events: log({ version: '0.9.5', send_threshold: 300 }, [copy(3, 'health', 'ok'), copy(4, 'gate_send', 'ok', { yes: 300 }), copy(5, 'gate_open', 'no', { yes: 412, why: 'missing_430' })]),
      cells: [['NZB', '—'], ['Taste Test', 'OK'], ['Gate send', '300 / 300'], ['Reactor', '—'], ['Gate open', '412 / 750'], ['Playing', '—']],
      note: 'Dropped at Gate open: missing_430',
    },
  ];
  for (const c of cases) {
    const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'livepage-gate-'));
    try {
      fs.writeFileSync(path.join(tmpDir, 'live.jsonl'), c.events.map((e) => JSON.stringify(e)).join('\n') + '\n', 'utf8');
      const articlePath = path.join(tmpDir, 'article.html');
      await runCmd('python3', ['-I', LIVEPAGE_PY, 'article', tmpDir, articlePath]);
      for (const [width, columns] of [[1440, c.cells.length], [390, 3]]) {
        const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: 'light' });
        const page = await ctx.newPage();
        await page.goto(pathToFileURL(articlePath).href, { waitUntil: 'load' });
        const got = await page.evaluate(() => ({
          cells: Array.from(document.querySelectorAll('#pulse-hunt .step-cell')).map((e) => [e.querySelector('.step-head').textContent, e.querySelector('.step-val').textContent]),
          columns: getComputedStyle(document.querySelector('#pulse-hunt .steps-grid')).gridTemplateColumns.split(' ').length,
          note: document.querySelector('#pulse-hunt .copy-card .copy-note').textContent,
        }));
        assert.deepEqual(got, { cells: c.cells, columns, note: c.note }, `${c.name} at ${width}`);
        await page.locator('#pulse-hunt').screenshot({ path: path.join(SHOTS_DIR, `${c.name}-${width}.png`) });
        await ctx.close();
      }
    } finally {
      fs.rmSync(tmpDir, { recursive: true, force: true });
    }
  }
}

async function main() {
  fs.mkdirSync(SHOTS_DIR, { recursive: true });
  const browser = await chromium.launch({ headless: true });

  const results = [];
  const tempDirsToClean = [];

  try {
    const matrix = [
      { width: 1440, height: 900, colorScheme: 'light', takeMidShot: true },
      { width: 1440, height: 900, colorScheme: 'dark', takeMidShot: false },
      { width: 390, height: 844, colorScheme: 'light', takeMidShot: false },
      { width: 390, height: 844, colorScheme: 'dark', takeMidShot: false },
    ];

    let firstRun = null;
    for (const cfg of matrix) {
      const res = await runFullLiveCase(browser, cfg);
      tempDirsToClean.push(res.tmpDir);
      results.push({ width: cfg.width, theme: cfg.colorScheme, cls: res.cls, maxLatencyMs: res.maxLatency });
      if (!firstRun) firstRun = res;
      console.log(`PASS live ${cfg.width} ${cfg.colorScheme}: CLS=${res.cls}, slowest=${res.maxLatency}ms`);
    }

    await runDisconnectAndPinTest(browser);
    console.log('PASS disconnect/reconnect + pinned finished video');

    await runArticleParityTest(browser, firstRun.tmpDir, firstRun.liveEndSnap);
    console.log('PASS standalone article parity + zero external loads');

    await runNoHeadStartAndWarnArticleTest(browser);
    console.log('PASS head_start=false banner + warn tone + Wait 5 s (light & dark, 1440 & 390)');

    await runGateCellsArticleTest(browser);
    console.log('PASS one Gate cell, and the two of a log from before 0.9.6');

    const worstCls = Math.max(...results.map((r) => r.cls));
    const slowestEventMs = Math.max(...results.map((r) => r.maxLatencyMs));
    console.log(`SUMMARY: max_cls=${worstCls} slowest_event_ms=${slowestEventMs} shots=${SHOTS_DIR}`);
  } finally {
    await browser.close();
    for (const d of tempDirsToClean) {
      fs.rmSync(d, { recursive: true, force: true });
    }
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
